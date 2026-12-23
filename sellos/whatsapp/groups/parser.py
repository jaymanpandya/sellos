"""Reading a WhatsApp "Export chat" file (without media), Android and iPhone, into plain messages.

Nothing here touches the database or a network. An export writes a saved contact as a name, not a number, so a
sender is either a number or a name.
"""

import io
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePosixPath

MAX_TEXT_BYTES = 20 * 1024 * 1024
MESSAGE, JOINED, LEFT = "message", "joined", "left"

# Invisible direction and formatting marks an export puts around names and system lines.
_LRM = chr(0x200E)
_MARKS = dict.fromkeys([0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A), 0xFEFF])
_SPACES = {0x202F: " ", 0xA0: " "}
_DATE = r"(\d{1,2})[/.](\d{1,2})[/.](\d{2,4})"
_TIME = r"(\d{1,2})[:.](\d{2})(?:[:.](\d{2}))?\s*([AaPp]\.?\s?[Mm]\.?)?"
_ANDROID = re.compile(rf"^{_DATE},?\s+{_TIME}\s+[-\N{{EN DASH}}]\s+(.*)$")
_IPHONE = re.compile(rf"^\[{_DATE},?\s+{_TIME}\]\s*(.*)$")

_JOINED = re.compile(r"^(?P<who>.+?) joined(?: (?:using|via|from) .*(?:link|community))?\.?$", re.I)
_WAS_ADDED = re.compile(r"^(?P<who>.+?) (?:was|were) added\.?$", re.I)
_ADDED = re.compile(r"^(?:.+? )?added (?P<who>.+?)\.?$", re.I)
_REMOVED = re.compile(r"^(?:.+? )?removed (?P<who>.+?)\.?$", re.I)
_LEFT = re.compile(r"^(?P<who>.+?) (?:left|was removed)\.?$", re.I)
_OTHER_SYSTEM = re.compile(
	r"end-to-end encrypted|security code|changed (?:their|the) (?:phone )?number|changed to \+|"
	r"created (?:this )?group|changed the (?:subject|group)|changed this group|"
	r"pinned a message|now an admin|no longer an admin|disappearing messages|changed their phone number|"
	r"reset this group's invite link",
	re.I,
)
_EMPTY = re.compile(
	r"^(?:<media omitted>|<attached: .*>|(?:image|video|audio|sticker|gif|contact card) omitted|"
	r".{0,120}document omitted|this message was deleted\.?|you deleted this message\.?|null)$",
	re.I,
)
_CREATED = re.compile(
	r"created (?:this )?group [\"\N{LEFT DOUBLE QUOTATION MARK}](.+?)[\"\N{RIGHT DOUBLE QUOTATION MARK}]",
	re.I,
)


@dataclass
class Message:
	sent_on: datetime
	sender: str  # a number or a saved name, as written
	text: str  # "" for media, a deleted message and a join or leave
	event: str = MESSAGE


@dataclass
class Chat:
	messages: list
	system_lines: int = 0
	group_name: str = ""


def split_names(value: str) -> list[str]:
	"""The people in "A, B and C"."""
	return [p.strip() for p in re.split(r",|\s+and\s+|\s+&\s+", value or "") if p.strip()]


def _events(body: str) -> list[tuple[str, str]] | None:
	"""(event, who) pairs for a system line, [] for one that carries nothing, None when it is not one."""
	match = _JOINED.match(body)
	if match:
		return [(JOINED, match.group("who").strip())]
	if _OTHER_SYSTEM.search(body):
		return []
	match = _LEFT.match(body)
	if match:
		return [(LEFT, match.group("who").strip())]
	for pattern, event in ((_WAS_ADDED, JOINED), (_ADDED, JOINED), (_REMOVED, LEFT)):
		match = pattern.match(body)
		if match:
			return [(event, who) for who in split_names(match.group("who"))]
	return None


def _month_first(lines) -> bool:
	"""True when the file writes month/day (some date has a second part above 12 and no first part does)."""
	first = second = False
	for match in filter(None, (_ANDROID.match(x) or _IPHONE.match(x) for x in lines)):
		first = first or int(match.group(1)) > 12
		second = second or int(match.group(2)) > 12
	return second and not first


def _when(groups, month_first) -> datetime | None:
	a, b, year, hour, minute, second, half = groups
	day, month = (int(b), int(a)) if month_first else (int(a), int(b))
	year, hour = int(year), int(hour)
	if year < 100:
		year += 2000
	if half:
		hour = hour % 12 + (12 if half[0].lower() == "p" else 0)
	try:
		return datetime(year, month, day, hour, int(minute), int(second or 0))
	except ValueError:
		return None


def looks_like_number(value: str) -> bool:
	return bool(re.fullmatch(r"~?\s*\+?[\d\s\-().]{8,}", value.strip()))


def parse_chat(content: str) -> Chat:
	raw_lines = (content or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
	raw_lines = [line.translate(_SPACES) for line in raw_lines]
	clean = [line.translate(_MARKS) for line in raw_lines]
	month_first = _month_first(clean)
	chat = Chat(messages=[])
	current = None
	for raw, line in zip(raw_lines, clean, strict=True):
		match = _ANDROID.match(line) or _IPHONE.match(line)
		when = _when(match.groups()[:7], month_first) if match else None
		if not when:
			if current:  # a message over several lines
				current.text = f"{current.text}\n{line}"
			continue
		current = None
		rest = match.group(8).strip()
		head, sep, text = rest.partition(": ")
		events = None
		if not sep:
			events = _events(rest)
			if events is None:
				events = []  # a system line of a kind that carries nothing
		elif _LRM in raw.partition(": ")[2][:2]:
			# An iPhone system line carries a sender and a direction mark before its words.
			events = _events(text.strip())
		elif any(verb in head for verb in (" added ", " removed ", " changed ", " created ")):
			events = _events(rest)
		if events is not None:
			chat.system_lines += 1
			created = _CREATED.search(rest)
			if created:
				chat.group_name = created.group(1).strip()
			elif (
				sep and "end-to-end encrypted" in text and not chat.group_name and not looks_like_number(head)
			):
				chat.group_name = head.strip()
			chat.messages.extend(
				Message(when, who, "", event) for event, who in events if who.lower() != "you"
			)
			continue
		current = Message(when, head.strip(), text)
		chat.messages.append(current)
	for message in chat.messages:
		message.text = message.text.strip()
		if message.event == MESSAGE and _EMPTY.match(message.text):
			message.text = ""
	return chat


def group_name_from_file(filename: str) -> str:
	"""The group's name from "WhatsApp Chat with X.txt" or "WhatsApp Chat - X.zip", or "" for "_chat.txt"."""
	stem = PurePosixPath(str(filename).replace("\\", "/")).name
	stem = re.sub(r"\.(txt|zip)$", "", stem, flags=re.I)
	stem = re.sub(r"^WhatsApp Chat\s*(?:with|[-\N{EN DASH}])\s*", "", stem, flags=re.I)
	stem = re.sub(r"\s*\(\d+\)$", "", stem).strip()
	return "" if stem.lower() in ("_chat", "chat", "whatsapp chat") else stem


class BadExport(ValueError):
	pass


def read_export(filename: str, data: bytes) -> str:
	"""The chat text of a .txt export or of the .zip that holds one. Media in a zip is never opened."""
	name = str(filename).lower()
	if name.endswith(".zip"):
		try:
			with zipfile.ZipFile(io.BytesIO(data)) as archive:
				texts = [i for i in archive.infolist() if i.filename.lower().endswith(".txt")]
				if not texts:
					raise BadExport("no chat text in the zip")
				info = max(texts, key=lambda i: (i.filename.lower().endswith("_chat.txt"), i.file_size))
				with archive.open(info) as handle:
					data = handle.read(MAX_TEXT_BYTES + 1)
		except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as error:
			raise BadExport("the zip could not be read") from error
	elif not name.endswith(".txt"):
		raise BadExport("not a .txt or .zip file")
	if len(data) > MAX_TEXT_BYTES:
		raise BadExport("the chat text is too large")
	return data.decode("utf-8-sig", errors="replace")
