"""SOS-P3-15: the LegiScore adapter for Maharashtra Index II (`index2_property`). Every answer is a saved response
read through a fake transport; no test calls LegiScore. The key and the party names are fake."""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from sellos.access.matrix import MATRIX
from sellos.access.registry import allowed_roles
from sellos.access.roles import PLATFORM_ADMIN
from sellos.intel import adapters
from sellos.intel.legiscore import api, client, index2, runs
from sellos.intel.legiscore.index2_fixture import Index2Transport
from sellos.intel.legiscore.test_p3_14_legiscore import FAKE_KEY, FakeClock
from sellos.testing.users import TEST_USERS

SEARCH = "Market Search"
RAW = "Raw Transaction"
MUMBAI = {
	"name": "Fixture Tower Mumbai",
	"market": "Bandra West",
	"cts": ["FX-101"],
	"village": "Bandra",
	"tahsil": "Bandra",
	"district": "Mumbai Suburban",
	"country": "India",
}
PUNE = {
	"name": "Fixture Tower Pune",
	"market": "Wakad",
	"cts": ["FX-201"],
	"village": "Wakad",
	"tahsil": "Mulshi",
	"district": "Pune",
	"country": "India",
}
YEAR = 2024
METHODS = ("estimate_index2_run", "start_index2_run", "list_index2_searches")


class Case(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user(TEST_USERS["platform_admin"]["email"])
		self.addCleanup(frappe.set_user, "Administrator")
		self.clear()
		self.addCleanup(self.clear)
		runs.save_settings(api_key=FAKE_KEY, monthly_budget=100000, per_run_cap=100000, credits_per_search=20)

	def clear(self):
		frappe.db.delete(SEARCH)
		frappe.db.delete(RAW, {"source": index2.SOURCE_NAME})
		frappe.db.delete("Party Name", {"party_name": ["like", "Fixture %"]})
		frappe.db.delete("File", {"attached_to_doctype": RAW})

	def go(self, buildings, scenarios=None, years=(YEAR,), poll=True, clock=None, default="normal"):
		"""Estimate, confirm, submit and (by default) read every answer. Returns (transport, sent)."""
		transport = Index2Transport(scenarios, default=default)
		with patch.object(index2, "buildings_to_search", return_value=buildings):
			got = index2.estimate_run(list(years), transport)
			sent = index2.start_run(list(years), got["credits"], transport=transport)
		if poll:
			clock = clock or FakeClock()
			index2.process_pending(transport, sleep=clock.sleep, clock=clock.clock)
		return transport, sent

	def row(self, cts=None, year=YEAR):
		filters = {"search_type": index2.SEARCH_TYPE, "year": year}
		if cts:
			filters["cts_number"] = cts
		return frappe.get_doc(SEARCH, frappe.get_all(SEARCH, filters=filters, pluck="name")[0])

	def raw_rows(self):
		return frappe.get_all(RAW, filters={"source": index2.SOURCE_NAME}, fields=["*"])


class TestNormalYear(Case):
	"""SOS-P3-15: a normal year stores one raw row per document with its building, CTS number, year and search id."""

	def test_one_raw_row_per_registered_document_with_its_abstract_as_a_private_file(self):
		self.go([PUNE])
		row = self.row("FX-201")
		self.assertEqual((row.coverage, row.status), ("Complete", "Completed"))
		self.assertEqual((row.documents_found, row.documents_stored, row.documents_withheld), (2, 2, 0))
		rows = self.raw_rows()
		self.assertEqual(len(rows), 2)
		for raw in rows:
			self.assertEqual(
				(raw.building, raw.cts_number, raw.year, raw.abstract_status),
				("Fixture Tower Pune", "FX-201", YEAR, "Stored"),
			)
			self.assertEqual(raw.search_id, row.provider_search_id)
			record = json.loads(raw.raw_record)
			self.assertEqual(record["survey_number"], "FX-201")
			self.assertEqual(record["district"], "Pune")
			files = frappe.get_all(
				"File",
				filters={"attached_to_doctype": RAW, "attached_to_name": raw.name},
				fields=["is_private", "file_url", "file_name"],
				ignore_permissions=True,
			)
			self.assertEqual(len(files), 1)
			self.assertEqual(files[0].is_private, 1)
			self.assertTrue(files[0].file_url.startswith("/private/files/"))

	def test_the_adapter_maps_a_document_to_the_canonical_shape(self):
		self.assertEqual(adapters.get_adapter(index2.SOURCE_NAME).kind, index2.SOURCE_NAME)
		record = index2.canonical_record(
			{"document_no": "FXD-1", "registered_on": "2024-03-14", "sro_office": "Fixture SRO"},
			PUNE,
			"FX-201",
			YEAR,
		)
		mapped = index2.Index2Adapter().map_fields(record)
		self.assertEqual(mapped["registration_date"], "2024-03-14")
		self.assertEqual(mapped["survey_number"], "FX-201")
		with self.assertRaises(adapters.SourceError):
			index2.Index2Adapter().fetch_batch()

	def test_the_documents_are_fetched_with_the_documents_path(self):
		transport, _sent = self.go([PUNE])
		paths = [c["path"] for c in transport.calls if "/documents/" in c["path"]]
		self.assertEqual(len(paths), 2)
		self.assertTrue(all(p.startswith("/search/srch_normal_1/documents/abstract_") for p in paths))


class TestEachOutcome(Case):
	"""SOS-P3-15: no documents, timed out, capped, withheld, failed and a changed shape are each recorded as what they are."""

	def test_a_year_with_no_documents_is_no_documents(self):
		self.go([PUNE], default="none")
		row = self.row()
		self.assertEqual((row.coverage, row.documents_found, row.follow_up), ("No documents", 0, ""))
		self.assertEqual(self.raw_rows(), [])

	def test_a_year_still_running_after_twenty_minutes_is_not_searched_never_zero(self):
		self.go([PUNE], default="timeout")
		row = self.row()
		self.assertEqual(
			(row.coverage, row.status, row.follow_up), ("Not searched", "Timed out", "Manual look")
		)
		self.assertNotEqual(row.coverage, "No documents")
		self.assertEqual(row.documents_found, 0)

	def test_a_year_the_portal_timed_out_on_is_not_searched_never_zero(self):
		self.go([PUNE], default="timeout_note")
		row = self.row()
		self.assertEqual((row.coverage, row.follow_up), ("Not searched", "Manual look"))

	def test_a_result_at_the_25_pdf_cap_is_truncated_and_queued_for_a_narrower_search(self):
		self.go([PUNE], default="capped")
		row = self.row()
		self.assertEqual((row.coverage, row.follow_up), ("Truncated", "Narrower search"))
		self.assertEqual((row.documents_found, row.documents_stored), (25, 25))
		self.assertNotEqual(row.coverage, "Complete")

	def test_a_withheld_pdf_is_recorded_as_withheld(self):
		self.go([PUNE], default="withheld")
		row = self.row()
		self.assertEqual((row.coverage, row.documents_withheld, row.documents_stored), ("Complete", 2, 2))
		for raw in self.raw_rows():
			self.assertEqual(raw.abstract_status, "Withheld")
			self.assertEqual(
				frappe.get_all(
					"File",
					filters={"attached_to_doctype": RAW, "attached_to_name": raw.name},
					ignore_permissions=True,
				),
				[],
			)

	def test_a_410_on_the_fetch_is_withheld(self):
		transport = Index2Transport()
		api_client = client.LegiScoreClient(FAKE_KEY, transport=transport)
		with self.assertRaises(client.DocumentWithheld):
			api_client.document("srch_normal_1", "withheld_0009.pdf")
		self.assertEqual(
			index2._fetch_abstract(api_client, "srch_normal_1", {"filename": "withheld_0009.pdf"}),
			("withheld_0009.pdf", None, "Withheld"),
		)

	def test_each_failure_kind_is_recorded(self):
		for kind in ("upstream_unavailable", "invalid_parameters", "cancelled"):
			self.clear()
			self.go([PUNE], default=f"failed_{kind}")
			row = self.row()
			self.assertEqual((row.status, row.coverage, row.failure_kind), ("Failed", "Failed", kind))
			self.assertEqual(row.follow_up, "Manual look")
			self.assertEqual(self.raw_rows(), [])

	def test_a_failure_with_no_kind_is_unknown(self):
		self.go([PUNE], default="failed_none")
		self.assertEqual(self.row().failure_kind, "unknown")

	def test_a_changed_response_shape_raises_an_alert_and_stores_nothing(self):
		before = frappe.db.count("App Notification", {"event": "Market data run failed"})
		self.go([PUNE], default="shape_changed")
		row = self.row()
		self.assertEqual((row.coverage, row.failure_kind), ("Failed", "response_changed"))
		self.assertEqual(self.raw_rows(), [])
		self.assertGreater(frappe.db.count("App Notification", {"event": "Market data run failed"}), before)

	def test_changed_parameter_names_raise_an_alert(self):
		before = frappe.db.count("App Notification", {"event": "Market data run failed"})
		self.go([PUNE], default="failed_invalid_parameters")
		self.assertGreater(frappe.db.count("App Notification", {"event": "Market data run failed"}), before)

	def test_an_echo_that_lacks_a_parameter_we_send_is_a_changed_shape(self):
		data = client._saved("index2_normal")["data"] | {"params": {"search_type": "index2_property"}}
		with self.assertRaises(index2.ShapeChanged):
			index2.parse_result(data, {"search_type": "index2_property", "property_no": "FX-201"})

	def test_an_otp_search_is_recorded_and_never_answered(self):
		transport, _sent = self.go([PUNE], default="otp")
		row = self.row()
		self.assertEqual(
			(row.status, row.coverage, row.follow_up), ("Awaiting OTP", "Awaiting OTP", "Manual look")
		)
		posts = [c for c in transport.calls if c["method"] == "POST"]
		self.assertEqual([c["path"] for c in posts], ["/search"])
		allowed = {("POST", "/search"), ("GET", "/search/srch_otp_1")}
		self.assertTrue(
			all(
				(c["method"], c["path"]) in allowed or c["path"] == "/search/lookups" for c in transport.calls
			)
		)


class TestParameters(Case):
	"""SOS-P3-15: the parameters of a Mumbai and a non Mumbai search, and the guard every submit goes through."""

	def test_a_mumbai_suburban_building_uses_the_mumbai_tab_and_area_name(self):
		transport, _sent = self.go([MUMBAI], poll=False)
		body = next(c["body"] for c in transport.calls if c["method"] == "POST")
		self.assertEqual(
			body,
			{
				"search_type": "index2_property",
				"tab": "mumbai",
				"property_no": "FX-101",
				"year_from": YEAR,
				"area_name": "Bandra",
				"mumbai_district": "Mumbai Suburban",
			},
		)
		self.assertFalse([c for c in transport.calls if c["path"] == "/search/lookups"])

	def test_a_building_elsewhere_resolves_its_place_by_name_through_the_lookups(self):
		transport, _sent = self.go([PUNE], poll=False)
		body = next(c["body"] for c in transport.calls if c["method"] == "POST")
		self.assertEqual(
			set(body), {"search_type", "property_no", "year_from", "district", "tahsil", "village"}
		)
		self.assertEqual((body["property_no"], body["year_from"]), ("FX-201", YEAR))
		lookups = [c["params"] for c in transport.calls if c["path"] == "/search/lookups"]
		self.assertEqual([p["type"] for p in lookups][:3], ["district", "tahsil", "village"])
		self.assertTrue(all(p["limit"] == 10 and p["q"] for p in lookups))

	def test_a_long_cts_number_or_a_non_english_area_is_skipped_with_a_reason(self):
		long_cts = dict(PUNE, cts=["C" * 41])
		marathi = dict(MUMBAI, village="बांद्रे")
		with patch.object(index2, "buildings_to_search", return_value=[long_cts, marathi]):
			searches, _meta, skipped = index2.plan([YEAR], transport=Index2Transport())
		self.assertEqual(searches, [])
		self.assertEqual(len(skipped), 2)
		self.assertIn("40", skipped[0]["reason"])
		self.assertIn("English", skipped[1]["reason"])

	def test_a_search_goes_through_the_client_and_guard(self):
		transport, sent = self.go([PUNE], poll=False)
		post = next(c for c in transport.calls if c["method"] == "POST")
		self.assertEqual(post["headers"]["Idempotency-Key"], self.row().idempotency_key)
		self.assertNotIn("callback_url", post["body"])
		self.assertEqual(sent["credits"], 20)
		self.assertEqual(self.row().credits, 20)

	def test_an_unconfirmed_or_over_cap_run_submits_nothing(self):
		transport = Index2Transport()
		with patch.object(index2, "buildings_to_search", return_value=[PUNE, MUMBAI]):
			with self.assertRaises(frappe.ValidationError):
				index2.start_run([YEAR], None, transport=transport)
			runs.save_settings(per_run_cap=20)
			got = index2.estimate_run([YEAR], transport)
			self.assertTrue(got["refused"])
			with self.assertRaises(frappe.ValidationError):
				index2.start_run([YEAR], got["credits"], transport=transport)
		self.assertFalse([c for c in transport.calls if c["method"] == "POST"])
		self.assertEqual(frappe.db.count(SEARCH), 0)

	def test_the_building_list_is_the_fixture_list_when_the_master_has_none(self):
		with patch("sellos.intel.legiscore.index2.frappe.get_all", return_value=[]):
			buildings = index2.buildings_to_search()
		self.assertEqual({b["name"] for b in buildings}, {"Fixture Tower Mumbai", "Fixture Tower Pune"})
		self.assertTrue(all({"name", "cts", "village", "tahsil", "district"} <= set(b) for b in buildings))


class TestIdempotent(Case):
	"""SOS-P3-15: a re-run of the same year changes nothing."""

	def test_a_re_run_submits_nothing_and_stores_nothing_new(self):
		self.go([PUNE, MUMBAI])
		searches, raws = frappe.db.count(SEARCH), len(self.raw_rows())
		files = frappe.db.count("File", {"attached_to_doctype": RAW})
		spent = runs.month_spend()
		transport, sent = self.go([PUNE, MUMBAI])
		self.assertEqual(sent["submitted"], 0)
		self.assertFalse([c for c in transport.calls if c["method"] == "POST"])
		self.assertEqual(frappe.db.count(SEARCH), searches)
		self.assertEqual(len(self.raw_rows()), raws)
		self.assertEqual(frappe.db.count("File", {"attached_to_doctype": RAW}), files)
		self.assertEqual(runs.month_spend(), spent)

	def test_processing_an_answer_twice_stores_each_document_once(self):
		transport, _sent = self.go([PUNE])
		row = self.row()
		api_client = runs.client(transport)
		parsed = index2.parse_result(client._saved("index2_normal")["data"], json.loads(row.params))
		self.assertEqual(index2.ingest(row, api_client, parsed), {"stored": 0, "withheld": 0})
		self.assertEqual(len(self.raw_rows()), 2)
		self.assertEqual(frappe.db.count("Party Name", {"party_name": ["like", "Fixture %"]}), 4)


class TestPartiesStayOnTheControlSite(Case):
	"""SOS-P3-15: a party name is stored only as a Party Name and never reaches building level data."""

	def test_a_party_name_is_only_in_party_name(self):
		self.go([PUNE])
		self.assertEqual(
			sorted(
				frappe.get_all(
					"Party Name", filters={"party_name": ["like", "Fixture %"]}, pluck="party_role"
				)
			),
			["Buyer", "Buyer", "Seller", "Seller"],
		)
		everything = json.dumps(
			{
				"raw": self.raw_rows(),
				"searches": frappe.get_all(SEARCH, fields=["*"]),
				"listed": api.list_index2_searches(),
				"files": frappe.get_all(
					"File", filters={"attached_to_doctype": RAW}, fields=["*"], ignore_permissions=True
				),
			},
			default=str,
		)
		for word in ("Fixture Buyer", "Fixture Seller", "buyer", "seller"):
			self.assertNotIn(word, everything)
		for field in frappe.get_meta(RAW).fields:
			self.assertNotIn("party", field.fieldname)
		for key in index2.canonical_record({"document_no": "1", "registered_on": "2024-01-01"}, {}, "", 0):
			self.assertIn(key, adapters.FIELDS)

	def test_building_level_data_holds_no_party_name(self):
		self.go([PUNE])
		for doctype in ("Building Market History", "Platform Building"):
			if frappe.db.exists("DocType", doctype):
				self.assertEqual(
					json.dumps(frappe.get_all(doctype, fields=["*"], limit=500), default=str).count(
						"Fixture Buyer"
					),
					0,
				)


class TestApi(Case):
	"""SOS-P3-15: the methods are declared for the Platform Admin only and the list says what each search found."""

	def test_every_method_is_declared_for_the_platform_admin_only_and_in_the_matrix(self):
		for name in METHODS:
			path = f"sellos.intel.legiscore.api.{name}"
			self.assertEqual(MATRIX[path], frozenset({PLATFORM_ADMIN}))
			self.assertEqual(allowed_roles(path), frozenset({PLATFORM_ADMIN}))

	def test_the_list_says_not_searched_and_truncated_and_never_zero_or_complete(self):
		self.go([PUNE, MUMBAI], scenarios={"FX-201": "timeout", "FX-101": "capped"})
		by_cts = {r["cts_number"]: r for r in api.list_index2_searches()}
		self.assertEqual(by_cts["FX-201"]["coverage"], "Not searched")
		self.assertEqual(by_cts["FX-101"]["coverage"], "Truncated")
		self.assertEqual(by_cts["FX-101"]["building"], "Fixture Tower Mumbai")

	def test_the_start_method_polls_and_records_each_search(self):
		with (
			patch.object(index2, "buildings_to_search", return_value=[PUNE]),
			patch.object(client, "default_transport", Index2Transport),
		):
			got = api.estimate_index2_run([YEAR])
			sent = api.start_index2_run([YEAR], got["credits"])
		self.assertEqual(sent["submitted"], 1)
		self.assertEqual(self.row().coverage, "Complete")


class TestFixtureRun(Case):
	"""SOS-P3-15: the browser spec's fixture run leaves a timed out, a capped and a complete search, and no key."""

	def test_the_fixture_run_for_the_browser_spec(self):
		from sellos.tests import ui_fixtures

		self.addCleanup(ui_fixtures.remove_index2_fixture)
		ui_fixtures.use_index2_fixture()
		by_cts = {r["cts_number"]: r for r in api.list_index2_searches()}
		self.assertEqual(by_cts["FX-201"]["coverage"], "Not searched")
		self.assertEqual(by_cts["FX-101"]["coverage"], "Truncated")
		self.assertEqual(by_cts["FX-101"]["documents_found"], 25)
		self.assertEqual(by_cts["FX-202"]["coverage"], "Complete")
		self.assertFalse(runs.state()["key_set"])
