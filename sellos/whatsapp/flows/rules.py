"""The rules the flow engine enforces for every flow (SOS-WA-2).

The rules live here, in the one send path, and not in any flow. A flow is stored data that a Company Admin
edits in the builder, so nothing a flow says can turn a rule off:

* **STOP.** After a WhatsApp STOP nothing is sent unprompted to that person, whatever "Consent enforcement"
  says. The rule is `conversations.whatsapp_stopped` (SOS-P6-11); this module only asks it. A reply to the
  person's own message is not unprompted and still goes. `handle_stop` sends the one confirmation and makes
  the advisor's task.
* **Meta's 24 hour window.** Free text, images, documents, locations and questions go only within 24 hours
  of the person's last inbound message, computed from the stored messages. Outside it a step takes its
  template fallback, or waits for the next inbound message. `window_problems` is the same rule as a static
  check of a graph, for the builder (SOS-WA-5), using the same 24 hour limit, so the two agree.
* **Calling hours and do not call.** A step that makes a call task or schedules a call is moved into the
  company's calling hours (SOS-P2-10). A consent status, Registered DND and Opted out included, is a warning
  on the step and never blocks a call (decision 7, 10 November 2026).
* **Rate limits and loops.** Messages per number per minute and per day, messages per run, visits per step
  and a bot answering a bot, all configurable per company with safe defaults.
* **Kill switches.** Per flow (on the Flow) and per company (SellOS Settings). Off starts nothing, and a run
  ends at its next step with the reason logged.

Every refusal is written to the Flow Run Event of the step, with its `rule`, so the run log explains it.
"""

import re
from dataclasses import dataclass
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, get_datetime, now_datetime

from sellos.crm import consent
from sellos.telephony import hours
from sellos.whatsapp import conversations
from sellos.whatsapp.flows.steps import references

SETTINGS = "SellOS Settings"
MESSAGE = "WhatsApp Message"
WINDOW_MINUTES = conversations.SESSION_HOURS * 60

# The safe defaults, used when a company has set nothing.
DEFAULT_LIMITS = {"per_minute": 10, "per_day": 100, "run_messages": 30, "step_visits": 20}
LIMIT_FIELDS = {
	"per_minute": "flow_per_minute",
	"per_day": "flow_per_day",
	"run_messages": "flow_max_run_messages",
	"step_visits": "flow_max_step_visits",
}
# Rules, as written to the `rule` of a Flow Run Event.
STOP, WINDOW, RATE, LOOP = "stop", "window", "rate", "loop"
AI = "ai"  # the AI step handed the conversation to a person (SOS-WA-3)
CALLING_HOURS, DO_NOT_CALL, KILL = "calling_hours", "do_not_call", "kill_switch"
# A bot's echo of our own words is at least this long, so a person's "yes" is never taken for one.
ECHO_MIN_CHARS = 12
ECHO_MINUTES = 10
# How long a send waits when a rate limit holds it back.
RATE_WAIT_MINUTES = {"minute": 1, "day": 60}

# What a step sends in free form, inside the window only.
FREE_STEPS = ("send_message", "ask")
INBOUND_TRIGGERS = ("keyword", "intent", "button_reply", "list_reply")


def now():
	"""The clock of every rule. A test replaces it."""
	return now_datetime()


# -- the company's settings -----------------------------------------------------------------------------


def limits() -> dict:
	"""The company's limits, each falling back to its safe default when empty or not above zero."""
	row = frappe.db.get_singles_dict(SETTINGS) or {}
	return {key: cint(row.get(field)) or DEFAULT_LIMITS[key] for key, field in LIMIT_FIELDS.items()}


def save_limits(**values) -> dict:
	"""Set the company's limits. A value must be a whole number from 1 to 100000."""
	doc = frappe.get_doc(SETTINGS)
	for key, value in values.items():
		if key not in LIMIT_FIELDS:
			frappe.throw(_("{0} is not a limit a company can set.").format(key), frappe.ValidationError)
		if value is None:
			continue
		if isinstance(value, bool) or cint(value) != value or not 1 <= cint(value) <= 100000:
			frappe.throw(_("A limit is a whole number from 1 to 100000."), frappe.ValidationError)
		doc.set(LIMIT_FIELDS[key], cint(value))
	doc.flags.ignore_permissions = True
	doc.save(ignore_version=False)  # a change to a limit is always logged
	return limits()


def company_off() -> bool:
	return bool(cint(frappe.db.get_single_value(SETTINGS, "flows_off")))


def set_company_kill_switch(on) -> dict:
	"""Switch every WhatsApp flow of the company off or on. Saved as a document save with its version kept,
	so the change is audited, and the user and the time are stored on the settings too."""
	on = bool(cint(on))
	doc = frappe.get_doc(SETTINGS)
	if bool(doc.flows_off) != on:
		doc.flows_off = 1 if on else 0
		doc.flows_off_by = frappe.session.user if on else None
		doc.flows_off_on = now_datetime() if on else None
		doc.flags.ignore_permissions = True
		doc.save(ignore_version=False)
	return {"flows_off": int(on), "flows_off_by": doc.flows_off_by, "flows_off_on": doc.flows_off_on}


def kill_reason(flow) -> str:
	"""Why this flow may not run now: its own kill switch or the company's. Empty when it may."""
	if company_off():
		who = frappe.db.get_single_value(SETTINGS, "flows_off_by")
		when = frappe.db.get_single_value(SETTINGS, "flows_off_on")
		return _("All WhatsApp flows were switched off by {0} on {1}.").format(
			(frappe.utils.get_fullname(who) if who else "") or _("a Company Admin"), str(when or "")[:16]
		)
	values = frappe.db.get_value(
		"Flow",
		flow,
		["kill_switch", "kill_switch_by", "kill_switch_on", "modified_by", "modified"],
		as_dict=True,
	)
	if values and values.kill_switch:
		return _("This flow was switched off by {0} on {1}.").format(
			frappe.utils.get_fullname(values.kill_switch_by or values.modified_by) or _("a Company Admin"),
			str(values.kill_switch_on or values.modified)[:16],
		)
	return ""


# -- verdicts on a send -----------------------------------------------------------------------------------


@dataclass
class Verdict:
	"""What the rules say about one send. `action` is send, end, handoff, fallback, wait_reply or wait_time."""

	action: str = "send"
	rule: str = ""
	detail: str = ""
	until: object = None


def last_inbound(conversation):
	"""When the person last wrote to us, from the stored messages. None when they never have."""
	rows = frappe.get_all(
		MESSAGE,
		filters={"conversation": conversation, "direction": "Inbound"},
		fields=["sent_on"],
		order_by="sent_on desc",
		limit=1,
	)
	return rows[0].sent_on if rows else None


def window_open(conversation, on=None) -> bool:
	"""True when the person wrote within the last 24 hours, so free form messages may be sent."""
	last = last_inbound(conversation)
	if not last:
		return False
	return get_datetime(last) >= add_to_date(get_datetime(on or now()), minutes=-WINDOW_MINUTES)


def sends_in(conversation, minutes, on) -> int:
	"""Messages we sent to the conversation in the last `minutes`, failed ones included: they were tried."""
	since = add_to_date(get_datetime(on), minutes=-minutes)
	return frappe.db.count(
		MESSAGE, {"conversation": conversation, "direction": "Outbound", "sent_on": [">", since]}
	)


def judge(ex, step, *, free) -> Verdict:
	"""The one decision before a flow sends. `free` is a message that needs the 24 hour window. In the test
	panel (SOS-WA-6) the same decision reads the simulated conversation (`ex.sim`) instead of the stored one,
	so the panel shows what a customer would get."""
	lead, answers, sim = ex.lead, ex.run.answers, ex.sim
	at = sim.now if sim else now()
	stopped = sim.stopped if sim else conversations.whatsapp_stopped(lead)
	if not ex.message and stopped:
		return Verdict(
			"end",
			STOP,
			_("This person sent STOP, so nothing is sent unprompted. The run was ended."),
		)
	limit = limits()
	if cint(answers.get("_sent")) >= limit["run_messages"]:
		return Verdict(
			"handoff",
			LOOP,
			_("This run has already sent {0} messages, so it was stopped and handed to a person.").format(
				limit["run_messages"]
			),
		)
	conversation = None if sim else (ex.conversation or conversations.conversation_for(lead))
	if sim:
		window, sent_in = sim.window_open(), sim.sends_in
	else:
		window = window_open(conversation, at)

		def sent_in(minutes):
			return sends_in(conversation, minutes, at)

	if free and not window:
		return Verdict(
			"fallback",
			WINDOW,
			_("The person has not written in the last 24 hours, so free text cannot be sent."),
		)
	if sent_in(1) >= limit["per_minute"]:
		return Verdict(
			"wait_time",
			RATE,
			_("Already {0} messages in the last minute to this number: waiting before the next.").format(
				limit["per_minute"]
			),
			add_to_date(at, minutes=RATE_WAIT_MINUTES["minute"]),
		)
	if sent_in(24 * 60) >= limit["per_day"]:
		return Verdict(
			"wait_time",
			RATE,
			_("Already {0} messages in the last 24 hours to this number: waiting before the next.").format(
				limit["per_day"]
			),
			add_to_date(at, minutes=RATE_WAIT_MINUTES["day"]),
		)
	return Verdict()


def judge_fallback(ex) -> Verdict:
	"""The same decision for the template that stands in for a refused free message (no window needed)."""
	return judge(ex, {}, free=False)


# -- a bot answering a bot ------------------------------------------------------------------------------


def _words(text) -> str:
	return " ".join(re.sub(r"[^\w\s]", " ", (text or "").lower()).split())


def inbound_is_bot(conversation, message, sim=None) -> bool:
	"""True when the message just taken looks like another bot: the provider marked it automated, or it
	repeats, word for word, a message we sent in the last few minutes. A flow never answers either. `sim` is
	the test panel's simulated conversation (SOS-WA-6), read in place of the stored messages."""
	if not message:
		return False
	if message.get("automated"):
		return True
	text = _words(message.get("text"))
	if len(text) < ECHO_MIN_CHARS or not (conversation or sim):
		return False
	if sim:
		since = add_to_date(sim.now, minutes=-ECHO_MINUTES)
		ours = [body for when, body in sim.sent_words if when > since]
	else:
		since = add_to_date(now(), minutes=-ECHO_MINUTES)
		ours = frappe.get_all(
			MESSAGE,
			filters={"conversation": conversation, "direction": "Outbound", "sent_on": [">", since]},
			pluck="body",
		)
	return any(_words(body) == text for body in ours)


# -- a person asks for a person (SOS-P6-16) ----------------------------------------------------------------

HUMAN_REQUEST = re.compile(
	r"\b(human|real person|(talk|speak|chat)\s+(to|with)\s+(a\s+|an\s+|the\s+)?(person|someone|human|advisor|agent|executive|manager)|call\s+me)\b"
)


def asks_for_human(text) -> bool:
	"""Whether the person's words ask for a person to take over: a rule of the engine, so every flow's question
	can hand over the same way (a step opts in with `on_no_answer: handoff`)."""
	return bool(HUMAN_REQUEST.search(" ".join(re.sub(r"[^\w\s]", " ", (text or "").lower()).split())))


# -- STOP ---------------------------------------------------------------------------------------------


def stop_confirmation() -> str:
	"""The one reply to a STOP. The test panel shows these same words (SOS-WA-6)."""
	return _(
		"We have stopped our messages. You can still write to us any time and we will reply. "
		"Send START to hear from us again."
	)


def stop_task_texts() -> tuple[str, str]:
	"""The advisor's task after a STOP: its title and its notes."""
	return (
		_("This person sent STOP on WhatsApp. Do not message them unprompted."),
		_("They can still write to us and get replies. A START from them ends this."),
	)


def handle_stop(lead, conversation) -> dict:
	"""A WhatsApp STOP was recorded (as Opted out, with its evidence, by `conversations.receive`). Send the
	one confirmation, which answers the person's own message, and make the advisor a task. Returns what it
	did. Called once for each STOP message the webhook takes: a replay is never taken twice."""
	try:
		sent = conversations.send(
			lead,
			text=stop_confirmation(),
			system=True,
			reply=True,
		)
	except frappe.ValidationError:  # no number connected: the task below still tells the advisor
		sent = {"sent": False}
	advisor = frappe.db.get_value("Lead", lead, "assigned_to")
	title, notes = stop_task_texts()
	task = frappe.get_doc(
		{
			"doctype": "Lead Task",
			"lead": lead,
			"title": title,
			"due_date": now_datetime().date(),
			"status": "Open",
			"assigned_to": advisor,
			"notes": notes,
		}
	).insert(ignore_permissions=True)
	return {"confirmation": bool(sent["sent"]), "task": task.name, "advisor": advisor}


# -- calling hours and do not call ------------------------------------------------------------------------


def next_opening(moment, rule=None):
	"""The first moment at or after `moment` that is inside the calling hours (India time)."""
	rule = rule or hours.get_rule()
	base = hours._to_ist(moment)
	if hours.is_within(base, rule):
		return moment
	start = hours.get_time(rule["start"])
	for offset in range(0, 9):
		day = (base + timedelta(days=offset)).replace(
			hour=start.hour, minute=start.minute, second=0, microsecond=0
		)
		if hours.DAYS[day.weekday()] in rule["days"] and day >= base:
			return day.replace(tzinfo=None) if moment.tzinfo is None else day
	return moment


def call_slot(lead, due, status=None) -> tuple[object, list[tuple[str, str]]]:
	"""Where a call task or a scheduled call may fall. Returns the moment, moved to the next opening of the
	company's calling hours when `due` is outside them, and the notes for the run log as (rule, words).
	A do not call or opted out status is a note, never a refusal (decision 7). `status` is the test panel's
	simulated consent status (SOS-WA-6); otherwise it is computed from the lead."""
	notes = []
	rule = hours.get_rule()
	due = get_datetime(due)
	if not hours.is_within(due, rule):
		moved = next_opening(due, rule)
		notes.append(
			(
				CALLING_HOURS,
				_("Outside the calling hours ({0}): the call was set for {1}.").format(
					hours.hours_text(rule), str(moved)[:16]
				),
			)
		)
		due = moved
	status = status or consent.compute_status(lead)
	if status in (consent.OPTED_OUT, consent.REGISTERED_DND):
		notes.append(
			(
				DO_NOT_CALL,
				_("This lead is {0}. That is a warning only: the call task was still made.").format(
					_(status)
				),
			)
		)
	return due, notes


# -- the static checker -----------------------------------------------------------------------------------


def _minutes(step) -> int:
	return cint(step.get("minutes")) + 60 * cint(step.get("hours")) + 24 * 60 * cint(step.get("days"))


def _worst_elapsed(graph) -> dict[str, int]:
	"""For each step, the longest time in minutes that can have passed since the person last wrote to us
	when the run gets there, capped at the window. A trigger that starts from a message is 0, the others are
	already past the window. A question or a wait for a reply resets it; a wait for a time adds to it."""
	by_id = {s["id"]: s for s in graph["steps"]}
	trigger = by_id[graph["start"]]
	start = 0 if trigger.get("kind") in INBOUND_TRIGGERS else WINDOW_MINUTES
	worst, queue = {}, [(trigger["id"], start)]
	while queue:
		step_id, elapsed = queue.pop()
		if step_id in worst and worst[step_id] >= elapsed:
			continue
		worst[step_id] = elapsed
		step = by_id[step_id]
		after = elapsed
		if step["type"] == "ask" or (step["type"] == "wait" and step.get("for") == "reply"):
			after = 0
		elif step["type"] == "wait":
			after = min(elapsed + _minutes(step), WINDOW_MINUTES)
		for ref in references(step):
			queue.append((ref, after))
	return worst


def window_problems(graph) -> list[dict]:
	"""The steps of a graph that would break Meta's 24 hour rule: free form messages that can be reached
	more than 24 hours after the person last wrote, and that have no template to fall back on. The engine
	refuses exactly these. Returns [{"step", "type", "reason"}], in the order of the steps."""
	graph = frappe.parse_json(graph) if isinstance(graph, str) else graph
	worst = _worst_elapsed(graph)
	problems = []
	for step in graph["steps"]:
		if step["type"] not in FREE_STEPS or step.get("fallback_template"):
			continue
		if worst.get(step["id"], 0) >= WINDOW_MINUTES:
			problems.append(
				{
					"step": step["id"],
					"type": step["type"],
					"reason": _(
						"Step {0} can send free text more than 24 hours after the person last wrote. "
						"Give it a template to fall back on, or send an approved template."
					).format(step["id"]),
				}
			)
	return problems
