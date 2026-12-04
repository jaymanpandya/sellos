"""SOS-N15: the invoice format specification and the designed invoice template.

* docs/INVOICE_FORMAT.md names every block, the numbering, rounding, words and credit note rules, three
  worked examples, and marks every GST item for the accountant.
* The template holds only placeholders and uses only the UI tokens.
* The financial year in the number comes from the date, at both ends of the year.
* No real looking PAN, GSTIN or account number is in the repository.
"""

import datetime
import re
import unittest
from pathlib import Path

from sellos.billing.invoice_number import financial_year, financial_year_label, invoice_number

APP = Path(__file__).resolve().parents[2]
SPEC = APP / "docs" / "INVOICE_FORMAT.md"
TEMPLATE_DIR = APP / "docs" / "invoice-template"
HTML = TEMPLATE_DIR / "invoice.html"
CSS = TEMPLATE_DIR / "invoice.css"
TOKENS = APP / "frontend" / "src" / "theme" / "ui-tokens.css"

PAN = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
GSTIN = re.compile(r"\b[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
LONG_DIGITS = re.compile(r"(?<![\d,.])\d{9,18}(?![\d,.])")
SKIP_DIRS = {"node_modules", "dist", "__pycache__", "public", "regression"}
TEXT_SUFFIXES = {".md", ".html", ".css", ".py", ".js", ".vue", ".json", ".txt", ".yml", ".yaml", ".sh"}

BLOCKS = (
	"Issuer block",
	"Invoice number and date",
	"Terms",
	"Bill to",
	"Particulars",
	"Total and amount in words",
	"Bank details",
	"Remarks",
	"Computer generated line",
)
GST_ITEMS = (
	"GSTIN",
	"Tax code (SAC)",
	"Place of supply",
	"CGST and SGST",
	"IGST",
	"export wording",
	"reverse charge",
	"zero rating",
)


# The one invented value the app shows a user as the shape of a PAN (channel_partner_firm.py, SOS-P7-01).
FORMAT_EXAMPLES = {"ABCPD1234E"}


def _repo_text_files():
	for path in APP.rglob("*"):
		if path.suffix not in TEXT_SUFFIXES or not path.is_file():
			continue
		parts = path.relative_to(APP).parts
		if SKIP_DIRS & set(parts) or any(p.startswith(".") for p in parts):
			continue
		# Tests hold invented values to prove that their own checks work; they are not data.
		if path.name.startswith("test_") or "tests" in parts or "testing" in parts or "cypress" in parts:
			continue
		yield path


class TestN15InvoiceFormat(unittest.TestCase):
	"""SOS-N15 invoice format specification, template and numbering."""

	@classmethod
	def setUpClass(cls):
		cls.spec = SPEC.read_text(encoding="utf-8")
		cls.html = HTML.read_text(encoding="utf-8")
		cls.css = CSS.read_text(encoding="utf-8")
		cls.tokens = TOKENS.read_text(encoding="utf-8")

	def test_spec_names_every_block(self):
		for block in BLOCKS:
			self.assertIn(block, self.spec, block)
		for heading in (
			"## 2. Fields and their sources",
			"## 3. Numbering",
			"## 4. Rounding",
			"## 6. Credit notes",
		):
			self.assertIn(heading, self.spec)

	def test_every_field_row_has_a_source(self):
		table = self.spec.split("## 2. Fields and their sources")[1].split("## 3.")[0]
		rows = [r for r in table.splitlines() if r.startswith("| ") and "---" not in r][2:]
		self.assertGreater(len(rows), 25)
		for row in rows:
			cells = [c.strip() for c in row.strip("|").split("|")]
			self.assertEqual(len(cells), 4, row)
			self.assertTrue(cells[3], row)
			self.assertRegex(cells[3], r"setting|subscription|payment|rule", f"no source: {row}")

	def test_every_placeholder_in_the_template_is_in_the_spec(self):
		names = set(re.findall(r"{{\s*(\w+)\s*}}", self.html))
		self.assertGreater(len(names), 30)
		for name in names:
			self.assertIn("{{ %s }}" % name, self.spec, name)

	def test_three_worked_examples(self):
		for heading in ("### 7.1 Indian customer", "### 7.2 Overseas customer", "### 7.3 Credit note"):
			self.assertIn(heading, self.spec)

	def test_gst_items_marked_for_the_accountant(self):
		mark = "To be confirmed by the accountant"
		for item in GST_ITEMS:
			lines = [ln for ln in self.spec.splitlines() if item in ln]
			self.assertTrue(lines, item)
			self.assertTrue(any(mark in ln for ln in lines), item)
		for label in ("GSTIN", "Tax code (SAC)", "Place of supply"):
			section = [ln for ln in self.html.splitlines() if label in ln]
			self.assertTrue(section, label)
		self.assertGreaterEqual(self.html.count(mark), 5)

	def test_template_holds_only_placeholders(self):
		body = self.html.split("<body>")[1]
		body = re.sub(r"<!--.*?-->", "", body, flags=re.S)
		body = re.sub(r"{{.*?}}", "", body)
		text = re.sub(r"<[^>]+>", " ", body)
		self.assertFalse(re.search(r"\d", text), "a digit outside a placeholder: " + text[:200])
		self.assertNotRegex(self.html, r"https?://", "no outside address in the template")
		self.assertNotRegex(self.html, r"<style|style=", "styles live in invoice.css")

	def test_template_prints_on_a4(self):
		self.assertRegex(self.css, r"@page\s*{[^}]*size:\s*A4")
		self.assertIn("210mm", self.css)
		self.assertIn("print-color-adjust: exact", self.css)

	def test_template_uses_only_ui_tokens(self):
		token_hex = set(re.findall(r"#[0-9a-fA-F]{6}\b", self.tokens.lower()))
		css_hex = set(re.findall(r"#[0-9a-fA-F]{3,8}\b", self.css.lower()))
		self.assertTrue(css_hex)
		self.assertFalse(css_hex - token_hex, f"colours not in ui-tokens.css: {css_hex - token_hex}")
		self.assertNotRegex(self.css, r"\b(?:rgb|rgba|hsl|hsla)\(")
		# Each variable the template defines has the same name and value in ui-tokens.css.
		root = self.css.split(":root {")[1].split("}")[0]
		defined = re.findall(r"(--[\w-]+):\s*([^;]+);", root)
		self.assertGreater(len(defined), 10)
		for name, value in defined:
			match = re.search(re.escape(name) + r":\s*([^;]+);", self.tokens)
			self.assertTrue(match, f"{name} is not a UI token")
			self.assertEqual(match.group(1).split("/*")[0].strip(), value.strip(), name)
		# Every variable it uses is defined, and fonts come only from the token or the self hosted Inter.
		for name in set(re.findall(r"var\((--[\w-]+)\)", self.css)):
			self.assertIn(name, {n for n, _ in defined}, name)
		for family in re.findall(r"font-family:\s*([^;]+);", self.css):
			self.assertIn(family.strip(), ("var(--ui-font)", '"Inter"'))
		self.assertNotRegex(self.css, r"\d+px solid #|\bborder-radius:\s*\d")

	def test_financial_year_from_the_date_at_both_ends(self):
		self.assertEqual(financial_year(datetime.date(2027, 3, 31)), (2026, 2027))
		self.assertEqual(financial_year(datetime.date(2027, 4, 1)), (2027, 2028))
		self.assertEqual(financial_year(datetime.date(2026, 4, 1)), (2026, 2027))
		self.assertEqual(financial_year(datetime.date(2026, 3, 31)), (2025, 2026))
		self.assertEqual(financial_year_label(datetime.date(2027, 3, 31)), "26-27")
		self.assertEqual(financial_year_label(datetime.date(2027, 4, 1)), "27-28")
		self.assertEqual(financial_year_label(datetime.date(2099, 12, 31)), "99-00")

	def test_number_carries_the_year_of_its_date(self):
		self.assertEqual(invoice_number("INV", datetime.date(2027, 3, 31), 7), "INV/26-27/00007")
		self.assertEqual(invoice_number("INV", datetime.date(2027, 4, 1), 1), "INV/27-28/00001")
		self.assertEqual(invoice_number("CN", datetime.date(2027, 4, 1), 1), "CN/27-28/00001")
		self.assertLessEqual(len(invoice_number("ABCD", datetime.date(2027, 4, 1), 99999)), 16)
		for prefix, sequence in (("", 1), ("TOOLONG", 1), ("IN/", 1), ("INV", 0), ("INV", 100000)):
			with self.assertRaises(ValueError):
				invoice_number(prefix, datetime.date(2027, 4, 1), sequence)

	def test_examples_use_the_numbering_rule(self):
		for number, date in (
			("INV/26-27/00001", datetime.date(2026, 4, 14)),
			("INV/26-27/00002", datetime.date(2027, 3, 31)),
			("CN/27-28/00001", datetime.date(2027, 4, 1)),
		):
			self.assertIn(number, self.spec)
			prefix, _, sequence = number.split("/")[0], None, int(number.split("/")[2])
			self.assertEqual(invoice_number(prefix, date, sequence), number)

	def test_no_real_looking_pan_gstin_or_account_number(self):
		scanned = 0
		for path in _repo_text_files():
			text = path.read_text(encoding="utf-8", errors="ignore")
			scanned += 1
			if path.name == Path(__file__).name:
				continue
			pans = set(PAN.findall(text)) - FORMAT_EXAMPLES
			self.assertFalse(pans, f"a PAN looking value in {path}")
			self.assertFalse(GSTIN.findall(text), f"a GSTIN looking value in {path}")
		self.assertGreater(scanned, 100)
		for path in (SPEC, HTML, CSS):
			text = path.read_text(encoding="utf-8")
			self.assertFalse(LONG_DIGITS.findall(text), f"an account number looking value in {path}")

	def test_the_checks_catch_real_looking_values(self):
		self.assertTrue(PAN.search("PAN ABCDE1234F"))
		self.assertTrue(GSTIN.search("27ABCDE1234F1Z5"))
		self.assertTrue(LONG_DIGITS.search("Account 123456789012"))
		self.assertFalse(LONG_DIGITS.search("1,23,456.50"))
