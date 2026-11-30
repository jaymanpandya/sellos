"""The language model behind the AI step (SOS-WA-3): one adapter interface and the company's own setting.

The model is a per company setting on the Integrations screen (the "AI model" card): a provider key (an encrypted
Password field in Integration Settings) and a model name. Until Jayman sets the SOS-N21B result the default is
Claude Haiku 5.5. No key is in code, a log or a fixture, and no method here returns one.

`ModelRequest` is everything that ever goes to a model: the company's instruction, the allowed data, the task and
the conversation. Nothing else is sent. A `ModelAdapter` turns it into one reply text, or raises `ModelError` with a
plain reason (a timeout, a refused key, an empty answer). `build_adapter()` is the one place that makes an adapter,
so a test replaces it with a scripted fake and never calls a real model.
"""

from dataclasses import dataclass, field

import frappe
import requests
from frappe import _

STORE = "Integration Settings"
DEFAULT_MODEL = "claude-haiku-5-5"
API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
TIMEOUT_SECONDS = 15
MAX_TOKENS = 400
MAX_REPLY_CHARS = 1000
HANDOFF_WORD = "HANDOFF"

RULES = (
	"You answer a person on WhatsApp for a real estate company. Use only the company's instruction and the data "
	"below. Never state a price, an availability, a number, a date or a legal point that is not in the data, "
	"write every number exactly as the data does, and never give legal advice. Write plain text, short, in the language the person writes in."
)


class ModelError(Exception):
	"""A model call did not give a usable answer. The message is a plain reason and holds no key."""


@dataclass
class ModelRequest:
	task: str  # "answer" or "classify"
	instruction: str
	data: dict  # allowed data: a name and its text
	conversation: list = field(default_factory=list)  # [{"role": "user" | "assistant", "text": "..."}]
	labels: list = field(default_factory=list)


class ModelAdapter:
	"""The one interface. `complete` returns the reply text, or raises ModelError."""

	def complete(self, request: ModelRequest) -> str:
		raise NotImplementedError


def system_prompt(request: ModelRequest) -> str:
	lines = [RULES, "", "Instruction from the company:", request.instruction.strip(), ""]
	lines.append("Data you may use (nothing else is known):")
	lines += [f"- {name}: {value}" for name, value in request.data.items()] or ["- (none)"]
	lines.append("")
	if request.task == "classify":
		lines.append(
			"Task: choose the one label that fits the person's last message. Reply with exactly one of "
			f"these labels and nothing else: {', '.join(request.labels)}."
		)
	else:
		lines.append(
			"Task: answer the person's last message. If the data does not let you answer it, reply with "
			f"exactly {HANDOFF_WORD}."
		)
	return "\n".join(lines)


def turns(conversation) -> list[dict]:
	"""The conversation as alternating turns that start with the person, as the provider needs."""
	out: list[dict] = []
	for item in conversation:
		role = "assistant" if item["role"] == "assistant" else "user"
		text = (item["text"] or "").strip()
		if not text:
			continue
		if out and out[-1]["role"] == role:
			out[-1]["content"] += f"\n{text}"
		else:
			out.append({"role": role, "content": text})
	while out and out[0]["role"] == "assistant":
		out.pop(0)
	return out or [{"role": "user", "content": "Hello"}]


def http_post(url, headers, body):
	"""The single place that reaches the model over HTTP, with a timeout and no redirect. Returns (status, JSON
	or {}). A test never reaches it: it replaces `build_adapter`."""
	try:
		response = requests.post(
			url, headers=headers, json=body, timeout=TIMEOUT_SECONDS, allow_redirects=False
		)
	except requests.RequestException:
		raise ModelError(_("The AI model did not answer in time.")) from None
	try:
		data = response.json()
	except ValueError:
		data = {}
	return response.status_code, data if isinstance(data, dict) else {}


class ClaudeAdapter(ModelAdapter):
	def __init__(self, api_key, model):
		self._key, self.model = api_key, model

	def complete(self, request: ModelRequest) -> str:
		status, body = http_post(
			API_URL,
			{"x-api-key": self._key, "anthropic-version": API_VERSION, "content-type": "application/json"},
			{
				"model": self.model,
				"max_tokens": MAX_TOKENS,
				"system": system_prompt(request),
				"messages": turns(request.conversation),
			},
		)
		if status in (401, 403):
			raise ModelError(_("The AI model refused the company's key."))
		if status != 200:
			raise ModelError(_("The AI model could not answer (status {0}).").format(status))
		text = "".join(
			part.get("text", "") for part in body.get("content") or [] if isinstance(part, dict)
		).strip()
		if not text:
			raise ModelError(_("The AI model gave an empty answer."))
		return text


def settings() -> tuple[str, str]:
	"""(the company's provider key, its model name), read at the moment they are used."""
	doc = frappe.get_doc(STORE)
	key = doc.get_password("ai_api_key", raise_exception=False) or ""
	return key, (doc.get("ai_model") or "").strip() or DEFAULT_MODEL


def build_adapter() -> ModelAdapter:
	"""The adapter for this company's model, or ModelError when no key is saved."""
	key, model = settings()
	if not key:
		raise ModelError(_("The company has not saved a key for the AI model."))
	return ClaudeAdapter(key, model)
