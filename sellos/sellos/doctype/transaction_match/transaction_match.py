# SOS-P3-05 the building a normalised transaction was matched to, with its confidence, or Review.
# Lives on the control site only. Written by sellos.intel.match_store, never by hand.
import frappe
from frappe import _
from frappe.model.document import Document


class TransactionMatch(Document):
	def on_trash(self):
		frappe.throw(_("A match is never deleted."))
