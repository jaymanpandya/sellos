"""Listings read from group messages become candidates in the one review queue (sellos.scraper.candidates).

A repost by the same poster is one candidate with a count. The same property from another poster is its own
candidate, marked as a possible duplicate. Nothing is approved or published here.
"""

import hashlib

import frappe
from frappe.utils import flt

from sellos.crm.base import mask_phone
from sellos.scraper import candidates, parse
from sellos.whatsapp.groups import numbers
from sellos.whatsapp.groups.extract import RENT

SOURCE_KEY = "whatsapp"
TOLERANCE = 0.05
TEXT = "Listing Candidate Text"


def key_of(*parts) -> str:
	return hashlib.sha256("|".join(str(p or "") for p in parts).encode()).hexdigest()[:40]


def text_key(text: str) -> str:
	return key_of(parse.loose(text))


def _close(a, b) -> bool:
	a, b = flt(a), flt(b)
	return a > 0 and b > 0 and abs(a - b) <= TOLERANCE * max(a, b)


def title_of(listing) -> str:
	bits = []
	if listing.bhk:
		bits.append(f"{listing.bhk} BHK")
	if listing.property_type and listing.property_type != "Other":
		bits.append(listing.property_type)
	title = " ".join(bits) or "Property"
	if listing.kind == RENT:
		title += " for rent"
	where = listing.building or listing.locality
	return numbers.strip_from(f"{title} in {where}" if where else f"{title} from a WhatsApp group")[:140]


def _same_property(row, listing, deal_type) -> bool:
	place = parse.loose(listing.building or listing.locality)
	return bool(
		row.deal_type == deal_type
		and place
		and place == parse.loose(row.building_text or row.locality)
		and (row.bhk or 0) == (listing.bhk or 0)
		and _close(
			row.rent if listing.kind == RENT else row.price,
			listing.rent if listing.kind == RENT else listing.price,
		)
	)


_FIELDS = ["name", "deal_type", "building_text", "locality", "bhk", "price", "rent", "text_key"]


def _values(listing, markets) -> dict:
	building = candidates.link_building({"building": listing.building}, None) if listing.building else None
	market = next(
		(record for name, record in markets.items() if parse.same_place(name, listing.locality)), None
	)
	if not market and building:
		market = frappe.db.get_value("Building", building, "micro_market")
	return {
		"title": title_of(listing),
		"price": listing.price,
		"rent": listing.rent,
		"area_sqft": listing.area_sqft,
		"bhk": listing.bhk,
		"property_type": listing.property_type,
		"locality": listing.locality,
		"building_text": listing.building,
		"building": building,
		"building_key": building or parse.loose(listing.building),
		"micro_market": market,
		"floor": listing.floor,
		"furnishing": listing.furnishing,
		"possession": listing.possession,
		"deal_type": "Rent" if listing.kind == RENT else "Sale",
		"confidence": listing.confidence,
	}


def add(listing, *, markets, group_name, poster_name, sender_phone, sent_on) -> tuple[str, bool]:
	"""Put one listing in the queue. Returns (candidate, True when it was a repost of one already there)."""
	deal_type = "Rent" if listing.kind == RENT else "Sale"
	poster_key = key_of(sender_phone or poster_name.strip().lower())
	words = text_key(listing.text)
	for row in frappe.get_all(
		"Listing Candidate", filters={"source": SOURCE_KEY, "poster_key": poster_key}, fields=_FIELDS
	):
		if (row.text_key == words and row.deal_type == deal_type) or _same_property(row, listing, deal_type):
			doc = frappe.get_doc("Listing Candidate", row.name)
			doc.repost_count = (doc.repost_count or 0) + 1
			doc.last_seen = max(frappe.utils.get_datetime(doc.last_seen), sent_on)
			doc.save(ignore_permissions=True)
			return row.name, True
	others = frappe.get_all(
		"Listing Candidate",
		filters={"source": SOURCE_KEY, "poster_key": ["!=", poster_key], "deal_type": deal_type},
		or_filters={"text_key": words, "bhk": listing.bhk or 0},
		fields=_FIELDS,
		order_by="first_seen asc, name asc",
	)
	twin = next(
		(r.name for r in others if r.text_key == words or _same_property(r, listing, deal_type)), None
	)
	doc = frappe.get_doc(
		{
			"doctype": "Listing Candidate",
			"status": "New",
			"source": SOURCE_KEY,
			**_values(listing, markets),
			"group_name": group_name,
			"poster_key": poster_key,
			"text_key": words,
			"possible_duplicate_of": twin,
			"posted_date": sent_on.date(),
			"first_seen": sent_on,
			"last_seen": sent_on,
			"sightings": [{"source": SOURCE_KEY, "source_url": "", "seen_on": sent_on}],
		}
	).insert(ignore_permissions=True)
	_keep_text(doc.name, listing.text)
	_keep_poster(doc.name, poster_name, listing.contact or sender_phone)
	return doc.name, False


def refine(candidate: str, listing, markets):
	"""A later, better reading of a message replaces the rule based one while nobody has decided on it."""
	doc = frappe.get_doc("Listing Candidate", candidate)
	if doc.status != "New":
		return
	doc.update({k: v for k, v in _values(listing, markets).items() if v not in (None, "")})
	doc.save(ignore_permissions=True)


def _keep_text(candidate: str, text: str):
	frappe.get_doc({"doctype": TEXT, "candidate": candidate, "text": text}).insert(ignore_permissions=True)


def _keep_poster(candidate: str, name: str, phone: str):
	name = "" if numbers.normalise(name) else numbers.strip_from(name).strip()
	if not (name or phone):
		return
	frappe.get_doc(
		{
			"doctype": "Listing Candidate Poster",
			"candidate": candidate,
			"poster_name": name,
			"phone": phone,
			"phone_masked": mask_phone(phone),
		}
	).insert(ignore_permissions=True)


def erase_text(candidate: str):
	"""Delete the message a candidate was read from, and any copy still waiting to be read (a rejected one keeps
	neither). Safe on a site not yet migrated."""
	if not frappe.db.table_exists(TEXT):
		return
	frappe.db.delete(TEXT, {"candidate": candidate})
	for post in frappe.get_all(
		"WhatsApp Post", filters={"candidates": ["like", f"%{candidate}%"]}, pluck="name"
	):
		frappe.db.set_value("WhatsApp Post", post, {"text": "", "state": "Read"}, update_modified=False)


def source_text(candidate: str, full: bool) -> str:
	if not frappe.db.table_exists(TEXT):
		return ""
	text = frappe.db.get_value(TEXT, candidate, "text") or ""
	return text if full else numbers.mask_in(text)
