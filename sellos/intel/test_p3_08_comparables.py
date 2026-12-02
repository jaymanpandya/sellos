"""SOS-P3-08: the comparables API and the building and project profiles. A known building is built from a
hand worked sample; the API filters it by area, floor, date and type, the profile's trend, volume, resale
against primary and price against the ready reckoner are recomputed by hand, every figure's link gives back
its records, the roles apply, and the ready reckoner is loaded from the sample file through the file adapter."""

import shutil
from datetime import date
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils import now_datetime

from sellos.intel import comparables, comparables_api, file_adapter, profiles, rates_store, reckoner
from sellos.intel.test_p3_01_source_adapter import record
from sellos.intel.test_p3_07_nightly import NightlyCase
from sellos.testing.users import TEST_USERS

AS_OF = date(2026, 12, 1)
SAMPLE = Path(__file__).parent / "fixtures" / "ready_reckoner_sample.csv"
LOCALITY = "Lokhandwala"
# (date, rate per sq ft, carpet area, document type, description). Worked by hand, as of 2026-12-01, five
# periods of twelve months (the first is 2025-12-02 to 2026-12-01):
#   period 1: sales 1, 2 and the left out ones -> count 2, median (20000 + 22000) / 2 = 21000, total 3.8 crore
#   period 2: sale 3 -> 18000                        change on period 1: (21000 - 18000) / 18000 = +16.67 %
#   period 3: sale 4 -> 15000                        change of period 2: (18000 - 15000) / 15000 = +20.00 %
#   period 4: none (so no change for period 3)
#   period 5: sale 5 -> 12000                        five year change (21000 - 12000) / 12000 = +75.00 %
#   Primary (agreements for sale): 1 and 4 -> median 17500.  Resale (sale deeds): 2, 3 and 5 -> median 18000.
#   resale against primary (18000 - 17500) / 17500 = +2.86 %.
SALES = [
	(date(2026, 11, 15), 20000.0, 800, "Agreement for Sale", "Flat 1402, 14th floor"),
	(date(2026, 8, 20), 22000.0, 1000, "Sale Deed", "Flat 301, 3rd floor"),
	(date(2025, 6, 10), 18000.0, 600, "Sale Deed", "Flat 502, Floor 5"),
	(date(2024, 3, 1), 15000.0, 900, "Agreement for Sale", "Ground floor shop"),
	(date(2022, 2, 2), 12000.0, 700, "Sale Deed", "Flat 7"),
]
RECKONER = round(185000 / reckoner.SQFT_PER_SQM, 2)  # 17187.08 a sq ft, effective 2026-04-01


class TestFloorReading(UnitTestCase):
	"""SOS-P3-08: the floor is read from the property description."""

	def test_floors(self):
		self.assertEqual(comparables.floor_of("Flat 1402, 14th floor"), 14)
		self.assertEqual(comparables.floor_of("3rd Floor, Sea View"), 3)
		self.assertEqual(comparables.floor_of("Flat 502, Floor 5"), 5)
		self.assertEqual(comparables.floor_of("Floor No. 12"), 12)
		self.assertEqual(comparables.floor_of("Ground floor shop"), 0)
		self.assertIsNone(comparables.floor_of("Flat 7"))
		self.assertIsNone(comparables.floor_of(None))


class MarketCase(NightlyCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value("Platform Building", self.building, "area_name", LOCALITY)
		self.company = self.company_building(f"Known Tower {self.tag}", self.building)
		self.extra = []
		self.records = []
		self.addCleanup(self._clean_market)

	def company_building(self, name, platform, **over):
		doc = frappe.get_doc(
			{"doctype": "Building", "building_name": name, "platform_building": platform, **over}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.db.delete, "Building", {"name": doc.name})
		return doc.name

	def _clean_market(self):
		frappe.set_user("Administrator")
		frappe.db.delete("Ready Reckoner Rate", {"source_file": ["like", f"t{self.tag}%"]})
		for doctype, name in self.extra:
			frappe.db.delete(doctype, {"name": name})

	def sale(self, n, day, rate, area, doc_type, description, platform=None, **over):
		"""A normalised record of a sale, matched to the platform building and cleared by the outlier check."""
		row = record(
			n,
			source_record_id=f"{self.tag}-{n}",
			registration_date=day.isoformat(),
			document_type=doc_type,
			property_description=description,
			locality=LOCALITY,
			area_sqft=str(area),
			consideration_amount=str(int(rate * area)),
			market_value=str(int(rate * area)),
		)
		row.update(over)
		from sellos.intel import normalise_store, raw_store

		raw_store.store(self.source, [(row, row)])
		normalise_store.normalise_pending(self.source)
		name = frappe.db.get_value("Normalised Transaction", {"source_record_id": row["source_record_id"]})
		now = now_datetime()
		frappe.get_doc(
			{
				"doctype": "Transaction Match",
				"raw_transaction": name,
				"status": "Matched",
				"platform_building": platform or self.building,
				"confidence": 1.0,
				"matcher_version": "t",
				"matched_at": now,
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Outlier Flag",
				"raw_transaction": name,
				"flagged": over.get("flagged", 0),
				"rules_version": "t",
				"flagged_at": now,
			}
		).insert(ignore_permissions=True)
		return name

	def seed_known_building(self):
		for n, (day, rate, area, doc_type, description) in enumerate(SALES, start=1):
			self.sale(n, day, rate, area, doc_type, description)
		# Left out: a gift is not a sale.
		self.sale(90, date(2026, 10, 1), 5000.0, 500, "Gift Deed", "Flat 9, 9th floor")
		rates_store.compute_rates()

	def load_reckoner(self):
		name = f"t{self.tag}_reckoner.csv"
		folder = Path(frappe.get_site_path("private", "files"))
		folder.mkdir(parents=True, exist_ok=True)
		shutil.copy(SAMPLE, folder / name)
		self.addCleanup((folder / name).unlink, missing_ok=True)
		with patch.object(reckoner, "is_control_site", return_value=True):
			return reckoner.load_ready_reckoner(name)

	def docs(self, filters=None, user=None):
		if user:
			frappe.set_user(user)
			self.addCleanup(frappe.set_user, "Administrator")
		return comparables_api.get_comparables("building", self.company, filters)

	def numbers(self, got):
		return sorted(r["document_number"].split("-")[1] for r in got["rows"])


class TestComparablesApi(MarketCase):
	"""SOS-P3-08: the API returns the comparables of a known building and filters them by area, floor, date and type."""

	def setUp(self):
		super().setUp()
		self.seed_known_building()

	def test_the_known_building_returns_its_five_sales_and_not_the_gift(self):
		got = self.docs()
		self.assertEqual(got["total"], 5)
		self.assertEqual(self.numbers(got), ["1", "2", "3", "4", "5"])
		first = got["rows"][0]
		self.assertEqual(
			(first["registration_date"], first["rate_psf"], first["carpet_area_sqft"], first["floor"]),
			("2026-11-15", 20000.0, 800.0, 14),
		)
		self.assertEqual(
			(first["sale_kind"], first["document_type"], first["building"]),
			("Primary", "Agreement for Sale", self.company),
		)
		self.assertEqual(got["rows"][-1]["floor"], None)

	def test_it_filters_by_area(self):
		self.assertEqual(self.numbers(self.docs({"min_area": 900})), ["2", "4"])
		self.assertEqual(self.numbers(self.docs({"max_area": 700})), ["3", "5"])
		self.assertEqual(self.numbers(self.docs({"min_area": 700, "max_area": 800})), ["1", "5"])

	def test_it_filters_by_floor_and_leaves_out_a_floor_it_cannot_read(self):
		self.assertEqual(self.numbers(self.docs({"min_floor": 5})), ["1", "3"])
		self.assertEqual(self.numbers(self.docs({"max_floor": 3})), ["2", "4"])
		self.assertEqual(self.numbers(self.docs({"min_floor": 0, "max_floor": 20})), ["1", "2", "3", "4"])

	def test_it_filters_by_date_both_ends_included(self):
		self.assertEqual(
			self.numbers(self.docs({"from_date": "2025-06-10", "to_date": "2026-08-20"})), ["2", "3"]
		)
		self.assertEqual(self.numbers(self.docs({"to_date": "2024-03-01"})), ["4", "5"])

	def test_it_filters_by_type(self):
		self.assertEqual(self.numbers(self.docs({"sale_kind": "Primary"})), ["1", "4"])
		self.assertEqual(self.numbers(self.docs({"sale_kind": "Resale"})), ["2", "3", "5"])
		self.assertEqual(self.numbers(self.docs({"document_type": "sale deed"})), ["2", "3", "5"])

	def test_filters_combine_and_a_json_string_is_read(self):
		got = comparables_api.get_comparables(
			"building", self.company, '{"sale_kind": "Resale", "min_area": 650}'
		)
		self.assertEqual(self.numbers(got), ["2", "5"])

	def test_an_unknown_filter_a_bad_number_and_a_bad_kind_are_refused(self):
		for bad in ({"colour": "red"}, {"min_area": "big"}, {"sale_kind": "Gift"}, {"from_date": "soon"}):
			with self.assertRaises(frappe.ValidationError, msg=str(bad)):
				self.docs(bad)
		with self.assertRaises(frappe.ValidationError):
			comparables_api.get_comparables("lead", self.company)

	def test_pages_are_clamped_and_walk_the_rows(self):
		first = comparables_api.get_comparables("building", self.company, None, 0, 2)
		second = comparables_api.get_comparables("building", self.company, None, 2, 2)
		self.assertEqual((len(first["rows"]), first["has_more"], len(second["rows"])), (2, True, 2))
		self.assertEqual(comparables_api.get_comparables("building", self.company, None, 0, 5000)["total"], 5)

	def test_a_flagged_outlier_and_an_unmatched_record_are_not_comparables(self):
		self.sale(91, date(2026, 9, 1), 90000.0, 800, "Sale Deed", "Flat 1, 1st floor", flagged=1)
		rates_store.compute_rates()
		self.assertEqual(self.docs()["total"], 5)

	def test_no_party_name_or_personal_field_is_returned(self):
		row = self.docs()["rows"][0]
		self.assertEqual(
			set(row),
			{
				"record",
				"document_number",
				"platform_building",
				"registration_date",
				"document_type",
				"sale_kind",
				"carpet_area_sqft",
				"floor",
				"consideration_amount",
				"rate_psf",
				"description",
				"locality",
				"building",
				"building_title",
			},
		)

	def test_a_building_not_linked_to_market_data_has_no_comparables_and_says_so(self):
		own = self.company_building(f"Own Tower {self.tag}", "")
		got = comparables_api.get_comparables("building", own)
		self.assertEqual(
			(got["total"], got["subject"]["linked"], got["unlinked"]), (0, 0, [f"Own Tower {self.tag}"])
		)


class TestProjectAndMicroMarket(MarketCase):
	"""SOS-P3-08: a project and a micro market give the comparables of all their buildings."""

	def test_a_project_and_a_micro_market_add_up_their_buildings(self):
		self.seed_known_building()
		other_platform = (
			frappe.get_doc(
				{
					"doctype": "Platform Building",
					"building_name": f"Second {self.tag}",
					"area_name": LOCALITY,
					"source": "Test",
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
		self.addCleanup(frappe.db.delete, "Platform Building", {"name": other_platform})
		self.sale(
			50, date(2026, 10, 10), 30000.0, 500, "Sale Deed", "Flat 2, 2nd floor", platform=other_platform
		)
		rates_store.compute_rates()
		developer = frappe.get_doc({"doctype": "Developer", "developer_name": f"Dev {self.tag}"}).insert(
			ignore_permissions=True
		)
		project = frappe.get_doc(
			{
				"doctype": "Project",
				"project_name": f"Proj {self.tag}",
				"developer": developer.name,
				"rera_number": f"P5180{int(self.tag, 16) % 10**7:07d}",
				"city": "Mumbai",
			}
		).insert(ignore_permissions=True)
		market = frappe.get_doc(
			{
				"doctype": "Micro Market",
				"market_name": f"Mkt {self.tag}",
				"country": "India",
				"parent_area": "Mumbai",
				"status": "Active",
			}
		).insert(ignore_permissions=True)
		self.extra += [
			("Project", project.name),
			("Developer", developer.name),
			("Micro Market", market.name),
		]
		second = self.company_building(f"Second Tower {self.tag}", other_platform)
		for building in (self.company, second):
			frappe.db.set_value("Building", building, {"project": project.name, "micro_market": market.name})
		for kind, name in (("project", project.name), ("micro_market", market.name)):
			got = comparables_api.get_comparables(kind, name)
			self.assertEqual(got["total"], 6, kind)
			self.assertEqual({r["building"] for r in got["rows"]}, {self.company, second}, kind)
		self.assertEqual(
			comparables_api.get_comparables("project", project.name, {"min_area": 1000})["total"], 1
		)
		profile = comparables_api.get_market_profile("project", project.name, "2026-12-01")
		self.assertEqual(
			profile["trend"]["periods"][0]["sale_count"], 3
		)  # sales 1, 2 and the second building's
		self.assertEqual(profile["trend"]["periods"][0]["median_rate"], 22000.0)
		self.assertEqual(profile["trend"]["volume"], 6)


class TestProfile(MarketCase):
	"""SOS-P3-08: the profile of a known building, recomputed by hand."""

	def setUp(self):
		super().setUp()
		self.seed_known_building()
		self.load_reckoner()
		self.profile = comparables_api.get_market_profile("building", self.company, "2026-12-01")

	def test_the_five_year_trend_and_volume(self):
		trend = self.profile["trend"]
		self.assertEqual([p["sale_count"] for p in trend["periods"]], [2, 1, 1, 0, 1])
		self.assertEqual(
			[p["median_rate"] for p in trend["periods"]], [21000.0, 18000.0, 15000.0, 0.0, 12000.0]
		)
		self.assertEqual(trend["periods"][0]["total_consideration"], 38000000.0)
		self.assertEqual(
			[(p["change_pct"], p["has_change"]) for p in trend["periods"]],
			[(16.67, 1), (20.0, 1), (0.0, 0), (0.0, 0), (0.0, 0)],
		)
		self.assertEqual((trend["five_year_change_pct"], trend["has_five_year_change"]), (75.0, 1))
		self.assertEqual(trend["volume"], 5)
		self.assertEqual(trend["periods"][0]["from_date"], "2025-12-02")
		self.assertEqual(trend["periods"][0]["to_date"], "2026-12-01")

	def test_resale_against_primary(self):
		got = self.profile["resale_against_primary"]
		self.assertEqual((got["primary"]["sale_count"], got["primary"]["median_rate"]), (2, 17500.0))
		self.assertEqual((got["resale"]["sale_count"], got["resale"]["median_rate"]), (3, 18000.0))
		self.assertEqual((got["difference_pct"], got["has_difference"]), (2.86, 1))

	def test_price_against_the_ready_reckoner(self):
		got = self.profile["reckoner"]
		self.assertEqual(
			(got["basis"], got["market_rate"], got["sale_count"]), ("Last 12 months", 21000.0, 2)
		)
		self.assertEqual((got["reckoner_rate"], got["localities"]), (RECKONER, [LOCALITY]))
		self.assertEqual(got["premium_pct"], round((21000 - RECKONER) / RECKONER * 100, 2))
		self.assertEqual(got["has_premium"], 1)
		source = got["reckoner_records"][0]
		self.assertEqual(
			(source["effective_from"], source["source_file"]), ("2026-04-01", f"t{self.tag}_reckoner.csv")
		)

	def test_the_reckoner_in_force_on_the_date_is_used(self):
		earlier = comparables_api.get_market_profile("building", self.company, "2025-12-01")["reckoner"]
		self.assertEqual(earlier["reckoner_rate"], round(172000 / reckoner.SQFT_PER_SQM, 2))
		self.assertEqual(earlier["reckoner_records"][0]["effective_from"], "2025-04-01")

	def test_without_a_reckoner_rate_the_premium_is_not_invented(self):
		frappe.db.delete("Ready Reckoner Rate", {"source_file": ["like", f"t{self.tag}%"]})
		got = comparables_api.get_market_profile("building", self.company, "2026-12-01")["reckoner"]
		self.assertEqual((got["reckoner_rate"], got["has_premium"], got["premium_pct"]), (0.0, 0, 0.0))

	def test_a_year_with_no_sale_uses_the_five_years(self):
		got = comparables_api.get_market_profile("building", self.company, "2026-12-01")
		self.assertEqual(got["reckoner"]["basis"], "Last 12 months")
		later = profiles.profile("building", self.company, date(2028, 1, 1))
		self.assertEqual(later["reckoner"]["basis"], "Last five years")
		self.assertEqual(later["reckoner"]["sale_count"], 4)  # sales 1 to 4; sale 5 is before 2023-01-02
		self.assertEqual(later["trend"]["volume"], 4)

	def test_every_figure_links_to_its_records(self):
		sub = comparables.subject("building", self.company)

		def records(link):
			return comparables.sales_of(sub, link)

		for period in self.profile["trend"]["periods"]:
			self.assertEqual(len(records(period["link"])), period["sale_count"], period["label"])
		whole = self.profile["trend"]["link"]
		self.assertEqual(len(records(whole)), self.profile["trend"]["volume"])
		rp = self.profile["resale_against_primary"]
		for kind in ("primary", "resale"):
			found = records(rp[kind]["link"])
			self.assertEqual(len(found), rp[kind]["sale_count"], kind)
			self.assertEqual({r["sale_kind"] for r in found}, {kind.capitalize()})
		market = self.profile["reckoner"]
		self.assertEqual(len(records(market["link"])), market["sale_count"])
		self.assertTrue(frappe.db.exists("Ready Reckoner Rate", market["reckoner_records"][0]["record"]))
		# the link is exactly the filters the comparables API takes
		got = comparables_api.get_comparables(
			"building", self.company, self.profile["trend"]["periods"][0]["link"]
		)
		self.assertEqual(self.numbers(got), ["1", "2"])


class TestRoles(MarketCase):
	"""SOS-P3-08: role permissions apply to the comparables and the profile."""

	def setUp(self):
		super().setUp()
		self.seed_known_building()

	def test_company_roles_read_and_the_others_are_refused(self):
		for role in ("agent", "company_admin", "sales_manager"):
			frappe.set_user(TEST_USERS[role]["email"])
			self.assertEqual(comparables_api.get_comparables("building", self.company)["total"], 5, role)
			self.assertEqual(
				comparables_api.get_market_profile("building", self.company)["subject"]["name"], self.company
			)
		for role in ("client", "channel_partner", "platform_admin"):
			frappe.set_user(TEST_USERS[role]["email"])
			for call in (comparables_api.get_comparables, comparables_api.get_market_profile):
				with self.assertRaises(frappe.PermissionError, msg=f"{role} {call.__name__}"):
					call("building", self.company)
		frappe.set_user("Administrator")

	def test_only_the_platform_admin_loads_the_reckoner(self):
		for role in ("agent", "company_admin", "client"):
			frappe.set_user(TEST_USERS[role]["email"])
			with self.assertRaises(frappe.PermissionError, msg=role):
				comparables_api.load_ready_reckoner("x.csv")
		frappe.set_user("Administrator")

	def test_a_record_the_user_cannot_read_is_refused(self):
		with patch.object(comparables.frappe, "has_permission", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				comparables.subject("building", self.company)
		with self.assertRaises(frappe.DoesNotExistError):
			comparables.subject("building", "no-such-building")


class TestReadyReckonerFile(MarketCase):
	"""SOS-P3-08: the ready reckoner is loaded from the sample file through the file adapter."""

	def test_the_adapter_is_the_file_adapter_and_the_sample_loads(self):
		self.assertTrue(issubclass(reckoner.ReckonerFileAdapter, file_adapter.FileAdapter))
		got = self.load_reckoner()
		self.assertEqual((got["created"], got["updated"], got["rejected"]), (4, 0, 1))
		self.assertEqual(got["reasons"], ["rate is missing"])
		rows = {
			(r.locality, r.property_type, str(r.effective_from)): r.rate_psf
			for r in frappe.get_all(
				"Ready Reckoner Rate",
				filters={"source_file": ["like", f"t{self.tag}%"]},
				fields=["locality", "property_type", "effective_from", "rate_psf"],
			)
		}
		self.assertEqual(rows[("Lokhandwala", "Residential", "2026-04-01")], RECKONER)
		self.assertEqual(
			rows[("Lokhandwala", "Commercial", "2026-04-01")], round(300000 / reckoner.SQFT_PER_SQM, 2)
		)
		self.assertEqual(len(rows), 4)

	def test_loading_again_changes_nothing_and_a_new_rate_updates_the_row(self):
		self.load_reckoner()
		again = self.load_reckoner()
		self.assertEqual((again["created"], again["updated"]), (0, 0))
		key = reckoner.rate_key("Lokhandwala", "Residential", "2026-04-01")
		frappe.db.set_value("Ready Reckoner Rate", key, "rate_psf", 1)
		self.assertEqual(self.load_reckoner()["updated"], 1)
		self.assertEqual(frappe.db.get_value("Ready Reckoner Rate", key, "rate_psf"), RECKONER)

	def test_the_rate_in_force_is_the_latest_one_on_or_before_the_date(self):
		self.load_reckoner()
		self.assertEqual(reckoner.rate_for("lokhandwala", "Residential", "2026-12-01")["rate_psf"], RECKONER)
		self.assertEqual(
			reckoner.rate_for(LOCALITY, "Residential", "2025-06-01")["rate_psf"],
			round(172000 / reckoner.SQFT_PER_SQM, 2),
		)
		self.assertIsNone(reckoner.rate_for(LOCALITY, "Residential", "2024-01-01"))
		self.assertIsNone(reckoner.rate_for("Nowhere", "Residential", "2026-12-01"))

	def test_a_file_outside_the_folder_a_missing_file_and_a_wrong_site_are_refused(self):
		with patch.object(reckoner, "is_control_site", return_value=True):
			for name in ("../secret.csv", "t-no-such-file.csv"):
				with self.assertRaises(frappe.ValidationError, msg=name):
					reckoner.load_ready_reckoner(name)
		with self.assertRaises(frappe.PermissionError):
			reckoner.load_ready_reckoner("x.csv")


class TestMarketFixture(MarketCase):
	"""SOS-P3-08: the data the browser spec and the regression seed use is read back through the API."""

	def test_the_fixture_links_a_building_and_the_profile_has_the_figures_the_spec_reads(self):
		from sellos.tests import ui_fixtures

		self.addCleanup(frappe.db.rollback)
		building = frappe.get_doc(
			{"doctype": "Building", "building_name": f"Fixture Tower {self.tag}"}
		).insert(ignore_permissions=True)
		ui_fixtures._link_market_data(
			building.name, f"Fx{self.tag}", f"Fx Locality {self.tag}", f"Fx source {self.tag}"
		)
		profile = comparables_api.get_market_profile("building", building.name)
		self.assertEqual(profile["trend"]["volume"], 3)
		self.assertEqual([p["sale_count"] for p in profile["trend"]["periods"]], [2, 1, 0, 0, 0])
		self.assertEqual([p["median_rate"] for p in profile["trend"]["periods"]][:2], [21000.0, 16000.0])
		self.assertEqual(profile["trend"]["periods"][0]["total_consideration"], 38000000.0)
		self.assertEqual(profile["trend"]["five_year_change_pct"], 31.25)
		rp = profile["resale_against_primary"]
		self.assertEqual(
			(rp["primary"]["median_rate"], rp["resale"]["median_rate"], rp["difference_pct"]),
			(20000.0, 19000.0, -5.0),
		)
		self.assertEqual(
			(profile["reckoner"]["reckoner_rate"], profile["reckoner"]["premium_pct"]), (18000.0, 16.67)
		)
		self.assertEqual(comparables_api.get_comparables("building", building.name)["total"], 3)
