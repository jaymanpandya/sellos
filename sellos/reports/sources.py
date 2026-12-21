"""What a report may be built on (SOS-P5-01).

A Report Definition names a source here, one field of it to group by, and optionally one field to add up.
Anything that is not listed is refused when the definition is saved, so a definition can never reach a
phone number, a note or a field the screens do not show. A new source or field is added here on purpose.

* `date_field` and `date_type`: the field a report's dates are about, and whether it holds a date or a
  date and time.
* `scope_field`: the user the record belongs to. The Company Admin's filter by agent uses it.
* `groups`: the fields a report may group by. `users` are the groups that are people.
* `sums`: the fields a report may add up, with the unit the screen shows them in.
* `base_filters`: always applied (an archived record is not counted, as everywhere else).
* `columns`: what the drill down lists, in order. `lead_field` names the field that holds the lead the
  record opens on. No column holds a phone number.
"""

SOURCES = {
	"Lead": {
		"date_field": "creation",
		"date_type": "Datetime",
		"date_label": "Created",
		"scope_field": "assigned_to",
		"base_filters": {"archived": 0},
		"groups": {
			"stage": "Stage",
			"source": "Source",
			"assigned_to": "Agent",
			"consent_status": "Consent",
			"purpose": "Purpose",
			"property_type": "Property type",
		},
		"users": ("assigned_to",),
		"sums": {"budget_to": ("Budget up to", "rupees")},
		"lead_field": "name",
		"columns": (
			("lead_title", "Lead"),
			("stage", "Stage"),
			("source", "Source"),
			("assigned_to", "Agent"),
			("creation", "Created"),
		),
	},
	"Call Log": {
		"date_field": "started_on",
		"date_type": "Datetime",
		"date_label": "Started",
		"scope_field": "agent",
		"base_filters": {},
		"groups": {
			"purpose": "Purpose",
			"state": "State",
			"mode": "Mode",
			"agent": "Agent",
			"outcome": "Outcome",
		},
		"users": ("agent",),
		"sums": {"cost_rupees": ("Cost", "rupees"), "duration": ("Talk time", "seconds")},
		"lead_field": "lead",
		"columns": (
			("started_on", "Started"),
			("lead", "Lead"),
			("agent", "Agent"),
			("purpose", "Purpose"),
			("state", "State"),
			("duration", "Seconds"),
			("cost_rupees", "Cost"),
		),
	},
	"Site Visit": {
		"date_field": "visit_datetime",
		"date_type": "Datetime",
		"date_label": "Visit",
		"scope_field": "agent",
		"base_filters": {"archived": 0},
		"groups": {
			"status": "Status",
			"agent": "Agent",
			"confirmation_status": "Confirmation",
			"visit_outcome": "Outcome",
		},
		"users": ("agent",),
		"sums": {},
		"lead_field": "lead",
		"columns": (
			("visit_datetime", "Visit"),
			("lead", "Lead"),
			("project_name", "Project"),
			("agent", "Agent"),
			("status", "Status"),
			("visit_outcome", "Outcome"),
		),
	},
	"Lead Task": {
		"date_field": "due_date",
		"date_type": "Date",
		"date_label": "Due",
		"scope_field": "assigned_to",
		"base_filters": {"archived": 0},
		"groups": {"status": "Status", "assigned_to": "Agent"},
		"users": ("assigned_to",),
		"sums": {},
		"lead_field": "lead",
		"columns": (
			("due_date", "Due"),
			("lead", "Lead"),
			("title", "Task"),
			("assigned_to", "Agent"),
			("status", "Status"),
		),
	},
	# SOS-P5-02: the records the Company Admin reports read (deals, payouts, listings and mandates).
	"Deal": {
		"date_field": "deal_date",
		"date_type": "Date",
		"date_label": "Deal date",
		"scope_field": "booked_by",
		"base_filters": {"archived": 0},
		"groups": {
			"approval_status": "Approval",
			"deal_status": "Status",
			"booked_by": "Agent",
		},
		"users": ("booked_by",),
		"sums": {
			"price": ("Agreement value", "rupees"),
			"commission_amount": ("Commission", "rupees"),
		},
		"lead_field": "lead",
		"columns": (
			("deal_date", "Deal date"),
			("lead", "Lead"),
			("booked_by", "Agent"),
			("approval_status", "Approval"),
			("deal_status", "Status"),
			("price", "Agreement value"),
			("commission_amount", "Commission"),
		),
	},
	# SOS-AGENT-1: the agent rows of the commission splits, so an Agent reads the deals they take part in with
	# their own share and nobody else's. Read by `sellos.reports.deal_shares`, not by `frappe.get_list`.
	"Deal Share": {
		"date_field": "deal_date",
		"date_type": "Date",
		"date_label": "Deal date",
		"scope_field": "agent",
		"base_filters": {},
		"rows": True,
		"groups": {
			"approval_status": "Approval",
			"deal_status": "Status",
			"agent": "Agent",
		},
		"users": ("agent",),
		"sums": {
			"amount": ("Agent share", "rupees"),
			"price": ("Agreement value", "rupees"),
		},
		"lead_field": "lead",
		"columns": (
			("deal_date", "Deal date"),
			("lead", "Lead"),
			("agent", "Agent"),
			("percent", "Share percent"),
			("amount", "Agent share"),
			("price", "Agreement value"),
			("deal_status", "Status"),
			("approval_status", "Approval"),
		),
	},
	"Commission Payout": {
		"date_field": "booking_date",
		"date_type": "Date",
		"date_label": "Booking date",
		"scope_field": "owner",
		"base_filters": {},
		"groups": {"status": "Status", "partner_firm": "Partner firm", "project": "Project"},
		"users": (),
		"sums": {
			"commission_due": ("Commission due", "rupees"),
			"agreement_value": ("Agreement value", "rupees"),
		},
		"lead_field": "deal",
		"columns": (
			("booking_date", "Booking date"),
			("deal", "Deal"),
			("partner_firm", "Partner firm"),
			("status", "Status"),
			("commission_due", "Commission due"),
		),
	},
	"Listing": {
		"date_field": "creation",
		"date_type": "Datetime",
		"date_label": "Created",
		"scope_field": "owner",
		"base_filters": {"archived": 0},
		"groups": {"listing_type": "Type"},
		"users": (),
		"sums": {"asking_price": ("Asking price", "rupees")},
		"lead_field": "name",
		"columns": (
			("title", "Listing"),
			("listing_type", "Type"),
			("asking_price", "Asking price"),
			("creation", "Created"),
		),
	},
	"Mandate": {
		"date_field": "start_date",
		"date_type": "Date",
		"date_label": "Start",
		"scope_field": "owner",
		"base_filters": {"archived": 0},
		"groups": {"status": "Status", "mandate_type": "Type"},
		"users": (),
		"sums": {},
		"lead_field": "lead",
		"columns": (
			("start_date", "Start"),
			("lead", "Lead"),
			("mandate_type", "Type"),
			("status", "Status"),
			("term_months", "Months"),
		),
	},
}
