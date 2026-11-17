"""SOS-P2-04: the one consent function, its Consent Check record and the Consent enforcement setting."""

import re
from pathlib import Path

import frappe

from sellos.crm import consent, consent_check, lead_sources
from sellos.crm.test_consent import make_record
from sellos.crm.test_crm import CrmCase, as_user

STATUSES = (consent.UNKNOWN, consent.CONSENTED, consent.OPTED_OUT, consent.REGISTERED_DND)


class TestConsentCheck(CrmCase):
	def setUp(self):
		_, self.lead = self.make_lead()
		frappe.set_user("Administrator")
		frappe.db.set_single_value("SellOS Settings", "consent_enforcement", 0)

	def put_in_status(self, lead, status):
		if status == consent.CONSENTED:
			make_record(lead, "Consent")
		elif status == consent.OPTED_OUT:
			consent.record_opt_out(lead, "Phone call")
		elif status == consent.REGISTERED_DND:
			consent.record_dnd_result(lead, 1)
		self.assertEqual(consent.compute_status(lead), status)

	def lead_in(self, status, **extra):
		_, lead = self.make_lead(**extra)
		frappe.set_user("Administrator")
		self.put_in_status(lead, status)
		return lead

	def test_enforcement_is_off_by_default(self):
		self.assertEqual(frappe.get_meta("SellOS Settings").get_field("consent_enforcement").default, "0")
		self.assertFalse(consent_check.enforcement_on())

	def test_matrix_with_enforcement_off_everything_proceeds_and_is_recorded(self):
		for status in STATUSES:
			lead = self.lead_in(status)
			for channel in consent_check.CHANNELS:
				with self.subTest(status=status, channel=channel):
					result = consent_check.check_contact(lead, channel)
					self.assertTrue(result["proceed"])
					self.assertFalse(result["refused"])
					row = frappe.get_doc("Consent Check", result["check"])
					self.assertEqual((row.lead, row.channel, row.consent_status), (lead, channel, status))
					self.assertEqual(row.refused, 0)
					self.assertEqual(row.enforcement_on, 0)
					self.assertEqual(bool(row.warning), status != consent.CONSENTED)
					self.assertEqual(
						row.warning_level, {"Opted out": "red", "Consented": ""}.get(status, "amber")
					)

	def test_matrix_with_enforcement_on_only_consented_proceeds(self):
		frappe.db.set_single_value("SellOS Settings", "consent_enforcement", 1)
		for status in STATUSES:
			lead = self.lead_in(status)
			for channel in consent_check.CHANNELS:
				with self.subTest(status=status, channel=channel):
					result = consent_check.check_contact(lead, channel)
					ok = status == consent.CONSENTED
					self.assertEqual(result["proceed"], ok)
					row = frappe.get_doc("Consent Check", result["check"])
					self.assertEqual((row.refused, row.enforcement_on), (0 if ok else 1, 1))
					self.assertEqual(bool(row.reason), not ok)
					if not ok:
						self.assertIn(status, result["reason"])
						self.assertIn(channel, result["reason"])

	def test_a_bought_list_lead_proceeds_with_its_warning(self):
		for status in (consent.UNKNOWN, consent.REGISTERED_DND):
			lead = self.lead_in(status, source=lead_sources.BOUGHT_LIST)
			self.assertEqual(frappe.db.get_value("Lead", lead, "source"), lead_sources.BOUGHT_LIST)
			for channel in consent_check.CHANNELS:
				result = consent_check.check_contact(lead, channel)
				self.assertTrue(result["proceed"], (status, channel))
				self.assertTrue(result["warning"])

	def test_a_promotional_contact_on_the_022_number_is_a_warning_not_a_refusal(self):
		lead = self.lead_in(consent.CONSENTED)
		result = consent_check.check_contact(lead, "Call", purpose="Promotional", line="022")
		self.assertTrue(result["proceed"])
		self.assertIn("022", result["warning"])
		self.assertEqual(frappe.db.get_value("Consent Check", result["check"], "purpose"), "Promotional")
		plain = consent_check.check_contact(lead, "Call", purpose="Service", line="022")
		self.assertEqual(plain["warning"], "")

	def test_a_check_links_to_its_log_entry_once(self):
		result = consent_check.check_contact(self.lead, "Call")
		entries = [
			frappe.get_doc(
				{
					"doctype": "Lead Activity",
					"lead": self.lead,
					"activity_type": "Note",
					"activity_date": frappe.utils.now_datetime(),
					"notes": f"p204 {n}",
				}
			).insert(ignore_permissions=True)
			for n in (1, 2)
		]
		consent_check.link_log_entry(result["check"], "Lead Activity", entries[0].name)
		row = frappe.db.get_value("Consent Check", result["check"], ["reference_doctype", "reference_name"])
		self.assertEqual(tuple(row), ("Lead Activity", entries[0].name))
		with self.assertRaises(frappe.PermissionError):
			consent_check.link_log_entry(result["check"], "Lead Activity", entries[1].name)

	def test_a_check_is_never_edited_or_deleted(self):
		result = consent_check.check_contact(self.lead, "SMS")
		doc = frappe.get_doc("Consent Check", result["check"])
		doc.refused = 1
		with self.assertRaises(frappe.PermissionError):
			doc.save()
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("Consent Check", result["check"], force=True)

	def test_an_unknown_channel_is_refused_as_a_mistake(self):
		with self.assertRaises(frappe.ValidationError):
			consent_check.check_contact(self.lead, "Fax")

	def test_only_a_company_admin_changes_enforcement_and_the_change_is_logged(self):
		for key in ("agent", "channel_partner", "client", "sales_manager", "platform_admin", "basic"):
			as_user(key)
			with self.subTest(key=key), self.assertRaises(frappe.PermissionError):
				consent_check.set_consent_enforcement(1)
			with self.subTest(key=key), self.assertRaises(frappe.PermissionError):
				consent_check.get_consent_enforcement()
		frappe.set_user("Administrator")
		self.assertFalse(consent_check.enforcement_on())
		as_user("company_admin")
		self.assertEqual(consent_check.set_consent_enforcement(1), {"consent_enforcement": True})
		self.assertTrue(consent_check.enforcement_on())
		as_user("company_admin")
		consent_check.set_consent_enforcement(0)
		frappe.set_user("Administrator")
		logs = frappe.get_all(
			"Comment",
			filters={"reference_doctype": "SellOS Settings", "comment_type": "Info"},
			pluck="content",
			order_by="creation asc",
		)
		changes = [text for text in logs if "Consent enforcement" in text]
		self.assertEqual(len(changes), 2)
		self.assertIn(as_email("company_admin"), changes[0])
		self.assertIn("On", changes[0])
		self.assertIn("Off", changes[1])
		# a save that changes nothing about it writes no log
		frappe.get_doc("SellOS Settings").save(ignore_permissions=True)
		self.assertEqual(
			len(
				[
					text
					for text in frappe.get_all(
						"Comment",
						filters={"reference_doctype": "SellOS Settings", "comment_type": "Info"},
						pluck="content",
					)
					if "Consent enforcement" in text
				]
			),
			2,
		)

	def test_a_settings_save_by_another_role_cannot_change_enforcement(self):
		as_user("agent")
		doc = frappe.get_doc("SellOS Settings")
		doc.consent_enforcement = 1
		with self.assertRaises(frappe.PermissionError):
			doc.save(ignore_permissions=True)

	def test_an_agent_reads_checks_of_their_own_leads_only(self):
		result = consent_check.check_contact(self.lead, "Call")
		_, other = self.make_lead("company_admin")
		other_check = consent_check.check_contact(other, "Call")
		as_user("agent")
		names = frappe.get_list("Consent Check", pluck="name")
		self.assertIn(result["check"], names)
		self.assertNotIn(other_check["check"], names)
		for key in ("channel_partner", "client", "platform_admin"):
			as_user(key)
			with self.subTest(key=key), self.assertRaises(frappe.PermissionError):
				frappe.get_list("Consent Check", pluck="name")

	def test_no_module_but_the_one_function_refuses_on_consent(self):
		"""Consent is evaluated in sellos/crm/consent_check.py only. Elsewhere nothing reads the enforcement
		setting, builds a Consent Check, or refuses on a consent status."""
		root = Path(frappe.get_app_path("sellos"))
		allowed = {
			"crm/consent_check.py",
			"access/matrix.py",  # lists the two settings methods
			"sellos/doctype/sellos_settings/sellos_settings.py",
			"sellos/doctype/consent_check/consent_check.py",
		}
		refusing = re.compile(
			r"consent_enforcement|check_contact|"
			r"(throw|raise|return False)[^\n]*(consent_status|compute_status|CONSENTED|OPTED_OUT|REGISTERED_DND)"
		)
		offenders = []
		for path in root.rglob("*.py"):
			rel = path.relative_to(root).as_posix()
			if rel in allowed or "/test_" in f"/{rel}" or rel.startswith(("patches/", "tests/")):
				continue
			text = path.read_text(encoding="utf-8")
			if refusing.search(text):
				offenders.append(rel)
		self.assertEqual(offenders, [])


def as_email(key):
	from sellos.testing.users import TEST_USERS

	return TEST_USERS[key]["email"]
