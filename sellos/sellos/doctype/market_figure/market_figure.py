# SOS-P3-17: one extracted figure waiting in the review queue (or approved, rejected or superseded). Lives on the
# control site, Platform Admin only. Written and changed only by the review queue code; never deleted.
import frappe
from frappe import _
from frappe.model.document import Document


class MarketFigure(Document):
	def validate(self):
		if not self.flags.from_review_code:
			frappe.throw(_("A figure is changed only in the review queue."))

	def on_trash(self):
		frappe.throw(_("A figure is never deleted."))
