"""SOS-INT-3: "saved" never means "works". An account built without a password is failed, not ready; a message is
only reported sent when its Email Queue row is Sent; the invitation says so truthfully; Send test email reports the
real result. No test reaches a real mail server."""

from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from sellos import mail
from sellos.access import users
from sellos.access.roles import AGENT, ensure_roles
from sellos.config import integrations
from sellos.crm import pipeline
from sellos.patches import int_2_apply_email_settings, int_3_verify_email_login
from sellos.testing.users import TEST_USERS, create_test_users

PASSWORD = "int3-smtp-password-5151"
INVITEE = "int3_invitee@example.com"
DETAILS = {
	"host": "mail.int3.invalid",
	"port": "587",
	"user": "mailer@example.com",
	"password": PASSWORD,
	"from_name": "Int Three",
	"from_address": "hello@example.com",
}


def _queue(status, error=""):
	doc = frappe.get_doc(
		{
			"doctype": "Email Queue",
			"sender": "hello@example.com",
			"message": "Subject: x\n\nbody",
			"status": status,
			"error": error,
			"recipients": [{"recipient": "a@example.com", "status": "Not Sent"}],
		}
	).insert(ignore_permissions=True)
	return SimpleNamespace(name=doc.name, send=lambda: None)


class Int3Case(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_roles()
		create_test_users()
		pipeline.ensure_default_stages()

	def setUp(self):
		frappe.set_user("Administrator")
		create_test_users()  # inside this test's transaction, which the cleanup rolls back
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.db.rollback)
		doc = frappe.get_doc("Integration Settings")
		for field in ("host", "port", "user", "password", "from_name", "from_address", "api_key"):
			doc.set(f"email_{field}", None)
		doc.flags.ignore_permissions = True
		doc.save()
		frappe.clear_document_cache("Integration Settings", "Integration Settings")
		mail.apply_email_settings()
		frappe.set_user(TEST_USERS["company_admin"]["email"])

	def save_details(self, **changes):
		doc = frappe.get_doc("Integration Settings")
		for key, value in {**DETAILS, **changes}.items():
			doc.set(f"email_{key}", value or None)
		doc.flags.ignore_permissions = True
		doc.save()
		frappe.clear_document_cache("Integration Settings", "Integration Settings")


class TestAccountNeedsLoginAndPassword(Int3Case):
	def test_a_patch_that_builds_an_account_without_a_password_is_failed(self):
		self.save_details(password=None)
		with patch.dict(frappe.local.flags, {"in_patch": True}):  # Frappe skips its own SMTP check here
			int_2_apply_email_settings.execute()
		self.assertEqual(mail.mail_state(), mail.FAILED)
		self.assertIn("password", mail.state_reason())
		self.assertFalse(users.mail_ready())

	def test_the_account_carries_the_saved_login_and_password(self):
		self.save_details(user="hello@example.com")  # same as the from address
		mail.apply_email_settings()
		account = frappe.get_doc("Email Account", mail.ACCOUNT)
		self.assertEqual(account.login_id, "hello@example.com")
		self.assertTrue(account.login_id_is_different)
		self.assertEqual(account.get_password("password"), PASSWORD)
		self.assertEqual(mail.mail_state(), mail.READY)

	def test_mail_state_is_failed_when_the_password_is_missing(self):
		self.save_details()
		mail.apply_email_settings()
		self.assertEqual(mail.mail_state(), mail.READY)
		frappe.db.delete("__Auth", {"doctype": "Email Account", "name": mail.ACCOUNT, "fieldname": "password"})
		self.assertEqual(mail.mail_state(), mail.FAILED)
		self.assertNotIn(PASSWORD, mail.state_reason())

	def test_a_real_login_that_is_refused_is_recorded_in_plain_words(self):
		self.save_details(host="smtp.int3.example")
		refused = mail.CheckFailed("The mail server refused the SMTP user and password.")
		with patch.object(mail, "_probe", side_effect=refused):
			state = mail.apply_email_settings()
		self.assertEqual(state, mail.FAILED)
		self.assertIn("refused", mail.state_reason())
		self.assertNotIn(PASSWORD, str(mail._results()))

	def test_a_login_check_belongs_to_the_details_it_was_made_with(self):
		self.save_details()
		mail.apply_email_settings()
		self.assertEqual(mail.mail_state(), mail.READY)
		self.save_details(host="other.int3.invalid")  # saved without applying: the old check no longer counts
		self.assertEqual(mail.mail_state(), mail.FAILED)

	def test_the_second_patch_repairs_an_unchecked_account_and_leaves_a_ready_one(self):
		self.save_details()
		mail.apply_email_settings()
		mail.record_check(False, "x")
		int_3_verify_email_login.execute()
		self.assertEqual(mail.mail_state(), mail.READY)
		with patch.object(mail, "apply_email_settings") as apply:
			int_3_verify_email_login.execute()
		apply.assert_not_called()


class TestSendReportsTheTruth(Int3Case):
	def send(self, status, error=""):
		self.save_details(host="smtp.int3.example")
		with patch.object(mail, "_probe"):
			mail.apply_email_settings()
		queue = _queue(status, error)
		with patch("frappe.sendmail", return_value=queue):
			return mail.send_mail(recipients=["a@example.com"], subject="s", message="m")

	def test_sent_is_ok(self):
		self.assertTrue(self.send("Sent").ok)

	def test_send_mail_reports_failure_when_the_queue_row_is_not_sent(self):
		error = "smtplib.SMTPSenderRefused: (502, b'5.7.0 Please authenticate first', 'hello@example.com')"
		result = self.send("Not Sent", error)
		self.assertFalse(result.ok)
		self.assertIn("502", result.reason)
		self.assertIn("authenticate", result.reason)
		self.assertNotIn(PASSWORD, result.reason)

	def test_an_error_row_is_a_failure_too(self):
		self.assertFalse(self.send("Error", "boom").ok)

	def test_invite_user_returns_invited_false_with_the_reason(self):
		self.save_details(host="smtp.int3.example")
		with patch.object(mail, "_probe"):
			mail.apply_email_settings()
		queue = _queue("Not Sent", "SMTPSenderRefused: (502, b'5.7.0 Please authenticate first', 'x')")
		with patch("frappe.sendmail", return_value=queue):
			result = users.invite_user(INVITEE, "Int Three", AGENT, "Invitee")
			self.assertFalse(result["invited"])
			self.assertIn("authenticate", result["reason"])
			again = users.resend_invitation(INVITEE)
			self.assertFalse(again["invited"])
			self.assertTrue(again["reason"])

	def test_the_invitation_is_not_sent_while_mail_is_not_ready(self):
		result = users.invite_user(INVITEE, "Int Three", AGENT, "Invitee")
		self.assertFalse(result["invited"])
		self.assertTrue(result["reason"])


class TestSendTestEmail(Int3Case):
	def test_it_sends_to_the_signed_in_admin_and_reports_sent(self):
		self.save_details()
		mail.apply_email_settings()
		with patch.object(mail, "send_mail", return_value=mail.SendResult(True)) as send:
			result = integrations.send_test_email()
		self.assertTrue(result["ok"])
		self.assertEqual(send.call_args.kwargs["recipients"], [TEST_USERS["company_admin"]["email"]])
		self.assertIn(TEST_USERS["company_admin"]["email"], result["message"])

	def test_it_shows_the_plain_error_when_the_send_fails(self):
		self.save_details()
		mail.apply_email_settings()
		failed = mail.SendResult(False, "The mail server refused the message (502: x).")
		with patch.object(mail, "send_mail", return_value=failed):
			result = integrations.send_test_email()
		self.assertFalse(result["ok"])
		self.assertIn("502", result["message"])
		self.assertEqual(mail.mail_state(), mail.FAILED)  # the real result is what every screen now says

	def test_it_does_not_send_when_the_login_fails(self):
		self.save_details(password=None)
		mail.apply_email_settings()
		with patch.object(mail, "send_mail") as send:
			result = integrations.send_test_email()
		send.assert_not_called()
		self.assertFalse(result["ok"])
		self.assertIn("password", result["message"])


class TestMailFailuresAreSeen(IntegrationTestCase):
	"""F9: a refused send is never reported as sent by the senders that used to ignore the result."""

	def test_a_refused_mandate_ending_email_is_logged_with_its_reason(self):
		from unittest.mock import patch

		from sellos import mail as mail_module
		from sellos.inventory import mandate_expiry

		refused = mail_module.SendResult(
			False, "The mail server refused the message (502: 5.7.0 Please authenticate first)."
		)
		with (
			patch.object(mail_module, "send_mail", return_value=refused),
			patch("frappe.log_error") as logged,
		):
			mandate_expiry._email("Administrator", "Mandate ends in 30 days", "text")
		logged.assert_called_once()
		self.assertIn("502", logged.call_args.kwargs["message"])

	def test_a_refused_provisioning_login_email_is_returned_to_the_worker(self):
		from unittest.mock import patch

		from sellos import mail as mail_module
		from sellos.provisioning import worker

		refused = mail_module.SendResult(False, "no")
		tenant = frappe._dict(tenant_id="zzmail", admin_name="A", company_name="ZZ", admin_email="a@example.com")
		with patch.object(mail_module, "send_mail", return_value=refused), patch("frappe.db.commit"):
			result = worker._send_login_email(frappe._dict(name="job"), tenant, "zzmail.localhost", "/x")
		self.assertFalse(result.ok)
