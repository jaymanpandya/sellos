# SellOS prompt 6: portal alert emails into the review queue. Three fake alerts (sellos/tests/fixtures/alerts),
# a fake mailbox, and a socket that refuses, so nothing is fetched.
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from sellos.access.roles import ensure_roles
from sellos.scraper import api as scraper_api
from sellos.scraper.alerts import api, intake, mailbox
from sellos.testing.users import TEST_USERS, create_test_users
from sellos.whatsapp.flows import ai_model

FIXTURES = Path(__file__).parents[1] / "tests" / "fixtures" / "alerts"
SOURCES = ("email-housing", "email-99acres", "email-magicbricks")
NEWSLETTER = b"From: news@housing.com\r\nSubject: Market newsletter\r\n\r\n2 BHK 1 Cr https://housing.com/x"


def raw(portal):
	return (FIXTURES / f"{portal}.eml").read_bytes()


def of(source):
	return frappe.get_all(
		"Listing Candidate", filters={"source": source}, fields=["*"], order_by="source_url"
	)


class FakeMailbox:
	"""Enough of imaplib for mailbox.check: each message is served by its uid."""

	def __init__(self, messages):
		self.messages = messages
		self.bodies_read = []

	def response(self, code):
		return code, [b"77"]

	def uid(self, command, *args):
		if command == "search":
			return "OK", [b" ".join(str(u).encode() for u in self.messages)]
		uid, what = int(args[0]), args[1]
		body = self.messages[uid]
		if "HEADER" in what:
			head = BytesParser(policy=policy.default).parsebytes(body)
			text = f"From: {head['From']}\r\nSubject: {head['Subject']}\r\n\r\n".encode()
			return "OK", [(f"1 (RFC822.SIZE {len(body)} BODY[HEADER] {{1}}".encode(), text)]
		self.bodies_read.append(uid)
		return "OK", [(b"1 (BODY[] {1}", body)]

	def logout(self):
		pass


class AlertCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_roles()
		create_test_users()

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(self._clean)
		self._clean()
		self.model = patch.object(ai_model, "settings", return_value=("", "zz-test-model"))
		self.model.start()
		self.addCleanup(self.model.stop)
		frappe.set_user(TEST_USERS["company_admin"]["email"])

	def _clean(self):
		frappe.db.delete("Listing Candidate Sighting", {"source": ["in", SOURCES]})
		frappe.db.delete("Listing Candidate", {"source": ["in", SOURCES]})
		for field, value in (("host", ""), ("user", ""), ("connected", 0), ("enabled", 0), ("last_uid", 0)):
			frappe.db.set_single_value(mailbox.SETTINGS, field, value)

	def take(self, portal):
		return intake.take(raw(portal), intake.default_rules())


class TestAlerts(AlertCase):
	def setUp(self):
		super().setUp()
		# Nothing is opened or fetched while an email is read: any network connection fails the test.
		opener = patch(
			"urllib3.connectionpool.HTTPConnectionPool.urlopen", side_effect=AssertionError("fetched")
		)
		opener.start()
		self.addCleanup(opener.stop)

	def test_housing(self):
		self.assertEqual(self.take("housing"), {"alert": True, "new": 2, "repeated": 0})
		sale, rent = of("email-housing")
		self.assertEqual(
			(sale.source_url, sale.bhk, sale.price, sale.area_sqft, sale.status),
			("https://housing.com/in/buy/zz-test-1001", 2, 24_000_000, 820, "New"),
		)
		self.assertEqual((rent.deal_type, rent.rent, rent.price, rent.bhk), ("Rent", 55_000, 0, 1))
		self.assertEqual((sale.locality, rent.locality), ("Khar West", "Juhu"))
		self.assertEqual(rent.building_text, None)

	def test_99acres(self):
		self.assertEqual(self.take("99acres")["new"], 2)
		flat, shop = of("email-99acres")
		self.assertEqual((flat.bhk, flat.price, flat.area_sqft), (3, 61_000_000, 1450))
		self.assertEqual(flat.title, "3 BHK Flat in Bandra West")
		self.assertEqual((shop.property_type, shop.rent, shop.area_sqft), ("Shop", 150_000, 300))

	def test_magicbricks(self):
		self.assertEqual(self.take("magicbricks")["new"], 1)
		(row,) = of("email-magicbricks")
		self.assertEqual((row.bhk, row.price, row.area_sqft), (2, 32_000_000, 780))
		self.assertEqual((row.locality, row.building_text), ("Juhu", None))
		view = scraper_api.list_listing_candidates("New")["rows"]
		self.assertIn("Portal alert email: MagicBricks", [r["source_label"] for r in view])

	def test_the_same_link_is_one_candidate(self):
		self.take("housing")
		self.assertEqual(self.take("housing"), {"alert": True, "new": 0, "repeated": 2})
		self.assertEqual(len(of("email-housing")), 2)

	def test_an_email_that_is_not_an_alert_is_ignored(self):
		self.assertFalse(intake.take(NEWSLETTER, intake.default_rules())["alert"])
		stranger = raw("housing").replace(b"alerts@housing.com", b"alerts@nothousing.com.example")
		self.assertFalse(intake.take(stranger, intake.default_rules())["alert"])
		self.assertEqual(of("email-housing"), [])


class TestMailbox(AlertCase):
	def save(self):
		return api.save_alert_intake(
			{
				"host": "imap.example.com",
				"user": "zz.test@example.com",
				"password": frappe.generate_hash(),
				"enabled": 1,
			}
		)

	def test_not_connected_until_details_are_saved_and_the_password_is_never_returned(self):
		frappe.db.delete("__Auth", {"doctype": mailbox.SETTINGS})
		self.assertIn("Not connected", api.get_alert_intake()["state_line"])
		self.assertFalse(api.check_alert_connection()["ok"])
		state = self.save()
		self.assertTrue(state["password_saved"])
		self.assertNotIn("password", state)

	def test_only_alert_bodies_are_read_and_nothing_twice(self):
		self.save()
		box = FakeMailbox({1: NEWSLETTER, 2: raw("magicbricks")})
		with patch.object(mailbox, "connect", return_value=box):
			done = mailbox.check()
			self.assertEqual((done["emails"], done["alerts"], done["new"]), (2, 1, 1))
			self.assertEqual(box.bodies_read, [2])
			self.assertEqual(mailbox.check()["emails"], 0)
		self.assertEqual(frappe.db.count("Communication", {"subject": ["like", "%new properties%"]}), 0)

	def test_a_refused_login_is_shown_plainly(self):
		self.save()
		with patch.object(mailbox, "connect", side_effect=mailbox.MailboxError("The mail server refused.")):
			self.assertEqual(api.check_alert_connection()["message"], "The mail server refused.")
		self.assertIn("Not connected", api.get_alert_intake()["state_line"])

	def test_a_rule_needs_a_domain_and_a_word(self):
		with self.assertRaises(frappe.ValidationError):
			api.save_alert_intake(
				{"rules": [{"portal": "99acres", "sender_domain": "x.com", "subject_words": ""}]}
			)
