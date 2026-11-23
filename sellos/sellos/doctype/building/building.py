# SOS-P3-04 a building or project of the master, with its CTS and RERA numbers where known.
# Lives on the control site.
import frappe
from frappe import _
from frappe.model.document import Document

from sellos.intel import master


class Building(Document):
	def validate(self):
		self.building_name = (self.building_name or "").strip()
		with master.shown():
			self.cts_number = master.clean_cts(self.cts_number)
			self.rera_number = master.clean_rera(self.rera_number)
			self.aliases = master.clean_aliases(self.aliases)
		if frappe.db.get_value("Micro Market", self.micro_market, "active") == 0 and self.is_new():
			frappe.throw(_("That micro market is switched off."))
		clash = frappe.db.get_value(
			"Building",
			{
				"building_name": self.building_name,
				"micro_market": self.micro_market,
				"name": ["!=", self.name],
			},
		)
		if clash:
			frappe.throw(_("This micro market already has a building or project with that name."))

	def on_trash(self):
		frappe.throw(_("A building is switched off, never deleted."))
