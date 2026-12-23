"""Server side helpers for the Cypress specs. Run with bench execute, never exposed over HTTP.

cy.bench("sellos.tests.ui_fixtures.<name>", {kwargs}) runs one of these and reads the JSON it
returns from the last line of output. A helper that is not finished raises NotImplementedError on
purpose: the spec that needs it then fails loudly instead of passing on nothing.
"""

import json
import random
import sys
from contextlib import contextmanager
from pathlib import Path

import frappe
from frappe.utils import add_days, add_months, add_to_date, get_datetime, now_datetime, today

from sellos.config.company_site import configure_company_site
from sellos.crm import pipeline
from sellos.testing.users import (
	PASSWORD,
	TEST_USERS,
	_ensure_user,
	create_test_users,
	ensure_test_users,
)
from sellos.tests import phones


def _test_users():
	"""Make the role users the way the caller's process allows (SOS-SETUP-25).

	Inside the test runner (frappe.in_test) only create_test_users(), which never commits and queues
	no Contact job (Frappe runs it at once while tests run), so an IntegrationTestCase and every test
	that calls seed_agent_leads or seed_client_with_phone keeps its own transaction. Through bench execute (cy.bench, the gate's
	prepare_clean_site) ensure_test_users(), which commits for the browser's separate process.
	"""
	if frappe.in_test:
		return create_test_users()
	return ensure_test_users()


def ensure_role_user(role):
	"""Create or repair the test user for a role and return how to sign in as them.

	Roles are the keys of TEST_USERS: platform_admin, company_admin, agent, channel_partner,
	client and basic.
	"""
	if role not in TEST_USERS:
		raise ValueError(f"Unknown role {role}. Choose one of {', '.join(TEST_USERS)}.")
	_test_users()
	spec = TEST_USERS[role]
	return {"user": spec["email"], "password": PASSWORD, "full_name": spec["first_name"]}


def fresh_phone(seed=1):
	"""A valid Indian mobile for a spec to type, so a spec never holds a literal number."""
	return {"phone": phones.in_mobile(int(seed))}


def prepare_clean_site():
	"""Leave the test site in the state a provisioned company site is in, with the role users made.

	scripts/run-tests.sh runs this on every gate run, right after it migrates the clean baseline,
	and scripts/prepare-regression.sh runs it before seeding. The baseline itself is only a clean
	migrated install, so this state is always made by code.
	"""
	_configure_company_site()
	_test_users()
	# A baseline must be saved, and bench execute is not a request.
	frappe.db.commit()  # nosemgrep


def _configure_company_site():
	"""Set the site up the way provisioning sets up a real company site.

	It calls sellos.config.company_site.configure_company_site, the code provisioning uses, so the
	test site cannot drift from a real one. (The refusal of every CRM call on a fresh site was not
	a missing setup: the API guard in sellos.access.registry refused declared methods in a process
	that had not imported their module. See load_declared_modules.)
	"""
	configure_company_site()


def set_company_branding(company_name="", logo=""):
	"""Set or clear the company name and logo in SellOS Settings, for the favicon spec."""
	settings = frappe.get_doc("SellOS Settings")
	settings.company_name = company_name or settings.company_name
	settings.logo = logo
	settings.save(ignore_permissions=True)
	frappe.clear_document_cache("SellOS Settings", "SellOS Settings")
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"company_name": settings.company_name, "logo": settings.logo or ""}


def seed_agent_leads():
	"""Make one lead the test agent owns and two they do not. Return {"own": name, "others": [names]}.

	Create them through the same functions the app uses (sellos.crm.api), as the company admin,
	never by inserting rows, so the permissions, the change history and the masking all run.
	The names returned are the client names, which is the text a lead row shows. Each run makes
	new ones, so a spec never finds a lead left by an earlier run.
	"""
	from sellos.crm import api as crm

	_test_users()
	admin = TEST_USERS["company_admin"]["email"]
	agent = TEST_USERS["agent"]["email"]
	tag = frappe.generate_hash(length=6)
	made = {}
	with _as_user(admin):
		for key, owner, seed in (("own", agent, 31), ("other_one", admin, 32), ("other_two", admin, 33)):
			client_name = f"Gate {key.replace('_', ' ').title()} {tag}"
			client = crm.save_client(
				values={"client_name": client_name, "client_type": "Buyer", "phone": phones.in_mobile(seed)}
			)
			crm.save_lead(values={"client": client["name"], "source": "Website", "assigned_to": owner})
			made[key] = client_name
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"own": made["own"], "others": [made["other_one"], made["other_two"]]}


def seed_client_with_phone(seed=21):
	"""Make a client the test agent can read, with a phone number that changes once.

	Create the client and its lead through sellos.crm.api as the company admin, then change the
	phone through the same API so the change history holds the old and the new number. Return
	{"client": name, "client_name": title, "lead": name, "phone_forms": [...]}, where phone_forms is
	sellos.tests.phones.forms(new number) plus forms(old number), new number first.
	"""
	from sellos.crm import api as crm

	_test_users()
	admin = TEST_USERS["company_admin"]["email"]
	agent = TEST_USERS["agent"]["email"]
	seed = int(seed)
	old_number = phones.in_mobile(seed)
	new_number = phones.near_in_mobile(seed)
	client_name = f"Gate Phone {frappe.generate_hash(length=6)}"
	with _as_user(admin):
		client = crm.save_client(
			values={"client_name": client_name, "client_type": "Buyer", "phone": old_number}
		)
		lead = crm.save_lead(values={"client": client["name"], "source": "Website", "assigned_to": agent})
		crm.save_client(name=client["name"], values={"phone": new_number})
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {
		"client": client["name"],
		"client_name": client_name,
		"lead": lead["lead"]["name"],
		"phone_forms": [*phones.forms(new_number), *phones.forms(old_number)],
	}


def seed_consent_leads():
	"""Make one lead the test agent owns for each consent status (SOS-P1-08).

	Built through sellos.crm.api as the company admin, so the records, the status and the change
	history all come from the production code. Returns {status: lead name} for Consented, Unknown,
	Opted out and Registered DND. Each run makes new ones. remove_seeded_leads removes them.
	"""
	from sellos.crm import api as crm

	_test_users()
	admin = TEST_USERS["company_admin"]["email"]
	agent = TEST_USERS["agent"]["email"]
	tag = frappe.generate_hash(length=6)
	made = {}
	with _as_user(admin):
		for seed, status in enumerate(("Consented", "Unknown", "Opted out", "Registered DND"), start=41):
			client = crm.save_client(
				values={
					"client_name": f"Gate Consent {status} {tag}",
					"client_type": "Buyer",
					"phone": phones.in_mobile(seed),
				}
			)
			lead = crm.save_lead(values={"client": client["name"], "source": "Website", "assigned_to": agent})
			name = lead["lead"]["name"]
			if status == "Consented":
				crm.record_consent(name, "Consent", "https://example.com/evidence/form-41")
			elif status == "Opted out":
				crm.record_opt_out(name, "WhatsApp")
			elif status == "Registered DND":
				crm.record_dnd_result(name, 1)
			made[status] = name
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return made


def seed_caller_queue():
	"""The leads the caller queue spec needs (SOS-P2-09), through sellos.crm.api as the company admin. The
	test agent owns one lead in each case: Gate Consent Soon (a live Inquiry, 7 days), Gate Consent Months (a
	live Application, 3 months), Gate Consent Forever (a Consent record, no expiry), Gate Consent Unknown,
	Gate Consent Opted out and Gate Consent Dnd. Returns {key: lead name} and {key: client name}.
	remove_seeded_leads removes them (the names start with Gate Consent)."""
	from sellos.crm import api as crm

	_test_users()
	admin = TEST_USERS["company_admin"]["email"]
	agent = TEST_USERS["agent"]["email"]
	tag = frappe.generate_hash(length=6)
	leads, titles = {}, {}
	with _as_user(admin):
		for seed, key in enumerate(("soon", "months", "forever", "unknown", "opted", "dnd"), start=81):
			title = f"Gate Consent Queue {key.title()} {tag}"
			client = crm.save_client(
				values={"client_name": title, "client_type": "Buyer", "phone": phones.in_mobile(seed)}
			)
			lead = crm.save_lead(values={"client": client["name"], "source": "Website", "assigned_to": agent})
			name = lead["lead"]["name"]
			evidence = "https://example.com/evidence/queue"
			if key == "soon":
				crm.record_consent(name, "Inquiry", evidence)
			elif key == "months":
				crm.record_consent(name, "Application", evidence)
			elif key == "forever":
				crm.record_consent(name, "Consent", evidence)
			elif key == "opted":
				crm.record_opt_out(name, "WhatsApp")
			elif key == "dnd":
				crm.record_dnd_result(name, 1)
			leads[key], titles[key] = name, title
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"leads": leads, "titles": titles}


def seed_board_leads():
	"""Make the leads the pipeline board and list filter spec needs (SOS-P1-24), through sellos.crm.api
	as the company admin. The test agent owns three: Gate Board Agent A (Referral, Qualified, budget up to
	40 lakh, called yesterday), Gate Board Agent B (Website, Qualified, budget up to 60 lakh, opted out) and
	Gate Board Old (Website, New, made 30 days ago with no activity, so it is untouched). The company admin
	owns Gate Board Admin. Returns the client names and the budgets. Each run makes new ones, and
	remove_seeded_leads removes them."""
	from frappe.utils import add_days, now_datetime

	from sellos.crm import api as crm

	_test_users()
	admin = TEST_USERS["company_admin"]["email"]
	agent = TEST_USERS["agent"]["email"]
	tag = frappe.generate_hash(length=6)
	names = {}
	with _as_user(admin):
		for key, owner, seed, source, budget, stage in (
			("agent_a", agent, 51, "Referral", 4000000, "Qualified"),
			("agent_b", agent, 52, "Website", 6000000, "Qualified"),
			("old", agent, 53, "Website", None, None),
			("admin", admin, 54, "Referral", 9000000, None),
		):
			client_name = f"Gate Board {key.replace('_', ' ').title()} {tag}"
			client = crm.save_client(
				values={"client_name": client_name, "client_type": "Buyer", "phone": phones.in_mobile(seed)}
			)
			values = {"client": client["name"], "source": source, "assigned_to": owner}
			if budget:
				values["budget_to"] = budget
			lead = crm.save_lead(values=values)["lead"]["name"]
			if stage:
				crm.move_lead_stage(lead, stage)
			names[key] = (client_name, lead)
		crm.add_activity(names["agent_a"][1], "Call", activity_date=add_days(now_datetime(), -1))
		crm.record_opt_out(names["agent_b"][1], "Phone call")
	frappe.db.set_value(
		"Lead", names["old"][1], "creation", add_days(now_datetime(), -30), update_modified=False
	)
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {
		**{key: value[0] for key, value in names.items()},
		"leads": {key: value[1] for key, value in names.items()},
		"qualified_total": 10000000,
		"agent_name": TEST_USERS["agent"]["first_name"],
		"agent_email": agent,
	}


def reset_follow_up_settings():
	"""Put the untouched days back to the default (tests only, SOS-P1-22): the follow up spec changes the
	company's setting through the screen and restores it here, even when it fails."""
	frappe.db.set_single_value("SellOS Settings", "untouched_days", 0)
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"untouched_days": 3}


def seed_duplicate_clients():
	"""Make what the duplicate spec needs (SOS-P1-16), through sellos.crm.api as the company admin.

	* own: a client with an email whose lead is the test agent's.
	* hidden: a client with an email and a phone whose only lead is the company admin's, so the test
	  agent cannot see it.
	* twin A and B: two clients with a lead each, for the company admin to merge.
	Returns the names, emails, masked numbers and every spelling of the full numbers (which the
	spec checks are never shown to the agent). Each run makes new ones, named so that
	remove_seeded_leads removes them.
	"""
	from sellos.crm import api as crm
	from sellos.crm.base import mask_phone

	_test_users()
	admin = TEST_USERS["company_admin"]["email"]
	agent = TEST_USERS["agent"]["email"]
	tag = frappe.generate_hash(length=6).lower()
	made = {}
	with _as_user(admin):
		for key, assignee, seed in (("own", agent, 71), ("hidden", admin, 72)):
			name = f"Gate {'Own' if key == 'own' else 'Other'} Dup {tag}"
			number = phones.in_mobile(seed)
			client = crm.save_client(
				values={
					"client_name": name,
					"client_type": "Buyer",
					"email": f"dup_{key}_{tag}@example.com",
					"phone": number,
				}
			)
			crm.save_lead(values={"client": client["name"], "source": "Website", "assigned_to": assignee})
			made[f"{key}_name"] = name
			made[f"{key}_email"] = f"dup_{key}_{tag}@example.com"
			made[f"{key}_masked"] = mask_phone(number)
			made[f"{key}_phone_forms"] = phones.forms(number)
		for letter, seed in (("A", 73), ("B", 74)):
			name = f"Gate Own Twin {letter} {tag}"
			client = crm.save_client(
				values={"client_name": name, "client_type": "Buyer", "phone": phones.in_mobile(seed)}
			)
			lead = crm.save_lead(values={"client": client["name"], "source": "Website", "assigned_to": admin})
			crm.add_activity(lead["lead"]["name"], "Call", f"Twin {letter} first call")
			key = f"twin_{letter.lower()}"
			made[f"{key}_name"] = name
			made[f"{key}_client"] = client["name"]
			made[f"{key}_lead"] = lead["lead"]["name"]
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return made


def _remove_shortlists(clients):
	"""The shortlists of these clients, with their homes and history (tests only, SOS-P7-09)."""
	names = frappe.get_all("Shortlist", filters={"client": ["in", clients]}, pluck="name")
	if names:
		frappe.db.delete("Shortlist Item", {"parent": ["in", names]})
		frappe.db.delete("Version", {"ref_doctype": "Shortlist", "docname": ["in", names]})
		frappe.db.delete("Shortlist", {"name": ["in", names]})


def remove_seeded_leads():
	"""Remove what seed_agent_leads and seed_client_with_phone committed (tests only, P1.06A), and the
	Gate Buyer lead leads_by_role.cy.js makes through the form. Its phone comes from fresh_phone with a
	fixed seed, so a lead left behind would meet the next run with a duplicate warning (SOS-P1-16).

	The CRM refuses a delete through the app, so this goes to the tables, and only for the clients
	these two fixtures name. Other tests then see the agent's list as they left it. The specs that seed
	run it in their after hook (SOS-SETUP-24), so it returns what it removed for cy.bench to read.
	"""
	clients = frappe.get_all(
		"Client",
		or_filters=[
			["client_name", "like", "Gate Own %"],
			["client_name", "like", "Gate Other %"],
			["client_name", "like", "Gate Phone %"],
			["client_name", "like", "Gate Consent %"],
			["client_name", "like", "Gate Buyer %"],
			["client_name", "like", "Gate Team %"],
			["client_name", "like", "Gate Board %"],
			["client_name", "like", "Gate Notify %"],
			["client_name", "like", "Gate Assign %"],
			["client_name", "like", "Gate Import %"],
			["client_name", "like", "Gate Today %"],
			["client_name", "like", "Gate Enquiry %"],
			["client_name", "like", "Gate Match %"],
			["client_name", "like", "Gate WhatsApp %"],
			["client_name", "like", "Gate Report Engine %"],  # SOS-P5-01
			["client_name", "like", "Gate Portal Report %"],  # SOS-P5-03
			["client_name", "like", "Gate Seller %"],
			["client_name", "like", "Gate Deal %"],  # SOS-P4-06
		],
		pluck="name",
	)
	return remove_clients(clients)


def remove_clients(clients):
	"""Remove these clients with their leads and everything that follows the leads (tests and the demo seed only).
	The CRM refuses a delete through the app, so this goes to the tables. Returns the counts it removed."""
	if not clients:
		return {"clients": 0, "leads": 0}
	leads = frappe.get_all("Lead", filters={"client": ["in", clients]}, pluck="name")
	_remove_shortlists(clients)  # SOS-P7-09
	_remove_notes(leads)  # SOS-LOOP
	_remove_mandates(leads)  # SOS-P4-05
	_remove_deals(clients)  # SOS-P4-06
	if leads:
		frappe.db.delete("Lead Stage Change", {"parent": ["in", leads]})
		frappe.db.delete("App Notification", {"lead": ["in", leads]})  # SOS-P1-23
		frappe.db.delete("Lead Assignment", {"lead": ["in", leads]})  # SOS-P1-19
	for doctype in (
		"Lead Activity",
		"Lead Task",
		"Site Visit",
		"Consent Record",
		"WhatsApp Message",
		"WhatsApp Conversation",
		"Consent Check",
		"Response Alert",  # SOS-P5-05
	):
		if leads and frappe.get_meta(doctype).has_field("lead"):
			frappe.db.delete(doctype, {"lead": ["in", leads]})
	for doctype, names in (("Lead", leads), ("Client", clients)):
		if names:
			frappe.db.delete("Version", {"ref_doctype": doctype, "docname": ["in", names]})
			frappe.db.delete(doctype, {"name": ["in", names]})
	frappe.db.commit()  # nosemgrep
	return {"clients": len(clients), "leads": len(leads)}


def _remove_notes(leads):
	"""The notes of these leads, their rows and private files (tests and the demo seed only, SOS-LOOP). The app
	refuses a delete, so this goes to the tables."""
	names = frappe.get_all("Record Note", filters={"lead": ["in", leads or [""]]}, pluck="name")
	if not names:
		return
	frappe.db.delete("File", {"attached_to_doctype": "Record Note", "attached_to_name": ["in", names]})
	frappe.db.delete("Record Note File", {"parent": ["in", names]})
	frappe.db.delete("Version", {"ref_doctype": "Record Note", "docname": ["in", names]})
	frappe.db.delete("Record Note", {"name": ["in", names]})


def _remove_mandates(leads):
	"""The mandates of the gate sellers, their dossier rows and private files (tests only, SOS-P4-05). The app
	refuses a delete, so this goes to the tables."""
	names = frappe.get_all("Mandate", filters={"lead": ["in", leads or [""]]}, pluck="name")
	if not names:
		return
	frappe.db.delete("File", {"attached_to_doctype": "Mandate", "attached_to_name": ["in", names]})
	for doctype in ("Mandate Dossier Item", "Mandate Dossier View", "Mandate Renewal"):
		frappe.db.delete(doctype, {"parent": ["in", names]})
	frappe.db.delete("Version", {"ref_doctype": "Mandate", "docname": ["in", names]})
	frappe.db.delete("Mandate", {"name": ["in", names]})


def _remove_deals(clients):
	"""The deals of the gate clients and the properties the deal spec made (tests only, SOS-P4-06). The app refuses
	a delete, so this goes to the tables."""
	names = frappe.get_all("Deal", filters={"client": ["in", clients or [""]]}, pluck="name")
	if names:
		payouts = frappe.get_all(
			"Commission Payout", filters={"deal": ["in", names]}, pluck="name"
		)  # SOS-P7-04
		if payouts:
			frappe.db.delete("Version", {"ref_doctype": "Commission Payout", "docname": ["in", payouts]})
			frappe.db.delete("Commission Payout", {"name": ["in", payouts]})
		frappe.db.delete("Commission Split", {"parent": ["in", names]})
		frappe.db.delete("Version", {"ref_doctype": "Deal", "docname": ["in", names]})
		frappe.db.delete("Deal", {"name": ["in", names]})
	properties = frappe.get_all("Property", filters={"title": ["like", "Gate Deal %"]}, pluck="name")
	if properties:
		frappe.db.delete("Inventory Status Change", {"parent": ["in", properties]})
		frappe.db.delete("Version", {"ref_doctype": "Property", "docname": ["in", properties]})
		frappe.db.delete("Property", {"name": ["in", properties]})


def _remove_notifications_of_test_users():
	emails = [spec["email"] for spec in TEST_USERS.values()]
	frappe.db.delete("App Notification", {"recipient": ["in", emails]})


def seed_notifications():
	"""Make the notifications the bell spec needs (SOS-P1-23), through sellos.crm.api, so each one is the
	one the production code made. The test agent is given Gate Notify A and then Gate Notify B by the
	company admin (two Lead assigned notifications, B the newer). The test agent then gives the company
	admin Gate Notify C, which notifies the admin and not the agent. Returns the client names and leads.
	Every notification of the test users is cleared first. remove_gate_notifications removes what this makes."""
	from sellos.crm import api as crm

	_test_users()
	admin = TEST_USERS["company_admin"]["email"]
	agent = TEST_USERS["agent"]["email"]
	_remove_notifications_of_test_users()
	tag = frappe.generate_hash(length=6)
	made = {}
	for key, maker, assignee, seed in (
		("a", admin, agent, 61),
		("b", admin, agent, 62),
		("c", agent, admin, 63),
	):
		name = f"Gate Notify {key.upper()} {tag}"
		with _as_user(maker):
			client = crm.save_client(
				values={"client_name": name, "client_type": "Buyer", "phone": phones.in_mobile(seed)}
			)
			lead = crm.save_lead(
				values={"client": client["name"], "source": "Website", "assigned_to": assignee}
			)
		made[key] = {"client_name": name, "lead": lead["lead"]["name"]}
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return made


def reassign_gate_notify_lead(lead):
	"""As the company admin, give a seeded lead to the test channel partner (SOS-P1-23), so its agent loses
	it and is told it was reassigned away."""
	from sellos.crm import api as crm

	with _as_user(TEST_USERS["company_admin"]["email"]):
		crm.reassign_lead(lead, TEST_USERS["channel_partner"]["email"])
	frappe.db.commit()  # nosemgrep
	return {"lead": lead}


def remove_gate_notifications():
	"""Remove what seed_notifications committed (tests only, SOS-P1-23): the leads, and every
	notification of the test users."""
	removed = remove_seeded_leads()
	_remove_notifications_of_test_users()
	frappe.db.commit()  # nosemgrep
	return removed


def remove_gate_notification_preferences():
	"""Remove what the notification settings spec saved (tests only, SOS-P7-12): every alert choice and
	every quiet hours row of the test users, and the company's defaults. Preferences are settings, not CRM
	records, so they are deleted from their tables."""
	emails = [spec["email"] for spec in TEST_USERS.values()]
	frappe.db.delete("Notification Preference", {"user": ["in", emails]})
	frappe.db.delete("Notification Quiet Hours", {"user": ["in", emails]})
	frappe.db.delete("Notification Default")
	frappe.db.commit()  # nosemgrep
	return True


def remove_gate_lead_sources():
	"""Remove what the lead source spec committed (tests only, SOS-P1-20): its clients, their leads and
	the sources named Gate Source. The CRM refuses a delete through the app, so this goes to the tables."""
	clients = frappe.get_all("Client", filters={"client_name": ["like", "Gate Source %"]}, pluck="name")
	leads = frappe.get_all("Lead", filters={"client": ["in", clients]}, pluck="name") if clients else []
	if leads:
		frappe.db.delete("Lead Stage Change", {"parent": ["in", leads]})
	for doctype, names in (("Lead", leads), ("Client", clients)):
		if names:
			frappe.db.delete("Version", {"ref_doctype": doctype, "docname": ["in", names]})
			frappe.db.delete(doctype, {"name": ["in", names]})
	sources = frappe.get_all("Lead Source", filters={"name": ["like", "Gate Source %"]}, pluck="name")
	if sources:
		frappe.db.delete("Version", {"ref_doctype": "Lead Source", "docname": ["in", sources]})
		frappe.db.delete("Lead Source", {"name": ["in", sources]})
	frappe.db.commit()  # nosemgrep
	return {"clients": len(clients), "leads": len(leads), "sources": len(sources)}


WIZARD_USER_PREFIX = "wizard_spec_"


def reset_setup_wizard(company_name="Pandya Realtors"):
	"""Put the setup wizard back to not started, for the P1.03 spec (and to clean up after it).

	It clears the wizard's progress, the brand colour and logo, the pipeline stages and any user the
	spec made (email starting wizard_spec_), and puts the company name back. Tests only: the app
	itself never deletes a user or a stage this way.
	"""
	settings = frappe.get_doc("SellOS Settings")
	settings.update(
		{
			"company_name": company_name,
			"setup_steps_done": "",
			"setup_complete": 0,
			"brand_color": "",
			"logo": "",
			"contact_phone": "",
			"contact_email": "",
			"city": "",
			"address": "",
		}
	)
	settings.save(ignore_permissions=True)
	# SOS-P1-07: every lead has a stage, so the stages go back to the eleven and a lead whose stage was
	# renamed or removed goes back to New.
	# SOS-P4-04: only the Buyer stages. Deleting the Seller stages too left the seller pipeline empty for every
	# spec that ran after this one (the gate runs the affected specs before the changed ones).
	frappe.db.delete("Pipeline Stage", {"pipeline": pipeline.BUYER})
	pipeline.ensure_default_stages()
	pipeline.ensure_default_stages(pipeline.SELLER)
	frappe.db.sql(
		"update `tabLead` set stage = %s where pipeline = %s"
		" and (stage is null or stage not in (select name from `tabPipeline Stage`))",
		(pipeline.first_stage(), pipeline.BUYER),
	)
	frappe.db.delete("File", {"attached_to_doctype": "SellOS Settings"})
	for email in frappe.get_all("User", filters={"name": ["like", f"{WIZARD_USER_PREFIX}%"]}, pluck="name"):
		frappe.delete_doc("User", email, force=True, ignore_permissions=True)
	frappe.clear_document_cache("SellOS Settings", "SellOS Settings")
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"reset": True}


def setup_wizard_result():
	"""Read back what the wizard saved, for the P1.03 spec."""
	settings = frappe.get_doc("SellOS Settings")
	email = frappe.get_all("User", filters={"name": ["like", f"{WIZARD_USER_PREFIX}%"]}, pluck="name")
	return {
		"company_name": settings.company_name,
		"city": settings.city,
		"brand_color": settings.brand_color,
		"logo": settings.logo or "",
		"complete": bool(settings.setup_complete),
		"stages": frappe.get_all(
			"Pipeline Stage", filters={"pipeline": pipeline.BUYER}, pluck="name", order_by="position asc"
		),
		"users": {e: sorted(frappe.get_roles(e)) for e in email},
	}


def end_support_grant_now(minutes_ago=5):
	"""Make the newest support grant of the test platform admin run out, as time passing would (P1.13).

	It moves the grant's start and expiry into the past and leaves its status Active, so the spec shows
	that access ends at expiry without the scheduler. Tests only: the app never edits a grant.
	"""
	support_user = TEST_USERS["platform_admin"]["email"]
	name = frappe.db.get_value(
		"Support Grant", {"support_user": support_user}, "name", order_by="creation desc"
	)
	if not name:
		raise ValueError("There is no support grant to end.")
	start = add_to_date(now_datetime(), minutes=-(int(minutes_ago) + 60))
	frappe.db.set_value(
		"Support Grant",
		name,
		{"starts_at": start, "expires_at": add_to_date(start, minutes=60)},
		update_modified=False,
	)
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"grant": name}


def remove_support_grants():
	"""Remove every support grant and log line on the test site (tests only, P1.13).

	The app never deletes them, so this goes to the tables. A spec that grants access runs it in its
	after hook, so a grant never stays active for the backend tests that run next (SOS-SETUP-24).
	"""
	frappe.db.delete("Support Access Log")
	frappe.db.delete("Version", {"ref_doctype": "Support Grant"})
	frappe.db.delete("Support Grant")
	frappe.db.commit()  # nosemgrep
	return {"removed": True}


TELEPHONY_FAKE_ID = "FAKEOK-REGRESSION"
TELEPHONY_FAKE_TOKEN = "regression-telephony-token"
TELEPHONY_SEED = 2201


def landline_022(seed):
	"""A 022 number for a seed: 022 and the last eight digits of the seed's fake mobile number."""
	return "022" + phones.in_mobile(seed)[-8:]


def use_fake_telephony_provider(on=True):
	"""Make the test site's Telephony Settings talk to the fake provider, or stop (SOS-P2-01).

	The provider is a hidden field of Telephony Settings, read from the database so the web server
	sees the change at once. The real provider is never called from a test site, so a spec that
	presses Test connection turns the fake on first.
	"""
	frappe.db.set_single_value("Telephony Settings", "provider", "fake" if on else "")
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"fake_provider": bool(on)}


def telephony_landline():
	"""A 022 number for a browser spec to type, so the spec holds no number of its own (SOS-P2-01)."""
	number = landline_022(TELEPHONY_SEED)
	stored = phones.in_mobile(TELEPHONY_SEED)[:3] + "22" + number[-8:]
	return {"number": number, "stored": stored}


def remove_telephony_settings():
	"""Clear the saved Telephony Settings, keys and fake provider included (tests only, SOS-P2-01).

	The keys sit in the encrypted password table, so a spec that saves them runs this in its after
	hook and no key stays on the site for the backend tests that run next. The caches are cleared
	too, because the web server is another process and would otherwise keep the old values.
	"""
	frappe.db.delete("__Auth", {"doctype": "Telephony Settings"})
	frappe.db.delete("Singles", {"doctype": "Telephony Settings"})
	frappe.db.delete("Version", {"ref_doctype": "Telephony Settings"})
	frappe.db.commit()  # nosemgrep
	frappe.clear_document_cache("Telephony Settings", "Telephony Settings")
	frappe.clear_cache(doctype="Telephony Settings")
	return {"removed": True}


CONTROL_TENANT_TABLES = (
	"Payment Failure",
	"Payment",
	"Invoice",
	"Subscription",
	"Company Usage",
	"Provisioning Job",
)


def remove_control_tenants(tenant_ids):
	"""Remove named test companies (Tenant rows with their jobs, usage, subscriptions and invoices) from a control
	site, and nothing else (Jayman, 22 December 2026: zzregtest and zzfailtest on sosctl). The app never deletes a
	tenant, so this goes to the tables. It refuses a site that is not a control site, a tenant that is not there,
	and a tenant that has a site on this bench. Returns {"removed": {table: rows}}."""
	if not frappe.conf.get("sellos_control_site"):
		raise ValueError("Only a control site.")
	from sellos.provisioning import tenant_sites

	removed = {}
	for tenant_id in tenant_ids:
		if not frappe.db.exists("Tenant", tenant_id):
			raise ValueError(f"No tenant {tenant_id}.")
		if tenant_sites.names(tenant_id)[0] in frappe.utils.get_sites():
			raise ValueError(f"Tenant {tenant_id} has a site on this bench: use scripts/tenant-site.sh.")
		for doctype in CONTROL_TENANT_TABLES:
			names = frappe.get_all(doctype, filters={"tenant": tenant_id}, pluck="name")
			if names:
				frappe.db.delete("Version", {"ref_doctype": doctype, "docname": ["in", names]})
				frappe.db.delete(doctype, {"name": ["in", names]})
				removed[doctype] = removed.get(doctype, 0) + len(names)
		frappe.db.delete("Version", {"ref_doctype": "Tenant", "docname": tenant_id})
		frappe.db.delete("Tenant", {"name": tenant_id})
		removed["Tenant"] = removed.get("Tenant", 0) + 1
	frappe.db.commit()  # nosemgrep
	return {"removed": removed}


def remove_control_records():
	"""Remove every Tenant, Plan and Provisioning Job on the test site (tests only, P1.01).

	The app never deletes them, so this goes to the tables. A spec that creates tenants runs it in its
	before and after hooks, so no tenant stays behind for the backend tests that run next.
	"""
	for doctype in (
		"Company Usage",
		"Payment",
		"Invoice",
		"Subscription",
		"Coupon",
		"Provisioning Job",
		"Tenant",
		"Plan",
	):
		frappe.db.delete("Version", {"ref_doctype": doctype})
		frappe.db.delete(doctype)
	frappe.db.commit()  # nosemgrep
	return {"removed": True}


# --- Seeding a real site without touching its users (Jayman, 22 December 2026) ------------------------------
# On sosbom and sosctl the users are real accounts (jayman.pandya+sos_test_agent@gmail.com and so on). The seed
# finds them by their existing addresses, never creates a user, never sets or changes a password, and lists what
# it could not do. The old behaviour (it makes the example.com users) stays for throwaway test sites.

REAL_SITE_PREFIX = "sellos_tenant_demo"


def _create_users_default(site=None):
	"""The seed may make users on every site except a demo site (sellos_tenant_demo...), whose users are real."""
	return not (site or frappe.local.site).startswith(REAL_SITE_PREFIX)


class _SeedUsers:
	"""What the seed did about users on a site where it may not make any."""

	def __init__(self):
		self.mapped = {}
		self.unresolved = []
		self.skipped = []
		self.report = {}


_SEED_USERS = None


def _guarded():
	return _SEED_USERS is not None


def _mapped(email):
	"""The real address of a seed user, or the address itself when the seed makes its own users."""
	return _SEED_USERS.mapped.get(email, email) if _guarded() else email


def _skip_record(what):
	_SEED_USERS.skipped.append(what)


def _existing_user_for(email, roles=()):
	"""The user already on the site that stands for `email`: the address itself, or the one address that is
	local+<name>@anywhere (jayman.pandya+sos_test_agent@gmail.com for sos_test_agent@example.com), or else the first
	enabled user holding the same roles. None when no user fits."""
	if frappe.db.exists("User", email):
		return email
	local = email.split("@")[0].replace("_", "\\_").replace("%", "\\%")
	found = frappe.get_all("User", filters={"name": ["like", f"%+{local}@%"]}, pluck="name")
	if len(found) == 1:
		return found[0]
	if roles:
		holders = frappe.get_all(
			"Has Role",
			filters={
				"role": roles[0],
				"parenttype": "User",
				"parent": ["not in", ["Administrator", "Guest"]],
			},
			pluck="parent",
			order_by="parent",
		)
		holders = [name for name in holders if frappe.db.get_value("User", name, "enabled")]
		if holders:
			return holders[0]
	return None


def _user_snapshot():
	"""name -> (enabled, roles, mobile number, digest of the stored password) of every user, read only. The
	password itself is never held or shown: only a digest of it, to tell that it did not change."""
	from hashlib import sha256

	passwords = dict(
		frappe.db.sql("select name, password from `__Auth` where doctype = 'User' and fieldname = 'password'")
	)
	roles = {}
	for parent, role in frappe.db.sql("select parent, role from `tabHas Role` where parenttype = 'User'"):
		roles.setdefault(parent, []).append(role)
	return {
		row.name: (
			row.enabled,
			tuple(sorted(roles.get(row.name, []))),
			row.mobile_no or "",
			sha256((passwords.get(row.name) or "").encode()).hexdigest(),
		)
		for row in frappe.get_all("User", fields=["name", "enabled", "mobile_no"], limit_page_length=0)
	}


class SeedUserRefused(frappe.ValidationError):
	pass


def _refuse_user_write(*args, **kwargs):
	raise SeedUserRefused("The seed never creates a user or sets a password on this site.")


def _ensure_existing_user(spec, *args, **kwargs):
	"""Stands in for _ensure_user on a real site: a user that exists is left exactly as it is, one that does not
	is listed and not made."""
	email = spec["email"]
	if not frappe.db.exists("User", email):
		_skip_record(f"user {email} (not on this site, not created)")


@contextmanager
def _real_site_users(create_users):
	"""Run the seed so that it finds the site's users by their own addresses and makes none.

	With create_users the old behaviour stays and nothing is guarded. Without it: the example.com addresses of
	TEST_USERS and REGRESSION_AGENTS are swapped for the site's real ones for the length of the run, user
	creation and password setting raise, and the users are compared before and after (a new user or a changed
	password raises and the run rolls back). Yields the _SeedUsers whose report holds what happened."""
	global _SEED_USERS
	if create_users:
		yield None
		return
	from unittest.mock import patch

	from frappe.core.doctype.user.user import User

	state = _SeedUsers()
	originals = []
	for spec in TEST_USERS.values():
		real = _existing_user_for(spec["email"], tuple(spec["roles"]))
		if real:
			state.mapped[spec["email"]] = real
		else:
			state.unresolved.append(spec["email"])
		originals.append((spec, spec["email"]))
		spec["email"] = real or spec["email"]
	for agent in REGRESSION_AGENTS:
		real = _existing_user_for(agent["email"], ("SellOS Agent",))
		if real:
			state.mapped[agent["email"]] = real
		else:
			state.unresolved.append(agent["email"])
		originals.append((agent, agent["email"]))
		agent["email"] = real or agent["email"]
	for email in (
		"regression_manager_two@example.com",
		*[email for email, _, _ in SEEDED_USERS],
		*[email for _, email, _ in PARTNER_FIRM_SEEDS],
	):
		real = _existing_user_for(email)
		if real:
			state.mapped[email] = real
	before = _user_snapshot()
	module = sys.modules[__name__]
	_SEED_USERS = state
	try:
		with (
			patch.object(module, "_ensure_user", _ensure_existing_user),
			patch.object(module, "_test_users", lambda: []),
			patch.object(User, "before_insert", _refuse_user_write, create=True),
			patch("frappe.utils.password.update_password", _refuse_user_write),
			patch("frappe.core.doctype.user.user._update_password", _refuse_user_write, create=True),
		):
			yield state
		after = _user_snapshot()
		created = sorted(set(after) - set(before))
		password_changed = sorted(n for n in before if n in after and before[n][3] != after[n][3])
		if created or password_changed:
			frappe.db.rollback()
			raise SeedUserRefused(
				f"The seed touched users: created {created}, passwords changed {password_changed}"
			)
		changed = sorted(n for n in before if n in after and before[n][:3] != after[n][:3])
		state.report = {
			"users_before": len(before),
			"users_after": len(after),
			"users_created": 0,
			"passwords_set": 0,
			"users_changed": changed,
			"mapped": state.mapped,
			"unresolved": state.unresolved,
			"skipped": state.skipped,
		}
	finally:
		_SEED_USERS = None
		for spec, email in originals:
			spec["email"] = email


# SOS-P6-08: the real micro markets of the Mumbai demo company, which the portal readers search.
REAL_MARKETS_SITE = "sellos_tenant_demobom.localhost"
REAL_MARKETS = ("Bandra", "Khar", "Juhu")
REAL_MARKETS_CITY = "Mumbai"


def _seed_real_markets(admin):
	"""Make Bandra, Khar and Juhu the searched micro markets and archive Regression Market, which is not a
	real place. Safe to run again. A search area a Company Admin chose among active markets is kept.

	The screen refuses to archive a micro market that has buildings; Regression Market keeps its sample
	buildings, which stay linked to it."""
	from sellos.intel import buildings_api
	from sellos.scraper import api as scraper_api

	with _as_user(admin):
		names = []
		for market_name in REAL_MARKETS:
			values = {"market_name": market_name, "country": "India", "parent_area": REAL_MARKETS_CITY}
			found = frappe.db.get_value("Micro Market", {**values, "status": "Active"}, "name")
			names.append(found or buildings_api.save_micro_market(values=values)["name"])
		regression = frappe.db.get_value(
			"Micro Market", {"market_name": "Regression Market", "status": "Active"}, "name"
		)
		if regression:
			doc = frappe.get_doc("Micro Market", regression)
			doc.status = "Archived"
			doc.save()
		picked = [row.micro_market for row in frappe.get_doc("Scraper Settings").areas or []]
		if picked and not frappe.db.exists("Micro Market", {"name": ["in", picked], "status": "Active"}):
			scraper_api.save_scraper_settings({"areas": names})


def seed_real_site(create_users=None):
	"""Run seed_regression_data and report what it did, per record type: {"site", "created": {table: n},
	"changed": {table: n}, "users": {...}}. Counts are exact row counts of every table before and after; a table
	whose rows were edited but not added shows under "changed" (its newest modified time moved)."""
	tables = [row[0] for row in frappe.db.sql("show tables")]

	def count_all():
		return {
			table[3:]: frappe.db.sql(f"select count(*) from `{table}`")[0][0]
			for table in tables
			if table.startswith("tab")
		}

	def newest():
		out = {}
		for table in tables:
			if table.startswith("tab") and frappe.db.has_column(table[3:], "modified"):
				out[table[3:]] = str(frappe.db.sql(f"select max(modified) from `{table}`")[0][0])
		return out

	before, before_modified = count_all(), newest()
	summary = seed_regression_data(create_users=create_users)
	if frappe.local.site == REAL_MARKETS_SITE:
		_seed_real_markets(
			_existing_user_for(TEST_USERS["company_admin"]["email"], ("SellOS Company Admin",))
		)
	frappe.db.commit()  # nosemgrep
	after, after_modified = count_all(), newest()
	return {
		"site": frappe.local.site,
		"created": {t: after[t] - before.get(t, 0) for t in after if after[t] != before.get(t, 0)},
		"changed": {
			t: after_modified[t]
			for t in after_modified
			if after[t] == before.get(t, 0) and before_modified.get(t) != after_modified[t]
		},
		"users": summary.get("users"),
	}


# --- The regression dataset (docs/regression/README.md) -------------------------------------------

REGRESSION_PREFIX = "Regression "
REGRESSION_AGENTS = (
	{"email": "regression_agent_two@example.com", "first_name": "Regression Agent Two"},
	{"email": "regression_agent_three@example.com", "first_name": "Regression Agent Three"},
)


@contextmanager
def _as_user(email):
	"""Run the production API as a user, then go back to who was signed in."""
	previous = frappe.session.user
	frappe.set_user(email)
	try:
		yield
	finally:
		frappe.set_user(previous)


def _ensure_regression_agents():
	for agent in REGRESSION_AGENTS:
		_ensure_user({**agent, "roles": ["SellOS Agent"], "desk": False})
	return [agent["email"] for agent in REGRESSION_AGENTS]


def seed_regression_data(create_users=None):
	"""A believable dataset for a clickthrough, built only through sellos.crm.api, never by inserting.

	Every name starts with "Regression ". It runs as each person would: the agents create their own
	leads and log their own work, the Company Admin creates the unassigned lead and the partner's
	leads, so permissions, change history and masking all ran while it was made. Safe to run again:
	it returns the existing set when the first client is already there.

	What it makes today (SOS-P1-06A, the CRM records):
	* Two extra agents (Regression Agent Two and Three) beside the gate agent.
	* Nine leads, each with its client: five owned by three different agents, one unassigned (Company
	  Admin only), two sent by the channel partner, and one archived. Lead pipeline statuses arrive
	  with SOS-P1-07, so for now the leads differ in how far they are along: nothing logged, a call
	  logged, a visit scheduled, a visit done, an overdue task.
	* Activities (every type), tasks (one overdue, one done, the rest open) and site visits
	  (scheduled, done and cancelled).
	* One client whose phone number changed once, so the change history holds the old and the new.
	* One NRI client with an overseas phone number.
	* Two support grants (SOS-P1-13) for the gate platform admin: one the Company Admin ended early
	  and one still active for 2 hours, each with its Granted (and Revoked) line in the access log.

	* The caller queue (SOS-P2-09): Regression Queue Application, a gate agent lead with a live Application
	  consent (three months), beside Buyer Two's Inquiry (seven days) and Buyer One's Consent (no expiry).

	* Two sales teams (SOS-P1-18): Regression Team North, run by the Sales Manager test user with the gate
	  agent and Regression Agent Two, and Regression Team South, run by Regression Manager Two with
	  Regression Agent Three. The Sales Manager sees the first two agents' leads and not the third's.
	* A bought list (SOS-P1-12), imported by the Company Admin through the import API: Regression Bought
	  One and Regression Bought Two (the second also listed again under another name in the same file,
	  merged into one), both from the source Bought list. One is Unknown and Two is Registered DND, each
	  with its amber warning. They are unassigned, so only the Company Admin sees them.
	* Requirements (SOS-P1-15): Buyer One wants a 2 or 3 BHK apartment under construction in Andheri
	  West or Powai for 80 lakh to 1.2 crore, within 3 months. Investor Four wants a ready villa in
	  Alibaug as an investment. The other leads have none.

	* Consent (SOS-P1-08): Buyer One has a Consent record, Buyer Two a live Inquiry, NRI Five a live
	  Application, Buyer Three is Opted out (phone call), Investor Four is Registered DND, and the
	  other leads are Unknown.

	* Index II searches (SOS-P3-15): Fixture Tower Mumbai (Truncated, at the 25 document cap), Fixture Tower
	  Pune FX-201 (Not searched, still running after 20 minutes) and FX-202 (Complete), from saved responses.

	* Portal listings (SOS-P6-08): two candidate listings read by the production 99acres adapter from its saved
	  sample page (Regression Portal Heights and Regression Portal Lotus), the first also seen on MagicBricks,
	  loaded through the production queue function. No portal is called and every source stays Off.
	* Facebook capture (SOS-P6-10): two Facebook group posts saved through the production capture function,
	  Regression Facebook Heights (poster name and masked phone kept on the candidate) and Regression Facebook
	  Towers (a rent post with no poster). Nothing is read from Facebook.

	* RERA checks (SOS-P3-16): Fixture Heights (RERA P51800009901), with two dated snapshots of its sold and
	  booked inventory from two runs of the adapter on saved responses. The RERA check schedule stays Off.

	* The flow builder (SOS-WA-4): Regression Builder Flow, saved as a Draft by the Company Admin through the
	  flow API: a keyword trigger (regression builder), a text message and an end, drawn left to right. It is
	  not published, so it answers nobody.

	* Flow versions and the run log (SOS-WA-7): Regression Welcome Flow, made through the flow API: version 1
	  (a welcome, one question, an end) published, version 2 a Draft with another welcome, and one test run in
	  the run log from the test panel's engine.

	* Campaign forms (SOS-P4-12): Regression Campaign Form (tag regression-campaign, allowed on this site's own
	  address, so its test page works) and Regression Campaign Elsewhere (allowed only on another domain, so a
	  submit from the test page is refused).

	* Duplicates (SOS-P1-16): Regression Twin A and Regression Twin B are the same person entered twice,
	  each with a lead and an activity, for the Company Admin to merge. Every client's email is
	  regression_<title>@example.com in lower case with underscores, so a duplicate warning can be
	  tried by typing one, for example regression_buyer_two@example.com (the agent's own client) and
	  regression_buyer_three@example.com (another agent's, which the first agent cannot see).

	* Lead sources (SOS-P1-20): the eight standard sources, Regression Roadshow (added by the company),
	  Regression Old Hoarding (disabled, so no picker offers it), and Regression Buyer Three on the
	  Roadshow source under the campaign Diwali 2026 hoardings. Seller Seven came by Missed call and the
	  two partner leads by Channel partner.

	* The buyer pipeline (SOS-P1-07): the eleven stages, and the regression leads moved along them by
	  their own agents through the lead API: Buyer One Qualified, Buyer Two Site visit booked, Buyer
	  Three (Opted out) and Investor Four (Registered DND) Contacted, each with its warning in the
	  stage change log, NRI Five Nurture. The rest stay on New.

	* Call outcomes (SOS-P1-21): the seven standard outcomes and the standard lost reasons, Regression
	  Sent brochure (an outcome the company added: it needs a follow up and suggests Contacted),
	  Regression Price too high (a lost reason the company added), and one call Buyer Two's agent
	  logged by hand on Regression Buyer Two (Busy, two minutes, with its follow up tomorrow).

	* Users (SOS-P1-17): Regression New Agent (invited, with an Indian mobile number, never signed in),
	  Regression Agent No Mobile (invited with no number, so shown as unable to use click to call) and
	  Regression Former Agent (deactivated, SOS-P1-19: their one open lead and one open task were handed to
	  Regression Agent No Mobile, so nothing is left with the inactive user).
	  All three are made through the Company Admin's invite and deactivate methods, with mail switched off.

	* Telephony Settings (SOS-P2-01): the Plivo India account saved with fake keys, a 022 number
	  made by landline_022(TELEPHONY_SEED), and the fake provider switched on, so Test connection reports success.

	* Click to call (SOS-P2-07): the gate agent has the Indian mobile number made by
	  phones.in_mobile(CLICK_TO_CALL_SEED), set by the Company Admin through the users API, so the Call
	  button on a lead rings the agent's phone first through the fake provider and shows the lead's warning.

	* Calling hours and the do not call list (SOS-P2-10): calling hours of 9:00 am to 9:00 pm, Monday to
	  Saturday, saved but switched off (so the regression calls work at any time), and a do not call list
	  holding the number of Regression DND Listed, a lead of the gate agent that is therefore Registered DND
	  with an amber warning on the lead, the caller queue and the call log. Made through the Company Admin's
	  production methods.

	* The company setup wizard (SOS-P1-03) left half way: profile, colours and the eleven pipeline
	  stages saved, the users step still to do, so it opens on that step.

	* One plan and four tenants on the control site (SOS-P1-01), regressionone to regressionfour, one
	  Requested, one Provisioning, one Active and one Failed, each with its Provisioning Job.

	* The pipeline board and list filters (SOS-P1-24): Regression Dormant Eight, a Referral lead of the gate
	  agent on New with a budget up to 70 lakh, made 30 days ago with nothing logged, so the board and the
	  list mark it as having no activity for 7 days. The other regression leads are recent, so only this
	  one is marked. The board and the filters use the stages, budgets, sources, consent statuses and
	  teams above.

	* In-app notifications (SOS-P1-23): the leads the Company Admin gave the agents above each notified
	  their agent (Lead assigned), a Regression Tomorrow Heights site visit is scheduled tomorrow on
	  Buyer One, and the scheduler's follow up and site visit functions are run once, so the gate agent's
	  bell holds Lead assigned, Follow up due or overdue and Site visit tomorrow notifications.

	* Follow ups (SOS-P1-22): the gate agent has an overdue follow up on Regression Buyer Two (Regression
	  chase the site visit, two hours ago) and one due in ten minutes on Regression Buyer One (Regression
	  ring back soon), so the leads list shows them, the Overdue filter finds Buyer Two, and the
	  scheduler's reminder function tells the agent of both. Regression Dormant Eight has no open follow up
	  and is flagged untouched after the Company Admin's number of days (3).

	* Site visits (SOS-P1-25): tomorrow the gate agent has Regression Tomorrow Heights on Regression Buyer
	  One (Not confirmed, and Buyer One stays on Qualified) and Regression Skyline Walkthrough on Regression
	  Buyer Two (Confirmed), and Regression Agent Two has Regression Lakeside Tour on Regression Buyer Three
	  (Not confirmed). The gate agent's calendar and list of tomorrow's visits hold their own two, the Sales
	  Manager sees all three and the Company Admin sees all three. Regression Buyer Two is on Site visit
	  booked, so marking its visit done offers a next stage.

	* The Today screen (SOS-P1-26): it reads the data above. For the gate agent it lists the overdue
	  Regression chase the site visit and the follow up Regression ring back soon (due in ten minutes, so
	  it is on Today until midnight), the new lead Regression Dormant Eight, today's visit Regression Noon
	  Walkthrough on Regression Buyer Two (at noon today, made here) and tomorrow's two visits to
	  confirm. The Sales Manager sees the same by agent for Regression Team North.

	* Call reports (SOS-P2-11): seven calls on Regression Buyer One to Four and Regression Queue Application,
	  placed through the fake provider and its last event (REPORT_CALL_PLAN): Service and Transactional,
	  completed, no answer, busy and failed, by the gate agent and the Company Admin, one 40 days ago, so the
	  Company Admin's call reports show cost by agent and by purpose, a connect rate, talk time and consent
	  coverage for the last 30 days, and each figure lists its calls.

	* WhatsApp (SOS-P6-11): the company's WhatsApp number saved with fake keys and the fake provider (so
	  Test connection works), the approved template regression_visit_reminder, and three leads of the gate
	  agent with a conversation each, made through the production receive and send functions: Regression
	  WhatsApp Nine (a customer question, the agent's reply, delivered, Unknown with an amber warning),
	  Regression WhatsApp Ten (an opt in, so Consented with a Consent record whose evidence is the message,
	  handed to the gate agent as a human) and Regression WhatsApp Eleven (a stop request, so Opted out with
	  a red warning, and a template sent afterwards because nothing blocks it).

	* Channel partner firms (SOS-P7-01): four firms invited by the Company Admin through the invite method
	  (mail off) and completed by each contact person through the partner methods: Regression Firm Invited
	  (waiting for its details), Regression Firm Pending (details and agreement in, waiting for approval),
	  Regression Firm Approved and Regression Firm Suspended (reason "Regression: left the business").
	  Each has a partner code, a status log, a PAN and a private signed agreement the Company Admin sees.
	* Partner registrations (SOS-P7-02): three buyers the contact person of Regression Firm Approved registers
	  through register_buyer: Regression Partner Buyer One (Registered, waiting), Two (Approved by the Company
	  Admin, so protected, with the buyer's agreement recorded) and Three (Rejected with a reason).

	* Towers (SOS-P7-05): Regression Towers (RERA number P51800099002, Powai, Mumbai) with Tower A, floors 1 to 3,
	  the Available 1 BHK units 101 to 103 on floor 1, the possession date 31 March 2028 and the amenities
	  Swimming pool and Gym, made by the Company Admin through the structure API.

	* Unit grid (SOS-P7-06): Regression Grid (RERA number P51800099003, Andheri, Mumbai) with Tower G, floors 1
	  and 2, made through the structure API: G101 and G103 (2 BHK) and G201 (1 BHK) Available, G102 (3 BHK)
	  held by the gate agent for Regression Buyer One through the hold API, and G104 (2 BHK) blocked by the
	  Company Admin with the reason "Regression: legal hold".

	* Pricing (SOS-P7-07): Regression Pricing (RERA number P51800099004, Powai, Mumbai) with unit 1501 (2 BHK,
	  650 sq ft carpet area, floor 12, 1 parking slot), the company percentages stamp duty 6, registration 1 and
	  GST 5, the price list Regression Price List in force from 1 January 2026 (Rs 12,000 per sq ft, floor rise
	  Rs 100 per sq ft above floor 4, Garden at Rs 150 per sq ft, Parking Rs 4,00,000 a slot, Development Rs
	  2,50,000), the payment plans Regression Construction Plan (20, 30 and 50 percent) and Regression Time Plan
	  (10 percent now, 90 percent after 30 days), and one cost sheet of unit 1501 made by the gate agent with the
	  Construction plan and the Garden charge, total Rs 1,01,55,600. All made through the pricing and cost sheet APIs.

	* Matching (SOS-P7-08) adds no record: it scores what is already here. Regression Buyer One (80 lakh to 1.2
	  crore, 2 or 3 BHK apartment, Andheri West or Powai) matches unit 1501 of Regression Pricing (Powai, 2 BHK,
	  Rs 83,20,000 before charges) and its published listing Regression Primary 2 BHK, each 100 out of 100, and
	  the Held unit G102 of Regression Grid is never offered.

	* Shortlists (SOS-P7-09): Regression Buyer One gets the email of the gate client user, so that user reads what
	  is shared with them. The gate agent makes the shortlist Regression Shortlist for that lead (unit 1501 of
	  Regression Pricing with the note "Corner flat, park facing", then the listing Regression Primary 2 BHK with
	  its two photos) and shares it as a link, and keeps the draft Regression Draft Shortlist (unit 1501 only),
	  which the client never sees. Nothing is opened yet, so the agent's marks read "Not opened yet". Made
	  through the shortlist API.

	* Client views (SOS-P5-05): Regression Seller One gets the email of the gate client user and a property,
	  Regression Seller One Flat, linked to its lead by the gate agent. Regression Enquirer One and Two are Buyer
	  leads on that property, so the client reads "Your sale: Regression Seller One Flat" with the Draft mandate
	  (the Dossier hidden), and the rows Enquiry 1 and Enquiry 2, each In SLA. Made through the CRM and
	  inventory APIs.

	* Sharing with partners (SOS-P7-03): the Company Admin shares Regression Pricing (all units, its price list
	  in force and the brochure Regression Floor Plan) with Regression Firm Approved, shares Regression Heights
	  (units 1201 and 1202 only) with every Approved firm, and shares Regression Grid with Regression Firm
	  Approved and then withdraws it with the reason "Regression: sold out". All through the sharing API.

	* Sellers (SOS-P4-04): Regression Seller One (on Valuation shared) and Regression Seller Two (on New owner
	  enquiry), each a Lead on the Seller pipeline linked to a Client, assigned to the first regression agent.

	* Mandates (SOS-P4-05): a Draft Exclusive mandate (6 months, 1.5%) for Regression Seller One with a dossier
	  note, which stays hidden, and a Signed Open mandate (12 months, 2%) for Regression Seller Two with its
	  signed document, a dossier note and a dossier file, so Seller Two can be moved to Listed and Seller One
	  can not. Made by the first regression agent through the mandate API. The signed mandate (SOS-P7-11) started
	  12 months less 20 days ago, so it ends in 20 days and is on the Mandates ending list as Expiring.

	* Deals (SOS-P4-06): two deals for the clients Regression Deal Buyer One and Two, made by the Company Admin
	  through the deal API. The first is for unit 1201 of Regression Heights at Rs 1,00,00,000 with a commission of
	  Rs 2,00,000 split 50 to the first regression agent, 20 to Regression Firm Approved and 30 to the company,
	  and its split is approved. The second is for the property Regression Resale Flat at Rs 82,00,000 with a
	  commission of Rs 1,23,000 split 40 to the agent and 60 to the company, and waits for approval.

	* Commission (SOS-P7-04): the project Regression Heights has a commission rate of 2 percent of the agreement
	  value from 1 January 2020, added by the Company Admin through the commission API. Approving the first deal
	  above makes its channel partner payout for Regression Firm Approved, in status Due: 2 percent of
	  Rs 1,00,00,000 is Rs 2,00,000, and the firm's 20 percent share of it is Rs 40,000.00.

	* Listings (SOS-P4-02): the published Primary listing Regression Primary 2 BHK (unit 1501 of Regression
	  Pricing, Rs 1,05,00,000), the published Direct listing Regression Direct Resale (the property Regression
	  Resale Flat, Rs 82,00,000) and the Partner draft Regression Partner Draft with no price or description,
	  all made by the gate agent through the listing API.

	* Listing media (SOS-P4-03): on Regression Primary 2 BHK, the photos Regression Front View then Regression
	  Living Room, and in the library the photo Regression Floor Plan, on no listing (it was linked to
	  Regression Direct Resale and taken off). Uploaded by the gate agent through the media API.

	* Inventory (SOS-P4-01): Regression Developer and its project Regression Heights (RERA number
	  P51800099001, Mumbai), made by the Company Admin through the inventory API, with four units: 1201 (2 BHK,
	  Available), 1202 (2 BHK, Available), 1301 (3 BHK, Held by the gate agent, with its reason in the status
	  log) and 1302 (3 BHK, Sold). The agent also made a secondary property, Regression Resale Flat in Pune.

	* Inventory import (SOS-P4-10C): Regression Imported Developer, its project Regression Imported Towers (RERA
	  number P51800099101, Thane) and unit 101 (2 BHK), imported from spreadsheets by the Company Admin through the
	  import API. Importing the same files again changes nothing.

	* The inbound opt in route (SOS-P2-08), made through sellos.crm.intake.take, the one intake function:
	  Regression Enquiry One (the enquiry page, Consented with an inquiry record for 7 days),
	  Regression Enquiry Stop (the enquiry page, "Stop contacting me": Opted out, red warning) and a lead
	  from a missed call to the 022 number, a new lead on the New stage whose name is "Caller" and the last
	  three digits of its number.

	* Reports (SOS-P5-01): the five standard reports (Leads by stage, Leads by source, Site visits by status,
	  Follow ups by status and Call cost by purpose) are Report Definitions made by the site's migration, and
	  are made here too if they are missing. Their figures read the regression leads, visits, follow ups and
	  calls above, so every figure opens its records. Nothing else is added: the summary table is built by the
	  nightly job, or by Refresh summary table on the Reports screen.

	* Channel Partner and Platform reports (SOS-P5-03): the gate channel partner's own leads (Partner Lead One
	  and Two above) are what Your results lists, so no data is added for them, and their deal and commission
	  panels wait for SOS-P4-06 and SOS-P7-04. Each of the four tenants above has one Company Usage row for
	  this month, made by sellos.reports.platform.record_usage (users, new leads, calls, talk time and calling
	  spend), so Platform reports shows totals per company. Its revenue, churn and failed payment panels wait
	  for billing.

	* Saved views and schedules (SOS-P5-04): the view Regression Weekly leads (Leads by stage, the last 30 days,
	  shared) made by the Company Admin through sellos.reports.exports.save_report_view, so the Agent opens it, and
	  the schedule Regression Monday report (Leads by stage, weekly, the Company Admin, PDF) made through
	  save_report_schedule. Neither sends anything: a schedule is sent by the hourly job or Send now.

	* Buildings (SOS-P3-04): the micro market Regression Market (Regression City), made by the Company Admin through
	  the buildings API, with a seed list of Regression Tower One and Regression Tower Two (both Needs review, with
	  Regression Tower One carrying a CTS number and a RERA number to correct) and Regression Tower Confirmed,
	  which the Company Admin confirmed. The Agent watches Regression Tower Confirmed (SOS-P3-11, through the watch API).
	  Regression Tower Confirmed is linked to market data (SOS-P3-08): a platform building in Regression Locality with
	  three registered sales, 40, 200 and 500 days old, and a ready reckoner rate, so its market profile has figures.
	  Comparables on a listing and a mandate (SOS-P4-07): the property Regression Seller One Flat (780 sq ft) is in
	  Regression Tower Confirmed, so the Draft mandate of Regression Seller One and the new Direct draft listing
	  Regression Market Listing (that property) show its three sales and "Only 3 comparable sales found".
	  Three sales are too few for a valuation range (SOS-P3-09), so its valuation shows the refusal.

	Each task that adds data to the product adds its data here and updates this list.
	Returns {"leads": {title: name}, "agents": [emails], "phone_changed_client": name}.

	Users (Jayman, 22 December 2026): create_users says whether the seed may make the example.com users. It defaults
	to True everywhere except a demo site (sellos_tenant_demo...), where the users are real: there the seed finds
	each by its existing address (jayman.pandya+sos_test_agent@gmail.com), never creates a user, never sets or
	changes a password, and lists what it skipped under "users" in its return value. On a control site it seeds
	only the plan, tenants and usage.
	"""
	if create_users is None:
		create_users = _create_users_default()
	if frappe.conf.get("sellos_control_site"):
		with _real_site_users(create_users) as state:
			_seed_control_site()
			_seed_company_usage()
			_restore_market_data_limits()
			frappe.db.commit()  # nosemgrep
		return {"control": True, "users": state.report if state else None}
	with _real_site_users(create_users) as state:
		summary = _seed_regression_body()
	if state:
		summary["users"] = state.report
	return summary


def _seed_regression_body():
	"""The seed itself (seed_regression_data wraps it)."""
	from sellos.crm import api as crm

	admin = TEST_USERS["company_admin"]["email"]
	agent_one = TEST_USERS["agent"]["email"]
	partner = TEST_USERS["channel_partner"]["email"]
	_test_users()
	agent_two, agent_three = _ensure_regression_agents()
	existing = frappe.db.get_value("Client", {"client_name": f"{REGRESSION_PREFIX}Buyer One"}, "name")
	if existing:
		_seed_requirements(agent_one, agent_two)
		_seed_twin_clients(admin, agent_one)
		_seed_lead_sources(admin)
		_seed_pipeline_stages()
		_seed_call_outcomes(admin, agent_one)
		_seed_users(admin)
		_seed_dormant_lead(admin, agent_one)
		_seed_sellers(admin, agent_one)
		_seed_mandates(agent_one)
		_seed_follow_ups(agent_one)
		_seed_notifications(agent_one)
		_seed_site_visits(agent_one, agent_two)
		_seed_call_reports_regression()
		_seed_partner_firms(admin)
		_seed_partner_registrations(admin)
		_seed_inventory(admin, agent_one)
		_seed_inventory_import(admin)
		_seed_shortlists(agent_one)
		_seed_partner_shares(admin)
		_seed_deals(admin, agent_one)
		_seed_client_views(admin, agent_one)
		_seed_inbound_opt_in()
		_seed_buildings(admin)
		_seed_market_profile(admin)
		# Steps a first run makes that the shortcut skipped; each is safe to run again (22 December 2026).
		_seed_sales_teams(admin, agent_one, agent_two, agent_three)
		_seed_gate_partner_link()
		_seed_portal_candidate_to_review()
		_seed_facebook_posts()
		_seed_campaign_forms(admin)
		_seed_flow_builder(admin)
		_seed_published_flow(admin)
		_seed_report_definitions()
		_seed_report_views(admin)
		_seed_index2_searches()
		_seed_rera_checks()
		_restore_regression_baselines(admin)
		frappe.db.commit()  # nosemgrep
		return _regression_summary()

	def make(user, title, client_type, seed, source, assigned_to=None, **client_extra):
		with _as_user(user):
			client = crm.save_client(
				values={
					"client_name": f"{REGRESSION_PREFIX}{title}",
					"client_type": client_type,
					"email": f"regression_{title.lower().replace(' ', '_')}@example.com",
					"city": "Mumbai",
					"phone": phones.in_mobile(seed),
					**client_extra,
				}
			)
			lead = crm.save_lead(
				values={"client": client["name"], "source": source, "assigned_to": assigned_to or user}
			)
		return client["name"], lead["lead"]["name"]

	# Agent one: one lead with a call logged and an open task, one with a visit scheduled.
	client_one, lead_one = make(agent_one, "Buyer One", "Buyer", 101, "Website")
	_, lead_two = make(agent_one, "Buyer Two", "Buyer", 102, "Walk in")
	# Agent two: an overdue task, and a visit that was done.
	_, lead_three = make(agent_two, "Buyer Three", "Buyer", 103, "Referral")
	_, lead_four = make(agent_two, "Investor Four", "Investor", 104, "Facebook")
	# Agent three: an NRI with an overseas number, and a lead with nothing logged yet.
	overseas = {"overseas_phone": phones.ae_mobile(105)}
	if frappe.db.exists("Country", "United Arab Emirates"):
		overseas["country_of_residence"] = "United Arab Emirates"
	_, lead_five = make(agent_three, "NRI Five", "NRI", 106, "Website", **overseas)
	_, lead_six = make(agent_three, "Buyer Six", "Buyer", 107, "Walk in")
	# The Company Admin: an unassigned seller lead, and the two the channel partner sent.
	_, lead_seven = make(admin, "Seller Seven", "Seller", 108, "Missed call", assigned_to=admin)
	make(admin, "Partner Lead One", "Buyer", 109, "Channel partner", assigned_to=partner)
	make(admin, "Partner Lead Two", "Investor", 110, "Channel partner", assigned_to=partner)

	with _as_user(agent_one):
		crm.add_activity(lead_one, "Call", "Called, wants a 2 BHK near the station")
		crm.add_activity(lead_one, "WhatsApp", "Sent the brochure")
		crm.save_task(
			values={
				"lead": lead_one,
				"title": "Regression follow up call",
				"due_date": add_days(today(), 2),
				"status": "Open",
				"assigned_to": agent_one,
			}
		)
		crm.save_site_visit(
			values={
				"lead": lead_two,
				"project_name": "Regression Tower",
				"visit_datetime": add_to_date(now_datetime(), days=3),
				"status": "Scheduled",
			}
		)
		crm.add_activity(lead_two, "Meeting", "Met at the office")
	with _as_user(agent_two):
		crm.add_activity(lead_three, "Call", "No answer, try again")
		crm.save_task(
			values={
				"lead": lead_three,
				"title": "Regression overdue callback",
				"due_date": add_days(today(), -3),
				"status": "Open",
				"assigned_to": agent_two,
			}
		)
		crm.save_site_visit(
			values={
				"lead": lead_four,
				"project_name": "Regression Heights",
				"visit_datetime": add_to_date(now_datetime(), days=-1),
				"status": "Done",
			}
		)
		crm.add_activity(lead_four, "Note", "Liked the sea view, asked for the payment plan")
		crm.save_task(
			values={
				"lead": lead_four,
				"title": "Regression send payment plan",
				"due_date": add_days(today(), -1),
				"status": "Done",
				"assigned_to": agent_two,
			}
		)
	with _as_user(agent_three):
		crm.add_activity(lead_five, "Email", "Sent the NRI purchase guide")
		crm.save_site_visit(
			values={
				"lead": lead_five,
				"project_name": "Regression Gardens",
				"visit_datetime": add_to_date(now_datetime(), days=-2),
				"status": "Cancelled",
			}
		)
		crm.set_archived("Lead", lead_six)
	# Consent (SOS-P1-08): every status, set through the consent API as the lead's own agent.
	with _as_user(agent_one):
		crm.record_consent(lead_one, "Consent", "https://example.com/regression/consent-form-1")
		crm.record_consent(lead_two, "Inquiry", "https://example.com/regression/website-inquiry-2")
	with _as_user(agent_two):
		crm.record_opt_out(lead_three, "Phone call")
		crm.record_dnd_result(lead_four, 1)
	with _as_user(agent_three):
		crm.record_consent(lead_five, "Application", "https://example.com/regression/application-5")
	with _as_user(admin):
		crm.add_activity(lead_seven, "Call", "Owner wants to list a 3 BHK")
		# The phone number changes once, so the change history holds the old and the new number.
		crm.save_client(name=client_one, values={"phone": phones.near_in_mobile(101)})

	_seed_requirements(agent_one, agent_two)
	_seed_twin_clients(admin, agent_one)
	_seed_lead_sources(admin)
	_seed_pipeline_stages()
	_seed_call_outcomes(admin, agent_one)
	_seed_users(admin)
	_seed_dormant_lead(admin, agent_one)
	_seed_queue_lead(admin, agent_one)
	_seed_bought_list(admin)
	_seed_support_grants(admin)
	_seed_telephony(admin)
	_seed_click_to_call_agent(admin, agent_one)
	_seed_click_to_call_agent(
		admin, agent_two, CLICK_TO_CALL_SEED + 1
	)  # F7: Regression Agent Two has a mobile
	_seed_calling_rules(admin, agent_one)
	_seed_call_reports_regression()
	_seed_control_site()
	_seed_company_usage()
	_seed_setup_wizard(admin)
	_seed_sales_teams(admin, agent_one, agent_two, agent_three)
	_seed_follow_ups(agent_one)
	_seed_notifications(agent_one)
	_seed_site_visits(agent_one, agent_two)
	_seed_partner_firms(admin)
	_seed_gate_partner_link()
	_seed_partner_registrations(admin)
	_seed_inventory(admin, agent_one)
	_seed_inventory_import(admin)
	_seed_shortlists(agent_one)
	_seed_partner_shares(admin)
	_seed_deals(admin, agent_one)
	_seed_client_views(admin, agent_one)
	_seed_inbound_opt_in()
	_seed_buildings(admin)
	_seed_portal_candidates("Regression Portal ")
	_seed_facebook_posts()
	_seed_market_profile(admin)
	_seed_whatsapp(admin, agent_one)
	_seed_campaign_forms(admin)
	_seed_flow_builder(admin)
	_seed_published_flow(admin)
	_seed_report_definitions()
	_seed_report_views(admin)
	_seed_index2_searches()
	_seed_rera_checks()
	_restore_regression_baselines(admin)

	# bench execute is not a request, and the regression site is read by another process.
	frappe.db.commit()  # nosemgrep
	return _regression_summary()


def _restore_market_data_limits():
	"""The market data limits of a fresh site: monthly budget 0, per run cap 0, 1 credit per search."""
	for field, value in (("monthly_credit_budget", 0), ("per_run_cap", 0), ("credits_per_search", 1)):
		frappe.db.set_single_value("Market Data Settings", field, value)


def _seed_portal_candidate_to_review():
	"""SOS-P6-08-2 needs Regression Portal Lotus under To review. Make it when it is missing, and put it back
	when an earlier run approved or rejected it (the draft or lead it made stays)."""
	filters = {"title": ["like", f"{REGRESSION_PREFIX}Portal %Lotus"]}
	found = frappe.db.get_value("Listing Candidate", filters, ["name", "status"], as_dict=True)
	if not found:
		_seed_portal_candidates(f"{REGRESSION_PREFIX}Portal ")
	elif found.status != "New":
		cleared = dict.fromkeys(("approved_as", "listing", "lead", "decided_by", "decided_on"))
		frappe.db.set_value("Listing Candidate", found.name, {"status": "New", **cleared})


def _restore_regression_baselines(admin):
	"""The settings a regression run changes and a reseed must give back (docs/regression/README.md): the cost
	sheet percentages 6, 1 and 5, calling hours with Limit calls back Off, Regression Partner Draft as a draft
	(not published), and the market data limits 0, 0 and 1. Safe to run again."""
	from sellos.inventory import listings, pricing
	from sellos.telephony import hours

	_restore_market_data_limits()
	frappe.db.set_single_value(
		"SellOS Settings", "match_budget_band", 10
	)  # F10: the band the help text names
	with _as_user(admin):
		if frappe.db.get_single_value("SellOS Settings", "cost_rates_saved"):
			pricing.save_cost_settings(6, 1, 5)
		hours.save_calling_hours(0, "09:00", "21:00", "Mon,Tue,Wed,Thu,Fri,Sat")
		draft = frappe.db.get_value(
			"Listing", {"title": "Regression Partner Draft"}, ["name", "published"], as_dict=True
		)
		if draft and draft.published:
			listings.unpublish_listing(draft.name)


def _seed_index2_searches():
	"""SOS-P3-15: three Index II searches for 2024, run through the production adapter on saved responses (never
	LegiScore): Fixture Tower Mumbai (a result at the 25 document cap, so Truncated), Fixture Tower Pune CTS
	FX-201 (a year still running after 20 minutes, so Not searched) and FX-202 (a normal year, Complete). The key
	and limits it needs are fake and are removed again; the searches and their rows stay. Safe to run again."""
	import json

	from sellos.intel.legiscore import index2, runs
	from sellos.intel.legiscore.index2_fixture import Index2Transport

	if frappe.db.exists("Market Search", {"search_type": index2.SEARCH_TYPE}):
		return
	runs.save_settings(
		api_key="fake-legiscore-key-seed0001",
		monthly_budget=100000,
		per_run_cap=100000,
		credits_per_search=20,
	)
	buildings = json.loads(index2.FIXTURE_LIST.read_text(encoding="utf-8"))["buildings"]
	transport = Index2Transport({"FX-101": "capped", "FX-201": "timeout"})
	got = index2.estimate_run([2024], transport, buildings=buildings)
	index2.start_run([2024], got["credits"], transport=transport, buildings=buildings)
	now = [0.0]

	def sleep(seconds):
		now[0] += seconds

	index2.process_pending(transport, sleep=sleep, clock=lambda: now[0])
	frappe.db.delete("__Auth", {"doctype": "Market Data Settings", "fieldname": "legiscore_api_key"})
	for field in ("monthly_credit_budget", "per_run_cap"):
		frappe.db.set_single_value("Market Data Settings", field, 0)


RERA_FIXTURE_PROJECT = "Fixture Heights"
RERA_FIXTURE_NUMBER = "P51800009901"


def _seed_rera_checks():
	"""SOS-P3-16: Fixture Heights with two dated snapshots, from two runs of the production RERA adapter on saved
	responses (never LegiScore): the first disclosure on the first day, a newer one a week later. The key and
	limits it needs are fake and are removed again; the schedule stays Off, for a person to set. Safe to run again."""
	from unittest.mock import patch

	from sellos.intel.legiscore import rera, runs
	from sellos.intel.legiscore.rera_fixture import ReraTransport

	if frappe.db.exists("Project Inventory Snapshot", {"rera_number": RERA_FIXTURE_NUMBER}):
		return
	developer = "Fixture Developer"
	if not frappe.db.exists("Developer", developer):
		frappe.get_doc({"doctype": "Developer", "developer_name": developer}).insert(ignore_permissions=True)
	project = frappe.db.get_value("Project", {"rera_number": RERA_FIXTURE_NUMBER})
	if not project:
		project = (
			frappe.get_doc(
				{
					"doctype": "Project",
					"project_name": RERA_FIXTURE_PROJECT,
					"developer": developer,
					"rera_number": RERA_FIXTURE_NUMBER,
					"city": "Pune",
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
	runs.save_settings(
		api_key="fake-legiscore-key-seed0002",
		monthly_budget=100000,
		per_run_cap=100000,
		credits_per_search=30,
	)
	listing = [{"project": project, "project_name": RERA_FIXTURE_PROJECT, "rera_number": RERA_FIXTURE_NUMBER}]
	for day, scenario in (("2026-11-23", "disclosure"), ("2026-11-30", "disclosure_newer")):
		transport = ReraTransport(default=scenario)
		with (
			patch.object(rera, "projects_to_check", return_value=(listing, [])),
			patch.object(rera, "_today", return_value=day),
		):
			got = rera.estimate_run(salt=day)
			rera.start_run(got["credits"], transport=transport)
			rera.process_pending(transport)
	frappe.db.delete("__Auth", {"doctype": "Market Data Settings", "fieldname": "legiscore_api_key"})
	for field in ("monthly_credit_budget", "per_run_cap"):
		frappe.db.set_single_value("Market Data Settings", field, 0)


REGRESSION_CAMPAIGN_FORM = "Regression Campaign Form"
REGRESSION_CAMPAIGN_ELSEWHERE = "Regression Campaign Elsewhere"


def _seed_campaign_forms(admin):
	"""Two campaign forms (SOS-P4-12), made as the Company Admin through the campaign forms API. The first is
	allowed on the address this site is served from, so the test page can submit it; the second only on another
	domain. Safe to run again."""
	from sellos.crm import campaign_forms

	host = frappe.local.site
	try:
		host = campaign_forms.clean_domain(host)
	except frappe.ValidationError:
		host = "www.regression-example.com"
	with _as_user(admin):
		for name, tag, domain in (
			(REGRESSION_CAMPAIGN_FORM, "regression-campaign", host),
			(REGRESSION_CAMPAIGN_ELSEWHERE, "regression-elsewhere", "other.example.org"),
		):
			if frappe.db.exists("Campaign Form", {"form_name": name}):
				continue
			campaign_forms.save_campaign_form(
				{
					"form_name": name,
					"campaign_tag": tag,
					"fields": ["name", "phone", "email"],
					"allowed_domains": [domain],
				}
			)


REGRESSION_BUILDER_FLOW = "Regression Builder Flow"


def _seed_flow_builder(admin):
	"""One flow for the builder (SOS-WA-4), made as the Company Admin through the flow API and saved as a Draft, so
	the Flows list and the canvas have something to show. Safe to run again: it returns the existing flow."""
	from sellos.whatsapp.flows import api

	with _as_user(admin):
		existing = frappe.db.get_value("Flow", {"flow_name": REGRESSION_BUILDER_FLOW})
		if existing:
			return existing
		flow = api.save_flow(flow_name=REGRESSION_BUILDER_FLOW, description="Drawn on the canvas")["name"]
		api.save_flow_draft(
			flow,
			{
				"start": "trigger",
				"steps": [
					{
						"id": "trigger",
						"type": "trigger",
						"kind": "keyword",
						"keywords": ["regression builder"],
						"next": "send_message_1",
						"position": {"x": 80, "y": 80},
					},
					{
						"id": "send_message_1",
						"type": "send_message",
						"content": "text",
						"text": "Hello {{name}}, this is a regression flow.",
						"next": "end_1",
						"position": {"x": 380, "y": 80},
					},
					{"id": "end_1", "type": "end", "position": {"x": 680, "y": 80}},
				],
			},
		)
		return flow


REGRESSION_PUBLISHED_FLOW = "Regression Welcome Flow"


def _seed_published_flow(admin, name=REGRESSION_PUBLISHED_FLOW):
	"""One flow with versions and a run log (SOS-WA-7), made as the Company Admin through the flow API: version 1
	(a welcome message, one question, an end) is published, version 2 is a Draft with another welcome, and one
	test conversation has been tried in the test panel, so the run log has a run to read. Safe to run again: it
	returns the existing flow."""
	from sellos.whatsapp.flows import api

	def graph(welcome):
		return {
			"start": "trigger",
			"steps": [
				{
					"id": "trigger",
					"type": "trigger",
					"kind": "keyword",
					"keywords": ["regression welcome"],
					"next": "send_message_1",
					"position": {"x": 80, "y": 80},
				},
				{
					"id": "send_message_1",
					"type": "send_message",
					"content": "text",
					"text": welcome,
					"next": "ask_1",
					"position": {"x": 380, "y": 80},
				},
				{
					"id": "ask_1",
					"type": "ask",
					"key": "area",
					"question": "Which area are you looking in?",
					"input": "text",
					"save_to": "lead.notes",
					"next": "end_1",
					"position": {"x": 680, "y": 80},
				},
				{"id": "end_1", "type": "end", "position": {"x": 980, "y": 80}},
			],
		}

	with _as_user(admin):
		existing = frappe.db.get_value("Flow", {"flow_name": name})
		if existing:
			return existing
		flow = api.save_flow(flow_name=name, description="Published, with versions")["name"]
		first = api.save_flow_draft(flow, graph("Welcome, thank you for writing to us."))["name"]
		api.publish_flow(flow, first)
		api.save_flow_draft(flow, graph("Welcome back, how can we help?"))
		api.run_flow_test(flow, first, events=[])
		return flow


def ensure_published_flow(name=None):
	"""For a browser spec: the regression welcome flow exists, published, with a test run in its log. A spec
	that changes the flow passes a name of its own, so it never changes the regression flow or another spec's."""
	name = name or REGRESSION_PUBLISHED_FLOW
	flow = _seed_published_flow(TEST_USERS["company_admin"]["email"], name)
	frappe.db.commit()  # nosemgrep
	return {"flow": flow, "flow_name": name}


def save_flow_draft_for_spec(flow, broken=0):
	"""For a browser spec (SOS-WA-7): save the next Draft of a flow, as the Company Admin, through the flow API.
	A broken one leads nowhere, so the validator refuses to publish it; a good one is a welcome and an end."""
	from sellos.whatsapp.flows import api

	trigger = {"id": "trigger", "type": "trigger", "kind": "keyword", "keywords": ["spec again"]}
	send = {"id": "send_1", "type": "send_message", "content": "text", "text": "Welcome again."}
	if int(broken):
		steps = [{**trigger, "next": "send_1"}, send]
	else:
		steps = [{**trigger, "next": "send_1"}, {**send, "next": "end_1"}, {"id": "end_1", "type": "end"}]
	with _as_user(TEST_USERS["company_admin"]["email"]):
		row = api.save_flow_draft(flow, {"start": "trigger", "steps": steps})
	frappe.db.commit()  # nosemgrep
	return {"version": row["name"], "number": row["number"]}


def ensure_builder_flow():
	"""For a browser spec: the regression builder flow exists (made as the Company Admin) and its name."""
	flow = _seed_flow_builder(TEST_USERS["company_admin"]["email"])
	frappe.db.commit()  # nosemgrep
	return {"flow": flow, "flow_name": REGRESSION_BUILDER_FLOW}


def archive_copied_starters():
	"""For a browser spec (SOS-WA-8): archive the Draft flows a spec made by copying a starter, so the flow list
	other specs and the walk through read is as it was. Uses the production archive."""
	import re

	from sellos.whatsapp import starters
	from sellos.whatsapp.flows import versions

	names = {name for row in starters.list_starters() for name in row["flows"]}
	archived = []
	for row in frappe.get_all(
		"Flow", filters={"archived": 0, "status": "Draft"}, fields=["name", "flow_name"]
	):
		if re.sub(r" \(\d+\)$", "", row.flow_name) in names:
			versions.set_archived(row.name, 1)
			archived.append(row.name)
	frappe.db.commit()  # nosemgrep
	# bench execute prints nothing for an empty result, and the spec reads the last line as JSON.
	return {"archived": archived}


def _seed_report_definitions():
	"""The standard report definitions (SOS-P5-01), made by the production function. Safe to run again."""
	from sellos.reports.engine import ensure_default_definitions

	ensure_default_definitions()


def _seed_report_views(admin):
	"""A shared saved view and a schedule (SOS-P5-04), made by the production functions as the Company Admin. Safe
	to run again: ones that exist are left alone."""
	from sellos.reports import exports

	with _as_user(admin):
		if not frappe.db.exists("Saved Report View", {"title": "Regression Weekly leads"}):
			exports.save_report_view(
				{
					"title": "Regression Weekly leads",
					"report": "leads-by-stage",
					"range_days": 30,
					"shared": 1,
				}
			)
		if not frappe.db.exists("Report Schedule", {"title": "Regression Monday report"}):
			exports.save_report_schedule(
				{
					"title": "Regression Monday report",
					"report": "leads-by-stage",
					"frequency": "Weekly",
					"weekday": "Monday",
					"send_hour": 8,
					"range_days": 7,
					"file_format": "PDF",
					"recipients": [admin],
				}
			)


def _seed_call_reports_regression():
	"""Seven calls on the regression leads (SOS-P2-11), through the fake provider and the production call
	functions, so the call reports have something to add up. Safe to run again: leads that already have a
	Call Log are left alone."""
	titles = {
		"soon": "Buyer Two",
		"months": "Queue Application",
		"forever": "Buyer One",
		"unknown": "Investor Four",
		"opted": "Buyer Three",
		"dnd": "DND Listed",
	}
	leads = {}
	for key, title in titles.items():
		client = frappe.db.get_value("Client", {"client_name": f"{REGRESSION_PREFIX}{title}"}, "name")
		lead = frappe.db.get_value("Lead", {"client": client}, "name") if client else None
		if not lead:
			return
		leads[key] = lead
	if frappe.db.exists("Call Log", {"lead": ["in", list(leads.values())]}):
		return
	place_report_calls(leads)


def _seed_bought_list(admin):
	"""Regression Bought One (Unknown) and Regression Bought Two (a do not call result of Yes, so Registered
	DND) from a bought list file (SOS-P1-12), made by the import API as the Company Admin. The file lists
	Two twice under different names to show the merge. Safe to run again."""
	from sellos.crm import api as crm

	if frappe.db.exists("Client", {"client_name": f"{REGRESSION_PREFIX}Bought One"}):
		return
	one, two = phones.in_mobile(1301), phones.in_mobile(1302)
	text = "\n".join(
		(
			"Name,Mobile,Email,City,DND Status",
			f"{REGRESSION_PREFIX}Bought One,{one},regression_bought_one@example.com,Pune,",
			f"{REGRESSION_PREFIX}Bought Two,{two},regression_bought_two@example.com,Thane,Yes",
			f"{REGRESSION_PREFIX}Bought Two Again,{two},,,",
		)
	)
	with _as_user(admin):
		crm.import_bought_list(text, list_name="Regression bought list")


def _seed_requirements(agent_one, agent_two):
	"""What two buyers want (SOS-P1-15), saved through the lead API by the agent who owns each lead.

	Buyer One wants a 2 or 3 BHK apartment under construction; Investor Four wants a ready plot or
	villa as an investment. Safe to run again: a lead that already has a budget is left alone.
	"""
	from sellos.crm import api as crm

	wants = (
		(
			agent_one,
			"Buyer One",
			{
				"budget_from": 8000000,
				"budget_to": 12000000,
				"configuration": ["2 BHK", "3 BHK"],
				"property_type": "Apartment",
				"preferred_localities": ["Andheri West", "Powai"],
				"purpose": "End use",
				"timeline": "Within 3 months",
				"possession": "Under construction",
			},
		),
		(
			agent_two,
			"Investor Four",
			{
				"budget_from": 20000000,
				"budget_to": 30000000,
				"configuration": ["4 BHK and above"],
				"property_type": "Villa",
				"preferred_localities": ["Alibaug"],
				"purpose": "Investment",
				"timeline": "3 to 6 months",
				"possession": "Ready",
			},
		),
	)
	for user, title, values in wants:
		client = frappe.db.get_value("Client", {"client_name": f"{REGRESSION_PREFIX}{title}"}, "name")
		lead = frappe.db.get_value("Lead", {"client": client}, ["name", "budget_from"], as_dict=True)
		if lead and not lead.budget_from:
			with _as_user(user):
				crm.save_lead(name=lead.name, values=values)


def _seed_twin_clients(admin, agent_one):
	"""One person entered twice (SOS-P1-16), through the CRM API as the Company Admin.

	Twin A and Twin B each have a lead and an activity and are given the same email. Safe to run
	again: when Twin A is already there nothing is made.
	"""
	from sellos.crm import api as crm

	if frappe.db.exists("Client", {"client_name": f"{REGRESSION_PREFIX}Twin A"}):
		return
	with _as_user(admin):
		for letter, seed, source in (("A", 111, "Website"), ("B", 112, "Walk in")):
			client = crm.save_client(
				values={
					"client_name": f"{REGRESSION_PREFIX}Twin {letter}",
					"client_type": "Buyer",
					"email": "regression_twin@example.com",
					"city": "Mumbai",
					"phone": phones.in_mobile(seed),
				}
			)
			lead = crm.save_lead(
				values={"client": client["name"], "source": source, "assigned_to": agent_one}
			)
			crm.add_activity(lead["lead"]["name"], "Call", f"Regression twin {letter} first call")


def _seed_lead_sources(admin):
	"""The lead sources (SOS-P1-20), through the CRM API as the Company Admin. Safe to run again.

	Regression Roadshow is a source the company added and Regression Old Hoarding one it disabled.
	Regression Buyer Three came through the Roadshow, under the campaign Diwali 2026 hoardings.
	"""
	from sellos.crm import api as crm

	with _as_user(admin):
		have = {row["name"] for row in crm.list_lead_sources(include_disabled=1)["sources"]}
		if "Regression Roadshow" not in have:
			crm.save_lead_source(values={"source_name": "Regression Roadshow"})
		if "Regression Old Hoarding" not in have:
			crm.save_lead_source(values={"source_name": "Regression Old Hoarding"})
			crm.save_lead_source(name="Regression Old Hoarding", values={"enabled": 0})
		client = frappe.db.get_value("Client", {"client_name": f"{REGRESSION_PREFIX}Buyer Three"}, "name")
		lead = frappe.db.get_value("Lead", {"client": client}, "name") if client else None
		if lead:
			crm.save_lead(
				name=lead, values={"source": "Regression Roadshow", "campaign": "Diwali 2026 hoardings"}
			)


def _seed_follow_ups(agent_one):
	"""An overdue follow up on Buyer Two and one due in ten minutes on Buyer One (SOS-P1-22), saved through
	the task API by their agent. Safe to run again: a follow up that exists is left alone. The times are
	relative to the run, so a run later in the day finds them overdue."""
	from sellos.crm import api as crm

	plan = (
		("Buyer Two", "Regression chase the site visit", add_to_date(now_datetime(), hours=-2)),
		("Buyer One", "Regression ring back soon", add_to_date(now_datetime(), minutes=10)),
	)
	for who, title, when in plan:
		lead = frappe.db.get_value("Lead", {"lead_title": ["like", f"{REGRESSION_PREFIX}{who}%"]}, "name")
		if not lead or frappe.db.exists("Lead Task", {"lead": lead, "title": title}):
			continue
		with _as_user(agent_one):
			crm.save_task(
				values={
					"lead": lead,
					"title": title,
					"due_at": when,
					"status": "Open",
					"assigned_to": agent_one,
				}
			)


def _seed_notifications(agent_one):
	"""A site visit tomorrow on Buyer One, scheduled by its agent through the visit API, and one run of the
	scheduler's notification functions (SOS-P1-23). Safe to run again: a visit that exists is left alone and
	a notification is never made twice."""
	from sellos.crm import api as crm
	from sellos.crm import notifications

	lead = frappe.db.get_value("Lead", {"lead_title": ["like", f"{REGRESSION_PREFIX}Buyer One%"]}, "name")
	project = f"{REGRESSION_PREFIX}Tomorrow Heights"
	if lead and not frappe.db.exists("Site Visit", {"lead": lead, "project_name": project}):
		stage = frappe.db.get_value("Lead", lead, "stage")
		with _as_user(agent_one):
			crm.save_site_visit(
				values={
					"lead": lead,
					"project_name": project,
					"visit_datetime": add_to_date(get_datetime(add_days(today(), 1)), hours=11),
					"status": "Scheduled",
				}
			)
			# Booking moves a lead to Site visit booked (SOS-P1-25). Buyer One stays where the stage flows
			# (SOS-P1-07) expect it, so the agent moves it back through the same API.
			if frappe.db.get_value("Lead", lead, "stage") != stage:
				crm.move_lead_stage(lead, stage)
	notifications.notify_follow_ups()
	notifications.notify_site_visits()


def _seed_site_visits(agent_one, agent_two):
	"""Tomorrow's site visits (SOS-P1-25), booked by their agents through the visit API: Regression Skyline
	Walkthrough on Regression Buyer Two (the gate agent's, confirmed by the agent after the call) and
	Regression Lakeside Tour on Regression Buyer Three (Regression Agent Two's). With Regression Tomorrow
	Heights (Not confirmed) on Buyer One, the gate agent's list of tomorrow's visits holds two and the
	Sales Manager's holds three. Safe to run again: a visit that exists is left alone."""
	from sellos.crm import api as crm

	plan = (
		(agent_one, "Buyer Two", "Regression Skyline Walkthrough", 15, "Confirmed"),
		(agent_two, "Buyer Three", "Regression Lakeside Tour", 16, None),
	)
	for agent, who, project, hour, confirmation in plan:
		lead = frappe.db.get_value("Lead", {"lead_title": ["like", f"{REGRESSION_PREFIX}{who}%"]}, "name")
		if not lead or frappe.db.exists("Site Visit", {"lead": lead, "project_name": project}):
			continue
		with _as_user(agent):
			visit = crm.save_site_visit(
				values={
					"lead": lead,
					"project_name": project,
					"visit_datetime": add_to_date(get_datetime(add_days(today(), 1)), hours=hour),
				}
			)
			if confirmation:
				crm.confirm_site_visit(visit["name"], confirmation)
	_seed_today_visit(agent_one)


def _seed_today_visit(agent_one):
	"""Regression Noon Walkthrough, a site visit at noon today on Regression Buyer Two (SOS-P1-26), booked by
	its agent through the visit API so that Today has a visit for today. Buyer Two is already on Site visit
	booked, so its stage does not move. Safe to run again: a visit that exists is left alone."""
	from sellos.crm import api as crm

	lead = frappe.db.get_value("Lead", {"lead_title": ["like", f"{REGRESSION_PREFIX}Buyer Two%"]}, "name")
	project = "Regression Noon Walkthrough"
	if not lead or frappe.db.exists("Site Visit", {"lead": lead, "project_name": project}):
		return
	with _as_user(agent_one):
		crm.save_site_visit(
			values={
				"lead": lead,
				"project_name": project,
				"visit_datetime": add_to_date(get_datetime(today()), hours=12),
			}
		)


def _seed_dormant_lead(admin, agent_one):
	"""Regression Dormant Eight (SOS-P1-24): a lead made through the API and then dated 30 days back, so
	it has had no activity for longer than the untouched period. Safe to run again."""
	from frappe.utils import add_days, now_datetime

	from sellos.crm import api as crm

	title = f"{REGRESSION_PREFIX}Dormant Eight"
	if frappe.db.exists("Client", {"client_name": title}):
		return
	with _as_user(admin):
		client = crm.save_client(
			values={
				"client_name": title,
				"client_type": "Buyer",
				"email": "regression_dormant_eight@example.com",
				"city": "Mumbai",
				"phone": phones.in_mobile(111),
			}
		)
		lead = crm.save_lead(
			values={
				"client": client["name"],
				"source": "Referral",
				"assigned_to": agent_one,
				"budget_to": 7000000,
			}
		)["lead"]["name"]
	frappe.db.set_value("Lead", lead, "creation", add_days(now_datetime(), -30), update_modified=False)


def _seed_queue_lead(admin, agent_one):
	"""Regression Queue Application (SOS-P2-09): a lead with a live Application consent, which lapses in
	three months, so the caller queue has lapsing leads with different expiries (this one after Buyer Two's
	Inquiry, which lapses in seven days). Made through the API. Safe to run again."""
	from sellos.crm import api as crm

	title = f"{REGRESSION_PREFIX}Queue Application"
	if frappe.db.exists("Client", {"client_name": title}):
		return
	with _as_user(admin):
		client = crm.save_client(
			values={"client_name": title, "client_type": "Buyer", "phone": phones.in_mobile(131)}
		)
		lead = crm.save_lead(
			values={"client": client["name"], "source": "Website", "assigned_to": agent_one}
		)["lead"]["name"]
	with _as_user(agent_one):
		crm.record_consent(lead, "Application", "https://example.com/regression/application-queue")


def _seed_sellers(admin, agent_one):
	"""Regression Seller One and Seller Two (SOS-P4-04): owners who want to sell, each a Lead on the Seller
	pipeline linked to a Client, made through the CRM API. Seller One is moved to Valuation shared by its own
	agent. Safe to run again."""
	from sellos.crm import api as crm

	if frappe.db.exists("Client", {"client_name": f"{REGRESSION_PREFIX}Seller One"}):
		return
	made = {}
	for title, seed in (("Seller One", 141), ("Seller Two", 142)):
		with _as_user(admin):
			client = crm.save_client(
				values={
					"client_name": f"{REGRESSION_PREFIX}{title}",
					"client_type": "Seller",
					"phone": phones.in_mobile(seed),
				}
			)
			made[title] = crm.save_lead(
				values={
					"client": client["name"],
					"pipeline": "Seller",
					"source": "Referral",
					"assigned_to": agent_one,
				}
			)["lead"]["name"]
	with _as_user(agent_one):
		crm.move_lead_stage(made["Seller One"], "Seller Qualified")
		crm.move_lead_stage(made["Seller One"], "Seller Valuation shared")


def _seed_mandates(agent_one):
	"""A Draft mandate for Regression Seller One and a Signed one, with a dossier, for Seller Two (SOS-P4-05),
	made by the sellers' agent through the mandate API. A seller that has a mandate is left alone, so it is safe
	to run again."""
	import base64

	from sellos.inventory import mandates
	from sellos.tests.files import tiny_pdf

	pdf = base64.b64encode(tiny_pdf()).decode()
	leads = {
		title: frappe.db.get_value("Lead", {"lead_title": ["like", f"{REGRESSION_PREFIX}Seller {title}%"]})
		for title in ("One", "Two")
	}
	if not all(leads.values()):
		return
	with _as_user(agent_one):
		if not frappe.db.exists("Mandate", {"lead": leads["One"]}):
			draft = mandates.save_mandate(
				{"lead": leads["One"], "mandate_type": "Exclusive", "term_months": 6, "fee_percent": 1.5}
			)["name"]
			mandates.add_dossier_note(
				draft, "Owner's reserve price", "Regression: the owner will not go below it."
			)
		if not frappe.db.exists("Mandate", {"lead": leads["Two"]}):
			# SOS-P7-11: it ends in 20 days, so it is on the Mandates ending list.
			started = add_days(add_months(today(), -12), 20)
			signed = mandates.save_mandate(
				{
					"lead": leads["Two"],
					"mandate_type": "Open",
					"term_months": 12,
					"fee_percent": 2,
					"start_date": started,
				}
			)["name"]
			mandates.sign_mandate(signed, "regression_mandate_signed.pdf", pdf)
			mandates.add_dossier_note(
				signed, "Access to the flat", "Regression: the caretaker holds the keys."
			)
			mandates.add_dossier_file(signed, "Title deed", "regression_mandate_deed.pdf", pdf)


def _seed_client_views(admin, agent_one):
	"""The client views (SOS-P5-05), through the CRM and inventory APIs: Regression Seller One gets the gate
	client user's email and the property Regression Seller One Flat, and Regression Enquirer One and Two are Buyer
	leads on that property. A seller that already has a property is left alone, so it is safe to run again."""
	from sellos.crm import api as crm
	from sellos.inventory import api as inventory

	seller = frappe.db.get_value("Client", {"client_name": f"{REGRESSION_PREFIX}Seller One"}, "name")
	lead = frappe.db.get_value("Lead", {"client": seller}, "name") if seller else None
	if not lead or frappe.db.get_value("Lead", lead, "property"):
		return
	with _as_user(admin):
		prop = inventory.save_property(
			{
				"title": f"{REGRESSION_PREFIX}Seller One Flat",
				"property_type": "Apartment",
				"city": "Mumbai",
				"carpet_area": 780,
			}
		)["name"]
	with _as_user(agent_one):
		crm.save_client(name=seller, values={"email": TEST_USERS["client"]["email"]})
		crm.save_lead(name=lead, values={"property": prop})
		for label, seed in (("One", 5105), ("Two", 5106)):
			client = crm.save_client(
				values={
					"client_name": f"{REGRESSION_PREFIX}Enquirer {label}",
					"client_type": "Buyer",
					"phone": phones.in_mobile(seed),
				}
			)
			crm.save_lead(
				values={
					"client": client["name"],
					"source": "Website",
					"assigned_to": agent_one,
					"property": prop,
				}
			)


def _seed_deals(admin, agent_one):
	"""An approved deal on a unit and a pending deal on a property (SOS-P4-06), made by the Company Admin through
	the deal API. A client that has a deal is left alone, so it is safe to run again."""
	from sellos.crm import api as crm
	from sellos.inventory import commissions, deals

	project = frappe.db.get_value("Project", {"project_name": "Regression Heights"}, "name")
	unit = frappe.db.get_value("Unit", {"project": project, "unit_number": "1201"}, "name")
	prop = frappe.db.get_value("Property", {"title": "Regression Resale Flat"}, "name")
	firm = frappe.db.get_value("Channel Partner Firm", {"firm_name": "Regression Firm Approved"}, "name")
	if not (project and unit and prop and firm):
		return
	with _as_user(admin):
		# SOS-P7-04: Regression Heights pays 2 percent of the agreement value from 1 January 2020, so the approved
		# deal below gets a Due payout. A project that has a rate is left alone, so this is safe to run again.
		if not frappe.db.exists("Commission Rate", {"project": project}):
			commissions.save_commission_rate(
				{"project": project, "rate_type": "Percentage", "value": 2, "start_date": "2020-01-01"}
			)
		for title, target, price, commission, splits in (
			(
				"One",
				{"unit": unit},
				10000000,
				200000,
				[
					{"party_type": "Agent", "agent": agent_one, "percent": 50},
					{"party_type": "Channel Partner", "partner_firm": firm, "percent": 20},
					{"party_type": "Company", "percent": 30},
				],
			),
			(
				"Two",
				{"property": prop},
				8200000,
				123000,
				[
					{"party_type": "Agent", "agent": agent_one, "percent": 40},
					{"party_type": "Company", "percent": 60},
				],
			),
		):
			name = f"{REGRESSION_PREFIX}Deal Buyer {title}"
			client = (
				frappe.db.get_value("Client", {"client_name": name}, "name")
				or crm.save_client(values={"client_name": name, "client_type": "Buyer"})["name"]
			)
			if frappe.db.exists("Deal", {"client": client}):
				continue
			made = deals.save_deal(
				{
					"client": client,
					**target,
					"price": price,
					"commission_amount": commission,
					"splits": splits,
				}
			)["name"]
			if title == "One":
				deals.approve_splits(made)


def make_gate_deal():
	"""A client, a property, an approved channel partner firm and the test agent for the deal spec (tests only,
	SOS-P4-06). The client and the property are named "Gate Deal ...", so remove_seeded_leads takes them and the
	deals the spec records away. Returns their labels."""
	from sellos.crm import api as crm

	_test_users()
	tag = frappe.generate_hash(length=6)
	firm = seed_gate_partner_firm("approved")["name"]
	with _as_user(TEST_USERS["company_admin"]["email"]):
		client = crm.save_client(
			values={"client_name": f"Gate Deal {tag}", "client_type": "Buyer", "phone": phones.in_mobile(145)}
		)
		prop = frappe.get_doc(
			{
				"doctype": "Property",
				"title": f"Gate Deal Flat {tag}",
				"property_type": "Apartment",
				"city": "Pune",
				"carpet_area": 500,
			}
		).insert()
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {
		"client": client["client_name"],
		"property": prop.title,
		"agent": frappe.db.get_value("User", TEST_USERS["agent"]["email"], "full_name"),
		"firm": frappe.db.get_value("Channel Partner Firm", firm, "firm_name"),
	}


def make_gate_commission(stage="due"):
	"""For the commission spec (tests only, SOS-P7-04): the gate channel partner's firm Approved, a project with
	the unit C101, and an approved deal of the client "Gate Deal Commission ..." on it: Rs 80,00,000, booked today, the partner holding 20 percent of the split. All through the production methods. The stage is
	"waiting" (no commission rate yet, so no payout), "due" (a rate of 2 percent from 1 January 2026, so a Due
	payout of Rs 32,000.00) or "paid" (that payout approved and paid, reference UTR-GATE-704, today).
	remove_gate_commission takes it all away."""
	from sellos.crm import api as crm
	from sellos.inventory import api, commissions, deals

	_test_users()
	firm = seed_gate_partner_firm("approved")["name"]
	tag = frappe.generate_hash(length=6)
	agent = TEST_USERS["agent"]["email"]
	with _as_user(TEST_USERS["company_admin"]["email"]):
		developer = api.save_developer(
			{"developer_name": f"{GATE_INVENTORY_PREFIX}Commission Developer {tag}"}
		)
		project = api.save_project(
			{
				"project_name": f"{GATE_INVENTORY_PREFIX}Commission {tag}",
				"developer": developer["name"],
				"rera_number": f"P5180{int(tag, 16) % 10**7:07d}",
				"city": "Pune",
			}
		)["name"]
		unit = api.save_unit({"project": project, "unit_number": "C101", "carpet_area": 640})["name"]
		client = crm.save_client(
			values={
				"client_name": f"Gate Deal Commission {tag}",
				"client_type": "Buyer",
				"phone": phones.in_mobile(146),
			}
		)
		deal = deals.save_deal(
			{
				"client": client["name"],
				"unit": unit,
				"price": 8000000,
				"deal_date": str(today()),
				"commission_amount": 160000,
				"splits": [
					{"party_type": "Agent", "agent": agent, "percent": 50},
					{"party_type": "Channel Partner", "partner_firm": firm, "percent": 20},
					{"party_type": "Company", "percent": 30},
				],
			}
		)["name"]
		deals.approve_splits(deal)
		if stage in ("due", "paid"):
			commissions.save_commission_rate(
				{"project": project, "rate_type": "Percentage", "value": 2, "start_date": "2026-01-01"}
			)
		if stage == "paid":
			payout = frappe.db.get_value("Commission Payout", {"deal": deal, "partner_firm": firm})
			commissions.move_payout(payout, "Approved")
			commissions.move_payout(payout, "Paid", payment_reference="UTR-GATE-704", paid_on=str(today()))
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {
		"client": client["client_name"],
		"project": frappe.db.get_value("Project", project, "project_name"),
		"firm": frappe.db.get_value("Channel Partner Firm", firm, "firm_name"),
		"deal": deal,
		"today": str(today()),
	}


def remove_gate_commission():
	"""Remove what make_gate_commission made (tests only, SOS-P7-04): the deal, its payouts, the rates, the
	client, the project and the firm. The app never deletes them: this is the spec cleaning up after itself."""
	remove_seeded_leads()
	remove_gate_inventory()
	return remove_gate_partner_firms()


def make_gate_seller():
	"""A client for the seller spec to make a seller from (tests only, SOS-P4-04). remove_seeded_leads takes
	it, and the seller the spec makes, away."""
	from sellos.crm import api as crm

	_test_users()
	tag = frappe.generate_hash(length=6)
	name = f"Gate Seller {tag}"
	with _as_user(TEST_USERS["company_admin"]["email"]):
		crm.save_client(values={"client_name": name, "client_type": "Seller", "phone": phones.in_mobile(143)})
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"client_name": name}


def make_gate_mandate_seller():
	"""A seller lead the test agent owns, for the mandate spec (tests only, SOS-P4-05), and a valid PDF to sign
	with. The client is named "Gate Seller Mandate <tag>", so remove_seeded_leads takes it, its lead and the
	mandate the spec records, away. Returns the lead's name and title and the PDF as base64."""
	import base64

	from sellos.crm import api as crm
	from sellos.tests.files import tiny_pdf

	_test_users()
	tag = frappe.generate_hash(length=6)
	with _as_user(TEST_USERS["company_admin"]["email"]):
		client = crm.save_client(
			values={
				"client_name": f"Gate Seller Mandate {tag}",
				"client_type": "Seller",
				"phone": phones.in_mobile(144),
			}
		)
		lead = crm.save_lead(
			values={
				"client": client["name"],
				"source": "Referral",
				"pipeline": "Seller",
				"assigned_to": TEST_USERS["agent"]["email"],
			}
		)["lead"]
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {
		"lead": lead["name"],
		"title": lead["lead_title"],
		"pdf": base64.b64encode(tiny_pdf()).decode(),
	}


def make_gate_expiring_mandate():
	"""A seller the test agent owns with a signed mandate that ends in 10 days, for the Mandates ending spec (tests
	only, SOS-P7-11), and a valid PDF for the renewal. The client is named "Gate Seller Mandate <tag>", so
	remove_seeded_leads takes it, its lead and mandate away. Returns the seller's title, the new end date to renew
	to and the PDF as base64."""
	import base64

	from sellos.inventory import mandates

	made = make_gate_mandate_seller()
	started = add_days(add_months(today(), -6), 10)
	with _as_user(TEST_USERS["agent"]["email"]):
		name = mandates.save_mandate(
			{
				"lead": made["lead"],
				"mandate_type": "Exclusive",
				"term_months": 6,
				"fee_percent": 1.5,
				"start_date": started,
			}
		)["name"]
		mandates.sign_mandate(name, "gate_expiring_signed.pdf", made["pdf"])
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {
		"title": made["title"],
		"new_end_date": str(add_months(today(), 12)),
		"pdf": base64.b64encode(base64.b64decode(made["pdf"]) + b"% renewal").decode(),
	}


def make_gate_mandates():
	"""A seller with a Draft mandate and another with a signed one, for the signing and Dossier PDF spec (tests only,
	SOS-LOOP). The clients are named "Gate Seller Mandate <tag>", so remove_seeded_leads takes them away. Returns the two
	mandates' names."""
	import base64

	from sellos.crm import api as crm
	from sellos.inventory import mandates
	from sellos.tests.files import tiny_pdf

	_test_users()
	tag = frappe.generate_hash(length=6)
	made = {}
	with _as_user(TEST_USERS["company_admin"]["email"]):
		for kind, seed in (("draft", 145), ("signed", 146)):
			client = crm.save_client(
				values={
					"client_name": f"Gate Seller Mandate {kind} {tag}",
					"client_type": "Seller",
					"phone": phones.in_mobile(seed),
					"email": f"gate.{kind}.{tag}@example.com",
				}
			)
			lead = crm.save_lead(
				values={
					"client": client["name"],
					"source": "Referral",
					"pipeline": "Seller",
					"assigned_to": TEST_USERS["agent"]["email"],
				}
			)["lead"]
			mandate = mandates.save_mandate(
				{"lead": lead["name"], "mandate_type": "Exclusive", "term_months": 6, "fee_percent": 1.5}
			)["name"]
			if kind == "signed":
				mandates.sign_mandate(mandate, "gate-signed.pdf", base64.b64encode(tiny_pdf()).decode())
			made[kind] = mandate
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return made


def reset_company_profile_and_docuseal():
	"""Clear the Company Profile fields and the DocuSeal settings a spec saved (tests only, SOS-LOOP)."""
	reset_integrations()  # SOS-INT-1: the recorded DocuSeal test lives with the other integrations
	doc = frappe.get_doc("SellOS Settings")
	for field in (
		"brand_color",
		"accent_color",
		"rera_number",
		"website",
		"footer_text",
		"docuseal_url",
		"docuseal_signer_name",
		"docuseal_signer_email",
	):
		doc.set(field, None)
	doc.flags.ignore_permissions = True
	doc.save()
	frappe.db.delete(
		"__Auth",
		{"doctype": "SellOS Settings", "fieldname": ["in", ["docuseal_api_key", "docuseal_webhook_secret"]]},
	)
	frappe.clear_document_cache("SellOS Settings", "SellOS Settings")
	frappe.db.commit()  # nosemgrep
	return {"reset": True}


def reset_integrations():
	"""Clear the Integration Settings a spec saved and the recorded connection tests (tests only, SOS-INT-1)."""
	doc = frappe.get_doc("Integration Settings")
	for field in doc.meta.get_valid_columns():
		if field not in ("name", "owner", "creation", "modified", "modified_by", "docstatus", "idx"):
			doc.set(field, None)
	doc.flags.ignore_permissions = True
	doc.save()
	frappe.db.delete("__Auth", {"doctype": "Integration Settings"})
	frappe.clear_document_cache("Integration Settings", "Integration Settings")
	from sellos import mail

	mail.apply_email_settings()  # blank details switch the SellOS Outgoing account off (SOS-INT-2)
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"reset": True}


def _seed_pipeline_stages():
	"""Move some regression leads along the buyer pipeline (SOS-P1-07), through the production API as
	each lead's own agent. A lead that has left the first stage is left alone, so it is safe to run again."""
	from sellos.crm import api as crm

	first = pipeline.first_stage()
	plan = {
		"Buyer One": ["Contacted", "Qualified"],
		"Buyer Two": ["Site visit booked"],
		"Buyer Three": ["Contacted"],
		"Investor Four": ["Contacted"],
		"NRI Five": ["Nurture"],
	}
	for title, stages in plan.items():
		lead = frappe.db.get_value(
			"Lead",
			{"lead_title": ["like", f"{REGRESSION_PREFIX}{title}%"]},
			["name", "assigned_to", "stage"],
			as_dict=True,
		)
		if not lead or lead.stage != first:
			continue
		with _as_user(lead.assigned_to):
			for stage in stages:
				crm.move_lead_stage(lead.name, stage)


def _seed_call_outcomes(admin, agent_one):
	"""The call outcome and lost reason lists and one call logged by hand (SOS-P1-21), through the CRM
	API: the Company Admin adds an outcome and a lost reason, and the first agent logs a call on
	Regression Buyer Two. Safe to run again: each is looked up first."""
	from sellos.crm import api as crm
	from sellos.crm import call_outcomes

	call_outcomes.ensure_defaults()
	with _as_user(admin):
		have = {row["name"] for row in crm.list_call_outcomes(include_disabled=1)["outcomes"]}
		if "Regression Sent brochure" not in have:
			crm.save_call_outcome(
				values={
					"outcome_name": "Regression Sent brochure",
					"needs_follow_up": 1,
					"suggested_stage": "Contacted",
				}
			)
		have = {row["name"] for row in crm.list_lost_reasons(include_disabled=1)["lost_reasons"]}
		if "Regression Price too high" not in have:
			crm.save_lost_reason(values={"reason_name": "Regression Price too high"})
	client = frappe.db.get_value("Client", {"client_name": f"{REGRESSION_PREFIX}Buyer Two"}, "name")
	lead = frappe.db.get_value("Lead", {"client": client}, "name") if client else None
	if lead and not frappe.db.exists("Lead Activity", {"lead": lead, "outcome": "Busy"}):
		with _as_user(agent_one):
			crm.log_call(
				lead,
				"Busy",
				notes="Regression call, in a meeting",
				duration_seconds=120,
				follow_up_at=add_to_date(now_datetime(), days=1),
			)


def remove_gate_call_lists():
	"""Remove what the call outcome spec committed (tests only, SOS-P1-21): the outcomes named Gate Outcome
	and the lost reasons named Gate Reason. Run remove_seeded_leads first, so no call still names them."""
	outcomes = frappe.get_all("Call Outcome", filters={"name": ["like", "Gate Outcome %"]}, pluck="name")
	reasons = frappe.get_all("Lost Reason", filters={"name": ["like", "Gate Reason %"]}, pluck="name")
	for doctype, names in (("Call Outcome", outcomes), ("Lost Reason", reasons)):
		if names:
			frappe.db.delete("Version", {"ref_doctype": doctype, "docname": ["in", names]})
			frappe.db.delete(doctype, {"name": ["in", names]})
	frappe.db.commit()  # nosemgrep
	return {"outcomes": len(outcomes), "lost_reasons": len(reasons)}


SEEDED_USERS = (
	("regression_new_agent@example.com", "Regression New Agent", 301),
	("regression_agent_no_mobile@example.com", "Regression Agent No Mobile", None),
	("regression_former_agent@example.com", "Regression Former Agent", 302),
)


def _seed_users(admin):
	"""Three invited users, one of them deactivated with work waiting (SOS-P1-17), through the production
	methods as the Company Admin. The invitation mail is switched off, so no mail is ever sent."""
	from unittest.mock import patch

	from sellos.access import users
	from sellos.crm import api as crm

	with _as_user(admin), patch.object(users, "mail_ready", return_value=False):
		for email, first_name, seed in SEEDED_USERS:
			email = _mapped(email)
			if not frappe.db.exists("User", email):
				if _guarded():
					_skip_record(f"invitation of {email} (an invitation makes a user)")
					continue
				users.invite_user(
					email, first_name, "SellOS Agent", "", phones.in_mobile(seed) if seed else ""
				)
		former = _mapped(SEEDED_USERS[2][0])
		handover = _mapped(SEEDED_USERS[1][0])  # SOS-P1-19: a leaving agent's work goes to another agent
		if _guarded() and not (frappe.db.exists("User", former) and frappe.db.exists("User", handover)):
			_skip_record("Regression Former Agent Buyer, its lead and task (an agent it needs is missing)")
			return
		if not frappe.db.exists("Client", {"client_name": f"{REGRESSION_PREFIX}Former Agent Buyer"}):
			client = crm.save_client(
				values={
					"client_name": f"{REGRESSION_PREFIX}Former Agent Buyer",
					"client_type": "Buyer",
					"phone": phones.in_mobile(303),
				}
			)
			lead = crm.save_lead(
				values={"client": client["name"], "source": "Website", "assigned_to": former}
			)
			crm.save_task(
				values={
					"lead": lead["lead"]["name"],
					"title": f"{REGRESSION_PREFIX}Call the buyer back",
					"due_date": add_days(today(), 1),
					"assigned_to": former,
				}
			)
		if frappe.db.get_value("User", former, "enabled"):
			if _guarded():
				_skip_record(f"deactivation of {former} (it is a real user, left as it is)")
			else:
				users.deactivate_user(former, reassign_to=handover)


def seed_user_work(email):
	"""Give a user one open lead and one open task, for the users spec (tests only, SOS-P1-17). The client
	is named Gate Consent Users, so remove_seeded_leads removes the lead and the task afterwards."""
	from sellos.crm import api as crm

	_test_users()
	tag = frappe.generate_hash(length=6)
	with _as_user(TEST_USERS["company_admin"]["email"]):
		client = crm.save_client(
			values={
				"client_name": f"Gate Consent Users {tag}",
				"client_type": "Buyer",
				"phone": phones.in_mobile(304),
			}
		)
		lead = crm.save_lead(values={"client": client["name"], "source": "Website", "assigned_to": email})
		task = crm.save_task(
			values={
				"lead": lead["lead"]["name"],
				"title": "Gate users task",
				"due_date": add_days(today(), 2),
				"assigned_to": email,
			}
		)
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"lead": lead["lead"]["name"], "task": task["name"]}


GATE_USER_PREFIX = "gate_invited_"


def gate_user_email(tag):
	return {"email": f"{GATE_USER_PREFIX}{tag}@example.com"}


def set_gate_user_password(email):
	"""Set the password of a user the users spec invited, as the invitation link would (tests only,
	SOS-P1-17: the spec has no mail to read the link from). Returns {"user", "password"}."""
	from frappe.utils.password import update_password

	if not email.startswith(GATE_USER_PREFIX) or not frappe.db.exists("User", email):
		raise ValueError("Only a user the users spec invited.")
	update_password(email, PASSWORD)
	frappe.db.commit()  # the browser signs in from another process  # nosemgrep
	return {"user": email, "password": PASSWORD}


def remove_gate_users():
	"""Remove the users the users spec invited (email starting gate_invited_), with their contacts,
	sessions and history (tests only, SOS-P1-17). Run remove_seeded_leads first. The app never deletes a user."""
	emails = frappe.get_all("User", filters={"name": ["like", f"{GATE_USER_PREFIX}%"]}, pluck="name")
	for email in emails:
		frappe.db.delete("Sessions", {"user": email})
		frappe.db.delete("Version", {"ref_doctype": "User", "docname": email})
		for contact in frappe.get_all("Contact", filters={"email_id": email}, pluck="name"):
			frappe.delete_doc("Contact", contact, force=True, ignore_permissions=True)
		frappe.delete_doc("User", email, force=True, ignore_permissions=True)
	frappe.db.commit()  # nosemgrep
	return {"users": len(emails)}


def _seed_support_grants(admin):
	"""Two support grants, through the production API (SOS-P1-13): one ended early, one still active."""
	from sellos.access import support

	support_user = TEST_USERS["platform_admin"]["email"]
	with _as_user(admin):
		ended = support.grant_support_access(support_user, 60, "Regression help with an import")
		support.revoke_support_access(ended["name"])
		support.grant_support_access(support_user, 120, "Regression walkthrough of the leads report")


def _seed_telephony(admin):
	"""The Plivo India account saved once (SOS-P2-01), through the production API, with the fake provider.

	The keys are fake ones that the fake provider accepts, so Test connection works on the regression
	site without the real provider. Safe to run again: an account that is already saved is left alone.
	"""
	from sellos.telephony import settings

	use_fake_telephony_provider()
	with _as_user(admin):
		if settings.get_telephony_settings()["configured"]:
			return
		settings.save_telephony_settings(
			auth_id=TELEPHONY_FAKE_ID,
			auth_token=TELEPHONY_FAKE_TOKEN,
			phone_number=landline_022(TELEPHONY_SEED),
		)


CLICK_TO_CALL_SEED = 2301
SHORTLIST_AGENT_SEED = 7109  # SOS-P7-09: the gate agent's mobile number on the shortlist the client reads


def _seed_click_to_call_agent(admin, agent, seed=None):
	"""The agent's Indian mobile number (SOS-P2-07), saved by the Company Admin through the users API, so
	click to call can ring them first. Safe to run again: a number already saved is left alone."""
	from sellos.access import users

	if frappe.db.get_value("User", agent, "mobile_no"):
		return
	with _as_user(admin):
		users.save_user(agent, {"mobile_no": phones.in_mobile(seed or CLICK_TO_CALL_SEED)})


CALLING_RULES_SEED = 2401
DND_QUEUE_SEED = 84  # the number of the caller queue's Unknown lead, made by seed_caller_queue


def _seed_calling_rules(admin, agent_one):
	"""Calling hours (saved, switched off) and a do not call list with one number (SOS-P2-10), through the
	Company Admin's methods. Regression DND Listed is a lead of the gate agent with that number, so it is
	Registered DND. Safe to run again: a lead that exists is left alone."""
	from sellos.crm import api as crm
	from sellos.telephony import dnd, hours

	title = f"{REGRESSION_PREFIX}DND Listed"
	if frappe.db.exists("Client", {"client_name": title}):
		return
	with _as_user(admin):
		hours.save_calling_hours(0, "09:00", "21:00", "Mon,Tue,Wed,Thu,Fri,Sat")
		client = crm.save_client(
			values={
				"client_name": title,
				"client_type": "Buyer",
				"phone": phones.in_mobile(CALLING_RULES_SEED),
			}
		)
		crm.save_lead(values={"client": client["name"], "source": "Website", "assigned_to": agent_one})
		dnd.import_do_not_call_list(phones.in_mobile(CALLING_RULES_SEED), "Regression list")


def seed_calling_rules():
	"""What the calling rules spec needs (SOS-P2-10): everything click to call needs, plus a calling window
	that is closed right now (so a spec can save it and see the refusal) and the number of the Unknown lead
	of the caller queue, which the spec imports as a do not call list. remove_calling_rules undoes it."""
	seed = seed_click_to_call()
	closed = ("14:00", "20:00") if frappe.utils.now_datetime().hour < 12 else ("01:00", "05:00")
	return {
		**seed,
		"closed_start": closed[0],
		"closed_end": closed[1],
		"dnd_number": phones.in_mobile(DND_QUEUE_SEED),
	}


def remove_calling_rules():
	"""Undo seed_calling_rules (tests only): the do not call list, the calling hours and click to call's data."""
	frappe.db.delete("Do Not Call Number", {"number": phones.in_mobile(DND_QUEUE_SEED)})
	return remove_click_to_call()


def seed_click_to_call():
	"""What the click to call spec needs (SOS-P2-07): the fake provider on, the Plivo account saved with fake
	keys and a 022 number, the test agent's Indian mobile number, and the caller queue's six leads (one for
	each consent case, SOS-P2-09) owned by the test agent. Returns the queue seed and the agent's number
	(the agent's own, which they may see). remove_click_to_call undoes it."""
	from sellos.access import users
	from sellos.telephony import settings

	use_fake_telephony_provider()
	seed = seed_caller_queue()
	admin = TEST_USERS["company_admin"]["email"]
	agent = TEST_USERS["agent"]["email"]
	with _as_user(admin):
		settings.save_telephony_settings(
			auth_id=TELEPHONY_FAKE_ID,
			auth_token=TELEPHONY_FAKE_TOKEN,
			phone_number=landline_022(TELEPHONY_SEED),
		)
		users.save_user(agent, {"mobile_no": phones.in_mobile(CLICK_TO_CALL_SEED)})
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return seed


def set_click_to_call_agent_mobile(abroad=True):
	"""Give the test agent a mobile number outside India (or an Indian one again), so the spec can check the
	clear error. The users API refuses a foreign number, so this goes to the field (tests only)."""
	agent = TEST_USERS["agent"]["email"]
	number = phones.au_mobile(CLICK_TO_CALL_SEED) if abroad else phones.in_mobile(CLICK_TO_CALL_SEED)
	frappe.db.set_value("User", agent, "mobile_no", number)
	frappe.db.commit()  # nosemgrep
	return {"abroad": bool(abroad)}


def play_click_to_call(step):
	"""Play one step of the fake provider's call for the test agent's latest click to call (SOS-P2-07).

	Steps: "agent_answers" (the agent's phone is answered, so the lead is rung), "lead_answers" and
	"hangup" (the lead's leg ends after 42 seconds). Each goes through the same function the Plivo webhook
	uses, so the Call Log moves as it would in a real call. Returns the call's status as the agent sees it."""
	from sellos.telephony import click_to_call, webhook
	from sellos.telephony.base import CallEvent

	agent = TEST_USERS["agent"]["email"]
	log = frappe.get_all(
		"Call Log", filters={"agent": agent}, order_by="creation desc", limit=1, pluck="name"
	)[0]
	call_id, lead_leg = frappe.db.get_value("Call Log", log, ["call_id", "lead_call_id"])
	events = {
		"agent_answers": CallEvent(call_id, "in-progress"),
		"lead_answers": CallEvent(lead_leg or "", "in-progress"),
		"hangup": CallEvent(lead_leg or "", "completed", duration=42),
	}
	webhook.apply_plivo_event(events[step])
	frappe.db.commit()  # nosemgrep
	with _as_user(agent):
		return click_to_call.call_status(log)


def remove_click_to_call():
	"""Undo seed_click_to_call (tests only): the agent's Call Logs and Consent Checks, the telephony account,
	the agent's mobile number and the six leads. The app deletes none of them, so this goes to the tables."""
	agent = TEST_USERS["agent"]["email"]
	logs = frappe.get_all("Call Log", filters={"agent": agent}, pluck="name")
	if logs:
		frappe.db.delete("Consent Check", {"reference_doctype": "Call Log", "reference_name": ["in", logs]})
		frappe.db.delete("Version", {"ref_doctype": "Call Log", "docname": ["in", logs]})
		frappe.db.delete("Call Log", {"name": ["in", logs]})
	frappe.db.set_value("User", agent, "mobile_no", "")
	remove_telephony_settings()
	return remove_seeded_leads()


# SOS-P2-11: the calls the call reports are checked with. Each row is (lead key, purpose, state, seconds,
# cost in paise, days ago, who clicked). Cost and talk time are what the provider's last event says.
REPORT_CALL_PLAN = (
	("soon", "Service", "completed", 125, 300, 2, "agent"),
	("months", "Service", "completed", 61, 150, 3, "agent"),
	("forever", "Transactional", "completed", 30, 100, 5, "company_admin"),
	("unknown", "Service", "no-answer", 0, 0, 5, "agent"),
	("opted", "Transactional", "busy", 0, 0, 40, "agent"),
	("dnd", "Service", "completed", 600, 1000, 10, "company_admin"),
	("unknown", "Transactional", "failed", 0, 0, 1, "agent"),
)


def place_report_calls(leads, plan=REPORT_CALL_PLAN):
	"""Place the plan's calls through the fake provider and the production call functions (SOS-P2-11), and
	return one dict per call: its log, lead key, purpose, state, seconds, rupees, day and who clicked.

	`leads` maps each lead key to a lead name. The fake provider takes the call, the provider's last event
	(through apply_event, as the webhook does) sets its state, seconds and cost, and the call's day and
	agent are set on the log, because a fake call starts now and nobody clicked. Does not commit."""
	from sellos.telephony import call_log, settings
	from sellos.telephony.base import CallEvent

	_test_users()
	admin = TEST_USERS["company_admin"]["email"]
	frappe.db.set_single_value("Telephony Settings", "provider", "fake")
	with _as_user(admin):
		settings.save_telephony_settings(
			auth_id=TELEPHONY_FAKE_ID,
			auth_token=TELEPHONY_FAKE_TOKEN,
			phone_number=landline_022(TELEPHONY_SEED),
		)
	made = []
	for key, purpose, state, seconds, paise, days_ago, who in plan:
		log = call_log.place_logged_call(leads[key], purpose)["log"]
		call_id = frappe.db.get_value("Call Log", log, "call_id")
		call_log.apply_event(CallEvent(call_id, state, duration=seconds), cost=paise, cost_unit="paise")
		started = add_days(now_datetime(), -days_ago)
		agent = TEST_USERS[who]["email"]
		frappe.db.set_value("Call Log", log, {"started_on": started, "agent": agent})
		made.append(
			{
				"log": log,
				"lead_key": key,
				"purpose": purpose,
				"state": state,
				"seconds": seconds,
				"rupees": paise / 100,
				"day": str(get_datetime(started).date()),
				"agent": agent,
			}
		)
	return made


def call_log_totals(from_date, to_date):
	"""What the Call Log table itself holds for the two days (SOS-P2-11), read with SQL that shares no code
	with the report, so a spec can check the report against it: calls, connected, seconds and rupees."""
	row = frappe.db.sql(
		"""select count(*), coalesce(sum(state = 'completed' and duration > 0), 0),
			coalesce(sum(duration), 0), coalesce(sum(cost_rupees), 0)
		from `tabCall Log` where date(started_on) between %s and %s""",
		(from_date, to_date),
	)[0]
	return {"calls": int(row[0]), "connected": int(row[1]), "seconds": int(row[2]), "rupees": float(row[3])}


REPORT_ENGINE_LEADS = (
	# source, stage the agent moves it to (None: it stays on New)
	("Website", None),
	("Website", "Contacted"),
	("Referral", None),
	("Referral", "Qualified"),
)


def report_engine_figures(start, end):
	"""What the Lead table itself holds for the two days (SOS-P5-01): the leads by stage, for the company and
	for the gate agent (the ones they own or are assigned), read with SQL that shares no code with the report
	engine, so a spec can check the Reports screen against it."""
	agent = TEST_USERS["agent"]["email"]
	everyone = frappe.db.sql(
		"""select stage, count(*) from `tabLead` where archived = 0 and date(creation) between %s and %s
		group by stage""",
		(start, end),
	)
	own = frappe.db.sql(
		"""select stage, count(*) from `tabLead` where archived = 0 and date(creation) between %s and %s
		and (owner = %s or assigned_to = %s) group by stage""",
		(start, end, agent, agent),
	)
	# SOS-P5-02: the buyer leads by source and the gate agent's leads (the Business reports read the buyer funnel).
	sources = frappe.db.sql(
		"""select source, count(*) from `tabLead` where archived = 0 and pipeline = 'Buyer'
		and date(creation) between %s and %s group by source""",
		(start, end),
	)
	mine = frappe.db.sql(
		"""select count(*) from `tabLead` where archived = 0 and pipeline = 'Buyer' and assigned_to = %s
		and date(creation) between %s and %s""",
		(agent, start, end),
	)[0][0]
	return {
		"all": {k: int(v) for k, v in everyone},
		"agent": {k: int(v) for k, v in own},
		"buyer_sources": {k or "": int(v) for k, v in sources},
		"agent_buyer_leads": int(mine),
	}


def seed_report_engine():
	"""What the Reports spec needs (SOS-P5-01): the standard report definitions and four leads of the gate agent
	made through sellos.crm.api (two Website, two Referral, moved by the agent to Contacted and Qualified), and
	the last 30 days with what the Lead table holds for them (SOS-P5-02: also the buyer leads by source and
	the gate agent's buyer leads, which the Business reports spec checks). remove_report_engine undoes it."""
	from sellos.crm import api as crm
	from sellos.reports.engine import ensure_default_definitions

	_test_users()
	admin = TEST_USERS["company_admin"]["email"]
	agent = TEST_USERS["agent"]["email"]
	ensure_default_definitions()
	tag = frappe.generate_hash(length=6)
	leads = []
	for seed, (source, stage) in enumerate(REPORT_ENGINE_LEADS, start=5101):
		with _as_user(admin):
			client = crm.save_client(
				values={
					"client_name": f"Gate Report Engine {tag} {seed}",
					"client_type": "Buyer",
					"phone": phones.in_mobile(seed),
				}
			)
			lead = crm.save_lead(values={"client": client["name"], "source": source, "assigned_to": agent})
		name = lead["lead"]["name"]
		if stage:
			with _as_user(agent):
				crm.move_lead_stage(name, stage)
		leads.append(name)
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	start, end = str(add_days(today(), -29)), str(today())
	return {"leads": leads, "from_date": start, "to_date": end, "figures": report_engine_figures(start, end)}


def remove_report_engine():
	"""Undo seed_report_engine (tests only): the four leads, and the summary tables a spec refreshed. The app
	deletes no lead, so this goes to the tables."""
	frappe.db.delete("Report Summary")
	for name in frappe.get_all("Report Definition", pluck="name"):
		frappe.db.set_value(
			"Report Definition", name, {"summarised_to": None, "last_refreshed": None}, update_modified=False
		)
	return remove_seeded_leads()


def remove_report_exports():
	"""Undo what the Reports spec of SOS-P5-04 made through the screen (tests only): the views and schedules named
	Gate P504 and every export log. The app deletes no log, so this goes to the tables."""
	frappe.db.delete("Report Export Log")
	frappe.db.delete("Saved Report View", {"title": ["like", "Gate P504%"]})
	for name in frappe.get_all("Report Schedule", filters={"title": ["like", "Gate P504%"]}, pluck="name"):
		frappe.db.delete("Report Schedule Recipient", {"parent": name})
		frappe.db.delete("Report Schedule", {"name": name})
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"removed": True}


PORTAL_LEADS = (
	# stage the lead is on, who holds it (the gate partner, or the gate agent, whom the partner must not see)
	("New", "partner"),
	("New", "partner"),
	("Contacted", "partner"),
	("New", "agent"),
)
PORTAL_USAGE = {
	"portalone": (4, 10, 6, 300, "12.50"),
	"portaltwo": (2, 5, 2, 100, "0.75"),
	"portalthree": (0, 0, 0, 0, "0"),
}


def portal_figures(start, end):
	"""What the Lead table itself holds for the gate partner for the two days (SOS-P5-03), by stage, read with
	SQL that shares no code with the report, so a spec can check Your results against it."""
	partner = TEST_USERS["channel_partner"]["email"]
	rows = frappe.db.sql(
		"""select stage, count(*) from `tabLead` where archived = 0 and date(creation) between %s and %s
		and (owner = %s or assigned_to = %s) group by stage""",
		(start, end, partner, partner),
	)
	return {stage: int(count) for stage, count in rows}


def seed_portal_reports():
	"""What the Channel Partner and Platform reports spec needs (SOS-P5-03): four leads made through
	sellos.crm.api (three of the gate partner, one of the gate agent), three tenants made as the Platform Admin
	with this month's usage recorded through record_usage, and what the tables hold for them, read with SQL.
	remove_portal_reports undoes it."""
	from sellos.crm import api as crm
	from sellos.reports.platform import record_usage

	_test_users()
	admin = TEST_USERS["company_admin"]["email"]
	owners = {"partner": TEST_USERS["channel_partner"]["email"], "agent": TEST_USERS["agent"]["email"]}
	tag = frappe.generate_hash(length=6)
	for seed, (stage, who) in enumerate(PORTAL_LEADS, start=5301):
		with _as_user(admin):
			client = crm.save_client(
				values={
					"client_name": f"Gate Portal Report {tag} {seed}",
					"client_type": "Buyer",
					"phone": phones.in_mobile(seed),
				}
			)
			lead = crm.save_lead(
				values={"client": client["name"], "source": "Website", "assigned_to": owners[who]}
			)
		if stage != "New":
			with _as_user(admin):
				crm.move_lead_stage(lead["lead"]["name"], stage)
	platform_admin = TEST_USERS["platform_admin"]["email"]
	with _as_user(platform_admin):
		for tenant_id, (users, leads, calls, seconds, rupees) in PORTAL_USAGE.items():
			if not frappe.db.exists("Tenant", tenant_id):
				frappe.get_doc(
					{
						"doctype": "Tenant",
						"tenant_id": tenant_id,
						"company_name": f"Gate Portal {tenant_id[6:].title()} Realty",
						"admin_email": f"{tenant_id}@example.com",
					}
				).insert()
			record_usage(
				tenant_id,
				{
					"users": users,
					"leads": leads,
					"calls": calls,
					"call_seconds": seconds,
					"call_cost": rupees,
				},
			)
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	start, end = str(add_days(today(), -29)), str(today())
	return {
		"from_date": start,
		"to_date": end,
		"partner": portal_figures(start, end),
		"tenants": {t: f"Gate Portal {t[6:].title()} Realty" for t in PORTAL_USAGE},
		"usage": {t: [*v[:4], float(v[4])] for t, v in PORTAL_USAGE.items()},
	}


def remove_portal_reports():
	"""Undo seed_portal_reports (tests only): the four leads, and the three tenants with their jobs and usage.
	The app deletes none of them, so this goes to the tables."""
	for doctype in ("Company Usage", "Provisioning Job"):
		frappe.db.delete(doctype, {"tenant": ["in", list(PORTAL_USAGE)]})
	frappe.db.delete("Version", {"ref_doctype": "Tenant", "docname": ["in", list(PORTAL_USAGE)]})
	frappe.db.delete("Tenant", {"name": ["in", list(PORTAL_USAGE)]})
	return remove_seeded_leads()


def seed_call_reports():
	"""What the call reports spec needs (SOS-P2-11): the caller queue's six leads (one for each consent
	case), seven calls on them placed through the fake provider (REPORT_CALL_PLAN), and the date range that
	holds all but the oldest. Returns the calls, the range and what the Call Log holds for it.
	remove_call_reports undoes it."""
	seed = seed_caller_queue()
	calls = place_report_calls(seed["leads"])
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	start, end = str(add_days(today(), -12)), str(today())
	return {**seed, "calls": calls, "from_date": start, "to_date": end, "totals": call_log_totals(start, end)}


def remove_call_reports():
	"""Undo seed_call_reports (tests only): the calls of the six leads, their Consent Checks, the telephony
	account and the leads. The app deletes none of them, so this goes to the tables."""
	clients = frappe.get_all("Client", filters={"client_name": ["like", "Gate Consent %"]}, pluck="name")
	leads = frappe.get_all("Lead", filters={"client": ["in", clients]}, pluck="name") if clients else []
	logs = frappe.get_all("Call Log", filters={"lead": ["in", leads]}, pluck="name") if leads else []
	if logs:
		frappe.db.delete("Consent Check", {"reference_doctype": "Call Log", "reference_name": ["in", logs]})
		frappe.db.delete("Version", {"ref_doctype": "Call Log", "docname": ["in", logs]})
		frappe.db.delete("Call Log", {"name": ["in", logs]})
	remove_telephony_settings()
	return remove_seeded_leads()


def _seed_setup_wizard(admin):
	"""A setup wizard left half way (SOS-P1-03): profile, colours and stages saved, users not yet.

	Run through the production API as the Company Admin, so the wizard opens on its last step. It keeps
	the company's own name and the SellOS brand colour, so the rest of the app looks the same.
	"""
	from sellos.config import setup_wizard

	done = frappe.db.get_single_value("SellOS Settings", "setup_steps_done") or ""
	if "stages" in done.split(",") or setup_wizard.is_setup_complete():
		return
	with _as_user(admin):
		name = frappe.db.get_single_value("SellOS Settings", "company_name")
		setup_wizard.save_profile({"company_name": name, "city": "Mumbai"})
		setup_wizard.save_branding(setup_wizard.DEFAULT_BRAND_COLOR)
		setup_wizard.save_stages(setup_wizard.DEFAULT_STAGES)


def _seed_control_site():
	"""One plan and four tenants, one in each status, as the Platform Admin (SOS-P1-01).

	The tenants are made and moved through the Document API with the Platform Admin's own
	permissions, so the status order and the permission rules ran while it was made.
	"""
	platform_admin = TEST_USERS["platform_admin"]["email"]
	if frappe.db.exists("Tenant", "regressionone"):
		_settle_seed_jobs(platform_admin)
		return
	with _as_user(platform_admin):
		frappe.get_doc(
			{"doctype": "Plan", "plan_name": f"{REGRESSION_PREFIX}Starter", "max_users": 5}
		).insert()
		path = {
			"regressionone": [],
			"regressiontwo": ["Provisioning"],
			"regressionthree": ["Provisioning", "Active"],
			"regressionfour": ["Provisioning", "Failed"],
		}
		for tenant_id, steps in path.items():
			tenant = frappe.get_doc(
				{
					"doctype": "Tenant",
					"tenant_id": tenant_id,
					"company_name": f"{REGRESSION_PREFIX}{tenant_id[10:].title()} Realty",
					"admin_email": f"{tenant_id}@example.com",
					"plan": f"{REGRESSION_PREFIX}Starter",
				}
			).insert()
			for step in steps:
				tenant.status = step
				tenant.save()
	_settle_seed_jobs(platform_admin)


# SOS-P5-03: one month of totals for each regression tenant: users, new leads, calls, seconds, rupees.
REGRESSION_USAGE = {
	"regressionone": (3, 12, 20, 2400, "41.50"),
	"regressiontwo": (5, 30, 55, 6000, "118.25"),
	"regressionthree": (8, 61, 140, 15000, "302.00"),
	"regressionfour": (0, 0, 0, 0, "0"),
}


def _seed_company_usage():
	"""This month's Company Usage of each regression tenant (SOS-P5-03), through the production function.
	Safe to run again: a month's row is replaced."""
	from sellos.reports.platform import record_usage

	for tenant, (users, leads, calls, seconds, rupees) in REGRESSION_USAGE.items():
		if frappe.db.exists("Tenant", tenant):
			record_usage(
				tenant,
				{
					"users": users,
					"leads": leads,
					"calls": calls,
					"call_seconds": seconds,
					"call_cost": rupees,
				},
			)


def _settle_seed_jobs(platform_admin):
	"""Move each seeded tenant's job to its tenant's status, so no job is left waiting to be worked.

	The provisioning worker (SOS-P1-02) takes the oldest Requested job. A job left Requested for a tenant
	that is already Active or Failed would be picked up, and fail the status order. Safe to run again.
	"""
	with _as_user(platform_admin):
		for tenant_id in ("regressiontwo", "regressionthree", "regressionfour"):
			tenant_status = frappe.db.get_value("Tenant", tenant_id, "status")
			for job_name in frappe.get_all(
				"Provisioning Job", filters={"tenant": tenant_id, "status": "Requested"}, pluck="name"
			):
				job = frappe.get_doc("Provisioning Job", job_name)
				job.flags.ignore_permissions = True
				for step in ("Provisioning", tenant_status):
					if job.status != step:
						job.status = step
						job.save()


def _seed_sales_teams(admin, agent_one, agent_two, agent_three):
	"""Two sales teams (SOS-P1-18), made through the team API as the Company Admin. Regression Team North is
	run by the Sales Manager test user with the test agent and Regression Agent Two, so that manager sees
	their leads and not Regression Agent Three's. Regression Team South has its own manager and agent three.
	Safe to run again: a team that exists is left alone."""
	from sellos.access import teams

	_test_users()
	manager_two = {
		"email": _mapped("regression_manager_two@example.com"),
		"first_name": "Regression Manager Two",
		"roles": ["SellOS Sales Manager"],
		"desk": False,
	}
	_ensure_user(manager_two)
	if _guarded() and not frappe.db.exists("User", manager_two["email"]):
		_skip_record("Regression Team South and Regression Team North Annex (their manager is missing)")
		manager_two = None
	with _as_user(admin):
		for name, manager, members in (
			("Regression Team North", TEST_USERS["sales_manager"]["email"], [agent_one, agent_two]),
			("Regression Team South", manager_two and manager_two["email"], [agent_three]),
		):
			if manager and not frappe.db.exists("Sales Team", name):
				teams.save_team(values={"team_name": name, "manager": manager, "members": members})
		# SOS-AGENT-1: a team under North with no agents, so the Parent team column and the hierarchy have a row.
		if manager_two and not frappe.db.exists("Sales Team", "Regression Team North Annex"):
			teams.save_team(
				values={
					"team_name": "Regression Team North Annex",
					"manager": manager_two["email"],
					"parent_team": "Regression Team North",
					"members": [],
				}
			)


GATE_TEAM_USERS = {
	"manager": {
		"email": "gate_team_manager@example.com",
		"first_name": "Gate Team Manager",
		"roles": ["SellOS Sales Manager"],
		"desk": False,
	},
	"agent": {
		"email": "gate_team_agent@example.com",
		"first_name": "Gate Team Agent",
		"roles": ["SellOS Agent"],
		"desk": False,
	},
	"spare": {
		"email": "gate_team_spare@example.com",
		"first_name": "Gate Team Spare",
		"roles": ["SellOS Agent"],
		"desk": False,
	},
}


def seed_sales_teams():
	"""Two teams and a lead in each, for the sales teams spec (SOS-P1-18), made through the team and lead
	APIs as the Company Admin. Team A is the Sales Manager test user with the test agent, who owns
	{"own"}. Team B is Gate Team Manager with Gate Team Agent, who owns {"other"}. Gate Team Spare is an agent
	in no team. Return the client names the lead rows show and the people's names. Run
	remove_sales_teams after: a team left behind would put the test agent in two teams for the backend tests."""
	from sellos.access import teams
	from sellos.crm import api as crm

	_test_users()
	for spec in GATE_TEAM_USERS.values():
		_ensure_user(spec)
	admin = TEST_USERS["company_admin"]["email"]
	tag = frappe.generate_hash(length=6)
	made = {}
	with _as_user(admin):
		for key, assignee, seed, team_name, manager in (
			("own", TEST_USERS["agent"]["email"], 41, f"Gate Team A {tag}", TEST_USERS["sales_manager"]),
			(
				"other",
				GATE_TEAM_USERS["agent"]["email"],
				42,
				f"Gate Team B {tag}",
				GATE_TEAM_USERS["manager"],
			),
		):
			teams.save_team(
				values={"team_name": team_name, "manager": manager["email"], "members": [assignee]}
			)
			client_name = f"Gate Team Lead {key.title()} {tag}"
			client = crm.save_client(
				values={"client_name": client_name, "client_type": "Buyer", "phone": phones.in_mobile(seed)}
			)
			crm.save_lead(values={"client": client["name"], "source": "Website", "assigned_to": assignee})
			made[key] = client_name
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {
		**made,
		"team_a": f"Gate Team A {tag}",
		"team_b": f"Gate Team B {tag}",
		"manager_name": TEST_USERS["sales_manager"]["first_name"],
		"other_manager_name": GATE_TEAM_USERS["manager"]["first_name"],
		"spare_name": GATE_TEAM_USERS["spare"]["first_name"],
		"agent_name": TEST_USERS["agent"]["first_name"],
		"other_agent_name": GATE_TEAM_USERS["agent"]["first_name"],
		"phone_forms": phones.forms(phones.in_mobile(41)),
	}


def remove_sales_teams():
	"""Remove what the sales teams spec committed (tests only, SOS-P1-18): the teams named Gate Team, their
	leads and the Gate Team users. The app never deletes a team's leads, so this goes to the tables."""
	remove_seeded_leads()
	teams = frappe.get_all("Sales Team", filters={"team_name": ["like", "Gate Team %"]}, pluck="name")
	for name in teams:
		frappe.db.delete("Version", {"ref_doctype": "Sales Team", "docname": name})
		frappe.delete_doc("Sales Team", name, force=True, ignore_permissions=True)
	for spec in GATE_TEAM_USERS.values():
		email = spec["email"]
		if frappe.db.exists("User", email):
			frappe.db.delete("Sessions", {"user": email})
			frappe.db.delete("Version", {"ref_doctype": "User", "docname": email})
			for contact in frappe.get_all("Contact", filters={"email_id": email}, pluck="name"):
				frappe.delete_doc("Contact", contact, force=True, ignore_permissions=True)
			frappe.delete_doc("User", email, force=True, ignore_permissions=True)
	frappe.db.commit()  # nosemgrep
	return {"teams": len(teams)}


GATE_TODAY_AGENT = {
	"email": "gate_today_agent@example.com",
	"first_name": "Gate Today Agent",
	"roles": ["SellOS Agent"],
	"desk": False,
}


def seed_today():
	"""What the Today spec needs (SOS-P1-26), made through the lead, task and site visit APIs. The test
	agent owns Gate Today Mine New (stage New), Gate Today Mine Busy (a follow up two hours ago and one
	with only today's day, a visit today at noon and one tomorrow at ten) and Gate Today Mine Later (a
	follow up tomorrow, which is not on Today). Gate Today Agent, in the same team Gate Today Team as the
	test Sales Manager, owns Gate Today Theirs (a follow up due today and a visit tomorrow) and Gate Today Theirs New (stage New).
	The Company Admin owns Gate Today Admin (stage New), whom neither sees. Return the client names, the
	spellings of the agent's first full number and the people's names. Run remove_today after: a team
	left behind would put the test agent in two teams for the backend tests."""
	from sellos.access import teams
	from sellos.crm import api as crm

	_test_users()
	_ensure_user(GATE_TODAY_AGENT)
	admin = TEST_USERS["company_admin"]["email"]
	agent = TEST_USERS["agent"]["email"]
	other = GATE_TODAY_AGENT["email"]
	tag = frappe.generate_hash(length=6)
	noon = add_to_date(get_datetime(today()), hours=12)
	tomorrow_ten = add_to_date(get_datetime(add_days(today(), 1)), hours=10)
	names, leads = {}, {}
	with _as_user(admin):
		teams.save_team(
			values={
				"team_name": f"Gate Today Team {tag}",
				"manager": TEST_USERS["sales_manager"]["email"],
				"members": [agent, other],
			}
		)
		for key, owner, seed, stage in (
			("mine_new", agent, 61, None),
			("mine_busy", agent, 62, "Contacted"),
			("mine_later", agent, 63, "Contacted"),
			("theirs", other, 64, "Contacted"),
			("theirs_new", other, 66, None),
			("admin", admin, 65, None),
		):
			client_name = f"Gate Today {key.replace('_', ' ').title()} {tag}"
			client = crm.save_client(
				values={"client_name": client_name, "client_type": "Buyer", "phone": phones.in_mobile(seed)}
			)
			lead = crm.save_lead(
				values={"client": client["name"], "source": "Website", "assigned_to": owner}
			)["lead"]["name"]
			if stage:
				crm.move_lead_stage(lead, stage)
			names[key], leads[key] = client_name, lead
		for key, title, owner, values in (
			(
				"mine_busy",
				"Gate Today overdue ring",
				agent,
				{"due_at": add_to_date(now_datetime(), hours=-2)},
			),
			("mine_busy", "Gate Today day only", agent, {"due_date": today()}),
			("mine_later", "Gate Today next week", agent, {"due_date": add_days(today(), 7)}),
			("theirs", "Gate Today team ring", other, {"due_date": today()}),
		):
			crm.save_task(
				values={"lead": leads[key], "title": title, "assigned_to": owner, "status": "Open", **values}
			)
		for key, owner, project, when in (
			("mine_busy", agent, "Gate Today Noon Tower", noon),
			("mine_busy", agent, "Gate Today Tomorrow Tower", tomorrow_ten),
			("theirs", other, "Gate Today Team Tower", tomorrow_ten),
		):
			crm.save_site_visit(
				values={"lead": leads[key], "project_name": project, "visit_datetime": when, "agent": owner}
			)
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {
		**names,
		"leads": leads,
		"agent_name": TEST_USERS["agent"]["first_name"],
		"other_agent_name": GATE_TODAY_AGENT["first_name"],
		"phone_forms": phones.forms(phones.in_mobile(61)),
		"overdue_forms": phones.forms(phones.in_mobile(62)),
	}


def remove_today():
	"""Remove what the Today spec committed (tests only, SOS-P1-26): the Gate Today leads, team and agent.
	The app never deletes a lead or a team, so this goes to the tables."""
	remove_seeded_leads()
	for name in frappe.get_all(
		"Sales Team", filters={"team_name": ["like", "Gate Today Team %"]}, pluck="name"
	):
		frappe.db.delete("Version", {"ref_doctype": "Sales Team", "docname": name})
		frappe.delete_doc("Sales Team", name, force=True, ignore_permissions=True)
	email = GATE_TODAY_AGENT["email"]
	if frappe.db.exists("User", email):
		frappe.db.delete("Sessions", {"user": email})
		frappe.db.delete("App Notification", {"recipient": email})
		frappe.db.delete("Version", {"ref_doctype": "User", "docname": email})
		for contact in frappe.get_all("Contact", filters={"email_id": email}, pluck="name"):
			frappe.delete_doc("Contact", contact, force=True, ignore_permissions=True)
		frappe.delete_doc("User", email, force=True, ignore_permissions=True)
	frappe.db.commit()  # nosemgrep
	return {"removed": True}


GATE_ASSIGN_USERS = {
	"from": {
		"email": "gate_assign_from@example.com",
		"first_name": "Gate Assign From",
		"roles": ["SellOS Agent"],
		"desk": False,
	},
	"to": {
		"email": "gate_assign_to@example.com",
		"first_name": "Gate Assign To",
		"roles": ["SellOS Agent"],
		"desk": False,
	},
}


def seed_bulk_reassign():
	"""Three leads held by Gate Assign From, each with an open follow up and a future site visit, and Gate
	Assign To who will take them, for the bulk reassignment spec (SOS-P1-19). Made through the lead, task
	and site visit APIs as the Company Admin. Run remove_gate_assignment after."""
	from sellos.access import teams
	from sellos.crm import api as crm

	_test_users()
	for spec in GATE_ASSIGN_USERS.values():
		_ensure_user(spec)
	tag = frappe.generate_hash(length=6)
	holder = GATE_ASSIGN_USERS["from"]["email"]
	names = []
	team = "Gate Assign Team"
	with _as_user(TEST_USERS["company_admin"]["email"]):
		if not frappe.db.exists("Sales Team", team):
			teams.save_team(
				values={
					"team_name": team,
					"manager": TEST_USERS["sales_manager"]["email"],
					"members": [GATE_ASSIGN_USERS["to"]["email"]],
				}
			)
		for n in (1, 2, 3):
			name = f"Gate Assign Lead {n} {tag}"
			client = crm.save_client(
				values={"client_name": name, "client_type": "Buyer", "phone": phones.in_mobile(430 + n)}
			)
			lead = crm.save_lead(
				values={"client": client["name"], "source": "Website", "assigned_to": holder}
			)
			crm.save_task(
				values={
					"lead": lead["lead"]["name"],
					"title": f"Gate Assign task {n}",
					"due_date": add_days(today(), 2),
					"assigned_to": holder,
				}
			)
			crm.save_site_visit(
				values={
					"lead": lead["lead"]["name"],
					"project_name": "Gate Assign Tower",
					"visit_datetime": f"{add_days(today(), 5)} 10:00:00",
				}
			)
			names.append(name)
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {
		"leads": names,
		"team": team,
		"to_name": GATE_ASSIGN_USERS["to"]["first_name"],
		"holder": holder,
		"taker": GATE_ASSIGN_USERS["to"]["email"],
	}


def seed_import_sample():
	"""The file the bought list import spec uploads, and the one client already in SellOS it matches
	(SOS-P1-12). Gate Import Known has a Website lead made through the API. The file lists Gate Import
	Alpha twice (the second time with a spaced number), Gate Import Beta with a do not call result of
	Yes, Gate Import Known, and a row with no name. Numbers are generated. Run remove_seeded_leads after."""
	from sellos.crm import api as crm

	_test_users()
	alpha, beta, known = (phones.in_mobile(seed) for seed in (1310, 1311, 1312))
	spaced = f"{alpha[:3]} {alpha[3:8]} {alpha[8:]}"
	with _as_user(TEST_USERS["company_admin"]["email"]):
		client = crm.save_client(values={"client_name": "Gate Import Known", "phone": known})
		crm.save_lead(values={"client": client["name"], "source": "Website"})
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	rows = (
		"Name,Mobile,Email,City,DND Status",
		f"Gate Import Alpha,{alpha},gate_import_alpha@example.com,Pune,No",
		f"Gate Import Alpha Twin,{spaced},,Thane,",
		f"Gate Import Beta,{beta},,Nashik,Yes",
		f"Gate Import Known,{known},,Mumbai,",
		f",{beta},,,",
	)
	return {"csv": "\n".join(rows), "names": ["Gate Import Alpha", "Gate Import Beta", "Gate Import Known"]}


def import_state(names):
	"""What the import made, read back from the database (tests only, SOS-P1-12): for each client name, how
	many clients and leads it has, and its lead's source, consent status and whether it is archived or
	opted out."""
	state = {}
	for name in names:
		clients = frappe.get_all("Client", filters={"client_name": name}, pluck="name")
		leads = frappe.get_all(
			"Lead",
			filters={"client": ["in", clients or [""]]},
			fields=["source", "consent_status", "archived", "opted_out_on", "stage"],
		)
		state[name] = {
			"clients": len(clients),
			"leads": [
				{
					"source": lead.source,
					"consent_status": lead.consent_status,
					"blocked": bool(lead.archived or lead.opted_out_on),
				}
				for lead in leads
			],
		}
	return state


def assignment_state(names):
	"""Where the leads of these clients, and their follow ups and future visits, are (tests only,
	SOS-P1-19): the agent of each lead, and how many tasks and visits each agent holds."""
	by_client = dict(
		frappe.get_all(
			"Client", filters={"client_name": ["in", names]}, fields=["name", "client_name"], as_list=True
		)
	)
	leads = frappe.get_all(
		"Lead", filters={"client": ["in", list(by_client) or [""]]}, fields=["name", "client", "assigned_to"]
	)
	ids = [lead.name for lead in leads] or [""]
	# SOS-LOOP: a lead's title is the plain name now, so the leads are keyed by their client's name.
	state = {"leads": {by_client[lead.client]: lead.assigned_to for lead in leads}}
	for doctype, field in (("Lead Task", "assigned_to"), ("Site Visit", "agent")):
		rows = frappe.get_all(doctype, filters={"lead": ["in", ids]}, pluck=field)
		state[doctype] = {agent: rows.count(agent) for agent in set(rows)}
	state["log"] = frappe.get_all(
		"Lead Assignment", filters={"lead": ["in", ids], "method": "Bulk"}, pluck="to_agent"
	)
	return state


def remove_gate_assignment():
	"""Remove what the assignment specs committed (tests only, SOS-P1-19): the Gate Assign leads and users
	and the rules named Gate Assign. The app never deletes a lead, so this goes to the tables."""
	remove_seeded_leads()
	for name in frappe.get_all(
		"Lead Assignment Rule", filters={"rule_name": ["like", "Gate Assign %"]}, pluck="name"
	):
		frappe.db.delete("Version", {"ref_doctype": "Lead Assignment Rule", "docname": name})
		frappe.delete_doc("Lead Assignment Rule", name, force=True, ignore_permissions=True)
	for name in frappe.get_all("Sales Team", filters={"team_name": "Gate Assign Team"}, pluck="name"):
		frappe.db.delete("Version", {"ref_doctype": "Sales Team", "docname": name})
		frappe.delete_doc("Sales Team", name, force=True, ignore_permissions=True)
	for spec in GATE_ASSIGN_USERS.values():
		email = spec["email"]
		if frappe.db.exists("User", email):
			frappe.db.delete("Sessions", {"user": email})
			frappe.db.delete("App Notification", {"recipient": email})
			frappe.db.delete("Version", {"ref_doctype": "User", "docname": email})
			for contact in frappe.get_all("Contact", filters={"email_id": email}, pluck="name"):
				frappe.delete_doc("Contact", contact, force=True, ignore_permissions=True)
			frappe.delete_doc("User", email, force=True, ignore_permissions=True)
	frappe.db.commit()  # nosemgrep
	return {"removed": True}


def _regression_summary():
	leads = frappe.get_all(
		"Lead",
		filters={"lead_title": ["like", f"{REGRESSION_PREFIX}%"]},
		fields=["name", "lead_title", "assigned_to", "archived"],
		order_by="name",
	)
	return {
		"leads": {lead.lead_title: lead.name for lead in leads},
		"agents": [TEST_USERS["agent"]["email"], *[a["email"] for a in REGRESSION_AGENTS]],
		"phone_changed_client": frappe.db.get_value(
			"Client", {"client_name": f"{REGRESSION_PREFIX}Buyer One"}, "name"
		),
	}


def site_date(days=0, at=None):
	"""A date of the site, from the server's own clock and time zone, never the browser's (SOS-LOOP: CI ran
	the browser in UTC while the site is in Asia/Kolkata, so "tomorrow" differed for hours of every day).
	`days` is added to the site's today. Returns "YYYY-MM-DD", or "YYYY-MM-DDTHH:MM" when `at` ("10:00")
	is given, the way a "datetime-local" box wants it. Returns {"date": ...} (bench execute prints JSON)."""
	day = add_days(today(), int(days))
	return {"date": f"{day}T{at}" if at else str(day)}


# --- Channel partner firms (SOS-P7-01) ------------------------------------------------------------

GATE_FIRM_PREFIX = "Gate Firm "
REGRESSION_GATE_FIRM = "Regression Gate Partner Firm"
PARTNER_FIRM_SEEDS = (
	# firm name, contact email, how far it goes: invited, pending, approved or suspended
	("Regression Firm Invited", "regression_partner_invited@example.com", "invited"),
	("Regression Firm Pending", "regression_partner_pending@example.com", "pending"),
	("Regression Firm Approved", "regression_partner_approved@example.com", "approved"),
	("Regression Firm Suspended", "regression_partner_suspended@example.com", "suspended"),
)
PARTNER_PAN = "ABCPD1234E"
PARTNER_RERA = "A51800012345"


def _make_partner_firm(admin, firm_name, email, stage, phone_seed):
	"""Invite a firm as the Company Admin, let its contact person complete it, and take it as far as `stage`
	(invited, pending, approved or suspended), all through the production methods with mail switched off."""
	from unittest.mock import patch

	from sellos.access import partner_firms, users
	from sellos.tests.files import tiny_pdf_base64

	with _as_user(admin), patch.object(users, "mail_ready", return_value=False):
		code = partner_firms.invite_partner_firm(firm_name, f"{firm_name} Contact", email)["name"]
	if stage != "invited":
		with _as_user(email):
			partner_firms.submit_partner_details(
				{"phone": phones.in_mobile(phone_seed), "rera_number": PARTNER_RERA, "pan": PARTNER_PAN}
			)
			partner_firms.upload_my_agreement("signed_agreement.pdf", tiny_pdf_base64())
	with _as_user(admin):
		if stage in ("approved", "suspended"):
			partner_firms.approve_partner_firm(code)
		if stage == "suspended":
			partner_firms.suspend_partner_firm(code, "Regression: left the business")
	return code


def _seed_partner_firms(admin):
	"""The regression channel partner firms. Safe to run again: a firm that exists is left alone."""
	for seed, (firm_name, email, stage) in enumerate(PARTNER_FIRM_SEEDS, start=7010):
		if not frappe.db.exists("Channel Partner Firm", {"firm_name": firm_name}):
			if _guarded():
				_skip_record(f"{firm_name} (inviting its contact person makes a user)")
				continue
			_make_partner_firm(admin, firm_name, email, stage, seed)


def _seed_gate_partner_link():
	"""F11: the gate channel partner belongs to an approved firm. On a real site the firm is marked Regression,
	and a partner user who is not there is listed, never made."""
	partner = TEST_USERS["channel_partner"]["email"]
	if _guarded() and not frappe.db.exists("User", partner):
		_skip_record(f"partner firm of {partner} (the user is not on this site)")
		return
	made = seed_gate_partner_firm("approved", REGRESSION_GATE_FIRM if _guarded() else None)
	move = {"Pending approval": "approve_partner_firm", "Suspended": "reinstate_partner_firm"}.get(
		made["status"]
	)
	if move:
		from sellos.access import partner_firms

		with _as_user(TEST_USERS["company_admin"]["email"]):
			getattr(partner_firms, move)(made["name"])


def seed_gate_partner_firm(stage="pending", firm_name=None):
	"""For the partner firm spec (SOS-P7-01): make a firm whose contact person is the gate channel partner,
	through the production methods, and return {"name", "status"}. The firm is in the stage asked for:
	"pending" (details and agreement in), "approved" (SOS-P7-02, which needs an approved firm to register), or
	"invited"."""
	from sellos.access import partner_firms
	from sellos.tests.files import tiny_pdf_base64

	admin = TEST_USERS["company_admin"]["email"]
	partner = TEST_USERS["channel_partner"]["email"]
	_test_users()
	existing = frappe.db.get_value("Channel Partner Firm", {"contact_user": partner}, ["name", "status"])
	if existing:
		return {"name": existing[0], "status": existing[1]}
	with _as_user(admin):
		doc = frappe.get_doc(
			{
				"doctype": "Channel Partner Firm",
				"firm_name": firm_name or f"{GATE_FIRM_PREFIX}Seeded",
				"contact_user": partner,
				"contact_person": "Gate Channel Partner",
				"email": partner,
			}
		).insert()
	if stage in ("pending", "approved"):
		with _as_user(partner):
			partner_firms.submit_partner_details(
				{"phone": phones.in_mobile(7001), "rera_number": PARTNER_RERA, "pan": PARTNER_PAN}
			)
			partner_firms.upload_my_agreement("gate_agreement.pdf", tiny_pdf_base64())
	if stage == "approved":
		with _as_user(admin):
			partner_firms.approve_partner_firm(doc.name)
	frappe.db.commit()  # nosemgrep
	return {"name": doc.name, "status": frappe.db.get_value("Channel Partner Firm", doc.name, "status")}


def gate_partner_firm_state(name):
	"""Read back a firm for the spec: its status, reason and status log (tests only, SOS-P7-01)."""
	doc = frappe.get_doc("Channel Partner Firm", name)
	return {
		"status": doc.status,
		"reason": doc.status_reason,
		"log": [(row.from_status, row.to_status, row.changed_by, row.reason) for row in doc.status_log],
		"pan": doc.pan,
		"agreement": doc.agreement,
	}


def remove_gate_partner_firms():
	"""Remove the firms and the logins the partner firm spec made, and the private agreement files (tests
	only, SOS-P7-01). The app never deletes a firm: this is the spec cleaning up after itself."""
	rows = frappe.get_all(
		"Channel Partner Firm",
		filters={"firm_name": ["like", f"{GATE_FIRM_PREFIX}%"]},
		fields=["name", "contact_user"],
	)
	for row in rows:
		for file in frappe.get_all(
			"File",
			filters={"attached_to_doctype": "Channel Partner Firm", "attached_to_name": row.name},
			pluck="name",
		):
			frappe.delete_doc("File", file, force=True, ignore_permissions=True)
		frappe.db.delete("Commission Statement Export", {"partner_firm": row.name})  # SOS-P7-04
		frappe.db.delete("Partner Firm Status Change", {"parent": row.name})
		frappe.db.delete("Version", {"ref_doctype": "Channel Partner Firm", "docname": row.name})
		frappe.db.delete("Channel Partner Firm", {"name": row.name})
		if row.contact_user.startswith(GATE_USER_PREFIX):
			frappe.db.delete("Sessions", {"user": row.contact_user})
			for contact in frappe.get_all("Contact", filters={"email_id": row.contact_user}, pluck="name"):
				frappe.delete_doc("Contact", contact, force=True, ignore_permissions=True)
			frappe.delete_doc("User", row.contact_user, force=True, ignore_permissions=True)
	frappe.db.commit()  # nosemgrep
	return {"firms": len(rows)}


# --- Partner registrations (SOS-P7-02) ------------------------------------------------------------

GATE_BUYER_PREFIX = "Gate Registration "
REGRESSION_REGISTRATIONS = (
	# buyer name, phone seed, what the Company Admin does: nothing, approve or reject
	("Regression Partner Buyer One", 7020, "wait"),
	("Regression Partner Buyer Two", 7021, "approve"),
	("Regression Partner Buyer Three", 7022, "reject"),
)


def _seed_partner_registrations(admin):
	"""Three buyers the Regression Firm Approved registered through register_buyer, as its contact person:
	one waiting for approval, one approved (protected) and one rejected with a reason. Safe to run again:
	a registration that exists is left alone."""
	from sellos.access import partner_registrations

	email = PARTNER_FIRM_SEEDS[2][1]  # Regression Firm Approved's contact person
	for name, seed, decision in REGRESSION_REGISTRATIONS:
		if frappe.db.exists("Partner Registration", {"buyer_name": name}):
			continue
		with _as_user(email):
			result = partner_registrations.register_buyer(
				name,
				phones.in_mobile(seed),
				"Regression Tower",
				"Seeded for the regression",
				1 if seed == 7021 else 0,
			)
		code = result["registration"]["name"]
		with _as_user(admin):
			if decision == "approve":
				partner_registrations.approve_partner_registration(code)
			elif decision == "reject":
				partner_registrations.reject_partner_registration(
					code, "Regression: the buyer is not interested"
				)


def seed_gate_partner_buyer():
	"""For the partner registration spec (SOS-P7-02): a buyer the company already has, made by the Company
	Admin, and the numbers the spec types. Returns {"existing_phone", "new_phone", "existing_name"}."""
	from sellos.crm import api as crm

	admin = TEST_USERS["company_admin"]["email"]
	_test_users()
	name = f"{GATE_BUYER_PREFIX}Existing"
	if not frappe.db.exists("Client", {"client_name": name}):
		with _as_user(admin):
			client = crm.save_client(
				values={"client_name": name, "client_type": "Buyer", "phone": phones.in_mobile(7401)}
			)
			crm.save_lead(values={"client": client["name"], "source": "Website", "assigned_to": admin})
	frappe.db.commit()  # nosemgrep
	return {
		"existing_phone": phones.in_mobile(7401),
		"new_phone": phones.in_mobile(7402),
		"existing_name": name,
	}


def gate_partner_registration_state(buyer_name):
	"""Read back a registration for the spec (tests only, SOS-P7-02): its status, protection, log and lead."""
	doc = frappe.get_doc("Partner Registration", {"buyer_name": buyer_name})
	lead = frappe.get_doc("Lead", doc.lead)
	return {
		"name": doc.name,
		"status": doc.status,
		"protected_until": str(doc.protected_until or ""),
		"approved_on": str(doc.approved_on or ""),
		"log": [(row.from_status, row.to_status, row.changed_by) for row in doc.status_log],
		"lead_partner": lead.partner,
		"lead_source": lead.source,
		"consent_status": lead.consent_status,
		"count": frappe.db.count("Lead", {"client": doc.client}),
	}


def count_gate_partner_leads():
	"""How many leads and registrations the gate buyers have, so the spec can see that a refused buyer made none."""
	clients = frappe.get_all(
		"Client", filters={"client_name": ["like", f"{GATE_BUYER_PREFIX}%"]}, pluck="name"
	)
	return {
		"leads": frappe.db.count("Lead", {"client": ["in", clients]}) if clients else 0,
		"registrations": frappe.db.count(
			"Partner Registration", {"buyer_name": ["like", f"{GATE_BUYER_PREFIX}%"]}
		),
	}


def remove_gate_partner_registrations():
	"""Remove what the partner registration spec made (tests only, SOS-P7-02): the registrations, the leads
	and clients of the buyers named Gate Registration, their consent records and the partner's attempts.
	The app never deletes these, so this goes to the tables."""
	partner = TEST_USERS["channel_partner"]["email"]
	clients = frappe.get_all(
		"Client", filters={"client_name": ["like", f"{GATE_BUYER_PREFIX}%"]}, pluck="name"
	)
	leads = frappe.get_all("Lead", filters={"client": ["in", clients]}, pluck="name") if clients else []
	registrations = frappe.get_all(
		"Partner Registration", filters={"buyer_name": ["like", f"{GATE_BUYER_PREFIX}%"]}, pluck="name"
	)
	if registrations:
		frappe.db.delete("Partner Registration Change", {"parent": ["in", registrations]})
		frappe.db.delete("Version", {"ref_doctype": "Partner Registration", "docname": ["in", registrations]})
		frappe.db.delete("Partner Registration", {"name": ["in", registrations]})
	frappe.db.delete("Partner Registration Attempt", {"partner_user": partner})
	if leads:
		for doctype in ("Consent Record", "Lead Assignment", "Lead Activity", "Lead Task", "Site Visit"):
			frappe.db.delete(doctype, {"lead": ["in", leads]})
		frappe.db.delete("Lead Stage Change", {"parent": ["in", leads]})
	for doctype, names in (("Lead", leads), ("Client", clients)):
		if names:
			frappe.db.delete("Version", {"ref_doctype": doctype, "docname": ["in", names]})
			frappe.db.delete("Comment", {"reference_doctype": doctype, "reference_name": ["in", names]})
			frappe.db.delete(doctype, {"name": ["in", names]})
	frappe.db.commit()  # nosemgrep
	return {"registrations": len(registrations), "leads": len(leads), "clients": len(clients)}


# --- Inventory (SOS-P4-01) ------------------------------------------------------------------------

GATE_INVENTORY_PREFIX = "Gate Inventory "


def _seed_inventory(admin, agent):
	"""The regression developer, project, units and property, through the inventory API. Safe to run again."""
	from sellos.inventory import api

	_seed_towers(admin)
	_seed_unit_grid(admin, agent)
	_seed_pricing(admin, agent)
	_seed_listings(admin, agent)
	_seed_listing_media(agent)
	if frappe.db.exists("Project", {"project_name": "Regression Heights"}):
		return
	with _as_user(admin):
		if not frappe.db.exists("Developer", "Regression Developer"):
			api.save_developer(
				{"developer_name": "Regression Developer", "contact_person": "Regression Sales"}
			)
		project = api.save_project(
			{
				"project_name": "Regression Heights",
				"developer": "Regression Developer",
				"rera_number": "P51800099001",
				"city": "Mumbai",
				"locality": "Andheri West",
				"project_status": "Under construction",
			}
		)["name"]
		units = {}
		for number, configuration, floor, area in (
			("1201", "2 BHK", 12, 640),
			("1202", "2 BHK", 12, 655),
			("1301", "3 BHK", 13, 910),
			("1302", "3 BHK", 13, 925),
		):
			units[number] = api.save_unit(
				{
					"project": project,
					"unit_number": number,
					"configuration": configuration,
					"floor": floor,
					"carpet_area": area,
					"parking": 1 if configuration == "2 BHK" else 2,
				}
			)["name"]
	with _as_user(agent):
		api.set_inventory_status("Unit", units["1301"], "Held", "Regression: buyer asked for two days")
		api.set_inventory_status("Unit", units["1302"], "Held")
		api.set_inventory_status("Unit", units["1302"], "Sold", "Regression: booking amount received")
		api.save_property(
			{
				"title": "Regression Resale Flat",
				"property_type": "Apartment",
				"city": "Pune",
				"locality": "Kothrud",
				"configuration": "2 BHK",
				"carpet_area": 720,
				"floor": 4,
				"parking": 1,
			}
		)


def _seed_inventory_import(admin):
	"""Regression Imported Developer, its project Regression Imported Towers (RERA number P51800099101, Thane)
	and unit 101 (2 BHK), brought in from spreadsheets through the import API as the Company Admin
	(SOS-P4-10C), each file imported twice to show that the second run changes nothing. Safe to run again."""
	from sellos.inventory import import_data

	files = (
		("Developer", "Developer name,Contact person\nRegression Imported Developer,Regression Sales"),
		(
			"Project",
			"Project name,Developer,RERA number,City\n"
			"Regression Imported Towers,Regression Imported Developer,P51800099101,Thane",
		),
		("Unit", "Project,Unit number,Carpet area,Configuration\nP51800099101,101,610,2 BHK"),
	)
	with _as_user(admin):
		for kind, text in files:
			import_data.run_inventory_import(kind, text)


def _seed_towers(admin):
	"""Regression Towers, a project with Tower A (floors 1 to 3, the units 101 to 103 on floor 1), a possession
	date and two amenities, through the structure API (SOS-P7-05). Safe to run again."""
	from sellos.inventory import api, structure

	if frappe.db.exists("Project", {"project_name": "Regression Towers"}):
		return
	with _as_user(admin):
		if not frappe.db.exists("Developer", "Regression Developer"):
			api.save_developer(
				{"developer_name": "Regression Developer", "contact_person": "Regression Sales"}
			)
		project = api.save_project(
			{
				"project_name": "Regression Towers",
				"developer": "Regression Developer",
				"rera_number": "P51800099002",
				"city": "Mumbai",
				"locality": "Powai",
			}
		)["name"]
		for amenity in ("Swimming pool", "Gym"):
			structure.save_amenity(amenity)
		structure.save_project_details(project, "2028-03-31", ["Swimming pool", "Gym"])
		tower = structure.add_tower(project, "Tower A", "1 to 3")["name"]
		structure.generate_floor_units(tower, 1, "101 to 103", 520, "1 BHK")


def _seed_unit_grid(admin, agent):
	"""Regression Grid, a project with Tower G (floors 1 and 2) for the availability grid (SOS-P7-06), through
	the inventory, structure and hold APIs: G101 (2 BHK) and G103 (2 BHK) Available, G102 (3 BHK) held by the
	gate agent for Regression Buyer One, G104 (2 BHK) blocked by the Company Admin with the reason
	"Regression: legal hold", and G201 (1 BHK) Available. Safe to run again."""
	from sellos.inventory import api, holds, structure

	if frappe.db.exists("Project", {"project_name": "Regression Grid"}):
		return
	with _as_user(admin):
		project = api.save_project(
			{
				"project_name": "Regression Grid",
				"developer": "Regression Developer",
				"rera_number": "P51800099003",
				"city": "Mumbai",
				"locality": "Andheri",
			}
		)["name"]
		tower = structure.add_tower(project, "Tower G", "1 to 2")["name"]
		structure.generate_floor_units(tower, 1, "101 to 104", 640, "2 BHK", "G")
		structure.generate_floor_units(tower, 2, "201 to 201", 480, "1 BHK", "G")
		units = {u["unit_number"]: u["name"] for u in api.get_project(project)["units"]}
		api.save_unit({"configuration": "3 BHK"}, name=units["G102"])
		holds.block_unit(units["G104"], "Regression: legal hold")
	lead = frappe.db.get_value("Lead", {"lead_title": ["like", f"{REGRESSION_PREFIX}Buyer One%"]}, "name")
	if lead:
		with _as_user(agent):
			holds.hold_unit(units["G102"], lead)


def _seed_pricing(admin, agent):
	"""Regression Pricing, a project with one unit, the company percentages, a price list in force, two payment
	plans and one cost sheet, through the pricing and cost sheet APIs (SOS-P7-07). Safe to run again."""
	from sellos.inventory import api, cost_sheet, pricing

	if frappe.db.exists("Project", {"project_name": "Regression Pricing"}):
		return
	with _as_user(admin):
		if not frappe.db.exists("Developer", "Regression Developer"):
			api.save_developer(
				{"developer_name": "Regression Developer", "contact_person": "Regression Sales"}
			)
		project = api.save_project(
			{
				"project_name": "Regression Pricing",
				"developer": "Regression Developer",
				"rera_number": "P51800099004",
				"city": "Mumbai",
				"locality": "Powai",
			}
		)["name"]
		unit = api.save_unit(
			{
				"project": project,
				"unit_number": "1501",
				"configuration": "2 BHK",
				"floor": 12,
				"carpet_area": 650,
				"parking": 1,
			}
		)["name"]
		pricing.save_cost_settings(6, 1, 5)
		pricing.save_price_list(project, _gate_price_list("Regression Price List"))
		plan = pricing.save_payment_plan(
			project,
			{
				"plan_name": "Regression Construction Plan",
				"plan_type": "Construction linked",
				"instalments": [
					{"label": "On booking", "due_on": "On booking", "percent": 20},
					{"label": "On slab", "due_on": "On the 5th floor slab", "percent": 30},
					{"label": "On possession", "due_on": "On possession", "percent": 50},
				],
			},
		)["name"]
		pricing.save_payment_plan(
			project,
			{
				"plan_name": "Regression Time Plan",
				"plan_type": "Time linked",
				"instalments": [
					{"label": "Now", "days_after_booking": 0, "percent": 10},
					{"label": "After 30 days", "days_after_booking": 30, "percent": 90},
				],
			},
		)
	with _as_user(agent):
		cost_sheet.make_cost_sheet(unit, plan, ["Garden"])


def _seed_listings(admin, agent):
	"""Regression Listings: a published Primary listing of unit 1501 of Regression Pricing (Rs 1,05,00,000), a
	published Direct listing of the property Regression Resale Flat, and a Partner draft with no price, through
	the listing API as the gate agent (SOS-P4-02). Safe to run again."""
	from sellos.inventory import api, listings

	if frappe.db.exists("Listing", {"title": "Regression Primary 2 BHK"}):
		return
	pricing_project = frappe.db.get_value("Project", {"project_name": "Regression Pricing"}, "name")
	unit = frappe.db.get_value("Unit", {"project": pricing_project, "unit_number": "1501"}, "name")
	with _as_user(agent):
		prop = frappe.db.get_value("Property", {"title": "Regression Resale Flat"}, "name")
		if not prop:
			prop = api.save_property(
				{
					"title": "Regression Resale Flat",
					"property_type": "Apartment",
					"city": "Pune",
					"locality": "Baner",
					"carpet_area": 700,
				}
			)["name"]
		primary = listings.save_listing(
			{
				"title": "Regression Primary 2 BHK",
				"listing_type": "Primary",
				"unit": unit,
				"asking_price": 10500000,
				"description": "A two bedroom flat on the 12th floor with one parking slot.",
			}
		)["name"]
		listings.publish_listing(primary)
		direct = listings.save_listing(
			{
				"title": "Regression Direct Resale",
				"listing_type": "Direct",
				"property": prop,
				"asking_price": 8200000,
				"description": "A resale flat near the market, ready to move in.",
			}
		)["name"]
		listings.publish_listing(direct)
		listings.save_listing({"title": "Regression Partner Draft", "listing_type": "Partner"})


def _picture(kind, colour, size=(32, 24)):
	"""A small real picture, for the media seed and the media spec."""
	import io

	from PIL import Image

	out = io.BytesIO()
	Image.new("RGB", size, colour).save(out, kind)
	return out.getvalue()


def _seed_shortlists(agent):
	"""Regression shortlists (SOS-P7-09), through the shortlist API as the gate agent: Regression Shortlist (unit
	1501 of Regression Pricing, then the listing Regression Primary 2 BHK) shared as a link with Regression Buyer
	One, whose email is now the gate client user's, and the draft Regression Draft Shortlist. Safe to run again."""
	from sellos.crm import api as crm
	from sellos.inventory import shortlists

	if frappe.db.exists("Shortlist", {"title": "Regression Shortlist"}):
		return
	client = frappe.db.get_value("Client", {"client_name": f"{REGRESSION_PREFIX}Buyer One"}, "name")
	lead = frappe.db.get_value("Lead", {"client": client}, "name")
	project = frappe.db.get_value("Project", {"project_name": "Regression Pricing"}, "name")
	unit = frappe.db.get_value("Unit", {"project": project, "unit_number": "1501"}, "name")
	listing = frappe.db.get_value("Listing", {"title": "Regression Primary 2 BHK"}, "name")
	if not (client and lead and unit and listing):
		return
	with _as_user(agent):
		crm.save_client(name=client, values={"email": TEST_USERS["client"]["email"]})
		main = shortlists.create_shortlist(
			lead=lead, title="Regression Shortlist", note="Two homes I think suit you."
		)
		for kind, target in (("Unit", unit), ("Listing", listing)):
			shortlists.add_to_shortlist(kind, target, shortlist=main["name"])
		first = shortlists.get_shortlist(main["name"])["items"][0]["name"]
		shortlists.save_item_note(main["name"], first, "Corner flat, park facing")
		shortlists.share_shortlist(main["name"], "Link")
		draft = shortlists.create_shortlist(lead=lead, title="Regression Draft Shortlist")
		shortlists.add_to_shortlist("Unit", unit, shortlist=draft["name"])


def _seed_listing_media(agent):
	"""Regression media (SOS-P4-03): two photos on Regression Primary 2 BHK, in the order Front view then Living
	room, uploaded by the gate agent through the media API, and one library photo, Regression Floor Plan, on no
	listing. Safe to run again."""
	import base64

	from sellos.inventory import media

	listing = frappe.db.get_value("Listing", {"title": "Regression Primary 2 BHK"}, "name")
	if not listing or frappe.db.exists("Listing Media", {"parent": listing}):
		return
	with _as_user(agent):
		for title, colour in (
			("Regression Front View", (200, 40, 40)),
			("Regression Living Room", (40, 40, 200)),
		):
			media.upload_listing_media(
				listing,
				title,
				f"{title.lower().replace(' ', '-')}.png",
				base64.b64encode(_picture("PNG", colour)).decode(),
			)
		other = frappe.db.get_value("Listing", {"title": "Regression Direct Resale"}, "name")
		plan = media.upload_listing_media(
			other,
			"Regression Floor Plan",
			"regression-floor-plan.png",
			base64.b64encode(_picture("PNG", (40, 160, 40))).decode(),
		)
		media.unlink_listing_media(other, plan["media"][0]["name"])


def _gate_price_list(title, on="2026-01-01"):
	"""The price list the pricing seed and spec share: Rs 12,000 per sq ft, floor rise Rs 100 above floor 4."""
	return {
		"title": title,
		"effective_from": on,
		"base_rate": 12000,
		"floor_rise_rate": 100,
		"floor_rise_from_floor": 4,
		"charges": [
			{
				"charge_type": "Preferred location",
				"charge_name": "Garden",
				"basis": "Rate per sq ft",
				"value": 150,
			},
			{"charge_type": "Parking", "charge_name": "Parking", "basis": "Amount", "value": 400000},
			{
				"charge_type": "Other",
				"charge_name": "Development",
				"basis": "Amount",
				"value": 250000,
				"always_apply": 1,
			},
		],
	}


def make_gate_pricing(prepared=1):
	"""A project with one unit (1201, 2 BHK, 650 sq ft, floor 12, 1 parking slot) for the cost sheet spec (tests
	only, SOS-P7-07). With `prepared`, the company percentages (6, 1 and 5), a price list in force, and the plans
	Gate Inventory Construction Plan (20, 30, 50) are made through the pricing API; without it, the project has
	none and the percentages are unset, so the spec makes them in the web app. remove_gate_pricing takes it all away."""
	from sellos.inventory import api, pricing

	_test_users()
	tag = frappe.generate_hash(length=6)
	with _as_user(TEST_USERS["company_admin"]["email"]):
		developer = api.save_developer({"developer_name": f"{GATE_INVENTORY_PREFIX}Pricing Developer {tag}"})
		project = api.save_project(
			{
				"project_name": f"{GATE_INVENTORY_PREFIX}Pricing {tag}",
				"developer": developer["name"],
				"rera_number": f"P5180{int(tag, 16) % 10**7:07d}",
				"city": "Mumbai",
			}
		)
		unit = api.save_unit(
			{
				"project": project["name"],
				"unit_number": "1201",
				"configuration": "2 BHK",
				"floor": 12,
				"carpet_area": 650,
				"parking": 1,
			}
		)["name"]
		if int(prepared):
			pricing.save_cost_settings(6, 1, 5)
			pricing.save_price_list(project["name"], _gate_price_list(f"{GATE_INVENTORY_PREFIX}List {tag}"))
			pricing.save_payment_plan(
				project["name"],
				{
					"plan_name": f"{GATE_INVENTORY_PREFIX}Construction Plan {tag}",
					"plan_type": "Construction linked",
					"instalments": [
						{"label": "On booking", "due_on": "On booking", "percent": 20},
						{"label": "On slab", "due_on": "On the 5th floor slab", "percent": 30},
						{"label": "On possession", "due_on": "On possession", "percent": 50},
					],
				},
			)
		else:
			frappe.db.set_single_value("SellOS Settings", "cost_rates_saved", 0)
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"project": project["name"], "unit": unit, "tag": tag}


def gate_pricing_state(project):
	"""A project's price lists, plans, the company percentages and its cost sheets, read back for the spec (tests
	only, SOS-P7-07)."""
	return {
		"price_lists": frappe.get_all("Price List", filters={"project": project}, pluck="title"),
		"plans": {
			row.plan_name: [i.percent for i in frappe.get_doc("Payment Plan", row.name).instalments]
			for row in frappe.get_all(
				"Payment Plan", filters={"project": project}, fields=["name", "plan_name"]
			)
		},
		"rates": [
			frappe.db.get_single_value("SellOS Settings", f)
			for f in ("stamp_duty_percent", "registration_percent", "gst_percent")
		],
		"sheets": [
			{"name": r.name, "total": r.total, "owner": r.owner, "stamp_duty_percent": r.stamp_duty_percent}
			for r in frappe.get_all(
				"Cost Sheet",
				filters={"project": project},
				fields=["name", "total", "owner", "stamp_duty_percent"],
				order_by="creation asc",
			)
		],
	}


def remove_gate_pricing():
	"""Remove the price lists, plans and cost sheets of the projects the pricing spec made, put the company
	percentages back to unset, and remove the projects (tests only, SOS-P7-07). The app never deletes them: this is
	the spec cleaning up after itself."""
	like = ["like", f"{GATE_INVENTORY_PREFIX}%"]
	for project in frappe.get_all("Project", filters={"project_name": like}, pluck="name"):
		for doctype, children in (
			("Cost Sheet", ("Cost Sheet Charge", "Cost Sheet Instalment")),
			("Price List", ("Price List Charge",)),
			("Payment Plan", ("Payment Plan Instalment",)),
		):
			for name in frappe.get_all(doctype, filters={"project": project}, pluck="name"):
				for child in children:
					frappe.db.delete(child, {"parent": name})
				frappe.db.delete("Version", {"ref_doctype": doctype, "docname": name})
				frappe.db.delete(doctype, {"name": name})
	frappe.db.set_single_value("SellOS Settings", "cost_rates_saved", 0)
	for field in ("stamp_duty_percent", "registration_percent", "gst_percent"):
		frappe.db.set_single_value("SellOS Settings", field, 0)
	return remove_gate_inventory()


def make_gate_grid():
	"""A project of Tower G with floors 1 and 2 and the Available units G101 and G102 (2 BHK) and G201 (1 BHK),
	and one lead the test agent owns, for the unit grid spec (tests only, SOS-P7-06). Made through the
	inventory and structure APIs as the Company Admin. Names start with "Gate Inventory " so
	remove_gate_inventory takes them away; the lead comes from seed_agent_leads, so remove_seeded_leads does."""
	from sellos.inventory import api, structure

	_test_users()
	tag = frappe.generate_hash(length=6)
	leads = seed_agent_leads()
	with _as_user(TEST_USERS["company_admin"]["email"]):
		developer = api.save_developer({"developer_name": f"{GATE_INVENTORY_PREFIX}Grid Developer {tag}"})
		project = api.save_project(
			{
				"project_name": f"{GATE_INVENTORY_PREFIX}Grid {tag}",
				"developer": developer["name"],
				"rera_number": f"P5180{int(tag, 16) % 10**7:07d}",
				"city": "Mumbai",
			}
		)["name"]
		tower = structure.add_tower(project, "Tower G", "1 to 2")["name"]
		structure.generate_floor_units(tower, 1, "101 to 102", 640, "2 BHK", "G")
		structure.generate_floor_units(tower, 2, "201 to 201", 480, "1 BHK", "G")
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	title = frappe.db.get_value("Lead", {"lead_title": ["like", f"%{leads['own']}%"]}, "lead_title")
	return {"project": project, "lead": title or leads["own"]}


def make_gate_matches():
	"""For the matches spec (tests only, SOS-P7-08): a project in Powai with a price list of 12,500 a square
	foot, the Available units M101 (2 BHK, 640 sq ft, so 80,00,000) and M102 (3 BHK) and the Held M103 (2 BHK),
	a published listing of a Powai flat, and two buyer leads who want a 2 BHK flat in Powai up to 76,19,000: one
	the test agent owns and one the Company Admin keeps. Made through the inventory, pricing and CRM APIs as
	the Company Admin. Names start with "Gate Inventory " and "Gate Match " so remove_gate_inventory and
	remove_seeded_leads take them away. Returns the project, the unit names and the buyers' names."""
	from sellos.crm import api as crm
	from sellos.inventory import api, listings, pricing, structure

	_test_users()
	tag = frappe.generate_hash(length=6)
	admin = TEST_USERS["company_admin"]["email"]
	agent = TEST_USERS["agent"]["email"]
	buyers, lead_names = {}, {}
	with _as_user(admin):
		developer = api.save_developer({"developer_name": f"{GATE_INVENTORY_PREFIX}Match Developer {tag}"})
		project = api.save_project(
			{
				"project_name": f"{GATE_INVENTORY_PREFIX}Match {tag}",
				"developer": developer["name"],
				"rera_number": f"P5180{int(tag, 16) % 10**7:07d}",
				"city": "Mumbai",
				"locality": "Powai",
			}
		)["name"]
		tower = structure.add_tower(project, "Tower M", "1 to 1")["name"]
		structure.generate_floor_units(tower, 1, "101 to 103", 640, "2 BHK", "M")
		units = {u["unit_number"]: u["name"] for u in api.get_project(project)["units"]}
		api.save_unit({"configuration": "3 BHK"}, units["M102"])
		api.set_inventory_status("Unit", units["M103"], "Held")
		pricing.save_price_list(
			project, {"title": "Gate match prices", "effective_from": "2020-01-01", "base_rate": 12500}
		)
		prop = api.save_property(
			{
				"title": f"{GATE_INVENTORY_PREFIX}Powai Flat {tag}",
				"property_type": "Apartment",
				"city": "Mumbai",
				"locality": "Powai",
				"configuration": "2 BHK",
				"carpet_area": 700,
			}
		)["name"]
		listing = listings.save_listing(
			{
				"title": f"{GATE_INVENTORY_PREFIX}Powai Flat Listing {tag}",
				"listing_type": "Direct",
				"property": prop,
				"asking_price": 7500000,
				"description": "A 2 BHK flat in Powai.",
			}
		)["name"]
		listings.publish_listing(listing)
		for key, owner, seed in (("agent", agent, 41), ("admin", admin, 42)):
			name = f"Gate Match {key.title()} {tag}"
			client = crm.save_client(
				values={"client_name": name, "client_type": "Buyer", "phone": phones.in_mobile(seed)}
			)
			saved = crm.save_lead(
				values={
					"client": client["name"],
					"source": "Website",
					"assigned_to": owner,
					"budget_from": 7000000,
					"budget_to": 7619000,
					"configuration": ["2 BHK"],
					"property_type": "Apartment",
					"preferred_localities": ["Powai"],
				}
			)
			buyers[key] = name
			lead_names[key] = saved["lead"]["name"]
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {
		"agent_lead": lead_names["agent"],
		"admin_lead": lead_names["admin"],
		"project": project,
		"units": units,
		"listing": listing,
		"agent_buyer": buyers["agent"],
		"admin_buyer": buyers["admin"],
		"phone_forms": phones.forms(phones.in_mobile(41)),
	}


def make_gate_shortlists():
	"""For the shortlist spec (tests only, SOS-P7-09): what make_gate_matches makes, the agent's buyer given the
	email of the gate client user (so that user reads what is shared with them), and the gate agent given a
	mobile number to show the client. remove_gate_shortlists puts the agent's number back. Returns what
	make_gate_matches returns, with the client's email and the agent's number."""
	made = make_gate_matches()
	agent = TEST_USERS["agent"]["email"]
	client = frappe.db.get_value("Lead", made["agent_lead"], "client")
	number = phones.in_mobile(SHORTLIST_AGENT_SEED)
	frappe.db.set_value("Client", client, "email", TEST_USERS["client"]["email"])
	frappe.db.set_value("User", agent, "mobile_no", number)
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {**made, "client_email": TEST_USERS["client"]["email"], "agent_phone": number}


def remove_gate_shortlists():
	"""Remove the shortlists of the gate buyers and take the agent's mobile number off (tests only, SOS-P7-09)."""
	clients = frappe.get_all("Client", filters={"client_name": ["like", "Gate Match %"]}, pluck="name")
	if clients:
		_remove_shortlists(clients)
	frappe.db.set_value("User", TEST_USERS["agent"]["email"], "mobile_no", None)
	frappe.db.commit()  # nosemgrep
	return {"clients": len(clients)}


def set_gate_unit_status(unit, status):
	"""Set a unit's status for the spec, as the sale or a hold would (tests only, SOS-P7-09)."""
	frappe.db.set_value("Unit", unit, "status", status)
	frappe.db.commit()  # nosemgrep
	return {"unit": unit, "status": status}


def set_gate_listing_published(listing, published):
	"""Publish or unpublish a listing for the spec (tests only, SOS-P7-09)."""
	frappe.db.set_value("Listing", listing, "published", 1 if int(published) else 0)
	frappe.db.commit()  # nosemgrep
	return {"listing": listing, "published": int(published)}


def gate_unit_state(project, unit_number):
	"""A unit's status, holder and the number of rows in its status log, for the spec (tests only, SOS-P7-06)."""
	row = frappe.db.get_value(
		"Unit",
		{"project": project, "unit_number": unit_number},
		["name", "status", "held_by", "held_until"],
		as_dict=True,
	)
	log = frappe.get_all(
		"Inventory Status Change",
		filters={"parent": row.name},
		fields=["to_status", "changed_by", "reason"],
		order_by="idx asc",
	)
	return {
		"status": row.status,
		"held_by": row.held_by or "",
		"has_end": bool(row.held_until),
		"log": [[r.to_status, r.changed_by, r.reason or ""] for r in log],
	}


def make_gate_booking():
	"""For the booking spec (tests only, SOS-P7-10): the grid project of make_gate_grid (G101 and G102 Available)
	and the name of the lead the test agent owns, with the client's name. Returns {"project", "lead", "client",
	"units"}. Names start with "Gate Inventory ", so remove_gate_inventory takes the project and any deal on
	its units away; the lead comes from seed_agent_leads, so remove_seeded_leads does."""
	grid = make_gate_grid()
	lead = frappe.db.get_value("Lead", {"lead_title": ["like", f"%{grid['lead']}%"]}, "name")
	units = {
		u.unit_number: u.name
		for u in frappe.get_all("Unit", filters={"project": grid["project"]}, fields=["name", "unit_number"])
	}
	return {"project": grid["project"], "lead": lead, "client": grid["lead"], "units": units}


def gate_booking_state(lead):
	"""A lead's stage, its deals and the status of each deal's unit, for the spec (tests only, SOS-P7-10)."""
	deals = frappe.get_all(
		"Deal",
		filters={"lead": lead},
		fields=[
			"name",
			"unit",
			"price",
			"booking_amount",
			"deal_status",
			"cancellation_reason",
			"cancelled_by",
		],
		order_by="creation asc",
	)
	return {
		"stage": frappe.db.get_value("Lead", lead, "stage"),
		"deals": [{**d, "unit_status": frappe.db.get_value("Unit", d.unit, "status")} for d in deals],
	}


def gate_tower_state(project_name):
	"""Read back a project's towers, floors, units, possession date and amenities, for the spec (tests only,
	SOS-P7-05)."""
	project = frappe.get_doc("Project", {"project_name": project_name})
	towers = {}
	for tower in frappe.get_all("Project Tower", filters={"project": project.name}, pluck="name"):
		doc = frappe.get_doc("Project Tower", tower)
		towers[doc.tower_name] = {
			"archived": doc.archived,
			"floors": [row.floor_number for row in doc.floors],
			"units": sorted(
				frappe.get_all("Unit", filters={"tower": tower, "archived": 0}, pluck="unit_number")
			),
		}
	return {
		"towers": towers,
		"possession_date": str(project.possession_date or ""),
		"amenities": [row.amenity for row in project.amenities],
	}


def remove_gate_inventory():
	"""Remove the records the inventory spec made (names start with "Gate Inventory ") and what hangs on
	them (tests only, SOS-P4-01). The app never deletes inventory: this is the spec cleaning up after itself."""
	like = ["like", f"{GATE_INVENTORY_PREFIX}%"]
	projects = frappe.get_all("Project", filters={"project_name": like}, pluck="name")
	gate_units = frappe.get_all("Unit", filters={"project": ["in", projects or [""]]}, pluck="name")
	gate_properties = frappe.get_all("Property", filters={"title": like}, pluck="name")
	for deal in frappe.get_all(
		"Deal", filters={"unit": ["in", gate_units or [""]]}, pluck="name"
	):  # SOS-P7-10
		frappe.db.delete("Commission Split", {"parent": deal})
		frappe.db.delete("Version", {"ref_doctype": "Deal", "docname": deal})
		frappe.db.delete("Deal", {"name": deal})
	for listing in frappe.get_all(  # SOS-P4-02
		"Listing",
		or_filters={
			"title": like,
			"unit": ["in", gate_units or [""]],
			"property": ["in", gate_properties or [""]],
		},
		pluck="name",
	):
		frappe.db.delete("Listing Media", {"parent": listing})
		frappe.db.delete("Listing Change", {"parent": listing})
		frappe.db.delete("Version", {"ref_doctype": "Listing", "docname": listing})
		frappe.db.delete("Listing", {"name": listing})
	for asset in frappe.get_all("Media Asset", filters={"title": like}, pluck="name"):  # SOS-P4-03
		for file in frappe.get_all(
			"File", filters={"attached_to_doctype": "Media Asset", "attached_to_name": asset}, pluck="name"
		):
			frappe.delete_doc("File", file, force=True, ignore_permissions=True)
		frappe.db.delete("Listing Media", {"media_asset": asset})
		frappe.db.delete("Version", {"ref_doctype": "Media Asset", "docname": asset})
		frappe.db.delete("Media Asset", {"name": asset})
	for tower in frappe.get_all("Project Tower", filters={"project": ["in", projects or [""]]}, pluck="name"):
		frappe.db.delete("Version", {"ref_doctype": "Project Tower", "docname": tower})
	for unit in frappe.get_all("Unit", filters={"project": ["in", projects or [""]]}, pluck="name"):
		frappe.db.delete("Inventory Status Change", {"parent": unit})
		frappe.db.delete("Version", {"ref_doctype": "Unit", "docname": unit})
		frappe.db.delete("Unit", {"name": unit})
	for prop in frappe.get_all("Property", filters={"title": like}, pluck="name"):
		frappe.db.delete("Inventory Status Change", {"parent": prop})
		frappe.db.delete("Version", {"ref_doctype": "Property", "docname": prop})
		frappe.db.delete("Property", {"name": prop})
	for rate in frappe.get_all(
		"Commission Rate", filters={"project": ["in", projects or [""]]}, pluck="name"
	):
		frappe.db.delete("Version", {"ref_doctype": "Commission Rate", "docname": rate})  # SOS-P7-04
		frappe.db.delete("Commission Rate", {"name": rate})
	for name in projects:
		frappe.db.delete("Version", {"ref_doctype": "Project", "docname": name})
		frappe.db.delete("Project Tower", {"project": name})
		frappe.db.delete("Project", {"name": name})
	for name in frappe.get_all("Amenity", filters={"amenity_name": like}, pluck="name"):
		frappe.db.delete("Version", {"ref_doctype": "Amenity", "docname": name})
		frappe.db.delete("Amenity", {"name": name})
	for name in frappe.get_all("Developer", filters={"developer_name": like}, pluck="name"):
		frappe.db.delete("Version", {"ref_doctype": "Developer", "docname": name})
		frappe.db.delete("Developer", {"name": name})
	frappe.db.commit()  # nosemgrep
	return {"projects": len(projects)}


def seed_inventory_import_sample():
	"""The files the inventory import spec uploads (tests only, SOS-P4-10C), and the seller a mandate is for. A
	developer file, a project file (one project, and a row with an unknown developer), a unit file (unit 102 listed
	twice), a listing file and a mandate file. Names start with "Gate Inventory Import " so remove_gate_inventory
	takes them away; the seller is "Gate Seller Import ..." so remove_seeded_leads takes it and its mandate away.
	The seller's number is generated."""
	from sellos.crm import api as crm

	_test_users()
	tag = frappe.generate_hash(length=6)
	prefix = f"{GATE_INVENTORY_PREFIX}Import "
	developer, project = f"{prefix}Developer {tag}", f"{prefix}Towers {tag}"
	rera = f"P5180{int(tag, 16) % 10**7:07d}"
	number = phones.in_mobile(int(tag, 16) % 10**6)
	with _as_user(TEST_USERS["company_admin"]["email"]):
		client = crm.save_client(
			values={"client_name": f"Gate Seller Import {tag}", "client_type": "Seller", "phone": number}
		)
		crm.save_lead(values={"client": client["name"], "source": "Website", "pipeline": "Seller"})
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	files = {
		"Developer": f"Developer name,Contact person\n{developer},Sales desk",
		"Project": "\n".join(
			(
				"Project name,Developer,RERA number,City",
				f"{project},{developer},{rera},Pune",
				f"{prefix}Orphan {tag},No Such Developer,P51800000{tag[:3].upper()}0,Pune",
			)
		),
		"Unit": "\n".join(
			(
				"Project,Unit number,Carpet area,Configuration",
				f"{rera},101,600,2 BHK",
				f"{rera},102,650,2 BHK",
				f"{rera},102,660,3 BHK",
			)
		),
		"Listing": "\n".join(
			(
				"Title,Listing type,Project,Unit number,Asking price,Description",
				f"{prefix}Listing {tag},Primary,{rera},101,5000000,A bright 2 BHK.",
			)
		),
		"Mandate": "\n".join(
			(
				"Seller phone,Mandate type,Start date,Term months,Fee percent",
				f"{number},Exclusive,2026-12-01,6,1.5",
			)
		),
	}
	return {"tag": tag, "files": files, "developer": developer, "project": project, "rera": rera}


def inventory_import_state(tag):
	"""What the inventory import made, read back from the database (tests only, SOS-P4-10C)."""
	prefix = f"{GATE_INVENTORY_PREFIX}Import "
	projects = frappe.get_all("Project", filters={"project_name": ["like", f"{prefix}%{tag}"]}, pluck="name")
	units = frappe.get_all(
		"Unit",
		filters={"project": ["in", projects or [""]]},
		fields=["unit_number", "carpet_area", "configuration", "status"],
		order_by="unit_number",
	)
	clients = frappe.get_all("Client", filters={"client_name": f"Gate Seller Import {tag}"}, pluck="name")
	leads = frappe.get_all("Lead", filters={"client": ["in", clients or [""]]}, pluck="name")
	mandates = frappe.get_all(
		"Mandate",
		filters={"lead": ["in", leads or [""]]},
		fields=["status", "signed_document", "mandate_type", "term_months"],
	)
	return {
		"developers": frappe.db.count("Developer", {"developer_name": ["like", f"{prefix}%{tag}"]}),
		"projects": len(projects),
		"units": [{**u} for u in units],
		"listings": frappe.get_all(
			"Listing", filters={"title": ["like", f"{prefix}%{tag}"]}, fields=["published", "listing_type"]
		),
		"mandates": [{**m} for m in mandates],
	}


def make_gate_listings():
	"""A project with the Available unit 1201 and a secondary property, for the listing spec (tests only,
	SOS-P4-02). Names start with "Gate Inventory " so remove_gate_inventory takes them away, listings too."""
	from sellos.inventory import api

	_test_users()
	tag = frappe.generate_hash(length=6)
	with _as_user(TEST_USERS["company_admin"]["email"]):
		developer = api.save_developer({"developer_name": f"{GATE_INVENTORY_PREFIX}Listing Developer {tag}"})
		project = api.save_project(
			{
				"project_name": f"{GATE_INVENTORY_PREFIX}Listing {tag}",
				"developer": developer["name"],
				"rera_number": f"P5180{int(tag, 16) % 10**7:07d}",
				"city": "Mumbai",
			}
		)
		api.save_unit(
			{
				"project": project["name"],
				"unit_number": "1201",
				"configuration": "2 BHK",
				"floor": 12,
				"carpet_area": 650,
			}
		)
		api.save_property(
			{
				"title": f"{GATE_INVENTORY_PREFIX}Listing Flat {tag}",
				"property_type": "Apartment",
				"city": "Pune",
				"carpet_area": 700,
			}
		)
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"project_name": f"{GATE_INVENTORY_PREFIX}Listing {tag}", "tag": tag}


def gate_listing_state(title):
	"""Read back a listing by title, for the spec (tests only, SOS-P4-02)."""
	doc = frappe.get_doc("Listing", {"title": title})
	return {
		"listing_type": doc.listing_type,
		"published": doc.published,
		"asking_price": doc.asking_price,
		"target": doc.unit or doc.property,
		"changes": [[c.field_label, c.old_value, c.new_value, c.changed_by] for c in doc.changes],
	}


def make_gate_media_listing():
	"""A draft Direct listing and a library photo that is on no listing, for the media spec (tests only,
	SOS-P4-03). Names start with "Gate Inventory " so remove_gate_inventory takes them away."""
	import base64

	from sellos.inventory import listings, media

	_test_users()
	tag = frappe.generate_hash(length=6)
	with _as_user(TEST_USERS["company_admin"]["email"]):
		listing = listings.save_listing(
			{"title": f"{GATE_INVENTORY_PREFIX}Media Listing {tag}", "listing_type": "Direct"}
		)["name"]
		spare = listings.save_listing(
			{"title": f"{GATE_INVENTORY_PREFIX}Media Spare {tag}", "listing_type": "Direct"}
		)["name"]
		media.upload_listing_media(
			spare,
			f"{GATE_INVENTORY_PREFIX}Library Photo {tag}",
			"library-photo.png",
			base64.b64encode(_picture("PNG", (90, 90, 90))).decode(),
		)
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"listing": f"{GATE_INVENTORY_PREFIX}Media Listing {tag}", "tag": tag, "name": listing}


def gate_media_state(title):
	"""Read back a listing's media in order, with each file's stored size, for the spec (tests only,
	SOS-P4-03)."""
	doc = frappe.get_doc("Listing", {"title": title})
	rows = []
	for row in doc.media:
		asset = frappe.get_doc("Media Asset", row.media_asset)
		rows.append(
			[
				asset.title,
				asset.media_type,
				asset.size_bytes,
				bool(frappe.db.exists("File", {"file_url": asset.file})),
			]
		)
	return {
		"media": rows,
		"assets": frappe.db.count("Media Asset", {"title": ["like", f"{GATE_INVENTORY_PREFIX}%"]}),
		"changes": [[c.field_label, c.new_value] for c in doc.changes if c.field_label == "Media"],
	}


def gate_project_state(project_name):
	"""Read back a project, its RERA number and its units with each status log, for the spec (tests only,
	SOS-P4-01)."""
	project = frappe.get_doc("Project", {"project_name": project_name})
	units = frappe.get_all(
		"Unit", filters={"project": project.name}, fields=["name", "unit_number", "status", "carpet_area"]
	)
	return {
		"rera_number": project.rera_number,
		"units": {
			u.unit_number: {
				"status": u.status,
				"carpet_area": u.carpet_area,
				"log": [r.to_status for r in frappe.get_doc("Unit", u.name).status_log],
			}
			for u in units
		},
	}


# --- The inbound opt in route (SOS-P2-08) ---------------------------------------------------------

ENQUIRY_SEED = 3901
ENQUIRY_WORDING = "Gate wording: I agree to be called back by the company about properties."
INBOUND_SEEDS = {"one": 1401, "stop": 1402, "missed": 1403}


def _seed_inbound_opt_in():
	"""Two enquiry page leads and one missed call lead, through the production intake function. Safe to
	run again: a number that already belongs to a client is left alone."""
	from sellos.crm import intake
	from sellos.crm.duplicates import normalise_phone
	from sellos.telephony import inbound
	from sellos.telephony.base import CallEvent

	def new(key):
		return not frappe.db.exists(
			"Client", {"phone_key": normalise_phone(phones.in_mobile(INBOUND_SEEDS[key]))}
		)

	for key, name, stop in (
		("one", f"{REGRESSION_PREFIX}Enquiry One", None),
		("stop", f"{REGRESSION_PREFIX}Enquiry Stop", "Website"),
	):
		if new(key):
			intake.take(
				phone=phones.in_mobile(INBOUND_SEEDS[key]),
				source="Website",
				campaign="Enquiry page",
				kind="enquiry",
				reference=f"regression-{key}",
				evidence={"page": "enquiry", "wording": ENQUIRY_WORDING, "regression": True},
				name=name,
				notes="Sent the enquiry page.",
				stop_source=stop,
			)
	our_number = inbound.our_number()
	if our_number and new("missed"):
		inbound.handle_missed_call(
			CallEvent(
				call_id="regression-missed-call",
				state="no-answer",
				from_number=phones.in_mobile(INBOUND_SEEDS["missed"]),
				to_number=our_number,
				direction="inbound",
			)
		)


def seed_enquiry_page():
	"""What the enquiry page spec needs (SOS-P2-08): the company's consent wording, the form key of the
	link, and the phone number the spec types, from sellos.tests.phones. Returns {"key", "phone",
	"wording"}. remove_enquiry_page puts it all back."""
	from sellos.access.public_intake import form_key

	remove_enquiry_page()
	frappe.db.set_single_value("SellOS Settings", "consent_wording", ENQUIRY_WORDING)
	key = form_key()
	frappe.db.commit()  # the browser is another process  # nosemgrep
	return {"key": key, "phone": phones.in_mobile(ENQUIRY_SEED), "wording": ENQUIRY_WORDING}


def enquiry_outcome(phone=None):
	"""The lead state a spec checks after the enquiry page is submitted: whether there is a lead for the
	number, its source, stage, consent status, records and whether the evidence is a private file."""
	from sellos.crm.duplicates import normalise_phone

	client = frappe.db.get_value(
		"Client", {"phone_key": normalise_phone(phone or phones.in_mobile(ENQUIRY_SEED))}, "name"
	)
	lead = (
		frappe.db.get_value(
			"Lead", {"client": client}, ["name", "source", "stage", "consent_status"], as_dict=True
		)
		if client
		else None
	)
	if not lead:
		return {"lead": None}
	records = frappe.get_all("Consent Record", {"lead": lead.name}, ["basis", "evidence_link", "expires_on"])
	return {
		"lead": lead.name,
		"source": lead.source,
		"stage": lead.stage,
		"consent_status": lead.consent_status,
		"records": [r.basis for r in records],
		"evidence_private": all((r.evidence_link or "").startswith("/private/files/") for r in records),
		"activities": frappe.db.count("Lead Activity", {"lead": lead.name}),
		"first_stage": pipeline.first_stage(),
	}


def remove_enquiry_page():
	"""Remove what the enquiry page spec made (tests only): its lead, files and the wording it set."""
	from sellos.crm.duplicates import normalise_phone

	client = frappe.db.get_value(
		"Client", {"phone_key": normalise_phone(phones.in_mobile(ENQUIRY_SEED))}, "name"
	)
	if client:
		leads = frappe.get_all("Lead", filters={"client": client}, pluck="name")
		if leads:
			frappe.db.delete("File", {"attached_to_doctype": "Lead", "attached_to_name": ["in", leads]})
		frappe.db.set_value("Client", client, "client_name", f"Gate Enquiry {client}")
	remove_seeded_leads()
	frappe.db.set_single_value("SellOS Settings", "consent_wording", "")
	frappe.cache.delete_keys("sellos_intake_rate")
	frappe.cache.delete_keys("sellos_webhook_rate")
	frappe.db.commit()  # nosemgrep
	return {"removed": True}


# --- Sharing with partners (SOS-P7-03) --------------------------------------------------------------


def _seed_partner_shares(admin):
	"""Three shares made by the Company Admin through the sharing API: Regression Pricing with Regression Firm
	Approved (all units, the price list and the Regression Floor Plan brochure), Regression Heights (units 1201
	and 1202) with every Approved firm, and Regression Grid with Regression Firm Approved, then withdrawn. Safe
	to run again: it does nothing once any share exists."""
	from sellos.inventory import partner_shares

	if frappe.db.count("Partner Share"):
		return
	firm = frappe.db.get_value("Channel Partner Firm", {"firm_name": "Regression Firm Approved"})
	pricing_project = frappe.db.get_value("Project", {"project_name": "Regression Pricing"})
	heights = frappe.db.get_value("Project", {"project_name": "Regression Heights"})
	grid = frappe.db.get_value("Project", {"project_name": "Regression Grid"})
	if not (firm and pricing_project and heights and grid):
		return
	plan = frappe.db.get_value("Media Asset", {"title": "Regression Floor Plan"})
	units = frappe.get_all(
		"Unit", filters={"project": heights, "unit_number": ["in", ["1201", "1202"]]}, pluck="name"
	)
	with _as_user(admin):
		partner_shares.share_project(
			pricing_project, [firm], share_price_list=1, brochures=[plan] if plan else []
		)
		partner_shares.share_project(heights, "all", units=units)
		shared = partner_shares.share_project(grid, [firm])["shares"][0]["name"]
		partner_shares.withdraw_partner_share(shared, "Regression: sold out")


GATE_SHARE_PREFIX = GATE_INVENTORY_PREFIX + "Share "


def make_gate_partner_shares():
	"""For the sharing spec (SOS-P7-03): the gate channel partner's firm Approved, two projects with two units
	each and a price list, and one brochure, all through the production methods. Returns the names. Names start
	with "Gate Inventory " so remove_gate_partner_shares takes them away."""
	from sellos.inventory import api, pricing

	_test_users()
	firm = seed_gate_partner_firm("approved")
	tag = frappe.generate_hash(length=6)
	out = {"tag": tag, "firm": firm["name"], "projects": [], "units": {}}
	with _as_user(TEST_USERS["company_admin"]["email"]):
		developer = api.save_developer({"developer_name": f"{GATE_SHARE_PREFIX}Developer {tag}"})["name"]
		for index in (1, 2):
			project = api.save_project(
				{
					"project_name": f"{GATE_SHARE_PREFIX}Project {index} {tag}",
					"developer": developer,
					"rera_number": f"P5180{int(tag, 16) % 10**6:06d}{index}",
					"city": "Pune",
				}
			)["name"]
			out["projects"].append(project)
			out["units"][project] = [
				api.save_unit(
					{
						"project": project,
						"unit_number": f"{index}0{n}",
						"configuration": "2 BHK",
						"floor": n,
						"carpet_area": 600,
					}
				)["name"]
				for n in (1, 2)
			]
			pricing.save_price_list(project, _gate_price_list(f"{GATE_SHARE_PREFIX}List {index} {tag}"))
	asset = frappe.get_doc(
		{
			"doctype": "Media Asset",
			"title": f"{GATE_SHARE_PREFIX}Brochure {tag}",
			"media_type": "Photo",
			"file": "/files/gate-share-brochure.jpg",
		}
	).insert(ignore_permissions=True)
	out["brochure"] = asset.name
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return out


def gate_partner_shares_state(project):
	"""A project's shares, read back for the spec: (status, log actions) of each (tests only, SOS-P7-03)."""
	return [
		(doc.status, [row.action for row in doc.log])
		for doc in (
			frappe.get_doc("Partner Share", name)
			for name in frappe.get_all("Partner Share", filters={"project": project}, pluck="name")
		)
	]


def remove_gate_partner_shares():
	"""Remove the shares, brochures, projects and firm the sharing spec made (tests only, SOS-P7-03). The app
	never deletes them: this is the spec cleaning up after itself."""
	like = ["like", f"{GATE_INVENTORY_PREFIX}%"]
	for project in frappe.get_all("Project", filters={"project_name": like}, pluck="name"):
		for name in frappe.get_all("Partner Share", filters={"project": project}, pluck="name"):
			for child in ("Partner Share Unit", "Partner Share Brochure", "Partner Share Change"):
				frappe.db.delete(child, {"parent": name})
			frappe.db.delete("Version", {"ref_doctype": "Partner Share", "docname": name})
			frappe.db.delete("Partner Share", {"name": name})
	frappe.db.delete("Media Asset", {"title": ["like", f"{GATE_SHARE_PREFIX}%"]})
	remove_gate_partner_firms()
	return remove_gate_pricing()


GATE_CAMPAIGN_FORM_PREFIX = "Gate Campaign "


def remove_gate_campaign_forms():
	"""Remove the campaign forms the campaign forms spec made, and the Lead intake keys it made (tests only,
	SOS-P4-11). The app never deletes a form: this is the spec cleaning up after itself."""
	like = ["like", f"{GATE_CAMPAIGN_FORM_PREFIX}%"]
	names = frappe.get_all("Campaign Form", filters={"form_name": like}, pluck="name")
	for name in names:
		frappe.db.delete("Version", {"ref_doctype": "Campaign Form", "docname": name})
		frappe.db.delete("Campaign Form", {"name": name})
	return {"forms": len(names)}


def make_gate_campaign_embed_forms(host):
	"""Two campaign forms for the embed spec (SOS-P4-12, tests only): Gate Campaign Embed Allowed, allowed on
	`host` (the address the spec's page is served from), and Gate Campaign Embed Elsewhere, allowed only on
	another domain. Made as the Company Admin through the campaign forms API. Returns their ids and a phone number
	of its own for the visitor."""
	from sellos.crm import campaign_forms

	remove_gate_campaign_forms()
	made = {}
	with _as_user(TEST_USERS["company_admin"]["email"]):
		for label, domain in (("Allowed", host), ("Elsewhere", "other.example.org")):
			made[label.lower()] = campaign_forms.save_campaign_form(
				{
					"form_name": f"{GATE_CAMPAIGN_FORM_PREFIX}Embed {label}",
					"campaign_tag": f"gate-embed-{label.lower()}",
					"fields": ["name", "phone", "email"],
					"allowed_domains": [domain],
				}
			)["name"]
	made["phone"] = phones.in_mobile(random.randint(100000, 899999))
	return made


def gate_campaign_lead(phone):
	"""The lead the embedded form made for this phone number: {"lead": {name, campaign, utm_source, utm_medium,
	utm_campaign}}, or {"lead": None} when there is none."""
	client = frappe.db.get_value("Client", {"phone_key": phone}, "name")
	lead = (
		frappe.db.get_value(
			"Lead",
			{"client": client},
			["name", "campaign", "utm_source", "utm_medium", "utm_campaign"],
			as_dict=True,
		)
		if client
		else None
	)
	return {"lead": lead}


def reset_response_limits():
	"""Put the two response time limits back to their defaults (SOS-P7-13, tests only). The browser spec saves
	them from the screen, which commits, so the spec calls this before and after."""
	frappe.db.set_single_value("SellOS Settings", "response_unassigned_minutes", 10)
	frappe.db.set_single_value("SellOS Settings", "response_contact_minutes", 120)
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"unassigned_minutes": 10, "contact_minutes": 120}


# --- WhatsApp (SOS-P6-11) -------------------------------------------------------------------------

WHATSAPP_TOKEN = "FAKEOK-REGRESSION-WHATSAPP"
WHATSAPP_SECRET = "regression-whatsapp-signing-secret"
WHATSAPP_NUMBER_ID = "104829371650999"
WHATSAPP_SEED = 6201
WHATSAPP_REGRESSION_SEEDS = {"nine": 6211, "ten": 6212, "eleven": 6213}
WHATSAPP_TEMPLATE = "regression_visit_reminder"
WHATSAPP_GATE_TEMPLATE = "gate_whatsapp_visit"


def use_fake_whatsapp_provider(on=True):
	"""Make WhatsApp Settings talk to the fake provider, or stop (SOS-P6-11). The provider is a hidden field
	read from the database, so the web server sees the change at once; the real one is never called from a
	test site."""
	frappe.db.set_single_value("WhatsApp Settings", "provider", "fake" if on else "")
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"fake_provider": bool(on)}


def _save_whatsapp_account(admin, template, token=WHATSAPP_TOKEN, secret=WHATSAPP_SECRET):
	from sellos.whatsapp import settings

	use_fake_whatsapp_provider()
	with _as_user(admin):
		settings.save_whatsapp_settings(
			access_token=token,
			app_secret=secret,
			phone_number_id=WHATSAPP_NUMBER_ID,
			display_number=phones.in_mobile(WHATSAPP_SEED),
		)
		settings.save_whatsapp_template(
			template, "Hello {{1}}, your site visit is at {{2}}.", status="Approved"
		)


def _whatsapp_customer(admin, agent, name, seed):
	"""A client and a lead of the agent, made through the CRM API as the Company Admin. Returns the lead."""
	from sellos.crm import api as crm

	with _as_user(admin):
		client = crm.save_client(
			values={"client_name": name, "client_type": "Buyer", "phone": phones.in_mobile(seed)}
		)
		lead = crm.save_lead(values={"client": client["name"], "source": "Website", "assigned_to": agent})
	return lead["lead"]["name"]


def _whatsapp_say(seed, text, message_id):
	"""A customer's message as the provider's webhook handler takes it."""
	from sellos.whatsapp import conversations
	from sellos.whatsapp.base import InboundMessage

	return conversations.receive(InboundMessage(message_id, phones.in_mobile(seed), text))


def _seed_whatsapp(admin, agent_one):
	"""The WhatsApp number, one template and three conversations (SOS-P6-11), through the production
	functions. Safe to run again: a lead that exists is left alone."""
	from sellos.whatsapp import conversations

	_save_whatsapp_account(admin, WHATSAPP_TEMPLATE)
	names = {
		"nine": f"{REGRESSION_PREFIX}WhatsApp Nine",
		"ten": f"{REGRESSION_PREFIX}WhatsApp Ten",
		"eleven": f"{REGRESSION_PREFIX}WhatsApp Eleven",
	}
	if frappe.db.exists("Client", {"client_name": names["nine"]}):
		return
	leads = {
		key: _whatsapp_customer(admin, agent_one, name, WHATSAPP_REGRESSION_SEEDS[key])
		for key, name in names.items()
	}
	seeds = WHATSAPP_REGRESSION_SEEDS
	_whatsapp_say(seeds["nine"], "Hi, is the 2 BHK in Powai still available?", "wamid-regression-nine")
	_whatsapp_say(seeds["ten"], "START", "wamid-regression-ten")
	_whatsapp_say(seeds["eleven"], "STOP", "wamid-regression-eleven")
	with _as_user(agent_one):
		reply = conversations.send(leads["nine"], text="Yes, it is. Shall I send the brochure?")
		conversations.hand_off(frappe.db.get_value("WhatsApp Conversation", {"lead": leads["ten"]}))
		conversations.send(leads["eleven"], template=WHATSAPP_TEMPLATE, parameters=["Eleven", "11 am"])
	from sellos.whatsapp.base import StatusEvent

	conversations.apply_status(
		StatusEvent(
			frappe.db.get_value("WhatsApp Message", reply["message"], "provider_message_id"), "delivered"
		)
	)


def seed_whatsapp():
	"""What the WhatsApp spec needs (SOS-P6-11): the fake provider on, the company's number saved with fake
	keys and one approved template, and one lead of the test agent whose customer has just written (so the
	24 hour window is open). Returns {"title", "lead", "template"}. remove_whatsapp undoes it."""
	_test_users()
	admin = TEST_USERS["company_admin"]["email"]
	agent = TEST_USERS["agent"]["email"]
	_save_whatsapp_account(admin, WHATSAPP_GATE_TEMPLATE)
	title = f"Gate WhatsApp {frappe.generate_hash(length=6)}"
	lead = _whatsapp_customer(admin, agent, title, WHATSAPP_SEED)
	_whatsapp_say(WHATSAPP_SEED, "Hello, I saw your hoarding. Is a 3 BHK available?", "wamid-gate-first")
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"title": title, "lead": lead, "template": WHATSAPP_GATE_TEMPLATE}


def whatsapp_signed_body(text, message_id):
	"""A webhook body from the fake provider for the gate customer, signed the way the provider signs it with
	the company's secret. The spec posts it, exactly as returned, to the webhook (SOS-P6-11)."""
	from sellos.whatsapp.provider import sign

	body = json.dumps(
		{
			"messages": [
				{
					"id": message_id,
					"from": phones.in_mobile(WHATSAPP_SEED),
					"text": text,
					"name": "Gate Customer",
				}
			]
		},
		separators=(",", ":"),
	)
	return {"body": body, "signature": sign(body.encode(), WHATSAPP_SECRET)}


def whatsapp_outcome(lead):
	"""What the database holds for the gate lead, for the spec to read back (SOS-P6-11): the lead's consent
	status, the basis of each Consent Record and whether its evidence is a private file, the messages with
	each one's Consent Check, and the conversation's state."""
	from sellos.crm import consent

	records = frappe.get_all("Consent Record", filters={"lead": lead}, fields=["basis", "evidence_link"])
	messages = frappe.get_all(
		"WhatsApp Message",
		filters={"lead": lead},
		fields=["direction", "intent", "status", "consent_check"],
		order_by="creation asc, name asc",
	)
	for message in messages:
		check = message.pop("consent_check")
		message["check"] = (
			frappe.db.get_value(
				"Consent Check", check, ["channel", "consent_status", "refused", "enforcement"], as_dict=True
			)
			if check
			else None
		)
	conversation = frappe.db.get_value(
		"WhatsApp Conversation", {"lead": lead}, ["state", "handed_to"], as_dict=True
	)
	return {
		"consent_status": consent.compute_status(lead),
		"records": [
			{"basis": r.basis, "private": r.evidence_link.startswith("/private/files/")} for r in records
		],
		"messages": messages,
		"conversation": conversation,
	}


def remove_whatsapp():
	"""Undo seed_whatsapp (tests only, SOS-P6-11): the gate lead with its conversation and messages, and the
	account's keys. The app deletes none of them, so this goes to the tables."""
	remove_seeded_leads()
	for table in ("Webhook Event",):
		frappe.db.delete(table, {"provider": "whatsapp"})
	frappe.db.delete("__Auth", {"doctype": "WhatsApp Settings"})
	frappe.db.delete("Singles", {"doctype": "WhatsApp Settings"})
	frappe.db.delete("Version", {"ref_doctype": "WhatsApp Settings"})
	frappe.db.delete("WhatsApp Template", {"name": ["in", [WHATSAPP_GATE_TEMPLATE, "gate_spec_template"]]})
	frappe.db.commit()  # nosemgrep
	frappe.clear_document_cache("WhatsApp Settings", "WhatsApp Settings")
	frappe.clear_cache(doctype="WhatsApp Settings")
	return {"removed": True}


CLIENT_VIEWS_SEEDS = (5201, 5202, 5203, 5204, 5205)  # SOS-P5-05: the phone seeds of make_gate_client_views


def make_gate_client_views():
	"""For the client views spec (tests only, SOS-P5-05): the gate client user as a buyer and as a seller.

	The buyer has a Buyer lead, a site visit and a deal. The seller has a Seller lead on the property "Gate Deal
	Views Flat <tag>" with a Draft mandate and a Dossier note, and two Buyer enquiries on that property (the second
	has a Response Alert), and a third Buyer lead on another property that must never show. Clients are named
	"Gate Buyer Views ..." and "Gate Seller Views ..." and the properties "Gate Deal ...", so remove_seeded_leads
	takes it all away. Returns the labels the spec checks for and the names it must not find."""
	import base64

	from sellos.crm import api as crm
	from sellos.inventory import deals, mandates
	from sellos.tests.files import tiny_pdf

	_test_users()
	tag = frappe.generate_hash(length=6)
	mail = TEST_USERS["client"]["email"]
	agent = TEST_USERS["agent"]["email"]
	admin = TEST_USERS["company_admin"]["email"]
	made = {"pdf": base64.b64encode(tiny_pdf()).decode()}
	with _as_user(admin):
		properties = {}
		for key in ("own", "deal", "other"):
			properties[key] = frappe.get_doc(
				{
					"doctype": "Property",
					"title": f"Gate Deal Views {key.title()} {tag}",
					"property_type": "Apartment",
					"city": "Pune",
					"carpet_area": 500,
				}
			).insert()
		made["property"] = properties["own"].title
		buyer = crm.save_client(
			values={
				"client_name": f"Gate Buyer Views {tag}",
				"client_type": "Buyer",
				"email": mail,
				"phone": phones.in_mobile(CLIENT_VIEWS_SEEDS[0]),
			}
		)["name"]
		buyer_lead = crm.save_lead(values={"client": buyer, "source": "Website", "assigned_to": agent})[
			"lead"
		]
		seller = crm.save_client(
			values={
				"client_name": f"Gate Seller Views {tag}",
				"client_type": "Seller",
				"email": mail,
				"phone": phones.in_mobile(CLIENT_VIEWS_SEEDS[1]),
			}
		)["name"]
		seller_lead = crm.save_lead(
			values={
				"client": seller,
				"source": "Referral",
				"pipeline": "Seller",
				"assigned_to": agent,
				"property": properties["own"].name,
			}
		)["lead"]["name"]
		enquiry_leads = []
		for seed, (label, prop) in zip(
			CLIENT_VIEWS_SEEDS[2:], (("One", "own"), ("Two", "own"), ("Stray", "other")), strict=True
		):
			client = crm.save_client(
				values={
					"client_name": f"Gate Buyer Views {label} {tag}",
					"client_type": "Buyer",
					"phone": phones.in_mobile(seed),
				}
			)
			enquiry_leads.append(
				crm.save_lead(
					values={
						"client": client["name"],
						"source": "Website",
						"assigned_to": agent,
						"property": properties[prop].name,
					}
				)["lead"]["name"]
			)
			made[f"{label.lower()}_name"] = f"Gate Buyer Views {label} {tag}"
		deals.save_deal(
			{
				"client": buyer,
				"property": properties["deal"].name,
				"price": 6000000,
				"commission_amount": 60000,
				"splits": [{"party_type": "Company", "percent": 100}],
			}
		)
		made["deal_property"] = properties["deal"].title
	with _as_user(agent):
		crm.save_site_visit(
			values={
				"lead": buyer_lead["name"],
				"project_name": f"Gate Views Project {tag}",
				"visit_datetime": add_to_date(now_datetime(), days=2),
				"notes": "Gate views agent note",
			}
		)
		made["visit_project"] = f"Gate Views Project {tag}"
		mandate = mandates.save_mandate(
			{"lead": seller_lead, "mandate_type": "Exclusive", "term_months": 6, "fee_percent": 1.5}
		)["name"]
		mandates.add_dossier_note(mandate, "Gate owner reserve", "Gate views secret note.")
		made["mandate"] = mandate
	frappe.get_doc(
		{
			"doctype": "Response Alert",
			"lead": enquiry_leads[1],
			"limit_type": "No contact",
			"counted_from": now_datetime(),
			"missed_on": now_datetime(),
		}
	).insert(ignore_permissions=True)
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return made


def sign_gate_client_mandate(mandate, pdf):
	"""Sign the mandate of make_gate_client_views as the gate agent would (tests only, SOS-P5-05)."""
	from sellos.inventory import mandates

	with _as_user(TEST_USERS["agent"]["email"]):
		mandates.sign_mandate(mandate, "gate_views_signed.pdf", pdf)
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"mandate": mandate, "signed": True}


def seed_party_names():
	"""SOS-P3-12: store the buyer and seller names of one registration record through the production API.

	Return {"record": source_record_id, "buyer": name, "seller": name}. Committed, because the browser reads
	it from another process. `remove_party_names` deletes it.
	"""
	from sellos.intel import party_names

	suffix = frappe.generate_hash(length=6)
	record = f"CY-P312-{suffix}"
	buyer, seller = f"Cypress Buyer {suffix}", f"Cypress Seller {suffix}"
	party_names.store_party_names(record, buyer, seller)
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"record": record, "buyer": buyer, "seller": seller}


def remove_party_names():
	"""SOS-P3-12: delete what `seed_party_names` made, and its access log rows."""
	frappe.db.delete("Party Name", {"source_record_id": ["like", "CY-P312-%"]})
	frappe.db.delete("Party Name Access Log", {"source_record_id": ["like", "CY-P312-%"]})
	frappe.db.commit()  # nosemgrep
	return {"removed": True}


GATE_PORTAL_PREFIX = "Gate Portal "
GATE_BUILDING_PREFIX = "Gate Tower "
GATE_MARKET_PREFIX = "Gate Market "


def _seed_buildings(admin):
	"""The regression micro market and three buildings, through the buildings API. Safe to run again."""
	from sellos.intel import buildings_api, watch_api

	with _as_user(admin):
		market = frappe.db.get_value("Micro Market", {"market_name": "Regression Market"}, "name")
		if not market:
			market = buildings_api.save_micro_market(
				values={
					"market_name": "Regression Market",
					"country": "India",
					"parent_area": "Regression City",
				}
			)["name"]
		if frappe.db.exists("Building", {"building_name": "Regression Tower One"}):
			return
		buildings_api.load_building_seed_list(
			'Project name,RERA number,CTS\nRegression Tower One,P51800099201,"101, 102"\nRegression Tower Two,,\n',
			market,
		)
		done = buildings_api.save_building(
			values={
				"building_name": "Regression Tower Confirmed",
				"micro_market": market,
				"village": "Regression",
			}
		)
		buildings_api.confirm_building(done["name"])
	with _as_user(TEST_USERS["agent"]["email"]):  # SOS-P3-11: the agent watches the confirmed building
		watch_api.watch_building(done["name"])
	frappe.db.commit()  # nosemgrep


MARKET_SALES = (
	# (days ago, rate per sq ft, carpet area, document type, description)
	(40, 20000, 800, "Agreement for Sale", "Flat 1402, 14th floor"),
	(200, 22000, 1000, "Sale Deed", "Flat 301, 3rd floor"),
	(500, 16000, 600, "Sale Deed", "Flat 502, Floor 5"),
)
GATE_SOURCE_PREFIX = "Gate Market Source "
GATE_PLATFORM_PREFIX = "Gate Platform "
GATE_LOCALITY_PREFIX = "Gate Locality "


def _link_market_data(building, label, locality, source_name, sales=MARKET_SALES):
	"""Link a company building to a platform building with three registered sales and a ready reckoner rate
	(SOS-P3-08). The sales go through the raw table and the normaliser as in production, are matched to the
	platform building the way the matcher records it, and get their rates from the nightly job's own function."""
	from datetime import timedelta

	from sellos.intel import buildings_api, normalise_store, rates_store, raw_store, reckoner
	from sellos.intel.adapters import FIELDS

	source = frappe.get_doc(
		{
			"doctype": "Market Source",
			"source_name": source_name,
			"adapter": "File",
			"file_name": "none.csv",
			"frequency": "Daily",
			"enabled": 0,
		}
	).insert(ignore_permissions=True)
	platform = frappe.get_doc(
		{
			"doctype": "Platform Building",
			"building_name": f"{label} platform",
			"area_name": locality,
			"source": "Test",
		}
	).insert(ignore_permissions=True)
	for n, (days, rate, area, document_type, description) in enumerate(sales, start=1):
		row = dict.fromkeys(FIELDS, "")
		row.update(
			source_record_id=f"{label}-{n}",
			registration_date=str(frappe.utils.add_days(frappe.utils.today(), -days)),
			document_type=document_type,
			locality=locality,
			property_description=description,
			area_sqft=str(area),
			consideration_amount=str(rate * area),
		)
		raw_store.store(source.name, [(row, row)])
	normalise_store.normalise_pending(source.name)
	now = frappe.utils.now_datetime()
	for name in frappe.get_all("Normalised Transaction", filters={"source": source.name}, pluck="name"):
		frappe.get_doc(
			{
				"doctype": "Transaction Match",
				"raw_transaction": name,
				"status": "Matched",
				"platform_building": platform.name,
				"confidence": 1.0,
				"matcher_version": "fixture",
				"matched_at": now,
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Outlier Flag",
				"raw_transaction": name,
				"flagged": 0,
				"rules_version": "fixture",
				"flagged_at": now,
			}
		).insert(ignore_permissions=True)
	rates_store.compute_rates()
	key = reckoner.rate_key(locality, "Residential", "2020-01-01")
	frappe.get_doc(
		{
			"doctype": "Ready Reckoner Rate",
			"rate_key": key,
			"locality": locality,
			"property_type": "Residential",
			"rate_psf": 18000,
			"effective_from": "2020-01-01",
			"source_file": "fixture.csv",
			"loaded_at": now,
		}
	).insert(ignore_permissions=True)
	with _as_user(TEST_USERS["company_admin"]["email"]):
		buildings_api.correct_building(building, {"platform_building": platform.name})


def _seed_assistant(admin):
	"""The market assistant answers with the planned fake model on this site (SOS-P3-10): the Company Admin
	saves the Assistant model "fake" through the settings API, which only a site that allows tests honours.
	Safe to run again."""
	from sellos.voice.agent import settings

	with _as_user(admin):
		settings.save_voice_agent_settings(assistant_model="fake")


def _seed_market_profile(admin):
	"""Regression Tower Confirmed gets market data (SOS-P3-08). Safe to run again."""
	_seed_assistant(admin)
	if frappe.db.exists("Market Source", "Regression Market Source"):
		return
	building = frappe.db.get_value("Building", {"building_name": "Regression Tower Confirmed"})
	if not building:
		return
	_link_market_data(building, "Regression", "Regression Locality", "Regression Market Source")
	_seed_attached_comparables(admin)
	frappe.db.commit()  # nosemgrep


def _seed_attached_comparables(admin):
	"""Comparables on a listing and a mandate (SOS-P4-07): the property Regression Seller One Flat (the Draft
	mandate's property, 780 sq ft) is in Regression Tower Confirmed, and the Direct listing Regression Market
	Listing offers it. Made through the inventory and listing APIs. Safe to run again."""
	from sellos.inventory import api as inventory
	from sellos.inventory import listings

	prop = frappe.db.get_value("Property", {"title": f"{REGRESSION_PREFIX}Seller One Flat"}, "name")
	if not prop or frappe.db.exists("Listing", {"title": "Regression Market Listing"}):
		return
	with _as_user(admin):
		inventory.save_property({"building_name": "Regression Tower Confirmed"}, prop)
		listings.save_listing(
			{"title": "Regression Market Listing", "listing_type": "Direct", "property": prop}
		)


def seed_market_profile():
	"""A building linked to market data, for the market profile spec (tests only, SOS-P3-08), made through the
	same helper as the regression data. remove_gate_market takes it away. Returns its name and figures."""
	from sellos.intel import buildings_api

	_test_users()
	tag = frappe.generate_hash(length=6)
	with _as_user(TEST_USERS["company_admin"]["email"]):
		name = f"{GATE_BUILDING_PREFIX}{tag} Market"
		building = buildings_api.save_building(values={"building_name": name})["name"]
	_link_market_data(
		building, f"{GATE_PLATFORM_PREFIX}{tag}", f"{GATE_LOCALITY_PREFIX}{tag}", f"{GATE_SOURCE_PREFIX}{tag}"
	)
	frappe.db.commit()  # nosemgrep
	return {"building": building, "name": name}


VALUATION_SALES = (
	# Six sales of 800 to 1,000 sq ft in the last 12 months. Rates 19000, 20000, 21000, 22000, 23000 and 24000
	# give, for a property of 1,000 sq ft, 25th percentile 20250, median 21500 and 75th percentile 22750.
	(30, 19000, 800, "Sale Deed", "Flat 101, 1st floor"),
	(60, 20000, 900, "Sale Deed", "Flat 202, 2nd floor"),
	(90, 21000, 850, "Agreement for Sale", "Flat 303, 3rd floor"),
	(120, 22000, 950, "Sale Deed", "Flat 404, 4th floor"),
	(150, 23000, 1000, "Sale Deed", "Flat 505, 5th floor"),
	(180, 24000, 900, "Agreement for Sale", "Flat 606, 6th floor"),
)


def seed_market_valuation():
	"""A building linked to market data with six comparable sales, for the valuation range spec (tests only,
	SOS-P3-09), made through the same helper as the market profile. remove_gate_market takes it away."""
	from sellos.intel import buildings_api

	_test_users()
	tag = frappe.generate_hash(length=6)
	with _as_user(TEST_USERS["company_admin"]["email"]):
		name = f"{GATE_BUILDING_PREFIX}{tag} Valuation"
		building = buildings_api.save_building(values={"building_name": name})["name"]
	_link_market_data(
		building,
		f"{GATE_PLATFORM_PREFIX}{tag}",
		f"{GATE_LOCALITY_PREFIX}{tag}",
		f"{GATE_SOURCE_PREFIX}{tag}",
		VALUATION_SALES,
	)
	frappe.db.commit()  # nosemgrep
	return {"building": building, "name": name}


def seed_attached_comparables():
	"""A known building with its three sales, a property in it (800 sq ft), a Direct listing of the property and
	a seller whose property it is with a Draft mandate, for the comparables on listings and mandates spec (tests
	only, SOS-P4-07), made through the production APIs. remove_gate_attached takes it away. Returns the names."""
	from sellos.crm import api as crm
	from sellos.inventory import api as inventory
	from sellos.inventory import listings, mandates

	made = seed_market_profile()
	tag = made["name"].split(" ")[-2]
	agent = TEST_USERS["agent"]["email"]
	with _as_user(agent):
		prop = inventory.save_property(
			{
				"title": f"Gate Property {tag}",
				"property_type": "Apartment",
				"city": "Mumbai",
				"building_name": made["name"],
				"carpet_area": 800,
			}
		)["name"]
		listings.save_listing(
			{"title": f"Gate Market Listing {tag}", "listing_type": "Direct", "property": prop}
		)["name"]
		client = crm.save_client(
			values={
				"client_name": f"Gate Seller Market {tag}",
				"client_type": "Seller",
				"phone": phones.in_mobile(145),
			}
		)
		lead = crm.save_lead(
			values={
				"client": client["name"],
				"source": "Referral",
				"pipeline": "Seller",
				"assigned_to": agent,
				"property": prop,
			}
		)["lead"]
		mandate = mandates.save_mandate(
			{"lead": lead["name"], "mandate_type": "Exclusive", "term_months": 6, "fee_percent": 1.5}
		)["name"]
	frappe.db.commit()  # nosemgrep
	return {
		**made,
		"property": prop,
		"listing": f"Gate Market Listing {tag}",
		"lead_title": lead["lead_title"],
		"mandate": mandate,
	}


def set_assistant_model(value="fake"):
	"""Set the Assistant model (tests only, SOS-P3-10) and say what it was. The spec sets "fake" and puts back."""
	old = frappe.db.get_single_value("Voice Agent Settings", "assistant_model") or ""
	frappe.db.set_single_value("Voice Agent Settings", "assistant_model", value or "")
	frappe.db.commit()  # nosemgrep
	return {"previous": old}


def remove_assistant_questions():
	"""Remove the questions the assistant spec logged (tests only, SOS-P3-10). A logged question is never deleted
	through the app, so this goes to the table."""
	for text in ("%Gate Tower %", "%Gate Nowhere %", "%Regression Tower%", "%Regression Nowhere %"):
		frappe.db.delete("Assistant Question", {"question": ["like", text]})
	frappe.db.commit()  # nosemgrep
	return {"removed": 1}


def set_comparables_licence(on=1):
	"""Turn the data licence switch On or Off (tests only, SOS-P4-07). The spec turns it Off and restores On."""
	frappe.db.set_single_value("Market Data Settings", "comparables_allowed", 1 if int(on) else 0)
	frappe.db.commit()  # nosemgrep
	return {"on": 1 if int(on) else 0}


def remove_gate_attached():
	"""Remove what the comparables spec committed (tests only, SOS-P4-07): the gate mandate, listing and
	property, then the market data and the seller through their own removers."""
	names = frappe.get_all("Property", filters={"title": ["like", "Gate Property %"]}, pluck="name")
	leads = frappe.get_all("Lead", filters={"property": ["in", names or [""]]}, pluck="name")
	_remove_mandates(leads)
	listings = frappe.get_all("Listing", filters={"title": ["like", "Gate Market Listing %"]}, pluck="name")
	for doctype, group in (("Listing", listings), ("Property", names)):
		frappe.db.delete("Version", {"ref_doctype": doctype, "docname": ["in", group or [""]]})
		frappe.db.delete("Inventory Status Change", {"parent": ["in", group or [""]]})
		frappe.db.delete(doctype, {"name": ["in", group or [""]]})
	frappe.db.commit()  # nosemgrep
	remove_seeded_leads()
	return remove_gate_market()


def remove_gate_market():
	"""Remove what the market profile spec committed (tests only, SOS-P3-08). Nothing is deleted through the app,
	so this goes to the tables."""
	sources = frappe.get_all(
		"Market Source", filters={"source_name": ["like", f"{GATE_SOURCE_PREFIX}%"]}, pluck="name"
	)
	names = frappe.get_all(
		"Normalised Transaction", filters={"source": ["in", sources or [""]]}, pluck="name"
	)
	for doctype in ("Transaction Rate", "Transaction Match", "Outlier Flag"):
		frappe.db.delete(doctype, {"raw_transaction": ["in", names or [""]]})
	for doctype in ("Normaliser Review", "Normalised Transaction", "Raw Transaction", "Market Source Run"):
		frappe.db.delete(doctype, {"source": ["in", sources or [""]]})
	frappe.db.delete("Market Source", {"name": ["in", sources or [""]]})
	frappe.db.delete("Platform Building", {"building_name": ["like", f"{GATE_PLATFORM_PREFIX}%"]})
	frappe.db.delete("Ready Reckoner Rate", {"locality": ["like", f"{GATE_LOCALITY_PREFIX}%"]})
	frappe.db.commit()  # nosemgrep
	return remove_gate_buildings()


def seed_building_review():
	"""Two buildings that Need review under one micro market, for the building review spec (tests only,
	SOS-P3-04), made by the Company Admin through the buildings API. remove_gate_buildings takes them away."""
	from sellos.intel import buildings_api

	_test_users()
	tag = frappe.generate_hash(length=6)
	with _as_user(TEST_USERS["company_admin"]["email"]):
		market = buildings_api.save_micro_market(
			values={
				"market_name": f"{GATE_MARKET_PREFIX}{tag}",
				"country": "India",
				"parent_area": "Gate City",
			}
		)["name"]
		first, second = f"{GATE_BUILDING_PREFIX}{tag} One", f"{GATE_BUILDING_PREFIX}{tag} Two"
		buildings_api.load_building_seed_list(f"{first}\n{second}", market)
	frappe.db.commit()  # nosemgrep
	return {"market": market, "first": first, "second": second}


def remove_gate_buildings():
	"""Remove what the building spec committed (tests only, SOS-P3-04). Nothing is deleted through the app, so
	this goes to the tables."""
	names = frappe.get_all(
		"Building", filters={"building_name": ["like", f"{GATE_BUILDING_PREFIX}%"]}, pluck="name"
	)
	markets = frappe.get_all(
		"Micro Market", filters={"market_name": ["like", f"{GATE_MARKET_PREFIX}%"]}, pluck="name"
	)
	if names:
		frappe.db.delete("Building Watch", {"building": ["in", names]})  # SOS-P3-11
		frappe.db.delete("Building Correction", {"building": ["in", names]})
		frappe.db.delete("Building CTS Number", {"parent": ["in", names]})
		frappe.db.delete("Building Market History", {"parent": ["in", names]})
		frappe.db.delete("Version", {"ref_doctype": "Building", "docname": ["in", names]})
		frappe.db.delete("Building", {"name": ["in", names]})
	if markets:
		frappe.db.delete("Micro Market History", {"parent": ["in", markets]})
		frappe.db.delete("Version", {"ref_doctype": "Micro Market", "docname": ["in", markets]})
		frappe.db.delete("Micro Market", {"name": ["in", markets]})
	frappe.db.commit()  # nosemgrep
	return {"buildings": len(names), "markets": len(markets)}


def use_index2_fixture():
	"""SOS-P3-15: the Index II searches of a fixture run (see _seed_index2_searches), for the browser spec, on
	a clean slate. remove_index2_fixture undoes it. Never calls LegiScore."""
	remove_index2_fixture()
	_seed_index2_searches()
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"searches": frappe.db.count("Market Search", {"search_type": "index2_property"})}


def remove_index2_fixture():
	"""Undo use_index2_fixture (tests only): the searches, their raw rows, files and party names."""
	frappe.db.delete("Market Search", {"search_type": "index2_property"})
	frappe.db.delete("Raw Transaction", {"source": "LegiScore Index II"})
	frappe.db.delete("Party Name", {"party_name": ["like", "Fixture %"]})
	frappe.db.delete("File", {"attached_to_doctype": "Raw Transaction"})
	frappe.db.commit()  # nosemgrep
	return {"searches": 0}


def use_rera_fixture():
	"""SOS-P3-16: the RERA checks of a fixture run (see _seed_rera_checks), for the browser spec, on a clean slate.
	remove_rera_fixture undoes it. Never calls LegiScore."""
	remove_rera_fixture()
	_seed_rera_checks()
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"snapshots": frappe.db.count("Project Inventory Snapshot", {"rera_number": RERA_FIXTURE_NUMBER})}


def remove_rera_fixture():
	"""Undo use_rera_fixture (tests only): the snapshots, their files, the searches, the project and the schedule."""
	frappe.db.delete("Market Search", {"search_type": "rera_check"})
	names = frappe.get_all(
		"Project Inventory Snapshot", filters={"rera_number": RERA_FIXTURE_NUMBER}, pluck="name"
	)
	if names:
		frappe.db.delete(
			"File", {"attached_to_doctype": "Project Inventory Snapshot", "attached_to_name": ["in", names]}
		)
	frappe.db.delete("Project Inventory Snapshot", {"rera_number": RERA_FIXTURE_NUMBER})
	frappe.db.delete("Project", {"rera_number": RERA_FIXTURE_NUMBER})
	frappe.db.delete("Developer", {"developer_name": "Fixture Developer"})
	frappe.db.set_single_value("Market Data Settings", "rera_schedule", "Off")
	frappe.db.set_single_value("Market Data Settings", "rera_last_run", None)
	frappe.db.set_single_value("Market Data Settings", "rera_last_result", "")
	frappe.db.commit()  # nosemgrep
	return {"snapshots": 0}


REVIEW_FIXTURE_BUILDING = "Fixture Tower Pune"


def use_review_fixture():
	"""SOS-P3-17: three figures waiting in the review queue, for the browser spec, on a clean slate. Two are the
	Index II abstracts of Fixture Tower Pune (consideration 9,500,000 and 10,500,000) and one is the first
	disclosure of Fixture Heights (70 sold, 10 booked). They are read by the fake extractor from the rows the
	production adapters make on saved responses (never LegiScore). remove_review_fixture undoes it."""
	from sellos.intel.legiscore import figures

	remove_review_fixture()
	_seed_index2_searches()
	_seed_rera_checks()
	raws = frappe.get_all(
		"Raw Transaction",
		filters={"source": "LegiScore Index II", "building": REVIEW_FIXTURE_BUILDING},
		pluck="name",
		order_by="creation asc, name asc",
	)
	snapshots = frappe.get_all(
		"Project Inventory Snapshot",
		filters={"rera_number": RERA_FIXTURE_NUMBER},
		pluck="name",
		order_by="creation asc, name asc",
	)
	sale = {"registration_date": "2025-02-10", "stamp_duty": 570000}
	results = {
		f"index2:{raws[0]}": {**sale, "consideration_amount": 9500000},
		f"index2:{raws[1]}": {**sale, "consideration_amount": 10500000},
		f"disclosure:{snapshots[0]}": {"sold_units": 70, "booked_units": 10, "total_units": 120},
	}
	extractor = figures.FakeExtractor(results=results)
	for key in results:
		figures.queue_source(figures.source_for(key), extractor)
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"figures": frappe.db.count("Market Figure")}


def remove_review_fixture():
	"""Undo use_review_fixture (tests only): the figures, their log and corrections, and the adapter rows under them."""
	frappe.db.delete("Market Figure")
	frappe.db.delete("Market Figure Action")
	frappe.db.delete("Market Figure Correction")
	remove_index2_fixture()
	remove_rera_fixture()
	return {"figures": 0}


def use_legiscore_fixture():
	"""SOS-P3-14: switch the market data source to its saved responses (the fixture transport) for the browser
	spec, with no key, no limits and no searches. The browser spec enters the key and the limits itself.
	remove_legiscore_fixture undoes it. Never calls LegiScore."""
	from sellos.intel.legiscore.client import FIXTURE_SWITCH

	remove_legiscore_fixture()
	frappe.cache.set_value(FIXTURE_SWITCH, 1)
	return {"fixture": True}


def remove_legiscore_fixture():
	"""Undo use_legiscore_fixture (tests only): the switch, the key, the limits and the searches."""
	from sellos.intel.legiscore.client import FIXTURE_SWITCH

	frappe.cache.delete_value(FIXTURE_SWITCH)
	frappe.db.delete("__Auth", {"doctype": "Market Data Settings", "fieldname": "legiscore_api_key"})
	for field in ("monthly_credit_budget", "per_run_cap", "credit_balance", "credit_spendable"):
		frappe.db.set_single_value("Market Data Settings", field, 0)
	frappe.db.set_single_value("Market Data Settings", "balance_read_at", None)
	frappe.db.delete("Market Search")
	frappe.db.commit()  # the browser reads it from another process  # nosemgrep
	return {"fixture": False}


def _seed_portal_candidates(prefix):
	"""Two candidate listings for the review queue (SOS-P6-08): the 99acres adapter reads its saved sample page and
	`sellos.scraper.candidates.ingest` queues them, the first again as MagicBricks's copy of the same flat."""
	from datetime import date

	from sellos.scraper import candidates, health, sources
	from sellos.scraper.adapters import ADAPTERS

	sources.ensure_sources()
	html = Path(frappe.get_app_path("sellos", "scraper", "fixtures", "99acres", "results.html")).read_text(
		encoding="utf-8"
	)
	html = html.replace("Sea View Heights", f"{prefix}Heights").replace("Lotus Residency", f"{prefix}Lotus")
	tag = frappe.generate_hash(length=6)
	rows = ADAPTERS["99acres"].extract(html, "https://www.99acres.com/search", date.today())
	rows = [r for r in rows if health.row_problem(r) is None]
	for row in rows:
		row["title"] = f"{prefix}{row['title']}"
		row["url"] = f"{row['url']}?ref={tag}"
		candidates.ingest("99acres", row, None)
	twin = {**rows[0], "url": f"https://www.magicbricks.com/twin-{tag}", "area_sqft": 1460.0}
	candidates.ingest("magicbricks", twin, None)
	return {"titles": [r["title"] for r in rows], "prefix": prefix}


def seed_portal_candidates():
	"""Two candidates for the portal listings spec (tests only, SOS-P6-08). remove_portal_candidates takes them away."""
	remove_portal_candidates()
	made = _seed_portal_candidates(GATE_PORTAL_PREFIX)
	frappe.db.commit()  # nosemgrep
	return made


def remove_portal_candidates():
	"""Remove what the portal spec committed, with the drafts and leads it approved (tests only, SOS-P6-08)."""
	names = frappe.get_all(
		"Listing Candidate", filters={"title": ["like", f"{GATE_PORTAL_PREFIX}%"]}, pluck="name"
	)
	listings = [
		n
		for n in frappe.get_all("Listing Candidate", filters={"name": ["in", names or [""]]}, pluck="listing")
		if n
	]
	leads = [
		n
		for n in frappe.get_all("Listing Candidate", filters={"name": ["in", names or [""]]}, pluck="lead")
		if n
	]
	frappe.db.delete("Listing Change", {"parent": ["in", listings or [""]]})
	frappe.db.delete("Listing", {"name": ["in", listings or [""]]})
	frappe.db.delete("Lead Stage Change", {"parent": ["in", leads or [""]]})
	frappe.db.delete("Lead", {"name": ["in", leads or [""]]})
	frappe.db.delete("Client", {"client_name": ["like", f"Seller of {GATE_PORTAL_PREFIX}%"]})
	frappe.db.delete("Listing Candidate Sighting", {"parent": ["in", names or [""]]})
	frappe.db.delete("Listing Candidate", {"name": ["in", names or [""]]})
	frappe.db.commit()  # nosemgrep
	return {"candidates": len(names)}


GATE_FACEBOOK_BUILDING = "Gate Facebook Heights"


def _facebook_post_sample(building, tag, seed):
	"""A made up Facebook group post for a building, its link, and the poster's number from sellos.tests.phones."""
	from sellos.tests.phones import in_mobile

	phone = in_mobile(seed)
	return {
		"url": f"https://www.facebook.com/groups/gate{tag}/posts/{tag}9/",
		"text": f"2 BHK flat for sale in {building}, Powai. 950 sq ft, 12th floor. Price 2.5 Cr. "
		f"Owner posting. Contact: Gate Poster {phone}",
		"building": building,
		"phone_last3": phone[-3:],
		"phone_digits": phone[-10:],
	}


def _seed_facebook_posts():
	"""Two posts for the review queue through the production capture function (SOS-P6-10). Safe to run again: the
	same link is the same candidate."""
	from sellos.scraper import facebook

	one = _facebook_post_sample("Regression Facebook Heights", "regfb1", 4101)
	facebook.save_post(one["url"], one["text"])
	facebook.save_post(
		"https://www.facebook.com/groups/regfb2/posts/regfb29/",
		"Office for rent in Regression Facebook Towers, Bandra. 1,200 sq ft. Rent 90,000 per month.",
	)


def facebook_post_sample():
	"""A fresh post and link for the Facebook capture spec (tests only, SOS-P6-10). remove_facebook_captures takes
	what the spec saved away."""
	remove_facebook_captures()
	return _facebook_post_sample(GATE_FACEBOOK_BUILDING, frappe.generate_hash(length=6), 4201)


def remove_facebook_captures():
	"""Remove the candidates and posters the Facebook capture spec committed (tests only, SOS-P6-10)."""
	names = frappe.get_all(
		"Listing Candidate", filters={"building_text": GATE_FACEBOOK_BUILDING}, pluck="name"
	)
	frappe.db.delete("Listing Candidate Poster", {"candidate": ["in", names or [""]]})
	frappe.db.delete("Listing Candidate Sighting", {"parent": ["in", names or [""]]})
	frappe.db.delete("Listing Candidate", {"name": ["in", names or [""]]})
	frappe.db.commit()  # nosemgrep
	return {"candidates": len(names)}
