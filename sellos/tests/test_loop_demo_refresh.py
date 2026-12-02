"""SOS-LOOP: the demo refresh after a push, the What's new list, and the spec rule for a changed module a
spec imports (the sidebar list in shell_navigation.cy.js reads frontend/src/personas.js)."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "scripts"
GIT_ENV = {
	**os.environ,
	"GIT_AUTHOR_NAME": "t",
	"GIT_AUTHOR_EMAIL": "t@example.com",
	"GIT_COMMITTER_NAME": "t",
	"GIT_COMMITTER_EMAIL": "t@example.com",
}

ROUTER = """const CampaignPage = () => import("./pages/CampaignPage.vue");
const routes = [
	{
		path: "/campaign-forms",
		name: "campaign-forms",
		component: CampaignPage,
		meta: { area: "company", title: "Campaign forms" },
	},
];
"""
PERSONAS = """export const NAV = [
	{ key: "campaign-forms", label: "Forms for campaigns", to: "/campaign-forms", area: "company" },
];
"""
TASKS = """# Tasks

### SOS-T-1: Campaign screen
- **Status:** Complete

### SOS-T-2: Quiet job
- **Status:** Complete

### SOS-T-3: Not done
- **Status:** Not Started
"""


class TheDemoRefreshAndWhatsNew(unittest.TestCase):
	def setUp(self):
		self.app = Path(tempfile.mkdtemp(prefix="sellos-whatsnew-"))
		self.addCleanup(subprocess.run, ["rm", "-rf", str(self.app)], check=False)
		self.write("TASKS.md", TASKS)
		self.write("frontend/src/router.js", ROUTER)
		self.write("frontend/src/personas.js", PERSONAS)
		self.git("init", "-q", "-b", "1.0")

	def write(self, rel, text):
		path = self.app / rel
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(text, encoding="utf-8")

	def git(self, *args):
		subprocess.run(["git", "-C", str(self.app), *args], check=True, capture_output=True, env=GIT_ENV)

	def commit(self, subject):
		self.git("add", "-A")
		self.git("commit", "-q", "--allow-empty", "-m", subject)

	def test_a_task_that_changed_a_routed_page_names_its_screen_and_the_rest_are_backend_only(self):
		self.write("frontend/src/pages/CampaignPage.vue", "<template></template>\n")
		self.commit("SOS-T-1: Campaign screen")
		self.write("sellos/thing.py", "x = 1\n")
		self.commit("SOS-T-2: Quiet job")
		subprocess.run(
			["python3", "-I", str(SCRIPTS / "lib" / "whats_new.py"), str(self.app)],
			check=True,
			capture_output=True,
		)
		tasks = {t["task"]: t for t in json.loads((self.app / "sellos/whats_new.json").read_text())}
		self.assertEqual(set(tasks), {"SOS-T-1", "SOS-T-2"})
		self.assertEqual(
			tasks["SOS-T-1"]["screens"], [{"label": "Forms for campaigns", "path": "/campaign-forms"}]
		)
		self.assertFalse(tasks["SOS-T-1"]["backend_only"])
		self.assertTrue(tasks["SOS-T-2"]["backend_only"])
		self.assertTrue(tasks["SOS-T-2"]["note"].startswith("Backend only"))
		self.assertRegex(tasks["SOS-T-1"]["date"], r"^\d{4}-\d\d-\d\d$")

	def test_a_spec_that_imports_a_changed_module_is_affected(self):
		self.write("frontend/src/personas.js", PERSONAS)
		self.write(
			"cypress/integration/frontend/shell.cy.js",
			'import { PERSONAS } from "../../../frontend/src/personas";\n',
		)
		self.write("cypress/integration/frontend/other.cy.js", 'cy.visit("/sellos");\n')
		self.commit("base")
		self.write("frontend/src/personas.js", PERSONAS + "// a new link\n")
		result = subprocess.run(
			[
				"python3",
				"-I",
				str(SCRIPTS / "lib" / "affected_specs.py"),
				str(self.app),
				"HEAD",
				"frontend/src/personas.js",
			],
			capture_output=True,
			text=True,
			check=True,
		)
		self.assertEqual(
			[line.split("\t")[0] for line in result.stdout.splitlines()], ["frontend/shell.cy.js"]
		)

	def test_the_loop_runs_the_refresh_after_a_push_and_a_failure_never_stops_it(self):
		loop = (SCRIPTS / "build-loop.sh").read_text()
		self.assertIn("refresh_demo_after_push", loop)
		self.assertLess(
			loop.index('refresh_demo_after_push "$TASK_ID"'),
			loop.index('ci_until_green "the commit for $TASK_ID"'),
		)
		function = loop[loop.index("refresh_demo_after_push() {") :].split("\n}\n")[0]
		self.assertIn("notify-telegram.sh", function)
		self.assertTrue(function.rstrip().endswith("return 0"))
		self.assertIn("sidebar link", loop)

	def test_the_refresh_script_does_every_step_and_only_touches_demo_sites(self):
		script = (SCRIPTS / "refresh-demo.sh").read_text()
		for step in ("migrate", "npm run build", "clear-cache", "kickstart", "bench_gate_acquire"):
			self.assertIn(step, script)
		self.assertIn("sellos_tenant_demo*.localhost", script)
		self.assertTrue(os.access(SCRIPTS / "refresh-demo.sh", os.X_OK))
