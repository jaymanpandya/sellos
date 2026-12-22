"""F27: the control site reads each company's own totals, and a failed read is named, never a silent zero."""

import frappe
from frappe.tests import IntegrationTestCase

from sellos.provisioning import usage
from sellos.reports import platform

TENANT_OK = "zzf27ok"
TENANT_DOWN = "zzf27down"


class TestUsageCollect(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		for tenant_id in (TENANT_OK, TENANT_DOWN):
			if not frappe.db.exists("Tenant", tenant_id):
				frappe.get_doc(
					{
						"doctype": "Tenant",
						"tenant_id": tenant_id,
						"company_name": f"ZZ F27 {tenant_id}",
						"admin_email": f"{tenant_id}@example.com",
					}
				).insert()
				frappe.db.set_value("Tenant", tenant_id, "status", "Active")
		self.addCleanup(self.remove)

	def remove(self):
		for doctype in ("Company Usage", "Provisioning Job"):
			frappe.db.delete(doctype, {"tenant": ["in", [TENANT_OK, TENANT_DOWN]]})
		frappe.db.delete("Tenant", {"name": ["in", [TENANT_OK, TENANT_DOWN]]})

	def reader(self, site, month):
		if "zzf27down" in site:
			raise RuntimeError("the site could not be reached")
		return {"users": 8, "leads": 61, "calls": 140, "call_seconds": 7000, "call_cost": 302}

	def test_the_totals_of_a_site_are_stored_and_shown_in_the_report(self):
		done = usage.collect_usage(reader=self.reader)
		self.assertIn(TENANT_OK, done["recorded"])
		self.assertIn(TENANT_DOWN, done["failed"])
		body = platform._usage_report(*[frappe.utils.get_first_day(frappe.utils.today())] * 2)
		row = next(r for r in body["rows"] if r["key"] == TENANT_OK)
		self.assertEqual(row["values"], [8, 61, 140, 7000])
		spend = platform._spend_report(*[frappe.utils.get_first_day(frappe.utils.today())] * 2)
		self.assertEqual(next(r for r in spend["rows"] if r["key"] == TENANT_OK)["values"], [140, 302.0])

	def test_the_stat_cards_equal_the_row_totals(self):
		usage.collect_usage(reader=self.reader)
		first = frappe.utils.get_first_day(frappe.utils.today())
		body = platform._usage_report(first, first)
		for index, stat in enumerate(body["stats"]):
			self.assertEqual(stat["value"], sum(r["values"][index] for r in body["rows"]))
		spend = platform._spend_report(first, first)
		self.assertEqual(spend["stats"][0]["value"], sum(r["values"][0] for r in spend["rows"]))
		self.assertAlmostEqual(spend["stats"][1]["value"], sum(r["values"][1] for r in spend["rows"]), 2)

	def test_a_command_answer_is_read_from_its_last_json_line(self):
		line = '{"month": "2026-12-01", "users": 3, "leads": 1, "calls": 0, "call_seconds": 0, "call_cost": 0.0}'
		self.assertEqual(usage.parse_totals("noise\n" + line + "\n")["users"], 3)
		with self.assertRaises(RuntimeError):
			usage.parse_totals("nothing useful")
