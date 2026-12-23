"""Outgoing email, in one place (SOS-INT-2).

The Email card on Integrations keeps the company's SMTP details in Integration Settings. Frappe sends mail only
through an Email Account, so `apply_email_settings` turns the saved details into exactly one account, named
`SellOS Outgoing`, and every message in the product leaves through `send_mail`. `mail_state` looks at the account
Frappe will really use, so the Integrations card, the Users page and every sender agree on whether email works.
A guard test fails the build if any other module calls `frappe.sendmail`.

Capture host (tests only): on a site where `allow_tests` is set, an account whose SMTP host ends in `.invalid` is
not logged in to when it is saved, and mail sent through it is muted, never delivered. The browser spec of
SOS-INT-2 uses it. On any other site that host is treated like any other.

SOS-INT-3: "saved" never means "works". Frappe skips its own SMTP login check inside a patch, and `frappe.sendmail`
with `now=True` only queues the send for after the commit, so the first version reported mail ready and an
invitation sent for an account that could not log in. Now:

* `apply_email_settings` always puts the login and the password of the saved details on the account, marks the
  account as awaiting its password when there is none, and then makes a real SMTP login (`verify_login`), recording
  the plain result in Integration Settings (`check_results`, key `email_account`) next to a keyed hash of the details.
* `mail_state` is `ready` only when the account has a login, a decryptable password and a passed login check that
  belongs to the details now saved. Otherwise it is `failed`, and `state_reason` says why in plain words.
* `send_mail` sends at once, reads the Email Queue row afterwards and returns a `SendResult` that is true only when
  the row is Sent. It never raises and the reason never holds a secret.
"""

import hashlib
import hmac
import json
import re
import smtplib

import frappe
from frappe import _
from frappe.utils import cint, now_datetime
from frappe.utils.password import get_decrypted_password, get_encryption_key

ACCOUNT = "SellOS Outgoing"
STORE = "Integration Settings"

READY, NOT_SET, FAILED = "ready", "not_set", "failed"

DEFAULT_PORT = 587
SSL_PORT = 465
PLAIN_PORT = 25  # no STARTTLS asked for on 25, as most relays on it are internal

CHECK_KEY = "email_account"  # the key of the last real login check in Integration Settings `check_results`
LOGIN_TIMEOUT = 15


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
		list(_effective_fields()),
		as_dict=True,
	)


def _fingerprint(saved) -> str:
	"""A keyed hash of the saved details, so a recorded check is ignored once any of them changes."""
	body = json.dumps(saved, sort_keys=True).encode()
	return hmac.new(get_encryption_key().encode(), body, hashlib.sha256).hexdigest()


def _results() -> dict:
	raw = frappe.db.get_single_value(STORE, "check_results") or "{}"
	try:
		data = json.loads(raw)
	except ValueError:
		return {}
	return data if isinstance(data, dict) else {}


def record_check(ok, reason="") -> None:
	"""Record the outcome of a real login or a real send for the details saved now. The record holds a plain
	reason and a keyed hash, never a password."""
	results = _results()
	results[CHECK_KEY] = {
		"ok": bool(ok),
		"reason": "" if ok else str(reason or "")[:300],
		"at": str(now_datetime()),
		"fingerprint": _fingerprint(_saved()),
	}
	frappe.db.set_single_value(STORE, "check_results", json.dumps(results))


def _account_password(name) -> str:
	return get_decrypted_password("Email Account", name, "password", raise_exception=False) or ""


def _credentials_problem(row) -> str:
	"""Why an outgoing account can not log in, in a plain sentence, or "" when it carries a login and a password."""
	if not row.smtp_server:
		return _("The outgoing account has no SMTP host.")
	if row.awaiting_password and not row.no_smtp_authentication:
		return _(
			"The outgoing account is waiting for its SMTP password. Enter it on the Email card and save."
		)
	if row.no_smtp_authentication:
		return ""
	if not (row.login_id or row.email_id):
		return _("The outgoing account has no login.")
	if not _account_password(row.name):
		return _("The outgoing account has no SMTP password. Enter it on the Email card and save.")
	return ""


def _assess() -> tuple[str, str]:
	"""(state, plain reason). The reason is empty when ready and never holds a secret."""
	row = _effective()
	if not row:
		if _has_details(_saved()):
			return FAILED, _(
				"The email details are saved, but no working outgoing account uses them. Save the Email card again."
			)
		return NOT_SET, _("Enter the SMTP details and save them. Only SMTP sends mail today.")
	problem = _credentials_problem(row)
	if problem:
		return FAILED, problem
	if row.name == ACCOUNT:
		record = _results().get(CHECK_KEY)
		if not record or not hmac.compare_digest(record.get("fingerprint", ""), _fingerprint(_saved())):
			return FAILED, _(
				"The login to the mail server has not been checked with these details. Press Send test email, or save the Email card again."
			)
		if not record.get("ok"):
			return FAILED, record.get("reason") or _("The mail server did not accept the login.")
	return READY, ""


def mail_state() -> str:
	"""`ready` only when the account mail goes through has a login, a decryptable password and a passed real login
	check. `failed` when the company's details are saved (or an account exists) but that does not hold, `not_set`
	when nothing is set up."""
	return _assess()[0]


def state_reason(state=None) -> str:
	"""A plain sentence for a state that is not ready, with no detail of the account in it."""
	current, reason = _assess()
	return "" if (state or current) == READY else reason


def keep_smtp_login(*args, **kwargs) -> None:
	"""Stop Frappe greeting the server again after it logs in (F31). Brevo forgets the login on that second EHLO
	and then refuses the message with "502 Please authenticate first". A second EHLO is only needed after a SASL
	security layer (RFC 4954), which a password login never sets up. A hook before every request and job, so
	Frappe's own mail is covered too."""
	frappe.local.conf.smtp_no_ehlo_after_auth = 1


def greet_after_login(server) -> None:
	"""What Frappe does between the login and the message, so a check meets the server exactly as a send does."""
	if not frappe.conf.smtp_no_ehlo_after_auth:
		server.ehlo()


def refusal(code, text) -> str:
	"""The one sentence for a server that refuses a message, used by the checks and by a real send."""
	text = text.decode(errors="replace") if isinstance(text, bytes) else str(text)
	return _("The mail server refused the message ({0}: {1}).").format(code, text.strip()[:120].rstrip("."))


def sender_refusal(code, text, address) -> str:
	return f"{refusal(code, text)} {_('It was refused for the sender address {0}.').format(address)}"


class CheckFailed(Exception):
	"""A login or send check that failed; its text is a plain reason with no secret in it."""


def _probe(row) -> None:
	"""Log in to the account's SMTP host the way Frappe will, or raise CheckFailed with a plain reason."""
	keep_smtp_login()
	login = None if row.no_smtp_authentication else (row.login_id or row.email_id)
	password = None if row.no_smtp_authentication else _account_password(row.name)
	try:
		port = cint(row.smtp_port) or (SSL_PORT if row.use_ssl_for_outgoing else DEFAULT_PORT)
		if row.use_ssl_for_outgoing:
			server = smtplib.SMTP_SSL(row.smtp_server, port, timeout=LOGIN_TIMEOUT)
		else:
			server = smtplib.SMTP(row.smtp_server, port, timeout=LOGIN_TIMEOUT)
		try:
			if row.use_tls and not row.use_ssl_for_outgoing:
				server.ehlo()
				server.starttls()
			server.ehlo()
			if server.has_extn("auth") and not (login and password):
				raise CheckFailed(_("The mail server needs a login, and the account has none."))
			if login and password:
				server.login(login, password)
				greet_after_login(server)
			server.noop()
			_check_sender(server, row.email_id)
		finally:
			try:
				server.quit()
			except (smtplib.SMTPException, OSError):
				pass
	except smtplib.SMTPAuthenticationError:
		raise CheckFailed(_("The mail server refused the SMTP user and password.")) from None
	except CheckFailed:
		raise
	except (smtplib.SMTPException, OSError):
		raise CheckFailed(_("The mail server could not be reached with this host and port.")) from None


def _check_sender(server, address) -> None:
	"""The sender check a send makes (MAIL FROM), so the login check and a real send agree (F9, F31)."""
	if not address:
		return
	try:
		code, text = server.mail(address)
	except smtplib.SMTPResponseException as error:
		code, text = error.smtp_code, error.smtp_error
	try:
		server.rset()
	except (smtplib.SMTPException, OSError):
		pass
	if code >= 400:
		raise CheckFailed(sender_refusal(code, text, address))


def verify_login() -> tuple[bool, str]:
	"""Make a real SMTP login with what the `SellOS Outgoing` account carries and record the result. A capture host
	(tests only) counts as passed without a connection."""
	row = frappe.db.get_value(
		"Email Account", {"name": ACCOUNT, "enable_outgoing": 1}, list(_effective_fields()), as_dict=True
	)
	if not row:
		return False, _("There is no outgoing account to log in with.")
	problem = _credentials_problem(row)
	try:
		if problem:
			raise CheckFailed(problem)
		if not _capture(row.smtp_server):
			_probe(row)
	except CheckFailed as error:
		reason = str(error)
		record_check(False, reason)
		return False, reason
	record_check(True)
	return True, ""


def _effective_fields():
	return (
		"name",
		"smtp_server",
		"smtp_port",
		"awaiting_password",
		"login_id",
		"email_id",
		"no_smtp_authentication",
		"use_tls",
		"use_ssl_for_outgoing",
	)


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
	authenticated = bool(saved["user"] or saved["password"])
	login = saved["user"] or saved["from_address"]
	account.update(
		{
			"email_account_name": ACCOUNT,
			"email_id": saved["from_address"],
			"smtp_server": saved["host"],
			"smtp_port": str(port),
			"use_tls": 1 if port not in (SSL_PORT, PLAIN_PORT) else 0,
			"use_ssl_for_outgoing": 1 if port == SSL_PORT else 0,
			# The login is always written out, never left to Frappe's default, so the account carries exactly
			# the saved user (or, with a password but no user, the from address).
			"login_id_is_different": 1 if authenticated else 0,
			"login_id": login if authenticated else None,
			"no_smtp_authentication": 0 if authenticated else 1,
			"always_use_account_email_id_as_sender": 1,
			"always_use_account_name_as_sender_name": 1 if saved["from_name"] else 0,
			"enable_outgoing": 1,
			"default_outgoing": 1,
			"enable_incoming": 0,
			# Frappe's own signal for "the login is set but the password is not yet".
			"awaiting_password": 1 if authenticated and not saved["password"] else 0,
		}
	)
	if saved["password"]:
		account.password = saved["password"]
	_save(account)
	if authenticated and not saved["password"]:
		# A password saved earlier must not outlive the details it belonged to.
		frappe.db.delete("__Auth", {"doctype": "Email Account", "name": ACCOUNT, "fieldname": "password"})
	verify_login()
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
			_(
				"The mail server did not accept these details, so nothing was changed. Check them and try again."
			),
			frappe.ValidationError,
		)
	finally:
		frappe.local.flags.in_test, frappe.in_test = previous
	frappe.clear_document_cache("Email Account", ACCOUNT)


class MailFailed(Exception):
	"""A message that was not sent; its text is a plain reason with no secret in it."""


class SendResult:
	"""What `send_mail` returns: `ok` is true only when the Email Queue row ended Sent. `reason` is a plain
	sentence with no secret in it. It is truthy when ok."""

	def __init__(self, ok, reason="", queue=None, muted=False):
		self.ok, self.reason, self.queue, self.muted = bool(ok), str(reason or ""), queue, muted

	def __bool__(self):
		return self.ok

	def as_dict(self) -> dict:
		return {"ok": self.ok, "reason": self.reason}

	def check(self) -> "SendResult":
		"""Raise MailFailed with the plain reason unless the message was sent, for a caller that already handles errors."""
		if not self.ok:
			raise MailFailed(self.reason)
		return self


def _plain_error(error, secrets=()) -> str:
	"""A plain sentence for the error text Frappe keeps on an Email Queue row (a traceback)."""
	text = str(error or "")
	for secret in secrets:
		if secret:
			text = text.replace(secret, "***")
	refused = re.search(r"\((\d{3}),\s*b?['\"]([^'\"]{1,120})['\"]", text)
	if "AuthenticationError" in text or "credentials" in text.lower():
		return _("The mail server refused the SMTP user and password.")
	if refused:
		return refusal(refused.group(1), refused.group(2))
	if "OSError" in text or "Connection" in text or "timed out" in text:
		return _("The mail server could not be reached.")
	return _("The mail server did not accept the message.")


def send_mail(**kwargs) -> SendResult:
	"""The one place the product sends email. It leaves through the default outgoing account, which
	`apply_email_settings` keeps in step with the Email card. The message is sent now, not after the commit, and the
	Email Queue row is read afterwards: the result is ok only when that row is Sent. This never raises."""
	keep_smtp_login()
	kwargs["now"] = False  # Frappe would send after the commit and report nothing; it is sent below
	try:
		effective = _effective()
		if effective and _capture(effective.smtp_server):
			previous = frappe.flags.mute_emails
			frappe.flags.mute_emails = True
			try:
				frappe.sendmail(**kwargs)
			finally:
				frappe.flags.mute_emails = previous
			return SendResult(True, muted=True)
		if frappe.are_emails_muted():
			return SendResult(False, _("Email sending is switched off on this site."))
		queued = frappe.sendmail(**kwargs)
		queues = [q for q in (queued if isinstance(queued, list | tuple) else [queued]) if q]
		if not queues:
			return SendResult(False, _("There was nobody to send the message to."))
		secrets = (_account_password(effective.name),) if effective else ()
		for queue in queues:
			try:
				queue.send()
			except Exception:
				pass  # Frappe keeps the failure on the queue row, which is read next
			row = frappe.db.get_value("Email Queue", queue.name, ["status", "error"], as_dict=True)
			if not row or row.status != "Sent":
				return SendResult(False, _plain_error(row.error if row else "", secrets), queue.name)
		return SendResult(True, queue=queues[-1].name)
	except Exception:
		frappe.log_error(title="Sending an email failed")
		return SendResult(False, _("The message could not be sent."))
