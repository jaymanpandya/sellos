"""Command line for scripts/bakeoff.sh (SOS-N21A)."""

import argparse
import sys
from pathlib import Path

from . import keys, providers, runner

BASELINE = Path.home() / "iespl-baseline" / "bakeoff"
REPO_DOCS = Path(__file__).resolve().parents[3] / "docs" / "bakeoff"


def build_parser():
	parser = argparse.ArgumentParser(prog="bakeoff.sh", description="The Hinglish voice bake-off.")
	mode = parser.add_mutually_exclusive_group(required=True)
	mode.add_argument("--fake", action="store_true", help="fake providers, no network, no keys")
	mode.add_argument("--live", action="store_true", help="real providers; needs a terminal")
	parser.add_argument("--audio", help=f"folder of .wav files (live default: {BASELINE}/audio)")
	parser.add_argument("--reference", help=f"reference TSV (live default: {BASELINE}/reference.tsv)")
	parser.add_argument("--out", help="folder for transcripts, scores and audio (required with --fake)")
	parser.add_argument(
		"--docs", help=f"where results.md and the rating sheet go (live default: {REPO_DOCS})"
	)
	return parser


def main(argv=None, stdin=None, stdout=None, stderr=None):
	stdin = stdin or sys.stdin
	stdout = stdout or sys.stdout
	stderr = stderr or sys.stderr
	args = build_parser().parse_args(argv)

	if args.live:
		if not stdin.isatty():
			print(
				"Refusing to run --live: standard input is not a terminal. The live run sends your "
				"recordings to real providers and is run by a person.",
				file=stderr,
			)
			return 2
		missing = keys.check_keys_present()
		if missing:
			for name in missing:
				print(
					f"Missing Keychain item {name}. Store it once with: {keys.store_command(name)}",
					file=stderr,
				)
			return 3
		print("This sends your recordings and 20 replies to Sarvam, Deepgram and ElevenLabs.", file=stdout)
		stdout.write("Type yes to go on: ")
		stdout.flush()
		if stdin.readline().strip().lower() != "yes":
			print("Not confirmed. Nothing was sent.", file=stderr)
			return 2
		audio_dir = Path(args.audio or BASELINE / "audio")
		reference = Path(args.reference or BASELINE / "reference.tsv")
		out = Path(args.out or BASELINE / "out")
		docs = Path(args.docs or REPO_DOCS)
		if not reference.is_file() or not audio_dir.is_dir():
			print(
				f"Missing input: {audio_dir} (folder of .wav files) or {reference} (reference TSV).",
				file=stderr,
			)
			return 2
		stt_adapters, tts_adapters = providers.live_stt_adapters(), providers.live_tts_adapters()
	else:
		if not (args.audio and args.reference and args.out):
			print("--fake needs --audio, --reference and --out.", file=stderr)
			return 2
		audio_dir, reference, out = Path(args.audio), Path(args.reference), Path(args.out)
		docs = Path(args.docs) if args.docs else out
		if not reference.is_file() or not audio_dir.is_dir():
			print(
				f"Missing input: {audio_dir} (folder of .wav files) or {reference} (reference TSV).",
				file=stderr,
			)
			return 2
		rows = runner.load_reference(reference)
		known = runner.reference_hashes(audio_dir, rows)
		stt_adapters = [
			providers.FakeStt("fake-stt-exact", known),
			providers.FakeStt("fake-stt-drops-last-word", known, drop_last_word=True),
		]
		tts_adapters = [providers.FakeTts("fake-tts-a"), providers.FakeTts("fake-tts-b")]

	stt, tts = runner.run_all(audio_dir, reference, out, stt_adapters, tts_adapters, docs, fake=args.fake)
	print(f"Wrote transcripts, scores, audio and latencies to {out}", file=stdout)
	print(f"Wrote results.md and rating-sheet.md to {docs}", file=stdout)
	failed = sum(r["error"] is not None for records in [*stt.values(), *tts.values()] for r in records)
	if failed:
		print(f"{failed} provider calls failed; the tables show each error.", file=stderr)
	return 0
