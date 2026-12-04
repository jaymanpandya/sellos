# SOS-P6-10 Listing Candidate Poster: the name and phone number of the person who posted a Facebook group post.
# It lives only beside its candidate listing, with the phone masked like a lead's, and is deleted when the
# candidate is rejected (sellos.scraper.facebook.erase_poster). It has no change history on purpose: a history
# would keep the number after the delete.
from frappe.model.document import Document


class ListingCandidatePoster(Document):
	pass
