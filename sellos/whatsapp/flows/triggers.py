"""Flow triggers (SOS-WA-1): which flows start, and which runs go on, when something happens.

An event is a dict with a `kind` and the `lead` it is about:

* message: {"text", "intent", "reply_id", "reply_kind"}: a customer's WhatsApp message (a keyword, an intent,
  or a tapped button or list row);
* new_lead: {"source"}: a lead was made, from a form, a portal or a message;
* stage_change: {"from_stage", "to_stage"};
* schedule and mandate_expiry: made by `tick`, which the scheduler calls, naming the one flow they are for.

`dispatch` starts a run of the one Published version of each matching flow, for a flow whose kill switch is
off and that is not archived. A Draft is never looked at. `on_inbound` is what the WhatsApp webhook calls for
each customer message: it first lets the person's waiting run take the message as its answer, and only a
message no run was waiting for can start another flow. `tick` resumes runs whose wait is over and starts
the schedule and mandate expiry flows. Every entry point catches what goes wrong and logs it: a flow never
makes the webhook, the scheduler or a lead save fail.
"""

import re

import frappe
from frappe.utils import add_months, add_to_date, get_datetime, getdate, now_datetime

from sellos.whatsapp import conversations
from sellos.whatsapp.flows import rules, runner

FLOW, VERSION, RUN = "Flow", "Flow Version", "Flow Run"
STOP = "stop"
DEFAULT_SCHEDULE_LEADS = 100


def words(text) -> str:
	return " ".join(re.sub(r"[^\w\s]", " ", (text or "").lower()).split())


def intent_key(intent) -> str:
	return words(intent).replace(" ", "_")


def trigger_of(version) -> dict | None:
	graph = frappe.parse_json(frappe.db.get_value(VERSION, version, "graph") or "{}")
	for step in graph.get("steps") or []:
		if step.get("id") == graph.get("start") and step.get("type") == "trigger":
			return step
	return None


def live_flows() -> list[dict]:
	"""The flows that may start a run: one Published version, kill switch off, not archived, and the
	company's kill switch off too (SOS-WA-2)."""
	if rules.company_off():
		return []
	return frappe.get_all(
		FLOW,
		filters={"archived": 0, "kill_switch": 0, "published_version": ["is", "set"]},
		fields=["name", "published_version", "last_scheduled_on"],
		order_by="creation asc, name asc",
	)


def matches(trigger, event) -> bool:
	"""Whether this trigger step fires for this event."""
	kind = trigger["kind"]
	if kind in ("keyword", "intent", "button_reply", "list_reply"):
		if event["kind"] != "message":
			return False
		if kind == "keyword":
			said = words(event.get("text"))
			for keyword in trigger["keywords"]:
				word = words(keyword)
				if word and (
					said == word or (trigger.get("match") == "contains" and f" {word} " in f" {said} ")
				):
					return True
			return False
		if kind == "intent":
			return intent_key(event.get("intent")) in {intent_key(i) for i in trigger["intents"]}
		return event.get("reply_kind") == kind.split("_")[0] and event.get("reply_id") in trigger["reply_ids"]
	if kind == "new_lead":
		return event["kind"] == "new_lead" and (
			not trigger.get("sources") or event.get("source") in trigger["sources"]
		)
	if kind == "stage_change":
		return (
			event["kind"] == "stage_change"
			and event.get("to_stage") in trigger["to_stages"]
			and (not trigger.get("from_stages") or event.get("from_stage") in trigger["from_stages"])
		)
	return event["kind"] == kind  # schedule and mandate_expiry events are made for one flow by tick


def dispatch(event) -> list[str]:
	"""Start every matching flow for the event. Returns the names of the runs started."""
	started = []
	for flow in live_flows():
		if event.get("flow") and event["flow"] != flow.name:
			continue
		trigger = trigger_of(flow.published_version)
		if not trigger or not matches(trigger, event):
			continue
		try:
			run = runner.start(
				flow.published_version,
				event["lead"],
				conversation=event.get("conversation"),
				message=event if event["kind"] == "message" else None,
				trigger_key=event.get("key", ""),
			)
		except Exception:
			frappe.log_error(title=f"Flow {flow.name} could not start")
			continue
		if run:
			started.append(run)
	return started


def dispatch_safe(payload) -> list[str]:
	"""`dispatch` for a background job: it never raises."""
	try:
		return dispatch(payload)
	except Exception:
		frappe.log_error(title="Flow dispatch failed")
		return []


# -- a customer's message -----------------------------------------------------------------------------


def cancel_runs(lead, reason) -> int:
	runs = frappe.get_all(RUN, filters={"lead": lead, "state": ["in", runner.ACTIVE]}, pluck="name")
	for name in runs:
		frappe.db.set_value(
			RUN,
			name,
			{
				"state": "Cancelled",
				"wait_kind": "",
				"wait_until": None,
				"failure_reason": reason,
				"ended_on": now_datetime(),
			},
		)
	return len(runs)


def on_inbound(message, result) -> list[str]:
	"""A customer's message was taken (`conversations.receive` gave `result`). Returns the runs it touched."""
	if not result:
		return []
	try:
		lead, conversation = result["lead"], result["conversation"]
		event = {
			"kind": "message",
			"lead": lead,
			"conversation": conversation,
			"text": message.text or "",
			"intent": intent_key(result.get("intent")),
			"reply_id": (message.raw or {}).get("reply_id", ""),
			"reply_kind": (message.raw or {}).get("reply_kind", ""),
			"automated": bool((message.raw or {}).get("automated")),
		}
		if event["intent"] == STOP:
			# The one STOP rule of the engine (SOS-WA-2): runs end, one confirmation reply, a task for the
			# advisor. It is done even when a person has the conversation.
			cancel_runs(lead, "The person asked to stop.")
			rules.handle_stop(lead, conversation)
			return []
		if frappe.db.get_value(conversations.CONVERSATION, conversation, "state") == "With a human":
			return []  # a person has the conversation: no bot talks over them
		touched, tapped = [], False
		for name in frappe.get_all(
			RUN,
			filters={"lead": lead, "state": "Waiting", "wait_kind": "reply"},
			pluck="name",
			order_by="creation asc",
		):
			state = runner.resume(name, event)
			touched.append(name)
			tapped = tapped or (state == "Completed" and bool(event["reply_id"]))
		if not touched:
			return dispatch(event)
		if tapped:
			# A tap that finished a run (a choice that hands the person on) may start the flow built for that
			# tap. Only a button or list trigger can match: the words of the tap are not offered to the rest.
			touched += dispatch({**event, "text": "", "intent": ""})
		return touched
	except Exception:
		frappe.log_error(title="Flow could not take a message")
		return []


# -- lead events --------------------------------------------------------------------------------------


def lead_saved(doc, method=None) -> None:
	"""Lead after_insert and on_update: a new lead, or a stage that changed. Cheap when no flow is live."""
	if method == "after_insert":
		event = {"kind": "new_lead", "lead": doc.name, "source": doc.get("source") or ""}
	else:
		before = doc.get_doc_before_save()
		if not before or before.stage == doc.stage:
			return
		event = {"kind": "stage_change", "lead": doc.name, "from_stage": before.stage, "to_stage": doc.stage}
	if rules.company_off() or not frappe.db.exists(
		FLOW, {"archived": 0, "kill_switch": 0, "published_version": ["is", "set"]}
	):
		return
	frappe.enqueue(
		"sellos.whatsapp.flows.triggers.dispatch_safe",
		payload=event,
		enqueue_after_commit=True,
		now=bool(frappe.flags.in_test),
	)


# -- the clock ----------------------------------------------------------------------------------------


def schedule_due(trigger, last, now) -> bool:
	"""Whether a schedule trigger is due. `last` is when its flow's schedule last ran."""
	last = get_datetime(last) if last else None
	every = trigger["every"]
	if every == "hour":
		return not last or now >= add_to_date(last, hours=1)
	if every == "week":
		return not last or now >= add_to_date(last, days=7)
	slot = get_datetime(f"{getdate(now)} {trigger.get('at') or '00:00'}:00")
	return now >= slot and (not last or last < slot)


def run_schedules(now=None) -> list[str]:
	now = now or now_datetime()
	started = []
	for flow in live_flows():
		trigger = trigger_of(flow.published_version)
		if (
			not trigger
			or trigger["kind"] != "schedule"
			or not schedule_due(trigger, flow.last_scheduled_on, now)
		):
			continue
		frappe.db.set_value(FLOW, flow.name, "last_scheduled_on", now, update_modified=False)
		filters = {"archived": 0}
		if trigger.get("stages"):
			filters["stage"] = ["in", trigger["stages"]]
		if trigger.get("sources"):
			filters["source"] = ["in", trigger["sources"]]
		leads = frappe.get_all(
			"Lead",
			filters=filters,
			pluck="name",
			order_by="creation asc",
			limit=trigger.get("max_leads") or DEFAULT_SCHEDULE_LEADS,
		)
		for lead in leads:
			run = _safely_start(flow.published_version, lead)
			if run:
				started.append(run)
	return started


def _safely_start(version, lead, trigger_key="") -> str | None:
	try:
		return runner.start(version, lead, trigger_key=trigger_key)
	except Exception:
		frappe.log_error(title="Flow could not start")
		return None


def run_mandate_expiry(now=None) -> list[str]:
	"""Start the mandate expiry flows for every signed mandate that ends within the trigger's days."""
	today = getdate(now or now_datetime())
	started = []
	mandates = None
	for flow in live_flows():
		trigger = trigger_of(flow.published_version)
		if not trigger or trigger["kind"] != "mandate_expiry":
			continue
		if mandates is None:
			mandates = frappe.get_all(
				"Mandate",
				filters={"status": "Signed", "archived": 0},
				fields=["name", "lead", "start_date", "term_months", "end_date"],
			)
		for mandate in mandates:
			if not mandate.end_date and (not mandate.start_date or not mandate.term_months):
				continue
			# SOS-P7-11: a renewal moves the end date, so the stored one counts before the term's.
			expiry = getdate(mandate.end_date or add_months(mandate.start_date, mandate.term_months))
			if today <= expiry <= getdate(add_to_date(today, days=int(trigger["days_before"]))):
				run = _safely_start(flow.published_version, mandate.lead, f"mandate:{mandate.name}")
				if run:
					started.append(run)
	return started


def resume_due(now=None) -> list[str]:
	"""Resume every run whose time wait is over."""
	now = now or now_datetime()
	resumed = []
	for name in frappe.get_all(
		RUN,
		filters={"state": "Waiting", "wait_kind": "time", "wait_until": ["<=", now], "is_test": 0},
		pluck="name",
		order_by="wait_until asc",
		limit=200,
	):
		try:
			runner.resume(name)
			resumed.append(name)
		except Exception:
			frappe.log_error(title="Flow could not resume")
	return resumed


def tick(now=None) -> dict:
	"""What the scheduler calls every few minutes: due waits, due schedules, expiring mandates."""
	return {
		"resumed": resume_due(now),
		"scheduled": run_schedules(now),
		"mandates": run_mandate_expiry(now),
	}
