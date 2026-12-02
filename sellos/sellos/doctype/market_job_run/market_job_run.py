# SOS-P3-07 Market Job Run: written by sellos.intel.rates_store and sellos.intel.nightly, never by hand. Control site only.
import frappe
from frappe import _
from frappe.model.document import Document


class MarketJobRun(Document):
	def on_trash(self):
		frappe.throw(_("Market Job Run records are never deleted."))
