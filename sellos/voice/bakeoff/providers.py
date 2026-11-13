"""Provider adapters (SOS-N21A): one interface for speech to text, one for text to speech.

A provider is added by writing one adapter. The real adapters send HTTP requests with the standard
library only (the bench is shared, so no package is added): their "time to first result" is the time to
the complete answer, not a streaming first partial, and results.md says so. A key is read by _send(),
used in that one request and dropped. _send() catches every failure and returns an error message, so no
frame that raises holds a key (docs/DEV_STRATEGY.md row 29), and no message carries one.
"""

import base64
import hashlib
import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass

from . import audio, keys
from .keyterms import KEYTERMS

TIMEOUT_SECONDS = 60
ERROR_BODY_CHARS = 200


class ProviderError(RuntimeError):
	"""A provider request failed. The message never holds a key."""


@dataclass
class SttResult:
	transcript: str
	first_result_seconds: float | None = None  # None: the harness's own timing of the call is used


@dataclass
class TtsResult:
	wav: bytes  # 8 kHz mono WAV
	first_audio_seconds: float | None = None  # None: same as the total


class SttAdapter:
	"""Speech to text. `name` is the provider's label in every file and table."""

	name = ""
	description = ""

	def transcribe(self, wav):
		"""An SttResult for 8 kHz mono WAV bytes."""
		raise NotImplementedError


class TtsAdapter:
	"""Text to speech."""

	name = ""
	description = ""

	def synthesize(self, text):
		"""A TtsResult whose audio is 8 kHz mono WAV."""
		raise NotImplementedError


# --- fakes, for the agent's tests and `bakeoff.sh --fake` ---------------------------------------------


class FakeStt(SttAdapter):
	"""Answers with the known reference for a recording (found by the hash of its WAV bytes).

	drop_last_word makes it a worse provider, so a run has something to compare.
	"""

	description = "fake provider, no network"

	def __init__(self, name, known, drop_last_word=False, delay=0.001):
		self.name = name
		self._known = known  # {sha256 hex of WAV bytes: reference text}
		self._drop = drop_last_word
		self._delay = delay

	def transcribe(self, wav):
		time.sleep(self._delay)
		text = self._known.get(hashlib.sha256(wav).hexdigest(), "")
		if self._drop:
			text = " ".join(text.split()[:-1])
		return SttResult(text)


class FakeTts(TtsAdapter):
	"""A tone as long as the text is: 60 ms a character."""

	description = "fake provider, no network"

	def __init__(self, name, delay=0.001):
		self.name = name
		self._delay = delay

	def synthesize(self, text):
		time.sleep(self._delay)
		count = int(audio.PHONE_RATE * 0.06 * max(1, len(text)) / 4)
		tone = [int(8000 * math.sin(2 * math.pi * 440 * n / audio.PHONE_RATE)) for n in range(count)]
		return TtsResult(audio.wav_bytes(tone), first_audio_seconds=self._delay / 2)


# --- the HTTP layer ------------------------------------------------------------------------------------


def _send(secret_name, header_name, url, body, content_type, first_chunk=False, prefix=""):
	"""(status, body, first_seconds, error). Holds the provider key and returns; it never raises one.

	Everything that can fail is caught here and reduced to a short message with no key in it. Only
	get_secret() can raise, before the key exists, and its message has no value.
	"""
	key = keys.get_secret(secret_name)
	request = urllib.request.Request(
		url, data=body, method="POST", headers={header_name: prefix + key, "Content-Type": content_type}
	)
	started = time.perf_counter()
	first = None
	try:
		with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
			if first_chunk:
				pieces = [response.read(1024)]
				first = time.perf_counter() - started
				pieces.append(response.read())
				payload = b"".join(pieces)
			else:
				payload = response.read()
				first = time.perf_counter() - started
			return response.status, payload, first, None
	except urllib.error.HTTPError as error:
		snippet = error.read(ERROR_BODY_CHARS).decode("utf-8", "replace")
		return error.code, b"", None, f"HTTP {error.code}: {snippet}"
	except Exception as error:
		return 0, b"", None, f"request failed ({type(error).__name__})"


def _checked(url, secret_name, header_name, body, content_type, first_chunk=False, prefix=""):
	_status, payload, first, error = _send(
		secret_name, header_name, url, body, content_type, first_chunk, prefix
	)
	if error:
		raise ProviderError(error)
	return payload, first


def _multipart(fields, file_field, file_name, file_bytes, file_type):
	boundary = uuid.uuid4().hex
	parts = []
	for name, value in fields.items():
		parts.append(
			f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
		)
	parts.append(
		(
			f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{file_name}"\r\n'
			f"Content-Type: {file_type}\r\n\r\n"
		).encode()
		+ file_bytes
		+ b"\r\n"
	)
	parts.append(f"--{boundary}--\r\n".encode())
	return b"".join(parts), f"multipart/form-data; boundary={boundary}"


# --- the real adapters (run only by `bakeoff.sh --live`) ----------------------------------------------


class SarvamStt(SttAdapter):
	"""Sarvam Saaras V3. Check the parameters below against Sarvam's current documentation."""

	name = "sarvam-saaras-v3"
	description = "Sarvam Saaras V3, HTTP API"
	URL = "https://api.sarvam.ai/speech-to-text"
	MODEL = "saaras:v3"
	MODE = "codemix"  # Roman Hinglish: Hindi in Latin letters, English words as they are
	LANGUAGE = "unknown"

	def transcribe(self, wav):
		body, content_type = _multipart(
			{"model": self.MODEL, "mode": self.MODE, "language_code": self.LANGUAGE},
			"file",
			"audio.wav",
			wav,
			"audio/wav",
		)
		payload, first = _checked(self.URL, keys.SARVAM_KEY, "api-subscription-key", body, content_type)
		try:
			return SttResult(str(json.loads(payload)["transcript"]), first)
		except (ValueError, KeyError, TypeError):
			raise ProviderError("Sarvam speech to text answered with no transcript.") from None


class DeepgramStt(SttAdapter):
	"""Deepgram Nova-3 with language=multi and the real estate keyterms."""

	name = "deepgram-nova-3"
	description = "Deepgram Nova-3 (language=multi, keyterms), HTTP API"
	URL = "https://api.deepgram.com/v1/listen"

	def transcribe(self, wav):
		query = [("model", "nova-3"), ("language", "multi"), ("smart_format", "false")]
		query += [("keyterm", term) for term in KEYTERMS]
		payload, first = _checked(
			f"{self.URL}?{urllib.parse.urlencode(query)}",
			keys.DEEPGRAM_KEY,
			"Authorization",
			wav,
			"audio/wav",
			prefix="Token ",
		)
		try:
			return SttResult(
				str(json.loads(payload)["results"]["channels"][0]["alternatives"][0]["transcript"]), first
			)
		except (ValueError, KeyError, IndexError, TypeError):
			raise ProviderError("Deepgram answered with no transcript.") from None


class SarvamTts(TtsAdapter):
	"""Sarvam Bulbul V3. Check the parameters below against Sarvam's current documentation."""

	name = "sarvam-bulbul-v3"
	description = "Sarvam Bulbul V3, HTTP API (no streaming: first audio is the complete answer)"
	URL = "https://api.sarvam.ai/text-to-speech"
	MODEL = "bulbul:v3"
	SPEAKER = os.environ.get("SELLOS_BAKEOFF_SARVAM_SPEAKER", "shubh")
	LANGUAGE = "hi-IN"

	def synthesize(self, text):
		body = json.dumps(
			{
				"text": text,
				"target_language_code": self.LANGUAGE,
				"model": self.MODEL,
				"speaker": self.SPEAKER,
				"speech_sample_rate": audio.PHONE_RATE,
			}
		).encode()
		payload, first = _checked(self.URL, keys.SARVAM_KEY, "api-subscription-key", body, "application/json")
		try:
			wav = base64.b64decode(json.loads(payload)["audios"][0])
		except (ValueError, KeyError, IndexError, TypeError):
			raise ProviderError("Sarvam text to speech answered with no audio.") from None
		return TtsResult(audio.to_phone_wav(wav), first)


class ElevenLabsTts(TtsAdapter):
	"""ElevenLabs, streaming endpoint, raw 8 kHz PCM: first audio is the first chunk."""

	name = "elevenlabs"
	description = "ElevenLabs multilingual, streaming HTTP, pcm_8000"
	VOICE = os.environ.get("SELLOS_BAKEOFF_ELEVENLABS_VOICE", "21m00Tcm4TlvDq8ikWAM")
	MODEL = "eleven_multilingual_v2"

	def synthesize(self, text):
		url = f"https://api.elevenlabs.io/v1/text-to-speech/{self.VOICE}/stream?output_format=pcm_8000"
		body = json.dumps({"text": text, "model_id": self.MODEL}).encode()
		payload, first = _checked(url, keys.ELEVENLABS_KEY, "xi-api-key", body, "application/json", True)
		return TtsResult(audio.pcm_to_wav(payload), first)


def live_stt_adapters():
	return [SarvamStt(), DeepgramStt()]


def live_tts_adapters():
	return [SarvamTts(), ElevenLabsTts()]
