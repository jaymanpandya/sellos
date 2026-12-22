"""How the control site reads each company's usage (SOS-P5-03, F27).

A company's numbers live in that company's own database. The control site never reads another database
and never holds a lead or a call. Each hour (and when the Platform Admin asks) `collect_usage` visits every
company that has a site, asks that site, in its own process, for `sellos.reports.platform.company_totals`
(four counts and one sum, nothing else) and stores the answer with `record_usage`. A site that cannot be
reached keeps its last stored figures and is named in the answer, so a report never shows a silent zero.
"""

import json
import subprocess

import frappe
from frappe.utils import get_first_day, today

from sellos.access.registry import sellos_api
from sellos.access.roles import PLATFORM_ADMIN
from sellos.provisioning import tenant_sites
from sellos.provisioning.control import is_control_site

COMMAND_LAUNCHER = """
import runpy, sys
sys.argv = ["bench_helper", "frappe", *sys.argv[1:]]
runpy.run_module("frappe.utils.bench_helper", run_name="__main__", alter_sys=True)
"""
TOTALS = "sellos.reports.platform.company_totals"
ACTIVE = ("Active",)
TIMEOUT_SECONDS = 120


def read_site_totals(site: str, month) -> dict:
	"""The totals of one month on one company's site, read in a process of its own. Raises RuntimeError
	when the site cannot answer."""
	bench = tenant_sites.bench_dir()
	command = [
		str(bench / "env" / "bin" / "python"),
		"-c",
		COMMAND_LAUNCHER,
		"--site",
		site,
		"execute",
		TOTALS,
		"--kwargs",
		json.dumps({"month": str(month)}),
	]
	try:
		result = subprocess.run(
			command, cwd=bench / "sites", capture_output=True, text=True, check=False, timeout=TIMEOUT_SECONDS
		)
	except (OSError, subprocess.SubprocessError):
		raise RuntimeError("the site could not be reached") from None
	if result.returncode != 0:
		raise RuntimeError("the site did not answer")
	return parse_totals(result.stdout)


def parse_totals(output: str) -> dict:
	"""The totals JSON is the last line the command printed."""
	for line in reversed([x.strip() for x in (output or "").splitlines() if x.strip()]):
		if line.startswith("{"):
			try:
				data = json.loads(line)
			except ValueError:
				break
			if isinstance(data, dict) and "users" in data:
				return data
			break
	raise RuntimeError("the site answered with something that is not totals")


def collect_usage(month=None, reader=None) -> dict:
	"""Store this month's totals of every active company that has a site. `reader(site, month)` is a test's
	way to stand in for the other sites. Returns {"recorded": [tenant ids], "failed": [tenant ids]}."""
	from sellos.reports.platform import record_usage

	if not is_control_site() and reader is None:
		return {"recorded": [], "failed": []}
	reader = reader or read_site_totals
	first = get_first_day(month or today())
	recorded, failed = [], []
	for tenant in frappe.get_all(
		"Tenant",
		filters={"status": ["in", ACTIVE], "site_name": ["is", "set"]},
		fields=["name", "site_name"],
		limit_page_length=0,
	):
		try:
			totals = reader(tenant.site_name, first)
			record_usage(tenant.name, {**totals, "month": str(first)})
			recorded.append(tenant.name)
		except Exception:
			failed.append(tenant.name)
			frappe.log_error(title="Usage could not be collected", message=f"Company {tenant.name}")
	frappe.db.commit()  # nosemgrep
	return {"recorded": recorded, "failed": failed}


def collect_hourly():
	"""Scheduler entry: only the control site collects."""
	if is_control_site():
		collect_usage()


@sellos_api(PLATFORM_ADMIN)
def refresh_platform_usage():
	"""Read every active company's figures now. Names the companies that could not be read."""
	return collect_usage()  # a company site has no companies to read: it answers nothing
