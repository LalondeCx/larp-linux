#!/bin/bash
# Automated deterministic benchmark runner for LaLarp.
# Usage: ./tools/bench-run.sh [rt|nort] [LARP_BENCH_ROUTE=downtown|drive|""] [LARP_BENCH_MINUTES=6] [extra VAR=value...]
# Example:
#   BENCH_PROFILE=buildwatch ./tools/bench-run.sh rt LARP_BENCH_ROUTE=downtown LARP_BENCH_MINUTES=6
#   BENCH_USE_CONF=1 ./tools/bench-run.sh rt LARP_BENCH_ROUTE=downtown LARP_BENCH_MINUTES=2
set -euo pipefail
root=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
repo=${LARP_REPO:-$root/lalarp-scan}
conf=${LARP_CONF:-$HOME/.local/share/larp-proton/play-amd-pr4.conf}

rt=${1:-rt}
if [ "$rt" = "rt" ] || [ "$rt" = "nort" ]; then
  shift
else
  rt=rt
fi

LARP_DIR=""
# shellcheck disable=SC1090
[ -f "$conf" ] && . "$conf"
larp_dir=${LARP_DIR:-$root/Larp-amd-pr4}

profile=${BENCH_PROFILE:-portwatch}
if [ "${BENCH_USE_CONF:-0}" = 1 ]; then
  tag=conf
elif [ "${profile,,}" = "buildwatch" ]; then
  tag=buildwatch
else
  tag=portwatch
fi

ts=$(date +%Y%m%d-%H%M%S)
bench_dir=${LARP_BENCH_DIR:-$larp_dir/benchmark/${ts}-${rt}-${tag}}
mkdir -p "$bench_dir"
echo "Benchmark (LaLarp): Results: $bench_dir"

route=${LARP_BENCH_ROUTE:-downtown}
minutes=${LARP_BENCH_MINUTES:-6}
ground_wait=${LARP_BENCH_GROUND_WAIT:-60}

# Build default switch overrides from profile unless BENCH_USE_CONF=1.
# BENCH_USE_CONF=1 ("My Config") uses the same launch switches as play-lalarp.sh (its exec ... larp.sh play
# KEY=VALUE list), so the benchmark measures the settings the game is really played with. Without them the
# title falls back to its own saved resolution and upscaler preset.
profile_args=()
play_script=${PLAY_SCRIPT:-$root/play-lalarp.sh}
if [ "${BENCH_USE_CONF:-0}" = 1 ] && [ -f "$play_script" ]; then
  in_exec=0
  while IFS= read -r line; do
    case "$line" in
      *larp.sh*play*) in_exec=1 ;;
    esac
    [ "$in_exec" = 1 ] || continue
    set -f
    for tok in $line; do
      [[ $tok =~ ^[A-Z_][A-Z0-9_]*=[^[:space:]\\\$\`\"\']+$ ]] && profile_args+=("$tok")
    done
    set +f
    [[ $line == *\\ ]] || in_exec=0
  done < <(grep -v '^[[:space:]]*#' "$play_script")
  for kv in "${profile_args[@]}"; do export "${kv?}"; done   # bench-results.sh labels the run from these
  echo "My Config: launch switches from $(basename "$play_script"): ${profile_args[*]:-none}"
fi
if [ "${BENCH_USE_CONF:-0}" != 1 ]; then
  if [ "$tag" = "buildwatch" ]; then
    profile_args+=(LARP_RESOLUTION=2560x1440 LARP_FRAME_RATE=60 LARP_UPSCALER=fsr LARP_UPSCALER_SCALE=0.667 LARP_FRAME_GENERATION=off)
  else
    profile_args+=(LARP_RESOLUTION=3840x2160 LARP_FRAME_RATE=60 LARP_UPSCALER=fsr LARP_UPSCALER_SCALE=0.667 LARP_FRAME_GENERATION=off)
  fi
fi

# MangoHud: follow the launcher's toggle, which lives in play-lalarp.sh as `export MANGOHUD=0|1` (and the
# MANGOHUD_CONFIG line). larp.sh does not read that script, so without this a benchmark never shows the HUD.
# A MANGOHUD already set in the environment wins. The last uncommented line in the script is the one used.
if [ -z "${MANGOHUD+x}" ] && [ -f "$play_script" ]; then
  mh_val=$(grep -E '^[[:space:]]*(export[[:space:]]+)?MANGOHUD=' "$play_script" | tail -n1 | sed -E "s/^[^=]*=//; s/[\"']//g; s/[[:space:]]*(#.*)?$//")
  if [ "$mh_val" = 1 ]; then
    export MANGOHUD=1
    mh_cfg=$(grep -E '^[[:space:]]*(export[[:space:]]+)?MANGOHUD_CONFIG=' "$play_script" | tail -n1 | sed -E 's/^[^=]*=//; s/^"(.*)"[[:space:]]*$/\1/')
    [ -n "$mh_cfg" ] && [ -z "${MANGOHUD_CONFIG+x}" ] && export MANGOHUD_CONFIG="$mh_cfg"
    echo "MangoHud: on (from $(basename "$play_script"))"
  fi
fi

# Start AMD GPU telemetry sampler if available alongside the benchmark.
sampler_pid=""
if [ -x "$root/tools/sample.sh" ]; then
  LARP_PERF_DIR="$larp_dir/perf" "$root/tools/sample.sh" >/dev/null 2>&1 &
  sampler_pid=$!
fi
cleanup() {
  if [ -n "$sampler_pid" ]; then
    kill "$sampler_pid" 2>/dev/null || true
  fi
}
trap cleanup EXIT

set +e
LARP_CONF="$conf" \
LARP_BENCH_MINUTES="$minutes" \
LARP_BENCH_ROUTE="$route" \
LARP_BENCH_GROUND_WAIT="$ground_wait" \
  bash "$repo/scripts/linux/larp.sh" play \
  TRANSFER_QUEUE=1 \
  LARP_ASYNC_SUBMIT=0 \
  LARP_DSP_OVERLAP_SAVE=0 \
  LARP_BENCH="$rt" \
  LARP_BENCH_DIR="Z:${bench_dir//\//\\}" \
  LARP_BENCH_MINUTES="$minutes" \
  LARP_BENCH_ROUTE="$route" \
  LARP_BENCH_GROUND_WAIT="$ground_wait" \
  "${profile_args[@]}" \
  "$@"
code=$?
set -e

# play.log is overwritten by every launch: keep this run's copy as evidence of what was really rendered.
[ -f "$larp_dir/logs/play.log" ] && cp "$larp_dir/logs/play.log" "$bench_dir/play.log" 2>/dev/null

LARP_BENCH_MINUTES="$minutes" \
BENCH_PROFILE="$profile" \
BENCH_USE_CONF="${BENCH_USE_CONF:-0}" \
  bash "$root/tools/bench-results.sh" "$bench_dir" "$rt" "$code" "$repo" "$larp_dir"

exit "$code"
