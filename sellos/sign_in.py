"""The one template of every page a person sees before they are signed in (SOS-UI-LOGIN).

Frappe draws these pages itself: sign in, forgot password and the two step code (`/login`), the new password page
that a reset link or an invitation opens (`/update-password`), the message page that shows an expired or used
link (`/message`) and `/complete_signup`. Each keeps Frappe's own form and its own way of working. What SellOS owns
is the look, and it is one thing for all of them: the base template `sellos/templates/sellos_base.html` (the
`base_template` hook) draws the brand block when `sellos_sign_in` is set, and `public/css/sellos_sign_in.css`
styles every card. This module decides which routes are sign in routes and what the brand block shows. Add a
route here and nowhere else; `sellos/test_sign_in_template.py` fails when a page of Frappe that draws a sign in
card is not listed.
"""

import frappe

from sellos.spa import get_company_branding

# Every route that shows a sign in card. Routes are written without the leading slash, as Frappe names them.
SIGN_IN_ROUTES = (
	"login",
	"update-password",
	"message",
	"complete_signup",
)

# The name of the base template the `base_template` hook sets. The guard reads it from here.
BASE_TEMPLATE = "sellos/templates/sellos_base.html"


def is_sign_in_route(route) -> bool:
	return (route or "").strip("/") in SIGN_IN_ROUTES


def brand() -> dict:
	"""What the brand block shows: the company's logo and name when it has them, else the SellOS tile."""
	branding = get_company_branding()
	name = (branding["name"] or "").strip() or "SellOS"
	return {"name": name, "logo": branding["logo"] or "", "initial": name[:1].upper()}


def update_website_context(context):
	"""Hook `update_website_context`: mark the sign in routes and give them the brand block."""
	route = context.get("route") or context.get("pathname") or getattr(frappe.local, "path", "") or ""
	if not is_sign_in_route(route):
		return
	context.sellos_sign_in = 1
	context.sellos_brand = brand()
