"""SOS-FIX-LISTS: small fixes to the Site visits, Call queue, Deals and Sellers lists."""

import frappe
from frappe.tests import UnitTestCase

from sellos.crm import pipeline
from sellos.crm.test_crm import as_user
from sellos.crm.test_p1_26_today import TodayCase
from sellos.telephony import queue
from sellos.testing import demo_crm, demo_sales


class TestCallQueueLeavesOutClosedLeads(TodayCase):
	"""SOS-FIX-LISTS: the Call queue leaves out Closed won and Closed lost leads."""

	def test_closed_leads_are_not_queued_and_open_ones_are(self):
		open_lead = self.lead_for(self.agent, "FL Open", stage=pipeline.QUALIFIED)
		won = self.lead_for(self.agent, "FL Won", stage=pipeline.CLOSED_WON)
		lost = self.lead_for(self.agent, "FL Lost", stage=pipeline.CLOSED_LOST)
		as_user("agent")
		queued = [row["lead"] for row in queue.caller_queue()]
		self.assertIn(open_lead, queued)
		self.assertNotIn(won, queued)
		self.assertNotIn(lost, queued)
		self.assertEqual(frappe.db.get_value("Lead", won, "stage"), pipeline.CLOSED_WON)


class TestSeededStageAndConsentAgree(UnitTestCase):
	"""SOS-FIX-LISTS: a lead on Consent pending is seeded with no live consent, and no consent count changes."""

	def test_consent_pending_leads_wait_for_consent(self):
		stages = ["Consent pending", "Qualified", "Consent pending", "New", "Contacted", "Closed won"]
		kinds = ["consented", "unknown", "optedout", "expired", "dnd", "unknown"]
		before = sorted(kinds)
		demo_crm.align_consent_with_stage(stages, kinds)
		for stage, kind in zip(stages, kinds, strict=True):
			if stage == "Consent pending":
				self.assertIn(kind, ("unknown", "expired"))
		self.assertEqual(sorted(kinds), before)

	def test_the_demo_plan_has_no_consent_pending_lead_with_consent(self):
		stages = demo_crm._expand(demo_crm.STAGE_COUNTS)
		kinds = demo_crm._expand(demo_crm.CONSENT_COUNTS)
		demo_crm.align_consent_with_stage(stages, kinds)
		pending = {k for s, k in zip(stages, kinds, strict=True) if s == "Consent pending"}
		self.assertLessEqual(pending, {"unknown", "expired"})


class TestSeededSiteVisitsNameTheProject(UnitTestCase):
	"""SOS-FIX-LISTS: a seeded lead names its project, never the record code such as PRJ-00510."""

	def test_requirements_use_the_project_name(self):
		import random

		projects = [{"name": "PRJ-00510", "project_name": "Marine Crest", "locality": "Thane"}]
		rng = random.Random(7)
		named = {demo_crm._requirements(rng, "bom", projects, 10)["project"] for _ in range(40)}
		self.assertIn("Marine Crest", named)
		self.assertLessEqual(named, {"", "Marine Crest"})


class TestSellerSeedLastActivity(UnitTestCase):
	"""SOS-FIX-LISTS: the sellers' last activity is spread out, not all Never."""

	def test_last_activity_values_are_spread(self):
		days = [
			demo_sales.seller_activity_days_ago({"phone_seed": seed, "created_days": 90})
			for seed in range(1, 41)
		]
		never = [d for d in days if d is None]
		self.assertTrue(never)
		self.assertLess(len(never), len(days) // 3)
		self.assertGreaterEqual(len({d for d in days if d is not None}), 10)

	def test_a_young_lead_is_not_called_before_it_was_made(self):
		self.assertEqual(demo_sales.seller_activity_days_ago({"phone_seed": 8, "created_days": 3}), 2)
