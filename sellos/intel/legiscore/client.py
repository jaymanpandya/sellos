"""The LegiScore client every LegiScore adapter uses (SOS-P3-14).

LegiScore (https://legiscore.in/docs, base https://legiscore.in/api/v1) looks up one property or project at a
time. Every answer is `{"data": ...}` or `{"error": {...}}`.

* **Key.** Sent as `Authorization: Bearer <key>`. It is never logged, never in an error message and never
  returned: `scrub` removes it from any text that leaves this module.
* **Submit.** `POST /search` with an `Idempotency-Key` header derived from the search's own parameters, so the
  same search always has the same key (1 to 255 printable characters, no spaces). No `callback_url` is ever
  sent and SellOS has no callback endpoint: the client polls.
* **Poll.** `GET /search/{id}` every `POLL_SECONDS` (5 to 10) for up to `POLL_LIMIT_SECONDS` (20 minutes). A
  search still running then is `PollTimeout`, which the caller records as timed out, not failed or empty.
* **Lookups.** District, tahsil and village are resolved by name through `GET /search/lookups` (at most
  10 matches, a name of at least 2 characters), never enumerated.
* **Transport.** `RequestsTransport` is the real one and refuses to run under the test runner.
  `FixtureTransport` answers from the saved responses in `sellos/intel/fixtures/legiscore/`.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import quote

import frappe
import requests

BASE_URL = "https://legiscore.in/api/v1"
POLL_SECONDS = 7
POLL_LIMIT_SECONDS = 20 * 60
LOOKUP_KINDS = ("district", "tahsil", "village")
LOOKUP_MAX = 10
# awaiting_otp ends a poll too: SellOS never answers an OTP, so there is nothing to wait for.
POLL_DONE = ("completed", "failed", "awaiting_otp")
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
NAME_MIN = 2
FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "legiscore"
_KEY_CHARS = re.compile(r"^[\x21-\x7e]{1,255}$")


class LegiScoreError(Exception):
	"""A refusal or failure from LegiScore, with a message that holds no key."""


class PollTimeout(LegiScoreError):
	"""The search was still running after 20 minutes. It is not failed and not empty."""


class DocumentWithheld(LegiScoreError):
	"""LegiScore answered 410: the document failed its integrity check and is withheld."""


class AmbiguousName(LegiScoreError):
	def __init__(self, kind, name, matches):
		super().__init__(f"More than one {kind} matches {name}. Choose one.")
		self.matches = matches


def scrub(text, key) -> str:
	"""The text with the key (and its Bearer header form) removed."""
	text = str(text)
	if key:
		text = text.replace(f"Bearer {key}", "Bearer ***").replace(key, "***")
	return text


def idempotency_key(params: dict, salt: str = "") -> str:
	"""The same search always has the same key: a hash of its own parameters, in a fixed order. A repeated check
	(SOS-P3-16) adds the day it runs on as `salt`, so each day's check is its own search and one day's is not paid
	for twice."""
	body = json.dumps(params, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
	if salt:
		body += "|" + str(salt)
	return "sellos-" + hashlib.sha256(body.encode("utf-8")).hexdigest()[:48]


class RequestsTransport:
	"""The real transport. It refuses to run under the test runner, so no test calls LegiScore."""

	def request(self, method, path, headers, params=None, body=None):
		if frappe.flags.in_test:
			raise LegiScoreError("The real LegiScore transport is refused under the test runner.")
		response = requests.request(
			method,
			BASE_URL + path,
			headers=headers,
			params=params,
			json=body,
			timeout=30,
			allow_redirects=False,
		)
		try:
			payload = response.json()
		except ValueError:
			payload = {"error": {"message": f"LegiScore answered {response.status_code}."}}
		return response.status_code, payload

	def download(self, path, headers):
		"""`GET` a document: LegiScore answers 302 to a signed URL (valid one hour), which is read without the
		key. Returns (status, bytes or None). Only an https address is followed, and at most MAX_DOCUMENT_BYTES."""
		if frappe.flags.in_test:
			raise LegiScoreError("The real LegiScore transport is refused under the test runner.")
		response = requests.get(BASE_URL + path, headers=headers, timeout=30, allow_redirects=False)
		if response.status_code in (301, 302, 303, 307, 308):
			target = response.headers.get("Location", "")
			if not target.startswith("https://"):
				return 502, None
			response = requests.get(target, timeout=60, allow_redirects=False, stream=True)
		if response.status_code != 200:
			return response.status_code, None
		body = response.raw.read(MAX_DOCUMENT_BYTES + 1, decode_content=True)
		return (200, body) if len(body) <= MAX_DOCUMENT_BYTES else (413, None)


def _saved(name):
	return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


class FixtureTransport:
	"""Answers from the saved responses. `searches` is the list of files each poll of a search answers with
	(the last one repeats). Every request is kept in `calls` for a test to read."""

	def __init__(self, searches=("search_completed",), credits="credits", submit="submit"):
		self.calls = []
		self._searches = list(searches)
		self._credits = credits
		self._submit = submit
		self._polls = 0

	def download(self, path, headers):
		"""A saved document: `withheld*` is 410, `missing*` is 404 and any other .pdf is the saved abstract."""
		self.calls.append(
			{"method": "GET", "path": path, "headers": dict(headers), "params": None, "body": None}
		)
		name = path.rsplit("/", 1)[-1]
		if name.startswith("withheld"):
			return 410, None
		if name.startswith("missing") or not name.endswith(".pdf"):
			return 404, None
		return 200, (FIXTURES / "documents" / "abstract.pdf").read_bytes()

	def request(self, method, path, headers, params=None, body=None):
		self.calls.append(
			{"method": method, "path": path, "headers": dict(headers), "params": params, "body": body}
		)
		if path == "/search/credits":
			return 200, _saved(self._credits)
		if path == "/search/lookups":
			slug = re.sub(r"[^a-z0-9]", "", str((params or {}).get("q", "")).lower())
			name = f"lookups_{slug}" if (FIXTURES / f"lookups_{slug}.json").exists() else "lookups_single"
			return 200, _saved(name)
		if method == "POST" and path == "/search":
			return 200, _saved(self._submit)
		if method == "GET" and path.startswith("/search/"):
			name = self._searches[min(self._polls, len(self._searches) - 1)]
			self._polls += 1
			return 200, _saved(name)
		return 404, {"error": {"message": "Not found."}}


FIXTURE_SWITCH = "sellos_legiscore_fixture"


def fixture_on() -> bool:
	"""True when the browser spec has switched the site to the saved responses. The switch lives in the shared
	cache, so the running server sees it at once (a site config change is not seen by a running server)."""
	return bool(frappe.cache.get_value(FIXTURE_SWITCH))


def default_transport():
	"""The fixture transport when the site is switched to it (for the browser spec), otherwise the real one."""
	if fixture_on():
		return FixtureTransport()
	return RequestsTransport()


class LegiScoreClient:
	def __init__(self, api_key, transport=None, sleep=time.sleep, clock=time.monotonic):
		self._key = api_key or ""
		self.transport = transport or default_transport()
		self._sleep = sleep
		self._clock = clock

	def _call(self, method, path, params=None, body=None, extra=None):
		if not self._key:
			raise LegiScoreError("No LegiScore API key is saved.")
		headers = {"Authorization": f"Bearer {self._key}", "Accept": "application/json", **(extra or {})}
		try:
			status, payload = self.transport.request(method, path, headers, params=params, body=body)
		except LegiScoreError:
			raise
		except Exception as error:
			raise LegiScoreError(
				scrub(f"LegiScore could not be reached ({type(error).__name__}).", self._key)
			)
		if isinstance(payload, dict) and payload.get("error"):
			message = (payload["error"] or {}).get("message") or f"LegiScore answered {status}."
			raise LegiScoreError(scrub(message, self._key)[:200])
		if status >= 400 or not isinstance(payload, dict) or "data" not in payload:
			raise LegiScoreError(f"LegiScore answered {status}.")
		return payload["data"]

	def credits(self) -> dict:
		"""`GET /search/credits`: the balance and what may be spent."""
		data = self._call("GET", "/search/credits")
		return {"balance": int(data["balance"]), "spendable": int(data["spendable"])}

	def submit(self, params: dict, salt: str = "") -> dict:
		"""`POST /search` with the Idempotency-Key of these parameters. No callback_url is sent."""
		key = idempotency_key(params, salt)
		assert _KEY_CHARS.match(key)
		body = {k: v for k, v in params.items() if k != "callback_url"}
		data = self._call("POST", "/search", body=body, extra={"Idempotency-Key": key})
		return {"id": str(data["id"]), "status": data.get("status", "queued"), "idempotency_key": key}

	def document(self, search_id, filename) -> bytes:
		"""`GET /search/{id}/documents/{filename}`. A 410 is `DocumentWithheld`; any other failure is an error."""
		if not self._key:
			raise LegiScoreError("No LegiScore API key is saved.")
		path = f"/search/{quote(str(search_id), safe='')}/documents/{quote(str(filename), safe='')}"
		headers = {"Authorization": f"Bearer {self._key}"}
		try:
			status, body = self.transport.download(path, headers)
		except LegiScoreError:
			raise
		except Exception as error:
			raise LegiScoreError(
				scrub(f"LegiScore could not be reached ({type(error).__name__}).", self._key)
			)
		if status == 410:
			raise DocumentWithheld("The document is withheld.")
		if status != 200 or body is None:
			raise LegiScoreError(f"LegiScore answered {status} for a document.")
		return body

	def status(self, search_id) -> dict:
		return self._call("GET", f"/search/{search_id}")

	def poll(self, search_id, interval=POLL_SECONDS, limit=POLL_LIMIT_SECONDS) -> dict:
		"""Poll until the search completes or fails. Raises `PollTimeout` after `limit` seconds."""
		interval = min(max(interval, 5), 10)
		started = self._clock()
		while True:
			data = self.status(search_id)
			if str(data.get("status", "")).lower() in POLL_DONE:
				return data
			if self._clock() - started >= limit:
				raise PollTimeout("The search was still running after 20 minutes.")
			self._sleep(interval)

	def lookup(self, kind, name, parent=None) -> list[dict]:
		"""`GET /search/lookups`: the places called `name`, at most 10. Never lists a whole level."""
		name = " ".join(str(name or "").split())
		if kind not in LOOKUP_KINDS:
			raise LegiScoreError("Choose district, tahsil or village.")
		if len(name) < NAME_MIN:
			raise LegiScoreError("Type at least 2 letters of the name.")
		params = {"type": kind, "q": name, "limit": LOOKUP_MAX}
		if parent:
			params["parent"] = parent
		rows = self._call("GET", "/search/lookups", params=params)
		return [{"id": str(r["id"]), "name": str(r["name"])} for r in (rows or [])][:LOOKUP_MAX]

	def resolve(self, kind, name, parent=None) -> dict:
		"""The one place the name means, or `AmbiguousName` so the Platform Admin chooses."""
		matches = self.lookup(kind, name, parent)
		exact = [m for m in matches if m["name"].casefold() == name.strip().casefold()]
		if len(exact) == 1:
			return exact[0]
		if len(matches) == 1:
			return matches[0]
		if not matches:
			raise LegiScoreError(f"No {kind} is called {name}.")
		raise AmbiguousName(kind, name, matches)
