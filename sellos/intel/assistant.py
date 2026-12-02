"""The agent assistant (SOS-P3-10): market questions in plain language, answered only through query tools.

The rules, in the order the code applies them:

1. **Only through tools.** The model is given the tools of `sellos.intel.assistant_tools` and a system prompt that
   says to answer only from their results. A model that answers without having called a tool is overruled.
2. **Every answer cites records.** The records behind the answer are those the tools returned, in the order found,
   without repeats. The text is the model's wording; the citations are never the model's.
3. **No guess.** When no tool read any figure (an unknown building, no data), the answer is a fixed refusal built
   from what the tool said. The model's text is dropped, so a figure it made up never reaches the screen.
4. **Roles.** The model is offered only the tools the user's role has. Party names come from one tool, for a Company
   Admin, through SOS-P3-12's logged method, and the logged answer of such a question is withheld.
5. **Logged.** Every question is written to Assistant Question with the tools run and the records cited, also when
   it is refused or the model fails.
6. **The data licence.** When the data licence switch is Off, the assistant is not available (SOS-P4-07).

The model is `assistant_model.build_model()` unless a caller (a test) hands one in.
"""

import json

import frappe
from frappe import _
from frappe.utils import now_datetime

from sellos.access.registry import sellos_api
from sellos.access.roles import AGENT, COMPANY_ADMIN, SALES_MANAGER
from sellos.intel import assistant_model, assistant_tools, attached

LOG = "Assistant Question"
MAX_QUESTION = 500
MAX_STEPS = 6
WITHHELD = "Withheld from the log: the answer names parties."

SYSTEM = (
	"You are the market assistant of a real estate agent in India. Answer only from the results of your tools; "
	"never from memory. Call find_building first when a building is named. If a tool finds nothing, say so "
	"plainly and do not give figures. Never estimate or guess a figure. Quote figures exactly as the tools give "
	"them, in rupees and square feet. Keep the answer short."
)
NO_TOOL = "I can only answer from your company's market records, and I found none for that question."
NOT_FOUND = "I could not find records to answer that, so I will not guess."


def _clean_question(question) -> str:
	text = " ".join(str(question or "").split())
	if not text:
		frappe.throw(_("Type a question."), frappe.ValidationError)
	if len(text) > MAX_QUESTION:
		frappe.throw(
			_("Keep the question under {0} characters.").format(MAX_QUESTION), frappe.ValidationError
		)
	return text


def _blocks(step) -> list:
	blocks = [{"type": "text", "text": step["text"]}] if step["text"] else []
	return blocks + [
		{"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["input"]}
		for c in step["tool_calls"]
	]


def _add_records(cited, records):
	for record in records:
		cited.setdefault((record["doctype"], record["name"]), record)


def converse(question, model, roles=None) -> dict:
	"""Run the conversation. Returns `answer`, `refused`, `reason`, `records`, `tools` and `names_shown`."""
	roles = roles if roles is not None else frappe.get_roles()
	tools = assistant_tools.tools_for(roles)
	messages = [{"role": "user", "content": question}]
	used, cited, refusals, final = [], {}, [], ""
	for _step in range(MAX_STEPS):
		step = model.step(SYSTEM, messages, tools)
		if not step["tool_calls"]:
			final = step["text"].strip()
			break
		messages.append({"role": "assistant", "content": _blocks(step)})
		results = []
		for call in step["tool_calls"]:
			result = assistant_tools.run(call["name"], call["input"])
			used.append({"tool": call["name"], "input": call["input"], "found": result.get("found", 0)})
			_add_records(cited, result.get("records", []))
			if result.get("refusal"):
				refusals.append(result["refusal"])
			results.append(
				{
					"type": "tool_result",
					"tool_use_id": call["id"],
					"content": json.dumps({k: v for k, v in result.items() if k != "records"}, default=str),
				}
			)
		messages.append({"role": "user", "content": results})
	out = {
		"tools": used,
		"records": list(cited.values()),
		"names_shown": any(u["tool"] == "party_names" and u["found"] for u in used),
	}
	# Finding a building is not an answer: figures need a tool that read them.
	has_data = any(u["found"] and u["tool"] != "find_building" for u in used)
	if not used:
		return {**out, "answer": _(NO_TOOL), "refused": 1, "reason": "No tool was used", "records": []}
	if not has_data or not final:
		return {
			**out,
			"answer": " ".join(dict.fromkeys(refusals)) or _(NOT_FOUND),
			"refused": 1,
			"reason": "No records found",
		}
	return {**out, "answer": final, "refused": 0, "reason": ""}


def _log(question, result, model_label):
	answer = WITHHELD if result.get("names_shown") else result["answer"]
	frappe.get_doc(
		{
			"doctype": LOG,
			"asked_by": frappe.session.user,
			"asked_on": now_datetime(),
			"question": question,
			"answer": answer,
			"refused": result["refused"],
			"refusal_reason": result.get("reason", ""),
			"tools_used": json.dumps(result.get("tools", []), default=str),
			"records": json.dumps(
				[{k: r[k] for k in ("doctype", "name")} for r in result.get("records", [])]
			),
			"model": model_label,
		}
	).insert(ignore_permissions=True)


def ask(question, model=None) -> dict:
	"""The answer to one question for the signed in user, logged. `model` is for tests."""
	question = _clean_question(question)
	attached.require_licence()
	try:
		model = model or assistant_model.build_model()
		result = converse(question, model)
		label = model.name
	except assistant_model.ModelError as error:
		label = "none"
		result = {
			"answer": str(error),
			"refused": 1,
			"reason": "The model is not available",
			"records": [],
			"tools": [],
		}
	_log(question, result, label)
	return {k: result[k] for k in ("answer", "refused", "records")}


@sellos_api(COMPANY_ADMIN, SALES_MANAGER, AGENT, methods=["POST"])
def ask_assistant(question):
	"""Ask a market question in plain language. The answer is built from query tools only and lists the records
	behind it; with no records it is a refusal. Every question is logged (SOS-P3-10)."""
	return ask(question)
