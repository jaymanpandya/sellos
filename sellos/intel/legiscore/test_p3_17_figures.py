"""SOS-P3-17: figures extracted from LegiScore PDFs wait in a review queue and are rolled up only after a person
approves them. Every extraction here is the fake extractor's; no test calls LegiScore or reads a real PDF."""

import json
from pathlib import Path

import frappe
from frappe.tests import IntegrationTestCase

import sellos
from sellos.access.matrix import MATRIX
from sellos.access.registry import allowed_roles
from sellos.access.roles import AGENT, COMPANY_ADMIN, PLATFORM_ADMIN, SALES_MANAGER
from sellos.intel import adapters, raw_store
from sellos.intel.legiscore import figures, figures_api, index2, rera
from sellos.testing.users import TEST_USERS

FIGURE, ACTION, CORRECTION = figures.FIGURE, figures.ACTION, figures.CORRECTION
PDF = Path(index2.__file__).resolve().parent.parent / "fixtures" / "legiscore" / "documents" / "abstract.pdf"
BUILDING = "P317 Tower"
BUYER, SELLER = "P317 Buyer Name", "P317 Seller Name"
SALE = {"registration_date": "2025-02-10", "consideration_amount": 9500000, "stamp_duty": 570000}
SALE_B = {"registration_date": "2025-03-12", "consideration_amount": 10500000, "stamp_duty": 630000}
STOCK = {"sold_units": 70, "booked_units": 10, "total_units": 120, "disclosed_on": "2026-10-31"}


class Case(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user(TEST_USERS["platform_admin"]["email"])
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.db.rollback)
		self.n = 0

	def raw(self, building=BUILDING):
		"""One Index II row with its abstract PDF, as the adapter stores it (the parties go to Party Name only)."""
		self.n += 1
		index2.ensure_source()
		document = {
			"document_no": f"P317-{frappe.generate_hash(length=8)}",
			"registered_on": "2025-02-10",
			"document_type": "Agreement for Sale",
			"sro_office": "P317 SRO",
			"property_description": "Flat",
			"buyer": BUYER,
			"seller": SELLER,
		}
		record = index2.canonical_record(document, {"district": "Pune", "village": "Wakad"}, "P317-CTS", 2025)
		mapped = adapters.to_canonical(record)
		key = raw_store.dedupe_key(
			index2.SOURCE_NAME, raw_store.record_hash(raw_store.received_record(record))
		)
		extra = {
			"building": building,
			"cts_number": "P317-CTS",
			"year": 2025,
			"search_id": "srch_p317",
			"abstract_status": "Stored",
		}
		raw_store.store(index2.SOURCE_NAME, [(record, mapped, extra)])
		index2._attach(key, "abstract_0001.pdf", PDF.read_bytes())
		return key

	def snapshot(self, project="P317-PROJ", name="P317 Heights", day="2026-11-23"):
		self.n += 1
		doc = frappe.get_doc(
			{
				"doctype": rera.SNAPSHOT,
				"snapshot_key": f"p317:{frappe.generate_hash(length=10)}",
				"project": project,
				"project_name": name,
				"rera_number": "P51800000317",
				"snapshot_date": day,
				"disclosure_file_name": "disclosure_2026_10.pdf",
				"figures_status": "Awaiting extraction",
			}
		)
		doc.flags.ignore_permissions = True
		doc.insert()
		rera._attach(doc.name, "disclosure_2026_10.pdf", PDF.read_bytes())
		return doc.name

	def fake(self, **kw):
		return figures.FakeExtractor(default={"index2": SALE, "disclosure": STOCK}, **kw)

	def queue_sale(self, values=None, building=BUILDING):
		key = self.raw(building)
		extractor = figures.FakeExtractor(results={f"index2:{key}": values or SALE})
		return key, figures.queue_source(figures.index2_source(key), extractor)

	def log(self, name):
		return [r.action for r in figures.list_log(name)]


class TestQueue(Case):
	"""SOS-P3-17: every extracted figure waits in the review queue, with its source PDF, confidence and extractor."""

	def test_an_index_ii_abstract_gives_consideration_stamp_duty_and_date_in_the_queue(self):
		key, name = self.queue_sale()
		(row,) = figures.list_queue()
		self.assertEqual(row.name, name)
		self.assertEqual((row.figure_kind, row.status, row.building), ("Transaction", "Pending", BUILDING))
		self.assertEqual(
			(str(row.registration_date), row.consideration_amount, row.stamp_duty),
			("2025-02-10", 9500000, 570000),
		)
		self.assertEqual((row.extractor, row.confidence), ("Fake extractor", 90))
		self.assertTrue(row.source_file.startswith("/private/files/"))
		self.assertEqual(row.source_key, f"index2:{key}")
		self.assertEqual(self.log(name), ["Queued"])

	def test_a_disclosure_gives_the_sold_and_booked_numbers_in_the_queue(self):
		snap = self.snapshot()
		name = figures.queue_source(figures.disclosure_source(snap), self.fake(confidence=75))
		(row,) = figures.list_queue()
		self.assertEqual(
			(row.figure_kind, row.sold_units, row.booked_units, row.total_units, row.confidence),
			("Inventory", 70, 10, 120, 75),
		)
		self.assertEqual((row.project, row.project_name), ("P317-PROJ", "P317 Heights"))
		self.assertTrue(row.source_file.startswith("/private/files/"))
		self.assertFalse(row.source_file_name.startswith("summary"))
		self.assertEqual(row.name, name)

	def test_nothing_is_rolled_up_while_it_waits(self):
		self.queue_sale()
		self.queue_sale(building="P317 Other")
		figures.queue_source(figures.disclosure_source(self.snapshot()), self.fake())
		self.assertEqual(figures.building_rollup(), [])
		self.assertEqual(figures.project_rollup(), [])
		self.assertEqual(figures.counts()["Pending"], 3)

	def test_the_same_source_is_not_queued_twice(self):
		key, first = self.queue_sale()
		again = figures.queue_source(figures.index2_source(key), self.fake())
		self.assertEqual(again, first)
		self.assertEqual(frappe.db.count(FIGURE), 1)

	def test_queue_all_queues_the_sources_asked_for_and_manual_entry_waits_for_a_person(self):
		self.raw()
		self.raw()
		self.snapshot()
		self.assertEqual(
			figures.queue_all(self.fake(), building=BUILDING), {"queued": 2, "waiting_for_manual_entry": 0}
		)
		self.assertEqual(
			figures.queue_all(self.fake(), project="P317-PROJ"), {"queued": 1, "waiting_for_manual_entry": 0}
		)
		self.assertEqual(
			figures.queue_all(self.fake(), building=BUILDING), {"queued": 0, "waiting_for_manual_entry": 0}
		)
		self.raw()
		self.assertEqual(figures.queue_all(building=BUILDING), {"queued": 0, "waiting_for_manual_entry": 1})

	def test_the_manual_extractor_reads_nothing_so_the_source_waits_for_manual_entry(self):
		key = self.raw()
		self.assertIsNone(figures.queue_source(figures.index2_source(key)))
		self.assertEqual(frappe.db.count(FIGURE), 0)
		name = figures.enter_manually(f"index2:{key}", SALE)
		row = figures.list_queue()[0]
		self.assertEqual((row.name, row.extractor, row.status), (name, "Manual entry", "Pending"))
		self.assertEqual(row.consideration_amount, 9500000)

	def test_bad_figures_are_refused_and_an_unknown_reader_is_refused(self):
		key = self.raw()
		for bad in (
			{**SALE, "consideration_amount": "lots"},
			{**SALE, "consideration_amount": ""},
			{**SALE, "registration_date": "yesterday"},
			{**SALE, "stamp_duty": -5},
		):
			with self.subTest(bad=bad), self.assertRaises(frappe.ValidationError):
				figures.enter_manually(f"index2:{key}", bad)
		snap = self.snapshot()
		for bad in (
			{"sold_units": 5},
			{"sold_units": -1, "booked_units": 1},
			{"sold_units": 1.5, "booked_units": 1},
		):
			with self.subTest(bad=bad), self.assertRaises(frappe.ValidationError):
				figures.enter_manually(f"disclosure:{snap}", bad)
		with self.assertRaises(frappe.ValidationError):
			figures.get_extractor("Sarvam Vision")
		self.assertEqual(frappe.db.count(FIGURE), 0)

	def test_no_real_reader_is_registered_before_the_live_check(self):
		self.assertEqual(sorted(figures._REGISTRY), ["Manual entry"])


class TestReview(Case):
	"""SOS-P3-17: approve, correct and reject are saved and logged, and only an approved figure is rolled up."""

	def test_approval_releases_the_figure_to_the_building_roll_up(self):
		_key, name = self.queue_sale()
		figures.approve(name)
		row = frappe.get_doc(FIGURE, name)
		self.assertEqual((row.status, row.reviewed_by), ("Approved", TEST_USERS["platform_admin"]["email"]))
		self.assertEqual(self.log(name), ["Queued", "Approved"])
		(rollup,) = figures.building_rollup()
		self.assertEqual(
			(rollup["building"], rollup["transactions"], rollup["total_consideration"]),
			(BUILDING, 1, 9500000),
		)
		self.assertEqual((rollup["average_stamp_duty"], rollup["last_registered"]), (570000, "2025-02-10"))

	def test_a_rejected_figure_never_reaches_a_roll_up(self):
		_key, name = self.queue_sale()
		figures.reject(name, "The PDF is a different flat")
		self.assertEqual(
			frappe.db.get_value(FIGURE, name, ["status", "reason"]),
			("Rejected", "The PDF is a different flat"),
		)
		self.assertEqual(self.log(name), ["Queued", "Rejected"])
		self.assertEqual(figures.building_rollup(), [])
		snap = self.snapshot()
		inv = figures.queue_source(figures.disclosure_source(snap), self.fake())
		figures.reject(inv)
		self.assertEqual(figures.project_rollup(), [])

	def test_only_the_approved_one_of_three_appears(self):
		_k1, first = self.queue_sale(SALE)
		_k2, second = self.queue_sale(SALE_B)
		_k3, third = self.queue_sale({**SALE, "consideration_amount": 1})
		figures.approve(first)
		figures.reject(second)
		(rollup,) = figures.building_rollup()
		self.assertEqual((rollup["transactions"], rollup["total_consideration"]), (1, 9500000))
		self.assertEqual(frappe.db.get_value(FIGURE, third, "status"), "Pending")

	def test_a_correction_approves_with_the_new_values_keeps_the_original_and_is_logged(self):
		_key, name = self.queue_sale()
		figures.correct(name, {**SALE, "consideration_amount": 9400000})
		row = frappe.get_doc(FIGURE, name)
		self.assertEqual((row.status, row.corrected, row.consideration_amount), ("Approved", 1, 9400000))
		self.assertEqual(json.loads(row.extracted)["consideration_amount"], 9500000)
		self.assertEqual(self.log(name), ["Queued", "Corrected"])
		detail = json.loads(figures.list_log(name)[-1].detail)
		self.assertEqual(detail["before"]["consideration_amount"], 9500000)
		self.assertEqual(detail["after"]["consideration_amount"], 9400000)
		self.assertEqual(figures.building_rollup()[0]["total_consideration"], 9400000)

	def test_a_correction_is_saved_and_reused_when_the_document_is_read_again(self):
		key, name = self.queue_sale()
		figures.correct(name, {**SALE, "consideration_amount": 9400000})
		self.assertEqual(
			json.loads(frappe.db.get_value(CORRECTION, {"source_key": f"index2:{key}"}, "values"))[
				"consideration_amount"
			],
			9400000,
		)
		# A reader reads the same abstract again and gets the old wrong figure: the correction wins, and it still waits.
		again = figures.re_read(f"index2:{key}", figures.FakeExtractor(results={f"index2:{key}": SALE}))
		row = frappe.get_doc(FIGURE, again)
		self.assertNotEqual(again, name)
		self.assertEqual((row.status, row.consideration_amount, row.corrected), ("Pending", 9400000, 1))
		self.assertIn("earlier correction", row.extractor)
		self.assertEqual(self.log(again), ["Queued", "Re-read"])
		# Until approved, the earlier approved figure is the one rolled up; after, it is superseded, never doubled.
		self.assertEqual(figures.building_rollup()[0]["transactions"], 1)
		figures.approve(again)
		self.assertEqual(frappe.db.get_value(FIGURE, name, "status"), "Superseded")
		self.assertEqual(figures.building_rollup()[0]["transactions"], 1)

	def test_only_a_waiting_figure_can_be_reviewed_and_nothing_is_deleted_or_edited(self):
		_key, name = self.queue_sale()
		figures.approve(name)
		for action in (figures.approve, figures.reject, lambda n: figures.correct(n, SALE)):
			with self.assertRaises(frappe.ValidationError):
				action(name)
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc(FIGURE, name, ignore_permissions=True)
		doc = frappe.get_doc(FIGURE, name)
		doc.consideration_amount = 1
		doc.flags.ignore_permissions = True
		with self.assertRaises(frappe.ValidationError):
			doc.save()
		log = frappe.get_doc(ACTION, frappe.get_all(ACTION, pluck="name")[0])
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc(ACTION, log.name, ignore_permissions=True)


class TestRollUps(Case):
	"""SOS-P3-17: approved figures roll up to building level and project level, and carry no party's name."""

	def test_project_roll_up_has_the_latest_figures_and_the_dated_series(self):
		first = figures.queue_source(
			figures.disclosure_source(self.snapshot(day="2026-11-23")),
			figures.FakeExtractor(
				default={"disclosure": {**STOCK, "sold_units": 60, "disclosed_on": "2026-09-30"}}
			),
		)
		second = figures.queue_source(figures.disclosure_source(self.snapshot(day="2026-11-30")), self.fake())
		figures.approve(first)
		figures.approve(second)
		(project,) = figures.project_rollup()
		self.assertEqual(project["project"], "P317-PROJ")
		self.assertEqual((project["latest"]["sold_units"], project["latest"]["booked_units"]), (70, 10))
		self.assertEqual([s["sold_units"] for s in project["series"]], [60, 70])
		self.assertEqual([s["snapshot_date"] for s in project["series"]], ["2026-11-23", "2026-11-30"])

	def test_the_roll_ups_and_the_queue_carry_no_party_name_or_record_id(self):
		key, name = self.queue_sale()
		figures.approve(name)
		inv = figures.queue_source(figures.disclosure_source(self.snapshot()), self.fake())
		figures.approve(inv)
		out = json.dumps(
			{"b": figures_api.get_building_figures(), "p": figures_api.get_project_figures()}, default=str
		)
		for text in (BUYER, SELLER, key, "source_file", "abstract"):
			self.assertNotIn(text, out)
		everything = json.dumps(
			{
				"queue": figures.list_queue(status="all"),
				"log": figures.list_log(name),
				"rows": frappe.get_all(FIGURE, fields=["*"]),
			},
			default=str,
		)
		for text in (BUYER, SELLER):
			self.assertNotIn(text, everything)

	def test_each_building_is_rolled_up_on_its_own(self):
		for building, values in ((BUILDING, SALE), (BUILDING, SALE_B), ("P317 Other", SALE)):
			_k, name = self.queue_sale(values, building)
			figures.approve(name)
		both = {r["building"]: r for r in figures.building_rollup()}
		self.assertEqual(both[BUILDING]["transactions"], 2)
		self.assertEqual(both[BUILDING]["average_consideration"], 10000000)
		self.assertEqual(both["P317 Other"]["transactions"], 1)
		self.assertEqual(len(figures.building_rollup(BUILDING)), 1)

	def test_nothing_that_feeds_the_matcher_or_a_published_view_reads_the_queue(self):
		root = Path(sellos.__file__).resolve().parent
		allowed = {"figures.py", "figures_api.py", "test_p3_17_figures.py", "ui_fixtures.py", "matrix.py"}
		for path in root.rglob("*.py"):
			if path.name in allowed or "__pycache__" in path.parts or "test_" in path.name:
				continue
			text = path.read_text(encoding="utf-8")
			self.assertNotIn(FIGURE, text, str(path))
			self.assertNotIn("legiscore.figures", text, str(path))


class TestApi(Case):
	"""SOS-P3-17: only the Platform Admin works the queue; the roll ups are role checked."""

	def test_the_declared_roles_are_in_the_matrix(self):
		for name in (
			"get_review_queue",
			"get_figure_log",
			"approve_figure",
			"correct_figure",
			"reject_figure",
			"enter_figure_manually",
		):
			path = f"sellos.intel.legiscore.figures_api.{name}"
			self.assertEqual(MATRIX[path], frozenset({PLATFORM_ADMIN}))
			self.assertEqual(allowed_roles(path), frozenset({PLATFORM_ADMIN}))
		for name in ("get_building_figures", "get_project_figures"):
			path = f"sellos.intel.legiscore.figures_api.{name}"
			readers = frozenset({PLATFORM_ADMIN, COMPANY_ADMIN, SALES_MANAGER, AGENT})
			self.assertEqual((MATRIX[path], allowed_roles(path)), (readers, readers))

	def test_the_platform_admin_works_the_queue_through_the_api(self):
		_key, name = self.queue_sale()
		queue = figures_api.get_review_queue()
		self.assertEqual(queue["counts"]["Pending"], 1)
		self.assertEqual(queue["figures"][0]["name"], name)
		self.assertEqual(
			figures_api.correct_figure(name, json.dumps({**SALE, "stamp_duty": 1}))["counts"]["Approved"], 1
		)
		self.assertEqual([r.action for r in figures_api.get_figure_log(name)], ["Queued", "Corrected"])

	def test_every_other_role_is_refused_the_queue_and_a_client_and_partner_the_roll_ups(self):
		_key, name = self.queue_sale()
		calls = [
			lambda: figures_api.get_review_queue(),
			lambda: figures_api.get_figure_log(name),
			lambda: figures_api.approve_figure(name),
			lambda: figures_api.correct_figure(name, SALE),
			lambda: figures_api.reject_figure(name),
			lambda: figures_api.enter_figure_manually("index2:x", SALE),
		]
		for who in ("company_admin", "sales_manager", "agent", "client", "channel_partner", "basic"):
			frappe.set_user(TEST_USERS[who]["email"])
			for call in calls:
				with self.subTest(who=who), self.assertRaises(frappe.PermissionError):
					call()
		for who in ("client", "channel_partner", "basic"):
			frappe.set_user(TEST_USERS[who]["email"])
			for call in (figures_api.get_building_figures, figures_api.get_project_figures):
				with self.subTest(who=who), self.assertRaises(frappe.PermissionError):
					call()
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			figures_api.get_review_queue()
		self.assertEqual(frappe.db.get_value(FIGURE, name, "status"), "Pending")

	def test_the_readers_of_comparables_may_read_the_approved_roll_ups(self):
		_key, name = self.queue_sale()
		figures.approve(name)
		for who in ("company_admin", "sales_manager", "agent"):
			frappe.set_user(TEST_USERS[who]["email"])
			self.assertEqual(figures_api.get_building_figures()[0]["transactions"], 1)
			self.assertEqual(figures_api.get_project_figures(), [])


class TestFixtureRun(Case):
	"""SOS-P3-17: the browser spec's fixture leaves three figures waiting, read from saved responses."""

	def test_the_fixture_run_for_the_browser_spec(self):
		from sellos.tests import ui_fixtures

		self.addCleanup(ui_fixtures.remove_review_fixture)
		ui_fixtures.use_review_fixture()
		waiting = figures.list_queue()
		self.assertEqual(len(waiting), 3)
		self.assertEqual(sorted(r.figure_kind for r in waiting), ["Inventory", "Transaction", "Transaction"])
		self.assertTrue(all(r.source_file.startswith("/private/files/") for r in waiting))
		self.assertEqual(figures.building_rollup(), [])
		self.assertEqual(figures.project_rollup(), [])
