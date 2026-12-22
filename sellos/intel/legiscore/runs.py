"""Settings, budget and runs of the market data source (SOS-P3-14). Control site, Platform Admin only.

Nothing is spent that the settings do not allow. A run is checked before anything is submitted: its estimate
(new searches times the credits per search) must be within the per run cap and, with the month's spend
already recorded in Market Search, within the monthly budget. A budget or cap of 0 allows nothing. The
Platform Admin sees the estimate and confirms it; a scheduled run is checked the same way and has no one to
ask, so it simply stops where the settings stop it.
"""

import json

import frappe
from frappe import _
from frappe.utils import get_first_day, now_datetime, today

from sellos.intel.legiscore.client import (
	AmbiguousName,
	LegiScoreClient,
	LegiScoreError,
	PollTimeout,
	idempotency_key,
	scrub,
)

SETTINGS = "Market Data Settings"
SEARCH = "Market Search"
SEARCH_FIELDS = ("district", "tahsil", "village", "survey_number", "cts_number", "project_name")


def mask(key) -> str:
	"""Only the last four characters: ****abcd."""
	key = key or ""
	return "*" * 8 + key[-4:] if len(key) >= 4 else ("*" * 8 if key else "")


def _doc():
	return frappe.get_doc(SETTINGS)


def api_key() -> str:
	return _doc().get_password("legiscore_api_key", raise_exception=False) or ""


def month_spend() -> int:
	month = get_first_day(today())
	return int(
		frappe.db.sql("select coalesce(sum(credits), 0) from `tabMarket Search` where month = %s", (month,))[
			0
		][0]
		or 0
	)


def state() -> dict:
	"""What the panel shows. The key appears only as its mask."""
	doc = _doc()
	key = doc.get_password("legiscore_api_key", raise_exception=False) or ""
	budget = int(doc.monthly_credit_budget or 0)
	spent = month_spend()
	return {
		"key_set": bool(key),
		"key_masked": mask(key),
		"balance": doc.credit_balance if doc.balance_read_at else None,
		"spendable": doc.credit_spendable if doc.balance_read_at else None,
		"balance_read_at": str(doc.balance_read_at) if doc.balance_read_at else None,
		"monthly_budget": budget,
		"per_run_cap": int(doc.per_run_cap or 0),
		"credits_per_search": int(doc.credits_per_search or 0),
		"month_spend": spent,
		"month_remaining": max(budget - spent, 0),
		"rera_schedule": doc.rera_schedule or "Off",
		"rera_last_run": str(doc.rera_last_run) if doc.rera_last_run else None,
		"rera_last_result": doc.rera_last_result or "",
	}


RERA_SCHEDULES = ("Off", "Daily", "Weekly", "Monthly")


def save_settings(
	api_key=None, monthly_budget=None, per_run_cap=None, credits_per_search=None, rera_schedule=None
) -> dict:
	doc = _doc()
	if rera_schedule not in (None, ""):
		if rera_schedule not in RERA_SCHEDULES:
			frappe.throw(_("Choose Off, Daily, Weekly or Monthly."), frappe.ValidationError)
		doc.rera_schedule = rera_schedule
	for field, value in (
		("monthly_credit_budget", monthly_budget),
		("per_run_cap", per_run_cap),
		("credits_per_search", credits_per_search),
	):
		if value in (None, ""):
			continue
		try:
			number = int(value)
		except (TypeError, ValueError):
			number = -1
		if number < 0:
			frappe.throw(_("Enter a whole number of credits, 0 or more."), frappe.ValidationError)
		setattr(doc, field, number)
	key = (api_key or "").strip()
	if key:
		if len(key) < 8 or any(ch.isspace() for ch in key):
			frappe.throw(_("That does not look like an API key."), frappe.ValidationError)
		doc.legiscore_api_key = key
	doc.flags.ignore_permissions = True
	doc.save()
	return state()


def require_key() -> str:
	"""The saved key, or the plain refusal. Every Estimate asks first, so no spend confirmation is ever shown
	for a run that could not be made (F29)."""
	key = api_key()
	if not key:
		frappe.throw(_("Save the LegiScore API key first."), frappe.ValidationError)
	return key


def client(transport=None) -> LegiScoreClient:
	return LegiScoreClient(require_key(), transport=transport)


def _fail(error: LegiScoreError):
	frappe.throw(_(scrub(str(error), api_key())), frappe.ValidationError)


def read_balance(transport=None) -> dict:
	"""Read `GET /search/credits` and keep it with the time it was read."""
	try:
		got = client(transport).credits()
	except LegiScoreError as error:
		_fail(error)
	doc = _doc()
	doc.credit_balance = got["balance"]
	doc.credit_spendable = got["spendable"]
	doc.balance_read_at = now_datetime()
	doc.flags.ignore_permissions = True
	doc.save()
	return state()


def clean_searches(searches, fields=SEARCH_FIELDS) -> list[dict]:
	"""Known fields only, text only (a whole number stays a number), no duplicates, in the order given."""
	if isinstance(searches, str):
		searches = json.loads(searches or "[]")
	out, seen = [], set()
	for item in searches or []:
		params = {
			k: item[k] if isinstance(item[k], int) else " ".join(str(item[k]).split())[:200]
			for k in fields
			if item.get(k) not in (None, "")
		}
		if not params:
			frappe.throw(_("Each search needs a place or a number."), frappe.ValidationError)
		key = idempotency_key(params)
		if key not in seen:
			seen.add(key)
			out.append(params)
	if not out:
		frappe.throw(_("Add at least one search."), frappe.ValidationError)
	return out


def _new_searches(searches, salt=""):
	known = set(
		frappe.get_all(
			SEARCH,
			filters={"idempotency_key": ["in", [idempotency_key(s, salt) for s in searches]]},
			pluck="idempotency_key",
		)
	)
	return [s for s in searches if idempotency_key(s, salt) not in known]


def estimate(searches, fields=SEARCH_FIELDS, salt="") -> dict:
	"""The credits of the searches not yet made, and the reason the run is refused, if it is. Submits nothing."""
	require_key()
	searches = clean_searches(searches, fields)
	new = _new_searches(searches, salt)
	doc = _doc()
	per = int(doc.credits_per_search or 0)
	credits = per * len(new)
	cap = int(doc.per_run_cap or 0)
	budget = int(doc.monthly_credit_budget or 0)
	spent = month_spend()
	reason = ""
	if credits and not budget:
		reason = _("The monthly credit budget is 0, so nothing may be spent. Set a budget first.")
	elif credits and not cap:
		reason = _("The per run cap is 0, so nothing may be spent. Set a cap first.")
	elif credits > cap:
		reason = _("This run would spend {0} credits, over the per run cap of {1}.").format(credits, cap)
	elif spent + credits > budget:
		reason = _(
			"This run would take the month's spend to {0} credits, over the monthly budget of {1}."
		).format(spent + credits, budget)
	return {
		"searches": len(searches),
		"new_searches": len(new),
		"already_made": len(searches) - len(new),
		"credits": credits,
		"refused": bool(reason),
		"reason": str(reason),
	}


def start_run(
	searches,
	confirmed_credits=None,
	scheduled=False,
	transport=None,
	fields=SEARCH_FIELDS,
	meta=None,
	salt="",
) -> dict:
	"""Submit the searches not yet made. Refused before anything is submitted when over the cap or the budget,
	or when the person has not confirmed the estimate (a scheduled run is the one run with no one to ask)."""
	searches = clean_searches(searches, fields)
	got = estimate(searches, fields, salt)
	if got["refused"]:
		frappe.throw(got["reason"], frappe.ValidationError)
	if not scheduled and (confirmed_credits is None or int(confirmed_credits) != got["credits"]):
		frappe.throw(
			_("Confirm the estimate of {0} credits to run.").format(got["credits"]), frappe.ValidationError
		)
	api = client(transport)
	per = int(_doc().credits_per_search or 0)
	made = []
	for params in _new_searches(searches, salt):
		try:
			sent = api.submit(params, salt)
		except LegiScoreError as error:
			_fail(error)
		row = frappe.get_doc(
			{
				"doctype": SEARCH,
				"idempotency_key": sent["idempotency_key"],
				"provider_search_id": sent["id"],
				"status": "Submitted",
				"credits": per,
				"month": get_first_day(today()),
				"submitted_at": now_datetime(),
				"params": json.dumps(params, sort_keys=True),
				**((meta or {}).get(sent["idempotency_key"]) or {}),
			}
		)
		row.flags.ignore_permissions = True
		row.insert()
		if not frappe.flags.in_test:
			frappe.db.commit()  # nosemgrep  # the credits are spent: keep the record whatever happens next
		made.append(row.name)
	return {"submitted": len(made), "credits": got["credits"], "searches": made}


def poll_pending(transport=None, sleep=None, clock=None) -> dict:
	"""Poll every search that is submitted or timed out until it completes, fails, or 20 minutes pass. A
	search still running then is recorded as timed out and is polled again on the next call."""
	# An Index II search (search_type set) is read by sellos.intel.legiscore.index2, which also stores its rows.
	rows = frappe.get_all(
		SEARCH,
		filters={"status": ["in", ["Submitted", "Timed out"]], "search_type": ["is", "not set"]},
		fields=["name", "provider_search_id"],
	)
	if not rows:
		return {"completed": 0, "failed": 0, "timed_out": 0}
	api = client(transport)
	if sleep:
		api._sleep = sleep
	if clock:
		api._clock = clock
	counts = {"completed": 0, "failed": 0, "timed_out": 0}
	for row in rows:
		doc = frappe.get_doc(SEARCH, row.name)
		doc.flags.ignore_permissions = True
		try:
			data = api.poll(row.provider_search_id)
		except PollTimeout:
			doc.status = "Timed out"
			counts["timed_out"] += 1
		except LegiScoreError as error:
			doc.error = scrub(str(error), api_key())[:140]
			doc.save()
			continue
		else:
			failed = str(data.get("status")).lower() == "failed"
			doc.status = "Failed" if failed else "Completed"
			if str(data.get("status")).lower() == "awaiting_otp":
				doc.status = "Awaiting OTP"
			doc.result = json.dumps(data.get("result") or {}, sort_keys=True)
			doc.finished_at = now_datetime()
			counts["failed" if failed else "completed"] += 1
		doc.save()
	if not frappe.flags.in_test:
		frappe.db.commit()  # nosemgrep
	return counts


def scheduled_run(searches, transport=None) -> dict:
	"""A scheduled run: the same cap and budget, no one to confirm. Spends nothing the settings do not allow,
	and says so instead of failing."""
	try:
		sent = start_run(searches, scheduled=True, transport=transport)
	except frappe.ValidationError as error:
		return {"submitted": 0, "credits": 0, "searches": [], "refused": str(error)}
	return sent


def lookup_place(kind, name, parent=None, transport=None) -> dict:
	try:
		matches = client(transport).lookup(kind, name, parent)
	except LegiScoreError as error:
		_fail(error)
	return {"matches": matches, "ambiguous": len(matches) > 1}


def resolve_place(kind, name, parent=None, transport=None) -> dict:
	try:
		return {"place": client(transport).resolve(kind, name, parent), "matches": []}
	except AmbiguousName as error:
		return {"place": None, "matches": error.matches}
	except LegiScoreError as error:
		_fail(error)
