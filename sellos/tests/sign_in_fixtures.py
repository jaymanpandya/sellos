"""SOS-UI-LOGIN: server side helpers for cypress/integration/frontend/sign_in_pages.cy.js.

Run with bench execute (cy.bench), never over HTTP. Mail is captured: the reset and invitation mails are read back from
the Email Queue, where they wait with the status Not Sent. This site has no outgoing account and no scheduler, so nothing
is delivered, and a helper below refuses to hand a link over from a mail that was sent.
"""

import email
import re
from urllib.parse import urlparse

import frappe
from frappe.utils import add_to_date, now_datetime
from frappe.utils.password import check_password, update_password

from sellos.testing.users import PASSWORD, TEST_USERS

ROLE = "agent"
# A capture account: on a site with allow_tests, a host ending in .invalid is never logged in to and cannot be reached,
# so Frappe queues the mail and nothing leaves (sellos/mail.py, "Capture host"). The password is a fake.
CAPTURE_DETAILS = {
	"host": "mail.sign-in-spec.invalid",
	"port": "587",
	"user": "mailer@example.com",
	"password": "sign-in-spec-fake-password",
	"from_name": "Sign in spec",
	"from_address": "hello@example.com",
}
KEY_LINK = re.compile(r"/update-password\?key=[A-Za-z0-9_-]+")


def _email():
	return TEST_USERS[ROLE]["email"]


LIMIT_KEY = "sellos_sign_in_spec_reset_limit"


def _reset_limit(on):
	"""Frappe lets a guest ask for three reset links an hour, and the gate runs the spec several times in a row. While
	the spec runs the limit is high; afterwards it is put back to what it was."""
	if on:
		if frappe.cache.get_value(LIMIT_KEY) is None:
			current = frappe.db.get_single_value("System Settings", "password_reset_limit") or 0
			frappe.cache.set_value(LIMIT_KEY, current)
		frappe.db.set_single_value("System Settings", "password_reset_limit", 1000)
	else:
		before = frappe.cache.get_value(LIMIT_KEY)
		frappe.db.set_single_value("System Settings", "password_reset_limit", before or 3)
		frappe.cache.delete_value(LIMIT_KEY)


def _capture_mail(on):
	"""Turn the capture outgoing account on or off (the Email card's own path, sellos.mail)."""
	from sellos import mail

	_reset_limit(on)

	doc = frappe.get_doc("Integration Settings")
	for field, value in CAPTURE_DETAILS.items():
		doc.set(f"email_{field}", value if on else None)
	doc.flags.ignore_permissions = True
	doc.save()
	frappe.clear_document_cache("Integration Settings", "Integration Settings")
	mail.apply_email_settings()
	frappe.db.commit()  # nosemgrep: bench execute helper


def prepare():
	"""The test Agent exists, can sign in with the published password, mail is captured and none is waiting."""
	from sellos.tests.ui_fixtures import ensure_role_user

	_capture_mail(True)
	who = ensure_role_user(ROLE)
	update_password(who["user"], PASSWORD)
	frappe.db.set_value("User", who["user"], {"enabled": 1, "reset_password_key": ""})
	clear_mail()
	return who


def clear_mail():
	"""Forget the mail captured for the test Agent. Returns how many mails were forgotten."""
	names = frappe.get_all("Email Queue Recipient", filters={"recipient": _email()}, pluck="parent")
	if names:
		frappe.db.delete("Email Queue Recipient", {"parent": ("in", names)})
		frappe.db.delete("Email Queue", {"name": ("in", names)})
	frappe.db.commit()  # nosemgrep: bench execute helper
	return {"forgotten": len(names)}


def _text_of(raw):
	"""The readable text of a queued message: its parts, with the mail encoding (quoted printable) undone."""
	parts = []
	for part in email.message_from_string(raw or "").walk():
		payload = part.get_payload(decode=True)
		if payload:
			parts.append(payload.decode(part.get_content_charset() or "utf-8", errors="replace"))
	return "\n".join(parts)


def latest_mail():
	"""The newest mail captured for the test Agent: its status and the new password link inside it."""
	names = frappe.get_all(
		"Email Queue Recipient", filters={"recipient": _email()}, pluck="parent", order_by="creation desc"
	)
	for name in names:
		row = frappe.db.get_value("Email Queue", name, ["status", "message"], as_dict=True)
		found = KEY_LINK.search(_text_of(row.message))
		if found:
			return {"status": row.status, "link": found.group(0), "mails": len(names)}
	return {"status": "", "link": "", "mails": len(names)}


def make_link(kind):
	"""A new password link for the test Agent, as {"link": path}. kind: reset, invitation or expired."""
	if kind not in ("reset", "invitation", "expired"):
		raise ValueError("kind is reset, invitation or expired")
	user = frappe.get_doc("User", _email())
	link = urlparse(user._reset_password())
	path = f"{link.path}?{link.query}"
	if kind == "invitation":
		# What the invitation email carries (sellos.access.users._send_invitation).
		path = path.replace("/update-password?", "/update-password?welcome=1&", 1)
	if kind == "expired":
		# The link works for 20 minutes by default; this one was made two hours ago.
		frappe.db.set_value(
			"User",
			user.name,
			"last_reset_password_key_generated_on",
			add_to_date(now_datetime(), hours=-2),
			update_modified=False,
		)
	frappe.db.commit()  # nosemgrep: bench execute helper
	return {"link": path}


def password_works(password):
	"""{"works": True} when the test Agent can sign in with this password."""
	try:
		check_password(_email(), password)
	except frappe.AuthenticationError:
		return {"works": False}
	return {"works": True}


def restore():
	"""Put the test Agent back as the other specs expect them and switch the capture account off."""
	who = prepare()
	_capture_mail(False)
	return who
