"""Health of a source (SOS-P6-08). A page that yields no fields means the portal changed its layout: that fails
loudly, alerts, and loads nothing. A row without what a listing needs is not loaded either."""

from dataclasses import dataclass, field

# Sanity bounds. A value outside them is a misread, never a real listing.
MIN_AREA, MAX_AREA = 50, 100000
MIN_PRICE = 100000


@dataclass
class PageCheck:
	ok: bool
	reason: str = ""
	valid: list = field(default_factory=list)
	skipped: int = 0


def row_problem(row: dict) -> str | None:
	"""Why a card is not a loadable listing, or None. It needs a title, a link and a price or an area."""
	if not (row.get("title") and row.get("url")):
		return "no title or link"
	if not (row.get("price") or row.get("area_sqft")):
		return "no price and no area"
	if row.get("area_sqft") and not MIN_AREA <= row["area_sqft"] <= MAX_AREA:
		return "area out of range"
	if row.get("price") and row["price"] < MIN_PRICE:
		return "price out of range"
	return None


def check_page(adapter, html, url, today) -> PageCheck:
	"""Read one search page. ok=False with a plain reason when it yields no fields (a changed layout)."""
	rows = adapter.extract(html, url, today)
	if not rows:
		if adapter.is_empty_result(html):
			return PageCheck(True, "no results")
		return PageCheck(
			False,
			"The page had no listings and no 'no results' message: the portal's layout may have changed.",
		)
	valid = [r for r in rows if row_problem(r) is None]
	if not valid:
		return PageCheck(
			False,
			"No listing on the page had a title, a link and a price or area: the layout may have changed.",
			[],
			len(rows),
		)
	return PageCheck(True, "", valid, len(rows) - len(valid))
