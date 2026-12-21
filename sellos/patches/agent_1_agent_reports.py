# SOS-AGENT-1: an Agent reads their own leads by source, and the deals they take part in with their own
# share. The reports that are new are made by the after migrate hook; this opens leads by source to the Agent
# on sites that already have it, once. A company that closes it again afterwards keeps it closed.
import frappe


def execute():
	frappe.reload_doc("sellos", "doctype", "report_definition")
	if frappe.db.exists("Report Definition", "leads-by-source"):
		frappe.db.set_value("Report Definition", "leads-by-source", "visible_to_agent", 1)
	from sellos.reports.engine import ensure_default_definitions

	ensure_default_definitions()
