"""Figures read from LegiScore's PDFs and the review queue that approves them (SOS-P3-17).

Control site only: the tables are filled by the adapters, which run there, and only the Platform Admin may work
the queue.

* **One interface.** An `Extractor` reads one source document and answers an `Extraction`: the figures, a
  confidence (0 to 100) and its own name. Two ship: `FakeExtractor` (tests, from figures it is given) and
  `ManualExtractor` (it reads nothing; a person types the figures through `enter_manually`). No real reader is
  registered. The code does not say which reader will read a real PDF: SOS-P3-03's normaliser parses text and
  numbers and reads no PDF, and `sellos/voice/` is the only code that holds Sarvam keys, so a real reader (the
  normaliser for the text it can parse, Sarvam Vision for the PDF pages) is added with `register` only after the
  live check SOS-P3-17L passes on real PDFs.
* **Two kinds of source.** An Index II abstract (the PDF of a Raw Transaction) gives `registration_date`,
  `consideration_amount` and `stamp_duty`, named and checked as in SOS-P3-01's canonical shape
  (`sellos.intel.adapters`). A disclosure PDF (of a RERA snapshot) gives `sold_units` and `booked_units`, and
  `total_units` and `disclosed_on` when it has them.
* **Nothing is relied on before approval.** Every extraction is a Market Figure that is Pending, with its source
  PDF beside it, its confidence and its extractor. Approve, Correct (which also approves, with the person's
  values) and Reject are saved and each one is logged. Only an Approved figure is rolled up, and only the
  roll ups below leave this module: the Property Matcher and every published view read nothing else.
* **Corrections are reused.** A correction is kept by source document. Reading the same document again
  (`re_read`) starts from the correction, still Pending, and approving it supersedes the earlier figure.
* **No party's name.** A figure holds no name. Parties stay in Party Name (SOS-P3-12) and never reach a roll up.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from sellos.intel import adapters
from sellos.intel.adapters import RecordError
from sellos.intel.legiscore import rera

FIGURE = "Market Figure"
ACTION = "Market Figure Action"
CORRECTION = "Market Figure Correction"
RAW = "Raw Transaction"
INDEX2_SOURCE = "LegiScore Index II"
TRANSACTION, INVENTORY = "Transaction", "Inventory"
TRANSACTION_FIELDS = ("registration_date", "consideration_amount", "stamp_duty")
INVENTORY_FIELDS = ("sold_units", "booked_units", "total_units", "disclosed_on")
PAGE_LIMIT = 200


# --- the extractor interface -----------------------------------------------------------------------------------


class Extraction:
	def __init__(self, figures, confidence, extractor):
		self.figures, self.confidence, self.extractor = figures, confidence, extractor


class Extractor:
	"""Subclass this. `source` is the dict `index2_source` or `disclosure_source` returns."""

	name = ""

	def extract(self, source) -> Extraction:
		raise NotImplementedError


class FakeExtractor(Extractor):
	"""For tests: the figures of a source key from `results`, else `default` for its kind (`index2` or
	`disclosure`), else nothing."""

	name = "Fake extractor"

	def __init__(self, results=None, default=None, confidence=90):
		self.results, self.default, self.confidence = dict(results or {}), dict(default or {}), confidence

	def extract(self, source) -> Extraction:
		figures = self.results.get(source["source_key"], self.default.get(source["kind"]))
		return Extraction(dict(figures) if figures else None, self.confidence, self.name)


class ManualExtractor(Extractor):
	"""Reads nothing: the figures are typed by a person (`enter_manually`)."""

	name = "Manual entry"

	def extract(self, source) -> Extraction:
		return Extraction(None, 0, self.name)


_REGISTRY: dict[str, Extractor] = {}


def register(extractor):
	_REGISTRY[extractor.name] = extractor
	return extractor


register(ManualExtractor())


def get_extractor(name="Manual entry") -> Extractor:
	if name not in _REGISTRY:
		frappe.throw(_("There is no reader called {0}.").format(name), frappe.ValidationError)
	return _REGISTRY[name]


# --- checking figures ------------------------------------------------------------------------------------------


def _whole(name, value, required):
	if value in (None, ""):
		if required:
			raise RecordError(f"{name} is missing")
		return None
	try:
		number = float(str(value).replace(",", ""))
	except ValueError:
		raise RecordError(f"{name} is not a number") from None
	if number < 0 or number != int(number):
		raise RecordError(f"{name} is not a whole number")
	return int(number)


def clean_figures(kind, values) -> dict:
	"""The figures of one kind in their canonical form, or a ValidationError naming what is wrong."""
	values = values or {}
	try:
		if kind == TRANSACTION:
			money = {
				name: adapters.parse_number(name, values.get(name))
				for name in ("consideration_amount", "stamp_duty")
			}
			if money["consideration_amount"] is None:
				raise RecordError("consideration_amount is missing")
			text = str(values.get("registration_date") or "").strip()
			return {
				"registration_date": adapters.parse_date(text) if text else None,
				**money,
			}
		sold = _whole("sold_units", values.get("sold_units"), True)
		booked = _whole("booked_units", values.get("booked_units"), True)
		total = _whole("total_units", values.get("total_units"), False)
		disclosed = str(values.get("disclosed_on") or "").strip()
		return {
			"sold_units": sold,
			"booked_units": booked,
			"total_units": total,
			"disclosed_on": adapters.parse_date(disclosed) if disclosed else None,
		}
	except RecordError as why:
		frappe.throw(_("The figures cannot be saved: {0}.").format(str(why)), frappe.ValidationError)


def _kind_of(kind) -> str:
	return TRANSACTION if kind == "index2" else INVENTORY


# --- the sources -----------------------------------------------------------------------------------------------


def _private_pdf(doctype, name, stem=None, avoid=None):
	for row in frappe.get_all(
		"File",
		filters={"attached_to_doctype": doctype, "attached_to_name": name, "is_private": 1},
		fields=["file_name", "file_url"],
		order_by="creation asc",
		ignore_permissions=True,
	):
		if avoid and row.file_name.startswith(avoid):
			continue
		if stem is None or row.file_name.startswith(stem):
			return row.file_url, row.file_name
	return "", ""


def index2_source(raw_name) -> dict:
	"""The source of one Index II row: its abstract PDF and its building. Never a party name."""
	raw = frappe.db.get_value(RAW, raw_name, ["name", "building", "source_record_id"], as_dict=True)
	if not raw:
		frappe.throw(_("There is no such registration record."), frappe.DoesNotExistError)
	url, filename = _private_pdf(RAW, raw.name)
	return {
		"kind": "index2",
		"source_key": f"index2:{raw.name}",
		"source_doctype": RAW,
		"source_name": raw.name,
		"building": raw.building or "",
		"file_url": url,
		"file_name": filename,
	}


def disclosure_source(snapshot_name) -> dict:
	"""The source of one RERA snapshot: its disclosure PDF and its project."""
	snap = frappe.db.get_value(
		rera.SNAPSHOT,
		snapshot_name,
		["name", "project", "project_name", "snapshot_date", "disclosure_file_name"],
		as_dict=True,
	)
	if not snap:
		frappe.throw(_("There is no such snapshot."), frappe.DoesNotExistError)
	stem = (snap.disclosure_file_name or "").rsplit(".", 1)[0] or None
	url, filename = _private_pdf(rera.SNAPSHOT, snap.name, stem=stem, avoid="summary")
	return {
		"kind": "disclosure",
		"source_key": f"disclosure:{snap.name}",
		"source_doctype": rera.SNAPSHOT,
		"source_name": snap.name,
		"project": snap.project or "",
		"project_name": snap.project_name or "",
		"snapshot_date": snap.snapshot_date,
		"file_url": url,
		"file_name": filename,
	}


def source_for(source_key) -> dict:
	kind, _sep, name = str(source_key).partition(":")
	if kind == "index2":
		return index2_source(name)
	if kind == "disclosure":
		return disclosure_source(name)
	frappe.throw(_("That source is not known."), frappe.ValidationError)


def all_sources(building=None, project=None) -> list[dict]:
	"""The sources that have a PDF: Index II rows (of one building when named) and snapshots (of one project)."""
	out = []
	raw_filters = {"source": INDEX2_SOURCE}
	if building:
		raw_filters["building"] = building
	if not project or building:
		for name in frappe.get_all(
			RAW, filters=raw_filters, pluck="name", order_by="creation asc", limit=1000
		):
			out.append(index2_source(name))
	if not building or project:
		snap_filters = {"project": project} if project else {}
		for name in frappe.get_all(
			rera.SNAPSHOT, filters=snap_filters, pluck="name", order_by="creation asc", limit=1000
		):
			out.append(disclosure_source(name))
	return out


# --- the queue -------------------------------------------------------------------------------------------------


def _log(figure, action, detail=None):
	doc = frappe.get_doc(
		{
			"doctype": ACTION,
			"figure": figure,
			"action": action,
			"acted_by": frappe.session.user,
			"acted_on": now_datetime(),
			"detail": json.dumps(detail or {}, sort_keys=True, default=str),
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert()


def _correction(source_key):
	row = frappe.db.get_value(CORRECTION, {"source_key": source_key}, "values")
	return json.loads(row) if row else None


def _save_correction(source_key, values):
	existing = frappe.db.get_value(CORRECTION, {"source_key": source_key})
	if existing:
		doc = frappe.get_doc(CORRECTION, existing)
		doc.values, doc.corrected_by = json.dumps(values, sort_keys=True, default=str), frappe.session.user
		doc.flags.ignore_permissions = True
		doc.save()
		return
	doc = frappe.get_doc(
		{
			"doctype": CORRECTION,
			"source_key": source_key,
			"values": json.dumps(values, sort_keys=True, default=str),
			"corrected_by": frappe.session.user,
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert()


def _make(source, figures, confidence, extractor, corrected=False) -> str:
	kind = _kind_of(source["kind"])
	count = frappe.db.count(FIGURE, {"source_key": source["source_key"]})
	doc = frappe.get_doc(
		{
			"doctype": FIGURE,
			"figure_key": f"{source['source_key']}#{count + 1}",
			"figure_kind": kind,
			"status": "Pending",
			"source_key": source["source_key"],
			"source_doctype": source["source_doctype"],
			"source_name": source["source_name"],
			"source_file": source["file_url"],
			"source_file_name": source["file_name"],
			"building": source.get("building") or "",
			"project": source.get("project") or "",
			"project_name": source.get("project_name") or "",
			"snapshot_date": source.get("snapshot_date"),
			"confidence": max(0, min(100, cint(confidence))),
			"extractor": extractor,
			"extracted": json.dumps(figures, sort_keys=True, default=str),
			"corrected": 1 if corrected else 0,
			**figures,
		}
	)
	doc.flags.from_review_code = True
	doc.flags.ignore_permissions = True
	doc.insert()
	_log(doc.name, "Queued", {"extractor": extractor, "confidence": doc.confidence})
	return doc.name


def queue_source(source, extractor=None, again=False):
	"""Read one source and put the figures in the review queue. Returns the figure's name, or None when the
	extractor read nothing (it waits for manual entry). A source that already has a figure is not read again
	unless `again` (see `re_read`)."""
	extractor = extractor or get_extractor()
	if not again:
		existing = frappe.db.get_value(FIGURE, {"source_key": source["source_key"]}, "name")
		if existing:
			return existing
	extraction = extractor.extract(source)
	if not extraction.figures:
		return None
	figures = clean_figures(_kind_of(source["kind"]), extraction.figures)
	earlier = _correction(source["source_key"])
	label = extraction.extractor
	if earlier:
		figures = clean_figures(_kind_of(source["kind"]), {**figures, **earlier})
		label = f"{label} + earlier correction"
	return _make(source, figures, extraction.confidence, label, corrected=bool(earlier))


def queue_all(extractor=None, building=None, project=None) -> dict:
	"""Queue every source with a PDF that has no figure yet. Returns how many were queued and how many wait."""
	queued = waiting = 0
	for source in all_sources(building, project):
		if frappe.db.exists(FIGURE, {"source_key": source["source_key"]}):
			continue
		if queue_source(source, extractor):
			queued += 1
		else:
			waiting += 1
	return {"queued": queued, "waiting_for_manual_entry": waiting}


def enter_manually(source_key, values) -> str:
	"""The manual path: a person types the figures of a source from its PDF. They are Pending like any other."""
	source = source_for(source_key)
	figures = clean_figures(_kind_of(source["kind"]), values)
	return _make(source, figures, 100, ManualExtractor.name)


def re_read(source_key, extractor=None) -> str:
	"""Read a source again (a better reader, say). The new figure starts from the saved correction, is Pending
	and, once approved, supersedes the earlier one."""
	source = source_for(source_key)
	name = queue_source(source, extractor, again=True)
	if name:
		_log(name, "Re-read", {})
	return name


# --- the actions -----------------------------------------------------------------------------------------------


def _pending(name):
	if not frappe.db.exists(FIGURE, name):
		frappe.throw(_("There is no such figure."), frappe.DoesNotExistError)
	doc = frappe.get_doc(FIGURE, name)
	if doc.status != "Pending":
		frappe.throw(_("Only a figure that is waiting can be reviewed."), frappe.ValidationError)
	doc.flags.from_review_code = True
	doc.flags.ignore_permissions = True
	return doc


def _finish(doc, status, action, detail=None):
	doc.status, doc.reviewed_by, doc.reviewed_on = status, frappe.session.user, now_datetime()
	doc.save()
	if status == "Approved":
		for other in frappe.get_all(
			FIGURE,
			filters={"source_key": doc.source_key, "status": "Approved", "name": ["!=", doc.name]},
			pluck="name",
		):
			frappe.db.set_value(FIGURE, other, "status", "Superseded", update_modified=False)
	_log(doc.name, action, detail)
	return doc.name


def approve(name) -> str:
	return _finish(_pending(name), "Approved", "Approved")


def correct(name, values) -> str:
	"""Approve the figure with the person's values. The extractor's own figures stay in `extracted`."""
	doc = _pending(name)
	figures = clean_figures(doc.figure_kind, values)
	before = {key: doc.get(key) for key in figures}
	for key, value in figures.items():
		doc.set(key, value)
	doc.corrected = 1
	_save_correction(doc.source_key, figures)
	return _finish(doc, "Approved", "Corrected", {"before": before, "after": figures})


def reject(name, reason=None) -> str:
	doc = _pending(name)
	doc.reason = " ".join(str(reason or "").split())[:140]
	return _finish(doc, "Rejected", "Rejected", {"reason": doc.reason})


# --- what the screen reads -------------------------------------------------------------------------------------

_ROW = (
	"name",
	"figure_kind",
	"status",
	"source_key",
	"source_file",
	"source_file_name",
	"building",
	"project",
	"project_name",
	"registration_date",
	"consideration_amount",
	"stamp_duty",
	"total_units",
	"sold_units",
	"booked_units",
	"disclosed_on",
	"snapshot_date",
	"confidence",
	"extractor",
	"extracted",
	"corrected",
	"reviewed_by",
	"reviewed_on",
	"reason",
)


def list_queue(status="Pending", limit=PAGE_LIMIT) -> list[dict]:
	"""The queue, oldest first, each figure with the PDF it came from, its confidence and its extractor."""
	filters = {"status": status} if status in ("Pending", "Approved", "Rejected", "Superseded") else {}
	rows = frappe.get_all(
		FIGURE,
		filters=filters,
		fields=list(_ROW),
		order_by="creation asc, name asc",
		limit=min(cint(limit) or PAGE_LIMIT, PAGE_LIMIT),
	)
	return [frappe._dict({**row, "extracted": json.loads(row.extracted or "{}")}) for row in rows]


def list_log(figure) -> list[dict]:
	return frappe.get_all(
		ACTION,
		filters={"figure": str(figure)},
		fields=["action", "acted_by", "acted_on", "detail"],
		order_by="creation asc, name asc",
		limit=100,
	)


def counts() -> dict:
	return {s: frappe.db.count(FIGURE, {"status": s}) for s in ("Pending", "Approved", "Rejected")}


# --- the roll ups: approved figures only, and the only market figures a company site receives -------------------


def building_rollup(building=None) -> list[dict]:
	"""Per building: the approved transactions (how many, the total and average consideration, the average stamp
	duty and the first and last registration date). No party's name, no file, no record id."""
	filters = {"figure_kind": TRANSACTION, "status": "Approved", "building": ["is", "set"]}
	if building:
		filters["building"] = str(building)
	groups = {}
	for row in frappe.get_all(
		FIGURE,
		filters=filters,
		fields=["building", "registration_date", "consideration_amount", "stamp_duty"],
		order_by="creation asc",
		limit=10000,
	):
		groups.setdefault(row.building, []).append(row)
	out = []
	for name in sorted(groups):
		rows = groups[name]
		total = sum(r.consideration_amount or 0 for r in rows)
		duty = [r.stamp_duty for r in rows if r.stamp_duty is not None]
		dates = sorted(str(r.registration_date) for r in rows if r.registration_date)
		out.append(
			{
				"building": name,
				"transactions": len(rows),
				"total_consideration": total,
				"average_consideration": round(total / len(rows), 2),
				"average_stamp_duty": round(sum(duty) / len(duty), 2) if duty else None,
				"first_registered": dates[0] if dates else None,
				"last_registered": dates[-1] if dates else None,
			}
		)
	return out


def project_rollup(project=None) -> list[dict]:
	"""Per project: the latest approved sold and booked figures and the dated series of every approved figure
	(oldest first), one per snapshot of SOS-P3-16."""
	filters = {"figure_kind": INVENTORY, "status": "Approved", "project": ["is", "set"]}
	if project:
		filters["project"] = str(project)
	groups = {}
	for row in frappe.get_all(
		FIGURE,
		filters=filters,
		fields=[
			"project",
			"project_name",
			"disclosed_on",
			"snapshot_date",
			"total_units",
			"sold_units",
			"booked_units",
		],
		order_by="disclosed_on asc, snapshot_date asc, creation asc",
		limit=10000,
	):
		groups.setdefault(row.project, []).append(row)
	out = []
	for name in sorted(groups):
		series = [
			{
				"disclosed_on": str(r.disclosed_on) if r.disclosed_on else None,
				"snapshot_date": str(r.snapshot_date) if r.snapshot_date else None,
				"total_units": r.total_units,
				"sold_units": r.sold_units,
				"booked_units": r.booked_units,
			}
			for r in groups[name]
		]
		out.append(
			{
				"project": name,
				"project_name": groups[name][-1].project_name,
				"latest": series[-1],
				"series": series,
			}
		)
	return out
