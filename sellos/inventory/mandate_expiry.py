"""Mandate end date alerts (SOS-P7-11).

The agent of a signed mandate's seller lead and every Company Admin are told 30, 15 and 7 days before its end date,
in the app (an App Notification) and by email. Each person is told once for each of those days and each end date:
the dedupe key holds the mandate, its end date, the day count and the person, so running the job again, or every
hour, tells nobody twice, and a renewal (a new end date) starts the countdown again. The seller is never messaged.
Who is emailed is the agent and the Company Admins until the user preferences of SOS-P7-12 are built.
Consent never blocks: nothing here looks at consent.
"""

import frappe
from frappe import _
from frappe.utils import escape_html, get_url, getdate, now_datetime

from sellos import mail
from sellos.crm import notifications, response_times
from sellos.sellos.doctype.mandate.mandate import SIGNED, days_left

ALERT_DAYS = (30, 15, 7)
EVENT = "Mandate ending"


def _recipients(agent) -> list[str]:
	"""The mandate's agent first, then the Company Admins; each once, enabled users only."""
	return response_times._enabled([agent, *response_times.company_admins()])


def _email(user, title, message) -> None:
	address = frappe.db.get_value("User", user, "email") or user
	try:
		# send_mail never raises: it answers whether the mail server took the message (F9).
		mail.send_mail(recipients=[address], subject=title, message=escape_html(message)).check()
	except Exception as error:
		frappe.log_error(title="Mandate ending email failed", message=str(error))


def send_expiry_alerts(now=None) -> dict:
	"""Tell the right people of each signed, not archived mandate whose end date is exactly 30, 15 or 7 days away.
	Returns how many notifications were made."""
	today = getdate(now or now_datetime())
	made = 0
	for row in frappe.get_all(
		"Mandate",
		filters={"status": SIGNED, "archived": 0, "end_date": ["is", "set"]},
		fields=["name", "lead", "end_date"],
	):
		left = days_left(row.end_date, today)
		if left not in ALERT_DAYS:
			continue
		lead = frappe.db.get_value("Lead", row.lead, ["lead_title", "assigned_to"], as_dict=True) or {}
		title = _("Mandate ends in {0} days").format(left)
		message = _("The mandate for {0} ends on {1}, in {2} days. Renew it to keep the listing.").format(
			lead.get("lead_title") or row.lead, getdate(row.end_date).strftime("%d %b %Y"), left
		)
		message += " " + get_url("/sellos/crm/mandates/ending")
		for user in _recipients(lead.get("assigned_to")):
			key = f"{EVENT}:{row.name}:{row.end_date}:{left}:{user}"
			if notifications.notify(user, EVENT, title, message, lead=row.lead, dedupe_key=key):
				made += 1
				_email(user, title, message)
	return {"notified": made}
