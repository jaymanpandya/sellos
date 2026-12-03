"""SOS-WA-3: the AI step and the per company AI model.

A fake model returns scripted replies: nothing here calls a real model or Meta. The step answers from the
allowed data only, refuses a number that is not in the data and hands the conversation to a person, classifies
into labels the flow branches on, and takes its fallback path when the model fails. The model setting is saved
per company with its key masked, and only a Company Admin may change it."""

import json
from typing import ClassVar
from unittest.mock import patch

import frappe

from sellos.access.roles import COMPANY_ADMIN
from sellos.config import integration_checks, integrations
from sellos.crm.test_crm import email
from sellos.testing.users import TEST_USERS
from sellos.tests import phones
from sellos.whatsapp import conversations
from sellos.whatsapp.flows import ai_model, ai_step, conditions, runner, steps
from sellos.whatsapp.flows.test_wa_1_flow_engine import FlowCase, graph, keyword_trigger, say, step

PERSON = phones.in_mobile(7301)
KEY = "FAKEOK-ai-model-6f5e4d3c2b1a"
KEY_TAIL = "2b1a"


class FakeModel(ai_model.ModelAdapter):
	"""Returns scripted replies in order. A reply that is an exception is raised. Records every request."""

	def __init__(self, *replies):
		self.replies, self.requests = list(replies), []

	def complete(self, request):
		self.requests.append(request)
		reply = self.replies.pop(0)
		if isinstance(reply, Exception):
			raise reply
		return reply


def ai(step_id="a", next="e", **values):
	values.setdefault("instruction", "Answer from the data.")
	return step(step_id, "ai", next=next, **values)


class AiCase(FlowCase):
	def use(self, *replies):
		model = FakeModel(*replies)
		patcher = patch.object(ai_model, "build_adapter", lambda: model)
		patcher.start()
		self.addCleanup(patcher.stop)
		return model

	def as_admin(self):
		frappe.set_user(TEST_USERS["company_admin"]["email"])
		self.addCleanup(frappe.set_user, "Administrator")

	def inventory(self, price=7500):
		"""A project with a unit and a price list, made through the production API. Returns their names."""
		from sellos.inventory import api

		self.as_admin()
		tag = frappe.generate_hash(length=6)
		api.save_developer({"developer_name": f"WA3 Developer {tag}"})
		project = api.save_project(
			{
				"project_name": f"WA3 Tower {tag}",
				"developer": f"WA3 Developer {tag}",
				"rera_number": "P51800054321",
				"city": "Mumbai",
			}
		)["name"]
		unit = api.save_unit({"project": project, "unit_number": "1201", "carpet_area": 640})["name"]
		frappe.set_user("Administrator")
		price_list = frappe.get_doc(
			{
				"doctype": "Price List",
				"project": project,
				"title": f"WA3 list {tag}",
				"effective_from": "2026-01-01",
				"base_rate": price,
			}
		).insert(ignore_permissions=True)
		return project, unit, price_list.name

	senders = 0

	def word(self):
		"""A trigger word no other flow of this test run uses, so only this flow answers."""
		AiCase.senders += 1
		self._word = f"wa3k{AiCase.senders}"
		return self._word

	def says(self, text):
		"""A new person writes the trigger word and `text`."""
		return self.stranger_says(f"{self._word} {text}", phones.in_mobile(7400 + AiCase.senders))

	def asking(self, instruction_data, text, replies=(), **extra):
		"""One conversation: the person writes `text`, the flow's AI step runs, and the run is returned."""
		model = self.use(*replies)
		AiCase.senders += 1
		word = f"wa3k{AiCase.senders}"
		g = graph(
			keyword_trigger(word, next="a", match="contains"),
			ai("a", "e", **instruction_data, **extra),
			step("e", "end"),
		)
		flow, _version = self.make_flow(g)
		lead = self.stranger_says(f"{word} {text}", phones.in_mobile(7400 + AiCase.senders))
		return flow, lead, model

	def human_has(self, lead):
		conversation = conversations.conversation_for(lead)
		return frappe.db.get_value(conversations.CONVERSATION, conversation, "state")

	def last_event(self, flow, step_id="a"):
		run = self.run_of(flow)
		return frappe.get_all(
			"Flow Run Event",
			filters={"run": run.name, "step": step_id},
			fields=["*"],
			order_by="creation desc, name desc",
			limit=1,
		)[0]


class TestAiStepSchema(AiCase):
	"""SOS-WA-3: the AI step's schema is checked on save."""

	def problems(self, **values):
		return steps.validate_step({"id": "a", "type": "ai", "next": "e", **values})

	def test_an_answer_and_a_classification_are_valid(self):
		self.assertEqual(self.problems(instruction="Answer."), [])
		self.assertEqual(
			self.problems(
				instruction="Sort it.",
				task="classify",
				labels=["hot", "cold"],
				routes={"hot": "x", "cold": "y"},
				data=["lead.configuration", "answer.city"],
				records=[{"doctype": "Project", "name": "P", "fields": ["rera_number"]}],
			),
			[],
		)

	def test_bad_steps_are_refused_in_plain_words(self):
		bad = [
			({}, "needs instruction"),
			({"instruction": "x", "data": ["lead.phone"]}, "not data an AI step may use"),
			({"instruction": "x", "data": ["lead.stage; drop"]}, "not data an AI step may use"),
			(
				{"instruction": "x", "records": [{"doctype": "Lead", "name": "L", "fields": ["phone"]}]},
				"Each record is a type",
			),
			(
				{"instruction": "x", "records": [{"doctype": "Unit", "name": "U", "fields": ["held_by"]}]},
				"no field held_by",
			),
			({"instruction": "x", "task": "classify"}, "2 to 12 labels"),
			({"instruction": "x", "task": "classify", "labels": ["a", "a"]}, "same"),
			(
				{"instruction": "x", "task": "classify", "labels": ["a", "b"], "routes": {"c": "e"}},
				"not one of the labels",
			),
			({"instruction": "x", "labels": ["a", "b"]}, "Only a classification"),
			({"instruction": "x", "on_failure": "reply"}, "needs its words"),
			({"instruction": "x", "fallback_text": "hi"}, "Fixed words"),
		]
		for values, words in bad:
			self.assertTrue(any(words in p for p in self.problems(**values)), (values, words))

	def test_a_label_with_no_route_and_no_next_step_is_refused(self):
		problems = steps.validate_step(
			{"id": "a", "type": "ai", "instruction": "x", "task": "classify", "labels": ["a", "b"]}
		)
		self.assertTrue(any("needs a route" in p or "Every label" in p for p in problems), problems)

	def test_a_route_to_a_step_that_does_not_exist_is_refused_by_the_graph(self):
		problems = steps.graph_problems(
			graph(
				keyword_trigger("hi", next="a"),
				ai("a", "e", task="classify", labels=["a", "b"], routes={"a": "e", "b": "nowhere"}),
				step("e", "end"),
			)
		)
		self.assertTrue(any("nowhere" in p for p in problems), problems)


class TestAnswerInsideTheData(AiCase):
	"""SOS-WA-3: the step answers from the allowed data, and sends the model nothing else."""

	def test_an_answer_inside_the_data_is_sent_and_the_request_holds_only_the_allowed_things(self):
		_project, unit, _list = self.inventory()
		model_reply = "Unit 1201 is Available."
		flow, lead, model = self.asking(
			{"records": [{"doctype": "Unit", "name": unit, "fields": ["unit_number", "status"]}]},
			f"is it available? call me on {PERSON}",
			[model_reply],
		)
		self.assertIn(model_reply, self.said(lead))
		(request,) = model.requests
		self.assertEqual(request.task, "answer")
		self.assertEqual(request.instruction, "Answer from the data.")
		self.assertEqual(
			request.data, {f"Unit:{unit}.unit_number": "1201", f"Unit:{unit}.status": "Available"}
		)
		sent = json.dumps([request.instruction, request.data, request.conversation, request.labels])
		self.assertNotIn(PERSON[-10:], sent)
		self.assertIn("[number hidden]", sent)
		self.assertEqual(self.run_of(flow).state, "Completed")
		self.assertEqual(self.human_has(lead), "Open")

	def test_a_price_in_the_data_may_be_quoted_in_the_companys_own_form(self):
		_project, _unit, price_list = self.inventory(price=7500)
		for reply in ("The rate is 7,500 per sq ft.", "It is 7500 per sq ft."):
			_flow, lead, _model = self.asking(
				{"records": [{"doctype": "Price List", "name": price_list, "fields": ["base_rate"]}]},
				"what is the price?",
				[reply],
			)
			self.assertIn(reply, self.said(lead))

	def test_a_price_not_in_the_data_is_refused_and_handed_off(self):
		_project, _unit, price_list = self.inventory(price=7500)
		for reply in ("It is 9500 per sq ft.", "About 1 crore.", "Around Rs 75 lakh."):
			flow, lead, _model = self.asking(
				{"records": [{"doctype": "Price List", "name": price_list, "fields": ["base_rate"]}]},
				"what is the price?",
				[reply],
			)
			said = self.said(lead)
			self.assertNotIn(reply, said, reply)
			self.assertIn(ai_step.safe_reply(), said)
			self.assertEqual(self.human_has(lead), "With a human", reply)
			event = self.last_event(flow)
			self.assertEqual((event.rule, event.ai_outcome), ("ai", "Reply refused"))
			self.assertEqual(self.run_of(flow).state, "Handed off")

	def test_a_price_question_with_no_price_in_the_data_never_reaches_the_model(self):
		_project, unit, _list = self.inventory()
		flow, lead, model = self.asking(
			{"records": [{"doctype": "Unit", "name": unit, "fields": ["status"]}]},
			"what is the price?",
			["It is 9,500 per sq ft."],
		)
		self.assertEqual(model.requests, [])
		self.assertEqual(self.said(lead), [ai_step.safe_reply()])
		self.assertEqual(self.human_has(lead), "With a human")
		self.assertIn("price", self.last_event(flow).detail)

	def test_an_availability_question_with_no_availability_in_the_data_is_handed_off(self):
		_flow, lead, model = self.asking({"data": ["lead.stage"]}, "is a 2 bhk available?", ["Yes."])
		self.assertEqual(model.requests, [])
		self.assertEqual(self.said(lead), [ai_step.safe_reply()])
		self.assertEqual(self.human_has(lead), "With a human")

	def test_a_legal_or_rera_question_is_handed_off_even_with_data(self):
		project, unit, _list = self.inventory()
		records = [
			{"doctype": "Project", "name": project, "fields": ["project_name"]},
			{"doctype": "Unit", "name": unit, "fields": ["status"]},
		]
		for question in ("is the title clear? ask my lawyer", "can I take legal action", "is there a RERA?"):
			_flow, lead, model = self.asking({"records": records}, question, ["Yes it is fine."])
			self.assertEqual(model.requests, [], question)
			self.assertEqual(self.said(lead), [ai_step.safe_reply()], question)
			self.assertEqual(self.human_has(lead), "With a human", question)

	def test_a_rera_question_is_answered_when_the_rera_number_is_in_the_data(self):
		project, _unit, _list = self.inventory()
		reply = "The RERA number is P51800054321."
		_flow, lead, model = self.asking(
			{"records": [{"doctype": "Project", "name": project, "fields": ["rera_number"]}]},
			"what is the RERA number?",
			[reply],
		)
		self.assertEqual(len(model.requests), 1)
		self.assertIn(reply, self.said(lead))

	def test_the_model_saying_it_cannot_answer_is_handed_off(self):
		flow, lead, _model = self.asking({"data": ["lead.stage"]}, "tell me about the area", ["HANDOFF"])
		self.assertEqual(self.said(lead), [ai_step.safe_reply()])
		self.assertEqual(self.human_has(lead), "With a human")
		self.assertEqual(self.last_event(flow).ai_outcome, "Safe reply")

	def test_the_reply_checker_reads_numbers_and_money_words(self):
		data = {"Price List:x.base_rate": "7500.0", "answer.city": "Mumbai"}
		for reply in ("7500", "7,500", "The rate is 7500 per sq ft", "No numbers here."):
			self.assertEqual(ai_step.reply_problem(reply, data), "", reply)
		for reply in ("7600", "8,000", "1 crore", "7.5 thousand", "seven thousand", "Call 98765"):
			self.assertNotEqual(ai_step.reply_problem(reply, data), "", reply)
		self.assertEqual(ai_step.reply_problem("It is 5000000.", {"x.price": "5000000"}), "")
		self.assertNotEqual(ai_step.reply_problem("About 50 lakh.", {"x.price": "5000000"}), "")
		self.assertEqual(ai_step.reply_problem("About 7 thousand.", {"x.price": "7 thousand"}), "")
		self.assertNotEqual(ai_step.reply_problem("x" * 1001, data), "")


class TestClassification(AiCase):
	"""SOS-WA-3: the step classifies into a fixed list of labels, and the flow branches on the label."""

	ROUTES: ClassVar[dict] = {"hot": "h", "cold": "c"}

	def classify(self, reply, **extra):
		model = self.use(reply)
		g = graph(
			keyword_trigger(self.word(), next="a", match="contains"),
			ai(
				"a",
				"c",
				task="classify",
				labels=["hot", "cold"],
				routes=self.ROUTES,
				instruction="Is the person ready to buy now?",
				key="temperature",
				**extra,
			),
			say("h", "A hot one.", next="e"),
			say("c", "A cold one.", next="e"),
			step("e", "end"),
		)
		flow, _version = self.make_flow(g)
		lead = self.says("I want to buy this week")
		return flow, lead, model

	def test_the_flow_takes_the_branch_of_the_chosen_label(self):
		for reply, said, label in (("hot", "A hot one.", "hot"), ('"Cold".', "A cold one.", "cold")):
			flow, lead, model = self.classify(reply)
			self.assertEqual(self.said(lead), [said])
			run = self.run_of(flow)
			self.assertEqual((run.state, run.answers["temperature"]), ("Completed", label))
			self.assertEqual(model.requests[0].task, "classify")
			self.assertEqual(model.requests[0].labels, ["hot", "cold"])

	def test_a_label_outside_the_list_takes_the_fallback_and_is_logged(self):
		flow, lead, _model = self.classify("lukewarm")
		self.assertEqual(self.human_has(lead), "With a human")
		self.assertEqual(self.said(lead), [])
		event = self.last_event(flow)
		self.assertEqual(event.ai_outcome, "Model failed")
		self.assertIn("did not choose one of the labels", event.detail)

	def test_a_label_without_a_route_goes_to_the_next_step(self):
		model = self.use("cold")
		g = graph(
			keyword_trigger(self.word(), next="a", match="contains"),
			ai("a", "c", task="classify", labels=["hot", "cold"], routes={"hot": "h"}),
			say("h", "A hot one.", next="e"),
			say("c", "The default.", next="e"),
			step("e", "end"),
		)
		_flow, _version = self.make_flow(g)
		lead = self.says("hello")
		self.assertEqual(self.said(lead), ["The default."])
		self.assertEqual(len(model.requests), 1)


class TestFailureTakesTheFallback(AiCase):
	"""SOS-WA-3: a failed, slow or empty model call never breaks a run."""

	def test_a_failing_model_hands_off_with_the_safe_reply_and_the_reason_logged(self):
		for failure in (
			ai_model.ModelError("The AI model did not answer in time."),
			RuntimeError("socket reset " + KEY),
			"   ",
		):
			flow, lead, _model = self.asking({"data": ["lead.stage"]}, "tell me about it", [failure])
			run = self.run_of(flow)
			self.assertEqual(run.state, "Handed off", repr(failure))
			self.assertEqual(self.said(lead), [ai_step.safe_reply()])
			self.assertEqual(self.human_has(lead), "With a human")
			event = self.last_event(flow)
			self.assertEqual((event.rule, event.ai_outcome), ("ai", "Model failed"))
			self.assertNotIn(KEY, event.detail + (run.failure_reason or ""))

	def test_a_failing_model_sends_the_fixed_reply_and_carries_on_when_the_step_says_so(self):
		g = graph(
			keyword_trigger(self.word(), next="a", match="contains"),
			ai("a", "e", on_failure="reply", fallback_text="Our team will write to you soon."),
			step("e", "end"),
		)
		self.use(ai_model.ModelError("The AI model did not answer in time."))
		flow, _version = self.make_flow(g)
		lead = self.says("hello")
		self.assertEqual(self.said(lead), ["Our team will write to you soon."])
		self.assertEqual(self.run_of(flow).state, "Completed")
		self.assertEqual(self.human_has(lead), "Open")
		self.assertIn("did not answer in time", self.last_event(flow).detail)

	def test_no_saved_key_is_a_failure_not_a_crash(self):
		g = graph(keyword_trigger(self.word(), next="a", match="contains"), ai("a", "e"), step("e", "end"))
		flow, _version = self.make_flow(g)
		lead = self.says("hello")
		self.assertEqual(self.run_of(flow).state, "Handed off")
		self.assertIn("has not saved a key", self.last_event(flow).detail)
		self.assertEqual(self.said(lead), [ai_step.safe_reply()])


class TestRunLog(AiCase):
	"""SOS-WA-3: every AI step run is logged with its instruction version, data field names and label."""

	def test_the_event_names_the_version_the_fields_and_the_label_but_no_values(self):
		self.as_admin()
		self.use("hot")
		g = graph(
			keyword_trigger(self.word(), next="a", match="contains"),
			ai(
				"a",
				"e",
				task="classify",
				labels=["hot", "cold"],
				routes={"hot": "e", "cold": "e"},
				data=["lead.notes", "answer.city"],
			),
			step("e", "end"),
		)
		flow, version = self.make_flow(g)
		frappe.set_user("Administrator")
		lead = self.says("hello")
		frappe.db.set_value("Lead", lead, "notes", f"Rang me from {PERSON}")
		event = self.last_event(flow)
		self.assertEqual(event.ai_label, "hot")
		self.assertTrue(event.ai_instruction_version.startswith(f"{version}:"))
		self.assertEqual(event.ai_outcome, "Classified")
		self.assertNotIn(PERSON[-10:], json.dumps(event, default=str))
		from sellos.whatsapp.flows import api

		frappe.set_user(TEST_USERS["company_admin"]["email"])
		events = api.get_flow_run(self.run_of(flow).name)["events"]
		ai_event = next(e for e in events if e["step"] == "a")
		self.assertEqual(ai_event["ai_label"], "hot")

	def test_the_instruction_version_changes_when_the_instruction_does(self):
		first = ai_step.instruction_version({"instruction": "One", "task": "answer"}, "v1")
		again = ai_step.instruction_version({"instruction": "One", "task": "answer"}, "v1")
		second = ai_step.instruction_version({"instruction": "Two", "task": "answer"}, "v1")
		self.assertEqual(first, again)
		self.assertNotEqual(first, second)

	def test_data_values_are_masked_before_a_model_sees_them(self):
		facts = conditions.Facts(answers={"note": f"call {PERSON} or 98 76 54 32 10"})
		data = ai_step.gather({"data": ["answer.note"]}, facts)
		self.assertNotIn(PERSON[-10:], data["answer.note"])
		self.assertEqual(data["answer.note"].count("[number hidden]"), 2)
		self.assertEqual(ai_step.mask_numbers("a budget of 5000000 rupees"), "a budget of 5000000 rupees")

	def test_a_dry_run_asks_the_model_and_sends_nothing(self):
		model = self.use("cold")
		g = graph(
			keyword_trigger(self.word(), next="a", match="contains"),
			ai("a", "c", task="classify", labels=["hot", "cold"], routes={"hot": "h", "cold": "c"}),
			say("h", "A hot one.", next="e"),
			say("c", "A cold one.", next="e"),
			step("e", "end"),
		)
		before = frappe.db.count("WhatsApp Message")
		transcript = runner.dry_run(g, model=model)
		self.assertEqual(transcript["sent"], [{"text": "A cold one."}])
		self.assertEqual(frappe.db.count("WhatsApp Message"), before)
		self.assertEqual(len(model.requests), 1)
		self.assertEqual(transcript["events"][1]["ai_label"], "cold")


class TestTheAdapter(AiCase):
	"""SOS-WA-3: the one adapter interface, against a fake HTTP answer."""

	def request(self):
		return ai_model.ModelRequest(
			task="answer",
			instruction="Be brief.",
			data={"lead.stage": "New"},
			conversation=[
				{"role": "assistant", "text": "Welcome"},
				{"role": "user", "text": "hi"},
				{"role": "user", "text": "price?"},
			],
		)

	def test_the_provider_gets_only_the_instruction_the_data_and_the_conversation(self):
		seen = {}

		def post(url, headers, body):
			seen.update(url=url, headers=headers, body=body)
			return 200, {"content": [{"type": "text", "text": "Hello."}]}

		with patch.object(ai_model, "http_post", post):
			self.assertEqual(
				ai_model.ClaudeAdapter(KEY, "claude-haiku-5-5").complete(self.request()), "Hello."
			)
		body = seen["body"]
		self.assertEqual(set(body), {"model", "max_tokens", "system", "messages"})
		self.assertEqual(body["model"], "claude-haiku-5-5")
		self.assertIn("Be brief.", body["system"])
		self.assertIn("lead.stage: New", body["system"])
		self.assertEqual(body["messages"], [{"role": "user", "content": "hi\nprice?"}])
		self.assertEqual(seen["headers"]["x-api-key"], KEY)

	def test_a_refusal_a_server_error_and_an_empty_answer_raise_a_plain_reason_without_the_key(self):
		for status, body, words in (
			(401, {}, "refused the company's key"),
			(500, {"error": KEY}, "could not answer"),
			(200, {"content": []}, "empty answer"),
		):
			with patch.object(ai_model, "http_post", lambda *_a, status=status, body=body: (status, body)):
				with self.assertRaises(ai_model.ModelError) as caught:
					ai_model.ClaudeAdapter(KEY, "m").complete(self.request())
			self.assertIn(words, str(caught.exception))
			self.assertNotIn(KEY, str(caught.exception))

	def test_a_slow_model_is_a_model_error(self):
		import requests

		def slow(*_args, **_kwargs):
			raise requests.Timeout(KEY)

		with patch("requests.post", slow):
			with self.assertRaises(ai_model.ModelError) as caught:
				ai_model.http_post("https://example.invalid", {}, {})
		self.assertIn("did not answer in time", str(caught.exception))
		self.assertNotIn(KEY, str(caught.exception))


class TestTheModelSetting(AiCase):
	"""SOS-WA-3: the AI model card on the Integrations screen: saved per company, the key masked."""

	def setUp(self):
		super().setUp()
		patcher = patch.dict(frappe.local.conf, {"allow_tests": 1})
		patcher.start()
		self.addCleanup(patcher.stop)
		self.addCleanup(frappe.db.rollback)
		frappe.set_user(TEST_USERS["company_admin"]["email"])
		self.addCleanup(frappe.set_user, "Administrator")

	def card(self):
		return next(c for c in integrations.list_integrations()["providers"] if c["provider"] == "ai")

	def field(self, key):
		return next(f for f in self.card()["fields"] if f["key"] == key)

	def test_the_card_is_listed_with_the_default_model(self):
		card = self.card()
		self.assertEqual(card["title"], "AI model")
		self.assertEqual([f["key"] for f in card["fields"]], ["api_key", "model"])
		self.assertEqual(self.field("model")["hint"], "Default: claude-haiku-5-5")
		self.assertEqual(ai_model.DEFAULT_MODEL, "claude-haiku-5-5")
		self.assertEqual(ai_model.settings(), ("", "claude-haiku-5-5"))

	def test_the_model_and_the_key_are_saved_and_read_back_with_the_key_masked(self):
		integrations.save_integration("ai", {"api_key": KEY, "model": "claude-sonnet-5-5"})
		self.assertEqual(self.field("api_key")["saved"], f"Saved, ending {KEY_TAIL}")
		self.assertEqual(self.field("api_key")["value"], "")
		self.assertEqual(self.field("model")["value"], "claude-sonnet-5-5")
		self.assertEqual(ai_model.settings(), (KEY, "claude-sonnet-5-5"))
		self.assertNotIn(KEY, json.dumps(integrations.list_integrations()))
		stored = frappe.db.get_value(
			"Singles", {"doctype": integrations.STORE, "field": "ai_api_key"}, "value", order_by=None
		)
		self.assertNotEqual(stored, KEY)
		integrations.save_integration("ai", {"api_key": " ", "model": ""})
		self.assertEqual(ai_model.settings(), (KEY, "claude-haiku-5-5"))

	def test_a_bad_model_name_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			integrations.save_integration("ai", {"model": "claude; rm -rf"})

	def test_test_connection_runs_against_the_fake_provider_and_never_a_real_one(self):
		with patch.object(integration_checks, "http_get", side_effect=AssertionError("a real call")):
			self.assertFalse(integrations.check_integration("ai")["ok"])  # nothing saved yet
			integrations.save_integration("ai", {"api_key": KEY})
			good = integrations.check_integration("ai")
			self.assertTrue(good["ok"], good)
			self.assertEqual(good["card"]["status"], "Connected")
			integrations.save_integration("ai", {"api_key": "FAKEBAD-ai-model-0a9b8c7d6e5f"})
			bad = integrations.check_integration("ai")
			self.assertFalse(bad["ok"])
			self.assertEqual(bad["card"]["status"], "Failed")
			self.assertNotIn("0a9b8c7d6e5f", json.dumps(bad))

	def test_the_real_check_asks_the_provider_for_the_named_model_only(self):
		seen = {}

		def get(url, headers=None, params=None):
			seen.update(url=url, headers=headers)
			return 404, {}

		values = {"api_key": "a-real-looking-key-123456", "model": "claude-haiku-5-5"}
		with (
			patch.dict(frappe.local.conf, {"allow_tests": 0}),
			patch.object(integration_checks, "http_get", get),
		):
			with self.assertRaises(integration_checks.CheckFailed) as caught:
				integration_checks.ai(values)
		self.assertTrue(seen["url"].endswith("/models/claude-haiku-5-5"))
		self.assertIn("does not know a model", str(caught.exception))

	def test_only_a_company_admin_may_change_it(self):
		for key, user in TEST_USERS.items():
			if key == "company_admin":
				continue
			frappe.set_user(user["email"])
			with self.assertRaises(frappe.PermissionError, msg=key):
				integrations.save_integration("ai", {"model": "claude-sonnet-5-5"})
			with self.assertRaises(frappe.PermissionError, msg=key):
				integrations.check_integration("ai")
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			integrations.save_integration("ai", {"model": "x"})
		self.assertEqual(COMPANY_ADMIN, "SellOS Company Admin")
		self.assertEqual(email("company_admin"), TEST_USERS["company_admin"]["email"])
