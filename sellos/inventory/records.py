"""Rules shared by the inventory records (SOS-P4-01): Developer, Project, Unit and Property.

* Nothing is deleted. A record is archived, and every delete is refused (the CRM rule, P1.06).
* A Unit and a Property each have a status, Available, Held or Sold, and every change to it is
  written to the record's status log, with who changed it and when. The log cannot be edited.
* SOS-P4-02 adds Booked and Blocked to the statuses.
"""

import re

import frappe
from frappe import _
from frappe.utils import now_datetime

AVAILABLE = "Available"
HELD = "Held"
SOLD = "Sold"
STATUSES = (AVAILABLE, HELD, SOLD)
CONFIGURATIONS = ("1 RK", "1 BHK", "2 BHK", "3 BHK", "4 BHK and above")

# Registration numbers differ by state (P51900012345, PRM/KA/RERA/1251/309/PR/171210/001234): letters,
# digits, slash, dash and dot, at least five characters.
_RERA = re.compile(r"^[A-Z0-9][A-Z0-9/.\-]{4,49}$")


def normalise_rera(value) -> str:
	"""Upper case with no spaces: 'p5190 0012345' and 'P51900012345' are the same number."""
	return "".join(str(value or "").split()).upper()


def check_rera(value) -> str:
	number = normalise_rera(value)
	if not number:
		frappe.throw(_("Enter the project's RERA number."), frappe.MandatoryError)
	if not _RERA.match(number):
		frappe.throw(
			_("The RERA number {0} is not valid. Use letters, digits, slash, dash and dot only.").format(
				value
			),
			frappe.ValidationError,
		)
	return number


def check_measures(doc) -> None:
	"""Carpet area is above zero, and parking is not negative."""
	if doc.carpet_area is None or float(doc.carpet_area) <= 0:
		frappe.throw(_("Carpet area must be more than zero."), frappe.ValidationError)
	if int(doc.parking or 0) < 0:
		frappe.throw(_("Parking slots cannot be negative."), frappe.ValidationError)


def _row(row) -> tuple:
	return (row.name, str(row.changed_on), row.changed_by, row.from_status or "", row.to_status)


def log_status(doc) -> None:
	"""Write the status log of a Unit or Property.

	A new record starts with one line (nothing to its first status). An existing record gets one line
	when its status changes. A log that was edited, shortened or filled by hand is refused, and a new
	record's own log is thrown away and written again, so the log can only be made by this function.
	"""
	if doc.status not in STATUSES:
		frappe.throw(_("The status must be one of: {0}.").format(", ".join(STATUSES)))
	before = None if doc.is_new() else doc.get_doc_before_save()
	if before is None:
		doc.set("status_log", [])
		old = ""
	else:
		stored = [_row(row) for row in before.status_log]
		if [_row(row) for row in doc.status_log][: len(stored)] != stored or len(doc.status_log) != len(
			stored
		):
			frappe.throw(_("The status log cannot be changed."), frappe.PermissionError)
		if before.status == doc.status:
			return
		old = before.status
	doc.append(
		"status_log",
		{
			"changed_on": now_datetime(),
			"changed_by": frappe.session.user,
			"from_status": old,
			"to_status": doc.status,
		},
	)
