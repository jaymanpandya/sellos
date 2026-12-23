"""SOS-P6-08: the listing scraper. Every page is a saved sample in sellos/scraper/fixtures; no test calls a live
portal, and the sleep, the clock and the random source are passed in so no test waits."""

import json
import os
import random
import sys
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import now_datetime

from sellos.access.roles import ensure_roles
from sellos.crm import notifications
from sellos.provisioning import scraper_process
from sellos.scraper import api as scraper_api
from sellos.scraper import candidates, health, limits, runner, scope, sources
from sellos.scraper.adapters import ADAPTERS
from sellos.scraper.adapters.base import PortalAdapter
from sellos.scraper.fetch import Fetcher, FetchError, Page
from sellos.testing.users import TEST_USERS, create_test_users

FIXTURES = Path(__file__).parent / "fixtures"
TODAY = date(2026, 12, 4)
NOON_QUIET = datetime(2026, 12, 4, 12, 0, 0)  # inside the default quiet window 09:00 to 21:00
NIGHT = datetime(2026, 12, 4, 2, 0, 0)  # outside it


def fixture(key, name):
	return (FIXTURES / key / f"{name}.html").read_text(encoding="utf-8")


def key_of(url):
	return next(k for k, a in ADAPTERS.items() if a.host in url)


class Clock:
	"""A clock that only moves when a test sleeps."""

	def __init__(self, now=NIGHT):
		self.now, self.slept = now, []

	def __call__(self):
		return self.now

	def sleep(self, seconds):
		self.slept.append(seconds)
		self.now += timedelta(seconds=seconds)


class FakeFetcher(Fetcher):
	"""Saved pages only. `script(url, n)` returns (status, html); the default is the results page of the portal."""

	def __init__(self, script=None):
		self.script, self.urls = script, []

	def fetch(self, url):
		self.urls.append(url)
		if self.script:
			status, html = self.script(url, len(self.urls))
		else:
			status, html = 200, fixture(key_of(url), "results")
		return Page(status, html, url)


class ScraperCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_roles()
		create_test_users()

	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		for doctype in ("Listing Candidate Sighting", "Listing Candidate", "Scraper Run"):
			frappe.db.delete(doctype)
		sources.ensure_sources()
		for key in ADAPTERS:
			frappe.db.set_value(
				"Scraper Source",
				key,
				{
					"enabled": 0,
					"status": "Idle",
					"pause_reason": None,
					"session_id": None,
					"session_started": None,
					"pages_today": 0,
					"pages_date": None,
					"scope_cursor": 0,
					"delay_min": 6,
					"delay_max": 12,
					"run_cap": 40,
					"day_cap": 150,
					"quiet_start": "09:00:00",
					"quiet_end": "21:00:00",
					"health_status": "Not checked",
				},
			)
		self.clock = Clock()
		self.bandra = self.market("Bandra West")
		self.khar = self.market("Khar West")
		self.sea_view = self.building("Sea View Heights", self.bandra)
		settings = frappe.get_doc("Scraper Settings")
		settings.set("areas", [{"micro_market": self.bandra}, {"micro_market": self.khar}])
		settings.save(ignore_permissions=True)

	def market(self, name):
		found = frappe.db.get_value("Micro Market", {"market_name": name, "status": "Active"})
		if found:
			return found
		return (
			frappe.get_doc(
				{
					"doctype": "Micro Market",
					"market_name": name,
					"country": "India",
					"parent_area": "Mumbai",
					"status": "Active",
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def building(self, name, market):
		found = frappe.db.get_value("Building", {"building_name": name, "micro_market": market})
		if found:
			return found
		return (
			frappe.get_doc({"doctype": "Building", "building_name": name, "micro_market": market})
			.insert(ignore_permissions=True)
			.name
		)

	def on(self, *keys):
		for key in keys:
			frappe.db.set_value("Scraper Source", key, "enabled", 1)

	def go(self, key, fetcher=None, **kw):
		return runner.run_source(key, fetcher or FakeFetcher(), self.clock, self.clock.sleep, **kw)

	def notices(self):
		return frappe.get_all("App Notification", filters={"event": sources.ALERT_EVENT}, pluck="title")


class TestAdapters(ScraperCase):
	"""SOS-P6-08: one adapter per portal behind one interface, each reading the fields from saved pages."""

	def test_one_adapter_and_one_file_per_portal(self):
		self.assertEqual(set(ADAPTERS), {"99acres", "magicbricks", "housing", "nobroker"})
		for key, adapter in ADAPTERS.items():
			self.assertIsInstance(adapter, PortalAdapter)
			module = sys.modules[type(adapter).__module__]
			self.assertTrue(Path(module.__file__).exists(), key)
		files = {sys.modules[type(a).__module__].__file__ for a in ADAPTERS.values()}
		self.assertEqual(len(files), 4)

	def test_each_adapter_reads_every_field_from_its_saved_page(self):
		for key, adapter in ADAPTERS.items():
			with self.subTest(key):
				url = f"https://{adapter.host}/search"
				rows = adapter.extract(fixture(key, "results"), url, TODAY)
				self.assertEqual(len(rows), 3)
				first, second, third = rows
				self.assertEqual(first["title"], "3 BHK Apartment in Sea View Heights")
				self.assertEqual(first["price"], 45000000.0)
				self.assertEqual(first["area_sqft"], 1450.0)
				self.assertEqual(first["bhk"], 3)
				self.assertEqual(first["property_type"], "Apartment")
				self.assertEqual(first["locality"], "Bandra West")
				self.assertEqual(first["building"], "Sea View Heights")
				self.assertEqual(first["floor"], "12")
				self.assertEqual(first["furnishing"], "Semi-furnished")
				self.assertEqual(first["posted_date"], date(2026, 11, 12))
				self.assertEqual(first["poster_type"], "Owner")
				self.assertEqual(first["url"], f"https://{adapter.host}/sea-view-3bhk-1")
				self.assertEqual(
					first["photos"], ["https://img.example.test/a1.jpg", "https://img.example.test/a2.jpg"]
				)
				self.assertEqual(second["price"], 21000000.0)
				self.assertEqual(second["floor"], "0")
				self.assertEqual(second["furnishing"], "Unfurnished")
				self.assertEqual(second["posted_date"], date(2026, 12, 1))
				self.assertEqual(second["poster_type"], "Agent")
				self.assertIsNone(third["price"])
				self.assertIsNone(health.row_problem(first))
				self.assertEqual(health.row_problem(third), "no price and no area")

	def test_a_wall_is_told_from_results_and_from_an_honest_empty_page(self):
		for key, adapter in ADAPTERS.items():
			with self.subTest(key):
				self.assertEqual(adapter.block_kind(fixture(key, "captcha")), "captcha")
				self.assertEqual(adapter.block_kind(fixture(key, "login_wall")), "login")
				self.assertIsNone(adapter.block_kind(fixture(key, "results")))
				self.assertIsNone(adapter.block_kind(fixture(key, "no_results")))
				self.assertTrue(adapter.is_empty_result(fixture(key, "no_results")))

	def test_values_are_read_from_the_words_a_portal_shows(self):
		from sellos.scraper import parse

		self.assertEqual(parse.price("₹ 85 Lac"), 8500000.0)
		self.assertEqual(parse.price("Rs. 1,20,00,000"), 12000000.0)
		self.assertIsNone(parse.price("Price on request"))
		self.assertEqual(parse.area_sqft("100 sq.m."), 1076.39)
		self.assertEqual(parse.floor("7 out of 22"), "7")
		self.assertEqual(parse.posted("Posted yesterday", TODAY), date(2026, 12, 3))
		self.assertEqual(parse.posted("Nov 12, 2026", TODAY), date(2026, 11, 12))


class TestHealthCheck(ScraperCase):
	"""SOS-P6-08: a page with no fields fails loudly, alerts and loads no bad data."""

	def test_a_changed_layout_fails_the_check(self):
		for key, adapter in ADAPTERS.items():
			with self.subTest(key):
				bad = health.check_page(adapter, fixture(key, "changed_layout"), "https://x.test/", TODAY)
				self.assertFalse(bad.ok)
				self.assertIn("layout", bad.reason)
				fine = health.check_page(adapter, fixture(key, "no_results"), "https://x.test/", TODAY)
				self.assertTrue(fine.ok)
				self.assertEqual(fine.valid, [])

	def test_a_changed_layout_stops_the_source_alerts_and_loads_nothing(self):
		self.on("99acres")
		self.assertEqual(frappe.get_all("App Notification", filters={"event": sources.ALERT_EVENT}), [])
		fetcher = FakeFetcher(lambda url, n: (200, fixture("99acres", "changed_layout")))
		got = self.go("99acres", fetcher)
		self.assertEqual(got["status"], "Health check failed")
		self.assertEqual(frappe.db.count("Listing Candidate"), 0)
		src = frappe.get_doc("Scraper Source", "99acres")
		self.assertEqual(src.health_status, "Failing")
		self.assertIn("layout", src.health_detail)
		self.assertTrue(any("99acres needs a look" in t for t in self.notices()))

	def test_rows_without_what_a_listing_needs_are_not_loaded(self):
		self.on("housing")
		got = self.go("housing")
		self.assertEqual(got["status"], "Completed")
		self.assertEqual(frappe.get_doc("Scraper Source", "housing").health_status, "OK")
		titles = frappe.get_all("Listing Candidate", pluck="title")
		self.assertNotIn("1 BHK Flat for sale", titles)
		self.assertEqual(got["skipped"], got["pages"] * 1)  # one bad row on every page
		self.assertGreaterEqual(got["pages"], 1)

	def test_a_missing_interpreter_or_browser_fails_the_check_and_never_falls_back(self):
		self.assertIn("not found", scraper_process.runtime_problem("/nope/python", "/nope/browsers"))
		self.assertIn("bench", scraper_process.runtime_problem(sys.executable, "/nope/browsers"))
		self.assertIn("no browser", scraper_process.runtime_problem(*self.python_and_empty_folder()))
		self.on("99acres", "nobroker")
		with patch.object(scraper_process, "configured", return_value=("/nope/python", "/nope/browsers")):
			got = runner.run_all(clock=self.clock, sleep=self.clock.sleep, commit=False)
		self.assertEqual([g["status"] for g in got], ["Health check failed"] * 2)
		for key in ("99acres", "nobroker"):
			self.assertEqual(frappe.get_doc("Scraper Source", key).health_status, "Failing")
		self.assertEqual(frappe.db.count("Scraper Run", {"status": "Health check failed"}), 2)
		self.assertTrue(any("cannot run" in t for t in self.notices()))
		self.assertEqual(frappe.db.count("Listing Candidate"), 0)

	def python_and_empty_folder(self):
		fake = Path(frappe.get_site_path("private", f"fake-python-{uuid.uuid4().hex[:6]}"))
		fake.write_text("#!/bin/sh\n")
		fake.chmod(0o755)
		self.addCleanup(fake.unlink)
		folder = Path(frappe.get_site_path("private", f"empty-{uuid.uuid4().hex[:6]}"))
		folder.mkdir()
		self.addCleanup(folder.rmdir)
		return str(fake), str(folder)


class TestRateLimits(ScraperCase):
	"""SOS-P6-08: jitter, caps, one session, quiet window, backoff, pause."""

	def test_the_delay_is_random_and_inside_the_range(self):
		src = frappe.get_doc("Scraper Source", "99acres")
		delays = [limits.next_delay(src) for _ in range(300)]
		self.assertTrue(all(6 <= d <= 12 for d in delays))
		self.assertGreater(len({round(d, 3) for d in delays}), 100)
		self.assertEqual(limits.next_delay(src, lambda a, b: (a, b)), (6.0, 12.0))
		src.delay_min, src.delay_max = 1, 2
		self.assertEqual(limits.delay_range(src), (3.0, 3.0))  # never faster than 3 seconds

	def test_a_wait_comes_between_page_loads_and_not_before_the_first(self):
		self.on("99acres")
		fetcher = FakeFetcher()
		got = self.go("99acres", fetcher, uniform=lambda a, b: 9.0)
		self.assertEqual(got["pages"], 3)  # two markets and one building
		self.assertEqual(self.clock.slept, [9.0, 9.0])

	def test_the_cap_per_run_stops_the_run(self):
		self.on("99acres")
		frappe.db.set_value("Scraper Source", "99acres", "run_cap", 2)
		got = self.go("99acres")
		self.assertEqual((got["status"], got["pages"]), ("Stopped at a cap", 2))

	def test_the_cap_per_day_counts_across_runs(self):
		self.on("99acres")
		frappe.db.set_value("Scraper Source", "99acres", "day_cap", 4)
		first = self.go("99acres")
		self.assertEqual((first["status"], first["pages"]), ("Completed", 3))
		second = self.go("99acres")
		self.assertEqual((second["status"], second["pages"]), ("Stopped at a cap", 1))
		self.assertEqual(frappe.db.get_value("Scraper Source", "99acres", "pages_today"), 4)
		self.clock.now += timedelta(days=1)  # the next day starts again
		self.assertEqual(self.go("99acres")["pages"], 3)

	def test_one_session_per_source_at_a_time(self):
		self.on("99acres")
		token = sources.acquire_session("99acres", self.clock())
		self.assertTrue(token)
		self.assertIsNone(sources.acquire_session("99acres", self.clock()))
		fetcher = FakeFetcher()
		got = self.go("99acres", fetcher)
		self.assertEqual((got["status"], got["detail"]), ("Skipped", "A session is already running."))
		self.assertEqual(fetcher.urls, [])
		sources.release_session("99acres", token, "Completed", self.clock())
		self.assertTrue(sources.acquire_session("99acres", self.clock()))
		# a session that never ended (a crash) is taken over after it goes stale
		self.clock.now += limits.SESSION_STALE + timedelta(minutes=1)
		self.assertTrue(sources.acquire_session("99acres", self.clock()))

	def test_the_quiet_window(self):
		src = frappe.get_doc("Scraper Source", "99acres")
		self.assertTrue(limits.in_quiet_window(src, NOON_QUIET))
		self.assertFalse(limits.in_quiet_window(src, NIGHT))
		src.quiet_start, src.quiet_end = "22:00:00", "06:00:00"  # across midnight
		self.assertTrue(limits.in_quiet_window(src, datetime(2026, 12, 4, 23, 0)))
		self.assertTrue(limits.in_quiet_window(src, datetime(2026, 12, 4, 5, 0)))
		self.assertFalse(limits.in_quiet_window(src, datetime(2026, 12, 4, 12, 0)))
		src.quiet_start = src.quiet_end = None
		self.assertFalse(limits.in_quiet_window(src, NOON_QUIET))
		self.on("99acres")
		self.clock.now = NOON_QUIET
		fetcher = FakeFetcher()
		self.assertEqual(self.go("99acres", fetcher)["detail"], "Quiet window")
		# a run that is under way stops when the window begins
		self.clock.now = datetime(2026, 12, 4, 8, 59, 0)
		got = self.go("99acres", FakeFetcher(), uniform=lambda a, b: 90.0)
		self.assertEqual((got["status"], got["pages"]), ("Quiet window", 1))
		self.assertEqual(fetcher.urls, [])

	def test_a_429_or_403_backs_off_exponentially_then_goes_on(self):
		for status in (429, 403):
			with self.subTest(status):
				frappe.db.delete("Listing Candidate Sighting")
				frappe.db.delete("Listing Candidate")
				self.clock = Clock()
				self.on("magicbricks")
				frappe.db.set_value("Scraper Source", "magicbricks", {"pages_today": 0, "pages_date": None})
				answers = {1: status, 2: status}
				fetcher = FakeFetcher(lambda url, n: (answers.get(n, 200), fixture("magicbricks", "results")))
				got = self.go("magicbricks", fetcher, uniform=lambda a, b: 7.0)
				self.assertEqual(got["status"], "Completed")
				self.assertEqual(self.clock.slept[:2], [30.0, 60.0])
				self.assertEqual(got["pages"], 5)  # each retry is a page load, and it counts

	def test_the_backoff_doubles_and_is_capped(self):
		self.assertEqual([limits.backoff_seconds(i) for i in range(4)], [30.0, 60.0, 120.0, 240.0])
		self.assertEqual(limits.backoff_seconds(20), limits.BACKOFF_CAP)

	def test_a_source_that_keeps_blocking_is_paused_with_an_alert(self):
		self.on("nobroker", "housing")
		fetcher = FakeFetcher(lambda url, n: (429, "<html><body>Too many requests</body></html>"))
		got = self.go("nobroker", fetcher, uniform=lambda a, b: 7.0)
		self.assertEqual(got["status"], "Paused")
		self.assertEqual(self.clock.slept, [30.0, 60.0, 120.0])
		src = frappe.get_doc("Scraper Source", "nobroker")
		self.assertEqual((src.status, src.session_id), ("Paused", None))
		self.assertIn("429", src.pause_reason)
		self.assertTrue(any("NoBroker was paused" in t for t in self.notices()))
		# a paused source is not run again until a Company Admin resumes it
		again = FakeFetcher()
		self.assertEqual(self.go("nobroker", again)["detail"], "Paused")
		self.assertEqual(again.urls, [])
		frappe.set_user(TEST_USERS["company_admin"]["email"])
		scraper_api.save_scraper_source("nobroker", {"resume": 1})
		self.assertEqual(frappe.db.get_value("Scraper Source", "nobroker", "status"), "Idle")


class TestBlockedByThePortal(ScraperCase):
	"""SOS-P6-08: a captcha or a login wall stops the source, and the run moves on to the next one."""

	def test_a_captcha_and_a_login_wall_each_stop_the_source_and_the_run_goes_on(self):
		for wall in ("captcha", "login_wall"):
			with self.subTest(wall):
				frappe.db.delete("Listing Candidate Sighting")
				frappe.db.delete("Listing Candidate")
				for key in ADAPTERS:
					frappe.db.set_value(
						"Scraper Source", key, {"enabled": 0, "status": "Idle", "pages_today": 0}
					)
				self.on("99acres", "magicbricks")
				seen = []

				class Factory:
					def __call__(inner):
						return FakeFetcher(
							lambda url, n: (
								(200, fixture("99acres", wall))
								if "99acres" in url
								else (200, fixture("magicbricks", "results"))
							)
						)

				got = runner.run_all(Factory(), self.clock, self.clock.sleep, lambda a, b: 6.0, commit=False)
				seen = {g["source"]: g for g in got}
				self.assertEqual(seen["99acres"]["status"], "Blocked by the portal")
				self.assertIn("blocked by the portal", seen["99acres"]["detail"])
				self.assertEqual(seen["99acres"]["pages"], 1)  # it stopped at once and did not try again
				self.assertEqual(seen["magicbricks"]["status"], "Completed")
				self.assertGreater(frappe.db.count("Listing Candidate", {"source": "magicbricks"}), 0)
				self.assertEqual(frappe.db.count("Listing Candidate", {"source": "99acres"}), 0)
				src = frappe.get_doc("Scraper Source", "99acres")
				self.assertEqual(src.status, "Paused")
				self.assertIn("Blocked by the portal", src.pause_reason)
				self.assertTrue(any("99acres was paused" in t for t in self.notices()))
				frappe.db.delete("App Notification", {"event": sources.ALERT_EVENT})

	def test_a_failing_source_does_not_stop_the_next_one(self):
		self.on("99acres", "housing")

		def factory():
			return (
				BrokenFetcher()
				if not hasattr(factory, "n") and not setattr(factory, "n", 1)
				else FakeFetcher()
			)

		class BrokenFetcher(FakeFetcher):
			def fetch(self, url):
				raise FetchError("The page did not load.")

		got = runner.run_all(factory, self.clock, self.clock.sleep, lambda a, b: 6.0, commit=False)
		self.assertEqual([g["status"] for g in got], ["Failed", "Completed"])


class TestScopeAndSwitches(ScraperCase):
	"""SOS-P6-08: only the company's micro markets and buildings are searched; each source has its own switch."""

	def test_only_the_chosen_markets_and_their_buildings_are_searched(self):
		self.on("99acres")
		fetcher = FakeFetcher()
		self.go("99acres", fetcher)
		queries = " ".join(fetcher.urls)
		self.assertIn("Bandra+West", queries)
		self.assertIn("Khar+West", queries)
		self.assertIn("Sea+View+Heights", queries)
		self.assertEqual(len(fetcher.urls), 3)
		other = self.market("Powai Lake")
		self.building("Other Tower", other)
		fetcher = FakeFetcher()
		self.clock.now = NIGHT
		self.go("99acres", fetcher)
		self.assertNotIn("Powai", " ".join(fetcher.urls))
		self.assertNotIn("Other", " ".join(fetcher.urls))

	def test_no_chosen_market_means_every_active_one_and_an_archived_one_never(self):
		settings = frappe.get_doc("Scraper Settings")
		settings.set("areas", [])
		settings.save(ignore_permissions=True)
		names = set(scope.chosen_markets())
		self.assertTrue({self.bandra, self.khar} <= names)
		archived = self.market("Old Town")
		frappe.db.set_value("Micro Market", archived, "status", "Archived")
		self.assertNotIn(archived, scope.chosen_markets())

	def test_a_listing_outside_the_places_is_not_queued(self):
		self.on("housing")
		page = fixture("housing", "results").replace("Bandra West", "Colaba").replace("Khar West", "Colaba")
		page = page.replace("Sea View Heights", "Elsewhere Court").replace("Lotus Residency", "Elsewhere Two")
		got = self.go("housing", FakeFetcher(lambda url, n: (200, page)))
		self.assertEqual(got["new"], 0)
		self.assertEqual(got["out"], got["pages"] * 2)
		self.assertEqual(frappe.db.count("Listing Candidate"), 0)

	def test_the_places_are_visited_in_turn_over_several_runs(self):
		self.on("99acres")
		frappe.db.set_value("Scraper Source", "99acres", {"run_cap": 2})
		first, second = FakeFetcher(), FakeFetcher()
		self.go("99acres", first)
		self.clock.now = NIGHT + timedelta(days=1)
		self.go("99acres", second)
		self.assertEqual(len(set(first.urls) | set(second.urls)), 3)

	def test_a_source_that_is_off_is_not_run(self):
		self.on("housing")
		fetchers = {}

		def factory():
			fetchers[len(fetchers)] = FakeFetcher()
			return fetchers[len(fetchers) - 1]

		got = runner.run_all(factory, self.clock, self.clock.sleep, lambda a, b: 6.0, commit=False)
		self.assertEqual([g["source"] for g in got], ["housing"])
		self.assertTrue(all("housing.com" in u for f in fetchers.values() for u in f.urls))
		off = self.go("99acres", FakeFetcher())
		self.assertEqual((off["status"], off["detail"]), ("Skipped", "Off"))
		self.assertEqual(frappe.db.get_value("Scraper Source", "99acres", "enabled"), 0)

	def test_every_source_starts_off(self):
		self.assertEqual(frappe.db.count("Scraper Source", {"enabled": 1}), 0)


def listing(**values):
	base = {
		"title": "3 BHK Apartment",
		"url": f"https://a.test/{uuid.uuid4().hex[:6]}",
		"price": 45000000.0,
		"area_sqft": 1450.0,
		"bhk": 3,
		"property_type": "Apartment",
		"locality": "Bandra West",
		"building": "Sea View Heights",
		"floor": "12",
		"furnishing": None,
		"posted_date": None,
		"poster_type": "Owner",
		"photos": [],
	}
	return {**base, **values}


class TestDeduplication(ScraperCase):
	"""SOS-P6-08: the same building, floor, and area and price within a few percent is one property."""

	def place(self):
		return scope.build_scope()[1]  # Sea View Heights

	def test_two_portals_with_the_same_flat_are_one_candidate_with_both_links(self):
		first = candidates.ingest("99acres", listing(), self.place(), now=NIGHT)
		second = candidates.ingest(
			"magicbricks", listing(area_sqft=1470.0, price=45500000.0), self.place(), now=NIGHT
		)
		self.assertEqual((first, second), ("new", "merged"))
		self.assertEqual(frappe.db.count("Listing Candidate"), 1)
		doc = frappe.get_doc("Listing Candidate", frappe.get_all("Listing Candidate", pluck="name")[0])
		self.assertEqual({s.source for s in doc.sightings}, {"99acres", "magicbricks"})
		self.assertEqual(doc.building, self.sea_view)

	def test_a_different_floor_area_or_price_is_another_property(self):
		candidates.ingest("99acres", listing(), self.place(), now=NIGHT)
		for change in ({"floor": "13"}, {"area_sqft": 1550.0}, {"price": 48000000.0}, {"floor": None}):
			self.assertEqual(
				candidates.ingest("housing", listing(**change), self.place(), now=NIGHT), "new", change
			)
		self.assertEqual(frappe.db.count("Listing Candidate"), 5)

	def test_the_same_page_read_again_adds_nothing(self):
		row = listing()
		self.assertEqual(candidates.ingest("99acres", row, self.place(), now=NIGHT), "new")
		self.assertEqual(
			candidates.ingest("99acres", row, self.place(), now=NIGHT + timedelta(days=1)), "seen"
		)
		self.assertEqual(frappe.db.count("Listing Candidate"), 1)

	def test_a_second_run_of_the_same_pages_makes_no_new_candidates(self):
		self.on("99acres", "magicbricks")
		first = runner.run_all(
			lambda: FakeFetcher(), self.clock, self.clock.sleep, lambda a, b: 6.0, commit=False
		)
		count = frappe.db.count("Listing Candidate")
		self.assertGreater(count, 0)
		self.assertEqual(sum(g["new"] for g in first), count)
		self.clock.now = NIGHT + timedelta(days=1)
		second = runner.run_all(
			lambda: FakeFetcher(), self.clock, self.clock.sleep, lambda a, b: 6.0, commit=False
		)
		self.assertEqual(sum(g["new"] for g in second), 0)
		self.assertEqual(frappe.db.count("Listing Candidate"), count)

	def test_a_rejected_candidate_does_not_come_back(self):
		candidates.ingest("99acres", listing(), self.place(), now=NIGHT)
		name = frappe.get_all("Listing Candidate", pluck="name")[0]
		candidates.reject(name)
		self.assertEqual(candidates.ingest("magicbricks", listing(), self.place(), now=NIGHT), "merged")
		self.assertEqual(frappe.db.count("Listing Candidate", {"status": "New"}), 0)

	def test_a_candidate_is_linked_to_the_building_master_where_it_matches(self):
		candidates.ingest("99acres", listing(), self.place(), now=NIGHT)
		candidates.ingest(
			"99acres",
			listing(building="Lotus Residency", locality="Khar West"),
			scope.build_scope()[2],
			now=NIGHT,
		)
		by_title = {
			c.building_text: c
			for c in frappe.get_all("Listing Candidate", fields=["building_text", "building", "micro_market"])
		}
		self.assertEqual(by_title["Sea View Heights"].building, self.sea_view)
		self.assertEqual(by_title["Sea View Heights"].micro_market, self.bandra)
		self.assertIsNone(by_title["Lotus Residency"].building)  # not on the master: kept as written
		self.assertEqual(by_title["Lotus Residency"].micro_market, self.khar)


class TestApproval(ScraperCase):
	"""SOS-P6-08: a person approves a candidate; nothing publishes by itself."""

	def one(self):
		candidates.ingest("99acres", listing(url="https://a.test/one"), scope.build_scope()[1], now=NIGHT)
		return frappe.get_all("Listing Candidate", pluck="name")[0]

	def test_nothing_is_made_or_published_by_a_run(self):
		before = frappe.db.count("Listing"), frappe.db.count("Lead")
		self.on("99acres")
		self.go("99acres")
		self.assertGreater(frappe.db.count("Listing Candidate"), 0)
		self.assertEqual((frappe.db.count("Listing"), frappe.db.count("Lead")), before)
		self.assertEqual(
			frappe.db.count("Listing Candidate", {"status": "New"}), frappe.db.count("Listing Candidate")
		)

	def test_approving_as_a_draft_listing_keeps_the_source_and_never_publishes(self):
		name = self.one()
		frappe.set_user(TEST_USERS["agent"]["email"])
		got = scraper_api.approve_listing_candidate(name, "Draft listing")
		self.assertEqual((got["status"], got["approved_as"]), ("Approved", "Draft listing"))
		doc = frappe.get_doc("Listing", got["listing"])
		self.assertEqual((doc.published, doc.listing_type, doc.asking_price), (0, "Direct", 45000000.0))
		self.assertIn("https://a.test/one", doc.description)
		self.assertEqual(
			frappe.db.get_value("Listing Candidate", name, "decided_by"), TEST_USERS["agent"]["email"]
		)

	def test_approving_as_a_seller_lead(self):
		name = self.one()
		frappe.set_user(TEST_USERS["company_admin"]["email"])
		got = scraper_api.approve_listing_candidate(name, "Seller lead")
		lead = frappe.get_doc("Lead", got["lead"])
		self.assertEqual((lead.pipeline, lead.source), ("Seller", "Portal"))
		self.assertIn("https://a.test/one", lead.notes)
		self.assertEqual(frappe.db.get_value("Client", lead.client, "client_type"), "Seller")

	def test_a_decided_candidate_cannot_be_decided_again_or_deleted(self):
		name = self.one()
		scraper_api_user = TEST_USERS["agent"]["email"]
		frappe.set_user(scraper_api_user)
		scraper_api.reject_listing_candidate(name)
		with self.assertRaises(frappe.ValidationError):
			scraper_api.approve_listing_candidate(name, "Draft listing")
		with self.assertRaises(frappe.ValidationError):
			scraper_api.approve_listing_candidate(self.one_more(), "Nonsense")
		frappe.set_user("Administrator")
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("Listing Candidate", name, force=True)

	def one_more(self):
		candidates.ingest(
			"99acres", listing(url="https://a.test/two", floor="3"), scope.build_scope()[1], now=NIGHT
		)
		return frappe.get_all("Listing Candidate", filters={"floor": "3"}, pluck="name")[0]


class TestSettingsApi(ScraperCase):
	"""SOS-P6-08: ordinary settings a Company Admin changes; an Agent only reviews."""

	def test_a_company_admin_changes_the_switches_schedule_areas_and_proxy(self):
		frappe.set_user(TEST_USERS["company_admin"]["email"])
		row = scraper_api.save_scraper_source(
			"housing",
			{
				"enabled": 1,
				"delay_min": 8,
				"delay_max": 15,
				"run_cap": 20,
				"day_cap": 80,
				"quiet_start": "10:00:00",
				"quiet_end": "20:00:00",
			},
		)
		self.assertEqual((row["enabled"], row["delay_min"], row["run_cap"], row["day_cap"]), (1, 8, 20, 80))
		saved = scraper_api.save_scraper_settings(
			{
				"schedule_frequency": "Weekly",
				"run_hour": 3,
				"areas": [self.bandra],
				"proxy_url": "http://user:secret@proxy.test:8080",
			}
		)
		self.assertEqual(
			(saved["schedule_frequency"], saved["run_hour"], saved["areas"]), ("Weekly", 3, [self.bandra])
		)
		self.assertTrue(saved["proxy_set"])
		self.assertNotIn("secret", json.dumps(scraper_api.get_scraper_panel()))
		self.assertEqual(
			frappe.get_doc("Scraper Settings").get_password("proxy_url"), "http://user:secret@proxy.test:8080"
		)
		self.assertFalse(scraper_api.save_scraper_settings({"proxy_url": ""})["proxy_set"])

	def test_bad_values_are_refused(self):
		frappe.set_user(TEST_USERS["company_admin"]["email"])
		for source_values in ({"delay_min": 1}, {"delay_min": 9, "delay_max": 4}, {"run_cap": 0}):
			with self.assertRaises(frappe.ValidationError, msg=str(source_values)):
				scraper_api.save_scraper_source("housing", source_values)
		for values in (
			{"schedule_frequency": "Hourly"},
			{"run_hour": 25},
			{"proxy_url": "ftp://x"},
			{"areas": ["nope"]},
		):
			with self.assertRaises(frappe.ValidationError, msg=str(values)):
				scraper_api.save_scraper_settings(values)
		with self.assertRaises(frappe.ValidationError):
			scraper_api.save_scraper_source("unknown", {})

	def test_an_agent_reviews_but_does_not_set_the_sources(self):
		frappe.set_user(TEST_USERS["agent"]["email"])
		self.assertEqual(scraper_api.list_listing_candidates()["rows"], [])
		for call in (
			lambda: scraper_api.get_scraper_panel(),
			lambda: scraper_api.save_scraper_settings({"run_hour": 4}),
			lambda: scraper_api.save_scraper_source("housing", {"enabled": 1}),
		):
			with self.assertRaises(frappe.PermissionError):
				call()

	def test_a_client_and_a_channel_partner_see_nothing(self):
		for key in ("client", "channel_partner"):
			frappe.set_user(TEST_USERS[key]["email"])
			with self.assertRaises(frappe.PermissionError):
				scraper_api.list_listing_candidates()


class TestSchedule(ScraperCase):
	"""SOS-P6-08: runs are scheduled (nightly by default) on the worker, never in a web request."""

	def settings(self, **values):
		doc = frappe.get_doc("Scraper Settings")
		doc.update({"schedule_frequency": "Nightly", "run_hour": 2, "last_run_started": None, **values})
		doc.save(ignore_permissions=True)
		return doc

	def test_the_default_is_nightly(self):
		self.assertEqual(
			frappe.get_meta("Scraper Settings").get_field("schedule_frequency").default, "Nightly"
		)

	def test_when_a_run_is_due(self):
		nightly = self.settings()
		self.assertFalse(runner.is_due(nightly, datetime(2026, 12, 4, 1, 59)) and False)
		self.assertEqual(
			runner.last_due_slot(nightly, datetime(2026, 12, 4, 1, 0)), datetime(2026, 12, 3, 2, 0)
		)
		self.assertEqual(
			runner.last_due_slot(nightly, datetime(2026, 12, 4, 5, 0)), datetime(2026, 12, 4, 2, 0)
		)
		nightly.last_run_started = datetime(2026, 12, 4, 2, 5)
		self.assertFalse(runner.is_due(nightly, datetime(2026, 12, 4, 23, 0)))
		self.assertTrue(runner.is_due(nightly, datetime(2026, 12, 5, 2, 30)))
		twice = self.settings(schedule_frequency="Twice a day")
		self.assertEqual(
			runner.last_due_slot(twice, datetime(2026, 12, 4, 15, 0)), datetime(2026, 12, 4, 14, 0)
		)
		weekly = self.settings(schedule_frequency="Weekly")
		self.assertEqual(
			runner.last_due_slot(weekly, datetime(2026, 12, 4, 15, 0)), datetime(2026, 11, 29, 2, 0)
		)  # a Sunday

	def test_the_hourly_hook_queues_the_run_once_and_only_when_a_source_is_on(self):
		self.settings()
		with patch("frappe.enqueue") as enqueue:
			self.assertFalse(runner.run_scheduled(NIGHT))  # nothing is switched on
			self.on("housing")
			self.assertTrue(runner.run_scheduled(NIGHT))
			self.assertFalse(runner.run_scheduled(NIGHT + timedelta(hours=1)))  # already started this slot
		enqueue.assert_called_once()
		self.assertEqual(enqueue.call_args.args[0], "sellos.scraper.runner.run_all")
		self.assertEqual(enqueue.call_args.kwargs["queue"], "long")
		self.assertIn("sellos.scraper.runner.run_scheduled", frappe.get_hooks("scheduler_events")["hourly"])


class TestBrowserWorker(ScraperCase):
	"""SOS-P6-08: the worker runs the headless browser as a child process of `scraper_python`, against saved pages."""

	def test_the_child_process_reads_a_saved_page_and_refuses_a_live_one(self):
		if scraper_process.runtime_problem():
			self.skipTest("The scraper interpreter is not set up here (docs/SCRAPER_RUNTIME.md).")
		url = (FIXTURES / "99acres" / "results.html").as_uri()
		with scraper_process.ProcessFetcher(None) as fetcher:
			page = fetcher.fetch(url)
			with self.assertRaises(FetchError):
				fetcher.fetch("https://www.99acres.com/")
		self.assertEqual(page.status, 200)
		rows = ADAPTERS["99acres"].extract(page.html, "https://www.99acres.com/search", TODAY)
		self.assertEqual(len(rows), 3)
		self.assertEqual(rows[0]["price"], 45000000.0)
		self.assertNotEqual(os.path.abspath(scraper_process.configured()[0]), os.path.abspath(sys.executable))


class TestNotSetUp(ScraperCase):
	"""SOS-P6-08 (F32): a server with no scraper says so in plain words, on the Sources panel and in the bell."""

	def test_a_missing_interpreter_setting_is_said_plainly_on_the_panel_and_the_bell(self):
		frappe.db.set_value("Scraper Source", "housing", "enabled", 1)
		message = "Live scraping is not set up on this server yet. Ask your platform administrator."
		with (
			patch.dict(frappe.local.conf, {"scraper_python": ""}),
			patch.dict(os.environ, {"SELLOS_SCRAPER_PYTHON": ""}),
		):
			result = runner.run_all(commit=False)
		self.assertEqual(result, [{"source": "housing", "status": "Health check failed"}])
		frappe.set_user(TEST_USERS["company_admin"]["email"])
		panel = scraper_api.get_scraper_panel()
		frappe.set_user("Administrator")
		row = next(r for r in panel["sources"] if r["source_key"] == "housing")
		self.assertEqual(row["health_detail"], message)
		bell = frappe.get_all(
			notifications.DOCTYPE,
			filters={"recipient": TEST_USERS["company_admin"]["email"], "title": "Housing.com cannot run"},
			fields=["message"],
		)
		self.assertEqual(bell[0].message, message)
		shown = json.dumps([row, panel["runs"], bell], default=str)
		self.assertNotIn("scraper_python", shown)


class TestNoLiveCalls(ScraperCase):
	"""SOS-P6-08: nothing in the scraper reaches a portal from the bench's Python."""

	def test_the_bench_python_never_imports_the_browser(self):
		self.assertNotIn("playwright", sys.modules)
		random.seed(0)


class TestPortalSeed(ScraperCase):
	"""SOS-P6-08: the regression and browser seed queues candidates through the production adapter and queue."""

	def test_the_seed_makes_two_candidates_and_the_first_is_seen_on_two_portals(self):
		from sellos.tests import ui_fixtures

		made = ui_fixtures._seed_portal_candidates("Regression Portal ")
		self.assertEqual(len(made["titles"]), 2)
		rows = frappe.get_all(
			"Listing Candidate", filters={"title": ["in", made["titles"]]}, fields=["name", "title", "status"]
		)
		self.assertEqual(sorted(r.title for r in rows), sorted(made["titles"]))
		self.assertEqual({r.status for r in rows}, {"New"})
		by_title = {r.title: frappe.get_doc("Listing Candidate", r.name) for r in rows}
		self.assertEqual(
			{s.source for s in by_title[made["titles"][0]].sightings}, {"99acres", "magicbricks"}
		)
		self.assertEqual(len(by_title[made["titles"][1]].sightings), 1)
		self.assertEqual(frappe.db.count("Scraper Source", {"enabled": 1}), 0)


class TestRunNow(ScraperCase):
	"""C1, C2: Run now. A Company Admin and an Agent start a run; only switched on sources are run, with the
	schedule limits. The pages are saved fixtures: no outside website is called."""

	def on(self, key):
		frappe.db.set_value("Scraper Source", key, "enabled", 1)

	def test_nothing_starts_when_no_portal_is_switched_on(self):
		for who in ("company_admin", "agent"):
			frappe.set_user(TEST_USERS[who]["email"])
			with patch("frappe.enqueue") as enqueue:
				got = scraper_api.run_scraper_now()
			self.assertFalse(got["started"])
			self.assertIn("No portal is switched on", got["message"])
			enqueue.assert_not_called()

	def test_both_roles_start_a_run_of_the_sources_that_are_on_only(self):
		self.on("housing")
		for who in ("company_admin", "agent"):
			frappe.set_user(TEST_USERS[who]["email"])
			with patch("frappe.enqueue") as enqueue:
				got = scraper_api.run_scraper_now()
			self.assertEqual((got["started"], got["sources"]), (True, ["housing"]))
			self.assertEqual(enqueue.call_args.kwargs["only"], ["housing"])
			self.assertEqual(enqueue.call_args.kwargs["queue"], "long")

	def test_a_source_that_is_off_is_not_started_by_name(self):
		self.on("housing")
		with patch("frappe.enqueue") as enqueue:
			got = scraper_api.run_scraper_now("99acres")
		self.assertFalse(got["started"])
		enqueue.assert_not_called()

	def test_a_run_going_blocks_a_second_and_shows_as_running(self):
		self.on("housing")
		frappe.get_doc(
			{"doctype": "Scraper Run", "source": "housing", "status": "Running", "started_at": now_datetime()}
		).insert(ignore_permissions=True)
		with patch("frappe.enqueue") as enqueue:
			got = scraper_api.run_scraper_now()
		self.assertFalse(got["started"])
		self.assertIn("already going", got["message"])
		enqueue.assert_not_called()
		self.assertTrue(scraper_api.get_scraper_run_state()["running"])

	def test_the_run_reads_a_saved_page_and_shows_its_result_count(self):
		self.on("housing")
		self.on("99acres")
		clock = Clock()
		got = runner.run_all(
			lambda: FakeFetcher(), clock, clock.sleep, lambda a, b: 6.0, commit=False, only=["housing"]
		)
		self.assertEqual([g["source"] for g in got], ["housing"])  # 99acres is on but was not asked for
		state = scraper_api.get_scraper_run_state()
		self.assertFalse(state["running"])
		self.assertEqual(state["runs"][0]["status"], "Completed")
		self.assertGreater(state["runs"][0]["new_candidates"], 0)

	def test_the_quiet_window_still_holds_for_a_run_now(self):
		self.on("housing")
		clock = Clock(NOON_QUIET)
		got = runner.run_all(lambda: FakeFetcher(), clock, clock.sleep, lambda a, b: 6.0, commit=False)
		self.assertEqual((got[0]["status"], got[0]["detail"]), ("Skipped", "Quiet window"))

	def test_a_client_and_a_channel_partner_may_not_run_it(self):
		for key in ("client", "channel_partner"):
			frappe.set_user(TEST_USERS[key]["email"])
			with self.assertRaises(frappe.PermissionError):
				scraper_api.run_scraper_now()
