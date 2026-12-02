"""The valuation range (SOS-P3-09): a low, middle and high price for a property from the sales near it.

The method is plain, written here so it can be recomputed by hand, and the same text is returned with every answer:

1. Take the comparables of the building, project or micro market (`sellos.intel.comparables`, SOS-P3-08): registered
   sales that the outlier check cleared.
2. Keep the sales registered in the 24 months up to the valuation date (`WINDOW_MONTHS`), with a carpet area within
   25 percent of the property's (`AREA_BAND`), and of the chosen kind (Primary or Resale) when one is chosen.
3. If fewer than 5 remain (`MIN_COMPARABLES`) there is no answer: a refusal that says how many were found.
4. Otherwise the rate per square foot of the remaining sales gives the range: low is the 25th percentile, middle the
   median and high the 75th percentile (linear interpolation between the sorted rates). Each is multiplied by the
   property's carpet area and rounded to a whole rupee.

`estimate` works on plain rows and touches no database, so the back test (`back_test`, run on the synthetic golden
file `fixtures/valuation_golden.json`) uses the very function that answers an agent. The back test values each known
sale from the earlier sales of its own building and reports the error against the price it fetched.
"""

import json
import statistics
from datetime import date
from pathlib import Path

import frappe
from frappe import _
from frappe.utils import add_months, getdate, today

from sellos.intel import comparables

WINDOW_MONTHS = 24
AREA_BAND = 0.25
MIN_COMPARABLES = 5
MAX_AREA = 1_000_000
GOLDEN_FILE = Path(__file__).parent / "fixtures" / "valuation_golden.json"
MAX_MEDIAN_ERROR_PCT = 10.0


def method_text() -> str:
	return (
		f"Sales of the last {WINDOW_MONTHS} months with a carpet area within {round(AREA_BAND * 100)} percent of "
		"the property's. The low figure is the 25th percentile of their rates per square foot, the middle "
		"figure the median and the high figure the 75th percentile, each multiplied by the carpet area. "
		f"At least {MIN_COMPARABLES} sales are needed; with fewer there is no answer."
	)


def _percentiles(rates):
	low, mid, high = statistics.quantiles(sorted(rates), n=4, method="inclusive")
	return low, mid, high


def estimate(rows, area_sqft, as_of, sale_kind=None) -> dict:
	"""The valuation of a property of `area_sqft` from sale rows (dicts with registration_date, carpet_area_sqft,
	rate_psf and sale_kind). Returns the range with the comparables used, or a refusal."""
	as_of = getdate(as_of)
	first = getdate(add_months(as_of, -WINDOW_MONTHS))
	lowest, highest = area_sqft * (1 - AREA_BAND), area_sqft * (1 + AREA_BAND)
	used = [
		r
		for r in rows
		if first < r["registration_date"] <= as_of
		and lowest <= r["carpet_area_sqft"] <= highest
		and r["rate_psf"] > 0
		and (not sale_kind or r["sale_kind"] == sale_kind)
	]
	base = {
		"method": method_text(),
		"window_months": WINDOW_MONTHS,
		"area_band_pct": round(AREA_BAND * 100),
		"minimum_comparables": MIN_COMPARABLES,
		"as_of": str(as_of),
		"area_sqft": area_sqft,
		"sale_kind": sale_kind or "",
		"comparable_count": len(used),
	}
	if len(used) < MIN_COMPARABLES:
		return {
			**base,
			"refused": 1,
			"reason": _(
				"Only {0} comparable {1} found and at least {2} are needed, so no range is given."
			).format(len(used), _("sale") if len(used) == 1 else _("sales"), MIN_COMPARABLES),
			"comparables": [],
		}
	low, mid, high = _percentiles([r["rate_psf"] for r in used])
	return {
		**base,
		"refused": 0,
		"reason": "",
		"low_rate": round(low, 2),
		"middle_rate": round(mid, 2),
		"high_rate": round(high, 2),
		"low": round(low * area_sqft),
		"middle": round(mid * area_sqft),
		"high": round(high * area_sqft),
		"comparables": sorted(
			used, key=lambda r: (r["registration_date"], r.get("record", "")), reverse=True
		),
	}


def check_area(area_sqft) -> float:
	try:
		area = float(area_sqft)
	except (TypeError, ValueError):
		area = 0.0
	if not 0 < area <= MAX_AREA:
		frappe.throw(_("Enter the carpet area of the property in square feet."))
	return area


def valuation(kind, name, area_sqft, sale_kind=None, as_of=None) -> dict:
	"""The valuation range for a property in a building, project or micro market the user may read."""
	area = check_area(area_sqft)
	if sale_kind not in (None, "", "Primary", "Resale"):
		frappe.throw(_("The kind of sale is Primary or Resale."))
	as_of = getdate(as_of or today())
	sub = comparables.subject(kind, name)
	rows = comparables.sales_of(sub, {"to_date": as_of}) if sub["linked"] else []
	out = estimate(rows, area, as_of, sale_kind or None)
	out["subject"] = {k: sub[k] for k in ("kind", "name", "title", "linked")}
	if not sub["linked"]:
		out["reason"] = _("This {0} is not linked to market data yet, so no range is given.").format(
			_(kind.replace("_", " "))
		)
	out["comparables"] = [{**r, "registration_date": str(r["registration_date"])} for r in out["comparables"]]
	return out


# --- the back test --------------------------------------------------------------------------------------------


def golden_sales() -> list[dict]:
	data = json.loads(GOLDEN_FILE.read_text(encoding="utf-8"))["sales"]
	return [{**s, "registration_date": date.fromisoformat(s["registration_date"])} for s in data]


def back_test(sales=None) -> dict:
	"""Value each known sale from the earlier sales of its own building and compare with the price it fetched.
	The error of a sale is |middle - price| / price in percent. A sale with too few earlier comparables is
	refused and counted apart, never scored."""
	sales = sales if sales is not None else golden_sales()
	errors, refused = [], 0
	for sale in sales:
		earlier = [
			s
			for s in sales
			if s["building"] == sale["building"] and s["registration_date"] < sale["registration_date"]
		]
		got = estimate(earlier, sale["carpet_area_sqft"], sale["registration_date"])
		if got["refused"]:
			refused += 1
			continue
		price = sale["rate_psf"] * sale["carpet_area_sqft"]
		errors.append(abs(got["middle"] - price) / price * 100)
	return {
		"sales": len(sales),
		"answered": len(errors),
		"refused": refused,
		"median_error_pct": round(statistics.median(errors), 2) if errors else None,
		"mean_error_pct": round(statistics.fmean(errors), 2) if errors else None,
		"worst_error_pct": round(max(errors), 2) if errors else None,
		"limit_pct": MAX_MEDIAN_ERROR_PCT,
	}
