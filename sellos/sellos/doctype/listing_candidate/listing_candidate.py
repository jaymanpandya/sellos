# SOS-P6-08 Listing Candidate: a listing read from a portal, waiting for a person. Nothing publishes by itself.
import frappe
from frappe import _
from frappe.model.document import Document


class ListingCandidate(Document):
	def on_trash(self):
		frappe.throw(_("A candidate is rejected, never deleted."))
