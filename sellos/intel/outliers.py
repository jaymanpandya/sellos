"""Outlier rules (SOS-P3-06): the unusual deals that would distort comparables.

`detect(record, buyer, seller)` is pure (no database, so the same record always gives the same answer and the
rules can be run again after they change). `record` is the clean record of SOS-P3-03: `document_type_en`,
`property_description_en`, `consideration_amount` and `market_value`. `buyer` and `seller` are the parties'
names, read by the store only to compare them; no name is ever returned, so a reason never holds one.

It returns a list of `(flag type, reason)`, empty for an ordinary sale. A record can carry several flags.

| flag | what it looks for |
| --- | --- |
| Related party | the buyer and seller are the same person or share a family name, or the document is a gift, release, relinquishment, partition or family settlement |
| Token price | the price is under `TOKEN_ABSOLUTE` rupees, or under `TOKEN_RATIO` of the market value (the figures a registration records for stamp duty) |
| Bundled units | the description sells more than one unit in one deed (flats 301 and 302, two shops, a bunch of units) |
| Parking sold separately | the description is a parking space, garage or stilt and names no flat, shop or other dwelling it goes with |
"""

from __future__ import annotations

import re

RULES_VERSION = "1"

RELATED = "Related party"
TOKEN = "Token price"
BUNDLED = "Bundled units"
PARKING = "Parking sold separately"
FLAG_TYPES = (RELATED, TOKEN, BUNDLED, PARKING)

TOKEN_ABSOLUTE = 100000
TOKEN_RATIO = 0.5

_HONORIFICS = frozenset("shri shree smt sau mr mrs ms mx kum kumari dr late and".split())
_NAME_SPLIT = re.compile(r"[,;&/]|\band\b", re.I)
_FAMILY_DEED = re.compile(
	r"gift|release|relinquish|partition|family\s+(?:arrangement|settlement)|settlement", re.I
)

_UNIT_WORD = r"(?:flat|unit|shop|apartment|office|gala|tenement|parking|garage)s?"
_NUMBER_WORDS = r"(?:two|three|four|five|six|seven|eight|nine|ten|[2-9]|\d{2})"
_BUNDLED = (
	# "flats 301 and 302", "unit nos 5, 6", "shop 1 to 4"
	re.compile(
		rf"\b{_UNIT_WORD}\s*(?:nos?\.?|numbers?)?\s*[a-z]?\d+[a-z]?\s*(?:,|and|&|to|-)\s*[a-z]?\d+(?!\d|st\b|nd\b|rd\b|th\b)(?!\s*floor)",
		re.I,
	),
	# "two flats", "3 shops"
	re.compile(rf"\b{_NUMBER_WORDS}\s+{_UNIT_WORD}\b", re.I),
	re.compile(
		r"\b(?:bunch|bundle|bundled|composite|block of|along with (?:another|other|adjoining))\b", re.I
	),
)
_PARKING = re.compile(r"\b(?:parking|garage|stilt|car park)\b", re.I)
_DWELLING = re.compile(
	r"\b(?:flat|apartment|shop|office|gala|bungalow|villa|penthouse|duplex|tenement|house|residential|commercial)s?\b",
	re.I,
)


def _words(name) -> list[str]:
	return [w for w in re.findall(r"[a-z]+", str(name or "").lower()) if w not in _HONORIFICS]


def _people(text) -> list[list[str]]:
	return [w for w in (_words(part) for part in _NAME_SPLIT.split(str(text or ""))) if w]


def related_parties(buyer, seller) -> bool:
	"""True when any buyer and any seller are the same person or share a family name (the last word)."""
	for b in _people(buyer):
		for s in _people(seller):
			if b == s or (len(b) > 1 and len(s) > 1 and len(b[-1]) >= 3 and b[-1] == s[-1]):
				return True
	return False


def detect(record, buyer="", seller="") -> list[tuple[str, str]]:
	found = []
	document = str(record.get("document_type_en") or "")
	description = str(record.get("property_description_en") or "")
	if related_parties(buyer, seller):
		found.append((RELATED, "The buyer and the seller are the same person or share a family name."))
	elif _FAMILY_DEED.search(document):
		found.append((RELATED, f"The document is a {document.strip().lower()}, a transfer inside a family."))
	price = record.get("consideration_amount")
	value = record.get("market_value")
	if price is not None:
		if price < TOKEN_ABSOLUTE:
			found.append((TOKEN, f"The price is under {TOKEN_ABSOLUTE:,} rupees."))
		elif value and price < value * TOKEN_RATIO:
			found.append((TOKEN, f"The price is under {int(TOKEN_RATIO * 100)} percent of the market value."))
	if any(p.search(description) for p in _BUNDLED):
		found.append((BUNDLED, "The deed sells more than one unit at one price."))
	if _PARKING.search(description) and not _DWELLING.search(description):
		found.append((PARKING, "The deed is for a parking space with no flat or shop in it."))
	return found
