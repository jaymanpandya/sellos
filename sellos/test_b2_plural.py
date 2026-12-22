"""B2: one helper for a number and its noun, and the messages that use it."""

import frappe
from frappe.tests import UnitTestCase

from sellos.plural import count_noun, is_are


class TestPlural(UnitTestCase):
	def test_one_is_singular_and_anything_else_plural(self):
		self.assertEqual(count_noun(1, "lead"), "1 lead")
		self.assertEqual(count_noun(0, "lead"), "0 leads")
		self.assertEqual(count_noun(2, "seller"), "2 sellers")
		self.assertEqual(count_noun(2, "category", "categories"), "2 categories")
		self.assertEqual((is_are(1), is_are(0), is_are(3)), ("is", "are", "are"))

	def test_the_unit_message_agrees_with_its_count(self):
		from types import SimpleNamespace

		from sellos.inventory.structure import _refuse_if_occupied

		for units, text in (
			([SimpleNamespace(unit_number="A1")], "1 of its units is not Available"),
			([SimpleNamespace(unit_number="A1"), SimpleNamespace(unit_number="A2")], "2 of its units are not Available"),
		):
			with self.assertRaises(frappe.ValidationError) as caught:
				_refuse_if_occupied(units, "The tower")
			self.assertIn(text, str(caught.exception))
