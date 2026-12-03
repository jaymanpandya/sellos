"""The AI step (SOS-WA-3): answers or classifies using only the company's instruction and data.

`decide` takes a step, the run's facts and the conversation and returns a `Decision` that the runner turns into a
result. It sends the model nothing but the instruction, the allowed data and the conversation (phone numbers in
text are masked), through the adapter of `ai_model`.

The step never invents prices, availability or legal advice:

* A question on a topic of `ai_data.TOPICS` (price, availability, a registration, anything legal) that the step has
  no data for is answered with the fixed safe reply and handed to a human, and the model is not called at all. Legal questions are never answered.
* The model's reply is checked after it comes back. A number that is not in the allowed data, written the same
  way, refuses the reply: the safe reply and a human take over.
* A failed, slow or empty model call, or a label that is not in the list, is the step's fallback path (a fixed
  reply or a human), with the reason logged. It never breaks a run.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

import frappe
from frappe import _

from sellos.whatsapp import ai_data
from sellos.whatsapp.flows import ai_model

HISTORY_MESSAGES = 10

NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
WORDS = re.compile(r"\b(hundred|thousand|million|billion)\b", re.I)
PHONE_LIKE = re.compile(r"\+?\d[\d\s\-()]{8,}\d")

LEAD_FIELD = re.compile(r"^(lead|answer)\.[a-z][a-z0-9_]*$")


def safe_reply() -> str:
	"""The fixed reply for a question the step has no data for. Words only: no company, price or number."""
	return _(
		"I don't have that information to hand. I am passing your question to one of our team, "
		"who will get back to you here."
	)


@dataclass
class Decision:
	kind: str  # reply, label, safe, failed
	text: str = ""
	label: str = ""
	reason: str = ""
	log: dict = field(default_factory=dict)


def mask_numbers(text) -> str:
	"""Hide anything that looks like a phone number, as an Agent's screens do."""
	return PHONE_LIKE.sub(
		lambda m: "[number hidden]" if sum(c.isdigit() for c in m.group()) >= 10 else m.group(),
		str(text or ""),
	)


def topics_in(text) -> list[str]:
	return [name for name, topic in ai_data.TOPICS.items() if topic["asks"].search(text or "")]


def instruction_version(step, flow_version="") -> str:
	"""The version of what the company wrote for this step: the flow version and a short hash of the step's
	instruction, task, labels and data, so the run log shows which wording answered."""
	body = {k: step.get(k) for k in ("task", "instruction", "data", "records", "labels", "routes")}
	digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:8]
	return f"{flow_version or 'draft'}:{digest}"


def gather(step, facts) -> dict:
	"""The allowed data: the named lead and answer fields and the named company records, as name -> text.
	A field with no value is left out. Phone numbers never get here: the lead fields a flow may read have none."""
	data = {}
	for name in step.get("data") or []:
		value = facts.get(name)
		if value not in (None, ""):
			data[name] = mask_numbers(value)
	for ref in step.get("records") or []:
		doctype, name = ref["doctype"], ref["name"]
		allowed = [f for f in ref["fields"] if f in ai_data.RECORD_FIELDS.get(doctype, ())]
		values = frappe.db.get_value(doctype, name, allowed, as_dict=True) if allowed else None
		for fieldname in allowed:
			value = (values or {}).get(fieldname)
			if value not in (None, ""):
				data[f"{doctype}:{name}.{fieldname}"] = str(value)
	return data


def covered(topic, data) -> bool:
	"""Whether the allowed data holds what a question on this topic needs. Legal advice is never covered."""
	pattern = ai_data.TOPICS[topic]["answered_by"]
	return bool(pattern) and any(pattern.search(name) for name in data)


def _decimal(token):
	try:
		return Decimal(token.replace(",", "").rstrip(".")).normalize()
	except InvalidOperation:
		return None


def _numbers_in(data) -> set:
	found = set()
	for value in data.values():
		for token in NUMBER.findall(str(value)):
			number = _decimal(token)
			if number is not None:
				found.add(number)
	return found


def reply_problem(reply, data) -> str:
	"""Why a reply may not be sent, or "". Every number in it must be a number in the allowed data, written the
	same way, and an amount in words must be one the data uses. This is the checker behind "never invents a price"."""
	known = _numbers_in(data)
	for token in NUMBER.findall(reply):
		number = _decimal(token)
		if number is None or number not in known:
			return _("The reply had a number that is not in the data.")
	text = " ".join(str(v).lower() for v in data.values())
	if any(word.lower() not in text for word in WORDS.findall(reply)):
		return _("The reply named an amount that is not in the data.")
	if len(reply) > ai_model.MAX_REPLY_CHARS:
		return _("The reply was too long.")
	return ""


def _label_of(text, labels) -> str:
	cleaned = (text or "").strip().strip("\"'`.").strip().lower()
	return next((label for label in labels if label.lower() == cleaned), "")


def decide(step, facts, history, flow_version="", latest="", adapter=None) -> Decision:
	"""Run one AI step. `history` is [{"role", "text"}], oldest first. `latest` is the person's last message.
	`adapter` is the test panel's fake model (SOS-WA-6): given, the company's own model is never built or called."""
	classify = step.get("task") == "classify"
	data = gather(step, facts)
	log = {
		"ai_instruction_version": instruction_version(step, flow_version),
		"ai_data_fields": ", ".join(data) or "none",
	}
	needed = [] if classify else [t for t in topics_in(latest) if not covered(t, data)]
	if needed:
		reason = _("The question was about {0} and the step has no data for it.").format(", ".join(needed))
		return Decision("safe", reason=reason, log={**log, "ai_outcome": "Safe reply"})
	conversation = [{"role": h["role"], "text": mask_numbers(h["text"])} for h in history]
	request = ai_model.ModelRequest(
		task="classify" if classify else "answer",
		instruction=step["instruction"],
		data=data,
		conversation=conversation,
		labels=list(step.get("labels") or []),
	)
	try:
		reply = ((adapter or ai_model.build_adapter()).complete(request) or "").strip()
	except ai_model.ModelError as error:
		return Decision("failed", reason=str(error), log={**log, "ai_outcome": "Model failed"})
	except Exception:
		frappe.log_error(title="AI step model call failed")
		reason = _("The AI model could not be reached.")
		return Decision("failed", reason=reason, log={**log, "ai_outcome": "Model failed"})
	if not reply:
		return Decision(
			"failed",
			reason=_("The AI model gave an empty answer."),
			log={**log, "ai_outcome": "Model failed"},
		)
	if classify:
		label = _label_of(reply, request.labels)
		if not label:
			reason = _("The AI model did not choose one of the labels.")
			return Decision("failed", reason=reason, log={**log, "ai_outcome": "Model failed"})
		return Decision("label", label=label, log={**log, "ai_label": label, "ai_outcome": "Classified"})
	if reply.strip(".!").upper() == ai_model.HANDOFF_WORD:
		reason = _("The model had no answer from the data.")
		return Decision("safe", reason=reason, log={**log, "ai_outcome": "Safe reply"})
	problem = reply_problem(reply, data)
	if problem:
		return Decision("safe", reason=problem, log={**log, "ai_outcome": "Reply refused"})
	return Decision("reply", text=reply, log={**log, "ai_outcome": "Answered"})
