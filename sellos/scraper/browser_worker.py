"""The headless browser worker (SOS-P6-08). It runs as a child process of the scraper interpreter
(`scraper_python`, see docs/SCRAPER_RUNTIME.md), never in the bench's Python, and imports only Playwright and the
standard library. Protocol, one JSON object a line: the first line on stdin is the setup
({"proxy": url or null}); then {"url": ...} gets {"status": n, "html": ..., "url": final} and {"quit": true} ends.
It loads public pages only. It never fills a form, never signs in and never solves a captcha."""

import json
import sys


def main():
	from playwright.sync_api import sync_playwright

	setup = json.loads(sys.stdin.readline() or "{}")
	with sync_playwright() as pw:
		launch = {"headless": True}
		if setup.get("proxy"):
			launch["proxy"] = {"server": setup["proxy"]}
		browser = pw.chromium.launch(**launch)
		page = browser.new_page()
		print(json.dumps({"ready": True}), flush=True)
		for line in sys.stdin:
			request = json.loads(line)
			if request.get("quit"):
				break
			try:
				response = page.goto(request["url"], wait_until="domcontentloaded", timeout=30000)
				status = response.status if response else 200
				answer = {"status": status, "html": page.content(), "url": page.url}
			except Exception as exc:  # a timeout or a refused connection: tell the parent in a few words
				answer = {"error": type(exc).__name__}
			print(json.dumps(answer), flush=True)
		browser.close()


if __name__ == "__main__":
	main()
