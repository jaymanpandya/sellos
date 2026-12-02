"""Comparables and market profiles in the web app (SOS-P3-08).

A Company Admin, a Sales Manager and an Agent read comparables and profiles of the buildings and projects they
can see. A Client, a Channel Partner and the Platform Admin do not. Every call checks the role, then that the
signed in user may read the building, project or micro market asked for. No party's name is returned.
"""

import json

import frappe
from frappe import _

from sellos.access.registry import sellos_api
from sellos.access.roles import AGENT, COMPANY_ADMIN, PLATFORM_ADMIN, SALES_MANAGER
from sellos.intel import comparables, profiles, reckoner

READERS = (COMPANY_ADMIN, AGENT, SALES_MANAGER)


@sellos_api(*READERS)
def get_comparables(kind, name, filters=None, start=0, page_length=25):
	"""The registered sales near a building, project or micro market, under optional filters on area, floor,
	date and type."""
	return comparables.comparables(kind, name, _filters(filters), start, page_length)


@sellos_api(*READERS)
def get_market_profile(kind, name, as_of=None):
	"""The five year trend, volume, resale against primary and price against the ready reckoner."""
	return profiles.profile(kind, name, as_of)


@sellos_api(PLATFORM_ADMIN, methods=["POST"])
def load_ready_reckoner(file_name):
	"""Load the ready reckoner rates from a file in the private files folder. Control site only."""
	return reckoner.load_ready_reckoner(file_name)


def _filters(filters):
	if isinstance(filters, str):
		try:
			filters = json.loads(filters) if filters else {}
		except ValueError:
			frappe.throw(_("The filters could not be read."))
	return filters
