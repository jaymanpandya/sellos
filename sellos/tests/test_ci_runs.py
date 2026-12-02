"""SOS-LOOP (2 December 2026): what the CI runs of one commit say, decided by scripts/lib/ci_runs.py.

The loop stopped twice for a red CI that never was, because it took the exit code of `gh run watch` for
the verdict. Only a completed run of the exact commit whose conclusion is failure is red.
"""

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "lib" / "ci_runs.py"
_spec = importlib.util.spec_from_file_location("ci_runs", SCRIPT)
ci_runs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci_runs)

SHA = "97a3a9d" + "0" * 33
OLD = "f6882ca" + "0" * 33


def run(run_id, status, conclusion, sha=SHA, name="CI"):
	return {
		"databaseId": run_id,
		"status": status,
		"conclusion": conclusion,
		"headSha": sha,
		"workflowName": name,
	}


class TheVerdictComesFromStatusAndConclusion(unittest.TestCase):
	def verdict(self, runs, sha=SHA):
		return ci_runs.summarize(runs, sha)[0]

	def test_nothing_listed_is_none(self):
		self.assertEqual(self.verdict([]), "none")

	def test_a_run_of_another_commit_is_not_this_commits_run(self):
		self.assertEqual(self.verdict([run(1, "completed", "failure", sha=OLD)]), "none")

	def test_an_in_progress_run_with_no_conclusion_is_pending_not_red(self):
		for status in ("queued", "waiting", "in_progress", "requested", "pending"):
			self.assertEqual(self.verdict([run(1, status, "")]), "pending", status)
			self.assertEqual(self.verdict([run(1, status, None)]), "pending", status)

	def test_a_late_starting_job_keeps_the_run_pending(self):
		# CI run 46898859376: three jobs done after 8 to 33 minutes, "Runner minutes" starting at 28.
		self.assertEqual(
			self.verdict([run(1, "in_progress", None), run(2, "completed", "success", name="Linters")]),
			"pending",
		)

	def test_a_red_run_of_the_commit_is_red_once_every_run_is_completed(self):
		verdict, red, lines = ci_runs.summarize(
			[run(1, "completed", "failure"), run(2, "completed", "success", name="Linters")], SHA
		)
		self.assertEqual((verdict, red), ("red", ["1"]))
		self.assertIn("run 1 (CI): status=completed conclusion=failure", lines)
		self.assertIn("run 2 (Linters): status=completed conclusion=success", lines)

	def test_a_failure_does_not_count_while_another_run_is_still_going(self):
		self.assertEqual(
			self.verdict([run(1, "completed", "failure"), run(2, "in_progress", None, name="Linters")]),
			"pending",
		)

	def test_success_skipped_and_neutral_are_green(self):
		runs = [
			run(1, "completed", "success"),
			run(2, "completed", "skipped"),
			run(3, "completed", "neutral"),
		]
		self.assertEqual(self.verdict(runs), "green")

	def test_other_endings_are_unexpected_never_red(self):
		for conclusion in ("cancelled", "timed_out", "startup_failure", "action_required", "stale", ""):
			self.assertEqual(self.verdict([run(1, "completed", conclusion)]), "unexpected", conclusion)


class TheCommandPrintsTheVerdictThenTheIds(unittest.TestCase):
	def call(self, stdin):
		return subprocess.run(
			[sys.executable, "-I", str(SCRIPT), "summarize", SHA],
			input=stdin,
			capture_output=True,
			text=True,
			check=True,
		).stdout.splitlines()

	def test_red(self):
		out = self.call(json.dumps([run(7, "completed", "failure"), run(8, "completed", "failure")]))
		self.assertEqual(out[0], "red")
		self.assertEqual(out[1], "7 8")
		self.assertEqual(out[2], "run 7 (CI): status=completed conclusion=failure")

	def test_empty_output_from_gh_is_none(self):
		self.assertEqual(self.call("")[0], "none")

	def test_text_that_is_not_json_is_unreadable_not_red(self):
		self.assertEqual(self.call("HTTP 502: Bad Gateway")[0], "unreadable")
		self.assertEqual(self.call('{"message": "rate limited"}')[0], "unreadable")
