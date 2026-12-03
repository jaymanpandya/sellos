"""The flow test panel's driver (SOS-WA-6): a pretend conversation run through the real engine.

`simulate` takes a graph (a Draft or a Published one) and what the customer does, in order, and runs the
engine's own dry run mode over it (`runner.Execution(dry=True)`, the same `advance`, steps and rules as a real
run, reading the simulated conversation of `simulation.Simulation`). It sends nothing, writes no lead, task,
site visit, follow up, consent record or message, and never reaches Meta or a model (the AI step gets a fake
one). The whole conversation is replayed on every call, so the same events always give the same answer.

What the customer can do (`events`, each a dict):

* `{"kind": "text", "text": "..."}`: types a message. A whole message of STOP (or START) is taken as a STOP
  (or START) by the engine's own classifier, `conversations.classify`.
* `{"kind": "button", "id": "...", "title": "..."}` and `{"kind": "list", ...}`: taps a button or a list row.
* `{"kind": "image", "text": "caption"}`: sends an image, which is a message with no words.
* `{"kind": "stop"}` and `{"kind": "start"}`: the same as typing STOP or START.
* `{"kind": "time", "minutes" | "hours" | "days": n}` or `{"kind": "time", "skip_wait": true}`: time passes,
  which can end a wait or close Meta's 24 hour window.

A STOP does what the engine does (SOS-WA-2): the run ends, the one confirmation reply goes, the advisor gets a
task, and nothing is sent unprompted from then on. The panel only shows these; no consent record or task is
written. A consent status is a warning and never blocks (decision 7).
"""

import frappe
from frappe import _
from frappe.utils import add_to_date, get_datetime, now_datetime

from sellos.crm import consent
from sellos.whatsapp import conversations
from sellos.whatsapp.flows import rules, runner, simulation, steps, triggers

MAX_EVENTS = 200
MAX_TIME_DAYS = 30
EVENT_KINDS = ("text", "button", "list", "image", "stop", "start", "time")


def _refuse(message):
	frappe.throw(message, frappe.ValidationError)


def _message(event) -> dict:
	"""What the engine's steps read of one customer event: the same keys `triggers.on_inbound` builds."""
	if isinstance(event, str):
		event = {"kind": "text", "text": event}
	if not isinstance(event, dict) or event.get("kind", "text") not in EVENT_KINDS:
		_refuse(_("That is not something a customer can do in the test panel."))
	kind = event.get("kind", "text")
	text = str(event.get("text") or "")[: conversations.MAX_TEXT]
	if kind == "stop":
		text = "STOP"
	elif kind == "start":
		text = "START"
	message = {"text": text, "reply_id": "", "reply_kind": "", "automated": bool(event.get("automated"))}
	if kind in ("button", "list"):
		message.update(
			text=str(event.get("title") or event.get("text") or "")[: conversations.MAX_TEXT],
			reply_id=str(event.get("id") or "")[:200],
			reply_kind=kind,
		)
	if kind == "image":
		message["media"] = "image"
	message["input"] = kind
	message["intent"] = triggers.intent_key(conversations.classify(message["text"]))
	return message


def _trigger_of(graph) -> dict:
	return next(s for s in graph["steps"] if s["id"] == graph["start"])


def _begin(ex, trigger) -> None:
	"""Start a run: the trigger fires, and the steps run until the run waits or ends."""
	ex.run = runner.Memory(current_step=trigger.get("next") or "")
	ex.event(trigger, "Done", _("Started by a {0} trigger.").format(trigger.get("kind")))
	if not runner._bot_guard(ex):
		runner.advance(ex)


def _active(ex) -> bool:
	return ex.run.state in runner.ACTIVE


def _stop(ex) -> None:
	"""A WhatsApp STOP, as `triggers.on_inbound` takes it: the runs end, one confirmation reply, a task for
	the advisor, and nothing unprompted from then on. Shown, never written."""
	sim, run = ex.sim, ex.run
	sim.stopped, sim.consent = True, consent.OPTED_OUT
	ex.sample["consent_status"] = consent.OPTED_OUT
	if _active(ex):
		step = ex.steps.get(run.current_step) or {"id": run.current_step or "?", "type": "?"}
		reason = _("The person asked to stop.")
		ex.event(step, "Stopped", reason, rules.STOP)
		run.state, run.wait_kind, run.wait_until, run.failure_reason = "Cancelled", "", None, reason
	ex.would(
		"Consent record",
		_("Opted out, from a WhatsApp STOP. The message would be kept as the evidence."),
	)
	sim.deliver(ex, text=rules.stop_confirmation())
	title, notes = rules.stop_task_texts()
	ex.would("Task", _("{0} {1} For the lead's advisor, due {2}.").format(title, notes, str(sim.now)[:10]))
	ex.would(
		"Suppression",
		_(
			"Nothing is sent to this person unprompted from now on: not by a flow, a campaign or a partner "
			"digest. They can still write to us and get replies."
		),
	)


def _start_again(ex) -> None:
	sim = ex.sim
	sim.stopped, sim.consent = False, consent.CONSENTED
	ex.sample["consent_status"] = consent.CONSENTED
	ex.would("Consent record", _("Consented, from a WhatsApp START. Messages to this person may go again."))


def _customer(ex, message, trigger) -> None:
	"""One thing the customer typed or tapped, taken the way the webhook takes it."""
	sim, run = ex.sim, ex.run
	sim.last_inbound = sim.now
	words = message["text"].strip()
	sim.transcript.append({"from": "customer", "kind": message["input"], "text": words})
	if words:
		sim.history.append({"role": "user", "text": words})
	if message["intent"] == triggers.STOP:
		ex.message = message
		return _stop(ex)
	if message["intent"] == triggers.intent_key(conversations.OPT_IN):
		_start_again(ex)
	ex.message = message
	if run.state == "Waiting" and run.wait_kind == "reply":
		if runner._bot_guard(ex):
			return None
		return runner._carry_on(ex, ex.steps[run.current_step])
	if not _active(ex) and triggers.matches(trigger, {"kind": "message", **message}):
		return _begin(ex, trigger)
	return sim.transcript.append(
		{
			"from": "system",
			"kind": "note",
			"text": _("The flow was not waiting for a message, so it did nothing."),
		}
	)


def _time(ex, event) -> None:
	"""Time passes. A wait that is now over ends, and Meta's window may close."""
	sim, run = ex.sim, ex.run
	waiting = run.state == "Waiting" and run.wait_kind == "time" and run.wait_until
	if event.get("skip_wait"):
		if waiting and get_datetime(run.wait_until) > sim.now:
			sim.now = get_datetime(run.wait_until)
	else:
		total = {
			unit: min(max(int(event.get(unit) or 0), 0), MAX_TIME_DAYS * 24 * 60)
			for unit in ("minutes", "hours", "days")
		}
		if not any(total.values()):
			_refuse(_("Say how much time passes."))
		sim.now = add_to_date(sim.now, **total)
	sim.transcript.append(
		{"from": "system", "kind": "time", "text": _("Time passed. It is now {0}.").format(str(sim.now)[:16])}
	)
	ex.message = {}
	if waiting and get_datetime(run.wait_until) <= sim.now:
		runner._carry_on(ex, ex.steps[run.current_step])


def _lead_options(lead) -> dict:
	allowed = {"name", *steps.LEAD_READABLE}
	return {k: v for k, v in (lead or {}).items() if k in allowed and v not in (None, "")}


def simulate(
	graph,
	events=None,
	*,
	lead=None,
	model=None,
	window="inside",
	consent_status=None,
	stopped=False,
	now=None,
) -> dict:
	"""Run `graph` against the customer's `events`. `window` is "inside" (the person wrote an hour ago) or
	"outside" (thirty hours ago): where the 24 hour window stands when the flow starts. Returns the
	transcript, the steps taken, the answers, the records that would be made and the final state."""
	events = list(events or [])
	if len(events) > MAX_EVENTS:
		_refuse(_("A test conversation is at most {0} steps long.").format(MAX_EVENTS))
	if window not in simulation.WINDOW_AGO_MINUTES:
		_refuse(_("The window is inside or outside."))
	graph = steps.check_graph(graph)
	sample = _lead_options(lead)
	status = consent_status or sample.get("consent_status") or consent.UNKNOWN
	if status not in consent.STATUSES:
		_refuse(_("{0} is not a consent status.").format(status))
	sample["consent_status"] = status
	sim = simulation.Simulation.at(now, window, lead=sample, consent=status, stopped=bool(stopped))
	if model:
		sim.model = model
	started_at = sim.now
	trigger = _trigger_of(graph)
	ex = runner.Execution(runner.Memory(), graph, dry=True, sample=sample, sim=sim)
	messages = [(event, _message(event)) for event in events]  # every event is checked before any runs
	_begin(ex, trigger)
	for event, message in messages:
		if message["input"] == "time":
			_time(ex, event)
		else:
			_customer(ex, message, trigger)
	return {**_result(ex, trigger), "started_at": str(started_at)}


def _result(ex, trigger) -> dict:
	run, sim = ex.run, ex.sim
	path = list(dict.fromkeys(row["step"] for row in ex.log))
	warnings = []
	if sim.consent != consent.CONSENTED:
		warnings.append(
			_("This lead's consent status is {0}. That is a warning only: nothing is blocked.").format(
				_(sim.consent)
			)
		)
	return {
		"state": run.state,
		"failure_reason": run.failure_reason,
		"answers": {k: v for k, v in run.answers.items() if not k.startswith("_")},
		"events": ex.log,
		"sent": ex.sent,
		"records": sim.records,
		"transcript": sim.transcript,
		"current_step": ex.log[-1]["step"] if ex.log else trigger["id"],
		"path": path,
		"waiting_for": run.wait_kind if run.state == "Waiting" else "",
		"wait_until": str(run.wait_until)[:16] if run.state == "Waiting" and run.wait_until else "",
		"now": str(sim.now),
		"window_open": sim.window_open(),
		"consent_status": sim.consent,
		"stopped": sim.stopped,
		"lead": {k: v for k, v in ex.sample.items()},
		"warnings": warnings,
	}


def keep_test_run(flow, version, result, test_run=None) -> str:
	"""Keep a panel run in the run log, marked Test (SOS-WA-6). It is a Flow Run with no lead and no
	conversation, and `list_flow_runs` lists it apart from real ones. This is the one thing the panel
	stores. `test_run` carries on one already kept: the replayed events are the same up to where it was, so
	only the new ones are added, and nothing is rewritten or deleted."""
	if test_run:
		values = frappe.db.get_value("Flow Run", test_run, ["flow", "is_test"], as_dict=True)
		if not values or not values.is_test or values.flow != flow:
			_refuse(_("That is not a test run of this flow."))
		doc = frappe.get_doc("Flow Run", test_run)
	else:
		doc = frappe.get_doc(
			{
				"doctype": "Flow Run",
				"flow": flow,
				"flow_version": version,
				"is_test": 1,
				"started_on": now_datetime(),
			}
		)
	finished = result["state"] not in runner.ACTIVE
	doc.update(
		{
			"state": result["state"],
			"current_step": result["current_step"],
			"wait_kind": result["waiting_for"],
			"answers": result["answers"],
			"failure_reason": result["failure_reason"],
			"ended_on": now_datetime() if finished else None,
		}
	)
	doc.flags.ignore_permissions = True
	doc.save() if test_run else doc.insert()
	kept = frappe.db.count("Flow Run Event", {"run": doc.name})
	for row in result["events"][kept:]:
		frappe.get_doc(
			{"doctype": "Flow Run Event", "run": doc.name, "taken_on": now_datetime(), **row}
		).insert(ignore_permissions=True)
	return doc.name
