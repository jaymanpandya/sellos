"""SOS-AGENT-1: the management hierarchy. A Sales Team may have a parent team, and a manager sees the leads of
their own team and of every team below it, never a team beside it or above it."""

import json

import frappe

from sellos.access import lead_permissions as lp
from sellos.access import teams
from sellos.access.roles import AGENT, SALES_MANAGER
from sellos.access.test_p1_18_sales_teams import PHONE, SalesTeamCase, _make_user
from sellos.crm import api
from sellos.tests import phones

AGENT_TOP, AGENT_MID, AGENT_LOW, AGENT_SIDE = (
	f"a1_agent_{n}@example.com" for n in ("top", "mid", "low", "side")
)
MGR_TOP, MGR_MID, MGR_LOW, MGR_SIDE = (f"a1_mgr_{n}@example.com" for n in ("top", "mid", "low", "side"))
LONE_AGENT = "a1_agent_alone@example.com"


class ChainCase(SalesTeamCase):
	"""Top > Mid > Low, and Side beside Mid (also under Top). One lead per agent, and one for an agent in no team."""

	def setUp(self):
		super().setUp()
		for email in (AGENT_TOP, AGENT_MID, AGENT_LOW, AGENT_SIDE, LONE_AGENT):
			_make_user(email, AGENT)
		for email in (MGR_TOP, MGR_MID, MGR_LOW, MGR_SIDE):
			_make_user(email, SALES_MANAGER)
		frappe.set_user(self.admin)
		self.top = self.make_team("A1 Top", MGR_TOP, [AGENT_TOP])
		self.mid = self.make_team("A1 Mid", MGR_MID, [AGENT_MID])
		self.low = self.make_team("A1 Low", MGR_LOW, [AGENT_LOW])
		self.side = self.make_team("A1 Side", MGR_SIDE, [AGENT_SIDE])
		for child, parent in ((self.mid, self.top), (self.low, self.mid), (self.side, self.top)):
			teams.save_team(name=child.name, values={"parent_team": parent.name})
		self.leads = {
			who: self.make_lead(f"A1 Buyer {who}", email)
			for who, email in (
				("top", AGENT_TOP),
				("mid", AGENT_MID),
				("low", AGENT_LOW),
				("side", AGENT_SIDE),
				("alone", LONE_AGENT),
			)
		}

	def seen(self, user):
		mine = set(self.leads.values())
		return {n for n in self.visible(user) if n in mine}

	def names(self, *who):
		return {self.leads[w] for w in who}


class TestHierarchy(ChainCase):
	def test_a_manager_sees_their_own_team_and_every_team_below_it(self):
		self.assertEqual(self.seen(MGR_TOP), self.names("top", "mid", "low", "side"))
		self.assertEqual(self.seen(MGR_MID), self.names("mid", "low"))
		self.assertEqual(self.seen(MGR_LOW), self.names("low"))

	def test_not_sideways_and_not_up(self):
		self.assertNotIn(self.leads["side"], self.seen(MGR_MID))
		self.assertNotIn(self.leads["mid"], self.seen(MGR_SIDE))
		self.assertNotIn(self.leads["low"], self.seen(MGR_SIDE))
		self.assertNotIn(self.leads["top"], self.seen(MGR_MID))
		self.assertNotIn(self.leads["mid"], self.seen(MGR_LOW))

	def test_an_agent_sees_only_their_own_lead(self):
		self.assertEqual(self.seen(AGENT_MID), self.names("mid"))

	def test_an_agent_in_no_team_is_seen_by_the_company_admin_only(self):
		alone = self.leads["alone"]
		for manager in (MGR_TOP, MGR_MID, MGR_LOW, MGR_SIDE, self.manager_a, self.manager_b):
			self.assertNotIn(alone, self.seen(manager), manager)
		self.assertIn(alone, {n for n in self.visible(self.admin)})
		self.assertEqual(self.seen(LONE_AGENT), self.names("alone"))

	def test_the_company_admin_sees_every_lead(self):
		self.assertTrue(set(self.leads.values()) <= self.visible(self.admin))

	def test_the_manager_may_edit_a_lower_leads_and_not_a_sideways_lead(self):
		frappe.set_user(MGR_TOP)
		api.add_activity(self.leads["low"], "Note", "from the top")
		frappe.set_user(MGR_MID)
		api.add_activity(self.leads["low"], "Note", "from the middle")
		with self.assertRaises(frappe.PermissionError):
			api.add_activity(self.leads["side"], "Note", "sideways")
		with self.assertRaises(frappe.PermissionError):
			api.get_lead(self.leads["top"])

	def test_the_manager_reassigns_within_the_whole_line_below_and_no_further(self):
		frappe.set_user(MGR_TOP)
		api.reassign_lead(self.leads["top"], AGENT_LOW)
		with self.assertRaises(frappe.PermissionError):
			api.reassign_lead(self.leads["top"], LONE_AGENT)

	def test_the_scope_functions_walk_the_line(self):
		self.assertEqual(
			set(lp.teams_in_line(MGR_TOP)), {self.top.name, self.mid.name, self.low.name, self.side.name}
		)
		self.assertEqual(set(lp.teams_in_line(MGR_MID)), {self.mid.name, self.low.name})
		self.assertEqual(set(lp.visible_users(MGR_MID, "team")), {MGR_MID, AGENT_MID, MGR_LOW, AGENT_LOW})
		self.assertEqual(lp.visible_users(AGENT_MID, "own"), [AGENT_MID])

	def test_phone_numbers_stay_masked_for_every_manager_in_the_line(self):
		for manager in (MGR_TOP, MGR_MID):
			frappe.set_user(manager)
			text = json.dumps(
				[api.get_lead(self.leads["low"]), api.list_clients(), api.list_leads()], default=str
			)
			for form in phones.forms(PHONE):
				self.assertNotIn(form, text, manager)
			self.assertEqual(api.get_lead(self.leads["low"])["client"]["phone"], "*" * 9 + PHONE[-3:])

	def test_the_manager_reads_the_teams_below_and_not_beside(self):
		frappe.set_user(MGR_MID)
		listed = {t["team_name"] for t in teams.list_teams()["teams"]}
		self.assertEqual(listed, {"A1 Mid", "A1 Low"})

	def test_the_teams_list_names_the_agents_in_no_team_for_the_company_admin(self):
		frappe.set_user(self.admin)
		listed = teams.list_teams()
		self.assertIn(LONE_AGENT, {a["name"] for a in listed["agents_in_no_team"]})
		self.assertNotIn(AGENT_MID, {a["name"] for a in listed["agents_in_no_team"]})
		self.assertEqual({t["name"]: t["parent_team"] for t in listed["teams"]}[self.low.name], self.mid.name)
		frappe.set_user(MGR_TOP)
		self.assertNotIn("agents_in_no_team", teams.list_teams())


class TestNoLoops(ChainCase):
	def test_a_team_below_cannot_become_the_parent(self):
		frappe.set_user(self.admin)
		with self.assertRaises(frappe.ValidationError):
			teams.save_team(name=self.top.name, values={"parent_team": self.low.name})
		with self.assertRaises(frappe.ValidationError):
			teams.save_team(name=self.top.name, values={"parent_team": self.mid.name})

	def test_a_team_cannot_be_its_own_parent(self):
		frappe.set_user(self.admin)
		with self.assertRaises(frappe.ValidationError):
			teams.save_team(name=self.mid.name, values={"parent_team": self.mid.name})

	def test_the_parent_can_be_cleared_and_a_deleted_parent_frees_its_children(self):
		frappe.set_user(self.admin)
		teams.save_team(name=self.low.name, values={"parent_team": ""})
		self.assertEqual(self.seen(MGR_MID), self.names("mid"))
		frappe.set_user(self.admin)
		teams.delete_team(self.top.name)
		self.assertFalse(frappe.db.get_value("Sales Team", self.mid.name, "parent_team"))

	def test_a_loop_already_stored_does_not_hang_the_walk(self):
		frappe.db.set_value("Sales Team", self.top.name, "parent_team", self.low.name)
		self.assertEqual(
			set(lp.teams_in_line(MGR_TOP)), {self.top.name, self.mid.name, self.low.name, self.side.name}
		)


class TestAgentCreatesOwnLead(SalesTeamCase):
	def test_a_lead_an_agent_creates_is_assigned_to_them_unless_they_choose_otherwise(self):
		frappe.set_user(self.agent_a)
		client = api.save_client(
			values={"client_name": "A1 Own Buyer", "client_type": "Buyer", "phone": PHONE}
		)
		own = api.save_lead(values={"client": client["name"], "source": "Website"})["lead"]
		self.assertEqual(own.get("assigned_to"), self.agent_a)
		other = api.save_lead(
			values={"client": client["name"], "source": "Website", "assigned_to": self.agent_a2}
		)["lead"]
		self.assertEqual(other.get("assigned_to"), self.agent_a2)

	def test_a_company_admin_lead_still_goes_by_the_rules(self):
		frappe.set_user(self.admin)
		client = api.save_client(
			values={"client_name": "A1 Admin Buyer", "client_type": "Buyer", "phone": PHONE}
		)
		lead = api.save_lead(values={"client": client["name"], "source": "Website"})["lead"]
		self.assertNotEqual(lead.get("assigned_to"), self.admin)
