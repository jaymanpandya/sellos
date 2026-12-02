# SOS-P3-10: one row for every question put to the agent assistant, with the tools it ran and the records behind
# the answer. Written by sellos.intel.assistant only. A Company Admin may read the rows; nobody changes or deletes one.
import frappe
from frappe import _
from frappe.model.document import Document


class AssistantQuestion(Document):
	def on_trash(self):
		frappe.throw(_("A logged question is never deleted."), frappe.PermissionError)
