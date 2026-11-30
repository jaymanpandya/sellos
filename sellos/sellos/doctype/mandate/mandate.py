# SOS-P4-05 a mandate: an owner's agreement that the company sells a property, Exclusive or Open, with a term
# and a fee. It is signed only with the signed document uploaded, and it then keeps its terms. The Private Sale
# Dossier (the files and notes attached to it) is released only once it is signed, and each view is logged.
# A mandate is archived, never deleted, and the dossier and its view log only ever grow.
import frappe
from frappe import _
from frappe.utils import add_months, cint, date_diff, flt, getdate, now_datetime, today

from sellos.inventory.base import InventoryRecord, squash

EXCLUSIVE = "Exclusive"
OPEN = "Open"
TYPES = (EXCLUSIVE, OPEN)
DRAFT = "Draft"
SIGNED = "Signed"
OUT_FOR_SIGNING = ("Sent", "Viewed")  # SOS-LOOP: electronic signing in progress
MAX_TERM_MONTHS = 120
EXPIRING_DAYS = 30  # SOS-P7-11: a mandate is Expiring from 30 days before its end date
ACTIVE, EXPIRING, EXPIRED = "Active", "Expiring", "Expired"
TERMS = ("lead", "mandate_type", "start_date", "term_months", "fee_percent")


def days_left(end_date, on=None) -> int | None:
	"""Whole days from `on` (today) to the end date: 0 on the end date itself, negative after it."""
	return date_diff(getdate(end_date), getdate(on or today())) if end_date else None


def expiry_status(end_date, on=None) -> str | None:
	"""SOS-P7-11: Active, Expiring (30 days or fewer before the end date, the end date included) or Expired (after
	it). A mandate with no end date has none."""
	left = days_left(end_date, on)
	if left is None:
		return None
	return EXPIRED if left < 0 else EXPIRING if left <= EXPIRING_DAYS else ACTIVE


class Mandate(InventoryRecord):
	def validate(self):
		before = None if self.is_new() else self.get_doc_before_save()
		self.stamp_archive()
		self.check_terms()
		self.set_end_date(before)
		self.check_renewals(before)
		self.check_signature(before)
		self.check_dossier(before)

	def check_terms(self):
		if not self.lead or not frappe.db.exists("Lead", self.lead):
			frappe.throw(_("Choose the seller lead this mandate is for."))
		if frappe.db.get_value("Lead", self.lead, "pipeline") != "Seller":
			frappe.throw(_("A mandate is for a seller. {0} is not on the Seller pipeline.").format(self.lead))
		if self.mandate_type not in TYPES:
			frappe.throw(_("A mandate is Exclusive or Open."))
		self.term_months = cint(self.term_months)
		if not 1 <= self.term_months <= MAX_TERM_MONTHS:
			frappe.throw(_("The term is from 1 to {0} months.").format(MAX_TERM_MONTHS))
		self.fee_percent = flt(self.fee_percent)
		if not 0 < self.fee_percent <= 100:
			frappe.throw(_("The fee is a percentage of the sale price, above 0 and up to 100."))
		self.start_date = getdate(self.start_date or today())

	@property
	def ends_on(self):
		return getdate(self.end_date) if self.end_date else self.term_end

	@property
	def term_end(self):
		return add_months(getdate(self.start_date), cint(self.term_months)) if self.start_date else None

	@property
	def expiry_status(self):
		return expiry_status(self.ends_on)

	def set_end_date(self, before):
		"""SOS-P7-11: the end date is worked out from the start and the term. Once the mandate is signed it moves
		only by a renewal, which records the old one."""
		if before and before.status == SIGNED and before.end_date:
			if getdate(self.end_date) != getdate(before.end_date) and not self.flags.renewing:
				frappe.throw(_("A signed mandate's end date moves only when it is renewed."))
			return
		self.end_date = self.term_end

	def check_renewals(self, before):
		"""Renewals are only added: the earlier rows, and so the earlier end dates and documents, are kept."""
		fields = ("previous_end_date", "new_end_date", "signed_document", "renewed_by")
		old = before.get("renewals") if before else []
		new = self.get("renewals")
		if len(new) < len(old) or any(
			a.name != b.name or any(str(a.get(f) or "") != str(b.get(f) or "") for f in fields)
			for a, b in zip(old, new, strict=False)
		):
			frappe.throw(_("Nothing is removed from or changed in a mandate's renewals."))
		if len(new) > len(old) and not self.flags.renewing:
			frappe.throw(_("A renewal is recorded with the renew action."))

	def check_renewable(self, new_end_date):
		"""The new end date, as a date, when this mandate may be renewed to it; otherwise the reason."""
		if self.status != SIGNED or self.archived:
			frappe.throw(_("Only a signed mandate that is not archived can be renewed."))
		new_end_date = getdate(new_end_date)
		if new_end_date <= getdate(self.ends_on):
			frappe.throw(_("The new end date must be after the current one, {0}.").format(self.ends_on))
		return new_end_date

	def renew(self, new_end_date, file_url):
		"""SOS-P7-11: record a new end date with the new signed document. The terms, the first signed document
		and the earlier renewals stay as they were; the old end date goes into the new renewal row."""
		new_end_date = self.check_renewable(new_end_date)
		if not file_url:
			frappe.throw(_("Attach the new signed document to renew the mandate."))
		self.flags.renewing = True
		self.append(
			"renewals",
			{
				"previous_end_date": self.ends_on,
				"new_end_date": new_end_date,
				"signed_document": file_url,
				"renewed_by": frappe.session.user,
				"renewed_on": now_datetime(),
			},
		)
		self.end_date = new_end_date

	def check_signature(self, before):
		if self.status not in (DRAFT, SIGNED):
			frappe.throw(_("A mandate is a Draft or Signed."))
		if self.status == SIGNED and not self.signed_document:
			frappe.throw(_("Upload the signed document to sign the mandate."))
		if before and before.signing_status in OUT_FOR_SIGNING:
			# SOS-LOOP: the document that went to the signers holds these terms, so they wait for the answer.
			for field in TERMS:
				if str(self.get(field) or "") != str(before.get(field) or ""):
					frappe.throw(
						_("This mandate is out for signing. Its terms can not change until it is answered.")
					)
		if not before or before.status != SIGNED:
			return
		if self.status != SIGNED or self.signed_document != before.signed_document:
			frappe.throw(_("A signed mandate stays signed, with its signed document."))
		for field in TERMS:
			if str(self.get(field) or "") != str(before.get(field) or ""):
				frappe.throw(_("A signed mandate keeps its terms. Sign a new mandate to change them."))

	def check_dossier(self, before):
		"""Notes and files are added, never changed or removed, and a note or a file has its content."""
		for row in self.dossier:
			row.title = squash(row.title)
			if not row.title:
				frappe.throw(_("Enter a title for the dossier item."))
			if row.kind == "Note" and not (row.note or "").strip():
				frappe.throw(_("Write the note."))
			if row.kind == "File" and not row.file:
				frappe.throw(_("A dossier file needs its file."))
			if row.kind not in ("Note", "File"):
				frappe.throw(_("A dossier item is a Note or a File."))
		if not before:
			return
		for table, fields in (
			("dossier", ("kind", "title", "note", "file", "added_by")),
			("views", ("viewed_by",)),
		):
			old, new = before.get(table), self.get(table)
			same = len(new) >= len(old) and all(
				a.name == b.name and all((a.get(f) or "") == (b.get(f) or "") for f in fields)
				for a, b in zip(old, new, strict=False)
			)
			if not same:
				frappe.throw(_("Nothing is removed from or changed in a dossier or its view log."))

	def sign(self, file_url):
		self.status = SIGNED
		self.signed_document = file_url
		if self.signing_status != "Signed":
			# SOS-LOOP: a mandate signed on paper and uploaded is "Signed offline", never "Not sent"; DocuSeal has
			# already set "Signed" when the signature came through it.
			self.signing_status = "Signed offline"
		self.signed_on = now_datetime()
		self.signed_by = frappe.session.user
