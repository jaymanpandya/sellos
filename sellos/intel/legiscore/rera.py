"""The LegiScore adapter for Maharashtra RERA projects, search type `rera_check` (SOS-P3-16).

It checks every Project that has a RERA number (`rera_number`, at most 20 characters), on a schedule Jayman sets
in the Market data source panel (Off by default; Daily, Weekly or Monthly), through SOS-P3-14's client and guard
(`sellos.intel.legiscore.runs`): the Idempotency-Key, the monthly budget and the per run cap. The schedule is the
standing approval: a scheduled run has no one to confirm it, so it stops where the budget or the cap stops it.
Control site only. `rera_single` is replaced by `rera_check` and is never used.

* **One search per project and day.** The search is `{search_type, rera_number}`. The day it runs on is added to
  its Idempotency-Key, so a later run is a new search and the same day's run is never paid for twice.
* **Files.** The summary PDF and the latest "Disclosure of Sold-Booked Inventory" PDF are private files linked to
  the snapshot they belong to.
* **Snapshots.** A disclosure that has not been seen makes one dated `Project Inventory Snapshot` of its sold and
  booked figures, so a time series builds up. A snapshot is never edited or deleted. A run that finds the same
  disclosure again records "No new disclosure", stores and fetches nothing, and changes nothing.
* **Several projects.** A name that matches several projects returns a list and charges nothing: the list is
  recorded for a person to choose from, and the adapter never guesses.
* **Review.** The figures are read from the answer here, but they are extracted from the PDFs and approved in
  SOS-P3-17's review queue. A snapshot carries no approval, and nothing in this module is read by the Property
  Matcher or by any published view.
* **Shape.** The docs do not name every field, so the result is checked against the shape read from the saved
  responses (`fixtures/legiscore/rera_*.json`): `result.found`, then either `result.matches` (several projects) or
  `result.project`, `result.inventory` (`disclosed_on`, `total_units`, `sold_units`, `booked_units`) and
  `result.documents` (`filename`, `title`, `disclosed_on`). Anything else stores nothing and alerts every Platform
  Admin. If a real response differs, SOS-P3-01L finds it and it is fixed as an SOS-FIX.
* **No bypass.** Nothing here solves a captcha or answers an OTP: an `awaiting_otp` search is recorded as such.
"""

import hashlib
import json
import re

import frappe
from frappe import _
from frappe.utils import add_days, add_months, cint, getdate, now_datetime, today

from sellos.intel.legiscore import runs
from sellos.intel.legiscore.client import (
	DocumentWithheld,
	LegiScoreError,
	PollTimeout,
	idempotency_key,
	scrub,
)
from sellos.provisioning.control import is_control_site

SEARCH_TYPE = "rera_check"
PARAM_FIELDS = ("search_type", "rera_number")
RERA_MAX = 20
DISCLOSURE_TITLE = "disclosure of sold booked inventory"
PENDING = ("Submitted", "Timed out", "Awaiting OTP")
PARAMETER_FAILURES = ("invalid_parameters", "validation_error", "unprocessable_entity")
MATCH_LIMIT = 10
SEARCH = "Market Search"
SNAPSHOT = "Project Inventory Snapshot"
_FILE_NAME = re.compile(r"^[A-Za-z0-9._-]{1,120}\.pdf$")
_KIND = re.compile(r"^[a-z0-9_]{1,40}$")
_FIGURES = ("total_units", "sold_units", "booked_units")


class ShapeChanged(Exception):
	"""A result does not have the shape read from the saved responses. Nothing is stored; an alert is raised."""


def _today() -> str:
	"""The day a check runs on (a test replaces it to run on two days)."""
	return today()


def _squash(value) -> str:
	return " ".join(str(value or "").split())


def _title_key(title) -> str:
	return " ".join(re.sub(r"[^a-z0-9]+", " ", str(title or "").lower()).split())


# --- the projects and the parameters ---------------------------------------------------------------------------


def projects_to_check() -> tuple[list[dict], list[dict]]:
	"""(projects, skipped): every Project with a RERA number that is not archived. A number longer than 20
	characters is skipped, with the reason a person reads."""
	projects, skipped = [], []
	for row in frappe.get_all(
		"Project",
		filters={"rera_number": ["is", "set"], "archived": 0},
		fields=["name", "project_name", "rera_number"],
		order_by="creation asc",
	):
		rera = _squash(row.rera_number)
		if not rera or len(rera) > RERA_MAX:
			skipped.append(
				{"project": row.name, "reason": f"The RERA number is longer than {RERA_MAX} characters."}
			)
			continue
		projects.append({"project": row.name, "project_name": row.project_name, "rera_number": rera})
	return projects, skipped


def plan(projects=None, salt=None):
	"""(searches, meta, skipped). `meta` carries the project of each search by its idempotency key."""
	salt = salt or _today()
	skipped = []
	if projects is None:
		projects, skipped = projects_to_check()
	searches, meta = [], {}
	for item in projects:
		params = {"search_type": SEARCH_TYPE, "rera_number": item["rera_number"]}
		key = idempotency_key(params, salt)
		if key in meta:
			continue
		searches.append(params)
		meta[key] = {
			"search_type": SEARCH_TYPE,
			"project": item["project"],
			"rera_number": item["rera_number"],
		}
	return searches, meta, skipped


def estimate_run(salt=None) -> dict:
	"""The credits of the checks not yet made today, and why the run is refused if it is. Submits nothing."""
	runs.require_key()
	salt = salt or _today()
	searches, _meta, skipped = plan(salt=salt)
	if not searches:
		return {
			"searches": 0,
			"new_searches": 0,
			"credits": 0,
			"refused": False,
			"reason": "",
			"skipped": skipped,
		}
	return {**runs.estimate(searches, PARAM_FIELDS, salt), "skipped": skipped}


def start_run(confirmed_credits=None, scheduled=False, transport=None, salt=None) -> dict:
	"""Submit today's checks through SOS-P3-14's guard: refused over the cap or the budget, and unconfirmed unless
	scheduled (the schedule is the standing approval). The same day's run submits nothing new."""
	salt = salt or _today()
	searches, meta, skipped = plan(salt=salt)
	if not searches:
		frappe.throw(_("No project has a RERA number to check."), frappe.ValidationError)
	sent = runs.start_run(
		searches,
		confirmed_credits,
		scheduled=scheduled,
		transport=transport,
		fields=PARAM_FIELDS,
		meta=meta,
		salt=salt,
	)
	return {**sent, "skipped": skipped}


# --- the schedule -----------------------------------------------------------------------------------------------


def is_due(schedule, last_run, on=None) -> bool:
	"""Whether a run is due: Off never; otherwise a day, a week or a month after the last run."""
	if schedule not in ("Daily", "Weekly", "Monthly"):
		return False
	if not last_run:
		return True
	last = getdate(last_run)
	step = {
		"Daily": add_days(last, 1),
		"Weekly": add_days(last, 7),
		"Monthly": add_months(last, 1),
	}[schedule]
	return getdate(on or _today()) >= getdate(step)


def run_scheduled(transport=None):
	"""Hourly scheduler hook (hooks.py). Market data lives on the control site only. When a run is due, submit it
	within the budget and the per run cap, record what happened, and read the answers as a job."""
	if not is_control_site():
		return None
	settings = runs._doc()
	if not is_due(settings.rera_schedule, settings.rera_last_run):
		return None
	return run_now(transport)


def run_now(transport=None) -> dict:
	"""One scheduled run, whatever the clock says. A refusal (no key, no budget, over the cap) is recorded, never
	raised, and spends nothing."""
	try:
		sent = start_run(scheduled=True, transport=transport)
		result = f"{sent['submitted']} check(s) submitted, {sent['credits']} credits."
	except frappe.ValidationError as error:
		sent = {"submitted": 0, "credits": 0, "searches": [], "refused": _squash(str(error))[:300]}
		result = "Refused: " + sent["refused"]
	frappe.db.set_single_value(runs.SETTINGS, "rera_last_run", now_datetime())
	frappe.db.set_single_value(runs.SETTINGS, "rera_last_result", result[:300])
	if sent["submitted"]:
		# Polling can take 20 minutes, so it is a job (run at once under a test or the fixture transport).
		from sellos.intel.legiscore import client

		frappe.enqueue(
			"sellos.intel.legiscore.rera.process_pending",
			queue="long",
			timeout=1500,
			now=bool(frappe.flags.in_test or client.fixture_on()),
		)
	return sent


# --- reading the answers ---------------------------------------------------------------------------------------


def _count(value, what):
	if isinstance(value, bool) or not isinstance(value, int) or value < 0:
		raise ShapeChanged(f"The {what} is not a whole number.")
	return value


def parse_result(data, sent) -> dict:
	"""The kind of answer and what it holds, or `ShapeChanged`. kind is `matches`, `not_found` or `found`."""
	result = data.get("result") if isinstance(data, dict) else None
	if not isinstance(result, dict) or not isinstance(result.get("found"), bool):
		raise ShapeChanged("The result has no found.")
	echoed = data.get("params")
	if isinstance(echoed, dict) and any(k not in echoed for k in sent):
		raise ShapeChanged("LegiScore no longer uses the parameter names SellOS sends.")
	matches = result.get("matches")
	if matches:
		if not isinstance(matches, list) or any(
			not isinstance(m, dict)
			or not isinstance(m.get("rera_number"), str)
			or not isinstance(m.get("project_name"), str)
			for m in matches
		):
			raise ShapeChanged("The list of matching projects cannot be read.")
		return {
			"kind": "matches",
			"matches": [
				{
					"rera_number": _squash(m["rera_number"])[:40],
					"project_name": _squash(m["project_name"])[:140],
				}
				for m in matches[:MATCH_LIMIT]
			],
			"count": len(matches),
		}
	if not result["found"]:
		return {"kind": "not_found"}
	if not isinstance(result.get("project"), dict) or not isinstance(result.get("documents"), list):
		raise ShapeChanged("The result has no project or no documents.")
	documents = []
	for document in result["documents"]:
		if (
			not isinstance(document, dict)
			or not isinstance(document.get("filename"), str)
			or not isinstance(document.get("title"), str)
		):
			raise ShapeChanged("A document has no file name or title.")
		documents.append(document)
	inventory = result.get("inventory")
	figures = None
	if inventory is not None:
		if not isinstance(inventory, dict):
			raise ShapeChanged("The inventory cannot be read.")
		figures = {name: _count(inventory.get(name, 0), name) for name in _FIGURES}
		if "sold_units" not in inventory or "booked_units" not in inventory:
			raise ShapeChanged("The inventory has no sold or booked figure.")
	disclosed_on = _date_text((inventory or {}).get("disclosed_on"))
	summary = next((d for d in documents if "summary" in _title_key(d["title"])), None)
	disclosures = [d for d in documents if _title_key(d["title"]) == DISCLOSURE_TITLE]
	disclosure = max(disclosures, key=lambda d: _date_text(d.get("disclosed_on")), default=None)
	if disclosure is not None:
		disclosed_on = disclosed_on or _date_text(disclosure.get("disclosed_on"))
	return {
		"kind": "found",
		"figures": figures,
		"disclosed_on": disclosed_on,
		"summary": summary,
		"disclosure": disclosure,
	}


def _date_text(value) -> str:
	text = _squash(value)
	if not text:
		return ""
	try:
		return str(getdate(text))
	except Exception:
		raise ShapeChanged("A date cannot be read.") from None


def snapshot_key(project, parsed) -> str:
	"""The identity of a disclosure: its date and figures (or, with no figures, its file name). The same
	disclosure always has the same key, so it never makes a second snapshot."""
	disclosure = parsed["disclosure"] or {}
	identity = {
		"disclosed_on": parsed["disclosed_on"],
		"figures": parsed["figures"],
		"file": "" if parsed["figures"] else disclosure.get("filename", ""),
	}
	body = json.dumps(identity, sort_keys=True, separators=(",", ":"))
	return f"rera:{project}:{hashlib.sha256(body.encode('utf-8')).hexdigest()[:32]}"[:140]


def alert(row, reason) -> int:
	"""Tell every enabled Platform Admin that a check needs attention. Once per search and person."""
	from sellos.crm import notifications
	from sellos.intel import runner

	sent = 0
	for user in runner._platform_admins():
		made = notifications.notify(
			user,
			runner.MARKET_RUN_FAILED,
			f"LegiScore RERA check needs attention: {row.rera_number}",
			message=reason,
			dedupe_key=f"rera-check:{row.name}:{user}",
		)
		sent += 1 if made else 0
	return sent


def _fetch(api, search_id, document):
	"""(file name, bytes or None): None when the file is withheld, not a safe name or cannot be fetched."""
	if not document:
		return "", None
	filename = document["filename"]
	if document.get("withheld") is True or not _FILE_NAME.match(filename):
		return filename, None
	try:
		return filename, api.document(search_id, filename)
	except (DocumentWithheld, LegiScoreError):
		return filename, None


def _attach(snapshot_name, filename, content):
	try:
		frappe.get_doc(
			{
				"doctype": "File",
				"file_name": filename,
				"content": content,
				"is_private": 1,
				"attached_to_doctype": SNAPSHOT,
				"attached_to_name": snapshot_name,
			}
		).insert(ignore_permissions=True)
	except Exception:
		# Refused (not a PDF, or it carries a script): the snapshot is kept, without that file.
		frappe.clear_last_message()


def record_snapshot(row, api, parsed) -> str:
	"""A new disclosure makes one snapshot with its two private files. Returns the outcome."""
	if not parsed["figures"] and not parsed["disclosure"]:
		return "No disclosure"
	key = snapshot_key(row.project, parsed)
	if frappe.db.exists(SNAPSHOT, {"snapshot_key": key}):
		return "No new disclosure"
	summary_name, summary = _fetch(api, row.provider_search_id, parsed["summary"])
	disclosure_name, disclosure = _fetch(api, row.provider_search_id, parsed["disclosure"])
	figures = parsed["figures"] or {}
	snapshot = frappe.get_doc(
		{
			"doctype": SNAPSHOT,
			"snapshot_key": key,
			"project": row.project,
			"project_name": frappe.db.get_value("Project", row.project, "project_name") or "",
			"rera_number": row.rera_number,
			"snapshot_date": _today(),
			"disclosed_on": parsed["disclosed_on"] or None,
			"total_units": figures.get("total_units", 0),
			"sold_units": figures.get("sold_units", 0),
			"booked_units": figures.get("booked_units", 0),
			"figures_status": "Parsed" if parsed["figures"] else "Awaiting extraction",
			"search": row.name,
			"summary_file_name": summary_name,
			"disclosure_file_name": disclosure_name,
		}
	)
	snapshot.flags.ignore_permissions = True
	snapshot.insert()
	for filename, content in ((summary_name, summary), (disclosure_name, disclosure)):
		if content is not None:
			_attach(snapshot.name, filename, content)
	return "New snapshot"


def record_answer(row, data, api) -> str:
	"""Record one polled answer on the Market Search row. Returns the outcome (or the failure)."""
	status = str(data.get("status", "")).lower()
	row.finished_at = now_datetime()
	if status == "awaiting_otp":
		# SellOS never answers an OTP (no bypass of an access control): it is recorded for a person.
		row.status, row.coverage, row.follow_up = "Awaiting OTP", "Awaiting OTP", "Manual look"
		row.finished_at = None
		return "Awaiting OTP"
	if status == "failed":
		error = data.get("error") if isinstance(data.get("error"), dict) else {}
		kind = str(error.get("code") or "")
		kind = kind if _KIND.match(kind) else "unknown"
		row.status, row.coverage, row.follow_up, row.failure_kind = "Failed", "Failed", "Manual look", kind
		row.error = scrub(_squash(error.get("message")), runs.api_key())[:140]
		if kind in PARAMETER_FAILURES:
			alert(row, "LegiScore refused the search parameters. Its parameter names may have changed.")
		return "Failed"
	try:
		parsed = parse_result(data, json.loads(row.params or "{}"))
	except ShapeChanged as why:
		row.status, row.coverage, row.follow_up = "Failed", "Failed", "Manual look"
		row.failure_kind, row.error = "response_changed", str(why)[:140]
		alert(row, f"LegiScore answered in a shape SellOS does not know. {why}")
		return "Failed"
	row.status = "Completed"
	if parsed["kind"] == "matches":
		# Several projects: nothing is charged, nothing is guessed. A person chooses from the list.
		row.check_outcome, row.coverage, row.follow_up, row.credits = "Several matches", "", "Manual look", 0
		row.result = json.dumps({"matches": parsed["matches"], "count": parsed["count"]}, sort_keys=True)
	elif parsed["kind"] == "not_found":
		row.check_outcome, row.coverage, row.follow_up = "Not found", "No documents", ""
	else:
		row.check_outcome = record_snapshot(row, api, parsed)
		row.coverage, row.follow_up = (
			("No documents" if row.check_outcome == "No disclosure" else "Complete"),
			"",
		)
	return row.check_outcome


def process_pending(transport=None, sleep=None, clock=None) -> dict:
	"""Poll the RERA checks that are submitted, timed out or awaiting an OTP, and record each answer. A check
	still running after 20 minutes is Not searched, and is polled again on the next call."""
	names = frappe.get_all(
		SEARCH,
		filters={"search_type": SEARCH_TYPE, "status": ["in", list(PENDING)]},
		pluck="name",
		order_by="creation asc",
	)
	counts = {}
	if not names:
		return counts
	api = runs.client(transport)
	if sleep:
		api._sleep = sleep
	if clock:
		api._clock = clock
	for name in names:
		row = frappe.get_doc(SEARCH, name)
		row.flags.ignore_permissions = True
		try:
			data = api.poll(row.provider_search_id)
		except PollTimeout:
			row.status, row.coverage, row.follow_up = "Timed out", "Not searched", "Manual look"
			outcome = "Not searched"
		except LegiScoreError as error:
			row.error = scrub(str(error), runs.api_key())[:140]
			row.save()
			continue
		else:
			outcome = record_answer(row, data, api)
		row.save()
		counts[outcome] = counts.get(outcome, 0) + 1
		if not frappe.flags.in_test:
			frappe.db.commit()  # nosemgrep  # a long job: keep each check as it is recorded
	return counts


# --- what the panel shows ---------------------------------------------------------------------------------------


def list_snapshots(project) -> list[dict]:
	"""One project's dated snapshots, oldest first. Figures only: no party's name, no file."""
	return frappe.get_all(
		SNAPSHOT,
		filters={"project": str(project)},
		fields=[
			"name",
			"project",
			"snapshot_date",
			"disclosed_on",
			"total_units",
			"sold_units",
			"booked_units",
			"figures_status",
		],
		order_by="creation asc, name asc",
		limit=500,
	)


def list_checks(limit=500) -> list[dict]:
	"""Each project with a RERA number: how its latest check went, how many snapshots it has and the latest
	sold and booked figures. A check that matched several projects lists them for a person to choose."""
	projects, _skipped = projects_to_check()
	latest = {}
	for row in frappe.get_all(
		SEARCH,
		filters={"search_type": SEARCH_TYPE},
		fields=[
			"project",
			"status",
			"coverage",
			"check_outcome",
			"follow_up",
			"failure_kind",
			"result",
			"modified",
		],
		order_by="creation asc, name asc",
	):
		latest[row.project] = row
	out = []
	for item in projects[: min(cint(limit) or 500, 1000)]:
		snapshots = list_snapshots(item["project"])
		last = latest.get(item["project"])
		newest = snapshots[-1] if snapshots else None
		out.append(
			{
				"project": item["project"],
				"project_name": item["project_name"],
				"rera_number": item["rera_number"],
				"status": last.status if last else "",
				"outcome": last.check_outcome if last else "",
				"coverage": last.coverage if last else "",
				"follow_up": last.follow_up if last else "",
				"failure_kind": last.failure_kind if last else "",
				"matches": (json.loads(last.result or "{}").get("matches") or [])
				if last and last.check_outcome == "Several matches"
				else [],
				"snapshots": len(snapshots),
				"snapshot_dates": [str(s.snapshot_date) for s in snapshots],
				"sold_units": newest.sold_units if newest else None,
				"booked_units": newest.booked_units if newest else None,
				"disclosed_on": str(newest.disclosed_on) if newest and newest.disclosed_on else None,
			}
		)
	return out
