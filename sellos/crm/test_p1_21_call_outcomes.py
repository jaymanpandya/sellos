"""SOS-P1-21: call outcomes, logging a call by hand, the follow up rule, the suggested stage and the lost reason."""

import frappe
from frappe.utils import add_days, now_datetime

from sellos.config import setup_wizard
from sellos.crm import api, call_outcomes, pipeline
from sellos.crm.test_crm import CrmCase, as_user, email
from sellos.tests import ui_fixtures

STORY_OUTCOMES = {
	"Interested": ("Qualified", 0),
	"Call back later": ("", 1),
	"Not reachable": ("", 1),
	"Busy": ("", 1),
	"Wrong number": ("Closed lost", 0),
	"Not interested": ("Closed lost", 0),
	"Site visit booked": ("Site visit booked", 0),
}


def tomorrow():
	return add_days(now_datetime(), 1).strftime("%Y-%m-%d %H:%M:%S")


class CallCase(CrmCase):
	def setUp(self):
		super().setUp()
		call_outcomes.ensure_defaults()

	def agent_lead(self):
		_, lead = self.make_lead("agent", assigned_to=email("agent"))
		return lead

	def calls(self, lead):
		return frappe.get_all(
			"Lead Activity",
			filters={"lead": lead, "activity_type": "Call"},
			fields=["name", "outcome", "notes", "duration_seconds", "follow_up"],
		)


class TestTheLists(CallCase):
	"""SOS-P1-21: the seven outcomes, the lost reasons and who edits them."""

	def test_the_seven_outcomes_in_the_story_are_there_with_their_rules(self):
		as_user("agent")
		listed = {o["name"]: o for o in api.list_call_outcomes()["outcomes"]}
		self.assertEqual(set(listed), set(STORY_OUTCOMES))
		for name, (stage, follow_up) in STORY_OUTCOMES.items():
			self.assertEqual(listed[name]["suggested_stage"], stage, name)
			self.assertEqual(listed[name]["needs_follow_up"], follow_up, name)
			self.assertEqual(listed[name]["enabled"], 1, name)

	def test_defaults_are_safe_to_run_again_and_keep_a_company_admins_edits(self):
		as_user("company_admin")
		api.save_call_outcome("Busy", {"needs_follow_up": 0, "suggested_stage": "Nurture"})
		frappe.set_user("Administrator")
		self.assertEqual(call_outcomes.ensure_defaults(), {"outcomes": [], "reasons": []})
		busy = frappe.db.get_value(
			"Call Outcome", "Busy", ["needs_follow_up", "suggested_stage"], as_dict=True
		)
		self.assertEqual((busy.needs_follow_up, busy.suggested_stage), (0, "Nurture"))

	def test_a_company_admin_adds_changes_and_disables_outcomes_and_reasons(self):
		as_user("company_admin")
		made = api.save_call_outcome(
			values={
				"outcome_name": "  P121 Left   message ",
				"needs_follow_up": 1,
				"suggested_stage": "Contacted",
			}
		)
		self.assertEqual(
			(made["name"], made["needs_follow_up"], made["suggested_stage"]),
			("P121 Left message", 1, "Contacted"),
		)
		api.save_call_outcome(made["name"], {"enabled": 0, "suggested_stage": ""})
		self.assertNotIn(made["name"], [o["name"] for o in api.list_call_outcomes()["outcomes"]])
		listed = {o["name"]: o for o in api.list_call_outcomes(include_disabled=1)["outcomes"]}
		self.assertEqual((listed[made["name"]]["enabled"], listed[made["name"]]["suggested_stage"]), (0, ""))
		reason = api.save_lost_reason(values={"reason_name": "P121 Moved city"})
		api.save_lost_reason(reason["name"], {"enabled": 0})
		self.assertNotIn(reason["name"], [r["name"] for r in api.list_lost_reasons()["reasons"]])
		self.assertIn(
			reason["name"], [r["name"] for r in api.list_lost_reasons(include_disabled=1)["reasons"]]
		)

	def test_an_agent_reads_the_lists_and_changes_none_of_them(self):
		as_user("agent")
		self.assertTrue(api.list_call_outcomes()["outcomes"])
		self.assertFalse(api.list_call_outcomes()["can_manage"])
		self.assertTrue(api.list_lost_reasons()["reasons"])
		for method, args in (
			(api.save_call_outcome, {"values": {"outcome_name": "P121 Agent Outcome"}}),
			(api.delete_call_outcome, {"name": "Busy"}),
			(api.save_lost_reason, {"values": {"reason_name": "P121 Agent Reason"}}),
			(api.delete_lost_reason, {"name": "Other"}),
		):
			with self.assertRaises(frappe.PermissionError):
				method(**args)

	def test_an_outcome_in_use_or_a_standard_one_is_not_deleted_but_a_spare_one_is(self):
		lead = self.agent_lead()
		api.log_call(lead, "Interested")
		as_user("company_admin")
		with self.assertRaises(frappe.ValidationError):
			api.delete_call_outcome("Interested")
		with self.assertRaises(frappe.ValidationError):
			api.delete_call_outcome("Busy")  # standard
		with self.assertRaises(frappe.ValidationError):
			api.delete_lost_reason("Other")
		spare = api.save_call_outcome(values={"outcome_name": "P121 Spare"})
		self.assertEqual(api.delete_call_outcome(spare["name"]), {"deleted": "P121 Spare"})
		self.assertFalse(frappe.db.exists("Call Outcome", "P121 Spare"))

	def test_an_outcome_keeps_its_name(self):
		as_user("company_admin")
		doc = frappe.get_doc("Call Outcome", "Busy")
		doc.outcome_name = "Engaged"
		with self.assertRaises(frappe.ValidationError):
			doc.save()


class TestLoggingACall(CallCase):
	"""SOS-P1-21: a call is recorded as a Call activity with its outcome, notes and duration."""

	def test_a_call_is_recorded_on_the_lead_with_outcome_notes_and_duration(self):
		lead = self.agent_lead()
		result = api.log_call(lead, "Interested", notes="Wants a 3 BHK", duration_seconds=125)
		self.assertIsNone(result["follow_up"])
		self.assertIsNone(result["move"])
		row = frappe.db.get_value(
			"Lead Activity",
			result["activity"],
			["lead", "activity_type", "outcome", "notes", "duration_seconds", "owner"],
			as_dict=True,
		)
		self.assertEqual(
			(row.lead, row.activity_type, row.outcome, row.notes, row.duration_seconds, row.owner),
			(lead, "Call", "Interested", "Wants a 3 BHK", 125, email("agent")),
		)
		shown = next(i for i in api.get_lead(lead)["timeline"] if i["kind"] == "activity")
		self.assertEqual(
			(shown["outcome"], shown["duration_seconds"], shown["title"]), ("Interested", 125, "Call")
		)

	def test_an_outcome_must_be_an_enabled_one_from_the_list(self):
		lead = self.agent_lead()
		for outcome in (None, "", "Made up outcome"):
			with self.assertRaises(frappe.ValidationError):
				api.log_call(lead, outcome)
		as_user("company_admin")
		api.save_call_outcome("Interested", {"enabled": 0})
		as_user("agent")
		with self.assertRaises(frappe.ValidationError):
			api.log_call(lead, "Interested")
		self.assertEqual(self.calls(lead), [])

	def test_a_negative_duration_is_refused_and_nothing_is_written(self):
		lead = self.agent_lead()
		with self.assertRaises(frappe.ValidationError):
			api.log_call(lead, "Interested", duration_seconds=-5)
		self.assertEqual(self.calls(lead), [])

	def test_a_channel_partner_and_an_agent_without_the_lead_log_nothing(self):
		lead = self.agent_lead()
		as_user("channel_partner")
		with self.assertRaises(frappe.PermissionError):
			api.log_call(lead, "Interested")
		self.assertEqual(self.calls(lead), [])


class TestTheFollowUpRule(CallCase):
	"""SOS-P1-21: an outcome that needs a follow up asks for its date and time and creates the follow up (SOS-P1-22)."""

	def test_an_outcome_that_needs_a_follow_up_is_refused_without_one_and_writes_nothing(self):
		lead = self.agent_lead()
		with self.assertRaises(frappe.MandatoryError):
			api.log_call(lead, "Call back later", notes="Driving")
		self.assertEqual(self.calls(lead), [])
		self.assertEqual(frappe.db.count("Lead Task", {"lead": lead}), 0)

	def test_a_follow_up_in_the_past_is_refused(self):
		lead = self.agent_lead()
		past = add_days(now_datetime(), -1).strftime("%Y-%m-%d %H:%M:%S")
		with self.assertRaises(frappe.ValidationError):
			api.log_call(lead, "Busy", follow_up_at=past)
		self.assertEqual(self.calls(lead), [])

	def test_the_date_and_time_create_a_follow_up_linked_to_the_call(self):
		lead = self.agent_lead()
		when = tomorrow()
		result = api.log_call(lead, "Call back later", notes="After lunch", follow_up_at=when)
		task = frappe.get_doc("Lead Task", result["follow_up"])
		self.assertEqual(
			(
				task.lead,
				task.status,
				task.is_follow_up,
				str(task.due_at),
				str(task.due_date),
				task.assigned_to,
			),
			(lead, "Open", 1, when, when[:10], email("agent")),
		)
		self.assertEqual(frappe.db.get_value("Lead Activity", result["activity"], "follow_up"), task.name)
		item = next(i for i in api.get_lead(lead)["timeline"] if i["kind"] == "task")
		self.assertEqual((item["is_follow_up"], str(item["when"])), (1, when))

	def test_every_outcome_marked_for_a_follow_up_asks_for_one_and_the_others_do_not(self):
		lead = self.agent_lead()
		for name, (_stage, needs) in STORY_OUTCOMES.items():
			if needs:
				with self.assertRaises(frappe.MandatoryError, msg=name):
					api.log_call(lead, name)
			else:
				self.assertIsNone(api.log_call(lead, name)["follow_up"], name)

	def test_a_date_given_for_an_outcome_that_needs_none_creates_no_follow_up(self):
		lead = self.agent_lead()
		self.assertIsNone(api.log_call(lead, "Interested", follow_up_at=tomorrow())["follow_up"])
		self.assertEqual(frappe.db.count("Lead Task", {"lead": lead}), 0)

	def test_a_company_admin_can_make_any_outcome_need_a_follow_up(self):
		as_user("company_admin")
		api.save_call_outcome("Interested", {"needs_follow_up": 1})
		lead = self.agent_lead()
		with self.assertRaises(frappe.MandatoryError):
			api.log_call(lead, "Interested")


class TestTheSuggestedStage(CallCase):
	"""SOS-P1-21: the suggested stage is offered, not forced, whatever the consent status."""

	def test_logging_a_call_never_moves_the_lead_by_itself(self):
		lead = self.agent_lead()
		result = api.log_call(lead, "Interested")
		self.assertIsNone(result["move"])
		self.assertEqual(frappe.db.get_value("Lead", lead, "stage"), "New")
		self.assertEqual(
			api.list_call_outcomes()["outcomes"][0]["suggested_stage"], "Qualified"
		)  # offered, for the screen

	def test_the_agent_may_take_the_suggestion_or_any_other_stage(self):
		lead = self.agent_lead()
		taken = api.log_call(lead, "Interested", stage="Qualified")
		self.assertEqual(taken["move"]["stage"], "Qualified")
		other = api.log_call(lead, "Interested", stage="Negotiation")
		self.assertEqual((other["move"]["previous"], other["move"]["stage"]), ("Qualified", "Negotiation"))
		self.assertEqual(frappe.db.get_value("Lead", lead, "stage"), "Negotiation")

	def test_a_call_can_log_with_no_stage_change_at_all(self):
		lead = self.agent_lead()
		api.move_lead_stage(lead, "Nurture")
		api.log_call(lead, "Interested")
		self.assertEqual(frappe.db.get_value("Lead", lead, "stage"), "Nurture")

	def test_no_consent_status_stops_a_call_or_a_move(self):
		consented = self.agent_lead()
		api.record_consent(consented, "Consent", "https://example.com/evidence/p121")
		opted_out = self.agent_lead()
		api.record_opt_out(opted_out, "Phone call")
		dnd = self.agent_lead()
		api.record_dnd_result(dnd, 1)
		unknown = self.agent_lead()
		for lead in (consented, opted_out, dnd, unknown):
			result = api.log_call(lead, "Interested", stage="Contacted")
			self.assertEqual(result["move"]["stage"], "Contacted", lead)
			self.assertEqual(len(self.calls(lead)), 1, lead)

	def test_a_stage_that_does_not_exist_is_refused_and_the_call_is_not_logged(self):
		lead = self.agent_lead()
		with self.assertRaises(frappe.ValidationError):
			api.log_call(lead, "Interested", stage="Nowhere")
		self.assertEqual(self.calls(lead), [])

	def test_a_stage_deleted_in_the_wizard_leaves_no_suggestion_behind(self):
		as_user("company_admin")
		api.save_call_outcome("Busy", {"suggested_stage": "Nurture"})
		stages = [s for s in pipeline.DEFAULT_STAGES if s["stage_name"] != "Nurture"]
		setup_wizard.save_stages(stages)
		self.assertFalse(frappe.db.exists("Pipeline Stage", "Nurture"))
		self.assertFalse(frappe.db.get_value("Call Outcome", "Busy", "suggested_stage"))


class TestTheLostReason(CallCase):
	"""SOS-P1-21: moving a lead to Closed lost asks for a reason from the list a Company Admin edits."""

	def test_moving_to_closed_lost_without_a_reason_is_refused(self):
		lead = self.agent_lead()
		for reason in (None, "", "Not a reason on the list"):
			with self.assertRaises(frappe.ValidationError):
				api.move_lead_stage(lead, "Closed lost", reason)
		self.assertEqual(frappe.db.get_value("Lead", lead, "stage"), "New")
		self.assertEqual(frappe.db.count("Lead Stage Change", {"parent": lead}), 0)

	def test_a_reason_from_the_list_is_kept_with_the_move(self):
		lead = self.agent_lead()
		result = api.move_lead_stage(lead, "Closed lost", "Budget too low")
		self.assertTrue(result["moved"])
		self.assertEqual(frappe.db.get_value("Lead", lead, "lost_reason"), "Budget too low")
		self.assertEqual(api.get_lead(lead)["lead"]["lost_reason"], "Budget too low")

	def test_a_disabled_reason_is_refused_and_the_list_is_the_company_admins(self):
		as_user("company_admin")
		api.save_lost_reason("Other", {"enabled": 0})
		new = api.save_lost_reason(values={"reason_name": "P121 Chose a rival"})
		lead = self.agent_lead()
		with self.assertRaises(frappe.ValidationError):
			api.move_lead_stage(lead, "Closed lost", "Other")
		api.move_lead_stage(lead, "Closed lost", new["name"])
		self.assertEqual(frappe.db.get_value("Lead", lead, "lost_reason"), new["name"])

	def test_other_stages_need_no_reason_and_leaving_closed_lost_clears_it(self):
		lead = self.agent_lead()
		api.move_lead_stage(lead, "Negotiation")
		api.move_lead_stage(lead, "Closed lost", "Bought elsewhere")
		api.move_lead_stage(lead, "Nurture", "Bought elsewhere")  # a reason for another stage is ignored
		self.assertFalse(frappe.db.get_value("Lead", lead, "lost_reason"))

	def test_a_lost_call_needs_a_reason_and_writes_nothing_without_one(self):
		lead = self.agent_lead()
		with self.assertRaises(frappe.ValidationError):
			api.log_call(lead, "Not interested", stage="Closed lost")
		self.assertEqual(self.calls(lead), [])
		self.assertEqual(frappe.db.get_value("Lead", lead, "stage"), "New")
		result = api.log_call(
			lead, "Not interested", stage="Closed lost", lost_reason="Not interested any more"
		)
		self.assertEqual(result["move"]["stage"], "Closed lost")
		self.assertEqual(frappe.db.get_value("Lead", lead, "lost_reason"), "Not interested any more")

	def test_a_stage_the_company_marks_lost_asks_for_a_reason_by_its_kind_not_its_name(self):
		as_user("company_admin")
		stages = [
			{**s, "stage_type": "Lost" if s["stage_name"] == "Nurture" else s["stage_type"]}
			for s in pipeline.DEFAULT_STAGES
		]
		setup_wizard.save_stages(stages)
		lead = self.agent_lead()
		with self.assertRaises(frappe.ValidationError):
			api.move_lead_stage(lead, "Nurture")
		api.move_lead_stage(lead, "Nurture", "Other")


class TestTheRegressionSeed(CallCase):
	"""SOS-P1-21: the regression data logs two calls through the production API, and runs again safely."""

	def test_the_seed_logs_a_call_and_a_follow_up_by_the_leads_own_agent(self):
		for title in ("Buyer One", "Buyer Two"):
			as_user("agent")
			client = api.save_client(
				values={"client_name": f"{ui_fixtures.REGRESSION_PREFIX}{title}", "client_type": "Buyer"}
			)
			api.save_lead(
				values={"client": client["name"], "source": "Website", "assigned_to": email("agent")}
			)
			frappe.set_user("Administrator")
		ui_fixtures._seed_call_log()
		frappe.set_user("Administrator")
		one = frappe.db.get_value(
			"Lead", {"lead_title": ["like", f"{ui_fixtures.REGRESSION_PREFIX}Buyer One%"]}, "name"
		)
		two = frappe.db.get_value(
			"Lead", {"lead_title": ["like", f"{ui_fixtures.REGRESSION_PREFIX}Buyer Two%"]}, "name"
		)
		first = frappe.get_all(
			"Lead Activity",
			filters={"lead": one},
			fields=["outcome", "duration_seconds", "owner", "activity_type"],
		)
		self.assertEqual(
			[(r.outcome, r.duration_seconds, r.owner, r.activity_type) for r in first],
			[("Interested", 180, email("agent"), "Call")],
		)
		second = frappe.get_all("Lead Activity", filters={"lead": two}, fields=["outcome", "follow_up"])
		self.assertEqual(second[0].outcome, "Call back later")
		self.assertTrue(frappe.db.get_value("Lead Task", second[0].follow_up, "is_follow_up"))
		self.assertEqual(frappe.db.get_value("Lead", one, "stage"), "New")
		ui_fixtures._seed_call_log()  # again: nothing is added
		self.assertEqual(frappe.db.count("Lead Activity", {"lead": ["in", [one, two]]}), 2)

	def test_reset_call_lists_puts_the_lists_back_to_the_standard_ones(self):
		as_user("company_admin")
		api.save_call_outcome(values={"outcome_name": "P121 Extra"})
		api.save_call_outcome("Busy", {"needs_follow_up": 0, "enabled": 0})
		api.save_lost_reason(values={"reason_name": "P121 Extra Reason"})
		frappe.set_user("Administrator")
		result = ui_fixtures.reset_call_lists()
		self.assertEqual(
			result, {"outcomes": len(STORY_OUTCOMES), "reasons": len(call_outcomes.DEFAULT_REASONS)}
		)
		busy = frappe.db.get_value("Call Outcome", "Busy", ["enabled", "needs_follow_up"], as_dict=True)
		self.assertEqual((busy.enabled, busy.needs_follow_up), (1, 1))
