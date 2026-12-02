#!/usr/bin/env python3
"""Decide what the CI runs of one commit say, from their status and conclusion (SOS-LOOP, 2 December 2026).

On 2 December 2026 the loop stopped twice for a red CI that never was (runs 46898859376 and 46898859495
on 97a3a9d, and 46844952335 on f6882ca). Each time `gh run watch --exit-status` returned non-zero, which
the loop read as "the run failed". It had not: the watch had ended on its own (a gh error, a timeout, a
dropped connection, a run that takes 27 to 32 minutes), and the run ended green. So the loop never takes
a verdict from a command's exit code. It reads the run list and this decides:

  ci_runs.py summarize <full commit sha>     JSON from `gh run list --json databaseId,status,conclusion,
                                             headSha,workflowName` on stdin

Only runs whose headSha is exactly the commit count (a run of the previous commit is not this commit's).
Line 1 is the verdict, line 2 the ids of the red runs, then one line per run with the exact status and
conclusion that was read:

  none        no run exists for the commit yet
  pending     a run is queued, waiting or in progress (an empty conclusion is not a failure), so wait
  red         every run is completed and at least one has the conclusion "failure"
  unexpected  every run is completed, none failed, and one ended in a way that is neither a pass nor a
              failure (cancelled, timed_out, startup_failure, action_required, stale, or no conclusion):
              the loop reports it and stops, and never calls it red
  green       every run is completed with the conclusion success, skipped or neutral
  unreadable  gh printed something that is not a list of runs (the caller retries)
"""

import json
import sys

PASSING = {"success", "skipped", "neutral"}


def describe(run):
	conclusion = run.get("conclusion") or "(none)"
	name = run.get("workflowName") or run.get("name") or "?"
	return f"run {run.get('databaseId')} ({name}): status={run.get('status') or '(none)'} conclusion={conclusion}"


def summarize(runs, sha):
	"""(verdict, red run ids, one description per run) for the runs of exactly this commit."""
	mine = [r for r in runs if isinstance(r, dict) and str(r.get("headSha", "")).lower() == sha.lower()]
	lines = [describe(r) for r in mine]
	if not mine:
		return "none", [], lines
	if any(r.get("status") != "completed" for r in mine):
		return "pending", [], lines
	red = [str(r.get("databaseId")) for r in mine if r.get("conclusion") == "failure"]
	if red:
		return "red", red, lines
	if any(r.get("conclusion") not in PASSING for r in mine):
		return "unexpected", [], lines
	return "green", [], lines


def main(argv):
	if len(argv) != 3 or argv[1] != "summarize":
		print(__doc__)
		return 2
	text = sys.stdin.read().strip()
	try:
		runs = json.loads(text) if text else []
	except ValueError:
		runs = None
	if not isinstance(runs, list):
		print("unreadable")
		print()
		print("gh printed something that is not a list of runs")
		return 0
	verdict, red, lines = summarize(runs, argv[2])
	print(verdict)
	print(" ".join(red))
	for line in lines:
		print(line)
	return 0


if __name__ == "__main__":
	sys.exit(main(sys.argv))
