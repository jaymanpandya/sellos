"""Turning an alert email into listing cards. No link is opened and no image is fetched: the email's own text is
all that is read, and a link is only kept as text.

One small module per portal (housing, acres99, magicbricks) says what its links look like and where the link sits
in a card. To improve a parser with a real alert, override `cards` in that portal's module.
"""

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_BLOCKS = {"p", "div", "tr", "table", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "hr"}
_TRACKING = ("utm_", "fbclid", "gclid", "mc_", "trk", "src", "source", "campaign", "medium")
_NOT_A_LISTING = re.compile(
	r"unsubscribe|preferences|privacy|terms|help|support|login|app-store|play\.google", re.I
)


class _Text(HTMLParser):
	def __init__(self):
		super().__init__(convert_charrefs=True)
		self.lines = [["", []]]
		self._skip = 0

	def _break(self):
		if self.lines[-1][0].strip() or self.lines[-1][1]:
			self.lines.append(["", []])

	def handle_starttag(self, tag, attrs):
		if tag in ("style", "script", "head"):
			self._skip += 1
		elif tag in _BLOCKS:
			self._break()
		elif tag == "td":
			self.lines[-1][0] += " "
		elif tag == "a":
			href = dict(attrs).get("href") or ""
			if href.startswith(("http://", "https://")):
				self.lines[-1][1].append(href)

	def handle_endtag(self, tag):
		if tag in ("style", "script", "head"):
			self._skip = max(0, self._skip - 1)
		elif tag in _BLOCKS:
			self._break()

	def handle_data(self, data):
		if not self._skip:
			self.lines[-1][0] += data


def html_lines(html: str) -> list:
	parser = _Text()
	parser.feed(html or "")
	parser.close()
	return [(" ".join(text.split()), links) for text, links in parser.lines if text.strip() or links]


def text_lines(text: str) -> list:
	"""A plain text email: a link written in a line belongs to that line."""
	out = []
	for line in (text or "").splitlines():
		links = [x.rstrip(".,;)>") for x in re.findall(r"https?://[^\s<>\"']+", line)]
		words = re.sub(r"<?https?://[^\s<>\"']+>?", " ", line)
		if words.strip() or links:
			out.append((" ".join(words.split()), links))
	return out


def clean_link(link: str) -> str:
	"""The link as text, without tracking parameters. It is never opened."""
	try:
		parts = urlsplit(link.strip())
	except ValueError:
		return ""
	query = [(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith(_TRACKING)]
	return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path, urlencode(query), ""))[:500]


@dataclass
class Card:
	link: str
	text: str


class AlertPortal:
	key = ""  # the candidate's source
	name = ""  # the portal as the Company Admin's rules call it
	sender_domain = ""
	subject_words = ""
	link_hosts: tuple = ()
	link_first = False  # True when a card starts with its link, False when it ends with it

	def listing_link(self, link: str) -> str:
		"""The link of a listing, cleaned, or "" for any other link."""
		cleaned = clean_link(link)
		host = (urlsplit(cleaned).hostname or "") if cleaned else ""
		if not any(host == h or host.endswith("." + h) for h in self.link_hosts):
			return ""
		return "" if _NOT_A_LISTING.search(cleaned) else cleaned

	def cards(self, lines: list) -> list[Card]:
		spans = {}  # link -> [first line, last line]
		for index, (_text, links) in enumerate(lines):
			for link in filter(None, map(self.listing_link, links)):
				spans.setdefault(link, [index, index])[1] = index
		ordered = sorted(spans.items(), key=lambda item: item[1])
		cards = []
		for position, (link, (first, last)) in enumerate(ordered):
			if self.link_first:
				end = ordered[position + 1][1][0] if position + 1 < len(ordered) else len(lines)
				part = lines[first : max(end, first + 1)]
			else:
				start = ordered[position - 1][1][1] + 1 if position else 0
				part = lines[start : last + 1]
			cards.append(Card(link, "\n".join(text for text, _links in part if text)))
		return cards
