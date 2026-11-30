"""Campaign forms: the forms a Company Admin builds and copies onto the company's website (SOS-P4-11).

A campaign form is a record (`Campaign Form`) with a name, a campaign tag, the fields it asks, its consent
wording, the website domains it may be used on, and a state: Active or Off. It is not a new kind of guest
method. The form on the website submits to the existing public intake method of SOS-P1-09
(`sellos.crm.website_form.submit_website_lead`, scope Lead intake), which SOS-P4-12 extends to take the form's
extra fields, tag the lead with the campaign and refuse a form that is Off. CLAUDE.md's "Public intake forms"
rules apply unchanged.

* Only a Company Admin builds forms. Nothing is deleted: a form is archived, and can be restored.
* The fields offered are the fields the website form endpoint accepts (`website_form.FIELDS`), minus its
  technical ones. A requirement field is offered once the endpoint accepts it.
* The consent wording defaults to the company setting "Consent wording"; `{company}` is replaced with the
  company's display name where it is shown (`render_wording`, SOS-N22).
* The snippet carries the company's Lead intake key and no other key. Only its hash is kept (SOS-P1-09), so a
  snippet holds the key only when it is built with it: when the key is made, or when the Company Admin gives
  the key. Otherwise it holds a placeholder to replace. Rotating the key stops every snippet already copied.
* The form renders in the host page (no iframe) and carries no styling, so the site's own design applies.

Consent never blocks: nothing here looks at consent status.
"""

import html
import re

import frappe
from frappe import _
from frappe.utils import get_url

from sellos.access import intake_keys
from sellos.access.partner_registrations import company_display_name, raw_consent_wording, render_wording
from sellos.access.registry import sellos_api
from sellos.access.roles import COMPANY_ADMIN
from sellos.crm import requirements, website_form

DOCTYPE = "Campaign Form"
ACTIVE, OFF = "Active", "Off"
STATUSES = (ACTIVE, OFF)
ALWAYS_ASKED = ("name", "phone")
# The website endpoint's own fields that a visitor fills in. The rest (form, consent_wording, stop) are the
# form script's.
VISITOR_FIELDS = ("name", "phone", "email", "message")
MAX_DOMAINS = 20
MAX_NAME = 100
MAX_WORDING = 2000
KEY_PLACEHOLDER = "PASTE_YOUR_LEAD_INTAKE_KEY"
SCRIPT_PATH = "/assets/sellos/campaign-form.js"
ROTATE_WARNING = (
	"Making a new Lead intake key stops the old one. Every embed snippet and WordPress shortcode already "
	"copied onto a website, and the website form, must be updated with the new key."
)
# An underscore is allowed inside a name because development hosts use one (sellos_test.localhost).
_DOMAIN = re.compile(r"^(?:[a-z0-9](?:[a-z0-9_-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
EDITABLE = ("form_name", "campaign_tag", "status", "fields", "consent_wording", "allowed_domains")


def offered_fields() -> list[str]:
	"""The fields a form may ask: what the website endpoint accepts and a visitor fills in, plus the
	requirement fields it accepts."""
	accepted = website_form.FIELDS
	return [f for f in (*VISITOR_FIELDS, *requirements.REQUIREMENT_FIELDS) if f in accepted]


def _lines(value) -> list[str]:
	"""A text with one value per line, or a list, as a clean list: trimmed, no blanks, no repeats."""
	if isinstance(value, str):
		value = re.split(r"[\n,]", value)
	out = []
	for item in value or []:
		item = " ".join(str(item or "").split())
		if item and item not in out:
			out.append(item)
	return out


def clean_domain(value: str) -> str:
	"""A website domain from what a person pastes (an address, with a scheme, path or port, is cut down to its
	host). Throws when it is not a domain name."""
	host = re.sub(r"^[a-z][a-z0-9+.-]*://", "", (value or "").strip().lower())
	host = re.split(r"[/?#]", host, maxsplit=1)[0].rsplit("@", 1)[-1]
	host = host.split(":", 1)[0].strip(".")
	# The address this site is served from is always a fair origin for its own test page (SOS-P4-12), even when
	# it is a single word such as a CI host name.
	own_site = (getattr(frappe.local, "site", None) or "").strip().lower()
	if not _DOMAIN.match(host) and not (own_site and host == own_site):
		frappe.throw(_("{0} is not a website domain. Use a name such as www.example.com.").format(value))
	return host


def clean(doc) -> None:
	"""Check and tidy a Campaign Form before it is saved (the controller's validate)."""
	doc.form_name = " ".join((doc.form_name or "").split())
	doc.campaign_tag = " ".join((doc.campaign_tag or "").split())
	if not doc.form_name or len(doc.form_name) > MAX_NAME:
		frappe.throw(_("Give the form a name of up to {0} characters.").format(MAX_NAME))
	if not doc.campaign_tag or len(doc.campaign_tag) > MAX_NAME:
		frappe.throw(_("Give the form a campaign tag of up to {0} characters.").format(MAX_NAME))
	if doc.status not in STATUSES:
		frappe.throw(_("A form is Active or Off."))
	offered = offered_fields()
	chosen = [f for f in _lines(doc.form_fields) if f != ""]
	unknown = [f for f in chosen if f not in offered]
	if unknown:
		frappe.throw(_("The website form does not accept {0}.").format(", ".join(unknown)))
	chosen = [*ALWAYS_ASKED, *[f for f in chosen if f not in ALWAYS_ASKED]]
	doc.form_fields = "\n".join(chosen)
	wording = (
		doc.consent_wording or ""
	).strip() or raw_consent_wording()  # the company setting is the default
	if len(wording) > MAX_WORDING:
		frappe.throw(_("The consent wording is up to {0} characters.").format(MAX_WORDING))
	doc.consent_wording = wording
	domains = [clean_domain(d) for d in _lines(doc.allowed_domains)]
	domains = list(dict.fromkeys(domains))
	if len(domains) > MAX_DOMAINS:
		frappe.throw(_("A form may list up to {0} website domains.").format(MAX_DOMAINS))
	doc.allowed_domains = "\n".join(domains)


# --- what the website form asks of a form (used by SOS-P4-12) ----------------------------------------------


def is_accepting(name: str) -> bool:
	"""True when the form exists, is Active and is not archived. An Off or archived form submits nothing."""
	row = frappe.db.get_value(DOCTYPE, name, ["status", "archived"], as_dict=True) if name else None
	return bool(row and row.status == ACTIVE and not row.archived)


def domain_allowed(name: str, host: str) -> bool:
	"""True when the host is one of the form's allowed website domains. A form with no domains is allowed
	nowhere."""
	try:
		host = clean_domain(host)
	except frappe.ValidationError:
		return False
	return host in _lines(frappe.db.get_value(DOCTYPE, name, "allowed_domains") or "")


# --- the text to copy ---------------------------------------------------------------------------------------


def script_url() -> str:
	return f"{get_url()}{SCRIPT_PATH}"


def _check_key(key):
	if key is None or key == "":
		return KEY_PLACEHOLDER
	if not intake_keys.key_valid(key, intake_keys.LEAD_INTAKE):
		frappe.throw(_("That is not the company's live Lead intake key."))
	return key


def form_attributes(form: str) -> str:
	"""The form's fields and the consent wording as the visitor sees it (the company name filled in), as
	attributes of the div (SOS-P4-12). The script draws the form from them and reads no record. A change to
	the form means copying the snippet again. A form that is not found has none."""
	row = frappe.db.get_value(DOCTYPE, form, ["form_fields", "consent_wording"], as_dict=True)
	if not row:
		return ""
	fields = ",".join(_lines(row.form_fields))
	wording = html.escape(render_wording(row.consent_wording or ""), quote=True)
	return f' data-sellos-fields="{html.escape(fields, quote=True)}" data-sellos-wording="{wording}"'


def embed_snippet(form: str, key: str = KEY_PLACEHOLDER) -> str:
	"""A div and one script tag. No iframe and no styling: the form is drawn in the page, as plain elements
	with stable class names, and the site's own design applies."""
	return (
		f'<div class="sellos-campaign-form" data-sellos-form="{form}"{form_attributes(form)}></div>\n'
		f'<script src="{script_url()}" data-sellos-key="{key}" async></script>'
	)


def wordpress_shortcode(form: str) -> str:
	return f'[sellos_form id="{form}"]'


def wordpress_code(form: str, key: str = KEY_PLACEHOLDER) -> str:
	"""The few lines that register the shortcode in the WordPress theme (its functions.php). The fields and
	wording are those of the form when the lines were made."""
	attrs = form_attributes(form).replace("\\", "\\\\").replace("'", "\\'")
	return (
		"add_shortcode( 'sellos_form', function ( $atts ) {\n"
		f"\t$atts = shortcode_atts( array( 'id' => '{form}' ), $atts );\n"
		f"\treturn '<div class=\"sellos-campaign-form\" data-sellos-form=\"' . esc_attr( $atts['id'] ) . '\"{attrs}></div>'\n"
		f'\t\t. \'<script src="{script_url()}" data-sellos-key="{key}" async></script>\';\n'
		"} );"
	)


def snippets_for(form: str, key: str | None = None) -> dict:
	key = _check_key(key)
	return {
		"form": form,
		"has_key": key != KEY_PLACEHOLDER,
		"embed": embed_snippet(form, key),
		"shortcode": wordpress_shortcode(form),
		"shortcode_code": wordpress_code(form, key),
	}


# --- the Company Admin's screen -----------------------------------------------------------------------------


def _row(doc) -> dict:
	"""A form for the screen. The wording is the text as the visitor sees it, with the company name in."""
	return {
		"name": doc.name,
		"form_name": doc.form_name,
		"campaign_tag": doc.campaign_tag,
		"status": doc.status,
		"fields": _lines(doc.form_fields),
		"consent_wording": doc.consent_wording,
		"consent_wording_shown": render_wording(doc.consent_wording),
		"allowed_domains": _lines(doc.allowed_domains),
		"archived": int(bool(doc.archived)),
		"archived_on": doc.archived_on,
		"modified": doc.modified,
	}


def _get(name: str):
	if not name or not frappe.db.exists(DOCTYPE, name):
		frappe.throw(_("That campaign form was not found."), frappe.DoesNotExistError)
	return frappe.get_doc(DOCTYPE, name)


@sellos_api(COMPANY_ADMIN)
def list_campaign_forms(include_archived=0):
	"""The company's campaign forms, newest first, with what the builder needs: the fields it may offer, the
	default wording and whether a Lead intake key exists."""
	filters = {} if int(include_archived or 0) else {"archived": 0}
	names = frappe.get_all(DOCTYPE, filters, pluck="name", order_by="creation desc")
	return {
		"forms": [_row(frappe.get_doc(DOCTYPE, n)) for n in names],
		"offered_fields": offered_fields(),
		"always_asked": list(ALWAYS_ASKED),
		"default_wording": raw_consent_wording(),
		"company_name": company_display_name(),
		"statuses": list(STATUSES),
		"has_key": bool(intake_keys.active_keys(intake_keys.LEAD_INTAKE)),
		"rotate_warning": _(ROTATE_WARNING),
	}


@sellos_api(COMPANY_ADMIN)
def save_campaign_form(values, name=None):
	"""Make a campaign form, or change one. `values` holds form_name, campaign_tag, status, fields (a list),
	consent_wording and allowed_domains (a list or one per line). An archived form is restored first."""
	values = frappe.parse_json(values) if isinstance(values, str) else (values or {})
	unknown = sorted(set(values) - set(EDITABLE))
	if unknown:
		frappe.throw(_("A campaign form has no {0}.").format(", ".join(unknown)))
	doc = _get(name) if name else frappe.new_doc(DOCTYPE)
	if name and doc.archived:
		frappe.throw(_("This form is archived. Restore it before changing it."))
	for key in EDITABLE:
		if key in values:
			value = values[key]
			if key in ("fields", "allowed_domains"):
				value = "\n".join(_lines(value))
			doc.set("form_fields" if key == "fields" else key, value)
	doc.save() if name else doc.insert()
	return _row(doc)


def _set_archived(name, archived: int) -> dict:
	doc = _get(name)
	doc.archived = archived
	doc.save()
	return _row(doc)


@sellos_api(COMPANY_ADMIN)
def archive_campaign_form(name):
	"""Archive a form. It stays in the archive, is never deleted, and submits nothing."""
	return _set_archived(name, 1)


@sellos_api(COMPANY_ADMIN)
def restore_campaign_form(name):
	return _set_archived(name, 0)


@sellos_api(COMPANY_ADMIN)
def campaign_form_snippets(name, key=None):
	"""The embed snippet and the WordPress shortcode for a form. They carry the company's Lead intake key
	only when `key` is given and is that live key; otherwise a placeholder (only a hash of the key is kept)."""
	doc = _get(name)
	return snippets_for(doc.name, key)


@sellos_api(COMPANY_ADMIN)
def rotate_campaign_key():
	"""Make a new Lead intake key and stop the old ones. The key is in the answer once, with the snippet of
	every form that is not archived, and a warning that snippets already copied must be updated."""
	key = intake_keys.make_key(intake_keys.LEAD_INTAKE, "Website form", replace=True)
	names = frappe.get_all(DOCTYPE, {"archived": 0}, pluck="name", order_by="creation desc")
	return {
		"key": key,
		"warning": _(ROTATE_WARNING),
		"snippets": {n: snippets_for(n, key) for n in names},
	}
