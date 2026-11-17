"""The one function that evaluates consent for a contact (SOS-P2-04).

Consent never blocks (Jayman, 10 November 2026). Every dial, SMS send and WhatsApp send calls
`check_contact` first. It records a Consent Check with the lead's status and warning, and returns
them for the caller to write on its own log entry. This is the only place consent is evaluated, and
the only place a contact can be refused on it: no other module and no screen checks or refuses.

* Consent enforcement Off (the default on a new company site): nothing is ever refused. The status and
  warning are recorded and shown.
* Consent enforcement On: a lead that is not Consented is refused, the refusal is logged with its
  reason, and the result carries the reason for the screen to show.
* A promotional contact on the 022 number (service and transactional calls only) adds a warning. It
  is never refused for that.
"""

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from sellos.access.registry import sellos_api
from sellos.access.roles import COMPANY_ADMIN
from sellos.crm import consent

SETTINGS = "SellOS Settings"
CHECK = "Consent Check"
CALL, SMS, WHATSAPP = "Call", "SMS", "WhatsApp"
CHANNELS = (CALL, SMS, WHATSAPP)
LINE_022 = "022"
PROMOTIONAL = "promotional"


def enforcement_on() -> bool:
	return bool(cint(frappe.db.get_single_value(SETTINGS, "consent_enforcement")))


def _warning_for(lead, status) -> tuple[str, str]:
	level, message = consent.WARNINGS[status]
	if status == consent.OPTED_OUT:
		row = frappe.db.get_value("Lead", lead, ["opted_out_on", "opted_out_source"], as_dict=True)
		message = _("Opted out on {0} through {1}. This lead asked to stop being contacted.").format(
			str(row.opted_out_on)[:16], row.opted_out_source or _("an unrecorded source")
		)
	return level or "", message


def check_contact(
	lead, channel, purpose=None, line=None, reference_doctype=None, reference_name=None
) -> dict:
	"""Evaluate consent for one call, SMS or WhatsApp message to `lead`, and record it.

	Returns `proceed` (False only when enforcement is On and the lead is not Consented), `refused`,
	`reason`, `status`, `warning_level`, `warning`, `enforcement_on` and `check` (the Consent Check
	name, for the log entry to link to)."""
	if channel not in CHANNELS:
		frappe.throw(_("The channel must be Call, SMS or WhatsApp."))
	status = consent.compute_status(lead)
	level, warning = _warning_for(lead, status)
	notes = [warning] if warning else []
	if line == LINE_022 and str(purpose or "").strip().lower() == PROMOTIONAL:
		notes.append(_("The 022 number is for service and transactional calls. This contact is promotional."))
		level = level or "amber"
	warning = " ".join(notes)

	enforcing = enforcement_on()
	refused = enforcing and status != consent.CONSENTED
	reason = ""
	if refused:
		reason = _("Consent enforcement is On and this lead is {0}, so the {1} was not made.").format(
			status, channel
		)
	doc = frappe.get_doc(
		{
			"doctype": CHECK,
			"lead": lead,
			"channel": channel,
			"purpose": purpose,
			"line": line,
			"consent_status": status,
			"warning_level": level,
			"warning": warning,
			"enforcement_on": 1 if enforcing else 0,
			"refused": 1 if refused else 0,
			"reason": reason,
			"checked_on": now_datetime(),
			"checked_by": frappe.session.user,
			"reference_doctype": reference_doctype,
			"reference_name": reference_name,
		}
	).insert(ignore_permissions=True)
	return {
		"proceed": not refused,
		"refused": bool(refused),
		"reason": reason,
		"status": status,
		"warning_level": level,
		"warning": warning,
		"enforcement_on": enforcing,
		"check": doc.name,
	}


def link_log_entry(check, doctype, name) -> None:
	"""Attach the call log or message log entry to its Consent Check, once the entry exists."""
	doc = frappe.get_doc(CHECK, check)
	doc.reference_doctype = doctype
	doc.reference_name = name
	doc.flags.ignore_permissions = True
	doc.save()


@sellos_api(COMPANY_ADMIN)
def get_consent_enforcement():
	return {"consent_enforcement": enforcement_on()}


@sellos_api(COMPANY_ADMIN)
def set_consent_enforcement(enabled):
	"""Turn Consent enforcement On or Off. Only a Company Admin. The change is logged by change tracking."""
	settings = frappe.get_doc(SETTINGS)
	settings.consent_enforcement = 1 if cint(enabled) else 0
	settings.save(ignore_permissions=True)
	return get_consent_enforcement()
