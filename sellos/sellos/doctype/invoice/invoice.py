# P6.01 an invoice for one period of a subscription.
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate


class Invoice(Document):
	def validate(self):
		self.tenant = frappe.db.get_value("Subscription", self.subscription, "tenant")
		if flt(self.discount) > flt(self.amount):
			frappe.throw(_("The discount can not be more than the amount."))
		self.total = flt(self.amount) - flt(self.discount)
		if self.due_date and getdate(self.due_date) < getdate(self.invoice_date):
			frappe.throw(_("The due date can not be before the invoice date."))
		if self.period_start and self.period_end and getdate(self.period_end) < getdate(self.period_start):
			frappe.throw(_("The period can not end before it starts."))

	def on_trash(self):
		frappe.throw(_("Invoices are kept as a record. Void one instead."), frappe.PermissionError)
