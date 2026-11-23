"""The building and micro market master (SOS-P3-04).

Micro markets (Bandra, Khar, Santacruz, Vile Parle, Andheri and so on, each with a boundary) and the
buildings and projects inside them, with CTS and RERA numbers where known. They live on the control site,
beside the market data they group (SOS-P3-02), and the Platform Admin edits them. The matcher (SOS-P3-05)
reads them to roll transactions up the way agents think.

A file loads many at once. It is JSON in the shape of `sample_corridor.json`:

	{"micro_markets": [{"market_name", "city", "sort_order", "boundary": <GeoJSON Polygon>, "notes"}],
	 "buildings": [{"building_name", "kind", "micro_market", "cts_number", "rera_number", "address",
	                "aliases": [..], "notes"}]}

Loading is safe to repeat: a micro market is found by its name and a building by its name inside its micro
market, and a second load updates them and makes no duplicate. A file with any wrong entry loads nothing,
and the answer names each entry that is wrong.
"""

import json
import re
from contextlib import contextmanager
from pathlib import Path

import frappe
from frappe import _

from sellos.intel import file_adapter

MARKET = "Micro Market"
BUILDING = "Building"
SAMPLE = Path(__file__).with_name("sample_corridor.json")
MAX_FILE_BYTES = 5 * 1024 * 1024
MARKET_FIELDS = ("city", "sort_order", "boundary", "notes", "active")
BUILDING_FIELDS = ("kind", "cts_number", "rera_number", "address", "aliases", "notes", "active")
# India, with room to spare, as longitude and latitude in degrees.
LONGITUDE = (60.0, 100.0)
LATITUDE = (5.0, 40.0)
RERA = re.compile(r"^[A-Z]\d{11}$")
CTS = re.compile(r"^[A-Za-z0-9 ./,\-]{1,60}$")


class MasterError(frappe.ValidationError):
	"""A value of the master is not valid. The message is shown to the person."""


@contextmanager
def shown():
	"""Say a MasterError to the person: the web app reads the message log, which a plain raise leaves empty."""
	try:
		yield
	except MasterError as e:
		frappe.clear_messages()
		frappe.throw(str(e), MasterError)


def clean_cts(value) -> str:
	text = re.sub(r"\s+", " ", str(value or "")).strip()
	if text and not CTS.match(text):
		raise MasterError(_("The CTS number may hold letters, digits, spaces and . / , - only (60 at most)."))
	return text


def clean_rera(value) -> str:
	text = re.sub(r"\s+", "", str(value or "")).upper()
	if text and not RERA.match(text):
		raise MasterError(_("A RERA number is one letter and eleven digits, such as P51800000000."))
	return text


def clean_aliases(value) -> str:
	lines = []
	for line in re.split(r"[\n;]", value if isinstance(value, str) else "\n".join(value or [])):
		line = re.sub(r"\s+", " ", line).strip()
		if line and line.lower() not in (x.lower() for x in lines):
			lines.append(line)
	return "\n".join(lines)


def clean_boundary(value) -> str:
	"""A GeoJSON Polygon as compact JSON text, or an empty string. Raises MasterError when it is not one."""
	if value in (None, "", {}):
		return ""
	try:
		shape = json.loads(value) if isinstance(value, str) else value
	except ValueError:
		raise MasterError(_("The boundary is not valid JSON.")) from None
	rings = shape.get("coordinates") if isinstance(shape, dict) else None
	if (
		not isinstance(shape, dict)
		or shape.get("type") != "Polygon"
		or not isinstance(rings, list)
		or not rings
	):
		raise MasterError(_("The boundary must be a GeoJSON Polygon."))
	for ring in rings:
		_check_ring(ring)
	return json.dumps({"type": "Polygon", "coordinates": rings}, separators=(",", ":"))


def _check_ring(ring):
	if not isinstance(ring, list) or len(ring) < 4:
		raise MasterError(_("A boundary needs at least four points, the last the same as the first."))
	for point in ring:
		ok = isinstance(point, list | tuple) and len(point) == 2
		ok = ok and all(isinstance(n, int | float) and not isinstance(n, bool) for n in point)
		if not ok:
			raise MasterError(_("Every point of a boundary is a longitude and a latitude."))
		if not (LONGITUDE[0] <= point[0] <= LONGITUDE[1] and LATITUDE[0] <= point[1] <= LATITUDE[1]):
			raise MasterError(
				_("A boundary point is outside India. Give the longitude first, then the latitude.")
			)
	if list(ring[0]) != list(ring[-1]):
		raise MasterError(_("A boundary ring must end where it starts."))


def _text(entry, key, limit=140) -> str:
	value = entry.get(key)
	if value is None:
		return ""
	if not isinstance(value, str | int | float) or isinstance(value, bool):
		raise MasterError(_("{0} must be text.").format(key))
	value = str(value).strip()
	if len(value) > limit:
		raise MasterError(_("{0} is too long.").format(key))
	return value


def parse(data):
	"""Validate a loaded file. Returns (markets, buildings) as clean dicts, or raises MasterError naming
	every wrong entry."""
	if isinstance(data, list) or not isinstance(data, dict):
		raise MasterError(_("The file must be an object with micro_markets and buildings."))
	problems, markets, buildings = [], {}, {}
	for index, entry in enumerate(data.get("micro_markets") or [], start=1):
		try:
			clean = _parse_market(entry)
			if clean["market_name"] in markets:
				raise MasterError(_("The micro market is listed twice."))
			markets[clean["market_name"]] = clean
		except MasterError as e:
			problems.append(f"Micro market {index}: {e}")
	known = set(markets) | set(frappe.get_all(MARKET, pluck="name"))
	for index, entry in enumerate(data.get("buildings") or [], start=1):
		try:
			clean = _parse_building(entry, known)
			key = (clean["building_name"].lower(), clean["micro_market"])
			if key in buildings:
				raise MasterError(_("The building is listed twice in its micro market."))
			buildings[key] = clean
		except MasterError as e:
			problems.append(f"Building {index}: {e}")
	if problems:
		raise MasterError("\n".join(problems))
	return list(markets.values()), list(buildings.values())


def _parse_market(entry) -> dict:
	if not isinstance(entry, dict):
		raise MasterError(_("An entry must be an object."))
	name = _text(entry, "market_name")
	if not name:
		raise MasterError(_("A micro market needs a name."))
	order = entry.get("sort_order", 0)
	if not isinstance(order, int) or isinstance(order, bool):
		raise MasterError(_("sort_order must be a whole number."))
	return {
		"market_name": name,
		"city": _text(entry, "city") or "Mumbai",
		"sort_order": order,
		"boundary": clean_boundary(entry.get("boundary")),
		"notes": _text(entry, "notes", 500),
		"active": 1,
	}


def _parse_building(entry, known_markets) -> dict:
	if not isinstance(entry, dict):
		raise MasterError(_("An entry must be an object."))
	name = _text(entry, "building_name")
	market = _text(entry, "micro_market")
	kind = _text(entry, "kind") or "Building"
	if not name:
		raise MasterError(_("A building needs a name."))
	if market not in known_markets:
		raise MasterError(_("The micro market {0} is not in the file or on the site.").format(market))
	if kind not in ("Building", "Project"):
		raise MasterError(_("kind must be Building or Project."))
	return {
		"building_name": name,
		"kind": kind,
		"micro_market": market,
		"cts_number": clean_cts(_text(entry, "cts_number", 80)),
		"rera_number": clean_rera(_text(entry, "rera_number", 40)),
		"address": _text(entry, "address", 500),
		"aliases": clean_aliases(entry.get("aliases")),
		"notes": _text(entry, "notes", 500),
		"active": 1,
	}


def load_data(data) -> dict:
	"""Load a parsed file. Updates what exists, creates the rest, and never deletes. Returns the counts."""
	markets, buildings = parse(data)
	counts = {"micro_markets_created": 0, "micro_markets_updated": 0}
	counts |= {"buildings_created": 0, "buildings_updated": 0}
	for values in markets:
		counts["micro_markets_updated" if _upsert_market(values) else "micro_markets_created"] += 1
	for values in buildings:
		counts["buildings_updated" if _upsert_building(values) else "buildings_created"] += 1
	return counts


def _upsert_market(values) -> bool:
	if frappe.db.exists(MARKET, values["market_name"]):
		doc = frappe.get_doc(MARKET, values["market_name"])
		doc.update({k: values[k] for k in MARKET_FIELDS})
		doc.save()
		return True
	frappe.get_doc({"doctype": MARKET, **values}).insert()
	return False


def _upsert_building(values) -> bool:
	name = frappe.db.get_value(
		BUILDING, {"building_name": values["building_name"], "micro_market": values["micro_market"]}
	)
	if name:
		doc = frappe.get_doc(BUILDING, name)
		doc.update({k: values[k] for k in BUILDING_FIELDS})
		doc.save()
		return True
	frappe.get_doc({"doctype": BUILDING, **values}).insert()
	return False


def read_file(path: Path) -> dict:
	if path.suffix.lower() != ".json":
		raise MasterError(_("The master file must be a JSON file."))
	if path.stat().st_size > MAX_FILE_BYTES:
		raise MasterError(_("The master file is too large."))
	try:
		return json.loads(path.read_text(encoding="utf-8-sig"))
	except ValueError:
		raise MasterError(_("The master file is not valid JSON.")) from None


def load_file(file_name) -> dict:
	"""Load a JSON file from this site's private files folder (a name only, never a path)."""
	try:
		path = file_adapter.resolve(file_name)
	except file_adapter.SourceError as e:
		if "not found" in str(e):
			raise frappe.DoesNotExistError(
				_("The master file was not found in the private files folder.")
			) from None
		raise MasterError(str(e)) from None
	return load_data(read_file(path))


def load_sample() -> dict:
	"""Load the sample corridor file that ships with the code (for the tests and a first look)."""
	return load_data(read_file(SAMPLE))
