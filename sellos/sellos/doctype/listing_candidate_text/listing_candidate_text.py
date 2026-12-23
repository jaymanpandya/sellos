# SellOS prompt 6: the message a candidate was read from. Kept apart so it has no change history, deleted when
# the candidate is rejected and after the retention days once approved.
from frappe.model.document import Document


class ListingCandidateText(Document):
	pass
