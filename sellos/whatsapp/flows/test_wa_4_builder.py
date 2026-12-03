"""SOS-WA-4: the visual flow builder's server side.

The canvas edits the same Flow Version graph the engine runs. These tests use saved step data and the fake
provider: nothing calls Meta or a language model. The builder's graph (a position and a name on every step)
round trips through a Draft; a Draft never runs; nothing the builder edits can turn off an engine rule; a
Company Admin edits, a Sales Manager reads, an Agent is refused every method the builder calls."""

import json
from typing import ClassVar

import frappe

from sellos.crm.test_crm import as_user
from sellos.whatsapp import settings
from sellos.whatsapp.flows import api, steps
from sellos.whatsapp.flows.test_wa_1_flow_engine import FlowCase, graph, keyword_trigger, say, step

KEYWORD = "builderword"


class TestFlowBuilderServerSide(FlowCase):
	"""SOS-WA-4: what the builder reads and saves."""

	BUILT: ClassVar[dict] = graph(
		{**keyword_trigger(KEYWORD, next="m"), "position": {"x": 80, "y": 80}},
		{**say("m", "Hello {{name}}", next="e"), "position": {"x": 360, "y": 80}, "label": "Greeting"},
		{**step("e", "end"), "position": {"x": 640, "y": 80}},
	)

	def setUp(self):
		super().setUp()
		as_user("company_admin")

	def test_a_company_admin_saves_the_canvas_as_a_draft_and_reads_it_back_with_its_positions(self):
		flow = api.save_flow(flow_name="Canvas flow")["name"]
		saved = api.save_flow_draft(flow, json.dumps(self.BUILT))
		self.assertEqual((saved["status"], saved["number"]), ("Draft", 1))
		read = api.get_flow(flow)
		self.assertEqual(read["version"], saved["name"])
		self.assertEqual(read["graph"]["steps"][1]["position"], {"x": 360, "y": 80})
		self.assertEqual(read["graph"]["steps"][1]["label"], "Greeting")
		again = api.save_flow_draft(flow, self.BUILT, version=saved["name"])
		self.assertEqual(again["name"], saved["name"], "the open draft is edited, not copied")

	def test_a_draft_saved_by_the_builder_never_runs_and_the_published_version_still_does(self):
		flow, published = self.make_flow(self.BUILT)
		changed = json.loads(json.dumps(self.BUILT))
		changed["steps"][1]["text"] = "A draft change"
		api.save_flow_draft(flow, changed)
		lead = self.stranger_says(KEYWORD)
		self.assertEqual(self.run_of(flow).flow_version, published)
		said = self.said(lead)
		self.assertEqual(len(said), 1)
		self.assertTrue(said[0].startswith("Hello "), said)
		self.assertNotIn("A draft change", said[0])

	def test_a_draft_alone_starts_nothing(self):
		flow, _ = self.make_flow(self.BUILT, publish=False)
		self.stranger_says(KEYWORD)
		self.assertEqual(self.runs(flow), [])

	def test_nothing_the_builder_saves_can_carry_an_engine_rule(self):
		flow = api.save_flow(flow_name="Rules flow")["name"]
		for key in ("kill_switch", "ignore_stop", "ignore_window", "rate_limit", "calling_hours"):
			bad = json.loads(json.dumps(self.BUILT))
			bad["steps"][1][key] = True
			with self.assertRaises(frappe.ValidationError, msg=key):
				api.save_flow_draft(flow, bad)
		bad = json.loads(json.dumps(self.BUILT))
		bad["kill_switch"] = 0
		with self.assertRaises(frappe.ValidationError):
			api.save_flow_draft(flow, bad)
		self.assertEqual(frappe.db.get_value("Flow", flow, "kill_switch"), 0)

	def test_the_builder_gets_every_schema_it_edits(self):
		view = api.flow_step_schemas()
		self.assertEqual(set(view["steps"]), set(steps.STEP_TYPES))
		self.assertIn("notes", view["lead_fields_writable"])
		self.assertIn("stage", view["lead_fields_readable"])
		self.assertIn("eq", view["condition_ops"])
		self.assertEqual(set(view["trigger_kinds"]), set(steps.TRIGGER_KINDS))

	def test_the_pickers_read_real_lists_for_both_roles_and_the_agent_list_only_for_the_admin(self):
		settings.save_whatsapp_template("builder_hello", "Hello {{1}}", "en", "Utility", "Approved", 1)
		names = {t["name"] for t in settings.list_whatsapp_templates()}
		self.assertIn("builder_hello", names)
		from sellos.access import teams, users
		from sellos.crm import api as crm_api

		self.assertIn("users", users.list_users())
		as_user("sales_manager")
		self.assertIn("builder_hello", {t["name"] for t in settings.list_whatsapp_templates()})
		self.assertIsInstance(crm_api.list_stages("Buyer"), list)
		self.assertIn("teams", teams.list_teams())
		with self.assertRaises(frappe.PermissionError):
			users.list_users()

	def test_a_sales_manager_reads_the_canvas_and_changes_nothing(self):
		flow = api.save_flow(flow_name="Look only")["name"]
		api.save_flow_draft(flow, self.BUILT)
		as_user("sales_manager")
		self.assertEqual(api.get_flow(flow)["graph"]["start"], "t")
		with self.assertRaises(frappe.PermissionError):
			api.save_flow_draft(flow, self.BUILT)
		with self.assertRaises(frappe.PermissionError):
			api.save_flow(flow_name="Mine")

	def test_an_agent_is_refused_every_method_the_builder_calls(self):
		flow = api.save_flow(flow_name="Not for agents")["name"]
		as_user("agent")
		for call in (
			lambda: api.list_flows(),
			lambda: api.get_flow(flow),
			lambda: api.flow_step_schemas(),
			lambda: api.save_flow(flow_name="x"),
			lambda: api.save_flow_draft(flow, self.BUILT),
		):
			with self.assertRaises(frappe.PermissionError):
				call()

	def test_the_regression_seed_draws_a_flow_through_the_flow_api(self):
		from sellos.tests import ui_fixtures

		flow = ui_fixtures._seed_flow_builder(frappe.session.user)
		self.assertEqual(ui_fixtures._seed_flow_builder(frappe.session.user), flow)
		read = api.get_flow(flow)
		self.assertEqual(read["flow_name"], ui_fixtures.REGRESSION_BUILDER_FLOW)
		self.assertEqual([s["type"] for s in read["graph"]["steps"]], ["trigger", "send_message", "end"])
		self.assertEqual(frappe.db.get_value("Flow Version", read["version"], "status"), "Draft")
		self.assertIsNone(read["published_version"])


class TestRegressionSeedForVersions(FlowCase):
	"""SOS-WA-7: the regression seed makes a published flow with a draft and a test run through the flow API."""

	def test_the_seed_publishes_a_flow_with_a_draft_and_a_test_run(self):
		from sellos.tests import ui_fixtures

		name = f"Seed flow {frappe.generate_hash(length=8)}"  # its own flow: a browser spec may change the shared one
		flow = ui_fixtures._seed_published_flow(frappe.session.user, name)
		self.assertEqual(ui_fixtures._seed_published_flow(frappe.session.user, name), flow)
		read = api.get_flow(flow)
		self.assertEqual(
			[(v["number"], v["status"]) for v in read["versions"]], [(2, "Draft"), (1, "Published")]
		)
		self.assertEqual(read["status"], "Published")
		runs = api.list_flow_runs(flow=flow, test=1)
		self.assertEqual(len(runs), 1)
		self.assertTrue(api.get_flow_run(runs[0]["name"])["events"])
