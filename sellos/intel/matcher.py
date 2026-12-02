"""The matcher (SOS-P3-05): which building a transaction is for.

`match(record, buildings)` is pure (no database, so the same record always gives the same answer and a run can be
repeated when the rules change). `record` is the clean record of SOS-P3-03: `survey_number`, `locality_en`,
`district_en` and `property_description_en`. `buildings` is a list of dicts with `id`, `building_name`,
`cts_numbers` (a list), `village`, `tahsil`, `district`, `area_name` and `rera_number`; a Platform Building or a
Confirmed Building (SOS-P3-04) is turned into one by the caller. Parties' names are never an input, and the
inputs carry none.

Each building gets a confidence from the evidence the record gives for it. The evidence combines as independent
signals (1 minus the product of what each leaves in doubt), so one strong signal is enough and two weak ones
add up:

| evidence | confidence it gives |
| --- | --- |
| the building's RERA number is in the record | 0.97 |
| a CTS or survey number is the same, and the village, area or tahsil agrees | 0.88 |
| the same number, and nothing says where | 0.60 |
| the same number, and the record names a place that is not the building's | 0.25 |
| a number that is the parent or a part of the building's (345 and 345/1), and the place agrees | 0.55 |
| the same, and nothing says where | 0.30 |
| the building's name is in the record, and the place agrees | 0.82 |
| the building's name is in the record, and nothing says where | 0.55 |
| most of the building's name is in the record | 0.25 |

A different RERA number in the record than the building's cuts the building's confidence to a third. The best
building is a Match when its confidence is at least `MATCH_AT` and it leads the next by at least `MARGIN`; any
other record is for Review, with the best building and the runner up shown. The confidence, the evidence and the
runner up are kept either way.
"""

from __future__ import annotations

import difflib
import hashlib
import re
from dataclasses import dataclass, field

MATCHER_VERSION = "1"
MATCH_AT = 0.80
MARGIN = 0.10

MATCHED = "Matched"
REVIEW = "Review"
NO_BUILDING = "No building"

RERA_P = 0.97
CTS_PLACE_P = 0.88
CTS_ONLY_P = 0.60
CTS_ELSEWHERE_P = 0.25
PART_PLACE_P = 0.55
PART_ONLY_P = 0.30
NAME_PLACE_P = 0.82
NAME_ONLY_P = 0.55
NAME_PART_P = 0.25
RERA_CONFLICT_FACTOR = 0.33
TOKEN_SIMILARITY = 0.85

# Words in a building's name that many buildings share, so they identify nothing alone.
GENERIC = frozenset(
	"apartment apartments building tower towers society residency heights plaza co op housing chs ltd "
	"complex park the and of cooperative".split()
)
_SURVEY_WORDS = re.compile(
	r"\b(?:c\.?\s?t\.?\s?s\.?|survey|sy|s\.?\s?no|gat|hissa|no|number|nos|numbers|and)\b\.?", re.I
)
_SURVEY_AFTER = re.compile(
	r"(?:c\.?\s?t\.?\s?s\.?|survey|sy\.?)\s*(?:no\.?|nos\.?|number)?\s*([0-9][0-9a-z/\s,&-]*)", re.I
)
_RERA_LIKE = re.compile(r"\b[A-Za-z]{1,10}\d{8,14}\b")
_WORD = re.compile(r"[a-z0-9]+")


def _text(value) -> str:
	return " ".join(str(value or "").split())


def words(value) -> list[str]:
	return _WORD.findall(_text(value).lower())


def _similar(a: str, b: str) -> bool:
	return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= TOKEN_SIMILARITY


def survey_tokens(*texts) -> frozenset[str]:
	"""CTS or survey numbers as lower case tokens with no spaces ("345 A" and "345a" are one)."""
	found = set()
	for text in texts:
		for chunk in re.split(r"[,;&]|\band\b", _text(text).lower()):
			chunk = _SURVEY_WORDS.sub(" ", chunk)
			chunk = re.sub(r"\s*/\s*", "/", chunk)
			pieces = []
			for token in chunk.split():
				token = token.strip("./-")
				if len(token) == 1 and token.isalpha() and pieces:
					pieces[-1] += token  # "345 A" is 345a
				elif token:
					pieces.append(token)
			found.update(p for p in pieces if re.fullmatch(r"\d+[a-z]?(?:/\d+[a-z]?)*", p))
	return frozenset(found)


def _numbers_in_description(description) -> frozenset[str]:
	"""A number a description gives after the words CTS or Survey (a flat number is never one)."""
	found = set()
	for m in _SURVEY_AFTER.finditer(_text(description)):
		found |= survey_tokens(m.group(1))
	return frozenset(found)


def rera_tokens(text) -> frozenset[str]:
	return frozenset(t.upper() for t in _RERA_LIKE.findall(_text(text)))


def _rera_key(value) -> str:
	return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())


def decision_key(record) -> str:
	"""The key a reviewer's decision is kept and reused under: the survey numbers, RERA numbers and place of the
	record. "" when the record gives neither a number nor a RERA number (nothing to reuse a decision on)."""
	surveys = survey_tokens(record.get("survey_number")) | _numbers_in_description(
		record.get("property_description_en")
	)
	reras = rera_tokens(record.get("property_description_en"))
	if not surveys and not reras:
		return ""
	parts = [
		",".join(sorted(surveys)),
		",".join(sorted(reras)),
		" ".join(words(record.get("locality_en"))),
		" ".join(words(record.get("district_en"))),
	]
	return hashlib.sha256("\n".join(parts).encode()).hexdigest()


@dataclass
class Match:
	status: str
	building: str = ""
	confidence: float = 0.0
	basis: list = field(default_factory=list)
	runner_up: str = ""
	runner_up_confidence: float = 0.0


def _place_words(building) -> list[str]:
	places = [building.get("village"), building.get("area_name"), building.get("tahsil")]
	return [p for p in (_text(x).lower() for x in places) if p]


def _in_text(phrase, tokens) -> bool:
	"""Every word of `phrase` is a word of the text, allowing a small misspelling."""
	need = words(phrase)
	return bool(need) and all(any(_similar(n, t) for t in tokens) for n in need)


def _place_agrees(building, record_tokens) -> bool:
	return any(_in_text(p, record_tokens) for p in _place_words(building))


def _name_evidence(building, tokens) -> float:
	"""Share of the building's identifying words found in the record: 1.0 when all are."""
	name = words(building.get("building_name"))
	need = [w for w in name if w not in GENERIC] or name
	if not need:
		return 0.0
	hit = sum(1 for n in need if any(_similar(n, t) for t in tokens))
	return hit / len(need)


def _or(values) -> float:
	left = 1.0
	for v in values:
		left *= 1 - v
	return round(1 - left, 4)


def _score(building, record, surveys, reras, tokens, place_tokens) -> tuple[float, list[str]]:
	evidence, basis = [], []
	rera = _rera_key(building.get("rera_number"))
	if rera and any(_rera_key(r) == rera for r in reras):
		evidence.append(RERA_P)
		basis.append("RERA number")
	place = _place_agrees(building, place_tokens)
	own = survey_tokens(*(building.get("cts_numbers") or []))
	exact = surveys & own
	part = {
		s
		for s in surveys - own
		if any(
			s.split("/")[0] == o.split("/")[0] and (s.startswith(o + "/") or o.startswith(s + "/"))
			for o in own
		)
	}
	record_has_place = bool(place_tokens)
	if exact:
		if place:
			evidence.append(CTS_PLACE_P)
			basis.append("CTS or survey number and place")
		elif record_has_place and _place_words(building):
			evidence.append(CTS_ELSEWHERE_P)
			basis.append("CTS or survey number, but another place")
		else:
			evidence.append(CTS_ONLY_P)
			basis.append("CTS or survey number")
	elif part:
		evidence.append(PART_PLACE_P if place else PART_ONLY_P)
		basis.append("part of a CTS or survey number" + (" and place" if place else ""))
	share = _name_evidence(building, tokens)
	if share == 1.0:
		evidence.append(NAME_PLACE_P if place else NAME_ONLY_P)
		basis.append("building name" + (" and place" if place else ""))
	elif share >= 0.5:
		evidence.append(NAME_PART_P)
		basis.append("part of the building name")
	confidence = _or(evidence)
	if rera and reras and not any(_rera_key(r) == rera for r in reras):
		confidence = round(confidence * RERA_CONFLICT_FACTOR, 4)
		basis.append("another RERA number in the record")
	return confidence, basis


def match(record, buildings) -> Match:
	"""The best building for a record, or the record for Review."""
	description = record.get("property_description_en")
	surveys = survey_tokens(record.get("survey_number")) | _numbers_in_description(description)
	reras = rera_tokens(description)
	place_tokens = words(
		record.get("locality_en")
	)  # not the district: every building of a district shares it
	tokens = words(f"{description or ''} {record.get('locality_en') or ''}")
	scored = []
	for building in buildings:
		confidence, basis = _score(building, record, surveys, reras, tokens, place_tokens)
		if confidence > 0:
			scored.append((confidence, str(building["id"]), basis))
	scored.sort(key=lambda s: (-s[0], s[1]))
	if not scored:
		return Match(REVIEW, basis=["no building shares a number, a RERA number or a name"])
	best = scored[0]
	second = scored[1] if len(scored) > 1 else (0.0, "", [])
	result = Match(
		REVIEW,
		building=best[1],
		confidence=best[0],
		basis=list(best[2]),
		runner_up=second[1],
		runner_up_confidence=second[0],
	)
	if best[0] >= MATCH_AT and best[0] - second[0] >= MARGIN:
		result.status = MATCHED
	elif best[0] >= MATCH_AT:
		result.basis.append("another building is nearly as likely")
	else:
		result.basis.append("not enough evidence")
	return result
