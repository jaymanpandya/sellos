# SOS-INT-2 gives every site that already holds saved email details its outgoing account, so nothing has to be
# entered again after the migrate. A site with no saved details is left alone. Running it again changes nothing.
import frappe

from sellos import mail


def execute():
	if not frappe.db.exists("DocType", "Integration Settings"):
		return
	if not mail._has_details(mail._saved()):
		return
	try:
		mail.apply_email_settings()
	except Exception:
		# The details are kept, and the Email card says they were not applied; saving it again retries.
		frappe.log_error(title="SOS-INT-2 could not apply the saved email details")
