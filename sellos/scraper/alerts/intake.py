"""One email: is it an alert, and what listings does it hold. The body is read and dropped: only the fields
taken from it are kept, as candidates in the review queue (sellos.scraper.candidates). Nothing is approved.
"""

from email import policy
from email.parser import BytesParser
from email.utils import parseaddr

import frappe

from sellos.scraper import candidates, parse
from sellos.scraper.alerts import base
from sellos.scraper.alerts.acres99 import Acres99
from sellos.scraper.alerts.housing import Housing
from sellos.scraper.alerts.magicbricks import MagicBricks
from sellos.whatsapp.groups import extract, numbers

PORTALS = {portal.name: portal for portal in (Housing(), Acres99(), MagicBricks())}
MAX_CARDS = 40


def default_rules() -> list[dict]:
	return [
		{"portal": p.name, "sender_domain": p.sender_domain, "subject_words": p.subject_words}
		for p in PORTALS.values()
	]


def recognise(sender: str, subject: str, rules: list[dict]):
	"""The portal an alert is from by its sender's domain and subject, or None for any other email."""
	address = parseaddr(sender or "")[1].lower()
	domain = address.rpartition("@")[2]
	subject = (subject or "").lower()
	for rule in rules:
		wanted = (rule.get("sender_domain") or "").strip().lower().lstrip("@")
		words = [w.strip().lower() for w in (rule.get("subject_words") or "").split(",") if w.strip()]
		if not wanted or not (domain == wanted or domain.endswith("." + wanted)):
			continue
		if any(word in subject for word in words):
			return PORTALS.get(rule.get("portal"))
	return None


def _lines(message) -> list:
	body = message.get_body(preferencelist=("html", "plain"))
	if body is None:
		return []
	try:
		content = body.get_content()
	except (LookupError, ValueError):
		return []
	return base.html_lines(content) if body.get_content_subtype() == "html" else base.text_lines(content)


def _title(text: str, listing) -> str:
	for line in text.split("\n"):
		words = parse.squash(numbers.strip_from(line))
		lower = words.lower()
		has_bhk = bool(listing.bhk) and "bhk" in lower
		has_type = bool(listing.property_type) and listing.property_type.lower() in lower
		if len(words) > 8 and (has_bhk or has_type):
			return words[:140]
	where = listing.building or listing.locality
	title = (
		f"{listing.bhk} BHK {listing.property_type or ''}".strip()
		if listing.bhk
		else listing.property_type or "Property"
	)
	return f"{title} in {where}" if where else title


def _read(card, markets, use_model: list):
	listing = extract.read_listing(card.text, "", markets)
	if use_model[0]:
		try:
			found = extract.by_model(card.text, markets).listings
			if found:
				listing = found[0]
		except extract.ai_model.ModelError:
			use_model[0] = False  # the rules read the rest of this email
	if not ((listing.bhk or listing.property_type) and (listing.price or listing.rent or listing.area_sqft)):
		return None
	return listing


def _save(portal, card, listing, markets) -> str:
	found = {
		"url": card.link,
		"title": _title(card.text, listing),
		"price": listing.price,
		"area_sqft": listing.area_sqft,
		"bhk": listing.bhk,
		"property_type": listing.property_type,
		"locality": listing.locality,
		"building": listing.building,
		"floor": listing.floor,
		"furnishing": listing.furnishing,
		"deal_type": "Rent" if listing.kind == extract.RENT else "Sale",
	}
	outcome = candidates.ingest(portal.key, found, None)
	if outcome == "new":
		name = frappe.db.get_value(
			"Listing Candidate Sighting",
			{"source_url": card.link, "parenttype": "Listing Candidate"},
			"parent",
		)
		market = next((r for n, r in markets.items() if parse.same_place(n, listing.locality)), None)
		values = {
			"confidence": listing.confidence,
			"rent": listing.rent or 0,
			"possession": listing.possession or "",
		}
		if market:
			values["micro_market"] = market
		frappe.db.set_value("Listing Candidate", name, values)
	return outcome


def take(raw: bytes, rules: list[dict]) -> dict:
	"""Read one email. {"alert": False} for any email that is not a portal alert."""
	message = BytesParser(policy=policy.default).parsebytes(raw)
	portal = recognise(str(message.get("From", "")), str(message.get("Subject", "")), rules)
	if not portal:
		return {"alert": False, "new": 0, "repeated": 0}
	markets = extract.market_names()
	use_model = [extract.ai_ready()]
	new = repeated = 0
	for card in portal.cards(_lines(message))[:MAX_CARDS]:
		listing = _read(card, markets, use_model)
		if not listing:
			continue
		if _save(portal, card, listing, markets) == "new":
			new += 1
		else:
			repeated += 1
	return {"alert": True, "new": new, "repeated": repeated}
