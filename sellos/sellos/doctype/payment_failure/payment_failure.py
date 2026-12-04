# SOS-P6-03: one row per failed gateway payment of a subscription.
import frappe
from frappe import _
from frappe.model.document import Document


class PaymentFailure(Document):
	def on_trash(self):
		frappe.throw(_("Failed payments are kept as a record."), frappe.PermissionError)
