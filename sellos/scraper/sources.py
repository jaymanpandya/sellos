"""The state of each source: switches, limits, pause, the one-session lock and the daily count (SOS-P6-08)."""

import uuid

import frappe
from frappe.utils import add_to_date, now_datetime

from sellos.crm import notifications
from sellos.crm.response_times import company_admins
from sellos.scraper import limits
from sellos.scraper.adapters import ADAPTERS

ALERT_EVENT = "Listing source alert"
BLOCKED_TEXT = "blocked by the portal"


def ensure_sources() -> list[str]:
	"""Make the Scraper Source row of every adapter that has none (all Off). Safe to run again."""
	for key, adapter in ADAPTERS.items():
		if not frappe.db.exists("Scraper Source", key):
			frappe.get_doc(
				{"doctype": "Scraper Source", "source_key": key, "label": adapter.label, "enabled": 0}
			).insert(ignore_permissions=True)
	return sorted(ADAPTERS)


def get(key):
	ensure_sources()
	return frappe.get_doc("Scraper Source", key)


def alert(source_key, kind, title, reason, run=None) -> int:
	"""Tell every Company Admin, once per run and kind. The text is short and has no path or stack."""
	sent = 0
	for user in company_admins():
		key = f"scraper:{source_key}:{kind}:{run or frappe.utils.today()}:{user}"
		sent += 1 if notifications.notify(user, ALERT_EVENT, title, message=reason, dedupe_key=key) else 0
	return sent


def pause(source, reason, now=None, run=None, kind="paused") -> None:
	source.status = "Paused"
	source.pause_reason = reason
	source.paused_on = now or now_datetime()
	source.session_started = None
	source.session_id = None
	source.save(ignore_permissions=True)
	alert(source.source_key, kind, f"{source.label} was paused", reason, run)


def resume(source) -> None:
	source.status = "Idle"
	source.pause_reason = None
	source.paused_on = None
	source.save(ignore_permissions=True)


def acquire_session(key, now=None) -> str | None:
	"""Take the source's one session. None when another is running (and not stale) or the source is paused."""
	now = now or now_datetime()
	token = uuid.uuid4().hex
	stale = add_to_date(now, seconds=-limits.SESSION_STALE.total_seconds())
	# one atomic statement: only one caller can change a row that is not held
	frappe.db.sql(
		"""update `tabScraper Source` set session_id=%(t)s, session_started=%(now)s, status='Running'
		where name=%(k)s and status != 'Paused' and (session_id is null or session_id = ''
		or session_started is null or session_started < %(stale)s)""",
		{"t": token, "now": now, "k": key, "stale": stale},
	)
	mine = frappe.db.get_value("Scraper Source", key, "session_id") == token
	return token if mine else None


def release_session(key, token, result, now=None) -> None:
	"""Record the result and give the session back (only if it is still ours). A paused source stays paused."""
	values = {"last_run_on": now or now_datetime(), "last_result": result}
	if frappe.db.get_value("Scraper Source", key, "session_id") == token:
		values.update({"session_id": None, "session_started": None})
		if frappe.db.get_value("Scraper Source", key, "status") != "Paused":
			values["status"] = "Idle"
	frappe.db.set_value("Scraper Source", key, values, update_modified=False)


def count_pages(source, n, today) -> None:
	used = int(source.pages_today or 0) if source.pages_date == today else 0
	source.pages_today = used + n
	source.pages_date = today


def set_health(source, ok, detail="", now=None) -> None:
	source.health_status = "OK" if ok else "Failing"
	source.health_detail = detail
	source.health_checked_on = now or now_datetime()
