"""SOS-P1-14: back up every tenant site, prune after 30 days and restore a site, on the local folder store.

* A tenant site with records is backed up to a local folder store, restored as a second tenant site, and the
  record counts (and a file) match. Both sites are dropped, even when the test fails.
* Pruning removes backups older than 30 days and keeps the rest, and leaves objects that are not backups.
* The Spaces store signs requests with Signature V4 and a fake key never appears in any output, log, error,
  repr or file.
"""

import io
import logging
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from sellos.provisioning import backups, tenant_sites
from sellos.provisioning.test_tenant_multitenancy import drop_quietly

FAKE_KEY = "fakespaceskey0123456789"
FAKE_SECRET = "fakespacessecret0123456789abcdefghij"
FAKE_ENV = {
	backups.SPACES_KEY_ENV: FAKE_KEY,
	backups.SPACES_SECRET_ENV: FAKE_SECRET,
	backups.SPACES_BUCKET_ENV: "sellos-test-bucket",
	backups.SPACES_REGION_ENV: "blr1",
}
NOW = datetime(2026, 12, 4, 2, 0, 0, tzinfo=UTC)


def stamp_of(days_ago):
	return (NOW - timedelta(days=days_ago)).strftime(backups.STAMP_FORMAT)


class TestPrune(unittest.TestCase):
	"""SOS-P1-14: pruning removes backups older than 30 days and keeps the rest."""

	def test_old_backups_go_and_the_rest_stay(self):
		with tempfile.TemporaryDirectory() as tmp:
			store = backups.LocalStore(tmp)
			site = "sellos_tenant_pruneme.localhost"
			source = Path(tmp) / "source.bin"
			source.write_bytes(b"x")
			keys = {}
			for days in (0, 29, 31, 45):
				for kind in ("database.sql.gz", "files.tar"):
					key = backups.make_key(site, stamp_of(days), kind)
					store.put(key, source)
					keys[(days, kind)] = key
			store.put("notes/readme.txt", source)
			deleted = backups.prune(store, now=NOW)
			self.assertEqual(
				sorted(deleted),
				sorted(keys[(d, k)] for d in (31, 45) for k in ("database.sql.gz", "files.tar")),
			)
			remaining = store.list()
			for days in (0, 29):
				self.assertIn(keys[(days, "database.sql.gz")], remaining)
			for days in (31, 45):
				self.assertNotIn(keys[(days, "database.sql.gz")], remaining)
			self.assertIn("notes/readme.txt", remaining)

	def test_the_stamp_is_in_the_name_with_the_site(self):
		key = backups.make_key("sellos_tenant_a1.localhost", "20261204-020000", "database.sql.gz")
		self.assertEqual(key, "sellos_tenant_a1.localhost/20261204-020000-database.sql.gz")
		self.assertEqual(
			backups.parse_key(key)[:3], ("sellos_tenant_a1.localhost", "20261204-020000", "database.sql.gz")
		)
		self.assertIsNone(backups.parse_key("sellos_tenant_a1.localhost/other.txt"))

	def test_local_store_refuses_a_key_that_leaves_the_folder(self):
		with tempfile.TemporaryDirectory() as tmp:
			with self.assertRaises(backups.BackupError):
				backups.LocalStore(tmp).get("../outside", Path(tmp) / "x")


class TestSpacesStore(unittest.TestCase):
	"""SOS-P1-14: the Spaces store signs with V4, takes its keys only from the environment and never shows them."""

	def test_signature_matches_the_published_v4_example(self):
		# The worked example from the Signature V4 documentation (its keys are public documentation values).
		authorization = backups.sign_v4(
			method="GET",
			host="examplebucket.s3.amazonaws.com",
			path="/test.txt",
			query={},
			headers={
				"Range": "bytes=0-9",
				"x-amz-content-sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
				"x-amz-date": "20130524T000000Z",
			},
			payload_hash="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
			region="us-east-1",
			access_key="AKIAIOSFODNN7EXAMPLE",
			secret_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
			when=datetime(2013, 5, 24, tzinfo=UTC),
		)
		self.assertIn(
			"Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41", authorization
		)

	def test_missing_keys_are_refused_naming_the_variables_only(self):
		with self.assertRaises(backups.SpacesKeysMissing) as ctx:
			backups.SpacesStore(env={backups.SPACES_BUCKET_ENV: "b"})
		self.assertIn(backups.SPACES_KEY_ENV, str(ctx.exception))
		self.assertIn(backups.SPACES_SECRET_ENV, str(ctx.exception))

	def test_endpoint_must_be_https(self):
		with self.assertRaises(backups.BackupError):
			backups.SpacesStore(env={**FAKE_ENV, backups.SPACES_ENDPOINT_ENV: "http://example.com"})

	def test_a_fake_key_never_appears_in_output_logs_errors_or_files(self):
		sent = []

		def fake_urlopen(request, timeout=None):
			sent.append(request)
			raise backups.urllib.error.HTTPError(request.full_url, 403, "Forbidden", request.headers, None)

		store = backups.SpacesStore(env=FAKE_ENV, clock=lambda: NOW)
		out, err = io.StringIO(), io.StringIO()
		with tempfile.TemporaryDirectory() as tmp:
			source = Path(tmp) / "data.bin"
			source.write_bytes(b"payload")
			with (
				self.assertLogs(level=logging.DEBUG) as logs,
				mock.patch("urllib.request.urlopen", fake_urlopen),
				redirect_stdout(out),
				redirect_stderr(err),
			):
				logging.getLogger().debug("start")
				for call in (
					lambda: store.put("a/b", source),
					lambda: store.list(),
					lambda: store.delete("a/b"),
				):
					with self.assertRaises(backups.BackupError) as ctx:
						call()
					self.assertIn("403", str(ctx.exception))
					for secret in (FAKE_KEY, FAKE_SECRET):
						self.assertNotIn(secret, str(ctx.exception))
						self.assertNotIn(secret, repr(ctx.exception))
			everything = (
				out.getvalue()
				+ err.getvalue()
				+ "\n".join(logs.output)
				+ repr(store)
				+ str(vars(store).get("bucket"))
			)
			self.assertNotIn(FAKE_SECRET, everything)
			self.assertNotIn(FAKE_KEY, everything)
			self.assertEqual(len(sent), 3)
			for request in sent:
				# The key id is in the signed header by design; the secret is only ever an input to the signature.
				self.assertNotIn(FAKE_SECRET, str(request.headers))
				self.assertTrue(
					request.full_url.startswith("https://sellos-test-bucket.blr1.digitaloceanspaces.com/")
				)
			self.assertEqual(sent[0].headers["X-amz-content-sha256"], "UNSIGNED-PAYLOAD")

	def test_list_reads_every_page(self):
		head = b'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
		body_b = b"<Contents><Key>b</Key></Contents></ListBucketResult>"
		pages = [
			head
			+ b"<IsTruncated>true</IsTruncated><NextContinuationToken>t1</NextContinuationToken>"
			+ body_b,
			head + b"<IsTruncated>false</IsTruncated><Contents><Key>a</Key></Contents></ListBucketResult>",
		]
		urls = []

		def fake_urlopen(request, timeout=None):
			urls.append(request.full_url)
			response = mock.MagicMock()
			response.__enter__.return_value.read.return_value = pages[len(urls) - 1]
			return response

		store = backups.SpacesStore(env=FAKE_ENV, clock=lambda: NOW)
		with mock.patch("urllib.request.urlopen", fake_urlopen):
			self.assertEqual(store.list(), ["a", "b"])
		self.assertIn("continuation-token=t1", urls[1])


class TestBackupAndRestore(IntegrationTestCase):
	"""SOS-P1-14: back up a tenant site with records, restore it as a second tenant site, counts match."""

	SOURCE, TARGET = "bkpsrc", "bkpdst"
	COUNTED = ("Note", "User", "File", "DocType", "Role", "DocField")

	def counts(self, site):
		frappe.destroy()
		frappe.init(site=site, sites_path=self.sites_path)
		frappe.connect()
		frappe.set_user("Administrator")
		return {dt: frappe.db.count(dt) for dt in self.COUNTED}

	def test_restore_recreates_the_site_with_the_same_counts_and_files(self):
		self.sites_path = frappe.local.sites_path
		start_site = frappe.local.site
		self.addCleanup(drop_quietly, self.SOURCE)
		self.addCleanup(drop_quietly, self.TARGET)
		tenant_sites.create(self.SOURCE)
		source_site = tenant_sites.names(self.SOURCE)[0]
		target_site = tenant_sites.names(self.TARGET)[0]
		try:
			self.counts(source_site)
			for i in range(3):
				frappe.get_doc({"doctype": "Note", "title": f"SOS-P1-14 note {i}", "content": "x"}).insert()
			file_doc = frappe.get_doc(
				{"doctype": "File", "file_name": "sos-p1-14.txt", "content": "restore me", "is_private": 0}
			).insert()
			file_url = file_doc.file_url
			frappe.db.commit()  # the backup command reads the committed database  # nosemgrep
			before = self.counts(source_site)
			self.assertGreaterEqual(before["Note"], 3)
			with tempfile.TemporaryDirectory() as tmp:
				store = backups.LocalStore(tmp)
				with redirect_stdout(io.StringIO()):
					done, failed = backups.backup_all(store, sites=[source_site])
				self.assertEqual(failed, {})
				stamp = done[source_site]
				keys = store.list()
				self.assertIn(backups.make_key(source_site, stamp, "database.sql.gz"), keys)
				self.assertIn(backups.make_key(source_site, stamp, "files.tar"), keys)
				self.assertEqual(backups.restore(store, self.SOURCE, self.TARGET), target_site)
				with self.assertRaises(backups.BackupError):
					backups.restore(store, self.SOURCE, self.TARGET)
			self.assertEqual(self.counts(target_site), before)
			restored = tenant_sites.bench_dir() / "sites" / target_site / "public" / file_url.lstrip("/")
			self.assertEqual(restored.read_text(encoding="utf-8"), "restore me")
		finally:
			frappe.destroy()
			frappe.init(site=start_site, sites_path=self.sites_path)
			frappe.connect()
			frappe.set_user("Administrator")
