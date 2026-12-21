# SOS-INT-3: a site where SOS-INT-2 already ran holds an account that was never logged in to, so Frappe's SMTP check
# was skipped (it always is inside a patch). Apply the saved details again, now with the real login check, and record
# the plain result. A site with no saved details, or whose email is already ready, is left alone.
import frappe

from sellos import mail


def execute():
	if not frappe.db.exists("DocType", "Integration Settings"):
		return
	if not mail._has_details(mail._saved()) or mail.mail_state() == mail.READY:
		return
	try:
		state = mail.apply_email_settings()
	except Exception:
		frappe.log_error(title="SOS-INT-3 could not apply the saved email details")
		return
	if state != mail.READY:
		frappe.log_error(title="SOS-INT-3 email is not ready after the migrate", message=mail.state_reason(state))
