"""SOS-WA-1: the WhatsApp flow engine.

A flow is stored data, a graph of steps, per company and versioned. These tests use the fake provider of
SOS-P6-11 and saved provider payloads: nothing calls Meta or a language model. Every step type runs, every
trigger kind matches, a run waits and resumes, an unknown step, a missing branch and a cycle fail the run
with a plain reason, a flow has one Published version and rolls back, and the roles are the ones in the
permission matrix."""

import json
from datetime import datetime, timedelta
from datetime import time as dtime
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from sellos.access import matrix
from sellos.access.roles import (
	AGENT,
	CHANNEL_PARTNER,
	CLIENT,
	COMPANY_ADMIN,
	PLATFORM_ADMIN,
	SALES_MANAGER,
)
from sellos.crm.test_crm import as_user, email
from sellos.tests import phones
from sellos.whatsapp import conversations, settings
from sellos.whatsapp.base import ProviderError
from sellos.whatsapp.flows import api, runner, steps, triggers, validation, versions
from sellos.whatsapp.meta import MetaCloudProvider
from sellos.whatsapp.test_p6_11_whatsapp import WhatsAppCase, inbound, post

SENDER = phones.in_mobile(7101)
OTHER = phones.in_mobile(7102)
DOCTYPES = ("Flow", "Flow Version", "Flow Run", "Flow Run Event")


def step(step_id, step_type, **values):
	return {"id": step_id, "type": step_type, **values}


def graph(*items):
	return {"start": items[0]["id"], "steps": list(items)}


def keyword_trigger(*keywords, next="s1", **extra):
	return step("t", "trigger", kind="keyword", keywords=list(keywords), next=next, **extra)


def say(step_id, text, next=None):
	return step(step_id, "send_message", content="text", text=text, **({"next": next} if next else {}))


class FlowCase(WhatsAppCase):
	def setUp(self):
		super().setUp()
		# Browser specs (SOS-WA-7) leave committed flows and runs on the site. Switch the flows that were
		# there off for this test (rolled back with it) and leave their runs out of what `runs` reads.
		frappe.db.sql("update `tabFlow` set kill_switch = 1")
		frappe.db.sql("update `tabLead` set archived = 1")  # a schedule flow runs for every live lead
		self._earlier_runs = frappe.get_all("Flow Run", pluck="name")

	def make_flow(self, g, publish=True, name=None, checked=False):
		"""Make a flow and publish it. These tests are about what the engine does at run time, including on a
		graph with a dead end or a loop, which the validator of SOS-WA-5 would refuse to publish; so the
		validator's verdict is skipped here unless `checked` is true (its own tests use `checked=True`)."""
		flow = versions.create_flow(name or f"Flow {frappe.generate_hash(length=8)}")["name"]
		version = versions.save_draft(flow, g)["name"]
		if publish and checked:
			versions.publish(flow, version)
		elif publish:
			with patch.object(validation, "refuse_errors", return_value=[]):
				versions.publish(flow, version)
		return flow, version

	def runs(self, flow=None):
		filters = {"flow": flow} if flow else {}
		if self._earlier_runs:
			filters["name"] = ["not in", self._earlier_runs]
		return frappe.get_all("Flow Run", filters=filters, fields=["*"], order_by="creation asc")

	def run_of(self, flow):
		rows = self.runs(flow)
		self.assertEqual(len(rows), 1, rows)
		run = frappe.get_doc("Flow Run", rows[0].name)
		run.answers = frappe.parse_json(run.answers) if run.answers else {}  # a JSON field reads back as text
		return run

	def said(self, lead):
		return [m.body for m in self.thread(lead) if m.direction == "Outbound"]

	def stranger_says(self, text, sender=SENDER, **extra):
		message = inbound(text, sender)
		if extra:
			message["messages"][0].update(extra)
		self.assertEqual(post(message), ("ok", None))
		return self.lead_of(sender)


class TestStepSchemas(IntegrationTestCase):
	"""SOS-WA-1: each step type has a schema the engine validates on save."""

	GOOD: ClassVar[dict] = {
		"trigger": {"kind": "keyword", "keywords": ["hi"]},
		"send_message": {"content": "text", "text": "Hello {{name}}"},
		"send_template": {"template": "visit_reminder", "parameters": ["{{name}}"]},
		"ask": {"key": "budget", "question": "Budget?", "input": "text"},
		"branch": {"branches": [{"when": {"field": "answer.budget", "op": "gt", "value": 5}, "next": "x"}]},
		"wait": {"for": "time", "hours": 2},
		"update_lead": {"fields": {"notes": "x"}},
		"create_task": {"title": "Call"},
		"create_site_visit": {"project_name": "P", "days_from_now": 1, "at": "10:30"},
		"create_follow_up": {"title": "Call", "in_hours": 4},
		"assign": {"to": "user", "user": "a@example.com"},
		"handoff": {"note": "Please help"},
		"ai": {"instruction": "Answer from the company's data."},
		"end": {},
	}

	def test_every_step_type_is_registered_and_has_a_valid_example(self):
		self.assertEqual(set(steps.STEP_TYPES), set(self.GOOD))
		for kind, values in self.GOOD.items():
			self.assertEqual(steps.validate_step({"id": "a", "type": kind, **values}), [], kind)

	def test_the_schemas_are_returned_as_data_for_the_builder(self):
		view = steps.schema_view()
		self.assertEqual(set(view["steps"]), set(self.GOOD))
		self.assertEqual(set(view["trigger_kinds"]), set(steps.TRIGGER_KINDS))
		self.assertTrue(view["steps"]["end"]["ends"])

	def test_a_bad_step_is_refused_with_a_plain_reason(self):
		bad = [
			({"id": "a", "type": "teleport"}, "unknown type"),
			({"id": "a", "type": "end", "colour": "red"}, "no colour"),
			({"id": "A!", "type": "end"}, "id"),
			({"id": "a", "type": "send_message", "content": "text"}, "needs its words"),
			(
				{"id": "a", "type": "send_message", "content": "image", "link": "http://x.example/a.png"},
				"https",
			),
			({"id": "a", "type": "ask", "key": "k", "question": "q", "input": "buttons"}, "choices"),
			(
				{
					"id": "a",
					"type": "ask",
					"key": "k",
					"question": "q",
					"input": "text",
					"save_to": "lead.phone",
				},
				"own fields",
			),
			({"id": "a", "type": "wait", "for": "time"}, "needs minutes"),
			({"id": "a", "type": "wait", "for": "time", "days": 31}, "out of range"),
			({"id": "a", "type": "trigger", "kind": "keyword"}, "needs keywords"),
			(
				{"id": "a", "type": "trigger", "kind": "stage_change", "keywords": ["x"], "to_stages": ["A"]},
				"no keywords",
			),
			({"id": "a", "type": "update_lead", "fields": {"phone": "1"}}, "may set"),
			(
				{
					"id": "a",
					"type": "branch",
					"branches": [{"when": {"field": "lead.phone", "op": "eq", "value": 1}, "next": "b"}],
				},
				"may read",
			),
			({"id": "a", "type": "create_site_visit", "project_name": "P", "at": "10:00"}, "both"),
			({"id": "a", "type": "assign", "to": "team"}, "needs the team"),
		]
		for step_values, expected in bad:
			problems = " | ".join(steps.validate_step(step_values))
			self.assertIn(expected, problems, step_values)

	def test_a_graph_needs_one_trigger_as_its_start_and_real_references(self):
		ok = graph(step("t", "trigger", kind="new_lead", next="e"), step("e", "end"))
		self.assertEqual(steps.graph_problems(ok), [])
		two = graph(
			step("t", "trigger", kind="new_lead", next="e"),
			step("u", "trigger", kind="new_lead"),
			step("e", "end"),
		)
		self.assertIn("exactly one trigger", " ".join(steps.graph_problems(two)))
		dangling = graph(step("t", "trigger", kind="new_lead", next="gone"))
		self.assertIn("does not exist", " ".join(steps.graph_problems(dangling)))
		not_start = {"start": "e", "steps": ok["steps"]}
		self.assertIn("starts at its trigger", " ".join(steps.graph_problems(not_start)))
		twins = graph(step("t", "trigger", kind="new_lead", next="t"), step("t", "end"))
		self.assertIn("same id", " ".join(steps.graph_problems(twins)))
		self.assertIn("could not be read", steps.graph_problems("{not json")[0])
		with self.assertRaises(frappe.ValidationError):
			steps.check_graph(dangling)

	def test_a_graph_over_the_limit_is_refused(self):
		many = [step(f"s{i}", "end") for i in range(steps.MAX_STEPS)]
		self.assertIn(
			"1 to", " ".join(steps.graph_problems(graph(step("t", "trigger", kind="new_lead"), *many)))
		)


class TestDocTypesAreCode(FlowCase):
	"""SOS-WA-1: the four DocTypes are in the app, never made in the Desk, and nothing is deleted."""

	def test_each_doctype_is_a_file_of_the_app_and_not_custom(self):
		app = Path(frappe.get_app_path("sellos", "sellos", "doctype"))
		for name in DOCTYPES:
			folder = app / frappe.scrub(name)
			self.assertTrue((folder / f"{frappe.scrub(name)}.json").exists(), name)
			meta = frappe.get_meta(name)
			self.assertFalse(meta.custom, name)
			self.assertEqual(meta.module, "SellOS", name)

	def test_no_doctype_is_a_desk_made_one_on_the_site(self):
		for name in frappe.get_all("DocType", filters={"module": "SellOS", "custom": 1}, pluck="name"):
			self.fail(f"{name} was made in the Desk")

	def test_no_doctype_holds_a_company_field_isolation_is_by_site(self):
		for name in DOCTYPES:
			fields = {f.fieldname for f in frappe.get_meta(name).fields}
			self.assertFalse(fields & {"company", "tenant", "site"}, name)

	def test_nothing_is_deleted(self):
		flow, version = self.make_flow(
			graph(step("t", "trigger", kind="new_lead", next="e"), step("e", "end"))
		)
		for doctype, name in (("Flow", flow), ("Flow Version", version)):
			with self.assertRaises(frappe.PermissionError):
				frappe.delete_doc(doctype, name, force=True)

	def test_the_engine_names_no_company_city_project_price_or_number(self):
		folder = Path(__file__).parent
		for path in folder.glob("*.py"):
			if path.name.startswith("test_"):
				continue
			text = path.read_text(encoding="utf-8").lower()
			for word in ("pandya", "mumbai", "thane", "lakh", "crore", "₹", "rera"):
				self.assertNotIn(word, text, f"{path.name}: {word}")


class TestTriggerMatching(IntegrationTestCase):
	"""SOS-WA-1: a trigger match for every trigger kind."""

	def hit(self, trigger, **event):
		trigger = {"id": "t", "type": "trigger", **trigger}
		self.assertEqual(steps.validate_step(trigger), [])
		return triggers.matches(trigger, {"lead": "L", **event})

	def test_keyword_matches_a_whole_message_or_a_phrase_inside_it(self):
		trigger = {"kind": "keyword", "keywords": ["Site Visit"]}
		self.assertTrue(self.hit(trigger, kind="message", text="  site   visit!! "))
		self.assertFalse(self.hit(trigger, kind="message", text="I want a site visit tomorrow"))
		contains = {**trigger, "match": "contains"}
		self.assertTrue(self.hit(contains, kind="message", text="I want a site visit tomorrow"))
		self.assertFalse(self.hit(contains, kind="message", text="websites visited"))
		self.assertFalse(self.hit(trigger, kind="new_lead"))

	def test_intent_matches_the_intent_of_the_message(self):
		trigger = {"kind": "intent", "intents": ["Opt in"]}
		self.assertTrue(self.hit(trigger, kind="message", intent=triggers.intent_key("Opt in")))
		self.assertFalse(self.hit(trigger, kind="message", intent=""))

	def test_button_and_list_replies_match_their_ids_only(self):
		button = {"kind": "button_reply", "reply_ids": ["yes"]}
		listed = {"kind": "list_reply", "reply_ids": ["row_1"]}
		self.assertTrue(self.hit(button, kind="message", reply_kind="button", reply_id="yes"))
		self.assertFalse(self.hit(button, kind="message", reply_kind="list", reply_id="yes"))
		self.assertFalse(self.hit(button, kind="message", reply_kind="button", reply_id="no"))
		self.assertTrue(self.hit(listed, kind="message", reply_kind="list", reply_id="row_1"))

	def test_new_lead_matches_a_source_or_any(self):
		self.assertTrue(self.hit({"kind": "new_lead"}, kind="new_lead", source="Website"))
		portal = {"kind": "new_lead", "sources": ["Portal"]}
		self.assertTrue(self.hit(portal, kind="new_lead", source="Portal"))
		self.assertFalse(self.hit(portal, kind="new_lead", source="Website"))

	def test_stage_change_matches_the_stage_it_moved_to(self):
		trigger = {"kind": "stage_change", "to_stages": ["Won"], "from_stages": ["Negotiation"]}
		self.assertTrue(self.hit(trigger, kind="stage_change", from_stage="Negotiation", to_stage="Won"))
		self.assertFalse(self.hit(trigger, kind="stage_change", from_stage="New", to_stage="Won"))
		self.assertFalse(self.hit(trigger, kind="stage_change", from_stage="Negotiation", to_stage="Lost"))

	def test_schedule_and_mandate_expiry_match_their_own_events(self):
		self.assertTrue(self.hit({"kind": "schedule", "every": "day"}, kind="schedule"))
		self.assertFalse(self.hit({"kind": "schedule", "every": "day"}, kind="message"))
		self.assertTrue(self.hit({"kind": "mandate_expiry", "days_before": 30}, kind="mandate_expiry"))

	def test_a_schedule_is_due_by_the_hour_the_day_at_a_time_and_the_week(self):
		now = frappe.utils.get_datetime("2026-12-01 10:00:00")
		hour, day, week = ({"every": e, "at": "09:00"} for e in ("hour", "day", "week"))
		self.assertTrue(triggers.schedule_due(hour, None, now))
		self.assertFalse(triggers.schedule_due(hour, add_to_date(now, minutes=-30), now))
		self.assertTrue(triggers.schedule_due(hour, add_to_date(now, hours=-1), now))
		self.assertTrue(triggers.schedule_due(day, "2026-11-30 09:00:00", now))
		self.assertFalse(triggers.schedule_due(day, "2026-12-01 09:00:30", now))
		self.assertFalse(triggers.schedule_due({"every": "day", "at": "11:00"}, None, now))
		self.assertFalse(triggers.schedule_due(week, add_to_date(now, days=-6), now))
		self.assertTrue(triggers.schedule_due(week, add_to_date(now, days=-7), now))


class TestRunsEndToEnd(FlowCase):
	"""SOS-WA-1: a message to the company's number starts the published flow, which asks, saves, branches,
	waits for the reply, makes a task and hands the conversation to a human."""

	def test_a_keyword_flow_asks_saves_branches_and_hands_off(self):
		g = graph(
			keyword_trigger("info", next="hello"),
			say("hello", "Hello {{name}}. A few questions.", next="ask_notes"),
			step(
				"ask_notes",
				"ask",
				key="wish",
				question="What are you looking for?",
				input="text",
				save_to="lead.notes",
				next="check",
			),
			step(
				"check",
				"branch",
				branches=[
					{"when": {"field": "answer.wish", "op": "contains", "value": "villa"}, "next": "task"}
				],
				**{"else": "bye"},
			),
			step("task", "create_task", title="Call about {{answer.wish}}", due_in_days=1, next="human"),
			step("human", "handoff", note="Wants {{answer.wish}}", user=email("agent")),
			step("bye", "end"),
		)
		flow, version = self.make_flow(g)
		lead = self.stranger_says("INFO")
		run = self.run_of(flow)
		self.assertEqual((run.state, run.current_step, run.flow_version), ("Waiting", "ask_notes", version))
		self.assertEqual(self.said(lead), ["Hello Meera. A few questions.", "What are you looking for?"])
		self.stranger_says("A VILLA near the sea")
		run = self.run_of(flow)
		self.assertEqual(run.state, "Handed off")
		self.assertEqual(run.answers["wish"], "A VILLA near the sea")
		self.assertEqual(frappe.db.get_value("Lead", lead, "notes"), "A VILLA near the sea")
		tasks = frappe.get_all("Lead Task", filters={"lead": lead}, fields=["title"])
		self.assertEqual([t.title for t in tasks], ["Call about A VILLA near the sea"])
		conversation = frappe.db.get_value(
			"WhatsApp Conversation", {"lead": lead}, ["state", "handed_to"], as_dict=True
		)
		self.assertEqual((conversation.state, conversation.handed_to), ("With a human", email("agent")))
		events = frappe.get_all(
			"Flow Run Event",
			filters={"run": run.name},
			fields=["step", "result"],
			order_by="creation asc, name asc",
		)
		self.assertEqual(
			[(e.step, e.result) for e in events],
			[
				("t", "Done"),
				("hello", "Done"),
				("ask_notes", "Waiting"),
				("ask_notes", "Resumed"),
				("check", "Done"),
				("task", "Done"),
				("human", "Ended"),
			],
		)
		self.assertTrue(run.ended_on)

	def test_the_else_branch_is_taken_when_no_condition_matches(self):
		g = graph(
			keyword_trigger("info", next="ask"),
			step("ask", "ask", key="wish", question="Which?", input="text", next="check"),
			step(
				"check",
				"branch",
				branches=[{"when": {"field": "answer.wish", "op": "eq", "value": "villa"}, "next": "a"}],
				**{"else": "b"},
			),
			say("a", "villa"),
			say("b", "other"),
		)
		g["steps"][-2]["next"] = g["steps"][-1]["next"] = "fin"
		g["steps"].append(step("fin", "end"))
		flow, _version = self.make_flow(g)
		lead = self.stranger_says("info")
		self.stranger_says("flat")
		self.assertEqual(self.said(lead), ["Which?", "other"])
		self.assertEqual(self.run_of(flow).state, "Completed")

	def test_a_message_no_flow_wants_starts_nothing(self):
		self.make_flow(graph(keyword_trigger("info", next="e"), step("e", "end")))
		self.stranger_says("good morning")
		self.assertEqual(self.runs(), [])

	def test_every_matching_flow_starts_and_each_has_one_run(self):
		first, _a = self.make_flow(graph(keyword_trigger("info", next="e"), step("e", "end")))
		second, _b = self.make_flow(graph(keyword_trigger("info", next="e"), step("e", "end")))
		self.stranger_says("info")
		self.assertEqual({r.flow for r in self.runs()}, {first, second})

	def test_a_waiting_run_takes_the_next_message_as_its_answer_and_starts_nothing_else(self):
		flow, _v = self.make_flow(
			graph(
				keyword_trigger("info", next="ask"),
				step("ask", "ask", key="k", question="Name?", input="text", next="e"),
				step("e", "end"),
			)
		)
		other, _v2 = self.make_flow(graph(keyword_trigger("info", next="e"), step("e", "end")))
		lead = self.stranger_says("info")
		self.assertEqual(len(self.runs(other)), 1)
		self.stranger_says("info")  # the answer to the question, and also the trigger word
		self.assertEqual(self.run_of(flow).answers["k"], "info")
		self.assertEqual(len(self.runs(other)), 1)
		self.assertEqual(self.said(lead), ["Name?"])

	def test_a_run_goes_on_with_the_version_it_started_on_after_a_new_publish(self):
		flow, v1 = self.make_flow(
			graph(
				keyword_trigger("info", next="ask"),
				step("ask", "ask", key="k", question="Old question?", input="text", next="old"),
				say("old", "old end", next="e"),
				step("e", "end"),
			)
		)
		lead = self.stranger_says("info")
		v2 = versions.save_draft(
			flow,
			graph(keyword_trigger("info", next="new"), say("new", "new end", next="e"), step("e", "end")),
		)["name"]
		versions.publish(flow, v2)
		self.stranger_says("anything")
		self.assertEqual(self.said(lead), ["Old question?", "old end"])
		self.assertEqual(self.run_of(flow).flow_version, v1)

	def test_a_person_with_the_conversation_gets_no_bot(self):
		flow, _v = self.make_flow(graph(keyword_trigger("info", next="e"), step("e", "end")))
		lead = self.stranger_says("hello")
		conversations.hand_off(frappe.db.get_value("WhatsApp Conversation", {"lead": lead}), email("agent"))
		self.stranger_says("info")
		self.assertEqual(self.runs(flow), [])

	def test_a_stop_cancels_the_waiting_run_and_starts_nothing(self):
		flow, _v = self.make_flow(
			graph(
				keyword_trigger("info", next="ask"),
				step("ask", "ask", key="k", question="Name?", input="text", next="e"),
				step("e", "end"),
			)
		)
		self.make_flow(
			graph(step("t", "trigger", kind="intent", intents=["stop"], next="e"), step("e", "end"))
		)
		self.stranger_says("info")
		self.stranger_says("STOP")
		run = self.run_of(flow)
		self.assertEqual(run.state, "Cancelled")
		self.assertNotIn("k", run.answers)
		self.assertEqual(len(self.runs()), 1)

	def test_a_tapped_button_starts_a_flow_through_the_webhook(self):
		flow, _v = self.make_flow(
			graph(
				step("t", "trigger", kind="button_reply", reply_ids=["book_visit"], next="e"),
				step("e", "end"),
			)
		)
		self.stranger_says("Book a visit", reply_id="book_visit", reply_kind="button")
		self.assertEqual(self.run_of(flow).state, "Completed")
		self.stranger_says("Book a visit", OTHER, reply_id="book_visit", reply_kind="list")
		self.assertEqual(len(self.runs(flow)), 1)

	def test_meta_buttons_and_list_replies_are_read_with_their_ids(self):
		provider = MetaCloudProvider("token", "1234567890")
		for reply, kind in (
			({"button_reply": {"id": "b1", "title": "Yes"}}, "button"),
			({"list_reply": {"id": "r1", "title": "Row"}}, "list"),
		):
			body = json.dumps(
				{
					"object": "whatsapp_business_account",
					"entry": [
						{
							"changes": [
								{
									"value": {
										"metadata": {"phone_number_id": "1234567890"},
										"messages": [
											{
												"id": "wamid.1",
												"from": SENDER[1:],
												"type": "interactive",
												"interactive": reply,
											}
										],
									}
								}
							]
						}
					],
				}
			).encode()
			(message,) = provider.read_webhook(body)
			self.assertEqual(
				(message.raw["reply_kind"], message.raw["reply_id"]), (kind, next(iter(reply.values()))["id"])
			)

	def test_a_new_lead_and_a_stage_change_start_flows(self):
		template = "flow_welcome"
		settings.save_whatsapp_template(template, "Welcome {{1}}", status="Approved")
		new, _a = self.make_flow(
			graph(
				step("t", "trigger", kind="new_lead", sources=["WhatsApp"], next="m"),
				step("m", "send_template", template=template, parameters=["{{name}}"], next="e"),
				step("e", "end"),
			)
		)
		moved, _b = self.make_flow(
			graph(
				step("t", "trigger", kind="stage_change", to_stages=["Contacted"], next="e"), step("e", "end")
			)
		)
		lead = self.stranger_says("hello")  # makes the lead, and the new lead hook starts the flow
		self.assertEqual(self.run_of(new).state, "Completed")
		self.assertEqual(self.said(lead), ["Welcome Meera"])
		self.assertEqual(self.runs(moved), [])
		from sellos.crm import pipeline

		pipeline.move_lead(lead, "Contacted")
		self.assertEqual(self.run_of(moved).lead, lead)

	def test_a_wait_for_a_time_resumes_when_it_is_due_and_not_before(self):
		flow, _v = self.make_flow(
			graph(
				keyword_trigger("info", next="w"),
				step("w", "wait", **{"for": "time"}, hours=2, next="after"),
				say("after", "still there?", next="e"),
				step("e", "end"),
			)
		)
		lead = self.stranger_says("info")
		run = self.run_of(flow)
		self.assertEqual((run.state, run.wait_kind), ("Waiting", "time"))
		self.assertEqual(triggers.resume_due(now_datetime()), [])
		self.assertEqual(self.said(lead), [])
		self.assertEqual(triggers.resume_due(now_datetime() + timedelta(hours=3)), [run.name])
		self.assertEqual(self.said(lead), ["still there?"])
		self.assertEqual(self.run_of(flow).state, "Completed")
		self.assertEqual(triggers.resume_due(now_datetime() + timedelta(hours=9)), [])

	def test_a_wait_for_a_reply_resumes_on_the_next_message(self):
		flow, _v = self.make_flow(
			graph(
				keyword_trigger("info", next="w"),
				step("w", "wait", **{"for": "reply"}, next="after"),
				say("after", "thanks", next="e"),
				step("e", "end"),
			)
		)
		lead = self.stranger_says("info")
		self.assertEqual(self.run_of(flow).wait_kind, "reply")
		self.stranger_says("here I am")
		self.assertEqual(self.run_of(flow).answers["last_reply"], "here I am")
		self.assertEqual(self.said(lead), ["thanks"])

	def test_buttons_route_by_choice_and_a_wrong_answer_asks_again_then_fails(self):
		options = [{"id": "yes", "title": "Yes", "next": "ok"}, {"id": "no", "title": "No"}]
		g = graph(
			keyword_trigger("info", next="ask"),
			step(
				"ask",
				"ask",
				key="go",
				question="Go?",
				input="buttons",
				options=options,
				max_retries=1,
				next="fallback",
			),
			say("ok", "great", next="e"),
			say("fallback", "fine", next="e"),
			step("e", "end"),
		)
		flow, _v = self.make_flow(g)
		lead = self.stranger_says("info")
		self.stranger_says("Yes", reply_id="yes", reply_kind="button")
		self.assertEqual(self.said(lead), ["Go?", "great"])
		self.assertEqual(self.run_of(flow).answers["go"], "Yes")
		# a second person: "No" has no route of its own, so the step's next is taken
		second = self.stranger_says("info", OTHER)
		self.stranger_says("no", OTHER)
		self.assertEqual(self.said(second), ["Go?", "fine"])
		# a third: two wrong answers
		third = self.stranger_says("info", phones.in_mobile(7103))
		self.stranger_says("maybe", phones.in_mobile(7103))
		self.assertEqual(self.said(third), ["Go?", "Go?"])
		self.stranger_says("perhaps", phones.in_mobile(7103))
		failed = [r for r in self.runs(flow) if r.state == "Failed"]
		self.assertEqual(len(failed), 1)
		self.assertIn("did not give an answer", failed[0].failure_reason)

	def test_an_answer_the_lead_refuses_asks_again(self):
		g = graph(
			keyword_trigger("info", next="ask"),
			step(
				"ask",
				"ask",
				key="p",
				question="Kind of property?",
				input="text",
				save_to="lead.property_type",
				max_retries=0,
				next="e",
			),
			step("e", "end"),
		)
		flow, _v = self.make_flow(g)
		self.stranger_says("info")
		self.stranger_says("a castle in the air")
		run = self.run_of(flow)
		self.assertEqual(run.state, "Failed")
		self.assertNotIn("p", run.answers)

	def test_the_list_question_and_the_rich_messages_are_sent_as_their_kind(self):
		g = graph(
			keyword_trigger("info", next="img"),
			step(
				"img",
				"send_message",
				content="image",
				link="https://files.example/a.png",
				text="A picture",
				next="doc",
			),
			step(
				"doc",
				"send_message",
				content="document",
				link="https://files.example/a.pdf",
				filename="a.pdf",
				next="loc",
			),
			step(
				"loc",
				"send_message",
				content="location",
				latitude=19.07,
				longitude=72.87,
				place="Office",
				next="ask",
			),
			step(
				"ask",
				"ask",
				key="pick",
				question="Pick one",
				input="list",
				button="Choose",
				options=[{"id": "a", "title": "Alpha"}, {"id": "b", "title": "Beta"}],
				next="e",
			),
			step("e", "end"),
		)
		self.make_flow(g)
		lead = self.stranger_says("info")
		kinds = [m.kind for m in self.thread(lead) if m.direction == "Outbound"]
		self.assertEqual(kinds, ["Image", "Document", "Location", "List"])
		self.assertEqual(self.said(lead), ["A picture", "a.pdf", "Office", "Pick one"])

	def test_update_lead_follow_up_site_visit_and_assign_use_the_crm(self):
		g = graph(
			keyword_trigger("info", next="upd"),
			step(
				"upd",
				"update_lead",
				fields={"notes": "From the bot for {{name}}"},
				stage="Contacted",
				next="fu",
			),
			step("fu", "create_follow_up", title="Ring {{name}}", in_hours=3, next="sv"),
			step(
				"sv",
				"create_site_visit",
				project_name="Sample Project",
				days_from_now=2,
				at="11:00",
				next="as",
			),
			step("as", "assign", to="user", user=email("agent"), next="e"),
			step("e", "end"),
		)
		flow, _v = self.make_flow(g)
		lead = self.stranger_says("info")
		run = self.run_of(flow)
		self.assertEqual(run.state, "Completed", run.failure_reason)
		values = frappe.db.get_value("Lead", lead, ["notes", "stage", "assigned_to"], as_dict=True)
		self.assertEqual(values.notes, "From the bot for Meera")
		self.assertEqual(
			values.stage, "Site visit booked"
		)  # the booked visit moved it on, by the CRM's own rule
		self.assertEqual(values.assigned_to, email("agent"))
		(task,) = frappe.get_all("Lead Task", filters={"lead": lead}, fields=["title", "due_at"])
		self.assertEqual(task.title, "Ring Meera")
		self.assertTrue(task.due_at)
		(visit,) = frappe.get_all(
			"Site Visit", filters={"lead": lead}, fields=["project_name", "visit_datetime", "agent"]
		)
		self.assertEqual(visit.project_name, "Sample Project")
		self.assertEqual(frappe.utils.get_datetime(visit.visit_datetime).strftime("%H:%M"), "11:00")

	def test_assign_to_a_team_takes_the_teams_next_agent(self):
		g = graph(
			keyword_trigger("info", next="as"),
			step("as", "assign", to="team", team="Any Team", next="e"),
			step("e", "end"),
		)
		flow, _v = self.make_flow(g)
		with patch("sellos.crm.assignment.next_agent", return_value=email("agent")) as picked:
			lead = self.stranger_says("info")
		picked.assert_called_with("Any Team")
		self.assertEqual(frappe.db.get_value("Lead", lead, "assigned_to"), email("agent"))
		self.assertEqual(self.run_of(flow).state, "Completed")

	def test_a_schedule_flow_runs_for_the_leads_it_names_once_per_slot(self):
		settings.save_whatsapp_template("flow_nudge", "Still looking?", status="Approved")
		g = graph(
			step("t", "trigger", kind="schedule", every="day", at="00:00", next="m"),
			step("m", "send_template", template="flow_nudge", next="e"),
			step("e", "end"),
		)
		flow, _v = self.make_flow(g)
		lead = self.stranger_says("hello")
		# A fixed time of day, never the wall clock: a run at 23:35 plus an hour is the next day's 00:00 slot,
		# which is due again (CI run 47167627851 failed this way at 23:35 UTC).
		now = datetime.combine(frappe.utils.getdate(), dtime(10, 0))
		self.assertEqual(len(triggers.run_schedules(now)), 1)
		self.assertEqual(self.said(lead), ["Still looking?"])
		self.assertEqual(triggers.run_schedules(now + timedelta(hours=1)), [])
		self.assertEqual(len(self.runs(flow)), 1)
		# The next day's slot is a new slot and runs again.
		self.assertEqual(len(triggers.run_schedules(now + timedelta(days=1))), 1)

	def test_a_mandate_expiry_flow_starts_once_for_a_mandate_ending_soon(self):
		settings.save_whatsapp_template("flow_mandate", "Your mandate ends soon", status="Approved")
		g = graph(
			step("t", "trigger", kind="mandate_expiry", days_before=30, next="m"),
			step("m", "send_template", template="flow_mandate", next="e"),
			step("e", "end"),
		)
		flow, _v = self.make_flow(g)
		lead = self.stranger_says("hello")
		today = frappe.utils.getdate()
		rows = [
			{
				"name": "MND-A",
				"lead": lead,
				"start_date": add_to_date(today, months=-12, days=20),
				"term_months": 12,
			},
			{"name": "MND-B", "lead": lead, "start_date": add_to_date(today, months=-1), "term_months": 12},
		]
		with patch(
			"frappe.get_all",
			side_effect=lambda *a, **k: [frappe._dict(r) for r in rows]
			if a[:1] == ("Mandate",)
			else _get_all(*a, **k),
		):
			self.assertEqual(len(triggers.run_mandate_expiry()), 1)
			self.assertEqual(triggers.run_mandate_expiry(), [])  # a second tick starts nothing
		self.assertEqual(self.run_of(flow).state, "Completed")


_get_all = frappe.get_all


class TestFailingSafely(FlowCase):
	"""SOS-WA-1: an unknown step, a missing branch and a cycle that never waits fail the run with a plain
	reason, never a crash."""

	def failed(self, g, tamper=None):
		flow, version = self.make_flow(g)
		if tamper:
			tamper(version)
		self.stranger_says("go")
		run = self.run_of(flow)
		self.assertEqual(run.state, "Failed")
		self.assertTrue(run.failure_reason)
		self.assertNotIn("Traceback", run.failure_reason)
		return run

	def test_an_unknown_step_type_fails_the_run(self):
		def tamper(version):
			stored = frappe.parse_json(frappe.db.get_value("Flow Version", version, "graph"))
			stored["steps"][1]["type"] = "teleport"
			frappe.db.set_value("Flow Version", version, "graph", json.dumps(stored))

		run = self.failed(
			graph(keyword_trigger("go", next="x"), say("x", "hi", next="e"), step("e", "end")), tamper
		)
		self.assertIn("type this engine cannot run", run.failure_reason)

	def test_a_branch_with_no_match_and_no_else_fails_the_run(self):
		g = graph(
			keyword_trigger("go", next="b"),
			step(
				"b",
				"branch",
				branches=[{"when": {"field": "answer.k", "op": "eq", "value": "x"}, "next": "e"}],
			),
			step("e", "end"),
		)
		self.assertIn("no branch for this answer", self.failed(g).failure_reason)

	def test_a_step_that_goes_nowhere_fails_the_run(self):
		g = graph(keyword_trigger("go", next="m"), say("m", "hi"))
		self.assertIn("nowhere to go", self.failed(g).failure_reason)

	def test_a_missing_step_fails_the_run(self):
		def tamper(version):
			stored = frappe.parse_json(frappe.db.get_value("Flow Version", version, "graph"))
			stored["steps"] = [stored["steps"][0]]
			frappe.db.set_value("Flow Version", version, "graph", json.dumps(stored))

		g = graph(keyword_trigger("go", next="m"), say("m", "hi", next="e"), step("e", "end"))
		self.assertIn("has no step m", self.failed(g, tamper).failure_reason)

	def test_a_cycle_that_never_waits_fails_the_run_and_one_that_waits_does_not(self):
		g = graph(keyword_trigger("go", next="a"), say("a", "one", next="b"), say("b", "two", next="a"))
		run = self.failed(g)
		self.assertIn("circle", run.failure_reason)
		lead = frappe.db.get_value("Flow Run", run.name, "lead")
		self.assertEqual(self.said(lead), ["one", "two"])  # it stopped when it came back to a

	def test_a_loop_through_a_question_waits_each_round(self):
		g = graph(
			keyword_trigger("go", next="ask"),
			step("ask", "ask", key="k", question="Again?", input="text", next="b"),
			step(
				"b",
				"branch",
				branches=[{"when": {"field": "answer.k", "op": "eq", "value": "again"}, "next": "ask"}],
				**{"else": "e"},
			),
			step("e", "end"),
		)
		flow, _v = self.make_flow(g)
		lead = self.stranger_says("go")
		self.stranger_says("again")
		self.stranger_says("again")
		self.assertEqual(self.run_of(flow).state, "Waiting")
		self.stranger_says("done")
		self.assertEqual(self.run_of(flow).state, "Completed")
		self.assertEqual(self.said(lead), ["Again?"] * 3)

	def test_the_ai_step_with_no_saved_model_key_hands_off_plainly(self):
		"""SOS-WA-3 built the AI step: with no key saved for the model it hands the person to a human."""
		g = graph(
			keyword_trigger("go", next="a"),
			step("a", "ai", instruction="Answer.", next="e"),
			step("e", "end"),
		)
		flow, _version = self.make_flow(g)
		self.stranger_says("go")
		run = self.run_of(flow)
		self.assertEqual(run.state, "Handed off")
		self.assertIn("has not saved a key", run.failure_reason)

	def test_a_step_that_raises_fails_the_run_and_leaves_no_half_done_write(self):
		g = graph(
			keyword_trigger("go", next="v"),
			step("v", "create_site_visit", project_name="Sample", days_from_now=1, at="10:00", next="e"),
			step("e", "end"),
		)
		flow, _v = self.make_flow(g)
		# the visit is saved, then moving the lead raises: the visit must not stay
		with patch("sellos.crm.pipeline.move_lead", side_effect=RuntimeError("boom")):
			lead = self.stranger_says("go")
		run = self.run_of(flow)
		self.assertEqual(run.state, "Failed")
		self.assertIn("could not be run", run.failure_reason)
		self.assertNotIn("boom", run.failure_reason)
		self.assertEqual(frappe.get_all("Site Visit", filters={"lead": lead}), [])

	def test_a_provider_failure_fails_the_run_with_the_providers_reason(self):
		g = graph(keyword_trigger("go", next="m"), say("m", "hi", next="e"), step("e", "end"))
		flow, _v = self.make_flow(g)
		with patch.object(
			conversations,
			"send",
			return_value={
				"sent": False,
				"refused": False,
				"reason": "",
				"error": "WhatsApp is having a problem.",
				"message": None,
			},
		):
			self.stranger_says("go")
		self.assertEqual(self.run_of(flow).failure_reason, "WhatsApp is having a problem.")

	def test_free_text_outside_the_24_hour_window_fails_the_run_plainly(self):
		g = graph(
			step("t", "trigger", kind="schedule", every="hour", next="m"),
			say("m", "hi", next="e"),
			step("e", "end"),
		)
		flow, _v = self.make_flow(g)
		self.stranger_says("hello")
		frappe.db.set_value(
			"WhatsApp Conversation",
			{"lead": self.lead_of(SENDER)},
			"last_inbound_on",
			add_to_date(now_datetime(), hours=-30),
		)
		triggers.run_schedules()
		self.assertIn("24 hour window", self.run_of(flow).failure_reason)


class TestVersions(FlowCase):
	"""SOS-WA-1: exactly one Published version per flow, a Draft never runs, and roll back."""

	G1: ClassVar[dict] = graph(
		keyword_trigger("info", next="m"), say("m", "version one", next="e"), step("e", "end")
	)
	G2: ClassVar[dict] = graph(
		keyword_trigger("info", next="m"), say("m", "version two", next="e"), step("e", "end")
	)

	def published(self, flow):
		return frappe.get_all("Flow Version", filters={"flow": flow, "status": "Published"}, pluck="name")

	def test_a_draft_is_never_run_by_a_real_conversation(self):
		flow, _v = self.make_flow(self.G1, publish=False)
		self.stranger_says("info")
		self.assertEqual(self.runs(flow), [])
		self.assertEqual(frappe.db.get_value("Flow", flow, "status"), "Draft")
		self.assertIsNone(
			runner.start(frappe.db.get_value("Flow Version", {"flow": flow}), self.lead_of(SENDER))
		)

	def test_publishing_makes_one_published_version_and_retires_the_other(self):
		flow, v1 = self.make_flow(self.G1)
		v2 = versions.save_draft(flow, self.G2)
		self.assertEqual((v2["number"], v2["status"]), (2, "Draft"))
		versions.publish(flow, v2["name"])
		self.assertEqual(self.published(flow), [v2["name"]])
		self.assertEqual(frappe.db.get_value("Flow Version", v1, "status"), "Retired")
		flow_doc = frappe.get_doc("Flow", flow)
		self.assertEqual((flow_doc.status, flow_doc.published_version), ("Published", v2["name"]))
		lead = self.stranger_says("info")
		self.assertEqual(self.said(lead), ["version two"])
		self.assertEqual(versions.publish(flow, v2["name"])["changed"], False)

	def test_a_second_published_version_cannot_be_saved_behind_the_engines_back(self):
		flow, _v1 = self.make_flow(self.G1)
		draft = versions.save_draft(flow, self.G2)["name"]
		row = frappe.get_doc("Flow Version", draft)
		row.status = "Published"
		with self.assertRaises(frappe.ValidationError):
			row.save()

	def test_roll_back_publishes_an_older_version_again(self):
		flow, v1 = self.make_flow(self.G1)
		v2 = versions.save_draft(flow, self.G2)["name"]
		versions.publish(flow, v2)
		with self.assertRaises(frappe.ValidationError):
			versions.roll_back(flow, versions.save_draft(flow, self.G1)["name"])  # a draft is not older
		rolled = versions.roll_back(flow, v1)  # a new version with version one's steps (SOS-WA-7)
		self.assertEqual(self.published(flow), [rolled["version"]])
		self.assertEqual(frappe.db.get_value("Flow Version", v2, "status"), "Retired")
		self.assertEqual(frappe.db.get_value("Flow", flow, "published_version"), rolled["version"])
		lead = self.stranger_says("info")
		self.assertEqual(self.said(lead), ["version one"])

	def test_a_published_version_never_changes_and_the_draft_is_the_one_edited(self):
		flow, v1 = self.make_flow(self.G1)
		row = frappe.get_doc("Flow Version", v1)
		row.graph = frappe.as_json(self.G2)
		with self.assertRaises(frappe.ValidationError):
			row.save()
		with self.assertRaises(frappe.ValidationError):
			versions.save_draft(flow, self.G2, version=v1)
		first = versions.save_draft(flow, self.G2)
		again = versions.save_draft(flow, self.G1, note="second thoughts")
		self.assertEqual(first["name"], again["name"])
		self.assertEqual(
			frappe.get_all("Flow Version", filters={"flow": flow}, pluck="number", order_by="number"), [1, 2]
		)

	def test_a_graph_that_fails_its_schemas_is_not_saved_or_published(self):
		flow, _v = self.make_flow(self.G1, publish=False)
		bad = graph(step("t", "trigger", kind="keyword", next="x"), step("x", "teleport"))
		with self.assertRaises(frappe.ValidationError) as caught:
			versions.save_draft(flow, bad)
		self.assertIn("needs keywords", str(caught.exception))
		self.assertIn("unknown type", str(caught.exception))
		row = frappe.get_doc({"doctype": "Flow Version", "flow": flow, "number": 9, "graph": json.dumps(bad)})
		with self.assertRaises(frappe.ValidationError):
			row.insert()

	def test_the_kill_switch_and_archiving_stop_a_flow_and_nothing_is_deleted(self):
		flow, _v = self.make_flow(self.G1)
		versions.set_kill_switch(flow, 1)
		self.stranger_says("info")
		self.assertEqual(self.runs(flow), [])
		versions.set_kill_switch(flow, 0)
		self.stranger_says("info", OTHER)
		self.assertEqual(len(self.runs(flow)), 1)
		versions.set_archived(flow, 1)
		self.assertEqual(frappe.db.get_value("Flow", flow, "status"), "Archived")
		self.stranger_says("info", phones.in_mobile(7104))
		self.assertEqual(len(self.runs(flow)), 1)
		with self.assertRaises(frappe.ValidationError):
			versions.publish(flow, frappe.db.get_value("Flow", flow, "published_version"))
		self.assertTrue(frappe.db.exists("Flow", flow))
		versions.set_archived(flow, 0)
		self.assertEqual(frappe.db.get_value("Flow", flow, "status"), "Published")

	def test_a_waiting_run_of_a_killed_flow_does_not_resume(self):
		flow, _v = self.make_flow(
			graph(
				keyword_trigger("info", next="a"),
				step("a", "ask", key="k", question="Q?", input="text", next="e"),
				step("e", "end"),
			)
		)
		self.stranger_says("info")
		versions.set_kill_switch(flow, 1)
		self.stranger_says("answer")
		# SOS-WA-2: it is not resumed, and it ends at its next step with the reason logged.
		self.assertEqual(self.run_of(flow).state, "Cancelled")


class TestRolesAndMethods(FlowCase):
	"""SOS-WA-1: a Company Admin builds, a Sales Manager reads and runs the test panel, everyone else is refused."""

	G: ClassVar[dict] = graph(
		keyword_trigger("info", next="m"), say("m", "hello {{name}}", next="e"), step("e", "end")
	)
	READ: ClassVar[tuple] = (
		("list_flows", {}),
		("flow_step_schemas", {}),
	)

	def setUp(self):
		super().setUp()
		as_user("company_admin")
		# Browser specs leave committed flows on the site; compare against what was there before this test.
		self.before = [f["name"] for f in api.list_flows(include_archived=1)]
		self.before_live = [f["name"] for f in api.list_flows()]
		self.flow = api.save_flow(flow_name="Admin built")["name"]
		self.version = api.save_flow_draft(self.flow, json.dumps(self.G))["name"]
		api.publish_flow(self.flow, self.version)

	def as_role(self, key):
		as_user(key)

	def test_the_company_admin_builds_edits_publishes_rolls_back_and_archives(self):
		self.assertEqual(api.get_flow(self.flow)["published_version"], self.version)
		second = api.save_flow_draft(self.flow, self.G, note="two")["name"]
		api.publish_flow(self.flow, second)
		rolled = api.roll_back_flow(self.flow, self.version)  # a new version with the old steps (SOS-WA-7)
		self.assertEqual(api.get_flow(self.flow)["published_version"], rolled["version"])
		self.assertEqual(api.set_flow_kill_switch(self.flow, 1)["kill_switch"], 1)
		self.assertEqual(api.save_flow(self.flow, flow_name="Renamed")["flow_name"], "Renamed")
		self.assertEqual(api.archive_flow(self.flow)["status"], "Archived")
		self.assertEqual([f["name"] for f in api.list_flows()], self.before_live)
		self.assertEqual([f["name"] for f in api.list_flows(include_archived=1)], [*self.before, self.flow])
		self.assertEqual(api.list_flow_runs(self.flow), [])

	def test_the_sales_manager_reads_flows_and_tests_but_edits_nothing(self):
		self.as_role("sales_manager")
		self.assertEqual([f["name"] for f in api.list_flows()], [*self.before_live, self.flow])
		detail = api.get_flow(self.flow)
		self.assertEqual(detail["graph"]["start"], "t")
		self.assertIn("send_message", api.flow_step_schemas()["steps"])
		result = api.simulate_flow(self.flow, replies=[], lead={"name": "Test"})
		self.assertEqual(result["state"], "Completed")
		self.assertEqual(result["sent"], [{"text": "hello Test"}])
		for call in (
			lambda: api.save_flow(flow_name="Mine"),
			lambda: api.save_flow_draft(self.flow, self.G),
			lambda: api.publish_flow(self.flow, self.version),
			lambda: api.roll_back_flow(self.flow, self.version),
			lambda: api.set_flow_kill_switch(self.flow, 1),
			lambda: api.archive_flow(self.flow),
			lambda: api.list_flow_runs(),
			lambda: api.get_flow_run("x"),
		):
			with self.assertRaises(frappe.PermissionError):
				call()
		self.assertFalse(frappe.has_permission("Flow", "write", user=email("sales_manager")))
		self.assertTrue(frappe.has_permission("Flow", "read", user=email("sales_manager")))

	def test_an_agent_a_client_a_partner_and_the_platform_admin_cannot_open_or_edit_flows(self):
		for key in ("agent", "client", "channel_partner", "platform_admin"):
			self.as_role(key)
			for call in (
				lambda: api.list_flows(),
				lambda: api.get_flow(self.flow),
				lambda: api.flow_step_schemas(),
				lambda: api.simulate_flow(self.flow),
				lambda: api.save_flow(flow_name="x"),
				lambda: api.publish_flow(self.flow, self.version),
			):
				with self.assertRaises(frappe.PermissionError, msg=key):
					call()
			for doctype in DOCTYPES:
				self.assertFalse(frappe.has_permission(doctype, "read", user=email(key)), (key, doctype))

	def test_the_test_panel_sends_and_writes_nothing_and_runs_a_draft(self):
		draft = api.save_flow_draft(
			self.flow,
			graph(
				step("t", "trigger", kind="new_lead", next="a"),
				step("a", "ask", key="k", question="Your name?", input="text", next="b"),
				step(
					"b",
					"branch",
					branches=[{"when": {"field": "answer.k", "op": "not_empty"}, "next": "m"}],
					**{"else": "e"},
				),
				step("m", "create_task", title="x", next="e"),
				step("e", "end"),
			),
		)["name"]
		before = {
			d: frappe.db.count(d) for d in ("Flow Run", "Flow Run Event", "Lead Task", "WhatsApp Message")
		}
		result = api.simulate_flow(self.flow, version=draft, replies=["Asha"])
		self.assertEqual((result["state"], result["answers"]), ("Completed", {"k": "Asha"}))
		self.assertEqual(result["sent"], [{"text": "Your name?"}])
		self.assertEqual({d: frappe.db.count(d) for d in before}, before)
		self.assertEqual(api.simulate_flow(self.flow, version=draft, replies=[])["state"], "Waiting")
		with self.assertRaises(frappe.ValidationError):
			api.simulate_flow(self.flow, version="FLV-NOPE")

	def test_the_run_log_shows_a_run_and_its_steps_to_a_company_admin(self):
		self.as_role("company_admin")
		self.stranger_says("info")
		(run,) = api.list_flow_runs(self.flow)
		detail = api.get_flow_run(run["name"])
		self.assertEqual(detail["state"], "Completed")
		self.assertEqual([e["step"] for e in detail["events"]], ["t", "m", "e"])

	def test_every_method_is_declared_in_the_matrix_with_these_roles(self):
		admin_only = {COMPANY_ADMIN}
		both = {COMPANY_ADMIN, SALES_MANAGER}
		expected = {
			**{m: both for m in ("list_flows", "get_flow", "flow_step_schemas", "simulate_flow")},
			**{
				m: admin_only
				for m in (
					"save_flow",
					"save_flow_draft",
					"publish_flow",
					"roll_back_flow",
					"set_flow_kill_switch",
					"archive_flow",
					"list_flow_runs",
					"get_flow_run",
				)
			},
		}
		for method, roles in expected.items():
			self.assertEqual(set(matrix.MATRIX[f"sellos.whatsapp.flows.api.{method}"]), roles, method)
		for role in (AGENT, CLIENT, CHANNEL_PARTNER, PLATFORM_ADMIN):
			self.assertFalse(
				[
					m
					for m in matrix.MATRIX
					if m.startswith("sellos.whatsapp.flows.api.") and role in matrix.MATRIX[m]
				]
			)

	def test_the_docs_list_the_flow_methods(self):
		text = (
			Path(frappe.get_app_path("sellos"))
			.parent.joinpath("docs", "permissions.md")
			.read_text(encoding="utf-8")
		)
		for method in ("list_flows", "save_flow_draft", "list_flow_runs", "simulate_flow"):
			self.assertIn(method, text)


class TestRichMessagesAtTheProvider(IntegrationTestCase):
	"""SOS-WA-1: the provider interface carries rich messages, and a provider that cannot says so."""

	def test_the_fake_provider_sends_each_kind(self):
		from sellos.whatsapp.provider import FakeWhatsAppProvider

		provider = FakeWhatsAppProvider("FAKEOK-1", "123")
		for sent in (
			provider.send_media(SENDER, "image", "https://x.example/a.png", "c"),
			provider.send_location(SENDER, 1.5, 2.5, "n", "a"),
			provider.send_interactive(SENDER, "Pick", [{"id": "a", "title": "A"}]),
		):
			self.assertEqual(sent.status, "sent")

	def test_a_provider_with_no_rich_messages_refuses_plainly(self):
		from sellos.whatsapp.base import WhatsAppProvider

		class Plain(WhatsAppProvider):
			def test_connection(self):
				return ""

			def send_text(self, to_number, body):
				return None

			def send_template(self, to_number, template, language, parameters=None):
				return None

			def read_webhook(self, body):
				return []

		with self.assertRaises(ProviderError):
			Plain("t", "1").send_location(SENDER, 1, 2)

	def test_meta_builds_the_rich_payloads(self):
		sent = []

		class Recording(MetaCloudProvider):
			def _send(self, payload):
				sent.append(payload)
				return None

		provider = Recording("token", "123")
		provider.send_media(SENDER, "document", "https://x.example/a.pdf", "cap", "a.pdf")
		provider.send_location(SENDER, 1.5, 2.5, "n", "a")
		provider.send_interactive(SENDER, "Pick", [{"id": "a", "title": "A"}])
		provider.send_interactive(SENDER, "Pick", [{"id": "a", "title": "A"}], "Choose")
		self.assertEqual(
			sent[0]["document"], {"link": "https://x.example/a.pdf", "caption": "cap", "filename": "a.pdf"}
		)
		self.assertEqual(sent[1]["location"]["latitude"], 1.5)
		self.assertEqual(sent[2]["interactive"]["type"], "button")
		self.assertEqual(sent[3]["interactive"]["type"], "list")
		self.assertEqual(sent[3]["interactive"]["action"]["button"], "Choose")
