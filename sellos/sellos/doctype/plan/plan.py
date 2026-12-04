# P1.01 a plan: a name, a switch and a user limit. P6.01 adds the other limits and the prices.
import frappe
from frappe import _
from frappe.model.document import Document

# Every limit the worker writes into the new site's sellos_limits (P1.02). 0 means no limit.
LIMIT_FIELDS = ("max_users", "max_listings", "max_projects", "max_leads", "max_storage_mb")
PRICE_FIELDS = ("monthly_price", "yearly_price")


def limits_of(plan):
	"""The limits of a Plan record as {field: int}; an empty field is 0 (no limit)."""
	return {field: frappe.utils.cint(plan.get(field)) for field in LIMIT_FIELDS}


class Plan(Document):
	def validate(self):
		for field in LIMIT_FIELDS + PRICE_FIELDS:
			if (self.get(field) or 0) < 0:
				frappe.throw(_("{0} can not be less than 0.").format(_(self.meta.get_label(field))))

	def on_trash(self):
		frappe.throw(_("Plans are kept as a record. Switch one off instead."), frappe.PermissionError)
