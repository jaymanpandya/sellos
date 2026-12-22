"""The LegiScore adapter for Maharashtra Index II, search type `index2_property` (SOS-P3-15).

It runs per building, from the building's CTS numbers, one year at a time, behind SOS-P3-01's source adapter
interface (`Index2Adapter`) and through SOS-P3-14's client and guard (`sellos.intel.legiscore.runs`): the
Idempotency-Key, the confirmed estimate, the monthly budget and the per run cap. Control site only.

* **Buildings.** `buildings_to_search` reads the Platform Building master when it holds India buildings with
  CTS numbers (SOS-P3-04, SOS-P3-04A), and otherwise the fixture list `fixtures/index2_buildings.json`, in the
  same shape (name, market, cts, village, tahsil, district, country).
* **One search.** `property_no` (the CTS number, at most 40 characters), `year_from`, and the district, tahsil and
  village found by name through the lookups, never enumerated. A Mumbai building uses the Mumbai tab with
  `area_name` (English, at most 80 characters) and `mumbai_district` Mumbai Suburban where it applies.
* **One row per document.** Each registered document is one Raw Transaction (SOS-P3-02) with its building, CTS
  number, year and search id. Its Index II abstract PDF is a private file linked to the row, or the row says it
  is withheld (410). A re-run stores nothing new and submits nothing new (the same search has the same key).
* **Coverage, never guessed.** A year that timed out is Not searched, never zero documents. A search that
  returned the 25 document cap (or says there are more) is Truncated, never Complete, and is queued for a
  narrower search. A search that found nothing is No documents. A failed search records its kind.
* **Shape.** The docs do not name every field, so the result is checked before anything is stored. A result or
  a failure that does not have the shape read from the saved responses stores nothing and alerts every Platform
  Admin.
* **Parties.** Buyer and seller names go to Party Name (SOS-P3-12) only. They are not in the raw record, the
  Market Search answer, the file name or anything a company site receives.
* **No bypass.** Nothing here solves a captcha or answers an OTP: an `awaiting_otp` search is recorded as such.
"""

import json
import re
from pathlib import Path

import frappe
from frappe import _
from frappe.utils import cint

from sellos.intel import adapters, party_names, raw_store
from sellos.intel.adapters import Batch, RecordError, SourceAdapter, SourceError
from sellos.intel.legiscore import runs
from sellos.intel.legiscore.client import (
	AmbiguousName,
	DocumentWithheld,
	LegiScoreError,
	PollTimeout,
	idempotency_key,
	scrub,
)

SEARCH_TYPE = "index2_property"
SOURCE_NAME = "LegiScore Index II"
PARAM_FIELDS = (
	"search_type",
	"tab",
	"property_no",
	"year_from",
	"area_name",
	"mumbai_district",
	"district",
	"tahsil",
	"village",
)
PROPERTY_NO_MAX = 40
AREA_NAME_MAX = 80
DOCUMENT_CAP = 25
MUMBAI_SUBURBAN = "Mumbai Suburban"
FIXTURE_LIST = Path(__file__).resolve().parent.parent / "fixtures" / "index2_buildings.json"
PENDING = ("Submitted", "Timed out", "Awaiting OTP")
PARAMETER_FAILURES = ("invalid_parameters", "validation_error", "unprocessable_entity")
_TIMEOUT_NOTE = re.compile(r"time[\s-]?out|timed out", re.I)
_FILE_NAME = re.compile(r"^[A-Za-z0-9._-]{1,120}\.pdf$")
_KIND = re.compile(r"^[a-z0-9_]{1,40}$")
SEARCH = "Market Search"
RAW = "Raw Transaction"


class ShapeChanged(Exception):
	"""A result does not have the shape read from the saved responses. Nothing is stored; an alert is raised."""


class Skipped(Exception):
	"""A building or CTS number that cannot be searched, with the reason a person reads."""


def _squash(value) -> str:
	return " ".join(str(value or "").split())


# --- the adapter, behind SOS-P3-01's interface ---------------------------------------------------------------


def canonical_record(document, building, cts_number, year) -> dict:
	"""One document of a result as a raw record: the canonical fields of SOS-P3-02 (no parties) and, beside them, what
	the row keeps (the parties are read by the caller and go to Party Name only)."""
	date, number = _squash(document.get("registered_on")), _squash(document.get("document_no"))
	office = _squash(document.get("sro_office"))
	return {
		"source_record_id": f"idx2:{office}:{number}:{date}"[:140] if number and date else "",
		"registration_date": date,
		"document_type": _squash(document.get("document_type")),
		"sro_office": office,
		"district": _squash(building.get("district")),
		"locality": _squash(building.get("village")),
		"property_description": _squash(document.get("property_description")),
		"survey_number": cts_number,
	}


@adapters.register
class Index2Adapter(SourceAdapter):
	"""`config["records"]` is the raw records of one search result. An Index II search spends credits and is
	confirmed by a person, so this adapter never runs from a schedule: it has nothing to fetch on its own."""

	kind = SOURCE_NAME

	def fetch_batch(self, cursor=None) -> Batch:
		records = self.config.get("records")
		if records is None:
			raise SourceError("Index II searches are run from the Market data panel, never on a schedule.")
		return Batch(records=list(records))

	def map_fields(self, raw) -> dict:
		return adapters.to_canonical(raw)


# --- the buildings and the parameters --------------------------------------------------------------------------


def buildings_to_search() -> list[dict]:
	"""India buildings with CTS numbers: the platform master when it has any, otherwise the fixture list."""
	rows = []
	if frappe.db.exists("DocType", "Platform Building"):
		for row in frappe.get_all(
			"Platform Building",
			filters={"cts_numbers": ["is", "set"]},
			fields=["building_name", "area_name", "cts_numbers", "village", "tahsil", "district", "country"],
			order_by="creation asc",
		):
			if row.country not in (None, "", "India"):
				continue
			rows.append(
				{
					"name": row.building_name,
					"market": row.area_name,
					"cts": [c for c in (_squash(x) for x in (row.cts_numbers or "").splitlines()) if c],
					"village": row.village,
					"tahsil": row.tahsil,
					"district": row.district,
					"country": "India",
				}
			)
	if rows:
		return rows
	data = json.loads(FIXTURE_LIST.read_text(encoding="utf-8"))
	return list(data["buildings"])


def is_mumbai(building) -> bool:
	return _squash(building.get("district")).casefold().startswith("mumbai")


def build_params(api, building, cts_number, year, cache=None) -> dict:
	"""The parameters of one search, or `Skipped` with the reason. The place is resolved by name, never listed."""
	cache = {} if cache is None else cache
	cts_number = _squash(cts_number)
	if not cts_number:
		raise Skipped("The building has no CTS number.")
	if len(cts_number) > PROPERTY_NO_MAX:
		raise Skipped(f"The CTS number is longer than {PROPERTY_NO_MAX} characters.")
	params = {"search_type": SEARCH_TYPE, "property_no": cts_number, "year_from": cint(year)}
	if is_mumbai(building):
		area = _squash(building.get("village") or building.get("market"))
		if not area or not area.isascii():
			raise Skipped("A Mumbai search needs the area name in English.")
		if len(area) > AREA_NAME_MAX:
			raise Skipped(f"The area name is longer than {AREA_NAME_MAX} characters.")
		params.update({"tab": "mumbai", "area_name": area})
		if _squash(building.get("district")).casefold() == MUMBAI_SUBURBAN.casefold():
			params["mumbai_district"] = MUMBAI_SUBURBAN
		return params
	parent = None
	for kind in ("district", "tahsil", "village"):
		name = _squash(building.get(kind))
		if not name:
			raise Skipped(f"The building has no {kind}.")
		key = (kind, name.casefold(), parent)
		if key not in cache:
			try:
				cache[key] = api.resolve(kind, name, parent)["id"]
			except AmbiguousName:
				raise Skipped(f"More than one {kind} is called {name}. Choose one.") from None
			except LegiScoreError as error:
				raise Skipped(str(error)) from None
		parent = cache[key]
		params[kind] = parent
	return params


def plan(years, api=None, buildings=None, transport=None):
	"""(searches, meta, skipped) for every building, CTS number and year. `meta` carries the building, CTS number and
	year of each search by its idempotency key, so the Market Search row records them."""
	api = api or runs.client(transport)
	if isinstance(years, str):
		years = json.loads(years or "[]")
	years = sorted({cint(y) for y in years or [] if 1990 <= cint(y) <= 2100})
	if not years:
		frappe.throw(_("Choose at least one year."), frappe.ValidationError)
	searches, meta, skipped, cache = [], {}, [], {}
	for building in buildings if buildings is not None else buildings_to_search():
		for cts in building.get("cts") or []:
			for year in years:
				try:
					params = build_params(api, building, cts, year, cache)
				except Skipped as why:
					skipped.append(
						{"building": building["name"], "cts_number": cts, "year": year, "reason": str(why)}
					)
					continue
				params = runs.clean_searches([params], PARAM_FIELDS)[0]
				key = idempotency_key(params)
				if key not in meta:
					searches.append(params)
					meta[key] = {
						"search_type": SEARCH_TYPE,
						"building": _squash(building["name"])[:140],
						"cts_number": _squash(cts),
						"year": year,
					}
	return searches, meta, skipped


def estimate_run(years, transport=None, buildings=None) -> dict:
	"""The credits of the searches not yet made, and why the run is refused if it is. Submits nothing."""
	runs.require_key()
	searches, _meta, skipped = plan(years, transport=transport, buildings=buildings)
	if not searches:
		return {
			"searches": 0,
			"new_searches": 0,
			"already_made": 0,
			"credits": 0,
			"refused": False,
			"reason": "",
			"skipped": skipped,
		}
	return {**runs.estimate(searches, PARAM_FIELDS), "skipped": skipped}


def start_run(years, confirmed_credits=None, scheduled=False, transport=None, buildings=None) -> dict:
	"""Submit the searches not yet made, through SOS-P3-14's guard. A run over the cap or the budget, or one that
	the person has not confirmed, submits nothing. Re-running the same years submits nothing."""
	searches, meta, skipped = plan(years, transport=transport, buildings=buildings)
	if not searches:
		frappe.throw(_("There is nothing to search."), frappe.ValidationError)
	sent = runs.start_run(
		searches, confirmed_credits, scheduled=scheduled, transport=transport, fields=PARAM_FIELDS, meta=meta
	)
	return {**sent, "skipped": skipped}


# --- reading the answers ---------------------------------------------------------------------------------------


def parse_result(data, sent) -> dict:
	"""The documents, `found`, the record count and the note of a completed search, or `ShapeChanged`."""
	result = data.get("result") if isinstance(data, dict) else None
	if not isinstance(result, dict) or not isinstance(result.get("documents"), list):
		raise ShapeChanged("The result has no list of documents.")
	count = result.get("record_count")
	if isinstance(count, bool) or not isinstance(count, int):
		raise ShapeChanged("The result has no record count.")
	if not isinstance(result.get("found", bool(count)), bool):
		raise ShapeChanged("The result's found is not true or false.")
	echoed = data.get("params")
	if isinstance(echoed, dict) and any(k not in echoed for k in sent):
		raise ShapeChanged("LegiScore no longer uses the parameter names SellOS sends.")
	documents = result["documents"]
	for document in documents:
		if not isinstance(document, dict) or not isinstance(document.get("filename"), str):
			raise ShapeChanged("A document has no file name.")
		record = canonical_record(document, {}, "", 0)
		try:
			adapters.to_canonical(record)
		except RecordError as error:
			raise ShapeChanged(f"A document cannot be read: {error}.") from None
	return {
		"documents": documents,
		"found": bool(result.get("found", bool(count))),
		"count": count,
		"note": _squash(result.get("note"))[:300],
	}


def coverage_of(parsed) -> tuple[str, str]:
	"""(coverage, follow up). Never infers zero from a timeout, and never calls a capped search complete."""
	docs = parsed["documents"]
	if not docs and not parsed["found"] and _TIMEOUT_NOTE.search(parsed["note"]):
		return "Not searched", "Manual look"
	if len(docs) >= DOCUMENT_CAP or parsed["count"] > len(docs):
		return "Truncated", "Narrower search"
	if not docs:
		return "No documents", ""
	return "Complete", ""


def ensure_source() -> str:
	if not frappe.db.exists("Market Source", SOURCE_NAME):
		frappe.get_doc(
			{
				"doctype": "Market Source",
				"source_name": SOURCE_NAME,
				"adapter": SOURCE_NAME,
				"enabled": 0,
				"frequency": "Daily",
			}
		).insert(ignore_permissions=True)
	return SOURCE_NAME


def _building(name) -> dict:
	return next((b for b in buildings_to_search() if _squash(b["name"]) == name), {})


def _attach(raw_name, filename, content):
	frappe.get_doc(
		{
			"doctype": "File",
			"file_name": filename,
			"content": content,
			"is_private": 1,
			"attached_to_doctype": RAW,
			"attached_to_name": raw_name,
		}
	).insert(ignore_permissions=True)


def ingest(row, api, parsed) -> dict:
	"""Store one raw row per document, its abstract and its parties. Returns the counts."""
	ensure_source()
	building = _building(row.building)
	adapter = Index2Adapter({"records": []})
	counts = {"stored": 0, "withheld": 0}
	for document in parsed["documents"]:
		record = canonical_record(document, building, row.cts_number, row.year)
		mapped = adapter.map_fields(record)
		key = raw_store.dedupe_key(SOURCE_NAME, raw_store.record_hash(raw_store.received_record(record)))
		if frappe.db.exists(RAW, key):
			continue
		filename, content, status = _fetch_abstract(api, row.provider_search_id, document)
		extra = {
			"building": row.building,
			"cts_number": row.cts_number,
			"year": row.year,
			"search_id": row.provider_search_id,
			"abstract_status": status,
		}
		if raw_store.store(SOURCE_NAME, [(record, mapped, extra)]):
			if content is not None:
				try:
					_attach(key, filename, content)
				except Exception:
					# The file was refused (not a PDF, or it carries a script): the row says so.
					frappe.db.set_value(RAW, key, "abstract_status", "Not fetched", update_modified=False)
					status = "Not fetched"
			counts["withheld"] += 1 if status == "Withheld" else 0
			counts["stored"] += 1
		party_names.store_party_names(
			mapped["source_record_id"], document.get("buyer"), document.get("seller")
		)
	return counts


def _fetch_abstract(api, search_id, document):
	"""(file name, bytes or None, status): Stored, Withheld or Not fetched."""
	filename = document["filename"]
	if document.get("withheld") is True:
		return filename, None, "Withheld"
	if not _FILE_NAME.match(filename):
		return filename, None, "Not fetched"
	try:
		return filename, api.document(search_id, filename), "Stored"
	except DocumentWithheld:
		return filename, None, "Withheld"
	except LegiScoreError:
		return filename, None, "Not fetched"


def alert(row, reason) -> int:
	"""Tell every enabled Platform Admin that a search needs attention. Once per search and person."""
	from sellos.crm import notifications
	from sellos.intel import runner

	sent = 0
	for user in runner._platform_admins():
		made = notifications.notify(
			user,
			runner.MARKET_RUN_FAILED,
			f"LegiScore Index II search needs attention: {row.building} {row.year}",
			message=reason,
			dedupe_key=f"index2-search:{row.name}:{user}",
		)
		sent += 1 if made else 0
	return sent


def record_answer(row, data, api) -> str:
	"""Record one polled answer on the Market Search row. Returns the coverage."""
	status = str(data.get("status", "")).lower()
	row.finished_at = frappe.utils.now_datetime()
	if status == "awaiting_otp":
		# SellOS never answers an OTP (no bypass of an access control): it is recorded for a person.
		row.status, row.coverage, row.follow_up = "Awaiting OTP", "Awaiting OTP", "Manual look"
		row.finished_at = None
	elif status == "failed":
		error = data.get("error") if isinstance(data.get("error"), dict) else {}
		kind = str(error.get("code") or "")
		kind = kind if _KIND.match(kind) else "unknown"
		row.status, row.coverage, row.follow_up, row.failure_kind = "Failed", "Failed", "Manual look", kind
		row.error = scrub(_squash(error.get("message")), runs.api_key())[:140]
		if kind in PARAMETER_FAILURES:
			alert(row, "LegiScore refused the search parameters. Its parameter names may have changed.")
	else:
		try:
			parsed = parse_result(data, json.loads(row.params or "{}"))
		except ShapeChanged as why:
			row.status, row.coverage, row.follow_up = "Failed", "Failed", "Manual look"
			row.failure_kind, row.error = "response_changed", str(why)[:140]
			alert(row, f"LegiScore answered in a shape SellOS does not know. {why}")
			return row.coverage
		counts = ingest(row, api, parsed)
		row.status = "Completed"
		row.coverage, row.follow_up = coverage_of(parsed)
		row.documents_found = len(parsed["documents"])
		row.documents_stored = counts["stored"]
		row.documents_withheld = counts["withheld"]
		row.error = parsed["note"][:140] if row.coverage in ("Not searched", "Truncated") else ""
		# Counts and file names only: no party name, no description.
		row.result = json.dumps(
			{
				"found": parsed["found"],
				"record_count": parsed["count"],
				"documents": [
					{"filename": d["filename"], "withheld": bool(d.get("withheld"))}
					for d in parsed["documents"]
				],
			},
			sort_keys=True,
		)
	return row.coverage


def process_pending(transport=None, sleep=None, clock=None) -> dict:
	"""Poll the Index II searches that are submitted, timed out or awaiting an OTP, and record each answer. A search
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
			coverage = row.coverage
		except LegiScoreError as error:
			row.error = scrub(str(error), runs.api_key())[:140]
			row.save()
			continue
		else:
			coverage = record_answer(row, data, api)
		row.save()
		counts[coverage] = counts.get(coverage, 0) + 1
		if not frappe.flags.in_test:
			frappe.db.commit()  # nosemgrep  # a long job: keep each search as it is recorded
	return counts


def list_searches(limit=500) -> list[dict]:
	"""The Index II searches for the panel: what was searched and how far it got. No party name, no file."""
	return frappe.get_all(
		SEARCH,
		filters={"search_type": SEARCH_TYPE},
		fields=[
			"name",
			"building",
			"cts_number",
			"year",
			"status",
			"coverage",
			"follow_up",
			"failure_kind",
			"documents_found",
			"documents_stored",
			"documents_withheld",
			"modified",
		],
		order_by="building asc, cts_number asc, year asc",
		limit=min(cint(limit) or 500, 1000),
	)
