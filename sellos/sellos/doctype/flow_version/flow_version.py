# SOS-WA-1: one version of a flow's step graph. A Draft may change; a Published or Retired version never.
import frappe
from frappe import _

from sellos.crm.base import ArchiveOnly


class FlowVersion(ArchiveOnly):
	def validate(self):
		from sellos.whatsapp.flows import steps

		before = self.get_doc_before_save()
		if before and before.status != "Draft" and before.graph != self.graph:
			frappe.throw(_("A published version never changes. Make a new draft."), frappe.ValidationError)
		steps.check_graph(self.graph)
		if self.status == "Published" and frappe.db.exists(
			"Flow Version", {"flow": self.flow, "status": "Published", "name": ["!=", self.name]}
		):
			frappe.throw(_("A flow has one published version."), frappe.ValidationError)
