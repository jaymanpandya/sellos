# SOS-P2-04 one row for every call, SMS and WhatsApp contact: the lead's consent status and warning at
# that moment, and whether the contact was refused. Written only by sellos.crm.consent_check.
import frappe
from frappe import _

from sellos.crm.base import ArchiveOnly

# After it is written a check is never edited, except that the log entry it belongs to is linked once.
LINKABLE = ("reference_doctype", "reference_name")


class ConsentCheck(ArchiveOnly):
	def validate(self):
		if self.is_new():
			return
		for df in self.meta.fields:
			if df.fieldtype in ("Section Break",) or df.fieldname in LINKABLE:
				continue
			if self.has_value_changed(df.fieldname):
				frappe.throw(_("A consent check is never edited."), frappe.PermissionError)
		before = self.get_doc_before_save()
		if before and before.reference_name and self.has_value_changed("reference_name"):
			frappe.throw(_("This consent check already belongs to a log entry."), frappe.PermissionError)
