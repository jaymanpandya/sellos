"""The mailbox that receives the alerts, read over IMAP with TLS and only ever read: nothing is marked, moved or
deleted, only an alert's body is downloaded, and no copy of an email is kept (which is why this does not go through
Frappe's Email Account, whose incoming mail is stored as Communications).
"""

import imaplib
import re
from email import policy
from email.parser import BytesParser

import frappe
from frappe import _
from frappe.utils import add_days, cint, now_datetime, today

from sellos.scraper.alerts import intake

SETTINGS = "Alert Email Settings"
FIRST_DAYS = 14
PER_RUN = 100
MAX_EMAIL_BYTES = 2 * 1024 * 1024


class MailboxError(Exception):
	"""A plain reason with no password in it."""


def configured(doc) -> bool:
	return bool(doc.host and doc.user and doc.get_password("password", raise_exception=False))


def rules(doc) -> list[dict]:
	saved = [
		{"portal": r.portal, "sender_domain": r.sender_domain, "subject_words": r.subject_words or ""}
		for r in doc.rules or []
	]
	return saved or intake.default_rules()


def connect(doc):
	"""An IMAP connection with the folder open read only."""
	try:
		client = imaplib.IMAP4_SSL(doc.host, cint(doc.port) or 993, timeout=20)
	except (OSError, imaplib.IMAP4.error):
		raise MailboxError(_("The mail server could not be reached.")) from None
	try:
		client.login(doc.user, doc.get_password("password"))
	except (OSError, imaplib.IMAP4.error, UnicodeError):
		raise MailboxError(_("The mail server refused the mailbox name or password.")) from None
	try:
		status, _data = client.select(f'"{(doc.folder or "INBOX").replace(chr(34), "")}"', readonly=True)
	except (OSError, imaplib.IMAP4.error, UnicodeError):
		status = "NO"
	if status != "OK":
		client.logout()
		raise MailboxError(_("That folder is not in the mailbox."))
	return client


def _fetch(client, uid, what) -> tuple[bytes, bytes]:
	status, data = client.uid("fetch", uid, what)
	for part in data or []:
		if status == "OK" and isinstance(part, tuple):
			return part[0], part[1]
	return b"", b""


def _uids(client, doc) -> list[int]:
	version = client.response("UIDVALIDITY")[1]
	version = version[0].decode() if version and version[0] else ""
	if version != (doc.uid_validity or ""):
		doc.uid_validity, doc.last_uid = version, 0
	if cint(doc.last_uid):
		criteria = ("UID", f"{cint(doc.last_uid) + 1}:*")
	else:
		since = frappe.utils.getdate(add_days(today(), -FIRST_DAYS))
		criteria = ("SINCE", since.strftime("%d-%b-%Y"))
	status, data = client.uid("search", None, *criteria)
	if status != "OK":
		raise MailboxError(_("The mailbox could not be searched."))
	return [u for u in (int(x) for x in (data[0] or b"").split()) if u > cint(doc.last_uid)][:PER_RUN]


def check() -> dict:
	"""Read what is new in the mailbox. Safe to run again."""
	doc = frappe.get_doc(SETTINGS)
	if not configured(doc):
		return {"message": _("No mailbox is connected.")}
	totals = {"emails": 0, "alerts": 0, "new": 0, "repeated": 0}
	try:
		client = connect(doc)
		try:
			wanted = rules(doc)
			for uid in _uids(client, doc):
				totals["emails"] += 1
				meta, headers = _fetch(
					client, str(uid), "(RFC822.SIZE BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)])"
				)
				head = BytesParser(policy=policy.default).parsebytes(headers)
				size = re.search(rb"RFC822\.SIZE (\d+)", meta)
				portal = intake.recognise(str(head.get("From", "")), str(head.get("Subject", "")), wanted)
				if portal and (not size or int(size.group(1)) <= MAX_EMAIL_BYTES):
					found = intake.take(_fetch(client, str(uid), "(BODY.PEEK[])")[1], wanted)
					totals["alerts"] += 1
					totals["new"] += found["new"]
					totals["repeated"] += found["repeated"]
				doc.last_uid = uid
		finally:
			try:
				client.logout()
			except (OSError, imaplib.IMAP4.error):
				pass
		connected = 1
		message = _("Emails read: {0}. Alerts: {1}. New listings: {2}. Seen before: {3}.").format(
			totals["emails"], totals["alerts"], totals["new"], totals["repeated"]
		)
	except MailboxError as error:
		connected, message = 0, str(error)
	except (OSError, imaplib.IMAP4.error):
		connected, message = 0, _("The connection to the mail server was lost.")
	for field, value in (
		("connected", connected),
		("last_checked", now_datetime()),
		("last_result", message),
		("last_uid", cint(doc.last_uid)),
		("uid_validity", doc.uid_validity or ""),
	):
		frappe.db.set_single_value(SETTINGS, field, value)
	return {"message": message, **totals}


def run_scheduled():
	"""Hourly, and only when a Company Admin has switched it on."""
	if frappe.db.exists("DocType", SETTINGS) and cint(frappe.db.get_single_value(SETTINGS, "enabled")):
		check()
