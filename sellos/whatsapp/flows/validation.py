"""Validating a flow before it goes live (SOS-WA-5).

`validate(graph)` reads a saved graph and returns what is wrong with it, each problem on the step it belongs
to with a plain fix. It lives on the server so the same rules apply to a flow built by an API call, and the
canvas only displays the result. It runs on every save of a draft, on `validate_flow`, and before publish.

* **Errors** stop a publish: a dead end, a missing branch, an unreachable step, a cycle with no wait, a
  question whose answer goes nowhere, a template with an unfilled variable.
* **Warnings** may be published past; the reasons are kept on the version and shown in the run log. The 24
  hour rule is one: it is `rules.window_problems`, the checker the engine itself uses, so the warning and the
  engine agree.
* **Notes** are read only: the rules that apply to a flow that sends or calls unprompted, so nobody thinks
  they are optional.

A problem is `{"step", "severity", "kind", "text", "fix"}`. A graph that is not even well formed (a schema
problem) is reported as errors with no step; saving it is refused before this runs.
"""

import re

import frappe
from frappe import _

from sellos.whatsapp.flows import rules, steps

ERROR, WARNING = "error", "warning"
# A step that stops the run until the person writes or the time comes, so a loop through it is safe.
PAUSING = ("ask", "wait")
TEMPLATE = "WhatsApp Template"
VARIABLE = re.compile(r"{{\s*(\d+)\s*}}")


def _problem(step, severity, kind, text, fix) -> dict:
	return {"step": step, "severity": severity, "kind": kind, "text": text, "fix": fix}


def _by_id(graph) -> dict:
	return {s["id"]: s for s in graph["steps"]}


def _name(step) -> str:
	return step.get("label") or steps.STEP_TYPES[step["type"]]["label"]


def _exits(step) -> dict:
	"""The ways out of a step: handle -> target or None (no path). Mirrors the builder's handles."""
	out = {}
	for n, branch in enumerate(step.get("branches") or []):
		out[f"branch:{n + 1}"] = branch.get("next")
	if step["type"] == "branch":
		out["else"] = step.get("else")
	if step["type"] == "ask" and step.get("input") in ("buttons", "list"):
		for option in step.get("options") or []:
			out[f"option:{option['title']}"] = option.get("next") or step.get("next")
	if step["type"] == "ai" and step.get("task") == "classify":
		for label in step.get("labels") or []:
			out[f"route:{label}"] = (step.get("routes") or {}).get(label) or step.get("next")
	if steps.STEP_TYPES[step["type"]]["next"]:
		out["next"] = step.get("next")
	return out


def _reachable(graph, by_id) -> set:
	seen, queue = set(), [graph["start"]]
	while queue:
		current = queue.pop()
		if current in seen or current not in by_id:
			continue
		seen.add(current)
		queue.extend(steps.references(by_id[current]))
	return seen


def _ways_on(graph, by_id, reach) -> list[dict]:
	"""Dead ends and missing branches, only for steps the run can reach."""
	out = []
	for step in graph["steps"]:
		kind = steps.STEP_TYPES[step["type"]]
		if kind["ends"] or step["id"] not in reach:
			continue
		if not steps.references(step):
			out.append(
				_problem(
					step["id"],
					ERROR,
					"dead_end",
					_("This step leads nowhere: the person would be left with no answer."),
					_(
						"Connect it to the next step, or finish the flow with an End or a hand off to a person."
					),
				)
			)
			continue
		if step["type"] == "branch" and not step.get("else"):
			out.append(
				_problem(
					step["id"],
					ERROR,
					"missing_branch",
					_("Nothing happens when none of the conditions match."),
					_("Connect Otherwise to a step."),
				)
			)
		for handle, target in _exits(step).items():
			if target or handle in ("next", "else"):
				continue
			what = handle.split(":", 1)[1] if ":" in handle else handle
			branch = handle.startswith("branch:")
			out.append(
				_problem(
					step["id"],
					ERROR,
					"missing_branch",
					_("Condition {0} has no step to go to.").format(what)
					if branch
					else _("The choice {0} has no step to go to.").format(what),
					_("Connect it to a step, or give the question a next step for the other answers."),
				)
			)
	return out


def _cycles(graph, by_id, reach) -> list[dict]:
	"""A loop made only of steps that never pause runs forever. Finds each strongly connected group of such
	steps (or a step that goes to itself) and marks every step in it."""
	nodes = [s["id"] for s in graph["steps"] if s["id"] in reach and s["type"] not in PAUSING]
	live = set(nodes)
	edges = {n: [r for r in steps.references(by_id[n]) if r in live] for n in nodes}
	index, low, on_stack, stack, groups, counter = {}, {}, set(), [], [], [0]

	def connect(node):  # Tarjan, written without recursion limits mattering: a flow has at most 200 steps
		index[node] = low[node] = counter[0]
		counter[0] += 1
		stack.append(node)
		on_stack.add(node)
		for target in edges[node]:
			if target not in index:
				connect(target)
				low[node] = min(low[node], low[target])
			elif target in on_stack:
				low[node] = min(low[node], index[target])
		if low[node] == index[node]:
			group = []
			while True:
				member = stack.pop()
				on_stack.discard(member)
				group.append(member)
				if member == node:
					break
			if len(group) > 1 or node in edges[node]:
				groups.append(group)

	for node in nodes:
		if node not in index:
			connect(node)
	out = []
	for group in groups:
		for member in sorted(group):
			out.append(
				_problem(
					member,
					ERROR,
					"cycle",
					_("This step is in a loop that never waits, so it would run again and again."),
					_("Put a wait or a question inside the loop, or send it on to an End."),
				)
			)
	return out


def _answer_used(graph, step) -> bool:
	"""Whether a question's answer is kept or read: saved to a lead field, chosen between paths, or used by a
	later step as {{answer.<key>}} or answer.<key> in a condition or an AI step's data."""
	if (step.get("save_to") or "").startswith("lead."):
		return True
	if step.get("input") in ("buttons", "list") and any(o.get("next") for o in step.get("options") or []):
		return True
	token = f"answer.{step['key']}"
	for other in graph["steps"]:
		if other["id"] != step["id"] and re.search(
			rf"{re.escape(token)}(?![a-z0-9_])", frappe.as_json(other, indent=None)
		):
			return True
	return False


def _questions(graph, reach) -> list[dict]:
	return [
		_problem(
			step["id"],
			ERROR,
			"no_answer_field",
			_("The answer to this question is not kept or used anywhere."),
			_("Save the answer to a lead field, or use it in a later message or condition."),
		)
		for step in graph["steps"]
		if step["type"] == "ask" and step["id"] in reach and not _answer_used(graph, step)
	]


def _template_check(step, name, parameters) -> dict | None:
	row = frappe.db.get_value(TEMPLATE, name, ["body", "status", "enabled"], as_dict=True)
	if not row:
		return _problem(
			step["id"],
			WARNING,
			"template_missing",
			_("The template {0} is not in this company's templates.").format(name),
			_("Choose a template from the list."),
		)
	needed = max([int(n) for n in VARIABLE.findall(row.body or "")] or [0])
	given = parameters or []
	if len(given) < needed or any(not str(p).strip() for p in given[:needed]):
		return _problem(
			step["id"],
			ERROR,
			"template_variable",
			_("The template {0} has {1} variable(s) and one or more are empty.").format(name, needed),
			_("Fill every variable of the template, in the order {{1}}, {{2}} and so on."),
		)
	return None


def _templates(graph, reach) -> list[dict]:
	out = []
	for step in graph["steps"]:
		if step["id"] not in reach:
			continue
		pairs = []
		if step["type"] == "send_template":
			pairs.append((step["template"], step.get("parameters")))
		if step.get("fallback_template"):
			pairs.append((step["fallback_template"], step.get("fallback_parameters")))
		out += [p for name, params in pairs if (p := _template_check(step, name, params))]
	return out


def _window_text() -> str:
	return _(
		"This step can send free text more than 24 hours after the person last wrote. "
		"WhatsApp refuses that, so the message would not be sent."
	)


def _windows(graph) -> list[dict]:
	return [
		_problem(
			p["step"],
			WARNING,
			"window",
			_window_text(),
			_("Switch it to an approved template, or give it a template to fall back on."),
		)
		for p in rules.window_problems(graph)
	]


def _unreachable(graph, reach) -> list[dict]:
	return [
		_problem(
			step["id"],
			ERROR,
			"unreachable",
			_("Nothing leads to this step, so it never runs."),
			_("Connect a step to it, or delete it."),
		)
		for step in graph["steps"]
		if step["id"] not in reach
	]


def notes_for(graph) -> list[dict]:
	"""The rules a flow that sends or calls unprompted always runs under, as read only notes."""
	trigger = _by_id(graph)[graph["start"]]
	calls = any(s.get("call") for s in graph["steps"])
	if trigger.get("kind") in rules.INBOUND_TRIGGERS and not calls:
		return []
	limits = rules.limits()
	return [
		{
			"kind": "stop",
			"text": _(
				"STOP: when a person writes STOP on WhatsApp, this flow sends them nothing unprompted. "
				"This cannot be switched off."
			),
		},
		{
			"kind": "calling_hours",
			"text": _(
				"Calling hours: a call task or a scheduled call is moved into the company's calling hours."
			),
		},
		{
			"kind": "rate_limit",
			"text": _(
				"Rate limits: at most {0} messages a minute and {1} a day to one number, and {2} messages in one run."
			).format(limits["per_minute"], limits["per_day"], limits["run_messages"]),
		},
	]


def validate(graph) -> dict:
	"""{"errors": [...], "warnings": [...], "notes": [...], "ok": bool}, each problem on its step."""
	graph = frappe.parse_json(graph) if isinstance(graph, str) else graph
	shape = steps.graph_problems(graph)
	if shape:
		errors = [_problem(None, ERROR, "invalid", text, _("Fix it in the step it names.")) for text in shape]
		return {"errors": errors, "warnings": [], "notes": [], "ok": False}
	by_id = _by_id(graph)
	reach = _reachable(graph, by_id)
	errors = [
		*_ways_on(graph, by_id, reach),
		*_unreachable(graph, reach),
		*_cycles(graph, by_id, reach),
		*_questions(graph, reach),
		*_templates(graph, reach),
	]
	problems = [*errors, *_windows(graph)]
	order = {s["id"]: n for n, s in enumerate(graph["steps"])}
	problems.sort(key=lambda p: (order[p["step"]], p["kind"]))
	for p in problems:
		p["label"] = _name(by_id[p["step"]])
	return {
		"errors": [p for p in problems if p["severity"] == ERROR],
		"warnings": [p for p in problems if p["severity"] == WARNING],
		"notes": notes_for(graph),
		"ok": not any(p["severity"] == ERROR for p in problems),
	}


def refuse_errors(graph) -> list[dict]:
	"""For publish: raise with every error on its step, or return the warnings to keep."""
	result = validate(graph)
	if result["errors"]:
		lines = [
			f"{e['label'] + ': ' if e.get('label') else ''}{e['text']} {e['fix']}" for e in result["errors"]
		]
		frappe.throw(
			_("This flow has problems and cannot be published:") + "<br>" + "<br>".join(lines),
			frappe.ValidationError,
		)
	return result["warnings"]
