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

A dry run is the test panel's engine (SOS-WA-6): the same steps, and the same rules (STOP, the 24 hour window,
calling hours, rate limits, loop protection), against an in memory run and a simulated conversation
(`sellos.whatsapp.flows.simulation`). It sends nothing, writes no lead, task, site visit, follow up, consent
record or message, and calls neither Meta nor a language model: every step that would write says what it would
write through `Execution.would`.
"""

import contextlib
from dataclasses import dataclass, field

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, get_datetime, getdate, now_datetime

from sellos.crm import assignment, pipeline, site_visits
from sellos.whatsapp import conversations
from sellos.whatsapp.base import ProviderError
from sellos.whatsapp.flows import ai_step, conditions, rules, simulation, steps

RUN, EVENT, VERSION, FLOW = "Flow Run", "Flow Run Event", "Flow Version", "Flow"
ACTIVE = ("Running", "Waiting")
# A run takes at most this many steps before it must wait. Past it the graph is treated as a runaway.
MAX_STEPS_PER_ADVANCE = 100

HANDLERS: dict = {}


def handles(step_type):
	"""Register the function that runs a step type."""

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
	shown: str = ""  # the result written to the event when it is not the usual one (Refused, Stopped)
	rule: str = ""  # the engine rule behind the result (SOS-WA-2)


def go(next_step, detail="", *, rule=""):
	return Result("go", next=next_step, detail=detail, rule=rule)


def wait_reply(detail="", *, shown="", rule=""):
	return Result("wait_reply", detail=detail, shown=shown, rule=rule)


def wait_time(until, detail="", *, shown="", rule=""):
	return Result("wait_time", until=until, detail=detail, shown=shown, rule=rule)


def end(state="Completed", detail="", *, shown="", rule=""):
	return Result("end", state=state, detail=detail, shown=shown, rule=rule)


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

	def __init__(
		self, run, graph, *, lead=None, conversation=None, message=None, dry=False, sample=None, sim=None
	):
		self.run, self.dry = run, dry
		self.steps = {s["id"]: s for s in graph["steps"]}
		self.lead, self.conversation = lead, conversation
		self.message = message or {}
		self.sample = sample if sample is not None else {}
		# The simulated conversation of a dry run: its clock, window, consent, sends and the records it would make.
		self.sim = (sim or simulation.Simulation(lead=self.sample)) if dry else None
		self.sent: list[dict] = []
		self.log: list[dict] = []
		self.extra: dict = {}  # fields for the next event only (the AI step's log, SOS-WA-3)

	def clock(self):
		"""The moment the steps read: the simulated one in a dry run."""
		return self.sim.now if self.sim else now_datetime()

	def would(self, kind, summary) -> None:
		"""A dry run says what a step would have written. A real run writes it instead."""
		self.sim.records.append({"kind": kind, "summary": summary})

	def facts(self) -> conditions.Facts:
		if self.dry:
			lead, name = dict(self.sample), self.sample.get("name", "")
		else:
			values = frappe.db.get_value("Lead", self.lead, ["client", *steps.LEAD_READABLE], as_dict=True)
			# A number field that was never filled in reads back as 0: for a condition that is empty.
			lead = {
				k: ("" if isinstance(v, int | float) and not isinstance(v, bool) and not v else v)
				for k, v in values.items()
				if k != "client"
			}
			full = frappe.db.get_value("Client", values.client, "client_name") if values.client else ""
			name = (full or "").split(" ")[0]
		return conditions.Facts(self.run.answers, lead, self.message, name)

	def event(self, step, result, detail="", rule=""):
		row = {
			"step": step["id"],
			"step_type": step["type"],
			"result": result,
			"detail": (detail or "")[:500],
			**({"rule": rule} if rule else {}),
			**self.extra,
		}
		self.extra = {}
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
		halt = _before_step(ex, step)
		if halt:
			return _settle(ex, step, halt)
		result = _run_step(ex, step, handler)
		if result.kind != "go":
			return _settle(ex, step, result)
		ex.event(step, result.shown or "Done", result.detail, result.rule)
		target = result.next or ""
		if not target or target not in ex.steps:
			return _fail(ex, step, _("Step {0} has nowhere to go next.").format(step["id"]))
		run.current_step = target
	return _fail(ex, ex.steps[run.current_step], _("The flow ran too many steps without waiting."))


def _settle(ex, step, result) -> None:
	"""Record how a step ended the pass (it waits, ends or fails) and save the run."""
	run = ex.run
	if result.kind == "wait_reply":
		ex.event(step, result.shown or "Waiting", result.detail, result.rule)
		run.state, run.wait_kind = "Waiting", "reply"
		return _save(ex)
	if result.kind == "wait_time":
		ex.event(step, result.shown or "Waiting", result.detail, result.rule)
		run.state, run.wait_kind, run.wait_until = "Waiting", "time", result.until
		return _save(ex)
	if result.kind == "end":
		ex.event(step, result.shown or "Ended", result.detail, result.rule)
		if result.rule:
			run.failure_reason = result.detail
		return _finish(ex, result.state)
	return _fail(ex, step, result.detail)


def _before_step(ex, step) -> Result | None:
	"""The rules that look at a step before it runs: the kill switches, and a step visited too often. A run
	is ended or handed to a human at once, with the reason on the step's event (SOS-WA-2)."""
	if not ex.dry:
		reason = rules.kill_reason(ex.run.flow)
		if reason:
			return end("Cancelled", reason, shown="Stopped", rule=rules.KILL)
	visits = dict(ex.run.answers.get("_visits") or {})
	visits[step["id"]] = cint(visits.get(step["id"])) + 1
	ex.run.answers = {**ex.run.answers, "_visits": visits}
	if visits[step["id"]] > rules.limits()["step_visits"]:
		return _to_human(
			ex,
			step,
			rules.LOOP,
			_("This run has visited step {0} {1} times, so it was stopped and handed to a person.").format(
				step["id"], visits[step["id"]] - 1
			),
		)
	return None


def _to_human(ex, step, rule, detail) -> Result:
	"""Stop the run and hand the conversation to a person, with the rule and its reason on the event."""
	if ex.dry:
		ex.would("Hand off", _("The conversation would go to a person: {0}").format(detail))
	else:
		try:
			conversation = ex.conversation or conversations.conversation_for(ex.lead)
			conversations.hand_off(conversation, _human(ex, step), detail[:500], system=True)
		except (StepFailed, frappe.ValidationError) as error:
			return fail(_("{0} It could not be handed to a person: {1}").format(detail, _plain(error)))
	return end("Handed off", detail, shown="Stopped", rule=rule)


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
	if rules.kill_reason(values.flow):
		return None  # a kill switch, the flow's or the company's, stops new runs at once (SOS-WA-2)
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
	if not _bot_guard(ex):
		advance(ex)
	return run.name


def resume(run_name, message=None) -> str:
	"""Carry on a Waiting run: with the person's message (a reply wait) or when its time is due (a time wait).
	Returns the run's state."""
	run = frappe.get_doc(RUN, run_name)
	run.answers = frappe.parse_json(run.answers) if run.answers else {}  # the JSON field reads back as text
	if run.state != "Waiting" or run.get("is_test"):
		return run.state  # a test panel run is only ever moved by the panel
	if _stopped(run.flow):
		return _end_if_switched_off(run)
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
	if _bot_guard(ex):
		return run.state
	_carry_on(ex, step)
	return run.state


def _sent_detail(what, text, verb=None) -> str:
	"""What the run log says of a message (SOS-WA-7): what was sent, or what the person answered, in a few
	words. Phone numbers are masked again for anyone but a Company Admin when the log is read."""
	text = " ".join(str(text or "").split())
	if not text:
		return f"{what}."
	return f"{what}, {verb or _('saying')}: {text[:300]}"


def _carry_on(ex, step) -> None:
	"""A waiting run is woken, by the person's message in `ex.message` or by its time, and runs on. The real
	runner and the test panel both come through here, so a panel run takes a reply the way a real one does."""
	run, message = ex.run, ex.message
	if run.answers.get("_retry") == step["id"]:
		# A send the rules held back (the 24 hour window, a rate limit): run the same step again.
		run.answers = {k: v for k, v in run.answers.items() if k != "_retry"}
		ex.event(step, "Resumed", _("Trying this step again."))
	elif run.wait_kind == "time":
		ex.event(step, "Resumed", _("The wait is over."))
		run.current_step = step.get("next") or ""
	elif step["type"] == "ask":
		taken = _take_answer(ex, step)
		if taken is None:
			return  # asked again, or failed
		run.current_step = taken
	else:
		ex.event(step, "Resumed", _sent_detail(_("The person replied"), message.get("text", ""), _("said")))
		ex.run.answers = {**run.answers, "last_reply": message.get("text", "")}
		run.current_step = step.get("next") or ""
	advance(ex)


def _stopped(flow) -> bool:
	"""A flow with its kill switch on, or the company's, or an archived one, starts and resumes nothing."""
	values = frappe.db.get_value(FLOW, flow, ["kill_switch", "archived"], as_dict=True)
	return not values or bool(values.kill_switch or values.archived) or rules.company_off()


def _end_if_switched_off(run) -> str:
	"""A waiting run of a flow that was switched off ends at its next step, with the reason logged (SOS-WA-2)."""
	reason = rules.kill_reason(run.flow)
	if not reason:
		return run.state  # archived, or gone: it is left as it is
	graph = _version_graph(run.flow_version)
	ex = Execution(run, graph, lead=run.lead, conversation=run.conversation)
	step = ex.steps.get(run.current_step) or {"id": run.current_step or "?", "type": "?"}
	_settle(ex, step, end("Cancelled", reason, shown="Stopped", rule=rules.KILL))
	return run.state


def _bot_guard(ex) -> bool:
	"""A message that looks like another bot is never answered: the run stops and a person gets the
	conversation. True when it stopped the run (SOS-WA-2)."""
	if not rules.inbound_is_bot(ex.conversation, ex.message, ex.sim):
		return False
	step = ex.steps.get(ex.run.current_step) or {"id": ex.run.current_step or "?", "type": "?"}
	_settle(
		ex,
		step,
		_to_human(
			ex,
			step,
			rules.LOOP,
			_(
				"This message looks like another bot, so the flow stopped and handed the conversation to a person."
			),
		),
	)
	return True


# -- the test panel -----------------------------------------------------------------------------------


def dry_run(graph, replies=None, lead=None, model=None) -> dict:
	"""Run a graph (a Draft too) against simulated replies, each one a message the person types. Nothing is
	sent or written. Returns the transcript: every step taken, every message that would be sent, the records
	that would be made and the run's final state and answers. The test panel's full form, with buttons, a
	STOP, the clock and the lead's consent, is `simulator.simulate` (SOS-WA-6)."""
	from sellos.whatsapp.flows import simulator  # the panel's driver runs this module's steps

	return simulator.simulate(
		graph, [{"kind": "text", "text": str(text)} for text in replies or []], lead=lead, model=model
	)


# -- the steps ----------------------------------------------------------------------------------------


def _mark_retry(ex, step):
	ex.run.answers = {**ex.run.answers, "_retry": step["id"]}


def _transmit(ex, *, text="", content=None, template=None, parameters=None):
	"""Hand one message to the send path. A reply to the person's own message is never unprompted. In a dry
	run it is only written down: the provider is never reached."""
	if ex.dry:
		ex.sim.deliver(ex, text=text, content=content, template=template, parameters=parameters)
		ex.run.answers = {**ex.run.answers, "_sent": cint(ex.run.answers.get("_sent")) + 1}
		return
	sent = conversations.send(
		ex.lead,
		text=text,
		content=content,
		template=template,
		parameters=parameters,
		system=True,
		unprompted=not ex.message,
		reply=bool(ex.message),
	)
	if sent["refused"]:
		raise StepFailed(_("The message was not sent: {0}").format(sent["reason"] or _("consent")))
	if not sent["sent"]:
		raise StepFailed(sent["error"] or _("The message could not be sent."))
	ex.run.answers = {**ex.run.answers, "_sent": cint(ex.run.answers.get("_sent")) + 1}


def _deliver(ex, step, *, text="", content=None, template=None, parameters=None) -> Result | None:
	"""Send one message to the person through the engine's rules (SOS-WA-2), or record it in a dry run.
	Returns None when it went. Otherwise a rule held it back and the Result says what the run does: ends,
	goes to a person, waits for a time or the next message, or took the step's template fallback."""
	free = not template
	verdict = rules.judge(ex, step, free=free)
	if verdict.action == "fallback":
		return _fallback(ex, step, verdict)
	if verdict.action != "send":
		return _hold(ex, step, verdict)
	_transmit(ex, text=text, content=content, template=template, parameters=parameters)
	return None


def _hold(ex, step, verdict) -> Result:
	"""What the run does when a rule refuses a send and there is no fallback to take."""
	if verdict.action == "end":
		return end("Cancelled", verdict.detail, shown="Refused", rule=verdict.rule)
	if verdict.action == "handoff":
		return _to_human(ex, step, verdict.rule, verdict.detail)
	_mark_retry(ex, step)
	if verdict.action == "wait_time":
		return wait_time(verdict.until, verdict.detail, shown="Refused", rule=verdict.rule)
	return wait_reply(verdict.detail, shown="Refused", rule=verdict.rule)


def _fallback(ex, step, verdict) -> Result:
	"""The 24 hour window is closed. A step with a template fallback sends the template instead; any other
	step waits for the person's next message and then sends the same step again."""
	name = step.get("fallback_template")
	if not name:
		detail = _("{0} The run waits for the person's next message.").format(verdict.detail)
		return _hold(ex, step, rules.Verdict(action="wait_reply", rule=verdict.rule, detail=detail))
	again = rules.judge_fallback(ex)
	if again.action != "send":
		return _hold(ex, step, again)
	facts = ex.facts()
	parameters = [conditions.render(p, facts) for p in step.get("fallback_parameters") or []]
	_transmit(ex, template=name, parameters=parameters)
	detail = _("{0} Sent the template {1} instead.").format(verdict.detail, name)
	if step["type"] == "ask":  # the question itself waits for the person's next message
		_mark_retry(ex, step)
		return wait_reply(detail, rule=verdict.rule)
	return go(step.get("next"), detail, rule=verdict.rule)


def _speak(ex, step, text="", *, content=None) -> Result | None:
	return _deliver(ex, step, text=text, content=content)


@handles("trigger")
def _trigger(ex, step):
	return go(step.get("next"))


@handles("send_message")
def _send_message(ex, step):
	facts, kind = ex.facts(), step["content"]
	text = conditions.render(step.get("text"), facts)
	if kind == "text":
		held = _speak(ex, step, text)
	elif kind in ("image", "document"):
		held = _speak(
			ex,
			step,
			text,
			content={"kind": kind.title(), "link": step["link"], "filename": step.get("filename", "")},
		)
	else:
		held = _speak(
			ex,
			step,
			"",
			content={
				"kind": "Location",
				"latitude": step["latitude"],
				"longitude": step["longitude"],
				"name": step.get("place", ""),
				"address": step.get("address", ""),
			},
		)
	return held or go(step.get("next"), _sent_detail(_("Sent {0}").format(kind), text))


@handles("send_template")
def _send_template(ex, step):
	facts = ex.facts()
	parameters = [conditions.render(p, facts) for p in step.get("parameters") or []]
	held = _deliver(ex, step, template=step["template"], parameters=parameters)
	if held:
		return held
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
	held = _speak(ex, step, conditions.render(step["question"], ex.facts()), content=_ask_content(step))
	question = conditions.render(step["question"], ex.facts())
	return held or wait_reply(_sent_detail(_("Asked {0}").format(step["key"]), question))


def _take_answer(ex, step) -> str | None:
	"""Take the person's reply to an ask. Returns the next step, or None when the run asked again or failed."""
	run, message = ex.run, ex.message
	text = (message.get("text") or "").strip()
	answer, route = text, step.get("next")
	option = None
	if step["input"] != "text":
		option = _match_option(step["options"], message)
		if option:
			answer, route = option["title"], option.get("next") or step.get("next")
			# A typed answer that matches a choice counts as a tap of it, so a flow that starts on that tap goes on.
			message["reply_id"] = message.get("reply_id") or option["id"]
			message["reply_kind"] = message.get("reply_kind") or (
				"button" if step["input"] == "buttons" else "list"
			)
		else:
			answer = ""
	if not option and step.get("on_no_answer") == "handoff" and rules.asks_for_human(text):
		_hand_over_unanswered(ex, step, _("The person asked for a person."))
		return None
	problem = None
	if not answer:
		problem = (
			_("That was not one of the choices.") if step["input"] != "text" else _("There was no answer.")
		)
	elif step.get("save_to", "").startswith("lead."):
		problem = _save_to_lead(ex, step["save_to"][5:], answer)
	if problem:
		tries = int(run.answers.get("_tries", {}).get(step["id"], 0)) + 1
		run.answers = {**run.answers, "_tries": {**run.answers.get("_tries", {}), step["id"]: tries}}
		if tries > int(step.get("max_retries", 2)):
			if step.get("on_no_answer") == "handoff":
				_hand_over_unanswered(ex, step, _("The person did not give an answer this step could use."))
				return None
			_fail(ex, step, _("The person did not give an answer this step could use."))
			return None
		ex.event(step, "Waiting", _("Asked again: {0}").format(problem))
		held = _speak(ex, step, conditions.render(step["question"], ex.facts()), content=_ask_content(step))
		if held:
			_settle(ex, step, held)
		else:
			_save(ex)
		return None
	run.answers = {k: v for k, v in run.answers.items() if k != "_tries"} | {step["key"]: answer}
	ex.event(step, "Resumed", _sent_detail(_("Saved {0}").format(step["key"]), answer, _("answered")))
	return route


def _hand_over_unanswered(ex, step, detail) -> None:
	"""A person asked for a person, or twice gave no usable answer: tell them a person will reply, and hand the
	conversation over instead of asking a third time (SOS-P6-16)."""
	held = _speak(ex, step, _("Thank you. A person from our team will reply to you here."))
	_settle(ex, step, held or _to_human(ex, step, "", detail))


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
	field = frappe.get_meta("Lead").get_field(fieldname)
	if field and field.fieldtype in ("Currency", "Float", "Int", "Percent"):
		number = conditions._num(value)
		if number is None:
			return _("That was not a number.")
		value = number
	if ex.dry:
		ex.sample[fieldname] = value
		ex.would("Lead update", _("{0} would be set to {1}.").format(fieldname, value))
		return None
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
		ex.clock(),
		minutes=cint(step.get("minutes")),
		hours=cint(step.get("hours")),
		days=cint(step.get("days")),
	)
	return wait_time(until, _("Waiting until {0}.").format(until))


@handles("update_lead")
def _update_lead(ex, step):
	if ex.dry:
		facts = ex.facts()
		changes = {
			key: conditions.render(str(value), facts) if isinstance(value, str) else value
			for key, value in (step.get("fields") or {}).items()
		}
		if step.get("stage"):
			changes["stage"] = step["stage"]
		ex.sample.update(changes)
		said = ", ".join(f"{k}: {v}" for k, v in changes.items())
		ex.would("Lead update", _("The lead would be updated ({0}).").format(said))
		return go(step.get("next"), _("Would update the lead."))
	facts = ex.facts()
	doc = frappe.get_doc("Lead", ex.lead)
	for key, value in (step.get("fields") or {}).items():
		doc.set(key, conditions.render(str(value), facts) if isinstance(value, str) else value)
	doc.flags.ignore_permissions = True
	doc.save()
	if step.get("stage"):
		pipeline.move_lead(ex.lead, step["stage"], step.get("lost_reason"))
	return go(step.get("next"), _("Updated the lead."))


def _agent_of(ex):
	return frappe.db.get_value("Lead", ex.lead, "assigned_to")


def _call_slot(ex, step, due):
	"""A call task or a scheduled call goes into the company's calling hours. Returns the moment, and the
	notes: a move into the hours, and a do not call or opted out warning that never blocks (SOS-WA-2)."""
	if not step.get("call"):
		return due, []
	return rules.call_slot(ex.lead, due, status=ex.sim.consent if ex.dry else None)


def _call_detail(text, notes) -> tuple[str, str]:
	"""The event's words and its rule: the first rule that changed the step."""
	words = " ".join([text, *[note for _rule, note in notes]])
	return words, (notes[0][0] if notes else "")


@handles("create_task")
def _create_task(ex, step):
	if ex.dry:
		facts = ex.facts()
		due, notes = _call_slot(ex, step, add_to_date(ex.clock(), days=cint(step.get("due_in_days"))))
		title = conditions.render(step["title"], facts)
		ex.would("Task", _("{0}, due {1}, for the lead's advisor.").format(title, str(due)[:16]))
		detail, rule = _call_detail(_("Would create a task."), notes)
		return go(step.get("next"), detail, rule=rule)
	facts = ex.facts()
	due, notes = _call_slot(ex, step, add_to_date(now_datetime(), days=cint(step.get("due_in_days"))))
	values = {"due_at": due} if step.get("call") else {}
	frappe.get_doc(
		{
			"doctype": "Lead Task",
			"lead": ex.lead,
			"title": conditions.render(step["title"], facts),
			"due_date": getdate(due)
			if step.get("call")
			else add_to_date(getdate(), days=cint(step.get("due_in_days"))),
			"status": "Open",
			"assigned_to": _agent_of(ex),
			"notes": conditions.render(step.get("notes"), facts),
			**values,
		}
	).insert(ignore_permissions=True)
	detail, rule = _call_detail(_("Created a task."), notes)
	return go(step.get("next"), detail, rule=rule)


@handles("create_follow_up")
def _create_follow_up(ex, step):
	if ex.dry:
		facts = ex.facts()
		due, notes = _call_slot(ex, step, add_to_date(ex.clock(), hours=cint(step["in_hours"])))
		title = conditions.render(step["title"], facts)
		ex.would("Follow up", _("{0}, due {1}, for the lead's advisor.").format(title, str(due)[:16]))
		detail, rule = _call_detail(_("Would create a follow up."), notes)
		return go(step.get("next"), detail, rule=rule)
	facts = ex.facts()
	due, notes = _call_slot(ex, step, add_to_date(now_datetime(), hours=cint(step["in_hours"])))
	frappe.get_doc(
		{
			"doctype": "Lead Task",
			"lead": ex.lead,
			"title": conditions.render(step["title"], facts),
			"due_at": due,
			"status": "Open",
			"assigned_to": _agent_of(ex),
			"notes": conditions.render(step.get("notes"), facts),
		}
	).insert(ignore_permissions=True)
	detail, rule = _call_detail(_("Created a follow up."), notes)
	return go(step.get("next"), detail, rule=rule)


@handles("create_site_visit")
def _create_site_visit(ex, step):
	if ex.dry:
		facts = ex.facts()
		project = conditions.render(step["project_name"], facts)
		day = add_to_date(getdate(ex.clock()), days=cint(step.get("days_from_now")))
		when = f"{day} {step['at']}" if step.get("at") else _("tomorrow, at this time")
		ex.would("Site visit", _("A site visit to {0}, {1}.").format(project, when))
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
		who = (
			step.get("user") if step["to"] == "user" else _("the next agent of {0}").format(step.get("team"))
		)
		ex.would("Assignment", _("The lead would be assigned to {0}.").format(who or _("the next agent")))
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
		ex.would("Hand off", _("The conversation would go to a person."))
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


def _history(ex) -> list[dict]:
	"""The conversation the model sees: the last messages in words, oldest first, ending with the person's
	latest message. A test panel run has only the simulated message."""
	rows = list(ex.sim.history) if ex.dry else []
	if not ex.dry and ex.conversation:
		found = frappe.get_all(
			conversations.MESSAGE,
			filters={"conversation": ex.conversation, "kind": ["in", ("Text", "Buttons", "List")]},
			fields=["direction", "body"],
			order_by="creation desc, name desc",
			limit=ai_step.HISTORY_MESSAGES,
		)
		rows = [
			{"role": "user" if m.direction == "Inbound" else "assistant", "text": m.body}
			for m in reversed(found)
			if m.body
		]
	latest = (ex.message.get("text") or "").strip()
	if latest and not (rows and rows[-1]["role"] == "user" and rows[-1]["text"].strip() == latest):
		rows.append({"role": "user", "text": latest})
	return rows


@handles("ai")
def _ai(ex, step):
	"""Answer or classify with the company's model, using only the step's instruction and data (SOS-WA-3)."""
	history = _history(ex)
	latest = next((h["text"] for h in reversed(history) if h["role"] == "user"), "")
	decision = ai_step.decide(
		step,
		ex.facts(),
		history,
		flow_version=getattr(ex.run, "flow_version", "") or "",
		latest=latest,
		adapter=ex.sim.model if ex.dry else None,
	)
	ex.extra = dict(decision.log)
	key = step.get("key")
	if decision.kind == "reply":
		held = _speak(ex, step, decision.text)
		if key and not held:
			ex.run.answers = {**ex.run.answers, key: decision.text}
		return held or go(step.get("next"), _("The AI answered."))
	if decision.kind == "label":
		if key:
			ex.run.answers = {**ex.run.answers, key: decision.label}
		route = (step.get("routes") or {}).get(decision.label) or step.get("next")
		return go(route, _("The AI chose {0}.").format(decision.label))
	if decision.kind == "failed" and step.get("on_failure") == "reply":
		held = _speak(ex, step, conditions.render(step["fallback_text"], ex.facts()))
		detail = _("{0} Sent the fixed reply.").format(decision.reason)
		return held or go(step.get("next"), detail)
	# A question the step has no data for, a refused reply, or a failure with no fixed reply: the person is told
	# so in fixed words (when there is a question to answer) and a human takes the conversation.
	if step.get("task") != "classify":
		held = _speak(ex, step, ai_step.safe_reply())
		if held:
			return held
	return _to_human(ex, step, rules.AI, _("{0} Handed to a person.").format(decision.reason))
