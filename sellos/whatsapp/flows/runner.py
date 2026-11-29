"""The flow runner (SOS-WA-1).

`start` begins a run of a version, `resume` carries on a run that was waiting, and `advance` runs steps until
the run must wait or end. Everything that can happen to a run is one of five results of a step: go to the next
step, wait for a reply, wait for a time, end, or fail with a plain reason. An unknown step, a missing branch,
a missing next step, a step that raises, or a graph that loops without waiting fails the run with its reason in
`failure_reason`. It never raises to the caller, and a failing step leaves no half done writes.

Runs act for the company, not for a person: a webhook has no signed in user, so each real step passes
`system=True` to the CRM function it calls (a send, a site visit, a reassignment) and those skip only the
check of the signed in user's own right to the lead. It goes through the same CRM functions the screens use (`sellos.crm.pipeline`, `sellos.crm.site_visits`, `sellos.crm.assignment`, the
Lead and Lead Task controllers), so their rules apply. Every message goes through
`sellos.whatsapp.conversations.send`, the SOS-P6-11 channel and its consent function.

A dry run (`dry_run`) is the test panel's engine (SOS-WA-6): the same steps against an in memory run, sending
and writing nothing, returning what would have happened.
"""

import contextlib
from dataclasses import dataclass, field

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, get_datetime, getdate, now_datetime

from sellos.crm import assignment, pipeline, site_visits
from sellos.whatsapp import conversations
from sellos.whatsapp.base import ProviderError
from sellos.whatsapp.flows import conditions, steps

RUN, EVENT, VERSION, FLOW = "Flow Run", "Flow Run Event", "Flow Version", "Flow"
ACTIVE = ("Running", "Waiting")
# A run takes at most this many steps before it must wait. Past it the graph is treated as a runaway.
MAX_STEPS_PER_ADVANCE = 100

HANDLERS: dict = {}


def handles(step_type):
	"""Register the function that runs a step type. SOS-WA-3 registers `ai` the same way."""

	def register(fn):
		HANDLERS[step_type] = fn
		return fn

	return register


@dataclass
class Result:
	kind: str  # go, wait_reply, wait_time, end, fail
	next: str = ""
	until: object = None
	state: str = "Completed"
	detail: str = ""


def go(next_step, detail=""):
	return Result("go", next=next_step, detail=detail)


def wait_reply(detail=""):
	return Result("wait_reply", detail=detail)


def wait_time(until, detail=""):
	return Result("wait_time", until=until, detail=detail)


def end(state="Completed", detail=""):
	return Result("end", state=state, detail=detail)


def fail(reason):
	return Result("fail", detail=str(reason))


class StepFailed(Exception):
	"""Raised inside a handler to fail the run with a message safe to show a person."""


@dataclass
class Memory:
	"""The in memory run a dry run uses, in place of a Flow Run."""

	state: str = "Running"
	current_step: str = ""
	answers: dict = field(default_factory=dict)
	wait_kind: str = ""
	wait_until: object = None
	failure_reason: str = ""
	name: str = "test"


class Execution:
	"""One pass over a run: its steps, its message, its lead, and where its events go."""

	def __init__(self, run, graph, *, lead=None, conversation=None, message=None, dry=False, sample=None):
		self.run, self.dry = run, dry
		self.steps = {s["id"]: s for s in graph["steps"]}
		self.lead, self.conversation = lead, conversation
		self.message = message or {}
		self.sample = sample or {}
		self.sent: list[dict] = []
		self.log: list[dict] = []

	def facts(self) -> conditions.Facts:
		if self.dry:
			lead, name = dict(self.sample), self.sample.get("name", "")
		else:
			values = frappe.db.get_value("Lead", self.lead, ["client", *steps.LEAD_READABLE], as_dict=True)
			lead = {k: v for k, v in values.items() if k != "client"}
			full = frappe.db.get_value("Client", values.client, "client_name") if values.client else ""
			name = (full or "").split(" ")[0]
		return conditions.Facts(self.run.answers, lead, self.message, name)

	def event(self, step, outcome, detail=""):
		row = {
			"step": step["id"],
			"step_type": step["type"],
			"outcome": outcome,
			"detail": (detail or "")[:500],
		}
		self.log.append(row)
		if not self.dry:
			frappe.get_doc(
				{"doctype": EVENT, "run": self.run.name, "taken_on": now_datetime(), **row}
			).insert(ignore_permissions=True)


# -- running ------------------------------------------------------------------------------------------


def _save(ex):
	if not ex.dry:
		ex.run.save(ignore_permissions=True)


def _finish(ex, state, reason=""):
	run = ex.run
	run.state, run.wait_kind, run.wait_until = state, "", None
	run.failure_reason = reason if state == "Failed" else (run.failure_reason or "")
	if not ex.dry:
		run.ended_on = now_datetime()
	_save(ex)


def advance(ex) -> None:
	"""Run steps from the run's current step until it waits, ends or fails."""
	run, seen = ex.run, set()
	run.state, run.wait_kind, run.wait_until = "Running", "", None
	for _count in range(MAX_STEPS_PER_ADVANCE):
		step = ex.steps.get(run.current_step)
		if step is None:
			return _fail(
				ex,
				{"id": run.current_step or "?", "type": "?"},
				_("This flow has no step {0}.").format(run.current_step),
			)
		if step["id"] in seen:
			return _fail(
				ex, step, _("The flow goes round in a circle at step {0} without waiting.").format(step["id"])
			)
		seen.add(step["id"])
		handler = HANDLERS.get(step["type"]) if step["type"] in steps.STEP_TYPES else None
		if handler is None:
			return _fail(ex, step, _("Step {0} has a type this engine cannot run.").format(step["id"]))
		result = _run_step(ex, step, handler)
		if result.kind == "go":
			target = result.next or ""
			ex.event(step, "Done", result.detail)
			if not target or target not in ex.steps:
				return _fail(ex, step, _("Step {0} has nowhere to go next.").format(step["id"]))
			run.current_step = target
		elif result.kind == "wait_reply":
			ex.event(step, "Waiting", result.detail)
			run.state, run.wait_kind = "Waiting", "reply"
			return _save(ex)
		elif result.kind == "wait_time":
			ex.event(step, "Waiting", result.detail)
			run.state, run.wait_kind, run.wait_until = "Waiting", "time", result.until
			return _save(ex)
		elif result.kind == "end":
			ex.event(step, "Ended", result.detail)
			return _finish(ex, result.state)
		else:
			return _fail(ex, step, result.detail)
	return _fail(ex, ex.steps[run.current_step], _("The flow ran too many steps without waiting."))


def _fail(ex, step, reason):
	ex.event(step, "Failed", reason)
	_finish(ex, "Failed", reason)


def _run_step(ex, step, handler) -> Result:
	"""Run one step. Nothing it does stays when it fails, and nothing it raises gets out."""
	point = None if ex.dry else "flow_step"
	try:
		if point:
			frappe.db.savepoint(point)
		result = handler(ex, step)
		return (
			result if isinstance(result, Result) else fail(_("Step {0} gave no answer.").format(step["id"]))
		)
	except (StepFailed, ProviderError) as error:
		_undo(point)
		return fail(str(error))
	except (
		frappe.ValidationError,
		frappe.PermissionError,
		frappe.DoesNotExistError,
		frappe.LinkValidationError,
	) as error:
		_undo(point)
		return fail(_plain(error))
	except Exception:
		_undo(point)
		frappe.log_error(title=f"Flow step {step.get('id')} failed")
		return fail(_("Step {0} could not be run.").format(step["id"]))


def _undo(point):
	if point:
		with contextlib.suppress(Exception):
			frappe.db.rollback(save_point=point)


def _plain(error) -> str:
	return frappe.utils.strip_html(str(error)).strip()[:300] or _("The step could not be run.")


# -- starting and resuming ----------------------------------------------------------------------------


def _version_graph(version) -> dict:
	return frappe.parse_json(frappe.db.get_value(VERSION, version, "graph"))


def start(version, lead, *, conversation=None, message=None, trigger_key="") -> str | None:
	"""Start a run of a Published version for a lead and run it as far as it goes. Returns the run's name,
	or None when the lead already has a live run of this flow, or the version is not Published."""
	values = frappe.db.get_value(VERSION, version, ["flow", "status"], as_dict=True)
	if not values or values.status != "Published":
		return None  # a Draft is never run by a real conversation
	if frappe.db.exists(RUN, {"flow": values.flow, "lead": lead, "state": ["in", ACTIVE]}):
		return None
	if trigger_key and frappe.db.exists(RUN, {"flow": values.flow, "lead": lead, "trigger_key": trigger_key}):
		return None
	graph = _version_graph(version)
	trigger = graph["steps"][[s["id"] for s in graph["steps"]].index(graph["start"])]
	run = frappe.get_doc(
		{
			"doctype": RUN,
			"flow": values.flow,
			"flow_version": version,
			"lead": lead,
			"conversation": conversation or frappe.db.get_value(conversations.CONVERSATION, {"lead": lead}),
			"state": "Running",
			"current_step": trigger.get("next") or "",
			"answers": {},
			"trigger_key": trigger_key,
			"started_on": now_datetime(),
		}
	).insert(ignore_permissions=True)
	ex = Execution(run, graph, lead=lead, conversation=run.conversation, message=message)
	ex.event(trigger, "Done", _("Started by a {0} trigger.").format(trigger.get("kind")))
	advance(ex)
	return run.name


def resume(run_name, message=None) -> str:
	"""Carry on a Waiting run: with the person's message (a reply wait) or when its time is due (a time wait).
	Returns the run's state."""
	run = frappe.get_doc(RUN, run_name)
	run.answers = frappe.parse_json(run.answers) if run.answers else {}  # the JSON field reads back as text
	if run.state != "Waiting":
		return run.state
	if _stopped(run.flow):
		return run.state
	ex = Execution(
		run, _version_graph(run.flow_version), lead=run.lead, conversation=run.conversation, message=message
	)
	step = ex.steps.get(run.current_step)
	if step is None:
		_fail(
			ex,
			{"id": run.current_step or "?", "type": "?"},
			_("This flow has no step {0}.").format(run.current_step),
		)
		return run.state
	if run.wait_kind == "time":
		ex.event(step, "Resumed", _("The wait is over."))
		run.current_step = step.get("next") or ""
	elif step["type"] == "ask":
		taken = _take_answer(ex, step)
		if taken is None:
			return run.state  # asked again, or failed
		run.current_step = taken
	else:
		ex.event(step, "Resumed", _("The person replied."))
		ex.run.answers = {**run.answers, "last_reply": (message or {}).get("text", "")}
		run.current_step = step.get("next") or ""
	advance(ex)
	return run.state


def _stopped(flow) -> bool:
	"""A flow with its kill switch on or archived starts and resumes nothing."""
	values = frappe.db.get_value(FLOW, flow, ["kill_switch", "archived"], as_dict=True)
	return not values or bool(values.kill_switch or values.archived)


# -- the test panel -----------------------------------------------------------------------------------


def dry_run(graph, replies=None, lead=None) -> dict:
	"""Run a graph (a Draft too) against simulated replies. Nothing is sent or written. Returns the
	transcript: every step taken, every message that would be sent, and the run's final state and answers."""
	graph = steps.check_graph(graph)
	trigger = next(s for s in graph["steps"] if s["id"] == graph["start"])
	run = Memory(current_step=trigger.get("next") or "")
	ex = Execution(run, graph, dry=True, sample=lead)
	ex.event(trigger, "Done", _("Started by a {0} trigger.").format(trigger.get("kind")))
	advance(ex)
	for text in replies or []:
		if run.state != "Waiting" or run.wait_kind != "reply":
			break
		ex.message = {"text": str(text), "intent": "", "reply_id": str(text), "reply_kind": ""}
		step = ex.steps[run.current_step]
		if step["type"] == "ask":
			taken = _take_answer(ex, step)
			if taken is None:
				continue
			run.current_step = taken
		else:
			ex.event(step, "Resumed", _("The person replied."))
			run.answers["last_reply"] = str(text)
			run.current_step = step.get("next") or ""
		advance(ex)
	return {
		"state": run.state,
		"failure_reason": run.failure_reason,
		"answers": run.answers,
		"events": ex.log,
		"sent": ex.sent,
	}


# -- the steps ----------------------------------------------------------------------------------------


def _speak(ex, text="", *, content=None, label=""):
	"""Send one message to the person, or record it in a dry run."""
	if ex.dry:
		ex.sent.append({"text": text, **({"content": content} if content else {})})
		return
	sent = conversations.send(ex.lead, text=text, content=content, system=True)
	if sent["refused"]:
		raise StepFailed(_("The message was not sent: {0}").format(sent["reason"] or _("consent")))
	if not sent["sent"]:
		raise StepFailed(sent["error"] or _("The message could not be sent."))


@handles("trigger")
def _trigger(ex, step):
	return go(step.get("next"))


@handles("send_message")
def _send_message(ex, step):
	facts, kind = ex.facts(), step["content"]
	text = conditions.render(step.get("text"), facts)
	if kind == "text":
		_speak(ex, text)
	elif kind in ("image", "document"):
		_speak(
			ex,
			text,
			content={"kind": kind.title(), "link": step["link"], "filename": step.get("filename", "")},
		)
	else:
		_speak(
			ex,
			"",
			content={
				"kind": "Location",
				"latitude": step["latitude"],
				"longitude": step["longitude"],
				"name": step.get("place", ""),
				"address": step.get("address", ""),
			},
		)
	return go(step.get("next"), _("Sent {0}.").format(kind))


@handles("send_template")
def _send_template(ex, step):
	facts = ex.facts()
	parameters = [conditions.render(p, facts) for p in step.get("parameters") or []]
	if ex.dry:
		ex.sent.append({"template": step["template"], "parameters": parameters})
	else:
		sent = conversations.send(ex.lead, template=step["template"], parameters=parameters, system=True)
		if sent["refused"]:
			raise StepFailed(_("The message was not sent: {0}").format(sent["reason"] or _("consent")))
		if not sent["sent"]:
			raise StepFailed(sent["error"] or _("The template could not be sent."))
	return go(step.get("next"), _("Sent the template {0}.").format(step["template"]))


def _ask_content(step):
	if step["input"] == "text":
		return None
	return {
		"kind": "Buttons" if step["input"] == "buttons" else "List",
		"options": [{"id": o["id"], "title": o["title"]} for o in step["options"]],
		"button": step.get("button", ""),
	}


@handles("ask")
def _ask(ex, step):
	_speak(ex, conditions.render(step["question"], ex.facts()), content=_ask_content(step))
	return wait_reply(_("Asked {0}.").format(step["key"]))


def _take_answer(ex, step) -> str | None:
	"""Take the person's reply to an ask. Returns the next step, or None when the run asked again or failed."""
	run, message = ex.run, ex.message
	text = (message.get("text") or "").strip()
	answer, route = text, step.get("next")
	if step["input"] != "text":
		option = _match_option(step["options"], message)
		if option:
			answer, route = option["title"], option.get("next") or step.get("next")
		else:
			answer = ""
	problem = None
	if not answer:
		problem = (
			_("That was not one of the choices.") if step["input"] != "text" else _("There was no answer.")
		)
	elif step.get("save_to", "").startswith("lead.") and not ex.dry:
		problem = _save_to_lead(ex, step["save_to"][5:], answer)
	if problem:
		tries = int(run.answers.get("_tries", {}).get(step["id"], 0)) + 1
		run.answers = {**run.answers, "_tries": {**run.answers.get("_tries", {}), step["id"]: tries}}
		if tries > int(step.get("max_retries", 2)):
			_fail(ex, step, _("The person did not give an answer this step could use."))
			return None
		ex.event(step, "Waiting", _("Asked again: {0}").format(problem))
		_speak(ex, conditions.render(step["question"], ex.facts()), content=_ask_content(step))
		_save(ex)
		return None
	run.answers = {k: v for k, v in run.answers.items() if k != "_tries"} | {step["key"]: answer}
	ex.event(step, "Resumed", _("Saved {0}.").format(step["key"]))
	return route


def _match_option(options, message):
	reply_id, text = message.get("reply_id") or "", " ".join((message.get("text") or "").lower().split())
	for option in options:
		if reply_id and reply_id == option["id"]:
			return option
	for option in options:
		if text and text in (option["id"].lower(), " ".join(option["title"].lower().split())):
			return option
	return None


def _save_to_lead(ex, fieldname, value) -> str | None:
	"""Write the answer to the lead through the Lead's own validation. Returns a problem, or None."""
	try:
		doc = frappe.get_doc("Lead", ex.lead)
		doc.set(fieldname, value)
		doc.flags.ignore_permissions = True
		doc.save()
	except frappe.ValidationError as error:
		return _plain(error)
	return None


@handles("branch")
def _branch(ex, step):
	facts = ex.facts()
	for branch in step["branches"]:
		if conditions.holds(branch["when"], facts):
			return go(branch["next"], _("A condition matched."))
	if step.get("else"):
		return go(step["else"], _("No condition matched: the else branch."))
	return fail(_("Step {0} has no branch for this answer.").format(step["id"]))


@handles("wait")
def _wait(ex, step):
	if step["for"] == "reply":
		return wait_reply(_("Waiting for a reply."))
	until = add_to_date(
		now_datetime(),
		minutes=cint(step.get("minutes")),
		hours=cint(step.get("hours")),
		days=cint(step.get("days")),
	)
	return wait_time(until, _("Waiting until {0}.").format(until))


@handles("update_lead")
def _update_lead(ex, step):
	if ex.dry:
		return go(step.get("next"), _("Would update the lead."))
	facts = ex.facts()
	doc = frappe.get_doc("Lead", ex.lead)
	for key, value in (step.get("fields") or {}).items():
		doc.set(key, conditions.render(str(value), facts) if isinstance(value, str) else value)
	doc.flags.ignore_permissions = True
	doc.save()
	if step.get("stage"):
		pipeline.move_lead(ex.lead, step["stage"])
	return go(step.get("next"), _("Updated the lead."))


def _agent_of(ex):
	return frappe.db.get_value("Lead", ex.lead, "assigned_to")


@handles("create_task")
def _create_task(ex, step):
	if ex.dry:
		return go(step.get("next"), _("Would create a task."))
	facts = ex.facts()
	frappe.get_doc(
		{
			"doctype": "Lead Task",
			"lead": ex.lead,
			"title": conditions.render(step["title"], facts),
			"due_date": add_to_date(getdate(), days=cint(step.get("due_in_days"))),
			"status": "Open",
			"assigned_to": _agent_of(ex),
			"notes": conditions.render(step.get("notes"), facts),
		}
	).insert(ignore_permissions=True)
	return go(step.get("next"), _("Created a task."))


@handles("create_follow_up")
def _create_follow_up(ex, step):
	if ex.dry:
		return go(step.get("next"), _("Would create a follow up."))
	facts = ex.facts()
	frappe.get_doc(
		{
			"doctype": "Lead Task",
			"lead": ex.lead,
			"title": conditions.render(step["title"], facts),
			"due_at": add_to_date(now_datetime(), hours=cint(step["in_hours"])),
			"status": "Open",
			"assigned_to": _agent_of(ex),
			"notes": conditions.render(step.get("notes"), facts),
		}
	).insert(ignore_permissions=True)
	return go(step.get("next"), _("Created a follow up."))


@handles("create_site_visit")
def _create_site_visit(ex, step):
	if ex.dry:
		return go(step.get("next"), _("Would book a site visit."))
	facts = ex.facts()
	when = None
	if step.get("at"):
		day = add_to_date(getdate(), days=cint(step.get("days_from_now")))
		when = get_datetime(f"{day} {step['at']}:00")
	visit = site_visits.book(
		{
			"lead": ex.lead,
			"project_name": conditions.render(step["project_name"], facts),
			"visit_datetime": when or add_to_date(now_datetime(), days=1),
			"notes": conditions.render(step.get("notes"), facts),
		},
		system=True,
	)
	return go(step.get("next"), _("Booked site visit {0}.").format(visit["name"]))


@handles("assign")
def _assign(ex, step):
	if ex.dry:
		return go(step.get("next"), _("Would assign the lead."))
	agent = step.get("user") if step["to"] == "user" else assignment.next_agent(step.get("team"))
	if not agent:
		raise StepFailed(_("There is no agent to assign the lead to."))
	assignment.reassign(
		[ex.lead], agent, assignment.MANUAL_METHOD, _("Assigned by a WhatsApp flow."), system=True
	)
	return go(step.get("next"), _("Assigned the lead."))


def _human(ex, step):
	"""Who gets the conversation: the step's user, else the lead's agent, else a Company Admin."""
	from sellos.access.roles import COMPANY_ADMIN

	if step.get("user"):
		return step["user"]
	agent = _agent_of(ex)
	if agent:
		return agent
	admins = frappe.get_all("Has Role", filters={"role": COMPANY_ADMIN, "parenttype": "User"}, pluck="parent")
	enabled = [a for a in admins if frappe.db.get_value("User", a, "enabled")]
	if not enabled:
		raise StepFailed(_("There is no one to hand this conversation to."))
	return sorted(enabled)[0]


@handles("handoff")
def _handoff(ex, step):
	if ex.dry:
		return end("Handed off", _("Would hand the conversation to a human."))
	conversation = ex.conversation or conversations.conversation_for(ex.lead)
	note = conditions.render(step.get("note"), ex.facts())
	if ex.run.answers:
		answered = ", ".join(f"{k}: {v}" for k, v in ex.run.answers.items() if not k.startswith("_"))
		note = f"{note} ({answered})".strip() if answered else note
	conversations.hand_off(conversation, _human(ex, step), note[:500], system=True)
	return end("Handed off", _("Handed to a human."))


@handles("end")
def _end(ex, step):
	return end("Completed", step.get("reason", ""))


@handles("ai")
def _ai(ex, step):
	# SOS-WA-3 replaces this handler. Until then the step fails the run, plainly, and sends nothing.
	return fail(_("The AI step is not available yet."))
