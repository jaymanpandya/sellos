# SOS-P3-07 Transaction Rate: written by sellos.intel.rates_store and sellos.intel.nightly, never by hand. Control site only.
import frappe
from frappe import _
from frappe.model.document import Document


class TransactionRate(Document):
	def on_trash(self):
		frappe.throw(_("Transaction Rate records are never deleted."))
