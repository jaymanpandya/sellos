# SOS-P4-11 a campaign form: the form a company copies onto its website for one campaign. It is archived,
# never deleted. What may be saved is checked in sellos.crm.campaign_forms.
import frappe
from frappe import _

from sellos.crm import campaign_forms
from sellos.crm.base import ArchiveOnly, stamp_archive


class CampaignForm(ArchiveOnly):
	def validate(self):
		campaign_forms.clean(self)
		stamp_archive(self)
		if frappe.db.exists("Campaign Form", {"form_name": self.form_name, "name": ["!=", self.name or ""]}):
			frappe.throw(_("A campaign form is already called {0}.").format(self.form_name))
