"""Server side helpers for the visual walkthroughs (cypress/walkthroughs). They run through
`bench --site sellos_tenant_demo<id>.localhost execute walkthrough_fixtures.<name>`, with this folder on
PYTHONPATH (support/walk.js sets that), so they live beside the stories and not in the app.

Every function first refuses any site that is not a demo site (sellos.testing.demo.check_demo_site), because
some of them write passwords. None of them is exposed over HTTP.
"""

import frappe


def _demo_only():
	from sellos.testing import demo

	return demo.check_demo_site()


def enquiry_key():
	"""The form key of the company's enquiry page, as the Company Admin's link carries it (SOS-P2-08).
	There is no screen that shows the link yet, so the walkthrough takes it from the server."""
	_demo_only()
	from sellos.crm import enquiry

	return {"key": enquiry.page_link().split("?k=")[1]}


def set_password(email, password):
	"""Set a password for a user the walkthrough just invited. A live company emails the invited person a
	link to set it; the demo sites send no mail, so the walkthrough does that one step for the person."""
	_demo_only()
	from frappe.utils.password import update_password

	update_password(email, password)
	frappe.db.commit()  # nosemgrep
	return {"email": email}


def play_call(agent, step):
	"""Play the fake provider's side of an agent's latest click to call: "agent_answers", "lead_answers"
	or "hangup". It goes through the same function the Plivo webhook uses, as the gate's own helper does
	(sellos.tests.ui_fixtures.play_click_to_call), but for any demo agent. No call leaves the machine."""
	_demo_only()
	from sellos.telephony import webhook
	from sellos.telephony.base import CallEvent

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
	return {"call_log": log, "step": step}


def phone(seed):
	"""A valid fake Indian mobile number for a seed (sellos.tests.phones), so no story writes one by hand."""
	_demo_only()
	from sellos.tests import phones

	return {"phone": phones.in_mobile(int(seed))}


def give_agent_mobile(agent, seed=7101):
	"""Make sure an agent has the Indian mobile number click to call rings first (SOS-P2-07). The demo seed
	leaves the agents without one; a Company Admin adds it on the Users screen, and this saves the same
	normalised number on the user, only when the agent has none. Safe to repeat."""
	_demo_only()
	from sellos.access import users
	from sellos.tests import phones

	if frappe.db.get_value("User", agent, "mobile_no"):
		return {"agent": agent, "added": False}
	frappe.db.set_value("User", agent, "mobile_no", users.normalize_mobile(phones.in_mobile(int(seed))))
	frappe.db.commit()  # nosemgrep
	return {"agent": agent, "added": True}


def company_buyer_phone():
	"""The phone number of a buyer the company already has, so a partner can try to register that buyer
	(SOS-P7-02). It is read for the walkthrough's own use and is typed into a box on screen, as a partner
	who knows the buyer would."""
	_demo_only()
	row = frappe.db.sql(
		"select phone from `tabClient` where ifnull(phone, '') != '' order by creation limit 1", as_dict=True
	)
	return {"phone": row[0]["phone"]}


def release_seat(email):
	"""Give a person the story invited back their seat on the company's plan, by turning the user off, so
	repeated runs never fill the plan (the demo plan allows 25 users). The user and the firm stay in the
	demo's records. Only a user that has no role but Channel Partner (and Guest-like defaults) is touched."""
	_demo_only()
	roles = set(frappe.get_all("Has Role", filters={"parent": email}, pluck="role"))
	if "SellOS Channel Partner" not in roles or roles & {
		"SellOS Company Admin",
		"SellOS Agent",
		"System Manager",
	}:
		raise ValueError(f"{email} is not a partner login made by a walkthrough.")
	frappe.db.set_value("User", email, "enabled", 0)
	frappe.db.commit()  # nosemgrep
	return {"email": email, "enabled": 0}
