#!/usr/bin/env bash
# refresh-demo.sh: bring the demo sites up to the code that is on disk, so a finished task can be seen
# (SOS-LOOP). The build loop runs it after every task it pushes. Safe to repeat. Never touches
# sellos_test.localhost, port 8000, 8002 or 8004, and never drops a site or data.
#
#   1. bench migrate on each demo site (inside the shared bench gate lock)
#   2. npm run build in the frontend folder (bench build alone does not build the Vue app into
#      sellos/public/frontend and sellos/www/sellos.html)
#   3. bench clear-cache on each demo site
#   4. restart the demo server on 8006 (LaunchAgent com.sellos.demo). A server started before the code
#      landed answers 403 for a method it never loaded, which the Campaign forms page showed.
#
# A step that fails stops the script with a non zero exit and a line saying which. The loop logs it,
# sends it to Telegram and goes on.
set -euo pipefail

BENCH_DIR="${SELLOS_BENCH_DIR:-$HOME/iespl-bench}"
# The app the bench runs. A copy of the repo elsewhere is not what the demo server serves.
APP_DIR="${SELLOS_APP_DIR:-$BENCH_DIR/apps/sellos}"
SITES="${SELLOS_DEMO_SITES:-sellos_tenant_democontrol.localhost sellos_tenant_demobom.localhost sellos_tenant_demoamd.localhost}"
LABEL="com.sellos.demo"
DOMAIN="gui/$(id -u)"
LOCK_HELPER="${SELLOS_GATE_LOCK_HELPER:-$HOME/iespl-baseline/bench-gate-lock.sh}"

for site in $SITES; do
  case "$site" in
    sellos_tenant_demo*.localhost) ;;
    *) echo "refresh-demo: refusing site $site (only sellos_tenant_demo*.localhost)" >&2; exit 2 ;;
  esac
done

step() { echo "=== refresh-demo: $* ($(date '+%H:%M:%S')) ==="; }
fail() { echo "refresh-demo FAILED at: $1" >&2; exit 1; }

# The lock (/tmp/iespl-bench-heavy.lock.d) is held for the migrations only: the heavy segment two loops
# must not run at once.
LOCKED=0
if [ -f "$LOCK_HELPER" ]; then
  # shellcheck disable=SC1090
  source "$LOCK_HELPER"
  bench_gate_acquire "sellos-refresh-demo" || fail "waiting for the bench lock"
  LOCKED=1
fi

step "migrate"
for site in $SITES; do
  (cd "$BENCH_DIR" && bench --site "$site" migrate) || fail "migrate $site"
done
if [ "$LOCKED" = 1 ]; then bench_gate_release; LOCKED=0; fi

step "build the web app"
(
  cd "$APP_DIR/frontend"
  [ -d node_modules ] || npm ci
  npm run build
) || fail "npm run build"

step "clear cache"
for site in $SITES; do
  (cd "$BENCH_DIR" && bench --site "$site" clear-cache) || fail "clear-cache $site"
done

step "restart the demo server"
if launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1; then
  launchctl kickstart -k "$DOMAIN/$LABEL" || fail "restart $LABEL"
else
  fail "the demo server $LABEL is not loaded (scripts/demo.sh start loads it)"
fi

# The server answers again before the script ends, so the next look finds it.
for _ in $(seq 1 30); do
  if curl -s -o /dev/null -H "Host: sellos_tenant_demobom.localhost" http://127.0.0.1:8006/login; then
    step "done"
    exit 0
  fi
  sleep 1
done
fail "the demo server did not answer on 8006"
