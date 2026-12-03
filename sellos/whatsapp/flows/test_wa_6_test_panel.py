"""SOS-WA-6: the flow test panel.

A scripted pretend conversation runs through the engine's own dry run mode with the provider, the model and
every writing function counted: all of them must stay at zero. The STOP and the 24 hour window behave as the
real engine does (the same steps give the same events on a real run), the roles are the builder's, and a
panel run is kept apart, marked Test. Nothing here calls Meta or a language model: the fake model and the
fake provider only."""

from typing import ClassVar
from unittest.mock import patch

import frappe

from sellos.access import matrix
from sellos.access.roles import COMPANY_ADMIN, SALES_MANAGER
from sellos.crm import consent
from sellos.crm.test_crm import as_user
from sellos.telephony import hours
from sellos.whatsapp import conversations, provider
from sellos.whatsapp.flows import ai_model, api, rules, runner, simulation, simulator, versions
from sellos.whatsapp.flows.test_wa_1_flow_engine import graph, keyword_trigger, say, step
from sellos.whatsapp.flows.test_wa_2_flow_rules import PERSON, RulesCase, new_lead_trigger
from sellos.whatsapp.flows.test_wa_3_ai_step import FakeModel

WRITTEN = (
	"Lead",
	"Client",
	"Lead Task",
	"Lead Activity",
	"Site Visit",
	"Consent Record",
	"WhatsApp Message",
	"WhatsApp Conversation",
	"Flow Run",
	"Flow Run Event",
)

# Interested? (buttons) -> asks a name -> task, site visit, lead update -> thanks.
QUALIFY = graph(
	keyword_trigger("hello", next="q"),
	step(
		"q",
		"ask",
		key="interest",
		question="Are you looking to buy?",
		input="buttons",
		options=[{"id": "yes", "title": "Yes", "next": "n"}, {"id": "no", "title": "No", "next": "bye"}],
	),
	step("n", "ask", key="who", question="Your name?", input="text", save_to="lead.notes", next="task"),
	step("task", "create_task", title="Call {{answer.who}}", due_in_days=1, next="v"),
	step("v", "create_site_visit", project_name="Skyline", days_from_now=2, at="11:00", next="u"),
	step("u", "update_lead", fields={"notes": "Wants to buy"}, next="thanks"),
	say("thanks", "Thank you {{answer.who}}.", next="e"),
	step("bye", "end"),
	step("e", "end"),
)


class PanelCase(RulesCase):
	"""Counts every way a simulated run could reach the world."""

	def watch(self):
		"""Patch every send path and model path with a counter. Returns the dict of calls."""
		calls = {"provider": 0, "send": 0, "model": 0, "http": 0}

		def counting(name, result=None):
			def fn(*a, **k):
				calls[name] += 1
				if result is None:
					raise AssertionError(f"{name} was called by the test panel")
				return result

			return fn

		for target, name in (
			(provider, "get_provider"),
			(conversations, "_provider_send"),
			(conversations, "send"),
			(ai_model, "build_adapter"),
			(ai_model, "http_post"),
		):
			key = {
				"get_provider": "provider",
				"_provider_send": "provider",
				"send": "send",
				"build_adapter": "model",
				"http_post": "http",
			}[name]
			patcher = patch.object(target, name, counting(key))
			patcher.start()
			self.addCleanup(patcher.stop)
		return calls

	def counts(self):
		return {d: frappe.db.count(d) for d in WRITTEN}

	def run_as(self, key, call):
		as_user(key)
		self.addCleanup(frappe.set_user, "Administrator")
		return call()


class TestNothingIsSentOrWritten(PanelCase):
	"""SOS-WA-6: a scripted conversation runs the whole flow with no provider call and no record."""

	def test_a_scripted_conversation_runs_with_no_provider_call_and_no_record(self):
		calls = self.watch()
		before = self.counts()
		result = simulator.simulate(
			QUALIFY,
			[{"kind": "button", "id": "yes", "title": "Yes"}, {"kind": "text", "text": "Asha"}],
			lead={"name": "Asha Rao"},
		)
		self.assertEqual(calls, {"provider": 0, "send": 0, "model": 0, "http": 0})
		self.assertEqual(self.counts(), before)
		self.assertEqual(result["state"], "Completed")
		self.assertEqual(result["answers"], {"interest": "Yes", "who": "Asha"})
		self.assertEqual(
			[m.get("text") for m in result["sent"]],
			["Are you looking to buy?", "Your name?", "Thank you Asha."],
		)
		self.assertEqual(result["sent"][0]["content"]["kind"], "Buttons")
		self.assertEqual(
			[r["kind"] for r in result["records"]], ["Lead update", "Task", "Site visit", "Lead update"]
		)
		self.assertIn("Call Asha", result["records"][1]["summary"])
		self.assertEqual(result["lead"]["notes"], "Wants to buy")
		self.assertEqual(result["path"], ["t", "q", "n", "task", "v", "u", "thanks", "e"])
		self.assertEqual(result["path"][0], "t")
		self.assertEqual(result["path"][-1], "e")
		self.assertEqual(result["current_step"], "e")
		self.assertEqual(
			[m["from"] for m in result["transcript"]],
			["bot", "customer", "bot", "customer", "bot"],
		)

	def test_the_panel_api_writes_only_the_marked_test_run(self):
		calls = self.watch()
		flow, _version = self.make_flow(QUALIFY)
		before = self.counts()
		as_user("company_admin")
		self.addCleanup(frappe.set_user, "Administrator")
		result = api.run_flow_test(flow, events=[{"kind": "button", "id": "no", "title": "No"}])
		self.assertEqual(calls, {"provider": 0, "send": 0, "model": 0, "http": 0})
		after = self.counts()
		self.assertEqual(
			{d: n - before[d] for d, n in after.items() if n != before[d]},
			{
				"Flow Run": 1,
				"Flow Run Event": len(result["events"]),
			},
		)
		self.assertEqual(result["state"], "Completed")

	def test_a_missing_model_key_does_not_matter_because_the_ai_step_gets_a_fake_model(self):
		calls = self.watch()
		g = graph(
			keyword_trigger("go", next="c"),
			step("c", "ask", key="msg", question="Tell me.", input="text", next="a"),
			step(
				"a",
				"ai",
				task="classify",
				instruction="Is the person hot or cold?",
				labels=["hot", "cold"],
				key="temp",
				routes={"hot": "h", "cold": "k"},
			),
			say("h", "A hot one.", next="e"),
			say("k", "A cold one.", next="e"),
			step("e", "end"),
		)
		result = simulator.simulate(g, [{"kind": "text", "text": "very cold today"}])
		self.assertEqual(calls["model"] + calls["http"], 0)
		self.assertEqual(result["answers"]["temp"], "cold")
		self.assertEqual(result["sent"][-1], {"text": "A cold one."})
		self.assertEqual(result["events"][-3]["ai_outcome"], "Classified")
		reply = simulator.simulate(
			graph(
				keyword_trigger("go", next="a"),
				step("a", "ai", instruction="Answer politely.", next="e"),
				step("e", "end"),
			),
			[],
		)
		self.assertEqual(reply["sent"], [{"text": simulation.SIMULATED_ANSWER}])
		self.assertEqual(calls["model"] + calls["http"], 0)

	def test_a_model_given_to_the_dry_run_is_the_one_used(self):
		model = FakeModel("hot")
		g = graph(
			keyword_trigger("go", next="a"),
			step(
				"a",
				"ai",
				task="classify",
				instruction="Hot?",
				labels=["hot", "cold"],
				routes={"hot": "e", "cold": "e"},
				next="e",
			),
			step("e", "end"),
		)
		runner.dry_run(g, model=model)
		self.assertEqual(len(model.requests), 1)

	def test_a_bad_event_is_refused_before_anything_runs(self):
		with self.assertRaises(frappe.ValidationError):
			simulator.simulate(QUALIFY, [{"kind": "teleport"}])
		with self.assertRaises(frappe.ValidationError):
			simulator.simulate(QUALIFY, [], window="sideways")
		with self.assertRaises(frappe.ValidationError):
			simulator.simulate(QUALIFY, [], consent_status="Maybe")
		with self.assertRaises(frappe.ValidationError):
			simulator.simulate(QUALIFY, [{"kind": "time"}])


class TestStop(PanelCase):
	"""SOS-WA-6: a simulated STOP shows what the engine does: the confirmation, the advisor task, the suppression."""

	G: ClassVar[dict] = graph(
		new_lead_trigger("q"),
		step("q", "ask", key="k", question="Interested in the offer?", input="text", next="m"),
		say("m", "Great, thanks.", next="e"),
		step("e", "end"),
	)

	def test_a_stop_shows_the_confirmation_the_task_and_the_suppression(self):
		calls = self.watch()
		before = self.counts()
		result = simulator.simulate(self.G, [{"kind": "stop"}])
		self.assertEqual(calls["send"] + calls["provider"], 0)
		self.assertEqual(self.counts(), before)
		self.assertEqual(result["state"], "Cancelled")
		self.assertEqual(result["failure_reason"], "The person asked to stop.")
		self.assertEqual(result["sent"][-1], {"text": rules.stop_confirmation()})
		self.assertEqual([r["kind"] for r in result["records"]], ["Consent record", "Task", "Suppression"])
		self.assertIn(rules.stop_task_texts()[0], result["records"][1]["summary"])
		self.assertEqual((result["stopped"], result["consent_status"]), (True, consent.OPTED_OUT))
		stopped = result["events"][-1]
		self.assertEqual((stopped["step"], stopped["result"], stopped["rule"]), ("q", "Stopped", "stop"))

	def test_typing_the_word_is_the_same_as_the_stop_button(self):
		typed = simulator.simulate(self.G, [{"kind": "text", "text": "  Stop! "}])
		button = simulator.simulate(self.G, [{"kind": "stop"}])
		for key in ("state", "records", "sent", "stopped"):
			self.assertEqual(typed[key], button[key], key)

	def test_after_a_stop_nothing_unprompted_goes_but_the_person_can_still_be_answered(self):
		g = graph(
			keyword_trigger("info", next="q"),
			step("q", "ask", key="k", question="Which area?", input="text", next="e"),
			step("e", "end"),
		)
		result = simulator.simulate(g, [{"kind": "stop"}, {"kind": "text", "text": "info"}])
		self.assertEqual(result["sent"][-1]["text"], "Which area?")  # a reply to their own message
		self.assertEqual(result["state"], "Waiting")
		unprompted = simulator.simulate(
			graph(new_lead_trigger("m"), say("m", "A new listing.", next="e"), step("e", "end")),
			[],
			stopped=True,
		)
		self.assertEqual(unprompted["sent"], [])
		self.assertEqual(unprompted["state"], "Cancelled")
		self.assertEqual(unprompted["events"][-1]["rule"], "stop")

	def test_start_brings_the_person_back(self):
		result = simulator.simulate(self.G, [{"kind": "stop"}, {"kind": "start"}])
		self.assertEqual((result["stopped"], result["consent_status"]), (False, consent.CONSENTED))

	def test_the_dry_run_ends_where_a_real_run_ends(self):
		"""The same graph, the same STOP: the real engine and the panel give the same steps, results and rules."""
		g = graph(new_lead_trigger("m"), say("m", "A new listing.", next="e"), step("e", "end"))
		_flow, version = self.make_flow(g)
		lead = self.person()
		self.stranger_says("STOP", PERSON)
		real = [(e.step, e.result, e.rule) for e in self.events(self.start(version, lead))]
		fake = [
			(e["step"], e["result"], e.get("rule", ""))
			for e in simulator.simulate(g, [], stopped=True)["events"]
		]
		self.assertEqual(fake, real)


class TestWindow(PanelCase):
	"""SOS-WA-6: the 24 hour window closes in the panel exactly as it does for a customer."""

	G: ClassVar[dict] = graph(
		new_lead_trigger("m"), say("m", "A free text message.", next="e"), step("e", "end")
	)

	def test_free_text_goes_inside_the_window_and_waits_outside_it(self):
		inside = simulator.simulate(self.G, [], window="inside")
		self.assertEqual(inside["sent"], [{"text": "A free text message."}])
		self.assertTrue(inside["window_open"])
		outside = simulator.simulate(self.G, [], window="outside")
		self.assertEqual(outside["sent"], [])
		self.assertEqual((outside["state"], outside["waiting_for"]), ("Waiting", "reply"))
		refused = outside["events"][-1]
		self.assertEqual((refused["result"], refused["rule"]), ("Refused", "window"))
		self.assertFalse(outside["window_open"])

	def test_a_template_fallback_is_sent_outside_the_window(self):
		g = graph(
			new_lead_trigger("m"),
			step(
				"m",
				"send_message",
				content="text",
				text="Free text",
				fallback_template="visit_reminder",
				fallback_parameters=["x"],
				next="e",
			),
			step("e", "end"),
		)
		result = simulator.simulate(g, [], window="outside")
		self.assertEqual(result["sent"], [{"template": "visit_reminder", "parameters": ["x"]}])
		self.assertEqual(result["state"], "Completed")

	def test_time_closes_the_window_and_the_person_writing_opens_it_again(self):
		g = graph(
			new_lead_trigger("w"),
			step("w", "wait", **{"for": "time", "hours": 25}, next="m"),
			say("m", "Still here?", next="e"),
			step("e", "end"),
		)
		waiting = simulator.simulate(g, [], window="inside")
		self.assertEqual((waiting["state"], waiting["waiting_for"]), ("Waiting", "time"))
		late = simulator.simulate(g, [{"kind": "time", "skip_wait": True}], window="inside")
		self.assertEqual(late["sent"], [])
		self.assertEqual(late["events"][-1]["rule"], "window")
		self.assertFalse(late["window_open"])
		back = simulator.simulate(
			g, [{"kind": "time", "skip_wait": True}, {"kind": "text", "text": "hi"}], window="inside"
		)
		self.assertEqual(back["sent"], [{"text": "Still here?"}])
		self.assertEqual(back["state"], "Completed")
		early = simulator.simulate(g, [{"kind": "time", "hours": 2}], window="inside")
		self.assertEqual(early["state"], "Waiting")

	def test_the_dry_run_holds_a_message_where_a_real_run_does(self):
		_flow, version = self.make_flow(self.G)
		lead = self.person()
		self.age_inbound(lead, {"hours": -30})
		real = [(e.step, e.result, e.rule) for e in self.events(self.start(version, lead))]
		fake = [
			(e["step"], e["result"], e.get("rule", ""))
			for e in simulator.simulate(self.G, [], window="outside")["events"]
		]
		self.assertEqual(fake, real)


class TestOtherRules(PanelCase):
	"""SOS-WA-6: rate limits, loop protection, calling hours and consent are the engine's own, in the panel."""

	def test_the_rate_limit_holds_the_next_message(self):
		self.set_limits(per_minute=1)
		g = graph(
			new_lead_trigger("a"), say("a", "One.", next="b"), say("b", "Two.", next="e"), step("e", "end")
		)
		result = simulator.simulate(g, [])
		self.assertEqual(result["sent"], [{"text": "One."}])
		self.assertEqual((result["state"], result["waiting_for"]), ("Waiting", "time"))
		self.assertEqual(result["events"][-1]["rule"], "rate")
		later = simulator.simulate(g, [{"kind": "time", "skip_wait": True}])
		self.assertEqual([m["text"] for m in later["sent"]], ["One.", "Two."])
		self.assertEqual(later["state"], "Completed")

	def test_a_loop_is_stopped_and_handed_to_a_person(self):
		self.set_limits(step_visits=2)
		g = graph(
			keyword_trigger("go", next="q"),
			step("q", "ask", key="k", question="Again?", input="text", next="s"),
			say("s", "Noted.", next="q"),
		)
		result = simulator.simulate(g, [{"kind": "text", "text": f"answer {n}"} for n in range(4)])
		self.assertEqual(result["state"], "Handed off")
		self.assertEqual(result["events"][-1]["rule"], "loop")
		self.assertEqual(result["records"][-1]["kind"], "Hand off")

	def test_a_message_that_repeats_ours_is_taken_for_a_bot(self):
		g = graph(
			keyword_trigger("go", next="q"),
			step(
				"q", "ask", key="k", question="Which area would you like to live in?", input="text", next="e"
			),
			step("e", "end"),
		)
		echo = {"kind": "text", "text": "Which area would you like to live in?"}
		result = simulator.simulate(g, [echo])
		self.assertEqual((result["state"], result["events"][-1]["rule"]), ("Handed off", "loop"))
		automated = simulator.simulate(g, [{"kind": "text", "text": "Out of office", "automated": True}])
		self.assertEqual(automated["state"], "Handed off")

	def test_a_call_outside_the_calling_hours_moves_and_consent_only_warns(self):
		before = hours.get_rule()
		self.addCleanup(hours.save_rule, before["enabled"], before["start"], before["end"], before["days"])
		hours.save_rule(1, "09:00", "21:00", "Mon,Tue,Wed,Thu,Fri,Sat,Sun")
		g = graph(
			new_lead_trigger("c"),
			step("c", "create_follow_up", title="Call the person", in_hours=1, call=True, next="m"),
			say("m", "We will call you.", next="e"),
			step("e", "end"),
		)
		result = simulator.simulate(g, [], now="2026-12-02 22:30:00", consent_status=consent.OPTED_OUT)
		self.assertIn("2026-12-03 09:00", result["records"][0]["summary"])
		call = next(e for e in result["events"] if e["step"] == "c")
		self.assertEqual(call["rule"], "calling_hours")
		self.assertIn("warning only", call["detail"])
		self.assertEqual(result["state"], "Completed")  # consent never blocks
		self.assertEqual(result["sent"], [{"text": "We will call you."}])
		self.assertIn("warning only", result["warnings"][0])

	def test_an_image_has_no_words_and_the_question_is_asked_again(self):
		g = graph(
			keyword_trigger("go", next="q"),
			step("q", "ask", key="k", question="Your name?", input="text", next="e"),
			step("e", "end"),
		)
		result = simulator.simulate(g, [{"kind": "image"}])
		self.assertEqual(result["state"], "Waiting")
		self.assertEqual([m["text"] for m in result["sent"]], ["Your name?", "Your name?"])
		self.assertEqual(result["transcript"][1]["kind"], "image")


class TestRolesAndTestRuns(PanelCase):
	"""SOS-WA-6: who may open the panel, and where a panel run is kept."""

	def setUp(self):
		super().setUp()
		self.flow, self.version = self.make_flow(QUALIFY)

	def test_company_admin_and_sales_manager_may_open_it_and_an_agent_may_not(self):
		for method in ("run_flow_test", "flow_test_options"):
			self.assertEqual(
				set(matrix.MATRIX[f"sellos.whatsapp.flows.api.{method}"]), {COMPANY_ADMIN, SALES_MANAGER}
			)
		for key in ("company_admin", "sales_manager"):
			self.run_as(key, lambda: self.assertEqual(api.run_flow_test(self.flow)["state"], "Waiting"))
			self.assertIn("lead_fields", self.run_as(key, api.flow_test_options))
		for key in ("agent", "client", "channel_partner", "platform_admin"):
			for call in (lambda: api.run_flow_test(self.flow), api.flow_test_options):
				with self.assertRaises(frappe.PermissionError, msg=key):
					self.run_as(key, call)

	def test_a_panel_run_is_marked_test_and_listed_apart_from_real_ones(self):
		as_user("company_admin")
		self.addCleanup(frappe.set_user, "Administrator")
		result = api.run_flow_test(self.flow, events=[{"kind": "button", "id": "yes", "title": "Yes"}])
		run = frappe.get_doc("Flow Run", result["test_run"])
		self.assertEqual((run.is_test, run.lead, run.conversation, run.flow), (1, None, None, self.flow))
		self.assertEqual((run.state, run.current_step), ("Waiting", "n"))
		self.assertEqual(frappe.parse_json(run.answers), {"interest": "Yes"})
		self.assertEqual(api.list_flow_runs(self.flow), [])
		(listed,) = api.list_flow_runs(self.flow, test=1)
		self.assertEqual((listed["name"], listed["is_test"]), (run.name, 1))
		self.assertEqual(frappe.db.count("Flow Run Event", {"run": run.name}), len(result["events"]))

	def test_a_real_run_never_shows_in_the_test_list_and_the_panel_never_moves_a_test_run(self):
		real_flow, version = self.make_flow(
			graph(
				new_lead_trigger("w"),
				step("w", "wait", **{"for": "time", "minutes": 1}, next="e"),
				step("e", "end"),
			)
		)
		lead = self.person()
		real = self.start(version, lead)
		as_user("company_admin")
		self.addCleanup(frappe.set_user, "Administrator")
		self.assertEqual([r["name"] for r in api.list_flow_runs(flow=real_flow, test=0)], [real])
		self.assertEqual(api.list_flow_runs(flow=real_flow, test=1), [])
		result = api.run_flow_test(real_flow)
		self.assertEqual(result["state"], "Waiting")
		self.assertEqual(runner.resume(result["test_run"]), "Waiting")
		self.assertEqual(frappe.db.get_value("Flow Run", result["test_run"], "current_step"), "w")
		self.assertEqual([r["name"] for r in api.list_flow_runs(flow=real_flow, test=0)], [real])

	def test_carrying_on_a_test_run_adds_only_the_new_events(self):
		as_user("company_admin")
		self.addCleanup(frappe.set_user, "Administrator")
		first = api.run_flow_test(self.flow, events=[])
		events = [{"kind": "button", "id": "yes", "title": "Yes"}]
		second = api.run_flow_test(
			self.flow, events=events, test_run=first["test_run"], options={"started_at": first["started_at"]}
		)
		self.assertEqual(second["test_run"], first["test_run"])
		self.assertEqual(frappe.db.count("Flow Run Event", {"run": first["test_run"]}), len(second["events"]))
		self.assertEqual(frappe.db.count("Flow Run", {"flow": self.flow, "is_test": 1}), 1)
		other, _version = self.make_flow(QUALIFY)
		with self.assertRaises(frappe.ValidationError):
			api.run_flow_test(other, test_run=first["test_run"])
		with self.assertRaises(frappe.ValidationError):
			api.run_flow_test(self.flow, test_run="FRN-000000000")

	def test_it_runs_a_draft_and_the_options_reach_the_engine(self):
		as_user("company_admin")
		self.addCleanup(frappe.set_user, "Administrator")
		draft = versions.save_draft(
			self.flow, graph(new_lead_trigger("m"), say("m", "Hello {{name}}", next="e"), step("e", "end"))
		)["name"]
		result = api.run_flow_test(
			self.flow,
			version=draft,
			options={"window": "outside", "consent_status": "Consented", "lead": {"name": "Asha"}},
		)
		self.assertEqual(result["version"], draft)
		self.assertEqual(result["sent"], [])
		self.assertEqual(result["consent_status"], "Consented")
		self.assertEqual(result["lead"]["name"], "Asha")
		with self.assertRaises(frappe.ValidationError):
			api.run_flow_test(self.flow, version="FLV-NOPE")
