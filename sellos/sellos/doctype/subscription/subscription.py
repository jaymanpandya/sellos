# P6.01 a subscription links one company (Tenant) to one Plan.
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, nowdate


class Subscription(Document):
	def validate(self):
		if not frappe.db.get_value("Plan", self.plan, "enabled"):
			frappe.throw(_("Plan {0} is switched off.").format(self.plan))
		if self.coupon and not frappe.db.get_value("Coupon", self.coupon, "enabled"):
			frappe.throw(_("Coupon {0} is switched off.").format(self.coupon))
		if self.current_period_end and getdate(self.current_period_end) < getdate(self.start_date):
			frappe.throw(_("The period can not end before the subscription starts."))
		if self.status != "Cancelled":
			other = frappe.db.exists(
				"Subscription",
				{"tenant": self.tenant, "status": ["!=", "Cancelled"], "name": ["!=", self.name]},
			)
			if other:
				frappe.throw(_("{0} already has a subscription. Cancel it first.").format(self.tenant))
		if self.status == "Cancelled" and not self.cancelled_on:
			self.cancelled_on = nowdate()

	def on_trash(self):
		frappe.throw(_("Subscriptions are kept as a record. Cancel one instead."), frappe.PermissionError)
