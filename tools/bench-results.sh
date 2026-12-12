#!/bin/bash
# Generates benchmark reports for a run:
#   - bench_results.txt: summary report for comparison / PortWatch notes
#   - buildwatch_report.txt: review & benchmark summary
#   - buildwatch_benchmark.json: structured BuildWatch-compatible telemetry
# usage: bench-results.sh FOLDER rt|nort EXIT_CODE [REPO_ROOT] [RUNTIME_DIR]
set -u
dir=$1 rt=$2 code=$3 root=${4:-} larp_dir=${5:-}
declare -A s
if [ -f "$dir/bench_stats.txt" ]; then
  while IFS='=' read -r k v; do
    v=${v%$'\r'}
    [[ $k =~ ^[a-z0-9_]+$ ]] && s[$k]=$v
  done < "$dir/bench_stats.txt"
fi
get() { echo "${s[$1]:-not measured}"; }

profile=${BENCH_PROFILE:-}
profile=${profile#"${profile%%[![:space:]]*}"}
profile=${profile%"${profile##*[![:space:]]}"}
profile=${profile,,}
if [ "${BENCH_USE_CONF:-0}" = 1 ]; then
  profile="custom"
elif [ "$profile" != "buildwatch" ]; then
  profile="portwatch"
fi

if [ -f "$dir/bench_stats.txt" ]; then
  crashes="none in this run"
  played="${LARP_BENCH_MINUTES:-5} min"
  run_finished=1
else
  played="the run did not finish: fill in how long you played"
  run_finished=0
  if (( code != 0 )); then crashes="yes, the game crashed or was killed (exit code $code); see Larp-amd-pr4/logs/play.log"
  else crashes="none seen (the game was closed before the time was up)"; fi
fi

format_scale_label() {
  case "${1:-}" in
    1|1.0|1.00|native|aa) echo "Native AA (1.0)" ;;
    0.77) echo "Ultra Quality (0.77)" ;;
    0.667|0.67|quality) echo "Quality (0.67)" ;;
    0.58|0.59|balanced) echo "Balanced (0.58)" ;;
    0.5|0.50|performance) echo "Performance (0.50)" ;;
    0.333|0.33|ultra-performance) echo "Ultra Performance (0.33)" ;;
    "") echo "Default" ;;
    *) echo "scale $1" ;;
  esac
}

console_raw=${CONSOLE:-series-x}
if [ "${console_raw,,}" = "series-s" ]; then
  console_label="Xbox Series S"
else
  console_label="Xbox Series X"
fi

if [ "$profile" = "custom" ]; then
  up=${LARP_UPSCALER:-fsr}
  scale_label=$(format_scale_label "${LARP_UPSCALER_SCALE:-}")
  case "${up,,}" in
    dlss)
      fsr="NVIDIA DLSS, $scale_label"
      upscaler_bw="DLSS $scale_label"
      notes_upscaler="DLSS $scale_label"
      ;;
    fsr|"")
      fsr="AMD FSR, $scale_label"
      upscaler_bw="FSR $scale_label"
      notes_upscaler="FSR $scale_label"
      ;;
    off)
      fsr="Off (title built-in)"
      upscaler_bw="Off (title built-in)"
      notes_upscaler="Title built-in"
      ;;
    *)
      fsr="$up ($scale_label)"
      upscaler_bw="$up $scale_label"
      notes_upscaler="$up $scale_label"
      ;;
  esac
  render_desc="${LARP_RESOLUTION:-2560x1440} (configured settings)"
  fps_header="== Frame rate (${LARP_RESOLUTION:-2560x1440}) =="
  notes_res="${notes_upscaler}, ${LARP_RESOLUTION:-2560x1440}"
elif [ "$profile" = "buildwatch" ]; then
  fsr="AMD FSR, Quality (0.667)"
  upscaler_bw="FSR Quality"
  render_desc="1706x960 upscaled to a 2560x1440 output (BuildWatch 1440p profile)"
  fps_header="== Frame rate (at a 1440p output) =="
  notes_res="FSR Quality, 1440p output (BuildWatch profile)"
else
  fsr="AMD FSR, Quality (0.667)"
  upscaler_bw="FSR Quality"
  render_desc="2560x1440 upscaled to a 3840x2160 output (4K reference profile)"
  fps_header="== Frame rate (at a 4K output) =="
  notes_res="FSR Quality, 1440p to 4K"
fi

if [ -n "${s[width]:-}" ] && [ -n "${s[height]:-}" ]; then
  resolution_bw="${s[width]} × ${s[height]} output"
elif [ "$profile" = "buildwatch" ]; then
  resolution_bw="2560 × 1440 output"
elif [ "$profile" = "custom" ]; then
  out_pretty=${LARP_RESOLUTION:-2560x1440}
  out_pretty=${out_pretty/x/ × }
  resolution_bw="${out_pretty} output"
else
  resolution_bw="3840 × 2160 output"
fi

# What the game really rendered, read from this run's play.log (bench-run.sh copies it in). The labels above
# describe what was asked for; these replace them whenever the log shows the upscaler context and output size.
measured=""
if [ -f "$dir/play.log" ]; then
  measured=$(python3 -I - "$dir/play.log" <<'PY'
import re, sys
ansi = re.compile(r"\x1b\[[0-9;]*m")
ctx = re.compile(r"upscaler context made.*?max_render=(\d+)x(\d+)\s+max_upscale=(\d+)x(\d+)(?:.*?runs=\"([0-9.]+)\")?")
kind = re.compile(r'made its \w+ context upscaler="(\w+)"')
swap = re.compile(r"swap chain: (?:presenting to a window|buffers made again[^w]*)\s+width=(\d+)\s+height=(\d+)")
up, ver, r, o, pr = "", "", None, None, None
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    line = ansi.sub("", line)
    if "benchmark: done" in line:
        break
    m = ctx.search(line)
    if m:
        r = (int(m[1]), int(m[2])); o = (int(m[3]), int(m[4])); ver = m[5] or ver
        up = up or ("FSR" if "FSR:" in line else "")
        continue
    m = kind.search(line)
    if m:
        up = m[1]; continue
    m = swap.search(line)
    if m:
        pr = (int(m[1]), int(m[2]))
if r and o:
    h = round(o[1] * r[0] / o[0])
    if abs(h - r[1]) <= 16:
        r = (r[0], h)
    ratio = o[0] / r[0]
    mode = ("Native AA" if ratio < 1.05 else "Ultra Quality" if ratio < 1.4 else "Quality" if ratio < 1.6 else "Balanced" if ratio < 1.85
            else "Performance" if ratio < 2.5 else "Ultra Performance")
    pr = pr or o
    print(f"{up or 'Upscaler'}|{ver}|{mode}|{ratio:.1f}|{r[0]}|{r[1]}|{o[0]}|{o[1]}|{pr[0]}|{pr[1]}")
PY
)
fi
if [ -n "$measured" ]; then
  IFS='|' read -r m_up m_ver m_mode m_ratio m_rw m_rh m_ow m_oh m_pw m_ph <<<"$measured"
  m_name="$m_up${m_ver:+ $m_ver}"
  case "$m_up" in FSR) fsr="AMD $m_name, $m_mode (${m_ratio}×)";; DLSS) fsr="NVIDIA $m_name, $m_mode (${m_ratio}×)";; *) fsr="$m_name, $m_mode (${m_ratio}×)";; esac
  upscaler_bw="$m_name $m_mode (${m_ratio}×)"
  shown=""
  [ "${m_pw}x${m_ph}" != "${m_ow}x${m_oh}" ] && shown=", shown at ${m_pw}x${m_ph}"
  render_desc="${m_rw}x${m_rh} upscaled to ${m_ow}x${m_oh}${shown} (measured from play.log)"
  resolution_bw="${m_ow} × ${m_oh} output (rendered ${m_rw} × ${m_rh}${shown:+, shown at ${m_pw} × ${m_ph}})"
  fps_header="== Frame rate (${m_rw}x${m_rh} → ${m_ow}x${m_oh}${shown}) =="
  notes_res="$m_name $m_mode, ${m_rw}x${m_rh} → ${m_ow}x${m_oh}${shown}"
fi

fg_active=0
fg_sources=()
if [ -n "${LARP_FRAME_GENERATION:-}" ] && [ "${LARP_FRAME_GENERATION,,}" != "off" ] && [ "${LARP_FRAME_GENERATION}" != "0" ]; then
  fg_active=1
  fg_sources+=("LARP_FRAME_GENERATION=${LARP_FRAME_GENERATION}")
fi
if [ -n "${LSFGVK_PROFILE:-}" ]; then
  fg_active=1
  fg_sources+=("LSFGVK_PROFILE=${LSFGVK_PROFILE}")
fi
if (( fg_active )); then
  fg_list=$(IFS=", "; echo "${fg_sources[*]}")
  frame_gen_bw="Enabled ($fg_list)"
  fg_note="FRAME GEN ENABLED ($fg_list): comparable benchmarks normally keep frame generation off."
else
  frame_gen_bw="Disabled"
  fg_note=""
fi

if [ -f "$dir/screenshot.png" ]; then
  shot="$dir/screenshot.png (${s[width]:-?}x${s[height]:-?})"
  shot_bw="$dir/screenshot.png (${s[width]:-?}x${s[height]:-?})"
else
  shot="none saved"
  shot_bw="none saved"
fi

gpu=$(lspci 2>/dev/null | sed -nE 's/.*(VGA compatible controller|3D controller): //p' | paste -sd ';')
best_vram=0
best_card=""
for f in /sys/class/drm/card*/device/mem_info_vram_total; do
  [ -r "$f" ] || continue
  v=$(cat "$f" 2>/dev/null || echo 0)
  if [[ $v =~ ^[0-9]+$ ]] && (( v > best_vram )); then
    best_vram=$v
    best_card=$(basename "$(readlink -f "$(dirname "$f")")")
  fi
done
gpu_primary=""
if [ -n "$best_card" ]; then
  gpu_primary=$(lspci -s "$best_card" 2>/dev/null | sed -nE 's/.*(VGA compatible controller|3D controller): //p' | head -1)
fi
[ -n "$gpu_primary" ] || gpu_primary=${gpu%%;*}
if (( best_vram > 0 )); then
  vram_total_gb=$(awk -v b="$best_vram" 'BEGIN{printf "%.0f", b/1073741824}')
else
  vram_total_gb=""
fi
cpu=$(sed -nE 's/^model name\s*: //p' /proc/cpuinfo | head -1)
ram=$(awk '/MemTotal/{printf "%.0f GB", $2/1048576}' /proc/meminfo)
os=$(. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-Linux}")
kernel=$(uname -r)
ver_file=""
for cand in "$(dirname "${root:-.}")/VERSION" "${root:-.}/VERSION" "$(dirname "${larp_dir:-.}")/VERSION"; do
  if [ -f "$cand" ]; then
    ver_file=$cand
    break
  fi
done
build_ver=""
if [ -n "$ver_file" ]; then
  build_ver=$(tr -d ' \t\r\n' < "$ver_file" 2>/dev/null || true)
fi
git_ver=$(git -C "${root:-.}" log -1 --format='%h · %cs' 2>/dev/null || true)
if [ -n "$build_ver" ] && [ -n "$git_ver" ]; then
  version="v${build_ver#v} ($git_ver)"
elif [ -n "$build_ver" ]; then
  version="v${build_ver#v}"
elif [ -n "$git_ver" ]; then
  version="$git_ver"
else
  version="local build"
fi

append_line() {
  local cur=$1 add=$2
  if [ -z "$add" ]; then printf '%s' "$cur"
  elif [ -z "$cur" ]; then printf '%s' "$add"
  else printf '%s\n%s' "$cur" "$add"; fi
}

if [ -n "${s[route]:-}" ]; then
  route_skip=${s[route_skip]:-30}
  if [ "$route_skip" = 0 ]; then
    measured_note="no route warm-up is left out"
  else
    measured_note="the first ${route_skip} s of the route are left out"
  fi
  route_display=${s[route]}
  if [ "${s[route_status]:-}" = stopped ]; then
    shared_banner="INCOMPLETE: route stopped at ${s[route_stopped_at]:-?} s after start; figures are cut at the stop."
  else
    shared_banner=""
  fi
  if [ "${s[route]}" = drive ]; then
    shared_banner=$(append_line "$shared_banner" "EXPERIMENTAL: drive figures are not comparable between runs.")
  fi
elif [ "${s[route_invalid]:-0}" = 1 ] || [ "${s[route_status]:-}" = failed_after_setup ]; then
  measured_note="INVALID RUN: the route failed after setup; not comparable"
  route_display="none (route failed after setup)"
  shared_banner="INVALID RUN: route failed after setup."
elif [ "${s[route_failed]:-0}" = 1 ]; then
  measured_note="the route failed to start; timed as a normal benchmark"
  route_display="none (route failed to start)"
  shared_banner=""
else
  measured_note="the first minute is left out of runs of 2 min or more"
  route_display="none (free roam)"
  shared_banner=""
fi

pw_banner=$shared_banner
bw_banner=$shared_banner
if [ "$profile" = "custom" ]; then
  pw_banner=$(append_line "$pw_banner" "CUSTOM SETTINGS (BENCH_USE_CONF=1): user run config used.")
elif [ "$profile" = "buildwatch" ]; then
  pw_banner=$(append_line "$pw_banner" "BUILDWATCH PROFILE (BENCH_PROFILE=buildwatch): 2560x1440 output used.")
fi
if (( fg_active )); then
  pw_banner=$(append_line "$pw_banner" "$fg_note")
  bw_banner=$(append_line "$bw_banner" "$fg_note")
fi
if (( ! run_finished )); then
  bw_banner=$(append_line "$bw_banner" "INCOMPLETE: benchmark did not write bench_stats.txt (exit code $code).")
fi

rt_label=$([ "$rt" = rt ] && echo "On" || echo "Off")
rt_short=$([ "$rt" = rt ] && echo "RT on" || echo "RT off")

extra_fps_lines=""
[ -n "${s[low_01pct]:-}" ] && extra_fps_lines="0.1% low:     ${s[low_01pct]}"
if [ -n "${s[median_ms]:-}" ]; then
  ft_line="Frame times:  median ${s[median_ms]} ms, p90 ${s[p90_ms]:-?} ms, p95 ${s[p95_ms]:-?} ms, p99 ${s[p99_ms]:-?} ms, longest ${s[longest_ms]:-?} ms (>50 ms: ${s[over_50ms]:-?}, >100 ms: ${s[over_100ms]:-?})"
  extra_fps_lines=$(append_line "$extra_fps_lines" "$ft_line")
fi

pct_ok="not measured" pct_mid="not measured" pct_bad="not measured"
if [[ "${s[frames]:-}" =~ ^[0-9]+$ ]] && (( s[frames] > 0 )) && [[ "${s[over_50ms]:-}" =~ ^[0-9]+$ ]] && [[ "${s[over_100ms]:-}" =~ ^[0-9]+$ ]]; then
  read -r pct_ok pct_mid pct_bad < <(awk -v t="${s[frames]}" -v o50="${s[over_50ms]}" -v o100="${s[over_100ms]}" 'BEGIN{
    ok = t - o50; if (ok < 0) ok = 0;
    mid = o50 - o100; if (mid < 0) mid = 0;
    printf "%.1f%% %.1f%% %.1f%%", (ok/t)*100, (mid/t)*100, (o100/t)*100
  }')
fi

vram_timeline=""
if [ -n "${s[vram_points]:-}" ]; then
  IFS=',' read -r -a vp <<< "${s[vram_points]}"
  labels=("Start" "20%" "40%" "60%" "80%" "End")
  for i in "${!vp[@]}"; do
    lbl=${labels[$i]:-"#${i}"}
    item="${lbl}: ${vp[$i]} GB"
    vram_timeline="${vram_timeline:+${vram_timeline} -> }${item}"
  done
fi
[ -n "$vram_timeline" ] || vram_timeline="not measured"

cat > "$dir/bench_results.txt" <<TXT
LaLarp Benchmark Results
$pw_banner

== Build ==
Build:    LaLarp ($version)
PC:       Graphics card: ${gpu:-see lspci}
          Processor:     ${cpu:-see lscpu}
          RAM:           $ram
          System:        Linux ($os, kernel $kernel)

== Settings ==
Upscaler:     $fsr
Render:       $render_desc
Ray tracing:  $rt_label
Route:        $route_display
Route status: ${s[route_status]:-not applicable}
Route stop:   ${s[route_stopped_at]:-not stopped}${s[route_stopped_at]:+ s after start}
Frame gen:    $frame_gen_bw

== Run ==
Time played:  $played
Crashes:      $crashes

$fps_header
Average:      $(get average)
Lowest:       $(get lowest)    (slowest whole second)
Highest:      $(get highest)    (quickest whole second)
1% low:       $(get low_1pct)
${extra_fps_lines:+$extra_fps_lines
}Measured:     $(get seconds) s, $(get frames) frames ($measured_note)

== Memory ==
Video memory used:     $(get vram_gb) GB (peak, this process)
RAM used by the game:  $(get ram_gb) GB (peak working set)

== Evidence ==
Screenshot:   $shot
Notes:        ${rt_short} benchmark run (${version}): average $(get average) fps, 1% low $(get low_1pct) fps${s[low_01pct]:+, 0.1% low ${s[low_01pct]} fps} over $(get seconds) s. ${notes_res}.
TXT

cat > "$dir/buildwatch_report.txt" <<TXT
LaLarp Structured Benchmark Report
$bw_banner

== Build & Test Rig ==
Build:           LaLarp (LarpPatched)
Version:         $version
Profile:         $profile
Console profile: $console_label
GPU:             ${gpu_primary:-see lspci}${vram_total_gb:+ (${vram_total_gb} GB VRAM)}
CPU:             ${cpu:-see lscpu}
RAM:             $ram
OS / Kernel:     $os (Linux $kernel)

== Settings ==
Resolution:       $resolution_bw
Upscaling:        $upscaler_bw
Frame generation: $frame_gen_bw
Ray tracing:      $rt_label
Route:            $route_display (${s[route_status]:-not applicable}${s[route_stopped_at]:+, stopped at ${s[route_stopped_at]} s})
Measured window:  $(get seconds) s, $(get frames) frames ($measured_note)

== Performance ==
Average:      $(get average) FPS
1% Low:       $(get low_1pct) FPS
0.1% Low:     $(get low_01pct) FPS
Min Equiv:    $(get min_equiv) FPS
Lowest (1s):  $(get lowest) FPS
Highest (1s): $(get highest) FPS

== Frame-Time Stability ==
Median (p50):   $(get median_ms) ms
90th / 95th:    $(get p90_ms) / $(get p95_ms) ms
99th %ile:      $(get p99_ms) ms
Longest spike:  $(get longest_ms) ms
<= 50 ms:       $pct_ok
50-100 ms:      $pct_mid
> 50 ms count:  $(get over_50ms)
> 100 ms count: $(get over_100ms)

== Memory & VRAM Growth ==
Peak VRAM:      $(get vram_gb) GB${vram_total_gb:+ / ${vram_total_gb} GB}
Peak RAM:       $(get ram_gb) GB
VRAM curve:     $vram_timeline

== Screenshot ==
$shot_bw
TXT

bw_json_written=0
if command -v python3 >/dev/null 2>&1; then
  bw_json_written=1
  BW_DIR="$dir" \
  BW_PROFILE="$profile" \
  BW_MINUTES="${LARP_BENCH_MINUTES:-5}" \
  BW_CONSOLE="$console_label" \
  BW_GPU="${gpu_primary:-Linux GPU}" \
  BW_VRAM_TOTAL="$vram_total_gb" \
  BW_RESOLUTION="$resolution_bw" \
  BW_UPSCALER="$upscaler_bw" \
  BW_FRAME_GEN="$frame_gen_bw" \
  BW_RT="$rt_label" \
  BW_RT_SHORT="$rt_short" \
  BW_VERSION="$version" \
  BW_CPU="${cpu:-Linux CPU}" \
  BW_RAM="$ram" \
  BW_OS="$os" \
  BW_KERNEL="$kernel" \
  BW_ROUTE_DISPLAY="$route_display" \
  BW_MEASURED_NOTE="$measured_note" \
  BW_BANNER="$bw_banner" \
  BW_RUN_FINISHED="$run_finished" \
  BW_FG_ACTIVE="$fg_active" \
  BW_SHOT="$shot_bw" \
  python3 - <<'PY'
import json, math, os
from pathlib import Path

bench_dir = Path(os.environ["BW_DIR"])
stats = {}
stats_path = bench_dir / "bench_stats.txt"
if stats_path.is_file():
    for raw in stats_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if "=" in raw:
            k, v = raw.split("=", 1)
            stats[k.strip()] = v.strip()

def fnum(k):
    v = stats.get(k)
    if v is None or v == "":
        return None
    try:
        return round(float(v), 2)
    except ValueError:
        return None

def inum(k):
    v = stats.get(k)
    if v is None or v == "":
        return None
    try:
        return int(float(v))
    except ValueError:
        return None

avg = fnum("average")
low_1 = fnum("low_1pct")
low_01 = fnum("low_01pct")
min_eq = fnum("min_equiv")
lowest = fnum("lowest")
highest = fnum("highest")
median_ms = fnum("median_ms")
p90_ms = fnum("p90_ms")
p95_ms = fnum("p95_ms")
p99_ms = fnum("p99_ms")
longest_ms = fnum("longest_ms")
over_50 = inum("over_50ms")
over_100 = inum("over_100ms")
seconds = inum("seconds")
frames = inum("frames")
vram_gb = fnum("vram_gb")
ram_gb = fnum("ram_gb")
minutes = int(os.environ["BW_MINUTES"])
try:
    vram_total = int(os.environ["BW_VRAM_TOTAL"]) if os.environ["BW_VRAM_TOTAL"] else None
except ValueError:
    vram_total = None

warnings = [w.strip() for w in os.environ["BW_BANNER"].splitlines() if w.strip()]
valid = (
    os.environ["BW_RUN_FINISHED"] == "1"
    and os.environ["BW_FG_ACTIVE"] == "0"
    and stats.get("route_invalid") != "1"
    and stats.get("route_status") not in {"stopped", "failed_after_setup"}
    and stats.get("route") != "drive"
)

bars = []
if avg is not None:
    bars.append({"label": "Avg FPS", "value": avg})
if low_1 is not None:
    bars.append({"label": "1% Low", "value": low_1})
if low_01 is not None:
    bars.append({"label": "0.1% Low", "value": low_01})
if min_eq is not None:
    bars.append({"label": "Min Equiv", "value": min_eq})
elif lowest is not None:
    bars.append({"label": "Min (1s)", "value": lowest})

footer_left = " · ".join(
    p for p in (
        f"{frames:,} total frames" if frames is not None else None,
        f"Max {highest:.1f} FPS" if highest is not None else None,
    ) if p
) or "Not measured"

frame_time = {}
if frames is not None:
    frame_time["totalFrames"] = frames
    frame_time["subtitle"] = f"{frames:,} frames · {seconds}s" if seconds is not None else f"{frames:,} frames"
for src_k, dst_k in (("median_ms", "medianMs"), ("p90_ms", "p90Ms"), ("p95_ms", "p95Ms"), ("p99_ms", "p99Ms"), ("over_50ms", "over50Ms"), ("over_100ms", "over100Ms"), ("longest_ms", "longestMs")):
    val = fnum(src_k) if src_k.endswith("_ms") else inum(src_k)
    if val is not None:
        frame_time[dst_k] = val

vram_growth = None
raw_pts = stats.get("vram_points", "").strip()
if raw_pts:
    vals = []
    for item in raw_pts.split(","):
        try:
            vals.append(round(float(item.strip()), 2))
        except ValueError:
            pass
    if vals:
        labels = ["Start", "20%", "40%", "60%", "80%", "End"]
        pts = [{"label": labels[i] if i < len(labels) else f"#{i}", "gb": v} for i, v in enumerate(vals)]
        peak_ref = max(vals + ([vram_gb] if vram_gb is not None else []))
        budget = vram_total if vram_total is not None else int(math.ceil(peak_ref))
        min_y = max(0, int(math.floor(min(vals) - 1)))
        max_y = max(budget, int(math.ceil(peak_ref + 1)))
        dur_label = f"{seconds}s" if seconds is not None else f"{minutes}-minute"
        vram_growth = {
            "subtitle": f"Dedicated VRAM over the {dur_label} run ({budget} GB total).",
            "minY": min_y,
            "maxY": max_y,
            "budgetGb": budget,
            "points": pts,
        }

if not valid:
    verdict = "Incomplete / Non-Comparable"
elif avg is not None and avg >= 30.0 and (low_1 is None or low_1 >= 20.0):
    verdict = "Playable (30+ FPS Target Met)"
elif avg is not None and avg >= 20.0:
    verdict = "Experimental – Playable"
else:
    verdict = "In-World / Sub-20 FPS"

gpu = os.environ["BW_GPU"]
gpu_spec = f"{gpu} ({vram_total} GB)" if vram_total is not None and f"{vram_total} GB" not in gpu else gpu
payload = {
    "title": f"LaLarp – the game {minutes}-Minute Benchmark ({os.environ['BW_RT_SHORT']})",
    "verdict": verdict,
    "specs": {
        "consoleProfile": os.environ["BW_CONSOLE"],
        "gpu": gpu_spec,
        "resolution": os.environ["BW_RESOLUTION"],
        "upscaling": os.environ["BW_UPSCALER"],
        "frameGen": os.environ["BW_FRAME_GEN"],
        "rayTracing": os.environ["BW_RT"],
    },
    "performance": {
        "targetFps": 30,
        "bars": bars,
        "footerLeft": footer_left,
        "footerRight": f"LaLarp {os.environ['BW_VERSION']} · {os.environ['BW_ROUTE_DISPLAY']}",
    },
    "frameTime": frame_time,
    "note": (
        f"Test system: {os.environ['BW_CPU']}, {os.environ['BW_RAM']}, {gpu_spec}, {os.environ['BW_OS']} (Linux {os.environ['BW_KERNEL']}). "
        f"{os.environ['BW_CONSOLE']} profile, {os.environ['BW_RESOLUTION']}, {os.environ['BW_UPSCALER']}, Frame Gen {os.environ['BW_FRAME_GEN']}, Ray Tracing {os.environ['BW_RT']}. "
        f"LaLarp {os.environ['BW_VERSION']}, route: {os.environ['BW_ROUTE_DISPLAY']}."
    ),
    "meta": {
        "source": "LaLarp (LarpPatched)",
        "version": os.environ["BW_VERSION"],
        "profile": os.environ["BW_PROFILE"],
        "valid": valid,
        "warnings": warnings,
        "route": stats.get("route", "none"),
        "routeStatus": stats.get("route_status", "not applicable"),
        "cpu": os.environ["BW_CPU"],
        "ram": os.environ["BW_RAM"],
        "os": os.environ["BW_OS"],
        "kernel": os.environ["BW_KERNEL"],
        "peakVramGb": vram_gb,
        "peakRamGb": ram_gb,
        "lowestFps": lowest,
        "highestFps": highest,
        "screenshot": os.environ["BW_SHOT"],
    },
}
if vram_growth is not None:
    payload["vramGrowth"] = vram_growth

(bench_dir / "buildwatch_benchmark.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

# Upsert summary row into <benchmark_root>/history.csv for persistent CLI/GUI history.
import csv
hist_csv = bench_dir.parent / "history.csv"
csv_fields = [
    "run_id", "version", "profile", "route", "route_status", "resolution",
    "upscaling", "ray_tracing", "frame_gen", "seconds", "frames",
    "avg_fps", "low_1pct_fps", "low_01pct_fps", "min_equiv_fps",
    "lowest_1s_fps", "highest_1s_fps", "median_ms", "p90_ms", "p95_ms",
    "p99_ms", "longest_ms", "over_50ms", "over_100ms",
    "peak_vram_gb", "peak_ram_gb", "valid", "verdict",
]
new_row = {
    "run_id": bench_dir.name,
    "version": os.environ["BW_VERSION"],
    "profile": os.environ["BW_PROFILE"],
    "route": stats.get("route", "none"),
    "route_status": stats.get("route_status", "not applicable"),
    "resolution": os.environ["BW_RESOLUTION"],
    "upscaling": os.environ["BW_UPSCALER"],
    "ray_tracing": os.environ["BW_RT"],
    "frame_gen": os.environ["BW_FRAME_GEN"],
    "seconds": "" if seconds is None else str(seconds),
    "frames": "" if frames is None else str(frames),
    "avg_fps": "" if avg is None else str(avg),
    "low_1pct_fps": "" if low_1 is None else str(low_1),
    "low_01pct_fps": "" if low_01 is None else str(low_01),
    "min_equiv_fps": "" if min_eq is None else str(min_eq),
    "lowest_1s_fps": "" if lowest is None else str(lowest),
    "highest_1s_fps": "" if highest is None else str(highest),
    "median_ms": "" if median_ms is None else str(median_ms),
    "p90_ms": "" if p90_ms is None else str(p90_ms),
    "p95_ms": "" if p95_ms is None else str(p95_ms),
    "p99_ms": "" if p99_ms is None else str(p99_ms),
    "longest_ms": "" if longest_ms is None else str(longest_ms),
    "over_50ms": "" if over_50 is None else str(over_50),
    "over_100ms": "" if over_100 is None else str(over_100),
    "peak_vram_gb": "" if vram_gb is None else str(vram_gb),
    "peak_ram_gb": "" if ram_gb is None else str(ram_gb),
    "valid": "1" if valid else "0",
    "verdict": verdict,
}
existing_rows = []
if hist_csv.is_file():
    try:
        with hist_csv.open("r", encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                if r.get("run_id") and r.get("run_id") != bench_dir.name:
                    existing_rows.append(r)
    except OSError:
        existing_rows = []
rows_out = [new_row] + existing_rows
rows_out.sort(key=lambda r: r.get("run_id", ""), reverse=True)
tmp_csv = hist_csv.with_suffix(".csv.tmp")
with tmp_csv.open("w", encoding="utf-8", newline="") as fh:
    writer = csv.DictWriter(fh, fieldnames=csv_fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows_out)
tmp_csv.replace(hist_csv)
PY
fi

echo "Benchmark results: $dir/bench_results.txt"
echo "BuildWatch report: $dir/buildwatch_report.txt"
if (( bw_json_written )); then
  echo "BuildWatch JSON:   $dir/buildwatch_benchmark.json"
fi
