"""The one interface every portal adapter has (SOS-P6-08). A new portal is a new subclass in its own file."""

from datetime import date
from urllib.parse import quote_plus

from bs4 import BeautifulSoup

from sellos.scraper import parse

# What an adapter reads from a listing card. Anything it cannot find is None (or an empty list for photos).
FIELDS = (
	"title",
	"price",
	"area_sqft",
	"bhk",
	"property_type",
	"locality",
	"building",
	"floor",
	"furnishing",
	"posted_date",
	"poster_type",
	"url",
	"photos",
)

CAPTCHA_WORDS = (
	"captcha",
	"recaptcha",
	"hcaptcha",
	"verify you are human",
	"are you a robot",
	"unusual traffic",
)
LOGIN_WORDS = (
	"please log in to continue",
	"please login to continue",
	"sign in to continue",
	"login to view",
)


class PortalAdapter:
	"""Subclasses set key, label and host, and write search_urls and card_selector/read_card."""

	key = ""
	label = ""
	host = ""
	card_selector = ""
	no_results_words: tuple[str, ...] = ("no results found", "no properties found")

	def search_urls(self, place) -> list[str]:  # pragma: no cover - interface
		raise NotImplementedError

	def read_card(self, card, today: date) -> dict:  # pragma: no cover - interface
		raise NotImplementedError

	def soup(self, html):
		return BeautifulSoup(html or "", "lxml")

	def block_kind(self, html) -> str | None:
		"""'captcha' or 'login' when the page is a wall instead of results, else None. Words in a page that also
		shows listing cards do not count: a results page may mention a login."""
		soup = self.soup(html)
		if soup.select(self.card_selector):
			return None
		text = soup.get_text(" ", strip=True).lower()
		markup = str(html or "").lower()
		if any(w in text for w in CAPTCHA_WORDS) or "g-recaptcha" in markup or "h-captcha" in markup:
			return "captcha"
		if any(w in text for w in LOGIN_WORDS) or soup.select("form[action*=login] input[type=password]"):
			return "login"
		return None

	def is_empty_result(self, html) -> bool:
		"""The portal says, in words, that nothing matched: a real answer, not a changed layout."""
		text = self.soup(html).get_text(" ", strip=True).lower()
		return any(w in text for w in self.no_results_words)

	def extract(self, html, page_url, today: date) -> list[dict]:
		"""Every card on the page as a dict of FIELDS. Cards are not judged here (see sellos.scraper.health)."""
		rows = []
		for card in self.soup(html).select(self.card_selector):
			row = {f: None for f in FIELDS}
			row["photos"] = []
			row.update(self.read_card(card, today))
			row["url"] = self.absolute(row.get("url"), page_url)
			row["photos"] = [self.absolute(p, page_url) for p in row["photos"] or [] if p]
			rows.append(row)
		return rows

	def absolute(self, link, page_url):
		from urllib.parse import urljoin

		return urljoin(page_url, link) if link else None

	@staticmethod
	def text(node, selector):
		hit = node.select_one(selector)
		return parse.squash(hit.get_text(" ", strip=True)) if hit else ""

	@staticmethod
	def attr(node, selector, name):
		hit = node.select_one(selector)
		return (hit.get(name) or "") if hit else ""

	@staticmethod
	def photos(node, selector="img"):
		out = []
		for img in node.select(selector):
			src = img.get("data-src") or img.get("src") or ""
			if src and not src.startswith("data:"):
				out.append(src)
		return out

	@staticmethod
	def q(text):
		return quote_plus(parse.squash(text))
