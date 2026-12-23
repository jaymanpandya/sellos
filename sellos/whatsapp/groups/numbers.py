"""One spelling for a WhatsApp number: +91 and ten digits for India, E.164 for any other country."""

import re

import phonenumbers

_INDIAN = re.compile(r"^\+91[6-9]\d{9}$")
_SHAPE = re.compile(r"^\+?[\d\s\-().]{8,24}$")


def normalise(value) -> str:
	"""The number in its one spelling, or "" when it is not a valid number (a saved name, too short, junk)."""
	from sellos.crm.duplicates import normalise_phone

	text = str(value or "").strip().lstrip("~").strip()
	if not _SHAPE.match(text):
		return ""
	number = normalise_phone(text.replace("(0)", ""))
	if not number:
		return ""
	if number.startswith("+91"):
		return number if _INDIAN.match(number) else ""
	try:
		parsed = phonenumbers.parse(number, None)
	except phonenumbers.NumberParseException:
		return ""
	if not phonenumbers.is_valid_number(parsed):
		return ""
	return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


# A number written inside a message: an Indian mobile with or without +91, or any number with a plus.
_IN_TEXT = re.compile(
	r"(?<![\w.+])(?:\+\d{1,3}[\s\-]?(?:\d[\s\-]?){7,11}\d|(?:0|91[\s\-]?)?[6-9](?:[\s\-]?\d){9})(?![\w])"
)


def in_text(text) -> list[str]:
	found = []
	for match in _IN_TEXT.finditer(str(text or "")):
		number = normalise(match.group(0))
		if number and number not in found:
			found.append(number)
	return found


def _replace(text, change) -> str:
	return _IN_TEXT.sub(
		lambda m: change(m.group(0)) if normalise(m.group(0)) else m.group(0), str(text or "")
	)


def strip_from(text) -> str:
	"""The text with every number taken out, for titles and other places a number must not land."""
	return _replace(text, lambda _number: " ")


def mask_in(text) -> str:
	"""The text with every number masked like a lead's phone, for a reader who may not see contact details."""
	from sellos.crm.base import mask_phone

	return _replace(text, mask_phone)
