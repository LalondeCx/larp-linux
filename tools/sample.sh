#!/bin/bash
# Samples the AMD card's load, memory controller load, power and clocks twice a
# second while larp.exe runs, into Larp-amd-pr4/perf/samples-<start>.csv (UTC
# timestamps, as in logs/play.log). Start it before or during a run: it waits
# for larp.exe, prints SESSION_START with the file's name, and ends with
# SESSION_END when larp.exe exits. tools/analyze.py reads this alongside the log.
set -u
root=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
out_base=${LARP_PERF_DIR:-$root/Larp-amd-pr4/perf}
if [ ! -d "$(dirname "$out_base")" ] && [ -n "${LARP_DIR:-}" ]; then
  out_base=$LARP_DIR/perf
fi

dev=
for d in /sys/class/drm/card*/device; do
  if [ "$(cat "$d/vendor" 2>/dev/null)" = "0x1002" ] && [ -r "$d/gpu_busy_percent" ]; then
    dev=$d
    break
  fi
done
if [ -z "$dev" ]; then
  echo "no AMD card with gpu_busy_percent under /sys/class/drm" >&2
  exit 1
fi
hw=$(echo "$dev"/hwmon/hwmon* | awk '{print $1}')
mkdir -p "$out_base"

until pgrep -f 'larp\.exe' >/dev/null 2>&1; do sleep 2; done
out=$out_base/samples-$(date +%Y%m%d-%H%M%S).csv
echo "SESSION_START $out"
echo "utc,gpu_busy,mem_busy,power_w,sclk_mhz,mclk_mhz" > "$out"
while pgrep -f 'larp\.exe' >/dev/null 2>&1; do
  gpu_busy=$(cat "$dev/gpu_busy_percent" 2>/dev/null || echo 0)
  mem_busy=$(cat "$dev/mem_busy_percent" 2>/dev/null || echo 0)
  power_uW=$(cat "$hw/power1_average" 2>/dev/null || cat "$hw/power1_input" 2>/dev/null || echo 0)
  sclk_hz=$(cat "$hw/freq1_input" 2>/dev/null || echo 0)
  mclk_hz=$(cat "$hw/freq2_input" 2>/dev/null || echo 0)
  printf '%s,%s,%s,%s,%s,%s\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%S.%3N)" \
    "$gpu_busy" "$mem_busy" \
    "$(( power_uW / 1000000 ))" \
    "$(( sclk_hz / 1000000 ))" \
    "$(( mclk_hz / 1000000 ))" >> "$out"
  sleep 0.5
done
echo "SESSION_END $out $(wc -l < "$out") samples"
