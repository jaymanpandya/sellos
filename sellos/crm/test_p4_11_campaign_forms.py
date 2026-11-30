"""SOS-P4-11: campaign forms. The record, the permission check, the snippet and shortcode text (no key other
than the Lead intake key, no styling, no iframe) and the {company} wording substitution. Each test restores the
settings and keys it changes and removes the forms it makes (a test may delete: the application never does)."""

import frappe
from frappe.tests import IntegrationTestCase

from sellos.access import intake_keys
from sellos.access.partner_registrations import DEFAULT_WORDING
from sellos.access.registry import declared_methods
from sellos.access.roles import COMPANY_ADMIN
from sellos.crm import campaign_forms as cf
from sellos.crm import website_form
from sellos.testing.users import TEST_USERS, ensure_test_users

SETTINGS = "SellOS Settings"
COMPANY = "P411 Test Realty"


class CampaignFormCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		ensure_test_users()
		for field in ("consent_wording", "company_name"):
			old = frappe.db.get_single_value(SETTINGS, field)
			self.addCleanup(frappe.db.set_single_value, SETTINGS, field, old)
		frappe.db.set_single_value(SETTINGS, "consent_wording", "")
		frappe.db.set_single_value(SETTINGS, "company_name", COMPANY)
		frappe.clear_document_cache(SETTINGS, SETTINGS)
		self.addCleanup(frappe.clear_document_cache, SETTINGS, SETTINGS)
		self.addCleanup(self.remove_forms)
		self.tag = frappe.generate_hash(length=6)
		self.addCleanup(frappe.set_user, "Administrator")

	def remove_forms(self):
		frappe.set_user("Administrator")
		for name in frappe.get_all("Campaign Form", {"form_name": ["like", "P411 %"]}, pluck="name"):
			frappe.db.delete("Version", {"ref_doctype": "Campaign Form", "docname": name})
			frappe.db.delete("Campaign Form", {"name": name})

	def as_user(self, role):
		frappe.set_user(TEST_USERS[role]["email"])

	def make(self, **values):
		self.as_user("company_admin")
		values = {"form_name": f"P411 Form {self.tag}", "campaign_tag": f"p411-{self.tag}", **values}
		return cf.save_campaign_form(values)


class TestRecord(CampaignFormCase):
	"""SOS-P4-11: the Campaign Form record."""

	def test_a_form_has_its_fields_wording_tag_and_state(self):
		row = self.make(fields=["name", "phone", "email"], allowed_domains=["www.example.com"])
		self.assertEqual(row["status"], "Active")
		self.assertEqual(row["campaign_tag"], f"p411-{self.tag}")
		self.assertEqual(row["fields"], ["name", "phone", "email"])
		self.assertEqual(row["allowed_domains"], ["www.example.com"])
		self.assertEqual(
			frappe.db.get_value("Campaign Form", row["name"], "campaign_tag"), f"p411-{self.tag}"
		)

	def test_name_and_phone_are_always_asked(self):
		row = self.make(fields=["message"])
		self.assertEqual(row["fields"], ["name", "phone", "message"])
		self.assertEqual(self.make(form_name=f"P411 Other {self.tag}")["fields"], ["name", "phone"])

	def test_only_fields_the_website_endpoint_accepts_are_offered(self):
		self.as_user("company_admin")
		offered = cf.list_campaign_forms()["offered_fields"]
		self.assertEqual(
			offered, [f for f in ("name", "phone", "email", "message") if f in website_form.FIELDS]
		)
		for hidden in ("company_url", "consent_wording", "stop", "form", "key"):
			self.assertNotIn(hidden, offered)
		with self.assertRaises(frappe.ValidationError):
			self.make(fields=["name", "phone", "budget_from_made_up"])

	def test_a_form_needs_a_name_and_a_tag(self):
		with self.assertRaises(frappe.ValidationError):
			self.make(form_name=" ")
		with self.assertRaises(frappe.ValidationError):
			self.make(campaign_tag="")

	def test_a_form_name_is_used_once(self):
		self.make()
		with self.assertRaises(frappe.ValidationError):
			self.make()

	def test_an_unknown_value_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.make(owner="x")

	def test_a_form_is_active_or_off(self):
		row = self.make()
		self.assertEqual(cf.save_campaign_form({"status": "Off"}, row["name"])["status"], "Off")
		self.assertFalse(cf.is_accepting(row["name"]))
		self.assertTrue(cf.is_accepting(cf.save_campaign_form({"status": "Active"}, row["name"])["name"]))
		with self.assertRaises(frappe.ValidationError):
			cf.save_campaign_form({"status": "Paused"}, row["name"])

	def test_domains_are_cleaned_and_listed(self):
		row = self.make(
			allowed_domains="https://WWW.Example.com/page?x=1\nblog.example.com:8080, www.example.com"
		)
		self.assertEqual(row["allowed_domains"], ["www.example.com", "blog.example.com"])
		self.assertTrue(cf.domain_allowed(row["name"], "blog.example.com"))
		self.assertFalse(cf.domain_allowed(row["name"], "evil.example.org"))
		self.assertFalse(cf.domain_allowed(row["name"], "not a domain"))
		for bad in ("localhost", "exa mple.com", "javascript:alert(1)", "-bad.com"):
			with self.assertRaises(frappe.ValidationError):
				cf.clean_domain(bad)

	def test_a_form_with_no_domain_is_allowed_nowhere(self):
		row = self.make()
		self.assertFalse(cf.domain_allowed(row["name"], "www.example.com"))

	def test_a_change_is_tracked(self):
		# Frappe skips versions in tests unless asked, so this saves with ignore_version=False.
		self.assertTrue(frappe.get_meta("Campaign Form").track_changes)
		row = self.make()
		doc = frappe.get_doc("Campaign Form", row["name"])
		doc.campaign_tag = f"p411-changed-{self.tag}"
		doc.save(ignore_version=False)
		self.assertTrue(frappe.db.exists("Version", {"ref_doctype": "Campaign Form", "docname": row["name"]}))


class TestArchive(CampaignFormCase):
	"""SOS-P4-11: nothing is deleted, a form is archived."""

	def test_archiving_keeps_the_form_and_it_submits_nothing(self):
		row = self.make()
		archived = cf.archive_campaign_form(row["name"])
		self.assertEqual(archived["archived"], 1)
		self.assertTrue(archived["archived_on"])
		self.assertTrue(frappe.db.exists("Campaign Form", row["name"]))
		self.assertFalse(cf.is_accepting(row["name"]))
		self.assertNotIn(row["name"], [f["name"] for f in cf.list_campaign_forms()["forms"]])
		self.assertIn(row["name"], [f["name"] for f in cf.list_campaign_forms(1)["forms"]])

	def test_an_archived_form_is_not_changed_until_restored(self):
		row = self.make()
		cf.archive_campaign_form(row["name"])
		with self.assertRaises(frappe.ValidationError):
			cf.save_campaign_form({"status": "Off"}, row["name"])
		restored = cf.restore_campaign_form(row["name"])
		self.assertEqual(restored["archived"], 0)
		self.assertTrue(cf.is_accepting(row["name"]))

	def test_no_role_may_delete_a_form(self):
		row = self.make()
		for role in ("company_admin", "agent", "platform_admin"):
			self.as_user(role)
			with self.assertRaises(frappe.PermissionError):
				frappe.delete_doc("Campaign Form", row["name"])
		frappe.set_user("Administrator")
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc("Campaign Form", row["name"]).delete()
		self.assertTrue(frappe.db.exists("Campaign Form", row["name"]))

	def test_the_record_gives_no_role_but_the_company_admin_any_permission_and_no_export(self):
		perms = frappe.get_meta("Campaign Form").permissions
		self.assertEqual([p.role for p in perms], [COMPANY_ADMIN])
		self.assertFalse(perms[0].delete or perms[0].export)


class TestPermissions(CampaignFormCase):
	"""SOS-P4-11: only a Company Admin builds forms."""

	METHODS = (
		"list_campaign_forms",
		"save_campaign_form",
		"archive_campaign_form",
		"restore_campaign_form",
		"campaign_form_snippets",
		"rotate_campaign_key",
	)

	def test_every_method_is_declared_for_the_company_admin_only(self):
		registry = declared_methods()
		for method in self.METHODS:
			self.assertEqual(
				registry[f"sellos.crm.campaign_forms.{method}"], frozenset({COMPANY_ADMIN}), method
			)

	def test_other_roles_are_refused(self):
		row = self.make()
		calls = (
			lambda: cf.list_campaign_forms(),
			lambda: cf.save_campaign_form({"form_name": "P411 Nope", "campaign_tag": "x"}),
			lambda: cf.archive_campaign_form(row["name"]),
			lambda: cf.restore_campaign_form(row["name"]),
			lambda: cf.campaign_form_snippets(row["name"]),
			lambda: cf.rotate_campaign_key(),
		)
		for role in ("agent", "channel_partner", "client", "sales_manager", "platform_admin", "basic"):
			self.as_user(role)
			for call in calls:
				with self.assertRaises(frappe.PermissionError, msg=role):
					call()
		frappe.set_user("Administrator")
		self.assertFalse(frappe.db.exists("Campaign Form", {"form_name": "P411 Nope"}))


class TestWording(CampaignFormCase):
	"""SOS-P4-11 and SOS-N22: the wording defaults to the company setting and shows the company name."""

	def test_a_form_without_wording_takes_the_company_setting(self):
		row = self.make()
		self.assertEqual(row["consent_wording"], DEFAULT_WORDING)
		self.assertEqual(row["consent_wording_shown"], DEFAULT_WORDING.replace("{company}", COMPANY))
		self.assertNotIn("{company}", row["consent_wording_shown"])
		self.assertIn(COMPANY, row["consent_wording_shown"])

	def test_the_screen_is_given_the_company_name_for_its_preview(self):
		self.as_user("company_admin")
		self.assertEqual(cf.list_campaign_forms()["company_name"], COMPANY)

	def test_a_company_setting_is_the_default(self):
		frappe.db.set_single_value(SETTINGS, "consent_wording", "P411 setting: {company} may call me.")
		frappe.clear_document_cache(SETTINGS, SETTINGS)
		row = self.make()
		self.assertEqual(row["consent_wording_shown"], f"P411 setting: {COMPANY} may call me.")
		self.assertEqual(cf.list_campaign_forms()["default_wording"], "P411 setting: {company} may call me.")

	def test_the_forms_own_wording_is_kept_and_the_raw_text_is_stored(self):
		row = self.make(consent_wording="P411 own: {company} and {x} may write.")
		self.assertEqual(row["consent_wording"], "P411 own: {company} and {x} may write.")
		self.assertEqual(row["consent_wording_shown"], f"P411 own: {COMPANY} and {{x}} may write.")

	def test_a_form_with_no_company_name_says_the_company(self):
		frappe.db.set_single_value(SETTINGS, "company_name", "")
		frappe.clear_document_cache(SETTINGS, SETTINGS)
		self.assertIn("the company", self.make()["consent_wording_shown"])


class TestSnippets(CampaignFormCase):
	"""SOS-P4-11: the snippet and the shortcode carry the Lead intake key and no other, no styling, no iframe."""

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		old = frappe.get_all("Intake Key", {"active": 1}, pluck="name")
		for name in old:
			self.addCleanup(frappe.db.set_value, "Intake Key", name, "active", 1)
		self.lead_key = intake_keys.make_key(intake_keys.LEAD_INTAKE, "P411 lead", replace=True)
		self.listings_key = intake_keys.make_key(intake_keys.LISTINGS_READ, "P411 listings")
		self.addCleanup(self.switch_off_keys)

	def switch_off_keys(self):
		for label in ("P411 lead", "P411 listings", "Website form"):
			for name in frappe.get_all("Intake Key", {"key_label": label}, pluck="name"):
				frappe.db.set_value("Intake Key", name, "active", 0)

	def texts(self, snippets):
		return (snippets["embed"], snippets["shortcode_code"], snippets["shortcode"])

	def test_the_snippet_is_a_div_and_one_script_tag_with_no_iframe_or_styling(self):
		row = self.make()
		self.as_user("company_admin")
		snippets = cf.campaign_form_snippets(row["name"], self.lead_key)
		embed = snippets["embed"]
		self.assertEqual(embed.count("<div"), 1)
		self.assertEqual(embed.count("<script"), 1)
		self.assertEqual(embed.count("</script>"), 1)
		self.assertIn(f'data-sellos-form="{row["name"]}"', embed)
		self.assertIn('class="sellos-campaign-form"', embed)
		for text in self.texts(snippets):
			lowered = text.lower()
			self.assertNotIn("iframe", lowered)
			self.assertNotIn("style", lowered)
			self.assertNotIn("<link", lowered)

	def test_the_snippet_carries_the_lead_intake_key_and_no_other(self):
		row = self.make()
		self.as_user("company_admin")
		snippets = cf.campaign_form_snippets(row["name"], self.lead_key)
		self.assertTrue(snippets["has_key"])
		self.assertIn(self.lead_key, snippets["embed"])
		self.assertIn(self.lead_key, snippets["shortcode_code"])
		for text in self.texts(snippets):
			self.assertNotIn(self.listings_key, text)
			self.assertNotIn(intake_keys.hash_key(self.lead_key), text)

	def test_a_key_that_is_not_the_live_lead_intake_key_is_refused(self):
		row = self.make()
		self.as_user("company_admin")
		for bad in (self.listings_key, "not-a-key", "x" * 500):
			with self.assertRaises(frappe.ValidationError):
				cf.campaign_form_snippets(row["name"], bad)

	def test_without_the_key_the_snippet_holds_a_placeholder_never_a_key(self):
		row = self.make()
		self.as_user("company_admin")
		snippets = cf.campaign_form_snippets(row["name"])
		self.assertFalse(snippets["has_key"])
		for text in self.texts(snippets)[:2]:
			self.assertIn(cf.KEY_PLACEHOLDER, text)
			self.assertNotIn(self.lead_key, text)
			self.assertNotIn(self.listings_key, text)

	def test_the_shortcode_registers_in_the_theme_and_uses_the_form(self):
		row = self.make()
		self.as_user("company_admin")
		snippets = cf.campaign_form_snippets(row["name"], self.lead_key)
		self.assertEqual(snippets["shortcode"], f'[sellos_form id="{row["name"]}"]')
		code = snippets["shortcode_code"]
		self.assertIn("add_shortcode( 'sellos_form'", code)
		self.assertLessEqual(len(code.splitlines()), 8)  # a few lines
		self.assertIn("<script", code)
		self.assertNotIn("<iframe", code)

	def test_the_script_is_loaded_from_this_company_site(self):
		self.assertTrue(cf.script_url().endswith("/assets/sellos/campaign-form.js"))

	def test_rotating_the_key_returns_it_once_with_a_warning_and_new_snippets(self):
		row = self.make()
		self.as_user("company_admin")
		result = cf.rotate_campaign_key()
		self.assertFalse(intake_keys.key_valid(self.lead_key, intake_keys.LEAD_INTAKE))
		self.assertTrue(intake_keys.key_valid(result["key"], intake_keys.LEAD_INTAKE))
		self.assertIn("must be updated", result["warning"])
		self.assertIn(result["key"], result["snippets"][row["name"]]["embed"])
		self.assertNotIn(self.listings_key, result["snippets"][row["name"]]["embed"])
		self.assertTrue(intake_keys.key_valid(self.listings_key, intake_keys.LISTINGS_READ))
		# the key is not stored: the next read holds the placeholder
		self.assertFalse(cf.campaign_form_snippets(row["name"])["has_key"])
		self.assertEqual(cf.list_campaign_forms()["rotate_warning"], result["warning"])
		self.assertEqual(frappe.db.count("Intake Key", {"key_hash": intake_keys.hash_key(result["key"])}), 1)
		for doc in frappe.get_all("Intake Key", fields=["key_hash"]):
			self.assertNotEqual(doc.key_hash, result["key"])
