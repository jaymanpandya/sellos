"""SOS-P6-02: the plan tiers file is loaded as Plan records, and loading again changes nothing."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from sellos.billing import plan_tiers
from sellos.patches import p6_02_plan_tiers
from sellos.sellos.doctype.plan.plan import LIMIT_FIELDS, PRICE_FIELDS


class TestPlanTiers(IntegrationTestCase):
	"""SOS-P6-02: the patch loads every tier in the file; a second run changes nothing."""

	def tearDown(self):
		frappe.db.rollback()

	def tiers(self):
		return plan_tiers.read_tiers()[1]

	def test_loads_every_tier_in_the_file(self):
		tiers = self.tiers()
		self.assertGreaterEqual(len(tiers), 1)
		result = plan_tiers.load_plans()
		for tier in tiers:
			plan = frappe.get_doc("Plan", tier["plan_name"])
			for field in LIMIT_FIELDS + PRICE_FIELDS:
				self.assertEqual(plan.get(field), tier[field], f"{tier['plan_name']} {field}")
			self.assertEqual(plan.enabled, tier["enabled"])
		self.assertTrue(set(result["added"] + result["changed"]) <= {t["plan_name"] for t in tiers})

	def test_second_run_changes_nothing(self):
		plan_tiers.load_plans()
		before = {p.name: p.modified for p in frappe.get_all("Plan", fields=["name", "modified"])}
		count = frappe.db.count("Plan")
		again = plan_tiers.load_plans()
		self.assertEqual(again, {"added": [], "changed": []})
		self.assertEqual(frappe.db.count("Plan"), count)
		after = {p.name: p.modified for p in frappe.get_all("Plan", fields=["name", "modified"])}
		self.assertEqual(before, after)

	def test_edited_file_value_is_loaded_and_unnamed_plan_is_kept(self):
		plan_tiers.load_plans()
		frappe.get_doc({"doctype": "Plan", "plan_name": "P602 Custom", "max_users": 2}).insert()
		first = self.tiers()[0]
		edited = [{**first, "monthly_price": first["monthly_price"] + 1}, *self.tiers()[1:]]
		with patch.object(plan_tiers, "read_tiers", return_value=("INR", edited)):
			result = plan_tiers.load_plans()
		self.assertEqual(result, {"added": [], "changed": [first["plan_name"]]})
		self.assertEqual(
			frappe.db.get_value("Plan", first["plan_name"], "monthly_price"), first["monthly_price"] + 1
		)
		self.assertEqual(frappe.db.get_value("Plan", "P602 Custom", "max_users"), 2)

	def test_patch_loads_on_the_control_site_only(self):
		with patch.object(p6_02_plan_tiers, "is_control_site", return_value=False):
			p6_02_plan_tiers.execute()
		self.assertFalse(frappe.db.exists("Plan", self.tiers()[0]["plan_name"]))
		with patch.object(p6_02_plan_tiers, "is_control_site", return_value=True):
			p6_02_plan_tiers.execute()
			p6_02_plan_tiers.execute()
		for tier in self.tiers():
			self.assertTrue(frappe.db.exists("Plan", tier["plan_name"]))

	def test_bad_file_is_refused(self):
		duplicate = [{"plan_name": "A"}, {"plan_name": "A"}]
		with patch.object(plan_tiers.json, "loads", return_value={"plans": duplicate}):
			with self.assertRaises(frappe.ValidationError):
				plan_tiers.read_tiers()
		negative = [{"plan_name": "A", "max_users": -1}]
		with patch.object(plan_tiers.json, "loads", return_value={"plans": negative}):
			with self.assertRaises(frappe.ValidationError):
				plan_tiers.read_tiers()
