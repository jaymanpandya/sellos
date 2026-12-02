#!/usr/bin/env python3
"""Writes sellos/whats_new.json: every Complete task of TASKS.md with its date and where it can be seen
(SOS-LOOP). The What's new page of the Company Admin reads it.

  whats_new.py <app folder>

* The date is the date of the task's last commit (a subject that starts with "<task id>:", other than the
  status commits "mark In Progress" and "tests failed").
* The screen is found from the frontend files that commit changed: a routed page in frontend/src
  (frontend/src/router.js gives its path), named by its sidebar label in frontend/src/personas.js, or by the
  route title. A task that changed no routed page is "backend only", with one plain sentence.
* The file is built, never written by hand, and is not committed (.gitignore). scripts/refresh-demo.sh runs this.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

SKIP_SUBJECT = re.compile(r"mark In Progress|tests failed|salvage before revert|repair of the red CI", re.I)


def git(app, *args):
	return subprocess.run(["git", "-C", str(app), *args], capture_output=True, text=True, check=False).stdout


def complete_tasks(text):
	tasks = []
	for block in re.split(r"\n(?=### SOS-)", text):
		head = re.match(r"### (SOS-[A-Za-z0-9-]+): (.*)", block)
		status = re.search(r"\*\*Status:\*\*\s*(.*)", block)
		if head and status and status.group(1).strip() == "Complete":
			tasks.append((head.group(1), head.group(2).strip()))
	return tasks


def routes(app):
	"""{component file under frontend/src: [(path, title)]} from router.js."""
	source = (Path(app) / "frontend/src/router.js").read_text(encoding="utf-8")
	files = dict(re.findall(r"const (\w+)\s*=\s*\(\)\s*=>\s*import\(\s*[\"']\./([^\"']+)[\"']", source))
	found = {}
	# a route's text runs from its `path:` to the next one (its meta holds braces of its own)
	for block in re.split(r"(?=\bpath:\s*[\"'])", source)[1:]:
		path = re.match(r"path:\s*[\"']([^\"']+)[\"']", block)
		component = re.search(r"component:\s*(\w+)", block)
		title = re.search(r"title:\s*[\"']([^\"']+)[\"']", block)
		if path and component and component.group(1) in files:
			file = "frontend/src/" + files[component.group(1)]
			found.setdefault(file, []).append((path.group(1), title.group(1) if title else ""))
	return found


def nav_labels(app):
	source = (Path(app) / "frontend/src/personas.js").read_text(encoding="utf-8")
	return {
		to: label
		for label, to in re.findall(r"label:\s*[\"']([^\"']+)[\"'],\s*to:\s*[\"']([^\"']+)[\"']", source)
	}


def task_commits(app, task_id):
	lines = git(app, "log", "--format=%H%x09%cs%x09%s", f"--grep=^{task_id}:").splitlines()
	return [
		(h, d)
		for h, d, s in (line.split("\t", 2) for line in lines if line.count("\t") >= 2)
		if s.startswith(f"{task_id}:") and not SKIP_SUBJECT.search(s)
	]


def build(app):
	app = Path(app)
	by_file, labels = routes(app), nav_labels(app)
	entries = []
	for task_id, title in complete_tasks((app / "TASKS.md").read_text(encoding="utf-8")):
		commits = task_commits(app, task_id)
		touched = set()
		for sha, _ in commits:
			touched |= set(git(app, "show", "--name-only", "--format=", sha).split())
		screens = []
		for file in sorted(touched):
			for path, route_title in by_file.get(file, []):
				if ":" in path and screens:
					continue
				name = labels.get(path) or route_title or path
				if all(s["path"] != path for s in screens):
					screens.append({"label": name, "path": path})
		# a route with a parameter cannot be opened from a list, so it is kept only when it is the only one
		plain = [s for s in screens if ":" not in s["path"]]
		screens = (plain or screens)[:3]
		entries.append(
			{
				"task": task_id,
				"title": title,
				"date": commits[0][1] if commits else "",
				"screens": screens,
				"backend_only": not screens,
				"note": (
					""
					if screens
					else "Backend only: it works behind the screens, so there is nothing new to open. "
					+ title.rstrip(".")
					+ "."
				),
			}
		)
	entries.sort(key=lambda e: (e["date"], e["task"]), reverse=True)
	return entries


def main(argv):
	if len(argv) != 1:
		print(__doc__, file=sys.stderr)
		return 2
	app = Path(argv[0])
	entries = build(app)
	(app / "sellos/whats_new.json").write_text(json.dumps(entries, indent=1) + "\n", encoding="utf-8")
	print(
		f"whats_new: {len(entries)} Complete tasks, {sum(1 for e in entries if e['backend_only'])} backend only"
	)
	return 0


if __name__ == "__main__":
	sys.exit(main(sys.argv[1:]))
