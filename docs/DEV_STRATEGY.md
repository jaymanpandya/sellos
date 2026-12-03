# How SellOS is built and tested

SellOS is built the way BuildOS is built, on the same bench, with the same tools and the same loop.
This file records what BuildOS does (read from its repository on 4 November 2026), what SellOS
copies from it and how each copy is adapted, and every place where SellOS is stricter and why. If a rule here and a habit
disagree, the rule wins. Gate files (see below) may only be changed by a human.

## 1. The environment is the BuildOS environment

| Thing | BuildOS | SellOS |
| --- | --- | --- |
| Bench | `~/iespl-bench` | the same bench, shared at the same time: the BuildOS and SellOS loops run together, and their gates take one lock only around the heavy segment (SOS-SETUP-20) |
| Runtime | Python 3.14, Node 24, MariaDB 11.8, two Redis | the same |
| Test site | `test_site` | `sellos_test.localhost`, its own site on the same bench |
| Clean snapshot | `~/iespl-baseline/test_site_clean.sql.gz` | `~/iespl-baseline/sellos_test_clean.sql.gz` |
| Front end build | `npm ci` then `npm run build` | the same (package-lock.json, not yarn) |
| Unit tests | `bench --site test_site run-tests --app buildos` | `bench --site sellos_test.localhost run-tests --app sellos` |
| UI tests | Cypress through `bench --site test_site run-ui-tests buildos --headless` | the same command with `sellos` |
| UI fixtures | `buildos/tests/ui_fixtures.py` through `cy.bench` | `sellos/tests/ui_fixtures.py` through `cy.bench` |
| Server for UI tests | the running `bench start` on port 8000, site picked by its host name | the SellOS server on port 8004, pinned to `sellos_test.localhost`: `cd ~/iespl-bench && bench --site sellos_test.localhost serve --port 8004` |
| Lint | pre-commit: ruff, prettier 2.7.1, eslint 8.44, pyupgrade | the same |
| CI | server job (fresh site, run-tests), Linters (Semgrep, pip-audit) | the same, plus a UI job |
| Who commits | the build loop, never the agent | the same |

The SellOS gate refuses to run against any site other than `sellos_test` or `sellos_test.localhost`,
because it restores the baseline over that site and wipes it.

Ports (Jayman's rule, always): BuildOS runs on port 8000, Pamaa on 8002, SellOS on 8004, and the SellOS demo
(`docs/DEMO.md`, SOS-DEMO-1) on 8006, bound to 127.0.0.1, routing by Host header over `sellos_tenant_demo*` sites only. Every other
server is pinned to one site with `--site`. SellOS never uses 8000 or 8002, and never starts, stops
or touches the servers on them. `bench serve --port 8004` without `--site` falls back to
`default_site` and serves BuildOS's site for every host name, so it is never used. The SellOS server
is always started as `cd ~/iespl-bench && bench --site sellos_test.localhost serve --port 8004`. `scripts/make-baseline.sh` sets `webserver_port` 8004 on the site
it creates. CI is not affected: it runs on its own machine, on port 8000, and is not changed.

**Multitenancy on this bench (SOS-SETUP-18).** A pinned server serves its one site for every host
name, and an unpinned `bench serve` serves `default_site`, which is BuildOS's `test_site`. So the
SellOS server stays pinned to `sellos_test.localhost` on 8004, `bench serve` is never run without
`--site`, and no server is started for a tenant site. Multitenancy is tested in the test process:
tenant sites `sellos_tenant_<id>.localhost` with databases `sellos_tenant_<id>` are created and
dropped by code, a test switches between them with `frappe.init(site=...)` and `frappe.connect()`
and checks that two tenants' data never mix, then switches back to `sellos_test.localhost`. Over
HTTP only the pinned test site is tested. Routing requests to a company's site by host name is
production routing. It belongs to SOS-P0-08 and cannot be tested on this bench.

**The MariaDB provisioner account (SOS-SETUP-18).** Tenant sites are created and dropped with a
narrow account, never with root, and no SellOS script, task or test uses a MariaDB root password.
The account has `CREATE USER`, `RELOAD` and `SHOW DATABASES` globally, and
`ALL PRIVILEGES ... WITH GRANT OPTION` on `` `sellos\_tenant\_%`.* `` and on `` `sellos_tenant_%`.* `` only.
Both are needed: Frappe's new-site runs `GRANT ALL ON sellos_tenant_<id>.*`, and MariaDB refuses it (1044) when the grant option comes only from the escaped pattern, while `CREATE DATABASE` still works (tested 10 November 2026, SOS-SETUP-24). Its name is in
`SELLOS_DB_PROVISIONER_USER` (default `sellos_provisioner`). Its password (SOS-SETUP-22) comes only
from `get_provisioner_password()` in `sellos/provisioning/credentials.py`: the variable
`SELLOS_DB_PROVISIONER_PASSWORD` if set, otherwise the macOS login Keychain item `sellos_provisioner`,
stored once with `security add-generic-password -a "$USER" -s sellos_provisioner -w`. Tenant sites
are created, dropped, listed and probed only by `sellos/provisioning/tenant_sites.py` and its wrapper
`scripts/tenant-site.sh` (create <id>, drop <id>, list, probe; `<id>` is `[a-z0-9]+`, anything else
exits 2). They run Frappe's own command entry, `python -m frappe.utils.bench_helper frappe new-site
<site> --db-name <name> --db-root-username <user>`, from `~/iespl-bench/sites`, never the `bench`
wrapper, through a short launcher that takes the password from its environment and adds
`--db-root-password` to its own argument list in memory. So the password reaches bench only through
the child process's environment, never a visible command line (`ps`, `logs/bench.log`). CI makes the
same account in its own MariaDB service with a CI-only password in the variable.

The loop runs the agent through `sellos_agent_env` (`scripts/lib/db_secrets.sh`): every exported
variable whose name looks like a credential is removed, except `SELLOS_DB_PROVISIONER_USER` and the
ones `claude` needs to sign in. `SELLOS_TELEGRAM_*` and every `BUILDOS_` variable, secret or not, are
removed too (SOS-SETUP-29), and the gate's leak check (`scripts/check_no_secret_leak.py`) also fails
a run whose files hold the Telegram token or chat ID or a BuildOS Telegram or credential value. The password is removed too: the agent did not see it even when it
was passed (SOS-P0-06L stopped on 10 November 2026), so its code reads the Keychain instead, and the
agent is told never to run `security find-generic-password -w` or print the password. At its start
the loop checks for the Keychain item without reading it (`security find-generic-password -s
sellos_provisioner`, no `-w`) and exits 3 with the store command when neither it nor the variable
exists. It then loads the value into its own environment (and the gate does the same on a hand run),
before its output filter starts, so that `sellos_redact` and the leak check know it. The loop's output, every saved reply, every notification and
the gate's logs go through `sellos_redact`, which replaces both values. At the end of every gate run
`scripts/check_no_secret_leak.py` fails the run if the password is in the gate's log folder, the
bench's logs, `common_site_config.json`, a tenant or archived site folder, the repository or the
agent's session transcripts, and `scripts/check_site_set.py` lists the databases with the account
and fails a run that made or dropped any database but a `sellos_tenant_<id>` one, or left one behind.

## 2. The loop (copied from BuildOS)

`scripts/build-loop.sh` runs one task at a time. For each task it:

1. Checks for the regression pause file `/tmp/sellos-loop.pause` (section 8). If it exists, it picks
   nothing, notifies "Paused for regression" and stops. Otherwise it picks the next task from
   TASKS.md (`select-next-task.sh` and `lib/tasks.py`): resume an In Progress one, else, among the Not
   Started tasks whose dependencies are all satisfied (Complete or Not Needed), the one in the
   earliest Launch tier (Dec 20, then Jan 1), and within a tier the first in file order. Priority no
   longer orders the pick (SOS-SETUP-19). A Not Needed task is never picked or reported. If anything
   is Blocked, nothing new starts.
2. Marks it In Progress and commits that, and records the commit it started from.
3. Calls `claude -p` once with the task in the prompt. The agent edits files and runs only its own
   single test module and single spec, in the foreground. It never commits, pushes, resets,
   stashes, rebases, merges or changes a status.
4. Runs the real gate, `scripts/run-tests.sh`.
5. If the gate fails, hands the failure output back to the agent to repair, up to 3 gate runs in all
   (`SELLOS_MAX_GATE_RUNS`). The repair rules forbid deleting or weakening an assertion.
6. If the gate passes: marks the task Complete, commits with the subject `<TASK ID>: <task title>`
   and the agent's summary as the body (at most 20 lines, SOS-SETUP-22), pushes, and notifies
   `<TASK ID> complete: <title>`. If it still fails after the last
   repair: saves the attempt on a `failed/<task>-<time>` branch, hard resets the branch to the
   commit it started from, marks the task Blocked, notifies, and goes on with the next eligible task
   (SOS-SETUP-37). No broken code ever stays on the main branch.
7. Stops on NEEDS_INPUT (a question the agent cannot settle, never a milestone), two tasks Blocked in
   a row, a regression pause or no eligible task. A Blocked task (the gate failed after its repairs,
   a crashed agent, an unrecognized reply) does not stop the loop: it is never picked, and neither is
   anything that depends on it, directly or through other tasks, because a dependency is met only
   when it is Complete or Not Needed. `sellos status` lists the Blocked tasks first, each with what
   it holds up. A Blocked task is never resumed by itself. A human finds the cause, checks it by hand
   in a browser, and resets it to Not Started.

Copied from `../buildos/scripts` and adapted. Only `select-next-task.sh` is unchanged. Python files
were also reformatted to the SellOS ruff style (tabs, one statement per line), which changes no
behaviour.

* `lib/tasks.py`: the task ID pattern is the same as BuildOS's. What differs is the SellOS name in
  the docstring, priorities that run P0 to P6 (BuildOS stops at P2), an `Owner` field that is read
  from each task, the `Launch` tier that orders the pick, the `Not Needed` status that satisfies a
  dependency and is never picked or reported, the `order` command that lists the pick order, and the
  `waiting` command, a report of the Waiting tasks that hold up Not
  Started work, which the loop sends when nothing is eligible.
* `set-task-status.sh`: a SellOS task ID in the usage example.
* `limit_wait.py`: `SELLOS_LIMIT_WAIT_OVERRIDE` in place of `BUILDOS_LIMIT_WAIT_OVERRIDE`.
* `notify-telegram.sh`: the `SELLOS_TELEGRAM_*` variables and the SellOS name.
* `watchdog.sh`: the SellOS name in its message.
* `make-baseline.sh`, `run-tests.sh` and `build-loop.sh` change more, see sections 4 and 5.

## 3. Tasks

TASKS.md holds one block per task, in the BuildOS format that `lib/tasks.py` reads:

```
### SOS-P1-06: Lead, Client, Activity, Task and Site Visit records
- **Epic:** CRM
- **Description:** ...
- **Acceptance Criteria:**
  - ...
- **Priority:** P1
- **Launch:** Dec 20
- **Dependencies:** SOS-P1-04, SOS-P1-05
- **Status:** Not Started
- **Browser spec:** required
```

The ID may hold letters, digits, hyphens and underscores, never a dot. The old story P1.06 becomes
SOS-P1-06. Optional lines only a human writes: `- **Gate files:** allowed` and `- **Docs only:** yes`.

A task is done when all of these hold, and the gate checks each one:

* Its acceptance criteria are covered by tests that name the task ID (backend `test_*.py`, and a
  Cypress spec for anything a person sees or does).
* It adds assertions and removes none.
* Anything that holds personal data has the leak check in section 6.
* Lint and Semgrep are clean.
* The whole backend suite and the whole Cypress suite pass from the clean baseline.

## 4. The holes found in the BuildOS strategy, and how SellOS closes each

I read the strategy as a set of promises and asked how each one could fail without anyone noticing.
Each row says what BuildOS does, how it fails, and the SellOS fix. Row 1 and row 2 are not guesses:
on 4 November 2026 every CRM call on the SellOS test site answered 403, the Leads page showed "No
leads yet", and the whole gate was green.

| # | BuildOS today | How it fails | SellOS fix | Where it is enforced |
| --- | --- | --- | --- | --- |
| 1 | `cypress/support/e2e.js` ends with `Cypress.on("uncaught:exception", () => false)`, so every error the app throws is ignored | A page that breaks quietly passes any spec that checks the wrong thing | An uncaught error fails the spec. Only the two ResizeObserver wordings are ignored | `cypress/support/e2e.js` |
| 2 | A spec passes if its own assertions pass | An API call that answered 403 or 500, or a console error, never fails anything | After every test, any `/api/` answer of 400 or more, and any console error, fails the test unless the spec declared it with `cy.expectApiStatus` or `cy.expectConsoleError` | `cypress/support/e2e.js` |
| 3 | If the clean baseline file is missing the gate warns and carries on with whatever data is there | A result that cannot be repeated | Missing baseline stops the gate (exit 3). A human may allow one run with `SELLOS_ALLOW_NO_BASELINE` | `scripts/run-tests.sh` |
| 4 | The UI tests need `bench start` and the site at its own address, and say nothing if they are not there | Cypress times out with an unhelpful message | A preflight asks the site to answer first and says what is missing. The site's `webserver_port` (site config first, shared config second, as `frappe.get_conf` reads it) must be 8004 or the gate exits 2 | `scripts/run-tests.sh`, `scripts/prepare-regression.sh`, `scripts/lib/sellos_server.sh` |
| 5 | The agent can edit the gate, the Cypress config, the support file or CI in the same task | A failing test is "fixed" by changing what judges it | Those files are protected: `scripts/run-tests.sh`, `build-loop.sh`, `notify-telegram.sh`, `watchdog.sh`, `select-next-task.sh`, `set-task-status.sh`, `make-baseline.sh`, `prepare-regression.sh`, `pause-loop.sh`, `resume-loop.sh`, `refresh-buildos-reference.sh`, `install-shared-helpers.sh`, `scripts/shared/*`, `scripts/lib/*`, `scripts/check_*.py`, `cypress.config.js`, `cypress/support/e2e.js`, `.pre-commit-config.yaml`, `.semgrepignore`, `.eslintrc`, `.github/workflows/*`, `docs/DEV_STRATEGY.md`, `docs/TESTING.md`, `docs/regression/README.md`, `scripts/check-guards.sh`, `sellos/testing/guards.py` and `docs/GUARDS.md`. `pyproject.toml` is not protected as a whole, because tasks add dependencies to it, but any change to its `[tool.ruff]` tables fails. `docs/regression/flows.md` is append only. A task changes any of these only if its block says `Gate files: allowed`, which only a human writes | `scripts/check_gate_files.py` |
| 6 | "Never weaken an assertion" is one sentence in a prompt | Nothing stops it | The number of assertions in every changed test file may not fall, and a test file may not be deleted | `scripts/check_assertion_ratchet.py` |
| 7 | A task can be marked Complete with no test that names it | Acceptance criteria nobody tests | A new or changed test that names the task ID and holds assertions is required. A task marked `Browser spec: required` also needs a Cypress spec | `scripts/check_task_evidence.py` |
| 8 | Lint and Semgrep are not in the gate, only in CI after the push | The commit lands, CI goes red afterwards. It happened three times on SellOS (ruff on PR 1, Semgrep twice on P0.07) | Pre-commit and Semgrep with the Frappe rules run inside the gate | `scripts/run-tests.sh` |
| | *Note on row 8:* BuildOS runs Semgrep (its Linters workflow) only on pull requests, and its loop pushes straight to the branch, so its direct pushes are never scanned | | | `.github/workflows/linter.yml` in BuildOS |
| 9 | A spec that fails and then passes alone is logged FLAKY and counts as a pass | A real race stays in the suite for good | The same spec flaky three times fails the gate until it is fixed | `scripts/run-tests.sh` |
| 10 | CI runs only the server tests | Browser behaviour is never checked on a clean machine | CI gets a UI job that provisions a fresh site and runs the Cypress suite (section 5) | `.github/workflows/ci.yml` |
| 11 | The gate migrates a long lived site | A fresh install is never exercised in a browser | The baseline is only a clean migrated install. The state a provisioned company site is in, and the role users, are made by code on every run: `run-tests.sh` runs `prepare_clean_site` right after the migrate and cache clear, before the changed tests, and CI builds a fresh site the same way | `scripts/run-tests.sh`, `sellos/tests/ui_fixtures.py` |
| 12 | The BuildOS gate and the SellOS gate share one bench | Two baseline restores, migrations and Cypress runs at once starve each other. Their data does not collide: Redis keys are namespaced per site and `bench clear-cache` is per site | Two loops share the heavy segment of the gate through one lock and are not serialised otherwise (SOS-SETUP-20). `~/iespl-baseline/bench-gate-lock.sh`, outside both repositories (installed from the canonical copy `scripts/shared/bench-gate-lock.sh` by `scripts/install-shared-helpers.sh`; the loop reinstalls it with a warning at start when the two differ, SOS-SETUP-21), holds the directory `/tmp/iespl-bench-heavy.lock.d` (owner, pid, start). The SellOS gate takes it from the baseline restore to the end of the Cypress run; lint, Semgrep, the task guards and the npm build stay outside it, and the wait is in the gate log. `prepare-regression.sh` takes it only for the restore and migrate. A waiter polls every 5 seconds, notifies once past 30 minutes and exits 3 after 90; a holder that is dead or older than 2 hours is stolen with a warning; release runs on EXIT, INT and TERM. The BuildOS gate takes the lock only once its own `run-tests.sh` sources the helper | `scripts/run-tests.sh`, `scripts/prepare-regression.sh`, `~/iespl-baseline/bench-gate-lock.sh`, `sellos/tests/test_bench_gate_lock.py` |
| 13 | The gate restores a baseline over its site | A wrong site name wipes real work | Only `sellos_test` and `sellos_test.localhost` are accepted | `scripts/run-tests.sh`, `scripts/make-baseline.sh` |
| 14 | Permission specs can pass because the user cannot read the record at all | A leak check that has nothing to find | A leak spec must first show the user can read the record on at least one path | `cypress/integration/security/` |
| 15 | Personal data leaks are found one at a time by a person | The change history held old and new values in BuildOS (BOS-282) | Every path in `cy.genericReads` is tried as every role for every DocType that holds personal data, for the current value and the replaced one. Reuse `buildos.security.field_history` | `cy.genericReads`, the security specs |
| 16 | After a push the loop starts the next task without looking at CI | A red CI sits unnoticed while new work piles on | After each push the loop waits for CI on that commit. If it is red the loop stops and notifies, and starts nothing new | `scripts/build-loop.sh` |
| 17 | Test data is made by hand | An invalid or real phone number breaks a test or leaks into the repository | `sellos.tests.phones` makes valid numbers, and a test fails on any hand written one. The allowed list starts empty and stays empty | `sellos/tests/test_no_raw_phone_numbers.py` |
| 18 | A human walks through the product by hand | Skipped when time is short | Regression is a scheduled pause, not a gate (SOS-SETUP-19). SOS-REG-A, B, C and L are Waiting tasks on fixed dates. `scripts/pause-loop.sh` stops the loop before its next pick, Claude in chat walks every flow in `docs/regression/flows.md` in a browser and writes a report, and `scripts/resume-loop.sh` lets it go on. A task marked `Browser spec: required` fails the gate unless it adds its flows (section 8) | `TASKS.md`, `scripts/build-loop.sh`, `scripts/pause-loop.sh`, `scripts/resume-loop.sh`, `scripts/check_task_evidence.py`, `docs/regression/` |
| 19 | The loop runs one `git push` after a task passes and assumes it worked | A loop that cannot push leaves finished work unpushed, and the next tasks pile up on top of it | At start the loop checks `git ls-remote --exit-code origin HEAD` and stops before any task if the remote does not answer, and pushes first if the branch is ahead of origin. After a passing task the push is retried after 10, 30 and 90 seconds, and GitHub's "fatal error in commit_refs" is retried, not taken as a rejection. A rejected (non fast forward) push, which happens when an interactive session pushes TASKS.md or docs commits to 1.0 while the loop works, is not a stop: the loop runs `git pull --rebase --autostash origin 1.0` and pushes again, up to three times (`scripts/lib/push_retry.sh`, tested in `sellos/tests/test_loop_push_rebase.py`). Only a real rebase conflict stops: the loop runs `git rebase --abort` so the repository is clean, names the conflicted files in the notification, and never force pushes. If every try fails the commit is kept, never reset, the exact git error is sent, and the loop stops. At start the loop also stops if `gh auth status` fails, and before pushing commits that are ahead it lists them, refuses any whose message does not start with `SOS-`, and waits for CI on the pushed head before picking a task. Git never prompts (`GIT_TERMINAL_PROMPT=0`, and SSH in batch mode with a 15 second timeout when origin is an SSH remote) | `scripts/build-loop.sh` |
| 20 | The gate ran its own Semgrep command: only the Frappe rules, with its own `--exclude` list, on every file in the folder | The gate can pass while CI fails, because the two scan different files with different rules. On 6b0fade the Linters run went red on three `open()` calls in `scripts/lib/tasks.py` | The gate runs exactly CI's command, `semgrep ci --config <frappe rules> --config r/python.lang.correctness`, and both read the same `.semgrepignore` at the repo root. Any new CI check is added to the gate in the same change | `scripts/run-tests.sh`, `.semgrepignore`, `.github/workflows/linter.yml` |
| 21 | The gate lints the files git tracks, and a task's new files are untracked until the loop commits them | CI checks every file in the commit, so a new file the gate never looked at fails CI after the push. On 8d9389a a new test file passed the local pre-commit run and failed ruff-format in the Linters run | Before anything else the gate runs `git ls-files --others --exclude-standard -z \| xargs -0 git add --intent-to-add`, so pre-commit, Semgrep, the three guards and the changed tests step all see new files, without staging their content. The loop's failure path still removes them | `scripts/run-tests.sh`, `sellos/tests/test_gate_untracked_files.py` |
| 22 | A preflight asks `/api/method/ping` and takes any answer as the right server | On 4 November 2026 the server on 8004 answered ping while serving BuildOS's site, because it was started without `--site` and fell back to `default_site` | A preflight must prove it is talking to the right app, not only that something answers. A guest GET of `/sellos` must answer 301 or 302, because only SellOS's page renderer redirects a guest. Anything else exits 3 and names the pinned start command | `scripts/lib/sellos_server.sh`, used by `scripts/run-tests.sh` and `scripts/prepare-regression.sh` |
| 23 | Every failed gate run is handed to the agent to repair, and the last one Blocks the task | A server that is down, on the wrong port or serving the wrong app fails every spec. The loop spends its repair runs having the agent "fix" code that is not broken, then resets the work and Blocks the task, so a dead server costs the task | An environment failure must never consume repair runs or Block a task. The gate exits 2 or 3 only from its preflight (a command that fails with its own 2 or 3 is reported as 1). On 2 or 3 the loop does not repair, reset, salvage or Block: the task stays In Progress, the working tree is left as it is, it notifies "Environment problem, not the task" with the gate's message, and stops. After every exit 1 it runs the gate's server preflight again (port, ping, guest `/sellos` redirect) before any repair run or Block, and when the failures were nothing but connection errors to the site it says so. A failed preflight is handled the same way. Restarting the loop resumes the task | `scripts/build-loop.sh`, `scripts/run-tests.sh`, `scripts/lib/sellos_server.sh` |
| 24 | The gate runs the whole Cypress suite, and a spec can be written before the task it checks | A contract spec for a later task fails every gate until then, so the task in front of it cannot pass. On 4 November 2026 `phone_masking_leaks.cy.js`, SOS-P1-06B's contract, failed SOS-P1-06A's gate | A contract spec for a future task is skipped (`context.skip`) with its task ID in a comment above the skip, and that task removes the skip and makes the spec pass. The gate fails a skip that names no task, a task that is Complete, or the task the gate is running for | `scripts/check_no_stale_skips.py` in `scripts/run-tests.sh` |
| 25 | The gate runs on the developer's bench, and CI builds its own bench from the workflow | The two drift apart and nothing says so. On 4 November 2026 every UI spec failed in CI in 0 ms and passed locally: CI's `bench init` named no Frappe branch and got Frappe develop, which has no `cypress/support`, so `cypress/support/e2e.js` could not import Frappe's commands. The local bench is on version-16 | Every `bench init` in `ci.yml` names `--frappe-branch version-16`. The gate's preflight compares the local bench with `ci.yml` (the Frappe branch, the Python minor version and the Node major version) and exits 3 on any difference, before any test runs | `scripts/check_ci_parity.py` in `scripts/run-tests.sh`, `.github/workflows/ci.yml` |
| 26 | The loop builds and deploys from one task graph | A deployment decision that is not made (SOS-N18, the DigitalOcean region and sizes) blocks every local task after it: SOS-P0-11 waited on SOS-P0-06, which waited on SOS-P0-04 and SOS-N18 | Building and deploying are separate tasks. SOS-P0-06L sets up multitenancy on the local bench, and SOS-P0-11 and SOS-P1-01 depend on it. SOS-P0-04, SOS-P0-05, SOS-P0-06, SOS-P0-08 and SOS-P0-12 wait for SOS-N18. Since SOS-SETUP-19 SOS-N18 is Not Needed (the region is DigitalOcean Bangalore), and SOS-P0-04 and SOS-P0-12 are AMP Labs work and Waiting, so SOS-P0-05, SOS-P0-06 and SOS-P0-08 wait for SOS-P0-04. Test tenant sites are named `sellos_tenant_<id>.localhost`, and the gate fails a run that touched any other site of the bench or left a tenant site behind | `TASKS.md`, `scripts/check_site_set.py` in `scripts/run-tests.sh` |
| 27 | A task needs a database secret that is not in the agent's environment, and the plan asks for root | On 4 November 2026 SOS-P0-06L stopped with NEEDS_INPUT: the root password variable it was told to read was not set in the shell that started the loop. The loop does not empty the environment and Claude Code does not drop variables by name, so the variable never existed there. Root would also let a test drop any company's database on this bench | Tenant sites are made with a narrow MariaDB account (`CREATE USER`, `RELOAD`, `SHOW DATABASES`, and everything on `sellos\_tenant\_%` only), never root. The loop hands the agent only `SELLOS_DB_PROVISIONER_USER` and strips every other credential variable; the password comes from `get_provisioner_password()` (the variable, else the Keychain) and reaches Frappe only through a child process's environment (SOS-SETUP-22). Their values are redacted from the loop's output, replies, notifications and gate logs, and the gate fails a run whose files hold the password or that touched a database outside `sellos_tenant_<id>` | `scripts/lib/db_secrets.sh` in `scripts/build-loop.sh`, `scripts/run-tests.sh` and `scripts/notify-telegram.sh`, `sellos/provisioning/`, `scripts/tenant-site.sh`, `scripts/check_no_secret_leak.py`, `scripts/check_site_set.py` |
| 28 | The gate and CI run `bench run-tests` and the step's result is read from its last summary line | A passing summary line does not prove the command passed; the exit code does. Frappe runs the integration tests and the other tests as two batches, each with its own `Ran N tests` and `OK` or `FAILED`. On 10 November 2026 CI run 42830839891 printed `Ran 238 tests ... OK (skipped=18)` last and the step exited 1: the first batch, 43 integration tests, had ended `FAILED (errors=3)` because the tenant tests looked for the bench at `~/iespl-bench` and CI's is `~/frappe-bench`. It was read as "the tests passed and something else failed". A filter that matches no test also runs nothing and exits 0 | Every backend test command in the gate and in CI runs through `scripts/lib/report_test_exit.sh`. It prints every batch's summary and the command's exit code, names each batch that failed (`FAILED (errors=3)  <- Running 43 integration tests for sellos`), prints `tests passed but the runner returned N` when every batch passed and the code is not 0, and fails a run that exits 0 having run no test. The exit code decides. Tenant sites are made on the bench Frappe runs from (`frappe.utils.get_bench_path()`), and `SELLOS_BENCH_DIR` overrides it | `scripts/lib/report_test_exit.sh` in `scripts/run-tests.sh` and `.github/workflows/ci.yml`, `sellos/tests/test_report_test_exit.py` |
| 29 | A secret is passed through ordinary local variables | Frappe's test runner prints every frame's local variables under a traceback. CI run 42830839891 printed the provisioner password and two tenant admin passwords in its log, from `_run_frappe` and its environment dict. On the local bench that password is the real one from the Keychain | The frame that raises a tenant site error holds no secret: `_run_frappe_once` holds the password and returns an error message, and `_run_frappe` raises it. The admin password is made inline, not kept in a variable. A test formats the traceback with its locals and checks that neither secret is in it | `sellos/provisioning/tenant_sites.py`, `sellos/tests/test_tenant_sites.py` (`BenchAndTraceback`) |
| 30 | Every failed gate run is a code failure, handed to the agent to repair | A timing race with the shared bench worker looks like a code failure and wastes repair runs. On 10 November 2026 SOS-P1-06A was Blocked by MariaDB 1020 ("Record has changed since last read in table tabcontact"): a User save queued a create_contact job, the worker ran it, and `ensure_test_users()` then saved the same Contact inside a transaction whose read view was older, which MariaDB 11.8's snapshot isolation refuses | The fixture never writes an existing Contact, makes a new user's Contact in the same transaction with no job queued, and retries a Contact write 3 times on `QueryDeadlockError`. Code inside the test runner uses `create_test_users()` only. The gate treats a 1020 or a deadlock as a retryable infrastructure error: it reruns only the failing module once, alone, and a second conflict prints "database conflict (1020), not a code failure" and exits 3, so the loop stops for the environment instead of repairing or Blocking | `sellos/testing/users.py`, `sellos/tests/ui_fixtures.py`, `scripts/lib/db_conflict.sh`, `scripts/lib/db_conflict.py`, `scripts/run-tests.sh` (tests: `test_contact_race.py`, `test_db_conflict_gate.py`) |
| 31 | CI and the gate apply their own flaky policy: the gate reruns a failed spec once, alone, and CI runs the Cypress suite once | One flake stops the loop. The gate passes, the loop pushes, CI goes red on the same spec, and the loop stops and starts nothing new (row 16). CI run 42925739766 on 0259aac (SOS-P1-08) failed `crm/consent_warning.cy.js` in its after each hook after the gate had passed it: the spec declared its expected 417 after the submit, and CI's Chrome got the answer first | CI and the gate run Cypress through one script with one policy: a failed spec is rerun once, alone; a rerun that passes is logged FLAKY and the run passes; a spec FLAKY three times fails the run until it is fixed. CI keeps its flaky log between runs in the Actions cache (keys `sellos-flaky-*`) and writes the run's flaky specs to the job summary. The support file compares failed API answers with the declared ones after the test, so the order of the two cannot decide a result | `scripts/lib/ui_flaky.sh`, `scripts/lib/ui_flaky.py`, `scripts/run-tests.sh`, `.github/workflows/ci.yml`, `cypress/support/e2e.js` (tests: `test_ui_flaky_policy.py`) |
| 32 | CI minutes are spent without anyone counting them, and every task push runs every job | CI minutes are a budget. When it is spent, GitHub stops starting jobs and every run goes red without running a step. The loop waits for CI green after each push (row 16), so a red run caused by a spent budget stops the loop, and its notice looked like a code failure. On 11 November 2026 the Server job took 9 min 42 s, most of it making about fourteen tenant sites with a full install | Each CI job writes the runner minutes it used to its summary, and the last job writes "runner minutes for this push: N" over every workflow run on the commit, so the usage of each task can be read. When a red run's jobs never ran a step, the loop's stop notice says the budget may be spent and that it is not a code failure. The Server and UI jobs cache the bench, and tenant test sites are built from a template dump made once per job, with exactly one real provisioning test kept on the full install | `scripts/lib/ci_minutes.py`, `.github/workflows/ci.yml`, `scripts/build-loop.sh`, `sellos/tests/tenant_template.py`, `sellos/provisioning/tenant_sites.py` (tests: `test_ci_minutes.py`, `test_tenant_template.py`) |
| 33 | A provider is chosen from its own published numbers | Provider claims are vendor claims, measured on the vendor's audio. Our calls are Hinglish on 8 kHz phone lines, full of Mumbai localities, prices said as "do crore pachaas lakh" and phone numbers said digit by digit in Hindi. A provider that leads its own benchmark can still miss exactly those words, and nobody would know until a live call | Choose by testing on our own audio. SOS-N21A builds a harness that Jayman runs locally on 20 recorded Hinglish lines at 8 kHz: for each speech to text candidate it scores word error rate, entity accuracy for numbers, prices and localities separately, and time to first result, and for each text to speech candidate it saves 8 kHz audio, latency and a 1 to 5 rating sheet. SOS-N21 waits for it and cites `docs/bakeoff/results.md`. Keys come only from the Keychain through one `get_secret(name)`, the harness's live mode refuses to run without a terminal, and the agent tests it with fake providers only | `TASKS.md` (SOS-N21, SOS-N21A, SOS-P5-07), `scripts/bakeoff.sh`, `sellos/voice/bakeoff/`, `docs/bakeoff/results.md` |
| 34 | Each task is written on its own, and two tasks can define the same data | On 11 November 2026 SOS-P1-07 specified 11 buyer stages while SOS-P1-03, already Complete, seeded 7 and its tests locked them. Either the later task breaks the earlier task's tests, or it quietly weakens them, or the agent guesses which list wins | When two tasks define the same data, the later task states whether it supersedes the earlier one, what changes in the earlier task's code and tests, how existing records are carried over, and that the number of assertions in each changed test must not fall (row 6). When a task does not say, the agent stops with NEEDS_INPUT, as it did here, and a human writes the note (SOS-SETUP-31) | `TASKS.md` (SOS-P1-07), rule 5 of "Rules for the agent", `scripts/check_assertion_ratchet.py` |
| 35 | The local gate is allowed to be much slower than CI, as long as it passes | A slow gate costs more than a slow CI, because every task pays for it, and every repair run pays again: CI runs once per push, the gate runs once per attempt. On 13 November 2026 the integration batch took 669 s locally against about 2 minutes on CI, because CI built tenant sites from a template dump (SOS-SETUP-28) and the gate did not | The gate makes the tenant template by default with CI's rule: one real full install per run, in exactly one test, and every other tenant site built from the dump. `SELLOS_TENANT_TEMPLATE=off` turns it off for one run. A speed-up made for CI is made for the gate in the same change, and a batch much slower locally than on CI is a hole to close, not a fact to live with | `scripts/run-tests.sh`, `sellos/provisioning/test_tenant_template.py` |
| 36 | The repair agent gets a cut of the failed gate's log and is told to fix the code | On 13 November 2026 SOS-N21A was Blocked after two repair runs that never saw the failing guard: the cut kept only the last failed batch, one traceback's local variables filled its 150 lines, and the tail began one line after the guard's message, which named the fix. The implementing agent had also disguised the phone number so the guard would not match it | The failure output lists every failing test in every batch first, each with its assertion message, and leaves local variable dumps out of the batch blocks. Both prompts say a guard's message names its fix, to apply it, and never to work around a guard (no disguised values, no move to a skipped folder, no allowed list entry, no edit to the guard) | `failure_context` and `GUARD_RULES` in `scripts/build-loop.sh`, `sellos/tests/test_loop_repair_context.py` |
| 37 | Guards are tests and lint steps scattered through a twenty minute gate | The agent learns about a guard only from a failed gate run, after it has replied and lost its context, and every miss costs a whole gate run. SOS-N21A met the phone number guard, the no-commands check and Semgrep only after the backend suite ran | Every cheap guard (raw phone numbers, commands outside `sellos/provisioning`, secrets, gate files, the assertion ratchet, task evidence, stale skips, lint and Semgrep) runs in one script in under 30 seconds with no database. The gate runs `--all` first and stops on a failure before any test; the agent is told to run it on its changed files before it replies; the loop exports the task before calling the agent so the task guards run for it too. The phone and command scans live in `sellos/testing/guards.py`, and the backend tests call the same functions. `docs/GUARDS.md` (each guard, why, how to comply, an example) goes into both prompts. Each failure prints `GUARD FAILED`, a `Fix:` line and `END GUARD` | `scripts/check-guards.sh`, `sellos/testing/guards.py`, `docs/GUARDS.md`, `scripts/run-tests.sh`, `scripts/build-loop.sh` (tests: `test_check_guards.py`) |
| 38 | A repair is told what failed, in whatever order the log has it | The SOS-N21A transcripts of 13 November 2026 show the pattern. The implementing agent had read the phone guard and wrote the number as `"".join(map(str, range(9, -1, -1)))` to slip past it. It put `import subprocess` in `sellos/voice/bakeoff/keys.py` and a module-level `sys.exit(main())` in `__main__.py`, and it ran only its own module, so it never met the no-commands test or the permission matrix. Gate run 1 stopped at Semgrep (`map`, a bare `open`). Repair 1 saw only those two findings and "fixed" the `map` by writing the literal `"9876543210"`, which is exactly what the phone guard forbids. Gate run 2 failed three ways: the no-commands guard, the matrix (argparse ran on import), and the phone guard. Repair 2's cut of the log was filled by the matrix traceback's local variables. It fixed `__main__.py`, said it could not identify the other failure, and never saw either guard's message. Gate run 3 failed on both guards and the task was Blocked. The hand recovery afterwards moved the Keychain call into `sellos/provisioning` but left the literal, and its gate run failed again. Every miss cost a twenty minute gate run, and each guard's message named its fix the whole time | When a guard fails, the repair prompt starts with "A guard failed. Do not work around a guard; apply the fix it names.", then every `GUARD FAILED` block (the guard's message and its `Fix:` line) from the gate log, then the rest. Both prompts carry `docs/GUARDS.md` and tell the agent to run `scripts/check-guards.sh`, which runs all nine guards at once, so fixing one guard can no longer break another unseen (row 37) | `repair_head` and `guard_failures` in `scripts/build-loop.sh` (tests: `test_loop_repair_context.py`) |
| 39 | A flaky test is found by the whole-suite rerun policy, after it lands | A spec that fails one run in five passes most gates, gets logged FLAKY after it has been committed, and fails the gate or CI of a later task that never touched it, which then pays for the repair runs (rows 9 and 31) | Every new or changed test, backend module and Cypress spec, runs five times in the gate (`SELLOS_FLAKE_RUNS`), with no rerun, and a failure on any run fails the gate. A failure after a passing run prints a `GUARD FAILED: flake-check` block, so the repair starts with it and the three test rules. `CLAUDE.md` "Test rules": no real background jobs in tests, wait on conditions never on time, no shared mutable state. The whole-suite rerun policy still covers specs the task did not change | `scripts/lib/flake_check.sh` in `scripts/run-tests.sh`, `CLAUDE.md` (tests: `test_flake_check.py`) |
| 40 | CI keeps its own copy of each gate step | Two copies drift: CI's Semgrep floated to the latest version and rules while the gate's was fixed, CI's Server job never ran `prepare_clean_site` or the 1020 rerun, and lint was written twice. A step that passes in one and fails in the other stops the loop after the push (rows 20, 25, 31) | CI calls the gate's scripts: `check-guards.sh --all`, `build-web-app.sh`, `lib/prepare_test_site.sh`, `lib/backend_suite.sh` (the gate's `run_backend`) and `lib/ui_flaky.sh`. Semgrep's version and rules commit are pinned in `scripts/lib/semgrep.env`, and `--all` refuses any others. Every remaining difference is in `docs/CI_DIFFERENCES.md` with its reason. `scripts/ci-rehearsal.sh` runs CI's steps on a fresh clone | `.github/workflows/ci.yml`, `.github/workflows/linter.yml`, `docs/CI_DIFFERENCES.md`, `scripts/ci-rehearsal.sh` (tests: `test_ci_differences.py`) |
| 41 | The loop is started by hand from a shell that has whatever it has | A missing Telegram variable, a Redis that is down, a Claude login about to expire, a SellOS server started without `--site` or killed by sleep: each costs a stop that a check before the start would have caught, and each stop costs Jayman's time to find the cause | `scripts/sellos up` checks Redis on 11000 and 13000, the bench on 8000, the SellOS server on 8004 (restarting its LaunchAgent if it is down), the MariaDB provisioner login, the Keychain item, Claude's login (a warning under 7 days), Telegram (copied from `BUILDOS_TELEGRAM_*` when the SellOS ones are unset), Actions minutes, disk space, the branch, Blocked tasks, a dirty tree and the pause file. For each problem it gives the exact fix and refuses to start, and when every check passes it starts the loop with its log in `~/iespl-baseline`. It never starts or stops the shared bench or Redis. `sellos status` shows the loop, the log, git, tasks, CI, the locks and the server. The SellOS server runs as a LaunchAgent with KeepAlive, and a second agent restarts it every 2 minutes, after sleep included, when it stops serving the site | `scripts/sellos`, `scripts/install-launch-agent.sh` (tests: `test_sellos_cli.py`) |
| 42 | A stop is noticed, handled and forgotten | Nobody can say how often the loop stops, why, or how long it stood idle, so the same kind of stop comes back and "the loop runs unattended" cannot be checked | The loop appends every stop to `docs/STOPS.md`: the time, the task, a category, the cause, the minutes the attempt took, and, filled in at the next start, the hours it stood idle. One EXIT trap records it however the loop ends, from a category and cause set at each stop site (`unexpected` when none was set, `stopped` on a signal). The row is committed at the next start, as a `SOS-LOOP:` commit that the loop pushes without waiting for CI (CI still runs on it: SOS-SETUP-34 forbids skip markers, row 45), so an environment stop still leaves the tree as it was. The loop, `sellos up` and `sellos status` print the hours since the last stop and the tasks finished since the last unplanned one. The exit test is section 11 | `scripts/lib/stops.py`, `scripts/build-loop.sh`, `scripts/sellos`, `docs/STOPS.md` (tests: `test_stop_ledger.py`) |
| 43 | Every changed test runs five times, however slow | A four minute module run five times adds sixteen minutes to every gate that touches it, and three such modules hold the shared bench gate lock for most of an hour | The runs shrink as the test gets slower, measured by its first run: 5 under 60 seconds, 3 under 3 minutes, 2 above. The repeats of one gate share at most 10 minutes, one round at a time so every test gets its first repeat before any its second, and a repeat that would pass the cap (judged by the slowest run so far) is not started. Every changed test runs once first, then the plan is printed. A first-run failure is a plain failure, a later one a flaky failure (row 39). SOS-SETUP-34 | `scripts/lib/flake_check.sh`, `scripts/lib/flake_plan.py` (tests: `test_flake_check.py`) |
| 44 | A check that only the full suite runs is first seen in CI | CI run 92 failed on 9cbace7: a hand commit wrote the LaunchAgent's serve command with `$SITE` and `$PORT`, and `test_no_unpinned_serve_command_in_the_repository` ran only in the full backend suite, which a hand commit does not run. The fix (5e46d53) landed with a skip marker in its message, so CI confirmed it only on 3504afb (run 93) | The scan is guard 10, `serve`, in `scripts/check-guards.sh`, which runs in seconds before every hand push and first in the gate; the backend test calls the same function. `sellos up --check` reads the installed LaunchAgent plist and fails unless it runs `bench --site sellos_test.localhost serve --port 8004`, and the installer refuses to load one that does not. SOS-SETUP-34 | `sellos/testing/guards.py`, `scripts/lib/launch_agent_check.py`, `scripts/install-launch-agent.sh`, `scripts/sellos` (tests: `test_check_guards.py`, `test_sellos_server_port.py`, `test_sellos_cli.py`) |
| 45 | A commit message can switch CI off | 5e46d53's message named `[skip ci]` in passing and GitHub skipped CI on it; the loop's own stop ledger commits carried `[skip ci]` on purpose, and the agent's summary becomes a commit body | Every commit the loop makes goes through `loop_commit`, which removes `[skip ci]`, `[ci skip]`, `[no ci]`, `[skip actions]`, `[actions skip]`, `[skip checks]`, `skip-checks: true` and `***NO_CI***` in any case and spacing. The stop ledger commit has no marker; the loop still does not wait for CI on it. SOS-SETUP-34 | `scripts/lib/commit_message.py`, `scripts/build-loop.sh` (tests: `test_commit_message.py`, `test_stop_ledger.py`) |
| 46 | A baseline restore resets only the tables in the dump | A dump drops and recreates only the tables it holds. On 13 November 2026 the 4 November baseline lacked seven tables made since (Consent Record, Pipeline Stage, Plan, Provisioning Job, Support Access Log, Support Grant, Tenant), so the gate's restore never cleared them. SOS-P1-15's agent had run `seed_regression_data` by hand on the test site: its active Support Grant let the platform admin see the tests' own leads, its Consent Records and an old Provisioning Job broke other tests, and the backend suite failed 13 times on rows no test had made. Nothing reset the site between the changed specs and the backend suite either, so a row a spec's `after` hook missed carried over too (docs/STOPS.md, gate hole) | A baseline restore must reset every table, not only the tables in the dump: every table, sequence and view of the site's database is dropped before the dump is loaded, in the gate and in `prepare-regression.sh`. After the migrate and `prepare_clean_site`, the site is checked clean: a row in Consent Record, Provisioning Job, Support Access Log, Support Grant or Tenant exits 3 (an environment problem, never repaired), naming the table and its row count. When a changed spec ran, the gate resets and checks the site again before the backend suite. Both prompts tell the agent never to run a seed function or `prepare-regression.sh`. The baseline was refreshed to the 14 November schema | `scripts/lib/restore_baseline.sh`, `scripts/lib/check_clean_site.sh`, `scripts/run-tests.sh`, `scripts/prepare-regression.sh`, `scripts/build-loop.sh` (tests: `test_baseline_restore.py`) |
| 47 | A Blocked task idles the loop, and a task learns it broke an older spec only from the whole suite | On 14 November 2026 SOS-P1-20 made the lead form's Source field a required select and updated only the spec that typed into it. `leads_by_role.cy.js` and `duplicate_warning.cy.js` made a lead without choosing a source, so their save never happened. The gate found them only in the whole Cypress suite at its end, three gate runs in a row; the repair prompt never named them; the task was Blocked at 12:55 IST and the loop stood idle for two days with eligible tasks left | The gate runs every spec that uses a test id in a changed frontend file, or names a changed Python function, once, before the changed tests (`scripts/lib/affected_specs.py`, `AFFECTED SPEC FAILED`), and the repair prompt opens with them and which failed. Both prompts tell the agent to grep `cypress/` for a control or test id it changes and update every spec that uses it, through one shared helper where several do the same thing. A Blocked task sends its notice, records its row in `docs/STOPS.md` (idle 0.0, committed with the Blocked status) and the loop picks the next eligible task; two Blocked in a row stop it. A gate that failed on an affected spec is recorded as `task broke older specs`. `notify-telegram.sh` sends plain text cut below Telegram's limit and logs whether Telegram took it: with `parse_mode=HTML` any `<` made Telegram refuse a notice while curl reported success | `scripts/lib/affected_specs.py`, `scripts/run-tests.sh`, `scripts/build-loop.sh`, `scripts/lib/tasks.py`, `scripts/sellos`, `scripts/notify-telegram.sh` (tests: `test_setup_37_blocked_and_affected.py`, `test_tasks_selection.py`, `test_notify_telegram.py`) |
| 48 | A test reads the real TASKS.md or a real screen and asserts a value the loop itself changes | On 16 November 2026 the loop stopped on ci-red (CI run 43954312044 on 757df9c). `test_tasks_selection.py` asserted that SOS-P1-07 was Not Started, so it went red as soon as the loop marked P1-07 In Progress; SOS-N21 was pinned to Waiting the same way. In the same run `frontend/route_access.cy.js` reached 3 in the flaky log. SOS-P1-20 had added a `list_lead_sources` call to the leads screen, the one call the spec did not stub. A test ended with it still running, the next test's first visit cut it off, and on a slow runner the app's one second leaving-the-page mark had lapsed, so "list_lead_sources failed Failed to fetch" was written to the console in the next test (CI runs 43897848128, 43902088789 and 43954312044) | A test on the real TASKS.md asserts only that a status is one of the valid values (`STATUSES`), never which one; `test_no_live_status_pins.py` scans every test that reads the real file and fails on an assertion that pins a status. `route_access.cy.js` stubs every call the leads screens make and waits for the sources call before it leaves the screen, so no request is left running when a test ends. A spec that opens a screen stubs or waits for every request that screen makes. No test reads the real `docs/STOPS.md`; a ledger test writes its own copy. A red CI on a head the loop pushed no longer stops the loop at once: `ci_until_green` reads the failed jobs' logs (`scripts/lib/ci_failures.py`), gives the repair agent the failing tests and their messages, and makes up to 2 repair attempts (each: the gate, a commit, a push, a wait for CI), with a Telegram message at each step; it stops only when both fail (`ci-red`). A fault outside the code (a runner lost, jobs not started, quota, network, no run) has its failed jobs rerun once, then stops (`environment`). A repair never starts on a tree with uncommitted work. A commit that changes only `TASKS.md` and `docs/STOPS.md` (mark In Progress, Blocked, a ledger row) is not pushed alone; it goes up with the next completion push, so CI never runs on a status commit (nothing reads a status from the remote: `sellos status` reads the local `TASKS.md`). Recorded in `docs/STOPS.md` as `test pins a moving value` (SOS-SETUP-38) | `sellos/tests/test_tasks_selection.py`, `cypress/integration/frontend/route_access.cy.js`, `scripts/build-loop.sh`, `scripts/lib/ci_failures.py` (tests: `test_no_live_status_pins.py`, `test_ci_red_repair.py`) |

**A job that is expected to be red.** A red job proves nothing unless it is red for the right
reason. Whenever a job is allowed to stay red (the CI UI job until SOS-P1-06A, for one), write down
the exact log line it must fail on, next to the step in the workflow file, and after every run that
is accepted as "red as expected", find that line in the job's log. If the job stops anywhere else,
it is a new failure and is fixed now. On 4 November 2026 the UI job had been taken as "red until 06A"
while it was really stopping at `bench migrate` with "Service redis_cache is not running", before
it ever reached `prepare_clean_site`. The line the UI job must fail on is
`NotImplementedError: Call the provisioning code that makes this a company site.`

## 5. Changes to `build-loop.sh`

Copy BuildOS's `scripts/build-loop.sh` and change only these things. Do not retype the script.

1. Names: `BUILDOS_` becomes `SELLOS_`, `/tmp/buildos-*` becomes `/tmp/sellos-*`, the branch default
   is `1.0`, the task ID pattern in the awk is the one in `lib/tasks.py`, commit messages use the
   SellOS ID.
2. Paths in both prompts: `bench --site sellos_test.localhost run-tests --app sellos --module ...` and
   `bench --site sellos_test.localhost run-ui-tests sellos --headless --spec cypress/integration/...`.
3. The locked architecture paragraph: no ERPNext, the web app never uses the Frappe desk, six roles,
   isolation by site, consent never blocks (section 9), the 022 number is for service and
   transactional calls, the product is called SellOS with no company or suite brand, and the word
   Frappe never appears in a user facing label. The prompt also carries the rebuild rule (section 9).
4. Before calling the gate, write the task block to `/tmp/sellos-task-block.md` and export
   `SELLOS_TASK_ID`, `SELLOS_BASE_SHA` (the commit the task started from) and
   `SELLOS_TASK_BLOCK_FILE`. The gate uses them to run the three guards. Unset them for the repair
   runs only if the task changes; keep them otherwise.
5. Add the rules to the repair prompt: never edit a gate file, never remove an assertion, and a
   failing test is fixed in the code unless the task block says otherwise.
6. After `git push`, read the CI runs of that exact commit (`gh run list --commit <sha>`, decided by `scripts/lib/ci_runs.py`). Only a completed run whose conclusion is `failure` is red; then notify and stop the loop without starting a new task. A queued or running run is waited for (up to 60 minutes), and a gh error is retried and reported as "could not read CI", never as red. Never decide from the exit code of `gh run watch` (SOS-LOOP: it stopped the loop on green runs on 23 November and twice on 2 December 2026). A stop message states the exact status and conclusion it read for each run.
7. Run beside the BuildOS loop (SOS-SETUP-20). Nothing in the loop waits for BuildOS; only the gate's heavy segment takes the shared bench gate lock. The agent prompt says the shared environment is not the agent's to change: no pip install, no npm install -g, no bench update, no bench setup, no bench get-app, no install-app on any site but `sellos_test.localhost` and `sellos_tenant_*.localhost`, nothing under `apps/buildos` read, listed or run (BuildOS code is read only in `~/iespl-baseline/buildos-reference`, section 10), and the server on 8000 and the sites pamaa and awh left alone. At its start the loop checks the installed lock helper against `scripts/shared/bench-gate-lock.sh` and runs `scripts/refresh-buildos-reference.sh` once (SOS-SETUP-21).

8. Any change to `scripts/build-loop.sh` or anything under `scripts/lib/` runs every test that runs `build-loop.sh` before it is pushed (CI run 45944697725: a new `lib/push_retry.sh` was sourced by the loop but missing from the throwaway repository, so 36 loop tests failed on CI while the author ran only the new module). Find them with `grep -l build-loop.sh sellos/tests/*.py` (test_stop_ledger, test_loop_environment_failures, test_loop_pause, test_loop_push_rebase, test_loop_repair_context, test_ci_red_repair, test_gate_watchdog, test_commit_message and the others the grep lists). A new file the loop sources or runs is also added to the sandbox's copy list in `test_loop_environment_failures.py`.

## 6. Personal data

Every DocType that holds a phone number, an email address or a name of a person is tested like this
before its task is done:

* A backend test for the masking and the permission rules.
* A Cypress spec that signs in as every role and, with `cy.genericReads`, tries the form loader, the
  document info, `frappe.client.get`, `get_list`, `get_value`, the report view, link search and
  `/api/resource` for the record, and asserts the full value appears in none of them. The number is
  changed once first, so the change history holds the old value and the new one.
* The reveal of a full value is logged, or the task says which later task will log it.

## 7. What is still weak

* The Cypress code and the leak specs have not run against a real SellOS site yet. The first gate
  run is their real test, and the gate will show failures plainly.
* `testIsolation` is off, as in BuildOS, so specs share one browser state. The baseline restore and
  the rule that a spec makes its own uniquely named records limit the damage.
* The loop runs the agent with `--dangerously-skip-permissions`, as BuildOS does. The gate file
  protection and the failed branch reset are what limit the damage.
* A test the agent writes cannot be judged by the agent that wrote it. The ratchet and the evidence
  check stop the worst cases, and a human reads each milestone.
* The UI tests run on the SellOS server on port 8004, pinned to `sellos_test.localhost`
  (`cd ~/iespl-bench && bench --site sellos_test.localhost serve --port 8004`). Restarting it while the gate runs breaks the run. The servers on 8000
  (BuildOS) and 8002 (Pamaa) are never touched.

## 8. Waiting tasks and the regression pauses

A Waiting task is never picked by the loop. It belongs to a person (Jayman, AMP Labs, Counsel, the
Accountant) or, for a SOS-REG task, to Claude in chat. Dependants stay Not Started until it is
Complete, so when nothing else is eligible the loop stops. Its notification lists each Waiting task
that still holds up a Not Started task, what it waits on, and what it holds up. A Not Needed task
counts as satisfied for its dependants, and is never picked or reported.

To finish a Waiting task by hand, do the work, then:

```
scripts/set-task-status.sh <ID> Complete TASKS.md
git add TASKS.md            # and the report or evidence, for a regression
git commit -m "<ID> <what was done>"
git push origin 1.0
```

and start the loop again. A Waiting task stays Waiting until then, so the loop never reaches past it.

**Regression is a scheduled pause, not a gate (Jayman, 10 November 2026, SOS-SETUP-19).** No task
depends on a regression task except the last one. The regression tasks are Waiting, owned by "Claude
in chat, clickthrough regression":

| Task | About | Covers |
| --- | --- | --- |
| SOS-REG-A | 24 November 2026 | every task Complete by then |
| SOS-REG-B | 12 December 2026 | every task Complete by then |
| SOS-REG-C | 18 December 2026 | every task Complete by then, before the Dec 20 launch tier closes |
| SOS-REG-L | 29 December 2026 | the launch regression; it depends on every other task that is not Not Needed or Parked |

The pause works through one file, `/tmp/sellos-loop.pause` (`SELLOS_PAUSE_FILE` overrides the path, for
the tests only):

1. `scripts/pause-loop.sh` creates the file.
2. Before picking each task, `scripts/build-loop.sh` checks for it. If it exists the loop picks nothing,
   changes no status, notifies "Paused for regression" and stops. A task already running finishes
   first, gate and push included.
3. Claude in chat follows `docs/regression/README.md`: it walks every flow, writes the report, and
   makes every defect an SOS-FIX task in the Dec 20 tier, above the first Not Started task.
4. `scripts/resume-loop.sh` removes the file. Start the loop again; it picks the fixes first.

Both scripts are gate files. Their support files are gate files too: `docs/regression/README.md`,
`scripts/prepare-regression.sh` and the evidence check that needs each browser task's flows in
`docs/regression/flows.md` (a task may add flows, never remove one). `seed_regression_data` in
`sellos/tests/ui_fixtures.py` builds the dataset through the production API and its docstring lists the
data, which each task that adds data updates. The old milestones SOS-REG-0 to SOS-REG-6 and SOS-REG-2B
are Not Needed, and their blocks are kept.

## 9. Jayman's decisions of 10 November 2026 (SOS-SETUP-19)

* **Rebuild from scratch.** The commit before the rebuild is tagged `legacy/before-rebuild`. Every task
  was set back to Not Started, the finished ones included, and is rebuilt from its own text. The agent
  must not assume existing code is right. It reads it, replaces what is weak, keeps what passes review,
  and every task adds or refreshes tests that name it. The tree is not deleted first. The rule is in the
  loop prompt and in CLAUDE.md.
* **Launch tiers.** Everything is launch scope. Every task has a `Launch` line: Dec 20 or Jan 1, or
  `none` for a Not Needed or Parked task. The loop chooses by tier first, then dependencies, then file
  order.
* **Not Needed.** International calling is dropped, with the other enablers that are no longer needed.
  A Not Needed dependency counts as satisfied.
* **Consent never blocks.** A lead's consent status (Consented, Unknown, Opted out, Registered DND when
  known) is recorded and shown as a warning on the lead, the caller queue and the call log. It never
  prevents a call or an SMS, in code or in the screens, and no consent status stops a WhatsApp reply to
  a message the person sent. Enforcement lives in one function (SOS-P2-04) behind the company setting
  "Consent enforcement", which is Off by default. An explicit stop request is recorded as Opted out
  with a red warning, and does not block a call or an SMS. A WhatsApp STOP is the one exception (Jayman, 24 November 2026): it always suppresses everything the bot, campaigns and partner digests send unprompted, whatever "Consent enforcement" says. It sends one confirmation reply, creates a task for the assigned advisor and records the opt out in the consent log, and the person can still write to us and get replies. Calling hours
  stay a configurable setting. Tests show that calls and SMS proceed in every consent state, that a WhatsApp
  STOP stops what is sent unprompted, and that the warning is recorded. The earlier rules "the consent check has no override" and "the system
  refuses a promotional purpose" are withdrawn.
* **Name.** The product is called SellOS everywhere, exactly as BuildOS is called BuildOS, with no
  company or suite brand.

## 10. The BuildOS reference copy (SOS-SETUP-21)

The loop agent never reads, lists or runs anything under `apps/buildos`, because the BuildOS loop works
there at the same time. When a task needs BuildOS code (SOS-P0-01, SOS-P0-02, SOS-P0-10, SOS-P1-03,
SOS-P1-06B, SOS-P6-02 and any other that says to read or reuse it), the agent reads the read only
copy at `~/iespl-baseline/buildos-reference`, with ls, cat, grep and find only, and never writes into it.

`scripts/refresh-buildos-reference.sh` makes the copy: it makes the folder writable, rsyncs the BuildOS
working tree into it without `.git`, `node_modules`, `buildos/public/frontend`, `buildos/www/buildos.html`,
`logs`, `*.log`, `__pycache__` and `*.pyc` (excluded files already in the copy are deleted), makes it
read only again (`chmod -R a-w`), and prints the BuildOS commit it copied and whether the working tree
had uncommitted changes. The build loop runs it once at its start, not per task, and stops with an
environment problem if it fails. The copy is the BuildOS working tree as it was at that moment, so it
may hold BuildOS work in progress.

## 11. The exit test: ten consecutive tasks without a stop (SOS-SETUP-33)

The stability program (SOS-SETUP-33) is done when the loop finishes **ten consecutive tasks without a
stop**: ten tasks in a row marked Complete, committed, pushed and green in CI, with no unplanned stop
between them. Every stop is in `docs/STOPS.md`. A planned stop (`paused` for a scheduled regression,
`stopped` when Jayman runs `sellos stop`) is recorded but does not break the run. Every other
category does (`blocked`, `needs-input`, `crash`, `unrecognized`, `environment`, `ci-red`,
`push-failed`, `no-work`, `start`, `unexpected`, `task broke older specs`, and `blocked-exists` before
SOS-SETUP-37), including a stop that was not the code's fault. A Blocked task the loop went on from at
once still has its row (idle 0.0) and still breaks the run.
`python3 scripts/lib/stops.py summary docs/STOPS.md .`, the loop after every task, `sellos up` and
`sellos status` all print the count. Until it reaches ten, each unplanned stop is a defect in the
process: find its cause, fix the cause (a guard, a check in `sellos up`, a rule in the task text), and
record the fix as a SOS-SETUP task. Do not just restart the loop.

## 12. A test never depends on the real clock (SOS-LOOP, 4 December 2026)

Two CI failures in one week came from tests that read the real date or time: the mandate expiry flow test
(it broke when the date rolled into December: 31 days against a 30 day trigger) and
`test_a_schedule_flow_runs_for_the_leads_it_names_once_per_slot` (it broke when the run started at 23:35
UTC: "now plus one hour" was the next day's 00:00 slot). A test that passes on 3 December and fails on 1
December is a race with the calendar. The rules:

1. **Pin the clock, or use explicit dates.** A test that checks a day, a slot, a month length, a weekday, a
   window across midnight or a time zone starts from a fixed moment: an explicit date or `datetime`
   (`datetime(2026, 11, 23, 10, 0)`), a clock patched where the code reads it (`patch.object(module,
   "now_datetime", ...)`), or `self.freeze_time(...)`. Never `now_datetime()`, `today()` or `Date.now()` as
   the starting point of an assertion about a date.
2. **Offsets from "now" are safe only when they stay inside one day and one slot.** `now + 10 minutes`
   against a due time is fine. `now + 1 hour` against a daily slot, `today + 30 days` against a month, and
   "20 days from today" against a leap day or a 28 day February are not. Pick a fixed midday time (10:00)
   and dates in the middle of a month.
3. **One clock per assertion.** The site is on IST and the database server's `now()` and `curdate()` are
   UTC on CI, so from 18:30 UTC they name different days. A test never compares a Python date with
   `now()`, `curdate()` or `weekday()` in SQL: compute the date in Python (the site's own `getdate()`) and
   pass it in.
4. **A browser clock is not the site's.** A spec that needs "tomorrow" asks the site (`site_date`, see
   `cypress/integration/crm/site_visits.cy.js`), because CI's browser is in UTC. `Date.now()` is allowed
   only to make a name unique.
5. **Check it.** `scripts/frozen-clock-suite.sh <UTC time> <log>` runs the whole backend suite with the clock
   started at an awkward moment and ticking on. Run it, from a clean tree and a quiet bench, at 23:55 UTC on
   the last day of a month, 00:05 UTC on 1 January and 18:35 UTC (00:05 IST) before a change that adds many
   date based tests. It needs `freezegun` in a directory named by `SELLOS_FREEZEGUN_PATH`: the shared bench
   does not install it and this script never does. It freezes Python only, never MariaDB, which is why
   rule 3 matters. The sweep of 4 December 2026 ran it at those three moments: the whole suite passed
   except one test that mixed the two clocks (`test_demo_environment`, fixed).
