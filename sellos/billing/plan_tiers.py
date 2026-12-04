"""SOS-P6-02: load the plan tiers from sellos/billing/plan_tiers.json as Plan records.

The file is the one place the tiers are written. Jayman's approved limits and prices (SOS-P6-02A) are
loaded by editing the file and running the patch again. The loader adds a missing plan, brings an
existing plan in line with the file only when a value differs, and never switches off or removes a
plan the file does not name. Running it twice changes nothing.
"""

import json
from pathlib import Path

import frappe
from frappe import _

from sellos.sellos.doctype.plan.plan import LIMIT_FIELDS, PRICE_FIELDS

TIERS_FILE = Path(__file__).with_name("plan_tiers.json")
TEXT_FIELDS = ("description",)
NUMBER_FIELDS = LIMIT_FIELDS + PRICE_FIELDS


def read_tiers() -> tuple[str, list[dict]]:
	"""The currency and the tiers in the file, checked."""
	data = json.loads(TIERS_FILE.read_text(encoding="utf-8"))
	currency = data.get("currency") or "INR"
	plans = data.get("plans") or []
	names = [plan.get("plan_name") for plan in plans]
	if not plans or not all(names) or len(set(names)) != len(names):
		frappe.throw(_("The plan tiers file needs at least one plan, each with its own name."))
	for plan in plans:
		for field in NUMBER_FIELDS:
			value = plan.get(field, 0)
			if not isinstance(value, int | float) or isinstance(value, bool) or value < 0:
				frappe.throw(_("{0}: {1} must be a number, 0 or more.").format(plan["plan_name"], field))
	return currency, plans


def load_plans() -> dict:
	"""Insert or bring up to date every tier in the file. Returns the names added and the names changed."""
	currency, plans = read_tiers()
	added, changed = [], []
	for tier in plans:
		wanted = {
			"enabled": int(tier.get("enabled", 1)),
			"currency": currency,
			**{field: tier.get(field) or "" for field in TEXT_FIELDS},
			**{field: tier.get(field, 0) for field in NUMBER_FIELDS},
		}
		name = tier["plan_name"]
		if not frappe.db.exists("Plan", name):
			frappe.get_doc({"doctype": "Plan", "plan_name": name, **wanted}).insert(ignore_permissions=True)
			added.append(name)
			continue
		plan = frappe.get_doc("Plan", name)
		if any((plan.get(field) or 0) != (value or 0) for field, value in wanted.items()):
			plan.update(wanted)
			plan.save(ignore_permissions=True)
			changed.append(name)
	return {"added": added, "changed": changed}
