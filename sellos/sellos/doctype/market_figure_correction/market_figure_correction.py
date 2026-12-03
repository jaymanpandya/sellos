# SOS-P3-17: a person's correction of one source document's figures, kept so a later reading of the same
# document starts from it. Never deleted.
import frappe
from frappe import _
from frappe.model.document import Document


class MarketFigureCorrection(Document):
	def on_trash(self):
		frappe.throw(_("A correction is never deleted."))
