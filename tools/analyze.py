#!/usr/bin/env python3
"""Summarises one LaLarp test run: the game log's `larp_gpu::host:` 1 s windows
(or `stats: frame` lines), `long frame` (>=50 ms) breakdown lines, and the GPU
sampler's CSV between `start` (UTC ISO prefix or full timestamp) and the end of
gameplay (last frame window with draws > 1000).

Usage: analyze.py <log> [samples.csv] [start UTC]
"""

from __future__ import annotations

import csv
import re
import statistics as st
import sys

if len(sys.argv) < 2:
    sys.exit("Usage: analyze.py <log> [samples.csv] [start UTC]")

log_path = sys.argv[1]
samples_path = sys.argv[2] if len(sys.argv) >= 3 and sys.argv[2] != "-" else None
start = sys.argv[3] if len(sys.argv) >= 4 else ""

ansi = re.compile(r"\x1b\[[0-9;]*[mK]")
host_re = re.compile(
    r"INFO\s+larp_gpu::host:\s+"
    r"(?P<fps>[0-9.]+)\s+fps,\s+(?P<frame_ms>[0-9.]+)\s+ms/frame\s+"
    r"\((?P<preparing_ms>[0-9.]+)\s+ms preparing:\s+copies\s+(?P<copy_ms>[0-9.]+)\s+ms\s+(?P<copy_mb>[0-9.]+)\s+MB;\s+"
    r"(?P<gpu_wait_ms>[0-9.]+)\s+ms on the GPU;\s+(?P<copy_back_ms>[0-9.]+)\s+ms copying back\s+(?P<copy_back_mb>[0-9.]+)\s+MB\),\s+"
    r"(?P<draws>[0-9.]+)\s+draws/frame;\s+dropped per frame:\s+(?P<dropped>[0-9.]+)"
)
stats_frame_re = re.compile(r"INFO\s+stats:\s+frame\s+")
long_frame_re = re.compile(r"long frame\b")
kv = re.compile(r"(\w+)=([-0-9.]+)")

frames: list[tuple[str, dict[str, float]]] = []
long_frames: list[tuple[str, dict[str, float]]] = []
residency: list[str] = []

with open(log_path, errors="replace") as f:
    for line in f:
        line = ansi.sub("", line)
        ts = line[:27].strip()
        if start and ts < start:
            continue
        m = host_re.search(line)
        if m:
            frames.append((ts, {k: float(v) for k, v in m.groupdict().items()}))
            continue
        if stats_frame_re.search(line):
            frames.append((ts, {k: float(v) for k, v in kv.findall(line)}))
            continue
        if long_frame_re.search(line):
            d = {k: float(v) for k, v in kv.findall(line)}
            if d:
                long_frames.append((ts, d))
            continue
        if "page residency:" in line:
            residency.append(line.strip())

frames = [(t, d) for t, d in frames if d.get("draws", 0.0) > 1000.0]
if not frames:
    sys.exit("no gameplay frame windows (draws > 1000) found")

eff_start = start or frames[0][0]
end = frames[-1][0]
long_frames = [(t, d) for t, d in long_frames if eff_start <= t <= end]


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p * len(xs)))]


fps = [d["fps"] for _, d in frames]
print(f"window {eff_start} .. {end}  ({len(frames)} frame windows)")
print(f"fps mean {st.mean(fps):.1f}  median {st.median(fps):.1f}  worst-10% window {pct(fps, 0.1):.1f}")
for k in ("frame_ms", "gpu_wait_ms", "preparing_ms", "copy_ms", "draws", "dropped"):
    v = [d[k] for _, d in frames if k in d]
    if v:
        print(f"{k:13s} mean {st.mean(v):8.2f}  median {st.median(v):8.2f}")

if long_frames:
    ms_vals = [d["ms"] for _, d in long_frames if "ms" in d]
    over60 = sum(1 for v in ms_vals if v >= 60.0)
    over80 = sum(1 for v in ms_vals if v >= 80.0)
    over100 = sum(1 for v in ms_vals if v >= 100.0)
    print(
        f"long frames (>=50ms): count={len(long_frames)} longest={max(ms_vals):.1f} ms "
        f"(>=60ms: {over60}, >=80ms: {over80}, >=100ms: {over100})"
    )

if samples_path:
    rows: list[dict[str, float]] = []
    with open(samples_path) as f:
        for r in csv.DictReader(f):
            u = r["utc"]
            if eff_start[:23] <= u <= end[:23]:
                rows.append({k: float(v) for k, v in r.items() if k != "utc"})
    if rows:
        for k in ("gpu_busy", "mem_busy", "power_w", "sclk_mhz", "mclk_mhz"):
            v = [r[k] for r in rows]
            print(f"sysfs {k:9s} mean {st.mean(v):7.1f}  median {st.median(v):7.1f}  ({len(v)} samples)")
    else:
        print("sysfs: no overlapping samples in time window")

print("fps by draws per frame:")
bands: dict[int, list[float]] = {}
for _, d in frames:
    b = int(d["draws"] // 2000) * 2
    bands.setdefault(b, []).append(d["fps"])
for b in sorted(bands):
    print(f"  {b}-{b + 2}k draws: {st.median(bands[b]):5.1f} fps ({len(bands[b])} windows)")

print("per window (up to last 40): time fps gpu_wait_ms draws")
for t, d in frames[-40:]:
    print(f"  {t[11:19]} {d['fps']:6.1f} {d.get('gpu_wait_ms', 0.0):6.2f} {d['draws']:8.0f}")
if residency:
    print("last page residency:", residency[-1][:400])
