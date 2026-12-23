"""Background work of the group import: reading waiting messages and deleting source text that is old."""

import frappe
from frappe.utils import add_days, cint, now_datetime

from sellos.whatsapp.groups import extract, importer

LIMIT_PER_RUN = 500


def _migrated() -> bool:
	return bool(frappe.db.table_exists("WhatsApp Post"))


def waiting_posts(limit=LIMIT_PER_RUN) -> list:
	return frappe.get_all(
		importer.POST,
		filters={"state": importer.WAITING},
		pluck="name",
		order_by="sent_on desc, name asc",
		limit=limit,
	)


def read(posts: list, run: str | None = None):
	importer.read_posts(posts, run=run, commit=not frappe.flags.in_test)


def read_waiting():
	"""Hourly: once a key is saved, or after the model failed, read what still waits."""
	if _migrated() and extract.ai_ready() and (posts := waiting_posts()):
		read(posts)


def enqueue(posts: list, run: str | None = None):
	frappe.enqueue(
		"sellos.whatsapp.groups.jobs.read",
		queue="long",
		timeout=3600,
		enqueue_after_commit=not frappe.flags.in_test,
		now=bool(frappe.flags.in_test),
		posts=posts,
		run=run,
	)


def purge_source_text():
	"""Daily: delete the source text of approved candidates after the set days, and of anything still waiting."""
	if not _migrated():
		return
	days = cint(frappe.db.get_single_value("WhatsApp Import Settings", "keep_text_days")) or 90
	before = add_days(now_datetime(), -days)
	old = frappe.get_all(
		"Listing Candidate", filters={"status": "Approved", "decided_on": ["<", before]}, pluck="name"
	)
	rejected = frappe.get_all("Listing Candidate", filters={"status": "Rejected"}, pluck="name")
	if old or rejected:
		frappe.db.delete("Listing Candidate Text", {"candidate": ["in", old + rejected]})
	for name in frappe.get_all(
		importer.POST, filters={"state": importer.WAITING, "creation": ["<", before]}, pluck="name"
	):
		frappe.db.set_value(importer.POST, name, {"text": "", "state": importer.READ}, update_modified=False)
