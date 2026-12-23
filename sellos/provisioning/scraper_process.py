"""Runs the headless browser worker as a child process of the scraper interpreter (SOS-P6-08).

Only sellos/provisioning may run commands (docs/GUARDS.md, guard 2). The interpreter and the browsers folder come
from the site settings `scraper_python` and `scraper_browsers_path`, or the environment variables
SELLOS_SCRAPER_PYTHON and SELLOS_SCRAPER_BROWSERS, never from a path in code. A missing interpreter or browser is a
problem to report; it never falls back to the bench's Python.
"""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import frappe
from frappe import _

from sellos.scraper.fetch import Fetcher, FetchError, Page

WORKER = Path(__file__).resolve().parents[1] / "scraper" / "browser_worker.py"
READ_TIMEOUT = 90


def configured() -> tuple[str, str]:
	python = frappe.conf.get("scraper_python") or os.environ.get("SELLOS_SCRAPER_PYTHON") or ""
	browsers = frappe.conf.get("scraper_browsers_path") or os.environ.get("SELLOS_SCRAPER_BROWSERS") or ""
	return os.path.expanduser(python), os.path.expanduser(browsers)


NOT_SET_UP = "Live scraping is not set up on this server yet. Ask your platform administrator."


def runtime_problem(python=None, browsers=None) -> str | None:
	"""Why the scraper cannot run here, in plain words, or None. Never names a fallback."""
	cfg_python, cfg_browsers = configured()
	python, browsers = python or cfg_python, browsers or cfg_browsers
	if not python:
		return _(NOT_SET_UP)
	if not (os.path.isfile(python) and os.access(python, os.X_OK)):
		return "The scraper interpreter was not found or cannot be run."
	# Compare the paths as written, not their targets: every venv's python points at the same base interpreter.
	where = os.path.abspath(python)
	if where == os.path.abspath(sys.executable) or where.startswith(os.path.abspath(sys.prefix) + os.sep):
		return "The scraper interpreter must not be the bench's Python."
	if not browsers:
		return _(NOT_SET_UP)
	if not (os.path.isdir(browsers) and any(p.name.startswith("chromium") for p in Path(browsers).iterdir())):
		return "The scraper browsers folder has no browser in it."
	return None


class ProcessFetcher(Fetcher):
	"""One headless browser session in a child process. Under the test runner it loads local saved pages only."""

	def __init__(self, proxy_url=None, python=None, browsers=None):
		cfg_python, cfg_browsers = configured()
		self.python, self.browsers = python or cfg_python, browsers or cfg_browsers
		self.proxy = proxy_url or None
		self.proc = None

	def _start(self):
		problem = runtime_problem(self.python, self.browsers)
		if problem:
			raise FetchError(problem)
		env = {
			"PATH": os.environ.get("PATH", ""),
			"PLAYWRIGHT_BROWSERS_PATH": self.browsers,
			"HOME": os.environ.get("HOME", ""),
		}
		self.proc = (
			subprocess.Popen(  # a fixed worker script: no shell, nothing from a request in the command
				[self.python, "-I", str(WORKER)],
				stdin=subprocess.PIPE,
				stdout=subprocess.PIPE,
				stderr=subprocess.DEVNULL,
				text=True,
				env=env,
			)
		)
		self.proc.stdin.write(json.dumps({"proxy": self.proxy}) + "\n")
		self.proc.stdin.flush()
		if not self._read().get("ready"):
			raise FetchError("The browser did not start.")

	def _read(self) -> dict:
		box = {}

		def reader():
			box["line"] = self.proc.stdout.readline()

		thread = threading.Thread(target=reader, daemon=True)
		thread.start()
		thread.join(READ_TIMEOUT)
		if thread.is_alive() or not box.get("line"):
			self.close()
			raise FetchError("The browser stopped answering.")
		return json.loads(box["line"])

	def fetch(self, url) -> Page:
		if frappe.flags.in_test and not str(url).startswith("file://"):
			raise FetchError("Tests never load a live page.")
		if self.proc is None:
			self._start()
		self.proc.stdin.write(json.dumps({"url": url}) + "\n")
		self.proc.stdin.flush()
		answer = self._read()
		if "error" in answer:
			raise FetchError("The page did not load.")
		return Page(answer["status"], answer["html"], answer.get("url", url))

	def close(self):
		proc, self.proc = self.proc, None
		if not proc:
			return
		try:
			proc.stdin.write(json.dumps({"quit": True}) + "\n")
			proc.stdin.flush()
			proc.wait(timeout=10)
		except Exception:
			proc.kill()
