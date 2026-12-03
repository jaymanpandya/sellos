#!/usr/bin/env bash
# frozen-clock-suite.sh: run the whole backend suite with the clock started at an awkward moment
# (docs/DEV_STRATEGY.md section 12: a test never depends on the real clock).
#
#   scripts/frozen-clock-suite.sh <UTC time, e.g. 2027-02-28T23:55:00> <log file> [run-tests options...]
#
# Time starts at the given moment and keeps ticking (freezegun with tick=True), in this process and in
# every child it starts (SELLOS_FAKE_REAL pins one real instant for all of them). The suite runs on
# sellos_test.localhost, so it takes the bench gate lock, restores the clean baseline and prepares the
# site first (with the real clock), exactly like the gate. It needs freezegun, which the shared bench
# does not install and this script never installs there: give a directory that holds it in
# SELLOS_FREEZEGUN_PATH (pip install --target <dir> freezegun, then delete its dateutil and tzdata).
# Suggested moments: the last day of a month at 23:55, 1 January at 00:05, and 18:35 UTC (00:05 IST).
# Never run it while the loop or the gate runs. The loop does not use it.
set -uo pipefail
FAKE="${1:?usage: frozen-clock-suite.sh <UTC time> <log file> [run-tests options...]}"
LOG="${2:?usage: frozen-clock-suite.sh <UTC time> <log file> [run-tests options...]}"
shift 2
: "${SELLOS_FREEZEGUN_PATH:?SELLOS_FREEZEGUN_PATH must name a directory that holds freezegun}"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BENCH_DIR="${SELLOS_BENCH_DIR:-$HOME/iespl-bench}"
BASELINE="${SELLOS_BASELINE_DIR:-$HOME/iespl-baseline}/sellos_test_clean.sql.gz"
SITE=sellos_test.localhost
APP=sellos

# shellcheck source=/dev/null
source "$HOME/iespl-baseline/bench-gate-lock.sh"
bench_gate_acquire "SellOS frozen clock $FAKE" "${SELLOS_GATE_LOCK_MAX_WAIT:-5400}"

cd "$BENCH_DIR" || exit 2
export PYTHONPATH="$REPO_DIR${PYTHONPATH:+:$PYTHONPATH}"
bash "$REPO_DIR/scripts/lib/restore_baseline.sh" "$SITE" "$BASELINE" || exit 2
bash "$REPO_DIR/scripts/lib/prepare_test_site.sh" "$SITE" "$APP" || exit 2

TEMPLATE_SQL="$(dirname "$LOG")/tenant-template-frozen.sql"
if (cd sites && ../env/bin/python -m "$APP.tests.tenant_template" make "$TEMPLATE_SQL"); then
  export SELLOS_TENANT_TEMPLATE=on SELLOS_TENANT_TEMPLATE_SQL="$TEMPLATE_SQL"
fi

export SELLOS_FAKE_NOW="$FAKE" SELLOS_FAKE_REAL="$(date +%s)"
export PYTHONPATH="$REPO_DIR/scripts/frozen_clock:$PYTHONPATH"
echo "=== The clock starts at $FAKE UTC ==="
export SITE APP
bash "$REPO_DIR/scripts/lib/backend_suite.sh" "$LOG" "$@"
status=$?
rm -f "$TEMPLATE_SQL"
exit "$status"
