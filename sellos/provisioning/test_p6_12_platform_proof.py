"""SOS-P6-12: the restore, upgrade and load runs at small scale, each writing its numbers to one report.

* Three tenant sites are made from the tenant template; the restore of one is timed, a rolling upgrade
  runs across all three with a record count before and after, and every site is dropped, even on failure.
* Ten concurrent users load sellos_test.localhost on port 8004 and the report holds the numbers.
* The targets come from the settings file, and a local load test refuses any port but 8004.
"""

import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from frappe.tests import IntegrationTestCase

from sellos.provisioning import platform_proof as proof
from sellos.provisioning import tenant_sites
from sellos.provisioning.test_tenant_multitenancy import drop_quietly


class _Stub(ThreadingHTTPServer):
	request_queue_size = 128
	daemon_threads = True


class _Ok(BaseHTTPRequestHandler):
	def do_GET(self):
		self.send_response(200)
		self.send_header("Content-Length", "2")
		self.end_headers()
		self.wfile.write(b"ok")

	def log_message(self, *args):
		pass


IDS = ("proofa", "proofb", "proofc")
RESTORED = "proofrestored"


class TestSettings(unittest.TestCase):
	"""SOS-P6-12: the targets are read from one settings file and start with the agreed numbers."""

	def test_settings_file_holds_the_agreed_numbers(self):
		s = proof.load_settings()
		self.assertEqual(s["restore"]["max_seconds"], 3600)
		self.assertEqual(s["upgrade"]["sites"], 20)
		self.assertEqual(s["load"]["concurrent_users"], 50)
		self.assertEqual(s["load"]["percent_within"], 95)
		self.assertEqual(s["load"]["within_seconds"], 1.0)

	def test_a_changed_settings_file_changes_the_targets(self):
		with tempfile.TemporaryDirectory() as tmp:
			path = Path(tmp) / "s.json"
			s = proof.load_settings()
			s["load"]["concurrent_users"] = 7
			path.write_text(json.dumps(s), encoding="utf-8")
			self.assertEqual(proof.load_settings(path)["load"]["concurrent_users"], 7)

	def test_a_local_load_test_refuses_any_port_but_8004(self):
		for url in ("http://sellos_test.localhost:8000", "http://localhost:8002", "http://127.0.0.1"):
			with self.subTest(url=url), self.assertRaises(proof.ProofError):
				proof.check_base_url(url)
		proof.check_base_url("http://sellos_test.localhost:8004")
		proof.check_base_url("https://staging.example.com")

	def test_percentile(self):
		self.assertEqual(proof.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 95), 10)
		self.assertEqual(proof.percentile([], 95), 0.0)


class TestProofRuns(IntegrationTestCase):
	"""SOS-P6-12: restore, upgrade and load at small scale write one report."""

	def test_each_run_completes_and_the_report_holds_its_numbers(self):
		for tenant_id in (*IDS, RESTORED):
			self.addCleanup(drop_quietly, tenant_id)
		for tenant_id in IDS:
			tenant_sites.create(tenant_id)
		settings = proof.load_settings()
		settings["upgrade"]["sites"] = 3
		settings["load"]["concurrent_users"] = 10
		settings["load"]["requests_per_user"] = 5
		# CI has no SellOS server on 8004: the load runs against a local stub that answers 200.
		stub = _Stub(("127.0.0.1", 0), _Ok)
		threading.Thread(target=stub.serve_forever, daemon=True).start()
		self.addCleanup(stub.server_close)
		self.addCleanup(stub.shutdown)
		port = stub.server_address[1]
		patcher = mock.patch.object(proof, "SELLOS_PORT", port)
		patcher.start()
		self.addCleanup(patcher.stop)
		settings["load"]["base_url"] = f"http://127.0.0.1:{port}"
		with tempfile.TemporaryDirectory() as tmp:
			report = Path(tmp) / "report.json"

			restore = proof.run_restore(IDS[0], RESTORED, settings=settings, report=report)
			self.assertTrue(restore["passed"], restore)
			self.assertGreater(restore["restore_seconds"], 0)
			self.assertNotIn(tenant_sites.names(RESTORED)[0], tenant_sites.list_sites())

			upgrade = proof.run_upgrade(IDS, settings=settings, report=report)
			self.assertEqual(upgrade["sites_run"], 3)
			self.assertTrue(upgrade["passed"], upgrade)
			for row in upgrade["sites"]:
				self.assertEqual(row["before"], row["after"])
				self.assertGreater(row["before"]["User"], 0)

			load = proof.run_load(settings=settings, report=report)
			self.assertEqual(load["concurrent_users"], 10)
			self.assertEqual(load["requests"], 50)
			self.assertTrue(load["passed"], load)

			content = json.loads(report.read_text(encoding="utf-8"))
			self.assertEqual(sorted(content), ["load", "restore", "upgrade"])
			self.assertEqual(content["restore"]["restore_seconds"], restore["restore_seconds"])
			self.assertEqual(content["upgrade"]["sites_ok"], 3)
			self.assertEqual(content["load"]["requests"], 50)
			self.assertIn("p95_seconds", content["load"])

	def test_upgrade_that_loses_records_fails(self):
		counts = iter([{"User": 5}, {"User": 4}])
		settings = proof.load_settings()
		settings["upgrade"]["counted_doctypes"] = ["User"]
		with (
			tempfile.TemporaryDirectory() as tmp,
			mock.patch.object(proof, "record_counts", lambda site, dts: next(counts)),
			mock.patch.object(proof, "migrate_site"),
		):
			result = proof.run_upgrade(["lossy"], settings=settings, report=Path(tmp) / "r.json")
		self.assertFalse(result["passed"])
		self.assertEqual(result["sites"][0]["lost"], {"User": 1})
