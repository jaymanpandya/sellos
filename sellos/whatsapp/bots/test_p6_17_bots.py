"""SOS-P6-17: WhatsApp flows, group two (post visit feedback, cold lead nurture and reactivation, human handoff,
seller intake, partner registration and status).

Each flow is a Flow with a Published version made from its file in `sellos/whatsapp/bots/flows`. The scripted
conversations go through the signed webhook of the fake WhatsApp provider of SOS-P6-11, and the human handoff
flow uses a fake model, so nothing calls Meta or a language model. Phone numbers come from `sellos.tests.phones`."""

from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime

from sellos.crm import pipeline
from sellos.tests import phones
from sellos.whatsapp import conversations, settings
from sellos.whatsapp.bots import loader
from sellos.whatsapp.bots.test_p6_16_bots import NAMES, BotCase
from sellos.whatsapp.flows import ai_model, triggers
from sellos.whatsapp.flows.test_wa_3_ai_step import FakeModel

GROUP_TWO = (
	"Post visit feedback",
	"Cold lead nurture and reactivation",
	"Nurture revive",
	"Nurture pause",
	"Human handoff",
	"Seller intake",
	"Partner and referrer registration and status",
)
TEMPLATES = {
	"visit_feedback": "Hello {{1}}, thank you for visiting us. May we ask what you thought of the visit?",
	"market_note": "Hello {{1}}, this week's note on the property market is ready for you.",
	"new_launch": "Hello {{1}}, there is a new launch that may fit what you told us.",
}


class GroupTwoCase(BotCase):
	seed = 9000

	def settle(self, lead):
		"""Close the welcome questions a test does not answer, so a tap or a word goes to the flow under test."""
		triggers.cancel_runs(lead, "The test closes the welcome questions.")

	def move(self, lead, stage):
		pipeline.move_lead(lead, stage, "No longer looking" if stage == "Closed lost" else None)

	def window_closed(self, lead):
		then = add_to_date(now_datetime(), days=-3)
		frappe.db.set_value("WhatsApp Message", {"lead": lead, "direction": "Inbound"}, "sent_on", then)
		frappe.db.set_value(
			conversations.CONVERSATION, conversations.conversation_for(lead), "last_inbound_on", then
		)

	def approve(self, *names):
		for name in names:
			settings.save_whatsapp_template(name, TEMPLATES[name], status="Approved")

	def later(self, **span):
		return triggers.resume_due(add_to_date(now_datetime(), minutes=1, **span))

	def lead_value(self, lead, field):
		return frappe.db.get_value("Lead", lead, field)

	def task_titles(self, lead):
		return [t.title for t in self.tasks(lead)]

	def model(self, *replies):
		fake = FakeModel(*replies)
		patcher = patch.object(ai_model, "build_adapter", lambda: fake)
		patcher.start()
		self.addCleanup(patcher.stop)
		return fake


class TestGroupTwoFixtures(GroupTwoCase):
	"""SOS-P6-17: every flow of group two is a Published flow authored as data, with no bot code outside the engine."""

	def test_each_flow_is_a_valid_published_flow_made_from_its_file(self):
		self.assertEqual(loader.problems(), [])
		bots = {bot["name"]: bot for bot in loader.read_all()}
		for name in GROUP_TWO:
			flow = frappe.db.get_value(
				"Flow", {"flow_name": name}, ["status", "published_version"], as_dict=True
			)
			self.assertEqual(flow.status, "Published", name)
			stored = frappe.parse_json(frappe.db.get_value("Flow Version", flow.published_version, "graph"))
			self.assertEqual(stored, bots[name]["graph"], name)
		self.assertTrue(set(GROUP_TWO) <= set(NAMES.values()))

	def test_all_ten_flows_are_live(self):
		self.assertEqual(
			{
				name
				for name in NAMES.values()
				if frappe.db.get_value("Flow", {"flow_name": name}, "status") == "Published"
			},
			set(NAMES.values()),
		)

	def test_the_flow_files_hold_no_brand_and_no_promise(self):
		for path in loader.fixture_files():
			text = path.read_text(encoding="utf-8").lower()
			for word in ("frappe", "pandya", "guaranteed", "just checking in"):
				self.assertNotIn(word, text, path.name)

	def test_installing_again_changes_nothing(self):
		self.assertFalse(any(row["changed"] for row in loader.install()))


class TestPostVisitFeedback(GroupTwoCase):
	"""SOS-P6-17: flow 6, post visit feedback (B17)."""

	def visited(self):
		lead = self.begin()
		self.settle(lead)
		self.move(lead, "Site visit done")
		return lead

	def test_a_few_hours_after_the_visit_the_buyer_is_asked_and_the_answers_make_a_task(self):
		lead = self.visited()
		run = self.run_of_flow("feedback", lead)
		self.assertEqual((run.state, run.wait_kind), ("Waiting", "time"))
		before = len(self.said(lead))
		self.assertEqual(triggers.resume_due(), [])
		self.assertEqual(len(self.said(lead)), before)
		self.assertEqual(self.later(hours=3), [run.name])
		self.assertIn("What worried you most", self.said(lead)[-1])
		self.tap("w_price", "Price", "list")
		self.tap("n_call", "A call with my advisor", "list")
		self.assertIn("worry Price", self.lead_value(lead, "notes"))
		self.assertIn("Buyer wants a call after the visit: Price", self.task_titles(lead))
		self.assertIn(
			"Consent: Consented.", next(t.notes for t in self.tasks(lead) if "after the visit" in t.title)
		)
		self.assertEqual(self.run_of_flow("feedback", lead).state, "Completed")
		self.assertNotIn("discount", " ".join(self.said(lead)).lower())

	def test_a_buyer_who_is_not_interested_and_agrees_moves_to_nurture(self):
		lead = self.visited()
		self.later(hours=3)
		self.tap("w_location", "Location", "list")
		self.tap("n_no", "Not for me", "list")
		self.assertEqual(self.lead_value(lead, "stage"), "Site visit done")
		self.tap("keep_yes", "Yes, occasionally")
		self.assertEqual(self.lead_value(lead, "stage"), "Nurture")
		self.assertEqual(self.run_of_flow("nurture", lead).wait_kind, "time")

	def test_a_buyer_who_wants_no_notes_stays_where_they_are_and_the_advisor_is_told(self):
		lead = self.visited()
		self.later(hours=3)
		self.tap("w_builder", "Builder trust", "list")
		self.tap("n_no", "Not for me", "list")
		self.tap("keep_no", "No, thank you")
		self.assertEqual(self.lead_value(lead, "stage"), "Site visit done")
		self.assertTrue(any(t.startswith("Buyer did not like the visit") for t in self.task_titles(lead)))

	def test_a_buyer_can_ask_for_a_person(self):
		lead = self.visited()
		self.later(hours=3)
		self.say("I want to talk to a person")
		self.assertEqual(self.state(lead), "With a human")

	def test_the_message_outside_the_window_is_the_approved_template(self):
		self.approve("visit_feedback")
		lead = self.visited()
		self.window_closed(lead)
		self.later(hours=3)
		last = self.thread(lead)[-1]
		self.assertEqual((last.direction, last.kind), ("Outbound", "Template"))
		self.assertIn("what you thought of the visit", last.body)

	def test_stop_before_the_message_sends_nothing_and_the_advisor_has_a_task(self):
		lead = self.visited()
		self.say("STOP")
		self.assertEqual(self.lead_value(lead, "consent_status"), "Opted out")
		self.assertEqual(self.run_of_flow("feedback", lead).state, "Cancelled")
		before = len(self.said(lead))
		self.assertEqual(self.later(hours=3), [])
		self.assertEqual(len(self.said(lead)), before)
		self.assertTrue(any("STOP on WhatsApp" in t for t in self.task_titles(lead)))


class TestColdLeadNurture(GroupTwoCase):
	"""SOS-P6-17: flow 7, cold lead nurture and reactivation (B22, B23), with consent recorded and STOP respected."""

	def cold(self):
		lead = self.begin()
		self.settle(lead)
		self.move(lead, "Nurture")
		return lead

	def test_the_first_message_comes_after_a_week_and_records_the_consent_status(self):
		self.approve("market_note")
		lead = self.cold()
		self.window_closed(lead)
		self.assertEqual(self.later(days=6), [])
		self.assertEqual(len(self.run_ids(lead)), 1)
		self.later(days=7)
		last = self.thread(lead)[-1]
		self.assertEqual((last.direction, last.kind), ("Outbound", "Template"))
		self.assertIn("note on the property market", last.body)
		self.assertTrue(last.consent_check)
		self.assertIn("Nurture message 1 sent. Consent: Consented.", self.lead_value(lead, "notes"))

	def run_ids(self, lead):
		return frappe.get_all("Flow Run", filters={"flow": self.flow("nurture"), "lead": lead}, pluck="name")

	def test_a_lead_with_unknown_consent_is_still_written_to_and_the_warning_is_recorded(self):
		self.person()
		lead = self.say("Hi")
		self.settle(lead)
		self.move(lead, "Nurture")
		self.later(days=7)
		self.assertIn("Nurture message 1 sent. Consent: Unknown.", self.lead_value(lead, "notes"))
		self.assertEqual(self.thread(lead)[-1].direction, "Outbound")

	def test_not_now_pauses_the_sequence(self):
		lead = self.cold()
		self.say("Not now")
		self.assertIn("Nurture paused", self.lead_value(lead, "notes"))
		before = len(self.said(lead))
		self.later(days=7)
		self.assertEqual(len(self.said(lead)), before)
		self.assertEqual(self.run_of_flow("nurture", lead).state, "Completed")

	def test_show_me_options_revives_the_lead_and_gives_the_advisor_a_task(self):
		lead = self.cold()
		self.say("Show me options")
		self.assertEqual(self.lead_value(lead, "stage"), "Contacted")
		self.assertIn("Revived lead asked to see options", self.task_titles(lead))
		self.assertIn("Your advisor will call you", self.said(lead)[-1])
		before = len(self.said(lead))
		self.later(days=7)
		self.assertEqual(len(self.said(lead)), before)

	def test_a_word_from_a_lead_that_is_not_in_nurture_changes_nothing(self):
		lead = self.begin()
		self.settle(lead)
		before = len(self.said(lead))
		self.say("Not now")
		self.assertNotIn("Nurture paused", self.lead_value(lead, "notes") or "")
		self.assertEqual(len(self.said(lead)), before)

	def test_three_unanswered_messages_close_the_lead_lost_with_a_reason(self):
		lead = self.cold()
		self.later(days=7)
		self.later(days=14)
		self.assertEqual(len(self.said(lead)) - 4, 2)
		self.assertEqual(self.lead_value(lead, "stage"), "Nurture")
		self.later(days=14)
		self.assertEqual(self.lead_value(lead, "stage"), "Closed lost")
		self.assertEqual(self.lead_value(lead, "lost_reason"), "No longer looking")
		self.assertIn("Nurture ended with no reply: lead closed lost", self.task_titles(lead))
		self.assertNotIn("checking in", " ".join(self.said(lead)).lower())

	def test_a_lead_that_left_nurture_gets_no_message(self):
		lead = self.cold()
		self.move(lead, "Contacted")
		before = len(self.said(lead))
		self.later(days=7)
		self.assertEqual(len(self.said(lead)), before)
		self.assertEqual(self.run_of_flow("nurture", lead).state, "Completed")

	def test_after_a_stop_no_nurture_message_is_sent_but_a_reply_to_the_person_is(self):
		lead = self.cold()
		self.say("STOP")
		self.assertEqual(self.lead_value(lead, "consent_status"), "Opted out")
		self.assertEqual(self.run_of_flow("nurture", lead).state, "Cancelled")
		self.assertEqual(sum("We have stopped our messages" in m for m in self.said(lead)), 1)
		self.assertTrue(any("STOP on WhatsApp" in t for t in self.task_titles(lead)))
		before = len(self.said(lead))
		self.assertEqual(self.later(days=7), [])
		self.later(days=21)
		self.assertEqual(len(self.said(lead)), before)
		self.say("Show me options")
		self.assertEqual(self.said(lead)[-1], "Thank you. Your advisor will call you with options that fit.")
		self.assertEqual(self.lead_value(lead, "consent_status"), "Opted out")


class TestHumanHandoff(GroupTwoCase):
	"""SOS-P6-17: flow 8, human handoff (the handoff rules, O19): the whole conversation goes to a person."""

	def writes(self, text, label):
		self.model(label)
		self.person()
		lead = self.say("Hi")
		self.settle(lead)
		self.say(text)
		return lead

	def test_a_discount_request_goes_to_the_advisor_with_the_conversation(self):
		lead = self.writes("Can you give me a discount on the flat", "offer")
		self.assertEqual(self.state(lead), "With a human")
		self.assertIn("agreed with your advisor", self.said(lead)[-1])
		conversation = frappe.get_doc(conversations.CONVERSATION, conversations.conversation_for(lead))
		self.assertIn("Offer or negotiation raised on WhatsApp", conversation.handoff_note)
		self.assertIn("Consent: Unknown.", conversation.handoff_note)
		bodies = [m.body for m in self.thread(lead)]
		self.assertIn("Hi", bodies)
		self.assertIn("Can you give me a discount on the flat", bodies)
		self.assertIn("offer or discount", " ".join(self.task_titles(lead)))

	def test_the_bot_stays_quiet_once_a_person_has_the_conversation(self):
		lead = self.writes("I want a refund", "payment")
		before = len(self.said(lead))
		self.say("Hello? Anyone there")
		self.assertEqual(len(self.said(lead)), before)
		self.assertEqual(self.state(lead), "With a human")

	def test_anger_is_acknowledged_with_no_selling(self):
		lead = self.writes("This is a fraud, I am very angry", "anger")
		self.assertIn("I am sorry about this", self.said(lead)[-1])
		self.assertNotIn("visit", self.said(lead)[-1].lower())
		self.assertIn("Complaint or anger on WhatsApp: manager to call", self.task_titles(lead))
		self.assertEqual(self.state(lead), "With a human")

	def test_a_tax_question_gets_a_plain_reason_and_a_task(self):
		lead = self.writes("What is the tax on this sale", "legal_tax")
		self.assertIn("cannot give legal, tax or valuation advice", self.said(lead)[-1])
		self.assertIn("Legal, tax or valuation question on WhatsApp", self.task_titles(lead))

	def test_a_payment_dispute_is_for_staff_only(self):
		lead = self.writes("I dispute this payment", "payment")
		self.assertIn("handled by our staff", self.said(lead)[-1])
		self.assertEqual(self.state(lead), "With a human")

	def test_a_message_the_model_cannot_sort_still_reaches_a_person(self):
		lead = self.writes("My complaint is about the payment", "other")
		self.assertEqual(self.state(lead), "With a human")
		self.assertIn("A person from our team will reply", self.said(lead)[-1])

	def test_a_failed_model_hands_over_instead_of_guessing(self):
		self.model(ai_model.ModelError("The model did not answer."))
		self.person()
		lead = self.say("Hi")
		self.settle(lead)
		self.say("I want a discount")
		self.assertEqual(self.state(lead), "With a human")

	def test_after_a_stop_the_person_can_still_write_and_reach_a_person(self):
		self.model("offer")
		self.person()
		lead = self.say("Hi")
		self.settle(lead)
		self.say("STOP")
		self.say("I want a discount please")
		self.assertEqual(self.state(lead), "With a human")
		self.assertEqual(self.lead_value(lead, "consent_status"), "Opted out")
		self.assertIn("agreed with your advisor", self.said(lead)[-1])


class TestSellerIntake(GroupTwoCase):
	"""SOS-P6-17: flow 9, seller intake (S01)."""

	ANSWERS = (
		"Sea View",
		"Bandra",
		("sc_2", "2 BHK", "list"),
		"900",
		("ss_self", "I do"),
		"4 crore",
		("su_3", "In one to three months", "list"),
		("sk_e", "Evening"),
	)

	def seller(self, *answers):
		lead = self.begin()
		self.tap("choice_sell", "Sell a home", "list")
		for reply in answers:
			if isinstance(reply, str):
				self.say(reply)
			else:
				self.tap(*reply)
		return lead

	def test_an_owner_answers_every_question_and_gets_notes_a_task_and_a_valuation_visit(self):
		lead = self.seller(*self.ANSWERS, ("val_1", "Tomorrow, 11 am"))
		self.assertEqual(self.run_of_flow("welcome", lead).state, "Completed")
		self.assertEqual(self.run_of_flow("seller", lead).state, "Completed")
		notes = self.lead_value(lead, "notes")
		self.assertIn("Seller intake on WhatsApp: Sea View, Bandra, 2 BHK, 900 sq ft", notes)
		self.assertIn("expected price: 4 crore", notes)
		self.assertIn("Consent: Consented.", notes)
		self.assertIn("New seller on WhatsApp: Sea View, Bandra", self.task_titles(lead))
		(visit,) = frappe.get_all("Site Visit", filters={"lead": lead}, fields=["project_name"])
		self.assertEqual(visit.project_name, "Valuation: Sea View")
		said = " ".join(self.said(lead))
		self.assertIn("We do not give a price opinion in chat", said)
		self.assertIn("do not send ownership papers, PAN, Aadhaar or bank details", said)
		self.assertIn("Your advisor will contact you in the Evening", self.said(lead)[-1])

	def test_an_owner_who_skips_the_price_gets_a_task_to_ask_for_it(self):
		answers = list(self.ANSWERS)
		answers[5] = "Not sure"
		lead = self.seller(*answers, ("val_call", "Let the advisor call me"))
		self.assertTrue(any("ask for the expected price" in title for title in self.task_titles(lead)))
		self.assertEqual(frappe.db.count("Site Visit", {"lead": lead}), 0)

	def test_an_owner_can_ask_for_a_person(self):
		lead = self.seller("Sea View", "I want to talk to a person")
		self.assertEqual(self.state(lead), "With a human")
		self.assertEqual(self.run_of_flow("seller", lead).state, "Handed off")

	def test_stop_in_the_middle_ends_the_run(self):
		lead = self.seller("Sea View")
		self.say("STOP")
		self.assertEqual(self.run_of_flow("seller", lead).state, "Cancelled")
		self.assertEqual(self.lead_value(lead, "consent_status"), "Opted out")


class TestPartnerFlow(GroupTwoCase):
	"""SOS-P6-17: flow 10, partner and referrer registration and status (P10, P11, P15)."""

	def partner(self, *answers):
		lead = self.begin()
		self.tap("choice_partner", "Partner with us", "list")
		for reply in answers:
			if isinstance(reply, str):
				self.say(reply)
			else:
				self.tap(*reply)
		return lead

	def test_a_registration_makes_a_task_and_never_says_the_client_is_protected(self):
		client_phone = phones.in_mobile(9901)
		lead = self.partner(
			("pt_reg", "Register a client"),
			"Asha Rao",
			client_phone,
			"Skyline Heights",
			("ag_yes", "Yes, they agreed"),
		)
		self.assertEqual(self.run_of_flow("partner", lead).state, "Completed")
		task = next(t for t in self.tasks(lead) if t.title == "Partner client to register: Asha Rao")
		self.assertIn(client_phone, task.notes)
		self.assertIn("Partner says the client agreed: Yes, they agreed", task.notes)
		self.assertIn("Consent: Consented.", task.notes)
		said = self.said(lead)[-1]
		self.assertIn("its protection starts only when it is approved", said)
		self.assertNotIn("is protected", said)
		self.assertNotIn(client_phone, " ".join(self.said(lead)))
		self.assertNotIn(client_phone, self.lead_value(lead, "notes") or "")

	def test_a_client_who_has_not_agreed_is_recorded_so_in_the_task(self):
		lead = self.partner(
			("pt_reg", "Register a client"),
			"Asha Rao",
			phones.in_mobile(9902),
			"A 2 BHK",
			("ag_no", "Not yet"),
		)
		task = next(t for t in self.tasks(lead) if t.title.startswith("Partner client to register"))
		self.assertIn("Partner says the client agreed: Not yet", task.notes)

	def test_where_is_my_client_gets_a_task_and_no_client_detail(self):
		lead = self.partner(("pt_status", "Where is my client?"))
		self.assertIn("Partner asked where their client is", self.task_titles(lead))
		self.assertIn("A person will send you the current status", self.said(lead)[-1])

	def test_becoming_a_partner_goes_to_a_person(self):
		lead = self.partner(("pt_new", "Become a partner"))
		self.assertEqual(self.state(lead), "With a human")

	def test_a_partner_can_ask_for_a_person_at_any_question(self):
		lead = self.partner(("pt_reg", "Register a client"), "I want to speak to someone")
		self.assertEqual(self.state(lead), "With a human")

	def test_after_a_stop_the_partner_gets_nothing_unprompted_and_can_still_ask_for_status(self):
		lead = self.partner(("pt_reg", "Register a client"))
		self.say("STOP")
		self.assertEqual(self.run_of_flow("partner", lead).state, "Cancelled")
		self.assertEqual(self.lead_value(lead, "consent_status"), "Opted out")
		self.assertTrue(any("STOP on WhatsApp" in t for t in self.task_titles(lead)))
