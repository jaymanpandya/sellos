"""SOS-P6-08: a listing is filed by whole place names, so a Kharghar listing is never filed under Khar."""

from frappe.tests import UnitTestCase

from sellos.scraper.scope import Place, match_place

KHAR = Place("MM-KHAR", "Khar", "Mumbai")


class TestPlaceMatching(UnitTestCase):
	def test_khar_and_its_sides_are_khar(self):
		for locality in ("Khar", "khar", "Khar West", "Khar East", "Khar (W), Mumbai"):
			with self.subTest(locality=locality):
				self.assertEqual(match_place({"locality": locality}, [KHAR]), KHAR)

	def test_places_that_only_start_alike_are_not_khar(self):
		for locality in ("Kharghar", "Kharghar, Navi Mumbai", "Kharadi"):
			with self.subTest(locality=locality):
				self.assertIsNone(match_place({"locality": locality}, [KHAR]))

	def test_a_building_name_is_matched_by_whole_words_too(self):
		tower = Place("MM-KHAR", "Khar", "Mumbai", "B-1", "Sea View")
		self.assertEqual(match_place({"building": "SeaView Apartments"}, [tower]), tower)
		self.assertIsNone(match_place({"building": "Sea Viewpoint"}, [tower]))
