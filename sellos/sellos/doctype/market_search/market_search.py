# SOS-P3-14: one LegiScore search and the credits it spent. Lives on the control site. It is the ledger the
# monthly budget is read from, so a search is never deleted.
import frappe
from frappe import _
from frappe.model.document import Document


class MarketSearch(Document):
	def on_trash(self):
		frappe.throw(_("A search is kept as the record of what was spent."))
