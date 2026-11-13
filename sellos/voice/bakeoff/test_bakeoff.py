"""SOS-N21A: the Hinglish voice bake-off harness, tested with fake providers only.

No real provider is called and the Keychain is never read: the Keychain call is replaced and
subprocess.run is made to fail if anything reaches it.
"""

import io
import json
import subprocess
import tempfile
import traceback
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from sellos.provisioning import credentials
from sellos.tests.phones import in_mobile
from sellos.voice.bakeoff import audio, cli, keys, providers, runner, scoring
from sellos.voice.bakeoff.normalize import normalise

APP_ROOT = Path(__file__).resolve().parents[3]
FAKE_KEY = "fake-key-zq81-not-a-real-secret"
# The Hinglish word for each digit, as a caller says a phone number digit by digit.
HINGLISH_DIGITS = ("zero", "ek", "do", "teen", "chaar", "paanch", "chhe", "saat", "aath", "nau")


def national_digits(seed):
	"""The ten national digits of a generated Indian mobile number (sellos.tests.phones)."""
	return in_mobile(seed)[-10:]


def spoken(digits):
	"""The digits as a caller says them, one Hinglish word each."""
	return " ".join(HINGLISH_DIGITS[int(d)] for d in digits)


def digits_said_in(text):
	"""The digits of every run of Hinglish digit words in `text`, read without the scorer."""
	words = [w.strip(".,?!").lower() for w in text.split()]
	runs, current = [], ""
	for word in words + [""]:
		if word in HINGLISH_DIGITS:
			current += str(HINGLISH_DIGITS.index(word))
		else:
			if len(current) >= 3:
				runs.append(current)
			current = ""
	return runs


def make_wav(path, rate=8000, channels=1, seconds=0.25, tone=440):
	import math

	count = int(rate * seconds)
	samples = [int(6000 * math.sin(2 * math.pi * tone * n / rate)) for n in range(count)]
	data = []
	for value in samples:
		data.extend([value] * channels)
	import array
	import wave

	with wave.open(str(path), "wb") as writer:
		writer.setnchannels(channels)
		writer.setsampwidth(2)
		writer.setframerate(rate)
		writer.writeframes(array.array("h", data).tobytes())


class KeychainGuard(unittest.TestCase):
	"""Every test: the Keychain call is replaced, and the real command is never run."""

	def setUp(self):
		patcher = mock.patch.object(keys, "_read_keychain", return_value=(FAKE_KEY, None))
		self.keychain = patcher.start()
		self.addCleanup(patcher.stop)
		run = mock.patch.object(
			credentials,
			"subprocess",
			mock.Mock(run=mock.Mock(side_effect=AssertionError("security was run"))),
		)
		run.start()
		self.addCleanup(run.stop)


class TestScoring(unittest.TestCase):
	"""SOS-N21A: normalising, word error rate and entity accuracy on worked examples."""

	def test_spoken_numbers_match_digits(self):
		self.assertEqual(normalise("teen crore"), normalise("3 crore"))
		self.assertEqual(normalise("do crore pachaas lakh"), normalise("2.5 crore"))
		self.assertEqual(normalise("nau aath saat"), ["987"])
		self.assertEqual(normalise("45 hazaar"), normalise("paintalis hazaar"))
		self.assertEqual(normalise("ek sau pachaas"), ["150"])
		self.assertEqual(normalise("30,00,000"), normalise("3 million"))

	def test_case_punctuation_and_single_numbers(self):
		self.assertEqual(normalise("Chhe BAJE, aa sakta hoon!"), ["6", "baje", "aa", "sakta", "hoon"])
		self.assertEqual(normalise("ek 2 BHK"), ["1", "2", "bhk"])  # two numbers next to each other stay two
		self.assertEqual(normalise("December 2027"), ["december", "2027"])

	def test_spoken_phone_number_is_ten_digits(self):
		for seed in (1, 2, 3):
			digits = national_digits(seed)
			self.assertEqual(len(digits), 10)
			self.assertEqual(normalise(f"number {spoken(digits)} hai"), ["number", digits, "hai"])
			self.assertEqual(normalise(" ".join(digits)), [digits])

	def test_word_error_rate_worked_examples(self):
		ref = "Main kal shaam chhe baje aa sakta hoon."
		self.assertEqual(scoring.word_error_rate(ref, "main kal shaam 6 baje aa sakta hoon"), 0.0)
		# one word dropped of 8 reference words
		self.assertAlmostEqual(scoring.word_error_rate(ref, "main kal shaam 6 baje aa hoon"), 1 / 8)
		# one substituted and one inserted of 8
		self.assertAlmostEqual(scoring.word_error_rate(ref, "main kal shaam 6 baje aaj aa sakta hoon"), 1 / 8)
		self.assertAlmostEqual(scoring.word_error_rate("a b c d", "a x c d e"), 2 / 4)
		self.assertEqual(scoring.word_error_rate("", ""), 0.0)

	def test_spoken_price_against_digits_has_no_error(self):
		ref = "price do crore pachaas lakh ke andar"
		self.assertEqual(scoring.word_error_rate(ref, "Price 2.5 crore ke andar"), 0.0)

	def test_entities_are_scored_separately(self):
		entities = {"numbers": ["2"], "prices": ["3 crore"], "localities": ["Bandra West"]}
		scores = scoring.entity_scores(entities, "mujhe bandra west mein 2 bhk chahiye, budget teen crore")
		self.assertEqual(scores, {"numbers": (1, 1), "prices": (1, 1), "localities": (1, 1)})
		scores = scoring.entity_scores(entities, "mujhe bandra mein 3 bhk chahiye, budget 30 lakh")
		self.assertEqual(scores, {"numbers": (0, 1), "prices": (0, 1), "localities": (0, 1)})
		# the price is right, the locality is wrong, the number is right
		scores = scoring.entity_scores(entities, "andheri mein 2 bhk, budget 3 crore")
		self.assertEqual(scores, {"numbers": (1, 1), "prices": (1, 1), "localities": (0, 1)})

	def test_entity_words_must_sit_together_and_empty_cells_have_none(self):
		self.assertEqual(scoring.entity_found("Bandra West", "west mein bandra"), False)
		self.assertEqual(scoring.split_entities("Powai;Goregaon"), ["Powai", "Goregaon"])
		self.assertEqual(scoring.split_entities(""), [])
		self.assertEqual(scoring.entity_scores({}, "anything"), {k: (0, 0) for k in scoring.ENTITY_KINDS})

	def test_phone_number_entity_matches_spoken_digits(self):
		digits = national_digits(4)
		self.assertTrue(scoring.entity_found(digits, f"mera number {spoken(digits)} hai"))
		self.assertFalse(scoring.entity_found(digits, f"mera number {spoken(national_digits(5))} hai"))


class TestAudio(unittest.TestCase):
	"""SOS-N21A: every recording is sent as 8 kHz mono."""

	def test_conversion_to_8khz_mono(self):
		with tempfile.TemporaryDirectory() as tmp:
			source = Path(tmp) / "x.wav"
			make_wav(source, rate=16000, channels=2, seconds=0.5)
			converted = audio.to_phone_wav(source)
		rate, channels, seconds = audio.wav_info(converted)
		self.assertEqual((rate, channels), (8000, 1))
		self.assertAlmostEqual(seconds, 0.5, places=2)

	def test_an_8khz_recording_is_kept_as_it_is(self):
		with tempfile.TemporaryDirectory() as tmp:
			source = Path(tmp) / "x.wav"
			make_wav(source, rate=8000)
			samples, rate = audio.read_wav(source)
			self.assertEqual(audio.to_phone_wav(source), audio.wav_bytes(samples, rate))

	def test_44khz_is_converted_and_a_bad_file_is_refused(self):
		with tempfile.TemporaryDirectory() as tmp:
			source = Path(tmp) / "x.wav"
			make_wav(source, rate=44100)
			self.assertEqual(audio.wav_info(audio.to_phone_wav(source))[0], 8000)
			bad = Path(tmp) / "bad.wav"
			bad.write_bytes(b"not a wav")
			with self.assertRaises(audio.AudioError):
				audio.to_phone_wav(bad)


class TestGetSecret(KeychainGuard):
	"""SOS-N21A: get_secret reads only the three Keychain items."""

	def test_refuses_an_unknown_name_without_reading_anything(self):
		for name in ("sellos_provisioner", "PATH", "", "sellos_sarvam_key "):
			with self.assertRaises(ValueError) as caught:
				keys.get_secret(name)
			self.assertNotIn(
				"sellos_provisioner", str(caught.exception).replace(", ".join(keys.SECRET_NAMES), "")
			)
		self.keychain.assert_not_called()

	def test_reads_each_of_the_three_items(self):
		for name in ("sellos_sarvam_key", "sellos_deepgram_key", "sellos_elevenlabs_key"):
			self.assertEqual(keys.get_secret(name), FAKE_KEY)
		self.assertEqual([c.args[0] for c in self.keychain.call_args_list], list(keys.SECRET_NAMES))

	def test_a_missing_item_says_how_to_store_it_without_a_value(self):
		self.keychain.return_value = (None, "the security command exited 44")
		with self.assertRaises(keys.KeyMissing) as caught:
			keys.get_secret("sellos_deepgram_key")
		message = str(caught.exception)
		self.assertIn('security add-generic-password -a "$USER" -s sellos_deepgram_key -w', message)
		self.assertNotIn(FAKE_KEY, message)


class TestKeychainReadRunsInTheProvisioningPackage(unittest.TestCase):
	"""SOS-N21A: the bake-off runs no command itself. The Keychain is read through
	sellos.provisioning.credentials, the one package that runs commands (SOS-P1-02). The security
	command is replaced here, never run."""

	def test_keys_reads_through_credentials(self):
		with mock.patch.object(keys, "read_keychain_item", return_value=(FAKE_KEY, None)) as read:
			self.assertEqual(keys.get_secret("sellos_sarvam_key"), FAKE_KEY)
		read.assert_called_once_with("sellos_sarvam_key")

	def test_read_keychain_item_asks_for_the_one_item_and_keeps_the_value_out_of_failures(self):
		done = mock.Mock(returncode=0, stdout=FAKE_KEY + "\n")
		with (
			mock.patch.object(credentials.sys, "platform", "darwin"),
			mock.patch.object(credentials.shutil, "which", return_value="/usr/bin/security"),
			mock.patch.object(credentials.subprocess, "run", return_value=done) as run,
		):
			self.assertEqual(credentials.read_keychain_item("sellos_deepgram_key"), (FAKE_KEY, None))
			self.assertEqual(
				run.call_args.args[0],
				["/usr/bin/security", "find-generic-password", "-s", "sellos_deepgram_key", "-w"],
			)
			run.return_value = mock.Mock(returncode=44, stdout=FAKE_KEY)
			value, failure = credentials.read_keychain_item("sellos_deepgram_key")
		self.assertIsNone(value)
		self.assertEqual(failure, "the security command exited 44")


class FakeResponse:
	def __init__(self, body, status=200):
		self._body = body
		self._pos = 0
		self.status = status

	def read(self, size=None):
		if size is None:
			size = len(self._body)
		chunk = self._body[self._pos : self._pos + size]
		self._pos += len(chunk)
		return chunk

	def __enter__(self):
		return self

	def __exit__(self, *exc):
		return False


class TestKeyNeverLeaks(KeychainGuard):
	"""SOS-N21A: a key goes only into the request, never into output, files, errors or frames."""

	def test_the_key_is_in_the_request_header_only(self):
		body = json.dumps({"transcript": "namaste"}).encode()
		with mock.patch.object(providers.urllib.request, "urlopen", return_value=FakeResponse(body)) as send:
			result = providers.SarvamStt().transcribe(audio.wav_bytes([0, 1, 2]))
		self.assertEqual(result.transcript, "namaste")
		request = send.call_args.args[0]
		self.assertEqual(request.get_header("Api-subscription-key"), FAKE_KEY)
		self.assertNotIn(FAKE_KEY, repr(result))

	def test_deepgram_sends_keyterms_and_the_token_scheme(self):
		body = json.dumps({"results": {"channels": [{"alternatives": [{"transcript": "x"}]}]}}).encode()
		with mock.patch.object(providers.urllib.request, "urlopen", return_value=FakeResponse(body)) as send:
			providers.DeepgramStt().transcribe(audio.wav_bytes([0]))
		request = send.call_args.args[0]
		self.assertEqual(request.get_header("Authorization"), f"Token {FAKE_KEY}")
		self.assertIn("language=multi", request.full_url)
		self.assertIn("model=nova-3", request.full_url)
		self.assertIn("keyterm=carpet+area", request.full_url)

	def _assert_clean_traceback(self, call):
		with self.assertRaises(providers.ProviderError) as caught:
			call()
		formatted = "".join(
			traceback.TracebackException.from_exception(caught.exception, capture_locals=True).format()
		)
		self.assertNotIn(FAKE_KEY, formatted)
		self.assertNotIn(FAKE_KEY, str(caught.exception))
		self.assertNotIn(FAKE_KEY, repr(caught.exception.__dict__))
		context = caught.exception.__context__
		self.assertIsNone(context)

	def test_a_network_failure_leaves_no_key_in_the_error_or_its_frames(self):
		failure = urllib.error.URLError(f"cannot reach host, key {FAKE_KEY}")
		for adapter, call in (
			(providers.SarvamStt(), lambda a: a.transcribe(audio.wav_bytes([0]))),
			(providers.DeepgramStt(), lambda a: a.transcribe(audio.wav_bytes([0]))),
			(providers.SarvamTts(), lambda a: a.synthesize("namaste")),
			(providers.ElevenLabsTts(), lambda a: a.synthesize("namaste")),
		):
			with mock.patch.object(providers.urllib.request, "urlopen", side_effect=failure):
				self._assert_clean_traceback(lambda a=adapter, c=call: c(a))

	def test_an_http_error_leaves_no_key_in_the_error_or_its_frames(self):
		error = urllib.error.HTTPError("https://x", 401, "no", {}, io.BytesIO(b"bad key"))
		with mock.patch.object(providers.urllib.request, "urlopen", side_effect=error):
			self._assert_clean_traceback(lambda: providers.SarvamStt().transcribe(audio.wav_bytes([0])))

	def test_a_missing_key_raises_with_the_store_command_and_no_value(self):
		self.keychain.return_value = (None, "the security command exited 44")
		with self.assertRaises(keys.KeyMissing) as caught:
			providers.ElevenLabsTts().synthesize("namaste")
		self.assertIn("-s sellos_elevenlabs_key -w", str(caught.exception))

	def test_the_adapters_share_one_interface_each(self):
		for adapter in providers.live_stt_adapters():
			self.assertIsInstance(adapter, providers.SttAdapter)
		for adapter in providers.live_tts_adapters():
			self.assertIsInstance(adapter, providers.TtsAdapter)
		self.assertEqual(
			[a.name for a in providers.live_stt_adapters()], ["sarvam-saaras-v3", "deepgram-nova-3"]
		)
		self.assertEqual([a.name for a in providers.live_tts_adapters()], ["sarvam-bulbul-v3", "elevenlabs"])
		with self.assertRaises(NotImplementedError):
			providers.SttAdapter().transcribe(b"")
		with self.assertRaises(NotImplementedError):
			providers.TtsAdapter().synthesize("")


class TestFakeRun(KeychainGuard):
	"""SOS-N21A: the whole harness with fake providers on two short 8 kHz recordings."""

	def setUp(self):
		super().setUp()
		self.tmp = tempfile.TemporaryDirectory()
		self.addCleanup(self.tmp.cleanup)
		root = Path(self.tmp.name)
		self.audio = root / "audio"
		self.audio.mkdir()
		make_wav(self.audio / "01.wav", tone=300)
		make_wav(self.audio / "02.wav", tone=500, seconds=0.3)
		self.reference = root / "reference.tsv"
		self.reference.write_text(
			"file\treference\tnumbers\tprices\tlocalities\n"
			"01.wav\tmujhe Bandra West mein 2 BHK chahiye budget teen crore\t2\t3 crore\tBandra West\n"
			"02.wav\tpossession December 2027 ka hai\t2027\t\t\n",
			encoding="utf-8",
		)
		self.out = root / "out"

	def run_cli(self, *extra):
		stdout, stderr = io.StringIO(), io.StringIO()
		code = cli.main(
			[
				"--fake",
				"--audio",
				str(self.audio),
				"--reference",
				str(self.reference),
				"--out",
				str(self.out),
				*extra,
			],
			stdout=stdout,
			stderr=stderr,
		)
		return code, stdout.getvalue(), stderr.getvalue()

	def test_a_fake_run_writes_everything(self):
		code, _stdout, stderr = self.run_cli()
		self.assertEqual((code, stderr), (0, ""))
		out = self.out
		for name in ("fake-stt-exact", "fake-stt-drops-last-word"):
			for stem in ("01", "02"):
				self.assertTrue((out / "stt" / name / f"{stem}.txt").is_file())
			self.assertTrue((out / "stt" / f"{name}.json").is_file())
		for name in ("fake-tts-a", "fake-tts-b"):
			wavs = sorted(p.name for p in (out / name).glob("*.wav"))
			self.assertEqual(wavs, [f"{n:02d}.wav" for n in range(1, 21)])
			rate, channels, _ = audio.wav_info((out / name / "01.wav").read_bytes())
			self.assertEqual((rate, channels), (8000, 1))
			self.assertTrue((out / "tts" / f"{name}.json").is_file())
		self.assertTrue((out / "results.md").is_file())
		self.assertTrue((out / "rating-sheet.md").is_file())

	def test_scores_latencies_and_tables(self):
		self.run_cli()
		exact = json.loads((self.out / "stt" / "fake-stt-exact.json").read_text())
		worse = json.loads((self.out / "stt" / "fake-stt-drops-last-word.json").read_text())
		self.assertEqual([r["wer"] for r in exact], [0.0, 0.0])
		self.assertEqual(exact[0]["entities"], {"numbers": [1, 1], "prices": [1, 1], "localities": [1, 1]})
		self.assertGreater(worse[0]["wer"], 0)
		self.assertEqual(worse[0]["entities"]["prices"], [0, 1])  # "crore" fell with the last word
		for record in exact + worse:
			self.assertGreater(record["first_result_seconds"], 0)
		tts = json.loads((self.out / "tts" / "fake-tts-a.json").read_text())
		self.assertEqual(len(tts), 20)
		for record in tts:
			self.assertGreater(record["first_audio_seconds"], 0)
			self.assertGreater(record["total_seconds"], 0)
		results = (self.out / "results.md").read_text()
		self.assertIn("FAKE RUN", results)
		self.assertIn("### fake-stt-exact", results)
		self.assertIn("### fake-stt-drops-last-word", results)
		self.assertIn("| 01.wav | 0.00 | 1/1 | 1/1 | 1/1 |", results)
		self.assertIn("| fake-stt-exact | 0.00 | 100% | 100% | 100% |", results)
		self.assertIn("Median first result", results)
		self.assertIn("Median total", results)
		self.assertNotIn("Not run yet", results)

	def test_rating_sheet_has_a_row_per_reply_and_provider_with_an_empty_column(self):
		self.run_cli()
		rows = [
			line
			for line in (self.out / "rating-sheet.md").read_text().splitlines()
			if line.startswith("| ") and line[2].isdigit()
		]
		self.assertEqual(len(rows), 40)
		for row in rows:
			self.assertTrue(row.endswith("| |"), row)
		self.assertIn("AI assistant", rows[0])  # the first reply is the disclosure line draft

	def test_a_failing_provider_is_recorded_and_the_run_goes_on(self):
		rows = runner.load_reference(self.reference)

		class Broken(providers.SttAdapter):
			name = "broken"

			def transcribe(self, wav):
				raise providers.ProviderError("HTTP 500: down")

		records = runner.run_stt(Broken(), self.audio, rows, self.out)
		self.assertEqual([r["error"] for r in records], ["ProviderError: HTTP 500: down"] * 2)
		self.assertEqual(runner.stt_summary(records)["errors"], 2)

	def test_time_to_first_result_comes_from_the_adapter_or_the_clock(self):
		rows = runner.load_reference(self.reference)[:1]
		ticks = iter([10.0, 10.75])
		fake = providers.FakeStt("clocked", {})
		records = runner.run_stt(fake, self.audio, rows, self.out, clock=lambda: next(ticks))
		self.assertEqual(records[0]["first_result_seconds"], 0.75)

		class Streaming(providers.SttAdapter):
			name = "streaming"

			def transcribe(self, wav):
				return providers.SttResult("x", first_result_seconds=0.2)

		ticks = iter([0.0, 1.0])
		records = runner.run_stt(Streaming(), self.audio, rows, self.out, clock=lambda: next(ticks))
		self.assertEqual((records[0]["first_result_seconds"], records[0]["total_seconds"]), (0.2, 1.0))

	def test_the_summary_has_mean_median_and_slowest(self):
		records = [
			{
				"error": None,
				"wer": 0.2,
				"first_result_seconds": 1.0,
				"entities": {"numbers": [1, 2], "prices": [0, 0], "localities": [1, 1]},
			},
			{
				"error": None,
				"wer": 0.4,
				"first_result_seconds": 3.0,
				"entities": {"numbers": [1, 2], "prices": [1, 1], "localities": [0, 1]},
			},
			{
				"error": None,
				"wer": 0.0,
				"first_result_seconds": 2.0,
				"entities": {"numbers": [2, 2], "prices": [0, 0], "localities": [0, 0]},
			},
		]
		summary = runner.stt_summary(records)
		self.assertAlmostEqual(summary["mean_wer"], 0.2)
		self.assertEqual(summary["numbers"], 4 / 6)
		self.assertEqual(summary["prices"], 1.0)
		self.assertEqual(summary["localities"], 0.5)
		self.assertEqual((summary["median_first"], summary["slowest_first"]), (2.0, 3.0))

	def test_no_key_is_in_the_output_or_any_file(self):
		_, stdout, stderr = self.run_cli()
		self.assertNotIn(FAKE_KEY, stdout + stderr)
		for path in Path(self.tmp.name).rglob("*"):
			if path.is_file():
				self.assertNotIn(FAKE_KEY.encode(), path.read_bytes(), str(path))
		self.keychain.assert_not_called()  # a fake run reads no key

	def test_the_fake_run_needs_its_folders(self):
		stderr = io.StringIO()
		self.assertEqual(cli.main(["--fake"], stdout=io.StringIO(), stderr=stderr), 2)
		missing = cli.main(
			[
				"--fake",
				"--audio",
				"/nonexistent-a",
				"--reference",
				"/nonexistent-b.tsv",
				"--out",
				str(self.out),
			],
			stdout=io.StringIO(),
			stderr=stderr,
		)
		self.assertEqual(missing, 2)


class TestLiveRefusal(KeychainGuard):
	"""SOS-N21A: --live runs only at a terminal, so the build loop's agent cannot run it."""

	def test_live_is_refused_without_a_terminal(self):
		stderr = io.StringIO()
		with mock.patch.object(providers.urllib.request, "urlopen", side_effect=AssertionError("network")):
			code = cli.main(["--live"], stdin=io.StringIO(""), stdout=io.StringIO(), stderr=stderr)
		self.assertEqual(code, 2)
		self.assertIn("not a terminal", stderr.getvalue())
		self.keychain.assert_not_called()

	def test_the_script_refuses_live_with_standard_input_closed(self):
		result = subprocess.run(
			[str(APP_ROOT / "scripts" / "bakeoff.sh"), "--live"],
			stdin=subprocess.DEVNULL,
			capture_output=True,
			text=True,
			timeout=60,
			check=False,
		)
		self.assertEqual(result.returncode, 2)
		self.assertIn("not a terminal", result.stderr)

	def test_live_at_a_terminal_reports_a_missing_key_with_the_store_command(self):
		class Terminal(io.StringIO):
			def isatty(self):
				return True

		self.keychain.return_value = (None, "the security command exited 44")
		stderr = io.StringIO()
		code = cli.main(["--live"], stdin=Terminal(""), stdout=io.StringIO(), stderr=stderr)
		self.assertEqual(code, 3)
		for name in keys.SECRET_NAMES:
			self.assertIn(f'security add-generic-password -a "$USER" -s {name} -w', stderr.getvalue())

	def test_live_needs_a_yes_before_anything_is_sent(self):
		class Terminal(io.StringIO):
			def isatty(self):
				return True

		with mock.patch.object(providers.urllib.request, "urlopen", side_effect=AssertionError("network")):
			code = cli.main(["--live"], stdin=Terminal("no\n"), stdout=io.StringIO(), stderr=io.StringIO())
		self.assertEqual(code, 2)


class TestShippedDocs(unittest.TestCase):
	"""SOS-N21A: the reference template, the sentences and the unrun results ship in docs/bakeoff."""

	def test_reference_tsv_has_the_20_rows_with_entities(self):
		rows = runner.load_reference(APP_ROOT / "docs" / "bakeoff" / "reference.tsv")
		self.assertEqual([r["file"] for r in rows], [f"{n:02d}.wav" for n in range(1, 21)])
		by_file = {r["file"]: r["entities"] for r in rows}
		self.assertEqual(
			by_file["01.wav"], {"numbers": ["2"], "prices": ["3 crore"], "localities": ["Bandra West"]}
		)
		self.assertEqual(by_file["04.wav"]["prices"], ["2.5 crore"])
		# 08's number is the ten digits the caller says, read here without the scorer
		said = digits_said_in(next(r["reference"] for r in rows if r["file"] == "08.wav"))
		self.assertEqual(len(said), 1)
		self.assertEqual(len(said[0]), 10)
		self.assertEqual(by_file["08.wav"]["numbers"], said)
		self.assertEqual(by_file["16.wav"]["localities"], ["Powai", "Goregaon"])
		# every entity is in its own reference line
		for row in rows:
			for entities in row["entities"].values():
				for entity in entities:
					self.assertTrue(scoring.entity_found(entity, row["reference"]), (row["file"], entity))

	def test_sentences_list_the_same_20_lines(self):
		rows = runner.load_reference(APP_ROOT / "docs" / "bakeoff" / "reference.tsv")
		text = (APP_ROOT / "docs" / "bakeoff" / "sentences.md").read_text(encoding="utf-8")
		for row in rows:
			self.assertIn(f"* `{row['file']}`: {row['reference']}", text)

	def test_results_say_not_run_yet(self):
		self.assertIn("Not run yet", (APP_ROOT / "docs" / "bakeoff" / "results.md").read_text())

	def test_there_are_20_replies_and_the_first_is_the_ai_disclosure(self):
		from sellos.voice.bakeoff.replies import REPLIES

		self.assertEqual(len(REPLIES), 20)
		self.assertIn("AI", REPLIES[0])
		self.assertIn("insaan nahi", REPLIES[0])

	def test_keyterms_include_the_real_estate_words(self):
		from sellos.voice.bakeoff.keyterms import KEYTERMS

		for term in (
			"BHK",
			"carpet area",
			"RERA",
			"possession",
			"maintenance",
			"floor rise",
			"stamp duty",
			"Powai",
		):
			self.assertIn(term, KEYTERMS)

	def test_user_facing_text_never_says_frappe(self):
		for path in (APP_ROOT / "sellos" / "voice").rglob("*.py"):
			if path.name.startswith("test_"):
				continue
			self.assertNotIn("frappe", path.read_text().lower(), str(path))
