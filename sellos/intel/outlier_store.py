"""Flag the outliers among the normalised transactions and keep the answer (SOS-P3-06).

On the control site, like the rest of the market data. `flag_pending` gives each Normalised Transaction an
Outlier Flag row (flagged or not, with the flag types and the reason) using `sellos.intel.outliers`. The parties'
names are read only to compare them and are never kept or shown here.

`comparables` is what the comparables read: it leaves out every flagged record unless `include_flagged` is
asked for, and every row it returns says whether it is flagged and why.
"""

import frappe
from frappe.utils import now_datetime

from sellos.intel import outliers

NORMAL = "Normalised Transaction"
FLAG = "Outlier Flag"
PARTY = "Party Name"
BATCH = 500
MAX_PAGE = 200
ROW_FIELDS = (
	"name",
	"registration_date",
	"document_type_en",
	"locality_en",
	"property_description_en",
	"carpet_area_sqft",
	"consideration_amount",
	"market_value",
)


def _parties(source_record_id) -> tuple[str, str]:
	names = {"Buyer": [], "Seller": []}
	for row in frappe.get_all(
		PARTY, filters={"source_record_id": source_record_id}, fields=["party_role", "party_name"]
	):
		names[row.party_role].append(row.party_name)
	return ", ".join(names["Buyer"]), ", ".join(names["Seller"])


def flag_one(name) -> bool:
	"""Check one normalised record and save the result. Returns whether it is flagged."""
	record = frappe.db.get_value(
		NORMAL,
		name,
		[
			"source_record_id",
			"document_type_en",
			"property_description_en",
			"consideration_amount",
			"market_value",
		],
		as_dict=True,
	)
	buyer, seller = _parties(record.source_record_id)
	found = outliers.detect(record, buyer, seller)
	values = {
		"flagged": 1 if found else 0,
		"flag_types": ", ".join(t for t, _reason in found),
		"reason": " ".join(r for _t, r in found),
		"rules_version": outliers.RULES_VERSION,
		"flagged_at": now_datetime(),
	}
	if frappe.db.exists(FLAG, name):
		doc = frappe.get_doc(FLAG, name)
		doc.update(values)
		doc.save(ignore_permissions=True)
	else:
		frappe.get_doc({"doctype": FLAG, "raw_transaction": name, **values}).insert(ignore_permissions=True)
	return bool(found)


def flag_pending(force=False, limit=BATCH) -> dict:
	"""Check up to `limit` normalised records with no flag row yet (all of them with `force`, to repeat the work
	after the rules change). Returns how many were flagged and how many were clean."""
	done = set() if force else set(frappe.get_all(FLAG, pluck="name"))
	counts = {"flagged": 0, "clean": 0}
	total = 0
	for name in frappe.get_all(NORMAL, pluck="name", order_by="creation asc, name asc"):
		if name in done:
			continue
		counts["flagged" if flag_one(name) else "clean"] += 1
		total += 1
		if total >= limit:
			break
	return counts


def comparables(include_flagged=False, start=0, page_length=50) -> dict:
	"""One page of transactions for comparables, oldest first. Flagged records are left out unless
	`include_flagged`; each row says `flagged`, its `flag_types` and its `reason`. A record not yet checked is
	left out too, because nothing says it is ordinary."""
	start = max(int(start or 0), 0)
	page_length = min(max(int(page_length or 50), 1), MAX_PAGE)
	filters = {} if include_flagged else {"flagged": 0}
	flags = frappe.get_all(
		FLAG, filters=filters, fields=["name", "flagged", "flag_types", "reason"], order_by="name asc"
	)
	by_name = {f.name: f for f in flags}
	rows = frappe.get_all(
		NORMAL,
		filters={"name": ["in", list(by_name) or [""]]},
		fields=list(ROW_FIELDS),
		order_by="registration_date asc, name asc",
		start=start,
		page_length=page_length + 1,
	)
	more = len(rows) > page_length
	rows = rows[:page_length]
	for row in rows:
		flag = by_name[row.name]
		row.update(flagged=bool(flag.flagged), flag_types=flag.flag_types or "", reason=flag.reason or "")
	return {"rows": rows, "has_more": more}
