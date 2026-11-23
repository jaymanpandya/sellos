"""SOS-P3-04: the building and micro market master loads from a file, is edited by the Platform Admin
and by nobody else, carries CTS and RERA numbers where known, and never deletes."""

import json
import uuid
from pathlib import Path

import frappe
from frappe.tests import IntegrationTestCase

from sellos.access.matrix import MATRIX
from sellos.access.roles import PLATFORM_ADMIN, ensure_roles
from sellos.intel import master, master_api
from sellos.testing.users import TEST_USERS, create_test_users

MARKET = "Micro Market"
BUILDING = "Building"
METHODS = [m for m in MATRIX if m.startswith("sellos.intel.master_api.")]


def square(west, south, size=0.01):
	east, north = west + size, south + size
	return {
		"type": "Polygon",
		"coordinates": [[[west, south], [east, south], [east, north], [west, north], [west, south]]],
	}


class MasterCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_roles()
		create_test_users()

	def setUp(self):
		frappe.set_user("Administrator")
		self.tag = uuid.uuid4().hex[:8]
		self.addCleanup(self._cleanup)
		self.addCleanup(frappe.set_user, "Administrator")

	def _cleanup(self):
		frappe.set_user("Administrator")
		markets = frappe.get_all(
			MARKET,
			filters=[["market_name", "like", "Sample %"]],
			pluck="name",
		) + frappe.get_all(MARKET, filters=[["market_name", "like", f"t{self.tag}%"]], pluck="name")
		buildings = frappe.get_all(BUILDING, filters={"micro_market": ["in", markets]}, pluck="name")
		frappe.db.delete("Version", {"ref_doctype": BUILDING, "docname": ["in", buildings]})
		frappe.db.delete("Version", {"ref_doctype": MARKET, "docname": ["in", markets]})
		frappe.db.delete(BUILDING, {"name": ["in", buildings]})
		frappe.db.delete(MARKET, {"name": ["in", markets]})

	def as_role(self, key):
		frappe.set_user(TEST_USERS[key]["email"])

	def own_market(self, **values):
		return frappe.get_doc(
			{"doctype": MARKET, "market_name": f"t{self.tag}{values.pop('suffix', 'a')}", **values}
		).insert()

	def counts(self):
		return (
			frappe.db.count(MARKET, {"market_name": ["like", "Sample %"]}),
			frappe.db.count(BUILDING, {"micro_market": ["like", "Sample %"]}),
		)


class TestLoadFromFile(MasterCase):
	"""SOS-P3-04: micro markets and buildings load from the sample corridor file."""

	def test_the_sample_corridor_file_ships_with_the_code(self):
		data = json.loads(master.SAMPLE.read_text(encoding="utf-8"))
		names = [m["market_name"] for m in data["micro_markets"]]
		self.assertEqual(
			names,
			["Sample Bandra", "Sample Khar", "Sample Santacruz", "Sample Vile Parle", "Sample Andheri West"],
		)
		self.assertEqual(len(data["buildings"]), 6)

	def test_loading_the_sample_makes_the_markets_with_boundaries_and_the_buildings(self):
		self.assertEqual(
			master.load_sample(),
			{
				"micro_markets_created": 5,
				"micro_markets_updated": 0,
				"buildings_created": 6,
				"buildings_updated": 0,
			},
		)
		self.assertEqual(self.counts(), (5, 6))
		bandra = frappe.get_doc(MARKET, "Sample Bandra")
		ring = json.loads(bandra.boundary)["coordinates"][0]
		self.assertEqual((len(ring), ring[0], ring[-1]), (5, [72.82, 19.05], [72.82, 19.05]))
		self.assertEqual(bandra.city, "Mumbai")

	def test_a_building_carries_its_cts_and_rera_numbers_where_known(self):
		master.load_sample()
		known = frappe.get_doc(BUILDING, {"building_name": "Sample Sea View Apartments"})
		self.assertEqual((known.cts_number, known.rera_number), ("C.T.S. 101/A", "P51800000001"))
		self.assertEqual(known.aliases, "Sea View Apts\nSeaview Apartments")
		only_cts = frappe.get_doc(BUILDING, {"building_name": "Sample Linking Heights"})
		self.assertEqual((only_cts.cts_number, only_cts.rera_number), ("C.T.S. 205/1 to 3", ""))
		neither = frappe.get_doc(BUILDING, {"building_name": "Sample Garden Court"})
		self.assertEqual((neither.cts_number, neither.rera_number), ("", ""))
		self.assertEqual(frappe.get_doc(BUILDING, {"building_name": "Sample Hill Residency"}).kind, "Project")

	def test_loading_twice_makes_no_duplicates_and_keeps_an_edit_out_of_the_way_of_nothing(self):
		master.load_sample()
		second = master.load_sample()
		self.assertEqual(
			second,
			{
				"micro_markets_created": 0,
				"micro_markets_updated": 5,
				"buildings_created": 0,
				"buildings_updated": 6,
			},
		)
		self.assertEqual(self.counts(), (5, 6))

	def test_a_load_updates_what_the_file_says_and_leaves_other_records_alone(self):
		master.load_sample()
		mine = self.own_market(suffix="x", city="Pune")
		data = json.loads(master.SAMPLE.read_text(encoding="utf-8"))
		data["buildings"][0]["rera_number"] = "P51800000099"
		master.load_data(data)
		self.assertEqual(
			frappe.db.get_value(BUILDING, {"building_name": "Sample Sea View Apartments"}, "rera_number"),
			"P51800000099",
		)
		self.assertEqual(frappe.db.get_value(MARKET, mine.name, "city"), "Pune")

	def test_a_file_in_the_private_files_folder_loads_by_its_name(self):
		name = f"t{self.tag}-master.json"
		path = Path(frappe.get_site_path("private", "files")) / name
		path.write_text(master.SAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
		self.addCleanup(path.unlink, missing_ok=True)
		self.assertEqual(master.load_file(name)["micro_markets_created"], 5)

	def test_a_file_name_that_is_a_path_or_missing_is_refused(self):
		with self.assertRaises(master.MasterError):
			master.load_file("../sites/common_site_config.json")
		with self.assertRaises(frappe.DoesNotExistError):
			master.load_file(f"t{self.tag}-none.json")

	def test_a_file_with_one_wrong_entry_loads_nothing_and_names_every_wrong_entry(self):
		data = json.loads(master.SAMPLE.read_text(encoding="utf-8"))
		open_ring = square(72.8, 19.0)
		open_ring["coordinates"][0].pop()
		data["micro_markets"][1]["boundary"] = open_ring
		data["buildings"][0]["rera_number"] = "not-a-rera"
		data["buildings"][2]["micro_market"] = "Nowhere"
		data["buildings"][3]["kind"] = "Tower"
		with self.assertRaises(master.MasterError) as caught:
			master.load_data(data)
		text = str(caught.exception)
		for entry in ("Micro market 2", "Building 1", "Building 3", "Building 4"):
			self.assertIn(entry, text)
		self.assertEqual(self.counts(), (0, 0))

	def test_the_wrong_shapes_are_refused(self):
		for data in ([], "text", {"micro_markets": [1]}, {"micro_markets": [{"market_name": ""}]}):
			with self.subTest(data=data), self.assertRaises(master.MasterError):
				master.load_data(data)
		with self.assertRaises(master.MasterError):
			master.load_data({"micro_markets": [{"market_name": "Sample A"}, {"market_name": "Sample A"}]})


class TestBoundaryAndNumbers(MasterCase):
	"""SOS-P3-04: boundaries, CTS and RERA numbers are checked on every save."""

	def test_a_boundary_is_stored_as_a_closed_polygon_and_empty_is_allowed(self):
		market = self.own_market(boundary=json.dumps(square(72.8, 19.0)))
		self.assertEqual(json.loads(market.boundary), square(72.8, 19.0))
		self.assertEqual(self.own_market(suffix="b").boundary, "")

	def test_a_wrong_boundary_is_refused(self):
		swapped = {
			"type": "Polygon",
			"coordinates": [[[19.0, 72.8], [19.0, 72.9], [19.1, 72.9], [19.0, 72.8]]],
		}
		bad = {
			"not json": "{",
			"a point": {"type": "Point", "coordinates": [72.8, 19.0]},
			"too few points": {
				"type": "Polygon",
				"coordinates": [[[72.8, 19.0], [72.9, 19.0], [72.8, 19.0]]],
			},
			"latitude first": swapped,
			"letters": {"type": "Polygon", "coordinates": [[["a", "b"]] * 4]},
		}
		for label, value in bad.items():
			with self.subTest(label), self.assertRaises(master.MasterError):
				master.clean_boundary(value if isinstance(value, str) else json.dumps(value))

	def test_a_rera_number_is_tidied_and_a_wrong_one_is_refused(self):
		self.assertEqual(master.clean_rera(" p5180 0000001 "), "P51800000001")
		self.assertEqual(master.clean_rera(None), "")
		for value in ("P5180000001", "51800000001", "PP1800000001", "P5180000000A"):
			with self.subTest(value), self.assertRaises(master.MasterError):
				master.clean_rera(value)

	def test_a_cts_number_is_tidied_and_a_wrong_one_is_refused(self):
		self.assertEqual(master.clean_cts("  C.T.S.   12/A "), "C.T.S. 12/A")
		with self.assertRaises(master.MasterError):
			master.clean_cts("<script>")
		with self.assertRaises(master.MasterError):
			master.clean_cts("1" * 61)

	def test_the_same_building_name_cannot_be_twice_in_one_micro_market(self):
		market = self.own_market()
		values = {"doctype": BUILDING, "building_name": "Twin", "micro_market": market.name}
		frappe.get_doc(values).insert()
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(values).insert()
		other = self.own_market(suffix="b")
		frappe.get_doc({**values, "micro_market": other.name}).insert()  # another micro market is fine

	def test_nothing_is_deleted(self):
		market = self.own_market()
		building = frappe.get_doc(
			{"doctype": BUILDING, "building_name": "Keep", "micro_market": market.name}
		).insert()
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc(BUILDING, building.name, force=True)
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc(MARKET, market.name, force=True)
		self.assertTrue(frappe.db.exists(BUILDING, building.name))


class TestEditsAndPermissions(MasterCase):
	"""SOS-P3-04: admins edit the master through the API; no other role reads or edits it."""

	def test_the_platform_admin_edits_a_building_and_a_micro_market(self):
		market = self.own_market()
		self.as_role("platform_admin")
		made = master_api.save_building(
			{"building_name": "Edit Me", "micro_market": market.name, "cts_number": "C.T.S. 1"}
		)
		self.assertEqual(made["rera_number"], "")
		master_api.save_building(
			{
				"cts_number": "C.T.S. 2/B",
				"rera_number": "P51800000010",
				"aliases": "Edit Me Co-op\nedit me coop",
			},
			name=made["name"],
		)
		row = master_api.list_buildings(micro_market=market.name)["rows"][0]
		self.assertEqual(
			(row["cts_number"], row["rera_number"], row["aliases"]),
			("C.T.S. 2/B", "P51800000010", "Edit Me Co-op\nedit me coop"),
		)
		boundary = json.dumps(square(72.83, 19.06))
		master_api.save_micro_market({"boundary": boundary, "notes": "Moved"}, name=market.name)
		saved = frappe.get_doc(MARKET, market.name)
		self.assertEqual((json.loads(saved.boundary), saved.notes), (square(72.83, 19.06), "Moved"))

	def test_every_edit_is_change_tracked(self):
		# Frappe writes no Version row while tests run, so the test reads the setting that makes it write one.
		for doctype in (MARKET, BUILDING):
			self.assertTrue(frappe.get_meta(doctype).track_changes, doctype)

	def test_a_micro_market_and_a_building_are_switched_off_not_deleted(self):
		market = self.own_market()
		self.as_role("platform_admin")
		made = master_api.save_building({"building_name": "Off", "micro_market": market.name})
		master_api.save_building({"active": 0}, name=made["name"])
		master_api.save_micro_market({"active": 0}, name=market.name)
		self.assertEqual(frappe.db.get_value(BUILDING, made["name"], "active"), 0)
		self.assertEqual(frappe.db.get_value(MARKET, market.name, "active"), 0)
		with self.assertRaises(frappe.ValidationError):
			master_api.save_building({"building_name": "New", "micro_market": market.name})

	def test_a_field_that_is_not_editable_is_refused(self):
		market = self.own_market()
		self.as_role("platform_admin")
		with self.assertRaises(frappe.ValidationError):
			master_api.save_micro_market({"owner": "x"}, name=market.name)
		with self.assertRaises(frappe.ValidationError):
			master_api.save_building({"name": "BLD-1", "building_name": "X", "micro_market": market.name})

	def test_the_listings_filter_by_micro_market_and_search_by_number_or_alias(self):
		first, second = self.own_market(), self.own_market(suffix="b")
		self.as_role("platform_admin")
		master_api.save_building(
			{"building_name": "Alpha", "micro_market": first.name, "rera_number": "P51800000021"}
		)
		master_api.save_building({"building_name": "Beta", "micro_market": second.name, "aliases": "Bee"})
		self.assertEqual(
			[r["building_name"] for r in master_api.list_buildings(micro_market=second.name)["rows"]],
			["Beta"],
		)
		self.assertEqual(
			[r["building_name"] for r in master_api.list_buildings(search="P51800000021")["rows"]], ["Alpha"]
		)
		self.assertEqual(
			[r["building_name"] for r in master_api.list_buildings(search="Bee")["rows"]], ["Beta"]
		)
		counts = {m["name"]: m["buildings"] for m in master_api.list_micro_markets()}
		self.assertEqual((counts[first.name], counts[second.name]), (1, 1))

	def test_the_page_size_is_capped(self):
		self.as_role("platform_admin")
		page = master_api.list_buildings(page_length=100000)
		self.assertLessEqual(len(page["rows"]), master_api.MAX_PAGE)

	def test_the_api_is_for_the_platform_admin_only(self):
		market = self.own_market()
		for key in ("company_admin", "agent", "client", "channel_partner", "sales_manager", "basic"):
			self.as_role(key)
			for method in METHODS:
				name = method.rsplit(".", 1)[1]
				args = {
					"list_micro_markets": {},
					"list_buildings": {},
					"save_micro_market": {"values": {"notes": "x"}, "name": market.name},
					"save_building": {"values": {}},
					"load_master_file": {"file_name": "x.json"},
				}[name]
				with self.subTest(role=key, method=name), self.assertRaises(frappe.PermissionError):
					getattr(master_api, name)(**args)
		self.assertEqual(frappe.db.get_value(MARKET, market.name, "notes"), None)

	def test_only_the_platform_admin_holds_a_permission_on_the_doctypes(self):
		for doctype in (MARKET, BUILDING):
			roles = {p.role: p for p in frappe.get_meta(doctype).permissions}
			self.assertEqual(set(roles), {PLATFORM_ADMIN}, doctype)
			grant = roles[PLATFORM_ADMIN]
			self.assertEqual((grant.read, grant.write, grant.create), (1, 1, 1))
			for right in ("delete", "export", "import", "share", "print", "email"):
				self.assertFalse(grant.get(right), f"{doctype} {right}")

	def test_a_company_role_cannot_read_or_write_the_doctypes_directly(self):
		market = self.own_market()
		for key in ("company_admin", "agent", "client", "channel_partner"):
			self.as_role(key)
			for ptype in ("read", "write", "create"):
				self.assertFalse(frappe.has_permission(MARKET, ptype, market.name), f"{key} {ptype}")
				self.assertFalse(frappe.has_permission(BUILDING, ptype), f"{key} {ptype}")
