"""Outgoing email, in one place (SOS-INT-2).

The Email card on Integrations keeps the company's SMTP details in Integration Settings. Frappe sends mail only
through an Email Account, so `apply_email_settings` turns the saved details into exactly one account, named
`SellOS Outgoing`, and every message in the product leaves through `send_mail`. `mail_state` looks at the account
Frappe will really use, so the Integrations card, the Users page and every sender agree on whether email works.
A guard test fails the build if any other module calls `frappe.sendmail`.

Capture host (tests only): on a site where `allow_tests` is set, an account whose SMTP host ends in `.invalid` is
not logged in to when it is saved, and mail sent through it is muted, never delivered. The browser spec of
SOS-INT-2 uses it. On any other site that host is treated like any other.
"""

import frappe
from frappe import _
from frappe.utils import cint

ACCOUNT = "SellOS Outgoing"
STORE = "Integration Settings"

READY, NOT_SET, FAILED = "ready", "not_set", "failed"

DEFAULT_PORT = 587
SSL_PORT = 465
PLAIN_PORT = 25  # no STARTTLS asked for on 25, as most relays on it are internal


def _saved() -> dict:
	"""The email fields of Integration Settings, the password decrypted. For use inside this module only."""
	doc = frappe.get_doc(STORE)
	value = lambda name: doc.get(name) or ""  # noqa: E731  an empty Int field reads 0
	return {
		"host": str(value("email_host")).strip(),
		"port": cint(value("email_port")) or DEFAULT_PORT,
		"user": str(value("email_user")).strip(),
		"password": doc.get_password("email_password", raise_exception=False) or "",
		"from_address": str(value("email_from_address")).strip(),
		"from_name": str(value("email_from_name")).strip(),
	}


def _capture(host) -> bool:
	return bool(frappe.conf.get("allow_tests")) and str(host or "").lower().endswith(".invalid")


def _has_details(saved) -> bool:
	return bool(saved["host"] and saved["from_address"])


def _effective():
	"""The row of the outgoing account Frappe sends through, or None. Read from the database, never cached."""
	return frappe.db.get_value(
		"Email Account",
		{"enable_outgoing": 1, "default_outgoing": 1},
		["name", "smtp_server", "awaiting_password"],
		as_dict=True,
	)


def mail_state() -> str:
	"""`ready` when the account mail goes through can send, `failed` when the company's details are saved but that
	account is missing, off, waiting for a password or not the default, `not_set` when nothing is set up."""
	effective = _effective()
	if effective and effective.smtp_server and not effective.awaiting_password:
		return READY
	return FAILED if (effective or _has_details(_saved())) else NOT_SET


def state_reason(state=None) -> str:
	"""A plain sentence for a state that is not ready, with no detail of the account in it."""
	state = state or mail_state()
	if state == READY:
		return ""
	if state == FAILED:
		return _(
			"The email details are saved, but no working outgoing account uses them. Save the Email card again."
		)
	return _("Enter the SMTP details and save them. Only SMTP sends mail today.")


def apply_email_settings() -> str:
	"""Make or update the one `SellOS Outgoing` account from the saved email details, or switch it off when those
	are blank. Safe to run twice. It never deletes an account and never changes another one, except that Frappe
	itself clears the default flag of any other account when this one becomes the default. Returns the state."""
	saved = _saved()
	exists = frappe.db.exists("Email Account", ACCOUNT)
	if not _has_details(saved):
		if exists:
			account = frappe.get_doc("Email Account", ACCOUNT)
			account.enable_outgoing = 0
			account.default_outgoing = 0
			_save(account)
		return mail_state()

	account = frappe.get_doc("Email Account", ACCOUNT) if exists else frappe.new_doc("Email Account")
	port = saved["port"]
	account.update(
		{
			"email_account_name": ACCOUNT,
			"email_id": saved["from_address"],
			"smtp_server": saved["host"],
			"smtp_port": str(port),
			"use_tls": 1 if port not in (SSL_PORT, PLAIN_PORT) else 0,
			"use_ssl_for_outgoing": 1 if port == SSL_PORT else 0,
			"login_id_is_different": 1 if saved["user"] and saved["user"] != saved["from_address"] else 0,
			"login_id": saved["user"] if saved["user"] != saved["from_address"] else None,
			"no_smtp_authentication": 0 if (saved["user"] or saved["password"]) else 1,
			"always_use_account_email_id_as_sender": 1,
			"always_use_account_name_as_sender_name": 1 if saved["from_name"] else 0,
			"enable_outgoing": 1,
			"default_outgoing": 1,
			"enable_incoming": 0,
			"awaiting_password": 0,
		}
	)
	if saved["password"]:
		account.password = saved["password"]
	_save(account)
	return mail_state()


def _save(account) -> None:
	"""Save the account, or leave nothing behind and raise one plain message. Frappe logs in to the SMTP host when
	an outgoing account is saved; whatever it says, it may hold the password, so none of it is passed on."""
	frappe.db.savepoint("sellos_mail")
	previous = (frappe.local.flags.in_test, frappe.in_test)
	if _capture(account.smtp_server):
		# Frappe then skips the SMTP login. Frappe 16 reads the module flag, older code the local one.
		frappe.local.flags.in_test = True
		frappe.in_test = True
	try:
		account.flags.ignore_permissions = True
		account.save()
	except Exception:
		frappe.db.rollback(save_point="sellos_mail")
		frappe.clear_messages()
		frappe.throw(
			_("The mail server did not accept these details, so nothing was changed. Check them and try again."),
			frappe.ValidationError,
		)
	finally:
		frappe.local.flags.in_test, frappe.in_test = previous
	frappe.clear_document_cache("Email Account", ACCOUNT)


def send_mail(**kwargs):
	"""The one place the product sends email. It leaves through the default outgoing account, which
	`apply_email_settings` keeps in step with the Email card."""
	effective = _effective()
	if effective and _capture(effective.smtp_server):
		previous = frappe.flags.mute_emails
		frappe.flags.mute_emails = True
		try:
			return frappe.sendmail(**kwargs)
		finally:
			frappe.flags.mute_emails = previous
	return frappe.sendmail(**kwargs)
