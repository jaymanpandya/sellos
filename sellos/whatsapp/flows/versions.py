"""Flows and their versions (SOS-WA-1): make, draft, publish, roll back, switch off, archive.

A Flow has Flow Versions numbered 1, 2, 3. A Draft may change. Publishing makes one version Published and the
one that was Published Retired, so a flow has exactly one Published version. A Published or Retired version
never changes; to go back, publish an older version again (`publish` accepts a Retired one, and `roll_back`
is the same act with the extra check that the version is older). A run that began on a version finishes on
it. Nothing is deleted: a flow is archived.
"""

import frappe
from frappe import _
from frappe.utils import now_datetime

from sellos.whatsapp.flows import steps, validation

FLOW, VERSION = "Flow", "Flow Version"


def _flow(name, lock=False):
	if not frappe.db.exists(FLOW, name):
		frappe.throw(_("Flow {0} was not found.").format(name), frappe.DoesNotExistError)
	if lock:
		frappe.db.get_value(FLOW, name, "name", for_update=True)
	return frappe.get_doc(FLOW, name)


def _version(flow, version):
	values = frappe.db.get_value(VERSION, version, ["flow", "number", "status"], as_dict=True)
	if not values or values.flow != flow:
		frappe.throw(_("That version does not belong to this flow."), frappe.ValidationError)
	return values


def create_flow(name, description=None) -> dict:
	name = (name or "").strip()
	if not name:
		frappe.throw(_("A flow needs a name."), frappe.ValidationError)
	doc = frappe.get_doc({"doctype": FLOW, "flow_name": name, "description": description or ""})
	doc.insert(ignore_permissions=True)
	return doc.as_dict()


def rename_flow(flow, name=None, description=None) -> dict:
	doc = _flow(flow)
	if name is not None:
		doc.flow_name = name
	if description is not None:
		doc.description = description
	doc.save(ignore_permissions=True)
	return doc.as_dict()


def save_draft(flow, graph, note=None, version=None) -> dict:
	"""Save the graph as a Draft: the named Draft, else the flow's open Draft, else a new version. The graph
	is checked against the step schemas, and a problem is refused with every reason."""
	doc = _flow(flow, lock=True)
	if doc.archived:
		frappe.throw(_("An archived flow cannot be edited."), frappe.ValidationError)
	graph = steps.check_graph(graph)
	draft = None
	if version:
		if _version(flow, version).status != "Draft":
			frappe.throw(_("Only a draft can be changed. Save this as a new draft."), frappe.ValidationError)
		draft = version
	else:
		draft = frappe.db.get_value(VERSION, {"flow": flow, "status": "Draft"})
	if draft:
		row = frappe.get_doc(VERSION, draft)
		row.graph, row.note = frappe.as_json(graph), note if note is not None else row.note
		row.save(ignore_permissions=True)
		return {**row.as_dict(), "validation": validation.validate(graph)}
	number = (frappe.db.sql("select max(number) from `tabFlow Version` where flow = %s", flow)[0][0] or 0) + 1
	created = frappe.get_doc(
		{
			"doctype": VERSION,
			"flow": flow,
			"number": number,
			"status": "Draft",
			"graph": frappe.as_json(graph),
			"note": note or "",
		}
	).insert(ignore_permissions=True)
	return {**created.as_dict(), "validation": validation.validate(graph)}


def _audit_publish(doc, version, number, how):
	"""Make `version` the flow's one live version. The flow is saved as a document with its version kept, so
	the change of published version (who, when, from which to which) is audited by the framework (SOS-WA-7),
	and the version row keeps who published it, when, and the note."""
	for other in frappe.get_all(
		VERSION, filters={"flow": doc.name, "status": "Published", "name": ["!=", version]}, pluck="name"
	):
		frappe.db.set_value(VERSION, other, "status", "Retired", update_modified=False)
	doc.published_version, doc.status = version, "Published"
	doc.flags.ignore_permissions = True
	doc.save(ignore_version=False)
	return {"how": how, "number": number}


def publish(flow, version) -> dict:
	"""Make this version the one Published version of the flow. A Draft or a Retired (older) version may be
	published. An error in the flow (SOS-WA-5) refuses it; a warning is kept with the version."""
	return _publish(flow, version, "Published")


def _publish(flow, version, how, doc=None) -> dict:
	doc = doc or _flow(flow, lock=True)
	if doc.archived:
		frappe.throw(_("An archived flow cannot be published."), frappe.ValidationError)
	row = _version(flow, version)
	if row.status == "Published":
		return {"flow": flow, "version": version, "number": row.number, "changed": False}
	graph = steps.check_graph(frappe.db.get_value(VERSION, version, "graph"))
	warnings = validation.refuse_errors(graph)
	frappe.db.set_value(
		VERSION,
		version,
		{
			"status": "Published",
			"published_by": frappe.session.user,
			"published_on": now_datetime(),
			"published_warnings": frappe.as_json(warnings) if warnings else None,
		},
	)
	_audit_publish(doc, version, row.number, how)
	return {
		"flow": flow,
		"version": version,
		"number": row.number,
		"changed": True,
		"warnings": warnings,
		"how": how,
	}


def roll_back(flow, version) -> dict:
	"""Publish an earlier version again, as a new version (SOS-WA-7): its steps are copied into a new numbered
	version, which becomes the Published one, and the version that was live is kept as Retired. The version
	rolled back to stays as it was. It must be an older version that was published before."""
	doc = _flow(flow, lock=True)
	row = _version(flow, version)
	if row.status != "Retired":
		frappe.throw(_("Roll back to an older version that was published before."), frappe.ValidationError)
	graph = steps.check_graph(frappe.db.get_value(VERSION, version, "graph"))
	validation.refuse_errors(graph)  # refused before anything is made
	number = (frappe.db.sql("select max(number) from `tabFlow Version` where flow = %s", flow)[0][0] or 0) + 1
	created = frappe.get_doc(
		{
			"doctype": VERSION,
			"flow": flow,
			"number": number,
			"status": "Draft",
			"graph": frappe.as_json(graph),
			"note": _("Rolled back to version {0}.").format(row.number),
		}
	).insert(ignore_permissions=True)
	result = _publish(flow, created.name, "Rolled back", doc)
	return {**result, "rolled_back_to": row.number}


def set_kill_switch(flow, on) -> dict:
	"""Switch a flow off or on. Saved as a document save with its version kept, and who and when are stored on
	the flow, so the page can say who last changed it (SOS-WA-2, SOS-WA-7)."""
	doc = _flow(flow)
	on = 1 if int(on or 0) else 0
	if int(doc.kill_switch or 0) != on:
		doc.kill_switch = on
		doc.kill_switch_by, doc.kill_switch_on = frappe.session.user, now_datetime()
		doc.flags.ignore_permissions = True
		doc.save(ignore_version=False)
	return {
		"flow": flow,
		"kill_switch": doc.kill_switch,
		"kill_switch_by": doc.kill_switch_by,
		"kill_switch_by_name": frappe.utils.get_fullname(doc.kill_switch_by) if doc.kill_switch_by else "",
		"kill_switch_on": doc.kill_switch_on,
	}


def set_archived(flow, archived=1) -> dict:
	doc = _flow(flow)
	doc.archived = 1 if int(archived or 0) else 0
	doc.save(ignore_permissions=True)
	return {"flow": flow, "archived": doc.archived, "status": doc.status}
