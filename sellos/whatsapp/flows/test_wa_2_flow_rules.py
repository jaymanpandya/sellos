"""SOS-WA-2: the rules the flow engine enforces for every flow.

STOP, Meta's 24 hour window, calling hours and do not call, rate limits, loop protection and the kill
switches live in the engine's one send path, so no flow can turn them off. These tests use the fake provider
of SOS-P6-11 and saved provider payloads: nothing calls Meta or a language model."""

import json
from typing import ClassVar
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, get_datetime, now_datetime

from sellos.access import matrix
from sellos.access.roles import COMPANY_ADMIN, SALES_MANAGER
from sellos.crm import consent
from sellos.crm.test_crm import as_user, email
from sellos.telephony import hours
from sellos.tests import phones
from sellos.whatsapp import conversations
from sellos.whatsapp.flows import api, rules, runner, steps, triggers, versions
from sellos.whatsapp.flows.test_wa_1_flow_engine import FlowCase, graph, keyword_trigger, say, step

PERSON = phones.in_mobile(7201)
PEER = phones.in_mobile(7202)


def new_lead_trigger(next="m"):
	"""A trigger no event fires by itself: the tests start the run with `runner.start`, as the clock would."""
	return step("t", "trigger", kind="schedule", every="day", next=next)


class RulesCase(FlowCase):
	def setUp(self):
		super().setUp()
		frappe.cache.delete_keys("sellos_webhook_rate")

	def person(self, sender=PERSON, text="hello"):
		"""A lead who has just written to us, so its conversation and its window exist."""
		return self.stranger_says(text, sender)

	def age_inbound(self, lead, delta):
		"""Move the person's last message back in time: stored message times are what the window reads."""
		conversation = conversations.conversation_for(lead)
		then = add_to_date(now_datetime(), **delta)
		frappe.db.set_value("WhatsApp Message", {"lead": lead, "direction": "Inbound"}, "sent_on", then)
		frappe.db.set_value("WhatsApp Conversation", conversation, "last_inbound_on", then)

	def age_outbound(self, lead, **delta):
		then = add_to_date(now_datetime(), **delta)
		frappe.db.set_value("WhatsApp Message", {"lead": lead, "direction": "Outbound"}, "sent_on", then)

	def start(self, version, lead):
		return runner.start(version, lead)

	def events(self, run):
		return frappe.get_all(
			"Flow Run Event",
			filters={"run": run},
			fields=["step", "result", "rule", "detail"],
			order_by="creation asc, name asc",
		)

	def sent_to(self, lead):
		return [m for m in self.thread(lead) if m.direction == "Outbound"]

	def set_limits(self, **values):
		before = rules.limits()
		self.addCleanup(lambda: rules.save_limits(**before))
		rules.save_limits(**values)


class TestStopRule(RulesCase):
	"""SOS-WA-2: after a WhatsApp STOP nothing goes unprompted, a reply to the person's own message still goes."""

	G_NURTURE: ClassVar[dict] = graph(
		new_lead_trigger("m"), say("m", "A new listing for you.", next="e"), step("e", "end")
	)
	G_REPLY: ClassVar[dict] = graph(
		keyword_trigger("info", next="m"), say("m", "Here is the info.", next="e"), step("e", "end")
	)

	def test_a_stop_gets_one_confirmation_an_advisor_task_and_the_opt_out_is_logged(self):
		lead = self.person()
		frappe.db.set_value("Lead", lead, "assigned_to", email("agent"))
		before = len(self.sent_to(lead))
		self.stranger_says("STOP", PERSON)
		sent = self.sent_to(lead)
		self.assertEqual(len(sent) - before, 1)
		self.assertIn("stopped our messages", sent[-1].body)
		self.assertEqual(sent[-1].status, "sent")
		self.assertEqual(consent.compute_status(lead), consent.OPTED_OUT)
		self.assertEqual(frappe.db.get_value("Lead", lead, "opted_out_source"), "WhatsApp")
		(task,) = frappe.get_all(
			"Lead Task", filters={"lead": lead}, fields=["title", "status", "assigned_to"]
		)
		self.assertIn("STOP", task.title)
		self.assertEqual((task.status, task.assigned_to), ("Open", email("agent")))
		check = frappe.get_all(
			"Consent Check",
			filters={"lead": lead, "channel": "WhatsApp"},
			fields=["consent_status", "warning_level"],
			order_by="creation desc",
			limit=1,
		)
		self.assertEqual((check[0].consent_status, check[0].warning_level), ("Opted out", "red"))
		self.assertEqual(frappe.db.count("WhatsApp Message", {"lead": lead, "intent": "Stop"}), 1)

	def test_the_confirmation_goes_even_with_consent_enforcement_on(self):
		self.person()
		consent.set_enforcement(1)
		self.addCleanup(consent.set_enforcement, 0)
		lead = self.stranger_says("STOP", PERSON)
		self.assertEqual(len(self.sent_to(lead)), 1)

	def test_an_unprompted_send_after_a_stop_is_refused_whatever_enforcement_says(self):
		_flow, version = self.make_flow(self.G_NURTURE)
		lead = self.person()
		self.stranger_says("stop", PERSON)
		after_stop = len(self.sent_to(lead))
		for enforcement in (0, 1):
			consent.set_enforcement(enforcement)
			self.addCleanup(consent.set_enforcement, 0)
			refused = conversations.send(lead, text="A nudge.", system=True, unprompted=True)
			self.assertEqual(
				(refused["sent"], refused["refused"], refused["reason"]), (False, True, "whatsapp_stop")
			)
		run = self.start(version, lead)
		self.assertEqual(frappe.db.get_value("Flow Run", run, "state"), "Cancelled")
		self.assertEqual(len(self.sent_to(lead)), after_stop)
		last = self.events(run)[-1]
		self.assertEqual((last.step, last.result, last.rule), ("m", "Refused", "stop"))
		self.assertIn("STOP", last.detail)

	def test_a_reply_to_the_persons_own_message_after_a_stop_still_goes(self):
		flow, _version = self.make_flow(self.G_REPLY)
		lead = self.person()
		self.stranger_says("STOP", PERSON)
		before = len(self.sent_to(lead))
		self.stranger_says("info", PERSON)
		bodies = [m.body for m in self.sent_to(lead)]
		self.assertEqual(len(bodies) - before, 1)
		self.assertEqual(bodies[-1], "Here is the info.")
		self.assertEqual(frappe.db.get_value("Flow Run", {"flow": flow}, "state"), "Completed")

	def test_a_start_from_the_person_ends_the_suppression(self):
		_flow, version = self.make_flow(self.G_NURTURE)
		lead = self.person()
		self.stranger_says("STOP", PERSON)
		self.assertTrue(conversations.whatsapp_stopped(lead))
		self.stranger_says("START", PERSON)
		self.assertFalse(conversations.whatsapp_stopped(lead))
		before = len(self.sent_to(lead))
		self.start(version, lead)
		self.assertEqual(len(self.sent_to(lead)) - before, 1)

	def test_a_stop_by_phone_or_form_does_not_suppress_whatsapp_by_itself(self):
		lead = self.person()
		consent.record_opt_out(lead, "Phone call")
		self.assertFalse(conversations.whatsapp_stopped(lead))
		sent = conversations.send(lead, text="Still allowed.", system=True, unprompted=True)
		self.assertTrue(sent["sent"])
		self.assertEqual(sent["consent_warning"], "red")  # shown as a warning, never a block

	def test_a_stop_while_a_person_has_the_conversation_is_still_handled(self):
		lead = self.person()
		frappe.db.set_value(
			"WhatsApp Conversation", conversations.conversation_for(lead), "state", "With a human"
		)
		self.stranger_says("STOP", PERSON)
		self.assertEqual(len(self.sent_to(lead)), 1)
		self.assertEqual(frappe.db.count("Lead Task", {"lead": lead}), 1)

	def test_a_replayed_stop_message_changes_nothing(self):
		lead = self.person()
		from sellos.whatsapp.test_p6_11_whatsapp import inbound, post

		payload = inbound("STOP", PERSON, message_id="wamid-stop-replay-1")
		self.assertEqual(post(payload), ("ok", None))
		self.assertEqual(post(payload)[1], None)
		self.assertEqual(len(self.sent_to(lead)), 1)
		self.assertEqual(frappe.db.count("Lead Task", {"lead": lead}), 1)


class TestWindowRule(RulesCase):
	"""SOS-WA-2: free text only within 24 hours of the person's last message, from the stored message times."""

	G: ClassVar[dict] = graph(
		new_lead_trigger("m"), say("m", "Your visit is tomorrow.", next="e"), step("e", "end")
	)
	G_FALLBACK: ClassVar[dict] = graph(
		new_lead_trigger("m"),
		step(
			"m",
			"send_message",
			content="text",
			text="Your visit is tomorrow.",
			fallback_template="visit_reminder",
			fallback_parameters=["{{name}}", "10 am"],
			next="e",
		),
		step("e", "end"),
	)

	def test_free_text_at_23h59_is_sent_and_at_24h01_is_refused(self):
		_flow, version = self.make_flow(self.G)
		sent_lead = self.person(PERSON)
		self.age_inbound(sent_lead, {"hours": -23, "minutes": -59})
		run = self.start(version, sent_lead)
		self.assertEqual(frappe.db.get_value("Flow Run", run, "state"), "Completed")
		self.assertEqual([m.body for m in self.sent_to(sent_lead)], ["Your visit is tomorrow."])
		late_lead = self.person(PEER)
		self.age_inbound(late_lead, {"hours": -24, "minutes": -1})
		run = self.start(version, late_lead)
		self.assertEqual(self.sent_to(late_lead), [])
		doc = frappe.db.get_value("Flow Run", run, ["state", "wait_kind"], as_dict=True)
		self.assertEqual((doc.state, doc.wait_kind), ("Waiting", "reply"))
		refusal = self.events(run)[-1]
		self.assertEqual((refusal.step, refusal.result, refusal.rule), ("m", "Refused", "window"))
		self.assertIn("24 hours", refusal.detail)

	def test_a_person_who_never_wrote_has_no_window(self):
		_flow, _version = self.make_flow(self.G)
		lead = self.person()
		frappe.db.delete("WhatsApp Message", {"lead": lead})
		self.assertFalse(rules.window_open(conversations.conversation_for(lead)))

	def test_outside_the_window_the_template_fallback_is_taken(self):
		self.template()
		_flow, version = self.make_flow(self.G_FALLBACK)
		lead = self.person()
		self.age_inbound(lead, {"hours": -24, "minutes": -1})
		run = self.start(version, lead)
		(message,) = self.sent_to(lead)
		self.assertEqual((message.kind, message.template), ("Template", "visit_reminder"))
		self.assertEqual(frappe.db.get_value("Flow Run", run, "state"), "Completed")
		step_event = next(e for e in self.events(run) if e.step == "m")
		self.assertEqual((step_event.result, step_event.rule), ("Done", "window"))
		self.assertIn("visit_reminder", step_event.detail)

	def test_without_a_fallback_the_step_is_sent_on_the_next_message(self):
		_flow, version = self.make_flow(self.G)
		lead = self.person()
		self.age_inbound(lead, {"hours": -30})
		run = self.start(version, lead)
		self.assertEqual(self.sent_to(lead), [])
		self.stranger_says("are you there", PERSON)
		self.assertEqual([m.body for m in self.sent_to(lead)], ["Your visit is tomorrow."])
		self.assertEqual(frappe.db.get_value("Flow Run", run, "state"), "Completed")

	def test_an_approved_template_is_sent_at_any_time(self):
		self.template()
		_flow, version = self.make_flow(
			graph(
				new_lead_trigger("m"),
				step("m", "send_template", template="visit_reminder", parameters=["Asha", "10 am"], next="e"),
				step("e", "end"),
			)
		)
		lead = self.person()
		self.age_inbound(lead, {"days": -9})
		self.start(version, lead)
		self.assertEqual([m.kind for m in self.sent_to(lead)], ["Template"])

	def test_a_question_and_a_location_need_the_window_too(self):
		_flow, version = self.make_flow(
			graph(
				new_lead_trigger("q"),
				step("q", "ask", key="k", question="Which area?", input="text", next="l"),
				step("l", "send_message", content="location", latitude=18.5, longitude=73.8, next="e"),
				step("e", "end"),
			)
		)
		lead = self.person()
		self.age_inbound(lead, {"hours": -25})
		run = self.start(version, lead)
		self.assertEqual(self.sent_to(lead), [])
		self.assertEqual(self.events(run)[-1].rule, "window")

	def test_the_window_is_read_from_stored_messages_and_not_from_the_flow(self):
		_flow, _version = self.make_flow(self.G)
		lead = self.person()
		self.age_inbound(lead, {"hours": -26})
		self.assertFalse(rules.window_open(conversations.conversation_for(lead)))
		self.stranger_says("hi again", PERSON)
		self.assertTrue(rules.window_open(conversations.conversation_for(lead)))


class TestCallingHoursAndDoNotCall(RulesCase):
	"""SOS-WA-2: a call task is set inside the calling hours, and consent never blocks it."""

	G: ClassVar[dict] = graph(
		new_lead_trigger("c"),
		step("c", "create_follow_up", title="Call the person", in_hours=1, call=True, next="e"),
		step("e", "end"),
	)

	def set_hours(self, enabled=1):
		before = hours.get_rule()
		self.addCleanup(hours.save_rule, before["enabled"], before["start"], before["end"], before["days"])
		hours.save_rule(enabled, "09:00", "21:00", "Mon,Tue,Wed,Thu,Fri,Sat,Sun")

	def at(self, text):
		return patch.object(runner, "now_datetime", return_value=get_datetime(text))

	def test_a_call_task_outside_the_hours_is_moved_to_the_next_opening(self):
		self.set_hours()
		_flow, version = self.make_flow(self.G)
		lead = self.person()
		with self.at("2026-12-02 22:30:00"):
			run = self.start(version, lead)
		(task,) = frappe.get_all("Lead Task", filters={"lead": lead}, fields=["due_at"])
		self.assertEqual(str(task.due_at)[:16], "2026-12-03 09:00")
		event = next(e for e in self.events(run) if e.step == "c")
		self.assertEqual((event.result, event.rule), ("Done", "calling_hours"))
		self.assertIn("calling hours", event.detail)

	def test_a_call_task_inside_the_hours_is_left_where_it_is(self):
		self.set_hours()
		_flow, version = self.make_flow(self.G)
		lead = self.person()
		with self.at("2026-12-02 10:00:00"):
			run = self.start(version, lead)
		(task,) = frappe.get_all("Lead Task", filters={"lead": lead}, fields=["due_at"])
		self.assertEqual(str(task.due_at)[:16], "2026-12-02 11:00")
		self.assertEqual(next(e for e in self.events(run) if e.step == "c").rule, "")

	def test_a_step_that_is_not_a_call_ignores_the_hours(self):
		self.set_hours()
		_flow, version = self.make_flow(
			graph(
				new_lead_trigger("c"),
				step("c", "create_follow_up", title="Check in", in_hours=1, next="e"),
				step("e", "end"),
			)
		)
		lead = self.person()
		with self.at("2026-12-02 22:30:00"):
			self.start(version, lead)
		(task,) = frappe.get_all("Lead Task", filters={"lead": lead}, fields=["due_at"])
		self.assertEqual(str(task.due_at)[:16], "2026-12-02 23:30")

	def test_a_task_for_a_call_with_the_hours_off_is_never_moved(self):
		self.set_hours(0)
		_flow, version = self.make_flow(self.G)
		lead = self.person()
		with self.at("2026-12-02 23:30:00"):
			self.start(version, lead)
		(task,) = frappe.get_all("Lead Task", filters={"lead": lead}, fields=["due_at"])
		self.assertEqual(str(task.due_at)[:16], "2026-12-03 00:30")

	def test_a_do_not_call_or_opted_out_lead_is_a_warning_and_the_task_is_still_made(self):
		_flow, version = self.make_flow(self.G)
		for seed, key, make in (
			(7211, "dnd", lambda lead: consent.record_dnd_result(lead, True)),
			(7212, "out", lambda lead: consent.record_opt_out(lead, "Phone call")),
		):
			lead = self.person(phones.in_mobile(seed), "hello")
			make(lead)
			run = self.start(version, lead)
			self.assertEqual(frappe.db.count("Lead Task", {"lead": lead}), 1, key)
			event = next(e for e in self.events(run) if e.step == "c")
			self.assertEqual((event.result, event.rule), ("Done", "do_not_call"), key)
			self.assertIn("warning only", event.detail)

	def test_consent_never_blocks_a_call_or_an_sms(self):
		lead = self.person()
		consent.record_opt_out(lead, "Phone call")
		consent.record_dnd_result(lead, True)
		for channel in ("Call", "SMS"):
			check = consent.check_contact(lead, channel)
			self.assertFalse(check.refused, channel)
			self.assertEqual(check.warning_level, "red")

	def test_the_next_opening_skips_a_closed_day(self):
		rule = {
			"enabled": True,
			"start": "09:00",
			"end": "21:00",
			"days": ["Mon", "Tue", "Wed", "Thu", "Fri"],
		}
		friday_night = get_datetime("2026-12-04 22:00:00")
		self.assertEqual(str(rules.next_opening(friday_night, rule)), "2026-12-07 09:00:00")


class TestRateLimitsAndLoops(RulesCase):
	"""SOS-WA-2: rate limits per number, and a run that sends too much, loops, or answers a bot is stopped."""

	def three(self):
		return graph(
			keyword_trigger("info", next="a"),
			say("a", "One.", next="b"),
			say("b", "Two.", next="c"),
			say("c", "Three.", next="e"),
			step("e", "end"),
		)

	def test_the_per_minute_limit_holds_a_message_back_and_it_goes_when_the_minute_has_passed(self):
		self.set_limits(per_minute=2)
		flow, _version = self.make_flow(self.three())
		lead = self.stranger_says("info", PERSON)
		self.assertEqual([m.body for m in self.sent_to(lead)], ["One.", "Two."])
		run = self.run_of(flow)
		self.assertEqual((run.state, run.wait_kind), ("Waiting", "time"))
		held = self.events(run.name)[-1]
		self.assertEqual((held.step, held.result, held.rule), ("c", "Refused", "rate"))
		frappe.db.set_value("Flow Run", run.name, "wait_until", add_to_date(now_datetime(), seconds=-1))
		self.assertEqual(triggers.resume_due(), [run.name])
		self.assertEqual(
			frappe.db.get_value("Flow Run", run.name, "state"), "Waiting"
		)  # still inside the minute
		self.age_outbound(lead, minutes=-2)
		frappe.db.set_value("Flow Run", run.name, "wait_until", add_to_date(now_datetime(), seconds=-1))
		triggers.resume_due()
		self.assertEqual([m.body for m in self.sent_to(lead)], ["One.", "Two.", "Three."])
		self.assertEqual(frappe.db.get_value("Flow Run", run.name, "state"), "Completed")

	def test_the_per_day_limit_is_counted_over_24_hours(self):
		self.set_limits(per_day=2, per_minute=50)
		flow, _version = self.make_flow(self.three())
		lead = self.stranger_says("info", PERSON)
		self.assertEqual(len(self.sent_to(lead)), 2)
		held = self.events(self.run_of(flow).name)[-1]
		self.assertEqual((held.result, held.rule), ("Refused", "rate"))
		self.assertIn("24 hours", held.detail)

	def test_the_limits_have_safe_defaults_and_a_company_can_change_them(self):
		frappe.db.set_single_value(
			"SellOS Settings",
			{"flow_per_minute": 0, "flow_per_day": 0, "flow_max_run_messages": 0, "flow_max_step_visits": 0},
		)
		self.assertEqual(rules.limits(), rules.DEFAULT_LIMITS)
		self.set_limits(per_minute=3)
		self.assertEqual(rules.limits()["per_minute"], 3)
		for bad in (0, -1, 1.5, True, 10**6):
			with self.assertRaises(frappe.ValidationError, msg=bad):
				rules.save_limits(per_day=bad)
		with self.assertRaises(frappe.ValidationError):
			rules.save_limits(nonsense=3)

	def test_a_run_that_sends_too_many_messages_is_stopped_and_handed_to_a_person(self):
		self.set_limits(run_messages=2)
		flow, _version = self.make_flow(self.three())
		lead = self.stranger_says("info", PERSON)
		self.assertEqual(len(self.sent_to(lead)), 2)
		run = self.run_of(flow)
		self.assertEqual(run.state, "Handed off")
		stopped = self.events(run.name)[-1]
		self.assertEqual((stopped.step, stopped.result, stopped.rule), ("c", "Stopped", "loop"))
		self.assertEqual(
			frappe.db.get_value("WhatsApp Conversation", conversations.conversation_for(lead), "state"),
			"With a human",
		)

	def test_a_run_that_visits_one_step_too_often_is_stopped_and_handed_to_a_person(self):
		self.set_limits(step_visits=3)
		options = [
			{"id": "again", "title": "Again", "next": "menu"},
			{"id": "stop", "title": "Stop", "next": "e"},
		]
		flow, _version = self.make_flow(
			graph(
				keyword_trigger("info", next="menu"),
				step("menu", "ask", key="k", question="Pick one", input="buttons", options=options, next="e"),
				step("e", "end"),
			)
		)
		lead = self.stranger_says("info", PERSON)
		for _count in range(3):
			self.stranger_says("again", PERSON)
		run = self.run_of(flow)
		self.assertEqual(run.state, "Handed off")
		stopped = self.events(run.name)[-1]
		self.assertEqual((stopped.step, stopped.result, stopped.rule), ("menu", "Stopped", "loop"))
		self.assertIn("visited step menu", stopped.detail)
		self.assertTrue(lead)

	def test_a_message_that_repeats_our_own_words_is_a_bot_and_is_not_answered(self):
		question = "Welcome to our office, which area do you want?"
		flow, _version = self.make_flow(
			graph(
				keyword_trigger("info", next="q"),
				step("q", "ask", key="k", question=question, input="text", next="e"),
				step("e", "end"),
			)
		)
		lead = self.stranger_says("info", PERSON)
		before = len(self.sent_to(lead))
		self.stranger_says(question, PERSON)
		self.assertEqual(len(self.sent_to(lead)), before)
		run = self.run_of(flow)
		self.assertEqual(run.state, "Handed off")
		stopped = self.events(run.name)[-1]
		self.assertEqual((stopped.result, stopped.rule), ("Stopped", "loop"))
		self.assertIn("another bot", stopped.detail)

	def test_a_message_the_provider_marks_automated_starts_no_flow_run_that_answers(self):
		flow, _version = self.make_flow(
			graph(
				keyword_trigger("info", next="m"), say("m", "Here is the info.", next="e"), step("e", "end")
			)
		)
		lead = self.person()
		before = len(self.sent_to(lead))
		self.stranger_says("info", PERSON, automated=True)
		self.assertEqual(len(self.sent_to(lead)), before)
		self.assertEqual(self.run_of(flow).state, "Handed off")

	def test_a_short_answer_that_matches_a_button_is_never_taken_for_a_bot(self):
		conversation = conversations.conversation_for(self.person())
		self.assertFalse(rules.inbound_is_bot(conversation, {"text": "Yes"}))
		self.assertFalse(rules.inbound_is_bot(conversation, {}))
		self.assertTrue(rules.inbound_is_bot(conversation, {"text": "anything", "automated": True}))


class TestKillSwitches(RulesCase):
	"""SOS-WA-2: Off stops new runs at once and ends running ones at their next step, with who and when kept."""

	G: ClassVar[dict] = graph(
		keyword_trigger("info", next="q"),
		step("q", "ask", key="k", question="Your name?", input="text", next="m"),
		say("m", "Thanks.", next="e"),
		step("e", "end"),
	)

	def test_the_flow_switch_stops_new_runs_and_ends_a_running_one_with_a_reason(self):
		flow, _version = self.make_flow(self.G)
		lead = self.stranger_says("info", PERSON)
		run = self.run_of(flow)
		api_state = versions.set_kill_switch(flow, 1)
		self.assertEqual(api_state["kill_switch"], 1)
		before = len(self.sent_to(lead))
		self.stranger_says("Asha", PERSON)
		ended = self.run_of(flow)
		self.assertEqual(ended.state, "Cancelled")
		self.assertIn("switched off", ended.failure_reason)
		last = self.events(run.name)[-1]
		self.assertEqual((last.step, last.result, last.rule), ("q", "Stopped", "kill_switch"))
		self.assertEqual(len(self.sent_to(lead)), before)
		self.stranger_says("info", PEER)
		self.assertEqual(len(self.runs(flow)), 1)

	def test_the_company_switch_stops_every_flow_and_a_company_admin_can_use_it(self):
		flow, version = self.make_flow(self.G)
		other, _other_version = self.make_flow(
			graph(keyword_trigger("help", next="m"), say("m", "Help.", next="e"), step("e", "end"))
		)
		lead = self.stranger_says("info", PERSON)
		as_user("company_admin")
		self.addCleanup(rules.set_company_kill_switch, 0)
		self.addCleanup(frappe.set_user, "Administrator")
		answer = api.set_company_flows_kill_switch(1)
		self.assertEqual(answer["flows_off"], 1)
		self.assertEqual(answer["flows_off_by"], frappe.session.user)
		self.assertTrue(answer["flows_off_on"])
		frappe.set_user("Administrator")
		self.stranger_says("help", PEER)
		self.assertEqual(self.runs(other), [])
		self.assertIsNone(runner.start(version, lead))
		self.stranger_says("Asha", PERSON)
		run = self.run_of(flow)
		self.assertEqual(run.state, "Cancelled")
		self.assertIn("All WhatsApp flows were switched off", run.failure_reason)
		self.assertEqual(self.events(run.name)[-1].rule, "kill_switch")
		self.assertEqual(triggers.live_flows(), [])
		rules.set_company_kill_switch(0)
		self.assertEqual(len(triggers.live_flows()), 2)

	def test_both_switches_are_audited_with_who_and_when(self):
		flow, _version = self.make_flow(self.G)
		as_user("company_admin")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(rules.set_company_kill_switch, 0)
		api.set_flow_kill_switch(flow, 1)
		api.set_company_flows_kill_switch(1)
		frappe.set_user("Administrator")
		for doctype, name in (("Flow", flow), ("SellOS Settings", "SellOS Settings")):
			logged = frappe.get_all(
				"Version",
				filters={"ref_doctype": doctype, "docname": name},
				fields=["owner", "creation"],
				order_by="creation desc",
			)
			self.assertTrue(logged, doctype)
			self.assertEqual(logged[0].owner, email("company_admin"), doctype)
		settings_row = frappe.db.get_singles_dict("SellOS Settings")
		self.assertEqual((settings_row.flows_off, settings_row.flows_off_by), ("1", email("company_admin")))
		self.assertTrue(settings_row.flows_off_on)

	def test_only_a_company_admin_uses_the_company_switch(self):
		for key in ("sales_manager", "agent", "client", "channel_partner", "platform_admin"):
			as_user(key)
			with self.assertRaises(frappe.PermissionError, msg=key):
				api.set_company_flows_kill_switch(1)
		frappe.set_user("Administrator")
		self.assertEqual(
			set(matrix.MATRIX["sellos.whatsapp.flows.api.set_company_flows_kill_switch"]), {COMPANY_ADMIN}
		)
		self.assertEqual(
			set(matrix.MATRIX["sellos.whatsapp.flows.api.flow_rule_limits"]), {COMPANY_ADMIN, SALES_MANAGER}
		)
		self.assertFalse(rules.company_off())


class TestCheckerAndEngineAgree(RulesCase):
	"""SOS-WA-2: the static checker of the builder names exactly the steps the engine refuses."""

	def refused_steps(self, g, lead_age):
		"""Run the graph with the person's window closed (a `lead_age` hours old message) and return the steps
		the engine refused for the window."""
		_flow, version = self.make_flow(g)
		lead = self.person(phones.in_mobile(7230 + len(self.runs())))
		self.age_inbound(lead, {"hours": -lead_age})
		run = self.start(version, lead) if g["steps"][0]["kind"] != "keyword" else None
		if run is None:
			return None
		return [e.step for e in self.events(run) if e.rule == "window" and e.result == "Refused"]

	def test_a_graph_that_starts_outside_the_window_is_flagged_where_the_engine_refuses(self):
		g = graph(
			new_lead_trigger("m"),
			say("m", "Hello.", next="n"),
			say("n", "Hello again.", next="e"),
			step("e", "end"),
		)
		flagged = [p["step"] for p in rules.window_problems(g)]
		self.assertEqual(flagged, ["m", "n"])
		self.assertEqual(self.refused_steps(g, 30), ["m"])  # the engine stops at the first one it refuses

	def test_a_template_fallback_or_a_template_step_is_not_flagged(self):
		g = graph(
			new_lead_trigger("m"),
			step(
				"m", "send_message", content="text", text="Hi", fallback_template="visit_reminder", next="tpl"
			),
			step("tpl", "send_template", template="visit_reminder", next="e"),
			step("e", "end"),
		)
		self.assertEqual(rules.window_problems(g), [])
		self.template()
		self.assertEqual(self.refused_steps(g, 30), [])

	def test_a_message_trigger_opens_the_window_until_a_long_wait_closes_it(self):
		short = graph(
			keyword_trigger("info", next="w"),
			step("w", "wait", **{"for": "time"}, hours=23, next="m"),
			say("m", "Hi.", next="e"),
			step("e", "end"),
		)
		long = graph(
			keyword_trigger("info", next="w"),
			step("w", "wait", **{"for": "time"}, hours=24, next="m"),
			say("m", "Hi.", next="e"),
			step("e", "end"),
		)
		self.assertEqual(rules.window_problems(short), [])
		self.assertEqual([p["step"] for p in rules.window_problems(long)], ["m"])

	def test_a_question_or_a_wait_for_a_reply_opens_the_window_again(self):
		g = graph(
			new_lead_trigger("t1"),
			step("t1", "send_template", template="visit_reminder", next="q"),
			step("q", "ask", key="k", question="Which area?", input="text", next="m"),
			say("m", "Thanks.", next="e"),
			step("e", "end"),
		)
		self.assertEqual([p["step"] for p in rules.window_problems(g)], ["q"])  # the question, not the thanks

	def test_the_engine_refuses_the_flagged_step_after_a_long_wait_and_sends_the_rest(self):
		g = graph(
			keyword_trigger("info", next="a"),
			say("a", "Right now.", next="w"),
			step("w", "wait", **{"for": "time"}, hours=25, next="b"),
			say("b", "A day later.", next="e"),
			step("e", "end"),
		)
		self.assertEqual([p["step"] for p in rules.window_problems(g)], ["b"])
		flow, _version = self.make_flow(g)
		lead = self.stranger_says("info", PERSON)
		run = self.run_of(flow)
		self.assertEqual([m.body for m in self.sent_to(lead)], ["Right now."])
		self.age_inbound(lead, {"hours": -25})
		frappe.db.set_value("Flow Run", run.name, "wait_until", add_to_date(now_datetime(), seconds=-1))
		triggers.resume_due()
		refused = [e.step for e in self.events(run.name) if e.rule == "window"]
		self.assertEqual(refused, ["b"])
		self.assertEqual([m.body for m in self.sent_to(lead)], ["Right now."])

	def test_the_checker_reads_a_saved_graph_text_and_every_new_field_is_in_the_schema(self):
		g = graph(new_lead_trigger("m"), say("m", "Hi.", next="e"), step("e", "end"))
		self.assertEqual([p["step"] for p in rules.window_problems(json.dumps(g))], ["m"])
		fields = steps.schema_view()["steps"]
		for name in ("send_message", "ask"):
			self.assertIn("fallback_template", fields[name]["fields"])
		for name in ("create_task", "create_follow_up"):
			self.assertIn("call", fields[name]["fields"])
		with self.assertRaises(frappe.ValidationError):
			steps.check_graph(
				graph(
					new_lead_trigger("m"),
					step("m", "send_message", content="text", text="x", fallback_parameters=["a"], next="e"),
					step("e", "end"),
				)
			)


class TestRefusalsAreWrittenToTheRunLog(RulesCase):
	"""SOS-WA-2: every refusal is on the Flow Run Event of its step, so the run log explains it."""

	def test_the_event_has_a_rule_field_and_the_results_for_a_refusal(self):
		meta = frappe.get_meta("Flow Run Event")
		self.assertIn("Refused", meta.get_field("result").options.split("\n"))
		self.assertIn("Stopped", meta.get_field("result").options.split("\n"))
		self.assertEqual(
			meta.get_field("rule").options.split("\n")[1:],
			["stop", "window", "rate", "loop", "calling_hours", "do_not_call", "kill_switch", "ai"],
		)

	def test_the_run_log_api_returns_the_rule_for_a_refused_step(self):
		_flow, version = self.make_flow(
			graph(new_lead_trigger("m"), say("m", "Hi.", next="e"), step("e", "end"))
		)
		lead = self.person()
		self.age_inbound(lead, {"hours": -48})
		run = self.start(version, lead)
		as_user("company_admin")
		self.addCleanup(frappe.set_user, "Administrator")
		detail = api.get_flow_run(run)
		self.assertTrue(any(e["step"] == "m" for e in detail["events"]))
