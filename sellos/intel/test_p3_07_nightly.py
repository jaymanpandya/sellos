"""SOS-P3-07: the nightly jobs. Rates per square foot, rolling 3, 6 and 12 month trends and building
statistics are recomputed by hand from a known sample and compared; the run is repeatable, timed against its
2 hour window, and a failure alerts the Platform Admin."""

import uuid
from datetime import date
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils import now_datetime

from sellos.access.roles import ensure_roles
from sellos.intel import nightly, normalise_store, rates, rates_store, raw_store
from sellos.intel.test_p3_01_source_adapter import record
from sellos.testing.users import TEST_USERS, create_test_users

AS_OF = date(2026, 12, 1)
# Rate per square foot, by sale date. Worked by hand:
#   3 months  (2026-09-01, 2026-12-01]: 10000, 12000        median 11000, mean 11000, min 10000, max 12000
#             previous (2026-06-01, 2026-09-01]: 10000       median 10000, trend +10.00 %
#   6 months  (2026-06-01, 2026-12-01]: 10000, 12000, 10000  median 10000, mean 10666.67
#             previous (2025-12-01, 2026-06-01]: 9000, 8000  median 8500, trend (10000-8500)/8500 = +17.65 %
#   12 months (2025-12-01, 2026-12-01]: the five above       median 10000, mean 9800, min 8000, max 12000
#             previous (2024-12-01, 2025-12-01]: 7000        median 7000, trend (10000-7000)/7000 = +42.86 %
#   All       six sales: 7000 8000 9000 10000 10000 12000    median 9500, mean 9333.33
SALES = [
	(date(2026, 11, 15), 10000.0),
	(date(2026, 10, 10), 12000.0),
	(date(2026, 8, 20), 10000.0),
	(date(2026, 5, 5), 9000.0),
	(date(2026, 2, 2), 8000.0),
	(date(2025, 6, 1), 7000.0),
]


class TestRates(UnitTestCase):
	"""SOS-P3-07: the pure maths, recomputed by hand."""

	def test_rate_per_square_foot(self):
		self.assertEqual(rates.rate_per_sqft(12500000, 850), 14705.88)
		self.assertEqual(rates.rate_per_sqft("10000000", "1000"), 10000.0)
		for price, area in ((0, 850), (12500000, 0), (None, 850), (12500000, None), ("x", 1), (-5, 10)):
			self.assertIsNone(rates.rate_per_sqft(price, area), (price, area))

	def test_the_three_windows_and_their_trends(self):
		got = rates.building_stats(SALES, AS_OF)
		three, six, twelve = got["3"], got["6"], got["12"]
		self.assertEqual(
			(
				three["sale_count"],
				three["median_rate"],
				three["mean_rate"],
				three["min_rate"],
				three["max_rate"],
			),
			(2, 11000.0, 11000.0, 10000.0, 12000.0),
		)
		self.assertEqual(
			(three["prior_median_rate"], three["trend_pct"], three["has_trend"]), (10000.0, 10.0, 1)
		)
		self.assertEqual((six["sale_count"], six["median_rate"], six["mean_rate"]), (3, 10000.0, 10666.67))
		self.assertEqual(
			(six["prior_median_rate"], six["prior_sale_count"], six["trend_pct"]), (8500.0, 2, 17.65)
		)
		self.assertEqual(
			(
				twelve["sale_count"],
				twelve["median_rate"],
				twelve["mean_rate"],
				twelve["min_rate"],
				twelve["max_rate"],
			),
			(5, 10000.0, 9800.0, 8000.0, 12000.0),
		)
		self.assertEqual((twelve["prior_median_rate"], twelve["trend_pct"]), (7000.0, 42.86))

	def test_building_statistics_over_every_sale(self):
		everything = rates.building_stats(SALES, AS_OF)["All"]
		self.assertEqual(
			(everything["sale_count"], everything["median_rate"], everything["mean_rate"]),
			(6, 9500.0, 9333.33),
		)
		self.assertEqual((everything["min_rate"], everything["max_rate"]), (7000.0, 12000.0))
		self.assertEqual(everything["latest_sale"], date(2026, 11, 15))

	def test_a_window_starts_after_its_first_day_and_includes_the_last(self):
		sales = [(date(2026, 9, 1), 5000.0), (date(2026, 12, 1), 6000.0), (date(2026, 12, 2), 99999.0)]
		got = rates.window_stats(sales, 3, AS_OF)
		self.assertEqual((got["sale_count"], got["median_rate"]), (1, 6000.0))
		self.assertEqual(
			(got["prior_sale_count"], got["prior_median_rate"], got["trend_pct"]), (1, 5000.0, 20.0)
		)
		self.assertEqual(
			rates.building_stats(sales, AS_OF)["All"]["sale_count"], 2
		)  # the later sale is not yet

	def test_no_sale_gives_zeros_and_no_trend(self):
		got = rates.building_stats([], AS_OF)
		for window in ("3", "6", "12", "All"):
			self.assertEqual(
				(got[window]["sale_count"], got[window]["median_rate"], got[window]["has_trend"]), (0, 0.0, 0)
			)
		only_now = rates.window_stats([(date(2026, 11, 1), 100.0)], 3, AS_OF)
		self.assertEqual((only_now["has_trend"], only_now["trend_pct"]), (0, 0.0))


class NightlyCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_roles()
		create_test_users()

	def setUp(self):
		frappe.set_user("Administrator")
		self.tag = uuid.uuid4().hex[:8]
		self.runs = []
		self.record_ids = []
		self.addCleanup(self._cleanup)
		self.source = (
			frappe.get_doc(
				{
					"doctype": "Market Source",
					"source_name": f"t{self.tag}",
					"adapter": "File",
					"file_name": "x.csv",
					"frequency": "Daily",
					"enabled": 1,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
		self.building = (
			frappe.get_doc(
				{"doctype": "Platform Building", "building_name": f"Rate {self.tag}", "source": "Test"}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def _cleanup(self):
		frappe.set_user("Administrator")
		names = frappe.get_all("Normalised Transaction", filters={"source": self.source}, pluck="name")
		for doctype in ("Transaction Rate", "Transaction Match", "Outlier Flag"):
			key = "raw_transaction"
			frappe.db.delete(doctype, {key: ["in", names]})
		frappe.db.delete("Building Rate Stat", {"platform_building": self.building})
		frappe.db.delete("Market Job Run", {"name": ["in", self.runs]})
		frappe.db.delete(
			"App Notification",
			{"event": nightly.MARKET_JOB_FAILED, "dedupe_key": ["like", "market-job-failed:%"]},
		)
		for doctype in ("Normalised Transaction", normalise_store.REVIEW, normalise_store.RAW):
			frappe.db.delete(doctype, {"source": self.source})
		frappe.db.delete("Market Source", {"name": self.source})
		frappe.db.delete("Platform Building", {"name": self.building})

	def seed(self, n, sale_date, rate, matched="yes", flagged=0, area=1000):
		"""A normalised record at `rate` rupees per sq ft, as matched and checked as asked."""
		row = record(
			n,
			source_record_id=f"{self.tag}-{n}",
			registration_date=sale_date.isoformat(),
			area_sqft=str(area),
			consideration_amount=str(int(rate * area)),
			market_value=str(int(rate * area)),
		)
		self.record_ids.append(row["source_record_id"])
		raw_store.store(self.source, [(row, row)])
		normalise_store.normalise_pending(self.source)
		name = frappe.db.get_value("Normalised Transaction", {"source_record_id": row["source_record_id"]})
		now = now_datetime()
		if matched:
			frappe.get_doc(
				{
					"doctype": "Transaction Match",
					"raw_transaction": name,
					"status": "Matched" if matched == "yes" else "Review",
					"platform_building": self.building,
					"confidence": 1.0,
					"matcher_version": "t",
					"matched_at": now,
				}
			).insert(ignore_permissions=True)
		if flagged is not None:
			frappe.get_doc(
				{
					"doctype": "Outlier Flag",
					"raw_transaction": name,
					"flagged": flagged,
					"rules_version": "t",
					"flagged_at": now,
				}
			).insert(ignore_permissions=True)
		return name

	def nightly(self, **kwargs):
		result = nightly.run_nightly(AS_OF, **kwargs)
		self.runs.append(result["run"])
		return result

	def stat(self, window):
		return frappe.db.get_value(
			"Building Rate Stat",
			{"platform_building": self.building, "window": window},
			[
				"sale_count",
				"median_rate",
				"mean_rate",
				"min_rate",
				"max_rate",
				"prior_median_rate",
				"trend_pct",
				"latest_sale",
			],
			as_dict=True,
		)


class TestNightlyFigures(NightlyCase):
	"""SOS-P3-07: the stored rates and statistics match the hand worked sample, and leave out what they must."""

	def seed_sample(self):
		return [self.seed(i, d, r) for i, (d, r) in enumerate(SALES, start=1)]

	def test_stored_figures_equal_the_hand_worked_sample(self):
		names = self.seed_sample()
		result = self.nightly()
		self.assertEqual(result["status"], "Succeeded", result)
		self.assertEqual(frappe.db.get_value("Transaction Rate", names[0], "rate_psf"), 10000.0)
		self.assertEqual(frappe.db.get_value("Transaction Rate", names[0], "included"), 1)
		self.assertEqual(
			tuple(self.stat("3").values()), (2, 11000.0, 11000.0, 10000.0, 12000.0, 10000.0, 10.0, None)
		)
		six = self.stat("6")
		self.assertEqual(
			(six.sale_count, six.median_rate, six.mean_rate, six.trend_pct), (3, 10000.0, 10666.67, 17.65)
		)
		twelve = self.stat("12")
		self.assertEqual((twelve.sale_count, twelve.median_rate, twelve.trend_pct), (5, 10000.0, 42.86))
		everything = self.stat("All")
		self.assertEqual(
			(
				everything.sale_count,
				everything.median_rate,
				everything.mean_rate,
				str(everything.latest_sale),
			),
			(6, 9500.0, 9333.33, "2026-11-15"),
		)

	def test_flagged_unmatched_in_review_and_unchecked_records_stay_out_with_a_reason(self):
		self.seed_sample()
		flagged = self.seed(10, date(2026, 11, 20), 50000.0, flagged=1)
		unmatched = self.seed(11, date(2026, 11, 21), 50000.0, matched=None)
		in_review = self.seed(12, date(2026, 11, 22), 50000.0, matched="review")
		unchecked = self.seed(13, date(2026, 11, 23), 50000.0, flagged=None)
		no_area = self.seed(14, date(2026, 11, 24), 50000.0)
		frappe.db.set_value("Normalised Transaction", no_area, "carpet_area_sqft", 0)
		self.nightly()
		why = {
			flagged: rates_store.FLAGGED,
			unmatched: rates_store.NOT_MATCHED,
			in_review: rates_store.NOT_MATCHED,
			unchecked: rates_store.NOT_CHECKED,
		}
		for name, reason in why.items():
			row = frappe.db.get_value(
				"Transaction Rate", name, ["included", "excluded_because"], as_dict=True
			)
			self.assertEqual((row.included, row.excluded_because), (0, reason), name)
		self.assertFalse(frappe.db.exists("Transaction Rate", no_area))
		self.assertEqual(self.stat("All").sale_count, 6)
		self.assertEqual(self.stat("3").median_rate, 11000.0)

	def test_a_second_run_changes_nothing(self):
		self.seed_sample()
		first = self.nightly()
		before = self.stat("12")
		second = self.nightly()
		self.assertEqual(self.stat("12"), before)
		self.assertEqual(second["rates_written"], 0)
		self.assertEqual(second["buildings"], first["buildings"])
		self.assertEqual(frappe.db.count("Building Rate Stat", {"platform_building": self.building}), 4)

	def test_a_changed_flag_is_picked_up_the_next_night(self):
		names = self.seed_sample()
		self.nightly()
		self.assertEqual(self.stat("All").sale_count, 6)
		frappe.db.set_value("Outlier Flag", names[0], "flagged", 1)
		self.nightly()
		self.assertEqual(self.stat("All").sale_count, 5)
		self.assertEqual(self.stat("3").median_rate, 12000.0)
		frappe.db.set_value("Outlier Flag", names[0], "flagged", 0)
		self.nightly()
		self.assertEqual(self.stat("All").sale_count, 6)

	def test_a_building_left_with_no_sale_goes_to_zero(self):
		names = self.seed_sample()
		self.nightly()
		for name in names:
			frappe.db.set_value("Outlier Flag", name, "flagged", 1)
		self.nightly()
		self.assertEqual((self.stat("All").sale_count, self.stat("All").median_rate), (0, 0.0))

	def test_nothing_is_deleted(self):
		names = self.seed_sample()
		self.nightly()
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("Transaction Rate", names[0], force=True, ignore_permissions=True)


class TestNightlyRun(NightlyCase):
	"""SOS-P3-07: the run is recorded, timed against its 2 hour window, and a failure raises an alert."""

	def admin_alerts(self):
		return frappe.get_all(
			"App Notification",
			filters={
				"recipient": TEST_USERS["platform_admin"]["email"],
				"event": nightly.MARKET_JOB_FAILED,
			},
			pluck="message",
		)

	def test_a_run_is_recorded_with_its_times_and_counts(self):
		self.seed(1, date(2026, 11, 15), 10000.0)
		result = self.nightly()
		run = frappe.get_doc("Market Job Run", result["run"])
		self.assertEqual((run.status, run.job, str(run.as_of)), ("Succeeded", nightly.JOB, "2026-12-01"))
		self.assertTrue(run.started_at and run.finished_at)
		self.assertGreaterEqual(run.records_considered, 1)
		self.assertGreaterEqual(run.stats_written, 4)
		self.assertLess(run.seconds, nightly.WINDOW_SECONDS)
		self.assertFalse(run.error)

	def test_the_window_is_two_hours_and_the_job_is_scheduled_daily(self):
		self.assertEqual(nightly.WINDOW_SECONDS, 7200)
		self.assertIn("sellos.intel.nightly.run_scheduled", frappe.get_hooks("scheduler_events")["daily"])

	def test_a_run_over_the_window_fails_and_alerts(self):
		self.seed(1, date(2026, 11, 15), 10000.0)
		before = len(self.admin_alerts())
		result = self.nightly(window_seconds=-1)
		self.assertEqual(result["status"], "Failed")
		self.assertIn("2 hour", result["error"])
		self.assertEqual(len(self.admin_alerts()), before + 1)

	def test_an_error_fails_the_run_and_alerts_once_without_a_stack(self):
		before = len(self.admin_alerts())
		with patch.object(rates_store, "compute_rates", side_effect=RuntimeError("boom /private/path")):
			result = self.nightly()
		self.assertEqual(result["status"], "Failed")
		run = frappe.get_doc("Market Job Run", result["run"])
		self.assertEqual(run.status, "Failed")
		self.assertNotIn("boom", run.error)
		self.assertNotIn("/private", run.error)
		alerts = self.admin_alerts()
		self.assertEqual(len(alerts), before + 1)
		self.assertTrue(all("boom" not in a and "Traceback" not in a for a in alerts))

	def test_the_scheduled_hook_runs_only_on_the_control_site(self):
		with (
			patch.object(nightly, "is_control_site", return_value=False),
			patch.object(nightly, "run_nightly") as run,
		):
			nightly.run_scheduled()
		run.assert_not_called()
		with (
			patch.object(nightly, "is_control_site", return_value=True),
			patch.object(nightly, "run_nightly") as run,
		):
			nightly.run_scheduled()
		run.assert_called_once_with()
