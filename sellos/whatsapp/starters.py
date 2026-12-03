"""The starter workflows (SOS-WA-8): the ten SellOS bots, offered in the builder to copy and change.

A starter is not a second copy of a bot. It is one or more of the bot files of SOS-P6-16 and SOS-P6-17
(`sellos/whatsapp/bots/flows/*.json`), read through `bots.loader`, so the data a company copies is the data
the engine runs. A starter is never a Flow of the company: it cannot be edited, switched on or run for a
company. "Use this starter" makes the company's own Flow, with one Draft version, for each file of the
starter. A Draft never runs, so nothing starts answering customers until the company publishes its copy.

The files carry no company name, project, price or number (a test greps them). A company fills in its own.
"""

import frappe
from frappe import _

from sellos.access.registry import sellos_api
from sellos.access.roles import COMPANY_ADMIN, SALES_MANAGER
from sellos.whatsapp import settings
from sellos.whatsapp.bots import loader
from sellos.whatsapp.flows import validation, versions

FLOW, TEMPLATE = "Flow", "WhatsApp Template"
NOTE = "SOS-WA-8"

# docs/whatsapp/README.md, "The ten launch flows". `files` are the bot files the starter is made of: the main
# flow first, then the small flows it works with (the Preferences word, the nurture replies). `description` is
# what the gallery tells a Company Admin, in plain words.
STARTERS = (
	{
		"key": "welcome-and-consent",
		"number": 1,
		"files": ("01_welcome_and_consent.json", "01b_preferences.json"),
		"description": (
			"Greets a new WhatsApp enquiry, asks for their agreement to be contacted, and asks whether they "
			"want to buy, invest, rent, sell or partner with you. Then it hands them on. A second small "
			"flow lets a person write Preferences to set their language and how often you write."
		),
	},
	{
		"key": "lead-qualification",
		"number": 2,
		"files": ("02_lead_qualification.json",),
		"description": (
			"Asks a buyer the requirement questions one at a time, saves the answers on the lead, scores "
			"the lead hot, warm or cold, and makes a task for the advisor with the score and its reason."
		),
	},
	{
		"key": "nri-buyer-intake",
		"number": 3,
		"files": ("03_nri_buyer_intake.json",),
		"description": (
			"The questions a buyer who lives abroad needs: where they live, how they will pay and when to "
			"call. The advisor gets a requirement card and a call slot to confirm."
		),
	},
	{
		"key": "investor-path",
		"number": 4,
		"files": ("04_investor_path.json",),
		"description": (
			"Takes the investment brief (budget, yield wanted, how long they will hold) and makes a task "
			"for the advisor to prepare options. A question about tax or a promised return goes to a person."
		),
	},
	{
		"key": "site-visit-booking",
		"number": 5,
		"files": ("05_site_visit_booking.json",),
		"description": (
			"Offers three visit times, books the site visit, confirms it to the person and sends a "
			"reminder the day before. A person who wants another time goes to the advisor."
		),
	},
	{
		"key": "post-visit-feedback",
		"number": 6,
		"files": ("06_post_visit_feedback.json",),
		"description": (
			"A few hours after a visit is marked done, asks what worried the buyer and what they liked, "
			"and saves it for the advisor."
		),
	},
	{
		"key": "cold-lead-nurture",
		"number": 7,
		"files": ("07_cold_lead_nurture.json", "07b_nurture_revive.json", "07c_nurture_pause.json"),
		"description": (
			"When a lead moves to Nurture it sends a market note, then a new launch note, a little at a "
			"time. Two small flows revive the lead when they ask for options and pause the notes when they "
			"say not now."
		),
	},
	{
		"key": "human-handoff",
		"number": 8,
		"files": ("08_human_handoff.json",),
		"description": (
			"Notices words about an offer, a payment, a complaint or a legal, tax or valuation question "
			"and passes the conversation to a person with one fixed sentence."
		),
	},
	{
		"key": "seller-intake",
		"number": 9,
		"files": ("09_seller_intake.json",),
		"description": (
			"For an owner who wants to sell: asks about the property one question at a time, saves the "
			"answers on the lead and makes a task for the advisor to call."
		),
	},
	{
		"key": "partner-registration",
		"number": 10,
		"files": ("10_partner_registration_and_status.json",),
		"description": (
			"Lets a person who chose to partner with you register as a referrer, send a client's details "
			"and ask how a client is getting on."
		),
	},
)


def _bot(file) -> dict:
	return loader.read(loader.FOLDER / file)


def _starter(key) -> dict:
	for starter in STARTERS:
		if starter["key"] == key:
			return starter
	frappe.throw(_("That starter workflow was not found."), frappe.DoesNotExistError)


def files_covered() -> list[str]:
	"""Every bot file named by a starter, in order."""
	return [file for starter in STARTERS for file in starter["files"]]


def starter_graphs(key) -> list[dict]:
	"""The bots of one starter exactly as the files hold them: [{"file", "name", "description",
	"templates", "graph"}]."""
	return [{"file": file, **_bot(file)} for file in _starter(key)["files"]]


def check_all() -> list[str]:
	"""What is wrong with the starters (empty when all is well): a file that does not exist, a bot file no
	starter offers, or a graph the engine cannot read."""
	out = []
	on_disk = {path.name for path in loader.fixture_files()}
	for file in files_covered():
		if file not in on_disk:
			out.append(f"{file}: the file is missing")
	for file in sorted(on_disk - set(files_covered())):
		out.append(f"{file}: no starter offers this bot")
	out += loader.problems()
	return out


def ensure_loaded() -> int:
	"""The step a new company's provisioning runs (SOS-WA-8). The starters are the app's own files, so the
	company has all ten in its gallery as soon as the app is on its site. This checks them and returns how
	many there are. It writes nothing: no flow, no version and no template is made, so none is live. Safe to
	run again."""
	problems = check_all()
	if problems:
		raise RuntimeError("The starter workflows are not valid: " + "; ".join(problems))
	return len(STARTERS)


def _row(starter) -> dict:
	bots = starter_graphs(starter["key"])
	return {
		"key": starter["key"],
		"number": starter["number"],
		"name": bots[0]["name"],
		"description": starter["description"],
		"flows": [bot["name"] for bot in bots],
		"steps": sum(len(bot["graph"]["steps"]) for bot in bots),
	}


def list_starters() -> list[dict]:
	return [_row(starter) for starter in STARTERS]


def _free_name(name) -> str:
	"""The bot's name, or "<name> (2)", "(3)" when the company already has a flow by that name."""
	taken = set(frappe.get_all(FLOW, filters={"archived": 0}, pluck="flow_name"))
	if name not in taken:
		return name
	n = 2
	while f"{name} ({n})" in taken:
		n += 1
	return f"{name} ({n})"


def use_starter(key) -> dict:
	"""Copy a starter into the company's own flows, each as a Draft the company edits. The starter's files
	are only read. The templates a bot sends are added to the company's templates as Pending approval (an
	existing one is left as it is). Nothing is published and no kill switch is touched."""
	made = []
	for bot in starter_graphs(key):
		for template in bot.get("templates") or []:
			if not frappe.db.exists(TEMPLATE, template["name"]):
				settings.save_whatsapp_template(template["name"], template["body"], status="Pending")
		flow = versions.create_flow(_free_name(bot["name"]), bot["description"])
		draft = versions.save_draft(flow["name"], bot["graph"], note=f"{NOTE}: copy of the starter")
		made.append(
			{
				"flow": flow["name"],
				"flow_name": flow["flow_name"],
				"version": draft["name"],
				"validation": validation.validate(bot["graph"]),
			}
		)
	return {"starter": key, "flow": made[0]["flow"], "flows": made}


@sellos_api(COMPANY_ADMIN, SALES_MANAGER)
def list_starter_workflows():
	"""The ten starter workflows with a plain description of each (SOS-WA-8). Read only."""
	return list_starters()


@sellos_api(COMPANY_ADMIN)
def use_starter_workflow(starter):
	"""Copy a starter into the company's own flows as Drafts (SOS-WA-8)."""
	return use_starter(starter)
