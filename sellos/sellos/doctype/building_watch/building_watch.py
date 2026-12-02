# SOS-P3-11 one agent watching one building. Agents reach it only through sellos.intel.watch_api, which acts
# on the signed in user; no role has a direct permission. Unwatching clears `watching`; the row is kept.
from frappe.model.document import Document


class BuildingWatch(Document):
	pass
