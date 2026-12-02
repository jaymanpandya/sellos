"""SOS-P3-10: the agent assistant. A scripted fake model makes the tool calls; the assistant answers only through
its query tools, cites the records behind every answer, refuses an unknown building without inventing a figure,
hides party names from every role but the Company Admin, logs every question, and builds the live model only from
the saved Assistant model setting and the encrypted key. No test calls the real model."""

import json
import os
from unittest.mock import patch

import frappe

from sellos.access.roles import COMPANY_ADMIN
from sellos.crm.test_crm import as_user
from sellos.intel import (
	assistant,
	assistant_model,
	assistant_tools,
	comparables_api,
	party_names,
	rates_store,
)
from sellos.intel.test_p3_08_comparables import SALES, MarketCase
from sellos.testing.users import TEST_USERS
from sellos.voice.agent import settings as voice_settings

LOG = "Assistant Question"
ACCESS_LOG = "Party Name Access Log"
INVENTED = "Rs 99,99,99,999"


def calls(*steps):
	"""A script: each step is a list of (tool, input) pairs, and the last is the text of the final answer."""
	script = [
		{"tool_calls": [{"name": n, "input": i} for n, i in step]}
		for step in steps
		if not isinstance(step, str)
	]
	script.append({"text": steps[-1]})
	return script


class AssistantCase(MarketCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(self.restore_switch)
		for n, (day, rate, area, doc_type, description) in enumerate(SALES, start=1):
			self.sale(n, day, rate, area, doc_type, description)
		rates_store.compute_rates()
		self.title = frappe.db.get_value("Building", self.company, "building_name")
		self.asked_before = frappe.db.count(LOG)

	def restore_switch(self):
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Market Data Settings", "comparables_allowed", 1)

	def ask(self, question, script, user="agent"):
		as_user(user)
		model = assistant_model.FakeModel(script)
		return assistant.ask(question, model), model

	def last_log(self):
		frappe.set_user("Administrator")
		return frappe.get_all(LOG, fields=["*"], order_by="creation desc, name desc", limit_page_length=1)[0]


class TestScriptedQuestions(AssistantCase):
	"""SOS-P3-10: a scripted question set with the tool calls each one must make; answers cite records."""

	def test_the_question_set(self):
		cases = [
			(
				"What has the trend been in Known Tower?",
				calls(
					[("find_building", {"name": self.title})],
					[("building_profile", {"building": self.company})],
					"The median rate rose over five years.",
				),
				["find_building", "building_profile"],
				"median rate rose",
			),
			(
				"Show me recent sales in Known Tower",
				calls(
					[("find_building", {"name": self.title})],
					[("recent_sales", {"building": self.company})],
					"The latest sale was 20000 a sq ft.",
				),
				["find_building", "recent_sales"],
				"20000",
			),
		]
		for question, script, tools, text in cases:
			with self.subTest(question=question):
				got, _model = self.ask(question, script)
				self.assertEqual(got["refused"], 0)
				self.assertIn(text, got["answer"])
				self.assertEqual([t["tool"] for t in json.loads(self.last_log()["tools_used"])], tools)

	def test_an_answer_cites_the_records_behind_it(self):
		script = calls(
			[("find_building", {"name": self.title})],
			[("recent_sales", {"building": self.company})],
			"Five sales are registered.",
		)
		got, _model = self.ask("Sales in Known Tower?", script)
		kinds = {(r["doctype"], r["name"]) for r in got["records"]}
		self.assertIn(("Building", self.company), kinds)
		rate_names = {name for doctype, name in kinds if doctype == "Transaction Rate"}
		self.assertEqual(len(rate_names), 5)
		for name in rate_names:
			self.assertTrue(frappe.db.exists("Transaction Rate", name))
		building = next(r for r in got["records"] if r["name"] == self.company)
		self.assertEqual(building["path"], f"/inventory/buildings/{self.company}/market")

	def test_the_model_is_told_what_the_tools_returned(self):
		script = calls(
			[("find_building", {"name": self.title})],
			[("recent_sales", {"building": self.company})],
			"Done.",
		)
		_got, model = self.ask("Sales in Known Tower?", script)
		last = model.seen[-1][-1]["content"][0]
		self.assertEqual(last["type"], "tool_result")
		self.assertIn("registration_document", last["content"])
		self.assertNotIn("records", json.loads(last["content"]))

	def test_a_valuation_question_uses_the_valuation_tool(self):
		script = calls(
			[("find_building", {"name": self.title})],
			[("valuation_range", {"building": self.company, "area_sqft": 800})],
			"Here is the range.",
		)
		got, _model = self.ask("What is an 800 sq ft flat worth in Known Tower?", script)
		again = comparables_api.get_valuation("building", self.company, 800)
		if again["refused"]:
			self.assertEqual(got["refused"], 1)
			self.assertIn(again["reason"], got["answer"])
		else:
			self.assertEqual(got["refused"], 0)
			self.assertGreaterEqual(len(got["records"]), 2)
		self.assertEqual(
			[t["tool"] for t in json.loads(self.last_log()["tools_used"])],
			["find_building", "valuation_range"],
		)


class TestRefusals(AssistantCase):
	"""SOS-P3-10: unknown buildings get a clear refusal, and no figure is invented."""

	def test_an_unknown_building_is_refused_and_no_figure_is_invented(self):
		script = calls(
			[("find_building", {"name": "Nowhere Heights"})],
			f"Nowhere Heights sells at {INVENTED} a flat, up 12 percent.",
		)
		got, _model = self.ask("What is the price in Nowhere Heights?", script)
		self.assertEqual(got["refused"], 1)
		self.assertIn("No building called Nowhere Heights", got["answer"])
		self.assertNotIn("99", got["answer"])
		self.assertNotIn("12", got["answer"])
		self.assertEqual(got["records"], [])
		row = self.last_log()
		self.assertEqual((row["refused"], row["refusal_reason"]), (1, "No records found"))

	def test_a_building_id_that_does_not_exist_is_refused(self):
		script = calls([("building_profile", {"building": "no-such-id"})], f"It is worth {INVENTED}.")
		got, _model = self.ask("Profile?", script)
		self.assertEqual(got["refused"], 1)
		self.assertNotIn("99", got["answer"])

	def test_an_answer_with_no_tool_is_overruled(self):
		got, _model = self.ask("What will prices do next year?", [{"text": f"They reach {INVENTED}."}])
		self.assertEqual(got["refused"], 1)
		self.assertNotIn("99", got["answer"])
		self.assertEqual(got["records"], [])
		self.assertEqual(self.last_log()["refusal_reason"], "No tool was used")

	def test_finding_a_building_is_not_an_answer(self):
		script = calls([("find_building", {"name": self.title})], f"It sells at {INVENTED}.")
		got, _model = self.ask("Price in Known Tower?", script)
		self.assertEqual(got["refused"], 1)
		self.assertNotIn("99", got["answer"])

	def test_a_building_not_linked_to_market_data_is_refused(self):
		bare = self.company_building(f"Bare Tower {self.tag}", "")
		script = calls(
			[("find_building", {"name": f"Bare Tower {self.tag}"})],
			[("building_profile", {"building": bare})],
			f"It sells at {INVENTED}.",
		)
		got, _model = self.ask("Profile of the bare tower?", script)
		self.assertEqual(got["refused"], 1)
		self.assertIn("not linked to market data", got["answer"])
		self.assertNotIn("99,99", got["answer"])

	def test_an_unknown_tool_is_refused(self):
		script = calls([("drop_everything", {})], "Done.")
		got, _model = self.ask("Do something", script)
		self.assertEqual(got["refused"], 1)

	def test_a_blank_or_long_question_is_refused_before_anything_is_logged(self):
		as_user("agent")
		for text in ("   ", "x" * 501):
			with self.assertRaises(frappe.ValidationError):
				assistant.ask(text, assistant_model.FakeModel([]))
		self.assertEqual(frappe.db.count(LOG), self.asked_before)


class TestPartyNames(AssistantCase):
	"""SOS-P3-10: party names are hidden where the role forbids them (SOS-P3-12's rules)."""

	def setUp(self):
		super().setUp()
		self.rid = f"{self.tag}-1"
		self.buyer = f"Buyer {frappe.generate_hash(length=6)}"
		self.seller = f"Seller {frappe.generate_hash(length=6)}"
		party_names.store_party_names(self.rid, self.buyer, self.seller)
		self.addCleanup(frappe.db.delete, "Party Name", {"source_record_id": self.rid})
		self.addCleanup(frappe.db.delete, ACCESS_LOG, {"source_record_id": self.rid})
		self.script = lambda: calls(
			[("party_names", {"document_number": self.rid})], "Names are shown above."
		)

	def test_the_tool_is_offered_only_to_a_company_admin(self):
		for role in ("agent", "sales_manager"):
			_got, model = self.ask("Who bought it?", self.script(), role)
			self.assertNotIn("party_names", model.tools_seen[0], role)
		_got, model = self.ask("Who bought it?", self.script(), "company_admin")
		self.assertIn("party_names", model.tools_seen[0])

	def test_an_agent_who_calls_the_tool_anyway_gets_no_name(self):
		got, model = self.ask("Who bought it?", self.script())
		self.assertEqual(got["refused"], 1)
		self.assertIn("not available", got["answer"])
		everything = json.dumps(model.seen) + json.dumps(got) + json.dumps(self.last_log(), default=str)
		self.assertNotIn(self.buyer, everything)
		self.assertNotIn(self.seller, everything)
		self.assertEqual(frappe.db.count(ACCESS_LOG, {"source_record_id": self.rid}), 0)

	def test_no_other_tool_returns_a_name(self):
		script = calls(
			[("find_building", {"name": self.title})],
			[("building_profile", {"building": self.company}), ("recent_sales", {"building": self.company})],
			"Here.",
		)
		got, model = self.ask("Everything about Known Tower", script, "company_admin")
		everything = json.dumps(model.seen) + json.dumps(got)
		self.assertNotIn(self.buyer, everything)
		self.assertNotIn(self.seller, everything)

	def test_a_company_admin_sees_the_names_and_the_view_is_logged_without_them(self):
		got, model = self.ask("Who bought it?", self.script(), "company_admin")
		self.assertEqual(got["refused"], 0)
		self.assertIn(self.buyer, json.dumps(model.seen))
		self.assertEqual(frappe.db.count(ACCESS_LOG, {"source_record_id": self.rid}), 1)
		row = self.last_log()
		self.assertEqual(row["answer"], assistant.WITHHELD)
		self.assertNotIn(self.buyer, json.dumps(row, default=str))
		self.assertNotIn(self.seller, json.dumps(row, default=str))


class TestQuestionsAreLogged(AssistantCase):
	"""SOS-P3-10: questions are logged, who asked, the tools and the records."""

	def test_a_question_is_logged_with_its_tools_and_records(self):
		script = calls(
			[("find_building", {"name": self.title})],
			[("recent_sales", {"building": self.company})],
			"Five sales.",
		)
		self.ask("Sales in Known Tower?", script)
		row = self.last_log()
		self.assertEqual(frappe.db.count(LOG), self.asked_before + 1)
		self.assertEqual(row["asked_by"], TEST_USERS["agent"]["email"])
		self.assertEqual(row["question"], "Sales in Known Tower?")
		self.assertEqual((row["answer"], row["refused"], row["model"]), ("Five sales.", 0, "fake"))
		self.assertIn(self.company, row["records"])

	def test_a_refused_question_is_logged_too(self):
		self.ask("Nonsense?", [{"text": "I think 5."}])
		self.assertEqual(frappe.db.count(LOG), self.asked_before + 1)
		self.assertEqual(self.last_log()["refused"], 1)

	def test_only_a_company_admin_reads_the_log_and_nobody_deletes_a_row(self):
		self.ask("Nonsense?", [{"text": "x"}])
		name = self.last_log()["name"]
		for role, expected in (("company_admin", True), ("agent", False), ("client", False)):
			frappe.set_user(TEST_USERS[role]["email"])
			self.assertEqual(frappe.has_permission(LOG, "read", doc=name), expected, role)
		frappe.set_user("Administrator")
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc(LOG, name, force=True)


class TestRolesAndLicence(AssistantCase):
	"""SOS-P3-10: who may ask, and the data licence switch."""

	def test_a_client_a_partner_and_the_platform_admin_are_refused(self):
		for role in ("client", "channel_partner", "platform_admin"):
			frappe.set_user(TEST_USERS[role]["email"])
			with self.assertRaises(frappe.PermissionError, msg=role):
				assistant.ask_assistant("Anything?")
		self.assertEqual(frappe.db.count(LOG), self.asked_before)

	def test_the_licence_switch_off_refuses_the_assistant(self):
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Market Data Settings", "comparables_allowed", 0)
		as_user("agent")
		with self.assertRaises(frappe.PermissionError):
			assistant.ask("Anything?", assistant_model.FakeModel([]))

	def test_the_tools_a_role_gets(self):
		agent = {t["name"] for t in assistant_tools.tools_for(["SellOS Agent"])}
		admin = {t["name"] for t in assistant_tools.tools_for([COMPANY_ADMIN])}
		self.assertEqual(admin - agent, {"party_names"})
		self.assertEqual(agent, {"find_building", "building_profile", "recent_sales", "valuation_range"})


class TestTheModelAdapter(AssistantCase):
	"""SOS-P3-10: one adapter, Anthropic, with a fake for tests; the model is the setting Assistant model and the
	key comes from encrypted settings or the environment."""

	def set_model(self, value):
		frappe.set_user("Administrator")
		old = frappe.db.get_single_value("Voice Agent Settings", "assistant_model")
		frappe.db.set_single_value("Voice Agent Settings", "assistant_model", value)
		self.addCleanup(frappe.db.set_single_value, "Voice Agent Settings", "assistant_model", old)

	def live(self):
		"""Let build_model think it is not under the test runner, and put that back."""
		frappe.flags.in_test = False
		self.addCleanup(setattr, frappe.flags, "in_test", True)

	def test_a_test_never_builds_the_real_model_and_the_refusal_is_logged(self):
		with self.assertRaises(assistant_model.ModelError):
			assistant_model.build_model()
		as_user("agent")
		got = assistant.ask("Anything?")
		self.assertEqual(got["refused"], 1)
		self.assertIn("never called by a test", got["answer"])
		self.assertEqual(self.last_log()["model"], "none")

	def test_the_live_model_comes_from_the_setting_and_the_key(self):
		self.live()
		self.set_model("")
		with self.assertRaisesRegex(assistant_model.ModelError, "Assistant model"):
			assistant_model.build_model()
		self.set_model("the-stronger-model-for-the-test")
		with patch.dict(os.environ, {assistant_model.KEY_ENV: "sk-test-not-a-real-key"}):
			model = assistant_model.build_model()
		self.assertEqual((model.name, model.model), ("anthropic", "the-stronger-model-for-the-test"))

	def test_anthropic_sends_the_model_the_key_and_the_tools_and_reads_tool_calls(self):
		sent = []

		def post(url, body, headers):
			sent.append((url, json.loads(body), headers))
			return json.dumps(
				{
					"content": [
						{"type": "text", "text": "Looking."},
						{"type": "tool_use", "id": "tu1", "name": "find_building", "input": {"name": "X"}},
					]
				}
			).encode()

		model = assistant_model.AnthropicModel("sk-test-fake", "m-for-the-test", post=post)
		tools = assistant_tools.tools_for(["SellOS Agent"])
		step = model.step("system text", [{"role": "user", "content": "Q"}], tools)
		url, body, headers = sent[0]
		self.assertEqual(url, "https://api.anthropic.com/v1/messages")
		self.assertEqual((body["model"], body["system"]), ("m-for-the-test", "system text"))
		self.assertEqual([t["name"] for t in body["tools"]], [t["name"] for t in tools])
		self.assertEqual(headers["x-api-key"], "sk-test-fake")
		self.assertNotIn("sk-test-fake", json.dumps(body))
		self.assertEqual(step["tool_calls"], [{"id": "tu1", "name": "find_building", "input": {"name": "X"}}])
		self.assertEqual(step["text"], "Looking.")

	def test_a_provider_failure_is_a_short_safe_message(self):
		from sellos.voice.agent.http import VoiceProviderError

		def post(*_args):
			raise VoiceProviderError("The provider answered HTTP 500.")

		model = assistant_model.AnthropicModel("sk-test-fake", "m", post=post)
		got = None
		as_user("agent")
		try:
			got = assistant.ask("Anything?", model)
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(got["refused"], 1)
		self.assertEqual(got["answer"], "The provider answered HTTP 500.")
		self.assertNotIn("sk-test-fake", json.dumps(self.last_log(), default=str))

	def test_the_assistant_model_is_a_setting_a_company_admin_saves(self):
		self.set_model("")
		as_user("company_admin")
		state = voice_settings.save_voice_agent_settings(assistant_model="  model-for-the-test  ")
		self.assertEqual(state["assistant_model"], "model-for-the-test")
		self.assertEqual(voice_settings.get_voice_agent_settings()["assistant_model"], "model-for-the-test")
		frappe.set_user("Administrator")
		self.assertEqual(assistant_model.model_name(), "model-for-the-test")


class TestTheSeedForTheBrowser(AssistantCase):
	"""SOS-P3-10: the planned fake the browser spec and the regression run use answers as the spec expects."""

	def test_the_planned_fake_cites_the_sales_and_the_assistant_overrules_its_invented_figure(self):
		model = assistant_model.PlannedFakeModel()
		as_user("agent")
		got = assistant.ask(f"What are the recent sales in {self.title}?", model)
		self.assertEqual(got["refused"], 0)
		self.assertIn("5 registered sales", got["answer"])
		self.assertEqual(len(got["records"]), 6)  # the building and its five sales
		got = assistant.ask("What is the price in Gate Nowhere Heights?", assistant_model.PlannedFakeModel())
		self.assertEqual(got["refused"], 1)
		self.assertNotIn("99", got["answer"])

	def test_the_fake_is_built_only_on_a_site_that_allows_tests(self):
		frappe.flags.in_test = False
		self.addCleanup(setattr, frappe.flags, "in_test", True)
		frappe.set_user("Administrator")
		old = frappe.db.get_single_value("Voice Agent Settings", "assistant_model")
		frappe.db.set_single_value("Voice Agent Settings", "assistant_model", "fake")
		self.addCleanup(frappe.db.set_single_value, "Voice Agent Settings", "assistant_model", old)
		with patch.dict(frappe.local.conf, {"allow_tests": 1}):
			self.assertEqual(assistant_model.build_model().name, "fake")
		with patch.dict(frappe.local.conf, {"allow_tests": 0}), self.assertRaises(assistant_model.ModelError):
			assistant_model.build_model()

	def test_the_regression_seed_saves_the_fake_model_through_the_settings_api(self):
		from sellos.tests import ui_fixtures

		frappe.set_user("Administrator")
		old = frappe.db.get_single_value("Voice Agent Settings", "assistant_model")
		self.addCleanup(frappe.db.set_single_value, "Voice Agent Settings", "assistant_model", old)
		frappe.db.set_single_value("Voice Agent Settings", "assistant_model", "")
		ui_fixtures._seed_assistant(TEST_USERS["company_admin"]["email"])
		self.assertEqual(assistant_model.model_name(), "fake")
		self.assertEqual(ui_fixtures.set_assistant_model("x")["previous"], "fake")
		self.assertEqual(assistant_model.model_name(), "x")
