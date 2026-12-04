"""NoBroker (SOS-P6-08). Public search result pages only. Written against saved sample pages in
sellos/scraper/fixtures/nobroker; checked against the live site in SOS-P6-08L."""

from sellos.scraper import parse
from sellos.scraper.adapters.base import PortalAdapter


class NoBroker(PortalAdapter):
	key = "nobroker"
	label = "NoBroker"
	host = "www.nobroker.in"
	card_selector = "div.nb__listing"

	def search_urls(self, place):
		return [f"https://{self.host}/property/sale/{self.q(place.city)}/{self.q(place.search_text)}"]

	def read_card(self, card, today):
		title = self.text(card, ".nb__title")
		return {
			"title": title,
			"url": self.attr(card, "a.nb__link", "href"),
			"price": parse.price(self.text(card, ".nb__price")),
			"area_sqft": parse.area_sqft(self.text(card, ".nb__area")),
			"bhk": parse.bhk(title),
			"property_type": parse.property_type(title),
			"locality": self.text(card, ".nb__locality"),
			"building": self.text(card, ".nb__society"),
			"floor": parse.floor(self.text(card, ".nb__floor")),
			"furnishing": parse.furnishing(self.text(card, ".nb__furnishing")),
			"posted_date": parse.posted(self.text(card, ".nb__posted"), today),
			"poster_type": parse.poster_type(self.text(card, ".nb__poster")) or "Owner",
			"photos": self.photos(card),
		}


ADAPTER = NoBroker()
