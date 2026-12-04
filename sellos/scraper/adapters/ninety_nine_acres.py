"""99acres (SOS-P6-08). Public search result pages only. Selectors were written against saved sample pages in
sellos/scraper/fixtures/99acres; the first live run (SOS-P6-08L) shows whether the real layout matches."""

from sellos.scraper import parse
from sellos.scraper.adapters.base import PortalAdapter


class NinetyNineAcres(PortalAdapter):
	key = "99acres"
	label = "99acres"
	host = "www.99acres.com"
	card_selector = "div[data-label=SRPTUPLE]"

	def search_urls(self, place):
		return [
			f"https://{self.host}/search/property/buy?keyword={self.q(place.search_text)}&city={self.q(place.city)}"
		]

	def read_card(self, card, today):
		details = self.text(card, "[data-label=details]")
		return {
			"title": self.text(card, "a[data-label=title]"),
			"url": self.attr(card, "a[data-label=title]", "href"),
			"price": parse.price(self.text(card, "[data-label=price]")),
			"area_sqft": parse.area_sqft(self.text(card, "[data-label=area]")),
			"bhk": parse.bhk(self.text(card, "a[data-label=title]") + " " + details),
			"property_type": parse.property_type(self.text(card, "a[data-label=title]")),
			"locality": self.text(card, "[data-label=locality]"),
			"building": self.text(card, "[data-label=project]"),
			"floor": parse.floor(self.text(card, "[data-label=floor]")),
			"furnishing": parse.furnishing(self.text(card, "[data-label=furnishing]")),
			"posted_date": parse.posted(self.text(card, "[data-label=posted]"), today),
			"poster_type": parse.poster_type(self.text(card, "[data-label=poster]")),
			"photos": self.photos(card),
		}


ADAPTER = NinetyNineAcres()
