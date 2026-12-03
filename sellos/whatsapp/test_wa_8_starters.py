"""SOS-WA-8: the starter workflows.

The ten SellOS bots are offered in the builder. Each starter is the bot files the engine runs (one source), is
valid in the validator, carries no company name, project, price or number, and "Use this starter" makes the
company's own Draft flows and never changes or runs the starter. Provisioning loads nothing live. Nothing here
calls Meta or a language model."""

import re
from pathlib import Path

import frappe

from sellos.access import matrix
from sellos.access.roles import COMPANY_ADMIN, SALES_MANAGER
from sellos.crm.test_crm import as_user
from sellos.whatsapp import settings, starters
from sellos.whatsapp.bots import loader
from sellos.whatsapp.flows import validation, versions
from sellos.whatsapp.flows.test_wa_1_flow_engine import FlowCase


class StarterCase(FlowCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")
		# A browser spec leaves copies on the site; set them aside (rolled back) so the names are the test's own.
		frappe.db.sql("update `tabFlow` set archived = 1")

	def own(self, key):
		return {f["flow_name"] for f in starters.starter_graphs(key)}

	def drafts(self, flow):
		return frappe.get_all("Flow Version", filters={"flow": flow}, fields=["status", "graph", "note"])


class TestTheTenStarters(StarterCase):
	"""SOS-WA-8: the gallery lists the ten flows and they are the data the engine runs."""

	def test_there_are_ten_starters_with_a_plain_description_each(self):
		rows = starters.list_starters()
		self.assertEqual([r["number"] for r in rows], list(range(1, 11)))
		self.assertEqual(len({r["key"] for r in rows}), 10)
		for row in rows:
			self.assertGreater(len(row["description"]), 40, row["key"])
			self.assertGreater(row["steps"], 1, row["key"])

	def test_every_bot_file_belongs_to_exactly_one_starter(self):
		self.assertEqual(starters.check_all(), [])
		self.assertEqual(sorted(starters.files_covered()), sorted(p.name for p in loader.fixture_files()))
		self.assertEqual(len(set(starters.files_covered())), len(starters.files_covered()))

	def test_the_starters_are_the_data_the_bots_run(self):
		"""One source: a starter reads the very files `loader.install` puts in the engine (SOS-P6-16, SOS-P6-17)."""
		by_file = {path.name: loader.read(path) for path in loader.fixture_files()}
		for starter in starters.STARTERS:
			for bot in starters.starter_graphs(starter["key"]):
				self.assertEqual(
					{k: v for k, v in bot.items() if k != "file"}, by_file[bot["file"]], bot["file"]
				)
		self.assertEqual(
			[b["name"] for b in loader.read_all()], [by_file[n]["name"] for n in sorted(by_file)]
		)

	def test_each_starter_is_valid_in_the_validator(self):
		for starter in starters.STARTERS:
			for bot in starters.starter_graphs(starter["key"]):
				for template in bot["templates"]:
					if not frappe.db.exists("WhatsApp Template", template["name"]):
						settings.save_whatsapp_template(template["name"], template["body"], status="Pending")
				result = validation.validate(bot["graph"])
				self.assertEqual(result["errors"], [], (bot["file"], result["errors"]))

	def test_no_starter_file_names_a_company_project_price_or_number(self):
		text = "\n".join(
			Path(loader.FOLDER, file).read_text(encoding="utf-8") for file in starters.files_covered()
		)
		text += " ".join(s["description"] for s in starters.STARTERS)
		self.assertIsNone(re.search(r"pandya|realtor", text, re.IGNORECASE))
		self.assertIsNone(re.search(r"(?:₹|\bRs\.?|\bINR)\s*\d", text))
		self.assertIsNone(re.search(r"\+?\d[\d ()-]{8,}\d", text))
		self.assertIsNone(re.search(r"\b\d+\s*(?:lakh|lac|crore|cr)\b", text, re.IGNORECASE))


class TestUseThisStarter(StarterCase):
	"""SOS-WA-8: a copy is the company's own Draft, and the starter stays as it is."""

	def snapshot(self):
		return {file: Path(loader.FOLDER, file).read_bytes() for file in starters.files_covered()}

	def test_a_copy_is_a_draft_flow_of_the_company_that_is_not_live(self):
		as_user("company_admin")
		before = self.snapshot()
		made = starters.use_starter_workflow("lead-qualification")
		flow = frappe.get_doc("Flow", made["flow"])
		self.assertEqual(flow.flow_name, "Lead qualification and routing")
		self.assertEqual(flow.status, "Draft")
		self.assertFalse(flow.published_version)
		self.assertEqual(flow.owner, frappe.session.user)
		rows = self.drafts(flow.name)
		self.assertEqual([r.status for r in rows], ["Draft"])
		self.assertEqual(
			frappe.parse_json(rows[0].graph), starters.starter_graphs("lead-qualification")[0]["graph"]
		)
		self.assertEqual(made["flows"][0]["validation"]["errors"], [])
		self.assertEqual(self.snapshot(), before)  # the starter is unchanged
		self.assertFalse(frappe.get_all("Flow Version", filters={"flow": flow.name, "status": "Published"}))

	def test_a_starter_of_several_flows_copies_each_as_a_draft(self):
		made = starters.use_starter("cold-lead-nurture")
		self.assertEqual(len(made["flows"]), 3)
		for item in made["flows"]:
			self.assertEqual(frappe.db.get_value("Flow", item["flow"], "status"), "Draft")
			self.assertEqual(frappe.db.get_value("Flow Version", item["version"], "status"), "Draft")

	def test_copying_twice_makes_a_second_copy_with_a_new_name_and_changes_the_first_not(self):
		first = starters.use_starter("human-handoff")
		second = starters.use_starter("human-handoff")
		self.assertNotEqual(first["flow"], second["flow"])
		self.assertEqual(frappe.db.get_value("Flow", second["flow"], "flow_name"), "Human handoff (2)")
		self.assertEqual(frappe.db.get_value("Flow", first["flow"], "flow_name"), "Human handoff")

	def test_the_copy_can_be_edited_and_the_starter_does_not_follow(self):
		made = starters.use_starter("seller-intake")
		graph = frappe.parse_json(frappe.db.get_value("Flow Version", made["flows"][0]["version"], "graph"))
		graph["steps"][0]["label"] = "Edited by the company"
		versions.save_draft(made["flow"], graph)
		fresh = starters.starter_graphs("seller-intake")[0]["graph"]
		self.assertNotIn("Edited by the company", frappe.as_json(fresh))

	def test_its_templates_are_added_pending_approval(self):
		starters.use_starter("site-visit-booking")
		for template in starters.starter_graphs("site-visit-booking")[0]["templates"]:
			self.assertEqual(frappe.db.get_value("WhatsApp Template", template["name"], "status"), "Pending")

	def test_an_unknown_starter_is_refused(self):
		with self.assertRaises(frappe.DoesNotExistError):
			starters.use_starter("not-a-starter")


class TestProvisioningAndRoles(StarterCase):
	"""SOS-WA-8: a new company gets the starters with none live, loading again changes nothing, and the roles."""

	def flows(self):
		return frappe.get_all("Flow", pluck="name")

	def test_loading_for_a_new_company_makes_nothing_live_and_again_loads_nothing_twice(self):
		flows_before, versions_before = self.flows(), frappe.db.count("Flow Version")
		self.assertEqual(starters.ensure_loaded(), 10)
		self.assertEqual(starters.ensure_loaded(), 10)
		self.assertEqual(self.flows(), flows_before)
		self.assertEqual(frappe.db.count("Flow Version"), versions_before)
		self.assertEqual(len(starters.list_starters()), 10)

	def test_provisioning_runs_the_loading_step(self):
		source = Path(frappe.get_app_path("sellos", "provisioning", "tenant_setup.py")).read_text(
			encoding="utf-8"
		)
		self.assertIn("starters.ensure_loaded()", source)

	def test_the_matrix_lets_only_a_company_admin_copy_and_a_sales_manager_read(self):
		self.assertEqual(set(matrix.MATRIX["sellos.whatsapp.starters.use_starter_workflow"]), {COMPANY_ADMIN})
		self.assertEqual(
			set(matrix.MATRIX["sellos.whatsapp.starters.list_starter_workflows"]),
			{COMPANY_ADMIN, SALES_MANAGER},
		)

	def test_a_sales_manager_reads_the_gallery_but_cannot_copy(self):
		as_user("sales_manager")
		self.assertEqual(len(starters.list_starter_workflows()), 10)
		with self.assertRaises(frappe.PermissionError):
			starters.use_starter_workflow("welcome-and-consent")

	def test_an_agent_sees_nothing_and_cannot_copy(self):
		as_user("agent")
		for call in (
			starters.list_starter_workflows,
			lambda: starters.use_starter_workflow("welcome-and-consent"),
		):
			with self.assertRaises(frappe.PermissionError):
				call()
