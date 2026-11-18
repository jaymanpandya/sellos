"""SOS-P1-23: in-app notifications. Each event notifies the right user and nobody else."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, add_to_date, now_datetime, today

from sellos.access.roles import AGENT, ensure_roles
from sellos.crm import api, notifications
from sellos.crm.test_crm import as_user, email
from sellos.testing.users import create_test_users
from sellos.tests import phones

SECOND_AGENT = "p123_agent_two@example.com"


def _make_agent(address):
	if frappe.db.exists("User", address):
		return address
	user = frappe.get_doc(
		{
			"doctype": "User",
			"email": address,
			"first_name": address.split("@")[0],
			"send_welcome_email": 0,
			"roles": [{"role": AGENT}],
		}
	)
	user.flags.ignore_permissions = True
	user.insert()
	return address


class NotificationCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_roles()
		create_test_users()

	def setUp(self):
		frappe.set_user("Administrator")
		self.agent = email("agent")
		self.agent_two = _make_agent(SECOND_AGENT)
		self.admin = email("company_admin")
		self.seed = 700

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def make_lead(self, name, assigned_to=None, by="company_admin"):
		self.seed += 1
		as_user(by)
		client = api.save_client(
			values={"client_name": name, "client_type": "Buyer", "phone": phones.in_mobile(self.seed)}
		)
		values = {"client": client["name"], "source": "Website"}
		if assigned_to:
			values["assigned_to"] = assigned_to
		return api.save_lead(values=values)["lead"]["name"]

	def bell(self, user):
		frappe.set_user(user)
		return notifications.list_notifications()

	def kinds(self, user):
		return [item["kind"] for item in self.bell(user)["items"]]

	def add(self, doctype, **values):
		frappe.set_user(self.admin)
		return frappe.get_doc({"doctype": doctype, **values}).insert().name


class TestNotificationEvents(NotificationCase):
	"""SOS-P1-23: assigned, reassigned away, follow up due or overdue, and a site visit tomorrow."""

	def test_a_lead_assigned_to_an_agent_notifies_that_agent_only(self):
		lead = self.make_lead("P123 Buyer One", self.agent)
		bell = self.bell(self.agent)
		self.assertEqual([item["kind"] for item in bell["items"]], [notifications.ASSIGNED])
		self.assertEqual(bell["items"][0]["lead"], lead)
		self.assertEqual(bell["unread"], 1)
		self.assertEqual(self.bell(self.agent_two)["items"], [])
		self.assertEqual(self.bell(self.admin)["items"], [])

	def test_nobody_is_told_about_their_own_action(self):
		self.make_lead("P123 Buyer Two", self.agent, by="agent")
		self.assertEqual(self.bell(self.agent)["items"], [])

	def test_a_lead_made_with_no_agent_notifies_nobody(self):
		self.make_lead("P123 Buyer Three")
		self.assertEqual(frappe.db.count(notifications.DOCTYPE, {"recipient": self.agent}), 0)

	def test_reassigning_tells_the_new_agent_and_the_old_one_and_nobody_else(self):
		lead = self.make_lead("P123 Buyer Four", self.agent)
		as_user("company_admin")
		api.reassign_lead(lead, self.agent_two)
		self.assertEqual(self.kinds(self.agent_two), [notifications.ASSIGNED])
		self.assertEqual(self.kinds(self.agent), [notifications.REASSIGNED_AWAY])
		self.assertEqual(self.bell(self.admin)["items"], [])
		self.assertEqual(self.bell(email("channel_partner"))["items"], [])

	def test_the_reassigned_away_notice_has_no_link(self):
		lead = self.make_lead("P123 Buyer Five", self.agent)
		as_user("company_admin")
		api.reassign_lead(lead, self.agent_two)
		(item,) = self.bell(self.agent)["items"]
		self.assertEqual(item["kind"], notifications.REASSIGNED_AWAY)
		self.assertIsNone(item["lead"])

	def test_an_overdue_follow_up_notifies_its_assignee_once(self):
		lead = self.make_lead("P123 Buyer Six", self.agent)
		self.add("Lead Task", lead=lead, title="Call back", due_date=add_days(today(), -2))
		notifications.send_due_notifications()
		notifications.send_due_notifications()
		self.assertEqual(self.kinds(self.agent).count(notifications.OVERDUE), 1)
		self.assertEqual(self.bell(self.agent_two)["items"], [])
		self.assertEqual(self.bell(self.admin)["items"], [])

	def test_a_follow_up_is_due_when_its_time_comes_and_not_before(self):
		lead = self.make_lead("P123 Buyer Seven", self.agent)
		self.add("Lead Task", lead=lead, title="Later", due_at=f"{today()} 23:59:59", due_date=today())
		notifications.send_due_notifications()
		self.assertNotIn(notifications.DUE, self.kinds(self.agent))
		self.add("Lead Task", lead=lead, title="Today", due_date=today())
		notifications.send_due_notifications()
		titles = [i["title"] for i in self.bell(self.agent)["items"] if i["kind"] == notifications.DUE]
		self.assertTrue(any("Today" in t for t in titles))

	def test_a_done_follow_up_notifies_nobody(self):
		lead = self.make_lead("P123 Buyer Eight", self.agent)
		self.add("Lead Task", lead=lead, title="Finished", due_date=add_days(today(), -1), status="Done")
		notifications.send_due_notifications()
		self.assertEqual(self.kinds(self.agent), [notifications.ASSIGNED])

	def test_a_site_visit_tomorrow_notifies_the_leads_agent_only(self):
		lead = self.make_lead("P123 Buyer Nine", self.agent)
		self.add(
			"Site Visit",
			lead=lead,
			project_name="P123 Tower",
			visit_datetime=f"{add_days(today(), 1)} 10:30:00",
		)
		self.add(
			"Site Visit",
			lead=lead,
			project_name="P123 Far Tower",
			visit_datetime=f"{add_days(today(), 3)} 10:30:00",
		)
		notifications.send_due_notifications()
		notifications.send_due_notifications()
		visits = [i for i in self.bell(self.agent)["items"] if i["kind"] == notifications.VISIT]
		self.assertEqual(len(visits), 1)
		self.assertIn("P123 Tower", visits[0]["title"])
		self.assertIn("10:30", visits[0]["title"])
		self.assertEqual(self.bell(self.agent_two)["items"], [])


class TestNotificationBell(NotificationCase):
	"""SOS-P1-23: newest first, own only, read state, and no notice about a record the user may not see."""

	def test_the_bell_lists_newest_first_and_only_the_users_own(self):
		first = self.make_lead("P123 Bell One", self.agent)
		second = self.make_lead("P123 Bell Two", self.agent)
		self.make_lead("P123 Bell Other", self.agent_two)
		frappe.db.set_value(
			notifications.DOCTYPE,
			{"lead": first, "recipient": self.agent},
			"creation",
			add_to_date(now_datetime(), minutes=-5),
		)
		items = self.bell(self.agent)["items"]
		self.assertEqual([i["lead"] for i in items], [second, first])

	def test_opening_one_marks_only_it_read_and_mark_all_clears_the_rest(self):
		self.make_lead("P123 Read One", self.agent)
		self.make_lead("P123 Read Two", self.agent)
		items = self.bell(self.agent)["items"]
		notifications.mark_notification_read(items[0]["name"])
		bell = notifications.list_notifications()
		self.assertEqual(bell["unread"], 1)
		self.assertEqual(len(notifications.list_notifications(unread_only=1)["items"]), 1)
		self.assertEqual(notifications.mark_all_notifications_read(), {"marked": 1})
		self.assertEqual(notifications.list_notifications()["unread"], 0)
		self.assertTrue(frappe.db.get_value(notifications.DOCTYPE, items[0]["name"], "read_on"))

	def test_a_user_cannot_mark_another_users_notification(self):
		self.make_lead("P123 Mine", self.agent)
		name = self.bell(self.agent)["items"][0]["name"]
		frappe.set_user(self.agent_two)
		with self.assertRaises(frappe.DoesNotExistError):
			notifications.mark_notification_read(name)
		self.assertEqual(notifications.mark_all_notifications_read(), {"marked": 0})
		self.assertEqual(frappe.db.get_value(notifications.DOCTYPE, name, "is_read"), 0)

	def test_no_notice_is_made_for_a_lead_the_user_may_not_see(self):
		lead = self.make_lead("P123 Hidden", self.agent_two)
		self.assertIsNone(notifications.notify(self.agent, notifications.DUE, "x", lead))
		self.assertEqual(frappe.db.count(notifications.DOCTYPE, {"recipient": self.agent}), 0)

	def test_a_notice_drops_out_when_the_user_loses_sight_of_the_lead(self):
		lead = self.make_lead("P123 Lost Sight", self.agent)
		self.assertEqual(self.kinds(self.agent), [notifications.ASSIGNED])
		as_user("company_admin")
		api.reassign_lead(lead, self.agent_two)
		self.assertEqual(self.kinds(self.agent), [notifications.REASSIGNED_AWAY])


class TestNotificationSeed(NotificationCase):
	"""SOS-P1-23: the data the bell spec and the regression walk rely on, read back through the API."""

	def test_the_seed_fills_the_agents_bell_and_nobody_elses(self):
		from sellos.tests import ui_fixtures

		made = ui_fixtures.seed_notifications()
		bell = self.bell(self.agent)
		titles = " | ".join(item["title"] for item in bell["items"])
		self.assertEqual(
			sorted(item["kind"] for item in bell["items"]),
			sorted(
				[
					notifications.ASSIGNED,
					notifications.ASSIGNED,
					notifications.REASSIGNED_AWAY,
					notifications.OVERDUE,
					notifications.VISIT,
				]
			),
		)
		self.assertEqual(bell["unread"], 5)
		self.assertNotIn(made["theirs"], titles)
		self.assertEqual(self.bell(self.admin)["items"], [])

	def test_the_regression_seed_helper_tells_the_agent_once(self):
		from sellos.tests import ui_fixtures

		made = ui_fixtures.seed_notifications()
		before = frappe.db.count(notifications.DOCTYPE, {"recipient": self.agent})
		notifications.send_due_notifications()
		self.assertEqual(frappe.db.count(notifications.DOCTYPE, {"recipient": self.agent}), before)
		self.assertTrue(made["tag"])
