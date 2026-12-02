"""The role checked API to the outlier flags (SOS-P3-06). Control site only, Platform Admin only."""

import frappe
from frappe import _

from sellos.access.registry import sellos_api
from sellos.access.roles import PLATFORM_ADMIN
from sellos.intel import outlier_store
from sellos.provisioning.control import is_control_site


def _control_only():
	if not is_control_site():
		frappe.throw(_("Market data is read on the control site."), frappe.PermissionError)


@sellos_api(PLATFORM_ADMIN)
def list_comparable_transactions(include_flagged=0, start=0, page_length=50):
	"""Transactions for comparables. Flagged outliers are left out unless `include_flagged` is 1; each row shows
	whether it is flagged and the reason."""
	_control_only()
	return outlier_store.comparables(frappe.utils.cint(include_flagged) == 1, start, page_length)
