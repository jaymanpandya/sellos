# SOS-P7-11 adds the end date and the renewals to the Mandate DocType, and gives every mandate already on a site
# the end date its start and term work out to. Running it again changes nothing.
import frappe
from frappe.utils import add_months, cint, getdate


def execute():
	for doctype in ("mandate_renewal", "mandate", "app_notification"):
		frappe.reload_doc("sellos", "doctype", doctype)
	rows = frappe.get_all(
		"Mandate", filters={"end_date": ["is", "not set"]}, fields=["name", "start_date", "term_months"]
	)
	for row in rows:
		if row.start_date and cint(row.term_months):
			end = add_months(getdate(row.start_date), cint(row.term_months))
			frappe.db.set_value("Mandate", row.name, "end_date", end, update_modified=False)
