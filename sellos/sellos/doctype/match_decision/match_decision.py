# SOS-P3-05 a reviewer's decision about which building a kind of record is for, reused for later records.
# Lives on the control site only. Every change is tracked (who, when, the old value).
import frappe
from frappe import _
from frappe.model.document import Document


class MatchDecision(Document):
	def on_trash(self):
		frappe.throw(_("A decision is never deleted."))
