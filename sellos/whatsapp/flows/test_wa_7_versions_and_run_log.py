"""SOS-WA-7: versions, publish, roll back, the kill switch and the run log.

A flow has one live version; a roll back publishes an earlier version again as a new version; a running
conversation finishes on the version it started on; a publish with a validation error is refused and changes
nothing; every publish and roll back leaves an audit row; only a Company Admin changes anything; and the run
log shows each step in order with each refusal's reason, masks phone numbers for anyone but a Company Admin
and is read only. Nothing here calls Meta or a language model."""

from typing import ClassVar

import frappe

from sellos.access import matrix
from sellos.access.roles import COMPANY_ADMIN, SALES_MANAGER
from sellos.crm.test_crm import as_user
from sellos.tests import phones
from sellos.whatsapp.flows import api, versions
from sellos.whatsapp.flows.test_wa_1_flow_engine import FlowCase, graph, keyword_trigger, say, step
from sellos.whatsapp.flows.test_wa_2_flow_rules import RulesCase

ONE = graph(keyword_trigger("info", next="m"), say("m", "version one", next="e"), step("e", "end"))
TWO = graph(keyword_trigger("info", next="m"), say("m", "version two", next="e"), step("e", "end"))
BROKEN = graph(keyword_trigger("info", next="m"), say("m", "leads nowhere"))
ASKS = graph(
	keyword_trigger("info", next="ask"),
	step("ask", "ask", key="phone", question="Your number?", input="text", next="m"),
	say("m", "Thanks, we will call {{answer.phone}}", next="e"),
	step("e", "end"),
)


class VersionCase(FlowCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")

	def live(self, flow):
		return frappe.get_all("Flow Version", filters={"flow": flow, "status": "Published"}, pluck="name")

	def audit(self, flow):
		"""The framework's change rows of the flow that moved its published version."""
		rows = frappe.get_all(
			"Version",
			filters={"ref_doctype": "Flow", "docname": flow},
			fields=["data", "owner"],
			order_by="creation",
		)
		return [r for r in rows if "published_version" in (r.data or "")]


class TestPublishAndRollBack(VersionCase):
	"""SOS-WA-7: publish keeps one live version, roll back makes a new one, and each is audited."""

	def test_publish_makes_the_draft_the_one_live_version_and_keeps_the_old_one(self):
		flow, v1 = self.make_flow(ONE, checked=True)
		v2 = versions.save_draft(flow, TWO)["name"]
		versions.publish(flow, v2)
		self.assertEqual(self.live(flow), [v2])
		self.assertEqual(frappe.db.get_value("Flow Version", v1, "status"), "Retired")
		self.assertEqual(frappe.db.get_value("Flow Version", v1, "graph"), frappe.as_json(ONE))
		self.assertEqual(frappe.db.get_value("Flow Version", v2, "published_by"), frappe.session.user)
		self.assertTrue(frappe.db.get_value("Flow Version", v2, "published_on"))

	def test_roll_back_publishes_an_earlier_version_as_a_new_version(self):
		flow, v1 = self.make_flow(ONE, checked=True)
		v2 = versions.save_draft(flow, TWO)["name"]
		versions.publish(flow, v2)
		rolled = versions.roll_back(flow, v1)
		self.assertEqual(rolled["number"], 3)
		self.assertEqual(rolled["rolled_back_to"], 1)
		self.assertEqual(self.live(flow), [rolled["version"]])
		self.assertEqual(frappe.db.get_value("Flow Version", rolled["version"], "graph"), frappe.as_json(ONE))
		self.assertIn("version 1", frappe.db.get_value("Flow Version", rolled["version"], "note"))
		self.assertEqual(frappe.db.get_value("Flow Version", v1, "status"), "Retired")  # kept as it was
		self.assertEqual(frappe.db.get_value("Flow Version", v2, "status"), "Retired")
		self.assertEqual(frappe.db.get_value("Flow", flow, "published_version"), rolled["version"])
		lead = self.stranger_says("info")
		self.assertEqual(self.said(lead), ["version one"])

	def test_roll_back_refuses_a_draft_and_the_live_version(self):
		flow, v1 = self.make_flow(ONE, checked=True)
		draft = versions.save_draft(flow, TWO)["name"]
		for target in (draft, v1):
			with self.assertRaises(frappe.ValidationError):
				versions.roll_back(flow, target)
		self.assertEqual(self.live(flow), [v1])

	def test_a_running_conversation_finishes_on_the_version_it_started_on(self):
		flow, v1 = self.make_flow(ASKS, checked=True)
		lead = self.stranger_says("info")
		v2 = versions.save_draft(
			flow,
			graph(keyword_trigger("info", next="m"), say("m", "new wording", next="e"), step("e", "end")),
		)["name"]
		versions.publish(flow, v2)
		versions.roll_back(flow, v1)
		self.stranger_says(phones.in_mobile(7201))
		self.assertEqual(self.said(lead)[0], "Your number?")
		self.assertTrue(self.said(lead)[1].startswith("Thanks, we will call"))
		self.assertEqual(self.run_of(flow).flow_version, v1)

	def test_a_publish_with_a_validation_error_is_refused_and_changes_nothing(self):
		flow, v1 = self.make_flow(ONE, checked=True)
		bad = versions.save_draft(flow, BROKEN)["name"]
		self.assertTrue(api.validate_flow(flow, bad)["errors"])
		with self.assertRaises(frappe.ValidationError):
			versions.publish(flow, bad)
		self.assertEqual(self.live(flow), [v1])
		self.assertEqual(frappe.db.get_value("Flow Version", bad, "status"), "Draft")
		self.assertEqual(len(self.audit(flow)), 1)  # only the first publish

	def test_every_publish_and_roll_back_is_audited_with_who_and_when(self):
		flow, v1 = self.make_flow(ONE, checked=True)
		self.assertEqual(len(self.audit(flow)), 1)
		v2 = versions.save_draft(flow, TWO)["name"]
		versions.publish(flow, v2)
		versions.roll_back(flow, v1)
		rows = self.audit(flow)
		self.assertEqual(len(rows), 3)
		self.assertTrue(all(r.owner == frappe.session.user for r in rows))
		self.assertIn(v2, rows[1].data)
		versions.publish(flow, frappe.db.get_value("Flow", flow, "published_version"))  # no change, no row
		self.assertEqual(len(self.audit(flow)), 3)


class TestKillSwitch(VersionCase):
	"""SOS-WA-7: the flow's kill switch shows its state and who last changed it."""

	def test_the_switch_stores_who_and_when_and_stops_a_running_flow(self):
		flow, _v = self.make_flow(ASKS, checked=True)
		lead = self.stranger_says("info")
		as_user("company_admin")
		result = api.set_flow_kill_switch(flow, 1)
		self.assertEqual(result["kill_switch"], 1)
		listed = next(f for f in api.list_flows() if f["name"] == flow)
		self.assertEqual(listed["kill_switch_by"], frappe.session.user)
		self.assertTrue(listed["kill_switch_on"])
		self.assertEqual(api.get_flow(flow)["kill_switch_by"], frappe.session.user)
		frappe.set_user("Administrator")
		self.stranger_says("anything")
		self.assertEqual(self.said(lead), ["Your number?"])
		self.assertEqual(self.run_of(flow).state, "Cancelled")
		as_user("company_admin")
		api.set_flow_kill_switch(flow, 0)
		self.assertEqual(api.get_flow(flow)["kill_switch"], 0)


class TestRunLog(RulesCase):
	"""SOS-WA-7: the run log shows every step, each refusal's reason, filters, masks phones and is read only."""

	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")

	def test_the_log_lists_the_steps_in_order_with_what_was_sent_and_answered(self):
		flow, _v = self.make_flow(ASKS, checked=True)
		lead = self.stranger_says("info")
		number = phones.in_mobile(7202)
		self.stranger_says(number)
		as_user("company_admin")
		run = api.get_flow_run(self.run_of(flow).name)
		details = [e["detail"] for e in run["events"]]
		self.assertEqual([e["step"] for e in run["events"]][:2], ["t", "ask"])
		self.assertTrue(any("Your number?" in d for d in details))
		self.assertTrue(any(number in d for d in details))  # a Company Admin sees the number
		self.assertTrue(any("Thanks, we will call" in d for d in details))
		self.assertEqual(run["state"], "Completed")
		self.assertEqual(run["lead"], lead)

	def test_a_refusal_shows_its_rule_and_reason(self):
		flow, _v = self.make_flow(ASKS, checked=True)
		self.stranger_says("info")
		frappe.db.set_value("Flow", flow, "kill_switch", 1)
		self.stranger_says("hello again")
		as_user("company_admin")
		run = api.get_flow_run(self.run_of(flow).name)
		refused = [e for e in run["events"] if e["rule"]]
		self.assertEqual([e["rule"] for e in refused], ["kill_switch"])
		self.assertIn("switched off", refused[0]["detail"])

	def test_phone_numbers_are_masked_for_anyone_but_a_company_admin(self):
		number = phones.in_mobile(7203)
		as_user("company_admin")
		self.assertIn(number, api._shown(f"Said {number}"))
		self.assertEqual(api._is_company_admin(), True)
		lead = self.stranger_says("hello", number)
		as_user("sales_manager")
		self.assertNotIn(number, api._shown(f"Said {number}"))
		self.assertNotIn(number[-10:], api._shown(f"Said {number}"))
		row = api._run_row(frappe._dict(lead=lead, flow_version=None, flow=None))
		self.assertNotIn(number[-10:], row["phone"])
		self.assertTrue(row["phone"].endswith(number[-3:]))
		as_user("company_admin")
		row = api._run_row(frappe._dict(lead=row["lead"], flow_version=None, flow=None))
		self.assertEqual(row["phone"][-10:], number[-10:])

	def test_the_log_filters_by_flow_by_lead_and_by_test_or_real(self):
		flow, _v = self.make_flow(ASKS, checked=True)
		other, _w = self.make_flow(graph(keyword_trigger("other", next="e"), step("e", "end")), checked=True)
		lead = self.stranger_says("info")
		self.stranger_says("other", phones.in_mobile(7204))
		as_user("company_admin")
		self.assertEqual({r["flow"] for r in api.list_flow_runs(flow=flow)}, {flow})
		self.assertEqual({r["lead"] for r in api.list_flow_runs(lead=lead)}, {lead})
		self.assertEqual({r["flow"] for r in api.list_flow_runs(flow=other)}, {other})
		self.assertEqual(api.list_flow_runs(flow=flow, test=1), [])
		frappe.get_doc(
			{
				"doctype": "Flow Run",
				"flow": flow,
				"flow_version": self.run_of(flow).flow_version,
				"is_test": 1,
				"state": "Completed",
			}
		).insert(ignore_permissions=True)
		self.assertEqual(len(api.list_flow_runs(flow=flow, test=1)), 1)
		self.assertEqual(len(api.list_flow_runs(flow=flow, test="any")), 2)
		self.assertEqual(
			api.list_flow_runs(flow=flow)[0]["flow_name"], frappe.db.get_value("Flow", flow, "flow_name")
		)

	def test_the_log_is_read_only_and_nothing_in_it_is_deleted(self):
		flow, _v = self.make_flow(ASKS, checked=True)
		self.stranger_says("info")
		run = self.run_of(flow).name
		event = frappe.get_all("Flow Run Event", filters={"run": run}, pluck="name")[0]
		for doctype, name in (("Flow Run", run), ("Flow Run Event", event)):
			with self.assertRaises(frappe.PermissionError):
				frappe.delete_doc(doctype, name, force=True)
			meta = frappe.get_meta(doctype)
			for perm in meta.permissions:
				self.assertFalse(perm.write or perm.create or perm.delete, (doctype, perm.role))
		self.assertTrue(frappe.db.exists("Flow Run", run))


class TestRoles(VersionCase):
	"""SOS-WA-7: a Company Admin publishes and rolls back, a Sales Manager sees the versions, an agent nothing."""

	CHANGES: ClassVar[tuple] = ("publish_flow", "roll_back_flow", "set_flow_kill_switch")
	READS: ClassVar[tuple] = ("get_flow", "list_flows")

	def test_the_matrix_lets_only_a_company_admin_publish_roll_back_and_switch(self):
		for name in self.CHANGES:
			self.assertEqual(set(matrix.MATRIX[f"sellos.whatsapp.flows.api.{name}"]), {COMPANY_ADMIN}, name)
		for name in ("list_flow_runs", "get_flow_run"):
			self.assertEqual(set(matrix.MATRIX[f"sellos.whatsapp.flows.api.{name}"]), {COMPANY_ADMIN})
		self.assertIn(SALES_MANAGER, matrix.MATRIX["sellos.whatsapp.flows.api.get_flow"])

	def test_a_sales_manager_sees_the_versions_but_cannot_publish_or_roll_back(self):
		flow, v1 = self.make_flow(ONE, checked=True)
		v2 = versions.save_draft(flow, TWO)["name"]
		as_user("sales_manager")
		read = api.get_flow(flow)
		self.assertEqual([v["number"] for v in read["versions"]], [2, 1])
		self.assertEqual([v["status"] for v in read["versions"]], ["Draft", "Published"])
		for call in (
			lambda: api.publish_flow(flow, v2),
			lambda: api.roll_back_flow(flow, v1),
			lambda: api.set_flow_kill_switch(flow, 1),
			lambda: api.list_flow_runs(),
		):
			with self.assertRaises(frappe.PermissionError):
				call()

	def test_an_agent_sees_nothing(self):
		flow, v1 = self.make_flow(ONE, checked=True)
		as_user("agent")
		for call in (
			lambda: api.get_flow(flow),
			lambda: api.list_flows(),
			lambda: api.publish_flow(flow, v1),
			lambda: api.roll_back_flow(flow, v1),
			lambda: api.list_flow_runs(),
			lambda: api.get_flow_run("x"),
		):
			with self.assertRaises(frappe.PermissionError):
				call()

	def test_a_company_admin_publishes_and_rolls_back_through_the_api(self):
		flow, v1 = self.make_flow(ONE, checked=True)
		as_user("company_admin")
		v2 = api.save_flow_draft(flow, TWO)["name"]
		self.assertTrue(api.publish_flow(flow, v2)["changed"])
		self.assertEqual(api.roll_back_flow(flow, v1)["rolled_back_to"], 1)
		self.assertEqual(api.get_flow(flow)["versions"][0]["number"], 3)
