"""Comparables (SOS-P3-08): the registered sales near a building, a project or a micro market.

A company's buildings are linked to the platform master by `platform_building` (SOS-P3-04). A comparable is a
registration the matcher tied to one of those platform buildings (SOS-P3-05) and the outlier check cleared
(SOS-P3-06), with its rate per square foot (SOS-P3-07, a Transaction Rate that is `included`). Only sales count: a
document type listed in `fixtures/sale_kinds.json` is Primary (the developer's first sale, an agreement for
sale) or Resale (a sale deed); a gift, a mortgage or a lease is not a comparable.

Filters (all optional): the carpet area (`min_area`, `max_area`, sq ft), the floor (`min_floor`, `max_floor`, read from
the property description; a record whose floor cannot be read is left out when a floor filter is given), the
registration date (`from_date`, `to_date`, both inclusive), the kind (`sale_kind`, Primary or Resale) and the
document type (`document_type`).

No party's name is read or returned (SOS-P3-12 keeps those on the control site). The rows are read from this
site's own copy of the market data: `read_sales` is the one place that does it, so when the control site's figures
reach company sites through the role checked feed, only that function changes.
"""

import json
import re
from pathlib import Path

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

KINDS = ("building", "project", "micro_market")
SALE_KINDS_FILE = Path(__file__).parent / "fixtures" / "sale_kinds.json"
MAX_PAGE = 100
RATE = "Transaction Rate"
NORMAL = "Normalised Transaction"
PLATFORM = "Platform Building"

_FLOOR_ORDINAL = re.compile(r"\b(\d{1,3})\s*(?:st|nd|rd|th)?\s*floor\b", re.IGNORECASE)
_FLOOR_NUMBER = re.compile(r"\bfloor\s*(?:no\.?|number|#)?\s*[:\-]?\s*(\d{1,3})\b", re.IGNORECASE)
_GROUND = re.compile(r"\bground\s*floor\b", re.IGNORECASE)


def sale_kinds() -> dict[str, str]:
	"""Document type (lower case) to Primary or Resale. Data, not code: see `fixtures/sale_kinds.json`."""
	data = json.loads(SALE_KINDS_FILE.read_text(encoding="utf-8"))
	return {k.lower(): v for k, v in data.items()}


def floor_of(description) -> int | None:
	"""The floor named in a property description ("Flat 1402, 14th floor"), 0 for the ground floor, or None."""
	text = str(description or "")
	if _GROUND.search(text):
		return 0
	for pattern in (_FLOOR_ORDINAL, _FLOOR_NUMBER):
		found = pattern.search(text)
		if found:
			return int(found.group(1))
	return None


# --- the subject ----------------------------------------------------------------------------------------------


def _check_read(doctype, name):
	if not name or not frappe.db.exists(doctype, name):
		frappe.throw(_("Choose a building, a project or a micro market."), frappe.DoesNotExistError)
	if not frappe.has_permission(doctype, "read", doc=name):
		frappe.throw(_("You cannot see that record."), frappe.PermissionError)


def subject(kind, name) -> dict:
	"""The buildings of a building, project or micro market, each with its platform building and locality."""
	if kind not in KINDS:
		frappe.throw(_("Choose a building, a project or a micro market."))
	if kind == "building":
		_check_read("Building", name)
		names, title = [name], frappe.db.get_value("Building", name, "building_name")
	elif kind == "project":
		_check_read("Project", name)
		names = frappe.get_all("Building", filters={"project": name}, pluck="name", order_by="creation asc")
		title = frappe.db.get_value("Project", name, "project_name")
	else:
		_check_read("Micro Market", name)
		names = frappe.get_all(
			"Building", filters={"micro_market": name}, pluck="name", order_by="creation asc"
		)
		title = frappe.db.get_value("Micro Market", name, "market_name")
	buildings = []
	for row in frappe.get_all(
		"Building",
		filters={"name": ["in", names or [""]]},
		fields=["name", "building_name", "platform_building"],
		order_by="creation asc",
	):
		platform = row.platform_building or ""
		if platform and not frappe.db.exists(PLATFORM, platform):
			platform = ""
		buildings.append(
			{
				"building": row.name,
				"title": row.building_name,
				"platform_building": platform,
				"locality": (frappe.db.get_value(PLATFORM, platform, "area_name") or "") if platform else "",
			}
		)
	return {
		"kind": kind,
		"name": name,
		"title": title or name,
		"buildings": buildings,
		"linked": sum(1 for b in buildings if b["platform_building"]),
	}


# --- the sales ------------------------------------------------------------------------------------------------


def read_sales(platform_buildings, from_date=None, to_date=None) -> list[dict]:
	"""Every included sale of these platform buildings between two dates, newest first. Only fields about the
	property and the price are read."""
	if not platform_buildings:
		return []
	filters = [["included", "=", 1], ["platform_building", "in", list(platform_buildings)]]
	if from_date:
		filters.append(["registration_date", ">=", from_date])
	if to_date:
		filters.append(["registration_date", "<=", to_date])
	rates = frappe.get_all(
		RATE,
		filters=filters,
		fields=[
			"name",
			"platform_building",
			"registration_date",
			"carpet_area_sqft",
			"consideration_amount",
			"rate_psf",
		],
		order_by="registration_date desc, name asc",
		limit_page_length=0,
	)
	if not rates:
		return []
	normal = {
		n.name: n
		for n in frappe.get_all(
			NORMAL,
			filters={"name": ["in", [r.name for r in rates]]},
			fields=["name", "source_record_id", "document_type_en", "property_description_en", "locality_en"],
			limit_page_length=0,
		)
	}
	kinds = sale_kinds()
	rows = []
	for r in rates:
		n = normal.get(r.name)
		kind = kinds.get(str(n.document_type_en or "").lower()) if n else None
		if not kind:
			continue  # not a sale
		rows.append(
			{
				"record": r.name,
				"document_number": n.source_record_id,
				"platform_building": r.platform_building,
				"registration_date": getdate(r.registration_date),
				"document_type": n.document_type_en,
				"sale_kind": kind,
				"carpet_area_sqft": flt(r.carpet_area_sqft),
				"floor": floor_of(n.property_description_en),
				"consideration_amount": flt(r.consideration_amount),
				"rate_psf": flt(r.rate_psf),
				"description": n.property_description_en or "",
				"locality": n.locality_en or "",
			}
		)
	return rows


def _number(value, name):
	if value in (None, ""):
		return None
	try:
		return float(value)
	except (TypeError, ValueError):
		frappe.throw(_("{0} must be a number.").format(name))


def clean_filters(filters=None) -> dict:
	"""The filters of a request, checked. Unknown keys are refused so a typo is not read as 'no filter'."""
	allowed = (
		"min_area",
		"max_area",
		"min_floor",
		"max_floor",
		"from_date",
		"to_date",
		"sale_kind",
		"document_type",
	)
	filters = dict(filters or {})
	unknown = [k for k in filters if k not in allowed]
	if unknown:
		frappe.throw(_("Unknown filter: {0}").format(", ".join(sorted(unknown))))
	out = {}
	for key in ("min_area", "max_area", "min_floor", "max_floor"):
		value = _number(filters.get(key), key)
		if value is not None:
			out[key] = value
	for key in ("from_date", "to_date"):
		if filters.get(key):
			try:
				out[key] = getdate(filters[key])
			except Exception:
				frappe.throw(_("{0} is not a date.").format(key))
	if filters.get("sale_kind"):
		if filters["sale_kind"] not in ("Primary", "Resale"):
			frappe.throw(_("The kind of sale is Primary or Resale."))
		out["sale_kind"] = filters["sale_kind"]
	if filters.get("document_type"):
		out["document_type"] = str(filters["document_type"])[:140]
	return out


def matches(row, f) -> bool:
	if "min_area" in f and row["carpet_area_sqft"] < f["min_area"]:
		return False
	if "max_area" in f and row["carpet_area_sqft"] > f["max_area"]:
		return False
	if "min_floor" in f or "max_floor" in f:
		if row["floor"] is None:
			return False
		if "min_floor" in f and row["floor"] < f["min_floor"]:
			return False
		if "max_floor" in f and row["floor"] > f["max_floor"]:
			return False
	if "sale_kind" in f and row["sale_kind"] != f["sale_kind"]:
		return False
	return not ("document_type" in f and row["document_type"].lower() != f["document_type"].lower())


def sales_of(sub, filters=None) -> list[dict]:
	"""The comparable sales of a subject (from `subject`) under the filters, newest first, each naming its building."""
	f = clean_filters(filters)
	by_platform = {b["platform_building"]: b for b in sub["buildings"] if b["platform_building"]}
	out = []
	for row in read_sales(list(by_platform), f.get("from_date"), f.get("to_date")):
		if matches(row, f):
			home = by_platform[row["platform_building"]]
			out.append({**row, "building": home["building"], "building_title": home["title"]})
	return out


def comparables(kind, name, filters=None, start=0, page_length=25) -> dict:
	"""One page of comparables for a building, project or micro market."""
	sub = subject(kind, name)
	rows = sales_of(sub, filters)
	start = max(cint(start), 0)
	page_length = min(max(cint(page_length) or 25, 1), MAX_PAGE)
	page = rows[start : start + page_length]
	return {
		"subject": {k: sub[k] for k in ("kind", "name", "title", "linked")},
		"unlinked": [b["title"] for b in sub["buildings"] if not b["platform_building"]],
		"total": len(rows),
		"start": start,
		"has_more": start + page_length < len(rows),
		"rows": [{**r, "registration_date": str(r["registration_date"])} for r in page],
	}
