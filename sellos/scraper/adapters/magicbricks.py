"""MagicBricks (SOS-P6-08). Public search result pages only. Written against saved sample pages in
sellos/scraper/fixtures/magicbricks; checked against the live site in SOS-P6-08L."""

from sellos.scraper import parse
from sellos.scraper.adapters.base import PortalAdapter


class MagicBricks(PortalAdapter):
	key = "magicbricks"
	label = "MagicBricks"
	host = "www.magicbricks.com"
	card_selector = "div.mb-srp__card"

	def search_urls(self, place):
		base = f"https://{self.host}/property-for-sale/residential-real-estate"
		query = f"proptype=Multistorey-Apartment&cityName={self.q(place.city)}&keyword={self.q(place.search_text)}"
		return [f"{base}?{query}"]

	def read_card(self, card, today):
		title = self.text(card, "h2.mb-srp__card--title")
		return {
			"title": title,
			"url": self.attr(card, "a.mb-srp__card__link", "href"),
			"price": parse.price(self.text(card, ".mb-srp__card__price--amount")),
			"area_sqft": parse.area_sqft(self.text(card, ".mb-srp__card__summary__item--area")),
			"bhk": parse.bhk(title),
			"property_type": parse.property_type(title),
			"locality": self.text(card, ".mb-srp__card__locality"),
			"building": self.text(card, ".mb-srp__card__society"),
			"floor": parse.floor(self.text(card, ".mb-srp__card__summary__item--floor")),
			"furnishing": parse.furnishing(self.text(card, ".mb-srp__card__summary__item--furnishing")),
			"posted_date": parse.posted(self.text(card, ".mb-srp__card__posted"), today),
			"poster_type": parse.poster_type(self.text(card, ".mb-srp__card__poster")),
			"photos": self.photos(card, ".mb-srp__card__photo img"),
		}


ADAPTER = MagicBricks()
