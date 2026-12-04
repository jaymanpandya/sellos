# P6.01 a payment against one invoice. It updates the invoice's paid amount and status.
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class Payment(Document):
	def validate(self):
		if flt(self.amount) <= 0:
			frappe.throw(_("A payment must be more than 0."))
		status = frappe.db.get_value("Invoice", self.invoice, "status")
		if status in ("Draft", "Void"):
			frappe.throw(_("A payment can only be taken against an issued invoice."))
		self.tenant = frappe.db.get_value("Invoice", self.invoice, "tenant")

	def on_update(self):
		self._refresh_invoice()

	def _refresh_invoice(self):
		paid = sum(frappe.get_all("Payment", filters={"invoice": self.invoice}, pluck="amount"))
		invoice = frappe.get_doc("Invoice", self.invoice)
		invoice.amount_paid = paid
		invoice.status = "Paid" if paid >= flt(invoice.total) else "Issued"
		invoice.save(ignore_permissions=True)

	def on_trash(self):
		frappe.throw(_("Payments are kept as a record."), frappe.PermissionError)
