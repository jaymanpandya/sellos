"""The seed on a real site (Jayman, 22 December 2026): it finds users by their existing addresses, makes no
user and sets no password. The test site is never seeded; the guard is exercised directly."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from sellos.access.roles import ensure_roles
from sellos.scraper.adapters import ADAPTERS
from sellos.scraper.scope import build_scope
from sellos.testing.users import TEST_USERS, create_test_users
from sellos.tests import ui_fixtures

REAL = "seedreal+zz_seedreal_agent@example.org"
LOOKED_FOR = "zz_seedreal_agent@example.com"


class TestSeedRealSite(IntegrationTestCase):
	def setUp(self):
		if frappe.db.exists("User", REAL):
			return
		user = frappe.get_doc(
			{"doctype": "User", "email": REAL, "first_name": "Seed Real", "send_welcome_email": 0}
		)
		user.flags.ignore_permissions = True
		user.flags.in_install = "sellos"  # no Contact job
		user.insert()

	def test_finds_a_user_by_its_plus_address(self):
		self.assertEqual(ui_fixtures._existing_user_for(LOOKED_FOR), REAL)
		self.assertIsNone(ui_fixtures._existing_user_for("zz_seedreal_nobody@example.com"))

	def test_a_demo_site_is_guarded_by_default(self):
		self.assertFalse(ui_fixtures._create_users_default("sellos_tenant_demobom.localhost"))
		self.assertFalse(ui_fixtures._create_users_default("sellos_tenant_democontrol.localhost"))
		self.assertTrue(ui_fixtures._create_users_default("sellos_test.localhost"))

	def test_asking_for_users_keeps_the_old_behaviour(self):
		with ui_fixtures._real_site_users(True) as state:
			self.assertIsNone(state)
			self.assertFalse(ui_fixtures._guarded())

	def test_no_user_is_created_and_no_password_is_set(self):
		from frappe.utils import password as password_module

		seeded = (
			("zz_seed_new@example.com", "ZZ New", 301),
			("zz_seed_nomobile@example.com", "ZZ No Mobile", None),
			("zz_seed_former@example.com", "ZZ Former", 302),
		)
		patcher = patch.object(ui_fixtures, "SEEDED_USERS", seeded)
		patcher.start()
		self.addCleanup(patcher.stop)
		before = ui_fixtures._user_snapshot()
		emails = {key: spec["email"] for key, spec in TEST_USERS.items()}
		with ui_fixtures._real_site_users(False) as state:
			self.assertTrue(ui_fixtures._guarded())
			# a user that is missing is listed and not made
			missing = "zz_seedreal_missing@example.com"
			ui_fixtures._ensure_user({"email": missing, "first_name": "Missing", "roles": [], "desk": False})
			self.assertFalse(frappe.db.exists("User", missing))
			# a user that exists is left exactly as it is
			real_spec = {"email": REAL, "first_name": "Seed Real", "roles": ["SellOS Agent"], "desk": False}
			ui_fixtures._ensure_user(real_spec)
			# nothing can make a user or set a password
			with self.assertRaises(ui_fixtures.SeedUserRefused):
				frappe.get_doc({"doctype": "User", "email": missing, "first_name": "Missing"}).insert(
					ignore_permissions=True
				)
			with self.assertRaises(ui_fixtures.SeedUserRefused):
				password_module.update_password(REAL, "Not#Allowed2026x")
			# the invitations of the seed are skipped and listed, no user appears
			ui_fixtures._seed_users(TEST_USERS["company_admin"]["email"])
			self.assertTrue(any(line.startswith("invitation of") for line in state.skipped))
		self.assertEqual(state.report["users_created"], 0)
		self.assertEqual(state.report["passwords_set"], 0)
		self.assertEqual(state.report["users_before"], state.report["users_after"])
		after = ui_fixtures._user_snapshot()
		self.assertEqual(before, after)  # every user, role, mobile number and password digest is as it was
		self.assertFalse(frappe.db.exists("User", "zz_seedreal_missing@example.com"))
		# the swapped addresses are given back
		self.assertEqual(emails, {key: spec["email"] for key, spec in TEST_USERS.items()})
		self.assertFalse(ui_fixtures._guarded())

	def test_the_gate_channel_partner_is_linked_to_an_approved_regression_firm(self):
		ensure_roles()
		create_test_users()
		self.addCleanup(frappe.db.rollback)
		partner = TEST_USERS["channel_partner"]["email"]
		frappe.db.delete("Channel Partner Firm", {"contact_user": partner})
		users = frappe.db.count("User")
		# A guarded run with the partner present, as on a real site. Nothing is committed.
		with (
			patch.object(frappe.db, "commit"),
			patch.object(ui_fixtures, "_SEED_USERS", ui_fixtures._SeedUsers()),
		):
			with patch.object(ui_fixtures, "_test_users", lambda: []):
				ui_fixtures._seed_gate_partner_link()
				ui_fixtures._seed_gate_partner_link()
		firms = frappe.get_all(
			"Channel Partner Firm", filters={"contact_user": partner}, fields=["firm_name", "status"]
		)
		self.assertEqual(
			[(f.firm_name, f.status) for f in firms], [(ui_fixtures.REGRESSION_GATE_FIRM, "Approved")]
		)
		self.assertEqual(frappe.db.count("User"), users)

	def test_the_portal_candidate_is_back_under_to_review(self):
		self.addCleanup(frappe.db.rollback)
		lotus = {"title": ["like", "Regression Portal %Lotus"]}
		ui_fixtures._seed_portal_candidate_to_review()
		name = frappe.db.get_value("Listing Candidate", lotus, "name")
		frappe.db.set_value("Listing Candidate", name, "status", "Rejected")
		ui_fixtures._seed_portal_candidate_to_review()
		self.assertEqual(frappe.db.get_value("Listing Candidate", name, "status"), "New")
		self.assertEqual(frappe.db.count("Listing Candidate", lotus), 1)

	def test_a_control_site_gets_the_market_data_limits_back(self):
		self.addCleanup(frappe.db.rollback)
		fields = ("monthly_credit_budget", "per_run_cap", "credits_per_search")
		for field, value in zip(fields, (1000, 50, 10), strict=True):
			frappe.db.set_single_value("Market Data Settings", field, value)
		with (
			patch.dict(frappe.local.conf, {"sellos_control_site": 1}),
			patch.object(frappe.db, "commit"),
			patch.object(ui_fixtures, "_seed_control_site"),
			patch.object(ui_fixtures, "_seed_company_usage"),
		):
			ui_fixtures.seed_regression_data(create_users=False)
		self.assertEqual(
			[int(frappe.db.get_single_value("Market Data Settings", f)) for f in fields], [0, 0, 1]
		)

	def test_the_real_micro_markets_are_kept_by_a_reseed(self):
		"""SOS-P6-08: Bandra, Khar and Juhu are searched, Regression Market stays active with its
		buildings but is never a search area, and each portal reader builds a search address for each."""
		ensure_roles()
		create_test_users()
		self.addCleanup(frappe.db.rollback)
		admin = TEST_USERS["company_admin"]["email"]
		old = frappe.db.get_value(
			"Micro Market", {"market_name": "Regression Market", "status": "Active"}, "name"
		)
		if not old:
			old = (
				frappe.get_doc(
					{
						"doctype": "Micro Market",
						"market_name": "Regression Market",
						"country": "India",
						"parent_area": "Regression City",
					}
				)
				.insert(ignore_permissions=True)
				.name
			)
		frappe.get_doc(
			{"doctype": "Building", "building_name": "ZZ Seed Market Tower", "micro_market": old}
		).insert(ignore_permissions=True)
		settings = frappe.get_doc("Scraper Settings")
		settings.set("areas", [{"micro_market": old}])
		settings.save(ignore_permissions=True)
		# A site an earlier seed left with Regression Market archived.
		frappe.db.set_value("Micro Market", old, "status", "Archived")

		ui_fixtures._seed_real_markets(admin)
		ui_fixtures._seed_real_markets(admin)

		self.assertEqual(frappe.db.get_value("Micro Market", old, "status"), "Active")
		self.assertEqual(
			frappe.db.get_value("Building", {"building_name": "ZZ Seed Market Tower"}, "micro_market"), old
		)
		picked = [row.micro_market for row in frappe.get_doc("Scraper Settings").areas]
		self.assertEqual(
			sorted(frappe.db.get_value("Micro Market", n, "market_name") for n in picked),
			sorted(ui_fixtures.REAL_MARKETS),
		)
		for name in ui_fixtures.REAL_MARKETS:
			self.assertEqual(
				frappe.db.count(
					"Micro Market", {"market_name": name, "parent_area": "Mumbai", "status": "Active"}
				),
				1,
			)
		places = [p for p in build_scope() if not p.building]
		self.assertEqual([p.market_name for p in places], sorted(ui_fixtures.REAL_MARKETS))
		for adapter in ADAPTERS.values():
			for place in places:
				(url,) = adapter.search_urls(place)
				self.assertIn(place.market_name, url)
				self.assertIn("Mumbai", url)
