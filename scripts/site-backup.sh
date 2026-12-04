#!/usr/bin/env bash
# site-backup.sh: back up every tenant site, prune old backups and restore one site (SOS-P1-14).
#
#   scripts/site-backup.sh backup  [--local-folder DIR]
#   scripts/site-backup.sh prune   [--local-folder DIR] [--days 30]
#   scripts/site-backup.sh restore [--local-folder DIR] <site or tenant id> <new tenant id> [--stamp S]
#
# Without --local-folder the store is Spaces, with its keys from SELLOS_SPACES_KEY, SELLOS_SPACES_SECRET,
# SELLOS_SPACES_BUCKET and SELLOS_SPACES_REGION (SELLOS_SPACES_ENDPOINT is optional). They are never
# printed, logged or written. A restore makes a new tenant site and never overwrites one; run it on the
# staging bench to prove a backup. Exit 3 when the Spaces keys or the provisioner password are missing.
set -euo pipefail

BENCH_DIR="${SELLOS_BENCH_DIR:-$HOME/iespl-bench}"
TENANT_PY="${SELLOS_TENANT_PYTHON:-$BENCH_DIR/env/bin/python}"

export SELLOS_BENCH_DIR="$BENCH_DIR"
exec "$TENANT_PY" -m sellos.provisioning.backups "$@"
