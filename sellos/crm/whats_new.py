"""What's new: every finished task with its date and the screen where it can be seen (SOS-LOOP).

The list is built from TASKS.md and the commit history by `scripts/lib/whats_new.py` into
`sellos/whats_new.json` (not committed; `scripts/refresh-demo.sh` makes it). Only a Company Admin reads it.
A task with no screen of its own says so in one plain sentence. Nothing here reads company data.
"""

import json
from pathlib import Path

import frappe

from sellos.access.registry import sellos_api
from sellos.access.roles import COMPANY_ADMIN


def _entries() -> list[dict]:
	path = Path(frappe.get_app_path("sellos")) / "whats_new.json"
	try:
		data = json.loads(path.read_text(encoding="utf-8"))
	except (FileNotFoundError, ValueError):
		return []
	return data if isinstance(data, list) else []


@sellos_api(COMPANY_ADMIN)
def list_whats_new():
	"""The finished tasks, newest first: id, title, date, the screens that show it (label and path) or the
	one sentence saying it is backend only."""
	return {"tasks": _entries()}
