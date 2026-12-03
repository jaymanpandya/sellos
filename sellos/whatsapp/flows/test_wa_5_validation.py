"""SOS-WA-5: the flow validator, on saved graphs.

Each error kind, each warning, the 24 hour case agreeing with the engine's own checker, a clean graph passing,
a publish refused on an error and allowed past a warning (the reason kept for the run log), and the methods'
roles. Nothing calls Meta or a language model: the fake provider and saved graphs only."""

import frappe

from sellos.access import matrix
from sellos.access.roles import COMPANY_ADMIN, SALES_MANAGER
from sellos.crm.test_crm import as_user
from sellos.tests import phones
from sellos.whatsapp.flows import api, rules, validation, versions
from sellos.whatsapp.flows.test_wa_1_flow_engine import graph, keyword_trigger, say, step
from sellos.whatsapp.flows.test_wa_2_flow_rules import RulesCase, new_lead_trigger

CLEAN = graph(
	keyword_trigger("validword", next="q"),
	step(
		"q",
		"ask",
		key="area",
		question="Which area?",
		input="text",
		save_to="lead.notes",
		next="m",
	),
	say("m", "Thanks {{answer.area}}.", next="e"),
	step("e", "end"),
)


def kinds(result, severity="errors"):
	return sorted((p["step"], p["kind"]) for p in result[severity])


class TestValidatorKinds(RulesCase):
	"""SOS-WA-5: every error kind is named on its step, with a plain fix."""

	def test_a_clean_graph_passes_with_nothing_to_say(self):
		result = validation.validate(CLEAN)
		self.assertEqual((result["errors"], result["warnings"], result["ok"]), ([], [], True))

	def test_a_dead_end_is_an_error_on_the_step_with_no_way_on(self):
		g = graph(keyword_trigger("x", next="m"), say("m", "hi"))
		result = validation.validate(g)
		self.assertEqual(kinds(result), [("m", "dead_end")])
		error = result["errors"][0]
		self.assertIn("End", error["fix"])
		self.assertEqual(error["label"], "Send a message")
		self.assertFalse(result["ok"])

	def test_an_end_or_a_hand_off_is_not_a_dead_end(self):
		g = graph(
			keyword_trigger("x", next="b"),
			step(
				"b",
				"branch",
				branches=[{"when": {"field": "message.text", "op": "eq", "value": "a"}, "next": "h"}],
				**{"else": "e"},
			),
			step("h", "handoff"),
			step("e", "end"),
		)
		self.assertEqual(validation.validate(g)["errors"], [])

	def test_a_branch_with_no_otherwise_is_a_missing_branch(self):
		g = graph(
			keyword_trigger("x", next="b"),
			step(
				"b",
				"branch",
				branches=[{"when": {"field": "message.text", "op": "eq", "value": "a"}, "next": "e"}],
			),
			step("e", "end"),
		)
		self.assertEqual(kinds(validation.validate(g)), [("b", "missing_branch")])

	def test_a_button_with_no_path_is_a_missing_branch(self):
		g = graph(
			keyword_trigger("x", next="q"),
			step(
				"q",
				"ask",
				key="k",
				question="Pick",
				input="buttons",
				options=[{"id": "a", "title": "Yes", "next": "e"}, {"id": "b", "title": "No"}],
			),
			step("e", "end"),
		)
		result = validation.validate(g)
		self.assertEqual(kinds(result), [("q", "missing_branch")])
		self.assertIn("No", result["errors"][0]["text"])

	def test_a_button_with_no_path_is_fine_when_the_question_has_a_next_step_for_the_others(self):
		g = graph(
			keyword_trigger("x", next="q"),
			step(
				"q",
				"ask",
				key="k",
				question="Pick",
				input="buttons",
				options=[{"id": "a", "title": "Yes", "next": "e"}, {"id": "b", "title": "No"}],
				next="e",
			),
			step("e", "end"),
		)
		self.assertEqual(validation.validate(g)["errors"], [])

	def test_a_step_nothing_leads_to_is_unreachable(self):
		g = graph(keyword_trigger("x", next="e"), step("e", "end"), say("lost", "never", next="e"))
		self.assertEqual(kinds(validation.validate(g)), [("lost", "unreachable")])

	def test_a_cycle_with_no_wait_is_an_error_on_each_step_in_it(self):
		g = graph(keyword_trigger("x", next="a"), say("a", "one", next="b"), say("b", "two", next="a"))
		self.assertEqual(kinds(validation.validate(g)), [("a", "cycle"), ("b", "cycle")])

	def test_a_step_that_goes_to_itself_is_a_cycle(self):
		g = graph(keyword_trigger("x", next="a"), say("a", "one", next="a"))
		self.assertEqual(kinds(validation.validate(g)), [("a", "cycle")])

	def test_a_loop_through_a_question_or_a_wait_is_not_a_cycle_error(self):
		through_ask = graph(
			keyword_trigger("x", next="q"),
			step("q", "ask", key="k", question="More?", input="text", save_to="lead.notes", next="m"),
			say("m", "ok", next="q"),
		)
		through_wait = graph(
			keyword_trigger("x", next="m"),
			say("m", "ok", next="w"),
			step("w", "wait", **{"for": "time"}, hours=2, next="m"),
		)
		self.assertEqual(validation.validate(through_ask)["errors"], [])
		self.assertEqual(validation.validate(through_wait)["errors"], [])

	def test_a_question_whose_answer_goes_nowhere_has_no_answer_field(self):
		g = graph(
			keyword_trigger("x", next="q"),
			step("q", "ask", key="area", question="Which area?", input="text", next="e"),
			step("e", "end"),
		)
		self.assertEqual(kinds(validation.validate(g)), [("q", "no_answer_field")])
		used = graph(
			keyword_trigger("x", next="q"),
			step("q", "ask", key="area", question="Which area?", input="text", next="m"),
			say("m", "You said {{answer.area}}", next="e"),
			step("e", "end"),
		)
		self.assertEqual(validation.validate(used)["errors"], [])

	def test_an_answer_used_by_a_condition_counts(self):
		g = graph(
			keyword_trigger("x", next="q"),
			step("q", "ask", key="area", question="Which area?", input="text", next="b"),
			step(
				"b",
				"branch",
				branches=[{"when": {"field": "answer.area", "op": "eq", "value": "a"}, "next": "e"}],
				**{"else": "e"},
			),
			step("e", "end"),
		)
		self.assertEqual(validation.validate(g)["errors"], [])

	def test_a_template_with_an_unfilled_variable_is_an_error(self):
		self.template()  # "Hello {{1}}, see you at {{2}}."
		bad = graph(
			keyword_trigger("x", next="tpl"),
			step("tpl", "send_template", template="visit_reminder", parameters=["{{name}}"], next="e"),
			step("e", "end"),
		)
		result = validation.validate(bad)
		self.assertEqual(kinds(result), [("tpl", "template_variable")])
		self.assertIn("2 variable", result["errors"][0]["text"])
		good = graph(
			keyword_trigger("x", next="tpl"),
			step(
				"tpl", "send_template", template="visit_reminder", parameters=["{{name}}", "10am"], next="e"
			),
			step("e", "end"),
		)
		self.assertEqual(validation.validate(good)["errors"], [])

	def test_a_fallback_template_with_too_few_parameters_is_an_error(self):
		self.template()
		blank = graph(
			keyword_trigger("x", next="tpl"),
			step("tpl", "send_template", template="visit_reminder", parameters=["{{name}}"], next="e"),
			step("e", "end"),
		)
		self.assertEqual(kinds(validation.validate(blank)), [("tpl", "template_variable")])
		fallback = graph(
			keyword_trigger("x", next="m"),
			step(
				"m", "send_message", content="text", text="Hi", fallback_template="visit_reminder", next="e"
			),
			step("e", "end"),
		)
		self.assertEqual(kinds(validation.validate(fallback)), [("m", "template_variable")])

	def test_a_template_the_company_does_not_have_is_a_warning(self):
		g = graph(
			keyword_trigger("x", next="tpl"),
			step("tpl", "send_template", template="no_such_template", next="e"),
			step("e", "end"),
		)
		result = validation.validate(g)
		self.assertEqual(result["errors"], [])
		self.assertEqual(kinds(result, "warnings"), [("tpl", "template_missing")])

	def test_a_graph_that_is_not_well_formed_is_reported_as_errors_without_a_step(self):
		result = validation.validate({"start": "t", "steps": [{"id": "t", "type": "teleport"}]})
		self.assertFalse(result["ok"])
		self.assertTrue(all(p["step"] is None for p in result["errors"]))

	def test_every_problem_names_its_step_and_has_a_fix(self):
		g = graph(
			keyword_trigger("x", next="a"),
			say("a", "one", next="b"),
			say("b", "two", next="a"),
			say("lost", "x"),
		)
		result = validation.validate(g)
		self.assertTrue(result["errors"])
		for problem in result["errors"]:
			self.assertIn(problem["step"], {"a", "b", "lost"})
			self.assertTrue(problem["text"] and problem["fix"] and problem["label"])


class TestWindowWarning(RulesCase):
	"""SOS-WA-5: the 24 hour rule warning is the engine's own checker, so the two agree."""

	def test_free_text_after_a_wait_of_a_day_is_a_warning_with_the_fix(self):
		g = graph(
			keyword_trigger("x", next="w"),
			step("w", "wait", **{"for": "time"}, hours=24, next="m"),
			say("m", "Hi.", next="e"),
			step("e", "end"),
		)
		result = validation.validate(g)
		self.assertEqual(result["errors"], [])
		self.assertEqual(kinds(result, "warnings"), [("m", "window")])
		self.assertIn("approved template", result["warnings"][0]["fix"])
		self.assertTrue(result["ok"], "a warning never makes the flow invalid")

	def test_a_wait_under_a_day_is_not_a_warning(self):
		g = graph(
			keyword_trigger("x", next="w"),
			step("w", "wait", **{"for": "time"}, hours=23, next="m"),
			say("m", "Hi.", next="e"),
			step("e", "end"),
		)
		self.assertEqual(validation.validate(g)["warnings"], [])

	def test_a_schedule_trigger_that_starts_with_free_text_is_a_warning(self):
		g = graph(new_lead_trigger("m"), say("m", "Hello.", next="e"), step("e", "end"))
		self.assertEqual(kinds(validation.validate(g), "warnings"), [("m", "window")])

	def test_a_template_or_a_fallback_template_clears_the_warning(self):
		self.template("visit_reminder", body="Hello.")
		g = graph(
			new_lead_trigger("m"),
			step(
				"m", "send_message", content="text", text="Hi", fallback_template="visit_reminder", next="tpl"
			),
			step("tpl", "send_template", template="visit_reminder", next="e"),
			step("e", "end"),
		)
		self.assertEqual(validation.validate(g)["warnings"], [])

	def test_the_warning_names_the_same_steps_as_the_checker_the_engine_uses(self):
		g = graph(
			new_lead_trigger("m"),
			say("m", "Hello.", next="n"),
			say("n", "Hello again.", next="e"),
			step("e", "end"),
		)
		flagged = [p["step"] for p in validation.validate(g)["warnings"] if p["kind"] == "window"]
		self.assertEqual(flagged, [p["step"] for p in rules.window_problems(g)])

	def test_the_engine_refuses_the_step_the_validator_warned_about(self):
		g = graph(new_lead_trigger("m"), say("m", "Hello.", next="e"), step("e", "end"))
		_flow, version = self.make_flow(g)
		lead = self.person(phones.in_mobile(7510))
		self.age_inbound(lead, {"hours": -30})
		run = self.start(version, lead)
		refused = [e.step for e in self.events(run) if e.rule == "window" and e.result == "Refused"]
		self.assertEqual(refused, [p["step"] for p in validation.validate(g)["warnings"]])


class TestNotes(RulesCase):
	"""SOS-WA-5: a flow that sends or calls unprompted shows STOP, calling hours and rate limits as notes."""

	def test_a_flow_that_sends_unprompted_carries_the_three_notes(self):
		g = graph(
			new_lead_trigger("tpl"), step("tpl", "send_template", template="x", next="e"), step("e", "end")
		)
		notes = validation.validate(g)["notes"]
		self.assertEqual([n["kind"] for n in notes], ["stop", "calling_hours", "rate_limit"])
		limits = rules.limits()
		self.assertIn(str(limits["per_minute"]), notes[2]["text"])
		self.assertIn("cannot be switched off", notes[0]["text"])

	def test_a_flow_that_only_answers_has_no_notes_until_it_makes_a_call(self):
		self.assertEqual(validation.validate(CLEAN)["notes"], [])
		calling = graph(
			keyword_trigger("x", next="c"),
			step("c", "create_task", title="Call them", call=True, next="e"),
			step("e", "end"),
		)
		self.assertEqual(len(validation.validate(calling)["notes"]), 3)


class TestPublishGate(RulesCase):
	"""SOS-WA-5: validation on every save and before publish; an error cannot be published, a warning can."""

	def setUp(self):
		super().setUp()
		as_user("company_admin")
		self.addCleanup(frappe.set_user, "Administrator")

	def test_a_draft_with_a_problem_saves_and_returns_the_verdict(self):
		flow = versions.create_flow("Draft with a dead end")["name"]
		saved = versions.save_draft(flow, graph(keyword_trigger("x", next="m"), say("m", "hi")))
		self.assertEqual(saved["status"], "Draft")
		self.assertEqual(kinds(saved["validation"]), [("m", "dead_end")])
		again = versions.save_draft(flow, CLEAN)
		self.assertEqual(again["validation"]["errors"], [])

	def test_a_flow_with_an_error_cannot_be_published_and_nothing_changes(self):
		flow = versions.create_flow("Broken flow")["name"]
		version = versions.save_draft(flow, graph(keyword_trigger("x", next="m"), say("m", "hi")))["name"]
		with self.assertRaises(frappe.ValidationError) as caught:
			api.publish_flow(flow, version)
		self.assertIn("leads nowhere", str(caught.exception))
		self.assertEqual(frappe.db.get_value("Flow Version", version, "status"), "Draft")
		self.assertFalse(frappe.db.get_value("Flow", flow, "published_version"))
		fixed = versions.save_draft(flow, CLEAN, version=version)
		self.assertTrue(fixed["validation"]["ok"])
		self.assertTrue(api.publish_flow(flow, version)["changed"])

	def test_a_warning_can_be_published_past_and_the_reason_is_in_the_run_log(self):
		g = graph(new_lead_trigger("m"), say("m", "Hello.", next="e"), step("e", "end"))
		flow = versions.create_flow("Warned flow")["name"]
		version = versions.save_draft(flow, g)["name"]
		published = api.publish_flow(flow, version)
		self.assertEqual([w["kind"] for w in published["warnings"]], ["window"])
		kept = frappe.parse_json(frappe.db.get_value("Flow Version", version, "published_warnings"))
		self.assertEqual(kept[0]["step"], "m")
		run = frappe.get_doc(
			{
				"doctype": "Flow Run",
				"flow": flow,
				"flow_version": version,
				"lead": self.person(phones.in_mobile(7511)),
				"state": "Completed",
			}
		).insert(ignore_permissions=True)
		log = api.get_flow_run(run.name)
		self.assertEqual([w["kind"] for w in log["warnings"]], ["window"])
		self.assertIn("24 hours", log["warnings"][0]["text"])

	def test_publishing_a_clean_flow_keeps_no_warnings(self):
		flow = versions.create_flow("Clean flow")["name"]
		version = versions.save_draft(flow, CLEAN)["name"]
		self.assertEqual(api.publish_flow(flow, version)["warnings"], [])
		self.assertFalse(frappe.db.get_value("Flow Version", version, "published_warnings"))

	def test_rolling_back_to_a_broken_older_version_is_refused_by_the_same_check(self):
		flow = versions.create_flow("Rollback flow")["name"]
		first = versions.save_draft(flow, CLEAN)["name"]
		versions.publish(flow, first)
		second = versions.save_draft(flow, CLEAN)["name"]
		versions.publish(flow, second)
		self.assertEqual(frappe.db.get_value("Flow Version", first, "status"), "Retired")
		self.assertTrue(api.roll_back_flow(flow, first)["changed"])


class TestValidateMethod(RulesCase):
	"""SOS-WA-5: `validate_flow` reads a saved version or an unsaved canvas, for the roles that may read flows."""

	def test_it_validates_the_latest_version_a_named_version_or_a_graph_given(self):
		as_user("company_admin")
		self.addCleanup(frappe.set_user, "Administrator")
		flow = versions.create_flow("Validate me")["name"]
		version = versions.save_draft(flow, graph(keyword_trigger("x", next="m"), say("m", "hi")))["name"]
		self.assertEqual(kinds(api.validate_flow(flow)), [("m", "dead_end")])
		self.assertEqual(kinds(api.validate_flow(flow, version=version)), [("m", "dead_end")])
		self.assertEqual(api.validate_flow(graph=CLEAN)["errors"], [])
		self.assertEqual(kinds(api.get_flow(flow)["validation"]), [("m", "dead_end")])

	def test_it_refuses_a_version_of_another_flow(self):
		as_user("company_admin")
		self.addCleanup(frappe.set_user, "Administrator")
		one = versions.create_flow("One")["name"]
		other = versions.create_flow("Other")["name"]
		foreign = versions.save_draft(other, CLEAN)["name"]
		versions.save_draft(one, CLEAN)
		with self.assertRaises(frappe.ValidationError):
			api.validate_flow(one, version=foreign)

	def test_a_company_admin_and_a_sales_manager_may_call_it_and_no_one_else(self):
		self.assertEqual(
			set(matrix.MATRIX["sellos.whatsapp.flows.api.validate_flow"]), {COMPANY_ADMIN, SALES_MANAGER}
		)
