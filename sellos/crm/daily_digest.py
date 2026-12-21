"""The daily digest (SOS-P7-14): a morning email with what is due.

Every morning at the time a Company Admin sets in SellOS Settings (default 08:00, India time) the scheduler
calls `send_due_digests`. Each person gets one email, by the widest of their roles:

* an Agent: their follow ups due today and overdue, the leads assigned to them since their last digest, and
  today's site visits;
* a Sales Manager: their team's numbers by agent (leads waiting for first contact, overdue follow ups,
  visits booked today);
* a Company Admin: the same numbers for the company.

The numbers are read from the Today screen's own function (`sellos.crm.today.today_view`) for that person
and that moment, so a digest and the screen cannot differ. A person with nothing to report gets no email, and
neither does a person who switched the digest off (`set_my_digest`). No phone number is ever written in it.

The WhatsApp STOP rule (CLAUDE.md decision 7, 24 November 2026): a person who sent STOP on WhatsApp is never
sent the digest on WhatsApp, whatever "Consent enforcement" says; the email is unaffected. The WhatsApp copy
is off until the person asks for it, and goes through `sellos.whatsapp.conversations.send` as an unprompted
message, the one place that rule is applied.

Running the job again the same day sends nothing twice: each person's last digest is kept.
"""

import re

import frappe
from frappe import _
from frappe.utils import (
	add_to_date,
	cint,
	escape_html,
	get_datetime,
	get_time,
	get_url,
	getdate,
	now_datetime,
)

from sellos import mail
from sellos.access import users
from sellos.access.registry import sellos_api
from sellos.access.roles import AGENT, COMPANY_ADMIN, SALES_MANAGER
from sellos.crm import follow_ups, today

PREFERENCE = "Digest Preference"
SETTINGS = "SellOS Settings"
DEFAULT_TIME = "08:00:00"
# A digest missed because the scheduler was down is still sent within this many hours of its time.
CATCH_UP_HOURS = 4
# The first digest of a person looks back this many hours for newly assigned leads.
FIRST_LOOK_BACK_HOURS = 24
MAX_LINES = 25
ADMIN, MANAGER, AGENT_KIND = "admin", "manager", "agent"
_NUMBER_RUN = re.compile(r"\+?\d[\d\s\-()]{5,}\d")
_TIME = re.compile(r"\d{1,2}:\d{2}(:\d{2})?")


# --- the settings -------------------------------------------------------------------------------------


def digest_time() -> str:
	"""The time of the digest as HH:MM:SS, falling back to 08:00."""
	value = frappe.db.get_single_value(SETTINGS, "digest_time")
	return str(get_time(value or DEFAULT_TIME))


@sellos_api(COMPANY_ADMIN)
def get_digest_settings():
	return {"digest_time": digest_time()[:5]}


@sellos_api(COMPANY_ADMIN)
def save_digest_settings(digest_time):
	"""Save the time of the morning digest, as HH:MM."""
	text = str(digest_time or "").strip()
	if not _TIME.fullmatch(text):
		frappe.throw(_("Enter the digest time as hours and minutes, for example 08:00."))
	hours, minutes = (int(part) for part in text.split(":")[:2])
	if hours > 23 or minutes > 59:
		frappe.throw(_("Enter the digest time as hours and minutes, for example 08:00."))
	frappe.db.set_single_value(SETTINGS, "digest_time", f"{hours:02d}:{minutes:02d}:00")
	return get_digest_settings()


# --- the per person switch ----------------------------------------------------------------------------


def _preference(user) -> dict:
	row = frappe.db.get_value(PREFERENCE, user, ["digest_on", "whatsapp_on", "last_digest_on"], as_dict=True)
	return row or frappe._dict(digest_on=1, whatsapp_on=0, last_digest_on=None)


def _set_preference(user, **values) -> None:
	if frappe.db.exists(PREFERENCE, user):
		frappe.db.set_value(PREFERENCE, user, values, update_modified=False)
		return
	frappe.get_doc({"doctype": PREFERENCE, "user": user, **values}).insert(ignore_permissions=True)


@sellos_api(COMPANY_ADMIN, SALES_MANAGER, AGENT)
def get_my_digest():
	"""The signed in user's own switch: the email digest on or off, and the WhatsApp copy."""
	row = _preference(frappe.session.user)
	return {"digest_on": cint(row.digest_on), "whatsapp_on": cint(row.whatsapp_on)}


@sellos_api(COMPANY_ADMIN, SALES_MANAGER, AGENT)
def set_my_digest(digest_on, whatsapp_on=None):
	"""Turn the signed in user's own digest on or off. It changes nobody else's."""
	values = {"digest_on": 1 if cint(digest_on) else 0}
	if whatsapp_on is not None:
		values["whatsapp_on"] = 1 if cint(whatsapp_on) else 0
	_set_preference(frappe.session.user, **values)
	return get_my_digest()


# --- who gets one -------------------------------------------------------------------------------------


def recipients() -> list[tuple[str, str]]:
	"""(user, kind) for each enabled Company Admin, Sales Manager and Agent, by their widest role."""
	kinds = {COMPANY_ADMIN: ADMIN, SALES_MANAGER: MANAGER, AGENT: AGENT_KIND}
	order = (ADMIN, MANAGER, AGENT_KIND)
	found = {}
	rows = frappe.get_all(
		"Has Role", filters={"role": ["in", list(kinds)], "parenttype": "User"}, fields=["parent", "role"]
	)
	for row in rows:
		if row.parent in ("Administrator", "Guest"):
			continue
		kind = kinds[row.role]
		if row.parent not in found or order.index(kind) < order.index(found[row.parent]):
			found[row.parent] = kind
	enabled = set(frappe.get_all("User", filters={"name": ["in", list(found)], "enabled": 1}, pluck="name"))
	return sorted((user, kind) for user, kind in found.items() if user in enabled)


# --- what is in one -----------------------------------------------------------------------------------


def _plain(text) -> str:
	"""A line of text with anything shaped like a phone number taken out."""
	return " ".join(_NUMBER_RUN.sub("", str(text or "")).split())


def _assigned_since(user, since) -> list[dict]:
	"""The leads given to the user after `since` that are still theirs and live."""
	rows = frappe.get_all(
		"Lead Assignment",
		filters={"to_agent": user, "creation": [">", since]},
		fields=["lead", "creation"],
		order_by="creation asc",
	)
	seen, out = set(), []
	for row in rows:
		if row.lead in seen:
			continue
		seen.add(row.lead)
		lead = frappe.db.get_value("Lead", row.lead, ["lead_title", "assigned_to", "archived"], as_dict=True)
		if lead and lead.assigned_to == user and not lead.archived:
			out.append({"lead": row.lead, "lead_title": lead.lead_title})
	return out


def _team_rows(view) -> list[dict]:
	"""One row per agent the screen shows: leads waiting for first contact, overdue follow ups and the visits
	of today, all taken from the lists of the Today screen."""
	rows = []
	for person in view["agents"]:
		mine = [row for row in view["follow_ups"] if row.agent == person["agent"]]
		rows.append(
			{
				"agent": person["agent"],
				"agent_name": person["agent_name"],
				"waiting": person["counts"]["new_leads"],
				"overdue": sum(1 for row in mine if row.get("state") == follow_ups.OVERDUE),
				"visits": person["counts"]["visits_today"],
			}
		)
	return [row for row in rows if row["waiting"] or row["overdue"] or row["visits"]]


def build(user, kind, now=None) -> dict | None:
	"""The digest of one person at one moment, or None when they have nothing to report.

	Returns {"user", "kind", "date", "subject", "sections": [(heading, [line, ...])], "team": [row, ...]}.
	A person's own digest has sections; a manager's or an admin's has team rows, one per agent.
	`now` fixes the clock for a test."""
	now = get_datetime(now) if now else now_datetime()
	day = getdate(now).strftime("%d %b %Y")
	view = today.today_view(user, now)
	sections, team = [], []
	if kind == AGENT_KIND:
		since = _preference(user).last_digest_on or add_to_date(now, hours=-FIRST_LOOK_BACK_HOURS)
		sections = [
			(
				_("Follow ups due today and overdue"),
				[
					f"{_plain(row.lead_title)}: {_plain(row.title)}"
					+ (f" ({_('overdue')})" if row.get("state") == follow_ups.OVERDUE else "")
					for row in view["follow_ups"]
				],
			),
			(
				_("New leads assigned to you"),
				[_plain(row["lead_title"]) for row in _assigned_since(user, since)],
			),
			(
				_("Site visits today"),
				[
					f"{str(row.visit_datetime)[11:16]} {_plain(row.lead_title)}"
					for row in view["visits_today"]
				],
			),
		]
		sections = [(heading, lines) for heading, lines in sections if lines]
		subject = _("Your day on {0}").format(day)
	else:
		team = _team_rows(view)
		subject = (_("Your team's day on {0}") if kind == MANAGER else _("The company's day on {0}")).format(
			day
		)
	if not sections and not team:
		return None
	return {
		"user": user,
		"kind": kind,
		"date": str(getdate(now)),
		"subject": subject,
		"sections": sections,
		"team": team,
	}


def render(digest) -> str:
	"""The email body: plain markup, every value escaped."""
	parts = [f"<p>{escape_html(_('Good morning.'))}</p>"]
	for heading, lines in digest["sections"]:
		parts.append(f"<h3>{escape_html(heading)} ({len(lines)})</h3><ul>")
		parts += [f"<li>{escape_html(line)}</li>" for line in lines[:MAX_LINES]]
		if len(lines) > MAX_LINES:
			parts.append(f"<li>{escape_html(_('and {0} more').format(len(lines) - MAX_LINES))}</li>")
		parts.append("</ul>")
	if digest["team"]:
		parts.append("<table border='1' cellpadding='4' cellspacing='0'><tr>")
		for head in (_("Agent"), _("Waiting for first contact"), _("Overdue follow ups"), _("Visits today")):
			parts.append(f"<th>{escape_html(head)}</th>")
		parts.append("</tr>")
		for row in digest["team"]:
			parts.append(
				f"<tr><td>{escape_html(row['agent_name'])}</td><td>{row['waiting']}</td>"
				f"<td>{row['overdue']}</td><td>{row['visits']}</td></tr>"
			)
		parts.append("</table>")
	parts.append(f"<p>{escape_html(get_url('/sellos/crm/today'))}</p>")
	return "".join(parts)


def whatsapp_text(digest) -> str:
	"""The short WhatsApp copy: counts only."""
	if digest["team"]:
		return _(
			"Your day: {0} leads waiting for first contact, {1} overdue follow ups, {2} visits today."
		).format(
			sum(r["waiting"] for r in digest["team"]),
			sum(r["overdue"] for r in digest["team"]),
			sum(r["visits"] for r in digest["team"]),
		)
	return " ".join(f"{heading}: {len(lines)}." for heading, lines in digest["sections"])


# --- sending ------------------------------------------------------------------------------------------


def _leads_of(user) -> list[str]:
	"""The live leads of the clients who own the user's mobile number: the way a person who writes to the
	company on WhatsApp is found."""
	from sellos.crm.duplicates import find_matches

	number = frappe.db.get_value("User", user, "mobile_no")
	leads = []
	for match in find_matches(phone=number) if number else []:
		leads += frappe.get_all(
			"Lead", filters={"client": match["name"]}, pluck="name", order_by="creation desc"
		)
	return leads


def whatsapp_stopped(user) -> bool:
	"""True when the person sent STOP on WhatsApp and has not opted in since (CLAUDE.md decision 7). It is
	read from the same stored messages as every other unprompted WhatsApp message."""
	from sellos.whatsapp import conversations

	return any(conversations.whatsapp_stopped(lead) for lead in _leads_of(user))


def _send_whatsapp(user, digest) -> str:
	"""'sent', 'stopped' (a WhatsApp STOP) or 'skipped'. Never raises: the email does not depend on it."""
	from sellos.whatsapp import conversations

	if whatsapp_stopped(user):
		return "stopped"
	leads = [lead for lead in _leads_of(user) if not frappe.db.get_value("Lead", lead, "archived")]
	if not leads:
		return "skipped"
	try:
		result = conversations.send(leads[0], text=whatsapp_text(digest), system=True, unprompted=True)
	except Exception:
		frappe.log_error(title="Daily digest WhatsApp failed")
		return "skipped"
	if result.get("sent"):
		return "sent"
	return "stopped" if result.get("reason") == "whatsapp_stop" else "skipped"


def _email(user, digest) -> bool:
	"""Queue the email. False when this site has no outgoing email account yet, or the queue refused it."""
	if not users.mail_ready():
		return False
	address = frappe.db.get_value("User", user, "email") or user
	try:
		mail.send_mail(recipients=[address], subject=digest["subject"], message=render(digest)).check()
	except Exception:
		frappe.log_error(title="Daily digest email failed")
		return False
	return True


def send_one(user, kind, now=None) -> dict:
	"""Send one person's digest. Returns {"user", "email", "whatsapp", "reason"}: `reason` says why nothing
	was sent ("off", "nothing", "already sent")."""
	now = get_datetime(now) if now else now_datetime()
	result = {"user": user, "email": False, "whatsapp": "", "reason": ""}
	preference = _preference(user)
	if not cint(preference.digest_on):
		result["reason"] = "off"
		return result
	if preference.last_digest_on and getdate(preference.last_digest_on) == getdate(now):
		result["reason"] = "already sent"
		return result
	digest = build(user, kind, now)
	if digest is None:
		result["reason"] = "nothing"
		return result
	result["email"] = _email(user, digest)
	if cint(preference.whatsapp_on):
		result["whatsapp"] = _send_whatsapp(user, digest)
	if result["email"] or result["whatsapp"] == "sent":
		_set_preference(user, last_digest_on=now)
	return result


def send_due_digests(now=None) -> dict:
	"""The scheduler's job: from the digest time until CATCH_UP_HOURS after it, send each person's digest once
	a day. Returns {"sent": n, "people": [...]}."""
	now = get_datetime(now) if now else now_datetime()
	start = get_datetime(f"{getdate(now)} {digest_time()}")
	if not start <= now < add_to_date(start, hours=CATCH_UP_HOURS):
		return {"sent": 0, "people": []}
	people = [send_one(user, kind, now) for user, kind in recipients()]
	return {"sent": sum(1 for p in people if p["email"]), "people": people}
