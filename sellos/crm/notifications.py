"""In-app notifications (SOS-P1-23).

Four events notify a user: a lead assigned to them, a lead reassigned away from them, a follow up
that is due or overdue, and a site visit tomorrow. Every notification is made by `notify`, the one
place that decides whether a user may hear about a record, and the one place SOS-P0-13 adds the
email copy (`_deliver_copies`).

A user hears only about leads they may read. That is checked when the notification is made and again
when it is listed, so a lead that is reassigned later drops out of the bell. The one exception is
"reassigned away": the user has just lost the lead, so it is kept for them with the title they
already knew and without a link or any other detail.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, get_datetime, getdate, now_datetime, today

from sellos.access.registry import sellos_api
from sellos.access.roles import AGENT, CHANNEL_PARTNER, COMPANY_ADMIN, SALES_MANAGER

DOCTYPE = "App Notification"
READERS = (AGENT, CHANNEL_PARTNER, COMPANY_ADMIN, SALES_MANAGER)

ASSIGNED = "Lead assigned"
REASSIGNED_AWAY = "Lead reassigned away"
DUE = "Follow up due"
OVERDUE = "Follow up overdue"
VISIT = "Site visit tomorrow"
KEEPS_NO_LINK = frozenset({REASSIGNED_AWAY})
LIST_LIMIT = 50


def _lead_title(lead) -> str:
	return frappe.db.get_value("Lead", lead, "lead_title") or lead


def _may_see(user, lead) -> bool:
	if not user or not lead or not frappe.db.exists("User", {"name": user, "enabled": 1}):
		return False
	if not frappe.db.exists("Lead", lead):
		# a lead that is gone (a removed test lead, say) is one nobody may see, never an error
		return False
	return bool(frappe.has_permission("Lead", "read", doc=lead, user=user))


def _deliver_copies(notification) -> None:
	"""The one place to add a copy of a notification by email (SOS-P0-13). Nothing is sent until then."""


def notify(recipient, kind, title, lead=None, dedupe_key=None, check_access=True):
	"""Make one notification for one user, and return its name, or None when it was not made: the
	user cannot read the lead, or this event was already told (same dedupe key)."""
	if check_access and lead and not _may_see(recipient, lead):
		return None
	if dedupe_key and frappe.db.exists(DOCTYPE, {"dedupe_key": dedupe_key}):
		return None
	doc = frappe.get_doc(
		{
			"doctype": DOCTYPE,
			"recipient": recipient,
			"kind": kind,
			"title": title,
			"lead": lead,
			"dedupe_key": dedupe_key,
		}
	)
	doc.flags.ignore_permissions = True  # the checks above decide, and no role has this DocType
	doc.insert()
	_deliver_copies(doc)
	return doc.name


def on_lead_saved(lead, method=None) -> None:
	"""Lead.on_update: tell the new assignee, and the one who lost the lead. Whoever made the change is
	not told about their own action."""
	before = lead.get_doc_before_save()
	old = before.assigned_to if before else None
	new = lead.assigned_to
	if old == new:
		return
	actor = frappe.session.user
	title = _lead_title(lead.name)
	if new and new != actor:
		notify(new, ASSIGNED, _("Lead assigned to you: {0}").format(title), lead.name)
	if old and old != actor:
		notify(
			old,
			REASSIGNED_AWAY,
			_("Lead reassigned away from you: {0}").format(title),
			lead.name,
			check_access=False,
		)


def _tell_follow_ups() -> None:
	now = now_datetime()
	for task in frappe.get_all(
		"Lead Task",
		filters={"status": "Open", "archived": 0, "assigned_to": ["is", "set"], "due_date": ["<=", today()]},
		fields=["name", "lead", "title", "due_date", "due_at", "assigned_to"],
	):
		overdue = getdate(task.due_date) < getdate(today())
		if not overdue and task.due_at and get_datetime(task.due_at) > now:
			continue  # today, but not yet its time
		kind, label = (OVERDUE, _("overdue")) if overdue else (DUE, _("due"))
		notify(
			task.assigned_to,
			kind,
			_("Follow up {0}: {1} ({2})").format(label, task.title, _lead_title(task.lead)),
			task.lead,
			dedupe_key=f"task:{task.name}:{kind}",
		)


def _tell_visits() -> None:
	tomorrow = add_days(today(), 1)
	for visit in frappe.get_all(
		"Site Visit",
		filters={
			"status": "Scheduled",
			"archived": 0,
			"visit_datetime": ["between", [f"{tomorrow} 00:00:00", f"{tomorrow} 23:59:59"]],
		},
		fields=["name", "lead", "project_name", "visit_datetime"],
	):
		assignee = frappe.db.get_value("Lead", visit.lead, "assigned_to")
		if not assignee:
			continue
		notify(
			assignee,
			VISIT,
			_("Site visit tomorrow at {0}: {1} ({2})").format(
				get_datetime(visit.visit_datetime).strftime("%H:%M"),
				visit.project_name,
				_lead_title(visit.lead),
			),
			visit.lead,
			dedupe_key=f"visit:{visit.name}:{tomorrow}",
		)


def send_due_notifications() -> None:
	"""Hourly job: follow ups due or overdue and site visits tomorrow. Safe to run again, each event
	is told once."""
	_tell_follow_ups()
	_tell_visits()


def _view(row, user) -> dict | None:
	"""One notification as the bell shows it, or None when the user may no longer see its lead."""
	item = {
		"name": row.name,
		"kind": row.kind,
		"title": row.title,
		"is_read": cint(row.is_read),
		"created": str(row.creation),
		"lead": None,
	}
	if row.lead and row.kind not in KEEPS_NO_LINK:
		if not _may_see(user, row.lead):
			return None
		item["lead"] = row.lead
	return item


@sellos_api(*READERS)
def list_notifications(unread_only=0):
	"""The signed in user's notifications, newest first, and how many are unread. Nobody else's."""
	user = frappe.session.user
	filters = {"recipient": user}
	if cint(unread_only):
		filters["is_read"] = 0
	rows = frappe.get_all(
		DOCTYPE,
		filters=filters,
		fields=["name", "kind", "title", "lead", "is_read", "creation"],
		order_by="creation desc, name desc",
		limit=LIST_LIMIT,
	)
	items = [item for item in (_view(row, user) for row in rows) if item]
	return {"items": items, "unread": sum(1 for item in items if not item["is_read"])}


def _mark(filters) -> int:
	names = frappe.get_all(DOCTYPE, filters={**filters, "is_read": 0}, pluck="name")
	for name in names:
		frappe.db.set_value(DOCTYPE, name, {"is_read": 1, "read_on": now_datetime()})
	return len(names)


@sellos_api(*READERS)
def mark_notification_read(name):
	"""Mark one of the user's own notifications read. Another user's is refused as if it did not exist."""
	if not frappe.db.exists(DOCTYPE, {"name": name, "recipient": frappe.session.user}):
		frappe.throw(_("Notification not found."), frappe.DoesNotExistError)
	_mark({"name": name})
	return {"name": name, "is_read": 1}


@sellos_api(*READERS)
def mark_all_notifications_read():
	"""Mark every notification of the user read."""
	return {"marked": _mark({"recipient": frappe.session.user})}
