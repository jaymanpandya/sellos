# P0.10 company name, logo and brand colour. The setup wizard (P1.03) fills these in.
# SOS-P2-04 also holds "Consent enforcement": only a Company Admin may change it, and every change is
# logged as a comment on the settings (who, when, from and to). A single DocType keeps no earlier copy
# for change tracking to compare, so the log is written here.
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

from sellos.access.roles import COMPANY_ADMIN


class SellOSSettings(Document):
	def validate(self):
		was = cint(frappe.db.get_single_value(self.doctype, "consent_enforcement"))
		self.flags.consent_enforcement_was = was
		if was != cint(self.consent_enforcement) and COMPANY_ADMIN not in frappe.get_roles():
			frappe.throw(_("Only a Company Admin can change Consent enforcement."), frappe.PermissionError)

	def on_update(self):
		was = self.flags.consent_enforcement_was
		now = cint(self.consent_enforcement)
		if was is None or was == now:
			return
		self.add_comment(
			"Info",
			_("{0} turned Consent enforcement {1} (it was {2}).").format(
				frappe.session.user, _("On") if now else _("Off"), _("On") if was else _("Off")
			),
		)
