"""Channel Partner contacts known from the groups (WhatsApp Partner).

A new number that is not a user, a lead or client, or a partner firm becomes an Unverified contact. It has no
login and nothing is ever sent to it. A number that is already a partner firm only gets the group and counts
beside it: the firm itself is not changed.
"""

import frappe
from frappe.utils import add_days, cint, get_datetime, now_datetime

from sellos.crm.base import mask_phone
from sellos.telephony import dnd

PARTNER, SENDER, FIRM = "WhatsApp Partner", "WhatsApp Group Sender", "Channel Partner Firm"
UNVERIFIED, VERIFIED, IS_FIRM = "Unverified", "Verified", "Partner firm"


def _spellings(phone: str) -> list[str]:
	return dnd._variants(phone) if phone.startswith("+91") else [phone, phone[1:]]


def firm_with(phone: str) -> str | None:
	return frappe.db.get_value(FIRM, {"phone": ["in", _spellings(phone)]}, "name")


def is_someone_else(phone: str) -> bool:
	"""A user, or a client (every lead has one)."""
	spellings = _spellings(phone)
	return bool(
		frappe.db.exists("User", {"mobile_no": ["in", spellings]})
		or frappe.db.exists("User", {"phone": ["in", spellings]})
		or frappe.db.exists("Client", {"phone_key": phone})
		or frappe.db.exists("Client", {"overseas_phone_key": phone})
	)


def _joined(values) -> str:
	words = [w for v in values if v for w in v.split(", ")]
	return ", ".join(dict.fromkeys(words))[:500]


def refresh(phones) -> tuple[int, int]:
	"""Make or update the contact of each number from what its groups show. Returns (new, updated)."""
	new = updated = 0
	for phone in sorted(phones):
		rows = frappe.get_all(
			SENDER,
			filters={"phone_key": phone},
			fields=[
				"whatsapp_group",
				"display_name",
				"message_count",
				"first_seen",
				"last_seen",
				"joined_on",
				"left_on",
				"localities",
				"property_types",
			],
			order_by="creation asc, name asc",
		)
		if not rows:
			continue
		name = frappe.db.get_value(PARTNER, {"phone_key": phone})
		firm = firm_with(phone)
		if not name and not firm and is_someone_else(phone):
			continue
		groups = list(
			dict.fromkeys(frappe.db.get_value("WhatsApp Group", r.whatsapp_group, "group_name") for r in rows)
		)
		if name:
			doc = frappe.get_doc(PARTNER, name)
		else:
			doc = frappe.get_doc(
				{
					"doctype": PARTNER,
					"phone_key": phone,
					"phone_masked": mask_phone(phone),
					"status": UNVERIFIED,
					"source": f"WhatsApp group: {groups[0]}"[:140],
					"consent": "Not asked",
				}
			)
		if firm:
			doc.status, doc.firm = IS_FIRM, firm
		doc.display_name = doc.display_name or next((r.display_name for r in rows if r.display_name), "")
		doc.group_names = ", ".join(groups)[:500]
		doc.message_count = sum(cint(r.message_count) for r in rows)
		for field, column, pick in (
			("first_seen", "first_seen", min),
			("last_message_on", "last_seen", max),
			("joined_on", "joined_on", max),
			("left_on", "left_on", max),
		):
			values = [get_datetime(r[column]) for r in rows if r[column]]
			doc.set(field, pick(values) if values else None)
		doc.localities = _joined(r.localities for r in rows)
		doc.property_types = _joined(r.property_types for r in rows)
		if name:
			doc.save(ignore_permissions=True)
			updated += 1
		else:
			doc.insert(ignore_permissions=True)
			new += 0 if firm else 1
			updated += 1 if firm else 0
	return new, updated


def active_since():
	days = cint(frappe.db.get_single_value("WhatsApp Import Settings", "active_days")) or 90
	return add_days(now_datetime(), -days)


def view(row, since) -> dict:
	return {
		"name": row.name,
		"display_name": row.display_name or "",
		"phone": row.phone_key,
		"status": row.status,
		"source": row.source,
		"consent": row.consent,
		"groups": row.group_names or "",
		"first_seen": row.first_seen,
		"last_message_on": row.last_message_on,
		"message_count": row.message_count,
		"joined_on": row.joined_on,
		"left_on": row.left_on,
		"localities": row.localities or "",
		"property_types": row.property_types or "",
		"active": bool(row.last_message_on and get_datetime(row.last_message_on) >= since),
		"do_not_call": dnd.is_listed(row.phone_key),
		"firm": row.firm or "",
	}


def contacts() -> list[dict]:
	since = active_since()
	firms = {
		phone: name for name, phone in frappe.get_all(FIRM, fields=["name", "phone"], as_list=True) if phone
	}
	out = []
	for row in frappe.get_all(PARTNER, fields=["*"], order_by="last_message_on desc, creation desc"):
		if row.status != IS_FIRM and row.phone_key in firms:  # invited since it was seen
			row.status, row.firm = IS_FIRM, firms[row.phone_key]
		out.append(view(row, since))
	return out


def _chosen(names) -> list[str]:
	names = frappe.parse_json(names) if isinstance(names, str) else names
	if not isinstance(names, list) or not names:
		frappe.throw(frappe._("Choose at least one contact."))
	return [str(n) for n in names[:5000]]


def verify(names) -> int:
	done = 0
	for name in frappe.get_all(
		PARTNER, filters={"name": ["in", _chosen(names)], "status": UNVERIFIED}, pluck="name"
	):
		doc = frappe.get_doc(PARTNER, name)
		doc.status = VERIFIED
		doc.save(ignore_permissions=True)
		done += 1
	return done


def remove(names) -> int:
	"""Delete contacts that are not a partner firm, with what was kept about them in the groups."""
	rows = frappe.get_all(
		PARTNER,
		filters={"name": ["in", _chosen(names)], "status": ["!=", IS_FIRM]},
		fields=["name", "phone_key"],
	)
	for row in rows:
		frappe.db.delete(SENDER, {"phone_key": row.phone_key})
		frappe.db.delete(PARTNER, {"name": row.name})
	return len(rows)
