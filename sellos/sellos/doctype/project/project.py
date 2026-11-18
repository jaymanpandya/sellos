# SOS-P4-01 a primary project, with its RERA number.
import frappe
from frappe import _

from sellos.crm.base import ArchiveOnly, stamp_archive
from sellos.inventory.records import check_rera, normalise_rera


class Project(ArchiveOnly):
	def validate(self):
		self.project_name = " ".join((self.project_name or "").split())
		self.rera_number = check_rera(self.rera_number)
		other = frappe.db.get_value(
			"Project", {"rera_number": self.rera_number, "name": ["!=", self.name or ""]}, "name"
		)
		if other:
			frappe.throw(
				_("The RERA number {0} already belongs to project {1}.").format(
					normalise_rera(self.rera_number), other
				),
				frappe.DuplicateEntryError,
			)
		if self.is_new() or self.has_value_changed("developer"):
			if frappe.db.get_value("Developer", self.developer, "archived"):
				frappe.throw(_("The developer {0} is archived.").format(self.developer))
		stamp_archive(self)
