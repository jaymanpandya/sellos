"""The deals a person takes part in, with their own agent share (SOS-AGENT-1).

An Agent and a Sales Manager may not read a Deal (its commission splits are the Company Admin's), so a report
for them cannot be read through `frappe.get_list("Deal")`. This source reads the agent rows of the commission
splits instead, and only the signed in user's own rows: one row per deal the user is paid on, with that
user's percent and amount and the deal's value and status. A Company Admin (and a scheduled summary, which
runs with `ignore_permissions`) reads every agent's rows. Nobody else's share, no partner's or company's
share, and no client or phone number is ever returned.
"""

import frappe

from sellos.access.lead_permissions import scope_for

SOURCE = "Deal Share"
# The report fields and the column each one is read from.
COLUMNS = {
	"name": "d.name",
	"deal_date": "d.deal_date",
	"lead": "d.lead",
	"price": "d.price",
	"approval_status": "d.approval_status",
	"deal_status": "d.deal_status",
	"agent": "cs.agent",
	"percent": "cs.percent",
	"amount": "cs.amount",
}
FILTERABLE = ("approval_status", "deal_status", "agent")


def rows(defn, start, end, group, agent, ignore_permissions, user, parse_filters, all_groups) -> list:
	"""The share rows between the two days, newest first. `group` is `all_groups` for no group filter."""
	user = user or frappe.session.user
	wide = ignore_permissions or user == "Administrator" or scope_for(frappe.get_roles(user)) == "all"
	where = [
		"d.archived = 0",
		"cs.parenttype = 'Deal'",
		"cs.party_type = 'Agent'",
		"ifnull(cs.agent, '') != ''",
	]
	values: dict = {}
	if not wide:
		where.append("cs.agent = %(me)s")
		values["me"] = user
	if start is not None:
		where.append("d.deal_date >= %(start)s")
		values["start"] = start
	if end is not None:
		where.append("d.deal_date <= %(end)s")
		values["end"] = end

	def equal(field, value, key):
		if value:
			where.append(f"{COLUMNS[field]} = %({key})s")
			values[key] = value
		else:
			where.append(f"ifnull({COLUMNS[field]}, '') = ''")

	for field, value in parse_filters(defn.filters).items():
		if field in FILTERABLE:
			equal(field, value, f"fixed_{field}")
	if agent is not None:
		equal("agent", agent, "agent_arg")
	if group is not all_groups and defn.group_by in FILTERABLE:
		equal(defn.group_by, group, "group_arg")
	select = ", ".join(f"{column} as `{field}`" for field, column in COLUMNS.items())
	return frappe.db.sql(
		f"""select {select} from `tabCommission Split` cs
		join `tabDeal` d on d.name = cs.parent
		where {" and ".join(where)}
		order by d.deal_date desc, d.name desc""",
		values,
		as_dict=True,
	)
