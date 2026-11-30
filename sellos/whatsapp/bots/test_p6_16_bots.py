"""SOS-P6-16: WhatsApp flows, group one (welcome and consent, lead qualification, NRI buyer, investor, site visit).

Each bot is a Flow with a Published version made from its file in `sellos/whatsapp/bots/flows`. The tests talk to
the flows through the signed webhook of the fake WhatsApp provider of SOS-P6-11, with a fake model where a flow
uses one, so nothing calls Meta or a language model. Phone numbers come from `sellos.tests.phones`."""

import json
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime

from sellos.tests import phones
from sellos.whatsapp import conversations
from sellos.whatsapp.bots import loader
from sellos.whatsapp.flows import rules, steps, triggers
from sellos.whatsapp.flows.test_wa_1_flow_engine import FlowCase

NAMES = {
	"welcome": "Welcome and consent",
	"preferences": "Preferences",
	"qualify": "Lead qualification and routing",
	"nri": "NRI buyer intake",
	"investor": "Investor path",
	"visit": "Site visit booking and reminders",
	# Group two (SOS-P6-17)
	"feedback": "Post visit feedback",
	"nurture": "Cold lead nurture and reactivation",
	"revive": "Nurture revive",
	"pause": "Nurture pause",
	"handoff": "Human handoff",
	"seller": "Seller intake",
	"partner": "Partner and referrer registration and status",
}
# The small flows of SOS-P6-17 that only answer a keyword in silence or send a timed note: they do not hold a
# conversation, so a person has nothing to be handed over from.
NO_HANDOVER = {"Nurture pause", "Nurture revive", "Cold lead nurture and reactivation"}


class BotCase(FlowCase):
	seed = 8000

	def setUp(self):
		super().setUp()
		# A scripted conversation answers in milliseconds: the per minute limit (SOS-WA-2) is lifted here and is
		# tested in test_wa_2_flow_rules.
		patcher = patch.object(
			rules, "limits", lambda: {**rules.DEFAULT_LIMITS, "per_minute": 1000, "per_day": 1000}
		)
		patcher.start()
		self.addCleanup(patcher.stop)
		self.installed = loader.install()

	def person(self):
		"""A new number no other test uses."""
		BotCase.seed += 1
		self.number = phones.in_mobile(BotCase.seed)
		return self.number

	def say(self, text, **extra):
		return self.stranger_says(text, self.number, **extra)

	def tap(self, reply_id, title, kind="button"):
		return self.say(title, reply_id=reply_id, reply_kind=kind)

	def flow(self, key):
		return frappe.db.get_value("Flow", {"flow_name": NAMES[key]})

	def run_of_flow(self, key, lead):
		rows = frappe.get_all("Flow Run", filters={"flow": self.flow(key), "lead": lead}, pluck="name")
		self.assertEqual(len(rows), 1, f"{key}: {rows}")
		run = frappe.get_doc("Flow Run", rows[0])
		run.answers = frappe.parse_json(run.answers) if run.answers else {}
		return run

	def state(self, lead):
		return frappe.db.get_value(conversations.CONVERSATION, {"lead": lead}, "state")

	def tasks(self, lead):
		return frappe.get_all("Lead Task", filters={"lead": lead}, fields=["title", "notes"])

	def begin(self):
		"""A new person writes Hi and agrees. Returns the lead."""
		self.person()
		lead = self.say("Hi")
		return self.tap("consent_yes", "I agree") or lead


class TestFixtures(BotCase):
	"""SOS-P6-16: every bot is a Published flow made from a file, with no bot code outside the engine."""

	def test_each_file_is_a_valid_graph_and_a_published_flow(self):
		self.assertEqual(loader.problems(), [])
		bots = loader.read_all()
		self.assertEqual({b["name"] for b in bots}, set(NAMES.values()))
		for bot in bots:
			flow = frappe.db.get_value(
				"Flow", {"flow_name": bot["name"]}, ["name", "status", "published_version"], as_dict=True
			)
			self.assertEqual(flow.status, "Published", bot["name"])
			stored = frappe.parse_json(frappe.db.get_value("Flow Version", flow.published_version, "graph"))
			self.assertEqual(stored, bot["graph"], bot["name"])
			self.assertEqual(
				frappe.db.get_value("Flow Version", flow.published_version, "status"), "Published"
			)

	def test_installing_again_changes_nothing_and_a_changed_file_is_a_new_published_version(self):
		again = loader.install()
		self.assertFalse(any(row["changed"] for row in again), again)
		self.assertEqual(frappe.db.count("Flow", {"flow_name": NAMES["welcome"]}), 1)
		bots = loader.read_all()
		bots[0]["graph"]["steps"][1]["text"] = "Hello again, and thank you for writing to us."
		original = loader.read_all
		loader.read_all = lambda: bots
		self.addCleanup(setattr, loader, "read_all", original)
		changed = [row for row in loader.install() if row["changed"]]
		self.assertEqual([row["name"] for row in changed], [bots[0]["name"]])
		versions = frappe.get_all(
			"Flow Version",
			filters={"flow": changed[0]["flow"]},
			fields=["status", "number"],
			order_by="number",
		)
		self.assertEqual([v.status for v in versions], ["Retired", "Published"])

	def test_the_bots_are_data_with_no_code_and_no_brand(self):
		folder = Path(loader.__file__).parent
		self.assertEqual(
			sorted(p.name for p in folder.glob("*.py") if not p.name.startswith("test_")),
			["__init__.py", "loader.py"],
		)
		for path in loader.fixture_files():
			text = path.read_text(encoding="utf-8").lower()
			for word in ("frappe", "pandya", "guaranteed"):
				self.assertNotIn(word, text, path.name)
			for step in json.loads(text)["graph"]["steps"]:
				self.assertIn(step["type"], steps.STEP_TYPES)

	def test_every_bot_can_hand_over_to_a_person(self):
		for bot in loader.read_all():
			if bot["name"] in NO_HANDOVER:
				continue
			stops = [
				s
				for s in bot["graph"]["steps"]
				if s["type"] == "handoff" or s.get("on_no_answer") == "handoff"
			]
			self.assertTrue(stops, bot["name"])

	def test_the_triggers_are_the_ones_the_designs_name(self):
		kinds = {b["name"]: b["graph"]["steps"][0] for b in loader.read_all()}
		self.assertEqual(kinds[NAMES["welcome"]]["kind"], "new_lead")
		self.assertEqual(kinds[NAMES["welcome"]]["sources"], ["WhatsApp"])
		self.assertEqual(kinds[NAMES["preferences"]]["keywords"], ["preferences"])
		self.assertIn("choice_buy", kinds[NAMES["qualify"]]["reply_ids"])
		self.assertIn("res_abroad", kinds[NAMES["nri"]]["reply_ids"])
		self.assertIn("choice_invest", kinds[NAMES["investor"]]["reply_ids"])
		self.assertIn("visit_yes", kinds[NAMES["visit"]]["reply_ids"])


class TestWelcomeAndConsent(BotCase):
	"""SOS-P6-16: flow 1, welcome and consent (B01, X01, X02), with the scripted conversations of its design."""

	def test_a_new_number_gets_the_greeting_the_consent_question_and_the_choices(self):
		self.person()
		lead = self.say("Hi")
		said = self.said(lead)
		self.assertIn("Hello, and thank you", said[0])
		self.assertIn("May we message you on WhatsApp", said[1])
		self.assertEqual(frappe.db.get_value("Lead", lead, "source"), "WhatsApp")
		self.assertEqual(frappe.db.get_value("Lead", lead, "consent_status"), "Unknown")
		self.tap("consent_yes", "I agree")
		self.assertEqual(frappe.db.get_value("Lead", lead, "consent_status"), "Consented")
		self.assertTrue(frappe.db.exists("Consent Record", {"lead": lead}))
		self.assertEqual(self.said(lead)[-1], "What would you like help with?")
		run = self.run_of_flow("welcome", lead)
		self.assertEqual((run.state, run.current_step), ("Waiting", "choice"))
		self.assertEqual(run.answers["consent"], "I agree")

	def test_not_now_is_recorded_as_a_warning_and_the_choices_still_come(self):
		self.person()
		lead = self.say("Hi")
		self.tap("consent_no", "Not now")
		self.assertEqual(frappe.db.get_value("Lead", lead, "consent_status"), "Unknown")
		self.assertIn("only reply to what you send", " ".join(self.said(lead)))
		self.assertEqual(self.said(lead)[-1], "What would you like help with?")

	def test_buy_starts_the_qualification_flow_and_invest_starts_the_investor_path(self):
		lead = self.begin()
		self.tap("choice_buy", "Buy a home", "list")
		self.assertEqual(self.run_of_flow("welcome", lead).state, "Completed")
		self.assertEqual(self.run_of_flow("qualify", lead).current_step, "residence")
		self.assertEqual(self.said(lead)[-1], "Do you live in India?")
		other = self.begin()
		self.tap("choice_invest", "Invest", "list")
		self.assertEqual(self.run_of_flow("investor", other).state, "Waiting")
		self.assertIn("most you would invest", self.said(other)[-1])

	def test_a_typed_choice_works_like_a_tap(self):
		lead = self.begin()
		self.say("Buy a home")
		self.assertEqual(self.run_of_flow("qualify", lead).current_step, "residence")

	def test_sell_rent_partner_and_something_else_go_to_a_person(self):
		for reply_id, title in (("choice_rent", "Rent a home"), ("choice_other", "Something else")):
			lead = self.begin()
			self.tap(reply_id, title, "list")
			self.assertEqual(self.state(lead), "With a human", title)
			self.assertEqual(self.run_of_flow("welcome", lead).state, "Handed off")

	def test_a_person_can_ask_for_a_person_by_tap_or_by_words(self):
		self.person()
		lead = self.say("Hi")
		self.tap("consent_human", "Talk to a person")
		self.assertEqual(self.state(lead), "With a human")
		self.person()
		lead = self.say("Hi")
		self.say("Can I talk to a person please")
		self.assertEqual(self.state(lead), "With a human")
		self.assertIn("A person from our team will reply", self.said(lead)[-1])

	def test_two_answers_the_flow_cannot_use_offer_a_person_instead_of_a_third_try(self):
		self.person()
		lead = self.say("Hi")
		self.say("hmm")
		self.assertEqual(self.state(lead), "Open")
		self.say("what?")
		self.assertEqual(self.state(lead), "With a human")
		self.assertEqual(self.run_of_flow("welcome", lead).state, "Handed off")

	def test_stop_in_the_middle_ends_the_run_with_one_confirmation_a_task_and_an_opt_out(self):
		lead = self.begin()
		self.say("STOP")
		self.assertEqual(frappe.db.get_value("Lead", lead, "consent_status"), "Opted out")
		self.assertEqual(self.run_of_flow("welcome", lead).state, "Cancelled")
		self.assertEqual(sum("We have stopped our messages" in m for m in self.said(lead)), 1)
		self.assertTrue(any("STOP on WhatsApp" in t.title for t in self.tasks(lead)))

	def test_preferences_are_saved_on_the_lead(self):
		self.person()
		lead = self.say("Hi")
		triggers.cancel_runs(lead, "The test closes the welcome questions.")
		self.say("Preferences")
		for reply_id, title, kind in (
			("lang_hi", "Hindi", "list"),
			("call_evening", "Evening", "button"),
			("often_monthly", "Monthly", "button"),
		):
			self.tap(reply_id, title, kind)
		self.assertEqual(self.run_of_flow("preferences", lead).state, "Completed")
		self.assertIn(
			"language Hindi, calls in the Evening, messages Monthly",
			frappe.db.get_value("Lead", lead, "notes"),
		)

	def test_preferences_can_hand_over_to_a_person(self):
		self.person()
		lead = self.say("Hi")
		triggers.cancel_runs(lead, "The test closes the welcome questions.")
		self.say("Preferences")
		self.say("I want to speak to someone")
		self.assertEqual(self.state(lead), "With a human")


class QualifyCase(BotCase):
	def buyer(self):
		lead = self.begin()
		self.tap("choice_buy", "Buy a home", "list")
		self.tap("res_india", "In India")
		return lead

	def answer(self, *replies):
		for reply in replies:
			if isinstance(reply, str):
				self.say(reply)
			else:
				self.tap(*reply)

	TAIL = (("fund_loan", "Home loan", "list"), ("dec_me", "Just me"))
	FULL = (
		("purpose_end", "End use", "list"),
		"9000000",
		("cfg_2bhk", "2 BHK", "list"),
		"Andheri",
		("tl_3", "Within 3 months", "list"),
		("pos_ready", "Ready"),
	)


class TestLeadQualification(QualifyCase):
	"""SOS-P6-16: flow 2, lead qualification and routing (B02, B03, B04)."""

	def test_a_buyer_who_answers_everything_is_saved_on_the_lead_scored_hot_and_given_an_advisor_task(self):
		lead = self.buyer()
		self.answer(*self.FULL, *self.TAIL)
		values = frappe.db.get_value(
			"Lead",
			lead,
			[
				"purpose",
				"budget_to",
				"configuration",
				"preferred_localities",
				"timeline",
				"possession",
				"stage",
				"notes",
			],
			as_dict=True,
		)
		self.assertEqual(
			(
				values.purpose,
				values.budget_to,
				values.configuration,
				values.preferred_localities,
				values.timeline,
				values.possession,
			),
			("End use", 9000000, "2 BHK", "Andheri", "Within 3 months", "Ready"),
		)
		self.assertEqual(values.stage, "Qualified")
		self.assertIn("WhatsApp qualification: HOT", values.notes)
		self.assertIn("Home loan", values.notes)
		task = next(t for t in self.tasks(lead) if t.title.startswith("Hot buyer"))
		self.assertIn("Consent: Consented.", task.notes)
		self.assertIn("An advisor will call you shortly", self.said(lead)[-2])
		self.assertEqual(self.said(lead)[-1], "Would you like to book a site visit?")
		self.assertEqual(self.run_of_flow("qualify", lead).state, "Waiting")

	def test_a_warm_buyer_gets_a_task_for_the_next_working_day(self):
		lead = self.buyer()
		self.answer(*self.FULL[:4], ("tl_6", "3 to 6 months", "list"), *self.FULL[5:], *self.TAIL)
		self.assertIn("WhatsApp qualification: WARM", frappe.db.get_value("Lead", lead, "notes"))
		self.assertTrue(any(t.title.startswith("Warm buyer") for t in self.tasks(lead)))
		self.assertIn("within one working day", self.said(lead)[-2])

	def test_a_buyer_with_no_firm_timeline_or_funding_is_cold_and_goes_to_nurture(self):
		lead = self.buyer()
		self.answer(
			*self.FULL[:4],
			("tl_over", "Over 6 months", "list"),
			*self.FULL[5:],
			("fund_unsure", "Not sure yet", "list"),
			("dec_family", "With family"),
		)
		self.assertEqual(frappe.db.get_value("Lead", lead, "stage"), "Nurture")
		self.assertIn("COLD", frappe.db.get_value("Lead", lead, "notes"))
		self.assertTrue(any(t.title.startswith("Cold buyer") for t in self.tasks(lead)))
		self.assertEqual(self.run_of_flow("qualify", lead).state, "Completed")

	def test_a_question_the_lead_already_answers_is_not_asked(self):
		lead = self.begin()
		frappe.db.set_value("Lead", lead, {"budget_to": 8000000, "timeline": "Immediate"})
		self.tap("choice_buy", "Buy a home", "list")
		self.tap("res_india", "In India")
		self.answer(("purpose_end", "End use", "list"))
		asked = " ".join(self.said(lead))
		self.assertNotIn("top budget", asked)
		self.assertIn("How many bedrooms", asked)
		self.answer(("cfg_2bhk", "2 BHK", "list"), "Andheri")
		self.assertNotIn("When do you want to move", " ".join(self.said(lead)))
		self.assertIn("ready home", self.said(lead)[-1])

	def test_a_number_that_is_not_a_budget_is_asked_again_and_a_third_miss_goes_to_a_person(self):
		lead = self.buyer()
		self.answer(("purpose_end", "End use", "list"), "lots")
		self.assertIn("top budget", self.said(lead)[-1])
		self.assertEqual(self.state(lead), "Open")
		self.say("many")
		self.assertEqual(self.state(lead), "With a human")
		self.assertFalse(frappe.db.get_value("Lead", lead, "budget_to"))

	def test_a_buyer_who_wants_a_person_at_the_third_question_gets_one_and_no_more_questions(self):
		lead = self.buyer()
		self.answer(("purpose_end", "End use", "list"), "9000000", "I want to talk to a human")
		self.assertEqual(self.state(lead), "With a human")
		self.assertEqual(self.run_of_flow("qualify", lead).state, "Handed off")
		self.assertNotIn("Which area", " ".join(self.said(lead)))
		self.assertEqual(frappe.db.get_value("Lead", lead, "budget_to"), 9000000)

	def test_a_buyer_who_says_investment_goes_to_the_investor_path(self):
		lead = self.buyer()
		self.answer(("purpose_invest", "Investment", "list"))
		self.assertEqual(frappe.db.get_value("Lead", lead, "purpose"), "Investment")
		self.assertEqual(self.run_of_flow("investor", lead).state, "Waiting")

	def test_a_buyer_who_lives_abroad_goes_to_the_nri_flow(self):
		lead = self.begin()
		self.tap("choice_buy", "Buy a home", "list")
		self.tap("res_abroad", "Outside India")
		self.assertEqual(self.run_of_flow("qualify", lead).state, "Completed")
		self.assertEqual(self.run_of_flow("nri", lead).current_step, "country")

	def test_the_consent_warning_goes_to_the_advisor_and_never_stops_the_task(self):
		self.person()
		lead = self.say("Hi")
		self.tap("consent_no", "Not now")
		self.tap("choice_buy", "Buy a home", "list")
		self.tap("res_india", "In India")
		self.answer(*self.FULL, *self.TAIL)
		task = next(t for t in self.tasks(lead) if t.title.startswith("Hot buyer"))
		self.assertIn("Consent: Unknown.", task.notes)
		self.assertEqual(self.run_of_flow("qualify", lead).state, "Waiting")


class TestNriBuyer(QualifyCase):
	"""SOS-P6-16: flow 3, NRI buyer intake (N01, N02)."""

	def nri(self, budget="30000000"):
		lead = self.begin()
		self.tap("choice_buy", "Buy a home", "list")
		self.tap("res_abroad", "Outside India")
		self.answer(
			"United Arab Emirates",
			("tz_gulf", "Gulf (UAE, Oman, Qatar)", "list"),
			("hrs_evening", "My evening"),
			budget,
			"150000 USD",
			("nri_nre", "NRE account", "list"),
			("nri_end", "End use", "list"),
			("nc_2bhk", "2 BHK", "list"),
			("nt_3", "Within 3 months", "list"),
			"No",
		)
		return lead

	def test_an_nri_answers_everything_and_gets_the_card_on_the_lead_and_a_slot_in_their_time(self):
		lead = self.nri()
		values = frappe.db.get_value(
			"Lead", lead, ["budget_to", "purpose", "configuration", "timeline", "notes"], as_dict=True
		)
		self.assertEqual(
			(values.budget_to, values.purpose, values.configuration, values.timeline),
			(30000000, "End use", "2 BHK", "Within 3 months"),
		)
		self.assertIn(
			"NRI buyer. Country: United Arab Emirates. Time zone: Gulf (UAE, Oman, Qatar). Best time: My evening",
			values.notes,
		)
		self.assertIn("150000 USD", values.notes)
		self.assertIn("When can an advisor call you? These are in your time.", self.said(lead)[-1])
		self.answer(("sl_wd_pm", "Weekday evening", "list"))
		task = next(t for t in self.tasks(lead) if t.title.startswith("NRI call"))
		self.assertIn("Weekday evening (Gulf (UAE, Oman, Qatar))", task.title)
		self.assertIn("Consent: Consented.", task.notes)
		self.assertIn("confirm a time in your time zone (Gulf (UAE, Oman, Qatar))", " ".join(self.said(lead)))

	def test_a_very_large_budget_makes_a_priority_task(self):
		lead = self.nri(budget="90000000")
		self.assertTrue(any(t.title.startswith("Priority: large NRI") for t in self.tasks(lead)))
		lead = self.nri(budget="30000000")
		self.assertFalse(any(t.title.startswith("Priority") for t in self.tasks(lead)))

	def test_a_tax_question_is_not_answered_and_goes_to_the_advisor_with_the_reason(self):
		lead = self.nri()
		self.answer(("sl_we_am", "Weekend morning", "list"), "What is the tax on selling my flat?")
		self.assertIn("I cannot give tax, legal or valuation advice", self.said(lead)[-1])
		self.assertEqual(self.state(lead), "With a human")
		self.assertEqual(self.run_of_flow("nri", lead).state, "Handed off")

	def test_no_further_question_ends_the_flow(self):
		lead = self.nri()
		self.answer(("sl_wd_am", "Weekday morning", "list"), "no")
		self.assertEqual(self.run_of_flow("nri", lead).state, "Completed")
		self.assertEqual(self.state(lead), "Open")

	def test_an_nri_can_ask_for_a_person_at_any_question(self):
		lead = self.begin()
		self.tap("choice_buy", "Buy a home", "list")
		self.tap("res_abroad", "Outside India")
		self.say("speak to someone")
		self.assertEqual(self.state(lead), "With a human")


class TestInvestorPath(QualifyCase):
	"""SOS-P6-16: flow 4, the investor path (B24)."""

	BRIEF = (
		"20000000",
		"6",
		("hz_5", "3 to 5 years", "list"),
		("lq_wait", "No, I can wait"),
		("ty_apartment", "Apartment", "list"),
		("ph_new", "New launch"),
	)

	def investor(self):
		lead = self.begin()
		self.tap("choice_invest", "Invest", "list")
		self.answer(*self.BRIEF)
		return lead

	def test_the_brief_is_saved_and_the_advisor_gets_a_task_to_prepare_the_options(self):
		lead = self.investor()
		values = frappe.db.get_value(
			"Lead", lead, ["purpose", "budget_to", "property_type", "notes"], as_dict=True
		)
		self.assertEqual(
			(values.purpose, values.budget_to, values.property_type), ("Investment", 20000000, "Apartment")
		)
		self.assertIn(
			"Yield wanted: 6 percent a year. Horizon: 3 to 5 years. Needs money back: No, I can wait. Wants: New launch.",
			values.notes,
		)
		task = next(t for t in self.tasks(lead) if t.title.startswith("Prepare an investor shortlist"))
		self.assertIn("Promise no return", task.notes)
		self.assertIn("Consent: Consented.", task.notes)
		said = " ".join(self.said(lead))
		self.assertIn("price, the date of that price and the assumptions", said)
		self.assertFalse(any(w in said.lower() for w in ("guaranteed", "assured")))

	def test_a_question_about_doubling_gets_no_promise_and_a_person(self):
		lead = self.investor()
		self.answer(("inv_ask", "Ask a question"), "Will this double in five years?")
		self.assertIn("I cannot promise any return", self.said(lead)[-1])
		self.assertEqual(self.state(lead), "With a human")

	def test_a_tax_question_goes_to_a_person_with_the_reason(self):
		lead = self.investor()
		self.answer(("inv_ask", "Ask a question"), "What is the capital gain tax when I sell?")
		self.assertIn("I cannot give tax, legal or valuation advice", self.said(lead)[-1])
		self.assertEqual(self.run_of_flow("investor", lead).state, "Handed off")

	def test_a_large_ticket_makes_a_priority_task(self):
		lead = self.begin()
		self.tap("choice_invest", "Invest", "list")
		self.answer("90000000", *self.BRIEF[1:])
		self.assertTrue(any(t.title.startswith("Priority: large investor") for t in self.tasks(lead)))

	def test_an_investor_can_ask_for_a_call_or_a_visit(self):
		lead = self.investor()
		self.answer(("inv_call", "Talk to an advisor"))
		self.assertTrue(any(t.title == "Investor wants a call" for t in self.tasks(lead)))
		self.assertEqual(self.run_of_flow("investor", lead).state, "Completed")
		other = self.investor()
		self.answer(("visit_yes", "Book a visit"))
		self.assertEqual(self.run_of_flow("visit", other).current_step, "project")

	def test_an_investor_can_ask_for_a_person(self):
		lead = self.begin()
		self.tap("choice_invest", "Invest", "list")
		self.say("talk to a person")
		self.assertEqual(self.state(lead), "With a human")


class TestSiteVisit(QualifyCase):
	"""SOS-P6-16: flow 5, site visit booking and reminders (B13, B14)."""

	def booking(self, slot=("vs_1", "Tomorrow, 11 am", "list")):
		lead = self.begin()
		self.tap("choice_invest", "Invest", "list")
		self.answer(*TestInvestorPath.BRIEF, ("visit_yes", "Book a visit"), "Skyline Heights", slot)
		return lead

	def visits(self, lead):
		return frappe.get_all(
			"Site Visit", filters={"lead": lead}, fields=["project_name", "visit_datetime", "status"]
		)

	def test_a_buyer_books_a_slot_and_gets_a_visit_a_task_and_the_confirmation(self):
		lead = self.booking()
		(visit,) = self.visits(lead)
		self.assertEqual(visit.project_name, "Skyline Heights")
		self.assertEqual(str(visit.visit_datetime.date()), str(add_to_date(now_datetime(), days=1).date()))
		self.assertEqual(visit.visit_datetime.strftime("%H:%M"), "11:00")
		self.assertEqual(frappe.db.get_value("Lead", lead, "stage"), "Site visit booked")
		task = next(t for t in self.tasks(lead) if t.title.startswith("Site visit booked on WhatsApp"))
		self.assertIn("Skyline Heights, Tomorrow, 11 am", task.title)
		self.assertIn("Consent: Consented.", task.notes)
		self.assertIn("Your visit to Skyline Heights is booked for Tomorrow, 11 am", self.said(lead)[-1])
		self.assertEqual(self.run_of_flow("visit", lead).state, "Completed")

	def test_the_visit_after_qualification_starts_from_the_offer(self):
		lead = self.buyer()
		self.answer(*self.FULL, *self.TAIL, ("visit_yes", "Book a visit"))
		self.assertEqual(self.run_of_flow("qualify", lead).state, "Completed")
		self.assertEqual(self.run_of_flow("visit", lead).current_step, "project")

	def remind(self, lead, days):
		run = self.run_of_flow("visit", lead)
		self.assertEqual(
			(run.state, run.wait_kind, run.current_step),
			("Waiting", "time", "wait_1" if days == 1 else "wait_2"),
		)
		self.assertEqual(triggers.resume_due(add_to_date(now_datetime(), days=days, minutes=1)), [run.name])

	def test_the_reminder_comes_the_day_before_and_confirm_is_recorded_as_a_task(self):
		lead = self.booking(("vs_2", "In two days, 11 am", "list"))
		self.remind(lead, 1)
		self.assertIn("your visit to Skyline Heights is tomorrow", self.said(lead)[-1])
		self.answer(("rem_confirm", "Confirm"))
		self.assertTrue(any(t.title.startswith("Visit confirmed by the buyer") for t in self.tasks(lead)))
		self.assertEqual(self.run_of_flow("visit", lead).state, "Completed")

	def test_a_cancel_makes_a_task_and_offers_one_new_time_without_pressure(self):
		lead = self.booking(("vs_3", "In three days, 11 am", "list"))
		self.remind(lead, 2)
		self.answer(("rem_cancel", "Cancel"))
		self.assertTrue(any(t.title.startswith("Buyer cancelled the visit") for t in self.tasks(lead)))
		self.assertIn("pick one other time", self.said(lead)[-1])
		self.answer(("again_no", "Not now"))
		self.assertIn("No problem", self.said(lead)[-1])
		self.assertEqual(self.run_of_flow("visit", lead).state, "Completed")

	def test_a_cancel_then_a_new_time_books_another_visit(self):
		lead = self.booking(("vs_2", "In two days, 11 am", "list"))
		self.remind(lead, 1)
		self.answer(
			("rem_cancel", "Cancel"), ("again_yes", "Pick another time"), ("vs_1", "Tomorrow, 11 am", "list")
		)
		self.assertEqual(len(self.visits(lead)), 2)

	def test_a_reschedule_goes_to_the_advisor(self):
		lead = self.booking(("vs_2", "In two days, 11 am", "list"))
		self.remind(lead, 1)
		self.answer(("rem_resched", "Reschedule"))
		self.assertEqual(self.state(lead), "With a human")
		self.assertTrue(any(t.title.startswith("Buyer wants to move the visit") for t in self.tasks(lead)))

	def test_another_time_goes_to_the_advisor_and_no_visit_is_made(self):
		lead = self.booking(("vs_other", "Another time", "list"))
		self.assertEqual(self.state(lead), "With a human")
		self.assertEqual(self.visits(lead), [])

	def test_a_reminder_after_the_window_closed_is_the_approved_template(self):
		from sellos.whatsapp import settings

		self.template("visit_reminder", body="Hello {{1}}, a reminder: your visit to {{2}} is tomorrow.")
		settings.save_whatsapp_template(
			"visit_reminder", "Hello {{1}}, a reminder: your visit to {{2}} is tomorrow.", status="Approved"
		)
		lead = self.booking(("vs_2", "In two days, 11 am", "list"))
		then = add_to_date(now_datetime(), days=-3)
		frappe.db.set_value("WhatsApp Message", {"lead": lead, "direction": "Inbound"}, "sent_on", then)
		frappe.db.set_value(
			conversations.CONVERSATION, conversations.conversation_for(lead), "last_inbound_on", then
		)
		self.remind(lead, 1)
		last = self.thread(lead)[-1]
		self.assertEqual((last.direction, last.kind), ("Outbound", "Template"))
		self.assertIn("a reminder: your visit to Skyline Heights is tomorrow", last.body)

	def test_a_buyer_who_sent_stop_gets_no_reminder_and_the_advisor_has_the_task(self):
		lead = self.booking(("vs_2", "In two days, 11 am", "list"))
		self.say("STOP")
		self.assertEqual(self.run_of_flow("visit", lead).state, "Cancelled")
		before = len(self.said(lead))
		self.assertEqual(triggers.resume_due(add_to_date(now_datetime(), days=1, minutes=1)), [])
		self.assertEqual(len(self.said(lead)), before)
		self.assertTrue(any("STOP on WhatsApp" in t.title for t in self.tasks(lead)))

	def test_a_buyer_can_ask_for_a_person_when_asked_for_the_project(self):
		lead = self.begin()
		self.tap("choice_invest", "Invest", "list")
		self.answer(*TestInvestorPath.BRIEF, ("visit_yes", "Book a visit"), "I want to talk to someone")
		self.assertEqual(self.state(lead), "With a human")
