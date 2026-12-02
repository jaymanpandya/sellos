# SOS-P3-08 Ready Reckoner Rate: the government's rate for a locality, loaded from a file by
# sellos.intel.reckoner through the file adapter. Control site data, never edited by hand.
import frappe
from frappe import _
from frappe.model.document import Document


class ReadyReckonerRate(Document):
	def on_trash(self):
		frappe.throw(_("Ready reckoner rates are never deleted."))
