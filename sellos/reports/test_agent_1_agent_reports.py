"""SOS-AGENT-1: an Agent and a Sales Manager read Reports and save views of their own sales pipeline only: their
leads by stage and source, follow ups, calls by outcome, site visits and the deals they take part in with their
own share. The team, call cost and business reports stay refused for an Agent."""

import frappe

from sellos.access.roles import AGENT
from sellos.access.test_p1_18_sales_teams import _make_user
from sellos.crm import api as crm
from sellos.crm.test_crm import as_user, email
from sellos.inventory import deals
from sellos.inventory.test_p4_06_deal import COMPANY, DealCase
from sellos.reports import calls, deal_shares, engine, exports, standard, team

OTHER_AGENT = "a1r_agent_two@example.com"
DAY = "2020-03-10"
OWN_REPORTS = (
	"leads-by-stage",
	"leads-by-source",
	"site-visits-by-status",
	"follow-ups-by-status",
	"my-pipeline",
	"calls-by-outcome",
	"my-deal-share",
)
NOT_OWN_REPORTS = (
	"call-cost-by-purpose",
	"call-cost-by-agent",
	"talk-time-by-agent",
	"calls-by-state",
	"leads-by-agent",
	"deals-by-approval",
	"commission-by-approval",
	"deals-by-agent",
	"payouts-by-status",
	"listings-by-type",
	"mandates-by-status",
)


class TestAgentReports(DealCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		engine.ensure_default_definitions()
		_make_user(OTHER_AGENT, AGENT)
		self.mine = self.deal(
			[
				{"party_type": "Agent", "agent": email("agent"), "percent": 40},
				{"party_type": "Agent", "agent": OTHER_AGENT, "percent": 10},
				COMPANY | {"percent": 50},
			]
		)
		self.theirs = self.deal(
			[{"party_type": "Agent", "agent": OTHER_AGENT, "percent": 25}, COMPANY | {"percent": 75}],
			price=20000000,
			commission_amount=400000,
		)
		for name in (self.mine, self.theirs):
			frappe.db.set_value("Deal", name, "deal_date", DAY)
		frappe.set_user("Administrator")

	def run_as(self, who, key, **kw):
		as_user(who)
		return engine.run_report(key, from_date="2020-03-01", to_date="2020-03-31", **kw)

	def test_the_agent_reads_the_pipeline_reports_and_nothing_else(self):
		as_user("agent")
		listed = {r["key"] for r in engine.list_reports()["reports"]}
		self.assertEqual(listed, set(OWN_REPORTS))
		for key in NOT_OWN_REPORTS:
			with self.assertRaises(frappe.PermissionError, msg=key):
				engine.run_report(key)

	def test_the_sales_manager_reads_the_same_pipeline_reports(self):
		as_user("sales_manager")
		self.assertTrue(set(OWN_REPORTS) <= {r["key"] for r in engine.list_reports()["reports"]})

	def test_the_agent_sees_only_their_own_share_of_the_deals_they_take_part_in(self):
		result = self.run_as("agent", "my-deal-share")
		self.assertEqual(result["totals"]["count"], 1)  # the deal they are not on is not listed
		# 40 percent of the 2,00,000 commission on the first deal, and nothing of the other agent's 10 or 25.
		self.assertEqual(result["totals"]["total"], 80000.0)
		records = engine.report_records("my-deal-share", from_date="2020-03-01", to_date="2020-03-31")
		self.assertEqual(records["total"], 1)
		self.assertEqual([r["name"] for r in records["records"]], [self.mine])
		text = str(records)
		self.assertNotIn(OTHER_AGENT, text)
		self.assertNotIn(self.theirs, text)

	def test_a_cancelled_deal_adds_nothing_to_my_share(self):
		cancelled = self.deal([{"party_type": "Agent", "agent": email("agent"), "percent": 30}, COMPANY | {"percent": 70}])
		frappe.db.set_value("Deal", cancelled, {"deal_date": DAY, "deal_status": "Cancelled"})
		result = self.run_as("agent", "my-deal-share")
		self.assertEqual((result["totals"]["count"], result["totals"]["total"]), (1, 80000.0))  # F23

	def test_the_other_agent_sees_their_own_shares_only(self):
		frappe.set_user(OTHER_AGENT)
		result = engine.run_report("my-deal-share", from_date="2020-03-01", to_date="2020-03-31")
		self.assertEqual(result["totals"]["count"], 2)
		self.assertEqual(
			result["totals"]["total"], 20000.0 + 100000.0
		)  # 10 percent of 2,00,000 and 25 of 4,00,000

	def test_an_agent_who_asks_for_another_agents_figures_gets_nothing_of_theirs(self):
		result = self.run_as("agent", "my-deal-share", agent=OTHER_AGENT)
		self.assertEqual(result["totals"]["count"], 0)

	def test_the_company_admin_reads_every_agents_shares(self):
		result = self.run_as("company_admin", "my-deal-share")
		self.assertEqual(result["totals"]["count"], 3)
		self.assertEqual(result["totals"]["total"], 80000.0 + 20000.0 + 100000.0)

	def test_a_view_of_an_own_pipeline_report_can_be_saved_and_read_back(self):
		as_user("agent")
		exports.save_report_view(
			{
				"title": "A1 my deals",
				"report": "my-deal-share",
				"from_date": "2020-03-01",
				"to_date": "2020-03-31",
			}
		)
		self.assertIn("A1 my deals", str(exports.list_report_views()))
		with self.assertRaises(
			frappe.PermissionError
		):  # a report the Agent may not read cannot be saved as a view
			exports.save_report_view({"title": "A1 cost", "report": "call-cost-by-agent"})

	def test_the_team_call_and_business_reports_stay_refused_for_an_agent(self):
		as_user("agent")
		for fn in (team.team_report, calls.call_report, standard.lead_funnel, standard.source_performance):
			with self.assertRaises(frappe.PermissionError, msg=fn.__name__):
				fn()

	def test_the_summary_of_a_deal_share_report_is_built_from_every_agent(self):
		frappe.set_user("Administrator")
		engine.refresh_summary("my-deal-share")
		self.assertTrue(frappe.db.count("Report Summary", {"report": "my-deal-share"}))

	def test_every_field_the_deal_share_source_lists_is_read_by_its_query(self):
		from sellos.reports.sources import SOURCES

		config = SOURCES["Deal Share"]
		listed = {f for f, _label in config["columns"]} | set(config["groups"]) | set(config["sums"])
		self.assertEqual(listed - set(deal_shares.COLUMNS), set())
		self.assertNotIn("phone", listed)
