"""Invoice numbers and the financial year (SOS-N15, docs/INVOICE_FORMAT.md section 3).

The financial year in an invoice number is always derived from the invoice date, April to March.
It is never typed. SOS-P6-06 builds the numbering series on these two functions.
"""

import datetime

FY_START_MONTH = 4
MAX_NUMBER_LENGTH = 16


def financial_year(invoice_date: datetime.date) -> tuple[int, int]:
	"""Return (start year, end year) of the April to March year that holds the date."""
	start = invoice_date.year if invoice_date.month >= FY_START_MONTH else invoice_date.year - 1
	return start, start + 1


def financial_year_label(invoice_date: datetime.date) -> str:
	"""The short label used in the number, such as 26-27."""
	start, end = financial_year(invoice_date)
	return f"{start % 100:02d}-{end % 100:02d}"


def invoice_number(prefix: str, invoice_date: datetime.date, sequence: int) -> str:
	"""`<prefix>/<yy-yy>/<sequence, five digits>`, for example INV/26-27/00001."""
	if not prefix or not prefix.isalnum() or len(prefix) > 4:
		raise ValueError("The prefix is one to four letters or digits")
	if sequence < 1 or sequence > 99999:
		raise ValueError("The sequence runs from 1 to 99999")
	number = f"{prefix.upper()}/{financial_year_label(invoice_date)}/{sequence:05d}"
	if len(number) > MAX_NUMBER_LENGTH:
		raise ValueError("The invoice number is longer than 16 characters")
	return number
