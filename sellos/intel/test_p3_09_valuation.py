"""SOS-P3-09: the valuation range. A range is worked out by hand from known sales and returned with its method
and comparables; too few comparables is a clear refusal; the roles apply; and the back test of 50 known sales
(the synthetic golden file) has a median error of at most 10 percent."""

from datetime import date

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from sellos.intel import comparables_api, rates_store, valuation
from sellos.intel.test_p3_08_comparables import AS_OF, MarketCase
from sellos.testing.users import TEST_USERS

# Rates 19000 to 24000: for a property of 1,000 sq ft the 25th percentile is 20250, the median
# (21000 + 22000) / 2 = 21500 and the 75th percentile 22750 a sq ft.
SIX = [
	(date(2026, 11, 1), 19000.0, 800, "Sale Deed", "Flat 101, 1st floor"),
	(date(2026, 10, 1), 20000.0, 900, "Sale Deed", "Flat 202, 2nd floor"),
	(date(2026, 9, 1), 21000.0, 850, "Agreement for Sale", "Flat 303, 3rd floor"),
	(date(2026, 8, 1), 22000.0, 950, "Sale Deed", "Flat 404, 4th floor"),
	(date(2026, 7, 1), 23000.0, 1000, "Sale Deed", "Flat 505, 5th floor"),
	(date(2026, 6, 1), 24000.0, 900, "Agreement for Sale", "Flat 606, 6th floor"),
]


def row(day, rate, area, kind="Resale"):
	return {
		"record": f"r-{day}-{rate}",
		"registration_date": day,
		"carpet_area_sqft": area,
		"rate_psf": rate,
		"sale_kind": kind,
	}


class TestEstimate(UnitTestCase):
	"""SOS-P3-09: the estimate from plain rows, worked by hand."""

	def rows(self):
		return [row(date(2026, 11, n), 18000.0 + 1000 * n, 1000) for n in range(1, 7)]

	def test_the_range_is_worked_by_hand(self):
		got = valuation.estimate(self.rows(), 1000, AS_OF)
		self.assertEqual(got["refused"], 0)
		self.assertEqual((got["low_rate"], got["middle_rate"], got["high_rate"]), (20250.0, 21500.0, 22750.0))
		self.assertEqual((got["low"], got["middle"], got["high"]), (20250000, 21500000, 22750000))
		self.assertEqual(got["comparable_count"], 6)
		self.assertEqual(len(got["comparables"]), 6)
		self.assertIn("25th percentile", got["method"])
		self.assertIn("median", got["method"])

	def test_the_range_scales_with_the_area(self):
		got = valuation.estimate(self.rows(), 1100, AS_OF)
		self.assertEqual(got["middle"], 21500 * 1100)

	def test_five_comparables_are_enough_and_four_are_refused(self):
		self.assertEqual(valuation.estimate(self.rows()[:5], 1000, AS_OF)["refused"], 0)
		got = valuation.estimate(self.rows()[:4], 1000, AS_OF)
		self.assertEqual(got["refused"], 1)
		self.assertEqual(got["comparables"], [])
		self.assertIn("Only 4 comparable sales found", got["reason"])
		self.assertIn("at least 5", got["reason"])
		self.assertNotIn("middle", got)

	def test_no_comparables_is_a_refusal_with_its_own_wording(self):
		got = valuation.estimate([], 1000, AS_OF)
		self.assertEqual(got["refused"], 1)
		self.assertIn("Only 0 comparable sales found", got["reason"])
		self.assertIn(
			"Only 1 comparable sale found", valuation.estimate(self.rows()[:1], 1000, AS_OF)["reason"]
		)

	def test_old_sales_other_sizes_and_the_other_kind_are_left_out(self):
		rows = self.rows()
		rows.append(row(date(2024, 12, 1), 50000.0, 1000))  # exactly 24 months before: out
		rows.append(row(date(2026, 11, 20), 50000.0, 1400))  # too big: out
		rows.append(row(date(2026, 11, 21), 50000.0, 700))  # too small: out
		rows.append(row(date(2026, 12, 2), 50000.0, 1000))  # after the valuation date: out
		got = valuation.estimate(rows, 1000, AS_OF)
		self.assertEqual(got["comparable_count"], 6)
		self.assertEqual(got["middle_rate"], 21500.0)
		kinds = [row(date(2026, 11, n), 20000.0 + n, 1000, "Primary") for n in range(1, 6)]
		self.assertEqual(valuation.estimate(rows + kinds, 1000, AS_OF, "Primary")["comparable_count"], 5)
		self.assertEqual(valuation.estimate(rows + kinds, 1000, AS_OF, "Resale")["comparable_count"], 6)

	def test_the_edges_of_the_area_band_are_included(self):
		rows = [row(date(2026, 11, n), 20000.0, a) for n, a in enumerate((750, 1250, 800, 900, 1000), 1)]
		self.assertEqual(valuation.estimate(rows, 1000, AS_OF)["comparable_count"], 5)


class TestBackTest(UnitTestCase):
	"""SOS-P3-09: the back test against 50 known sales reports a median error of at most 10 percent."""

	def test_fifty_known_sales_have_a_median_error_of_at_most_ten_percent(self):
		sales = valuation.golden_sales()
		self.assertEqual(len(sales), 50)
		report = valuation.back_test(sales)
		print(f"SOS-P3-09 back test: {report}")
		self.assertEqual(report["sales"], 50)
		self.assertEqual(report["answered"] + report["refused"], 50)
		self.assertGreaterEqual(report["answered"], 25)
		self.assertLessEqual(report["median_error_pct"], valuation.MAX_MEDIAN_ERROR_PCT)

	def test_the_back_test_scores_a_wrong_estimate_as_an_error(self):
		sales = valuation.golden_sales()
		# The last sale of each building fetched three times the rate: an estimate of a third of it is a 67 percent error.
		skewed = [{**s, "rate_psf": s["rate_psf"] * 3} if s["id"].endswith("-25") else s for s in sales]
		self.assertGreater(valuation.back_test(skewed)["worst_error_pct"], 50)


class TestValuationApi(MarketCase):
	"""SOS-P3-09: the API answers for a known building, refuses too few comparables, and checks the roles."""

	def seed(self, sales):
		for n, (day, rate, area, doc_type, description) in enumerate(sales, start=1):
			self.sale(n, day, rate, area, doc_type, description)
		rates_store.compute_rates()

	def ask(self, area=1000, **more):
		return comparables_api.get_valuation("building", self.company, area, as_of=AS_OF, **more)

	def test_six_known_sales_give_the_range_with_the_comparables_and_the_method(self):
		self.seed(SIX)
		got = self.ask()
		self.assertEqual(got["refused"], 0)
		self.assertEqual((got["low"], got["middle"], got["high"]), (20250000, 21500000, 22750000))
		self.assertEqual(got["comparable_count"], 6)
		self.assertEqual(
			sorted(c["document_number"].split("-")[1] for c in got["comparables"]),
			["1", "2", "3", "4", "5", "6"],
		)
		self.assertEqual(got["comparables"][0]["registration_date"], "2026-11-01")
		self.assertEqual(got["comparables"][0]["building"], self.company)
		self.assertIn("Sales of the last 24 months", got["method"])
		self.assertEqual(got["subject"]["name"], self.company)
		self.assertNotIn("party", str(got).lower())

	def test_the_kind_of_sale_narrows_the_comparables(self):
		self.seed(SIX)
		self.assertEqual(self.ask(sale_kind="Resale")["refused"], 1)
		self.assertEqual(self.ask(sale_kind="Resale")["comparable_count"], 4)
		with self.assertRaises(frappe.ValidationError):
			self.ask(sale_kind="Gift")

	def test_too_few_comparables_is_a_clear_refusal(self):
		self.seed(SIX[:4])
		got = self.ask()
		self.assertEqual(got["refused"], 1)
		self.assertIn("Only 4 comparable sales found and at least 5 are needed", got["reason"])
		self.assertNotIn("low", got)

	def test_a_building_not_linked_to_market_data_is_refused_with_that_reason(self):
		spare = self.company_building(f"Unlinked Tower {self.tag}", "")
		got = comparables_api.get_valuation("building", spare, 1000, as_of=AS_OF)
		self.assertEqual(got["refused"], 1)
		self.assertIn("not linked to market data", got["reason"])

	def test_a_bad_area_is_refused(self):
		self.seed(SIX)
		for bad in (0, -5, "big", None, "", 2_000_000):
			with self.assertRaises(frappe.ValidationError, msg=str(bad)):
				self.ask(area=bad)

	def test_company_roles_read_and_the_others_are_refused(self):
		self.seed(SIX)
		for role in ("agent", "company_admin", "sales_manager"):
			frappe.set_user(TEST_USERS[role]["email"])
			self.assertEqual(self.ask()["comparable_count"], 6, role)
		for role in ("client", "channel_partner", "platform_admin"):
			frappe.set_user(TEST_USERS[role]["email"])
			with self.assertRaises(frappe.PermissionError, msg=role):
				self.ask()
		frappe.set_user("Administrator")


class TestGoldenFile(IntegrationTestCase):
	"""SOS-P3-09: the golden file is synthetic, labelled so, and has 50 sales."""

	def test_the_file_says_it_is_synthetic(self):
		import json

		data = json.loads(valuation.GOLDEN_FILE.read_text(encoding="utf-8"))
		self.assertIn("Synthetic", data["note"])
		self.assertEqual(len(data["sales"]), 50)
