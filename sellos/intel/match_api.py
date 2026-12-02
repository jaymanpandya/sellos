"""The role checked API to the matcher's review queue (SOS-P3-05). Control site only, Platform Admin only."""

import frappe
from frappe import _

from sellos.access.registry import sellos_api
from sellos.access.roles import PLATFORM_ADMIN
from sellos.intel import match_store
from sellos.provisioning.control import is_control_site


def _control_only():
	if not is_control_site():
		frappe.throw(_("Market data is read on the control site."), frappe.PermissionError)


@sellos_api(PLATFORM_ADMIN)
def list_match_review(start=0, page_length=50):
	"""The records the matcher was not sure of, least sure first."""
	_control_only()
	return match_store.review_queue(start, page_length)


@sellos_api(PLATFORM_ADMIN, methods=["POST"])
def decide_match(raw_transaction, platform_building=None):
	"""A reviewer's decision: the building a record is for, or none. Saved and reused for the same key."""
	_control_only()
	return match_store.decide(raw_transaction, platform_building or None)
