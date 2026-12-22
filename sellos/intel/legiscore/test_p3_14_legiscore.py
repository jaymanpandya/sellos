"""SOS-P3-14: the market data source panel and the LegiScore client. A fake transport answers from the saved
responses; no test calls LegiScore. The key is a fake one."""

import json
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from sellos.access.matrix import MATRIX
from sellos.access.registry import allowed_roles
from sellos.access.roles import PLATFORM_ADMIN
from sellos.intel.legiscore import api, client, runs
from sellos.testing.users import TEST_USERS

FAKE_KEY = "fake-legiscore-key-Zq93xk7M"
SEARCH_A = {"district": "Pune", "village": "Wakad", "survey_number": "11"}
SEARCH_B = {"district": "Pune", "village": "Baner", "survey_number": "12"}
SETTINGS = "Market Data Settings"
SEARCH = "Market Search"
METHODS = (
	"get_market_data_panel",
	"save_market_data_settings",
	"refresh_market_credits",
	"lookup_market_place",
	"estimate_market_run",
	"start_market_run",
)


class FakeClock:
	def __init__(self):
		self.now = 0.0
		self.sleeps = []

	def clock(self):
		return self.now

	def sleep(self, seconds):
		self.sleeps.append(seconds)
		self.now += seconds


class Case(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user(TEST_USERS["platform_admin"]["email"])
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.db.delete(SEARCH)
		runs.save_settings(api_key=FAKE_KEY, monthly_budget=100, per_run_cap=10, credits_per_search=4)

	def run_with(self, searches, confirmed=None, transport=None, **kwargs):
		return runs.start_run(searches, confirmed, transport=transport or client.FixtureTransport(), **kwargs)


class TestKeyAndBalance(Case):
	"""SOS-P3-14: the key is encrypted and masked, and the balance is read with the time it was read."""

	def test_the_key_is_stored_encrypted_and_shown_only_as_its_last_four_characters(self):
		state = runs.state()
		self.assertTrue(state["key_set"])
		self.assertEqual(state["key_masked"], "*" * 8 + FAKE_KEY[-4:])
		self.assertNotIn(FAKE_KEY, json.dumps(state))
		stored = frappe.db.sql(
			"select value from tabSingles where doctype=%s and field='legiscore_api_key'", SETTINGS
		)
		self.assertNotIn(FAKE_KEY, json.dumps(stored))
		self.assertEqual(runs.api_key(), FAKE_KEY)
		self.assertEqual(frappe.get_meta(SETTINGS).get_field("legiscore_api_key").fieldtype, "Password")

	def test_every_answer_masks_the_key_and_a_blank_key_keeps_the_saved_one(self):
		answers = [
			api.get_market_data_panel(),
			api.save_market_data_settings(monthly_budget=90),
			api.estimate_market_run(searches=[SEARCH_A]),
		]
		for answer in answers:
			self.assertNotIn(FAKE_KEY, json.dumps(answer, default=str))
		self.assertEqual(runs.api_key(), FAKE_KEY)
		self.assertEqual(runs.state()["monthly_budget"], 90)

	def test_the_key_never_reaches_a_log_an_error_a_fixture_or_a_file(self):
		failing = client.FixtureTransport(credits="error_unauthorized")
		with self.assertRaises(frappe.ValidationError) as caught:
			runs.read_balance(failing)
		self.assertNotIn(FAKE_KEY, str(caught.exception))
		echo = type(
			"Echo", (), {"request": lambda s, *a, **k: (401, {"error": {"message": f"bad {FAKE_KEY}"}})}
		)()
		with self.assertRaises(frappe.ValidationError) as echoed:
			runs.read_balance(echo)
		self.assertNotIn(FAKE_KEY, str(echoed.exception))
		self.assertEqual(client.scrub(f"Bearer {FAKE_KEY}", FAKE_KEY), "Bearer ***")
		for row in frappe.get_all("Error Log", fields=["error", "method"], limit=50):
			self.assertNotIn(FAKE_KEY, f"{row.error}{row.method}")
		for path in client.FIXTURES.glob("*.json"):
			self.assertNotIn(FAKE_KEY, path.read_text(encoding="utf-8"))
		for path in Path(client.__file__).parent.glob("*.py"):
			if path.name.startswith("test_"):
				continue
			self.assertNotIn(FAKE_KEY, path.read_text(encoding="utf-8"))

	def test_the_balance_is_read_with_the_time_it_was_read(self):
		self.assertIsNone(runs.state()["balance"])
		fake = client.FixtureTransport()
		state = runs.read_balance(fake)
		self.assertEqual((state["balance"], state["spendable"]), (480, 450))
		self.assertTrue(state["balance_read_at"])
		call = fake.calls[0]
		self.assertEqual((call["method"], call["path"]), ("GET", "/search/credits"))
		self.assertEqual(call["headers"]["Authorization"], f"Bearer {FAKE_KEY}")

	def test_a_bad_setting_is_refused(self):
		for values in ({"monthly_budget": -1}, {"per_run_cap": "x"}, {"api_key": "short"}):
			with self.subTest(values=values), self.assertRaises(frappe.ValidationError):
				runs.save_settings(**values)

	def test_the_real_transport_is_refused_under_the_test_runner(self):
		with patch.object(client.requests, "request") as called:
			with self.assertRaises(client.LegiScoreError):
				client.RequestsTransport().request("GET", "/search/credits", {})
		called.assert_not_called()
		self.assertIsInstance(client.default_transport(), client.RequestsTransport)


class TestBudgetAndConfirmation(Case):
	"""SOS-P3-14: the cap and the budget refuse before anything is submitted, and nothing is spent unconfirmed."""

	def test_a_run_over_the_per_run_cap_is_refused_before_anything_is_submitted(self):
		fake = client.FixtureTransport()
		many = [{"district": "Pune", "survey_number": str(n)} for n in range(3)]  # 3 x 4 = 12 > 10
		self.assertTrue(runs.estimate(many)["refused"])
		with self.assertRaises(frappe.ValidationError) as caught:
			self.run_with(many, 12, fake)
		self.assertIn("per run cap of 10", str(caught.exception))
		self.assertEqual(fake.calls, [])
		self.assertEqual(frappe.db.count(SEARCH), 0)

	def test_a_run_over_the_monthly_budget_is_refused_before_anything_is_submitted(self):
		runs.save_settings(monthly_budget=6)
		fake = client.FixtureTransport()
		with self.assertRaises(frappe.ValidationError) as caught:
			self.run_with([SEARCH_A, SEARCH_B], 8, fake)
		self.assertIn("monthly budget of 6", str(caught.exception))
		self.assertEqual(fake.calls, [])
		self.assertEqual(frappe.db.count(SEARCH), 0)

	def test_the_month_spend_counts_toward_the_budget(self):
		runs.save_settings(monthly_budget=10)
		self.run_with([SEARCH_A], 4)
		self.assertEqual(runs.state()["month_spend"], 4)
		self.assertFalse(runs.estimate([SEARCH_B])["refused"])
		self.run_with([SEARCH_B], 4)
		with self.assertRaises(frappe.ValidationError):
			self.run_with([{"district": "Nashik"}], 4)

	def test_estimate_without_a_key_says_to_save_the_key_and_shows_no_spend(self):
		"""F29: the key is checked at Estimate, not only at Spend."""
		frappe.db.delete("__Auth", {"doctype": SETTINGS, "fieldname": "legiscore_api_key"})
		for estimate in (runs.estimate, api.estimate_market_run.__wrapped__):
			with self.subTest(estimate=estimate.__name__), self.assertRaises(frappe.ValidationError) as caught:
				estimate([SEARCH_A])
			self.assertIn("Save the LegiScore API key first.", str(caught.exception))

	def test_a_budget_or_cap_of_zero_allows_nothing(self):
		runs.save_settings(monthly_budget=0)
		self.assertTrue(runs.estimate([SEARCH_A])["refused"])
		runs.save_settings(monthly_budget=100, per_run_cap=0)
		self.assertTrue(runs.estimate([SEARCH_A])["refused"])

	def test_nothing_is_spent_without_confirmation(self):
		fake = client.FixtureTransport()
		self.assertEqual(runs.estimate([SEARCH_A])["credits"], 4)
		for wrong in (None, 0, 3):
			with self.subTest(confirmed=wrong), self.assertRaises(frappe.ValidationError):
				self.run_with([SEARCH_A], wrong, fake)
		self.assertEqual(fake.calls, [])
		self.assertEqual(frappe.db.count(SEARCH), 0)
		done = self.run_with([SEARCH_A], 4, fake)
		self.assertEqual((done["submitted"], done["credits"]), (1, 4))
		self.assertEqual(len(fake.calls), 1)

	def test_a_search_already_made_is_not_paid_for_again(self):
		self.run_with([SEARCH_A], 4)
		got = runs.estimate([SEARCH_A, SEARCH_B])
		self.assertEqual((got["credits"], got["already_made"]), (4, 1))

	def test_a_scheduled_run_uses_the_same_budget_and_cap(self):
		runs.save_settings(monthly_budget=3)
		fake = client.FixtureTransport()
		got = runs.scheduled_run([SEARCH_A], transport=fake)
		self.assertEqual((got["submitted"], got["credits"]), (0, 0))
		self.assertIn("monthly budget", got["refused"])
		self.assertEqual(fake.calls, [])
		runs.save_settings(monthly_budget=100)
		got = runs.scheduled_run([SEARCH_A], transport=fake)
		self.assertEqual((got["submitted"], got["credits"]), (1, 4))


class TestClient(Case):
	"""SOS-P3-14: the headers, the polling, the timeout and the lookups."""

	def test_the_idempotency_key_is_sent_and_is_the_same_for_the_same_search(self):
		first, second = client.FixtureTransport(), client.FixtureTransport()
		api_one = client.LegiScoreClient(FAKE_KEY, first)
		api_two = client.LegiScoreClient(FAKE_KEY, second)
		api_one.submit(SEARCH_A)
		api_two.submit(dict(reversed(list(SEARCH_A.items()))))
		api_one.submit(SEARCH_B)
		keys = [c["headers"]["Idempotency-Key"] for c in (*first.calls, *second.calls)]
		self.assertEqual(keys[0], keys[2])
		self.assertNotEqual(keys[0], keys[1])
		for key in keys:
			self.assertRegex(key, r"^[\x21-\x7e]{1,255}$")
		self.assertEqual(first.calls[0]["headers"]["Authorization"], f"Bearer {FAKE_KEY}")
		self.assertEqual((first.calls[0]["method"], first.calls[0]["path"]), ("POST", "/search"))

	def test_no_callback_is_sent(self):
		fake = client.FixtureTransport()
		client.LegiScoreClient(FAKE_KEY, fake).submit({**SEARCH_A, "callback_url": "https://example.com/x"})
		self.assertNotIn("callback_url", json.dumps(fake.calls))

	def test_polling_waits_five_to_ten_seconds_and_stops_when_the_search_completes(self):
		fake = client.FixtureTransport(searches=("search_running", "search_running", "search_completed"))
		timer = FakeClock()
		got = client.LegiScoreClient(FAKE_KEY, fake, timer.sleep, timer.clock).poll("srch_fixture_0001")
		self.assertEqual(got["status"], "completed")
		self.assertEqual(len(timer.sleeps), 2)
		for seconds in timer.sleeps:
			self.assertTrue(5 <= seconds <= 10)

	def test_polling_stops_at_twenty_minutes_and_marks_the_search_timed_out(self):
		self.run_with([SEARCH_A], 4)
		fake = client.FixtureTransport(searches=("search_running",))
		timer = FakeClock()
		got = runs.poll_pending(fake, timer.sleep, timer.clock)
		self.assertEqual(got, {"completed": 0, "failed": 0, "timed_out": 1})
		self.assertGreaterEqual(timer.now, 20 * 60)
		self.assertLess(timer.now, 20 * 60 + 10)
		row = frappe.get_all(SEARCH, fields=["status", "result"])[0]
		self.assertEqual(row.status, "Timed out")
		self.assertFalse(row.result)

	def test_a_timed_out_search_is_polled_again_on_the_next_run(self):
		self.run_with([SEARCH_A], 4)
		timer = FakeClock()
		runs.poll_pending(client.FixtureTransport(searches=("search_running",)), timer.sleep, timer.clock)
		again = runs.poll_pending(
			client.FixtureTransport(searches=("search_completed",)), FakeClock().sleep, FakeClock().clock
		)
		self.assertEqual(again["completed"], 1)
		row = frappe.get_all(SEARCH, fields=["status", "result"])[0]
		self.assertEqual(row.status, "Completed")
		self.assertEqual(json.loads(row.result), {"records": 3})

	def test_a_failed_search_is_recorded_as_failed(self):
		self.run_with([SEARCH_A], 4)
		runs.poll_pending(
			client.FixtureTransport(searches=("search_failed",)), FakeClock().sleep, FakeClock().clock
		)
		self.assertEqual(frappe.get_all(SEARCH, pluck="status"), ["Failed"])

	def test_a_place_is_resolved_by_name_never_enumerated(self):
		fake = client.FixtureTransport()
		api_client = client.LegiScoreClient(FAKE_KEY, fake)
		self.assertEqual(api_client.resolve("district", "Pune")["id"], "d-27")
		self.assertEqual(
			(fake.calls[0]["path"], fake.calls[0]["params"]["limit"]), ("/search/lookups", client.LOOKUP_MAX)
		)
		with self.assertRaises(client.LegiScoreError):
			api_client.lookup("district", "P")
		with self.assertRaises(client.LegiScoreError):
			api_client.lookup("district", "")
		self.assertEqual(len(fake.calls), 1)

	def test_an_ambiguous_name_asks_the_platform_admin_to_choose(self):
		got = runs.resolve_place("tahsil", "Haveli", transport=client.FixtureTransport())
		self.assertIsNone(got["place"])
		self.assertEqual([m["id"] for m in got["matches"]], ["t-1", "t-2"])
		self.assertTrue(
			runs.lookup_place("tahsil", "Haveli", transport=client.FixtureTransport())["ambiguous"]
		)


class TestPermissions(Case):
	"""SOS-P3-14: only the Platform Admin may call the panel's methods, and each is declared and in the matrix."""

	def test_every_method_is_declared_for_the_platform_admin_only_and_in_the_matrix(self):
		for name in METHODS:
			path = f"sellos.intel.legiscore.api.{name}"
			with self.subTest(method=name):
				self.assertEqual(allowed_roles(path), frozenset({PLATFORM_ADMIN}))
				self.assertEqual(MATRIX[path], frozenset({PLATFORM_ADMIN}))

	def test_every_other_role_is_refused_and_sees_no_key(self):
		for key, user in TEST_USERS.items():
			if key == "platform_admin":
				continue
			frappe.set_user(user["email"])
			for name in METHODS:
				with self.subTest(role=key, method=name), self.assertRaises(frappe.PermissionError):
					getattr(api, name)()
		frappe.set_user(TEST_USERS["platform_admin"]["email"])
		self.assertTrue(api.get_market_data_panel()["key_set"])

	def test_the_doctypes_grant_only_the_platform_admin(self):
		for doctype in (SETTINGS, SEARCH):
			self.assertEqual({p.role for p in frappe.get_meta(doctype).permissions}, {PLATFORM_ADMIN})
