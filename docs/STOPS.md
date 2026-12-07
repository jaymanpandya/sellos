# Stops

Every stop of the SellOS build loop, appended by `scripts/build-loop.sh` (SOS-SETUP-33). The loop
prints the hours since the last stop. The exit test in `docs/DEV_STRATEGY.md` section 11 is ten
consecutive tasks without an unplanned stop. Categories: `blocked` (the gate failed after its
repairs), `task broke older specs` (the gate failed on a spec the task did not change, SOS-SETUP-37),
`needs-input`, `crash`, `unrecognized`, `environment`, `ci-red`, `push-failed`, `blocked-exists`
(before SOS-SETUP-37), `no-work`, `start` (a check before any task), `unexpected`, `gate hole` (a hole
in the gate found by a stop, recorded by hand), `test pins a moving value` (a test asserted something
the loop changes, such as a real task's status, SOS-SETUP-38), `gate timeout` (a limit or the stall watchdog killed the gate twice in a row, SOS-SETUP-39), `machine slept or gate hung` (the 17 November 2026 hang, recorded by hand), and the planned ones, `paused` and `stopped`. "Attempt
lost" is the time from the task's start to the stop. "Idle until restart" is filled in when the loop
starts again; it is 0.0 for a Blocked task the loop went on from at once (SOS-SETUP-37).

Gate limits (SOS-SETUP-39), chosen from the times the gate measured in /tmp/sellos-test-logs on 16 and 17
November 2026. A spec took 67 to 85 s (two slow runs took 684 s and 1827 s), the whole Cypress suite 6 to 7 min,
the backend suite 12 to 14 min (26 once) and a whole gate run 31 to 51 min, plus up to 90 min waiting for the
bench lock. So: a spec 15 min, the Cypress suite and the backend suite 45 min each, the whole gate 150 min,
and 15 min without a new line in the loop log. Each is an environment variable (SELLOS_SPEC_TIMEOUT,
SELLOS_UI_SUITE_TIMEOUT, SELLOS_BACKEND_TIMEOUT, SELLOS_GATE_TIMEOUT and SELLOS_STALL_TIMEOUT, in seconds). Past one,
SellOS's own process tree is killed, the bench lock is released, Telegram is told, and the gate runs once more; a
second timeout stops the loop with the category `gate timeout`. A timeout is never handed to the repair agent.

| Time (UTC) | Task | Category | Cause | Attempt lost (min) | Idle until restart (h) |
| --- | --- | --- | --- | --- | --- |
| 2026-11-13 02:05 | SOS-N21A | blocked | the gate still failed after 3 gate runs: the phone number guard and the no-commands guard (docs/DEV_STRATEGY.md row 38); recorded by hand by SOS-SETUP-33 | 34 | 7.1 |
| 2026-11-13 22:05 | SOS-P1-15 | gate hole | stopped by hand (exit 143, SOS-SETUP-36): the baseline restore reset only the tables in the 4 November dump, so a Support Grant and Consent Records the agent seeded by hand, and older Provisioning Job and Tenant rows, survived into the backend suite (13 failures); nothing reset the site between the changed specs and the backend suite. Work saved on wip/SOS-P1-15-20261113 | 774 | 6.3 |
| 2026-11-14 04:52 | SOS-P1-15 | stopped | stopped by a signal (sellos stop --now, Ctrl-C or a shutdown) | 29 | 0.0 |
| 2026-11-14 07:25 | SOS-P1-20 | task broke older specs | the gate still failed after 3 gate run(s): UI TESTS FAILED. The task made the lead form's Source a required select and updated only leads_screen.cy.js; leads_by_role.cy.js and duplicate_warning.cy.js made a lead without a source and failed only in the whole suite. Blocked at 12:55 IST and the loop stood idle (recategorised by hand by SOS-SETUP-37; finished by hand in 08b6a92) | 42 | 56.5 |
| 2026-11-16 17:46 | SOS-P1-07 | stopped | stopped by a signal (sellos stop --now, Ctrl-C or a shutdown) | 109 | 3.1 |
| 2026-11-16 21:00 | SOS-P1-07 | test pins a moving value | CI run 43954312044 on 757df9c, red on two jobs. Server: test_tasks_selection.py asserted that the real SOS-P1-07 was Not Started, and the loop had marked it In Progress (SOS-N21 was pinned to Waiting the same way). UI: frontend/route_access.cy.js reached 3 in the flaky log (CI runs 43897848128, 43902088789, 43954312044), each time "list_lead_sources failed Failed to fetch" in the after each hook of the test after the one that left a real, unstubbed list_lead_sources call running. Recategorised by hand from ci-red by SOS-SETUP-38; P1-07's work stayed In Progress in the tree | 0 | 3.9 |
| 2026-11-17 07:52 | SOS-P1-21 | machine slept or gate hung | the gate (run-tests.sh, started 08:17 IST) held the bench lock for 5 hours after the Mac slept on battery power, inside the changed spec crm/buyer_pipeline.cy.js (run 1), with no output, no Telegram message and no latest.log (it was linked only when a gate ended). Stopped by hand with sellos stop --now. Recategorised by hand from stopped by SOS-SETUP-39, which adds the limits, the stall watchdog, caffeinate and the leftover cleanup | 320 | 0.0 |
| 2026-11-17 07:53 | SOS-P1-21 | crash | Claude's process exited 1; the loop went on to the next task | 0 | 0.0 |
| 2026-11-17 09:20 | SOS-P1-17 | blocked | two tasks Blocked in a row (SOS-P1-21, then SOS-P1-17): the gate still failed after 3 gate run(s): BACKEND TESTS FAILED | 87 | 0.5 |
| 2026-11-17 11:14 | SOS-P2-04 | blocked | the gate still failed after 3 gate run(s): see the gate log; the loop went on to the next task | 84 | 0.0 |
| 2026-11-17 19:17 | SOS-P2-01 | environment | The gate stopped before testing anything (exit 2). | 483 | 0.1 |
| 2026-11-17 20:30 | SOS-P2-02 | stopped | stopped by a signal (sellos stop --now, Ctrl-C or a shutdown) | 26 | 0.1 |
| 2026-11-17 20:33 | - | push-failed | unpushed commits that do not start with SOS- | 0 | 0.1 |
| 2026-11-17 20:36 | - | push-failed | unpushed commits that do not start with SOS- | 0 | 0.3 |
| 2026-11-18 04:13 | SOS-FIX-1 | blocked | the gate still failed after 2 gate run(s): BACKEND TESTS FAILED; the loop went on to the next task | 168 | 0.0 |
| 2026-11-18 06:28 | SOS-P4-01 | blocked | two tasks Blocked in a row (SOS-FIX-1, then SOS-P4-01): the gate still failed after 3 gate run(s): CHANGED SPEC FAILED: inventory/projects_units.cy.js | 135 | 4.6 |
| 2026-11-18 16:54 | SOS-P1-23 | blocked | the gate still failed after 3 gate run(s): CHANGED SPEC FAILED: crm/leads_by_role.cy.js; the loop went on to the next task | 54 | 0.0 |
| 2026-11-18 18:01 | SOS-P2-04 | blocked | two tasks Blocked in a row (SOS-P1-23, then SOS-P2-04): the gate still failed after 3 gate run(s): see the gate log | 67 | 1.0 |
| 2026-11-18 20:36 | SOS-P1-22 | ci-red | CI still red on 0858628 (the commit for SOS-P1-22) after 2 repair attempt(s): (no failing test could be read from the log; its last lines:) run 44391986098 is still in progress; logs will be availabl… | 40 | 4.4 |
| 2026-11-19 06:35 | SOS-P2-04 | ci-red | CI still red on e565aa1 (the commit for SOS-P2-04) after 2 repair attempt(s): 1) "after each" hook for "shows a partner the timeline but no way to log or archive" 1) SOS-P1-06A: lead detail | 68 | 9.0 |
| 2026-11-19 16:38 | SOS-P2-05 | ci-red | CI still red on 15dddeb (the commit for SOS-P2-05) after 2 repair attempt(s): 1) SellOS Agent sees only navigation inside its own areas 2) "after each" hook for "SellOS Agent sees only navigation ins… | 64 | 4.7 |
| 2026-11-19 21:22 | SOS-P2-06 | needs-input | SOS-P2-06's webhook has to be callable by Plivo, which has no SellOS login, and I can't build that without changing how API methods are declared. That touches permissions, so I need your decision fir… | 0 | 0.2 |
| 2026-11-19 23:43 | SOS-P2-06 | needs-input | SOS-P2-06's webhook has to be callable by Plivo, which has no SellOS login. I can't build that without changing how API methods are declared, and `docs/STOPS.md` shows an earlier run stopped on the s… | 0 | 3.9 |
| 2026-11-20 04:17 | - | paused | the regression pause file exists | 0 | 7.3 |
| 2026-11-20 12:05 | SOS-P2-06 | stopped | stopped by a signal (sellos stop --now, Ctrl-C or a shutdown) | 32 | 4.4 |
| 2026-11-20 17:15 | SOS-P2-08 | needs-input | The enquiry page is a form a prospect submits with no SellOS login, so its submit method has to allow guests. CLAUDE.md says a provider webhook is the only method that may allow guests, and that `all… | 0 | 2.4 |
| 2026-11-21 01:17 | SOS-FIX-1 | blocked | the gate still failed after 3 gate run(s): CHANGED SPEC FAILED: smoke/not_found.cy.js; the loop went on to the next task | 25 | 0.0 |
| 2026-11-21 03:38 | - | paused | the regression pause file exists | 0 | 0.5 |
| 2026-11-21 09:59 | - | paused | the regression pause file exists | 0 | 9.1 |
| 2026-11-21 22:15 | - | paused | the regression pause file exists | 0 | 0.2 |
| 2026-11-21 23:33 | SOS-P4-08 | needs-input | SOS-P4-08 needs a method that a site's website can call with no SellOS login, using only a Listings read key. CLAUDE.md allows only two kinds of guest method: provider webhooks, and public intake for… | 0 | 6.6 |
| 2026-11-22 08:44 | SOS-P4-04 | blocked | the gate still failed after 3 gate run(s): CHANGED SPEC FAILED: crm/seller_pipeline.cy.js; the loop went on to the next task | 112 | 0.0 |
| 2026-11-22 15:20 | - | paused | the regression pause file exists | 0 | 6.0 |
| 2026-11-23 07:20 | SOS-P7-10 | environment | CI red on f3e7d24 (the commit for SOS-P7-10) for a reason outside the code, still red after one rerun: the log of CI run 45123546228 was still not readable after 1800s. FALSE STOP, found on 2 December 2026: GitHub shows this run completed with the conclusion success (same cause as the 2 December rows below) | 115 | 1.4 |
| 2026-11-23 11:33 | SOS-P5-05 | needs-input | SOS-P5-05 says sellers see "enquiries on their property". I can't build that from what exists, and it exposes buyers' personal data to sellers, so I need your decision first. I changed nothing and le… | 0 | 2.3 |
| 2026-11-23 20:16 | SOS-P3-04 | blocked | the gate still failed after 2 gate run(s): CHANGED SPEC FAILED: intel/market_master.cy.js; the loop went on to the next task | 31 | 0.0 |
| 2026-11-23 22:22 | SOS-P3-12 | environment | CI red on 57a08fa (the commit for SOS-P3-12) for a reason outside the code, still red after one rerun: the log of CI run 45271926169 was still not readable after 1800s. FALSE STOP, found on 2 December 2026: GitHub shows this run completed with the conclusion success (same cause as the 2 December rows below) | 125 | 76.0 |
| 2026-11-27 03:19 | SOS-N21B | push-failed | the push failed after every retry | 57 | 0.2 |
| 2026-11-27 03:54 | SOS-INT-1 | push-failed | the push failed after every retry | 21 | 0.7 |
| 2026-11-27 06:48 | SOS-FIX-1 | push-failed | the push of CI repair attempt 1 failed after every retry | 135 | 0.1 |
| 2026-11-27 08:22 | SOS-P3-04 | ci-red | CI still red on 0e8f00c (the commit for SOS-P3-04) after 2 repair attempt(s): (no failing test could be read from the log; its last lines:) UI Run the Cypress suite 2026-11-27T08:00:02.7317304Z ^[[90… | 88 | 49.5 |
| 2026-11-30 06:03 | SOS-P4-11 | push-failed | the push failed after every retry | 22 | 0.6 |
| 2026-11-30 11:29 | SOS-P7-11 | ci-red | CI still red on c2c5dc6 (the commit for SOS-P7-11) after 2 repair attempts. Cause 1: a stale expected list, the agent navigation spec lacked the new "Mandates ending" link (an agent may see it: SOS-P7-11 is written for the Agent and the matrix grants it to Company Admin and Agent). Cause 2: flakiness, the SOS-P7-01 partner firms spec could not click Suspend because a drawer opened from a row menu item was left under `pointer-events: none` on the body; fixed in RowMenu, not by a retry. Recorded by hand | 114 | 41.9 |
| 2026-12-02 08:49 | SOS-P3-07 | environment | FALSE STOP, no failure existed. The loop stopped on f6882ca (the commit for SOS-P3-07) because the watch on CI run 46844952335 (`gh run watch --exit-status`) exited non zero. GitHub shows that run completed with the conclusion success at 09:17 UTC, 28 minutes after the push. The time here is the run's start; the stop's own time was not recorded. Fixed by SOS-LOOP: the watcher reads the run list for the exact commit (scripts/lib/ci_runs.py) and never an exit code. Recorded by hand | 0 |  |
| 2026-12-02 15:29 | SOS-P4-07 | environment | FALSE STOP, no failure existed. The loop stopped on 97a3a9d (the commit for SOS-P4-07): the watch on CI runs 46898859376 and 46898859495 exited non zero while they were still running, the loop took that for red, waited 1800 s for the log of a run that had not failed ("not readable"), and the rerun of a green run was refused. GitHub shows CI completed with the conclusion success (the late Runner minutes job ended at 14:39 UTC, 32 minutes after the push) and Linters completed with success. Same cause as f6882ca above and the two 23 November rows. Fixed by SOS-LOOP: only a completed run of the exact commit with the conclusion failure is red; a queued or running run is waited for up to 60 minutes; a gh error is retried and reported as "could not read CI". Recorded by hand | 102 | 4.4 |
| 2026-12-03 18:30 | SOS-WA-8 | ci-red | CI still red on a82c835 (the commit for SOS-WA-8) after 2 repair attempts. The only failing test in the last run (47167627851, Server job) was `test_a_schedule_flow_runs_for_the_leads_it_names_once_per_slot` (SOS-WA-1): it started a daily 00:00 flow at "now + 1 minute" and expected "now + 1 hour" to be the same slot, which is false when the run starts after 23:00 UTC (it ran at 23:35 UTC, so the second time was the next day's slot and the flow ran again). A clock dependent test, not a WhatsApp page fault: the Frontend and UI (Cypress) jobs of that run were green, including the SOS-WA-6 flow test panel, the load error spec and the visual walk through, which had failed on e8bf356 and were fixed by the two repair attempts. The loop's notice did name the failing test (the brief that this notice listed none was wrong). Fixed by SOS-LOOP: the test uses a fixed time of day and also asserts the next day's slot runs. Recorded by hand | 128 | 6.1 |
| 2026-12-04 13:59 | SOS-P6-04 | needs-input | I haven't built SOS-P6-04, because a few things in the task block and CLAUDE.md need your decision first. | 0 |  |
