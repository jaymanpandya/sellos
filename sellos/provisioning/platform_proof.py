"""Restore timing, rolling upgrade and load test, with their numbers in one report (SOS-P6-12).

    python -m sellos.provisioning.platform_proof restore <source tenant id> <new tenant id> [--report F]
    python -m sellos.provisioning.platform_proof upgrade <tenant id> [<tenant id> ...] [--report F]
    python -m sellos.provisioning.platform_proof load [--report F]

Every target (restore time, number of sites, concurrent users, response times) is read from
platform_proof_settings.json beside this file, so the staging run (SOS-P6-12D) sets the agreed numbers
by editing that file, never code. Each run adds its section to one JSON report file (default
<bench>/logs/platform-proof-report.json). The load test uses the standard library only.

The restore uses sellos.provisioning.backups and drops the restored site afterwards. The upgrade runs
`migrate` on each given tenant site one after the other and compares record counts before and after.
The load test talks to one running server; a local address must be on port 8004 (SellOS's own).
"""

import argparse
import json
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from sellos.provisioning import backups, tenant_sites
from sellos.provisioning.credentials import ProvisionerPasswordMissing

SETTINGS_FILE = Path(__file__).with_name("platform_proof_settings.json")
SELLOS_PORT = 8004
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


class ProofError(RuntimeError):
	pass


def load_settings(path=None):
	"""The targets, from the settings file."""
	return json.loads(Path(path or SETTINGS_FILE).read_text(encoding="utf-8"))


def default_report():
	return tenant_sites.bench_dir() / "logs" / "platform-proof-report.json"


def write_section(report, name, data):
	"""Add one section to the report file, keeping the others. Returns the whole report."""
	path = Path(report or default_report())
	path.parent.mkdir(parents=True, exist_ok=True)
	try:
		content = json.loads(path.read_text(encoding="utf-8"))
	except (OSError, ValueError):
		content = {}
	content[name] = {"at": datetime.now(UTC).isoformat(timespec="seconds"), **data}
	path.write_text(json.dumps(content, indent=1, sort_keys=True), encoding="utf-8")
	return content


# ---------------------------------------------------------------- restore


def run_restore(source_tenant_id, new_tenant_id, settings=None, report=None):
	"""Back the source site up, time the restore as a new site, check the target, drop the new site."""
	settings = settings or load_settings()
	source_site = tenant_sites.names(source_tenant_id)[0]
	new_site = tenant_sites.names(new_tenant_id)[0]
	limit = float(settings["restore"]["max_seconds"])
	with tempfile.TemporaryDirectory(prefix="sellos-proof-") as tmp:
		store = backups.LocalStore(tmp)
		started = time.monotonic()
		stamp = backups.backup_site(store, source_site)
		backup_seconds = time.monotonic() - started
		started = time.monotonic()
		try:
			backups.restore(store, source_site, new_tenant_id, stamp=stamp)
			restore_seconds = time.monotonic() - started
		finally:
			if new_site in tenant_sites.list_sites():
				tenant_sites.drop(new_tenant_id)
	result = {
		"source_site": source_site,
		"backup_seconds": round(backup_seconds, 2),
		"restore_seconds": round(restore_seconds, 2),
		"target_seconds": limit,
		"passed": restore_seconds <= limit,
	}
	write_section(report, "restore", result)
	return result


# ---------------------------------------------------------------- upgrade

COUNT_SNIPPET = """
import json, sys, frappe
site, sites_path, names = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
frappe.init(site=site, sites_path=sites_path)
frappe.connect()
try:
    print(json.dumps({dt: frappe.db.count(dt) for dt in names}))
finally:
    frappe.destroy()
"""


def _child(command):
	bench = tenant_sites.bench_dir()
	try:
		result = subprocess.run(
			command,
			cwd=bench / "sites",
			env=backups._child_env(),
			capture_output=True,
			text=True,
			check=False,
		)
	except OSError as e:
		raise ProofError(f"A command could not be started: {e.strerror}.") from None
	return result


def record_counts(site, doctypes):
	"""{doctype: row count} for a tenant site, read in a child process."""
	bench = tenant_sites.bench_dir()
	command = [
		str(bench / "env" / "bin" / "python"),
		"-c",
		COUNT_SNIPPET,
		site,
		str(bench / "sites"),
		json.dumps(list(doctypes)),
	]
	result = _child(command)
	if result.returncode != 0:
		raise ProofError(f"The record count of {site} failed with exit code {result.returncode}.")
	return json.loads(result.stdout.strip().splitlines()[-1])


def migrate_site(site):
	bench = tenant_sites.bench_dir()
	command = [
		str(bench / "env" / "bin" / "python"),
		"-m",
		"frappe.utils.bench_helper",
		"frappe",
		"--site",
		site,
		"migrate",
	]
	result = _child(command)
	if result.returncode != 0:
		raise ProofError(f"The upgrade of {site} failed with exit code {result.returncode}.")


def run_upgrade(tenant_ids, settings=None, report=None):
	"""Migrate the given tenant sites one at a time, counting records before and after."""
	settings = settings or load_settings()
	doctypes = settings["upgrade"]["counted_doctypes"]
	rows = []
	for tenant_id in tenant_ids:
		site = tenant_sites.names(tenant_id)[0]
		row = {"site": site}
		started = time.monotonic()
		try:
			row["before"] = record_counts(site, doctypes)
			migrate_site(site)
			row["after"] = record_counts(site, doctypes)
			row["lost"] = {
				dt: row["before"][dt] - row["after"][dt]
				for dt in doctypes
				if row["after"][dt] < row["before"][dt]
			}
			row["ok"] = not row["lost"]
		except ProofError as e:
			row["error"] = str(e)
			row["ok"] = False
		row["seconds"] = round(time.monotonic() - started, 2)
		rows.append(row)
	result = {
		"target_sites": int(settings["upgrade"]["sites"]),
		"sites_run": len(rows),
		"sites_ok": sum(1 for r in rows if r["ok"]),
		"sites": rows,
		"passed": bool(rows) and all(r["ok"] for r in rows),
	}
	write_section(report, "upgrade", result)
	return result


# ---------------------------------------------------------------- load


def check_base_url(base_url):
	parsed = urllib.parse.urlparse(base_url)
	if parsed.scheme not in ("http", "https") or not parsed.hostname:
		raise ProofError("The load test address must be an http or https address.")
	local = parsed.hostname in LOCAL_HOSTS or parsed.hostname.endswith(".localhost")
	if local and parsed.port != SELLOS_PORT:
		raise ProofError(f"A local load test runs only against SellOS's own port, {SELLOS_PORT}.")


def _one_request(url, timeout):
	started = time.monotonic()
	try:
		with urllib.request.urlopen(url, timeout=timeout) as response:
			response.read()
			ok = 200 <= response.status < 300
	except (urllib.error.URLError, OSError):
		ok = False
	return time.monotonic() - started, ok


def percentile(values, percent):
	ordered = sorted(values)
	if not ordered:
		return 0.0
	index = max(0, min(len(ordered) - 1, -(-len(ordered) * percent // 100) - 1))
	return ordered[int(index)]


def run_load(settings=None, report=None, base_url=None):
	"""Send concurrent_users threads, each requests_per_user requests, and report response times."""
	settings = settings or load_settings()
	cfg = settings["load"]
	base = (base_url or cfg["base_url"]).rstrip("/")
	check_base_url(base)
	users, per_user = int(cfg["concurrent_users"]), int(cfg["requests_per_user"])
	urls = [base + path for path in cfg["paths"]]
	timeout = float(cfg["timeout_seconds"])
	results, lock = [], threading.Lock()
	barrier = threading.Barrier(users)

	def user(n):
		barrier.wait()
		mine = [_one_request(urls[(n + i) % len(urls)], timeout) for i in range(per_user)]
		with lock:
			results.extend(mine)

	threads = [threading.Thread(target=user, args=(n,)) for n in range(users)]
	started = time.monotonic()
	for thread in threads:
		thread.start()
	for thread in threads:
		thread.join()
	elapsed = time.monotonic() - started
	times = [t for t, _ in results]
	failures = sum(1 for _, ok in results if not ok)
	within = sum(1 for t, ok in results if ok and t <= float(cfg["within_seconds"]))
	percent_within = round(100.0 * within / len(results), 2) if results else 0.0
	result = {
		"base_url": base,
		"concurrent_users": users,
		"requests": len(results),
		"failures": failures,
		"elapsed_seconds": round(elapsed, 2),
		"median_seconds": round(statistics.median(times), 4) if times else 0.0,
		"p95_seconds": round(percentile(times, 95), 4),
		"max_seconds": round(max(times), 4) if times else 0.0,
		"within_seconds": float(cfg["within_seconds"]),
		"percent_within": percent_within,
		"target_percent_within": float(cfg["percent_within"]),
		"passed": bool(results) and failures == 0 and percent_within >= float(cfg["percent_within"]),
	}
	write_section(report, "load", result)
	return result


# ---------------------------------------------------------------- command line


def main(argv=None):
	parser = argparse.ArgumentParser(prog="platform_proof")
	parser.add_argument("command", choices=("restore", "upgrade", "load"))
	parser.add_argument("names", nargs="*")
	parser.add_argument("--report")
	parser.add_argument("--settings")
	args = parser.parse_args(sys.argv[1:] if argv is None else argv)
	try:
		settings = load_settings(args.settings)
		if args.command == "restore":
			if len(args.names) != 2:
				print("usage: restore <source tenant id> <new tenant id>", file=sys.stderr)
				return 2
			result = run_restore(*args.names, settings=settings, report=args.report)
		elif args.command == "upgrade":
			result = run_upgrade(args.names, settings=settings, report=args.report)
		else:
			result = run_load(settings=settings, report=args.report)
	except (tenant_sites.TenantNameError, ProofError, backups.BackupError, tenant_sites.TenantSiteError) as e:
		print(str(e), file=sys.stderr)
		return 1
	except ProvisionerPasswordMissing as e:
		print(str(e), file=sys.stderr)
		return 3
	print(json.dumps(result, indent=1))
	return 0 if result["passed"] else 1


if __name__ == "__main__":
	sys.exit(main())
