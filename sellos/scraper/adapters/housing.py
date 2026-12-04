"""Housing.com (SOS-P6-08). Public search result pages only. Written against saved sample pages in
sellos/scraper/fixtures/housing; checked against the live site in SOS-P6-08L."""

from sellos.scraper import parse
from sellos.scraper.adapters.base import PortalAdapter


class Housing(PortalAdapter):
	key = "housing"
	label = "Housing.com"
	host = "housing.com"
	card_selector = "article[data-testid=listing-card]"

	def search_urls(self, place):
		return [f"https://{self.host}/in/buy/searches?query={self.q(place.search_text + ' ' + place.city)}"]

	def read_card(self, card, today):
		title = self.text(card, "[data-testid=card-title]")
		return {
			"title": title,
			"url": self.attr(card, "a[data-testid=card-link]", "href"),
			"price": parse.price(self.text(card, "[data-testid=card-price]")),
			"area_sqft": parse.area_sqft(self.text(card, "[data-testid=card-area]")),
			"bhk": parse.bhk(title),
			"property_type": parse.property_type(title),
			"locality": self.text(card, "[data-testid=card-locality]"),
			"building": self.text(card, "[data-testid=card-project]"),
			"floor": parse.floor(self.text(card, "[data-testid=card-floor]")),
			"furnishing": parse.furnishing(self.text(card, "[data-testid=card-furnishing]")),
			"posted_date": parse.posted(self.text(card, "[data-testid=card-posted]"), today),
			"poster_type": parse.poster_type(self.text(card, "[data-testid=card-poster]")),
			"photos": self.photos(card),
		}


ADAPTER = Housing()
