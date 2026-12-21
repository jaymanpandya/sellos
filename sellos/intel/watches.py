"""Alerts for watched buildings (SOS-P3-11).

An Agent watches a building (`watch`) and stops watching it (`unwatch`). When a new registration is matched to a
watched building, the agent gets an App Notification and an email: "N new registrations in <building>".

* **Looking.** `run_alerts`, hooked to the hourly scheduler, looks at each active watch for Transaction Matches
  (SOS-P3-05) to the building's platform building that were made, or settled by a reviewer, since the watch last
  looked. Registrations that were already there when the agent started watching are never alerted.
* **Cap.** At most one alert per agent and building in `CAP_HOURS`. Registrations found inside the cap are held
  (`held_count`) and told, counted, in the first alert after it. So a busy building does not repeat, and nothing
  found is lost.
* **Private.** The alert names the building and a count. It carries no party's name, price or record id.
* **Where the data is.** Market data is kept on the control site (SOS-P3-04); a company site sees registrations
  here when its market data arrives (SOS-P3-08). Until then the job finds nothing and alerts nothing.
* **Safe to run again.** A repeated run finds nothing new, and an alert is made once per watch and time.
"""

import frappe
from frappe import _
from frappe.utils import add_to_date, escape_html, get_datetime, get_url, now_datetime

from sellos import mail
from sellos.access import users
from sellos.crm import notifications

WATCH = "Building Watch"
MATCH = "Transaction Match"
EVENT = "New registration"
CAP_HOURS = 24
CAP_NOTE = "One alert at most every 24 hours for each building you watch."


def _key(user, building) -> str:
	return f"{user}:{building}"


def _visible_building(building) -> str:
	if not building or not frappe.db.exists("Building", building):
		frappe.throw(_("Choose a building."))
	if not frappe.has_permission("Building", "read", doc=building):
		frappe.throw(_("You cannot see that building."), frappe.PermissionError)
	return building


def watched_by(user=None) -> list[str]:
	"""The buildings this user is watching."""
	return frappe.get_all(
		WATCH, filters={"user": user or frappe.session.user, "watching": 1}, pluck="building"
	)


def watch(building, user=None) -> dict:
	"""Start watching a building. Safe to repeat. Only looks forward: registrations already there are not alerted."""
	user = user or frappe.session.user
	_visible_building(building)
	now = now_datetime()
	name = frappe.db.get_value(WATCH, {"watch_key": _key(user, building)})
	if name:
		doc = frappe.get_doc(WATCH, name)
		if not doc.watching:
			doc.update({"watching": 1, "watched_on": now, "last_checked": now, "held_count": 0})
			doc.save(ignore_permissions=True)
	else:
		doc = frappe.get_doc(
			{
				"doctype": WATCH,
				"user": user,
				"building": building,
				"watching": 1,
				"watch_key": _key(user, building),
				"watched_on": now,
				"last_checked": now,
			}
		).insert(ignore_permissions=True)
	return {"building": building, "watching": True}


def unwatch(building, user=None) -> dict:
	"""Stop watching. The watch is kept, switched off, and nothing more is alerted."""
	user = user or frappe.session.user
	name = frappe.db.get_value(WATCH, {"watch_key": _key(user, building)})
	if name:
		frappe.db.set_value(WATCH, name, {"watching": 0, "held_count": 0})
	return {"building": building, "watching": False}


# --- the job ------------------------------------------------------------------------------------------------


def new_registrations(platform_building, since, until) -> int:
	"""How many registrations were matched to a platform building, or settled to it by a reviewer, in (since, until]."""
	if not platform_building:
		return 0
	found = frappe.get_all(
		MATCH,
		filters=[
			["status", "=", "Matched"],
			["platform_building", "=", platform_building],
			["creation", "<=", until],
		],
		or_filters=[["creation", ">", since], ["decided_on", ">", since]],
		pluck="name",
		limit_page_length=0,
	)
	return len(found)


def _email(user, building_name, count) -> None:
	if not users.mail_ready():
		return
	address = frappe.db.get_value("User", user, "email") or user
	title = _title(building_name, count)
	message = escape_html(title) + "<br><br>" + get_url("/sellos/inventory/buildings")
	try:
		mail.send_mail(recipients=[address], subject=title, message=message).check()
	except Exception:
		frappe.log_error(title="Building alert email failed")


def _title(building_name, count) -> str:
	if count == 1:
		return _("1 new registration in {0}").format(building_name)
	return _("{0} new registrations in {1}").format(count, building_name)


def alert_one(watch_name, now) -> str:
	"""Look at one watch. Returns "alerted", "held" or "nothing"."""
	watch_doc = frappe.get_doc(WATCH, watch_name)
	building = frappe.db.get_value(
		"Building", watch_doc.building, ["building_name", "platform_building"], as_dict=True
	)
	since = get_datetime(watch_doc.last_checked or watch_doc.watched_on or now)
	found = new_registrations(building.platform_building, since, now) if building else 0
	total = found + (watch_doc.held_count or 0)
	watch_doc.last_checked = now
	if not total:
		watch_doc.save(ignore_permissions=True)
		return "nothing"
	last = watch_doc.last_alerted_at
	if last and now < add_to_date(get_datetime(last), hours=CAP_HOURS):
		watch_doc.held_count = total
		watch_doc.save(ignore_permissions=True)
		return "held"
	title = _title(building.building_name, total)
	notifications.notify(
		watch_doc.user,
		EVENT,
		title,
		message=_("Open Buildings to see it."),
		dedupe_key=f"{EVENT}:{watch_doc.name}:{now.isoformat()}",
	)
	_email(watch_doc.user, building.building_name, total)
	watch_doc.last_alerted_at = now
	watch_doc.held_count = 0
	watch_doc.save(ignore_permissions=True)
	return "alerted"


def run_alerts(now=None, building=None) -> dict:
	"""Look at every active watch of an enabled user (of one building when `building` is given). Returns how many
	alerts were made, held and found nothing."""
	now = get_datetime(now) if now else now_datetime()
	counts = {"alerted": 0, "held": 0, "nothing": 0}
	filters = {"watching": 1}
	if building:
		filters["building"] = building
	for name in frappe.get_all(WATCH, filters=filters, pluck="name", order_by="creation asc"):
		if not frappe.db.get_value("User", frappe.db.get_value(WATCH, name, "user"), "enabled"):
			continue
		counts[alert_one(name, now)] += 1
	return counts


def run_scheduled():
	"""Hourly scheduler hook (hooks.py)."""
	run_alerts()
