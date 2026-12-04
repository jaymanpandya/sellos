# SOS-P6-08 Scraper Run: written by sellos.scraper.runner, never by hand.
import frappe
from frappe import _
from frappe.model.document import Document


class ScraperRun(Document):
	def on_trash(self):
		frappe.throw(_("Scraper runs are never deleted."))
