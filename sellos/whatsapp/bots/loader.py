"""Put the bot files in the flow engine (SOS-P6-16).

`install` is safe to run again: a flow whose Published version already has this graph is left alone, and a
changed file becomes a new version that is published, so the old one stays as Retired and can be rolled back
to. It never touches a flow a company made itself, and it never switches a kill switch.
"""

from pathlib import Path

import frappe

from sellos.whatsapp import settings
from sellos.whatsapp.flows import steps, versions

FOLDER = Path(__file__).parent / "flows"
FLOW, VERSION, TEMPLATE = "Flow", "Flow Version", "WhatsApp Template"


def fixture_files() -> list[Path]:
	return sorted(FOLDER.glob("*.json"))


def read(path) -> dict:
	"""One bot file: {"name", "description", "templates", "graph"}."""
	return frappe.parse_json(Path(path).read_text(encoding="utf-8"))


def read_all() -> list[dict]:
	return [read(path) for path in fixture_files()]


def problems() -> list[str]:
	"""Every problem in every file, named by file (empty when all are valid)."""
	out = []
	for path in fixture_files():
		out += [f"{path.name}: {p}" for p in steps.graph_problems(read(path)["graph"])]
	return out


def _same(a, b) -> bool:
	return frappe.parse_json(a) == frappe.parse_json(b)


def _flow_named(name) -> str | None:
	return frappe.db.get_value(FLOW, {"flow_name": name, "archived": 0})


def install(publish=True) -> list[dict]:
	"""Make every bot a Flow with a Published version, and register its templates (as Pending approval, an
	existing template is left as it is). Returns, for each bot, its flow, version and whether it changed."""
	done = []
	for bot in read_all():
		for template in bot.get("templates") or []:
			if not frappe.db.exists(TEMPLATE, template["name"]):
				settings.save_whatsapp_template(template["name"], template["body"], status="Pending")
		flow = _flow_named(bot["name"]) or versions.create_flow(bot["name"], bot["description"])["name"]
		published = frappe.db.get_value(FLOW, flow, "published_version")
		if published and _same(frappe.db.get_value(VERSION, published, "graph"), bot["graph"]):
			done.append({"name": bot["name"], "flow": flow, "version": published, "changed": False})
			continue
		version = versions.save_draft(flow, bot["graph"], note="SOS-P6-16")["name"]
		if publish:
			versions.publish(flow, version)
		done.append({"name": bot["name"], "flow": flow, "version": version, "changed": True})
	return done
