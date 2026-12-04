"""SOS-P6-10: the Facebook capture assist. Twenty saved posts (sellos/scraper/fixtures/facebook/posts.json, with
made up names and numbers from sellos.tests.phones) go through the production parser and the production save. No
test sends a request to Facebook: the module has no way to, and a socket that refuses is in place."""

import json
import socket
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from sellos.access.roles import ensure_roles
from sellos.scraper import api as scraper_api
from sellos.scraper import facebook
from sellos.scraper.adapters import ADAPTERS
from sellos.testing.users import TEST_USERS, create_test_users
from sellos.tests.phones import in_mobile

FIXTURE = Path(__file__).parent / "fixtures" / "facebook" / "posts.json"
LINK = "https://www.facebook.com/groups/{group}/posts/{post}/"


def posts():
	"""The twenty saved posts with their numbers filled in: [(text, expected, phone)]. Post n gets its own number."""
	out = []
	for n, item in enumerate(json.loads(FIXTURE.read_text(encoding="utf-8")), 1):
		phone, other = in_mobile(600 + n), in_mobile(700 + n)
		fill = {"{phone}": phone, "{phone2}": other, "{phone10}": phone[-10:]}
		text, expect = item["text"], dict(item["expect"])
		for token, value in fill.items():
			text = text.replace(token, value)
			if isinstance(expect.get("phone"), str):
				expect["phone"] = expect["phone"].replace(token, value)
		out.append((text, expect, phone))
	return out


def link(n):
	return LINK.format(group=f"p610g{n}", post=f"p610p{n}")


class FacebookCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_roles()
		create_test_users()

	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(self._clean)
		self._clean()

	def _clean(self):
		frappe.db.delete("Listing Candidate Poster")
		frappe.db.delete("Listing Candidate Sighting", {"source": facebook.SOURCE_KEY})
		frappe.db.delete("Listing Candidate", {"source": facebook.SOURCE_KEY})

	def as_user(self, role):
		frappe.set_user(TEST_USERS[role]["email"])

	def save(self, n=1, text=None, url=None):
		text = text if text is not None else posts()[n - 1][0]
		return scraper_api.save_facebook_post(url=url or link(n), text=text)


class TestParsing(FacebookCase):
	def test_twenty_saved_posts_are_read_as_the_fixture_says(self):
		items = posts()
		self.assertEqual(len(items), 20)
		for n, (text, expect, phone) in enumerate(items, 1):
			with self.subTest(post=n):
				post = facebook.FacebookGroupPost().parse(link(n), text)
				got = dict(post.listing)
				got["name"] = post.name
				got["phone"] = post.phones[0] if post.phones else None
				for key, value in expect.items():
					self.assertEqual(got.get(key), value, f"post {n}: {key}")
				self.assertEqual(post.phones[:1], [phone] if "phone" in expect else post.phones[:1])

	def test_a_number_in_the_text_never_reaches_the_title(self):
		for n, (text, _expect, phone) in enumerate(posts(), 1):
			with self.subTest(post=n):
				post = facebook.FacebookGroupPost().parse(link(n), text)
				self.assertNotIn(phone[-10:], post.listing["title"])
				for value in post.listing.values():
					self.assertNotIn(phone[-10:], str(value))

	def test_links_are_checked_and_cleaned(self):
		self.assertEqual(
			facebook.normalise_url("https://m.facebook.com/groups/1/posts/2/?fbclid=abc&mibextid=x"),
			"https://m.facebook.com/groups/1/posts/2/",
		)
		self.assertEqual(facebook.normalise_url("https://fb.watch/abc/"), "https://fb.watch/abc/")
		for bad in (
			"",
			"not a link",
			"https://example.com/groups/1",
			"https://notfacebook.com/x",
			"ftp://facebook.com/x",
		):
			self.assertIsNone(facebook.normalise_url(bad), bad)
		self.assertEqual(
			facebook.find_link("2 BHK in Powai see https://www.facebook.com/groups/1/posts/2/. Thanks"),
			"https://www.facebook.com/groups/1/posts/2/",
		)


class TestSavingAPost(FacebookCase):
	def test_a_shared_post_becomes_a_new_candidate_in_the_review_queue(self):
		self.as_user("agent")
		done = self.save(1)
		self.assertEqual(done["outcome"], "new")
		row = done["candidate"]
		self.assertEqual(row["status"], "New")
		self.assertEqual(row["source"], "facebook")
		self.assertEqual(row["bhk"], 2)
		self.assertEqual(row["building_text"], "Sea View Heights")
		listed = scraper_api.list_listing_candidates("New")["rows"]
		self.assertIn(row["name"], [r["name"] for r in listed])
		self.assertIsNone(frappe.db.get_value("Listing Candidate", row["name"], "listing"))

	def test_a_pasted_post_with_the_link_inside_the_text_is_saved(self):
		self.as_user("agent")
		text = posts()[1][0] + " https://www.facebook.com/groups/p610g2/posts/p610p2/"
		done = scraper_api.save_facebook_post(url="", text=text)
		self.assertEqual(done["outcome"], "new")
		self.assertEqual(
			done["candidate"]["source_url"], "https://www.facebook.com/groups/p610g2/posts/p610p2/"
		)

	def test_the_same_post_twice_is_one_candidate(self):
		self.as_user("agent")
		first = self.save(1)
		again = self.save(1)
		self.assertEqual(again["outcome"], "seen")
		self.assertEqual(again["candidate"]["name"], first["candidate"]["name"])
		self.assertEqual(frappe.db.count("Listing Candidate", {"source": "facebook"}), 1)

	def test_the_same_flat_in_another_post_is_merged(self):
		self.as_user("agent")
		first = self.save(1)
		twin = self.save(1, url=link(99))
		self.assertEqual(twin["outcome"], "merged")
		self.assertEqual(twin["candidate"]["name"], first["candidate"]["name"])
		self.assertEqual(len(twin["candidate"]["sightings"]), 2)

	def test_a_rent_post_has_no_asking_price(self):
		self.as_user("agent")
		row = self.save(7)["candidate"]
		self.assertEqual(row["deal_type"], "Rent")
		self.assertFalse(row["price"])

	def test_refusals_say_what_to_fix_and_save_nothing(self):
		self.as_user("agent")
		cases = [
			({"url": "https://example.com/post/1", "text": posts()[0][0]}, "Facebook link"),
			({"url": link(1), "text": ""}, "post's text"),
			({"url": link(1), "text": "Good morning everyone, have a nice day."}, "No property was found"),
			({"url": link(1), "text": "2 BHK " * 2000}, "too long"),
		]
		for args, message in cases:
			with self.subTest(message=message):
				with self.assertRaises(frappe.ValidationError) as ctx:
					scraper_api.save_facebook_post(**args)
				self.assertIn(message, str(ctx.exception))
				self.assertNotIn("Frappe", str(ctx.exception))
		self.assertEqual(frappe.db.count("Listing Candidate", {"source": "facebook"}), 0)

	def test_a_client_and_a_partner_cannot_save_a_post(self):
		for role in ("client", "channel_partner"):
			self.as_user(role)
			with self.assertRaises(frappe.PermissionError):
				self.save(1)


class TestPosterData(FacebookCase):
	def test_the_poster_is_kept_masked_for_an_agent_and_in_full_for_a_company_admin(self):
		self.as_user("agent")
		name = self.save(1)["candidate"]["name"]
		phone = posts()[0][2]
		agent_view = scraper_api.list_listing_candidates("New")["rows"][0]["poster"]
		self.assertEqual(agent_view["name"], "Rohan Mehta")
		self.assertEqual(agent_view["phone_masked"], "*" * 9 + phone[-3:])
		self.assertNotIn("phone", agent_view)
		self.assertNotIn(phone[-10:], json.dumps(scraper_api.list_listing_candidates("New"), default=str))
		self.as_user("company_admin")
		admin_view = scraper_api.list_listing_candidates("New")["rows"][0]["poster"]
		self.assertEqual(admin_view["phone"], phone)
		self.assertEqual(frappe.db.get_value("Listing Candidate Poster", name, "phone"), phone)

	def test_the_post_text_and_the_number_are_stored_nowhere_else(self):
		self.as_user("agent")
		name = self.save(1)["candidate"]["name"]
		phone = posts()[0][2][-10:]
		doc = frappe.get_doc("Listing Candidate", name)
		self.assertNotIn(phone, json.dumps(doc.as_dict(), default=str))
		self.assertEqual(frappe.db.count("Version", {"docname": name}), 0)
		self.as_user("company_admin")
		approved = scraper_api.approve_listing_candidate(name, "Draft listing")
		description = frappe.db.get_value("Listing", approved["listing"], "description")
		self.assertNotIn(phone, description)
		self.assertNotIn("Rohan", description)

	def test_rejecting_the_draft_deletes_the_name_and_the_number(self):
		self.as_user("agent")
		name = self.save(1)["candidate"]["name"]
		self.assertTrue(frappe.db.exists("Listing Candidate Poster", name))
		rejected = scraper_api.reject_listing_candidate(name)
		self.assertIsNone(rejected["poster"])
		self.assertFalse(frappe.db.exists("Listing Candidate Poster", name))
		self.assertEqual(frappe.db.count("Listing Candidate Poster", {"candidate": name}), 0)
		# Saving the same post again does not bring the number back.
		again = self.save(1)
		self.assertEqual(again["outcome"], "seen")
		self.assertIsNone(again["candidate"]["poster"])
		self.assertFalse(frappe.db.exists("Listing Candidate Poster", name))

	def test_a_post_with_no_name_or_number_keeps_no_poster(self):
		self.as_user("agent")
		name = self.save(3)["candidate"]["name"]
		self.assertFalse(frappe.db.exists("Listing Candidate Poster", name))


class TestNothingIsCollected(FacebookCase):
	def test_no_request_is_made_and_nothing_is_saved_without_an_agent(self):
		def refuse(*args, **kwargs):
			raise AssertionError("A network call was made.")

		before = frappe.db.count("Listing Candidate")
		with patch.object(socket.socket, "connect", refuse), patch("socket.getaddrinfo", refuse):
			self.as_user("agent")
			self.assertEqual(self.save(1)["outcome"], "new")
		self.assertEqual(frappe.db.count("Listing Candidate"), before + 1)

	def test_there_is_no_scraper_source_job_or_import_for_facebook(self):
		self.assertNotIn("facebook", ADAPTERS)
		jobs = json.dumps(frappe.get_hooks("scheduler_events"))
		self.assertNotIn("facebook", jobs.lower())
		source = Path(facebook.__file__).read_text(encoding="utf-8")
		for word in ("import requests", "urllib.request", "httpx", "import socket", "enqueue", "playwright"):
			self.assertNotIn(word, source)


class TestRegressionSeed(FacebookCase):
	def test_the_regression_seed_queues_two_posts_and_can_run_again(self):
		from sellos.tests import ui_fixtures

		ui_fixtures._seed_facebook_posts()
		ui_fixtures._seed_facebook_posts()
		rows = frappe.get_all(
			"Listing Candidate", filters={"source": "facebook"}, fields=["name", "building_text", "deal_type"]
		)
		self.assertEqual(
			sorted(r.building_text for r in rows),
			["Regression Facebook Heights", "Regression Facebook Towers"],
		)
		heights = next(r for r in rows if r.building_text.endswith("Heights"))
		poster = frappe.db.get_value(
			"Listing Candidate Poster", heights.name, ["poster_name", "phone_masked"], as_dict=True
		)
		self.assertEqual(poster.poster_name, "Gate Poster")
		self.assertTrue(poster.phone_masked.startswith("*********"))
		self.assertEqual(frappe.db.count("Listing Candidate Poster"), 1)
