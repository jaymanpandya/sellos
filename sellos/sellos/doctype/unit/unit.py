# SOS-P4-01 a unit in a primary project, with its status and the log of its status changes.
import frappe
from frappe import _

from sellos.crm.base import ArchiveOnly, stamp_archive
from sellos.inventory.records import check_measures, log_status


class Unit(ArchiveOnly):
	def validate(self):
		self.unit_number = " ".join((self.unit_number or "").split())
		if not self.unit_number:
			frappe.throw(_("Enter the unit number."), frappe.MandatoryError)
		check_measures(self)
		if self.is_new() or self.has_value_changed("project"):
			if frappe.db.get_value("Project", self.project, "archived"):
				frappe.throw(_("The project {0} is archived.").format(self.project))
		other = frappe.db.get_value(
			"Unit",
			{"project": self.project, "unit_number": self.unit_number, "name": ["!=", self.name or ""]},
			"name",
		)
		if other:
			frappe.throw(
				_("Unit {0} is already in this project.").format(self.unit_number),
				frappe.DuplicateEntryError,
			)
		log_status(self)
		stamp_archive(self)
