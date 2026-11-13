"""The provider keys for the bake-off, from one place (SOS-N21A).

A key comes only from the macOS login Keychain, from one of three items, stored once with

    security add-generic-password -a "$USER" -s <name> -w

It is built like sellos.provisioning.credentials.get_provisioner_password(). A key goes only into the
request to its own provider. It is never logged or printed, never written to a file, and never in an
exception message, a result or a frame that raises (docs/DEV_STRATEGY.md row 29): the functions that
hold a key return an error message and the caller raises it.
"""

import shutil
import subprocess
import sys

SARVAM_KEY = "sellos_sarvam_key"
DEEPGRAM_KEY = "sellos_deepgram_key"
ELEVENLABS_KEY = "sellos_elevenlabs_key"
SECRET_NAMES = (SARVAM_KEY, DEEPGRAM_KEY, ELEVENLABS_KEY)


class KeyMissing(RuntimeError):
	"""A provider key could not be found. The message never holds a secret."""


def store_command(name):
	return f'security add-generic-password -a "$USER" -s {name} -w'


def _read_keychain(name):
	"""(value, failure). The value is None when the item cannot be read; the failure never holds it.

	Tests replace this function: the Keychain is never read in a test.
	"""
	if sys.platform != "darwin":
		return None, "the Keychain is only read on macOS"
	security = shutil.which("security")
	if not security:
		return None, "the macOS security command was not found"
	try:
		result = subprocess.run(
			[security, "find-generic-password", "-s", name, "-w"],
			stdin=subprocess.DEVNULL,
			capture_output=True,
			text=True,
			timeout=30,
			check=False,
		)
	except (OSError, subprocess.SubprocessError):
		# The exception may carry the command's output. Drop it and say only what failed.
		return None, "the security command could not be run"
	value = result.stdout.rstrip("\n")
	if result.returncode == 0 and value:
		return value, None
	return None, f"the security command exited {result.returncode}"


def get_secret(name):
	"""The key stored in the Keychain item `name`. Only the three bake-off names are accepted.

	Raises ValueError for any other name and KeyMissing, with no value in it, when the item is missing.
	"""
	if name not in SECRET_NAMES:
		# The name is not echoed: a caller could have passed a value by mistake.
		raise ValueError(f"get_secret accepts only these names: {', '.join(SECRET_NAMES)}.")
	value, failure = _read_keychain(name)
	if value:
		return value
	raise KeyMissing(
		f"The Keychain item {name} could not be read ({failure}). Store it once with: {store_command(name)}"
	)


def check_keys_present():
	"""Read all three items once, keep none, and return the names that are missing."""
	missing = []
	for name in SECRET_NAMES:
		try:
			get_secret(name)
		except KeyMissing:
			missing.append(name)
	return missing
