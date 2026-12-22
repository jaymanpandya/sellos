"""E: a reseed gives back the settings a regression run changes (docs/regression/README.md), and the gate channel
partner and Regression Agent Two have what the screens need."""

import frappe
from frappe.tests import IntegrationTestCase

from sellos.access.roles import ensure_roles
from sellos.inventory import pricing
from sellos.telephony import hours
from sellos.testing.users import TEST_USERS, create_test_users
from sellos.tests import ui_fixtures


class TestRegressionBaselines(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_roles()
		create_test_users()

	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)

	def test_the_market_data_limits_cost_rates_and_calling_hours_are_given_back(self):
		for field, value in (("monthly_credit_budget", 5), ("per_run_cap", 7), ("credits_per_search", 20)):
			frappe.db.set_single_value("Market Data Settings", field, value)
		frappe.set_user(TEST_USERS["company_admin"]["email"])
		pricing.save_cost_settings(9, 9, 9)
		hours.save_calling_hours(1, "10:00", "12:00", "Mon")
		frappe.set_user("Administrator")
		ui_fixtures._restore_regression_baselines(TEST_USERS["company_admin"]["email"])
		got = [
			frappe.db.get_single_value("Market Data Settings", f)
			for f in ("monthly_credit_budget", "per_run_cap", "credits_per_search")
		]
		self.assertEqual([int(v) for v in got], [0, 0, 1])
		rates = pricing.cost_rates()
		self.assertEqual([rates[k] for k in pricing.RATE_FIELDS], [6.0, 1.0, 5.0])
		self.assertFalse(hours.get_calling_hours()["enabled"])  # Limit calls back is Off
