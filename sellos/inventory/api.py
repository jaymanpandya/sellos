"""The inventory API (SOS-P4-01): developers, projects, units and properties.

Every method declares its roles with @sellos_api and is in the permission matrix. Only a Company Admin
and an Agent may read or edit inventory. A save checks the user's own DocType permission, so a role
that holds none is refused twice. Nothing is deleted: a record is archived.
"""

import frappe
from frappe import _
from frappe.utils import cint

from sellos.access.registry import sellos_api
from sellos.access.roles import AGENT, COMPANY_ADMIN
from sellos.inventory.records import STATUSES

INVENTORY_ROLES = (AGENT, COMPANY_ADMIN)

DEVELOPER_FIELDS = ("developer_name", "city", "rera_registration", "contact_email", "notes")
PROJECT_FIELDS = (
	"project_name",
	"developer",
	"rera_number",
	"project_status",
	"city",
	"locality",
	"address",
)
UNIT_FIELDS = ("project", "unit_number", "configuration", "carpet_area", "floor", "parking", "status")
PROPERTY_FIELDS = (
	"title",
	"property_type",
	"configuration",
	"carpet_area",
	"floor",
	"parking",
	"status",
	"city",
	"locality",
	"address",
)
ARCHIVABLE = ("Developer", "Project", "Unit", "Property")
UNIT_LIST_FIELDS = (
	"name",
	"project",
	"unit_number",
	"configuration",
	"carpet_area",
	"floor",
	"parking",
	"status",
	"archived",
)
PROPERTY_LIST_FIELDS = (
	"name",
	"title",
	"property_type",
	"configuration",
	"carpet_area",
	"floor",
	"parking",
	"status",
	"city",
	"locality",
	"address",
	"archived",
)


def _values(values, allowed):
	values = frappe.parse_json(values) if isinstance(values, str) else (values or {})
	return {key: values[key] for key in allowed if key in values}


def _save(doctype, name, values, allowed):
	"""Create or update with the user's own permission checked by Frappe."""
	values = _values(values, allowed)
	if name:
		doc = frappe.get_doc(doctype, name)
		doc.check_permission("write")
		doc.update(values)
		doc.save()
	else:
		doc = frappe.get_doc({"doctype": doctype, **values})
		doc.check_permission("create")
		doc.insert()
	return doc


def _search(term, fields):
	return [[field, "like", f"%{term}%"] for field in fields] if term else []


def _log_view(doc) -> list[dict]:
	return [
		{
			"changed_on": row.changed_on,
			"changed_by": row.changed_by,
			"from_status": row.from_status or "",
			"to_status": row.to_status,
		}
		for row in doc.status_log
	]


def _stock_view(doc, fields) -> dict:
	view = {field: doc.get(field) for field in fields}
	view["status_log"] = _log_view(doc)
	return view


@sellos_api(*INVENTORY_ROLES)
def list_developers(include_archived=0):
	filters = {} if cint(include_archived) else {"archived": 0}
	return frappe.get_list(
		"Developer",
		filters=filters,
		fields=["name", "developer_name", "city", "rera_registration", "archived"],
		order_by="developer_name asc",
		limit_page_length=0,
	)


@sellos_api(*INVENTORY_ROLES)
def save_developer(name=None, values=None):
	doc = _save("Developer", name, values, DEVELOPER_FIELDS)
	return {"name": doc.name, "developer_name": doc.developer_name}


def _unit_counts(projects) -> dict:
	counts = {name: dict.fromkeys(STATUSES, 0) for name in projects}
	rows = frappe.get_list(
		"Unit",
		filters={"project": ["in", list(projects)], "archived": 0},
		fields=["project", "status"],
		limit_page_length=0,
	)
	for row in rows:
		counts[row.project][row.status] += 1
	return counts


@sellos_api(*INVENTORY_ROLES)
def list_projects(search=None, include_archived=0):
	filters = {} if cint(include_archived) else {"archived": 0}
	projects = frappe.get_list(
		"Project",
		filters=filters,
		or_filters=_search(search, ("project_name", "rera_number", "locality", "city")),
		fields=["name", "project_name", "developer", "rera_number", "project_status", "city", "archived"],
		order_by="modified desc",
		limit_page_length=100,
	)
	counts = _unit_counts([p.name for p in projects]) if projects else {}
	for project in projects:
		project["units"] = counts[project.name]
	return projects


@sellos_api(*INVENTORY_ROLES)
def get_project(name):
	"""A project with its units, each with its status log."""
	project = frappe.get_doc("Project", name)
	project.check_permission("read")
	units = frappe.get_list(
		"Unit",
		filters={"project": name, "archived": 0},
		fields=["name"],
		order_by="unit_number asc",
		limit_page_length=0,
	)
	return {
		"project": {field: project.get(field) for field in ("name", *PROJECT_FIELDS, "archived")},
		"units": [
			{"name": u.name, **_stock_view(frappe.get_doc("Unit", u.name), UNIT_LIST_FIELDS[1:])}
			for u in units
		],
	}


@sellos_api(*INVENTORY_ROLES)
def save_project(name=None, values=None):
	doc = _save("Project", name, values, PROJECT_FIELDS)
	return get_project(doc.name)


@sellos_api(*INVENTORY_ROLES)
def save_unit(name=None, values=None):
	"""Add or edit a unit. Changing its status writes a line to its status log."""
	doc = _save("Unit", name, values, UNIT_FIELDS)
	return {"name": doc.name, **_stock_view(doc, UNIT_LIST_FIELDS[1:])}


@sellos_api(*INVENTORY_ROLES)
def list_properties(search=None, status=None, include_archived=0):
	filters = {} if cint(include_archived) else {"archived": 0}
	if status:
		filters["status"] = status
	rows = frappe.get_list(
		"Property",
		filters=filters,
		or_filters=_search(search, ("title", "locality", "city")),
		fields=list(PROPERTY_LIST_FIELDS),
		order_by="modified desc",
		limit_page_length=100,
	)
	for row in rows:
		row["status_log"] = _log_view(frappe.get_doc("Property", row.name))
	return rows


@sellos_api(*INVENTORY_ROLES)
def save_property(name=None, values=None):
	doc = _save("Property", name, values, PROPERTY_FIELDS)
	return {"name": doc.name, **_stock_view(doc, PROPERTY_LIST_FIELDS[1:])}


@sellos_api(*INVENTORY_ROLES)
def set_inventory_archived(doctype, name, archived=1):
	"""Archive or restore a record. This is the only way to remove one from view."""
	if doctype not in ARCHIVABLE:
		frappe.throw(_("{0} cannot be archived.").format(doctype), frappe.PermissionError)
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("write")
	doc.archived = cint(archived)
	doc.archived_on = None
	doc.save()
	return {"name": doc.name, "archived": doc.archived}
