# SOS-P3-06 whether a normalised transaction is an outlier, and why. Control site only.
# Written by sellos.intel.outlier_store, never by hand.
import frappe
from frappe import _
from frappe.model.document import Document


class OutlierFlag(Document):
	def on_trash(self):
		frappe.throw(_("An outlier flag is never deleted."))
