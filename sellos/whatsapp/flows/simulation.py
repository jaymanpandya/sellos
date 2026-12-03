"""The simulated conversation behind the flow test panel (SOS-WA-6).

A dry run of the engine (`runner.Execution(dry=True)`) reads this object where a real run reads the database
and the provider: the clock, when the person last wrote (the 24 hour window), whether they sent a STOP, the
lead's consent status and fields, and the messages "sent" so far (the rate limits and the echo check). The
rules in `rules.py` are the same code in both cases; only the place they read from differs.

Nothing here writes to a table or reaches Meta or a model. A step that would write something says so on
`records`; a message that would go out is written on `runner.Execution.sent` and on the `transcript`.
`FakeModel` stands in for the company's language model, so the AI step runs without a key.
"""

from dataclasses import dataclass, field
from datetime import datetime

from frappe.utils import add_to_date, get_datetime, now_datetime

from sellos.crm import consent
from sellos.whatsapp import conversations
from sellos.whatsapp.flows import ai_model

WINDOW_MINUTES = conversations.SESSION_HOURS * 60
# How long ago the person last wrote, for the two window choices of the panel.
WINDOW_AGO_MINUTES = {"inside": 60, "outside": 30 * 60}
SIMULATED_ANSWER = "This is a simulated AI answer. The test panel never calls the AI model."


class FakeModel(ai_model.ModelAdapter):
	"""The model of a test panel run. A classification picks the label the person's last message names,
	else the first label; an answer is a fixed sentence. It keeps its requests so a test can count them."""

	def __init__(self):
		self.requests: list = []

	def complete(self, request) -> str:
		self.requests.append(request)
		if request.task != "classify":
			return SIMULATED_ANSWER
		said = ""
		for turn in reversed(request.conversation):
			if turn["role"] == "user":
				said = (turn["text"] or "").lower()
				break
		return next((label for label in request.labels if label.lower() in said), request.labels[0])


@dataclass
class Simulation:
	lead: dict = field(default_factory=dict)  # the lead's fields as the person fills them in
	now: datetime = field(default_factory=now_datetime)
	last_inbound: datetime | None = None
	consent: str = consent.UNKNOWN
	stopped: bool = False  # a WhatsApp STOP is the newest of the person's STOP and START
	sent_at: list = field(default_factory=list)
	sent_words: list = field(default_factory=list)  # [(when, text)] for the echo check
	history: list = field(default_factory=list)  # [{"role", "text"}] for the AI step
	records: list = field(default_factory=list)  # what the steps would have written
	transcript: list = field(default_factory=list)  # the panel's conversation, in order
	model: ai_model.ModelAdapter = field(default_factory=FakeModel)

	@classmethod
	def at(cls, now=None, window="inside", **values) -> "Simulation":
		"""A simulation at `now`, with the person's last message as long ago as the window choice says."""
		now = get_datetime(now) if now else now_datetime()
		ago = WINDOW_AGO_MINUTES.get(window)
		last = add_to_date(now, minutes=-ago) if ago else None
		return cls(now=now, last_inbound=last, **values)

	def window_open(self) -> bool:
		"""Meta's rule, as `rules.window_open` has it: the person wrote within the last 24 hours."""
		return bool(self.last_inbound) and self.last_inbound >= add_to_date(self.now, minutes=-WINDOW_MINUTES)

	def sends_in(self, minutes) -> int:
		since = add_to_date(self.now, minutes=-minutes)
		return sum(1 for when in self.sent_at if when > since)

	def deliver(self, ex, *, text="", content=None, template=None, parameters=None) -> None:
		"""A message that would have gone out: written down, never sent."""
		if template:
			entry = {"template": template, "parameters": parameters or []}
		else:
			entry = {"text": text, **({"content": content} if content else {})}
		ex.sent.append(entry)
		self.transcript.append({"from": "bot", **entry})
		self.sent_at.append(self.now)
		if text:
			self.sent_words.append((self.now, text))
			self.history.append({"role": "assistant", "text": text})
