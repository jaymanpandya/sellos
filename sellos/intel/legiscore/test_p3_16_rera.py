"""SOS-P3-16: the LegiScore adapter for Maharashtra RERA projects (`rera_check`) and the dated snapshots of sold
and booked inventory. Every answer is a saved response read through a fake transport; no test calls LegiScore.
The key is a fake one."""

import json
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

import sellos
from sellos.access.matrix import MATRIX
from sellos.access.registry import allowed_roles
from sellos.access.roles import PLATFORM_ADMIN
from sellos.intel.legiscore import api, client, rera, runs
from sellos.intel.legiscore.rera_fixture import ReraTransport
from sellos.intel.legiscore.test_p3_14_legiscore import FAKE_KEY, FakeClock
from sellos.testing.users import TEST_USERS

SEARCH = "Market Search"
SNAPSHOT = "Project Inventory Snapshot"
RERA_A = "P51800000001"
RERA_B = "P51800000002"
DAY1, DAY2, DAY3 = "2026-12-01", "2026-12-08", "2026-12-15"
SEEN = {"stored": 0}


class Case(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user(TEST_USERS["platform_admin"]["email"])
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.db.rollback)
		frappe.db.delete(SEARCH)
		frappe.db.delete(SNAPSHOT)
		runs.save_settings(api_key=FAKE_KEY, monthly_budget=100000, per_run_cap=100000, credits_per_search=30)
		self.projects = {}

	def project(self, name, rera):
		developer = "P316 Developer"
		if not frappe.db.exists("Developer", developer):
			frappe.get_doc({"doctype": "Developer", "developer_name": developer}).insert(
				ignore_permissions=True
			)
		doc = frappe.get_doc(
			{
				"doctype": "Project",
				"project_name": name,
				"developer": developer,
				"rera_number": rera,
				"city": "Pune",
			}
		).insert(ignore_permissions=True)
		self.projects[rera] = doc.name
		return doc.name

	def listing(self):
		return [
			{
				"project": name,
				"project_name": frappe.db.get_value("Project", name, "project_name"),
				"rera_number": r,
			}
			for r, name in self.projects.items()
		]

	def check(
		self, scenarios=None, day=DAY1, default="disclosure", confirmed=True, scheduled=False, clock=None
	):
		"""Estimate, submit and read every answer on `day`. Returns (transport, sent)."""
		transport = ReraTransport(scenarios, default=default)
		with (
			patch.object(rera, "projects_to_check", return_value=(self.listing(), [])),
			patch.object(rera, "_today", return_value=day),
		):
			got = rera.estimate_run(salt=day)
			sent = rera.start_run(
				None if scheduled else (got["credits"] if confirmed else None),
				scheduled=scheduled,
				transport=transport,
			)
			clock = clock or FakeClock()
			rera.process_pending(transport, sleep=clock.sleep, clock=clock.clock)
		return transport, sent

	def row(self, rera_number=RERA_A):
		names = frappe.get_all(
			SEARCH,
			filters={"search_type": rera.SEARCH_TYPE, "rera_number": rera_number},
			pluck="name",
			order_by="creation desc",
		)
		return frappe.get_doc(SEARCH, names[0])

	def item(self, rera_number):
		return next(c for c in api.list_rera_checks() if c["rera_number"] == rera_number)

	def snapshots(self, rera_number=RERA_A):
		return frappe.get_all(
			SNAPSHOT,
			filters={"rera_number": rera_number},
			fields=["*"],
			order_by="creation asc, name asc",
		)

	def files(self, snapshot):
		return frappe.get_all(
			"File",
			filters={"attached_to_doctype": SNAPSHOT, "attached_to_name": snapshot},
			fields=["file_name", "is_private", "file_url"],
			ignore_permissions=True,
		)


class TestProjectWithDisclosure(Case):
	"""SOS-P3-16: a project with a disclosure gets a dated snapshot and two private files."""

	def test_a_snapshot_of_the_parsed_figures_and_two_private_pdfs(self):
		self.project("P316 Heights", RERA_A)
		_transport, sent = self.check()
		self.assertEqual(sent["submitted"], 1)
		row = self.row()
		self.assertEqual(
			(row.status, row.check_outcome, row.coverage), ("Completed", "New snapshot", "Complete")
		)
		(snapshot,) = self.snapshots()
		self.assertEqual(
			(snapshot.snapshot_date.isoformat(), snapshot.disclosed_on.isoformat()), (DAY1, "2026-10-31")
		)
		self.assertEqual(
			(snapshot.total_units, snapshot.sold_units, snapshot.booked_units, snapshot.figures_status),
			(120, 70, 10, "Parsed"),
		)
		self.assertEqual(snapshot.project, self.projects[RERA_A])
		# The latest disclosure (October), not the September one.
		self.assertEqual(snapshot.disclosure_file_name, "disclosure_2026_10.pdf")
		files = self.files(snapshot.name)
		# A stored name may get a suffix when the same bytes are already stored.
		self.assertEqual(sorted(f.file_name.split("_")[0] for f in files), ["disclosure", "summary"])
		self.assertEqual(len(files), 2)
		for item in files:
			self.assertEqual(item.is_private, 1)
			self.assertTrue(item.file_url.startswith("/private/files/"))

	def test_the_search_is_a_rera_check_with_the_rera_number_and_an_idempotency_key(self):
		self.project("P316 Heights", RERA_A)
		transport, _sent = self.check()
		(post,) = [c for c in transport.calls if c["method"] == "POST"]
		self.assertEqual(post["body"], {"search_type": "rera_check", "rera_number": RERA_A})
		self.assertNotEqual(post["body"]["search_type"], "rera_single")
		key = post["headers"]["Idempotency-Key"]
		self.assertEqual(key, client.idempotency_key(post["body"], DAY1))
		self.assertNotIn("callback_url", post["body"])
		self.assertEqual(self.row().idempotency_key, key)

	def test_a_rera_number_over_twenty_characters_is_skipped_with_a_reason(self):
		self.project("P316 Heights", RERA_A)
		with patch.object(frappe, "get_all", wraps=frappe.get_all):
			projects, skipped = rera.projects_to_check()
		mine = [p for p in projects if p["rera_number"] == RERA_A]
		self.assertEqual(len(mine), 1)
		self.assertTrue(all(len(p["rera_number"]) <= rera.RERA_MAX for p in projects))
		frappe.db.set_value("Project", self.projects[RERA_A], "rera_number", "P" + "1" * 24)
		projects, skipped = rera.projects_to_check()
		self.assertFalse([p for p in projects if p["project"] == self.projects[RERA_A]])
		self.assertIn(self.projects[RERA_A], [s["project"] for s in skipped])

	def test_an_archived_project_and_a_project_with_no_number_are_not_checked(self):
		name = self.project("P316 Archived", RERA_B)
		frappe.db.set_value("Project", name, "archived", 1)
		projects, _skipped = rera.projects_to_check()
		self.assertNotIn(name, [p["project"] for p in projects])


class TestContracts(Case):
	"""SOS-P3-16: a project with no disclosure, several matching projects, a failed search and a changed shape."""

	def test_a_project_with_no_disclosure_makes_no_snapshot(self):
		self.project("P316 Heights", RERA_A)
		self.check(default="no_disclosure")
		row = self.row()
		self.assertEqual((row.check_outcome, row.coverage), ("No disclosure", "No documents"))
		self.assertEqual(self.snapshots(), [])

	def test_a_project_not_found_is_recorded_as_not_found(self):
		self.project("P316 Heights", RERA_A)
		self.check(default="not_found")
		self.assertEqual(self.row().check_outcome, "Not found")
		self.assertEqual(self.snapshots(), [])

	def test_several_matching_projects_are_listed_charge_nothing_and_are_never_guessed(self):
		self.project("P316 Heights", RERA_A)
		spent_before = runs.month_spend()
		self.check(default="multiple")
		row = self.row()
		self.assertEqual(
			(row.check_outcome, row.credits, row.follow_up), ("Several matches", 0, "Manual look")
		)
		self.assertEqual(runs.month_spend(), spent_before)
		self.assertEqual(self.snapshots(), [])
		self.assertEqual(frappe.db.count("File", {"attached_to_doctype": SNAPSHOT}), 0)
		listed = self.item(RERA_A)
		self.assertEqual(listed["outcome"], "Several matches")
		self.assertEqual([m["rera_number"] for m in listed["matches"]], ["P51800000101", "P51800000102"])
		self.assertEqual(listed["snapshots"], 0)

	def test_a_failed_search_records_its_kind_and_stores_nothing(self):
		self.project("P316 Heights", RERA_A)
		self.check(default="failed")
		row = self.row()
		self.assertEqual(
			(row.status, row.coverage, row.failure_kind), ("Failed", "Failed", "upstream_unavailable")
		)
		self.assertEqual(self.snapshots(), [])

	def test_a_changed_response_shape_stores_nothing_and_alerts_every_platform_admin(self):
		self.project("P316 Heights", RERA_A)
		before = frappe.db.count("App Notification", {"event": "Market data run failed"})
		self.check(default="shape_changed")
		row = self.row()
		self.assertEqual((row.status, row.failure_kind), ("Failed", "response_changed"))
		self.assertEqual(self.snapshots(), [])
		self.assertGreater(frappe.db.count("App Notification", {"event": "Market data run failed"}), before)

	def test_a_search_still_running_after_twenty_minutes_is_not_searched(self):
		self.project("P316 Heights", RERA_A)
		self.check(default="timeout")
		row = self.row()
		self.assertEqual((row.status, row.coverage), ("Timed out", "Not searched"))
		self.assertEqual(self.snapshots(), [])

	def test_an_otp_is_recorded_for_a_person_and_never_answered(self):
		row = frappe._dict(status="", coverage="", follow_up="", finished_at=None)
		got = rera.record_answer(row, {"status": "awaiting_otp"}, None)
		self.assertEqual((got, row.status, row.follow_up), ("Awaiting OTP", "Awaiting OTP", "Manual look"))

	def test_parse_result_refuses_each_unknown_shape(self):
		for result in (
			None,
			{"found": "yes"},
			{"found": True, "project": {}},
			{"found": True, "project": {}, "documents": [{"filename": 1}]},
			{
				"found": True,
				"project": {},
				"documents": [],
				"inventory": {"sold_units": "x", "booked_units": 1},
			},
			{"found": True, "project": {}, "documents": [], "inventory": {"sold_units": 1}},
			{"found": False, "matches": [{"rera_number": 1}]},
		):
			with self.subTest(result=result), self.assertRaises(rera.ShapeChanged):
				rera.parse_result({"result": result}, {})
		with self.assertRaises(rera.ShapeChanged):
			rera.parse_result(
				{"result": {"found": False}, "params": {"other": 1}}, {"search_type": "rera_check"}
			)


class TestSnapshots(Case):
	"""SOS-P3-16: two runs with new disclosures make two dated snapshots, an unchanged disclosure makes none, and
	a snapshot cannot be edited or deleted."""

	def test_two_runs_make_two_dated_snapshots_in_order(self):
		self.project("P316 Heights", RERA_A)
		self.check(day=DAY1, default="disclosure")
		self.check(day=DAY2, default="disclosure_newer")
		first, second = self.snapshots()
		self.assertEqual((first.snapshot_date.isoformat(), second.snapshot_date.isoformat()), (DAY1, DAY2))
		self.assertEqual((first.sold_units, second.sold_units), (70, 78))
		self.assertEqual((first.booked_units, second.booked_units), (10, 9))
		listed = api.list_project_snapshots(self.projects[RERA_A])
		self.assertEqual([s["sold_units"] for s in listed], [70, 78])
		check = self.item(RERA_A)
		self.assertEqual((check["snapshots"], check["sold_units"], check["booked_units"]), (2, 78, 9))

	def test_an_unchanged_disclosure_makes_no_new_snapshot_and_records_that_nothing_changed(self):
		self.project("P316 Heights", RERA_A)
		self.check(day=DAY1)
		(only,) = self.snapshots()
		files_before = frappe.db.count("File", {"attached_to_doctype": SNAPSHOT})
		transport, _sent = self.check(day=DAY2)
		self.assertEqual(self.row().check_outcome, "No new disclosure")
		self.assertEqual([s.name for s in self.snapshots()], [only.name])
		self.assertEqual(frappe.db.count("File", {"attached_to_doctype": SNAPSHOT}), files_before)
		# It fetched no document: nothing was stored, so nothing was downloaded.
		self.assertFalse([c for c in transport.calls if "/documents/" in c["path"]])
		self.assertEqual(frappe.db.count(SEARCH, {"search_type": rera.SEARCH_TYPE}), 2)

	def test_the_same_day_is_never_paid_for_twice(self):
		self.project("P316 Heights", RERA_A)
		self.check(day=DAY1)
		spent = runs.month_spend()
		with patch.object(rera, "projects_to_check", return_value=(self.listing(), [])):
			got = rera.estimate_run(salt=DAY1)
		self.assertEqual((got["new_searches"], got["credits"]), (0, 0))
		self.assertEqual(runs.month_spend(), spent)

	def test_a_snapshot_cannot_be_edited_or_deleted(self):
		self.project("P316 Heights", RERA_A)
		self.check()
		(snap,) = self.snapshots()
		doc = frappe.get_doc(SNAPSHOT, snap.name)
		doc.sold_units = 999
		doc.flags.ignore_permissions = True
		with self.assertRaises(frappe.ValidationError):
			doc.save()
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc(SNAPSHOT, snap.name, force=True, ignore_permissions=True)
		self.assertEqual(frappe.db.get_value(SNAPSHOT, snap.name, "sold_units"), 70)
		# Not even the Platform Admin has write or delete on the DocType.
		perms = {p.role: p for p in frappe.get_meta(SNAPSHOT).permissions}
		self.assertFalse(perms["SellOS Platform Admin"].write)
		self.assertFalse(perms["SellOS Platform Admin"].delete)
		self.assertTrue(perms["SellOS Platform Admin"].read)

	def test_the_snapshot_holds_no_party_name(self):
		self.project("P316 Heights", RERA_A)
		self.check()
		text = json.dumps(
			{"snapshots": self.snapshots(), "listed": api.list_rera_checks()}, default=str
		).lower()
		for word in ("buyer", "seller", "promoter", "phone"):
			self.assertNotIn(word, text)


class TestSchedule(Case):
	"""SOS-P3-16: the schedule is Off by default, runs when due, and spends nothing the settings do not allow."""

	def test_the_schedule_is_off_by_default_and_only_the_known_values_are_saved(self):
		self.assertEqual(frappe.get_meta("Market Data Settings").get_field("rera_schedule").default, "Off")
		self.assertEqual(runs.state()["rera_schedule"], "Off")
		for value in ("Daily", "Weekly", "Monthly", "Off"):
			self.assertEqual(runs.save_settings(rera_schedule=value)["rera_schedule"], value)
		with self.assertRaises(frappe.ValidationError):
			runs.save_settings(rera_schedule="Hourly")
		self.assertEqual(api.save_market_data_settings(rera_schedule="Weekly")["rera_schedule"], "Weekly")

	def test_when_a_run_is_due(self):
		self.assertFalse(rera.is_due("Off", None))
		self.assertTrue(rera.is_due("Daily", None, on=DAY1))
		self.assertFalse(rera.is_due("Daily", "2026-12-01 09:00:00", on=DAY1))
		self.assertTrue(rera.is_due("Daily", "2026-12-01 09:00:00", on="2026-12-02"))
		self.assertFalse(rera.is_due("Weekly", "2026-12-01 09:00:00", on="2026-12-07"))
		self.assertTrue(rera.is_due("Weekly", "2026-12-01 09:00:00", on=DAY2))
		self.assertFalse(rera.is_due("Monthly", "2026-12-01 09:00:00", on="2026-12-31"))
		self.assertTrue(rera.is_due("Monthly", "2026-12-01 09:00:00", on="2027-01-01"))

	def test_an_off_schedule_runs_nothing_and_a_due_one_runs_within_the_budget(self):
		self.project("P316 Heights", RERA_A)
		transport = ReraTransport()
		with (
			patch.object(rera, "is_control_site", return_value=True),
			patch.object(rera, "projects_to_check", return_value=(self.listing(), [])),
			patch.object(rera, "_today", return_value=DAY1),
			patch.object(client, "default_transport", return_value=transport),
		):
			runs.save_settings(rera_schedule="Off")
			self.assertIsNone(rera.run_scheduled(transport))
			self.assertEqual(frappe.db.count(SEARCH, {"search_type": rera.SEARCH_TYPE}), 0)
			runs.save_settings(rera_schedule="Weekly")
			sent = rera.run_scheduled(transport)
			self.assertEqual((sent["submitted"], sent["credits"]), (1, 30))
			# Not due again the same day.
			self.assertIsNone(rera.run_scheduled(transport))
		self.assertEqual(self.row().status, "Completed")
		self.assertEqual(len(self.snapshots()), 1)
		self.assertIn("1 check(s) submitted", runs.state()["rera_last_result"])
		self.assertTrue(runs.state()["rera_last_run"])

	def test_the_standing_approval_stops_at_the_per_run_cap_and_the_budget(self):
		self.project("P316 Heights", RERA_A)
		self.project("P316 Towers", RERA_B)
		runs.save_settings(per_run_cap=30)
		transport = ReraTransport()
		with (
			patch.object(rera, "projects_to_check", return_value=(self.listing(), [])),
			patch.object(rera, "_today", return_value=DAY1),
		):
			sent = rera.run_now(transport)
			self.assertEqual(sent["submitted"], 0)
			self.assertIn("per run cap", sent["refused"])
			self.assertTrue(runs.state()["rera_last_result"].startswith("Refused"))
			runs.save_settings(per_run_cap=1000, monthly_budget=1)
			self.assertEqual(rera.run_now(transport)["submitted"], 0)
		self.assertEqual(frappe.db.count(SEARCH, {"search_type": rera.SEARCH_TYPE}), 0)
		self.assertEqual(transport.calls, [])

	def test_a_manual_run_needs_the_confirmed_estimate(self):
		self.project("P316 Heights", RERA_A)
		with self.assertRaises(frappe.ValidationError):
			self.check(confirmed=False)
		self.assertEqual(frappe.db.count(SEARCH, {"search_type": rera.SEARCH_TYPE}), 0)

	def test_a_scheduled_run_with_no_key_is_refused_and_recorded(self):
		self.project("P316 Heights", RERA_A)
		frappe.db.delete("__Auth", {"doctype": "Market Data Settings", "fieldname": "legiscore_api_key"})
		with (
			patch.object(rera, "projects_to_check", return_value=(self.listing(), [])),
			patch.object(rera, "_today", return_value=DAY1),
		):
			sent = rera.run_now(ReraTransport())
		self.assertEqual(sent["submitted"], 0)
		self.assertTrue(runs.state()["rera_last_result"].startswith("Refused"))

	def test_the_scheduler_runs_it_hourly_and_only_on_the_control_site(self):
		from sellos import hooks

		self.assertIn("sellos.intel.legiscore.rera.run_scheduled", hooks.scheduler_events["hourly"])
		with patch.object(rera, "is_control_site", return_value=False):
			self.assertIsNone(rera.run_scheduled())


class TestNoBypassAndNoLeak(Case):
	"""SOS-P3-16: nothing here reaches the matcher or a published view, and nothing solves a captcha."""

	def test_nothing_unapproved_reaches_the_matcher_or_a_published_view(self):
		self.project("P316 Heights", RERA_A)
		self.check()
		self.assertEqual(len(self.snapshots()), 1)
		# The snapshot has no approval of its own: approval is SOS-P3-17's review queue.
		fields = {f.fieldname for f in frappe.get_meta(SNAPSHOT).fields}
		self.assertFalse({"approved", "review_status", "approved_by"} & fields)
		root = Path(sellos.__file__).resolve().parent
		allowed = {"rera.py", "test_p3_16_rera.py", "project_inventory_snapshot.py", "ui_fixtures.py"}
		readers = []
		for path in root.rglob("*.py"):
			if path.name in allowed or "__pycache__" in path.parts:
				continue
			text = path.read_text(encoding="utf-8")
			if SNAPSHOT in text or "legiscore.rera" in text or "list_project_snapshots" in text:
				readers.append(str(path.relative_to(root)))
		# Only the panel's API, the hooks and the permission matrix and its test name it; no matcher, no valuation,
		# no comparables, no market profile, no company site view.
		for path in readers:
			self.assertTrue(
				path.endswith(("api.py", "hooks.py", "matrix.py", "permissions.py")) or "test_" in path,
				path,
			)
		for module in ("matcher.py", "match_store.py", "comparables.py", "valuation.py", "rates.py"):
			text = (root / "intel" / module).read_text(encoding="utf-8")
			self.assertNotIn(SNAPSHOT, text)
			self.assertNotIn("legiscore.rera", text)

	def test_no_captcha_and_no_access_control_bypass_in_the_adapter(self):
		text = Path(rera.__file__).read_text(encoding="utf-8").lower()
		code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(("#", '"', "*")))
		for word in ("solve", "bypass(", "2captcha", "anticaptcha", "otp_code", "submit_otp"):
			self.assertNotIn(word, code)

	def test_the_key_never_appears_in_a_record(self):
		self.project("P316 Heights", RERA_A)
		self.check(default="failed")
		everything = json.dumps(
			{
				"searches": frappe.get_all(SEARCH, fields=["*"]),
				"listed": api.list_rera_checks(),
				"state": runs.state(),
			},
			default=str,
		)
		self.assertNotIn(FAKE_KEY, everything)


class TestApi(Case):
	"""SOS-P3-16: the methods are declared for the Platform Admin only and in the permission matrix."""

	def test_every_method_is_declared_for_the_platform_admin_only_and_in_the_matrix(self):
		for name in ("list_rera_checks", "list_project_snapshots", "save_market_data_settings"):
			path = f"sellos.intel.legiscore.api.{name}"
			self.assertEqual(MATRIX[path], frozenset({PLATFORM_ADMIN}))
			self.assertEqual(allowed_roles(path), frozenset({PLATFORM_ADMIN}))

	def test_the_panel_lists_a_project_with_two_dated_snapshots(self):
		self.project("P316 Heights", RERA_A)
		self.check(day=DAY1)
		self.check(day=DAY2, default="disclosure_newer")
		item = self.item(RERA_A)
		self.assertEqual(item["snapshots"], 2)
		self.assertEqual(item["snapshot_dates"], [DAY1, DAY2])
		self.assertEqual(item["outcome"], "New snapshot")


class TestFixtureRun(Case):
	"""SOS-P3-16: the browser spec's fixture run leaves a project with two dated snapshots, the schedule Off and no key."""

	def test_the_fixture_run_for_the_browser_spec(self):
		from sellos.tests import ui_fixtures

		self.addCleanup(ui_fixtures.remove_rera_fixture)
		ui_fixtures.use_rera_fixture()
		item = next(
			c for c in api.list_rera_checks() if c["project_name"] == ui_fixtures.RERA_FIXTURE_PROJECT
		)
		self.assertEqual(item["snapshots"], 2)
		self.assertEqual((item["sold_units"], item["booked_units"]), (78, 9))
		self.assertFalse(runs.state()["key_set"])
		self.assertEqual(runs.state()["rera_schedule"], "Off")
