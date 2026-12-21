"""SOS-UI-LOGIN: every page a person sees before they sign in renders inside the one SellOS template.

The pages are Frappe's own (sign in and forgot password, the new password page of a reset link and an invitation,
the message page of an expired link, complete signup). The guard has two halves. Each route SellOS lists
(`sellos.sign_in.SIGN_IN_ROUTES`) is rendered as a guest and must carry the SellOS mark, the brand block and the one
stylesheet. And every page of Frappe or of an installed app that draws a sign in card must be in that list, so a
page that is added later cannot show Frappe's stock grey card without this test failing.
"""

import os
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.website.serve import get_response_content
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from sellos import mail, sign_in
from sellos.access import users
from sellos.testing.users import TEST_USERS, ensure_test_users

MARK = 'data-sellos-sign-in="1"'
STYLESHEET = "/assets/sellos/css/sellos_sign_in.css"
# Frappe files that draw a card in the sign in style: the card class, or the sign in sections.
CARD_MARKS = ("page-card", "for-login", "login-content")


def pages_with_a_sign_in_card():
	"""Routes of every www folder (apps installed on this site) whose template draws a sign in card."""
	routes = set()
	for app in frappe.get_installed_apps():
		folder = frappe.get_app_path(app, "www")
		if not os.path.isdir(folder):
			continue
		for name in os.listdir(folder):
			if not name.endswith(".html"):
				continue
			with open(os.path.join(folder, name), encoding="utf-8") as f:
				if any(mark in f.read() for mark in CARD_MARKS):
					routes.add(name[: -len(".html")])
	return routes


def render_as_guest(route, form=None):
	"""The page of a route as a guest sees it. Frappe's sign in pages read the request, so one is made."""
	frappe.local.request = Request(EnvironBuilder(path="/" + route).get_environ())
	frappe.local.form_dict = frappe._dict(form or {})
	return get_response_content("/" + route)


class TestSignInTemplate(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(self.restore_request, getattr(frappe.local, "request", None), frappe.local.form_dict)

	def restore_request(self, request, form_dict):
		frappe.local.request = request
		frappe.local.form_dict = form_dict

	def render(self, route):
		return render_as_guest(route)

	def test_every_sign_in_route_renders_with_the_sellos_template(self):
		for route in sign_in.SIGN_IN_ROUTES:
			html = self.render(route)
			self.assertIn(MARK, html, f"/{route} renders without the SellOS template")
			self.assertIn("sellos-sign-in-brand", html, f"/{route} has no brand block")
			self.assertIn(STYLESHEET, html, f"/{route} does not load the SellOS sign in stylesheet")

	def test_a_page_with_a_sign_in_card_is_in_the_list(self):
		self.assertEqual(
			sorted(pages_with_a_sign_in_card() - set(sign_in.SIGN_IN_ROUTES)),
			[],
			"These pages draw a sign in card but are not in sellos.sign_in.SIGN_IN_ROUTES",
		)

	def test_every_listed_route_exists_as_a_page(self):
		self.assertEqual(sorted(set(sign_in.SIGN_IN_ROUTES) - pages_with_a_sign_in_card()), [])

	def test_the_base_template_is_the_one_the_hook_sets(self):
		self.assertEqual(frappe.get_hooks("base_template")[-1], sign_in.BASE_TEMPLATE)
		self.assertIn("sellos.sign_in.update_website_context", frappe.get_hooks("update_website_context"))

	def test_a_page_that_is_not_a_sign_in_page_is_left_alone(self):
		self.assertFalse(sign_in.is_sign_in_route("enquiry"))
		self.assertFalse(sign_in.is_sign_in_route("sellos/crm/leads"))
		self.assertTrue(sign_in.is_sign_in_route("/login"))
		self.assertNotIn(MARK, self.render("enquiry"))

	def test_the_message_page_of_an_expired_link_is_in_the_template(self):
		html = render_as_guest(
			"message",
			{"title": "This link does not work", "message": "This sign in link has expired or is not valid."},
		)
		self.assertIn(MARK, html)
		self.assertIn("This sign in link has expired or is not valid.", html)


class TestBrand(IntegrationTestCase):
	def setUp(self):
		settings = frappe.get_doc("SellOS Settings")
		self.before = (settings.company_name, settings.logo)
		self.addCleanup(self.restore)

	def restore(self):
		frappe.db.set_single_value(
			"SellOS Settings", {"company_name": self.before[0], "logo": self.before[1]}
		)
		frappe.clear_cache(doctype="SellOS Settings")

	def set_branding(self, name, logo):
		frappe.db.set_single_value("SellOS Settings", {"company_name": name, "logo": logo})
		frappe.clear_cache(doctype="SellOS Settings")

	def test_with_no_company_it_is_the_sellos_tile(self):
		self.set_branding("", "")
		self.assertEqual(sign_in.brand(), {"name": "SellOS", "logo": "", "initial": "S"})

	def test_with_a_name_and_a_logo_it_is_the_companys(self):
		self.set_branding("Pandya Realtors", "/files/pandya.png")
		self.assertEqual(
			sign_in.brand(), {"name": "Pandya Realtors", "logo": "/files/pandya.png", "initial": "P"}
		)
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		html = render_as_guest("login")
		self.assertIn('src="/files/pandya.png"', html)
		self.assertIn("Pandya Realtors", html)
		self.assertNotIn("sellos-sign-in-tile", html)

	def test_with_a_name_and_no_logo_it_is_the_tile_and_the_name(self):
		self.set_branding("Pandya Realtors", "")
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		html = render_as_guest("login")
		self.assertIn("sellos-sign-in-tile", html)
		self.assertIn("Pandya Realtors", html)


class TestInvitationLink(IntegrationTestCase):
	"""The invitation mail links to the new password page and says it is an invitation (welcome=1)."""

	def test_the_invitation_mail_carries_the_welcome_link(self):
		ensure_test_users()
		email = TEST_USERS["agent"]["email"]
		self.addCleanup(frappe.db.set_value, "User", email, "reset_password_key", "")
		user = frappe.get_doc("User", email)
		with (
			patch.object(users, "mail_ready", return_value=True),
			patch.object(mail, "send_mail", return_value=mail.SendResult(True)) as send,
		):
			sent, reason = users._send_invitation(user)
		self.assertEqual((sent, reason), (True, ""))
		message = send.call_args.kwargs["message"]
		self.assertRegex(message, r"/update-password\?welcome=1&key=[A-Za-z0-9_-]+['\"<]")
		self.assertTrue(send.call_args.kwargs["now"])
