"""SOS-P3-11: alerts for watched buildings. An Agent watches and unwatches buildings; a record ingested in a
watched building makes an in app and an email alert; the frequency cap limits repeats."""

from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime

from sellos.access.matrix import MATRIX
from sellos.access.registry import allowed_roles
from sellos.access.roles import AGENT
from sellos.intel import watch_api, watches
from sellos.intel.test_p3_01_source_adapter import record
from sellos.intel.test_p3_05_matcher import MatchCase
from sellos.testing.users import TEST_USERS
from sellos.tests.mail_stub import sent_queue

AGENT_EMAIL = TEST_USERS["agent"]["email"]
OTHER_EMAIL = TEST_USERS["company_admin"]["email"]


class TestWatchAlerts(MatchCase):
	"""SOS-P3-11: watch, unwatch, alert on a new registration, and the cap."""

	def setUp(self):
		super().setUp()
		self.platform = self.platform_building(
			"Watched", cts_numbers="811", village="Bandra", area_name="Bandra"
		)
		self.building = frappe.get_doc(
			{
				"doctype": "Building",
				"building_name": f"Watched Tower {self.tag}",
				"platform_building": self.platform,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(self._clean_watches)
		self.sent = []
		patcher = patch.object(watches.users, "mail_ready", return_value=True)
		patcher.start()
		self.addCleanup(patcher.stop)
		sender = patch.object(watches.frappe, "sendmail", side_effect=lambda **kw: (self.sent.append(kw), sent_queue())[1])
		sender.start()
		self.addCleanup(sender.stop)

	def _clean_watches(self):
		frappe.set_user("Administrator")
		names = frappe.get_all("Building Watch", filters={"building": self.building.name}, pluck="name")
		frappe.db.delete(
			"App Notification",
			{"dedupe_key": ["like", f"{watches.EVENT}:%"], "recipient": ["in", [AGENT_EMAIL, OTHER_EMAIL]]},
		)
		frappe.db.delete("Building Watch", {"name": ["in", names]})
		frappe.db.delete("Building", {"name": self.building.name})

	def as_agent(self):
		frappe.set_user(AGENT_EMAIL)
		self.addCleanup(frappe.set_user, "Administrator")

	def watch_row(self, user=AGENT_EMAIL):
		return frappe.get_doc("Building Watch", {"user": user, "building": self.building.name})

	def ingest(self, n):
		"""A new registration in the watched building, ingested and matched."""
		frappe.set_user("Administrator")
		self.transactions(record(n, survey_number="811", locality="Bandra"))
		self.run_matcher()

	def alerts(self, user=AGENT_EMAIL):
		return frappe.get_all(
			"App Notification",
			filters={
				"recipient": user,
				"event": watches.EVENT,
				"title": ["like", f"%{self.building.building_name}%"],
			},
			fields=["title", "message", "lead"],
			order_by="creation asc",
		)

	def test_an_agent_watches_and_unwatches_and_each_is_read_back(self):
		self.as_agent()
		self.assertNotIn(self.building.name, watch_api.list_watched_buildings()["buildings"])
		self.assertEqual(
			watch_api.watch_building(self.building.name), {"building": self.building.name, "watching": True}
		)
		watch_api.watch_building(self.building.name)  # again: still one watch
		self.assertEqual(
			frappe.db.count("Building Watch", {"user": AGENT_EMAIL, "building": self.building.name}), 1
		)
		self.assertIn(self.building.name, watch_api.list_watched_buildings()["buildings"])
		self.assertEqual(watch_api.unwatch_building(self.building.name)["watching"], False)
		self.assertNotIn(self.building.name, watch_api.list_watched_buildings()["buildings"])
		watch_api.watch_building(self.building.name)  # watching again reuses the row
		self.assertEqual(
			frappe.db.count("Building Watch", {"user": AGENT_EMAIL, "building": self.building.name}), 1
		)
		self.assertEqual(self.watch_row().watching, 1)

	def test_only_an_agent_may_watch_and_the_method_is_declared(self):
		for method in ("list_watched_buildings", "watch_building", "unwatch_building"):
			path = f"sellos.intel.watch_api.{method}"
			self.assertEqual(allowed_roles(path), frozenset({AGENT}))
			self.assertEqual(MATRIX[path], frozenset({AGENT}))
		frappe.set_user(OTHER_EMAIL)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			watch_api.watch_building(self.building.name)

	def test_a_new_registration_in_a_watched_building_makes_an_in_app_and_an_email_alert(self):
		self.as_agent()
		watch_api.watch_building(self.building.name)
		frappe.set_user("Administrator")
		self.ingest(1)
		self.assertEqual(watches.run_alerts(now_datetime())["alerted"], 1)
		alert = self.alerts()
		self.assertEqual([a.title for a in alert], [f"1 new registration in {self.building.building_name}"])
		self.assertFalse(alert[0].lead)
		self.assertEqual(len(self.sent), 1)
		self.assertEqual(self.sent[0]["recipients"], [frappe.db.get_value("User", AGENT_EMAIL, "email")])
		self.assertIn(self.building.building_name, self.sent[0]["subject"])
		self.assertNotIn("Flat", self.sent[0]["message"] + alert[0].title + (alert[0].message or ""))

	def test_no_alert_for_an_unwatched_building_a_stopped_watch_or_an_old_registration(self):
		self.ingest(2)  # registered before anyone watched
		self.as_agent()
		watch_api.watch_building(self.building.name)
		frappe.set_user("Administrator")
		self.assertEqual(watches.run_alerts(now_datetime())["alerted"], 0)  # history is not alerted
		self.as_agent()
		watch_api.unwatch_building(self.building.name)
		frappe.set_user("Administrator")
		frappe.db.set_value(
			"Building Watch", self.watch_row().name, "last_checked", add_to_date(now_datetime(), days=-1)
		)
		self.ingest(3)
		self.assertEqual(watches.run_alerts(now_datetime())["alerted"], 0)  # unwatched
		self.assertEqual(self.alerts(), [])
		self.assertEqual(self.sent, [])
		self.assertEqual(self.alerts(OTHER_EMAIL), [])  # and nobody else was told

	def test_the_cap_limits_repeats_and_nothing_found_is_lost(self):
		self.as_agent()
		watch_api.watch_building(self.building.name)
		frappe.set_user("Administrator")
		self.ingest(4)
		first = now_datetime()
		self.assertEqual(watches.run_alerts(first)["alerted"], 1)
		self.ingest(5)
		self.ingest(6)
		soon = add_to_date(first, hours=2)
		self.assertEqual(
			watches.run_alerts(soon, building=self.building.name), {"alerted": 0, "held": 1, "nothing": 0}
		)
		self.assertEqual(watches.run_alerts(add_to_date(soon, hours=1))["alerted"], 0)  # still held
		self.assertEqual(len(self.alerts()), 1)
		self.assertEqual(len(self.sent), 1)
		self.assertEqual(self.watch_row().held_count, 2)
		later = add_to_date(first, hours=watches.CAP_HOURS + 1)
		self.assertEqual(watches.run_alerts(later)["alerted"], 1)
		self.assertEqual(
			[a.title for a in self.alerts()][-1], f"2 new registrations in {self.building.building_name}"
		)
		self.assertEqual(len(self.sent), 2)
		self.assertEqual(watches.run_alerts(add_to_date(later, hours=watches.CAP_HOURS + 1))["alerted"], 0)
		self.assertEqual(len(self.alerts()), 2)
