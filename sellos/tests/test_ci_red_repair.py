"""SOS-SETUP-38: a red CI on a head the loop pushed is repaired, and status commits are not pushed alone.

The real scripts/build-loop.sh runs in the throwaway bench of test_loop_environment_failures.py, with a
fake gate, a fake claude, a fake notifier and a fake gh that plays one CI result per wait from
ci_plan: green, red (a failing test and a spec's console error, as CI run 43954312044 showed) or env
(the runner was lost, no test failed).

* Red, then green after the first repair: the agent is given the failing tests and their messages, the
  repair passes the gate, is committed and pushed, CI goes green and the loop carries on.
* Red, and red again after each of two repairs: the loop stops as ci-red with the failures in its notice.
* A fault outside the code: the failed jobs are rerun once, no agent runs, and the loop stops as
  environment when the rerun is red too.
* A commit that changes only TASKS.md or docs/STOPS.md is not pushed at the start; it goes up with the
  next completion push, and a Blocked task's status commit stays local.
Every step sends a Telegram message.
"""

import shutil

from sellos.tests import test_loop_environment_failures as loop_env

TASK = loop_env.TASK
FAKE_GH = """#!/usr/bin/env bash
F="$FAKE_DIR"
case "$1 $2" in
  "run list")
    # SOS-LOOP (2 December 2026): the loop reads the run list for the exact commit. The first read of a
    # commit takes the next result from ci_plan (green, red, env, flake, crash or cancelled). While
    # $F/in_progress is above 0 each read counts it down and answers in_progress with no conclusion.
    # $F/gh_fail counts down reads that fail like a gh error, $F/gh_always_fails fails every read,
    # and $F/stale_only lists only the run of an older commit.
    sha=""; while [ $# -gt 0 ]; do [ "$1" = --commit ] && sha="$2"; shift; done
    echo "run list $sha" >>"$F/list_calls"
    if [ -f "$F/gh_always_fails" ]; then echo "error connecting to api.github.com" >&2; exit 1; fi
    f="$(cat "$F/gh_fail" 2>/dev/null || echo 0)"
    if [ "$f" -gt 0 ]; then echo $((f - 1)) >"$F/gh_fail"; echo "HTTP 502: Bad Gateway" >&2; exit 1; fi
    if [ -f "$F/stale_only" ]; then
      printf '[{"databaseId":99,"status":"completed","conclusion":"failure","headSha":"0000000000000000000000000000000000000000","workflowName":"CI"}]\\n'; exit 0
    fi
    if [ ! -f "$F/run_$sha" ]; then
      echo "$sha" >>"$F/ci_heads"
      o="$(head -n 1 "$F/ci_plan")"; tail -n +2 "$F/ci_plan" >"$F/ci_plan.rest"; mv "$F/ci_plan.rest" "$F/ci_plan"
      echo "${o:-green}" >"$F/run_$sha"; echo "${o:-green}" >"$F/ci_last"
    fi
    echo "$sha" >"$F/last_sha"
    o="$(cat "$F/run_$sha")"
    n="$(cat "$F/in_progress" 2>/dev/null || echo 0)"
    if [ "$n" -gt 0 ]; then
      echo $((n - 1)) >"$F/in_progress"; st=in_progress; conc=""
    else
      st=completed
      case "$o" in green) conc=success ;; cancelled) conc=cancelled ;; *) conc=failure ;; esac
    fi
    printf '[{"databaseId":101,"status":"%s","conclusion":"%s","headSha":"%s","workflowName":"CI"},{"databaseId":102,"status":"completed","conclusion":"success","headSha":"%s","workflowName":"Linters"}]\\n' "$st" "$conc" "$sha" "$sha" ;;
  "run watch")
    # The loop must never decide from this: it always fails, as it did on 2 December 2026 on a green run.
    echo "$*" >>"$F/watch_calls"; exit 1 ;;
  "run view")
    # SOS-SETUP-43: while "$F/in_progress" holds a number above 0, the run is not complete: each status
    # poll counts it down, a log read says what GitHub says then and prints no log.
    n="$(cat "$F/in_progress" 2>/dev/null || echo 0)"
    case "$*" in
      *--json*) if [ "$n" -gt 0 ]; then echo $((n - 1)) >"$F/in_progress"; echo in_progress; else echo completed; fi ;;
      *) echo "$*" >>"$F/log_reads"
         if [ "$n" -gt 0 ]; then echo "run $3 is still in progress; logs will be available when it is complete"; exit 0; fi
         case "$(cat "$F/ci_last")" in env) cat "$F/env.log" ;; crash) cat "$F/crash.log" ;; flake) cat "$F/flake.log" ;; *) cat "$F/red.log" ;; esac ;;
    esac ;;
  "run rerun")
    echo "$*" >>"$F/gh_reruns"
    [ -f "$F/rerun_fails" ] && { echo "HTTP 403: Resource not accessible" >&2; exit 1; }
    # A rerun takes the next result from ci_plan for the same commit.
    sha="$(cat "$F/last_sha")"
    o="$(head -n 1 "$F/ci_plan")"; tail -n +2 "$F/ci_plan" >"$F/ci_plan.rest"; mv "$F/ci_plan.rest" "$F/ci_plan"
    echo "${o:-green}" >"$F/run_$sha"; echo "${o:-green}" >"$F/ci_last" ;;
  *) exit 0 ;;
esac
"""
# The prompt is the argument after -p. Each call is kept, so a test can read what the agent was told.
FAKE_CLAUDE = """#!/usr/bin/env bash
echo call >>"$FAKE_DIR/claude_calls"
n="$(wc -l <"$FAKE_DIR/claude_calls" | tr -d ' ')"
printf '%s' "$2" >"$FAKE_DIR/prompt-$n"
echo "work $n" >>sellos/work.py
echo "IMPLEMENTATION_READY: did the work $n"
"""
RED_LOG = (
	"Server\tRun Tests\t2026-11-16T21:00:31.1539521Z  FAIL  test_the_buyer_pipeline_supersedes_the_wizard_stages"
	" (sellos.tests.test_tasks_selection.RealTasksFile.test_the_buyer_pipeline_supersedes_the_wizard_stages)\n"
	"Server\tRun Tests\t2026-11-16T21:00:31.1546484Z AssertionError: 'In Progress' != 'Not Started'\n"
	"Server\tRun Tests\t2026-11-16T21:00:31.1548124Z FAILED (failures=1, skipped=21)\n"
	'UI\tRun the Cypress suite\t2026-11-16T20:58:14.5982764Z     1) "after each" hook for "keeps partners out"\n'
	"UI\tRun the Cypress suite\t2026-11-16T20:58:14.6578721Z       -[ 'list_lead_sources failed Failed to fetch' ]\n"
	"UI\tRun the Cypress suite\t2026-11-16T21:00:28.0000000Z ##[error]Process completed with exit code 1.\n"
)
ENV_LOG = (
	"UI\tRun the Cypress suite\t2026-11-16T20:58:14.0000000Z ##[error]The runner has received a shutdown"
	" signal. This can happen when the runner service is stopped, or a manually started runner is canceled.\n"
)


# CI runs 44557395802, 44561474025, 44566130220: a spec failed once and passed on its rerun (its numbered
# failure is still in the log), and the counter then failed the job. No test failed on its own.
FLAKE_LOG = (
	"UI\tRun the Cypress suite\t2026-11-19T16:30:00.0000000Z     1) SellOS Agent sees only navigation inside its own areas\n"
	"UI\tRun the Cypress suite\t2026-11-19T16:33:00.0000000Z FLAKY (passed on rerun): frontend/lead_detail.cy.js\n"
	"UI\tRun the Cypress suite\t2026-11-19T16:36:00.0000000Z --- FLAKY too often, fix these specs:"
	" frontend/lead_detail.cy.js frontend/pages.cy.js ---\n"
	"UI\tRun the Cypress suite\t2026-11-19T16:36:01.0000000Z ##[error]Process completed with exit code 1.\n"
)


# CI run 45961832978: Cypress crashed at its second spec. No test failed, and the log's only error line
# was the crash. The repair agent has to be told the step and that line.
CRASH_LOG = (
	"UI\tRun the Cypress suite\t2026-11-27T12:29:55.0000000Z   Running:  crm/business_reports.cy.js (2 of 75)\n"
	"UI\tRun the Cypress suite\t2026-11-27T12:29:55.1000000Z \x1b[31m* is not a valid URL\x1b[39m\n"
	"UI\tRun the Cypress suite\t2026-11-27T12:29:55.1383767Z ^[[31mError: * is not a valid URL^[[39m\n"
	"UI\tRun the Cypress suite\t2026-11-27T12:29:55.1402535Z ^[[31m    at <embedded>:562:567204^[[39m\n"
	"UI\tRun the Cypress suite\t2026-11-27T12:29:55.2701929Z UI tests failed\n"
	"UI\tRun the Cypress suite\t2026-11-27T12:29:55.3000000Z ##[error]Process completed with exit code 1.\n"
)


class CiSandbox(loop_env.LoopSandbox):
	def setUp(self):
		super().setUp()
		shutil.copy2(
			loop_env.SCRIPTS / "lib" / "ci_failures.py", self.repo / "scripts" / "lib" / "ci_failures.py"
		)
		self.write(self.bin / "gh", FAKE_GH, 0o755)
		self.write(self.bin / "claude", FAKE_CLAUDE, 0o755)
		self.write(self.fake / "red.log", RED_LOG)
		self.write(self.fake / "env.log", ENV_LOG)
		self.write(self.fake / "flake.log", FLAKE_LOG)
		self.write(self.fake / "crash.log", CRASH_LOG)
		self.origin = self.root / "origin.git"
		self.serve(302)

	def run_ci(self, codes, plan):
		self.write(self.fake / "ci_plan", "".join(f"{p}\n" for p in plan))
		env = {
			"ORIGIN": str(self.origin),
			"SELLOS_CI_FIRST_WAIT": "0",
			"SELLOS_CI_LOG_POLL": "0.2",
			"SELLOS_CI_LOG_WAIT": "2",
			"SELLOS_CI_WAIT": "2",
		}
		return self.run_loop(codes, max_runs=1, extra_env=env)

	def notices(self):
		return [n.strip() for n in self.read("notifications").split("----") if n.strip()]

	def origin_log(self):
		return self.git("log", "--format=%s", "origin/1.0").splitlines()

	def ledger(self):
		path = self.repo / "docs" / "STOPS.md"
		return path.read_text(encoding="utf-8") if path.exists() else ""


class ARedCiIsRepaired(CiSandbox):
	def test_red_then_green_after_one_repair_carries_on(self):
		code = self.run_ci([0, 0], ["red", "green"])
		self.assertEqual(code, 0, self.out)
		self.assertEqual(self.status(), "Complete", self.out)
		self.assertEqual(self.calls("claude_calls"), 2, "the task's agent, then one repair")
		prompt = self.read("prompt-2")
		self.assertIn("CI repair attempt 1 of 2", prompt)
		self.assertIn("FAIL  test_the_buyer_pipeline_supersedes_the_wizard_stages", prompt)
		self.assertIn("AssertionError: 'In Progress' != 'Not Started'", prompt)
		self.assertIn('1) "after each" hook for "keeps partners out"', prompt)
		self.assertIn("-[ 'list_lead_sources failed Failed to fetch' ]", prompt)
		self.assertIn("never raise a limit", prompt)
		self.assertEqual(self.calls("gate_calls"), 2, "the task's gate, then the repair's")
		self.assertTrue(
			self.origin_log()[0].startswith("SOS-LOOP: repair of the red CI on "), self.origin_log()
		)
		self.assertEqual(self.git("rev-parse", "HEAD"), self.git("rev-parse", "origin/1.0"))
		notices = "\n".join(self.notices())
		self.assertIn("Repair attempt 1 of 2. Failing:", notices)
		self.assertIn("passed the gate and is pushed as", notices)
		self.assertIn("after repair attempt 1. Going on.", notices)
		self.assertNotIn("| ci-red |", self.ledger())
		self.assertIn("Stop recorded in docs/STOPS.md: no-work", self.out)

	def test_a_log_with_no_failing_test_names_the_step_and_the_first_error_line(self):
		code = self.run_ci([0, 0], ["crash", "green"])
		self.assertEqual(code, 0, self.out)
		prompt = self.read("prompt-2")
		self.assertIn("no failing test could be read from the log", prompt)
		self.assertIn("the failed step: Run the Cypress suite", prompt)
		self.assertIn("the first error line: * is not a valid URL", prompt)

	def test_red_after_two_repairs_stops_with_the_failures(self):
		code = self.run_ci([0, 0, 0], ["red", "red", "red"])
		self.assertEqual(code, 0, self.out)
		self.assertEqual(self.calls("claude_calls"), 3, "the task's agent, then two repairs")
		self.assertIn("CI repair attempt 2 of 2", self.read("prompt-3"))
		self.assertEqual(self.calls("ci_heads"), 3, "CI was awaited on the task and on each repair")
		repairs = [s for s in self.origin_log() if s.startswith("SOS-LOOP: repair of the red CI")]
		self.assertEqual(len(repairs), 2, self.origin_log())
		last = self.notices()[-1]
		self.assertIn("CI is still red on the commit for SOS-X-1", last)
		self.assertIn("after 2 repair attempt(s). Stopping, nothing new started.", last)
		self.assertIn("AssertionError: 'In Progress' != 'Not Started'", last)
		self.assertRegex(
			self.ledger(), r"\| SOS-X-1 \| ci-red \| CI still red on [0-9a-f]+ .*after 2 repair attempt"
		)
		self.assertIn("Stop recorded in docs/STOPS.md: ci-red, SOS-X-1", self.out)

	def test_a_fault_outside_the_code_is_rerun_once_then_stops(self):
		code = self.run_ci([0], ["env", "env"])
		self.assertEqual(code, 0, self.out)
		self.assertEqual(self.calls("claude_calls"), 1, "no repair agent runs for the environment")
		self.assertEqual(self.calls("gate_calls"), 1)
		self.assertEqual(self.read("gh_reruns").splitlines(), ["run rerun 101 --failed"])
		notices = "\n".join(self.notices())
		self.assertIn(
			"the cause is outside the code: ##[error]The runner has received a shutdown signal", notices
		)
		self.assertIn("Rerunning the failed jobs once.", notices)
		self.assertIn("still red on the commit for SOS-X-1", self.notices()[-1])
		self.assertIn("after one rerun", self.notices()[-1])
		self.assertRegex(
			self.ledger(), r"\| SOS-X-1 \| environment \| CI red on [0-9a-f]+ .*still red after one rerun"
		)


class TheFlakeCounterAloneIsNotRepaired(CiSandbox):
	def test_green_after_one_rerun_spends_no_repair(self):
		code = self.run_ci([0], ["flake", "green"])
		self.assertEqual(code, 0, self.out)
		self.assertEqual(self.calls("claude_calls"), 1, "no repair agent ran for the flake counter")
		self.assertEqual(self.read("gh_reruns").splitlines(), ["run rerun 101 --failed"])
		self.assertIn("after one rerun of the failed jobs. Going on.", "\n".join(self.notices()))
		self.assertNotIn("Repair attempt", "\n".join(self.notices()))

	def test_still_red_on_the_counter_is_recorded_and_the_loop_goes_on(self):
		code = self.run_ci([0], ["flake", "flake"])
		self.assertEqual(code, 0, self.out)
		self.assertEqual(self.calls("claude_calls"), 1, "no repair agent ran for the flake counter")
		self.assertEqual(self.read("gh_reruns").splitlines(), ["run rerun 101 --failed"], "rerun once")
		flaky = (self.repo / "docs" / "FLAKY.md").read_text(encoding="utf-8")
		self.assertIn("frontend/lead_detail.cy.js frontend/pages.cy.js", flaky)
		self.assertNotIn("| ci-red |", self.ledger())
		self.assertEqual(self.status(), "Complete", self.out)
		self.assertIn("Going on without a repair.", "\n".join(self.notices()))

	def test_a_spec_that_failed_its_rerun_is_still_a_code_failure(self):
		self.write(
			self.fake / "flake.log",
			FLAKE_LOG
			+ "UI\tRun the Cypress suite\t2026-11-19T16:36:02Z FAILED AGAIN: frontend/pages.cy.js\n",
		)
		code = self.run_ci([0, 0, 0], ["flake", "flake", "flake"])
		self.assertEqual(code, 0, self.out)
		self.assertEqual(self.calls("claude_calls"), 3, "the task's agent, then two repairs")


class ARunStillInProgressIsWaitedFor(CiSandbox):
	"""SOS-SETUP-43: run 44391986098 was read while in progress, GitHub gave no log, and both repairs
	changed nothing."""

	def test_the_log_is_read_only_once_the_run_is_complete(self):
		self.write(self.fake / "in_progress", "3\n")
		code = self.run_ci([0, 0], ["red", "green"])
		self.assertEqual(code, 0, self.out)
		self.assertEqual(self.read("in_progress").strip(), "0", "every poll was answered in_progress")
		reads = self.read("log_reads").splitlines()
		self.assertEqual(len(reads), 1, "the log was read once, after the run completed")
		self.assertEqual(self.calls("claude_calls"), 2, "the task's agent, then one repair")
		self.assertIn("AssertionError: 'In Progress' != 'Not Started'", self.read("prompt-2"))
		self.assertNotIn("still in progress", self.read("prompt-2"))

	def test_a_run_that_never_completes_is_not_a_repair_attempt_and_not_red(self):
		# SOS-LOOP (2 December 2026): a run that is still going is not red, so it is neither rerun
		# nor repaired. After the wait the loop stops, and says what it read.
		self.write(self.fake / "in_progress", "1000\n")
		code = self.run_ci([0], ["red", "green"])
		self.assertEqual(code, 0, self.out)
		self.assertEqual(self.calls("claude_calls"), 1, "no repair agent ran on a run that never completed")
		self.assertFalse((self.fake / "gh_reruns").exists(), "an unfinished run was rerun")
		self.assertNotIn("Repair attempt", "\n".join(self.notices()))
		self.assertIn("Could not read CI", self.notices()[-1])
		self.assertIn("run 101 (CI): status=in_progress conclusion=(none)", self.notices()[-1])


class TheWatcherDecidesFromTheRunsOfTheExactCommit(CiSandbox):
	"""SOS-LOOP (2 December 2026): two stops for a red CI that never was (runs 46898859376 and
	46898859495 on 97a3a9d, 46844952335 on f6882ca). The fake `gh run watch` always exits 1, as the real
	one did, and every run in these tests ends the way GitHub says it did."""

	def stopped_unreadable(self, *needles):
		self.assertEqual(self.calls("claude_calls"), 1, "no repair agent ran")
		self.assertFalse((self.fake / "gh_reruns").exists(), "CI that could not be read was rerun")
		self.assertNotIn("Repair attempt", "\n".join(self.notices()))
		self.assertNotIn("| ci-red |", self.ledger())
		self.assertRegex(self.ledger(), r"\| SOS-X-1 \| environment \| could not read CI on [0-9a-f]+ ")
		last = self.notices()[-1]
		self.assertIn("Could not read CI", last)
		self.assertIn("This is not a red CI", last)
		for needle in needles:
			self.assertIn(needle, last)

	def test_a_watch_that_exits_non_zero_on_a_green_run_is_not_red(self):
		code = self.run_ci([0], ["green"])
		self.assertEqual(code, 0, self.out)
		self.assertEqual(self.status(), "Complete", self.out)
		self.assertEqual(self.calls("claude_calls"), 1)
		self.assertFalse((self.fake / "watch_calls").exists(), "the loop still calls gh run watch")
		self.assertNotIn("is red", self.out)

	def test_a_run_in_progress_with_no_conclusion_is_waited_for(self):
		self.write(self.fake / "in_progress", "4\n")
		code = self.run_ci([0], ["green"])
		self.assertEqual(code, 0, self.out)
		self.assertEqual(self.status(), "Complete", self.out)
		self.assertEqual(self.calls("claude_calls"), 1, "no repair for a run that was only in progress")
		self.assertFalse((self.fake / "gh_reruns").exists())
		self.assertGreaterEqual(self.calls("list_calls"), 5, "the run list was read until it completed")

	def test_a_gh_error_is_retried_and_the_run_is_then_read(self):
		self.write(self.fake / "gh_fail", "3\n")
		code = self.run_ci([0], ["green"])
		self.assertEqual(code, 0, self.out)
		self.assertEqual(self.status(), "Complete", self.out)
		self.assertEqual(self.calls("claude_calls"), 1)
		self.assertFalse((self.fake / "gh_reruns").exists())

	def test_a_gh_that_keeps_failing_is_could_not_read_ci_never_red(self):
		self.write(self.fake / "gh_always_fails", "1\n")
		code = self.run_ci([0], ["green"])
		self.assertEqual(code, 0, self.out)
		self.stopped_unreadable("gh failed, or answered with something unreadable, 8 times in a row")
		self.assertIn("error connecting to api.github.com", self.notices()[-1])
		self.assertEqual(self.calls("list_calls"), 8, "retried the configured number of times")

	def test_a_run_of_an_older_commit_is_not_this_commits_run(self):
		# The previous commit's run is red and listed; this commit has none yet. It is not read as red.
		self.write(self.fake / "stale_only", "1\n")
		code = self.run_ci([0], ["green"])
		self.assertEqual(code, 0, self.out)
		self.stopped_unreadable("no run exists for that exact commit")

	def test_a_cancelled_run_is_reported_with_its_conclusion_and_is_not_red(self):
		code = self.run_ci([0], ["cancelled"])
		self.assertEqual(code, 0, self.out)
		self.stopped_unreadable("run 101 (CI): status=completed conclusion=cancelled")

	def test_a_rerun_that_gh_refuses_is_could_not_read_ci_not_red(self):
		self.write(self.fake / "rerun_fails", "1\n")
		code = self.run_ci([0], ["env", "green"])
		self.assertEqual(code, 0, self.out)
		self.assertEqual(self.calls("claude_calls"), 1)
		self.assertRegex(self.ledger(), r"\| SOS-X-1 \| environment \| could not read CI on [0-9a-f]+ ")
		last = self.notices()[-1]
		self.assertIn("gh could not rerun CI run 101", last)
		self.assertIn("run 101 (CI): status=completed conclusion=failure", last)

	def test_a_real_red_stop_states_the_status_and_conclusion_it_read(self):
		code = self.run_ci([0, 0, 0], ["red", "red", "red"])
		self.assertEqual(code, 0, self.out)
		self.assertIn("CI read: run 101 (CI): status=completed conclusion=failure", self.notices()[-1])
		self.assertIn("run 102 (Linters): status=completed conclusion=success", self.notices()[-1])


class StatusCommitsAreNotPushedAlone(CiSandbox):
	def mark_in_progress_locally(self):
		self.write(self.repo / "TASKS.md", loop_env.TASKS_MD.replace("Not Started", "In Progress"))
		self.git("add", "TASKS.md")
		self.git("commit", "-q", "-m", f"{TASK}: mark In Progress")

	def test_a_status_commit_waits_for_the_completion_push(self):
		self.mark_in_progress_locally()
		code = self.run_ci([0], ["green"])
		self.assertEqual(code, 0, self.out)
		self.assertIn("Not pushing them alone", self.out)
		self.assertEqual(self.calls("ci_heads"), 1, "CI was awaited once, on the completion push only")
		self.assertEqual(self.read("ci_heads").strip(), self.git("rev-parse", "HEAD"))
		self.assertEqual(self.origin_log()[:2], [f"{TASK}: a task", f"{TASK}: mark In Progress"])

	def test_a_blocked_tasks_status_commit_stays_local(self):
		code = self.run_ci([1], [])
		self.assertEqual(code, 0, self.out)
		self.assertEqual(self.status(), "Blocked", self.out)
		self.assertEqual(self.git("rev-parse", "origin/1.0"), self.base, "a status commit was pushed")
		# The next start finds only status commits ahead and still pushes nothing.
		self.run_ci([], [])
		self.assertIn("Not pushing them alone", self.out)
		self.assertEqual(self.git("rev-parse", "origin/1.0"), self.base)
		self.assertEqual(self.calls("ci_heads"), 0, "CI never ran on a status commit")
