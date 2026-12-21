"""Notification preferences and email alerts (SOS-P7-12).

Every alert type reaches a person in the app, by email, both or not at all (`CHANNELS`). The channel of one
alert for one person is, in this order:

1. the person's own choice (`save_my_preferences`);
2. else the company's default for that alert type, set by a Company Admin (`save_company_defaults`);
3. else "In the app": with no choice made, an alert is in the app only.

`sellos.crm.notifications.notify` asks `channel_for` before it makes anything: "Off" makes nothing, "By email"
makes a notification that the bell does not list, and "Both" makes one the bell lists and the email copies.
`sellos.crm.notifications.send_copies`, the one place SOS-P1-23 kept for email copies, calls `deliver`.

* Quiet hours. A person sets a window in India time (it may run past midnight). No email is sent inside it.
  An email due inside it stays Pending, and `send_pending`, which the scheduler runs, sends it once the window
  ends. The clock can be fixed for a test.
* Emails go through the email queue (`sellos.mail.send_mail`) under the company's branding (name, colour and logo of
  SellOS Settings). They name the record by its title with every phone number taken out, and link to it in the
  web app, never in the desk.
* A person never gets an email about a record they may not see: the lead is checked again when the email is
  sent, and a lead that is no longer theirs makes the email "Not sent".
* Consent never blocks: nothing here looks at consent.
"""

import re
from datetime import datetime
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.utils import cint, escape_html, get_datetime, get_time, get_url, now_datetime

from sellos import mail
from sellos.access.registry import sellos_api
from sellos.access.roles import AGENT, CHANNEL_PARTNER, COMPANY_ADMIN, SALES_MANAGER

PREFERENCE = "Notification Preference"
DEFAULT = "Notification Default"
QUIET_HOURS = "Notification Quiet Hours"
SETTINGS = "SellOS Settings"
NOTIFICATION = "App Notification"

IN_APP = "In the app"
BY_EMAIL = "By email"
BOTH = "Both"
OFF = "Off"
CHANNELS = (IN_APP, BY_EMAIL, BOTH, OFF)
EMAIL_CHANNELS = (BY_EMAIL, BOTH)
APP_CHANNELS = (IN_APP, BOTH)
# With no choice by the person or the company, an alert is in the app only.
FALLBACK = IN_APP

# Every alert type, in the order the screens list them. A test keeps it equal to the options of App
# Notification's event field, so a new alert type cannot be left without a preference.
EVENTS = (
	"Lead assigned",
	"Lead reassigned away",
	"Follow up due",
	"Follow up overdue",
	"Site visit tomorrow",
	"Response time missed",
	"WhatsApp handoff",
	"Market data run failed",
	"Mandate ending",
	"Market job failed",
	"New registration",
	"Listing source alert",
)

INDIA = ZoneInfo("Asia/Kolkata")
PENDING, SENT, NOT_SENT = "Pending", "Sent", "Not sent"
READERS = (AGENT, CHANNEL_PARTNER, COMPANY_ADMIN, SALES_MANAGER)
_TIME = re.compile(r"\d{1,2}:\d{2}(:\d{2})?")
_NUMBER_RUN = re.compile(r"\+?\d[\d\s\-()]{5,}\d")


def _plain(text) -> str:
	"""A line of text with anything shaped like a phone number taken out."""
	return " ".join(_NUMBER_RUN.sub("", str(text or "")).split())


# --- which channel -------------------------------------------------------------------------------------


def own_choice(user, event) -> str:
	"""The person's own channel for an alert type, or "" when they made no choice."""
	return frappe.db.get_value(PREFERENCE, {"user": user, "event": event}, "channel") or ""


def company_default(event) -> str:
	"""The company's channel for an alert type: its default, else "In the app"."""
	return frappe.db.get_value(DEFAULT, event, "channel") or FALLBACK


def channel_for(user, event) -> str:
	"""Where an alert of this type reaches this person: their choice, else the company's, else the app."""
	return own_choice(user, event) or company_default(event)


# --- quiet hours ---------------------------------------------------------------------------------------


def india_now(now=None):
	"""The moment in India time, as a plain datetime. A clock a test fixes is read as India time when it
	has no zone of its own."""
	if now is None:
		return datetime.now(INDIA).replace(tzinfo=None)
	moment = get_datetime(now)
	return moment.astimezone(INDIA).replace(tzinfo=None) if moment.tzinfo else moment


def _clock(value) -> str:
	return str(get_time(value))[:5] if value else ""


def quiet_hours(user) -> tuple[str, str]:
	"""The person's quiet hours as ("HH:MM", "HH:MM"), or ("", "") when they have none."""
	row = frappe.db.get_value(QUIET_HOURS, user, ["quiet_from", "quiet_to"], as_dict=True)
	if not row or not row.quiet_from or not row.quiet_to:
		return "", ""
	return _clock(row.quiet_from), _clock(row.quiet_to)


def in_quiet_hours(user, now=None) -> bool:
	"""True when it is inside the person's quiet hours, in India time. The window runs from its start up to
	but not including its end, and may pass midnight."""
	start, end = quiet_hours(user)
	if not start or not end or start == end:
		return False
	at = india_now(now).strftime("%H:%M")
	return start <= at < end if start < end else (at >= start or at < end)


# --- the email -----------------------------------------------------------------------------------------


def _is_partner_only(user) -> bool:
	roles = set(frappe.get_roles(user))
	return CHANNEL_PARTNER in roles and not roles & {COMPANY_ADMIN, SALES_MANAGER, AGENT}


def record_url(user, lead=None) -> str:
	"""Where the email sends the person: the lead in the web app (a partner's leads are in their own area), or
	the web app's start page."""
	if not lead:
		return get_url("/sellos")
	area = "partner" if _is_partner_only(user) else "crm"
	return get_url(f"/sellos/{area}/leads/{lead}")


def render_email(notification, user) -> tuple[str, str]:
	"""(subject, html) for one notification, in the company's branding. The text is escaped, every phone
	number is taken out of it, and the link goes to the web app."""
	settings = frappe._dict(
		{
			field: frappe.db.get_single_value(SETTINGS, field)
			for field in ("company_name", "brand_color", "logo")
		}
	)
	company = settings.company_name or "SellOS"
	colour = (
		settings.brand_color if re.fullmatch(r"#[0-9A-Fa-f]{6}", settings.brand_color or "") else "#1F2937"
	)
	logo = (
		f"<img src='{escape_html(get_url(settings.logo))}' alt='{escape_html(company)}' height='40'><br>"
		if settings.logo
		else ""
	)
	title = _plain(notification.title)
	message = _plain(notification.message)
	url = escape_html(record_url(user, notification.lead))
	html = (
		f"<div style='border-top:4px solid {colour};padding:12px'>{logo}"
		f"<p style='color:{colour};font-weight:bold'>{escape_html(company)}</p>"
		f"<h3>{escape_html(title)}</h3>"
		+ (f"<p>{escape_html(message)}</p>" if message else "")
		+ f"<p><a href='{url}'>{escape_html(_('Open it in SellOS'))}</a></p></div>"
	)
	return f"{company}: {title}", html


def _finish(notification, status) -> str:
	values = {"email_status": status}
	if status == SENT:
		values["emailed_on"] = now_datetime()
	frappe.db.set_value(NOTIFICATION, notification.name, values, update_modified=False)
	notification.update(values)
	return status


def deliver(notification, now=None) -> str:
	"""Send the email copy of one notification now, or leave it Pending inside the person's quiet hours.
	Returns "Pending", "Sent" or "Not sent". "Not sent" is the answer when the person no longer wants email
	for this alert type, may not see the record, is disabled, or the site has no outgoing email account."""
	from sellos.access import users
	from sellos.crm import notifications

	if notification.email_status != PENDING:
		return notification.email_status
	user = notification.recipient
	if in_quiet_hours(user, now):
		return PENDING
	if not cint(frappe.db.get_value("User", user, "enabled")):
		return _finish(notification, NOT_SENT)
	if channel_for(user, notification.event) not in EMAIL_CHANNELS:
		return _finish(notification, NOT_SENT)
	if notification.lead and not notifications.can_see_lead(user, notification.lead):
		return _finish(notification, NOT_SENT)
	if not users.mail_ready():
		return _finish(notification, NOT_SENT)
	subject, html = render_email(notification, user)
	address = frappe.db.get_value("User", user, "email") or user
	try:
		mail.send_mail(
			recipients=[address],
			subject=subject,
			message=html,
			reference_doctype=NOTIFICATION,
			reference_name=notification.name,
		)
	except Exception:
		frappe.log_error(title="Notification email failed")
		return _finish(notification, NOT_SENT)
	return _finish(notification, SENT)


def send_pending(now=None) -> int:
	"""The scheduler's job: send the emails that waited for quiet hours to end. Returns how many went."""
	names = frappe.get_all(
		NOTIFICATION,
		filters={"email_status": PENDING},
		order_by="creation asc, name asc",
		pluck="name",
		limit_page_length=0,
	)
	sent = 0
	for name in names:
		sent += deliver(frappe.get_doc(NOTIFICATION, name), now) == SENT
	return sent


# --- the screens' methods ------------------------------------------------------------------------------


def _clean_channel(value, allow_blank=False) -> str:
	value = str(value or "").strip()
	if allow_blank and not value:
		return ""
	if value not in CHANNELS:
		frappe.throw(_("Choose In the app, By email, Both or Off."))
	return value


def _clean_events(values) -> dict:
	"""The `{alert type: channel}` a screen sent, checked. A blank channel means no choice."""
	values = frappe.parse_json(values) if isinstance(values, str) else (values or {})
	if not isinstance(values, dict):
		frappe.throw(_("The choices could not be read."))
	clean = {}
	for event, channel in values.items():
		if event not in EVENTS:
			frappe.throw(_("{0} is not an alert type.").format(escape_html(str(event))))
		clean[event] = _clean_channel(channel, allow_blank=True)
	return clean


def _clean_clock(value) -> str:
	text = str(value or "").strip()
	if not text:
		return ""
	if not _TIME.fullmatch(text):
		frappe.throw(_("Enter quiet hours as hours and minutes, for example 22:00."))
	hours, minutes = (int(part) for part in text.split(":")[:2])
	if hours > 23 or minutes > 59:
		frappe.throw(_("Enter quiet hours as hours and minutes, for example 22:00."))
	return f"{hours:02d}:{minutes:02d}:00"


@sellos_api(*READERS)
def get_my_preferences():
	"""The signed in user's channel for each alert type (their own choice, the company default behind it and
	what applies) and their quiet hours. It shows nobody else's."""
	user = frappe.session.user
	own = dict(frappe.get_all(PREFERENCE, filters={"user": user}, fields=["event", "channel"], as_list=True))
	defaults = dict(frappe.get_all(DEFAULT, fields=["event", "channel"], as_list=True))
	alerts = [
		{
			"event": event,
			"own": own.get(event, ""),
			"company_default": defaults.get(event, FALLBACK),
			"channel": own.get(event) or defaults.get(event, FALLBACK),
		}
		for event in EVENTS
	]
	start, end = quiet_hours(user)
	return {"alerts": alerts, "quiet_from": start, "quiet_to": end, "channels": list(CHANNELS)}


@sellos_api(*READERS)
def save_my_preferences(alerts=None, quiet_from=None, quiet_to=None):
	"""Save the signed in user's choices. `alerts` is {alert type: channel}; a blank channel goes back to the
	company's default. Quiet hours are both times in India time, or both blank for none. It changes nobody
	else's."""
	user = frappe.session.user
	choices = _clean_events(alerts)
	start, end = _clean_clock(quiet_from), _clean_clock(quiet_to)
	if bool(start) != bool(end):
		frappe.throw(_("Set both the start and the end of quiet hours, or leave both empty."))
	for event, channel in choices.items():
		name = frappe.db.get_value(PREFERENCE, {"user": user, "event": event})
		if not channel and name:
			frappe.delete_doc(PREFERENCE, name, ignore_permissions=True, force=True)
		elif name:
			frappe.db.set_value(PREFERENCE, name, "channel", channel)
		elif channel:
			frappe.get_doc({"doctype": PREFERENCE, "user": user, "event": event, "channel": channel}).insert(
				ignore_permissions=True
			)
	if quiet_from is not None or quiet_to is not None:
		if frappe.db.exists(QUIET_HOURS, user):
			frappe.db.set_value(QUIET_HOURS, user, {"quiet_from": start or None, "quiet_to": end or None})
		elif start:
			frappe.get_doc(
				{"doctype": QUIET_HOURS, "user": user, "quiet_from": start, "quiet_to": end}
			).insert(ignore_permissions=True)
	return get_my_preferences()


@sellos_api(COMPANY_ADMIN)
def get_company_defaults():
	"""The company's default channel for each alert type."""
	defaults = dict(frappe.get_all(DEFAULT, fields=["event", "channel"], as_list=True))
	return {
		"alerts": [{"event": event, "channel": defaults.get(event, FALLBACK)} for event in EVENTS],
		"channels": list(CHANNELS),
	}


@sellos_api(COMPANY_ADMIN)
def save_company_defaults(defaults=None):
	"""Save the company's defaults, {alert type: channel}. A blank channel goes back to "In the app". A
	person's own choice still overrides them."""
	for event, channel in _clean_events(defaults).items():
		exists = frappe.db.exists(DEFAULT, event)
		if not channel and exists:
			frappe.delete_doc(DEFAULT, event, ignore_permissions=True, force=True)
		elif exists:
			frappe.db.set_value(DEFAULT, event, "channel", channel)
		elif channel:
			frappe.get_doc({"doctype": DEFAULT, "event": event, "channel": channel}).insert(
				ignore_permissions=True
			)
	return get_company_defaults()
