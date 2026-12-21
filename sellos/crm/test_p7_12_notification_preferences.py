"""SOS-P7-12: notification preferences and email alerts. Each alert type reaches a person in the app, by email,
both or not at all; the company's defaults sit behind a person's own choice and, with none made, an alert is in
the app only; no email is sent in a person's quiet hours (India time, fixed clock) and one due then goes when
they end; an email names the record with no phone number, carries the company's branding and links to the web
app; a person is never emailed about a record they may not see. The emails are read from a stand-in for the
email queue, so no real email is sent."""

import itertools
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import frappe

from sellos.crm import api, notifications
from sellos.crm import notification_preferences as prefs
from sellos.crm.test_crm import as_user, email
from sellos.crm.test_p1_23_notifications import NotificationCase
from sellos.tests import phones
from sellos.tests.mail_stub import sent_queue

_SEEDS = itertools.count(7120)
# 2030-06-10 in India time. The quiet hours below run from 22:00 to 07:00.
NIGHT = datetime(2030, 6, 10, 23, 30)
MORNING = datetime(2030, 6, 11, 7, 0)
NOON = datetime(2030, 6, 10, 12, 0)


class Mailbox:
	"""Stands in for the email queue: every email the notification code queues is kept with its recipient,
	subject and body."""

	def __init__(self):
		self.sent = []

	def __call__(self, **kwargs):
		self.sent.append(kwargs)
		return sent_queue()

	def to(self, address) -> list:
		return [mail for mail in self.sent if mail["recipients"] == [address]]


class PreferenceCase(NotificationCase):
	def setUp(self):
		super().setUp()
		self.mailbox = Mailbox()
		for target in (
			patch("frappe.sendmail", self.mailbox),
			patch("sellos.access.users.mail_ready", return_value=True),
		):
			target.start()
			self.addCleanup(target.stop)
		self.agent = email("agent")
		self.admin = email("company_admin")

	def choose(self, user, **alerts):
		"""Save the user's own choices through the API, as that user."""
		frappe.set_user(user)
		self.addCleanup(frappe.set_user, "Administrator")
		prefs.save_my_preferences(alerts={k.replace("_", " "): v for k, v in alerts.items()})
		frappe.set_user("Administrator")

	def assign(self, name="P712 Buyer"):
		"""A lead given to the agent: the notification "Lead assigned" is made for the agent."""
		lead = self.make_lead(assigned_to="agent", name=name)
		return lead, frappe.get_all(
			"App Notification", filters={"lead": lead, "recipient": self.agent}, pluck="name"
		)

	def row(self, name):
		return frappe.db.get_value(
			"App Notification", name, ["show_in_app", "email_status", "emailed_on"], as_dict=True
		)


class TestAlertTypes(PreferenceCase):
	"""SOS-P7-12: the list of alert types covers every event an App Notification can have."""

	def test_every_alert_type_of_a_notification_has_a_preference(self):
		options = frappe.get_meta("App Notification").get_field("event").options.split("\n")
		self.assertEqual(list(prefs.EVENTS), options)


class TestChannels(PreferenceCase):
	"""SOS-P7-12: In the app, By email, Both and Off, each of them for one alert type."""

	def test_with_no_choice_made_an_alert_is_in_the_app_only(self):
		_lead, names = self.assign()
		self.assertEqual(len(names), 1)
		self.assertEqual(prefs.channel_for(self.agent, "Lead assigned"), prefs.IN_APP)
		self.assertEqual(self.row(names[0]).show_in_app, 1)
		self.assertFalse(self.row(names[0]).email_status)
		self.assertEqual(self.mailbox.sent, [])
		self.assertEqual(notifications.unread_for(self.agent)["unread"], 1)

	def test_by_email_sends_the_email_and_leaves_the_bell_empty(self):
		self.choose(self.agent, Lead_assigned=prefs.BY_EMAIL)
		_lead, names = self.assign()
		self.assertEqual(len(names), 1)
		self.assertEqual(self.row(names[0]).show_in_app, 0)
		self.assertEqual(self.row(names[0]).email_status, prefs.SENT)
		self.assertEqual(len(self.mailbox.to(self.agent)), 1)
		self.assertEqual(notifications.unread_for(self.agent), {"unread": 0, "items": []})

	def test_both_shows_it_in_the_bell_and_sends_the_email(self):
		self.choose(self.agent, Lead_assigned=prefs.BOTH)
		_lead, names = self.assign()
		self.assertEqual(self.row(names[0]).show_in_app, 1)
		self.assertEqual(self.row(names[0]).email_status, prefs.SENT)
		self.assertEqual(len(self.mailbox.to(self.agent)), 1)
		self.assertEqual(notifications.unread_for(self.agent)["unread"], 1)

	def test_off_makes_nothing_and_sends_nothing(self):
		self.choose(self.agent, Lead_assigned=prefs.OFF)
		_lead, names = self.assign()
		self.assertEqual(names, [])
		self.assertEqual(self.mailbox.sent, [])
		self.assertEqual(notifications.unread_for(self.agent)["unread"], 0)

	def test_a_choice_for_one_alert_type_does_not_change_another(self):
		self.choose(self.agent, Lead_assigned=prefs.OFF)
		self.assertEqual(prefs.channel_for(self.agent, "Follow up due"), prefs.IN_APP)
		self.choose(self.agent, Follow_up_due=prefs.BY_EMAIL)
		self.assertEqual(prefs.channel_for(self.agent, "Lead assigned"), prefs.OFF)
		self.assertEqual(prefs.channel_for(self.agent, "Follow up due"), prefs.BY_EMAIL)

	def test_one_persons_choice_changes_nobody_elses(self):
		self.choose(self.agent, Lead_assigned=prefs.OFF)
		self.assertEqual(prefs.channel_for(self.admin, "Lead assigned"), prefs.IN_APP)
		frappe.set_user(self.admin)
		mine = prefs.get_my_preferences()
		frappe.set_user("Administrator")
		self.assertEqual({row["event"]: row["own"] for row in mine["alerts"] if row["own"]}, {})

	def test_a_choice_is_saved_read_back_and_cleared_by_a_blank(self):
		self.choose(self.agent, Site_visit_tomorrow=prefs.BOTH)
		frappe.set_user(self.agent)
		rows = {row["event"]: row for row in prefs.get_my_preferences()["alerts"]}
		self.assertEqual(rows["Site visit tomorrow"]["own"], prefs.BOTH)
		self.assertEqual(rows["Site visit tomorrow"]["channel"], prefs.BOTH)
		prefs.save_my_preferences(alerts={"Site visit tomorrow": ""})
		rows = {row["event"]: row for row in prefs.get_my_preferences()["alerts"]}
		frappe.set_user("Administrator")
		self.assertEqual(rows["Site visit tomorrow"]["own"], "")
		self.assertEqual(rows["Site visit tomorrow"]["channel"], prefs.IN_APP)

	def test_an_unknown_alert_type_or_channel_is_refused(self):
		frappe.set_user(self.agent)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.ValidationError):
			prefs.save_my_preferences(alerts={"Not an alert": prefs.BOTH})
		with self.assertRaises(frappe.ValidationError):
			prefs.save_my_preferences(alerts={"Lead assigned": "Carrier pigeon"})


class TestCompanyDefaults(PreferenceCase):
	"""SOS-P7-12: a Company Admin's defaults, and a person's own choice overriding them."""

	def set_defaults(self, **defaults):
		frappe.set_user(self.admin)
		self.addCleanup(frappe.set_user, "Administrator")
		prefs.save_company_defaults(defaults={k.replace("_", " "): v for k, v in defaults.items()})
		frappe.set_user("Administrator")

	def test_the_company_default_applies_to_a_person_who_has_not_chosen(self):
		self.set_defaults(Lead_assigned=prefs.BOTH)
		self.assertEqual(prefs.channel_for(self.agent, "Lead assigned"), prefs.BOTH)
		_lead, names = self.assign()
		self.assertEqual(self.row(names[0]).email_status, prefs.SENT)
		self.assertEqual(len(self.mailbox.to(self.agent)), 1)

	def test_a_persons_own_choice_overrides_the_company_default(self):
		self.set_defaults(Lead_assigned=prefs.BOTH)
		self.choose(self.agent, Lead_assigned=prefs.IN_APP)
		self.assertEqual(prefs.channel_for(self.agent, "Lead assigned"), prefs.IN_APP)
		_lead, names = self.assign()
		self.assertFalse(self.row(names[0]).email_status)
		self.assertEqual(self.mailbox.sent, [])
		self.choose(self.agent, Lead_assigned="")
		self.assertEqual(prefs.channel_for(self.agent, "Lead assigned"), prefs.BOTH)

	def test_a_blank_default_goes_back_to_the_app_only(self):
		self.set_defaults(Lead_assigned=prefs.OFF)
		self.assertEqual(prefs.company_default("Lead assigned"), prefs.OFF)
		self.set_defaults(Lead_assigned="")
		self.assertEqual(prefs.company_default("Lead assigned"), prefs.IN_APP)

	def test_the_defaults_are_read_back_for_every_alert_type(self):
		self.set_defaults(Mandate_ending=prefs.BY_EMAIL)
		frappe.set_user(self.admin)
		rows = {row["event"]: row["channel"] for row in prefs.get_company_defaults()["alerts"]}
		frappe.set_user("Administrator")
		self.assertEqual(list(rows), list(prefs.EVENTS))
		self.assertEqual(rows["Mandate ending"], prefs.BY_EMAIL)
		self.assertEqual(rows["Lead assigned"], prefs.IN_APP)

	def test_only_a_company_admin_sets_the_defaults(self):
		for who in ("agent", "sales_manager", "channel_partner", "client"):
			as_user(who)
			with self.assertRaises(frappe.PermissionError, msg=who):
				frappe.get_attr("sellos.crm.notification_preferences.save_company_defaults")(defaults={})
		frappe.set_user("Administrator")


class TestQuietHours(PreferenceCase):
	"""SOS-P7-12: no email in quiet hours, India time, one due then goes when they end."""

	def quiet(self, start="22:00", end="07:00"):
		frappe.set_user(self.agent)
		self.addCleanup(frappe.set_user, "Administrator")
		prefs.save_my_preferences(quiet_from=start, quiet_to=end)
		frappe.set_user("Administrator")

	def test_the_window_runs_past_midnight_and_ends_at_its_end_time(self):
		self.quiet()
		for moment, inside in (
			(datetime(2030, 6, 10, 21, 59), False),
			(datetime(2030, 6, 10, 22, 0), True),
			(datetime(2030, 6, 11, 0, 30), True),
			(datetime(2030, 6, 11, 6, 59), True),
			(MORNING, False),
			(NOON, False),
		):
			self.assertEqual(prefs.in_quiet_hours(self.agent, moment), inside, moment)

	def test_a_window_inside_one_day_and_a_person_with_none(self):
		self.quiet("13:00", "15:00")
		self.assertTrue(prefs.in_quiet_hours(self.agent, datetime(2030, 6, 10, 14, 0)))
		self.assertFalse(prefs.in_quiet_hours(self.agent, NOON))
		self.assertFalse(prefs.in_quiet_hours(self.admin, datetime(2030, 6, 10, 14, 0)))

	def test_the_clock_is_india_time_whatever_zone_it_is_given_in(self):
		self.quiet()
		utc_evening = datetime(2030, 6, 10, 17, 0, tzinfo=ZoneInfo("UTC"))  # 22:30 in India
		utc_morning = datetime(2030, 6, 10, 2, 0, tzinfo=ZoneInfo("UTC"))  # 07:30 in India
		self.assertTrue(prefs.in_quiet_hours(self.agent, utc_evening))
		self.assertFalse(prefs.in_quiet_hours(self.agent, utc_morning))

	def test_an_email_due_in_quiet_hours_waits_and_goes_when_they_end(self):
		self.quiet()
		self.choose(self.agent, Lead_assigned=prefs.BOTH)
		with patch.object(prefs, "india_now", return_value=NIGHT):
			_lead, names = self.assign()
		self.assertEqual(self.row(names[0]).email_status, prefs.PENDING)
		self.assertEqual(self.row(names[0]).show_in_app, 1)  # the bell is not held back
		self.assertEqual(self.mailbox.sent, [])
		self.assertEqual(prefs.send_pending(NIGHT), 0)
		self.assertEqual(self.mailbox.sent, [])
		self.assertEqual(prefs.send_pending(MORNING), 1)
		self.assertEqual(len(self.mailbox.to(self.agent)), 1)
		self.assertEqual(self.row(names[0]).email_status, prefs.SENT)
		self.assertIsNotNone(self.row(names[0]).emailed_on)
		self.assertEqual(prefs.send_pending(MORNING), 0)  # sent once
		self.assertEqual(len(self.mailbox.sent), 1)

	def test_quiet_hours_do_not_stop_the_bell(self):
		self.quiet()
		with patch.object(prefs, "india_now", return_value=NIGHT):
			_lead, _names = self.assign()
		self.assertEqual(notifications.unread_for(self.agent)["unread"], 1)
		self.assertEqual(self.mailbox.sent, [])

	def test_both_times_or_neither(self):
		frappe.set_user(self.agent)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.ValidationError):
			prefs.save_my_preferences(quiet_from="22:00", quiet_to="")
		with self.assertRaises(frappe.ValidationError):
			prefs.save_my_preferences(quiet_from="25:00", quiet_to="07:00")
		prefs.save_my_preferences(quiet_from="22:00", quiet_to="07:00")
		self.assertEqual(prefs.get_my_preferences()["quiet_from"], "22:00")
		result = prefs.save_my_preferences(quiet_from="", quiet_to="")
		self.assertEqual((result["quiet_from"], result["quiet_to"]), ("", ""))

	def test_quiet_hours_are_the_persons_own(self):
		self.quiet()
		self.assertEqual(prefs.quiet_hours(self.admin), ("", ""))
		self.assertEqual(prefs.quiet_hours(self.agent), ("22:00", "07:00"))


class TestTheEmail(PreferenceCase):
	"""SOS-P7-12: branding, the record named with no phone number, a link into the web app."""

	def test_the_email_has_the_company_branding_the_record_and_a_web_app_link(self):
		settings = frappe.get_single("SellOS Settings")
		original = (settings.company_name, settings.brand_color)
		self.addCleanup(self.restore_branding, *original)
		settings.company_name = "P712 Realty Co"
		settings.brand_color = "#123ABC"
		settings.save(ignore_permissions=True)
		self.choose(self.agent, Lead_assigned=prefs.BY_EMAIL)
		lead, _names = self.assign("P712 Named Buyer")
		mail = self.mailbox.to(self.agent)[0]
		self.assertIn("P712 Realty Co", mail["subject"])
		self.assertIn("P712 Realty Co", mail["message"])
		self.assertIn("#123ABC", mail["message"])
		self.assertIn("P712 Named Buyer", mail["message"])
		self.assertIn(f"/sellos/crm/leads/{lead}", mail["message"])
		self.assertNotIn("/desk", mail["message"])
		self.assertNotIn("/app/", mail["message"])
		self.assertEqual(mail["reference_doctype"], "App Notification")

	def restore_branding(self, name, colour):
		settings = frappe.get_single("SellOS Settings")
		settings.company_name, settings.brand_color = name, colour
		settings.save(ignore_permissions=True)

	def test_a_phone_number_in_the_text_never_reaches_the_email(self):
		number = phones.in_mobile(next(_SEEDS))
		lead = self.make_lead(assigned_to="agent", name="P712 Phone Buyer")
		self.choose(self.agent, Follow_up_due=prefs.BY_EMAIL)
		self.task(lead, "agent", title=f"call {number} back", due_date="2030-06-10")
		self.assertEqual(notifications.notify_follow_ups(datetime(2030, 6, 10, 9, 0)), 1)
		mail = self.mailbox.to(self.agent)[0]
		self.assertIn("P712 Phone Buyer", mail["message"])
		for form in (number, number[-10:], number[-5:]):
			self.assertNotIn(form, mail["message"])
			self.assertNotIn(form, mail["subject"])

	def test_the_text_is_escaped(self):
		self.choose(self.agent, Lead_assigned=prefs.BY_EMAIL)
		notification = frappe.get_doc(
			{
				"doctype": "App Notification",
				"recipient": self.agent,
				"event": "Lead assigned",
				"title": "P712 <script>x</script>",
				"email_status": prefs.PENDING,
			}
		).insert(ignore_permissions=True)
		prefs.deliver(notification)
		self.assertNotIn("<script>", self.mailbox.to(self.agent)[0]["message"])

	def test_an_alert_with_no_record_links_to_the_start_of_the_web_app(self):
		self.choose(self.agent, Mandate_ending=prefs.BY_EMAIL)
		notifications.notify(self.agent, "Mandate ending", "P712 Mandate ends soon")
		mail = self.mailbox.to(self.agent)[0]
		self.assertIn("/sellos", mail["message"])
		self.assertNotIn("/desk", mail["message"])

	def test_a_partner_is_sent_to_their_own_area(self):
		partner = email("channel_partner")
		self.assertTrue(prefs.record_url(partner, "LEAD-1").endswith("/sellos/partner/leads/LEAD-1"))
		self.assertTrue(prefs.record_url(self.agent, "LEAD-1").endswith("/sellos/crm/leads/LEAD-1"))

	def test_no_email_goes_when_the_site_has_no_outgoing_account(self):
		self.choose(self.agent, Lead_assigned=prefs.BOTH)
		with patch("sellos.access.users.mail_ready", return_value=False):
			_lead, names = self.assign()
		self.assertEqual(self.row(names[0]).email_status, prefs.NOT_SENT)
		self.assertEqual(self.mailbox.sent, [])
		self.assertEqual(notifications.unread_for(self.agent)["unread"], 1)


class TestRecordVisibility(PreferenceCase):
	"""SOS-P7-12: a user never gets an email about a record they may not see."""

	def test_nothing_is_made_or_emailed_for_a_lead_the_recipient_may_not_see(self):
		self.choose(self.agent, Lead_assigned=prefs.BOTH)
		lead = self.make_lead(assigned_to="channel_partner", name="P712 Hidden Buyer")
		self.assertEqual(notifications.notify(self.agent, "Lead assigned", "Hidden", lead=lead), None)
		self.assertEqual(self.mailbox.to(self.agent), [])

	def test_a_waiting_email_is_dropped_when_the_lead_is_no_longer_theirs(self):
		frappe.set_user(self.agent)
		self.addCleanup(frappe.set_user, "Administrator")
		prefs.save_my_preferences(alerts={"Lead assigned": prefs.BOTH}, quiet_from="22:00", quiet_to="07:00")
		frappe.set_user("Administrator")
		with patch.object(prefs, "india_now", return_value=NIGHT):
			lead, names = self.assign("P712 Moved Buyer")
		self.assertEqual(self.row(names[0]).email_status, prefs.PENDING)
		frappe.db.set_value("Lead", lead, "assigned_to", email("channel_partner"), update_modified=False)
		self.assertFalse(notifications.can_see_lead(self.agent, lead))
		self.assertEqual(prefs.send_pending(MORNING), 0)
		self.assertEqual(self.row(names[0]).email_status, prefs.NOT_SENT)
		self.assertEqual(self.mailbox.sent, [])

	def test_a_waiting_email_is_dropped_when_the_person_no_longer_wants_email(self):
		self.choose(self.agent, Lead_assigned=prefs.BOTH)
		frappe.set_user(self.agent)
		self.addCleanup(frappe.set_user, "Administrator")
		prefs.save_my_preferences(quiet_from="22:00", quiet_to="07:00")
		frappe.set_user("Administrator")
		with patch.object(prefs, "india_now", return_value=NIGHT):
			_lead, names = self.assign("P712 Changed Mind")
		self.choose(self.agent, Lead_assigned=prefs.IN_APP)
		self.assertEqual(prefs.send_pending(MORNING), 0)
		self.assertEqual(self.row(names[0]).email_status, prefs.NOT_SENT)
		self.assertEqual(self.mailbox.sent, [])

	def test_a_reassigned_away_notice_emails_nothing_about_the_lead(self):
		lead = self.make_lead(assigned_to="agent", name="P712 Secret Buyer")
		self.choose(self.agent, Lead_reassigned_away=prefs.BY_EMAIL)
		as_user("company_admin")
		api.reassign_lead(lead, email("channel_partner"))
		frappe.set_user("Administrator")
		mail = self.mailbox.to(self.agent)[0]
		self.assertNotIn("Secret", mail["message"])
		self.assertNotIn(lead, mail["message"])
