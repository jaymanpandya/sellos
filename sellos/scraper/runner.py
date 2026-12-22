"""The scraper run (SOS-P6-08), on the worker and never in a web request.

`run_scheduled` (hourly hook) starts `run_all` when the company's schedule says a run is due. `run_all` takes each
switched on source in turn, and `run_source` visits the company's places (micro markets and buildings) politely:
a random delay between page loads, a cap per run and per day, one session per source, a quiet window, exponential
backoff on 429 and 403, and a pause with an alert when the portal keeps blocking. A captcha or a login wall stops
the source ("blocked by the portal") and the run goes on to the next one. Nothing is solved, signed in or bypassed.
"""

import random
import time
from datetime import datetime, timedelta

import frappe
from frappe.utils import now_datetime

from sellos.scraper import candidates, health, limits, sources
from sellos.scraper.adapters import ADAPTERS
from sellos.scraper.fetch import FetchError
from sellos.scraper.scope import build_scope, match_place, rotate

BLOCKED = "Blocked by the portal"


class _Stop(Exception):
	def __init__(self, status, detail, pause_reason=None, kind=None):
		self.status, self.detail, self.pause_reason, self.kind = status, detail, pause_reason, kind


def _is_wall_status(status) -> bool:
	return status in (429, 403)


def _load(adapter, source, fetcher, url, state, clock, sleep):
	"""Load one page, backing off on 429 and 403. A captcha or a login wall stops at once."""
	attempt = 0
	while True:
		left, cap = limits.pages_left(source, state["pages"], clock().date())
		if left <= 0:
			raise _Stop("Stopped at a cap", f"The {cap} cap of page loads was reached.")
		page = fetcher.fetch(url)
		state["pages"] += 1
		wall = adapter.block_kind(page.html)
		if wall:
			word = "a captcha" if wall == "captcha" else "a login wall"
			raise _Stop(
				BLOCKED,
				f"{adapter.label} showed {word}: blocked by the portal.",
				f"Blocked by the portal ({word}).",
				"blocked",
			)
		if _is_wall_status(page.status):
			if attempt >= limits.MAX_BACKOFFS:
				raise _Stop(
					"Paused",
					f"{adapter.label} kept answering {page.status}.",
					f"The portal kept refusing requests ({page.status}) after {attempt} waits.",
					"throttled",
				)
			sleep(limits.backoff_seconds(attempt))
			attempt += 1
			continue
		return page


def _scrape(adapter, source, fetcher, run, state, clock, sleep, uniform, commit):
	places = build_scope()
	order = rotate(places, source.scope_cursor)
	visited = 0
	try:
		for place in order:
			for url in adapter.search_urls(place):
				now = clock()
				if limits.in_quiet_window(source, now):
					raise _Stop("Quiet window", "The quiet window began, so the run stopped.")
				left, cap = limits.pages_left(source, state["pages"], now.date())
				if left <= 0:
					raise _Stop("Stopped at a cap", f"The {cap} cap of page loads was reached.")
				if state["pages"]:
					sleep(limits.next_delay(source, uniform))
					if limits.in_quiet_window(source, clock()):
						raise _Stop("Quiet window", "The quiet window began, so the run stopped.")
				page = _load(adapter, source, fetcher, url, state, clock, sleep)
				if page.status >= 400:
					raise _Stop("Failed", f"{adapter.label} answered {page.status}.")
				check = health.check_page(adapter, page.html, page.url or url, clock().date())
				if not check.ok:
					raise _Stop("Health check failed", check.reason)
				frappe.db.set_value(
					"Scraper Source",
					source.name,
					{"health_status": "OK", "health_detail": "", "health_checked_on": clock()},
					update_modified=False,
				)
				state["read"] += len(check.valid) + check.skipped
				state["skipped"] += check.skipped
				for row in check.valid:
					place_of = match_place(row, places)
					if place_of is None:
						state["out"] += 1
						continue
					outcome = candidates.ingest(adapter.key, row, place_of, run.name, clock())
					state["new" if outcome == "new" else "merged"] += 1
				if commit:
					frappe.db.commit()  # nosemgrep  # a long job: keep each page as it is read
			visited += 1
	finally:
		state["visited"] = visited


def run_source(
	key, fetcher, clock=now_datetime, sleep=time.sleep, uniform=random.uniform, commit=False
) -> dict:
	"""Run one source. Returns {"source", "status", "detail", ...counts}. Never raises for a portal problem."""
	src = sources.get(key)
	adapter = ADAPTERS[key]
	skip = (
		"Off"
		if not src.enabled
		else "Paused"
		if src.status == "Paused"
		else "Quiet window"
		if limits.in_quiet_window(src, clock())
		else None
	)
	if skip:
		return {"source": key, "status": "Skipped", "detail": skip}
	token = sources.acquire_session(key, clock())
	if not token:
		return {"source": key, "status": "Skipped", "detail": "A session is already running."}
	src = frappe.get_doc("Scraper Source", key)  # after the lock: its state is now ours
	run = frappe.get_doc(
		{"doctype": "Scraper Run", "source": key, "status": "Running", "started_at": clock()}
	).insert(ignore_permissions=True)
	state = {"pages": 0, "read": 0, "new": 0, "merged": 0, "out": 0, "skipped": 0, "visited": 0}
	status, detail = "Completed", ""
	try:
		_scrape(adapter, src, fetcher, run, state, clock, sleep, uniform, commit)
	except _Stop as stop:
		status, detail = stop.status, stop.detail
		if stop.pause_reason:
			sources.pause(
				frappe.get_doc("Scraper Source", key), stop.pause_reason, clock(), run.name, stop.kind
			)
		elif stop.status == "Health check failed":
			failing = frappe.get_doc("Scraper Source", key)
			sources.set_health(failing, False, stop.detail, clock())
			failing.save(ignore_permissions=True)
			sources.alert(key, "health", f"{adapter.label} needs a look", stop.detail, run.name)
	except FetchError as exc:
		status, detail = "Failed", str(exc)
		sources.alert(key, "failed", f"{adapter.label} could not be read", detail, run.name)
	except Exception:
		frappe.log_error(title=f"Scraper run failed: {key}")
		status, detail = "Failed", "The run failed. The error is in the error log."
	finally:
		today = clock().date()
		used = int(src.pages_today or 0) if src.pages_date == today else 0
		frappe.db.set_value(
			"Scraper Source",
			key,
			{
				"pages_today": used + state["pages"],
				"pages_date": today,
				"scope_cursor": (int(src.scope_cursor or 0) + state["visited"]),
			},
			update_modified=False,
		)
		run.db_set(
			{
				"status": status,
				"finished_at": clock(),
				"pages": state["pages"],
				"listings_read": state["read"],
				"new_candidates": state["new"],
				"merged": state["merged"],
				"out_of_scope": state["out"],
				"skipped_rows": state["skipped"],
				"detail": detail,
			},
			update_modified=False,
		)
		sources.release_session(key, token, status, clock())
		if commit:
			frappe.db.commit()  # nosemgrep
	return {"source": key, "status": status, "detail": detail, "run": run.name, **state}


def runtime_check(keys, clock=now_datetime) -> str | None:
	"""The interpreter and browser check. On a problem: each source fails its health check, with one alert."""
	from sellos.provisioning.scraper_process import runtime_problem

	problem = runtime_problem()
	for key in keys:
		src = frappe.get_doc("Scraper Source", key)
		if problem:
			sources.set_health(src, False, problem, clock())
			src.save(ignore_permissions=True)
			run = frappe.get_doc(
				{
					"doctype": "Scraper Run",
					"source": key,
					"status": "Health check failed",
					"started_at": clock(),
					"finished_at": clock(),
					"detail": problem,
				}
			).insert(ignore_permissions=True)
			sources.alert(key, "runtime", f"{src.label} cannot run", problem, run.name)
	return problem


def run_all(
	fetcher_factory=None, clock=now_datetime, sleep=time.sleep, uniform=random.uniform, commit=True, only=None
) -> list[dict]:
	"""Run every switched on source, one after another. A problem with one never stops the next. `only` names
	the sources of a "Run now" (SOS-P6-08); a source that is off is never run, whoever asks."""
	keys = [k for k in sources.ensure_sources() if frappe.db.get_value("Scraper Source", k, "enabled")]
	if only:
		keys = [k for k in keys if k in only]
	if not keys:
		return []
	if fetcher_factory is None:
		if runtime_check(keys, clock):
			return [{"source": k, "status": "Health check failed"} for k in keys]
		from sellos.provisioning.scraper_process import ProcessFetcher

		proxy = frappe.get_doc("Scraper Settings").get_password("proxy_url", raise_exception=False)

		def fetcher_factory():
			return ProcessFetcher(proxy)

	results = []
	for key in keys:
		try:
			with fetcher_factory() as fetcher:
				results.append(run_source(key, fetcher, clock, sleep, uniform, commit))
		except Exception:
			frappe.log_error(title=f"Scraper source failed: {key}")
			results.append({"source": key, "status": "Failed", "detail": "The source failed."})
	return results


def last_due_slot(settings, now: datetime) -> datetime:
	"""The most recent time the schedule says a run should have started."""
	hour = max(0, min(int(settings.run_hour if settings.run_hour is not None else 2), 23))
	base = now.replace(hour=hour, minute=0, second=0, microsecond=0)
	if settings.schedule_frequency == "Weekly":
		sunday = base - timedelta(days=(base.weekday() - 6) % 7)
		return sunday if sunday <= now else sunday - timedelta(days=7)
	step = timedelta(hours=12) if settings.schedule_frequency == "Twice a day" else timedelta(days=1)
	slots = [base + step * k for k in range(-3, 3)]
	return max(slot for slot in slots if slot <= now)


def is_due(settings, now: datetime) -> bool:
	last = settings.last_run_started
	return not last or frappe.utils.get_datetime(last) < last_due_slot(settings, now)


def run_scheduled(now=None) -> bool:
	"""Hourly hook. Starts a run on the long queue when one is due and a source is on. True when it started."""
	now = now or now_datetime()
	settings = frappe.get_doc("Scraper Settings")
	if not is_due(settings, now):
		return False
	if not frappe.db.exists("Scraper Source", {"enabled": 1}):
		return False
	frappe.db.set_single_value("Scraper Settings", "last_run_started", now)
	if not frappe.flags.in_test:
		frappe.db.commit()  # nosemgrep  # so the next hourly tick does not start a second run
	frappe.enqueue(
		"sellos.scraper.runner.run_all", queue="long", timeout=4 * 3600, now=bool(frappe.flags.in_test)
	)
	return True
