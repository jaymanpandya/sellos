"""Reading the text a portal shows into plain values (SOS-P6-08). Every function returns None when it cannot tell."""

import re
from datetime import date, timedelta

_NUM = r"(\d[\d,]*(?:\.\d+)?)"
_UNITS = {
	"cr": 1e7,
	"crore": 1e7,
	"crores": 1e7,
	"l": 1e5,
	"lac": 1e5,
	"lacs": 1e5,
	"lakh": 1e5,
	"lakhs": 1e5,
}
_MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}


def squash(text) -> str:
	return " ".join(str(text or "").split())


def loose(text) -> str:
	"""A form of a name for comparing: lower case letters and digits only."""
	return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def same_place(a, b) -> bool:
	"""Whether two names are one place: the shorter is a run of whole words of the longer, so "Khar West" is
	Khar and "Kharghar" is not. Spacing inside a name does not matter ("Sea View" is "SeaView")."""
	a, b = (re.findall(r"[a-z0-9]+", str(name or "").lower()) for name in (a, b))
	short, long = sorted((a, b), key=lambda words: len("".join(words)))
	name = "".join(short)
	if len(name) < 3:
		return False
	return any(
		"".join(long[start:end]) == name
		for start in range(len(long))
		for end in range(start + 1, len(long) + 1)
	)


def price(text):
	"""Rupees from "₹ 2.5 Cr", "85 Lac", "Rs. 1,20,00,000". A range takes its first figure."""
	match = re.search(_NUM + r"\s*([a-zA-Z]+)?", str(text or "").replace("₹", " "))
	if not match:
		return None
	value = float(match.group(1).replace(",", ""))
	unit = (match.group(2) or "").lower()
	if unit in _UNITS:
		value *= _UNITS[unit]
	elif unit and unit not in ("rs", "inr", "onwards", "only", "onward"):
		return None
	return round(value, 2) if value > 0 else None


def area_sqft(text):
	"""Square feet from "1,050 sq.ft.", "98 sq.m.", "200 sq.yd". A bare number is taken as square feet."""
	raw = str(text or "").lower()
	match = re.search(_NUM + r"\s*([a-z.\s]*)", raw)
	if not match:
		return None
	value = float(match.group(1).replace(",", ""))
	unit = re.sub(r"[^a-z]", "", match.group(2))
	if unit.startswith(("sqm", "sqmt", "sqmtr", "squaremet")):
		value *= 10.7639
	elif unit.startswith(("sqyd", "sqyard", "squareyard")):
		value *= 9
	return round(value, 2) if value > 0 else None


def bhk(text):
	match = re.search(r"(\d+)(?:\.\d)?\s*(?:bhk|rk|bed)", str(text or "").lower())
	return int(match.group(1)) if match else None


def floor(text):
	"""The floor as a number in text: "0" for ground, "12" for "12th of 25 floors". None when not given."""
	raw = str(text or "").lower()
	if "ground" in raw:
		return "0"
	match = re.search(r"(\d+)\s*(?:st|nd|rd|th)?\b", raw)
	return str(int(match.group(1))) if match else None


def property_type(text):
	raw = str(text or "").lower()
	for word, name in (
		("villa", "Villa"),
		("bungalow", "Villa"),
		("plot", "Plot"),
		("land", "Plot"),
		("office", "Office"),
		("shop", "Shop"),
		("showroom", "Shop"),
		("apartment", "Apartment"),
		("flat", "Apartment"),
		("penthouse", "Apartment"),
		("studio", "Apartment"),
	):
		if word in raw:
			return name
	return "Other" if raw.strip() else None


def furnishing(text):
	raw = str(text or "").lower()
	if "semi" in raw:
		return "Semi-furnished"
	if "unfurnished" in raw or "un-furnished" in raw:
		return "Unfurnished"
	return "Furnished" if "furnished" in raw else None


def poster_type(text):
	raw = str(text or "").lower()
	for word, name in (
		("owner", "Owner"),
		("builder", "Builder"),
		("developer", "Builder"),
		("agent", "Agent"),
		("dealer", "Agent"),
		("broker", "Agent"),
	):
		if word in raw:
			return name
	return None


def posted(text, today: date):
	"""A date from "12 Nov 2026", "Nov 12, 2026", "2026-11-12", "today", "yesterday", "3 days ago"."""
	raw = str(text or "").lower()
	if "today" in raw or "just now" in raw:
		return today
	if "yesterday" in raw:
		return today - timedelta(days=1)
	ago = re.search(r"(\d+)\s*(day|week|month)s?\s+ago", raw)
	if ago:
		return today - timedelta(days=int(ago.group(1)) * {"day": 1, "week": 7, "month": 30}[ago.group(2)])
	try:
		iso = re.search(r"(\d{4})-(\d{2})-(\d{2})", raw)
		if iso:
			return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
		dmy = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3})[a-z]*,?\s+(\d{4})", raw)
		if dmy and dmy.group(2) in _MONTHS:
			return date(int(dmy.group(3)), _MONTHS[dmy.group(2)], int(dmy.group(1)))
		mdy = re.search(r"([a-z]{3})[a-z]*\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", raw)
		if mdy and mdy.group(1) in _MONTHS:
			return date(int(mdy.group(3)), _MONTHS[mdy.group(1)], int(mdy.group(2)))
	except ValueError:
		return None
	return None
