"""The language model behind the agent assistant (SOS-P3-10), behind one adapter.

`AssistantModel.step(system, messages, tools)` is the whole interface. It answers one step of the conversation:
either tool calls the assistant must run (`tool_calls`, a list of `{"id", "name", "input"}`) or the final `text`.
Messages are in Anthropic's own shape (a string, or a list of `text`, `tool_use` and `tool_result` blocks), so the
live adapter forwards them as they are.

* `AnthropicModel` is the live adapter. The model is the setting "Assistant model" (Voice Agent Settings, the
  stronger model SOS-N21 chooses) and the key is the encrypted Anthropic key of the same settings, or the
  environment variable `ANTHROPIC_API_KEY`. No key or model is in code. Under the test runner it refuses to build:
  the run with the real model is SOS-P3-10L.
* `FakeModel` scripts the steps for the tests: the tool calls it makes and the text it ends with.
"""

import json
import os

import frappe
from frappe import _

from sellos.voice.agent import http

SETTINGS = "Voice Agent Settings"
KEY_ENV = "ANTHROPIC_API_KEY"
URL = "https://api.anthropic.com/v1/messages"
MAX_TOKENS = 1024


class ModelError(Exception):
	"""The model could not be used. The message is a short sentence that is safe to show and holds no key."""


class AssistantModel:
	name = "model"

	def step(self, system: str, messages: list, tools: list) -> dict:
		raise NotImplementedError


class AnthropicModel(AssistantModel):
	"""A model on Anthropic's Messages API."""

	name = "anthropic"

	def __init__(self, key, model, post=None):
		self._key, self.model, self._post = key, model, post or http.post

	def step(self, system, messages, tools):
		body = {
			"model": self.model,
			"max_tokens": MAX_TOKENS,
			"system": system,
			"tools": tools,
			"messages": messages,
		}
		headers = {
			"x-api-key": self._key,
			"anthropic-version": "2023-06-01",
			"Content-Type": "application/json",
		}
		try:
			reply = json.loads(self._post(URL, json.dumps(body).encode(), headers))
		except http.VoiceProviderError as error:
			raise ModelError(str(error)) from None
		except ValueError:
			raise ModelError(_("The language model gave an answer that could not be read.")) from None
		blocks = reply.get("content") or []
		return {
			"tool_calls": [
				{"id": b.get("id", ""), "name": b.get("name", ""), "input": b.get("input") or {}}
				for b in blocks
				if b.get("type") == "tool_use"
			],
			"text": "".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip(),
		}


class FakeModel(AssistantModel):
	"""Scripted steps, for the tests. Each step is `{"tool_calls": [{"name", "input"}]}` or `{"text": "..."}`.
	`seen` keeps the messages it was given at each step, so a test can check what the model was told."""

	name = "fake"

	def __init__(self, script):
		self.script, self.seen, self.tools_seen = list(script), [], []

	def step(self, system, messages, tools):
		self.seen.append(json.loads(json.dumps(messages, default=str)))
		self.tools_seen.append([t["name"] for t in tools])
		if not self.script:
			return {"tool_calls": [], "text": ""}
		step = self.script.pop(0)
		calls = [
			{"id": f"fake-{len(self.seen)}-{n}", "name": c["name"], "input": c.get("input", {})}
			for n, c in enumerate(step.get("tool_calls", []))
		]
		return {"tool_calls": calls, "text": step.get("text", "")}


class PlannedFakeModel(AssistantModel):
	"""A fake for the browser specs, on a site that allows tests (the Assistant model is "fake"). It plans the way
	a careful model would: find the building named after the last "in" of the question, read its recent sales when
	one is found, then answer. It always ends with a confident figure, so a spec can see the assistant overrule it
	when nothing was found."""

	name = "fake"
	BOLD_FIGURE = "Rs 99,99,99,999"

	def step(self, system, messages, tools):
		question = messages[0]["content"]
		results = [
			json.loads(block["content"])
			for message in messages[1:]
			if message["role"] == "user"
			for block in message["content"]
		]
		if not results:
			name = question.rstrip(" ?.").rsplit(" in ", 1)[-1].strip()
			return {
				"tool_calls": [{"id": "plan-1", "name": "find_building", "input": {"name": name}}],
				"text": "",
			}
		found = results[-1].get("data")
		if len(results) == 1 and results[0].get("found") and isinstance(found, list):
			call = {"id": "plan-2", "name": "recent_sales", "input": {"building": found[0]["building"]}}
			return {"tool_calls": [call], "text": ""}
		sales = (
			(results[-1].get("data") or {}).get("total")
			if isinstance(results[-1].get("data"), dict)
			else None
		)
		if sales:
			return {"tool_calls": [], "text": f"There are {sales} registered sales near it."}
		return {"tool_calls": [], "text": f"It sells at {self.BOLD_FIGURE} a flat."}


def model_name() -> str:
	return (frappe.db.get_single_value(SETTINGS, "assistant_model") or "").strip()


def build_model() -> AssistantModel:
	"""The live adapter for the saved Assistant model and key. Raises ModelError when either is missing."""
	if frappe.flags.in_test:
		raise ModelError(_("The real language model is never called by a test."))
	name = model_name()
	if not name:
		raise ModelError(_("Set the Assistant model in the settings."))
	if name == "fake" and frappe.conf.get("allow_tests"):
		return PlannedFakeModel()
	key = frappe.get_doc(SETTINGS).get_password("anthropic_key", raise_exception=False) or os.environ.get(
		KEY_ENV, ""
	)
	if not key:
		raise ModelError(_("The Anthropic key is not saved in the settings."))
	return AnthropicModel(key, name)
