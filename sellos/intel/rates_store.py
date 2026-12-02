"""Keep the rates and building statistics (SOS-P3-07). On the control site, like the rest of the market data.

`compute_rates` gives every normalised record that has a price and an area its rate per square foot (a
Transaction Rate). The rate counts in the statistics (`included`) only when the matcher tied the record to a
platform building (Matched, SOS-P3-05) and the outlier check cleared it (a flag row with `flagged` 0,
SOS-P3-06); otherwise it says why it was left out. `compute_stats` then writes, for every building with an
included sale, one Building Rate Stat per window (3, 6, 12 months and All) from `sellos.intel.rates`.

Both are repeatable: a second run on the same data and date changes nothing, and a record whose match or flag
changed is brought up to date. Nothing is deleted: a building left with no sale in a window keeps its row, at
zero sales.
"""

import frappe
from frappe.utils import now_datetime

from sellos.intel import matcher, rates

NORMAL = "Normalised Transaction"
MATCH = "Transaction Match"
FLAG = "Outlier Flag"
RATE = "Transaction Rate"
STAT = "Building Rate Stat"

NOT_MATCHED = "Not matched to a building"
NOT_CHECKED = "Not checked for outliers"
FLAGGED = "Flagged as an outlier"

STAT_FIELDS = (
	"sale_count",
	"median_rate",
	"mean_rate",
	"min_rate",
	"max_rate",
	"prior_sale_count",
	"prior_median_rate",
	"has_trend",
	"trend_pct",
	"latest_sale",
)


def _verdict(match, flag) -> tuple[str, int, str]:
	"""(building, included, why not) for one record from its match and its outlier flag."""
	building = match.platform_building if match and match.status == matcher.MATCHED else ""
	if not building:
		return "", 0, NOT_MATCHED
	if flag is None:
		return building, 0, NOT_CHECKED
	if flag:
		return building, 0, FLAGGED
	return building, 1, ""


def compute_rates(now=None) -> dict:
	"""Write or refresh the Transaction Rate of every normalised record that has a rate. Returns how many
	records were read, how many rows were written (new or changed) and how many are in the statistics."""
	now = now or now_datetime()
	matches = {m.name: m for m in frappe.get_all(MATCH, fields=["name", "status", "platform_building"])}
	flags = {f.name: bool(f.flagged) for f in frappe.get_all(FLAG, fields=["name", "flagged"])}
	existing = {
		r.name: r
		for r in frappe.get_all(
			RATE,
			fields=[
				"name",
				"platform_building",
				"registration_date",
				"rate_psf",
				"included",
				"excluded_because",
			],
		)
	}
	read = written = included = 0
	for row in frappe.get_all(
		NORMAL,
		fields=["name", "registration_date", "carpet_area_sqft", "consideration_amount"],
		order_by="creation asc, name asc",
	):
		read += 1
		rate = rates.rate_per_sqft(row.consideration_amount, row.carpet_area_sqft)
		if rate is None:
			continue
		building, ok, why = _verdict(matches.get(row.name), flags.get(row.name))
		included += ok
		values = {
			"platform_building": building,
			"registration_date": row.registration_date,
			"carpet_area_sqft": row.carpet_area_sqft,
			"consideration_amount": row.consideration_amount,
			"rate_psf": rate,
			"included": ok,
			"excluded_because": why,
		}
		old = existing.get(row.name)
		if old is None:
			frappe.get_doc(
				{"doctype": RATE, "raw_transaction": row.name, "computed_at": now, **values}
			).insert(ignore_permissions=True)
		elif (
			(old.platform_building or "") != building
			or old.registration_date != row.registration_date
			or float(old.rate_psf or 0) != rate
			or bool(old.included) != bool(ok)
			or (old.excluded_because or "") != why
		):
			frappe.db.set_value(RATE, row.name, {**values, "computed_at": now}, update_modified=True)
		else:
			continue
		written += 1
	return {"read": read, "written": written, "included": included}


def compute_stats(as_of, now=None) -> dict:
	"""Write the Building Rate Stat rows (one per building and window) as of a date. Returns the number of
	buildings with figures and the number of rows written."""
	now = now or now_datetime()
	by_building: dict[str, list] = {}
	for r in frappe.get_all(
		RATE,
		filters={"included": 1},
		fields=["platform_building", "registration_date", "rate_psf"],
		order_by="registration_date asc, name asc",
	):
		by_building.setdefault(r.platform_building, []).append((r.registration_date, r.rate_psf))
	# A building that had figures and now has no included sale is brought to zero, not left stale.
	for building in frappe.get_all(STAT, pluck="platform_building", distinct=True):
		by_building.setdefault(building, [])
	existing = {
		(s.platform_building, s.window): s.name
		for s in frappe.get_all(STAT, fields=["name", "platform_building", "window"])
	}
	written = 0
	for building, sales in sorted(by_building.items()):
		for window, figures in rates.building_stats(sales, as_of).items():
			values = {"as_of": as_of, "computed_at": now, **{k: figures[k] for k in STAT_FIELDS}}
			name = existing.get((building, window))
			if name:
				frappe.db.set_value(STAT, name, values, update_modified=True)
			else:
				frappe.get_doc(
					{"doctype": STAT, "platform_building": building, "window": window, **values}
				).insert(ignore_permissions=True)
			written += 1
	return {"buildings": sum(1 for s in by_building.values() if s), "written": written}
