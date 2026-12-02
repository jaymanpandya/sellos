"""The Market data source panel's methods (SOS-P3-14). Platform Admin only, each declared and in the
permission matrix. No method returns the API key, not even in part beyond the last four characters."""

import frappe

from sellos.access.registry import sellos_api
from sellos.access.roles import PLATFORM_ADMIN
from sellos.intel.legiscore import client, runs


@sellos_api(PLATFORM_ADMIN)
def get_market_data_panel():
	"""The panel: the masked key, the balance and when it was read, the budget, the cap and the month's spend."""
	return runs.state()


@sellos_api(PLATFORM_ADMIN, methods=["POST"])
def save_market_data_settings(api_key=None, monthly_budget=None, per_run_cap=None, credits_per_search=None):
	"""Save the key (a blank key keeps the saved one), the monthly budget, the per run cap and the credits per search."""
	return runs.save_settings(api_key, monthly_budget, per_run_cap, credits_per_search)


@sellos_api(PLATFORM_ADMIN, methods=["POST"])
def refresh_market_credits():
	"""Read the credit balance from LegiScore now."""
	return runs.read_balance()


@sellos_api(PLATFORM_ADMIN)
def lookup_market_place(kind, name, parent=None):
	"""The places called `name` (at most 10), so an ambiguous name can be chosen."""
	return runs.lookup_place(kind, name, parent)


@sellos_api(PLATFORM_ADMIN)
def estimate_market_run(searches):
	"""The estimated credits of a run, or why it is refused. Submits nothing."""
	return runs.estimate(searches)


@sellos_api(PLATFORM_ADMIN, methods=["POST"])
def start_market_run(searches, confirmed_credits=None):
	"""Submit a run after the estimate is confirmed. Refused over the cap or the budget, and without confirmation."""
	sent = runs.start_run(searches, confirmed_credits)
	# The polling can take 20 minutes, so it runs as a job (at once under the fixture transport).
	now = client.fixture_on() or bool(frappe.flags.in_test)
	frappe.enqueue("sellos.intel.legiscore.runs.poll_pending", queue="long", timeout=1500, now=now)
	return {**sent, "state": runs.state()}
