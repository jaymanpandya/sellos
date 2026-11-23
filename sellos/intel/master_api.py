"""The role checked API to the building and micro market master (SOS-P3-04).

The Platform Admin reads and edits the master here; the web app's market master screen calls these methods
and nothing else. Nothing is deleted: a micro market or building is switched off (`active` 0). The saves
go through the DocTypes, so their own checks (CTS, RERA, boundary) apply to every edit.
"""

import json

import frappe
from frappe import _

from sellos.access.registry import sellos_api
from sellos.access.roles import PLATFORM_ADMIN
from sellos.intel import master

MAX_PAGE = 200
MARKET_COLUMNS = ("name", "market_name", "city", "active", "sort_order", "boundary", "notes")
BUILDING_COLUMNS = (
	"name",
	"building_name",
	"kind",
	"micro_market",
	"active",
	"cts_number",
	"rera_number",
	"address",
	"aliases",
	"notes",
)
# What an edit may set. The name of a record never changes through an edit.
EDITABLE_MARKET = ("market_name", "city", "sort_order", "boundary", "notes", "active")
EDITABLE_BUILDING = (
	"building_name",
	"kind",
	"micro_market",
	"cts_number",
	"rera_number",
	"address",
	"aliases",
	"notes",
	"active",
)


def _values(values, allowed):
	if isinstance(values, str):
		values = json.loads(values)
	if not isinstance(values, dict):
		frappe.throw(_("Send the values as an object."), frappe.ValidationError)
	unknown = sorted(set(values) - set(allowed))
	if unknown:
		frappe.throw(_("These fields cannot be set: {0}").format(", ".join(unknown)), frappe.ValidationError)
	return values


@sellos_api(PLATFORM_ADMIN)
def list_micro_markets():
	"""Every micro market in corridor order, with its boundary and the number of buildings in it."""
	rows = frappe.get_all(
		master.MARKET, fields=list(MARKET_COLUMNS), order_by="sort_order asc, market_name asc"
	)
	counts = dict(
		frappe.db.sql("select micro_market, count(*) from `tabBuilding` group by micro_market")  # nosemgrep
	)
	for row in rows:
		row["buildings"] = counts.get(row["name"], 0)
	return rows


@sellos_api(PLATFORM_ADMIN)
def list_buildings(micro_market=None, search=None, start=0, page_length=50):
	"""One page of buildings and projects, by name, optionally for one micro market or matching a name."""
	start = max(int(start or 0), 0)
	page_length = min(max(int(page_length or 50), 1), MAX_PAGE)
	filters = {"micro_market": micro_market} if micro_market else {}
	or_filters = None
	if search:
		like = f"%{str(search).strip()}%"
		or_filters = {
			"building_name": ["like", like],
			"cts_number": ["like", like],
			"rera_number": ["like", like],
			"aliases": ["like", like],
		}
	rows = frappe.get_all(
		master.BUILDING,
		filters=filters,
		or_filters=or_filters,
		fields=list(BUILDING_COLUMNS),
		order_by="building_name asc, name asc",
		offset=start,
		limit=page_length + 1,
	)
	return {"rows": rows[:page_length], "has_more": len(rows) > page_length}


@sellos_api(PLATFORM_ADMIN)
def save_micro_market(values, name=None):
	"""Make a micro market, or edit the one called `name`."""
	values = _values(values, EDITABLE_MARKET)
	if name:
		doc = frappe.get_doc(master.MARKET, name)
		values.pop("market_name", None)  # the name is the record's key
		doc.update(values)
		doc.save()
	else:
		doc = frappe.get_doc({"doctype": master.MARKET, **values}).insert()
	return doc.as_dict()


@sellos_api(PLATFORM_ADMIN)
def save_building(values, name=None):
	"""Make a building or project, or edit the one called `name`."""
	values = _values(values, EDITABLE_BUILDING)
	if name:
		doc = frappe.get_doc(master.BUILDING, name)
		doc.update(values)
		doc.save()
	else:
		doc = frappe.get_doc({"doctype": master.BUILDING, **values}).insert()
	return doc.as_dict()


@sellos_api(PLATFORM_ADMIN)
def load_master_file(file_name):
	"""Load a JSON master file from the private files folder. Safe to repeat: it updates, never duplicates."""
	with master.shown():
		return master.load_file(file_name)
