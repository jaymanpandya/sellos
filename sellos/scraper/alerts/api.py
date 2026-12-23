""" "Alert email intake" on Portal listings, Sources. Company Admin only. The mailbox name, host and password are
typed by the Company Admin: the password is kept encrypted and never read back."""

import re

import frappe
from frappe import _
from frappe.utils import cint

from sellos.access.registry import sellos_api
from sellos.access.roles import COMPANY_ADMIN
from sellos.scraper.alerts import intake, mailbox


def _state(doc) -> dict:
	ready = mailbox.configured(doc)
	if not ready:
		line = _("Not connected. Enter the mail server, mailbox and password, then press Test connection.")
	elif not doc.connected:
		line = _("Not connected. {0}").format(doc.last_result or _("Press Test connection."))
	elif not doc.enabled:
		line = _("Connected, but reading alert emails is switched off.")
	else:
		line = _("Connected. Alert emails are read every hour.")
	return {
		"host": doc.host or "",
		"port": cint(doc.port) or 993,
		"user": doc.user or "",
		"folder": doc.folder or "INBOX",
		"enabled": cint(doc.enabled),
		"connected": cint(doc.connected) if ready else 0,
		"password_saved": bool(doc.get_password("password", raise_exception=False)),
		"last_checked": doc.last_checked,
		"last_result": doc.last_result or "",
		"state_line": line,
		"rules": mailbox.rules(doc),
		"portals": list(intake.PORTALS),
	}


def _doc():
	return frappe.get_doc(mailbox.SETTINGS)


@sellos_api(COMPANY_ADMIN)
def get_alert_intake():
	return _state(_doc())


@sellos_api(COMPANY_ADMIN, methods=["POST"])
def save_alert_intake(values):
	"""Save the mailbox and the alert rules. A blank password keeps the saved one."""
	values = frappe.parse_json(values) if isinstance(values, str) else dict(values or {})
	doc = _doc()
	before = (doc.host, doc.user, doc.folder, cint(doc.port))
	host = str(values.get("host", doc.host or "")).strip()
	if host and not re.fullmatch(r"[A-Za-z0-9.\-]{1,253}", host):
		frappe.throw(_("The mail server is a name such as imap.example.com."))
	port = cint(values.get("port", doc.port)) or 993
	if not 1 <= port <= 65535:
		frappe.throw(_("The port is a number from 1 to 65535."))
	doc.host, doc.port = host, port
	doc.user = str(values.get("user", doc.user or "")).strip()[:140]
	doc.folder = str(values.get("folder", doc.folder or "")).strip()[:140] or "INBOX"
	doc.enabled = cint(values.get("enabled", doc.enabled))
	if values.get("password"):
		doc.password = str(values["password"])[:200]
	if "rules" in values:
		rows = []
		for row in values["rules"] or []:
			domain = str(row.get("sender_domain") or "").strip().lower().lstrip("@")
			words = str(row.get("subject_words") or "").strip()[:500]
			if row.get("portal") not in intake.PORTALS:
				frappe.throw(_("Choose the portal of each rule."))
			if not re.fullmatch(r"[a-z0-9\-]+(\.[a-z0-9\-]+)+", domain) or not words:
				frappe.throw(_("Each rule needs a sender domain and at least one subject word."))
			rows.append({"portal": row["portal"], "sender_domain": domain, "subject_words": words})
		doc.set("rules", rows)
	if values.get("password") or before != (doc.host, doc.user, doc.folder, doc.port):
		doc.connected, doc.last_result, doc.last_uid = 0, "", 0
	doc.flags.ignore_permissions = True
	doc.save()
	return _state(_doc())


@sellos_api(COMPANY_ADMIN, methods=["POST"])
def check_alert_connection():
	"""Log in and open the folder, reading nothing."""
	doc = _doc()
	if not mailbox.configured(doc):
		return {"ok": False, "message": _("Enter and save the details first."), "intake": _state(doc)}
	try:
		mailbox.connect(doc).logout()
		ok, message = True, _("The mailbox opened.")
	except mailbox.MailboxError as error:
		ok, message = False, str(error)
	except Exception:
		ok, message = False, _("The connection test failed. Try again.")
	frappe.db.set_single_value(mailbox.SETTINGS, "connected", cint(ok))
	frappe.db.set_single_value(mailbox.SETTINGS, "last_result", "" if ok else message)
	return {"ok": ok, "message": message, "intake": _state(_doc())}


@sellos_api(COMPANY_ADMIN, methods=["POST"])
def check_alerts_now():
	"""Read the mailbox now, on the worker."""
	if not mailbox.configured(_doc()):
		return {"message": _("No mailbox is connected.")}
	frappe.enqueue(
		"sellos.scraper.alerts.mailbox.check",
		queue="long",
		timeout=1800,
		now=bool(frappe.flags.in_test),
		enqueue_after_commit=not frappe.flags.in_test,
	)
	return {"message": _("The mailbox is being read. New listings appear under To review.")}
