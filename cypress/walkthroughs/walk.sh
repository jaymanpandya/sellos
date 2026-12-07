#!/usr/bin/env bash
# Run one story, or all of them, on the demo sites. Usage:
#   cypress/walkthroughs/walk.sh <story|all> [slow|fast] [phone]
# WALK_SPEED=slow is the film (real pace), fast is for checking (no delays). A third word "phone" shows a
# 390 px wide screen. Output (MP4, transcript, index page) goes to ~/iespl-baseline/walkthroughs/.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
STORY="${1:-}"
SPEED="${2:-${WALK_SPEED:-slow}}"
VIEW="${3:-${WALK_VIEWPORT:-desktop}}"
[ -n "$STORY" ] || { echo "Usage: walk.sh <story|all> [slow|fast] [phone]" >&2; exit 2; }
case "$SPEED" in slow | fast) ;; *) echo "Speed is slow or fast." >&2; exit 2 ;; esac
case "$VIEW" in desktop | phone) ;; *) echo "The screen is desktop or phone." >&2; exit 2 ;; esac

CYPRESS="${CYPRESS_BIN:-$HOME/iespl-bench/apps/frappe/node_modules/.bin/cypress}"
export WALK_SPEED="$SPEED" WALK_VIEWPORT="$VIEW"
export WALK_OUT="${WALK_OUT:-$HOME/iespl-baseline/walkthroughs}"

if [ "$STORY" = "all" ]; then
  specs=("$HERE"/stories/story*.cy.js)
else
  specs=("$HERE/stories/$STORY.cy.js")
fi

status=0
for spec in "${specs[@]}"; do
  [ -f "$spec" ] || { echo "No story $spec" >&2; exit 2; }
  name="$(basename "$spec" .cy.js)"
  # The company site of the story comes from its data file. The rule is the same as in the Cypress
  # config: only sellos_tenant_demo<id>.localhost on port 8006.
  site="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['site'])" "$HERE/stories/$name.json")"
  [[ "$site" =~ ^demo[a-z0-9]*$ ]] || { echo "Refusing site '$site' in $name.json." >&2; exit 2; }
  export CYPRESS_baseUrl="http://sellos_tenant_${site}.localhost:8006"
  echo "== $name on $CYPRESS_baseUrl ($SPEED, $VIEW)"
  (cd "$ROOT" && "$CYPRESS" run --headless --browser chrome \
    --config-file cypress/walkthroughs/cypress.config.js --project . \
    --spec "cypress/walkthroughs/stories/$name.cy.js") || status=1
done

node "$HERE/tools/build-index.js" || status=1
exit "$status"
