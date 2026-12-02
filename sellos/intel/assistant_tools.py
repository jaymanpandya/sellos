"""The query tools of the agent assistant (SOS-P3-10). The assistant answers only through these.

Each tool is a plain read of the market data the signed in user may already see (SOS-P3-08, SOS-P3-09), under the
same role and record checks, and answers `{"data": ..., "records": [...]}`. `records` are the records behind the
figures: `doctype`, `name`, a `label` and, for a building, the `path` of its market profile in the web app. A tool
that finds nothing answers `{"found": 0, "refusal": "..."}` and no records: the assistant never fills the gap.

The party names tool exists for a Company Admin only (SOS-P3-12). It goes through `get_party_names`, which logs
every view, and no other tool returns a name.
"""

import frappe
from frappe import _

from sellos.access.roles import COMPANY_ADMIN
from sellos.intel import comparables, party_names, profiles, valuation

MAX_FOUND = 5
MAX_SALES = 10
MAX_NAME = 140

_STRING = {"type": "string"}
TOOLS = {
	"find_building": {
		"description": "Find the buildings of this company by name. Always call this first when a question names a building.",
		"input_schema": {"type": "object", "properties": {"name": _STRING}, "required": ["name"]},
	},
	"building_profile": {
		"description": "The five year trend, volume, resale against primary and price against the ready reckoner of one building (its id from find_building).",
		"input_schema": {"type": "object", "properties": {"building": _STRING}, "required": ["building"]},
	},
	"recent_sales": {
		"description": "The latest registered sales near one building, with the registration document number of each.",
		"input_schema": {"type": "object", "properties": {"building": _STRING}, "required": ["building"]},
	},
	"valuation_range": {
		"description": "A low, middle and high price for a carpet area (sq ft) in one building, or a refusal when too few sales exist.",
		"input_schema": {
			"type": "object",
			"properties": {"building": _STRING, "area_sqft": {"type": "number"}},
			"required": ["building", "area_sqft"],
		},
	},
	"party_names": {
		"description": "The buyer and seller names of one registration document. A Company Admin only. Every view is logged.",
		"input_schema": {
			"type": "object",
			"properties": {"document_number": _STRING},
			"required": ["document_number"],
		},
	},
}


def tools_for(roles) -> list[dict]:
	"""The tool definitions offered to the model: the party names tool only to a Company Admin."""
	return [
		{"name": name, **spec}
		for name, spec in TOOLS.items()
		if name != "party_names" or COMPANY_ADMIN in roles
	]


def _building_record(sub) -> dict:
	return {
		"doctype": "Building",
		"name": sub["name"],
		"label": sub["title"],
		"path": f"/inventory/buildings/{sub['name']}/market",
	}


def _sale_records(rows) -> list[dict]:
	return [
		{
			"doctype": "Transaction Rate",
			"name": r["record"],
			"label": f"Registration {r['document_number']}, {r['registration_date']}",
		}
		for r in rows[:MAX_SALES]
	]


def _refusal(text, **more) -> dict:
	return {"found": 0, "refusal": text, "records": [], **more}


def _building(name):
	"""The building subject, or a refusal result. The record is read as the signed in user."""
	name = str(name or "").strip()[:MAX_NAME]
	if not name or not frappe.db.exists("Building", name):
		return None, _refusal(_("There is no such building in this company's records."))
	try:
		sub = comparables.subject("building", name)
	except frappe.PermissionError:
		return None, _refusal(_("You cannot see that building."))
	if not sub["linked"]:
		return sub, _refusal(
			_("{0} is not linked to market data yet, so there are no figures for it.").format(sub["title"]),
			records=[_building_record(sub)],
		)
	return sub, None


def find_building(name="", **_ignored) -> dict:
	text = " ".join(str(name or "").split())[:MAX_NAME]
	if not text:
		return _refusal(_("Say which building."))
	rows = frappe.get_all(
		"Building",
		filters={"building_name": ["like", f"%{text.replace('%', '').replace('_', '')}%"]},
		fields=["name", "building_name", "platform_building"],
		order_by="building_name asc",
		limit=MAX_FOUND,
	)
	rows = [r for r in rows if frappe.has_permission("Building", "read", doc=r.name)]
	if not rows:
		return _refusal(_("No building called {0} is in this company's records.").format(text))
	return {
		"found": len(rows),
		"data": [
			{"building": r.name, "title": r.building_name, "linked_to_market_data": bool(r.platform_building)}
			for r in rows
		],
		"records": [
			{
				"doctype": "Building",
				"name": r.name,
				"label": r.building_name,
				"path": f"/inventory/buildings/{r.name}/market",
			}
			for r in rows
		],
	}


def building_profile(building="", **_ignored) -> dict:
	sub, refusal = _building(building)
	if refusal:
		return refusal
	p = profiles.profile("building", sub["name"])
	sales = comparables.sales_of(sub)
	trend, resale, reckoner = p["trend"], p["resale_against_primary"], p["reckoner"]
	return {
		"found": 1,
		"data": {
			"building": sub["title"],
			"sale_count": p["sale_count"],
			"periods": [
				{"label": x["label"], "sale_count": x["sale_count"], "median_rate_psf": x["median_rate"]}
				for x in trend["periods"]
			],
			"five_year_change_pct": trend["five_year_change_pct"] if trend["has_five_year_change"] else None,
			"resale_against_primary": resale,
			"against_ready_reckoner": reckoner,
		},
		"records": [_building_record(sub), *_sale_records(sales)],
	}


def recent_sales(building="", **_ignored) -> dict:
	sub, refusal = _building(building)
	if refusal:
		return refusal
	rows = comparables.sales_of(sub)
	if not rows:
		return _refusal(
			_("No registered sale has been matched to {0}.").format(sub["title"]),
			records=[_building_record(sub)],
		)
	return {
		"found": 1,
		"data": {
			"building": sub["title"],
			"total": len(rows),
			"sales": [
				{
					"registration_document": r["document_number"],
					"date": str(r["registration_date"]),
					"kind": r["sale_kind"],
					"carpet_area_sqft": r["carpet_area_sqft"],
					"rate_psf": r["rate_psf"],
					"consideration": r["consideration_amount"],
				}
				for r in rows[:MAX_SALES]
			],
		},
		"records": [_building_record(sub), *_sale_records(rows)],
	}


def valuation_range(building="", area_sqft=0, **_ignored) -> dict:
	sub, refusal = _building(building)
	if refusal:
		return refusal
	try:
		result = valuation.valuation("building", sub["name"], area_sqft)
	except frappe.ValidationError as error:
		return _refusal(str(error), records=[_building_record(sub)])
	rows = result.pop("comparables", [])
	records = [_building_record(sub), *_sale_records(rows)]
	if result.get("refused"):
		return _refusal(result.get("reason") or _("Too few comparable sales for a range."), records=records)
	keys = ("low", "middle", "high", "comparable_count", "method")
	return {"found": 1, "data": {k: result.get(k) for k in keys}, "records": records}


def party_names_of(document_number="", **_ignored) -> dict:
	if COMPANY_ADMIN not in frappe.get_roles():
		return _refusal(_("Party names are shown only to a Company Admin."))
	rows = party_names.get_party_names(str(document_number or "").strip()[:MAX_NAME])
	if not rows:
		return _refusal(_("No party names are kept for that registration document."))
	return {
		"found": len(rows),
		"data": rows,
		"records": [{"doctype": "Party Name", "name": str(document_number), "label": "Party names (logged)"}],
	}


RUNNERS = {
	"find_building": find_building,
	"building_profile": building_profile,
	"recent_sales": recent_sales,
	"valuation_range": valuation_range,
	"party_names": party_names_of,
}


def run(name, arguments) -> dict:
	"""Run one tool for the signed in user. An unknown tool, or one the role does not have, is refused."""
	if name not in RUNNERS or name not in {t["name"] for t in tools_for(frappe.get_roles())}:
		return _refusal(_("That tool is not available."))
	args = arguments if isinstance(arguments, dict) else {}
	args = {k: v for k, v in args.items() if k in TOOLS[name]["input_schema"]["properties"]}
	return RUNNERS[name](**args)
