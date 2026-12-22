"""The flow API (SOS-WA-1). Every method declares its roles.

A Company Admin builds, edits, publishes, rolls back, switches off and archives flows. A Sales Manager may
read flows and run the test panel, and changes nothing. An Agent, a Client, a Channel Partner and the
Platform Admin have no access. The runner and the triggers are not methods: the webhook and the scheduler
call them.
"""

import frappe
from frappe import _

from sellos.access.registry import sellos_api
from sellos.access.roles import COMPANY_ADMIN, SALES_MANAGER
from sellos.crm import consent
from sellos.crm.base import mask_phone
from sellos.whatsapp.flows import ai_step, rules, runner, simulator, steps, validation, versions

FLOW, VERSION, RUN = "Flow", "Flow Version", "Flow Run"
VERSION_FIELDS = ["name", "number", "status", "note", "published_by", "published_on", "owner", "creation"]
EVENT_FIELDS = [
	"step",
	"step_type",
	"result",
	"rule",
	"detail",
	"taken_on",
	"ai_instruction_version",
	"ai_data_fields",
	"ai_label",
	"ai_outcome",
]


def _flow_row(row) -> dict:
	return {
		"name": row.name,
		"flow_name": row.flow_name,
		"description": row.description or "",
		"status": row.status,
		"kill_switch": int(row.kill_switch or 0),
		"kill_switch_by": row.get("kill_switch_by"),
		"kill_switch_by_name": frappe.utils.get_fullname(row.get("kill_switch_by"))
		if row.get("kill_switch_by")
		else "",  # F17
		"kill_switch_on": row.get("kill_switch_on"),
		"published_version": row.published_version,
		"archived": int(row.archived or 0),
	}


@sellos_api(COMPANY_ADMIN, SALES_MANAGER)
def list_flows(include_archived=0):
	"""The company's flows, each with its published version number."""
	filters = {} if int(include_archived or 0) else {"archived": 0}
	rows = frappe.get_all(
		FLOW,
		filters=filters,
		fields=[
			"name",
			"flow_name",
			"description",
			"status",
			"kill_switch",
			"kill_switch_by",
			"kill_switch_on",
			"published_version",
			"archived",
		],
		order_by="creation asc, name asc",
	)
	return [
		{
			**_flow_row(row),
			"published_number": frappe.db.get_value(VERSION, row.published_version, "number")
			if row.published_version
			else None,
		}
		for row in rows
	]


@sellos_api(COMPANY_ADMIN, SALES_MANAGER)
def get_flow(flow, version=None):
	"""A flow, its versions, and the graph of one version: the one asked for, else the published one, else the latest."""
	doc = frappe.get_doc(FLOW, flow)
	rows = frappe.get_all(VERSION, filters={"flow": flow}, fields=VERSION_FIELDS, order_by="number desc")
	for r in rows:
		r["who_name"] = frappe.utils.get_fullname(r.published_by or r.owner)  # F17: a name, never an email
	chosen = version or doc.published_version or (rows[0].name if rows else None)
	if chosen and chosen not in {r.name for r in rows}:
		frappe.throw(_("That version does not belong to this flow."), frappe.ValidationError)
	graph = frappe.parse_json(frappe.db.get_value(VERSION, chosen, "graph")) if chosen else None
	return {
		**_flow_row(doc),
		"versions": rows,
		"version": chosen,
		"graph": graph,
		"validation": validation.validate(graph) if graph else None,
	}


@sellos_api(COMPANY_ADMIN, SALES_MANAGER)
def flow_step_schemas():
	"""The step types and their schemas: what the builder edits."""
	return steps.schema_view()


@sellos_api(COMPANY_ADMIN, SALES_MANAGER)
def validate_flow(flow=None, version=None, graph=None):
	"""What is wrong with a flow, each problem on its step with a plain fix (SOS-WA-5): the graph given (the
	builder's unsaved canvas), else a version of the flow. Errors stop a publish; warnings do not."""
	if graph:
		return validation.validate(frappe.parse_json(graph) if isinstance(graph, str) else graph)
	rows = frappe.get_all(VERSION, filters={"flow": flow}, fields=["name"], order_by="number desc")
	allowed = {r.name for r in rows}
	chosen = version or (rows[0].name if rows else None)
	if not chosen or chosen not in allowed:
		frappe.throw(_("That version does not belong to this flow."), frappe.ValidationError)
	return validation.validate(frappe.db.get_value(VERSION, chosen, "graph"))


@sellos_api(COMPANY_ADMIN)
def save_flow(flow=None, flow_name=None, description=None):
	"""Make a flow, or rename one."""
	if flow:
		return versions.rename_flow(flow, flow_name, description)
	return versions.create_flow(flow_name, description)


@sellos_api(COMPANY_ADMIN)
def save_flow_draft(flow, graph, note=None, version=None):
	"""Save a flow's steps as a draft, checked against the step schemas."""
	return versions.save_draft(
		flow, frappe.parse_json(graph) if isinstance(graph, str) else graph, note, version or None
	)


@sellos_api(COMPANY_ADMIN)
def publish_flow(flow, version):
	"""Make a version the flow's one Published version."""
	return versions.publish(flow, version)


@sellos_api(COMPANY_ADMIN)
def roll_back_flow(flow, version):
	"""Publish an older version again."""
	return versions.roll_back(flow, version)


@sellos_api(COMPANY_ADMIN)
def set_flow_kill_switch(flow, on):
	"""Switch a flow off or on: off, it starts and resumes nothing."""
	return versions.set_kill_switch(flow, on)


@sellos_api(COMPANY_ADMIN)
def set_company_flows_kill_switch(on):
	"""Switch every WhatsApp flow of the company off or on (SOS-WA-2). Off, no flow starts and a running
	flow ends at its next step. Who and when are stored, and the change is audited."""
	return rules.set_company_kill_switch(on)


@sellos_api(COMPANY_ADMIN, SALES_MANAGER)
def flow_rule_limits():
	"""The company's WhatsApp flow limits and whether all flows are off."""
	return {**rules.limits(), "flows_off": int(rules.company_off())}


@sellos_api(COMPANY_ADMIN)
def archive_flow(flow, archived=1):
	"""Archive a flow, or bring it back. Nothing is deleted."""
	return versions.set_archived(flow, archived)


@sellos_api(COMPANY_ADMIN, SALES_MANAGER)
def simulate_flow(flow, version=None, replies=None, lead=None):
	"""Run a version (a draft too) against simulated replies. Nothing is sent and nothing is written."""
	chosen = _version_of(flow, version or None)
	replies = frappe.parse_json(replies) if isinstance(replies, str) else (replies or [])
	sample = frappe.parse_json(lead) if isinstance(lead, str) else (lead or {})
	return runner.dry_run(frappe.db.get_value(VERSION, chosen, "graph"), replies, sample)


def _version_of(flow, version):
	"""The version asked for (a Draft too), else the newest, and only one of this flow's."""
	rows = frappe.get_all(VERSION, filters={"flow": flow}, fields=["name", "status"], order_by="number desc")
	chosen = version or (rows[0].name if rows else None)
	if not chosen or chosen not in {r.name for r in rows}:
		frappe.throw(_("That version does not belong to this flow."), frappe.ValidationError)
	return chosen


@sellos_api(COMPANY_ADMIN, SALES_MANAGER)
def flow_test_options():
	"""What the test panel lets a person choose (SOS-WA-6): the consent statuses, the two places the 24 hour
	window can stand, the lead fields a flow reads, and the ways time can pass."""
	meta = frappe.get_meta("Lead")
	fields = []
	for name in ("name", *steps.LEAD_READABLE):
		if name == "name":
			fields.append({"fieldname": "name", "label": _("Name"), "fieldtype": "Data", "options": []})
			continue
		field = meta.get_field(name)
		if not field or name == "consent_status":
			continue
		options = [o for o in (field.options or "").split("\n") if o] if field.fieldtype == "Select" else []
		fields.append(
			{"fieldname": name, "label": _(field.label), "fieldtype": field.fieldtype, "options": options}
		)
	return {
		"consent_statuses": list(consent.STATUSES),
		"windows": [
			{"value": "inside", "label": _("Inside the 24 hour window: the person wrote an hour ago")},
			{"value": "outside", "label": _("Outside the 24 hour window: the person wrote 30 hours ago")},
		],
		"lead_fields": fields,
		"max_time_days": simulator.MAX_TIME_DAYS,
	}


@sellos_api(COMPANY_ADMIN, SALES_MANAGER)
def run_flow_test(flow, version=None, events=None, options=None, test_run=None):
	"""Try a flow against a pretend conversation (SOS-WA-6): the engine's own dry run over a Draft or the
	Published version. Nothing is sent, and no lead, task, site visit, follow up, consent record or message
	is written; no provider and no model is called. The only thing stored is the run itself, marked Test, kept
	apart from real conversations (`list_flow_runs` with test=1). `events` is what the customer does, in order
	(see `simulator`), replayed whole on every call; `test_run` is the Test run to carry on."""
	chosen = _version_of(flow, version or None)
	events = frappe.parse_json(events) if isinstance(events, str) else (events or [])
	options = frappe.parse_json(options) if isinstance(options, str) else (options or {})
	if not isinstance(events, list) or not isinstance(options, dict):
		frappe.throw(_("The test conversation is not in the right form."), frappe.ValidationError)
	lead = options.get("lead")
	result = simulator.simulate(
		frappe.db.get_value(VERSION, chosen, "graph"),
		events,
		lead=lead if isinstance(lead, dict) else None,
		window=options.get("window") or "inside",
		consent_status=options.get("consent_status") or None,
		stopped=bool(options.get("stopped")),
		now=options.get("started_at") or None,
	)
	result["test_run"] = simulator.keep_test_run(flow, chosen, result, test_run or None)
	result["version"] = chosen
	return result


def _is_company_admin() -> bool:
	return COMPANY_ADMIN in frappe.get_roles()


def _shown(text) -> str:
	"""A line of the run log as the reader may see it: phone numbers are masked for everyone but a Company
	Admin, as an Agent's screens mask them (SOS-WA-7)."""
	return text if _is_company_admin() else ai_step.mask_numbers(text)


def _run_row(row) -> dict:
	"""A run for the list: its flow, version number, lead name and whether it was a test."""
	lead = frappe.db.get_value("Lead", row.lead, ["lead_title", "client"], as_dict=True) if row.lead else None
	phone = (frappe.db.get_value("Client", lead.client, "phone") if lead and lead.client else "") or ""
	return {
		**row,
		"flow_name": frappe.db.get_value(FLOW, row.flow, "flow_name"),
		"version_number": frappe.db.get_value(VERSION, row.flow_version, "number"),
		"lead_name": (lead.lead_title if lead else "") or "",
		"phone": phone if _is_company_admin() else mask_phone(phone),
	}


@sellos_api(COMPANY_ADMIN)
def list_flow_runs(flow=None, lead=None, limit=50, test=0):
	"""Runs, newest first, for the run log, filterable by flow, by lead and by Test or real. Real
	conversations by default; `test=1` lists the Test runs of the test panel instead and `test="any"` both
	(SOS-WA-6, SOS-WA-7). Read only: nothing here changes or deletes a run."""
	filters = {k: v for k, v in (("flow", flow), ("lead", lead)) if v}
	if str(test) != "any":
		filters["is_test"] = 1 if int(test or 0) else 0
	rows = frappe.get_all(
		RUN,
		filters=filters,
		fields=[
			"name",
			"flow",
			"flow_version",
			"lead",
			"is_test",
			"state",
			"current_step",
			"failure_reason",
			"started_on",
			"ended_on",
		],
		order_by="creation desc",
		limit=min(int(limit or 50), 200),
	)
	return [_run_row(row) for row in rows]


@sellos_api(COMPANY_ADMIN)
def get_flow_run(run):
	"""One run with its collected answers and every step it took, in order: what was sent, what the person
	answered, the branch taken, the AI step's label and each refusal with its rule (STOP, window, rate limit,
	loop, kill switch). Phone numbers are masked unless the reader is a Company Admin."""
	doc = frappe.get_doc(RUN, run)
	events = frappe.get_all(
		"Flow Run Event",
		filters={"run": run},
		fields=EVENT_FIELDS,
		order_by="creation asc, name asc",
	)
	for event in events:
		event["detail"] = _shown(event.get("detail"))
	warnings = frappe.db.get_value(VERSION, doc.flow_version, "published_warnings")
	answers = frappe.parse_json(doc.answers) if doc.answers else {}
	return {
		**doc.as_dict(),
		**_run_row(frappe._dict(doc.as_dict())),
		"failure_reason": _shown(doc.failure_reason),
		"warnings": frappe.parse_json(warnings) if warnings else [],
		"answers": {k: _shown(v) if isinstance(v, str) else v for k, v in answers.items()},
		"events": events,
	}
