"""SOS-P4-12: a campaign form on the company's website makes a tagged lead. The submit is the website lead
endpoint of SOS-P1-09, extended with the form id and the UTM details. A valid submission makes a lead with the
campaign and UTM details and a Consent Record with the wording shown (company name filled in); a wrong domain, no
origin, an Off, archived or unknown form, a bad key, a filled honeypot, an unknown field, an over long detail, an
oversized body and a flood are each refused or ignored as the rules say, and writes nothing. Numbers come from
sellos.tests.phones, the keys are made by the code under test."""

import hashlib
import json

import frappe
from frappe.tests import IntegrationTestCase
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from sellos.access import intake_keys, public_intake
from sellos.access.test_webhook_guest_guard import (
	REQUIRED_INTAKE_CHECKS,
	guest_methods_in_sellos,
	registered_intakes,
	registered_keyed_intakes,
	registered_listings_feeds,
	registered_webhooks,
)
from sellos.crm import campaign_forms as cf
from sellos.crm import consent, website_form
from sellos.crm.test_p1_09_website_form import SUBMIT, counts
from sellos.testing.users import TEST_USERS, ensure_test_users
from sellos.tests import phones

SETTINGS = "SellOS Settings"
COMPANY = "P412 Test Realty"
SITE = "www.p412-example.com"
RAW_WORDING = "I agree that {company} may contact me about this campaign."
UTM = {
	"utm_source": "google",
	"utm_medium": "cpc",
	"utm_campaign": "spring-launch",
	"utm_term": "2 bhk baner",
	"utm_content": "banner-a",
}


def post(body, address, origin=None, referer=None):
	headers = {}
	if origin:
		headers["Origin"] = origin
	if referer:
		headers["Referer"] = referer
	environ = EnvironBuilder(
		method="POST",
		path=f"/api/method/{SUBMIT}",
		base_url="https://tenant.example",
		data=json.dumps(body),
		content_type="application/json",
		headers=headers,
	)
	frappe.local.request = Request(environ.get_environ())
	frappe.local.request_ip = address
	frappe.local.response = frappe._dict()
	frappe.set_user("Guest")
	frappe.local.form_dict = frappe._dict(body)
	try:
		message = website_form.submit_website_lead()
	finally:
		frappe.set_user("Administrator")
	return message, frappe.local.response.get("http_status_code")


class CampaignSubmitCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		ensure_test_users()
		for field in ("consent_wording", "company_name"):
			old = frappe.db.get_single_value(SETTINGS, field)
			self.addCleanup(frappe.db.set_single_value, SETTINGS, field, old)
		frappe.db.set_single_value(SETTINGS, "company_name", COMPANY)
		frappe.clear_document_cache(SETTINGS, SETTINGS)
		self.addCleanup(frappe.clear_document_cache, SETTINGS, SETTINGS)
		self.addCleanup(self.remove_forms)
		self.addCleanup(frappe.set_user, "Administrator")
		self.key = intake_keys.make_key(intake_keys.LEAD_INTAKE, "P412 test", replace=True)
		self.tag = "p412-" + frappe.generate_hash(length=6)
		seed = 9000 + int(hashlib.sha256(self.id().encode()).hexdigest()[:6], 16) % 900000
		self.person = phones.in_mobile(seed)
		self.form_id = self.make_form()

	def remove_forms(self):
		frappe.set_user("Administrator")
		for name in frappe.get_all("Campaign Form", {"form_name": ["like", "P412 %"]}, pluck="name"):
			frappe.db.delete("Version", {"ref_doctype": "Campaign Form", "docname": name})
			frappe.db.delete("Campaign Form", {"name": name})

	def make_form(self, **values):
		frappe.set_user(TEST_USERS["company_admin"]["email"])
		values = {
			"form_name": f"P412 Form {frappe.generate_hash(length=6)}",
			"campaign_tag": self.tag,
			"fields": ["name", "phone", "email"],
			"consent_wording": RAW_WORDING,
			"allowed_domains": [SITE],
			**values,
		}
		name = cf.save_campaign_form(values)["name"]
		frappe.set_user("Administrator")
		return name

	def address(self):
		return f"198.51.{int(frappe.generate_hash(length=2), 16) % 250}.{int(frappe.generate_hash(length=2), 16) % 250}"

	def body(self, **extra):
		shown = cf.render_wording(RAW_WORDING)
		body = {
			"key": self.key,
			"name": "P412 Visitor",
			"phone": self.person,
			"campaign_form": self.form_id,
			"consent_wording": shown,
			"form": f"{SITE}/landing",
			**UTM,
		}
		body.update(extra)
		return body

	def submit(self, origin=f"https://{SITE}", referer=None, address=None, **extra):
		return post(self.body(**extra), address or self.address(), origin=origin, referer=referer)

	def lead(self):
		client = frappe.db.get_value("Client", {"phone_key": self.person}, "name")
		return frappe.db.get_value("Lead", {"client": client}, "name") if client else None

	def assert_refused_and_nothing_written(self, **kwargs):
		before = counts()
		message, status = self.submit(**kwargs)
		self.assertEqual(status, 400)
		self.assertEqual(message, public_intake.BAD_FORM_ANSWER)
		self.assertEqual(counts(), before)
		self.assertIsNone(self.lead())


class TestValidSubmission(CampaignSubmitCase):
	"""SOS-P4-12: a submission from an allowed page."""

	def test_it_makes_a_lead_with_the_campaign_and_utm_details_and_a_consent_record(self):
		before = counts()
		message, status = self.submit()
		self.assertIsNone(status)
		self.assertEqual(set(message), {"thank_you", "reference"})
		after = counts()
		self.assertEqual(after["Lead"], before["Lead"] + 1)
		self.assertEqual(after["Consent Record"], before["Consent Record"] + 1)
		lead = frappe.get_doc("Lead", self.lead())
		self.assertEqual(lead.campaign, self.tag)
		self.assertEqual(lead.source, "Website")
		self.assertEqual(lead.consent_status, consent.CONSENTED)
		for key, value in UTM.items():
			self.assertEqual(lead.get(key), value)
		record = frappe.get_all("Consent Record", {"lead": lead.name}, ["evidence_link", "basis"])
		self.assertEqual(len(record), 1)
		self.assertTrue(record[0].evidence_link.startswith("/private/files/"))
		file = frappe.get_doc("File", {"file_url": record[0].evidence_link})
		self.assertTrue(file.is_private)
		evidence = json.loads(file.get_content())
		self.assertEqual(evidence["wording"], f"I agree that {COMPANY} may contact me about this campaign.")
		self.assertNotIn("{company}", evidence["wording"])
		self.assertTrue(evidence["wording_version"])
		self.assertTrue(evidence["shown_and_submitted_on"])
		self.assertTrue(evidence["address"])
		self.assertEqual(evidence["campaign_form"], self.form_id)
		self.assertEqual(evidence["origin"], f"https://{SITE}")

	def test_a_company_placeholder_in_the_wording_sent_is_filled_in(self):
		self.submit(consent_wording=RAW_WORDING)
		record = frappe.get_all("Consent Record", {"lead": self.lead()}, pluck="evidence_link")
		evidence = json.loads(frappe.get_doc("File", {"file_url": record[0]}).get_content())
		self.assertEqual(evidence["wording"], f"I agree that {COMPANY} may contact me about this campaign.")

	def test_the_referer_alone_may_name_the_page(self):
		_message, status = self.submit(origin=None, referer=f"https://{SITE}/landing?utm_source=x")
		self.assertIsNone(status)
		self.assertTrue(self.lead())

	def test_the_plain_website_form_still_works_with_no_form_id(self):
		body = self.body()
		for key in ("campaign_form", *UTM):
			del body[key]
		_message, status = post(body, self.address())  # no Origin or Referer needed
		self.assertIsNone(status)
		lead = frappe.get_doc("Lead", self.lead())
		self.assertEqual(lead.campaign, website_form.CAMPAIGN)
		self.assertFalse(lead.utm_source)

	def test_a_known_lead_keeps_its_campaign_and_is_filled_in_where_blank_with_a_tracked_change(self):
		self.submit()
		lead = self.lead()
		frappe.db.set_value("Lead", lead, {"utm_term": "", "utm_content": ""})
		self.submit(utm_source="bing", utm_term="villa", utm_content="b", campaign_form=self.form_id)
		doc = frappe.get_doc("Lead", lead)
		self.assertEqual(doc.campaign, self.tag)
		self.assertEqual(doc.utm_source, "google")  # first touch is kept
		self.assertEqual(doc.utm_term, "villa")
		self.assertEqual(doc.utm_content, "b")
		self.assertEqual(frappe.db.count("Lead", {"name": lead}), 1)

	def test_the_utm_details_are_change_tracked_like_every_crm_field(self):
		self.assertTrue(frappe.get_meta("Lead").track_changes)
		for key in UTM:
			self.assertTrue(frappe.get_meta("Lead").has_field(key), key)


class TestRefusals(CampaignSubmitCase):
	"""SOS-P4-12: every refusal is the same short answer and writes nothing."""

	def test_a_page_that_is_not_on_the_forms_domains(self):
		self.assert_refused_and_nothing_written(origin="https://evil.example.org")

	def test_a_page_whose_name_only_ends_like_an_allowed_domain(self):
		self.assert_refused_and_nothing_written(origin=f"https://evil-{SITE}.attacker.org")

	def test_no_origin_and_no_referer(self):
		self.assert_refused_and_nothing_written(origin=None, referer=None)

	def test_one_wrong_header_among_two_refuses(self):
		self.assert_refused_and_nothing_written(origin=f"https://{SITE}", referer="https://evil.example.org/")

	def test_a_form_with_no_domains_is_allowed_nowhere(self):
		self.form_id = self.make_form(allowed_domains=[])
		self.assert_refused_and_nothing_written()

	def test_an_off_form(self):
		frappe.set_user(TEST_USERS["company_admin"]["email"])
		cf.save_campaign_form({"status": "Off"}, self.form_id)
		frappe.set_user("Administrator")
		self.assert_refused_and_nothing_written()

	def test_an_archived_form(self):
		frappe.set_user(TEST_USERS["company_admin"]["email"])
		cf.archive_campaign_form(self.form_id)
		frappe.set_user("Administrator")
		self.assert_refused_and_nothing_written()

	def test_an_unknown_form_id(self):
		self.assert_refused_and_nothing_written(campaign_form="nosuchform")

	def test_a_bad_key_gets_the_same_answer(self):
		self.assert_refused_and_nothing_written(key="not-the-key")

	def test_the_answers_are_all_the_same(self):
		answers = {
			self.submit(origin="https://evil.example.org")[0],
			self.submit(campaign_form="nosuchform")[0],
			self.submit(key="wrong")[0],
			self.submit(surprise="x")[0],
		}
		self.assertEqual(answers, {public_intake.BAD_FORM_ANSWER})

	def test_an_unknown_field(self):
		self.assert_refused_and_nothing_written(surprise="x")

	def test_a_utm_detail_that_is_too_long_or_not_text(self):
		self.assert_refused_and_nothing_written(utm_source="x" * 201)
		self.assert_refused_and_nothing_written(utm_medium=["a"])

	def test_a_filled_honeypot_is_thanked_and_writes_nothing(self):
		before = counts()
		message, status = self.submit(company_url="http://spam.example")
		self.assertIsNone(status)
		self.assertEqual(set(message), {"thank_you", "reference"})
		self.assertEqual(counts(), before)

	def test_an_oversized_body(self):
		before = counts()
		_message, status = self.submit(message="x" * (website_form.MAX_BODY_BYTES + 10))
		self.assertEqual(status, 413)
		self.assertEqual(counts(), before)

	def test_a_flood_is_rate_limited_and_writes_nothing(self):
		address = self.address()
		limit = website_form.PER_ADDRESS_PER_MINUTE
		statuses = [
			post({"key": "flood", "name": "x", "phone": self.person}, address)[1] for _n in range(limit + 2)
		]
		self.assertEqual(statuses.count(429), 2)
		before = counts()
		message, status = self.submit(address=address)
		self.assertEqual((message, status), ("rate limited", 429))
		self.assertEqual(counts(), before)


class TestStillOneKindOfGuestMethod(CampaignSubmitCase):
	"""SOS-P4-12: no new guest method and no new registry; the domain check is a declared check."""

	def test_the_submit_declares_the_gate_and_every_check_and_nothing_new_is_a_guest_method(self):
		guests = guest_methods_in_sellos()  # imports every module, so every registry is filled
		checks = registered_intakes()[SUBMIT]
		for name in REQUIRED_INTAKE_CHECKS:
			self.assertTrue(checks.get(name), name)
		self.assertIn("allowed website domains", checks["form_gate"])
		self.assertIn("campaign_form", checks["field_validation"])
		registered = {
			**registered_webhooks(),
			**registered_intakes(),
			**registered_listings_feeds(),
			**registered_keyed_intakes(),
		}
		self.assertEqual([m for m in guests if m not in registered], [])
		self.assertEqual([m for m in guests if "campaign" in m], [], "the campaign form adds no method")

	def test_a_gate_must_be_declared_in_words(self):
		with self.assertRaises(ValueError):
			public_intake.public_intake(
				fields={"a": public_intake.Field()},
				honeypot_field="h",
				max_body_bytes=1,
				rate_limit_per_address=1,
				rate_limit_per_tenant=1,
				consent_evidence="x",
				calls_intake="sellos.crm.intake.take",
				gate=lambda fields, origins: True,
			)

	def test_the_snippet_carries_the_fields_and_the_wording_as_shown(self):
		embed = cf.embed_snippet(self.form_id)
		self.assertIn('data-sellos-fields="name,phone,email"', embed)
		self.assertIn(f"I agree that {COMPANY} may contact me", embed)
		self.assertNotIn("{company}", embed)
		self.assertIn(self.form_id, cf.wordpress_code(self.form_id))
		self.assertIn("data-sellos-wording", cf.wordpress_code(self.form_id))

	def test_the_script_is_a_static_file_that_sets_no_cookie_and_reads_no_record(self):
		from pathlib import Path

		script = (Path(frappe.get_app_path("sellos")) / "public" / "campaign-form.js").read_text()
		self.assertIn(website_form.SUBMIT_PATH, script)
		self.assertIn('credentials: "omit"', script)
		self.assertNotIn("document.cookie", script)
		self.assertNotIn("/api/resource", script)
		self.assertTrue(cf.SCRIPT_PATH.endswith("/campaign-form.js"))


class TestRegressionSeedAndFixtures(CampaignSubmitCase):
	"""SOS-P4-12: the regression forms and the fixtures the browser spec uses."""

	def test_the_seed_makes_both_forms_once_and_the_first_is_allowed_on_this_site(self):
		from sellos.tests import ui_fixtures

		admin = TEST_USERS["company_admin"]["email"]
		self.addCleanup(self.remove_regression_forms)
		ui_fixtures._seed_campaign_forms(admin)
		ui_fixtures._seed_campaign_forms(admin)
		for name, tag in (
			(ui_fixtures.REGRESSION_CAMPAIGN_FORM, "regression-campaign"),
			(ui_fixtures.REGRESSION_CAMPAIGN_ELSEWHERE, "regression-elsewhere"),
		):
			rows = frappe.get_all("Campaign Form", {"form_name": name}, ["name", "campaign_tag", "status"])
			self.assertEqual([(r.campaign_tag, r.status) for r in rows], [(tag, "Active")])
		first = frappe.db.get_value("Campaign Form", {"form_name": ui_fixtures.REGRESSION_CAMPAIGN_FORM})
		self.assertTrue(cf.domain_allowed(first, frappe.local.site))
		elsewhere = frappe.db.get_value(
			"Campaign Form", {"form_name": ui_fixtures.REGRESSION_CAMPAIGN_ELSEWHERE}
		)
		self.assertFalse(cf.domain_allowed(elsewhere, frappe.local.site))

	def remove_regression_forms(self):
		for name in frappe.get_all(
			"Campaign Form", {"form_name": ["like", "Regression Campaign %"]}, pluck="name"
		):
			frappe.db.delete("Version", {"ref_doctype": "Campaign Form", "docname": name})
			frappe.db.delete("Campaign Form", {"name": name})

	def test_the_spec_fixtures_make_forms_on_the_host_and_find_the_lead(self):
		from sellos.tests import ui_fixtures

		made = ui_fixtures.make_gate_campaign_embed_forms(SITE)
		self.addCleanup(ui_fixtures.remove_gate_campaign_forms)
		self.assertTrue(cf.domain_allowed(made["allowed"], SITE))
		self.assertFalse(cf.domain_allowed(made["elsewhere"], SITE))
		self.assertIsNone(ui_fixtures.gate_campaign_lead(made["phone"])["lead"])
		self.person = made["phone"]
		self.form_id = made["allowed"]
		self.assertIsNone(self.submit()[1])
		found = ui_fixtures.gate_campaign_lead(made["phone"])["lead"]
		self.assertEqual(found.campaign, "gate-embed-allowed")
		self.assertEqual(found.utm_source, UTM["utm_source"])
