"""SOS-P3-05: the matcher ties each transaction to a building with a confidence, sends low confidence records to
a review queue, and saves and reuses reviewer decisions. Measured on 200 hand matched (synthetic) records."""

import json
import uuid
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from sellos.access.matrix import MATRIX
from sellos.access.registry import allowed_roles
from sellos.access.roles import PLATFORM_ADMIN, ensure_roles
from sellos.intel import match_api, match_store, matcher, normalise_store, raw_store
from sellos.intel.test_p3_01_source_adapter import record
from sellos.testing.users import TEST_USERS, create_test_users

GOLDEN = Path(__file__).with_name("golden_matcher.json")


def golden():
	return json.loads(GOLDEN.read_text(encoding="utf-8"))


def building(**over):
	row = {
		"id": "B1",
		"building_name": "Ganesh Kunj",
		"cts_numbers": ["345A"],
		"village": "Bandra",
		"tahsil": "",
		"district": "Mumbai Suburban",
		"area_name": "Bandra",
		"rera_number": "P51800012345",
	}
	row.update(over)
	return row


def clean(**over):
	row = {
		"survey_number": "",
		"locality_en": "",
		"district_en": "Mumbai Suburban",
		"property_description_en": "Flat 302",
	}
	row.update(over)
	return row


class TestGoldenFile(UnitTestCase):
	"""The gate's check: 200 hand matched records, precision at least 95 percent, recall at least 85 percent."""

	def measure(self):
		data = golden()
		right = wrong = missed = 0
		for item in data["records"]:
			result = matcher.match(item["raw"], data["buildings"])
			predicted = result.building if result.status == matcher.MATCHED else None
			truth = item["building"]
			if predicted and predicted == truth:
				right += 1
			elif predicted:
				wrong += 1
			if truth and predicted != truth:
				missed += 1
		return right, wrong, missed

	def test_the_golden_file_has_200_records(self):
		data = golden()
		self.assertEqual(len(data["records"]), 200)
		ids = {b["id"] for b in data["buildings"]}
		for item in data["records"]:
			self.assertTrue(item["building"] is None or item["building"] in ids)

	def test_precision_is_at_least_95_percent(self):
		right, wrong, _missed = self.measure()
		self.assertGreaterEqual(right / (right + wrong), 0.95)

	def test_recall_is_at_least_85_percent(self):
		right, _wrong, missed = self.measure()
		self.assertGreaterEqual(right / (right + missed), 0.85)

	def test_every_record_gets_a_match_or_a_review_status_and_a_confidence(self):
		data = golden()
		for item in data["records"]:
			result = matcher.match(item["raw"], data["buildings"])
			self.assertIn(result.status, (matcher.MATCHED, matcher.REVIEW))
			self.assertTrue(0 <= result.confidence <= 1)
			if result.status == matcher.MATCHED:
				self.assertGreaterEqual(result.confidence, matcher.MATCH_AT)


class TestMatcher(UnitTestCase):
	"""SOS-P3-05: what each kind of evidence does."""

	def test_a_rera_number_matches_alone(self):
		result = matcher.match(clean(property_description_en="Flat 9, RERA P51800012345"), [building()])
		self.assertEqual((result.status, result.building), (matcher.MATCHED, "B1"))
		self.assertEqual(result.confidence, matcher.RERA_P)

	def test_a_cts_number_and_the_place_match(self):
		result = matcher.match(clean(survey_number="CTS No. 345 A", locality_en="Bandra"), [building()])
		self.assertEqual((result.status, result.confidence), (matcher.MATCHED, matcher.CTS_PLACE_P))

	def test_a_cts_number_with_no_place_goes_to_review_with_the_best_building(self):
		result = matcher.match(clean(survey_number="345A"), [building()])
		self.assertEqual((result.status, result.building), (matcher.REVIEW, "B1"))
		self.assertEqual(result.confidence, matcher.CTS_ONLY_P)

	def test_the_same_cts_number_in_another_place_is_not_a_match(self):
		result = matcher.match(clean(survey_number="345A", locality_en="Juhu"), [building()])
		self.assertEqual(result.status, matcher.REVIEW)
		self.assertEqual(result.confidence, matcher.CTS_ELSEWHERE_P)

	def test_the_district_does_not_count_as_a_place(self):
		result = matcher.match(
			clean(survey_number="345A", locality_en=""), [building(village="Mumbai Suburban")]
		)
		self.assertEqual(result.status, matcher.REVIEW)

	def test_a_building_name_and_the_place_match_and_a_small_misspelling_is_allowed(self):
		spoken = clean(property_description_en="Flat 4, Ganesh Kunjj", locality_en="Bandra")
		self.assertEqual(matcher.match(spoken, [building()]).status, matcher.MATCHED)
		no_place = clean(property_description_en="Flat 4, Ganesh Kunj")
		self.assertEqual(matcher.match(no_place, [building()]).status, matcher.REVIEW)

	def test_a_generic_word_alone_is_not_a_name(self):
		other = building(id="B2", building_name="Sunrise Tower", cts_numbers=[], rera_number="")
		result = matcher.match(
			clean(property_description_en="Flat 4, Moon Tower", locality_en="Bandra"), [other]
		)
		self.assertEqual(result.confidence, 0)
		self.assertEqual(result.building, "")

	def test_another_rera_number_in_the_record_cuts_the_confidence(self):
		result = matcher.match(
			clean(survey_number="345A", locality_en="Bandra", property_description_en="RERA P51800099999"),
			[building()],
		)
		self.assertEqual(result.status, matcher.REVIEW)
		self.assertIn("another RERA number", " ".join(result.basis))

	def test_two_buildings_nearly_as_likely_go_to_review_with_a_runner_up(self):
		wing_a = building(id="A", building_name="Lotus Wing A", rera_number="", cts_numbers=["10/2"])
		wing_b = building(id="B", building_name="Lotus Wing B", rera_number="", cts_numbers=["10/2"])
		result = matcher.match(
			clean(survey_number="10/2", locality_en="Bandra", property_description_en="Flat 3, Lotus Wing B"),
			[wing_a, wing_b],
		)
		self.assertEqual(result.status, matcher.REVIEW)
		self.assertTrue(result.building and result.runner_up and result.building != result.runner_up)
		self.assertGreater(result.runner_up_confidence, 0)

	def test_a_part_of_a_cts_number_is_weaker_than_the_same_number(self):
		result = matcher.match(
			clean(survey_number="345/1", locality_en="Bandra"), [building(cts_numbers=["345"])]
		)
		self.assertEqual((result.status, result.confidence), (matcher.REVIEW, matcher.PART_PLACE_P))

	def test_a_record_with_nothing_in_common_is_review_with_confidence_zero(self):
		result = matcher.match(clean(survey_number="9999"), [building()])
		self.assertEqual((result.status, result.confidence, result.building), (matcher.REVIEW, 0.0, ""))

	def test_a_flat_number_is_never_read_as_a_survey_number(self):
		self.assertEqual(matcher.survey_tokens(""), frozenset())
		result = matcher.match(clean(property_description_en="Flat 345A"), [building(rera_number="")])
		self.assertEqual(result.confidence, 0)

	def test_survey_number_spellings(self):
		self.assertEqual(matcher.survey_tokens("CTS No. 345 A, 346/1 & 12"), {"345a", "346/1", "12"})
		self.assertEqual(matcher.survey_tokens("C.T.S. 10 /1"), {"10/1"})

	def test_the_answer_does_not_depend_on_the_order_of_the_buildings(self):
		data = golden()
		for item in data["records"][:40]:
			forward = matcher.match(item["raw"], data["buildings"])
			backward = matcher.match(item["raw"], list(reversed(data["buildings"])))
			self.assertEqual(forward, backward)

	def test_decision_key_needs_a_number_and_ignores_the_flat(self):
		a = clean(survey_number="345A", locality_en="Bandra", property_description_en="Flat 1")
		b = clean(survey_number="CTS 345 A", locality_en="Bandra", property_description_en="Shop 9")
		self.assertTrue(matcher.decision_key(a))
		self.assertEqual(matcher.decision_key(a), matcher.decision_key(b))
		self.assertEqual(matcher.decision_key(clean(property_description_en="Flat 1, Ganesh Kunj")), "")


class MatchCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_roles()
		create_test_users()

	def setUp(self):
		frappe.set_user("Administrator")
		self.tag = uuid.uuid4().hex[:8]
		self.addCleanup(self._cleanup)
		self.buildings = []
		self.source = (
			frappe.get_doc(
				{
					"doctype": "Market Source",
					"source_name": f"t{self.tag}",
					"adapter": "File",
					"file_name": "x.csv",
					"frequency": "Daily",
					"enabled": 1,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def _cleanup(self):
		frappe.set_user("Administrator")
		names = frappe.get_all(match_store.NORMAL, filters={"source": self.source}, pluck="name")
		keys = frappe.get_all(
			match_store.MATCH, filters={"raw_transaction": ["in", names]}, pluck="decision_key"
		)
		frappe.db.delete(match_store.MATCH, {"raw_transaction": ["in", names]})
		frappe.db.delete(match_store.DECISION, {"decision_key": ["in", [k for k in keys if k]]})
		for doctype in (match_store.NORMAL, normalise_store.REVIEW, normalise_store.RAW):
			frappe.db.delete(doctype, {"source": self.source})
		frappe.db.delete("Market Source Run", {"source": self.source})
		frappe.db.delete("Market Source", {"name": self.source})
		frappe.db.delete("Platform Building", {"name": ["in", self.buildings]})

	def platform_building(self, name, **over):
		doc = frappe.get_doc(
			{"doctype": "Platform Building", "building_name": f"{name} {self.tag}", "source": "Test", **over}
		).insert(ignore_permissions=True)
		self.buildings.append(doc.name)
		return doc.name

	def transactions(self, *records):
		raw_store.store(self.source, [(r, r) for r in records])
		normalise_store.normalise_pending(self.source)
		return {
			frappe.db.get_value(match_store.NORMAL, n, "source_record_id"): n
			for n in frappe.get_all(match_store.NORMAL, filters={"source": self.source}, pluck="name")
		}

	def run_matcher(self):
		mine = [c for c in match_store.candidates() if c["id"] in self.buildings]
		with patch.object(match_store, "candidates", return_value=mine):
			return match_store.match_pending()


class TestMatchStore(MatchCase):
	"""SOS-P3-05: results are stored with their confidence, and decisions are saved and reused."""

	def test_each_record_gets_a_match_or_review_status_and_the_confidence_is_stored(self):
		sure = self.platform_building("Sure", cts_numbers="345A", village="Bandra", area_name="Bandra")
		names = self.transactions(
			record(1, survey_number="345A", locality="Bandra"),
			record(2, survey_number="345A", locality=""),
			record(3, survey_number="9999", locality="Bandra", property_description="Flat 1, Nowhere"),
		)
		counts = self.run_matcher()
		self.assertEqual(counts, {"Matched": 1, "Review": 2, "No building": 0})
		one = frappe.get_doc(match_store.MATCH, names["R1"])
		self.assertEqual((one.status, one.platform_building), ("Matched", sure))
		self.assertEqual(one.confidence, matcher.CTS_PLACE_P)
		self.assertEqual(one.matcher_version, matcher.MATCHER_VERSION)
		two = frappe.get_doc(match_store.MATCH, names["R2"])
		self.assertEqual((two.status, two.platform_building, two.confidence), ("Review", sure, 0.6))
		self.assertIn("CTS", two.basis)
		three = frappe.get_doc(match_store.MATCH, names["R3"])
		self.assertEqual((three.status, three.platform_building, three.confidence), ("Review", "", 0))

	def test_running_twice_makes_no_duplicates(self):
		self.platform_building("Once", cts_numbers="77", village="Bandra", area_name="Bandra")
		self.transactions(record(4, survey_number="77", locality="Bandra"))
		self.run_matcher()
		self.assertEqual(self.run_matcher(), {"Matched": 0, "Review": 0, "No building": 0})
		self.assertEqual(
			frappe.db.count(match_store.MATCH, {"raw_transaction": ["in", list(self.names())]}), 1
		)

	def names(self):
		return frappe.get_all(match_store.NORMAL, filters={"source": self.source}, pluck="name")

	def test_a_decision_is_saved_and_reused_for_later_records_and_waiting_ones(self):
		target = self.platform_building("Target", cts_numbers="500", village="Bandra", area_name="Bandra")
		first = self.transactions(
			record(5, survey_number="500", locality="", property_description="Flat 1"),
			record(6, survey_number="500", locality="", property_description="Flat 2"),
		)
		self.run_matcher()
		self.assertEqual(frappe.db.get_value(match_store.MATCH, first["R5"], "status"), "Review")
		frappe.set_user(TEST_USERS["platform_admin"]["email"])
		self.assertEqual(match_store.decide(first["R5"], target), {"settled": 2})
		frappe.set_user("Administrator")
		for key in ("R5", "R6"):
			doc = frappe.get_doc(match_store.MATCH, first[key])
			self.assertEqual((doc.status, doc.platform_building, doc.confidence), ("Matched", target, 1.0))
			self.assertEqual(doc.decided_by, TEST_USERS["platform_admin"]["email"])
		decision = frappe.get_doc(
			match_store.DECISION, frappe.db.get_value(match_store.MATCH, first["R5"], "decision_key")
		)
		self.assertEqual(decision.platform_building, target)
		# a later record with the same key gets the decision, not a guess
		later = self.transactions(record(7, survey_number="500", locality="", property_description="Flat 3"))
		self.run_matcher()
		got = frappe.get_doc(match_store.MATCH, later["R7"])
		self.assertEqual(
			(got.status, got.platform_building, got.basis), ("Matched", target, "Reviewer decision")
		)
		# and a repeat of the whole run keeps it
		match_store.match_pending(force=True)
		self.assertEqual(frappe.db.get_value(match_store.MATCH, first["R6"], "status"), "Matched")

	def test_a_decision_of_no_building_is_saved_and_reused(self):
		names = self.transactions(record(8, survey_number="810", locality="Juhu"))
		self.run_matcher()
		match_store.decide(names["R8"], None)
		self.assertEqual(frappe.db.get_value(match_store.MATCH, names["R8"], "status"), "No building")
		again = self.transactions(record(9, survey_number="810", locality="Juhu"))
		self.run_matcher()
		self.assertEqual(frappe.db.get_value(match_store.MATCH, again["R9"], "status"), "No building")

	def test_a_changed_decision_replaces_the_old_one_and_is_tracked(self):
		a = self.platform_building("A", cts_numbers="601", village="Bandra", area_name="Bandra")
		b = self.platform_building("B", cts_numbers="602", village="Khar", area_name="Khar")
		names = self.transactions(record(10, survey_number="601", locality=""))
		self.run_matcher()
		match_store.decide(names["R10"], a)
		match_store.decide(names["R10"], b)
		key = frappe.db.get_value(match_store.MATCH, names["R10"], "decision_key")
		self.assertEqual(frappe.db.get_value(match_store.DECISION, key, "platform_building"), b)
		self.assertTrue(frappe.get_meta(match_store.DECISION).track_changes)
		self.assertTrue(
			frappe.get_all("Version", filters={"ref_doctype": match_store.DECISION, "docname": key})
		)

	def test_a_decision_needs_a_real_building_and_a_match(self):
		names = self.transactions(record(11))
		self.run_matcher()
		with self.assertRaises(frappe.ValidationError):
			match_store.decide(names["R11"], "PB-NOPE")
		with self.assertRaises(frappe.ValidationError):
			match_store.decide("nope", None)

	def test_a_match_and_a_decision_are_never_deleted(self):
		names = self.transactions(record(12, survey_number="1201"))
		self.run_matcher()
		match_store.decide(names["R12"], None)
		key = frappe.db.get_value(match_store.MATCH, names["R12"], "decision_key")
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc(match_store.MATCH, names["R12"], force=True)
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc(match_store.DECISION, key, force=True)

	def test_the_review_queue_lists_waiting_records_least_sure_first_without_parties(self):
		self.platform_building("Q", cts_numbers="900", village="Bandra", area_name="Bandra")
		self.transactions(
			record(13, survey_number="900", locality=""),
			record(14, survey_number="8888", locality="", property_description="Flat 1, Zzz"),
		)
		self.run_matcher()
		page = match_store.review_queue(page_length=1000)
		mine = [r for r in page["rows"] if r["survey_number"] in ("900", "8888")]
		self.assertEqual([r["survey_number"] for r in mine], ["8888", "900"])
		self.assertEqual(mine[1]["platform_building_name"], f"Q {self.tag}")
		for row in page["rows"]:
			self.assertFalse({"party", "buyer", "seller"} & {k.split("_")[0] for k in row})


class TestMatchApi(MatchCase):
	"""SOS-P3-05: the review queue API is the Platform Admin's, on the control site only."""

	def test_the_methods_are_declared_for_the_platform_admin_only_and_in_the_matrix(self):
		for path in ("sellos.intel.match_api.list_match_review", "sellos.intel.match_api.decide_match"):
			self.assertEqual(allowed_roles(path), frozenset({PLATFORM_ADMIN}))
			self.assertEqual(MATRIX[path], frozenset({PLATFORM_ADMIN}))
		for doctype in (match_store.MATCH, match_store.DECISION):
			perms = frappe.get_meta(doctype).permissions
			self.assertEqual(
				[(p.role, bool(p.write), bool(p.create), bool(p.delete)) for p in perms],
				[(PLATFORM_ADMIN, False, False, False)],
			)

	def test_a_company_site_is_refused(self):
		with patch.object(match_api, "is_control_site", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				match_api.list_match_review()
			with self.assertRaises(frappe.PermissionError):
				match_api.decide_match("x")

	def test_the_platform_admin_lists_and_decides_on_the_control_site(self):
		names = self.transactions(record(20, survey_number="2020"))
		self.run_matcher()
		frappe.set_user(TEST_USERS["platform_admin"]["email"])
		with patch.object(match_api, "is_control_site", return_value=True):
			rows = match_api.list_match_review(page_length=1000)["rows"]
			self.assertIn("2020", [r["survey_number"] for r in rows])
			self.assertEqual(match_api.decide_match(names["R20"]), {"settled": 1})
		self.assertEqual(frappe.db.get_value(match_store.MATCH, names["R20"], "status"), "No building")
