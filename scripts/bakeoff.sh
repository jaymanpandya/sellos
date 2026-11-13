#!/usr/bin/env bash
# bakeoff.sh: the Hinglish voice bake-off (SOS-N21A).
#
#   scripts/bakeoff.sh --fake --audio DIR --reference TSV --out DIR   # fake providers, no network, no keys
#   scripts/bakeoff.sh --live                                         # real providers; Jayman runs it
#
# --live refuses to start when standard input is not a terminal, so the build loop's agent cannot run
# it. It reads the recordings in ~/iespl-baseline/bakeoff/audio and reference.tsv, writes transcripts,
# scores, latencies and audio to ~/iespl-baseline/bakeoff/out, and results.md and rating-sheet.md to
# docs/bakeoff. Keys come only from the macOS Keychain (sellos_sarvam_key, sellos_deepgram_key,
# sellos_elevenlabs_key), stored once with: security add-generic-password -a "$USER" -s <name> -w
set -euo pipefail

BENCH_DIR="${SELLOS_BENCH_DIR:-$HOME/iespl-bench}"
BAKEOFF_PY="${SELLOS_BAKEOFF_PYTHON:-$BENCH_DIR/env/bin/python}"
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

for arg in "$@"; do
  if [ "$arg" = "--live" ] && ! [ -t 0 ]; then
    echo "Refusing to run --live: standard input is not a terminal. The live run is for a person at a terminal." >&2
    exit 2
  fi
done

cd "$APP_DIR"
exec "$BAKEOFF_PY" -m sellos.voice.bakeoff "$@"
