"""The Market data source panel's methods (SOS-P3-14). Platform Admin only, each declared and in the
permission matrix. No method returns the API key, not even in part beyond the last four characters."""

import frappe

from sellos.access.registry import sellos_api
from sellos.access.roles import PLATFORM_ADMIN
from sellos.intel.legiscore import client, index2, rera, runs


@sellos_api(PLATFORM_ADMIN)
def get_market_data_panel():
	"""The panel: the masked key, the balance and when it was read, the budget, the cap and the month's spend."""
	return runs.state()


@sellos_api(PLATFORM_ADMIN, methods=["POST"])
def save_market_data_settings(
	api_key=None, monthly_budget=None, per_run_cap=None, credits_per_search=None, rera_schedule=None
):
	"""Save the key (a blank key keeps the saved one), the monthly budget, the per run cap, the credits per search
	and the RERA check schedule (Off, Daily, Weekly or Monthly; SOS-P3-16)."""
	return runs.save_settings(api_key, monthly_budget, per_run_cap, credits_per_search, rera_schedule)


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


@sellos_api(PLATFORM_ADMIN)
def estimate_index2_run(years):
	"""The estimated credits of the Index II searches for these years, or why the run is refused. Submits nothing."""
	return index2.estimate_run(years)


@sellos_api(PLATFORM_ADMIN, methods=["POST"])
def start_index2_run(years, confirmed_credits=None):
	"""Submit the Index II searches for these years after the estimate is confirmed (the cap, the budget and the
	Idempotency-Key apply). Polling runs as a job."""
	sent = index2.start_run(years, confirmed_credits)
	now = client.fixture_on() or bool(frappe.flags.in_test)
	frappe.enqueue("sellos.intel.legiscore.index2.process_pending", queue="long", timeout=1500, now=now)
	return {**sent, "state": runs.state()}


@sellos_api(PLATFORM_ADMIN)
def list_index2_searches():
	"""The Index II searches: building, CTS number, year and how far each got (Complete, No documents, Not
	searched, Truncated, Failed or Awaiting OTP). Never a party name."""
	return index2.list_searches()


@sellos_api(PLATFORM_ADMIN)
def list_rera_checks():
	"""The RERA checks (SOS-P3-16): each project with a RERA number, how its latest check went, its number of
	dated snapshots and its latest sold and booked figures. Several matching projects are listed for a person to
	choose, never guessed."""
	return rera.list_checks()


@sellos_api(PLATFORM_ADMIN)
def list_project_snapshots(project):
	"""The dated snapshots of one project's sold and booked inventory, oldest first. They cannot be edited."""
	return rera.list_snapshots(project)
