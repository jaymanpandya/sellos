"""SOS-P2-04: the one consent function, its Consent Check record and the company setting."""

import ast
import json
from pathlib import Path

import frappe

from sellos.crm import api, consent
from sellos.crm.test_consent import make_record
from sellos.crm.test_crm import CrmCase, as_user
from sellos.telephony import router
from sellos.telephony.provider import FakeProvider
from sellos.tests import phones

LANDLINE = f"{phones.in_mobile(4401)[:3]}22{phones.in_mobile(4401)[-8:]}"
STATUSES = ("Consented", "Unknown", "Opted out", "Registered DND")
CHANNELS = ("Call", "SMS", "WhatsApp")
APP = Path(__file__).resolve().parents[1]


def put_in_status(lead, status):
	frappe.set_user("Administrator")
	if status == "Consented":
		make_record(lead, "Consent")
	elif status == "Opted out":
		consent.record_opt_out(lead, "Phone call")
	elif status == "Registered DND":
		consent.record_dnd_result(lead, True)
	assert consent.compute_status(lead) == status


class TestConsentCheck(CrmCase):
	"""SOS-P2-04: every call, SMS and WhatsApp send goes through check_contact."""

	def lead_in(self, status, **extra):
		_, lead = self.make_lead(**extra)
		put_in_status(lead, status)
		return lead

	def test_enforcement_is_off_by_default(self):
		self.assertFalse(consent.enforcement_on())
		self.assertEqual(frappe.get_meta("SellOS Settings").get_field("consent_enforcement").default, "0")

	def test_matrix_with_enforcement_off_every_contact_proceeds_and_is_recorded(self):
		for status in STATUSES:
			lead = self.lead_in(status)
			for channel in CHANNELS:
				with self.subTest(status=status, channel=channel):
					result = consent.check_contact(lead, channel, "Service")
					self.assertTrue(result.proceed)
					self.assertFalse(result.refused)
					row = frappe.db.get_value(
						"Consent Check",
						result.check,
						["lead", "channel", "consent_status", "warning", "enforcement", "refused", "reason"],
						as_dict=True,
					)
					self.assertEqual(
						(row.lead, row.channel, row.consent_status, row.enforcement, row.refused, row.reason),
						(lead, channel, status, "Off", 0, ""),
					)
					self.assertEqual(row.warning, result.warning)
					self.assertEqual(bool(row.warning), status != "Consented")

	def test_matrix_with_enforcement_on_only_consented_proceeds(self):
		for status in STATUSES:
			lead = self.lead_in(status)
			frappe.set_user("Administrator")
			consent.set_enforcement(1)
			for channel in CHANNELS:
				with self.subTest(status=status, channel=channel):
					result = consent.check_contact(lead, channel, "Service")
					self.assertEqual(result.proceed, status == "Consented")
					row = frappe.db.get_value(
						"Consent Check", result.check, ["enforcement", "refused", "reason"], as_dict=True
					)
					self.assertEqual(row.enforcement, "On")
					self.assertEqual(bool(row.refused), status != "Consented")
					if status == "Consented":
						self.assertEqual(row.reason, "")
					else:
						self.assertIn(channel, row.reason)
						self.assertIn(status, row.reason)
						self.assertEqual(row.reason, result.reason)

	def test_opted_out_is_a_red_warning_and_does_not_block(self):
		lead = self.lead_in("Opted out")
		result = consent.check_contact(lead, "WhatsApp")
		self.assertEqual(result.level, "red")
		self.assertTrue(result.proceed)
		self.assertIn("Opted out", result.warning)

	def test_a_bought_list_lead_proceeds_with_its_warning(self):
		for status in ("Unknown", "Registered DND"):
			lead = self.lead_in(status, source="Bought list")
			self.assertEqual(frappe.db.get_value("Lead", lead, "source"), "Bought list")
			for channel in CHANNELS:
				with self.subTest(status=status, channel=channel):
					result = consent.check_contact(lead, channel, "Service")
					self.assertTrue(result.proceed)
					self.assertEqual(result.level, "amber")
					self.assertTrue(result.warning)

	def test_a_promotional_call_is_a_warning_never_a_refusal(self):
		lead = self.lead_in("Consented")
		result = consent.check_contact(lead, "Call", "promotional")
		self.assertTrue(result.proceed)
		self.assertIn("promotional", result.warning)
		self.assertEqual(frappe.db.get_value("Consent Check", result.check, "purpose"), "Promotional")
		frappe.set_user("Administrator")
		consent.set_enforcement(1)
		self.assertTrue(consent.check_contact(lead, "Call", "Promotional").proceed)
		self.assertEqual(consent.check_contact(lead, "SMS", "Promotional").warning, "")

	def test_unknown_channel_is_rejected(self):
		lead = self.lead_in("Unknown")
		with self.assertRaises(frappe.ValidationError):
			consent.check_contact(lead, "Email")

	def test_the_check_can_be_linked_to_its_log_entry(self):
		lead = self.lead_in("Unknown")
		result = consent.check_contact(lead, "Call", "Service")
		consent.link_check(result.check, "Lead", lead)
		row = frappe.db.get_value(
			"Consent Check", result.check, ["reference_doctype", "reference_name"], as_dict=True
		)
		self.assertEqual((row.reference_doctype, row.reference_name), ("Lead", lead))

	def test_dial_lead_places_the_call_with_enforcement_off(self):
		lead = self.lead_in("Unknown")
		out = router.dial_lead(
			FakeProvider("FAKEOK1", "token"), lead, "Service", "https://a.example/a", from_number=LANDLINE
		)
		self.assertFalse(out.refused)
		self.assertTrue(out.placed.call_id.startswith("fake-"))
		self.assertEqual(frappe.db.get_value("Consent Check", out.check.check, "consent_status"), "Unknown")

	def test_dial_lead_with_enforcement_on_refuses_logs_and_explains(self):
		lead = self.lead_in("Unknown")
		consent.set_enforcement(1)
		out = router.dial_lead(
			FakeProvider("FAKEOK1", "token"), lead, "Service", "https://a.example/a", from_number=LANDLINE
		)
		self.assertTrue(out.refused)
		self.assertIsNone(out.placed)
		self.assertIn("Consent enforcement is On", out.reason)
		self.assertEqual(frappe.db.get_value("Consent Check", out.check.check, "refused"), 1)

	def test_dial_lead_with_enforcement_on_places_a_consented_lead(self):
		lead = self.lead_in("Consented")
		consent.set_enforcement(1)
		out = router.dial_lead(
			FakeProvider("FAKEOK1", "token"), lead, "Service", "https://a.example/a", from_number=LANDLINE
		)
		self.assertFalse(out.refused)
		self.assertTrue(out.placed.call_id)

	def test_only_a_company_admin_changes_the_setting_and_every_change_is_logged(self):
		as_user("company_admin")
		self.assertEqual(api.get_consent_settings(), {"consent_enforcement": False})
		self.assertEqual(api.save_consent_enforcement(1), {"consent_enforcement": True})
		self.assertTrue(consent.enforcement_on())
		self.assertEqual(api.save_consent_enforcement(0), {"consent_enforcement": False})
		frappe.set_user("Administrator")
		versions = frappe.get_all("Version", filters={"ref_doctype": "SellOS Settings"}, pluck="data")
		self.assertTrue(versions, "no version row")
		changed = [json.loads(data)["changed"] for data in versions]
		values = [c[1:] for rows in changed for c in rows if c[0] == "consent_enforcement"]
		self.assertIn(["0", "1"], [[str(a), str(b)] for a, b in values])
		self.assertIn(["1", "0"], [[str(a), str(b)] for a, b in values])
		for key in ("agent", "sales_manager", "channel_partner", "platform_admin"):
			with self.subTest(role=key):
				as_user(key)
				with self.assertRaises(frappe.PermissionError):
					api.save_consent_enforcement(1)
				with self.assertRaises(frappe.PermissionError):
					api.get_consent_settings()
		# the setting itself refuses anyone else, even through the document
		as_user("platform_admin")
		doc = frappe.get_doc("SellOS Settings")
		doc.consent_enforcement = 1
		doc.flags.ignore_permissions = True
		with self.assertRaises(frappe.PermissionError):
			doc.save()
		frappe.set_user("Administrator")
		self.assertFalse(consent.enforcement_on())

	def test_a_consent_check_is_never_deleted(self):
		lead = self.lead_in("Unknown")
		result = consent.check_contact(lead, "SMS")
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("Consent Check", result.check, ignore_permissions=True, force=True)
		self.assertTrue(frappe.get_meta("Consent Check").track_changes)

	def test_no_module_but_the_one_function_refuses_on_consent(self):
		"""No `if` on a consent status that raises or throws, outside consent.py (SOS-P2-04)."""
		markers = (
			"consent_status",
			"compute_status",
			"consent_view",
			"consented",
			"opted_out",
			"registered_dnd",
		)
		found = []
		for path in sorted(APP.rglob("*.py")):
			rel = path.relative_to(APP)
			if (
				path.name == "consent.py"
				or path.name.startswith("test_")
				or rel.parts[0] in ("tests", "testing", "patches")
			):
				continue
			tree = ast.parse(path.read_text(encoding="utf-8"))
			for node in ast.walk(tree):
				if not isinstance(node, ast.If | ast.IfExp | ast.Assert):
					continue
				test = ast.unparse(node.test).lower()
				if not any(m in test for m in markers):
					continue
				body = ast.unparse(node).lower()
				if "raise " in body or ".throw(" in body or "providererror" in body:
					found.append(f"{rel}:{node.lineno}")
		self.assertEqual(found, [], "only sellos/crm/consent.py may refuse on consent")
