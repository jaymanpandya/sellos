"""Building and project profiles (SOS-P3-08): what the registered sales say about a place.

A profile is worked out from the comparables of the subject (`sellos.intel.comparables`), as of a date (today by
default). The maths is plain and written here so it can be recomputed by hand:

* **Five year trend and volume.** Five periods of twelve months each, the latest ending on `as_of`. A sale is in a
  period when `as_of - 12 * (n + 1) months < date <= as_of - 12 * n months`. A period gives its sale count, the
  median rate per square foot and the total consideration. Each period after the oldest also gives its change in
  the median against the period before it, in percent, when both have sales. `five_year_change_pct` compares the
  latest period that has sales with the oldest one that has.
* **Resale against primary.** Over the five years, the count and median rate of Primary sales (agreements for
  sale) and of Resale (sale deeds), and the resale median against the primary one in percent.
* **Against the ready reckoner.** The market rate is the median rate of the last twelve months, or of the five
  years when the last twelve months have no sale (the basis says which). The reckoner rate is the one in force
  for the locality of each linked building (`sellos.intel.reckoner`); for several localities it is the median
  of their rates. The premium is the market rate against it, in percent.

Every figure carries `link`: the filters that give back exactly the records behind it, so the screen can open the
comparables list for them, and a count to check against. The reckoner figure also names its rate record and file.
"""

import statistics
from datetime import date

from frappe.utils import add_months, getdate, today

from sellos.intel import comparables, reckoner

YEARS = 5
PROPERTY_TYPE = "Residential"


def _median(values) -> float:
	return round(statistics.median(values), 2) if values else 0.0


def _pct(new, old) -> float:
	return round((new - old) / old * 100, 2) if old else 0.0


def _periods(as_of: date) -> list[tuple[date, date]]:
	"""(first day, last day) of each period, the latest first."""
	out = []
	for n in range(YEARS):
		last = getdate(add_months(as_of, -12 * n))
		start = getdate(add_months(as_of, -12 * (n + 1)))
		out.append((_next_day(start), last))
	return out


def _next_day(day: date) -> date:
	return date.fromordinal(day.toordinal() + 1)


def _in(rows, first, last):
	return [r for r in rows if first <= r["registration_date"] <= last]


def _link(first, last, **more) -> dict:
	return {"from_date": str(first), "to_date": str(last), **more}


def trend(rows, as_of) -> dict:
	periods = []
	for first, last in _periods(as_of):
		sales = _in(rows, first, last)
		periods.append(
			{
				"from_date": str(first),
				"to_date": str(last),
				"label": f"{first:%b %Y} to {last:%b %Y}",
				"sale_count": len(sales),
				"median_rate": _median([r["rate_psf"] for r in sales]),
				"total_consideration": round(sum(r["consideration_amount"] for r in sales), 2),
				"change_pct": 0.0,
				"has_change": 0,
				"link": _link(first, last),
			}
		)
	for i, period in enumerate(periods[:-1]):
		older = periods[i + 1]
		if period["sale_count"] and older["sale_count"]:
			period["change_pct"] = _pct(period["median_rate"], older["median_rate"])
			period["has_change"] = 1
	with_sales = [p for p in periods if p["sale_count"]]
	change, has = 0.0, 0
	if len(with_sales) >= 2:
		change, has = _pct(with_sales[0]["median_rate"], with_sales[-1]["median_rate"]), 1
	return {
		"periods": periods,
		"five_year_change_pct": change,
		"has_five_year_change": has,
		"volume": sum(p["sale_count"] for p in periods),
		"link": _link(periods[-1]["from_date"], periods[0]["to_date"]),
	}


def resale_against_primary(rows, as_of) -> dict:
	first, last = _periods(as_of)[-1][0], as_of
	window = _in(rows, first, last)
	out = {}
	for kind in ("Primary", "Resale"):
		sales = [r for r in window if r["sale_kind"] == kind]
		out[kind.lower()] = {
			"sale_count": len(sales),
			"median_rate": _median([r["rate_psf"] for r in sales]),
			"link": _link(first, last, sale_kind=kind),
		}
	both = out["primary"]["sale_count"] and out["resale"]["sale_count"]
	out["difference_pct"] = _pct(out["resale"]["median_rate"], out["primary"]["median_rate"]) if both else 0.0
	out["has_difference"] = 1 if both else 0
	return out


def against_reckoner(sub, rows, as_of) -> dict:
	"""The market rate against the reckoner rate of the subject's localities."""
	last_year = _periods(as_of)[0]
	recent = _in(rows, *last_year)
	basis, used, link = "Last 12 months", recent, _link(*last_year)
	if not recent:
		first = _periods(as_of)[-1][0]
		basis, used, link = "Last five years", _in(rows, first, as_of), _link(first, as_of)
	found, localities = [], []
	for locality in sorted({b["locality"] for b in sub["buildings"] if b["locality"]}):
		rate = reckoner.rate_for(locality, PROPERTY_TYPE, as_of)
		if rate:
			found.append(rate)
			localities.append(locality)
	out = {
		"basis": basis,
		"market_rate": _median([r["rate_psf"] for r in used]),
		"sale_count": len(used),
		"link": link,
		"reckoner_rate": _median([r["rate_psf"] for r in found]) if found else 0.0,
		"localities": localities,
		"reckoner_records": [
			{
				"record": r["record"],
				"locality": r["locality"],
				"rate_psf": r["rate_psf"],
				"effective_from": str(r["effective_from"]),
				"source_file": r["source_file"] or "",
			}
			for r in found
		],
		"premium_pct": 0.0,
		"has_premium": 0,
	}
	if found and used:
		out["premium_pct"] = _pct(out["market_rate"], out["reckoner_rate"])
		out["has_premium"] = 1
	return out


def profile(kind, name, as_of=None) -> dict:
	as_of = getdate(as_of or today())
	sub = comparables.subject(kind, name)
	rows = [r for r in comparables.sales_of(sub) if r["registration_date"] <= as_of]
	return {
		"subject": {k: sub[k] for k in ("kind", "name", "title", "linked")},
		"buildings": [
			{"building": b["building"], "title": b["title"], "linked": 1 if b["platform_building"] else 0}
			for b in sub["buildings"]
		],
		"as_of": str(as_of),
		"sale_count": len(rows),
		"trend": trend(rows, as_of),
		"resale_against_primary": resale_against_primary(rows, as_of),
		"reckoner": against_reckoner(sub, rows, as_of),
	}
