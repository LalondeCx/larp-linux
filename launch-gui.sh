#!/bin/bash
# Launches LaLarp directly on host Python 3 (GTK 4 / Libadwaita).
set -euo pipefail
root=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
export PYTHONPATH="$root/launcher${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m victory_launcher "$@"
