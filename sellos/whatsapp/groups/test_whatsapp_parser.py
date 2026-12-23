# SellOS prompt 6: reading chat exports and messages. No database.
import io
import zipfile
from datetime import datetime
from pathlib import Path

from frappe.tests import UnitTestCase

from sellos.tests.phones import group_fixture_mobile as fake
from sellos.whatsapp.groups import extract, numbers, parser

FIXTURES = Path(__file__).parents[2] / "tests" / "fixtures" / "whatsapp"
ANDROID = FIXTURES / "WhatsApp Chat with ZZ Test Group.txt"
IPHONE = FIXTURES / "WhatsApp Chat - ZZ Test iPhone Group.txt"
MARKETS = ["Bandra", "Khar", "Juhu"]


def chat(path):
	return parser.parse_chat(parser.read_export(path.name, path.read_bytes()))


def events(parsed, kind):
	return [numbers.normalise(m.sender) for m in parsed.messages if m.event == kind]


class TestParser(UnitTestCase):
	def test_android_twelve_hour_two_digit_year(self):
		parsed = chat(ANDROID)
		self.assertEqual(parsed.group_name, "ZZ Test Group")
		self.assertEqual(events(parsed, parser.JOINED), [fake(1), fake(2)])
		self.assertEqual(events(parsed, parser.LEFT), [fake(6)])
		first = next(m for m in parsed.messages if m.event == parser.MESSAGE)
		self.assertEqual(first.sent_on, datetime(2026, 12, 18, 10, 15))
		self.assertEqual(len(first.text.split("\n")), 4)  # one message over four lines
		names = {m.sender for m in parsed.messages}
		self.assertIn("ZZ Test Saved Contact", names)

	def test_media_and_deleted_messages_carry_no_text(self):
		texts = [m.text for m in chat(ANDROID).messages if m.sender.endswith("00105")]
		self.assertEqual(texts, ["Good morning all", "", ""])

	def test_iphone_twenty_four_hour_and_system_lines(self):
		parsed = chat(IPHONE)
		self.assertEqual(parsed.group_name, "ZZ Test iPhone Group")
		self.assertEqual(events(parsed, parser.JOINED), [fake(20), fake(21), fake(22)])
		self.assertEqual(events(parsed, parser.LEFT), [fake(21)])
		said = [m for m in parsed.messages if m.event == parser.MESSAGE]
		self.assertEqual([m.text for m in said], ["Flat on rent\n2 BHK in Khar\nRent 85,000", ""])
		self.assertEqual(said[0].sent_on, datetime(2026, 12, 18, 21, 15, 30))

	def test_four_digit_year_and_iphone_twelve_hour(self):
		parsed = parser.parse_chat(
			"18/12/2026, 21:05 - ZZ Test A: hello\n[18/12/2026, 9:05:09 PM] ZZ Test B: hello\n"
			"[18/12/26, 12:00:00 AM] ZZ Test C: hello"
		)
		self.assertEqual(
			[m.sent_on for m in parsed.messages],
			[datetime(2026, 12, 18, 21, 5), datetime(2026, 12, 18, 21, 5, 9), datetime(2026, 12, 18, 0, 0)],
		)

	def test_names_from_files_and_zips(self):
		self.assertEqual(parser.group_name_from_file("WhatsApp Chat with ZZ Test Group.txt"), "ZZ Test Group")
		self.assertEqual(parser.group_name_from_file("WhatsApp Chat - ZZ Test Group.zip"), "ZZ Test Group")
		self.assertEqual(parser.group_name_from_file("_chat.txt"), "")
		packed = io.BytesIO()
		with zipfile.ZipFile(packed, "w") as archive:
			archive.writestr("_chat.txt", "18/12/26, 9:00 am - ZZ Test A: hello")
		self.assertIn("ZZ Test A", parser.read_export("x.zip", packed.getvalue()))
		with self.assertRaises(parser.BadExport):
			parser.read_export("x.zip", b"not a zip")
		with self.assertRaises(parser.BadExport):
			parser.read_export("x.pdf", b"")


class TestNumbers(UnitTestCase):
	def test_every_spelling_of_one_number_is_one(self):
		number = fake(1)
		ten = number[3:]
		for spelling in (number, ten, f"0{ten}", f"91{ten}", f"+91 {ten[:5]} {ten[5:]}", f"0091{ten}"):
			self.assertEqual(numbers.normalise(spelling), number, spelling)

	def test_invalid_values_are_not_numbers(self):
		for value in ("ZZ Test", "12345", "", None, fake(1)[:9]):
			self.assertEqual(numbers.normalise(value), "", value)

	def test_numbers_in_text_are_found_and_masked(self):
		text = f"call {fake(50)[3:8]} {fake(50)[8:]} price 2.5 cr"
		self.assertEqual(numbers.in_text(text), [fake(50)])
		self.assertNotIn(fake(50)[3:8], numbers.mask_in(text))
		self.assertIn("2.5 cr", numbers.mask_in(text))


class TestRules(UnitTestCase):
	def test_price_phrases(self):
		for phrase, rent, expected in (
			("2.5 cr", False, 25_000_000),
			("2.5 Cr negotiable", False, 25_000_000),
			("1.2 crore", False, 12_000_000),
			("85 L", False, 8_500_000),
			("85 lakh", False, 8_500_000),
			("price 1.25", False, 12_500_000),
			("asking 85", False, 8_500_000),
			("1.25 negotiable", False, 12_500_000),
			("45k", True, 45_000),
			("rent 85,000", True, 85_000),
			("rent 1.2", True, 120_000),
		):
			self.assertEqual(extract.amount(phrase, rent), expected, phrase)

	def test_a_deposit_and_a_rate_are_not_the_price(self):
		self.assertEqual(extract.amount("deposit 3 L, rent 45k", True), 45_000)
		self.assertIsNone(extract.amount("30k per sq ft", False))

	def test_a_message_with_two_listings_is_split(self):
		reading = extract.by_rules(
			"1) 3 BHK Bandra West, 1200 carpet, 6.25 Cr\n2) 1 BHK Khar on rent 45k, furnished", MARKETS
		)
		first, second = reading.listings
		self.assertEqual((first.kind, first.bhk, first.area_sqft, first.price), ("sale", 3, 1200, 62_500_000))
		self.assertEqual((second.kind, second.bhk, second.rent, second.price), ("rent", 1, 45_000, None))
		self.assertEqual(second.furnishing, "Furnished")
		self.assertLessEqual(second.confidence, 50)

	def test_a_size_or_a_flat_type_is_not_a_place_and_a_name_ends_with_its_line(self):
		for text in (
			"1 BHK Apartment in Juhu\n500 sq ft",
			"2 BHK Flat for Sale in Juhu\nCarpet Area: 780 sqft",
		):
			listing = extract.read_listing(text, "", [])
			self.assertEqual((listing.locality, listing.building), ("Juhu", None), text)
		listing = extract.read_listing("2 BHK in Khar\nRent 85,000", "", [])
		self.assertEqual(listing.locality, "Khar")

	def test_requirement_and_chatter(self):
		reading = extract.by_rules("Requirement: 2 BHK on rent in Bandra, budget 90k", MARKETS)
		self.assertEqual((len(reading.requirements), reading.listings), (1, []))
		self.assertEqual(reading.requirements[0].locality, "Bandra")
		for chatter in ("Good morning all", "Going to office now", "call me at 5", ""):
			self.assertFalse(extract.has_signal(chatter), chatter)
