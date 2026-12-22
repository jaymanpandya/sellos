"""The deals a person takes part in, with their own agent share (SOS-AGENT-1).

An Agent and a Sales Manager may not read a Deal (its commission splits are the Company Admin's), so a report
for them cannot be read through `frappe.get_list("Deal")`. This source reads the agent rows of the commission
splits instead, and only the signed in user's own rows: one row per deal the user is paid on, with that
user's percent and amount and the deal's value and status. A Company Admin (and a scheduled summary, which
runs with `ignore_permissions`) reads every agent's rows. Nobody else's share, no partner's or company's
share, and no client or phone number is ever returned.
"""

import frappe
from frappe.query_builder import DocType, Order
from frappe.query_builder.functions import Coalesce

from sellos.access.lead_permissions import scope_for

SOURCE = "Deal Share"
FIELDS = (
	"name",
	"deal_date",
	"lead",
	"price",
	"approval_status",
	"deal_status",
	"agent",
	"percent",
	"amount",
)
# Which table each report field is read from: "d" is the Deal, "cs" the commission split row.
COLUMNS = dict.fromkeys(FIELDS, "d") | {"agent": "cs", "percent": "cs", "amount": "cs"}
FILTERABLE = ("approval_status", "deal_status", "agent")


def rows(defn, start, end, group, agent, ignore_permissions, user, parse_filters, all_groups) -> list:
	"""The share rows between the two days, newest first. `group` is `all_groups` for no group filter."""
	user = user or frappe.session.user
	wide = ignore_permissions or user == "Administrator" or scope_for(frappe.get_roles(user)) == "all"
	cs, d = DocType("Commission Split"), DocType("Deal")
	table = {"d": d, "cs": cs}
	query = (
		frappe.qb.from_(cs)
		.join(d)
		.on(d.name == cs.parent)
		.where(d.archived == 0)
		.where(Coalesce(d.deal_status, "") != "Cancelled")  # F23: a cancelled deal earns no share
		.where(cs.parenttype == "Deal")
		.where(cs.party_type == "Agent")
		.where(Coalesce(cs.agent, "") != "")
		.orderby(d.deal_date, order=Order.desc)
		.orderby(d.name, order=Order.desc)
	)
	for field in FIELDS:
		query = query.select(table[COLUMNS[field]][field].as_(field))
	if not wide:
		query = query.where(cs.agent == user)
	if start is not None:
		query = query.where(d.deal_date >= start)
	if end is not None:
		query = query.where(d.deal_date <= end)

	def equal(query, field, value):
		column = table[COLUMNS[field]][field]
		return query.where(column == value) if value else query.where(Coalesce(column, "") == "")

	for field, value in parse_filters(defn.filters).items():
		if field in FILTERABLE:
			query = equal(query, field, value)
	if agent is not None:
		query = equal(query, "agent", agent)
	if group is not all_groups and defn.group_by in FILTERABLE:
		query = equal(query, defn.group_by, group)
	return query.run(as_dict=True)
