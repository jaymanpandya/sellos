"""8 kHz mono audio, as a phone line carries it (SOS-N21A). Standard library only."""

import array
import io
import sys
import wave

PHONE_RATE = 8000


class AudioError(ValueError):
	"""A recording that cannot be read or converted."""


def _samples(frames, width):
	"""Signed 16 bit samples from PCM frames of 1, 2, 3 or 4 bytes."""
	if width == 2:
		data = array.array("h")
		data.frombytes(frames)
		if sys.byteorder == "big":
			data.byteswap()
		return data
	if width == 1:
		return array.array("h", ((b - 128) << 8 for b in frames))
	if width == 3:
		return array.array(
			"h",
			(int.from_bytes(frames[i + 1 : i + 3], "little", signed=True) for i in range(0, len(frames), 3)),
		)
	if width == 4:
		return array.array(
			"h",
			(int.from_bytes(frames[i + 2 : i + 4], "little", signed=True) for i in range(0, len(frames), 4)),
		)
	raise AudioError(f"Sample width {width} is not supported.")


def read_wav(path_or_bytes):
	"""(samples, rate): signed 16 bit samples, channels averaged to one, and the sample rate."""
	source = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, bytes) else str(path_or_bytes)
	try:
		with wave.open(source, "rb") as reader:
			channels = reader.getnchannels()
			width = reader.getsampwidth()
			rate = reader.getframerate()
			frames = reader.readframes(reader.getnframes())
	except (wave.Error, EOFError, OSError) as error:
		raise AudioError(f"Cannot read the recording as a WAV file: {error}") from None
	data = _samples(frames, width)
	if channels > 1:
		data = array.array(
			"h",
			(sum(data[i : i + channels]) // channels for i in range(0, len(data) - channels + 1, channels)),
		)
	return data, rate


def resample(data, rate, target=PHONE_RATE):
	"""Samples at `target`: a box average when going down (a crude low pass), linear steps when going up."""
	if rate == target or not data:
		return array.array("h", data)
	ratio = rate / target
	count = int(len(data) / ratio)
	out = array.array("h")
	for n in range(count):
		start = n * ratio
		if ratio > 1:
			first = int(start)
			last = max(first + 1, min(len(data), int(start + ratio)))
			chunk = data[first:last]
			out.append(sum(chunk) // len(chunk))
		else:
			first = int(start)
			nxt = min(first + 1, len(data) - 1)
			fraction = start - first
			out.append(int(data[first] * (1 - fraction) + data[nxt] * fraction))
	return out


def wav_bytes(samples, rate=PHONE_RATE):
	"""A mono 16 bit WAV file."""
	buffer = io.BytesIO()
	data = array.array("h", samples)
	if sys.byteorder == "big":
		data.byteswap()
	with wave.open(buffer, "wb") as writer:
		writer.setnchannels(1)
		writer.setsampwidth(2)
		writer.setframerate(rate)
		writer.writeframes(data.tobytes())
	return buffer.getvalue()


def to_phone_wav(path_or_bytes):
	"""A recording as 8 kHz mono WAV bytes. A recording that is not 8 kHz is converted first."""
	data, rate = read_wav(path_or_bytes)
	return wav_bytes(resample(data, rate), PHONE_RATE)


def pcm_to_wav(pcm_bytes, rate=PHONE_RATE):
	"""Raw little endian 16 bit mono PCM as a WAV file."""
	data = array.array("h")
	data.frombytes(pcm_bytes[: len(pcm_bytes) // 2 * 2])
	if sys.byteorder == "big":
		data.byteswap()
	return wav_bytes(data, rate)


def wav_info(wav):
	"""(rate, channels, seconds) of WAV bytes."""
	with wave.open(io.BytesIO(wav), "rb") as reader:
		return reader.getframerate(), reader.getnchannels(), reader.getnframes() / reader.getframerate()
