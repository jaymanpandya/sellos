# SOS-WA-1: a company's WhatsApp flow. Written only by sellos.whatsapp.flows. Archived, never deleted.
import frappe

from sellos.crm.base import ArchiveOnly, stamp_archive


class Flow(ArchiveOnly):
	def validate(self):
		self.flow_name = (self.flow_name or "").strip()
		stamp_archive(self)
		if self.archived:
			self.status = "Archived"
		elif self.status == "Archived":
			self.status = "Published" if self.published_version else "Draft"
		if not self.flow_name:
			frappe.throw(frappe._("A flow needs a name."))
