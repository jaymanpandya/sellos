# SOS-P6-02 loads the plan tiers in sellos/billing/plan_tiers.json as Plan records. Plans live on the
# control site only, so a company site is left alone. Running it again changes nothing.
import frappe

from sellos.billing.plan_tiers import load_plans
from sellos.provisioning.control import is_control_site


def execute():
	if not is_control_site():
		return
	frappe.reload_doc("sellos", "doctype", "plan")
	load_plans()
