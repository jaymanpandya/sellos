# P0.10 company name, logo and brand colour. The setup wizard (P1.03) fills these in.
# SOS-P2-04: the company setting "Consent enforcement" lives here, Off by default. Only a Company
# Admin changes it, and every change is kept in the version log (track_changes).
import frappe
from frappe import _
from frappe.model.document import Document

from sellos.access.roles import COMPANY_ADMIN


class SellOSSettings(Document):
	def validate(self):
		if self.has_value_changed("consent_enforcement") and frappe.session.user != "Administrator":
			if COMPANY_ADMIN not in frappe.get_roles():
				frappe.throw(
					_("Only a Company Admin can change Consent enforcement."), frappe.PermissionError
				)
