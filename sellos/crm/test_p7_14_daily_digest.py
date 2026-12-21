"""SOS-P7-14: the daily digest. Each person's email (an agent's day, a Sales Manager's team by agent, a Company
Admin's company), the numbers matching the Today screen at the same moment, the skip rules (nothing to
report, switched off, already sent, outside the time), no phone number in an email, and the WhatsApp STOP rule.
Every date is fixed in 2030 and the emails are read from the email queue."""

import itertools
from datetime import datetime
from unittest.mock import patch

import frappe

from sellos.crm import daily_digest, pipeline, today
from sellos.crm.test_crm import as_user, email
from sellos.crm.test_p1_26_today import NOW, TodayCase
from sellos.tests import phones
from sellos.tests.mail_stub import sent_queue
from sellos.whatsapp import conversations, settings
from sellos.whatsapp.base import InboundMessage

_SEEDS = itertools.count(7140)
TOKEN = "FAKEOK-p714-token-42"
SECRET = "p714-fake-signing-key-5d21"
NUMBER_ID = "104829371650714"


class Mailbox:
	"""Stands in for the email queue: the site has no outgoing account, so every email the digest queues is
	kept here with its recipient, subject and body."""

	def __init__(self):
		self.sent = []

	def __call__(self, **kwargs):
		self.sent.append(kwargs)
		return sent_queue()

	def to(self, address) -> list:
		return [mail for mail in self.sent if mail["recipients"] == [address]]


class DigestCase(TodayCase):
	def setUp(self):
		super().setUp()
		self.admin = email("company_admin")
		self.mailbox = Mailbox()
		for target in (
			patch("frappe.sendmail", self.mailbox),
			patch("sellos.access.users.mail_ready", return_value=True),
		):
			target.start()
			self.addCleanup(target.stop)

	def day(self, agent, name="P714 Lead", stage=None):
		lead = self.lead_for(agent, name, stage=stage)
		self.task(lead, agent, f"{name} overdue", when="2030-06-08 11:00:00")
		self.task(lead, agent, f"{name} later", when="2030-06-10 17:00:00")
		self.visit(lead, agent, "P714 Site", "2030-06-10 10:00:00")
		return lead

	def body_of(self, address):
		mails = self.mailbox.to(address)
		self.assertEqual(len(mails), 1, address)
		return mails[0]["message"]


class TestAgentDigest(DigestCase):
	"""SOS-P7-14: an agent's follow ups, newly assigned leads and visits."""

	def test_the_agents_day_has_the_three_lists_and_matches_the_today_screen(self):
		lead = self.day(self.agent, "P714 Mine")
		self.day(self.other, "P714 Theirs")
		assigned = frappe.get_all(
			"Lead Assignment", filters={"lead": lead, "to_agent": self.agent}, pluck="name"
		)
		self.assertTrue(assigned)
		for name in assigned:
			frappe.db.set_value("Lead Assignment", name, "creation", "2030-06-10 07:00:00")
		digest = daily_digest.build(self.agent, daily_digest.AGENT_KIND, NOW)
		sections = dict(digest["sections"])
		view = self.view("agent")
		self.assertEqual(len(sections["Follow ups due today and overdue"]), len(view["follow_ups"]))
		self.assertEqual(len(sections["Follow ups due today and overdue"]), 2)
		self.assertTrue(sections["Follow ups due today and overdue"][0].endswith("(overdue)"))
		self.assertEqual(len(sections["Site visits today"]), len(view["visits_today"]))
		self.assertEqual(len(sections["Site visits today"]), 1)
		self.assertEqual(len(sections["New leads assigned to you"]), 1)
		self.assertIn("P714 Mine", sections["New leads assigned to you"][0])
		self.assertFalse(any("P714 Theirs" in line for lines in sections.values() for line in lines))

	def test_new_leads_are_those_assigned_since_the_last_digest_and_still_theirs(self):
		old = self.lead_for(self.agent, "P714 Old")
		fresh = self.lead_for(self.agent, "P714 Fresh")
		moved = self.lead_for(self.agent, "P714 Moved")
		for lead, when in (
			(old, "2030-06-08 09:00:00"),
			(fresh, "2030-06-10 08:30:00"),
			(moved, "2030-06-10 08:40:00"),
		):
			for name in frappe.get_all("Lead Assignment", filters={"lead": lead}, pluck="name"):
				frappe.db.set_value("Lead Assignment", name, "creation", when)
		frappe.db.set_value("Lead", moved, "assigned_to", self.other, update_modified=False)
		daily_digest._set_preference(self.agent, last_digest_on="2030-06-09 08:00:00")
		digest = daily_digest.build(self.agent, daily_digest.AGENT_KIND, NOW)
		lines = dict(digest["sections"])["New leads assigned to you"]
		self.assertEqual(len(lines), 1)
		self.assertIn("P714 Fresh", lines[0])

	def test_the_email_is_in_the_queue_with_no_phone_number(self):
		number = phones.in_mobile(next(_SEEDS))
		lead = self.lead_for(self.agent, "P714 Phone", number=number)
		self.task(lead, self.agent, f"call {number} back", when="2030-06-10 11:00:00")
		result = daily_digest.send_one(self.agent, daily_digest.AGENT_KIND, NOW)
		self.assertTrue(result["email"])
		body = self.body_of(self.agent)
		self.assertIn("P714 Phone", body)
		self.assertNotIn(number, body)
		self.assertNotIn(number[-10:], body)
		self.assertNotIn(number[-3:] + "<", body)


class TestManagerAndAdminDigest(DigestCase):
	"""SOS-P7-14: the team's numbers by agent for a Sales Manager, the company's for a Company Admin."""

	def setup_team(self):
		self.day(self.agent, "P714 A", stage=pipeline.NEW)
		self.lead_for(self.agent, "P714 A2", stage=pipeline.NEW)
		self.day(self.other, "P714 B")
		self.day(self.outside, "P714 Outside", stage=pipeline.NEW)

	def test_the_manager_gets_the_team_by_agent_matching_the_today_screen(self):
		self.setup_team()
		digest = daily_digest.build(self.manager, daily_digest.MANAGER, NOW)
		view = self.view("sales_manager")
		rows = {row["agent"]: row for row in digest["team"]}
		self.assertEqual(set(rows), {self.agent, self.other})
		for person in view["agents"]:
			if person["agent"] not in rows:
				continue
			row = rows[person["agent"]]
			self.assertEqual(row["waiting"], person["counts"]["new_leads"])
			self.assertEqual(row["visits"], person["counts"]["visits_today"])
		self.assertEqual(rows[self.agent]["waiting"], 2)
		self.assertEqual(rows[self.agent]["overdue"], 1)
		self.assertEqual(rows[self.agent]["visits"], 1)
		self.assertEqual(rows[self.other]["waiting"], 0)
		self.assertEqual(rows[self.other]["overdue"], 1)

	def test_the_manager_email_lists_each_agent_and_never_the_outsider(self):
		self.setup_team()
		self.assertTrue(daily_digest.send_one(self.manager, daily_digest.MANAGER, NOW)["email"])
		body = self.body_of(self.manager)
		self.assertIn(frappe.db.get_value("User", self.agent, "full_name"), body)
		self.assertNotIn(frappe.db.get_value("User", self.outside, "full_name"), body)

	def test_the_company_admin_gets_the_company(self):
		self.setup_team()
		digest = daily_digest.build(self.admin, daily_digest.ADMIN, NOW)
		rows = {row["agent"]: row for row in digest["team"]}
		self.assertEqual({self.agent, self.other, self.outside} - set(rows), set())
		as_user("company_admin")
		view = today.today_view(now=NOW)
		for person in view["agents"]:
			if person["agent"] in rows:
				self.assertEqual(rows[person["agent"]]["waiting"], person["counts"]["new_leads"])
		self.assertEqual(rows[self.outside]["waiting"], 1)


class TestSkipRules(DigestCase):
	"""SOS-P7-14: nothing to report, switched off, already sent, and the time."""

	def test_a_person_with_nothing_gets_no_email(self):
		result = daily_digest.send_one(self.agent, daily_digest.AGENT_KIND, NOW)
		self.assertEqual((result["email"], result["reason"]), (False, "nothing"))
		self.assertEqual(self.mailbox.to(self.agent), [])

	def test_a_person_who_turned_it_off_gets_none_and_others_are_not_changed(self):
		self.day(self.agent)
		self.day(self.other, "P714 Other")
		as_user("agent")
		self.assertEqual(daily_digest.get_my_digest(), {"digest_on": 1, "whatsapp_on": 0})
		self.assertEqual(daily_digest.set_my_digest(0)["digest_on"], 0)
		frappe.set_user("Administrator")
		off = daily_digest.send_one(self.agent, daily_digest.AGENT_KIND, NOW)
		self.assertEqual((off["email"], off["reason"]), (False, "off"))
		self.assertEqual(self.mailbox.to(self.agent), [])
		self.assertTrue(daily_digest.send_one(self.other, daily_digest.AGENT_KIND, NOW)["email"])
		as_user("agent")
		daily_digest.set_my_digest(1)
		frappe.set_user("Administrator")
		self.assertTrue(daily_digest.send_one(self.agent, daily_digest.AGENT_KIND, NOW)["email"])

	def test_it_is_sent_once_a_day(self):
		self.day(self.agent)
		self.assertTrue(daily_digest.send_one(self.agent, daily_digest.AGENT_KIND, NOW)["email"])
		again = daily_digest.send_one(self.agent, daily_digest.AGENT_KIND, datetime(2030, 6, 10, 9, 5))
		self.assertEqual((again["email"], again["reason"]), (False, "already sent"))
		self.assertEqual(len(self.mailbox.to(self.agent)), 1)
		self.assertTrue(
			daily_digest.send_one(self.agent, daily_digest.AGENT_KIND, datetime(2030, 6, 11, 8, 5))["reason"]
			!= "already sent"
		)

	def test_the_time_is_the_company_admins_and_defaults_to_eight(self):
		self.day(self.agent)
		self.assertEqual(daily_digest.digest_time(), "08:00:00")
		before = daily_digest.send_due_digests(datetime(2030, 6, 10, 7, 59))
		self.assertEqual(before["sent"], 0)
		self.assertEqual(self.mailbox.to(self.agent), [])
		sent = daily_digest.send_due_digests(datetime(2030, 6, 10, 8, 0))
		self.assertIn(self.agent, [p["user"] for p in sent["people"] if p["email"]])
		self.assertEqual(len(self.mailbox.to(self.agent)), 1)
		daily_digest.send_due_digests(datetime(2030, 6, 10, 8, 5))
		self.assertEqual(len(self.mailbox.to(self.agent)), 1)

	def test_a_changed_time_moves_the_digest(self):
		self.day(self.agent)
		as_user("company_admin")
		self.assertEqual(daily_digest.save_digest_settings("09:30"), {"digest_time": "09:30"})
		frappe.set_user("Administrator")
		self.assertEqual(daily_digest.send_due_digests(datetime(2030, 6, 10, 8, 30))["sent"], 0)
		self.assertEqual(daily_digest.send_due_digests(datetime(2030, 6, 10, 15, 0))["sent"], 0)
		sent = daily_digest.send_due_digests(datetime(2030, 6, 10, 9, 30))
		self.assertIn(self.agent, [p["user"] for p in sent["people"] if p["email"]])

	def test_a_bad_time_is_refused(self):
		as_user("company_admin")
		for bad in ("", "25:00", "8", "08:75", "soon"):
			with self.assertRaises(frappe.ValidationError, msg=bad):
				daily_digest.save_digest_settings(bad)

	def test_only_enabled_staff_are_recipients(self):
		frappe.db.set_value("User", self.other, "enabled", 0)
		people = dict(daily_digest.recipients())
		self.assertNotIn(self.other, people)
		self.assertEqual(people[self.agent], daily_digest.AGENT_KIND)
		self.assertEqual(people[self.manager], daily_digest.MANAGER)
		self.assertEqual(people[self.admin], daily_digest.ADMIN)


class TestWhatsAppStop(DigestCase):
	"""SOS-P7-14: a person with a WhatsApp STOP gets no digest on WhatsApp, whatever Consent enforcement says,
	and still gets the email; a person without one is not suppressed."""

	def setUp(self):
		super().setUp()
		frappe.db.set_single_value("WhatsApp Settings", "provider", "fake")
		settings.save_whatsapp_settings(TOKEN, SECRET, NUMBER_ID, phones.in_mobile(7139))
		self.addCleanup(frappe.db.set_single_value, "SellOS Settings", "consent_enforcement", 0)

	def person(self, user, text):
		number = phones.in_mobile(next(_SEEDS))
		frappe.db.set_value("User", user, "mobile_no", number)
		conversations.receive(
			InboundMessage(
				message_id=f"wamid-p714-{frappe.generate_hash(length=8)}", from_number=number, text=text
			)
		)
		daily_digest._set_preference(user, whatsapp_on=1)
		return number

	def outbound(self, number):
		client = frappe.db.get_value("Client", {"phone": number})
		lead = frappe.db.get_value("Lead", {"client": client})
		return frappe.get_all(
			"WhatsApp Message", filters={"lead": lead, "direction": "Outbound"}, pluck="name"
		)

	def test_stop_blocks_whatsapp_and_not_email_whatever_enforcement_says(self):
		number = self.person(self.agent, "STOP")
		self.day(self.agent)
		self.assertTrue(daily_digest.whatsapp_stopped(self.agent))
		for enforcement in (0, 1):
			frappe.db.set_single_value("SellOS Settings", "consent_enforcement", enforcement)
			frappe.db.set_value("Digest Preference", self.agent, "last_digest_on", None)
			result = daily_digest.send_one(self.agent, daily_digest.AGENT_KIND, NOW)
			self.assertTrue(result["email"], enforcement)
			self.assertEqual(result["whatsapp"], "stopped", enforcement)
			self.assertEqual(self.outbound(number), [], enforcement)
		self.assertEqual(len(self.mailbox.to(self.agent)), 2)

	def test_a_person_without_a_stop_is_not_suppressed(self):
		number = self.person(self.other, "hello")
		self.day(self.other, "P714 Free")
		self.assertFalse(daily_digest.whatsapp_stopped(self.other))
		result = daily_digest.send_one(self.other, daily_digest.AGENT_KIND, NOW)
		self.assertTrue(result["email"])
		self.assertEqual(result["whatsapp"], "sent")
		self.assertEqual(len(self.outbound(number)), 1)

	def test_a_later_opt_in_ends_the_stop(self):
		self.person(self.agent, "STOP")
		self.assertTrue(daily_digest.whatsapp_stopped(self.agent))
		number = frappe.db.get_value("User", self.agent, "mobile_no")
		conversations.receive(InboundMessage(message_id="wamid-p714-optin", from_number=number, text="START"))
		self.assertFalse(daily_digest.whatsapp_stopped(self.agent))

	def test_whatsapp_is_off_until_the_person_asks_for_it(self):
		self.day(self.other, "P714 Quiet")
		result = daily_digest.send_one(self.other, daily_digest.AGENT_KIND, NOW)
		self.assertTrue(result["email"])
		self.assertEqual(result["whatsapp"], "")
