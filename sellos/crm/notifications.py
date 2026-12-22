"""In-app notifications (SOS-P1-23).

Five events tell a user what needs them: a lead assigned to them, a lead reassigned away from them, a
follow up due in the next 15 minutes, a follow up that became overdue, and a site visit tomorrow. Each
becomes one App Notification for one recipient, made by `notify`, which is the only function that
writes one.

* A notification belongs to its recipient. `unread_for`, `mark_read` and `mark_all_read` act on the
  signed in user's notifications and nobody else's.
* A user never learns of a record they may not see. `notify` makes nothing for a lead the recipient
  cannot read, and `unread_for` leaves out one the recipient can no longer read. A lead reassigned
  away is the one event whose recipient has just lost the lead, so its notification then carries no
  lead and no client name, only the fact.
* A person is not told about their own action: assigning a lead to yourself notifies nobody.
* The scheduler functions are safe to run again: a dedupe key stops the same thing being told twice.
* Consent never blocks: nothing here looks at consent.

Channels and email copies (SOS-P7-12): `notify` asks `sellos.crm.notification_preferences.channel_for` where
the alert reaches the recipient. "Off" makes nothing, "By email" makes a notification the bell does not list,
and "Both" makes one the bell lists. With no choice made it is in the app only. `send_copies` is the one place
the email copy is sent: it runs once for each notification made, and quiet hours and record visibility are
applied there (see `notification_preferences.deliver`).
"""

import frappe
from frappe import _
from frappe.utils import add_days, add_to_date, cint, get_datetime, get_fullname, getdate, now_datetime

from sellos.crm import follow_ups, notification_preferences

DOCTYPE = "App Notification"
LEAD_ASSIGNED = "Lead assigned"
LEAD_REASSIGNED_AWAY = "Lead reassigned away"
FOLLOW_UP_DUE = "Follow up due"
FOLLOW_UP_OVERDUE = "Follow up overdue"
SITE_VISIT_TOMORROW = "Site visit tomorrow"
RESPONSE_MISSED = "Response time missed"  # SOS-P7-13
WHATSAPP_HANDOFF = "WhatsApp handoff"  # SOS-P6-11
# A follow up is "due" from this many minutes before its time.
DUE_WINDOW_MINUTES = follow_ups.DUE_WINDOW_MINUTES
# The bell lists this many, newest first. The unread count is of all of them.
LIST_LIMIT = 50


def can_see_lead(user, lead) -> bool:
	"""True when this user may read the lead: the one test every notification passes before it is made
	and again before it is shown."""
	if not user or not lead or not frappe.db.get_value("User", user, "enabled"):
		return False
	if not frappe.db.exists("Lead", lead):
		return False
	return bool(frappe.has_permission("Lead", "read", doc=lead, user=user))


def send_copies(notification) -> None:
	"""The one place the email copy of a notification is sent (SOS-P7-12). `notification` is the saved App
	Notification. It is sent now, or left Pending inside the recipient's quiet hours for the scheduler."""
	if notification.email_status == notification_preferences.PENDING:
		notification_preferences.deliver(notification)


def notify(recipient, event, title, message=None, lead=None, dedupe_key=None):
	"""Make one notification for one user and return its name, or None when nothing was made: the lead
	is not one the recipient may see, the dedupe key was already used, or the recipient turned this alert
	type off."""
	if lead and not can_see_lead(recipient, lead):
		return None
	if dedupe_key and frappe.db.exists(DOCTYPE, {"dedupe_key": dedupe_key}):
		return None
	channel = notification_preferences.channel_for(recipient, event)
	if channel == notification_preferences.OFF:
		return None
	doc = frappe.get_doc(
		{
			"doctype": DOCTYPE,
			"recipient": recipient,
			"event": event,
			"title": title,
			"message": message,
			"lead": lead,
			"dedupe_key": dedupe_key,
			"show_in_app": 1 if channel in notification_preferences.APP_CHANNELS else 0,
			"email_status": notification_preferences.PENDING
			if channel in notification_preferences.EMAIL_CHANNELS
			else "",
		}
	).insert(ignore_permissions=True)
	send_copies(doc)
	return doc.name


# --- events made by a save ---------------------------------------------------------------------------


def notify_lead_assignment(lead) -> None:
	"""Run after a lead is saved: tell the new assignee, and the one it was taken from. Nobody is told
	of their own change."""
	previous = lead.get_doc_before_save()
	old = previous.assigned_to if previous else None
	new = lead.assigned_to
	if old == new:
		return
	actor = frappe.session.user
	if new and new != actor:
		notify(
			new,
			LEAD_ASSIGNED,
			_("Lead assigned to you"),
			_("{0} was assigned to you.").format(lead.lead_title),
			lead=lead.name,
		)
	if old and new:
		_notify_managers_of_move_in(lead, old, new, actor)
	if old and old != actor:
		if can_see_lead(old, lead.name):
			notify(
				old,
				LEAD_REASSIGNED_AWAY,
				_("Lead reassigned"),
				_("{0} was reassigned to {1}.").format(
					lead.lead_title, get_fullname(new) if new else _("no one")
				),
				lead=lead.name,
			)
		else:  # the lead is no longer theirs to see, so the notice says nothing about it
			notify(old, LEAD_REASSIGNED_AWAY, _("A lead was reassigned away from you"))


def managers_of(user) -> list[str]:
	"""The managers above a user: the manager of the team they belong to, of the team they manage's parent, and
	of every team above, nearest first (SOS-P1-18, SOS-AGENT-1). A loop in the data is visited once."""
	teams = frappe.get_all(
		"Sales Team Member", filters={"parenttype": "Sales Team", "agent": user}, pluck="parent"
	)
	teams += frappe.get_all("Sales Team", filters={"manager": user}, pluck="parent_team")
	managers, seen = [], set()
	while teams:
		team = teams.pop(0)
		if not team or team in seen:
			continue
		seen.add(team)
		row = frappe.db.get_value("Sales Team", team, ["manager", "parent_team"], as_dict=True)
		if row:
			if row.manager and row.manager != user and row.manager not in managers:
				managers.append(row.manager)
			teams.append(row.parent_team)
	return managers


def _notify_managers_of_move_in(lead, old, new, actor) -> None:
	"""A lead reassigned into a manager's team tells that manager (F-B6). It is told only when the lead came from
	outside their line, so a move inside the team is not told again, and never of their own action."""
	from sellos.access.lead_permissions import team_members

	for manager in managers_of(new):
		if manager in (actor, new, old):
			continue
		if old in team_members(manager):
			continue
		notify(
			manager,
			LEAD_ASSIGNED,
			_("Lead reassigned into your team"),
			_("{0} was reassigned to {1}, who is in your team.").format(
				lead.lead_title, get_fullname(new)
			),
			lead=lead.name,
		)


# --- events made by the scheduler ----------------------------------------------------------------------


def _lead_row(lead, cache):
	if lead not in cache:
		cache[lead] = frappe.db.get_value(
			"Lead", lead, ["lead_title", "assigned_to", "archived"], as_dict=True
		)
	return cache[lead]


def notify_follow_ups(now=None) -> int:
	"""Tell each agent of an open follow up that is due within 15 minutes, and of one that is overdue.
	A task with a time (SOS-P1-21) is due at that time. One with only a date is due on that day and
	overdue after it. Each event is told once per task and due time. Returns how many were made."""
	now = get_datetime(now) if now else now_datetime()
	soon = add_to_date(now, minutes=DUE_WINDOW_MINUTES)
	tasks = frappe.get_all(
		"Lead Task",
		filters={"status": "Open", "archived": 0},
		or_filters=[["due_at", "<=", soon], ["due_date", "<=", getdate(now)]],
		fields=["name", "lead", "title", "due_date", "due_at", "assigned_to"],
		limit_page_length=0,
	)
	leads, made = {}, 0
	for task in tasks:
		state = follow_ups.due_state(task.due_at, task.due_date, now)
		event = FOLLOW_UP_OVERDUE if state == follow_ups.OVERDUE else FOLLOW_UP_DUE if state else None
		if task.due_at:
			when = get_datetime(task.due_at).strftime("%d %b, %I:%M %p")
		else:
			when = getdate(task.due_date).strftime("%d %b")
		lead = _lead_row(task.lead, leads)
		recipient = task.assigned_to or (lead and lead.assigned_to)
		if not event or not recipient or not lead or lead.archived:
			continue
		title = _("Follow up overdue") if event == FOLLOW_UP_OVERDUE else _("Follow up due")
		message = _("{0} for {1}, due {2}.").format(task.title, lead.lead_title, when)
		key = f"{event}:{task.name}:{task.due_at or task.due_date}"
		made += bool(notify(recipient, event, title, message, lead=task.lead, dedupe_key=key))
	return made


def notify_site_visits(now=None) -> int:
	"""Tell the agent of a scheduled site visit that it is tomorrow. Returns how many were made."""
	now = get_datetime(now) if now else now_datetime()
	start = get_datetime(add_days(getdate(now), 1))
	visits = frappe.get_all(
		"Site Visit",
		filters=[
			["status", "=", "Scheduled"],
			["archived", "=", 0],
			["visit_datetime", ">=", start],
			["visit_datetime", "<", add_days(start, 1)],
		],
		fields=["name", "lead", "project_name", "visit_datetime", "agent"],
		limit_page_length=0,
	)
	leads, made = {}, 0
	for visit in visits:
		lead = _lead_row(visit.lead, leads)
		recipient = visit.agent or (lead and lead.assigned_to)  # the visit's agent (SOS-P1-25)
		if not lead or lead.archived or not recipient:
			continue
		at = get_datetime(visit.visit_datetime)
		message = _("Site visit for {0} at {1} tomorrow, {2}.").format(
			lead.lead_title, visit.project_name or _("the project"), at.strftime("%I:%M %p")
		)
		key = f"{SITE_VISIT_TOMORROW}:{visit.name}:{visit.visit_datetime}"
		made += bool(
			notify(recipient, SITE_VISIT_TOMORROW, _("Site visit tomorrow"), message, visit.lead, key)
		)
	return made


# --- what the bell reads -------------------------------------------------------------------------------


def unread_for(user=None, limit=LIST_LIMIT) -> dict:
	"""The user's unread notifications, newest first, and how many there are. One about a lead the user
	can no longer read is left out and not counted."""
	user = user or frappe.session.user
	rows = frappe.get_all(
		DOCTYPE,
		filters={"recipient": user, "is_read": 0, "show_in_app": 1},
		fields=["name", "event", "title", "message", "lead", "creation"],
		order_by="creation desc, name desc",
		limit_page_length=0,
	)
	seen = {}
	items = []
	for row in rows:
		if row.lead:
			if row.lead not in seen:
				seen[row.lead] = can_see_lead(user, row.lead)
			if not seen[row.lead]:
				continue
		items.append(row)
	return {"unread": len(items), "items": items[: cint(limit) or LIST_LIMIT]}


def _own(name, user):
	row = frappe.db.get_value(DOCTYPE, name, ["recipient"], as_dict=True)
	if not row or row.recipient != user:  # another user's reads the same as a missing one
		frappe.throw(_("Notification not found."), frappe.DoesNotExistError)


def mark_read(name, user=None) -> dict:
	"""Mark one of the user's own notifications read, and return what is still unread."""
	user = user or frappe.session.user
	_own(name, user)
	frappe.db.set_value(DOCTYPE, name, {"is_read": 1, "read_on": now_datetime()})
	return {"unread": unread_for(user, limit=1)["unread"]}


def mark_all_read(user=None) -> dict:
	"""Mark every unread notification of the user read."""
	user = user or frappe.session.user
	frappe.db.set_value(DOCTYPE, {"recipient": user, "is_read": 0}, {"is_read": 1, "read_on": now_datetime()})
	return {"unread": 0}
