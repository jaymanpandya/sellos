"""The review queue of candidate listings (SOS-P6-08): load, deduplicate, link to the building master, approve.

Two listings are one property when they are in the same building, on the same floor, and their area and price are
each within TOLERANCE of each other. The same URL is always the same listing. Nothing publishes by itself: an
approved candidate becomes a draft Listing (never published) or a Seller lead.
"""

import json

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from sellos.scraper import parse
from sellos.scraper.scope import Place

TOLERANCE = 0.03  # "a few percent"
DRAFT_LISTING, SELLER_LEAD = "Draft listing", "Seller lead"
KINDS = (DRAFT_LISTING, SELLER_LEAD)


def _close(a, b) -> bool:
	a, b = flt(a), flt(b)
	return a > 0 and b > 0 and abs(a - b) <= TOLERANCE * max(a, b)


def link_building(listing: dict, place: Place | None):
	"""The Building a listing's building text names, among the buildings of the place or of any market, or None."""
	text = listing.get("building")
	if len(parse.loose(text)) < 3:
		return None
	if place and place.building:
		return place.building
	for name, bname in frappe.get_all("Building", fields=["name", "building_name"], as_list=True):
		if parse.same_place(bname, text):
			return name
	return None


def _building_key(building, listing) -> str:
	return building or parse.loose(listing.get("building"))


def find_existing(listing: dict, key: str):
	"""The candidate this listing is already: same URL, or same building and floor with area and price close."""
	url = listing["url"]
	hit = frappe.db.get_value(
		"Listing Candidate Sighting", {"source_url": url, "parenttype": "Listing Candidate"}, "parent"
	)
	if hit:
		return hit, "seen"
	if not key or listing.get("floor") in (None, ""):
		return None, None
	for row in frappe.get_all(
		"Listing Candidate",
		filters={"building_key": key, "floor": listing["floor"]},
		fields=["name", "area_sqft", "price"],
	):
		if _close(row.area_sqft, listing.get("area_sqft")) and _close(row.price, listing.get("price")):
			return row.name, "merged"
	return None, None


def ingest(source_key, listing: dict, place: Place | None, run=None, now=None) -> str:
	"""Add one valid listing to the queue. Returns 'new', 'merged' (another portal's copy) or 'seen' (again)."""
	now = now or now_datetime()
	building = link_building(listing, place)
	key = _building_key(building, listing)
	name, outcome = find_existing(listing, key)
	sighting = {
		"source": source_key,
		"source_url": listing["url"],
		"seen_on": now,
		"price": listing.get("price"),
		"area_sqft": listing.get("area_sqft"),
	}
	if name:
		doc = frappe.get_doc("Listing Candidate", name)
		doc.last_seen = now
		if outcome == "merged":
			doc.append("sightings", sighting)
		else:
			for row in doc.sightings:
				if row.source_url == listing["url"]:
					row.seen_on, row.price, row.area_sqft = (
						now,
						listing.get("price"),
						listing.get("area_sqft"),
					)
		doc.save(ignore_permissions=True)
		return outcome
	market = None
	if place:
		market = place.market
	elif building:
		market = frappe.db.get_value("Building", building, "micro_market")
	frappe.get_doc(
		{
			"doctype": "Listing Candidate",
			"title": parse.squash(listing["title"])[:140],
			"status": "New",
			"source": source_key,
			"source_url": listing["url"],
			"price": listing.get("price"),
			"area_sqft": listing.get("area_sqft"),
			"bhk": listing.get("bhk"),
			"property_type": listing.get("property_type"),
			"locality": listing.get("locality"),
			"building_text": listing.get("building"),
			"building": building,
			"micro_market": market,
			"building_key": key,
			"floor": listing.get("floor"),
			"furnishing": listing.get("furnishing"),
			"posted_date": listing.get("posted_date"),
			"poster_type": listing.get("poster_type"),
			"deal_type": listing.get("deal_type"),
			"photo_urls": json.dumps(listing.get("photos") or []),
			"first_seen": now,
			"last_seen": now,
			"run": run,
			"sightings": [sighting],
		}
	).insert(ignore_permissions=True)
	return "new"


def _description(c) -> str:
	origin = source_label(c.source)
	if c.get("group_name"):
		origin = f"{origin}, {c.get('group_name')}"
	bits = [f"From {origin}: {c.source_url}" if c.source_url else f"From {origin}"]
	for label, value in (
		("Building", c.building_text),
		("Locality", c.locality),
		("Floor", c.floor),
		("Area", f"{c.area_sqft:g} sq ft" if c.area_sqft else ""),
		("BHK", c.bhk),
		("Rent per month", f"{c.get('rent'):g}" if c.get("rent") else ""),
		("Possession", c.get("possession")),
		("Furnishing", c.furnishing),
		("Posted by", c.poster_type),
	):
		if value:
			bits.append(f"{label}: {value}")
	return ". ".join(bits)


def approve(name, kind) -> dict:
	"""A person approves a New candidate as a draft listing or a seller lead. Never publishes."""
	if kind not in KINDS:
		frappe.throw(_("Choose Draft listing or Seller lead."))
	c = frappe.get_doc("Listing Candidate", name)
	if c.status != "New":
		frappe.throw(_("This candidate was already decided."))
	if kind == DRAFT_LISTING:
		doc = frappe.get_doc(
			{
				"doctype": "Listing",
				"title": c.title,
				"listing_type": "Direct",
				"asking_price": c.price or 0,
				"description": _description(c),
				"published": 0,
			}
		).insert()
		c.listing = doc.name
	else:
		client = frappe.get_doc(
			{
				"doctype": "Client",
				"client_name": f"Seller of {c.title}"[:140],
				"client_type": "Seller",
			}
		)
		client.flags.ignore_permissions = True
		client.insert()
		from sellos.crm.lead_sources import PORTAL, ensure_default_sources

		ensure_default_sources()
		values = {
			"doctype": "Lead",
			"client": client.name,
			"source": PORTAL,
			"pipeline": "Seller",
			"notes": _description(c),
		}
		if "SellOS Agent" in frappe.get_roles():
			values["assigned_to"] = frappe.session.user
		lead = frappe.get_doc(values)
		lead.flags.ignore_permissions = True
		lead.insert()
		c.lead = lead.name
	c.status, c.approved_as = "Approved", kind
	c.decided_by, c.decided_on = frappe.session.user, now_datetime()
	c.save(ignore_permissions=True)
	return view(c)


def reject(name) -> dict:
	c = frappe.get_doc("Listing Candidate", name)
	if c.status != "New":
		frappe.throw(_("This candidate was already decided."))
	c.status = "Rejected"
	from sellos.scraper import facebook

	facebook.erase_poster(c.name)  # SOS-P6-10: a rejected post keeps no name or number
	from sellos.whatsapp.groups import listings

	listings.erase_text(c.name)  # SellOS prompt 6: nor the message it was read from
	c.decided_by, c.decided_on = frappe.session.user, now_datetime()
	c.save(ignore_permissions=True)
	return view(c)


SOURCE_LABELS = {
	"99acres": "99acres",
	"magicbricks": "MagicBricks",
	"housing": "Housing.com",
	"nobroker": "NoBroker",
	"facebook": "Facebook group",
	"whatsapp": "WhatsApp groups",
	"email-99acres": "Portal alert email: 99acres",
	"email-magicbricks": "Portal alert email: MagicBricks",
	"email-housing": "Portal alert email: Housing.com",
}


def source_label(key) -> str:
	return SOURCE_LABELS.get(key, key or "")


def _group_fields(c) -> dict:
	"""SellOS prompt 6: what a candidate from a group or an alert email adds. The message text is shown with
	its numbers masked unless the reader is a Company Admin."""
	from sellos.access.roles import COMPANY_ADMIN
	from sellos.whatsapp.groups import listings

	twin = c.get("possible_duplicate_of")
	return {
		"group_name": c.get("group_name") or "",
		"confidence": c.get("confidence") or 0,
		"rent": c.get("rent") or 0,
		"possession": c.get("possession") or "",
		"repost_count": c.get("repost_count") or 0,
		"last_seen": c.last_seen,
		"possible_duplicate_of": twin or "",
		"possible_duplicate_title": (frappe.db.get_value("Listing Candidate", twin, "title") or "")
		if twin
		else "",
		"source_text": listings.source_text(c.name, COMPANY_ADMIN in frappe.get_roles()),
	}


def _poster(name):
	"""The poster of a Facebook post (SOS-P6-10), phone masked. Only a Company Admin also gets the full number."""
	from sellos.scraper import facebook

	return facebook.poster_view(name)


def view(c) -> dict:
	return {
		"name": c.name,
		"title": c.title,
		"status": c.status,
		"source": c.source,
		"source_label": source_label(c.source),
		**_group_fields(c),
		"source_url": c.source_url,
		"price": c.price,
		"area_sqft": c.area_sqft,
		"bhk": c.bhk,
		"property_type": c.property_type,
		"locality": c.locality,
		"building": c.building,
		"building_text": c.building_text,
		"micro_market": c.micro_market,
		"floor": c.floor,
		"furnishing": c.furnishing,
		"posted_date": c.posted_date,
		"poster_type": c.poster_type,
		"deal_type": c.deal_type,
		"poster": _poster(c.name),
		"photos": json.loads(c.photo_urls or "[]"),
		"first_seen": c.first_seen,
		"sources": sorted({s.source for s in c.sightings}),
		"source_labels": sorted({source_label(s.source) for s in c.sightings}),
		"sightings": [{"source": s.source, "source_url": s.source_url} for s in c.sightings],
		"approved_as": c.approved_as,
		"listing": c.listing,
		"lead": c.lead,
	}


def list_candidates(status="New", start=0, page_length=50) -> dict:
	filters = {"status": status} if status else {}
	page_length = max(1, min(int(page_length or 50), 100))
	names = frappe.get_all(
		"Listing Candidate",
		filters=filters,
		pluck="name",
		order_by="first_seen desc, name desc",
		start=int(start or 0),
		page_length=page_length,
	)
	return {
		"rows": [view(frappe.get_doc("Listing Candidate", n)) for n in names],
		"counts": {
			s: frappe.db.count("Listing Candidate", {"status": s}) for s in ("New", "Approved", "Rejected")
		},
	}
