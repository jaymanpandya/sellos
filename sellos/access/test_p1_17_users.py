"""SOS-P1-17: a Company Admin invites, edits and deactivates users in the web app."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.auth import LoginManager
from frappe.core.doctype.user.user import update_password
from frappe.tests import IntegrationTestCase

from sellos.access import users
from sellos.access.registry import allowed_roles
from sellos.access.roles import AGENT, CHANNEL_PARTNER, COMPANY_ADMIN, PLATFORM_ADMIN, ensure_roles
from sellos.crm import api
from sellos.testing.users import TEST_USERS, create_test_users
from sellos.tests.phones import au_mobile, in_mobile

PASSWORD = "InviteSet#Pass2026!q"


def fresh_mobile():
	"""A valid Indian mobile no other user holds, so a run never meets a number left on the site."""
	return in_mobile(int(frappe.generate_hash(length=6), 16))


def as_admin():
	frappe.set_user(TEST_USERS["company_admin"]["email"])


class TestManageUsers(IntegrationTestCase):
	"""SOS-P1-17: invite, mobile number check, deactivation and the role limits."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_roles()
		create_test_users()

	def setUp(self):
		as_admin()
		self.mail = None

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def invite(self, role=AGENT, mobile="", **extra):
		"""Invite a user with the mail captured: the test site has no outgoing account (real mail is SOS-P0-13)."""
		email = f"p117_{frappe.generate_hash(length=8).lower()}@example.com"
		with patch("frappe.sendmail") as sendmail:
			result = users.invite_user(email, "Invited", role, mobile=mobile, **extra)
		self.mail = sendmail
		return email, result

	def row(self, email):
		return next(u for u in users.list_users()["users"] if u["email"] == email)

	def set_password_from_invitation(self, email):
		"""What the invited user does with the link: open it and choose a password. Returns where it goes next."""
		# The database holds only a hash of the key. The person has the key in the link they were mailed.
		key = self.mail.call_args.kwargs["args"]["link"].split("key=", 1)[1]
		frappe.set_user("Guest")
		with (
			patch.object(frappe.local, "login_manager", MagicMock(), create=True),
			patch.object(frappe.db, "commit"),
		):
			go_to = update_password(PASSWORD, key=key)
		as_admin()
		return go_to

	def sign_in(self, email, password):
		"""The password check of a sign in, which refuses a wrong password and a deactivated user."""
		frappe.local.request_ip = "127.0.0.1"
		# A failed or passed sign in commits, which would keep this test's records past its rollback.
		with patch.object(frappe.db, "commit"):
			return LoginManager.__new__(LoginManager).authenticate(email, password)

	# --- invite ---

	def test_an_invited_user_gets_a_mail_with_a_link_sets_a_password_and_signs_in(self):
		email, result = self.invite(AGENT, mobile=fresh_mobile())
		self.assertTrue(result["invited"])
		self.assertEqual(frappe.get_roles(email).count(AGENT), 1)
		self.assertNotIn(PLATFORM_ADMIN, frappe.get_roles(email))
		self.assertEqual(self.mail.call_count, 1, "the invitation is captured")
		sent = self.mail.call_args.kwargs
		self.assertEqual(sent["recipients"], email)
		self.assertIn("/update-password?key=", sent["args"]["link"])
		go_to = self.set_password_from_invitation(email)
		self.assertNotIn("/desk", go_to, "a customer is never sent to the desk")
		self.assertEqual(frappe.db.get_value("User", email, "reset_password_key"), "")
		self.sign_in(email, PASSWORD)  # raises when the sign in is refused

	def test_the_invitation_can_be_sent_again_until_the_user_has_signed_in(self):
		email, _ = self.invite()
		with patch("frappe.sendmail") as sendmail:
			self.assertTrue(users.resend_invitation(email)["invited"])
		self.assertEqual(sendmail.call_count, 1)
		frappe.db.set_value("User", email, "last_login", frappe.utils.now_datetime())
		with self.assertRaises(frappe.ValidationError):
			users.resend_invitation(email)

	def test_an_invitation_needs_a_valid_email_name_and_a_new_address(self):
		for args in (("not-an-email", "A"), ("p117_x@example.com", " ")):
			with self.assertRaises(frappe.ValidationError):
				users.invite_user(args[0], args[1], AGENT)
		email, _ = self.invite()
		with self.assertRaises(frappe.ValidationError):
			users.invite_user(email, "Again", AGENT)

	# --- mobile number ---

	def test_the_mobile_number_is_plus_91_and_ten_digits(self):
		good = fresh_mobile()
		self.assertEqual(users.normalize_mobile(good), good)
		self.assertEqual(users.normalize_mobile(f"{good[:3]} {good[3:8]}-{good[8:]}"), good)
		self.assertEqual(users.normalize_mobile(""), "")
		for bad in (good[3:], good[1:], good + "1", good[:-1], au_mobile(2), "+91" + "5" + good[4:]):
			with self.assertRaises(frappe.ValidationError, msg=bad):
				users.normalize_mobile(bad)

	def test_an_invitation_with_a_bad_number_makes_no_user(self):
		email = "p117_badnumber@example.com"
		with self.assertRaises(frappe.ValidationError):
			users.invite_user(email, "Bad", AGENT, mobile=au_mobile(4))
		self.assertFalse(frappe.db.exists("User", email))

	def test_an_agent_without_a_number_cannot_use_click_to_call_until_one_is_set(self):
		email, _ = self.invite(AGENT)
		self.assertFalse(self.row(email)["can_click_to_call"])
		number = fresh_mobile()
		self.assertTrue(users.set_mobile(email, number)["can_click_to_call"])
		self.assertEqual(frappe.db.get_value("User", email, "mobile_no"), number)
		with self.assertRaises(frappe.ValidationError):
			users.set_mobile(email, au_mobile(1))
		self.assertEqual(frappe.db.get_value("User", email, "mobile_no"), number)
		self.assertFalse(users.set_mobile(email, "")["can_click_to_call"])

	def test_a_mobile_number_belongs_to_one_user(self):
		number = fresh_mobile()
		first, _ = self.invite(AGENT, mobile=number)
		with self.assertRaises(frappe.ValidationError):
			self.invite(AGENT, mobile=number)
		second, _ = self.invite(AGENT)
		with self.assertRaises(frappe.ValidationError):
			users.set_mobile(second, number)
		self.assertEqual(
			users.set_mobile(first, number)["mobile"], number, "a user may save their own number"
		)

	# --- deactivation ---

	def make_open_work(self, email):
		as_admin()
		client = api.save_client(values={"client_name": "Handover Buyer", "client_type": "Buyer"})
		lead = api.save_lead(values={"client": client["name"], "source": "Website"})["lead"]["name"]
		frappe.db.set_value("Lead", lead, "assigned_to", email)
		task = frappe.get_doc(
			{
				"doctype": "Lead Task",
				"lead": lead,
				"title": "Call back",
				"assigned_to": email,
				"due_date": frappe.utils.today(),
			}
		).insert(ignore_permissions=True)
		done = frappe.get_doc(
			{
				"doctype": "Lead Task",
				"lead": lead,
				"title": "Done one",
				"assigned_to": email,
				"status": "Done",
				"due_date": frappe.utils.today(),
			}
		).insert(ignore_permissions=True)
		return lead, task.name, done.name

	def test_deactivating_stops_sign_in_at_once_and_lists_open_leads_and_tasks(self):
		email, _ = self.invite(AGENT, mobile=fresh_mobile())
		frappe.db.set_value("User", email, "last_login", frappe.utils.now_datetime())
		frappe.db.set_value("Lead", {"assigned_to": email}, "assigned_to", None)
		lead, task, done = self.make_open_work(email)
		self.set_password_from_invitation(email)
		self.sign_in(email, PASSWORD)

		result = users.deactivate_user(email)
		self.assertFalse(result["enabled"])
		self.assertEqual([x["name"] for x in result["open_leads"]], [lead])
		self.assertEqual([x["name"] for x in result["open_tasks"]], [task])
		self.assertNotIn(done, [x["name"] for x in result["open_tasks"]])
		self.assertEqual(users.user_handover(email)["open_leads"][0]["name"], lead)
		self.assertEqual(frappe.db.get_value("User", email, "enabled"), 0)
		self.assertEqual(frappe.db.get_value("Lead", lead, "assigned_to"), email, "reassigning is P1-19's")
		with self.assertRaises(frappe.AuthenticationError):
			self.sign_in(email, PASSWORD)
		self.assertFalse(self.row(email)["enabled"])

		users.reactivate_user(email)
		self.sign_in(email, PASSWORD)

	def test_a_closed_or_archived_lead_is_not_listed_as_open(self):
		email, _ = self.invite(AGENT)
		lead, _task, _done = self.make_open_work(email)
		frappe.db.set_value("Lead", lead, "stage", "Closed lost")
		self.assertEqual(users.deactivate_user(email)["open_leads"], [])

	def test_a_company_admin_cannot_deactivate_themselves(self):
		with self.assertRaises(frappe.ValidationError):
			users.deactivate_user(TEST_USERS["company_admin"]["email"])
		self.assertEqual(frappe.db.get_value("User", TEST_USERS["company_admin"]["email"], "enabled"), 1)

	# --- role limits ---

	def test_only_company_admin_and_agent_can_be_given_and_never_the_platform_admin(self):
		self.assertEqual(users.INVITABLE_ROLES, [COMPANY_ADMIN, AGENT])
		for role in (PLATFORM_ADMIN, CHANNEL_PARTNER, "System Manager", ""):
			email = "p117_role@example.com"
			with self.assertRaises(frappe.ValidationError, msg=role):
				users.invite_user(email, "Nope", role)
			self.assertFalse(frappe.db.exists("User", email), role)
		self.assertEqual(users.list_users()["invitable_roles"], [COMPANY_ADMIN, AGENT])

	def test_a_platform_admin_is_never_listed_or_changed_from_this_screen(self):
		platform = TEST_USERS["platform_admin"]["email"]
		self.assertNotIn(platform, [u["email"] for u in users.list_users()["users"]])
		for call in (
			users.deactivate_user,
			users.reactivate_user,
			users.user_handover,
			users.resend_invitation,
		):
			with self.assertRaises(frappe.PermissionError):
				call(platform)
		with self.assertRaises(frappe.PermissionError):
			users.set_mobile(platform, fresh_mobile())
		self.assertEqual(frappe.db.get_value("User", platform, "enabled"), 1)

	def test_a_platform_admin_who_also_holds_a_managed_role_is_still_not_listed_or_changed(self):
		email, _ = self.invite(AGENT)
		frappe.get_doc(
			{
				"doctype": "Has Role",
				"parent": email,
				"parenttype": "User",
				"parentfield": "roles",
				"role": PLATFORM_ADMIN,
			}
		).insert(ignore_permissions=True)
		self.assertNotIn(email, [u["email"] for u in users.list_users()["users"]])
		with self.assertRaises(frappe.PermissionError):
			users.deactivate_user(email)

	def test_only_the_company_admin_may_call_these_methods(self):
		for name in (
			"list_users",
			"user_handover",
			"invite_user",
			"resend_invitation",
			"set_mobile",
			"deactivate_user",
			"reactivate_user",
		):
			self.assertEqual(allowed_roles(f"sellos.access.users.{name}"), frozenset({COMPANY_ADMIN}), name)
		for key in ("agent", "client", "channel_partner", "platform_admin", "sales_manager"):
			frappe.set_user(TEST_USERS[key]["email"])
			with self.assertRaises(frappe.PermissionError, msg=key):
				users.list_users()
			with self.assertRaises(frappe.PermissionError, msg=key):
				users.invite_user("p117_nobody@example.com", "No", AGENT)

	def test_the_regression_users_are_seeded_through_the_api_and_read_back(self):
		from sellos.tests import ui_fixtures

		ui_fixtures._seed_users(TEST_USERS["company_admin"]["email"], TEST_USERS["agent"]["email"])
		as_admin()
		listed = {u["email"]: u for u in users.list_users()["users"]}
		invited = listed[ui_fixtures.REGRESSION_INVITED_AGENT]
		self.assertTrue(invited["enabled"])
		self.assertFalse(invited["can_click_to_call"])
		former = listed[ui_fixtures.REGRESSION_FORMER_AGENT]
		self.assertFalse(former["enabled"])
		work = users.user_handover(ui_fixtures.REGRESSION_FORMER_AGENT)
		self.assertEqual([t["title"] for t in work["open_tasks"]], ["Regression send the brochure"])
		self.assertEqual(len(work["open_leads"]), 1)

	def test_the_spec_helpers_make_the_invitation_link_and_remove_only_spec_users(self):
		from sellos.tests import ui_fixtures

		email = f"{ui_fixtures.INVITE_PREFIX}{frappe.generate_hash(length=6).lower()}@example.com"
		with patch("frappe.sendmail"):
			users.invite_user(email, "Spec", AGENT)
		self.assertIn("/update-password?key=", ui_fixtures.invitation_link(email)["link"])
		ui_fixtures.remove_invited_users()
		self.assertFalse(frappe.db.exists("User", email))
		self.assertTrue(frappe.db.exists("User", TEST_USERS["agent"]["email"]))
