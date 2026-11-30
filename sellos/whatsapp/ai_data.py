"""What an AI step may know about a company, and which questions it may not answer without data (SOS-WA-3).

This is the real estate vocabulary of the AI step, kept apart from the flow engine (`sellos.whatsapp.flows`),
which names no market, price or law. Both tables are plain data:

* `RECORD_FIELDS`: the company records a step may name, and the only fields of each it may pass to a model. A new
  field is added here on purpose, never by default. No owner, phone, mandate or note field is listed.
* `TOPICS`: the questions the step never answers from its own head. `asks` finds the topic in the person's message;
  `answered_by` finds, among the names of the data the step was given, the data that lets it answer. A topic with no
  `answered_by` (legal advice) is never answered: the person gets the fixed safe reply and a human takes over.
"""

import re

RECORD_FIELDS = {
	"Project": (
		"project_name",
		"rera_number",
		"project_status",
		"city",
		"locality",
		"possession_date",
	),
	"Unit": ("project", "unit_number", "configuration", "carpet_area", "floor", "parking", "status"),
	"Price List": ("project", "title", "effective_from", "base_rate", "floor_rise_rate"),
}

TOPICS = {
	"price": {
		"asks": re.compile(
			r"\b(price|prices|pricing|cost|costs|rate|rates|how much|quote|emi|discount|offers?|psf|per sq\w*|"
			r"payment plan|charges)\b",
			re.I,
		),
		"answered_by": re.compile(r"(price|rate|cost|asking)", re.I),
	},
	"availability": {
		"asks": re.compile(
			r"\b(availab\w*|in stock|vacan\w*|sold out|inventory|ready to move|still open)\b", re.I
		),
		"answered_by": re.compile(r"(availab|^Unit:.*\.status$)", re.I),
	},
	"RERA": {
		"asks": re.compile(r"\brera\b|\bregistration (number|no)\b", re.I),
		"answered_by": re.compile(r"rera_number$", re.I),
	},
	"legal": {
		"asks": re.compile(
			r"\b(legal\w*|lawyer|advocate|attorney|court|litigation|dispute|title (deed|clear\w*)|sale deed|"
			r"agreement|stamp duty|contract|tax|gst|encumbrance|fema|repatriat\w*)\b",
			re.I,
		),
		"answered_by": None,
	},
}
