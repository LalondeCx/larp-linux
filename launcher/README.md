# LaLarp Launcher

> Built on the GUI base of [VIctory-xmem](https://github.com/lobomfz/VIctory-xmem) by Tim van Oudheusden (`GPL-3.0-or-later`).

Native GNOME / Libadwaita desktop launcher for your local **LaLarp (`LarpPatched`)** workspace (`lalarp-scan` + `Larp-amd-pr4`).

LaLarp Launcher delegates directly to your workspace scripts (`./play-lalarp.sh`, `lalarp-scan/scripts/linux/larp.sh`, `build.sh`, `build-vkd3d.sh`, `build-radv.sh`, `tools/bench-run.sh`, `mods/discord_rpc/build-linux.sh`) while safely editing `play-lalarp.sh`, `play-amd-pr4.conf`, `Larp-amd-pr4/options.ini`, `Larp-amd-pr4/data/<title_id>/settings.ini`, and `Larp-amd-pr4/bindings.ini` in place without losing comments or formatting.

## Launch

Run directly on host Python 3 (GTK 4 / Libadwaita):

```sh
./launch-gui.sh
```

### Direct Play (`--play`)

To boot straight into the game without opening the launcher window:

```sh
./launch-gui.sh --play
```

Optional companion flags with `--play`:

- `--no-gamescope` — bypass saved Gamescope settings for this launch.
- `--repo /path/to/LarpPatched` — use a specific workspace instead of the saved path.
- `--dry-run` — print the resolved host command and exit without launching.
- Trailing `KEY=VALUE` arguments (for example `LARP_FRAME_RATE=40` or `CONSOLE=series-s`) are forwarded to `larp.sh play`.

## Features

1. **Play & Status (`dashboard`)**
   - Hero launch card with active `VERSION` + git commit, hardware/driver badge, **Quick Launch Toggles** (Resolution, FPS Cap, Upscaler, MangoHud, Discord RPC, Transfer Queue), and Play/Stop controls.
   - **Last Session Telemetry** parsed from `Larp-amd-pr4/logs/play.log` (avg/median FPS, frame time, GPU wait, draws/frame, long frames `>= 50 ms`).
   - **Runtime Readiness** checks for `TITLE_EXE`, Proton prefix & `vkd3d-proton`, `larp.exe` & `larp_pages.so`, patched RADV, and shader/pipeline caches.
   - Live streaming output and `play.log` tail viewer + one-click **Diagnostic Report** (`Larp-amd-pr4/diagnostics/lalarp-diagnostic-*.txt`) and `larp.exe zip-logs`.
2. **Benchmarks (`benchmark`)**
   - Runs `tools/bench-run.sh` with **My Config**, **BuildWatch 1440p**, or **PortWatch 4K** profiles, live 1 Hz GPU telemetry sparklines, interactive FPS/frame-time/VRAM/power graphs, run comparison, screenshot viewer, and BuildWatch JSON/CSV/Markdown exports.
3. **LaLarp Settings (`settings`)**
   - Searchable plain-English editor across **Launch & Runtime** (`play-lalarp.sh` & `play-amd-pr4.conf`), **Layer Options** (`options.ini`), **In-Game Graphics** (`data/<title_id>/settings.ini`), and **Controls** (`bindings.ini`) with non-destructive comment-preserving saves.
4. **Gamescope (`gamescope`)**
   - Wraps `./play-lalarp.sh` in Valve's `gamescope` compositor with presets, HDR/VRR/FSR options, and live command preview.
5. **Build & Toolchain (`prepare`)**
   - Shows `VERSION`, `Larp-amd-pr4/BUILD.txt`, and `lalarp-scan` branch/SHA; runs `build.sh --install` (release or `--diag`), `larp.sh init`, `build-vkd3d.sh`, `build-radv.sh`, and `mods/discord_rpc/build-linux.sh`; and lets you inspect or switch between `larp.exe.*` binaries in `Larp-amd-pr4/bin/`.
6. **Shaders & Cache (`cache`)**
   - Inspects `cache/shaders/`, `cache/images/`, `cache/dstorage/`, `cache/pipelines/blobs-*`, `created-shaders.bin`, `created-pipelines.bin`, `drawn-pipelines.txt`, and `dispatched-pipelines.txt`, with **Warm Blobs (`LARP_WARM_BLOBS=1`)**, **Preload Pipelines (`LARP_PRELOAD=1`)**, and safe active-protected pruning of old blob folders.
7. **Hardware & Tuning (`hardware`)**
   - Detects GPU/architecture (RDNA 2/3/4, NVIDIA, Intel), VRAM, ReBAR, CPU/X3D, RAM, display, and `powerprofilesctl` CPU power governor, offering opt-in LaLarp recommendations.

8. **Upkeep & Backups (`workspace`)**
   - **Build line** card: `VERSION`, `Larp-amd-pr4/BUILD.txt` commit/branch/date, a warning when `lalarp-scan` HEAD is not the installed build, a benchmark avg-FPS trend, and Patch/Minor/Major `VERSION` bumps (with confirmation) following the AGENTS.md policy.
   - **Upstream Sync**: runs `maintenance/upstream-status.sh` (`--no-fetch` or fetch) with live output.
   - **Merge Queue** parsed from `maintenance/MERGE-QUEUE.md` (tested / queued / inactive / declined / dropped).
   - **Install History & Rollback** timeline from `maintenance/RESTORE-*.md`, marking the installed build.
   - **Save Backups**: lists `backups/*` and copies `Larp-amd-pr4/data` into a new `backups/<label>-<date>/` (never overwrites).
   - **Mods** under `mods/` with build status and Rebuild, plus the other planning notes in `maintenance/`.

## Visual Design

The "Dusk" theme (`data/ui/style.css.txt`) uses ink-indigo surfaces, an ultraviolet → magenta signature gradient, mint for healthy state and amber for attention, with JetBrains Mono for numbers and identifiers. It prefers dark but follows a desktop forced to light. Colours live in the `--lalarp-*` custom properties at the top of the stylesheet.

## Running Unit Tests

```sh
PYTHONPATH=launcher python3 -m unittest discover -s launcher/tests -v
```
