"""The endpoint for the company's own group listener (SellOS prompt 6). One message a request, as JSON:

  {"group": "...", "message_id": "...", "sender_number": "...", "sender_name": "...",
   "sent_at": "2026-12-23T10:15:00+05:30", "text": "...", "event": "message" | "joined" | "left"}

Sending the same message id again changes nothing. SellOS never logs in to WhatsApp itself.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import get_system_timezone, now_datetime

from sellos.access.intake_keys import WHATSAPP_INTAKE
from sellos.access.keyed_intake import BadRequest, keyed_intake
from sellos.whatsapp.groups import importer, jobs, partners
from sellos.whatsapp.groups.parser import JOINED, LEFT, MESSAGE

LIMITS = {"group": 140, "message_id": 200, "sender_number": 40, "sender_name": 140, "text": 8000, "event": 10}


def _when(value) -> datetime:
	if value in (None, ""):
		return now_datetime()
	try:
		if isinstance(value, (int, float)) and not isinstance(value, bool):
			when = datetime.fromtimestamp(value, ZoneInfo("UTC"))
		else:
			when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
	except (ValueError, OverflowError, OSError) as error:
		raise BadRequest from error
	if when.tzinfo:
		when = when.astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None)
	return when


@keyed_intake(
	key_scope=WHATSAPP_INTAKE,
	max_body_bytes=32 * 1024,
	rate_limit_per_tenant=600,
	writes="WhatsApp group counts, WhatsApp Partner contacts, review queue candidates and requirement notes",
)
def receive(payload):
	if set(payload) - {*LIMITS, "sent_at"}:
		raise BadRequest
	values = {}
	for key, limit in LIMITS.items():
		value = payload.get(key)
		value = "" if value is None else value
		if not isinstance(value, str) or len(value) > limit:
			raise BadRequest
		values[key] = value.strip()
	event = values["event"] or MESSAGE
	sender = values["sender_number"] or values["sender_name"]
	if not values["group"] or not sender or event not in (MESSAGE, JOINED, LEFT):
		raise BadRequest
	group = importer.group_for(values["group"])
	if not group.enabled:
		return {"ok": True, "stored": False, "reason": "group is off"}
	number = values["sender_number"]
	if number and not number.startswith(("+", "0")) and len(number) > 10:
		number = f"+{number}"  # a listener gives the country code without the plus
	item = importer.Incoming(
		_when(payload.get("sent_at")),
		number or sender,
		values["text"] if event == MESSAGE else "",
		event,
		values["message_id"],
		values["sender_name"],
	)
	try:
		done = importer.store(group, [item])
	except frappe.UniqueValidationError:  # the same message arriving twice at once
		frappe.db.rollback()
		return {"ok": True, "stored": False}
	partners.refresh(done["phones"])
	if done["waiting"]:
		jobs.enqueue(done["waiting"])
	return {"ok": True, "stored": not done["duplicates"]}
