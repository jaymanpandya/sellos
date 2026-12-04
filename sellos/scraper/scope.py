"""What may be searched: the company's micro markets and buildings (SOS-P3-04) and nothing else (SOS-P6-08)."""

from dataclasses import dataclass

import frappe

from sellos.scraper import parse


@dataclass(frozen=True)
class Place:
	market: str  # Micro Market name
	market_name: str
	city: str
	building: str | None = None  # Building name
	building_name: str | None = None

	@property
	def search_text(self) -> str:
		return self.building_name or self.market_name


def chosen_markets() -> list[str]:
	"""The micro markets in the settings, or every active one when none are chosen. Archived ones never."""
	settings = frappe.get_doc("Scraper Settings")
	picked = [row.micro_market for row in settings.areas or [] if row.micro_market]
	filters = {"status": "Active"}
	if picked:
		filters["name"] = ["in", picked]
	return frappe.get_all("Micro Market", filters=filters, pluck="name", order_by="market_name asc")


def build_scope() -> list[Place]:
	"""One place per chosen micro market and one per building under it, in a fixed order."""
	places = []
	for name in chosen_markets():
		market_name, city = frappe.db.get_value("Micro Market", name, ["market_name", "parent_area"])
		places.append(Place(name, market_name, city or ""))
		for building, building_name in frappe.get_all(
			"Building",
			filters={"micro_market": name},
			fields=["name", "building_name"],
			order_by="building_name asc",
			as_list=True,
		):
			places.append(Place(name, market_name, city or "", building, building_name))
	return places


def rotate(places: list[Place], cursor: int) -> list[Place]:
	"""Start from the cursor so a short run still reaches every place over several nights."""
	if not places:
		return []
	start = (cursor or 0) % len(places)
	return places[start:] + places[:start]


def _hit(a, b) -> bool:
	a, b = parse.loose(a), parse.loose(b)
	return len(a) >= 3 and len(b) >= 3 and (a in b or b in a)


def match_place(listing: dict, places: list[Place]) -> Place | None:
	"""The place a listing belongs to, by its building and then its locality; None when it is outside them all."""
	for place in places:
		if place.building_name and _hit(place.building_name, listing.get("building")):
			return place
	for place in places:
		if not place.building_name and (_hit(place.market_name, listing.get("locality"))):
			return place
	return None
