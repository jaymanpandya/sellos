# SOS-P3-17: the log of the review queue. One row per action, written once, never changed or deleted.
import frappe
from frappe import _
from frappe.model.document import Document


class MarketFigureAction(Document):
	def validate(self):
		if not self.is_new():
			frappe.throw(_("A log row is never changed."))

	def on_trash(self):
		frappe.throw(_("A log row is never deleted."))
