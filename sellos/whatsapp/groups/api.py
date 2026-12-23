"""The "WhatsApp groups" page and the Channel Partners list's contacts from WhatsApp. Company Admin only.

No export file is ever saved: its bytes are read in this request and dropped. Nothing here sends anything.
"""

import base64
import binascii

import frappe
from frappe import _
from frappe.utils import cint, get_url

from sellos.access import intake_keys
from sellos.access.registry import sellos_api
from sellos.access.roles import COMPANY_ADMIN
from sellos.whatsapp.groups import extract, importer, jobs, parser, partners

MAX_FILES = 40
MAX_UPLOAD_CHARS = 30 * 1024 * 1024
INLINE_LIMIT = 50  # more waiting messages than this, or any with an AI key, are read on the worker
ENDPOINT = "/api/method/sellos.whatsapp.groups.listener.receive"


def _groups() -> list[dict]:
	since = partners.active_since()
	rows = frappe.get_all(
		"WhatsApp Group",
		fields=["name", "group_name", "enabled", "last_import", "messages_read", "listings_found"],
		order_by="group_name asc",
	)
	seen = frappe.get_all(
		"WhatsApp Group Sender", fields=["whatsapp_group", "phone_key"], filters={"phone_key": ["is", "set"]}
	)
	contacts = {
		p.phone_key: p
		for p in frappe.get_all(partners.PARTNER, fields=["phone_key", "source", "status", "last_message_on"])
	}
	for row in rows:
		here = [
			contacts[s.phone_key] for s in seen if s.whatsapp_group == row.name and s.phone_key in contacts
		]
		new = [
			c
			for c in here
			if c.status != partners.IS_FIRM and c.source == f"WhatsApp group: {row.group_name}"
		]
		row["new_partners"] = len(new)
		row["active_partners"] = sum(1 for c in here if c.last_message_on and c.last_message_on >= since)
	return rows


def _requirements() -> list[dict]:
	groups = dict(frappe.get_all("WhatsApp Group", fields=["name", "group_name"], as_list=True))
	rows = frappe.get_all(
		"WhatsApp Requirement",
		fields=["name", "whatsapp_group", "posted_on", "poster_name", "phone", "text", "locality"],
		order_by="posted_on desc, name asc",
		limit=200,
	)
	for row in rows:
		row["group_name"] = groups.get(row.pop("whatsapp_group"), "")
	return rows


def _summary():
	names = frappe.get_all("WhatsApp Import", pluck="name", order_by="creation desc", limit=1)
	if not names:
		return None
	doc = frappe.get_doc("WhatsApp Import", names[0])
	keys = (
		"files_read",
		"messages_read",
		"listings_found",
		"merged_reposts",
		"new_partners",
		"updated_partners",
		"no_number",
		"waiting",
		"status",
		"note",
	)
	return {key: doc.get(key) for key in keys}


@sellos_api(COMPANY_ADMIN)
def get_whatsapp_groups():
	settings = frappe.get_doc("WhatsApp Import Settings")
	return {
		"groups": _groups(),
		"summary": _summary(),
		"requirements": _requirements(),
		"ai_ready": extract.ai_ready(),
		"waiting": frappe.db.count(importer.POST, {"state": importer.WAITING}),
		"active_days": cint(settings.active_days) or 90,
		"keep_text_days": cint(settings.keep_text_days) or 90,
		"key_made": bool(intake_keys.active_keys(intake_keys.WHATSAPP_INTAKE)),
		"endpoint": get_url(ENDPOINT),
	}


def _decode(entry) -> tuple[str, bytes]:
	filename = str((entry or {}).get("filename") or "")[:200]
	try:
		return filename, base64.b64decode(str(entry.get("content_base64") or ""), validate=True)
	except (binascii.Error, ValueError, AttributeError) as error:
		raise parser.BadExport("the file could not be read") from error


@sellos_api(COMPANY_ADMIN, methods=["POST"])
def upload_whatsapp_exports(files):
	"""Import chat exports: [{filename, content_base64, group_name}], one file per group."""
	files = frappe.parse_json(files) if isinstance(files, str) else files
	if not isinstance(files, list) or not files:
		frappe.throw(_("Choose at least one export file."))
	if len(files) > MAX_FILES:
		frappe.throw(_("Upload at most {0} files at a time.").format(MAX_FILES))
	if sum(len(str(f.get("content_base64") or "")) for f in files if isinstance(f, dict)) > MAX_UPLOAD_CHARS:
		frappe.throw(_("These files are too large together. Upload fewer at a time."))
	totals = dict.fromkeys(
		("files_read", "messages_read", "no_number", "new_partners", "updated_partners"), 0
	)
	phones, waiting, problems = set(), [], []
	for entry in files:
		filename = str(entry.get("filename") or "") if isinstance(entry, dict) else ""
		try:
			filename, data = _decode(entry)
			chat = parser.parse_chat(parser.read_export(filename, data))
		except parser.BadExport:
			problems.append(_("{0} is not a WhatsApp chat export.").format(filename or _("A file")))
			continue
		if not chat.messages:
			problems.append(_("No messages were found in {0}.").format(filename))
			continue
		source = parser.group_name_from_file(filename) or chat.group_name
		label = str(entry.get("group_name") or "").strip()
		if not (source or label):
			problems.append(_("Type the group name for {0}.").format(filename))
			continue
		group = importer.group_for(source or label, label)
		totals["files_read"] += 1
		if not group.enabled:
			problems.append(_("{0} is switched off, so its messages were not read.").format(group.group_name))
			continue
		done = importer.store(
			group, [importer.Incoming(m.sent_on, m.sender, m.text, m.event) for m in chat.messages]
		)
		totals["messages_read"] += done["messages"]
		totals["no_number"] += len(done["no_number"])
		phones |= done["phones"]
		waiting += done["waiting"]
	totals["new_partners"], totals["updated_partners"] = partners.refresh(phones)
	run = frappe.get_doc(
		{
			"doctype": "WhatsApp Import",
			**totals,
			"status": "Reading" if waiting else "Done",
			"waiting": len(waiting),
		}
	).insert(ignore_permissions=True)
	if waiting:
		if extract.ai_ready() or len(waiting) > INLINE_LIMIT:
			jobs.enqueue(waiting, run=run.name)
		else:
			importer.read_posts(waiting, run=run.name)
	return {"summary": _summary(), "problems": problems}


@sellos_api(COMPANY_ADMIN, methods=["POST"])
def save_whatsapp_group(name, group_name=None, enabled=None):
	if not frappe.db.exists("WhatsApp Group", name):
		frappe.throw(_("That group is not there."), frappe.DoesNotExistError)
	doc = frappe.get_doc("WhatsApp Group", name)
	if group_name is not None:
		label = " ".join(str(group_name).split())[:140]
		if not label:
			frappe.throw(_("Enter the group name."))
		if frappe.db.exists("WhatsApp Group", {"group_name": label, "name": ["!=", name]}):
			frappe.throw(_("Another group already has that name."))
		doc.group_name = label
	if enabled is not None:
		doc.enabled = 1 if cint(enabled) else 0
	doc.save(ignore_permissions=True)
	return {"groups": _groups()}


@sellos_api(COMPANY_ADMIN, methods=["POST"])
def create_whatsapp_intake_key():
	"""Make or rotate the listener's key. This is the only time it is returned; only its hash is kept."""
	key = intake_keys.make_key(intake_keys.WHATSAPP_INTAKE, "WhatsApp listener", replace=True)
	return {"key": key, "endpoint": get_url(ENDPOINT)}


@sellos_api(COMPANY_ADMIN, methods=["POST"])
def save_whatsapp_import_settings(active_days, keep_text_days):
	values = {"active_days": cint(active_days), "keep_text_days": cint(keep_text_days)}
	if not all(1 <= v <= 3650 for v in values.values()):
		frappe.throw(_("Give the days as a number from 1 to 3650."))
	doc = frappe.get_doc("WhatsApp Import Settings")
	doc.update(values)
	doc.save(ignore_permissions=True)
	return values


@sellos_api(COMPANY_ADMIN, methods=["POST"])
def read_waiting_messages():
	if not extract.ai_ready():
		return {"queued": 0, "message": _("Save the AI model key under Integrations first.")}
	posts = jobs.waiting_posts()
	if posts:
		jobs.enqueue(posts)
	return {"queued": len(posts)}


@sellos_api(COMPANY_ADMIN, methods=["POST"])
def remove_whatsapp_requirement(name):
	frappe.db.delete("WhatsApp Requirement", {"name": str(name)})
	return {"requirements": _requirements()}


@sellos_api(COMPANY_ADMIN)
def list_whatsapp_partners():
	return {"contacts": partners.contacts()}


@sellos_api(COMPANY_ADMIN, methods=["POST"])
def verify_whatsapp_partners(names):
	return {"verified": partners.verify(names), "contacts": partners.contacts()}


@sellos_api(COMPANY_ADMIN, methods=["POST"])
def remove_whatsapp_partners(names):
	return {"removed": partners.remove(names), "contacts": partners.contacts()}
