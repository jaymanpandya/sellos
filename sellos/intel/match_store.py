"""Run the matcher over the normalised transactions and keep what it finds (SOS-P3-05).

On the control site, like the rest of the market data. `match_pending` gives each Normalised Transaction that has
no Transaction Match one: Matched (a building and its confidence), or Review (the best building, if any, its
confidence and the evidence). A record the matcher is not sure of waits in the review queue. A reviewer's
decision (`decide`) is saved as a Match Decision under the record's decision key, applied to the record, and
reused: every Review record with the same key is settled the same way now, and every later record with that key
gets the decision instead of a guess. The candidate buildings are the Platform Building master, which a Platform
Admin curates; the matcher reads no party's name.
"""

import frappe
from frappe import _
from frappe.utils import now_datetime

from sellos.intel import matcher

NORMAL = "Normalised Transaction"
MATCH = "Transaction Match"
DECISION = "Match Decision"
PLATFORM = "Platform Building"
BATCH = 500
RECORD_FIELDS = ("survey_number", "locality_en", "district_en", "property_description_en")


def candidates() -> list[dict]:
	"""The platform buildings, in the shape the matcher reads."""
	rows = frappe.get_all(
		PLATFORM,
		fields=[
			"name",
			"building_name",
			"area_name",
			"cts_numbers",
			"village",
			"tahsil",
			"district",
			"rera_number",
		],
	)
	return [
		{
			"id": r.name,
			"building_name": r.building_name,
			"area_name": r.area_name,
			"cts_numbers": [line for line in (r.cts_numbers or "").splitlines() if line.strip()],
			"village": r.village,
			"tahsil": r.tahsil,
			"district": r.district,
			"rera_number": r.rera_number,
		}
		for r in rows
	]


def _record(name) -> dict:
	return frappe.db.get_value(NORMAL, name, list(RECORD_FIELDS), as_dict=True)


def _write(name, values):
	if frappe.db.exists(MATCH, name):
		doc = frappe.get_doc(MATCH, name)
		doc.update(values)
		doc.save(ignore_permissions=True)
	else:
		frappe.get_doc({"doctype": MATCH, "raw_transaction": name, **values}).insert(ignore_permissions=True)


def match_one(name, buildings=None) -> str:
	"""Match one normalised record and save the result. A reviewer's decision for its key is used before the
	matcher. Returns the status."""
	record = _record(name)
	key = matcher.decision_key(record)
	now = now_datetime()
	common = {"decision_key": key, "matcher_version": matcher.MATCHER_VERSION, "matched_at": now}
	decision = (
		frappe.db.get_value(DECISION, key, ["platform_building", "decided_by", "decided_on"], as_dict=True)
		if key
		else None
	)
	if decision:
		status = matcher.MATCHED if decision.platform_building else matcher.NO_BUILDING
		values = {
			**common,
			"status": status,
			"platform_building": decision.platform_building or "",
			"confidence": 1.0,
			"basis": "Reviewer decision",
			"runner_up": "",
			"runner_up_confidence": 0,
			"decided_by": decision.decided_by,
			"decided_on": decision.decided_on,
		}
	else:
		result = matcher.match(record, candidates() if buildings is None else buildings)
		status = result.status
		values = {
			**common,
			"status": status,
			"platform_building": result.building,
			"confidence": result.confidence,
			"basis": "; ".join(result.basis),
			"runner_up": result.runner_up,
			"runner_up_confidence": result.runner_up_confidence,
			"decided_by": "",
			"decided_on": None,
		}
	_write(name, values)
	return status


def match_pending(force=False, limit=BATCH) -> dict:
	"""Match up to `limit` normalised records with no match yet (all of them with `force`, to repeat the work
	after the rules change). Returns the counts by status."""
	done = set() if force else set(frappe.get_all(MATCH, pluck="name"))
	buildings = candidates()
	counts = {matcher.MATCHED: 0, matcher.REVIEW: 0, matcher.NO_BUILDING: 0}
	total = 0
	for name in frappe.get_all(NORMAL, pluck="name", order_by="creation asc, name asc"):
		if name in done:
			continue
		counts[match_one(name, buildings)] += 1
		total += 1
		if total >= limit:
			break
	return counts


def decide(raw_transaction, platform_building=None) -> dict:
	"""A reviewer says which building a record is for, or none (`platform_building` empty). It is saved as a
	decision under the record's key, set on the record, and applied to every other record waiting in Review
	with the same key. Returns how many records it settled."""
	if not frappe.db.exists(MATCH, raw_transaction):
		frappe.throw(_("There is no match for that record."))
	if platform_building and not frappe.db.exists(PLATFORM, platform_building):
		frappe.throw(_("Choose a building from the platform master."))
	key = frappe.db.get_value(MATCH, raw_transaction, "decision_key")
	now = now_datetime()
	by = frappe.session.user
	if key:
		values = {
			"platform_building": platform_building or "",
			"decided_by": by,
			"decided_on": now,
			"raw_transaction": raw_transaction,
		}
		if frappe.db.exists(DECISION, key):
			doc = frappe.get_doc(DECISION, key)
			doc.update(values)
		else:
			doc = frappe.get_doc({"doctype": DECISION, "decision_key": key, **values})
		doc.save(ignore_permissions=True, ignore_version=False)  # every change is tracked, under test too
	names = [raw_transaction]
	if key:
		names += frappe.get_all(
			MATCH,
			filters={"decision_key": key, "status": matcher.REVIEW, "name": ["!=", raw_transaction]},
			pluck="name",
		)
	for name in names:
		_write(
			name,
			{
				"status": matcher.MATCHED if platform_building else matcher.NO_BUILDING,
				"platform_building": platform_building or "",
				"confidence": 1.0,
				"basis": "Reviewer decision",
				"runner_up": "",
				"runner_up_confidence": 0,
				"decided_by": by,
				"decided_on": now,
			},
		)
	return {"settled": len(names)}


def review_queue(start=0, page_length=50) -> dict:
	"""One page of the records waiting for a reviewer, least sure first, with what a reviewer needs to decide."""
	start = max(int(start or 0), 0)
	page_length = min(max(int(page_length or 50), 1), 200)
	rows = frappe.get_all(
		MATCH,
		filters={"status": matcher.REVIEW},
		fields=["name", "platform_building", "confidence", "basis", "runner_up", "runner_up_confidence"],
		order_by="confidence asc, name asc",
		start=start,
		page_length=page_length + 1,
	)
	more = len(rows) > page_length
	rows = rows[:page_length]
	for row in rows:
		row.update(_record(row.pop("name")) or {})
		for field in ("platform_building", "runner_up"):
			row[f"{field}_name"] = (
				frappe.db.get_value(PLATFORM, row[field], "building_name") if row[field] else ""
			)
	return {"rows": rows, "has_more": more}
