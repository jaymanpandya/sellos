"""Step types and their schemas (SOS-WA-1).

A flow is stored data: a graph of steps, `{"start": "<trigger step id>", "steps": [{"id", "type", ...}]}`.
Each step type below has a schema, and `check_graph` validates a graph against it on every save of a Flow
Version. The schemas are the contract the builder (SOS-WA-4) edits: `schema_view()` returns them as data.

A step holds only what it needs. Unknown keys are refused, so a typo is caught on save. Text in a message
may use `{{name}}` (the person's name), `{{answer.<key>}}` and `{{lead.<field>}}`. No company, project,
price or number is written in this module: the words of every bot live in flow data.

The AI step type (SOS-WA-3) is registered here and run by `ai_step`.
"""

import re

import frappe
from frappe import _

from sellos.crm.requirements import REQUIREMENT_FIELDS

MAX_STEPS = 200
ID = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
KEY = re.compile(r"^[a-z][a-z0-9_]{0,29}$")
TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
LINK = re.compile(r"^https://[^\s]+$")

# The lead fields a flow may write or read. Never the phone, the client or the agent (assign has its own step).
LEAD_WRITABLE = (*REQUIREMENT_FIELDS, "notes")
LEAD_READABLE = (*LEAD_WRITABLE, "stage", "source", "pipeline", "consent_status")
CONDITION_OPS = ("eq", "ne", "contains", "in", "gt", "gte", "lt", "lte", "empty", "not_empty")
TRIGGER_KINDS = (
	"keyword",
	"intent",
	"button_reply",
	"list_reply",
	"new_lead",
	"schedule",
	"stage_change",
	"mandate_expiry",
)
# What each trigger kind needs and may have.
TRIGGER_PARAMS = {
	"keyword": (("keywords",), ("match",)),
	"intent": (("intents",), ()),
	"button_reply": (("reply_ids",), ()),
	"list_reply": (("reply_ids",), ()),
	"new_lead": ((), ("sources",)),
	"schedule": (("every",), ("at", "stages", "sources", "max_leads")),
	"stage_change": (("to_stages",), ("from_stages",)),
	"mandate_expiry": (("days_before",), ()),
}

# step type -> {"label", "fields": {name: spec}, "next": whether the step has one next step, "ends": bool}
STEP_TYPES: dict[str, dict] = {}


def f(kind, required=False, **extra):
	return {"kind": kind, "required": required, **extra}


def register(name, label, fields, *, has_next=True, ends=False, check=None):
	"""Register a step type. SOS-WA-3 registers `ai` with its own fields through the same call."""
	STEP_TYPES[name] = {"label": label, "fields": fields, "next": has_next, "ends": ends, "check": check}


def _trigger_check(step, error):
	kind = step.get("kind")
	needs, may = TRIGGER_PARAMS.get(kind, ((), ()))
	for key in needs:
		if not step.get(key):
			error(_("A {0} trigger needs {1}.").format(kind, key))
	for key in ("keywords", "match", "intents", "reply_ids", "sources", "every", "at", "stages", "max_leads"):
		if key in step and key not in (*needs, *may):
			error(_("A {0} trigger has no {1}.").format(kind, key))
	for key in ("to_stages", "from_stages", "days_before"):
		if key in step and key not in (*needs, *may):
			error(_("A {0} trigger has no {1}.").format(kind, key))


def _wait_check(step, error):
	if step.get("for") == "time":
		total = sum(int(step.get(unit) or 0) for unit in ("minutes", "hours", "days"))
		if total <= 0:
			error(_("A wait for a time needs minutes, hours or days."))
		if (
			int(step.get("days") or 0) > 30
			or int(step.get("hours") or 0) > 720
			or int(step.get("minutes") or 0) > 43200
		):
			error(_("A wait is at most 30 days."))
	elif any(step.get(unit) for unit in ("minutes", "hours", "days")):
		error(_("A wait for a reply has no time."))


def _ask_check(step, error):
	_fallback_check(step, error)
	if step.get("input") in ("buttons", "list"):
		options = step.get("options") or []
		limit = 3 if step["input"] == "buttons" else 10
		if not options:
			error(_("A question with {0} needs its choices.").format(step["input"]))
		if len(options) > limit:
			error(_("A question with {0} has at most {1} choices.").format(step["input"], limit))
		if step["input"] == "list" and not step.get("button"):
			error(_("A list question needs the words on its button."))
	elif step.get("options"):
		error(_("Only a question with buttons or a list has choices."))
	target = step.get("save_to")
	if target and not (
		target == f"answer.{step.get('key')}" or (target.startswith("lead.") and target[5:] in LEAD_WRITABLE)
	):
		error(_("An answer is saved to one of the lead's own fields, not {0}.").format(target))


def _update_lead_check(step, error):
	if not step.get("fields") and not step.get("stage"):
		error(_("Update the lead needs a field or a stage."))
	if step.get("lost_reason") and not step.get("stage"):
		error(_("A lost reason goes with the stage the lead moves to."))


def _site_visit_check(step, error):
	if bool(step.get("at")) != ("days_from_now" in step):
		error(_("A site visit needs both the day (days_from_now) and the time (at)."))


def _assign_check(step, error):
	if step.get("to") == "user" and not step.get("user"):
		error(_("Assigning to an agent needs the agent."))
	if step.get("to") == "team" and not step.get("team"):
		error(_("Assigning to a team needs the team."))


register(
	"trigger",
	"Trigger",
	{
		"kind": f("choice", True, choices=TRIGGER_KINDS),
		"keywords": f("text_list", max_items=30, max_length=60),
		"match": f("choice", choices=("exact", "contains")),
		"intents": f("text_list", max_items=20, max_length=60),
		"reply_ids": f("text_list", max_items=20, max_length=200),
		"sources": f("text_list", max_items=30, max_length=140),
		"every": f("choice", choices=("hour", "day", "week")),
		"at": f("time"),
		"stages": f("text_list", max_items=30, max_length=140),
		"to_stages": f("text_list", max_items=30, max_length=140),
		"from_stages": f("text_list", max_items=30, max_length=140),
		"max_leads": f("int", min=1, max=500),
		"days_before": f("int", min=0, max=365),
	},
	check=_trigger_check,
)
register(
	"send_message",
	"Send a message",
	{
		"content": f("choice", True, choices=("text", "image", "document", "location")),
		"text": f("text", max_length=1024),
		"link": f("link"),
		"filename": f("short"),
		"latitude": f("number", min=-90, max=90),
		"longitude": f("number", min=-180, max=180),
		"place": f("short"),
		"address": f("text", max_length=300),
		"fallback_template": f("key"),
		"fallback_parameters": f("text_list", max_items=10, max_length=300),
	},
	check=lambda step, error: _send_message_check(step, error),
)
register(
	"send_template",
	"Send an approved template",
	{
		"template": f("key", True),
		"parameters": f("text_list", max_items=10, max_length=300),
	},
)
register(
	"ask",
	"Ask a question",
	{
		"key": f("key", True),
		"question": f("text", True, max_length=1024),
		"input": f("choice", True, choices=("text", "buttons", "list")),
		"options": f("options", max_items=10),
		"button": f("short", max_length=20),
		"save_to": f("short"),
		"max_retries": f("int", min=0, max=5),
		"on_no_answer": f("choice", choices=("fail", "handoff")),
		"fallback_template": f("key"),
		"fallback_parameters": f("text_list", max_items=10, max_length=300),
	},
	check=_ask_check,
)
register(
	"branch",
	"Branch on a condition",
	{"branches": f("branches", True, max_items=20), "else": f("ref")},
	has_next=False,
)
register(
	"wait",
	"Wait",
	{
		"for": f("choice", True, choices=("time", "reply")),
		"minutes": f("int", min=0, max=43200),
		"hours": f("int", min=0, max=720),
		"days": f("int", min=0, max=30),
	},
	check=_wait_check,
)
register(
	"update_lead",
	"Update the lead",
	{"fields": f("fields_map"), "stage": f("short"), "lost_reason": f("short")},
	check=lambda step, error: _update_lead_check(step, error),
)
register(
	"create_task",
	"Create a task",
	{
		"title": f("short", True, max_length=140),
		"due_in_days": f("int", min=0, max=365),
		"notes": f("text", max_length=1000),
		"call": f("bool"),
	},
)
register(
	"create_site_visit",
	"Book a site visit",
	{
		"project_name": f("short", True, max_length=140),
		"days_from_now": f("int", min=0, max=365),
		"at": f("time"),
		"notes": f("text", max_length=1000),
	},
	check=_site_visit_check,
)
register(
	"create_follow_up",
	"Create a follow up",
	{
		"title": f("short", True, max_length=140),
		"in_hours": f("int", True, min=0, max=24 * 365),
		"notes": f("text", max_length=1000),
		"call": f("bool"),
	},
)
register(
	"assign",
	"Assign to an agent or team",
	{"to": f("choice", True, choices=("user", "team")), "user": f("short"), "team": f("short")},
	check=_assign_check,
)
register(
	"handoff",
	"Hand off to a human",
	{"note": f("text", max_length=500), "user": f("short")},
	has_next=False,
	ends=True,
)


def _ai_check(step, error):
	"""The AI step (SOS-WA-3): an instruction, the allowed data, and for a classification its labels and routes."""
	from sellos.whatsapp import ai_data
	from sellos.whatsapp.flows import ai_step

	task, labels = step.get("task", "answer"), step.get("labels") or []
	for name in step.get("data") or []:
		if not ai_step.LEAD_FIELD.match(name) or (name.startswith("lead.") and name[5:] not in LEAD_READABLE):
			error(_("{0} is not data an AI step may use.").format(name))
	for ref in step.get("records") or []:
		bad = set(ref["fields"]) - set(ai_data.RECORD_FIELDS[ref["doctype"]])
		if bad:
			error(_("{0} has no field {1} an AI step may use.").format(ref["doctype"], sorted(bad)[0]))
	if task == "classify":
		_ai_classify_check(step, labels, error)
	elif labels or step.get("routes"):
		error(_("Only a classification has labels and routes."))
	if step.get("on_failure") == "reply":
		if not step.get("fallback_text"):
			error(_("Answering with a fixed reply on failure needs its words (fallback_text)."))
		if not step.get("next"):
			error(_("A step that carries on after a failure needs a next step."))
	elif step.get("fallback_text"):
		error(_("Fixed words are used only when a failure answers with a reply."))


def _ai_classify_check(step, labels, error):
	if not 2 <= len(labels) <= 12:
		error(_("A classification needs 2 to 12 labels."))
	if len({label.lower() for label in labels}) != len(labels):
		error(_("Two labels are the same."))
	for label in labels:
		if not KEY.match(label):
			error(_("{0} is lower case letters, digits and underscores.").format(label))
	routes = step.get("routes") or {}
	for label in set(routes) - set(labels):
		error(_("The route for {0} is not one of the labels.").format(label))
	if not step.get("next") and set(labels) - set(routes):
		error(_("Every label needs a route, or the step needs a next step for the others."))


register(
	"ai",
	"Ask the AI",
	{
		"instruction": f("text", True, max_length=2000),
		"task": f("choice", choices=("answer", "classify")),
		"data": f("text_list", max_items=20, max_length=80),
		"records": f("records", max_items=10),
		"labels": f("text_list", max_items=12, max_length=40),
		"routes": f("routes", max_items=12),
		"key": f("key"),
		"on_failure": f("choice", choices=("handoff", "reply")),
		"fallback_text": f("text", max_length=1024),
	},
	check=_ai_check,
)
register("end", "End", {"reason": f("short", max_length=200)}, has_next=False, ends=True)

COMMON = {"id", "type", "label", "position"}


def _fallback_check(step, error):
	if step.get("fallback_parameters") and not step.get("fallback_template"):
		error(_("Fallback parameters need a fallback template."))


def _send_message_check(step, error):
	_fallback_check(step, error)
	content = step.get("content")
	if content == "text" and not step.get("text"):
		error(_("A text message needs its words."))
	if content in ("image", "document") and not step.get("link"):
		error(_("An image or a document needs its https link."))
	if content == "location" and (step.get("latitude") is None or step.get("longitude") is None):
		error(_("A location needs a latitude and a longitude."))
	if content != "text" and content != "location" and step.get("text") and len(step["text"]) > 1024:
		error(_("A caption is at most 1024 characters."))


def references(step) -> list[str]:
	"""Every step id this step can go to."""
	out = [step.get("next"), step.get("else")]
	out += [b.get("next") for b in step.get("branches") or [] if isinstance(b, dict)]
	out += [o.get("next") for o in step.get("options") or [] if isinstance(o, dict)]
	out += list((step.get("routes") or {}).values())
	return [ref for ref in out if ref]


def _check_value(name, spec, value, error):
	kind = spec["kind"]
	text_kinds = {"text": 4096, "short": 140, "key": 60}
	if kind in text_kinds:
		if not isinstance(value, str) or not value.strip():
			return error(_("{0} must be words.").format(name))
		if len(value) > spec.get("max_length", text_kinds[kind]):
			error(_("{0} is too long.").format(name))
		if kind == "key" and not KEY.match(value):
			error(_("{0} is lower case letters, digits and underscores.").format(name))
	elif kind in ("int", "number"):
		if (
			isinstance(value, bool)
			or not isinstance(value, int | float)
			or (kind == "int" and int(value) != value)
		):
			return error(_("{0} must be a number.").format(name))
		if value < spec.get("min", -(10**9)) or value > spec.get("max", 10**9):
			error(_("{0} is out of range.").format(name))
	elif kind == "bool":
		if not isinstance(value, bool):
			error(_("{0} is yes or no.").format(name))
	elif kind == "choice":
		if value not in spec["choices"]:
			error(_("{0} must be one of: {1}.").format(name, ", ".join(spec["choices"])))
	elif kind == "link":
		if not isinstance(value, str) or not LINK.match(value) or len(value) > 2000:
			error(_("{0} must be an https link.").format(name))
	elif kind == "time":
		if not isinstance(value, str) or not TIME.match(value):
			error(_("{0} must be a time like 09:30.").format(name))
	elif kind == "ref":
		if not isinstance(value, str) or not ID.match(value):
			error(_("{0} must name a step.").format(name))
	elif kind == "text_list":
		if not isinstance(value, list) or not value or len(value) > spec["max_items"]:
			return error(_("{0} must be a list of up to {1}.").format(name, spec["max_items"]))
		for item in value:
			if not isinstance(item, str) or not item.strip() or len(item) > spec["max_length"]:
				error(_("{0} has an entry that is empty or too long.").format(name))
	elif kind == "options":
		_check_options(name, spec, value, error)
	elif kind == "branches":
		_check_branches(name, spec, value, error)
	elif kind == "records":
		_check_records(name, spec, value, error)
	elif kind == "routes":
		if not isinstance(value, dict) or not value or len(value) > spec["max_items"]:
			return error(_("{0} must map each label to a step.").format(name))
		for target in value.values():
			if not isinstance(target, str) or not ID.match(target):
				error(_("{0} must name a step for each label.").format(name))
	elif kind == "fields_map":
		if not isinstance(value, dict) or not value:
			return error(_("{0} must name the fields to set.").format(name))
		for field, val in value.items():
			if field not in LEAD_WRITABLE:
				error(_("{0} is not a lead field a flow may set.").format(field))
			if not isinstance(val, str | int | float) or isinstance(val, bool) or len(str(val)) > 1000:
				error(_("The value of {0} must be words or a number.").format(field))


def _check_records(name, spec, value, error):
	from sellos.whatsapp.ai_data import RECORD_FIELDS

	if not isinstance(value, list) or not value or len(value) > spec["max_items"]:
		return error(_("{0} must be a list of up to {1}.").format(name, spec["max_items"]))
	for ref in value:
		if (
			not isinstance(ref, dict)
			or set(ref) != {"doctype", "name", "fields"}
			or ref["doctype"] not in RECORD_FIELDS
			or not isinstance(ref["name"], str)
			or not ref["name"].strip()
			or len(ref["name"]) > 140
			or not isinstance(ref["fields"], list)
			or not ref["fields"]
			or not all(isinstance(x, str) for x in ref["fields"])
		):
			error(_("Each record is a type ({0}), a name and its fields.").format(", ".join(RECORD_FIELDS)))


def _check_options(name, spec, value, error):
	if not isinstance(value, list) or len(value) > spec["max_items"]:
		return error(_("{0} must be a list of up to {1}.").format(name, spec["max_items"]))
	seen = set()
	for option in value:
		if not isinstance(option, dict) or set(option) - {"id", "title", "next"}:
			error(_("Each choice is an id and a title."))
			continue
		if not isinstance(option.get("id"), str) or not option["id"] or len(option["id"]) > 200:
			error(_("Each choice needs an id."))
		if (
			not isinstance(option.get("title"), str)
			or not option["title"].strip()
			or len(option["title"]) > 24
		):
			error(_("A choice title is 1 to 24 characters."))
		if option.get("id") in seen:
			error(_("Two choices have the same id."))
		seen.add(option.get("id"))


def _check_branches(name, spec, value, error):
	if not isinstance(value, list) or not value or len(value) > spec["max_items"]:
		return error(_("A branch needs 1 to {0} conditions.").format(spec["max_items"]))
	for branch in value:
		if not isinstance(branch, dict) or set(branch) - {"when", "next"} or not branch.get("next"):
			error(_("Each branch is a condition (when) and the step it goes to (next)."))
			continue
		for problem in check_condition(branch.get("when")):
			error(problem)


def check_condition(cond, depth=0) -> list[str]:
	"""The problems with a condition: {"field", "op", "value"}, or {"all": [...]} or {"any": [...]}."""
	if depth > 3 or not isinstance(cond, dict):
		return [_("A condition is a field, an operator and a value.")]
	if set(cond) in ({"all"}, {"any"}):
		items = cond.get("all") or cond.get("any")
		if not isinstance(items, list) or not items or len(items) > 10:
			return [_("A group of conditions has 1 to 10 conditions.")]
		return [p for item in items for p in check_condition(item, depth + 1)]
	if set(cond) - {"field", "op", "value"} or cond.get("op") not in CONDITION_OPS:
		return [_("A condition is a field, an operator and a value.")]
	if not field_known(cond.get("field")):
		return [_("{0} is not a field a condition may read.").format(cond.get("field"))]
	if cond["op"] not in ("empty", "not_empty") and "value" not in cond:
		return [_("A condition needs a value.")]
	if cond["op"] == "in" and not isinstance(cond.get("value"), list):
		return [_("The operator in needs a list of values.")]
	return []


def field_known(field) -> bool:
	if not isinstance(field, str):
		return False
	if field in ("message.text", "message.intent"):
		return True
	if field.startswith("answer."):
		return bool(KEY.match(field[7:]))
	return field.startswith("lead.") and field[5:] in LEAD_READABLE


def validate_step(step) -> list[str]:
	"""Every problem with one step, in plain words."""
	problems = []
	error = problems.append
	if not isinstance(step, dict):
		return [_("A step is an object.")]
	name = step.get("id") or "?"
	kind = STEP_TYPES.get(step.get("type"))
	if not isinstance(step.get("id"), str) or not ID.match(step["id"]):
		error(_("A step id is lower case letters, digits and underscores, and starts with a letter."))
	if not kind:
		error(_("Step {0} has the unknown type {1}.").format(name, step.get("type")))
		return problems
	allowed = COMMON | set(kind["fields"]) | ({"next"} if kind["next"] else set())
	for key in sorted(set(step) - allowed):
		error(_("Step {0} has no {1}.").format(name, key))
	for key, spec in kind["fields"].items():
		if key in step:
			sub = []
			_check_value(key, spec, step[key], sub.append)
			problems.extend(_("Step {0}: {1}").format(name, p) for p in sub)
		elif spec.get("required"):
			error(_("Step {0} needs {1}.").format(name, key))
	if "next" in step and (not isinstance(step["next"], str) or not ID.match(step["next"])):
		error(_("Step {0}: next must name a step.").format(name))
	if kind["check"] and not problems:
		sub = []
		kind["check"](step, sub.append)
		problems.extend(_("Step {0}: {1}").format(name, p) for p in sub)
	return problems


def graph_problems(graph) -> list[str]:
	"""Every problem with a graph: its shape, each step against its schema, one trigger as the start, and
	every reference pointing at a step that exists."""
	if isinstance(graph, str):
		try:
			graph = frappe.parse_json(graph)
		except ValueError:
			return [_("The flow could not be read.")]
	if not isinstance(graph, dict) or not isinstance(graph.get("steps"), list):
		return [_("A flow has a start and a list of steps.")]
	if set(graph) - {"start", "steps", "view"}:
		return [_("A flow has only a start and its steps.")]
	if not graph["steps"] or len(graph["steps"]) > MAX_STEPS:
		return [_("A flow has 1 to {0} steps.").format(MAX_STEPS)]
	problems, ids = [], []
	for step in graph["steps"]:
		problems += validate_step(step)
		if isinstance(step, dict):
			ids.append(step.get("id"))
	if len(set(ids)) != len(ids):
		problems.append(_("Two steps have the same id."))
	by_id = {s["id"]: s for s in graph["steps"] if isinstance(s, dict) and isinstance(s.get("id"), str)}
	triggers = [s for s in by_id.values() if s.get("type") == "trigger"]
	if len(triggers) != 1:
		problems.append(_("A flow has exactly one trigger."))
	if not triggers or graph.get("start") != triggers[0]["id"]:
		problems.append(_("A flow starts at its trigger."))
	for step in by_id.values():
		for ref in references(step):
			if ref not in by_id:
				problems.append(_("Step {0} goes to {1}, which does not exist.").format(step["id"], ref))
	return problems


def check_graph(graph) -> dict:
	"""The graph as a dict, or a ValidationError naming every problem."""
	problems = graph_problems(graph)
	if problems:
		frappe.throw("<br>".join(dict.fromkeys(problems)), frappe.ValidationError)
	return frappe.parse_json(graph) if isinstance(graph, str) else graph


def schema_view() -> dict:
	"""The step schemas as data, for the builder."""
	return {
		"steps": {
			name: {
				"label": kind["label"],
				"fields": kind["fields"],
				"has_next": kind["next"],
				"ends": kind["ends"],
			}
			for name, kind in STEP_TYPES.items()
		},
		"trigger_kinds": {k: {"needs": v[0], "may": v[1]} for k, v in TRIGGER_PARAMS.items()},
		"condition_ops": CONDITION_OPS,
		"lead_fields_writable": LEAD_WRITABLE,
		"lead_fields_readable": LEAD_READABLE,
	}
