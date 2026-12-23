"""Keyed intake: a machine of the company's own sends data in with a per company key, and no SellOS user.

The fourth kind of method that may be called without a login (SellOS prompt 6, Jayman's instruction of 23 December
2026), for the WhatsApp group listener on the company's own server. The key works like the Lead intake key
(SOS-P1-09): shown once, only its SHA-256 hash kept, rotated by a Company Admin, one scope. It travels in a header,
never in the URL. A bad, missing or wrong scope key gets one short refusal that names nothing. The body is capped
and requests are limited per tenant in the cache before any database work. The tenant is the site the request
arrives on, no cookie is set and no record data is returned.
"""

import functools
import importlib
import json

import frappe
from frappe import _

from sellos.access import intake_keys
from sellos.access.webhooks import TOO_LARGE_STATUS, over_rate_limit

KEY_HEADER = "X-SellOS-Key"
REFUSED_STATUS, RATE_LIMITED_STATUS, BAD_STATUS = 401, 429, 400
REFUSED_ANSWER = "The key was refused."
BAD_ANSWER = "The request was not understood."

_KEYED: dict[str, dict] = {}
KEYED_MODULES = ("sellos.whatsapp.groups.listener",)


def declared_keyed_intakes() -> dict[str, dict]:
	return {path: dict(checks) for path, checks in _KEYED.items()}


def load_keyed_modules():
	for module in KEYED_MODULES:
		importlib.import_module(module)


def is_keyed_intake(method_path: str | None) -> bool:
	if not method_path or not method_path.startswith("sellos."):
		return False
	load_keyed_modules()
	return method_path in _KEYED


class BadRequest(Exception):
	pass


def _answer(status: int, text: str):
	frappe.local.response["http_status_code"] = status
	return text


def keyed_intake(*, key_scope, max_body_bytes, rate_limit_per_tenant, writes):
	"""Register the decorated function(payload: dict) -> dict as a keyed intake method, POST only."""
	if not key_scope or min(max_body_bytes, rate_limit_per_tenant) < 1 or not writes:
		raise ValueError("a keyed intake declares its key scope, caps and what it writes")

	def decorate(handler):
		path = f"{handler.__module__}.{handler.__name__}"
		_KEYED[path] = {
			"key_scope": key_scope,
			"key_header": KEY_HEADER,
			"max_body_bytes": max_body_bytes,
			"rate_limit_per_tenant": rate_limit_per_tenant,
			"writes": writes,
		}

		@functools.wraps(handler)
		def endpoint():
			request = frappe.local.request
			length = request.content_length
			if length is not None and length > max_body_bytes:
				return _answer(TOO_LARGE_STATUS, "too large")
			if over_rate_limit(path, rate_limit_per_tenant):
				return _answer(RATE_LIMITED_STATUS, "rate limited")
			if not intake_keys.key_valid(request.headers.get(KEY_HEADER), key_scope):
				return _answer(REFUSED_STATUS, _(REFUSED_ANSWER))
			body = request.get_data(cache=True)
			if len(body) > max_body_bytes:
				return _answer(TOO_LARGE_STATUS, "too large")
			try:
				payload = json.loads(body.decode("utf-8"))
				if not isinstance(payload, dict):
					raise BadRequest
				# A handler raises BadRequest only before it writes anything.
				return handler(payload)
			except (BadRequest, ValueError):
				return _answer(BAD_STATUS, _(BAD_ANSWER))

		return frappe.whitelist(allow_guest=True, methods=["POST"])(endpoint)

	return decorate
