"""The ready reckoner (SOS-P3-08): the government's guideline rate for a locality, loaded from a file.

Jayman supplies the file (a CSV or JSON with `locality`, `property_type`, `rate`, `unit` and `effective_from`).
It is read through the file adapter (`sellos.intel.file_adapter.FileAdapter`, so the same private files folder,
the same size limit, the same batches), and each row is stored as a Ready Reckoner Rate on the control site,
always as a rate per square foot (a rate given per square metre is divided by 10.7639). A row that cannot be
used is rejected and counted. Loading the same file again changes nothing; a new year's rate for the same
locality is a new row, and the lookup uses the latest one in force on the date asked.
"""

from datetime import datetime

import frappe
from frappe import _
from frappe.utils import flt, getdate, now_datetime

from sellos.intel import adapters
from sellos.intel.adapters import RecordError, SourceError
from sellos.intel.file_adapter import FileAdapter
from sellos.provisioning.control import is_control_site

RATE = "Ready Reckoner Rate"
SQFT_PER_SQM = 10.7639
UNITS = {"sqft": 1.0, "sq ft": 1.0, "sqm": SQFT_PER_SQM, "sq m": SQFT_PER_SQM}
DEFAULT_TYPE = "Residential"
REJECT_SAMPLE = 20


class ReckonerFileAdapter(FileAdapter):
	"""The file adapter, reading a ready reckoner file instead of registration records. It is not a Market
	Source: a rate file is not a stream of registrations, so it is not in the adapter list."""

	kind = "Ready reckoner file"
	required = ("locality", "rate", "effective_from")

	def map_fields(self, raw) -> dict:
		if not isinstance(raw, dict):
			raise RecordError("The row is not an object")
		locality = " ".join(str(raw.get("locality") or "").split())
		if not locality:
			raise RecordError("locality is missing")
		rate = adapters.parse_number("rate", raw.get("rate"))
		if not rate:
			raise RecordError("rate is missing")
		unit = " ".join(str(raw.get("unit") or "sqft").lower().split())
		if unit not in UNITS:
			raise RecordError("unit must be sqft or sqm")
		text = " ".join(str(raw.get("effective_from") or "").split())
		for pattern in adapters.DATE_FORMATS:
			try:
				effective = datetime.strptime(text, pattern).date()
				break
			except ValueError:
				continue
		else:
			raise RecordError("effective_from is not a date")
		return {
			"locality": locality,
			"property_type": " ".join(str(raw.get("property_type") or DEFAULT_TYPE).split()) or DEFAULT_TYPE,
			"rate_psf": round(rate / UNITS[unit], 2),
			"effective_from": effective,
		}


def rate_key(locality, property_type, effective_from) -> str:
	return f"{locality.lower()}|{property_type.lower()}|{effective_from}"


def load_ready_reckoner(file_name, now=None) -> dict:
	"""Load a ready reckoner file from the private files folder. Control site only."""
	if not is_control_site():
		frappe.throw(_("The ready reckoner is loaded on the control site."), frappe.PermissionError)
	now = now or now_datetime()
	adapter = ReckonerFileAdapter({"file_name": file_name})
	created = updated = rejected = 0
	reasons: list[str] = []
	cursor = None
	try:
		while True:
			batch = adapter.fetch_batch(cursor)
			for raw in batch.records:
				try:
					row = adapter.map_fields(raw)
				except RecordError as error:
					rejected += 1
					if len(reasons) < REJECT_SAMPLE:
						reasons.append(str(error))
					continue
				key = rate_key(row["locality"], row["property_type"], row["effective_from"])
				values = {**row, "source_file": file_name, "loaded_at": now}
				if frappe.db.exists(RATE, key):
					if flt(frappe.db.get_value(RATE, key, "rate_psf")) != row["rate_psf"]:
						frappe.db.set_value(RATE, key, values)
						updated += 1
				else:
					frappe.get_doc({"doctype": RATE, "rate_key": key, **values}).insert(
						ignore_permissions=True
					)
					created += 1
			cursor = batch.next_cursor
			if cursor is None:
				break
	except SourceError as error:
		frappe.throw(_(str(error)))
	return {"created": created, "updated": updated, "rejected": rejected, "reasons": reasons}


def rate_for(locality, property_type=DEFAULT_TYPE, on=None) -> dict | None:
	"""The reckoner rate in force on a date for a locality and type: the latest `effective_from` on or before
	it. The locality is matched without regard to case. None when the file has no such rate."""
	if not locality:
		return None
	rows = frappe.get_all(
		RATE,
		filters={"locality": locality, "property_type": property_type or DEFAULT_TYPE},
		fields=["name", "locality", "property_type", "rate_psf", "effective_from", "source_file"],
		order_by="effective_from desc",
	)
	on = getdate(on) if on else None
	for row in rows:
		if on is None or getdate(row.effective_from) <= on:
			return {**row, "rate_psf": flt(row.rate_psf), "record": row.name}
	return None
