"""Rates and trends (SOS-P3-07): the pure maths of the nightly market jobs.

No database here, so a known sample can be recomputed by hand and compared. The store
(`sellos.intel.rates_store`) feeds it the matched, unflagged transactions of one building.

* **Rate per square foot** = consideration (rupees) / carpet area (sq ft). A record with no area or no price
  has no rate.
* **Windows**: 3, 6 and 12 months ending on the `as_of` date. A sale counts when `as_of - months < date <= as_of`
  (calendar months). The window's figure is the median rate of its sales. The trend compares it with the
  previous window of the same length (`as_of - 2 * months < date <= as_of - months`): the change in the median
  as a percentage, empty when either window has no sale.
* **Building statistics** (window "All"): the count, median, mean, lowest and highest rate over every sale, and
  the date of the latest one.
"""

from __future__ import annotations

import statistics
from datetime import date

from frappe.utils import add_months, getdate

WINDOWS = (3, 6, 12)
ALL = "All"


def rate_per_sqft(consideration, area) -> float | None:
	"""Rupees per square foot, or None when either figure is missing or not above zero."""
	try:
		consideration, area = float(consideration or 0), float(area or 0)
	except (TypeError, ValueError):
		return None
	if consideration <= 0 or area <= 0:
		return None
	return round(consideration / area, 2)


def _between(sales, after: date, upto: date) -> list[float]:
	return [rate for day, rate in sales if after < day <= upto]


def _summary(rates: list[float]) -> dict:
	if not rates:
		return {"sale_count": 0, "median_rate": 0.0, "mean_rate": 0.0, "min_rate": 0.0, "max_rate": 0.0}
	return {
		"sale_count": len(rates),
		"median_rate": round(statistics.median(rates), 2),
		"mean_rate": round(statistics.fmean(rates), 2),
		"min_rate": min(rates),
		"max_rate": max(rates),
	}


def window_stats(sales, months, as_of) -> dict:
	"""The figures of one rolling window. `sales` is a list of `(registration date, rate)`."""
	as_of = getdate(as_of)
	sales = [(getdate(d), r) for d, r in sales]
	start = getdate(add_months(as_of, -months))
	figures = _summary(_between(sales, start, as_of))
	previous = _between(sales, getdate(add_months(as_of, -2 * months)), start)
	prior = round(statistics.median(previous), 2) if previous else 0.0
	figures["prior_median_rate"] = prior
	figures["prior_sale_count"] = len(previous)
	figures["latest_sale"] = None
	if prior and figures["sale_count"]:
		figures["trend_pct"] = round((figures["median_rate"] - prior) / prior * 100, 2)
		figures["has_trend"] = 1
	else:
		figures["trend_pct"] = 0.0
		figures["has_trend"] = 0
	return figures


def building_stats(sales, as_of) -> dict:
	"""Every window of one building, keyed "3", "6", "12" and "All". Sales after `as_of` are left out."""
	as_of = getdate(as_of)
	sales = [(getdate(d), r) for d, r in sales if getdate(d) <= as_of]
	out = {str(m): window_stats(sales, m, as_of) for m in WINDOWS}
	everything = _summary([r for _d, r in sales])
	everything.update(
		prior_median_rate=0.0,
		prior_sale_count=0,
		trend_pct=0.0,
		has_trend=0,
		latest_sale=max((d for d, _r in sales), default=None),
	)
	out[ALL] = everything
	return out
