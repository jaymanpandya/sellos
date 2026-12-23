"""Storing what a chat export or the listener brought, once, and reading the property messages.

Privacy: of an ordinary chat message only its key and time are kept (so it is never counted twice) and the
sender's counts and dates. Text is stored only for a message that may be about property, until it is read.
"""

import json
from dataclasses import dataclass

import frappe
from frappe.utils import cint, now_datetime

from sellos.whatsapp.groups import extract, listings, numbers, partners
from sellos.whatsapp.groups.parser import JOINED, LEFT, MESSAGE, looks_like_number

GROUP, SENDER, POST, RUN = "WhatsApp Group", "WhatsApp Group Sender", "WhatsApp Post", "WhatsApp Import"
WAITING, COUNTED, READ = "Waiting for the AI model", "Counted", "Read"
CHUNK = 500


@dataclass
class Incoming:
	sent_on: object  # naive datetime in the site's time zone
	sender: str  # the number when known, else the saved name
	text: str = ""
	event: str = MESSAGE
	message_id: str = ""
	name: str = ""  # display name, when the source gives it beside the number


def group_for(source_name: str, label: str = ""):
	"""The group a file or a listener message belongs to, made On when it is new."""
	source_name = " ".join((source_name or "").split())[:140]
	label = " ".join((label or "").split())[:140] or source_name
	for filters in ({"source_name": source_name}, {"group_name": label}, {"group_name": source_name}):
		found = frappe.db.get_value(GROUP, filters, "name")
		if found:
			return frappe.get_doc(GROUP, found)
	return frappe.get_doc(
		{"doctype": GROUP, "group_name": label, "source_name": source_name, "enabled": 1}
	).insert(ignore_permissions=True)


def _keys(group: str, item: Incoming, who: str) -> tuple[str, str]:
	content = listings.key_of(
		group, who, item.sent_on.strftime("%Y-%m-%d %H:%M"), item.event, " ".join(item.text.split())
	)
	return content, listings.key_of(group, "id", item.message_id) if item.message_id else ""


def _existing(field: str, values: list) -> set:
	found = set()
	for start in range(0, len(values), CHUNK):
		found.update(
			frappe.get_all(POST, filters={field: ["in", values[start : start + CHUNK]]}, pluck=field)
		)
	return found


def store(group, items: list[Incoming]) -> dict:
	"""Count the new messages of a group. Returns {"messages", "no_number" (a set of names), "phones",
	"waiting" (post names), "duplicates"}."""
	rows = []
	for item in items:
		phone = numbers.normalise(item.sender)
		display = (item.name or ("" if phone or looks_like_number(item.sender) else item.sender)).strip()
		display = numbers.strip_from(display.lstrip("~")).strip()[:140]
		who = phone or " ".join(item.sender.lower().split())
		content, by_id = _keys(group.name, item, who)
		rows.append((item, phone, display, who, content, by_id))
	seen = _existing("name", [r[4] for r in rows])
	seen_ids = _existing("id_key", [r[5] for r in rows if r[5]])
	senders, posts, waiting, no_number = {}, [], [], set()
	messages = duplicates = 0
	now = now_datetime()
	for item, phone, display, who, content, by_id in rows:
		if content in seen or (by_id and by_id in seen_ids):
			duplicates += 1
			continue
		seen.add(content)
		if by_id:
			seen_ids.add(by_id)
		sender = listings.key_of(group.name, who)
		stats = senders.setdefault(
			sender, {"phone": phone, "name": display, "count": 0, "times": [], "joined": [], "left": []}
		)
		stats["name"] = stats["name"] or display
		if not phone and not looks_like_number(item.sender):
			no_number.add(who)
		state, text = COUNTED, ""
		if item.event == MESSAGE:
			messages += 1
			stats["count"] += 1
			stats["times"].append(item.sent_on)
			if item.text and extract.has_signal(item.text):
				state, text = WAITING, item.text[:20000]
				waiting.append(content)
		elif item.event == JOINED:
			stats["joined"].append(item.sent_on)
		elif item.event == LEFT:
			stats["left"].append(item.sent_on)
		posts.append(
			(
				content,
				group.name,
				by_id,
				sender,
				item.sent_on,
				state,
				0,
				text,
				"[]",
				now,
				now,
				frappe.session.user,
				frappe.session.user,
			)
		)
	if posts:
		frappe.db.bulk_insert(
			POST,
			[
				"name",
				"whatsapp_group",
				"id_key",
				"sender",
				"sent_on",
				"state",
				"rules_done",
				"text",
				"candidates",
				"creation",
				"modified",
				"owner",
				"modified_by",
			],
			posts,
			ignore_duplicates=True,
		)
	for name, stats in senders.items():
		_save_sender(group.name, name, stats)
	if posts:
		frappe.db.set_value(
			GROUP, group.name, {"last_import": now, "messages_read": cint(group.messages_read) + messages}
		)
		group.messages_read = cint(group.messages_read) + messages
	return {
		"messages": messages,
		"duplicates": duplicates,
		"no_number": no_number,
		"phones": {s["phone"] for s in senders.values() if s["phone"]},
		"waiting": waiting,
	}


def _save_sender(group: str, name: str, stats: dict):
	from sellos.crm.base import mask_phone

	exists = frappe.db.exists(SENDER, name)
	if exists:
		doc = frappe.get_doc(SENDER, name)
	else:
		doc = frappe.get_doc(
			{
				"doctype": SENDER,
				"whatsapp_group": group,
				"phone_key": stats["phone"],
				"phone_masked": mask_phone(stats["phone"]),
			}
		)
	doc.display_name = doc.display_name or stats["name"]
	doc.message_count = cint(doc.message_count) + stats["count"]
	get = frappe.utils.get_datetime
	times = stats["times"] + [get(v) for v in (doc.first_seen, doc.last_seen) if v]
	if times:
		doc.first_seen, doc.last_seen = min(times), max(times)
	for field, key in (("joined_on", "joined"), ("left_on", "left")):
		values = stats[key] + ([get(doc.get(field))] if doc.get(field) else [])
		if values:
			doc.set(field, max(values))
	if exists:
		doc.save(ignore_permissions=True)
	else:
		doc.insert(ignore_permissions=True, set_name=name)


# --- reading the waiting messages ------------------------------------------------------------------------


def _remember(sender: str, found: list):
	"""The places and kinds of property a sender has posted about."""
	row = frappe.db.get_value(SENDER, sender, ["localities", "property_types", "phone_key"], as_dict=True)
	if not row:
		return None
	for field, attribute in (("localities", "locality"), ("property_types", "property_type")):
		known = [v for v in (row[field] or "").split(", ") if v]
		known += [v for v in (getattr(x, attribute, None) for x in found) if v and v not in known]
		frappe.db.set_value(
			SENDER, sender, field, ", ".join(dict.fromkeys(known))[:500], update_modified=False
		)
	return row.phone_key


def _requirement(post, sender, group_name, index, requirement, markets):
	from sellos.scraper import parse

	words = listings.key_of(listings.text_key(post.text), index)
	poster = listings.key_of(sender.phone_key or (sender.display_name or "").lower())
	found = frappe.db.get_value("WhatsApp Requirement", {"poster_key": poster, "text_key": words})
	if found:
		frappe.db.set_value("WhatsApp Requirement", found, "posted_on", post.sent_on)
		return
	market = next((r for n, r in markets.items() if parse.same_place(n, requirement.locality)), None)
	frappe.get_doc(
		{
			"doctype": "WhatsApp Requirement",
			"whatsapp_group": post.whatsapp_group,
			"posted_on": post.sent_on,
			"poster_name": sender.display_name,
			"phone": sender.phone_key,
			"phone_masked": sender.phone_masked,
			"poster_key": poster,
			"text_key": words,
			"text": requirement.text,
			"locality": requirement.locality,
			"micro_market": market,
		}
	).insert(ignore_permissions=True)


def _apply(post, reading, markets, totals):
	sender = (
		frappe.db.get_value(SENDER, post.sender, ["display_name", "phone_key", "phone_masked"], as_dict=True)
		or frappe._dict()
	)
	group_name = frappe.db.get_value(GROUP, post.whatsapp_group, "group_name")
	made = json.loads(post.candidates or "[]")
	unused = list(made)
	for listing in reading.listings:
		match = next(
			(
				c
				for c in unused
				if frappe.db.get_value("Listing Candidate", c, "bhk") in (listing.bhk, 0, None)
			),
			None,
		)
		if match:
			unused.remove(match)
			listings.refine(match, listing, markets)
			continue
		name, repost = listings.add(
			listing,
			markets=markets,
			group_name=group_name,
			poster_name=sender.display_name or "",
			sender_phone=sender.phone_key or "",
			sent_on=frappe.utils.get_datetime(post.sent_on),
		)
		made.append(name)
		totals["listings_found"] += 1
		totals["merged_reposts"] += int(repost)
		if not repost:
			count = cint(frappe.db.get_value(GROUP, post.whatsapp_group, "listings_found"))
			frappe.db.set_value(GROUP, post.whatsapp_group, "listings_found", count + 1)
	for index, requirement in enumerate(reading.requirements):
		_requirement(post, sender, group_name, index, requirement, markets)
	phone = _remember(post.sender, reading.listings)
	post.candidates = json.dumps(made)
	return phone


def read_posts(names: list, run: str | None = None, commit: bool = False) -> dict:
	"""Read waiting messages with the AI model when a key is saved, else with the rules. A message the model has
	not read stays "Waiting for the AI model"."""
	totals = {"listings_found": 0, "merged_reposts": 0, "problem": ""}
	ready = extract.ai_ready()
	markets = extract.market_names()
	phones = set()
	for index, name in enumerate(names, 1):
		post = frappe.db.get_value(
			POST,
			name,
			["name", "whatsapp_group", "sender", "sent_on", "state", "rules_done", "text", "candidates"],
			as_dict=True,
			for_update=True,
		)
		if not post or post.state != WAITING or not post.text:
			continue
		reading, done = None, False
		if ready and not totals["problem"]:
			try:
				reading, done = extract.by_model(post.text, markets), True
			except extract.ai_model.ModelError as error:
				totals["problem"] = str(error)
		if reading is None and not post.rules_done:
			reading = extract.by_rules(post.text, markets)
		if reading is None:
			continue
		phones.add(_apply(post, reading, markets, totals))
		values = {"candidates": post.candidates, "rules_done": 1}
		if done:
			values.update(state=READ, text="")
		frappe.db.set_value(POST, name, values, update_modified=False)
		if commit and index % 20 == 0:
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- a long background read keeps its progress
	partners.refresh({p for p in phones if p})
	if run:
		row = frappe.db.get_value(RUN, run, ["listings_found", "merged_reposts"], as_dict=True)
		frappe.db.set_value(
			RUN,
			run,
			{
				"listings_found": cint(row.listings_found) + totals["listings_found"],
				"merged_reposts": cint(row.merged_reposts) + totals["merged_reposts"],
				"waiting": frappe.db.count(POST, {"state": WAITING}),
				"status": "Done",
				"note": totals["problem"],
			},
		)
	return totals
