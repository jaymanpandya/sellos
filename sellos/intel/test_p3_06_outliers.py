"""SOS-P3-06: unusual deals (related party sales, token prices, bundled units, parking sold separately) are
flagged, left out of comparables by default, and shown with the reason. Seeded examples of each flag type."""

import uuid
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from sellos.access.matrix import MATRIX
from sellos.access.registry import allowed_roles
from sellos.access.roles import PLATFORM_ADMIN, ensure_roles
from sellos.intel import match_store, normalise_store, outlier_api, outlier_store, outliers, raw_store
from sellos.intel.party_names import store_party_names
from sellos.intel.test_p3_01_source_adapter import record
from sellos.testing.users import TEST_USERS, create_test_users


def clean(**over):
	row = {
		"document_type_en": "Sale deed",
		"property_description_en": "Flat 12, Sea View",
		"consideration_amount": 12500000.0,
		"market_value": 13000000.0,
	}
	row.update(over)
	return row


def types(found):
	return [t for t, _reason in found]


class TestDetect(UnitTestCase):
	"""SOS-P3-06: each flag type is detected, and an ordinary sale is not flagged."""

	def test_an_ordinary_sale_is_not_flagged(self):
		self.assertEqual(outliers.detect(clean(), "Asha Rao", "Vikram Shah"), [])

	def test_related_party_same_person_or_family_name(self):
		self.assertEqual(
			types(outliers.detect(clean(), "Smt Meena Kulkarni", "Suresh Kulkarni")), [outliers.RELATED]
		)
		self.assertEqual(types(outliers.detect(clean(), "Asha Rao", "asha  rao")), [outliers.RELATED])
		self.assertEqual(
			types(outliers.detect(clean(), "Asha Rao and Dev Mehta", "Ravi Mehta")), [outliers.RELATED]
		)

	def test_related_party_by_family_document(self):
		for document in ("Gift deed", "Release deed", "Partition deed", "Deed of relinquishment"):
			self.assertEqual(
				types(outliers.detect(clean(document_type_en=document))), [outliers.RELATED], document
			)

	def test_a_shared_initial_or_short_word_is_not_a_family_name(self):
		self.assertEqual(outliers.detect(clean(), "A B", "C B"), [])
		self.assertEqual(outliers.detect(clean(), "Asha Rao", "Vikram Shah"), [])

	def test_token_price(self):
		self.assertEqual(types(outliers.detect(clean(consideration_amount=1.0))), [outliers.TOKEN])
		self.assertEqual(types(outliers.detect(clean(consideration_amount=0.0))), [outliers.TOKEN])
		self.assertEqual(types(outliers.detect(clean(consideration_amount=5000000.0))), [outliers.TOKEN])
		self.assertEqual(outliers.detect(clean(consideration_amount=None)), [])
		self.assertEqual(outliers.detect(clean(consideration_amount=7000000.0, market_value=None)), [])

	def test_bundled_units(self):
		for text in (
			"Flats 301 and 302, Sea View",
			"Flat Nos 5, 6, Lake Heights",
			"Shop 1 to 4, Main Road",
			"Two flats in Sea View",
			"3 shops in the arcade",
			"A bunch of units in Tower B",
		):
			self.assertEqual(
				types(outliers.detect(clean(property_description_en=text))), [outliers.BUNDLED], text
			)

	def test_a_single_unit_with_a_floor_is_not_bundled(self):
		for text in ("Flat 12, 3rd floor, Sea View", "Flat 302, 3 floor", "Flat 12, Sea View", "Flat 302"):
			self.assertEqual(outliers.detect(clean(property_description_en=text)), [], text)

	def test_parking_sold_separately(self):
		self.assertEqual(
			types(outliers.detect(clean(property_description_en="Car parking space no 5, Sea View"))),
			[outliers.PARKING],
		)
		self.assertEqual(
			types(outliers.detect(clean(property_description_en="Stilt garage 4"))), [outliers.PARKING]
		)
		self.assertEqual(outliers.detect(clean(property_description_en="Flat 12 with one car parking")), [])

	def test_several_flags_and_each_has_a_reason_that_names_no_party(self):
		found = outliers.detect(
			clean(document_type_en="Gift deed", consideration_amount=1.0), "Asha Rao", "Dev Rao"
		)
		self.assertEqual(types(found), [outliers.RELATED, outliers.TOKEN])
		for _t, reason in found:
			self.assertTrue(reason)
			self.assertNotIn("Asha", reason)
			self.assertNotIn("Rao", reason)


class OutlierCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_roles()
		create_test_users()

	def setUp(self):
		frappe.set_user("Administrator")
		self.tag = uuid.uuid4().hex[:8]
		self.addCleanup(self._cleanup)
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
		self.record_ids = []

	def _cleanup(self):
		frappe.set_user("Administrator")
		names = frappe.get_all(outlier_store.NORMAL, filters={"source": self.source}, pluck="name")
		frappe.db.delete(outlier_store.FLAG, {"raw_transaction": ["in", names]})
		frappe.db.delete(outlier_store.PARTY, {"source_record_id": ["in", self.record_ids]})
		for doctype in (outlier_store.NORMAL, normalise_store.REVIEW, normalise_store.RAW):
			frappe.db.delete(doctype, {"source": self.source})
		frappe.db.delete("Market Source Run", {"source": self.source})
		frappe.db.delete("Market Source", {"name": self.source})

	def seed(self, n, **over):
		row = record(n, source_record_id=f"{self.tag}-{n}", **over)
		self.record_ids.append(row["source_record_id"])
		return row

	def transactions(self, *records):
		raw_store.store(self.source, [(r, r) for r in records])
		normalise_store.normalise_pending(self.source)
		return {
			frappe.db.get_value(outlier_store.NORMAL, n, "source_record_id"): n
			for n in frappe.get_all(outlier_store.NORMAL, filters={"source": self.source}, pluck="name")
		}

	def flag_mine(self, names):
		mine = set(names)
		real = frappe.get_all

		def only_mine(doctype, *args, **kwargs):
			rows = real(doctype, *args, **kwargs)
			return (
				[r for r in rows if r in mine]
				if doctype == outlier_store.NORMAL and kwargs.get("pluck")
				else rows
			)

		with patch.object(outlier_store.frappe, "get_all", side_effect=only_mine):
			return outlier_store.flag_pending(force=True)


class TestOutlierStore(OutlierCase):
	"""SOS-P3-06: seeded examples of each flag type, excluded by default, with the reason visible."""

	def seeded(self):
		rows = {
			"ok": self.seed(1),
			"related": self.seed(2),
			"token": self.seed(3, consideration_amount="1", market_value="1,30,00,000"),
			"bundled": self.seed(4, property_description="Flats 301 and 302, Sea View"),
			"parking": self.seed(5, property_description="Car parking space no 5", area_sqft="150"),
		}
		names = self.transactions(*rows.values())
		store_party_names(
			rows["related"]["source_record_id"], buyer="Meena Kulkarni", seller="Suresh Kulkarni"
		)
		store_party_names(rows["ok"]["source_record_id"], buyer="Asha Rao", seller="Vikram Shah")
		return {key: names[row["source_record_id"]] for key, row in rows.items()}, rows

	def test_each_flag_type_is_detected_and_stored_with_its_reason(self):
		names, _rows = self.seeded()
		counts = self.flag_mine(names.values())
		self.assertEqual(counts, {"flagged": 4, "clean": 1})
		expected = {
			"ok": ("", 0),
			"related": (outliers.RELATED, 1),
			"token": (outliers.TOKEN, 1),
			"bundled": (outliers.BUNDLED, 1),
			"parking": (outliers.PARKING, 1),
		}
		for key, (flag, flagged) in expected.items():
			doc = frappe.get_doc(outlier_store.FLAG, names[key])
			self.assertEqual((doc.flag_types, doc.flagged), (flag, flagged), key)
			self.assertEqual(bool(doc.reason), bool(flagged), key)
			self.assertEqual(doc.rules_version, outliers.RULES_VERSION)
			self.assertNotIn("Kulkarni", doc.reason)

	def test_flagged_records_are_excluded_by_default_and_shown_when_asked_with_the_reason(self):
		names, _rows = self.seeded()
		self.flag_mine(names.values())
		mine = set(names.values())
		default = outlier_store.comparables(page_length=200)["rows"]
		self.assertEqual({r.name for r in default} & mine, {names["ok"]})
		everything = {
			r.name: r for r in outlier_store.comparables(include_flagged=True, page_length=200)["rows"]
		}
		self.assertTrue(mine <= set(everything))
		for key in ("related", "token", "bundled", "parking"):
			row = everything[names[key]]
			self.assertTrue(row.flagged)
			self.assertTrue(row.reason)
			self.assertEqual(
				row.flag_types, frappe.db.get_value(outlier_store.FLAG, names[key], "flag_types")
			)
		self.assertFalse(everything[names["ok"]].flagged)

	def test_running_twice_makes_no_duplicates_and_a_rule_change_updates_the_row(self):
		names, _rows = self.seeded()
		self.flag_mine(names.values())
		self.assertEqual(self.flag_mine(names.values()), {"flagged": 4, "clean": 1})
		self.assertEqual(
			frappe.db.count(outlier_store.FLAG, {"raw_transaction": ["in", list(names.values())]}), 5
		)
		with patch.object(outliers, "TOKEN_ABSOLUTE", 0), patch.object(outliers, "TOKEN_RATIO", 0):
			self.flag_mine(names.values())
		self.assertEqual(frappe.db.get_value(outlier_store.FLAG, names["token"], "flagged"), 0)

	def test_a_flag_is_never_deleted(self):
		names, _rows = self.seeded()
		self.flag_mine(names.values())
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc(outlier_store.FLAG, names["ok"], force=True, ignore_permissions=True)


class TestOutlierApi(OutlierCase):
	"""SOS-P3-06: the comparables API is the Platform Admin's, on the control site only."""

	def test_the_method_is_declared_for_the_platform_admin_only_and_in_the_matrix(self):
		path = "sellos.intel.outlier_api.list_comparable_transactions"
		self.assertEqual(allowed_roles(path), frozenset({PLATFORM_ADMIN}))
		self.assertEqual(MATRIX[path], frozenset({PLATFORM_ADMIN}))
		perms = frappe.get_meta(outlier_store.FLAG).permissions
		self.assertEqual(
			[(p.role, bool(p.write), bool(p.create), bool(p.delete)) for p in perms],
			[(PLATFORM_ADMIN, False, False, False)],
		)

	def test_a_company_site_is_refused(self):
		with patch.object(outlier_api, "is_control_site", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				outlier_api.list_comparable_transactions()

	def test_the_platform_admin_reads_comparables_with_flags_and_reasons(self):
		row = self.seed(9, consideration_amount="0")
		names = self.transactions(row)
		self.flag_mine(names.values())
		name = names[row["source_record_id"]]
		frappe.set_user(TEST_USERS["platform_admin"]["email"])
		with patch.object(outlier_api, "is_control_site", return_value=True):
			default = outlier_api.list_comparable_transactions(page_length=200)["rows"]
			shown = outlier_api.list_comparable_transactions(include_flagged=1, page_length=200)["rows"]
		self.assertNotIn(name, [r["name"] for r in default])
		mine = [r for r in shown if r["name"] == name]
		self.assertEqual(len(mine), 1)
		self.assertTrue(mine[0]["flagged"])
		self.assertEqual(mine[0]["flag_types"], outliers.TOKEN)
		self.assertTrue(mine[0]["reason"])
