"""Run the bake-off and write its files (SOS-N21A)."""

import csv
import hashlib
import io
import json
import statistics
import time
from pathlib import Path

from . import audio, providers, scoring
from .replies import REPLIES

LIVE_NOTE = (
	'Speech to text was measured over each provider\'s HTTP API, so "time to first result" is the time '
	"to the complete transcript, not a streaming first partial (the bench has no streaming library and "
	"none was added). Sarvam text to speech has no streaming over HTTP, so its first audio equals its "
	"total; ElevenLabs first audio is the first chunk of its streaming endpoint."
)
FAKE_NOTE = "FAKE RUN: the providers are fakes and every number below means nothing."


def load_reference(path):
	"""[{file, reference, entities: {kind: [..]}}] from the reference TSV."""
	rows = []
	text = Path(path).read_text(encoding="utf-8")
	for row in csv.DictReader(io.StringIO(text, newline=""), delimiter="\t"):
		if not (row.get("file") or "").strip():
			continue
		rows.append(
			{
				"file": row["file"].strip(),
				"reference": row["reference"],
				"entities": {k: scoring.split_entities(row.get(k)) for k in scoring.ENTITY_KINDS},
			}
		)
	return rows


def reference_hashes(audio_dir, rows):
	"""{sha256 of the 8 kHz WAV bytes: reference}, for the fake speech to text provider."""
	known = {}
	for row in rows:
		wav = audio.to_phone_wav(Path(audio_dir) / row["file"])
		known[hashlib.sha256(wav).hexdigest()] = row["reference"]
	return known


def _error_text(error):
	return f"{type(error).__name__}: {error}"[:300]


def run_stt(adapter, audio_dir, rows, out_dir, clock=time.perf_counter):
	"""Score one speech to text provider on every file. Returns one record per file."""
	folder = Path(out_dir) / "stt" / adapter.name
	folder.mkdir(parents=True, exist_ok=True)
	records = []
	for row in rows:
		record = {"file": row["file"], "transcript": "", "error": None}
		try:
			wav = audio.to_phone_wav(Path(audio_dir) / row["file"])
			started = clock()
			result = adapter.transcribe(wav)
			elapsed = clock() - started
			first = result.first_result_seconds if result.first_result_seconds is not None else elapsed
			transcript = result.transcript
			record.update(transcript=transcript, first_result_seconds=first, total_seconds=elapsed)
			record["wer"] = scoring.word_error_rate(row["reference"], transcript)
			record["entities"] = {
				kind: list(pair) for kind, pair in scoring.entity_scores(row["entities"], transcript).items()
			}
		except Exception as error:
			record["error"] = _error_text(error)
		(folder / f"{Path(row['file']).stem}.txt").write_text(record["transcript"] + "\n", encoding="utf-8")
		records.append(record)
	(Path(out_dir) / "stt" / f"{adapter.name}.json").write_text(
		json.dumps(records, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
	)
	return records


def run_tts(adapter, out_dir, replies=REPLIES, clock=time.perf_counter):
	"""Speak every reply with one provider, save the audio, record latency. Returns one record per reply."""
	folder = Path(out_dir) / adapter.name
	folder.mkdir(parents=True, exist_ok=True)
	records = []
	for number, text in enumerate(replies, start=1):
		record = {"reply": number, "file": f"{number:02d}.wav", "error": None}
		try:
			started = clock()
			result = adapter.synthesize(text)
			total = clock() - started
			first = result.first_audio_seconds if result.first_audio_seconds is not None else total
			rate, channels, seconds = audio.wav_info(result.wav)
			if rate != audio.PHONE_RATE or channels != 1:
				raise ValueError(f"the audio is {rate} Hz, {channels} channels, not 8 kHz mono")
			(folder / record["file"]).write_bytes(result.wav)
			record.update(first_audio_seconds=first, total_seconds=total, audio_seconds=seconds)
		except Exception as error:
			record["error"] = _error_text(error)
		records.append(record)
	(Path(out_dir) / "tts").mkdir(exist_ok=True)
	(Path(out_dir) / "tts" / f"{adapter.name}.json").write_text(
		json.dumps(records, indent=1) + "\n", encoding="utf-8"
	)
	return records


# --- the written reports --------------------------------------------------------------------------------


def _s(value):
	return "-" if value is None else f"{value:.2f}"


def _pair(pair):
	return "-" if not pair or pair[1] == 0 else f"{pair[0]}/{pair[1]}"


def _accuracy(records, kind):
	found = sum(r["entities"][kind][0] for r in records if not r["error"])
	total = sum(r["entities"][kind][1] for r in records if not r["error"])
	return None if total == 0 else found / total


def _pct(value):
	return "-" if value is None else f"{value * 100:.0f}%"


def stt_summary(records):
	good = [r for r in records if not r["error"]]
	firsts = [r["first_result_seconds"] for r in good]
	return {
		"files": len(records),
		"errors": len(records) - len(good),
		"mean_wer": statistics.mean(r["wer"] for r in good) if good else None,
		"numbers": _accuracy(records, "numbers") if good else None,
		"prices": _accuracy(records, "prices") if good else None,
		"localities": _accuracy(records, "localities") if good else None,
		"median_first": statistics.median(firsts) if firsts else None,
		"slowest_first": max(firsts) if firsts else None,
	}


def tts_summary(records):
	good = [r for r in records if not r["error"]]
	firsts = [r["first_audio_seconds"] for r in good]
	totals = [r["total_seconds"] for r in good]
	return {
		"replies": len(records),
		"errors": len(records) - len(good),
		"median_first": statistics.median(firsts) if firsts else None,
		"slowest_first": max(firsts) if firsts else None,
		"median_total": statistics.median(totals) if totals else None,
		"slowest_total": max(totals) if totals else None,
	}


def results_markdown(stt, tts, fake):
	"""results.md for {stt name: records} and {tts name: records}."""
	lines = ["# Hinglish voice bake-off results (SOS-N21A)", ""]
	lines.append(FAKE_NOTE if fake else LIVE_NOTE)
	lines += ["", "## Speech to text", ""]
	for name, records in stt.items():
		lines += [
			f"### {name}",
			"",
			"| File | WER | Numbers | Prices | Localities | First result (s) | Error |",
		]
		lines.append("|---|---|---|---|---|---|---|")
		for r in records:
			ent = r.get("entities") or {}
			lines.append(
				f"| {r['file']} | {_s(r.get('wer'))} | {_pair(ent.get('numbers'))} | {_pair(ent.get('prices'))} "
				f"| {_pair(ent.get('localities'))} | {_s(r.get('first_result_seconds'))} | {r['error'] or ''} |"
			)
		lines.append("")
	lines += [
		"### Speech to text summary",
		"",
		"| Provider | Mean WER | Numbers | Prices | Localities | Median first result (s) | Slowest (s) | Errors |",
		"|---|---|---|---|---|---|---|---|",
	]
	for name, records in stt.items():
		s = stt_summary(records)
		lines.append(
			f"| {name} | {_s(s['mean_wer'])} | {_pct(s['numbers'])} | {_pct(s['prices'])} | {_pct(s['localities'])} "
			f"| {_s(s['median_first'])} | {_s(s['slowest_first'])} | {s['errors']}/{s['files']} |"
		)
	lines += ["", "## Text to speech", ""]
	for name, records in tts.items():
		lines += [f"### {name}", "", "| Reply | First audio (s) | Total (s) | Audio length (s) | Error |"]
		lines.append("|---|---|---|---|---|")
		for r in records:
			lines.append(
				f"| {r['file']} | {_s(r.get('first_audio_seconds'))} | {_s(r.get('total_seconds'))} "
				f"| {_s(r.get('audio_seconds'))} | {r['error'] or ''} |"
			)
		lines.append("")
	lines += [
		"### Text to speech summary",
		"",
		"| Provider | Median first audio (s) | Slowest first audio (s) | Median total (s) | Slowest total (s) | Errors |",
		"|---|---|---|---|---|---|",
	]
	for name, records in tts.items():
		s = tts_summary(records)
		lines.append(
			f"| {name} | {_s(s['median_first'])} | {_s(s['slowest_first'])} | {_s(s['median_total'])} "
			f"| {_s(s['slowest_total'])} | {s['errors']}/{s['replies']} |"
		)
	lines += ["", "Ratings of the spoken replies are in rating-sheet.md.", ""]
	return "\n".join(lines)


def rating_sheet_markdown(tts_names, replies=REPLIES):
	"""One row per reply and provider, with an empty 1 to 5 column."""
	lines = [
		"# Text to speech rating sheet (SOS-N21A)",
		"",
		"Listen to each file and write 1 (poor) to 5 (excellent) for how natural and clear the Hinglish is.",
		"",
		"| Reply | Provider | Audio file | Text | Rating (1 to 5) |",
		"|---|---|---|---|---|",
	]
	for number, text in enumerate(replies, start=1):
		for name in tts_names:
			lines.append(f"| {number:02d} | {name} | {name}/{number:02d}.wav | {text} | |")
	return "\n".join(lines) + "\n"


def run_all(audio_dir, reference_tsv, out_dir, stt_adapters, tts_adapters, docs_dir=None, fake=False,
			clock=time.perf_counter):  # fmt: skip
	"""The whole harness. Writes everything under out_dir, and results.md and the rating sheet to
	docs_dir (out_dir when None). Returns (stt records, tts records) by provider name."""
	out_dir = Path(out_dir)
	out_dir.mkdir(parents=True, exist_ok=True)
	rows = load_reference(reference_tsv)
	if not rows:
		raise ValueError("The reference TSV has no rows.")
	stt = {a.name: run_stt(a, audio_dir, rows, out_dir, clock) for a in stt_adapters}
	tts = {a.name: run_tts(a, out_dir, clock=clock) for a in tts_adapters}
	docs = Path(docs_dir) if docs_dir else out_dir
	docs.mkdir(parents=True, exist_ok=True)
	(docs / "results.md").write_text(results_markdown(stt, tts, fake), encoding="utf-8")
	(docs / "rating-sheet.md").write_text(rating_sheet_markdown(list(tts)), encoding="utf-8")
	return stt, tts
