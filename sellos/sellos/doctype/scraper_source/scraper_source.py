# SOS-P6-08 Scraper Source: one portal's switches, limits and state. Made by sellos.scraper.sources, never deleted.
import frappe
from frappe import _
from frappe.model.document import Document


class ScraperSource(Document):
	def on_trash(self):
		frappe.throw(_("A source is switched off, never deleted."))
