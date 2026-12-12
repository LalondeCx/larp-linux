#!/bin/bash
# Summarise in-world frame statistics from a LaLarp run log.
# Usage: tools/session-fps.sh [LOG] [MIN_DRAWS]
# Larp-amd-pr4/logs/play.log logs 1 s `larp_gpu::host:` lines. Menus and
# loading are left out by the draws threshold; use 0 to include every sample.
set -euo pipefail
root=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
log=${1:-$root/Larp-amd-pr4/logs/play.log}
min=${2:-2000}
if [ ! -f "$log" ]; then
  echo "no log: $log" >&2
  exit 1
fi
sed -r 's/\x1B\[[0-9;]*[mK]//g' "$log" | awk -v min="$min" '
/INFO larp_gpu::host: .* fps, .* draws\/frame/ {
  fps = ms = prep = copy = gpuw = draws = 0
  if (match($0, /([0-9.]+) fps, ([0-9.]+) ms\/frame/, a)) { fps = a[1] + 0; ms = a[2] + 0 }
  if (match($0, /\(([0-9.]+) ms preparing: copies ([0-9.]+) ms [^;]+; ([0-9.]+) ms on the GPU/, b)) {
    prep = b[1] + 0; copy = b[2] + 0; gpuw = b[3] + 0
  }
  if (match($0, /([0-9.]+) draws\/frame/, c)) { draws = c[1] + 0 }
  if (draws < min) next
  n++
  sum_fps += fps
  sum_ms += ms
  sum_prep += prep
  sum_copy += copy
  sum_gpu += gpuw
  values[n] = fps
  if (n == 1 || fps < low) low = fps
  if (fps > high) high = fps
  next
}
/stats: frame/ {
  fps = ms = prep = copy = gpuw = draws = 0
  for (i = 1; i <= NF; i++) {
    split($i, kv, "=")
    if (kv[1] == "fps") fps = kv[2] + 0
    else if (kv[1] == "frame_ms") ms = kv[2] + 0
    else if (kv[1] == "preparing_ms") prep = kv[2] + 0
    else if (kv[1] == "copy_ms") copy = kv[2] + 0
    else if (kv[1] == "gpu_wait_ms") gpuw = kv[2] + 0
    else if (kv[1] == "draws") draws = kv[2] + 0
  }
  if (draws < min) next
  n++
  sum_fps += fps
  sum_ms += ms
  sum_prep += prep
  sum_copy += copy
  sum_gpu += gpuw
  values[n] = fps
  if (n == 1 || fps < low) low = fps
  if (fps > high) high = fps
}
END {
  if (!n) {
    print "no samples with draws >= " min > "/dev/stderr"
    exit 1
  }
  for (i = 1; i <= n; i++)
    for (j = i + 1; j <= n; j++)
      if (values[j] < values[i]) {
        t = values[i]; values[i] = values[j]; values[j] = t
      }
  median = (n % 2) ? values[(n + 1) / 2] : (values[n / 2] + values[n / 2 + 1]) / 2
  printf "samples=%d avg_fps=%.1f median_fps=%.1f avg_frame_ms=%.1f min_fps=%.1f max_fps=%.1f avg_preparing_ms=%.1f avg_copy_ms=%.1f avg_gpu_wait_ms=%.1f\n", \
    n, sum_fps / n, median, sum_ms / n, low, high, sum_prep / n, sum_copy / n, sum_gpu / n
}'
