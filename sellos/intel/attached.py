"""Comparables and the valuation range on a listing and on a mandate (SOS-P4-07).

A listing offers a unit or a property, and a mandate belongs to a seller lead whose property is for sale. Both name
the place the market data is read for: a unit's project, or a property's building (the company building of the
same name). The answer is the comparables and the valuation range of SOS-P3-08 and SOS-P3-09 for that place, each
comparable carrying the ids of its records and a link to the building's market profile.

The data licence switch (`Market Data Settings.comparables_allowed`, On by default, set by the Platform Admin)
decides whether any of it may be shown. When it is Off, `licence_allows` is False and every comparables method
answers only that the licence does not allow it: no figure, no record and no subject.
"""

import frappe
from frappe import _
from frappe.utils import flt

from sellos.intel import comparables, valuation

SETTINGS = "Market Data Settings"
LISTING, MANDATE = "Listing", "Mandate"
SHOWN = 10  # comparables listed on a screen; the market profile has the rest


def licence_allows() -> bool:
	"""The data licence switch. A site that never saved it is On."""
	# get_single_value answers 0 for a field never saved, so ask the table: no row means the default, On.
	rows = frappe.db.sql(
		"select `value` from `tabSingles` where `doctype` = %s and `field` = 'comparables_allowed'", SETTINGS
	)
	stored = rows[0][0] if rows else None
	return True if stored in (None, "") else bool(int(stored))


def require_licence():
	if not licence_allows():
		frappe.throw(_("Comparables are not available under the data licence."), frappe.PermissionError)


def _place_of_property(prop):
	"""(kind, name, area) for a property: the company building of the same name."""
	row = frappe.db.get_value("Property", prop, ["building_name", "carpet_area"], as_dict=True)
	if not row:
		return None
	building = (
		frappe.db.get_value("Building", {"building_name": row.building_name}) if row.building_name else None
	)
	return ("building", building, flt(row.carpet_area)) if building else None


def _place_of_unit(unit):
	row = frappe.db.get_value("Unit", unit, ["project", "carpet_area"], as_dict=True)
	if row and row.project and frappe.db.exists("Building", {"project": row.project}):
		return ("project", row.project, flt(row.carpet_area))
	return None


def place_of(doctype, name):
	"""Where the market data for a listing or a mandate is read: (kind, name, area in sq ft), or None when the
	record names no building or project that exists on this site. The record is read as the signed in user."""
	if doctype not in (LISTING, MANDATE):
		frappe.throw(_("Comparables are shown on a listing or a mandate."))
	if not name or not frappe.db.exists(doctype, name):
		frappe.throw(_("Choose a listing or a mandate."), frappe.DoesNotExistError)
	if not frappe.has_permission(doctype, "read", doc=name):
		frappe.throw(_("You cannot see that record."), frappe.PermissionError)
	if doctype == LISTING:
		unit, prop = frappe.db.get_value("Listing", name, ["unit", "property"])
		return (unit and _place_of_unit(unit)) or (prop and _place_of_property(prop)) or None
	lead = frappe.db.get_value("Mandate", name, "lead")
	prop = frappe.db.get_value("Lead", lead, "property") if lead else None
	return _place_of_property(prop) if prop else None


def attached(doctype, name) -> dict:
	"""The comparables and the valuation range for a listing or a mandate, or only `licensed: 0`."""
	if not licence_allows():
		return {"licensed": 0}
	out = {"licensed": 1, "found": 0, "subject": None, "area_sqft": 0, "valuation": None, "comparables": []}
	place = place_of(doctype, name)
	if not place:
		out["reason"] = _("This {0} is not tied to a building or project that has market data.").format(
			_(doctype.lower())
		)
		return out
	kind, subject_name, area = place
	try:
		sub = comparables.subject(kind, subject_name)
	except frappe.PermissionError:
		out["reason"] = _("You cannot see the market data of this place.")
		return out
	rows = comparables.sales_of(sub) if sub["linked"] else []
	out.update(
		found=1,
		subject={k: sub[k] for k in ("kind", "name", "title", "linked")},
		area_sqft=area,
		total=len(rows),
		comparables=[
			{**r, "registration_date": str(r["registration_date"]), "building_link": r["building"]}
			for r in rows[:SHOWN]
		],
	)
	if not sub["linked"]:
		out["reason"] = _("This place is not linked to market data yet.")
	if area > 0:
		out["valuation"] = valuation.valuation(kind, subject_name, area)
		out["valuation"].pop("comparables", None)
	else:
		out["valuation"] = None
		out["area_missing"] = 1
	return out
