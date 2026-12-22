"""Listing sources in the web app (SOS-P6-08). A Company Admin sets the sources, schedule, search areas and proxy and
resumes a paused source. A Company Admin or an Agent reviews the candidate listings. Nothing here runs the scraper:
that is the worker's job (sellos.scraper.runner)."""

import re

import frappe
from frappe import _
from frappe.utils import cint, flt

from sellos.access.registry import sellos_api
from sellos.access.roles import AGENT, COMPANY_ADMIN
from sellos.scraper import candidates, facebook, sources
from sellos.scraper.adapters import ADAPTERS

FREQUENCIES = ("Nightly", "Twice a day", "Weekly")
_PROXY = re.compile(r"^(https?|socks5)://[^\s]+$")
SOURCE_FIELDS = ("enabled", "delay_min", "delay_max", "run_cap", "day_cap", "quiet_start", "quiet_end")


def _source_row(src) -> dict:
	return {
		"source_key": src.source_key,
		"label": src.label,
		"enabled": cint(src.enabled),
		"delay_min": src.delay_min,
		"delay_max": src.delay_max,
		"run_cap": src.run_cap,
		"day_cap": src.day_cap,
		"quiet_start": str(src.quiet_start or ""),
		"quiet_end": str(src.quiet_end or ""),
		"status": src.status,
		"pause_reason": src.pause_reason,
		"last_run_on": src.last_run_on,
		"last_result": src.last_result,
		"pages_today": src.pages_today if src.pages_date == frappe.utils.getdate() else 0,
		"health_status": src.health_status,
		"health_detail": src.health_detail,
	}


@sellos_api(COMPANY_ADMIN)
def get_scraper_panel():
	settings = frappe.get_doc("Scraper Settings")
	sources.ensure_sources()
	return {
		"settings": {
			"schedule_frequency": settings.schedule_frequency,
			"run_hour": settings.run_hour,
			"areas": [r.micro_market for r in settings.areas or []],
			"proxy_set": bool(settings.get_password("proxy_url", raise_exception=False)),
			"last_run_started": settings.last_run_started,
		},
		"markets": frappe.get_all(
			"Micro Market",
			filters={"status": "Active"},
			fields=["name", "market_name"],
			order_by="market_name asc",
		),
		"sources": [_source_row(frappe.get_doc("Scraper Source", k)) for k in sorted(ADAPTERS)],
		"runs": frappe.get_all(
			"Scraper Run",
			fields=["name", "source", "status", "started_at", "pages", "new_candidates", "detail"],
			order_by="creation desc",
			limit=10,
		),
		"counts": candidates.list_candidates("New", 0, 1)["counts"],
	}


@sellos_api(COMPANY_ADMIN, methods=["POST"])
def save_scraper_settings(values):
	"""Schedule, search areas and proxy. proxy_url: leave it out to keep it, send "" to clear it."""
	values = dict(values or {})
	settings = frappe.get_doc("Scraper Settings")
	if "schedule_frequency" in values:
		if values["schedule_frequency"] not in FREQUENCIES:
			frappe.throw(_("Choose Nightly, Twice a day or Weekly."))
		settings.schedule_frequency = values["schedule_frequency"]
	if "run_hour" in values:
		hour = cint(values["run_hour"])
		if not 0 <= hour <= 23:
			frappe.throw(_("The hour is from 0 to 23."))
		settings.run_hour = hour
	if "areas" in values:
		picked = list(dict.fromkeys(values["areas"] or []))
		for name in picked:
			if not frappe.db.exists("Micro Market", {"name": name, "status": "Active"}):
				frappe.throw(_("Choose active micro markets only."))
		settings.set("areas", [{"micro_market": n} for n in picked])
	if "proxy_url" in values:
		proxy = (values["proxy_url"] or "").strip()
		if proxy and not _PROXY.match(proxy):
			frappe.throw(_("A proxy address starts with http://, https:// or socks5://."))
		settings.proxy_url = proxy
	settings.save(ignore_permissions=True)
	return get_scraper_panel()["settings"]


@sellos_api(COMPANY_ADMIN, methods=["POST"])
def save_scraper_source(source_key, values):
	"""A source's switch and limits. `resume` (1) takes a paused source back after the cause is dealt with."""
	if source_key not in ADAPTERS:
		frappe.throw(_("Unknown source."))
	values = dict(values or {})
	src = sources.get(source_key)
	for field in SOURCE_FIELDS:
		if field in values:
			src.set(field, values[field] or None if field.startswith("quiet") else values[field])
	src.enabled = cint(src.enabled)
	for field in ("delay_min", "delay_max"):
		src.set(field, flt(src.get(field)))
	if flt(src.delay_min) < 3 or flt(src.delay_max) < flt(src.delay_min):
		frappe.throw(_("The delay is at least 3 seconds, and the second number is not below the first."))
	for field in ("run_cap", "day_cap"):
		src.set(field, cint(src.get(field)))
		if src.get(field) < 1:
			frappe.throw(_("A cap of page loads is at least 1."))
	if cint(values.get("resume")) and src.status == "Paused":
		sources.resume(src)
	src.save(ignore_permissions=True)
	return _source_row(src)


@sellos_api(COMPANY_ADMIN, AGENT)
def list_listing_candidates(status="New", start=0, page_length=50):
	if status not in ("New", "Approved", "Rejected"):
		frappe.throw(_("Choose New, Approved or Rejected."))
	return candidates.list_candidates(status, start, page_length)


RUN_STALE_HOURS = 4


def _running_runs() -> list:
	"""Runs that say Running and started recently; an older one is a run that died, not one going on."""
	since = frappe.utils.add_to_date(frappe.utils.now_datetime(), hours=-RUN_STALE_HOURS)
	return frappe.get_all(
		"Scraper Run", filters={"status": "Running", "started_at": [">", since]}, pluck="name"
	)


@sellos_api(COMPANY_ADMIN, AGENT)
def get_scraper_run_state():
	"""Is a run going, and how the last runs ended: the running state and the result count of "Run now"."""
	return {
		"running": bool(_running_runs()),
		"on": [k for k in sorted(ADAPTERS) if frappe.db.get_value("Scraper Source", k, "enabled")],
		"runs": frappe.get_all(
			"Scraper Run",
			fields=["name", "source", "status", "started_at", "finished_at", "pages", "new_candidates", "detail"],
			order_by="creation desc",
			limit=5,
		),
	}


@sellos_api(COMPANY_ADMIN, AGENT, methods=["POST"])
def run_scraper_now(source_key=None):
	"""Start a live run now, on the long queue and never in this request. It keeps every rule of the schedule: only
	sources a Company Admin switched on (after the portal's terms were reviewed) are run, with their caps, delays,
	quiet window and one session each, through the company's proxy. Returns {"started", "message", "sources"}."""
	if source_key and source_key not in ADAPTERS:
		frappe.throw(_("Unknown source."))
	sources.ensure_sources()
	keys = [
		k
		for k in sorted(ADAPTERS)
		if frappe.db.get_value("Scraper Source", k, "enabled") and (not source_key or k == source_key)
	]
	if not keys:
		return {
			"started": False,
			"sources": [],
			"message": _("No portal is switched on. A Company Admin switches one on under Sources."),
		}
	if _running_runs():
		return {"started": False, "sources": keys, "message": _("A run is already going. Wait for it to end.")}
	frappe.enqueue(
		"sellos.scraper.runner.run_all",
		queue="long",
		timeout=4 * 3600,
		now=bool(frappe.flags.in_test),
		only=keys,
	)
	return {"started": True, "sources": keys, "message": _("The run has started.")}


@sellos_api(COMPANY_ADMIN, AGENT, methods=["POST"])
def approve_listing_candidate(name, kind):
	"""Make a candidate a draft listing or a seller lead. A draft listing is never published by this."""
	return candidates.approve(name, kind)


@sellos_api(COMPANY_ADMIN, AGENT, methods=["POST"])
def reject_listing_candidate(name):
	return candidates.reject(name)


@sellos_api(COMPANY_ADMIN, AGENT, methods=["POST"])
def save_facebook_post(url, text):
	"""SOS-P6-10: save a Facebook group post an agent shared or pasted as a candidate listing in the review queue.
	Nothing is read from Facebook: the link and the text are what the agent brought."""
	return facebook.save_post(url, text)
