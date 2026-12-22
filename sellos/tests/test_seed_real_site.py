"""The seed on a real site (Jayman, 22 December 2026): it finds users by their existing addresses, makes no
user and sets no password. The test site is never seeded; the guard is exercised directly."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from sellos.testing.users import TEST_USERS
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
