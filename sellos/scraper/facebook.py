"""The Facebook capture assist (SOS-P6-10): an agent shares or pastes a property post from a Facebook group and it
becomes a candidate listing in the review queue (sellos.scraper.candidates), to be approved as a draft listing.

Nothing here reads Facebook. The agent brings the link and the text, signed in as themselves, and this module only
reads that text. No request is made to Facebook, nothing is scheduled, and no browser extension is involved. The
post parser sits behind one capture interface (`PostCapture`) so a test feeds it saved posts.

The poster's name and number follow the rule Jayman decided on 13 November 2026 (SOS-SETUP-34): kept only beside
the candidate listing (a Listing Candidate Poster), masked like a lead's phone, and deleted when the candidate is
rejected. The raw post text is never stored, and the title is built from the property, never from the post's
first line, so a number or a name in the text lands nowhere else.
"""

import re
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import frappe
from frappe import _

from sellos.access.roles import COMPANY_ADMIN
from sellos.crm.base import mask_phone
from sellos.scraper import candidates, parse

SOURCE_KEY = "facebook"
MAX_TEXT = 5000
MAX_URL = 500
_HOSTS = ("facebook.com", "fb.com", "fb.watch", "fb.me")
_TRACKING = ("fbclid", "mibextid", "__cft__", "__tn__", "utm_", "ref", "refsrc", "sfnsn")
_LINK = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)

_PHONE = re.compile(r"(?<![\d.])(?:\+?91[\s\-]*)?[6-9](?:[\s\-]?\d){9}(?!\d)")
_NAME = re.compile(
	r"(?i:contact|call|ask\s+for|reach|owner|broker|agent|dealer|name|whatsapp|dm)(?i:\s+person)?\s*[:\-\u2013]\s*"
	r"([A-Z][a-zA-Z]+(?:\s[A-Z][a-zA-Z]+)?)"
)
_PRICE_UNIT = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(cr|crore|crores|lac|lacs|lakh|lakhs|l)\b", re.IGNORECASE)
_PRICE_RS = re.compile(r"(?:₹|rs\.?|inr)\s*(\d[\d,]*(?:\.\d+)?)", re.IGNORECASE)
_AREA = re.compile(
	r"(\d[\d,]*(?:\.\d+)?)\s*(?:sq\.?\s*(?:ft|feet|foot|m|mt|mtr|meter|metre|yd|yard|yards)\b\.?"
	r"|sqft|sft|sqm|sqyd|square\s*(?:feet|foot|meters|metres|yards))",
	re.IGNORECASE,
)
_TYPE = re.compile(
	r"\b(villa|bungalow|plot|land|office|shop|showroom|apartment|flat|penthouse|studio)\b", re.IGNORECASE
)
_FLOOR = re.compile(
	r"(ground|\d+\s*(?:st|nd|rd|th)?)\s*floor|floor\s*(?:no\.?|number|#|:)\s*(\d+)", re.IGNORECASE
)
_NO_BROKER = re.compile(
	r"\b(?:no|zero|without|non)[\s\-]*broker(?:age)?\b|\bbroker(?:age)?[\s\-]*(?:free|less)\b", re.I
)
_RENT = re.compile(r"\b(?:for\s+rent|on\s+rent|rental|for\s+lease|on\s+lease|to\s+let|rent)\b", re.IGNORECASE)
_SALE = re.compile(r"\b(?:for\s+sale|resale|sell(?:ing)?|selling)\b", re.IGNORECASE)
_BUILDING_LABEL = re.compile(r"(?i:building|society|project|tower)\s*[:\-\u2013]\s*([^\n,.;]+)")
_BUILDING_NAME = re.compile(
	r"\b((?:[A-Z][\w&']*\s){1,3}(?:Heights|Towers?|Residency|Apartments?|Complex|Society|Enclave|Gardens?|"
	r"Plaza|Residences?|Park))\b"
)
_LOCALITY_LABEL = re.compile(r"(?i:locality|area|location)\s*[:\-\u2013]\s*([^\n,.;]+)")
_LOCALITY_IN = re.compile(r"\b(?:in|at|near|@)\s+([A-Z][\w']+(?:\s[A-Z][\w']+){0,2})")


@dataclass
class Post:
	"""What was read from one post. `phones` and `name` are the poster's and go nowhere but the poster record."""

	url: str
	listing: dict
	phones: list = field(default_factory=list)
	name: str | None = None


class PostCapture:
	"""The one capture interface: turn the link and the text an agent brought into a Post. No implementation may
	make a network request; the text is all it has."""

	source_key = ""

	def parse(self, url: str, text: str) -> Post:
		raise NotImplementedError


def normalise_url(url: str) -> str | None:
	"""The post's link without tracking parameters, or None when it is not a Facebook link."""
	try:
		parts = urlsplit((url or "").strip())
	except ValueError:
		return None
	host = (parts.hostname or "").lower()
	if parts.scheme not in ("http", "https") or not any(host == h or host.endswith("." + h) for h in _HOSTS):
		return None
	query = [(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith(_TRACKING)]
	return urlunsplit(("https", host, parts.path or "/", urlencode(query), ""))


def find_link(text: str) -> str | None:
	"""The first Facebook link written in a text, for a share that put the link inside the text."""
	for raw in _LINK.findall(text or ""):
		link = raw.rstrip(".,;)")
		if normalise_url(link):
			return link
	return None


def _first(pattern, text):
	match = pattern.search(text)
	return match if match else None


def _phones(text: str) -> tuple[list, str]:
	"""The Indian mobile numbers in a text (as +91 and ten digits), and the text with them taken out."""
	found = []
	for match in _PHONE.finditer(text):
		number = "+91" + re.sub(r"\D", "", match.group(0))[-10:]
		if number not in found:
			found.append(number)
	return found, _PHONE.sub(" ", text)


def _price(text: str):
	match = _first(_PRICE_UNIT, text)
	if match:
		return parse.price(match.group(0))
	match = _first(_PRICE_RS, text)
	return parse.price(match.group(0)) if match else None


def _locality_and_building(text: str):
	building = None
	label = _first(_BUILDING_LABEL, text)
	if label:
		building = parse.squash(label.group(1))
	else:
		named = _first(_BUILDING_NAME, text)
		if named:
			building = parse.squash(named.group(1))
	locality = None
	label = _first(_LOCALITY_LABEL, text)
	after = (
		_first(re.compile(re.escape(building) + r",\s*([A-Z][\w']+(?:\s[A-Z][\w']+){0,2})"), text)
		if building
		else None
	)
	if label:
		locality = parse.squash(label.group(1))
	elif after:
		locality = parse.squash(after.group(1))
	else:
		for match in _LOCALITY_IN.finditer(text):
			candidate = parse.squash(match.group(1))
			if building and (candidate in building or building in candidate):
				continue
			locality = candidate
			break
	return locality, building


def _title(listing: dict) -> str:
	bits = []
	if listing.get("bhk"):
		bits.append(f"{listing['bhk']} BHK")
	if listing.get("property_type"):
		bits.append(listing["property_type"])
	where = listing.get("building") or listing.get("locality")
	title = " ".join(bits) or "Property"
	return f"{title} in {where}" if where else f"{title} from a Facebook group"


class FacebookGroupPost(PostCapture):
	"""A property post from a Facebook group, as an agent copies or shares it."""

	source_key = SOURCE_KEY

	def parse(self, url: str, text: str) -> Post:
		phones, body = _phones(text or "")
		name = None
		match = _first(_NAME, text or "")
		if match:
			name = parse.squash(match.group(1))
		deal = None
		if _RENT.search(body) and not _SALE.search(body):
			deal = "Rent"
		elif _SALE.search(body) or _price_has_unit(body):
			deal = "Sale"
		no_broker = bool(_NO_BROKER.search(body))
		body = _NO_BROKER.sub(" ", body)
		bhk = parse.bhk(body)
		kind = _first(_TYPE, body)
		property_type = parse.property_type(kind.group(1)) if kind else ("Apartment" if bhk else None)
		area = _first(_AREA, body)
		floor = _first(_FLOOR, body)
		locality, building = _locality_and_building(body)
		listing = {
			"url": url,
			# A rent figure is the month's rent, not an asking price, so it is left out.
			"price": None if deal == "Rent" else _price(body),
			"area_sqft": parse.area_sqft(area.group(0)) if area else None,
			"bhk": bhk,
			"property_type": property_type,
			"floor": parse.floor(floor.group(1) or floor.group(2)) if floor else None,
			"furnishing": parse.furnishing(body),
			"poster_type": parse.poster_type(body) or ("Owner" if no_broker else None),
			"deal_type": deal,
			"locality": locality,
			"building": building,
		}
		listing["title"] = _title(listing)
		return Post(url=url, listing=listing, phones=phones, name=name)


def _price_has_unit(text: str) -> bool:
	return bool(_PRICE_UNIT.search(text))


def _has_property(listing: dict) -> bool:
	return any(listing.get(k) for k in ("price", "area_sqft", "bhk", "property_type", "building", "locality"))


def save_post(url, text, capture: PostCapture | None = None) -> dict:
	"""Save a post an agent shared or pasted as a candidate listing in the review queue. Returns
	{"outcome": "new" | "merged" | "seen", "candidate": <the queue row>}."""
	capture = capture or FacebookGroupPost()
	text = (text or "").strip()
	if len(text) > MAX_TEXT or len(url or "") > MAX_URL:
		frappe.throw(_("That post is too long to save. Paste the post text only."))
	link = normalise_url(url or "") or (normalise_url(find_link(text) or "") if text else None)
	if not link:
		frappe.throw(_("Add the post's Facebook link."))
	if not text:
		frappe.throw(_("Paste the post's text."))
	post = capture.parse(link, text)
	if not _has_property(post.listing):
		frappe.throw(_("No property was found in that text. Check that you pasted the whole post."))
	outcome = candidates.ingest(capture.source_key, post.listing, None)
	name = frappe.db.get_value(
		"Listing Candidate Sighting", {"source_url": link, "parenttype": "Listing Candidate"}, "parent"
	)
	_keep_poster(name, post)
	return {"outcome": outcome, "candidate": candidates.view(frappe.get_doc("Listing Candidate", name))}


def _keep_poster(candidate: str, post: Post):
	"""Keep the poster's name and first number beside a candidate that is still waiting for a decision."""
	if not (post.name or post.phones):
		return
	if frappe.db.get_value("Listing Candidate", candidate, "status") != "New":
		return
	phone = post.phones[0] if post.phones else ""
	values = {"poster_name": post.name or "", "phone": phone, "phone_masked": mask_phone(phone)}
	if frappe.db.exists("Listing Candidate Poster", candidate):
		doc = frappe.get_doc("Listing Candidate Poster", candidate)
		for key, value in values.items():
			if value and not doc.get(key):
				doc.set(key, value)
	else:
		doc = frappe.get_doc({"doctype": "Listing Candidate Poster", "candidate": candidate, **values})
	doc.flags.ignore_permissions = True
	if doc.is_new():
		doc.insert()
	else:
		doc.save()


def erase_poster(candidate: str):
	"""Delete the poster's name and number. A rejected post keeps neither."""
	frappe.db.delete("Listing Candidate Poster", {"candidate": candidate})


def poster_view(candidate: str) -> dict | None:
	"""The poster for a queue row: the name and the masked phone. Only a Company Admin also gets the full number."""
	row = frappe.db.get_value(
		"Listing Candidate Poster",
		candidate,
		["poster_name", "phone", "phone_masked"],
		as_dict=True,
	)
	if not row:
		return None
	out = {"name": row.poster_name or "", "phone_masked": row.phone_masked or ""}
	if COMPANY_ADMIN in frappe.get_roles():
		out["phone"] = row.phone or ""
	return out
