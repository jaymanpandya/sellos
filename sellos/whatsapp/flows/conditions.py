"""Conditions and message text for flows (SOS-WA-1).

A condition reads one value from the run (`answer.<key>`, `lead.<field>`, `message.text`,
`message.intent`) and compares it. Text comparisons ignore case. A value that is missing never raises: it
is empty, and a number comparison with a non number is false.
"""

import re

PLACEHOLDER = re.compile(r"\{\{\s*([a-z_.0-9]+)\s*\}\}")


class Facts:
	"""What a condition or a message may read: the run's answers, the lead's fields, the last message."""

	def __init__(self, answers=None, lead=None, message=None, name=""):
		self.answers = answers or {}
		self.lead = lead or {}
		self.message = message or {}
		self.name = name

	def get(self, field):
		if field == "name":
			return self.name
		if field in ("message.text", "message.intent"):
			return self.message.get(field.split(".", 1)[1], "")
		source, _sep, key = field.partition(".")
		return {"answer": self.answers, "lead": self.lead}.get(source, {}).get(key, "")


def _num(value):
	try:
		return float(str(value).replace(",", "").strip())
	except ValueError:
		return None


def _norm(value):
	return " ".join(str(value if value is not None else "").lower().split())


def holds(cond, facts) -> bool:
	if "all" in cond:
		return all(holds(c, facts) for c in cond["all"])
	if "any" in cond:
		return any(holds(c, facts) for c in cond["any"])
	have, op, want = facts.get(cond["field"]), cond["op"], cond.get("value")
	if op == "empty":
		return not _norm(have)
	if op == "not_empty":
		return bool(_norm(have))
	if op == "eq":
		return _norm(have) == _norm(want)
	if op == "ne":
		return _norm(have) != _norm(want)
	if op == "contains":
		return _norm(want) in _norm(have)
	if op == "in":
		return _norm(have) in {_norm(v) for v in want}
	left, right = _num(have), _num(want)
	if left is None or right is None:
		return False
	return {"gt": left > right, "gte": left >= right, "lt": left < right, "lte": left <= right}[op]


def render(text, facts) -> str:
	"""Fill {{name}}, {{answer.key}} and {{lead.field}}. A placeholder with no value is dropped, never shown."""
	filled = PLACEHOLDER.sub(lambda m: str(facts.get(m.group(1)) or ""), text or "")
	return "\n".join(" ".join(line.split()) for line in filled.split("\n")).strip()
