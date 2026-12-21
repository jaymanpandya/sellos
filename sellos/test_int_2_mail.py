"""SOS-INT-2: the Email card on Integrations makes the company able to send mail. Saving it makes one Email
Account, `mail_ready()` and the card read that same account, every sender goes through `send_mail`, and a guard
fails the build if any other module calls `frappe.sendmail`. No test reaches a real mail server."""

import ast
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

import sellos
from sellos import mail
from sellos.access import users
from sellos.access.roles import AGENT, ensure_roles
from sellos.config import integrations
from sellos.crm import pipeline
from sellos.patches import int_2_apply_email_settings
from sellos.testing.users import TEST_USERS, create_test_users

PASSWORD = "int2-smtp-password-4242"
NEW_PASSWORD = "int2-smtp-password-9999"
INVITEE = "int2_invitee@example.com"
DETAILS = {
	"host": "mail.test.invalid",
	"port": "587",
	"user": "mailer@example.com",
	"password": PASSWORD,
	"from_name": "Int Two",
	"from_address": "hello@example.com",
}


def _accounts():
	return frappe.get_all("Email Account", filters={"name": mail.ACCOUNT}, pluck="name")


class MailCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_roles()
		create_test_users()
		pipeline.ensure_default_stages()

	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.db.rollback)
		self.clear_details()
		frappe.set_user(TEST_USERS["company_admin"]["email"])

	def clear_details(self):
		doc = frappe.get_doc("Integration Settings")
		for field in ("host", "port", "user", "password", "from_name", "from_address", "api_key"):
			doc.set(f"email_{field}", None)
		doc.flags.ignore_permissions = True
		doc.save()
		frappe.clear_document_cache("Integration Settings", "Integration Settings")
		mail.apply_email_settings()

	def save(self, **changes):
		return integrations.save_integration("email", {**DETAILS, **changes})

	def account(self):
		return frappe.get_doc("Email Account", mail.ACCOUNT)


class TestApplyEmailSettings(MailCase):
	def test_saving_the_email_card_makes_the_account_and_mail_becomes_ready(self):
		self.assertFalse(users.mail_ready())
		self.assertEqual(mail.mail_state(), mail.NOT_SET)
		self.save()
		account = self.account()
		self.assertEqual(
			(account.email_id, account.smtp_server, account.smtp_port, account.login_id),
			("hello@example.com", "mail.test.invalid", "587", "mailer@example.com"),
		)
		self.assertTrue(account.use_tls)
		self.assertFalse(account.use_ssl_for_outgoing)
		self.assertTrue(
			account.enable_outgoing
			and account.default_outgoing
			and account.always_use_account_email_id_as_sender
		)
		self.assertFalse(account.enable_incoming or account.awaiting_password)
		self.assertEqual(account.get_password("password"), PASSWORD)
		self.assertTrue(users.mail_ready())
		self.assertEqual(mail.mail_state(), mail.READY)

	def test_port_465_uses_ssl_and_not_tls(self):
		self.save(port="465")
		account = self.account()
		self.assertTrue(account.use_ssl_for_outgoing)
		self.assertFalse(account.use_tls)

	def test_saving_again_with_a_new_password_updates_the_same_account(self):
		self.save()
		before = frappe.db.count("Email Account")
		self.save(password=NEW_PASSWORD, host="smtp2.test.invalid")
		self.assertEqual(frappe.db.count("Email Account"), before)
		self.assertEqual(_accounts(), [mail.ACCOUNT])
		account = self.account()
		self.assertEqual(account.get_password("password"), NEW_PASSWORD)
		self.assertEqual(account.smtp_server, "smtp2.test.invalid")

	def test_a_blank_password_on_save_keeps_the_saved_one_in_the_account(self):
		self.save()
		integrations.save_integration("email", {"from_name": "Renamed"})
		self.assertEqual(self.account().get_password("password"), PASSWORD)

	def test_applying_twice_changes_nothing(self):
		self.save()
		mail.apply_email_settings()
		mail.apply_email_settings()
		self.assertEqual(_accounts(), [mail.ACCOUNT])
		self.assertEqual(mail.mail_state(), mail.READY)

	def test_clearing_the_details_disables_the_account_and_mail_is_not_ready(self):
		self.save()
		integrations.save_integration("email", {"host": "", "from_address": ""})
		account = self.account()  # never deleted
		self.assertFalse(account.enable_outgoing or account.default_outgoing)
		self.assertFalse(users.mail_ready())
		self.assertEqual(mail.mail_state(), mail.NOT_SET)

	def test_another_email_account_is_left_alone(self):
		other = frappe.get_doc(
			{
				"doctype": "Email Account",
				"email_account_name": "Int2 Other",
				"email_id": "other-int2@example.com",
				"enable_outgoing": 0,
				"smtp_server": "other.test.invalid",
			}
		).insert(ignore_permissions=True)
		before = frappe.db.get_value("Email Account", other.name, ["email_id", "smtp_server", "enable_outgoing"])
		self.save()
		self.assertEqual(
			frappe.db.get_value("Email Account", other.name, ["email_id", "smtp_server", "enable_outgoing"]),
			before,
		)

	def test_a_failing_smtp_login_raises_one_plain_error_and_leaves_no_account(self):
		def refuse(doc, *args, **kwargs):
			raise frappe.ValidationError(f"535 login failed for {PASSWORD}")

		with patch("frappe.email.doctype.email_account.email_account.EmailAccount.validate", refuse):
			with self.assertRaises(frappe.ValidationError) as caught:
				self.save()
		self.assertNotIn(PASSWORD, str(caught.exception))
		self.assertIn("did not accept these details", str(caught.exception))
		self.assertEqual(_accounts(), [])
		self.assertFalse(users.mail_ready())

	def test_the_card_is_connected_only_when_the_test_passed_and_mail_is_ready(self):
		self.save()
		with patch("sellos.config.integration_checks.run", return_value="Connected."):
			self.assertTrue(integrations.check_integration("email")["ok"])
		card = next(c for c in integrations.list_integrations()["providers"] if c["provider"] == "email")
		self.assertEqual(card["status"], "Connected")
		# The account goes away: the same saved details and passed test now read as not applied.
		frappe.db.set_value("Email Account", mail.ACCOUNT, {"enable_outgoing": 0, "default_outgoing": 0})
		card = next(c for c in integrations.list_integrations()["providers"] if c["provider"] == "email")
		self.assertEqual(card["status"], integrations.NOT_APPLIED)
		self.assertTrue(card["reason"])
		self.assertNotIn(PASSWORD, str(card))
		self.assertEqual(mail.mail_state(), mail.FAILED)

	def test_the_api_key_field_says_only_smtp_sends(self):
		card = next(c for c in integrations.list_integrations()["providers"] if c["provider"] == "email")
		field = next(f for f in card["fields"] if f["key"] == "api_key")
		self.assertIn("Only SMTP sends mail today", field["hint"])

	def test_no_secret_is_in_the_error_or_the_card(self):
		self.save()
		self.assertNotIn(PASSWORD, str(integrations.list_integrations()))


class TestSending(MailCase):
	def test_invite_and_resend_send_through_send_mail_once_each(self):
		pipeline.ensure_default_stages()
		with (
			patch.object(users, "mail_ready", return_value=True),
			patch("sellos.mail.send_mail") as send,
		):
			result = users.invite_user(INVITEE, "Int Two", AGENT, "Invitee")
			self.assertTrue(result["invited"])
			self.assertEqual(send.call_count, 1)
			self.assertEqual(send.call_args.kwargs["recipients"], [INVITEE])
			self.assertTrue(users.resend_invitation(INVITEE)["invited"])
			self.assertEqual(send.call_count, 2)

	def test_invite_is_sent_after_the_email_card_is_saved_and_not_before(self):
		with patch("frappe.sendmail") as sendmail:
			first = users.invite_user(INVITEE, "Int Two", AGENT, "Invitee")
			self.assertFalse(first["invited"])
			sendmail.assert_not_called()
			self.save()
			self.assertTrue(users.resend_invitation(INVITEE)["invited"])
			self.assertEqual(sendmail.call_count, 1)

	def test_send_mail_passes_everything_to_frappe_sendmail(self):
		with patch("frappe.sendmail") as sendmail:
			mail.send_mail(recipients=["a@example.com"], subject="s", message="m", now=True)
		# SOS-INT-3: it is sent at once and read back, so Frappe is told not to defer it to after the commit.
		sendmail.assert_called_once_with(recipients=["a@example.com"], subject="s", message="m", now=False)

	def test_a_capture_host_mutes_the_mail_only_on_a_test_site(self):
		self.save()
		seen = []
		with patch("frappe.sendmail", side_effect=lambda **kw: seen.append(frappe.flags.mute_emails)):
			with patch.dict(frappe.local.conf, {"allow_tests": 1}):
				mail.send_mail(recipients=["a@example.com"], subject="s", message="m")
			with patch.dict(frappe.local.conf, {"allow_tests": 0}):
				mail.send_mail(recipients=["a@example.com"], subject="s", message="m")
		self.assertEqual(seen, [True, False])
		self.assertFalse(frappe.flags.mute_emails)


class TestPatch(MailCase):
	def test_the_patch_applies_saved_details_and_does_nothing_without_them(self):
		int_2_apply_email_settings.execute()
		self.assertEqual(_accounts(), [])  # no saved details: nothing made

		doc = frappe.get_doc("Integration Settings")
		doc.email_host, doc.email_port = DETAILS["host"], int(DETAILS["port"])
		doc.email_user, doc.email_password = DETAILS["user"], PASSWORD
		doc.email_from_address = DETAILS["from_address"]
		doc.flags.ignore_permissions = True
		doc.save()
		frappe.clear_document_cache("Integration Settings", "Integration Settings")
		self.assertFalse(users.mail_ready())  # saved before this task: no account yet
		int_2_apply_email_settings.execute()
		self.assertTrue(users.mail_ready())
		self.assertEqual(self.account().get_password("password"), PASSWORD)
		int_2_apply_email_settings.execute()  # again: still one account
		self.assertEqual(_accounts(), [mail.ACCOUNT])


class TestGuard(IntegrationTestCase):
	def test_only_sellos_mail_calls_frappe_sendmail(self):
		root = Path(sellos.__file__).parent
		offenders = []
		for path in root.rglob("*.py"):
			rel = path.relative_to(root).as_posix()
			if rel == "mail.py" or path.name.startswith("test_") or "/tests/" in f"/{rel}":
				continue
			for node in ast.walk(ast.parse(path.read_text())):
				if isinstance(node, ast.Attribute) and node.attr == "sendmail":
					offenders.append(f"{rel}:{node.lineno}")
		self.assertEqual(offenders, [], "send mail with sellos.mail.send_mail, never frappe.sendmail")
