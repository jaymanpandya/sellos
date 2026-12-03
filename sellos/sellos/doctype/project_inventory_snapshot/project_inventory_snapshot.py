# SOS-P3-16: one dated snapshot of a project's sold and booked inventory, from one RERA check. Lives on the
# control site. A snapshot is written once and never edited or deleted, so the series of them is the history.
# It carries no approval: the figures are read and approved in SOS-P3-17's review queue, a separate record, and
# nothing here feeds the Property Matcher or a published view.
import frappe
from frappe import _
from frappe.model.document import Document


class ProjectInventorySnapshot(Document):
	def validate(self):
		if not self.is_new():
			frappe.throw(_("A snapshot is never changed."))

	def on_trash(self):
		frappe.throw(_("A snapshot is never deleted."))
