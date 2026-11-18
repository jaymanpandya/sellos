"""SOS-P4-01: developers, projects, units and properties. The records, the RERA number, the unit
status log, who may edit, and the end to end path of a project with units."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from sellos.access.matrix import MATRIX
from sellos.access.registry import declared_methods
from sellos.access.roles import AGENT, COMPANY_ADMIN, PLATFORM_ADMIN, ensure_roles
from sellos.inventory import api
from sellos.inventory.records import check_rera, normalise_rera
from sellos.testing.users import TEST_USERS, create_test_users

DOCTYPES = ("Developer", "Project", "Unit", "Property")
RERA = "P51900012345"


def as_user(key):
	frappe.set_user(TEST_USERS[key]["email"])


class InventoryCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_roles()
		create_test_users()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def make_project(self, key="company_admin", rera=RERA, name="P401 Heights"):
		as_user(key)
		developer = api.save_developer(values={"developer_name": f"{name} Builders", "city": "Mumbai"})
		project = api.save_project(
			values={
				"project_name": name,
				"developer": developer["name"],
				"rera_number": rera,
				"city": "Mumbai",
				"locality": "Andheri West",
			}
		)
		return project["project"]["name"]

	def unit_values(self, project, number="1201", **extra):
		return {
			"project": project,
			"unit_number": number,
			"configuration": "2 BHK",
			"carpet_area": 745.5,
			"floor": 12,
			"parking": 1,
			**extra,
		}


class TestTheRecords(InventoryCase):
	"""SOS-P4-01: what each record holds."""

	def test_a_project_with_units_end_to_end(self):
		project = self.make_project()
		saved = api.save_unit(values=self.unit_values(project))
		api.save_unit(values=self.unit_values(project, "1202", configuration="3 BHK", carpet_area=1010))
		view = api.get_project(project)
		self.assertEqual(view["project"]["rera_number"], RERA)
		self.assertEqual(view["project"]["project_name"], "P401 Heights")
		self.assertEqual([u["unit_number"] for u in view["units"]], ["1201", "1202"])
		first = view["units"][0]
		self.assertEqual(
			(first["configuration"], first["carpet_area"], first["floor"], first["parking"], first["status"]),
			("2 BHK", 745.5, 12, 1, "Available"),
		)
		self.assertEqual(saved["status"], "Available")
		listed = api.list_projects()
		self.assertEqual(listed[0]["units"], {"Available": 2, "Held": 0, "Sold": 0})

	def test_the_rera_number_is_stored_normalised_and_unique(self):
		project = self.make_project(rera=" p51900 012345 ")
		self.assertEqual(frappe.db.get_value("Project", project, "rera_number"), RERA)
		self.assertEqual(normalise_rera("p5190 0012345"), "P51900012345")
		with self.assertRaises(frappe.DuplicateEntryError):
			api.save_project(
				values={"project_name": "Other", "developer": "P401 Heights Builders", "rera_number": RERA}
			)

	def test_a_project_needs_a_valid_rera_number(self):
		as_user("agent")
		developer = api.save_developer(values={"developer_name": "P401 Needs Rera"})["name"]
		for bad in ("", "  ", "ab", "P519 00012345!"):
			with self.assertRaises((frappe.ValidationError, frappe.MandatoryError), msg=repr(bad)):
				api.save_project(
					values={"project_name": "No Rera", "developer": developer, "rera_number": bad}
				)
		self.assertEqual(
			check_rera("PRM/KA/RERA/1251/309/PR/171210/001234"), "PRM/KA/RERA/1251/309/PR/171210/001234"
		)

	def test_a_unit_number_is_unique_in_its_project_only(self):
		project = self.make_project()
		api.save_unit(values=self.unit_values(project))
		with self.assertRaises(frappe.DuplicateEntryError):
			api.save_unit(values=self.unit_values(project, " 1201 "))
		other = self.make_project(rera="P51900099999", name="P401 Second")
		api.save_unit(values=self.unit_values(other))  # the same number in another project is fine

	def test_measures_are_checked(self):
		project = self.make_project()
		for bad in ({"carpet_area": 0}, {"carpet_area": -5}, {"parking": -1}, {"configuration": "9 BHK"}):
			with self.assertRaises(frappe.ValidationError, msg=str(bad)):
				api.save_unit(values=self.unit_values(project, **bad))

	def test_a_unit_status_is_available_held_or_sold(self):
		project = self.make_project()
		with self.assertRaises(frappe.ValidationError):
			api.save_unit(values=self.unit_values(project, status="Booked"))

	def test_a_secondary_property_holds_the_same_measures_and_a_status(self):
		as_user("agent")
		saved = api.save_property(
			values={
				"title": "P401 Sea View Flat",
				"property_type": "Apartment",
				"configuration": "3 BHK",
				"carpet_area": 1180,
				"floor": 7,
				"parking": 2,
				"city": "Mumbai",
				"locality": "Bandra",
			}
		)
		self.assertEqual((saved["status"], saved["parking"], saved["carpet_area"]), ("Available", 2, 1180))
		self.assertEqual([row["to_status"] for row in saved["status_log"]], ["Available"])
		self.assertEqual([p["title"] for p in api.list_properties(search="Bandra")], ["P401 Sea View Flat"])
		with self.assertRaises(frappe.ValidationError):
			api.save_property(values={"title": "Bad", "property_type": "Apartment", "carpet_area": 0})

	def test_a_record_is_archived_never_deleted(self):
		project = self.make_project()
		unit = api.save_unit(values=self.unit_values(project))["name"]
		for doctype, name in (("Unit", unit), ("Project", project)):
			with self.assertRaises(frappe.PermissionError):
				frappe.delete_doc(doctype, name, force=True)
		api.set_inventory_archived("Unit", unit)
		self.assertEqual(api.get_project(project)["units"], [])
		with self.assertRaises(frappe.PermissionError):
			api.set_inventory_archived("Lead", "x")
		api.set_inventory_archived("Project", project)
		self.assertEqual(api.list_projects(), [])
		self.assertEqual(len(api.list_projects(include_archived=1)), 1)
		with self.assertRaises(frappe.ValidationError):
			api.save_unit(values=self.unit_values(project, "1301"))  # an archived project takes no unit

	def test_every_field_is_change_tracked_and_nothing_can_be_deleted(self):
		for doctype in DOCTYPES:
			meta = frappe.get_meta(doctype)
			self.assertTrue(meta.track_changes, doctype)
			for row in meta.permissions:
				self.assertFalse(row.delete, f"{doctype} {row.role}")
				self.assertFalse(row.export, f"{doctype} {row.role}")


class TestTheStatusLog(InventoryCase):
	"""SOS-P4-01: every change of a unit's status is logged."""

	def test_a_new_unit_starts_its_log_and_each_change_adds_a_line(self):
		project = self.make_project()
		unit = api.save_unit(values=self.unit_values(project))["name"]
		as_user("agent")
		api.save_unit(name=unit, values={"status": "Held"})
		saved = api.save_unit(name=unit, values={"status": "Sold"})
		self.assertEqual(
			[(r["from_status"], r["to_status"]) for r in saved["status_log"]],
			[("", "Available"), ("Available", "Held"), ("Held", "Sold")],
		)
		self.assertEqual(
			[r["changed_by"] for r in saved["status_log"]],
			[TEST_USERS["company_admin"]["email"], *[TEST_USERS["agent"]["email"]] * 2],
		)
		self.assertTrue(all(r["changed_on"] for r in saved["status_log"]))

	def test_an_edit_that_leaves_the_status_alone_adds_no_line(self):
		project = self.make_project()
		unit = api.save_unit(values=self.unit_values(project))["name"]
		saved = api.save_unit(name=unit, values={"floor": 13, "status": "Available"})
		self.assertEqual(saved["floor"], 13)
		self.assertEqual(len(saved["status_log"]), 1)

	def test_the_log_cannot_be_written_by_hand(self):
		project = self.make_project()
		unit = api.save_unit(values=self.unit_values(project))["name"]
		doc = frappe.get_doc("Unit", unit)
		doc.status_log[0].to_status = "Sold"
		with self.assertRaises(frappe.PermissionError):
			doc.save()
		doc = frappe.get_doc("Unit", unit)
		doc.set("status_log", [])
		with self.assertRaises(frappe.PermissionError):
			doc.save()
		fresh = frappe.get_doc(
			{
				"doctype": "Unit",
				**self.unit_values(project, "1401"),
				"status": "Held",
				"status_log": [{"from_status": "Sold", "to_status": "Sold"}],
			}
		).insert()
		self.assertEqual([(r.from_status, r.to_status) for r in fresh.status_log], [("", "Held")])

	def test_a_property_logs_its_changes_too(self):
		as_user("agent")
		name = api.save_property(values={"title": "P401 Flat", "property_type": "Villa", "carpet_area": 900})[
			"name"
		]
		saved = api.save_property(name=name, values={"status": "Held"})
		self.assertEqual([r["to_status"] for r in saved["status_log"]], ["Available", "Held"])
		self.assertEqual([p["name"] for p in api.list_properties(status="Held")], [name])


class TestWhoMayEdit(InventoryCase):
	"""SOS-P4-01: only permitted roles read or edit inventory."""

	def test_the_company_admin_and_the_agent_may_edit(self):
		for key in ("company_admin", "agent"):
			project = self.make_project(key, rera=f"P5190001{len(key):04d}", name=f"P401 {key}")
			as_user(key)
			saved = api.save_unit(values=self.unit_values(project))
			api.save_unit(name=saved["name"], values={"status": "Held"})
			for doctype in DOCTYPES:
				for ptype in ("read", "write", "create"):
					self.assertTrue(frappe.has_permission(doctype, ptype), f"{key} {doctype} {ptype}")
				self.assertFalse(frappe.has_permission(doctype, "delete"), f"{key} {doctype}")

	def test_every_other_role_is_refused_every_method(self):
		project = self.make_project()
		unit = api.save_unit(values=self.unit_values(project))["name"]
		calls = [
			lambda: api.list_developers(),
			lambda: api.save_developer(values={"developer_name": "Intruder"}),
			lambda: api.list_projects(),
			lambda: api.get_project(project),
			lambda: api.save_project(name=project, values={"project_name": "Hijacked"}),
			lambda: api.save_unit(name=unit, values={"status": "Sold"}),
			lambda: api.list_properties(),
			lambda: api.save_property(
				values={"title": "Intruder", "property_type": "Villa", "carpet_area": 1}
			),
			lambda: api.set_inventory_archived("Unit", unit),
		]
		for key in ("platform_admin", "channel_partner", "client", "sales_manager", "basic"):
			as_user(key)
			for call in calls:
				with self.assertRaises(frappe.PermissionError, msg=key):
					call()
			for doctype in DOCTYPES:
				self.assertFalse(frappe.has_permission(doctype, "read"), f"{key} {doctype}")
				self.assertFalse(frappe.has_permission(doctype, "write"), f"{key} {doctype}")
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Unit", unit, "status"), "Available")
		self.assertEqual(frappe.db.get_value("Project", project, "project_name"), "P401 Heights")

	def test_the_roles_are_in_the_permission_matrix(self):
		methods = [path for path in declared_methods() if path.startswith("sellos.inventory.api.")]
		self.assertEqual(len(methods), 9)
		for path in methods:
			self.assertEqual(MATRIX[path], frozenset({AGENT, COMPANY_ADMIN}), path)
			self.assertNotIn(PLATFORM_ADMIN, MATRIX[path])


class TestTheFixtures(InventoryCase):
	"""SOS-P4-01: the regression seed and the spec's clean up, read back."""

	def test_the_regression_seed_makes_the_inventory_once_and_through_the_api(self):
		from sellos.tests import ui_fixtures

		agent = TEST_USERS["agent"]["email"]
		for _ in range(2):  # the second run changes nothing
			ui_fixtures._seed_inventory(TEST_USERS["company_admin"]["email"], agent)
		frappe.set_user("Administrator")
		project = frappe.db.get_value("Project", {"project_name": "Regression Heights"}, "name")
		self.assertEqual(frappe.db.get_value("Project", project, "rera_number"), "PREGRESSION001")
		units = frappe.get_all(
			"Unit", filters={"project": project}, fields=["unit_number", "status"], order_by="unit_number"
		)
		self.assertEqual(
			[(u.unit_number, u.status) for u in units],
			[("1201", "Available"), ("1202", "Held"), ("1203", "Sold")],
		)
		sold = frappe.get_doc("Unit", {"project": project, "unit_number": "1203"})
		self.assertEqual(
			[(r.from_status, r.to_status, r.changed_by) for r in sold.status_log],
			[
				("", "Available", TEST_USERS["company_admin"]["email"]),
				("Available", "Held", agent),
				("Held", "Sold", agent),
			],
		)
		flat = frappe.get_doc("Property", {"title": "Regression Sea View Flat"})
		self.assertEqual((flat.status, len(flat.status_log)), ("Held", 2))
		self.assertEqual(frappe.db.count("Project", {"project_name": "Regression Heights"}), 1)

	def test_the_spec_clean_up_removes_only_gate_inventory(self):
		from sellos.tests import ui_fixtures

		project = self.make_project(name="Gate Inventory P401", rera="P51900077777")
		api.save_unit(values=self.unit_values(project))
		api.save_property(values={"title": "Gate Inventory Flat", "property_type": "Villa", "carpet_area": 9})
		keep = self.make_project(name="Keep P401", rera="P51900088888")
		frappe.set_user("Administrator")
		with patch.object(frappe.db, "commit"):  # the fixture commits for cy.bench. This test must not.
			removed = ui_fixtures.remove_gate_inventory()
		self.assertEqual(removed, {"developers": 1, "projects": 1, "units": 1, "properties": 1})
		self.assertFalse(frappe.db.exists("Project", project))
		self.assertEqual(frappe.db.count("Unit", {"project": project}), 0)
		self.assertTrue(frappe.db.exists("Project", keep))
