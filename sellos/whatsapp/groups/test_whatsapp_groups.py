# SellOS prompt 6: group import, the review queue, partner contacts, the listener, retention and permissions.
# Numbers are the fixture range (sellos.tests.phones.group_fixture_mobile). Nothing is sent anywhere.
import base64
import json
import random
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, now_datetime, set_request

from sellos.access import intake_keys, registry
from sellos.access.matrix import MATRIX
from sellos.access.roles import COMPANY_ADMIN, ensure_roles
from sellos.scraper import api as scraper_api
from sellos.telephony import dnd
from sellos.testing import whatsapp_demo
from sellos.testing.users import TEST_USERS, create_test_users
from sellos.tests.phones import group_fixture_mobile as fake
from sellos.whatsapp.flows import ai_model
from sellos.whatsapp.groups import api, importer, jobs, listener

FIXTURES = Path(__file__).parents[2] / "tests" / "fixtures" / "whatsapp"
ANDROID = FIXTURES / "WhatsApp Chat with ZZ Test Group.txt"
GROUP = "ZZ Test Group"
DOCTYPES = (
	"WhatsApp Group",
	"WhatsApp Group Sender",
	"WhatsApp Post",
	"WhatsApp Partner",
	"WhatsApp Requirement",
	"WhatsApp Import",
	"Listing Candidate Text",
)


def clean():
	for name in frappe.get_all("Listing Candidate", filters={"source": "whatsapp"}, pluck="name"):
		frappe.db.delete("Listing Candidate Poster", {"candidate": name})
		frappe.db.delete("Listing Candidate Sighting", {"parent": name})
	frappe.db.delete("Listing Candidate", {"source": "whatsapp"})
	for doctype in DOCTYPES:
		frappe.db.delete(doctype)


def upload(path=ANDROID, group_name=""):
	data = base64.b64encode(path.read_bytes()).decode()
	return api.upload_whatsapp_exports(
		[{"filename": path.name, "content_base64": data, "group_name": group_name}]
	)


def candidates():
	return frappe.get_all(
		"Listing Candidate", filters={"source": "whatsapp"}, fields=["*"], order_by="first_seen"
	)


def of(number):
	"""The candidates posted from a number."""
	names = frappe.get_all("Listing Candidate Poster", filters={"phone": number}, pluck="candidate")
	return [c for c in candidates() if c.name in names]


def partner(number):
	return frappe.db.get_value("WhatsApp Partner", {"phone_key": number}, "*", as_dict=True)


class GroupCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_roles()
		create_test_users()

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(clean)
		clean()
		self.patch_key("")  # no AI model key unless a test gives one
		frappe.set_user(TEST_USERS["company_admin"]["email"])

	def patch_key(self, key):
		patcher = patch.object(ai_model, "settings", return_value=(key, "zz-test-model"))
		patcher.start()
		self.addCleanup(patcher.stop)


class TestImport(GroupCase):
	def test_an_export_becomes_candidates_contacts_and_a_requirement(self):
		done = upload()
		summary = done["summary"]
		self.assertEqual(done["problems"], [])
		self.assertEqual(
			{k: summary[k] for k in ("files_read", "messages_read", "no_number", "status")},
			{"files_read": 1, "messages_read": 10, "no_number": 1, "status": "Done"},
		)
		self.assertEqual(summary["merged_reposts"], 1)
		self.assertEqual(summary["listings_found"], 7)
		self.assertEqual(len(candidates()), 6)
		self.assertTrue(all(c.status == "New" and not c.listing for c in candidates()))
		self.assertEqual({c.group_name for c in candidates()}, {GROUP})
		self.assertTrue(all(0 < c.confidence <= 50 for c in candidates()))
		self.assertEqual(frappe.db.count("WhatsApp Requirement"), 1)
		self.assertEqual(frappe.db.count("Lead", {"notes": ["like", "%Requirement: 2 BHK%"]}), 0)
		# the property messages still wait for the model
		self.assertGreater(summary["waiting"], 0)

	def test_a_repost_is_one_candidate_and_another_poster_is_a_possible_duplicate(self):
		upload()
		(original,) = of(fake(1))
		self.assertEqual(original.repost_count, 1)
		self.assertEqual(original.last_seen.day, 19)
		(twin,) = of(fake(4))
		self.assertEqual(twin.possible_duplicate_of, original.name)

	def test_text_is_kept_only_for_property_messages(self):
		upload()
		texts = frappe.get_all("WhatsApp Post", pluck="text") + frappe.get_all(
			"Listing Candidate Text", pluck="text"
		)
		self.assertFalse([t for t in texts if t and "Good morning" in t])

	def test_uploading_the_same_file_twice_doubles_nothing(self):
		upload()
		before = [frappe.db.count(d) for d in ("WhatsApp Post", "WhatsApp Partner", "WhatsApp Requirement")]
		before_candidates = [(c.name, c.repost_count) for c in candidates()]
		again = upload()["summary"]
		self.assertEqual((again["messages_read"], again["listings_found"], again["new_partners"]), (0, 0, 0))
		self.assertEqual(
			[frappe.db.count(d) for d in ("WhatsApp Post", "WhatsApp Partner", "WhatsApp Requirement")],
			before,
		)
		self.assertEqual([(c.name, c.repost_count) for c in candidates()], before_candidates)

	def test_a_group_that_is_off_ignores_new_messages(self):
		group = importer.group_for(GROUP)
		api.save_whatsapp_group(group.name, enabled=0)
		done = upload()
		self.assertEqual(done["summary"]["messages_read"], 0)
		self.assertIn("switched off", done["problems"][0])
		self.assertEqual(candidates(), [])

	def test_a_renamed_group_still_takes_its_file(self):
		upload()
		group = frappe.db.get_value("WhatsApp Group", {"group_name": GROUP})
		api.save_whatsapp_group(group, group_name="ZZ Test Renamed")
		self.assertEqual(upload()["summary"]["messages_read"], 0)
		self.assertEqual(frappe.db.count("WhatsApp Group"), 1)

	def test_the_page_lists_each_group_with_its_counts(self):
		upload()
		page = api.get_whatsapp_groups()
		(row,) = page["groups"]
		self.assertEqual((row["group_name"], row["messages_read"], row["listings_found"]), (GROUP, 10, 6))
		self.assertEqual(row["new_partners"], 7)  # a number only written inside a message is not a sender
		self.assertGreater(row["active_partners"], 0)
		self.assertFalse(page["ai_ready"])


class TestPartners(GroupCase):
	def test_numbers_become_unverified_contacts(self):
		upload()
		found = {p.phone_key for p in frappe.get_all("WhatsApp Partner", fields=["phone_key"])}
		# senders 1, 2, 3, 4, 5, 7 and the joined, added and left numbers; the saved name gives none
		self.assertEqual(found, {fake(n) for n in (1, 2, 3, 4, 5, 6, 7)})
		row = partner(fake(1))
		self.assertEqual((row.status, row.consent, row.message_count), ("Unverified", "Not asked", 2))
		self.assertEqual(row.source, f"WhatsApp group: {GROUP}")
		self.assertIn("Khar", row.localities)
		self.assertTrue(row.joined_on)
		self.assertTrue(partner(fake(6)).left_on)

	def test_a_client_and_a_partner_firm_are_not_made_again(self):
		frappe.set_user("Administrator")
		client = frappe.get_doc(
			{"doctype": "Client", "client_name": "ZZ Test Client", "client_type": "Buyer", "phone": fake(2)}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.db.delete, "Client", {"name": client.name})
		firm = frappe.get_doc(
			{
				"doctype": "Channel Partner Firm",
				"firm_name": "ZZ Test Firm",
				"contact_user": TEST_USERS["channel_partner"]["email"],
				"contact_person": "ZZ Test Person",
				"email": TEST_USERS["channel_partner"]["email"],
				"phone": fake(4),
			}
		)
		frappe.db.delete("Channel Partner Firm", {"contact_user": firm.contact_user})
		firm.insert(ignore_permissions=True)
		self.addCleanup(frappe.db.delete, "Channel Partner Firm", {"name": firm.name})
		before = firm.modified
		upload()
		self.assertIsNone(partner(fake(2)))
		row = partner(fake(4))
		self.assertEqual((row.status, row.firm, row.message_count), ("Partner firm", firm.name, 1))
		self.assertEqual(str(frappe.db.get_value("Channel Partner Firm", firm.name, "modified")), str(before))

	def test_do_not_call_is_marked_and_nothing_is_queued_or_sent(self):
		frappe.set_user("Administrator")
		dnd.import_do_not_call_list(fake(3))
		self.addCleanup(frappe.db.delete, "Do Not Call Number", {"name": fake(3)})

		def counts():
			return [frappe.db.count(d) for d in ("Email Queue", "Call Log", "WhatsApp Message", "Lead")]

		before = counts()
		upload()
		rows = {c["phone"]: c for c in api.list_whatsapp_partners()["contacts"]}
		self.assertTrue(rows[fake(3)]["do_not_call"])
		self.assertFalse(rows[fake(1)]["do_not_call"])
		self.assertEqual(counts(), before)

	def test_active_follows_the_days_setting(self):
		upload()
		frappe.db.set_value(
			"WhatsApp Partner", partner(fake(1)).name, "last_message_on", add_days(now_datetime(), -100)
		)
		frappe.db.set_value("WhatsApp Partner", partner(fake(2)).name, "last_message_on", now_datetime())
		self.addCleanup(api.save_whatsapp_import_settings, 90, 90)
		api.save_whatsapp_import_settings(90, 90)
		rows = {c["phone"]: c["active"] for c in api.list_whatsapp_partners()["contacts"]}
		self.assertEqual((rows[fake(1)], rows[fake(2)]), (False, True))
		api.save_whatsapp_import_settings(120, 90)
		rows = {c["phone"]: c["active"] for c in api.list_whatsapp_partners()["contacts"]}
		self.assertTrue(rows[fake(1)])

	def test_verify_and_remove(self):
		upload()
		one, two = partner(fake(1)).name, partner(fake(2)).name
		self.assertEqual(api.verify_whatsapp_partners([one])["verified"], 1)
		self.assertEqual(partner(fake(1)).status, "Verified")
		self.assertEqual(api.remove_whatsapp_partners([two])["removed"], 1)
		self.assertIsNone(partner(fake(2)))
		self.assertEqual(frappe.db.count("WhatsApp Group Sender", {"phone_key": fake(2)}), 0)


class TestReviewAndRetention(GroupCase):
	def test_approve_makes_a_draft_and_reject_deletes_the_text(self):
		upload()
		(approved,) = of(fake(7))
		(rejected,) = of(fake(4))
		out = scraper_api.approve_listing_candidate(approved.name, "Draft listing")
		self.addCleanup(frappe.db.delete, "Listing", {"name": out["listing"]})
		self.assertEqual(frappe.db.get_value("Listing", out["listing"], "published"), 0)
		self.assertNotIn(fake(7)[3:], frappe.db.get_value("Listing", out["listing"], "description"))
		scraper_api.reject_listing_candidate(rejected.name)
		self.assertFalse(frappe.db.exists("Listing Candidate Text", rejected.name))
		self.assertFalse(frappe.db.exists("Listing Candidate Poster", rejected.name))
		self.assertTrue(frappe.db.exists("Listing Candidate Text", approved.name))
		self.assertFalse(
			frappe.get_all(
				"WhatsApp Post", filters={"candidates": ["like", f"%{rejected.name}%"], "text": ["is", "set"]}
			)
		)

	def test_an_agent_sees_the_group_and_a_masked_number(self):
		upload()
		frappe.set_user(TEST_USERS["agent"]["email"])
		rows = scraper_api.list_listing_candidates("New")["rows"]
		row = next(r for r in rows if "call" in r["source_text"].lower())
		self.assertEqual((row["source_label"], row["group_name"]), ("WhatsApp groups", GROUP))
		self.assertNotIn("phone", row["poster"])
		self.assertNotIn(f"{fake(50)[3:8]} {fake(50)[8:]}", row["source_text"])

	def test_old_source_text_of_approved_candidates_is_deleted(self):
		upload()
		(old,) = of(fake(7))
		(recent,) = of(fake(1))
		for name, days in ((old.name, -31), (recent.name, -5)):
			frappe.db.set_value(
				"Listing Candidate",
				name,
				{"status": "Approved", "decided_on": add_days(now_datetime(), days)},
			)
		self.addCleanup(api.save_whatsapp_import_settings, 90, 90)
		api.save_whatsapp_import_settings(90, 30)
		jobs.purge_source_text()
		self.assertFalse(frappe.db.exists("Listing Candidate Text", old.name))
		self.assertTrue(frappe.db.exists("Listing Candidate Text", recent.name))


class TestAIModel(GroupCase):
	def answer(self, url, headers, body):
		self.asked.append(body["messages"][0]["content"])
		items = [
			{
				"kind": "sale",
				"property_type": "Apartment",
				"bhk": 2,
				"area_sqft": 850,
				"price_rupees": 25000000,
				"locality": "Khar",
				"building": "Sea View Heights",
				"confidence": 92,
				"contact": None,
			}
		]
		return 200, {"content": [{"type": "text", "text": json.dumps({"items": items})}]}

	def test_waiting_messages_are_read_once_a_key_is_there_and_numbers_are_not_sent(self):
		upload()
		rule_based = len(candidates())
		self.patch_key("zz-test-key")
		self.asked = []
		with patch.object(ai_model, "http_post", self.answer):
			api.read_waiting_messages()
		self.assertEqual(frappe.db.count("WhatsApp Post", {"state": importer.WAITING}), 0)
		self.assertFalse(frappe.get_all("WhatsApp Post", filters={"text": ["is", "set"]}))
		self.assertFalse([t for t in self.asked if "99999" in t])
		self.assertEqual(max(c.confidence for c in of(fake(1))), 92)
		self.assertGreaterEqual(len(candidates()), rule_based)

	def test_a_failing_model_leaves_the_message_waiting_and_the_rules_still_run(self):
		self.patch_key("zz-test-key")
		with patch.object(ai_model, "http_post", lambda *a: (500, {})):
			summary = upload()["summary"]
		self.assertIn("status 500", summary["note"])
		self.assertGreater(summary["waiting"], 0)
		self.assertTrue(candidates())


class TestListener(GroupCase):
	def setUp(self):
		super().setUp()
		self.key = api.create_whatsapp_intake_key()["key"]
		self.addCleanup(frappe.db.delete, "Intake Key", {"scope": intake_keys.WHATSAPP_INTAKE})
		# a minute window of its own, so no other run's requests are counted
		clock = patch("sellos.access.webhooks.time.time", return_value=random.randrange(10**9, 2 * 10**9))
		clock.start()
		self.addCleanup(clock.stop)

	def call(self, payload, key=None):
		frappe.set_user("Guest")
		set_request(
			method="POST",
			path="/api/method/sellos.whatsapp.groups.listener.receive",
			headers={"X-SellOS-Key": self.key if key is None else key},
			data=payload if isinstance(payload, str) else json.dumps(payload),
		)
		frappe.local.response = frappe._dict()
		return listener.receive(), frappe.local.response.get("http_status_code", 200)

	def message(self, message_id="zz-1", text="2 BHK in Khar, 850 sqft, price 2.5 Cr"):
		return {
			"group": GROUP,
			"message_id": message_id,
			"sender_number": fake(9),
			"sender_name": "ZZ Test Sender",
			"sent_at": "2026-12-20T10:00:00+05:30",
			"text": text,
			"event": "message",
		}

	def test_a_message_is_stored_once_however_often_it_is_sent(self):
		self.assertEqual(self.call(self.message()), ({"ok": True, "stored": True}, 200))
		self.assertEqual(self.call(self.message()), ({"ok": True, "stored": False}, 200))
		self.assertEqual(self.call(self.message(text="changed words 3 BHK 4 Cr"))[0]["stored"], False)
		self.assertEqual(len(candidates()), 1)
		self.assertEqual(partner(fake(9)).message_count, 1)
		self.assertEqual(candidates()[0].repost_count, 0)

	def test_joined_and_left_events(self):
		for event, message_id in (("joined", "zz-2"), ("left", "zz-3")):
			self.call({**self.message(message_id, ""), "event": event})
		row = partner(fake(9))
		self.assertEqual((bool(row.joined_on), bool(row.left_on), row.message_count), (True, True, 0))

	def test_a_wrong_or_rotated_key_is_refused_and_writes_nothing(self):
		for key in ("", "wrong", intake_keys.make_key(intake_keys.LEAD_INTAKE, "ZZ Test")):
			self.assertEqual(self.call(self.message(), key=key), ("The key was refused.", 401))
		old = self.key
		frappe.set_user(TEST_USERS["company_admin"]["email"])
		self.key = api.create_whatsapp_intake_key()["key"]
		self.assertEqual(self.call(self.message(), key=old)[1], 401)
		self.assertEqual(frappe.db.count("WhatsApp Post"), 0)
		self.assertFalse(frappe.db.exists("Intake Key", {"key_hash": self.key}))

	def test_a_bad_request_and_a_large_one_are_refused(self):
		self.assertEqual(self.call("not json")[1], 400)
		self.assertEqual(self.call({**self.message(), "extra": "1"})[1], 400)
		self.assertEqual(self.call({**self.message(), "event": "other"})[1], 400)
		self.assertEqual(self.call(self.message(text="x" * 40000))[1], 413)

	def test_requests_are_limited(self):
		statuses = [self.call({}, key="wrong")[1] for _ in range(601)]
		self.assertEqual((statuses[0], statuses[599], statuses[600]), (401, 401, 429))

	def test_the_request_guard_lets_it_through(self):
		self.assertFalse(registry.is_refused("sellos.whatsapp.groups.listener.receive"))


class TestDemoSeed(GroupCase):
	def test_the_demo_seed_imports_the_fixture_once(self):
		admin = TEST_USERS["company_admin"]["email"]
		with (
			patch.object(whatsapp_demo, "check_demo_site"),
			patch.object(whatsapp_demo, "_company_admin", return_value=admin),
			patch.object(frappe.db, "commit"),
		):
			first = whatsapp_demo.seed()["summary"]
			again = whatsapp_demo.seed()["summary"]
		self.assertEqual((first["messages_read"], again["messages_read"]), (10, 0))
		self.assertEqual(frappe.db.get_value("WhatsApp Group", {}, "group_name"), GROUP)


class TestPermissions(GroupCase):
	def test_only_a_company_admin_reaches_the_page_and_the_key(self):
		for method, roles in MATRIX.items():
			if method.startswith(("sellos.whatsapp.groups.", "sellos.scraper.alerts.")):
				self.assertEqual(roles, frozenset({COMPANY_ADMIN}), method)
		for role in ("agent", "channel_partner", "client", "basic"):
			frappe.set_user(TEST_USERS[role]["email"])
			for call in (api.get_whatsapp_groups, api.create_whatsapp_intake_key, api.list_whatsapp_partners):
				with self.assertRaises(frappe.PermissionError, msg=f"{role} {call.__name__}"):
					call()
			for doctype in ("WhatsApp Partner", "WhatsApp Post", "Listing Candidate Text"):
				self.assertFalse(frappe.has_permission(doctype, "read"), f"{role} {doctype}")
