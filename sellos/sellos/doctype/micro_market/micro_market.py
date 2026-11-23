# SOS-P3-04 a micro market of the Bandra to Andheri corridor, with its boundary. Lives on the control site.
import frappe
from frappe import _
from frappe.model.document import Document

from sellos.intel import master


class MicroMarket(Document):
	def validate(self):
		self.market_name = (self.market_name or "").strip()
		with master.shown():
			self.boundary = master.clean_boundary(self.boundary)

	def on_trash(self):
		frappe.throw(_("A micro market is switched off, never deleted."))
