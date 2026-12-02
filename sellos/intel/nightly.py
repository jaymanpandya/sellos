"""The nightly market jobs and their alert (SOS-P3-07).

`run_nightly` computes the rate per square foot of every transaction, then the rolling 3, 6 and 12 month trends
and the building statistics (`sellos.intel.rates_store`), and records the run as a Market Job Run: when it
started and finished, how many records it read and wrote, and how it ended. `run_scheduled`, hooked to the daily
scheduler, runs it on the control site only (market data lives there).

* **Repeatable.** Running it again for the same date on the same data changes no figure.
* **Two hours.** `WINDOW_SECONDS` is the window Jayman set (SOS-SETUP-34). A run that takes longer ends as
  Failed and alerts, even though its figures were written, so a slow job is seen early.
* **Failures alert.** Any error ends the run as Failed and tells every enabled Platform Admin once (App
  Notification, event "Market job failed"). The alert has a short reason, never a stack or a path.
* **One at a time.** Frappe's scheduler does not queue a job that is already queued or running, so two nightly
  runs do not overlap. The run is recorded once, when it ends, so a failed run's rollback never loses its record.
"""

import frappe
from frappe.utils import getdate, now_datetime, time_diff_in_seconds, today

from sellos.crm import notifications
from sellos.intel import rates_store
from sellos.intel.runner import _platform_admins
from sellos.provisioning.control import is_control_site

RUN = "Market Job Run"
JOB = "Nightly market figures"
MARKET_JOB_FAILED = "Market job failed"
WINDOW_SECONDS = 2 * 60 * 60


def alert_failure(run_name, reason) -> int:
	"""Tell every enabled Platform Admin that a job failed. One notification each, once per run."""
	sent = 0
	for user in _platform_admins():
		made = notifications.notify(
			user,
			MARKET_JOB_FAILED,
			f"Market job failed: {JOB}",
			message=reason,
			dedupe_key=f"market-job-failed:{run_name}:{user}",
		)
		sent += 1 if made else 0
	return sent


def run_nightly(as_of=None, now=None, window_seconds=WINDOW_SECONDS) -> dict:
	"""Run the nightly figures as of a date (today by default) and record the run. Returns its summary."""
	started = now or now_datetime()
	as_of = getdate(as_of or today())
	summary, error = {}, None
	try:
		made = rates_store.compute_rates(now=started)
		stats = rates_store.compute_stats(as_of, now=started)
		summary = {
			"records_considered": made["read"],
			"rates_written": made["written"],
			"buildings": stats["buildings"],
			"stats_written": stats["written"],
		}
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title="Nightly market job failed")
		error = "The nightly market figures could not be computed."
	finished = now_datetime()
	seconds = max(time_diff_in_seconds(finished, started), 0)
	if not error and seconds > window_seconds:
		error = "The run took longer than its 2 hour window."
	run = frappe.get_doc(
		{
			"doctype": RUN,
			"job": JOB,
			"as_of": as_of,
			"status": "Failed" if error else "Succeeded",
			"started_at": started,
			"finished_at": finished,
			"seconds": seconds,
			"error": error,
			**summary,
		}
	).insert(ignore_permissions=True)
	if error:
		alert_failure(run.name, error)
	return {"run": run.name, "status": run.status, "error": error, "seconds": seconds, **summary}


def run_scheduled():
	"""Daily scheduler hook (hooks.py). Market data lives on the control site only."""
	if is_control_site():
		run_nightly()
