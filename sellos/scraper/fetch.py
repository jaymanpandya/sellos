"""What a page load returns, and the fetcher interface the runner uses (SOS-P6-08)."""

from dataclasses import dataclass


class FetchError(Exception):
	"""The browser could not load the page (not a 429 or 403: those are a Page with that status)."""


@dataclass
class Page:
	status: int
	html: str
	url: str = ""


class Fetcher:
	"""fetch(url) -> Page. The real one is sellos.provisioning.scraper_process.ProcessFetcher; tests pass saved pages."""

	def fetch(self, url) -> Page:  # pragma: no cover - interface
		raise NotImplementedError

	def close(self):
		pass

	def __enter__(self):
		return self

	def __exit__(self, *exc):
		self.close()
