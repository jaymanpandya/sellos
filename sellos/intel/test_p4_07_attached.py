"""SOS-P4-07: comparables and the valuation range on the listing and mandate screens. A known building
(five hand worked sales, as in SOS-P3-08) is tied to a property; a listing of that property and a mandate of a
seller whose property it is both return the comparables with the ids of their records and a link to the
building, the valuation range is the one of SOS-P3-09, and the data licence switch (On by default) hides it all."""

import frappe

from sellos.crm import api, call_outcomes, pipeline
from sellos.crm.test_crm import as_user, email
from sellos.intel import attached, comparables_api, rates_store
from sellos.intel.test_p3_08_comparables import SALES, MarketCase
from sellos.inventory import mandates
from sellos.testing.users import TEST_USERS

# Five sales within 25 percent of 800 sq ft would not all fit (one is 1000, one 600): the range is asked for the
# carpet area of the property, 800 sq ft, and the sales are dated as in SOS-P3-08 against today.
AREA = 800


class AttachedCase(MarketCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(self.restore_switch)
		self.addCleanup(frappe.set_user, "Administrator")
		for n, (day, rate, area, doc_type, description) in enumerate(SALES, start=1):
			self.sale(n, day, rate, area, doc_type, description)
		rates_store.compute_rates()
		name = frappe.db.get_value("Building", self.company, "building_name")
		self.prop = self.record(
			{
				"doctype": "Property",
				"title": f"P407 Flat {self.tag}",
				"building_name": name,
				"property_type": "Apartment",
				"city": "Mumbai",
				"carpet_area": AREA,
			}
		)
		self.listing = self.record(
			{
				"doctype": "Listing",
				"title": f"P407 Listing {self.tag}",
				"listing_type": "Direct",
				"property": self.prop,
			}
		)

	def record(self, values):
		doc = frappe.get_doc(values).insert(ignore_permissions=True)
		self.addCleanup(frappe.db.delete, values["doctype"], {"name": doc.name})
		return doc.name

	def restore_switch(self):
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Market Data Settings", "comparables_allowed", 1)

	def switch(self, on):
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Market Data Settings", "comparables_allowed", 1 if on else 0)

	def mandate_of_property(self):
		frappe.set_user("Administrator")
		call_outcomes.ensure_default_lost_reasons()
		pipeline.ensure_default_stages(pipeline.SELLER)
		as_user("company_admin")
		client = api.save_client(values={"client_name": f"P407 Seller {self.tag}", "client_type": "Seller"})
		lead = api.save_lead(
			values={
				"client": client["name"],
				"source": "Website",
				"pipeline": "Seller",
				"assigned_to": email("agent"),
			}
		)["lead"]["name"]
		frappe.db.set_value("Lead", lead, "property", self.prop)
		as_user("agent")
		name = mandates.save_mandate(
			{"lead": lead, "mandate_type": "Exclusive", "term_months": 6, "fee_percent": 1.5}
		)["name"]
		self.addCleanup(frappe.db.delete, "Mandate", {"name": name})
		return name


class TestComparablesOnListingAndMandate(AttachedCase):
	"""SOS-P4-07: comparables appear on both screens, each linking to its records."""

	def check(self, got):
		self.assertEqual(got["licensed"], 1)
		self.assertEqual(got["found"], 1)
		self.assertEqual((got["subject"]["kind"], got["subject"]["name"]), ("building", self.company))
		self.assertEqual(got["area_sqft"], AREA)
		self.assertEqual(got["total"], 5)
		self.assertEqual(
			sorted(r["document_number"].split("-")[1] for r in got["comparables"]), list("12345")
		)
		first = got["comparables"][0]
		self.assertEqual((first["registration_date"], first["rate_psf"]), ("2026-11-15", 20000.0))
		self.assertTrue(frappe.db.exists("Transaction Rate", first["record"]))
		self.assertEqual(first["building_link"], self.company)
		self.assertNotIn("party", str(got).lower())

	def test_a_listing_shows_the_comparables_of_its_building(self):
		as_user("agent")
		self.check(comparables_api.get_attached_comparables("Listing", self.listing))

	def test_a_mandate_shows_the_comparables_of_its_sellers_property(self):
		mandate = self.mandate_of_property()
		self.check(comparables_api.get_attached_comparables("Mandate", mandate))

	def test_the_valuation_range_comes_with_it(self):
		as_user("agent")
		got = comparables_api.get_attached_comparables("Listing", self.listing)
		value = got["valuation"]
		# sales of the last 24 months of the window are today's (not 2026-12-01's): the answer is the one the
		# valuation API gives for the same place and area.
		again = comparables_api.get_valuation("building", self.company, AREA)
		self.assertEqual(value["refused"], again["refused"])
		self.assertEqual(value["comparable_count"], again["comparable_count"])
		self.assertIn("method", value)
		self.assertNotIn("comparables", value)

	def test_a_listing_of_a_unit_uses_the_project_and_its_area(self):
		developer = self.record({"doctype": "Developer", "developer_name": f"P407 Developer {self.tag}"})
		project = self.record(
			{
				"doctype": "Project",
				"project_name": f"P407 Project {self.tag}",
				"developer": developer,
				"rera_number": f"P5180{self.tag[:6]}",
				"city": "Mumbai",
			}
		)
		frappe.db.set_value("Building", self.company, "project", project)
		unit = self.record(
			{"doctype": "Unit", "project": project, "unit_number": "407-1", "carpet_area": 650}
		)
		listing = self.record(
			{"doctype": "Listing", "title": f"P407 Unit {self.tag}", "listing_type": "Primary", "unit": unit}
		)
		as_user("agent")
		got = comparables_api.get_attached_comparables("Listing", listing)
		self.assertEqual((got["subject"]["kind"], got["subject"]["name"]), ("project", project))
		self.assertEqual((got["area_sqft"], got["total"]), (650, 5))

	def test_a_listing_with_no_building_says_so(self):
		bare = self.record({"doctype": "Listing", "title": f"P407 Bare {self.tag}", "listing_type": "Direct"})
		as_user("agent")
		got = comparables_api.get_attached_comparables("Listing", bare)
		self.assertEqual((got["licensed"], got["found"], got["comparables"]), (1, 0, []))
		self.assertIn("not tied to a building", got["reason"])

	def test_only_a_listing_or_a_mandate_and_only_a_reader(self):
		as_user("agent")
		with self.assertRaises(frappe.ValidationError):
			comparables_api.get_attached_comparables("Lead", self.listing)
		with self.assertRaises(frappe.DoesNotExistError):
			comparables_api.get_attached_comparables("Listing", "none")
		for role in ("client", "channel_partner", "platform_admin"):
			frappe.set_user(TEST_USERS[role]["email"])
			with self.assertRaises(frappe.PermissionError, msg=role):
				comparables_api.get_attached_comparables("Listing", self.listing)


class TestTheDataLicenceSwitch(AttachedCase):
	"""SOS-P4-07: the data licence switch is On by default and hides every comparable when Off."""

	def test_it_is_on_by_default(self):
		field = frappe.get_meta("Market Data Settings").get_field("comparables_allowed")
		self.assertEqual(int(field.default), 1)
		frappe.db.delete("Singles", {"doctype": "Market Data Settings"})  # never saved: the default applies
		self.assertTrue(attached.licence_allows())
		self.assertEqual(frappe.get_meta("Market Data Settings").issingle, 1)

	def test_only_the_platform_admin_may_change_it(self):
		roles = {p.role for p in frappe.get_meta("Market Data Settings").permissions if p.write}
		self.assertEqual(roles, {"SellOS Platform Admin"})

	def test_off_hides_the_comparables_on_both_screens_and_returns_nothing_else(self):
		mandate = self.mandate_of_property()
		self.switch(False)
		self.assertFalse(attached.licence_allows())
		as_user("agent")
		for doctype, name in (("Listing", self.listing), ("Mandate", mandate)):
			self.assertEqual(comparables_api.get_attached_comparables(doctype, name), {"licensed": 0})

	def test_off_refuses_the_other_comparables_methods_too(self):
		self.switch(False)
		as_user("agent")
		with self.assertRaises(frappe.PermissionError):
			comparables_api.get_comparables("building", self.company)
		with self.assertRaises(frappe.PermissionError):
			comparables_api.get_valuation("building", self.company, AREA)
		with self.assertRaises(frappe.PermissionError):
			comparables_api.get_market_profile("building", self.company)

	def test_turning_it_on_again_brings_them_back(self):
		self.switch(False)
		self.switch(True)
		as_user("agent")
		self.assertEqual(comparables_api.get_attached_comparables("Listing", self.listing)["licensed"], 1)


class TestTheSeedForTheBrowser(AttachedCase):
	"""SOS-P4-07: the data the browser spec and the regression run read exists and is read back."""

	def test_the_gate_seed_makes_a_listing_and_a_mandate_on_a_known_building_and_removes_them(self):
		from sellos.tests import ui_fixtures

		made = ui_fixtures.seed_attached_comparables()
		self.addCleanup(ui_fixtures.remove_gate_attached)
		as_user("agent")
		listing = frappe.db.get_value("Listing", {"title": made["listing"]})
		for doctype, name in (("Listing", listing), ("Mandate", made["mandate"])):
			got = comparables_api.get_attached_comparables(doctype, name)
			self.assertEqual((got["found"], got["total"], got["area_sqft"]), (1, 3, 800), doctype)
			self.assertEqual(got["subject"]["name"], made["building"], doctype)
			self.assertEqual(got["valuation"]["refused"], 1, doctype)
			self.assertIn("Only 3 comparable sales found", got["valuation"]["reason"], doctype)

	def test_the_regression_seed_ties_the_sellers_property_to_the_known_building_and_lists_it(self):
		from sellos.tests import ui_fixtures

		title = f"{ui_fixtures.REGRESSION_PREFIX}Seller One Flat"
		listing = {"title": "Regression Market Listing"}
		had_property = frappe.db.get_value("Property", {"title": title})
		had_listing = frappe.db.exists("Listing", listing)
		if not had_property:
			self.record(
				{
					"doctype": "Property",
					"title": title,
					"property_type": "Apartment",
					"city": "Mumbai",
					"carpet_area": 780,
				}
			)
		if not had_listing:
			self.addCleanup(frappe.db.delete, "Listing", listing)
		ui_fixtures._seed_attached_comparables(TEST_USERS["company_admin"]["email"])
		prop = frappe.db.get_value("Property", {"title": title})
		self.assertEqual(frappe.db.get_value("Property", prop, "building_name"), "Regression Tower Confirmed")
		self.assertEqual(frappe.db.get_value("Listing", listing, "property"), prop)
