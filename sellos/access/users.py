"""Manage users as a Company Admin (SOS-P1-17).

After the setup wizard a Company Admin invites users by email with a role, sets each user's Indian
mobile number (the number click to call rings first) and deactivates users who leave. It all happens
in the SellOS web app, never in the desk.

* The roles that can be given here are Company Admin and Agent. The Platform Admin role can never be
  given from this screen, and a user who holds it is never listed, changed or deactivated from it.
* The mobile number is stored on the User as +91 and ten digits. A user without one cannot use click
  to call, and the list says so.
* Deactivating a user ends their sessions at once and stops their sign in. Nothing is deleted. The
  user's open leads and tasks are listed so SOS-P1-19 can reassign them: this module reassigns nothing.
"""

import re

import frappe
from frappe import _
from frappe.sessions import clear_sessions
from frappe.utils import cint, validate_email_address

from sellos.access.registry import sellos_api
from sellos.access.roles import AGENT, COMPANY_ADMIN, PLATFORM_ADMIN
from sellos.config import setup_wizard

# The roles a Company Admin may give from the users screen. Never the Platform Admin.
INVITABLE_ROLES = [COMPANY_ADMIN, AGENT]
# The roles whose holders this screen lists and manages.
MANAGED_ROLES = INVITABLE_ROLES
MOBILE = re.compile(r"^\+91[6-9]\d{9}$")
LISTED_OPEN = 200


# --- Checks ---------------------------------------------------------------------------------------


def normalize_mobile(value) -> str:
	"""The number as +91 and ten digits, or "" when none was given. Raises on anything else."""
	text = re.sub(r"[\s\-()]", "", str(value or ""))
	if not text:
		return ""
	if not MOBILE.match(text):
		frappe.throw(_("Enter an Indian mobile number as +91 and ten digits."))
	return text


def _check_mobile_free(number, email=None):
	"""A mobile number belongs to one user, so that click to call rings the right person."""
	if number and frappe.db.exists("User", {"mobile_no": number, "name": ["!=", email or ""]}):
		frappe.throw(_("That mobile number already belongs to another user."))


def _roles_of(email) -> list[str]:
	return frappe.get_all("Has Role", filters={"parent": email, "parenttype": "User"}, pluck="role")


def _managed_user(email) -> str:
	"""The email of a user this screen may change, or an error. A Platform Admin is never one."""
	email = str(email or "").strip().lower()
	if not email or not frappe.db.exists("User", email):
		frappe.throw(_("That user does not exist."), frappe.DoesNotExistError)
	roles = _roles_of(email)
	if PLATFORM_ADMIN in roles or not set(roles) & set(MANAGED_ROLES):
		frappe.throw(_("You cannot manage this user here."), frappe.PermissionError)
	return email


# --- Reading --------------------------------------------------------------------------------------


def open_work(email) -> dict:
	"""The open leads and tasks of a user, for the Company Admin to reassign (SOS-P1-19)."""
	open_stages = frappe.get_all("Pipeline Stage", filters={"stage_type": "Open"}, pluck="name")
	leads = frappe.get_all(
		"Lead",
		filters={"assigned_to": email, "archived": 0, "stage": ["in", open_stages or [""]]},
		fields=["name", "lead_title", "stage"],
		order_by="modified desc",
		limit_page_length=LISTED_OPEN,
	)
	tasks = frappe.get_all(
		"Lead Task",
		filters={"assigned_to": email, "archived": 0, "status": "Open"},
		fields=["name", "title", "lead", "due_date"],
		order_by="due_date asc, creation asc",
		limit_page_length=LISTED_OPEN,
	)
	return {
		"open_leads": leads,
		"open_tasks": [{**t, "due_date": str(t.due_date) if t.due_date else None} for t in tasks],
	}


def _view(row, roles) -> dict:
	managed = sorted(set(roles) & set(MANAGED_ROLES))
	mobile = row.mobile_no or ""
	return {
		"email": row.name,
		"full_name": row.full_name or row.name,
		"roles": managed,
		"role": managed[0] if managed else "",
		"mobile": mobile,
		"enabled": bool(row.enabled),
		"can_click_to_call": bool(mobile),
		"signed_in_before": bool(row.last_login),
		"is_me": row.name == frappe.session.user,
	}


def _list() -> list[dict]:
	has_role = frappe.get_all(
		"Has Role",
		filters={"role": ["in", MANAGED_ROLES], "parenttype": "User"},
		fields=["parent", "role"],
	)
	roles: dict[str, list[str]] = {}
	for row in has_role:
		roles.setdefault(row.parent, []).append(row.role)
	# A Platform Admin who also holds a managed role is not listed.
	platform = set(
		frappe.get_all("Has Role", filters={"role": PLATFORM_ADMIN, "parenttype": "User"}, pluck="parent")
	)
	names = [n for n in roles if n not in platform and n != "Administrator"]
	rows = frappe.get_all(
		"User",
		filters={"name": ["in", names or [""]]},
		fields=["name", "full_name", "mobile_no", "enabled", "last_login"],
		order_by="enabled desc, creation asc",
	)
	return [_view(row, roles[row.name]) for row in rows]


@sellos_api(COMPANY_ADMIN)
def list_users():
	"""Every Company Admin and Agent of this company, active ones first, with what the screen needs."""
	users = _list()
	return {
		"users": users,
		"invitable_roles": INVITABLE_ROLES,
		"max_users": setup_wizard._max_users(),
		"active_users": sum(1 for u in users if u["enabled"]),
	}


@sellos_api(COMPANY_ADMIN)
def user_handover(email):
	"""The open leads and tasks of one user (SOS-P1-19 reassigns them)."""
	return open_work(_managed_user(email))


# --- Inviting -------------------------------------------------------------------------------------


def _send_invitation(user) -> bool:
	"""Send the welcome email with its set-password link. False when it could not be queued."""
	try:
		user.send_welcome_mail_to_user()
		return True
	except Exception:
		frappe.log_error("User invitation email failed")
		return False


def _active_count() -> int:
	return sum(1 for u in _list() if u["enabled"])


@sellos_api(COMPANY_ADMIN)
def invite_user(email, first_name, role, last_name="", mobile=""):
	"""Make a user with one role and email an invitation, with a link to set a password."""
	email = str(email or "").strip().lower()
	first_name = str(first_name or "").strip()[:60]
	if role not in INVITABLE_ROLES:
		frappe.throw(_("Choose Company Admin or Agent."))
	if not first_name:
		frappe.throw(_("Enter the person's first name."))
	if not validate_email_address(email):
		frappe.throw(_("Enter a valid email address."))
	if frappe.db.exists("User", email):
		frappe.throw(_("{0} already has an account.").format(email))
	number = normalize_mobile(mobile)
	_check_mobile_free(number)
	limit = setup_wizard._max_users()
	if limit and _active_count() >= limit:
		frappe.throw(_("Your plan allows {0} users. Remove one or ask for a bigger plan.").format(limit))

	user = frappe.get_doc(
		{
			"doctype": "User",
			"email": email,
			"first_name": first_name,
			"last_name": str(last_name or "").strip()[:60],
			"mobile_no": number,
			"send_welcome_email": 0,
			"roles": [{"role": role}],
		}
	)
	user.flags.ignore_permissions = True
	# Frappe queues a job to make the Contact unless it is installing. Make it inside this save.
	previous = frappe.flags.in_install
	frappe.flags.in_install = "sellos"
	try:
		user.insert()
	finally:
		frappe.flags.in_install = previous
	invited = _send_invitation(user)
	return {**list_users(), "invited": invited, "email": email}


@sellos_api(COMPANY_ADMIN)
def resend_invitation(email):
	"""Send the invitation again to a user who has not signed in yet."""
	email = _managed_user(email)
	user = frappe.get_doc("User", email)
	if not user.enabled:
		frappe.throw(_("{0} is deactivated. Reactivate the user first.").format(email))
	if user.last_login:
		frappe.throw(_("{0} has already signed in.").format(email))
	return {"invited": _send_invitation(user)}


# --- Changing -------------------------------------------------------------------------------------


@sellos_api(COMPANY_ADMIN)
def set_mobile(email, mobile):
	"""Set or clear the Indian mobile number that click to call rings first."""
	email = _managed_user(email)
	number = normalize_mobile(mobile)
	_check_mobile_free(number, email)
	frappe.db.set_value("User", email, "mobile_no", number)
	return next(u for u in _list() if u["email"] == email)


@sellos_api(COMPANY_ADMIN)
def deactivate_user(email):
	"""Stop a user's sign in at once, end their sessions and list their open leads and tasks."""
	email = _managed_user(email)
	if email == frappe.session.user:
		frappe.throw(_("You cannot deactivate yourself."))
	user = frappe.get_doc("User", email)
	user.flags.ignore_permissions = True
	user.enabled = 0
	user.save()
	clear_sessions(user=email, force=True)
	return {"email": email, "enabled": False, **open_work(email)}


@sellos_api(COMPANY_ADMIN)
def reactivate_user(email):
	"""Let a deactivated user sign in again, if the plan has room."""
	email = _managed_user(email)
	if not cint(frappe.db.get_value("User", email, "enabled")):
		limit = setup_wizard._max_users()
		if limit and _active_count() >= limit:
			frappe.throw(_("Your plan allows {0} users. Deactivate one first.").format(limit))
		user = frappe.get_doc("User", email)
		user.flags.ignore_permissions = True
		user.enabled = 1
		user.save()
	return next(u for u in _list() if u["email"] == email)
