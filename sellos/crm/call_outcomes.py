"""Call outcomes, lost reasons and logging a call by hand (SOS-P1-21).

A Company Admin edits two lists. The Call Outcome list says what happened on a call, with an
optional suggested stage and whether the outcome needs a follow up. The Lost Reason list is asked
for when a lead moves to a Lost stage. SOS-P2-07's outcome form and SOS-P2-05's Call Log use the
same Call Outcome list and define none of their own.

Consent never blocks. A call is logged for a lead in any consent status, and the suggested stage is
only offered: the agent may move the lead to any stage, or to none.
"""

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime

from sellos.crm import pipeline

OUTCOME = "Call Outcome"
REASON = "Lost Reason"

INTERESTED = "Interested"
CALL_BACK_LATER = "Call back later"
NOT_REACHABLE = "Not reachable"
BUSY = "Busy"
WRONG_NUMBER = "Wrong number"
NOT_INTERESTED = "Not interested"
SITE_VISIT_BOOKED = "Site visit booked"

# name, suggested stage, needs a follow up
DEFAULT_OUTCOMES = (
	(INTERESTED, pipeline.QUALIFIED, 0),
	(CALL_BACK_LATER, None, 1),
	(NOT_REACHABLE, None, 1),
	(BUSY, None, 1),
	(WRONG_NUMBER, pipeline.CLOSED_LOST, 0),
	(NOT_INTERESTED, pipeline.CLOSED_LOST, 0),
	(SITE_VISIT_BOOKED, pipeline.SITE_VISIT_BOOKED, 0),
)
OUTCOME_NAMES = tuple(row[0] for row in DEFAULT_OUTCOMES)

DEFAULT_REASONS = (
	"Bought elsewhere",
	"Budget too low",
	"Not interested any more",
	"Wrong number",
	"Not reachable",
	"Other",
)


def ensure_defaults() -> dict:
	"""Create any standard outcome or lost reason that is missing. A disabled one stays disabled, and an
	outcome a Company Admin edited keeps its edits. Safe to run again."""
	made = {"outcomes": [], "reasons": []}
	pipeline.ensure_default_stages()
	for name, stage, follow_up in DEFAULT_OUTCOMES:
		if not frappe.db.exists(OUTCOME, name):
			frappe.get_doc(
				{
					"doctype": OUTCOME,
					"outcome_name": name,
					"enabled": 1,
					"suggested_stage": stage if stage and frappe.db.exists(pipeline.STAGE, stage) else None,
					"needs_follow_up": follow_up,
				}
			).insert(ignore_permissions=True)
			made["outcomes"].append(name)
	for name in DEFAULT_REASONS:
		if not frappe.db.exists(REASON, name):
			frappe.get_doc({"doctype": REASON, "reason_name": name, "enabled": 1}).insert(
				ignore_permissions=True
			)
			made["reasons"].append(name)
	return made


def ensure_outcome_deletable(name) -> None:
	"""Refuse to delete an outcome a call uses, or one of the seven the product starts with."""
	count = frappe.db.count("Lead Activity", {"outcome": name})
	if count:
		frappe.throw(
			_("{0} is used by {1} call(s) and cannot be deleted. Disable it instead.").format(name, count),
			frappe.ValidationError,
		)
	if name in OUTCOME_NAMES:
		frappe.throw(_("{0} is a standard outcome and cannot be deleted. Disable it instead.").format(name))


def ensure_reason_deletable(name) -> None:
	"""Refuse to delete a lost reason a lead uses, or one of the standard ones."""
	count = frappe.db.count("Lead", {"lost_reason": name})
	if count:
		frappe.throw(
			_("{0} is used by {1} lead(s) and cannot be deleted. Disable it instead.").format(name, count),
			frappe.ValidationError,
		)
	if name in DEFAULT_REASONS:
		frappe.throw(_("{0} is a standard reason and cannot be deleted. Disable it instead.").format(name))


def clear_suggestions(stage) -> None:
	"""A stage is being deleted: outcomes that suggested it suggest nothing."""
	for name in frappe.get_all(OUTCOME, filters={"suggested_stage": stage}, pluck="name"):
		frappe.db.set_value(OUTCOME, name, "suggested_stage", None)


def list_outcomes(include_disabled=False) -> list[dict]:
	filters = {} if include_disabled else {"enabled": 1}
	rows = frappe.get_all(
		OUTCOME,
		filters=filters,
		fields=["name", "enabled", "suggested_stage", "needs_follow_up"],
		order_by="creation asc, name asc",
	)
	return [
		{
			"name": row.name,
			"enabled": cint(row.enabled),
			"suggested_stage": row.suggested_stage or "",
			"needs_follow_up": cint(row.needs_follow_up),
		}
		for row in rows
	]


def list_reasons(include_disabled=False) -> list[dict]:
	filters = {} if include_disabled else {"enabled": 1}
	rows = frappe.get_all(
		REASON, filters=filters, fields=["name", "enabled"], order_by="creation asc, name asc"
	)
	return [{"name": row.name, "enabled": cint(row.enabled)} for row in rows]


def _enabled_outcome(name):
	if not name or not frappe.db.exists(OUTCOME, name):
		frappe.throw(_("Choose an outcome from the list."), frappe.ValidationError)
	row = frappe.db.get_value(
		OUTCOME, name, ["name", "enabled", "suggested_stage", "needs_follow_up"], as_dict=True
	)
	if not row.enabled:
		frappe.throw(_("The outcome {0} is disabled. Choose another.").format(name), frappe.ValidationError)
	return row


def check_lost_reason(stage, lost_reason) -> str | None:
	"""A move to a Lost stage needs an enabled reason from the list. Any other stage needs none, and a
	reason given for it is ignored. Returns the reason to store, or None."""
	if frappe.db.get_value(pipeline.STAGE, stage, "stage_type") != "Lost":
		return None
	if not lost_reason or not frappe.db.exists(REASON, lost_reason):
		frappe.throw(_("Choose why this lead was lost."), frappe.ValidationError)
	if not frappe.db.get_value(REASON, lost_reason, "enabled"):
		frappe.throw(
			_("The reason {0} is disabled. Choose another.").format(lost_reason), frappe.ValidationError
		)
	return lost_reason


def log_call(
	lead, outcome, notes=None, duration_seconds=None, follow_up_at=None, stage=None, lost_reason=None
) -> dict:
	"""Record a call on a lead as a Call activity (SOS-P1-21). The caller has checked the user may write the lead.

	* The outcome must be an enabled one from the list.
	* An outcome that needs a follow up needs follow_up_at, a date and time in the future, and creates
	  the follow up (a Lead Task assigned to the lead's agent, SOS-P1-22 builds on it).
	* `stage` is the agent's own choice. The outcome's suggested stage is offered by the screen, never
	  applied here, and any stage is allowed whatever the consent status. A Lost stage needs a lost reason.
	Everything is checked before anything is written. Returns {"activity", "follow_up", "move"}."""
	row = _enabled_outcome(outcome)
	duration = cint(duration_seconds)
	if duration < 0:
		frappe.throw(_("The duration cannot be negative."), frappe.ValidationError)
	due = None
	if row.needs_follow_up:
		if not follow_up_at:
			frappe.throw(
				_("{0} needs a follow up. Choose its date and time.").format(outcome), frappe.MandatoryError
			)
		due = get_datetime(follow_up_at)
		if due <= now_datetime():
			frappe.throw(_("The follow up must be in the future."), frappe.ValidationError)
	reason = None
	if stage:
		if not frappe.db.exists(pipeline.STAGE, stage):
			frappe.throw(_("{0} is not a stage of the pipeline.").format(stage))
		if frappe.db.get_value("Lead", lead, "stage") != stage:
			reason = check_lost_reason(stage, lost_reason)

	activity = frappe.get_doc(
		{
			"doctype": "Lead Activity",
			"lead": lead,
			"activity_type": "Call",
			"activity_date": now_datetime(),
			"notes": notes,
			"outcome": row.name,
			"duration_seconds": duration,
		}
	)
	activity.flags.ignore_permissions = True  # the caller checked write on the lead
	activity.insert()
	task = None
	if due:
		task = frappe.get_doc(
			{
				"doctype": "Lead Task",
				"lead": lead,
				"title": _("Follow up: {0}").format(row.name),
				"due_at": due,
				"due_date": due.date(),
				"is_follow_up": 1,
				"notes": notes,
			}
		)
		task.flags.ignore_permissions = True
		task.insert()
		activity.db_set("follow_up", task.name, update_modified=False)
	move = pipeline.move_lead(lead, stage, reason) if stage else None
	return {"activity": activity.name, "follow_up": task.name if task else None, "move": move}
