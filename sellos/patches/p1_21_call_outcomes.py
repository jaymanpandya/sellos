# SOS-P1-21 adds the Call Outcome and Lost Reason lists, with their standard entries, and the fields a
# logged call and a lost lead carry. Running it again changes nothing.
import frappe

from sellos.crm.call_outcomes import ensure_defaults


def execute():
	frappe.reload_doc("sellos", "doctype", "call_outcome")
	frappe.reload_doc("sellos", "doctype", "lost_reason")
	frappe.reload_doc("sellos", "doctype", "lead_activity")
	frappe.reload_doc("sellos", "doctype", "lead_task")
	frappe.reload_doc("sellos", "doctype", "lead")
	ensure_defaults()
