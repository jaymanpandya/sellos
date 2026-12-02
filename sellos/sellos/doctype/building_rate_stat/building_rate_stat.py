# SOS-P3-07 Building Rate Stat: written by sellos.intel.rates_store and sellos.intel.nightly, never by hand. Control site only.
import frappe
from frappe import _
from frappe.model.document import Document


class BuildingRateStat(Document):
	def on_trash(self):
		frappe.throw(_("Building Rate Stat records are never deleted."))
