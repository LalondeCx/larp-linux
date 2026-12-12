"""LaLarp-native configuration, binary variant manager, and play.log analyzer (pure stdlib).

Handles all real LarpPatched configuration files non-destructively:
- `play-lalarp.sh` (MangoHud, Discord RPC `RPC_APP_ID`, trailing `exec ... larp.sh play KEY=VAL` switches)
- `play-amd-pr4.conf` / `$LARP_CONF` (`TITLE_EXE`, `PROTON`, `CONSOLE`, `FRAME_RATE`, `TRANSFER_QUEUE`, etc.)
- `Larp-amd-pr4/options.ini` (`frame_rate`, `stream_budget`, `wave_lanes`, `darner_mouse`, `fsr_fg_version`, `gpu_debug`, `heap_first_lane`)
- `Larp-amd-pr4/data/<title_id>/settings.ini` (`[picture]`, `[untested]`, `[layer]`)
- `Larp-amd-pr4/bindings.ini` (Darner 1:1 mouse & keyboard controls)
- `Larp-amd-pr4/bin/larp.exe*` variant inspection & safe switching
- `Larp-amd-pr4/logs/play.log` session summary & hardware/FPS parsing
"""

from __future__ import annotations

import hashlib
import os
import re
import shlex
import shutil
import statistics
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from victory_launcher.core.larp_layout import (
    WorkspaceLayout,
    find_settings_ini,
    parse_conf_file,
    parse_play_lalarp_switches,
    resolve_layout,
)
from victory_launcher.core.run_conf import apply_edits

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_VALUES_RE = re.compile(r"Values:\s*([^\n]+)", re.IGNORECASE)
_ENV_OVERRIDE_RE = re.compile(r"\b(LARP_[A-Z0-9_]+)\s+wins over it", re.IGNORECASE)
_HOST_FRAME_RE = re.compile(
    r"INFO\s+larp_gpu::host:\s+"
    r"(?P<fps>[0-9.]+)\s+fps,\s+(?P<frame_ms>[0-9.]+)\s+ms/frame\s+"
    r"\((?P<preparing_ms>[0-9.]+)\s+ms preparing:\s+copies\s+(?P<copy_ms>[0-9.]+)\s+ms\s+[0-9.]+\s+MB;\s+"
    r"(?P<gpu_wait_ms>[0-9.]+)\s+ms on the GPU;\s+[0-9.]+\s+ms copying back\s+[0-9.]+\s+MB\),\s+"
    r"(?P<draws>[0-9.]+)\s+draws/frame;\s+dropped per frame:\s+(?P<dropped>[0-9.]+)"
)
_STATS_FRAME_RE = re.compile(r"INFO\s+stats:\s+frame\s+")
_LONG_FRAME_RE = re.compile(r"long frame\b")
_KV_FLOAT_RE = re.compile(r"(\w+)=([-0-9.]+)")
_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass(frozen=True)
class IniOptionEntry:
    """One setting parsed from `options.ini` or `data/<title_id>/settings.ini`."""

    key: str
    section: str
    value: str
    title: str
    description: str
    choices: tuple[str, ...]
    takes_effect: str = ""
    env_override: str = ""


@dataclass(frozen=True)
class PlayScriptState:
    """Parsed active toggles and launch switches from `play-lalarp.sh`."""

    mangohud: bool = True
    discord_rpc: bool = True
    discord_app_id: str = "1445160676522856458"
    conf_path: str = ""
    switches: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class LarpBinaryVariant:
    """One `larp.exe*` binary in `Larp-amd-pr4/bin/`."""

    name: str
    path: Path
    size_bytes: int
    mtime: float
    is_active: bool
    is_primary: bool = False

    @property
    def label(self) -> str:
        if self.is_primary:
            return "larp.exe (Active)"
        suffix = self.name.removeprefix("larp.exe.")
        return f"larp.exe.{suffix}"

    @property
    def modified_iso(self) -> str:
        if self.mtime <= 0:
            return "Unknown"
        return datetime.fromtimestamp(self.mtime, tz=UTC).strftime("%Y-%m-%d %H:%M UTC")


@dataclass(frozen=True)
class PlayLogSummary:
    """Structured summary of `Larp-amd-pr4/logs/play.log`."""

    exists: bool = False
    path: Path | None = None
    size_bytes: int = 0
    gpu_adapter: str = ""
    rdna_generation: str = ""
    wave_lanes: str = ""
    fsr_versions: str = ""
    mods_loaded: tuple[str, ...] = ()
    shader_replace_usable: int = 0
    dstorage_entries: int = 0
    dstorage_mb: int = 0
    sample_count: int = 0
    avg_fps: float = 0.0
    median_fps: float = 0.0
    min_fps: float = 0.0
    max_fps: float = 0.0
    avg_frame_ms: float = 0.0
    avg_preparing_ms: float = 0.0
    avg_copy_ms: float = 0.0
    avg_gpu_wait_ms: float = 0.0
    avg_draws: float = 0.0
    long_frames_50ms: int = 0
    long_frames_100ms: int = 0
    longest_frame_ms: float = 0.0
    error_lines: tuple[str, ...] = ()


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.launcher.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _split_comment_choices(raw_values: str) -> tuple[str, ...]:
    """Parse `; Values: default, 30, 40, 60. Takes effect ...` into choice tokens."""
    # Stop at the first period followed by space+uppercase or end-of-sentence marker,
    # keeping decimal numbers like `0.667` or `3.1` intact.
    cleaned = re.split(r"\.\s+(?=[A-Z])", raw_values.strip(), maxsplit=1)[0].rstrip(".").strip()
    if not cleaned:
        return ()
    # Handle `default, 0 to 30`
    if re.search(r"\bto\b", cleaned):
        return ()
    parts = [p.strip() for p in cleaned.split(",") if p.strip()]
    # Normalize `1 level down`, `2 levels down`, `ultra performance` etc.
    return tuple(parts)


def parse_ini_options(path: Path) -> list[IniOptionEntry]:
    """Parse an INI file (`options.ini` or `settings.ini`) with comment-based descriptions and choices."""
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []

    entries: list[IniOptionEntry] = []
    section = "general"
    comment_buf: list[str] = []

    for raw in lines:
        s = raw.strip()
        if not s:
            comment_buf.clear()
            continue
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1].strip() or "general"
            comment_buf.clear()
            continue
        if s.startswith(";") or s.startswith("#"):
            comment_buf.append(s[1:].strip())
            continue
        if "=" in s:
            k, v = s.split("=", 1)
            k = k.strip()
            v = v.strip()
            if not k:
                comment_buf.clear()
                continue

            comment_text = " ".join(comment_buf)
            choices: tuple[str, ...] = ()
            env_override = ""
            takes_effect = ""
            title = k.replace("_", " ").title()
            desc_parts: list[str] = []

            for c_line in comment_buf:
                if c_line.lower().startswith("values:"):
                    val_body = c_line[len("values:") :].strip()
                    choices = _split_comment_choices(val_body)
                    em = _ENV_OVERRIDE_RE.search(c_line)
                    if em:
                        env_override = em.group(1)
                    if "Takes effect" in c_line:
                        te_part = c_line[c_line.index("Takes effect") :]
                        takes_effect = te_part.split(".", 1)[0].strip()
                else:
                    desc_parts.append(c_line)

            desc = " ".join(desc_parts).strip()
            if desc and ". " in desc:
                head, rest = desc.split(". ", 1)
                if len(head) <= 44:
                    title = head.strip()
                    desc = rest.strip()
            elif not desc and comment_text:
                desc = comment_text

            if not choices and path.name == "options.ini":
                defaults_map: dict[str, tuple[str, ...]] = {
                    "frame_rate": ("30", "40", "60"),
                    "wave_lanes": ("default", "32", "64"),
                    "darner_mouse": ("off", "on"),
                    "fsr_fg_version": ("default", "3.1", "4.0"),
                    "gpu_debug": ("off", "on"),
                    "heap_first_lane": ("default", "on", "off"),
                }
                choices = defaults_map.get(k, ())

            if not choices and v in ("on", "off"):
                choices = ("default", "off", "on")

            entries.append(
                IniOptionEntry(
                    key=k,
                    section=section,
                    value=v,
                    title=title,
                    description=desc,
                    choices=choices,
                    takes_effect=takes_effect,
                    env_override=env_override,
                )
            )
            comment_buf.clear()
        else:
            comment_buf.clear()

    return entries


def apply_ini_edits(original_text: str, changes: Mapping[str, str]) -> str:
    """Update `key = value` lines inside INI text while preserving all comments and layout."""
    if not changes:
        return original_text
    lines = original_text.splitlines()
    remaining = {k: str(v) for k, v in changes.items()}

    for idx, raw in enumerate(lines):
        s = raw.strip()
        if not s or s.startswith(";") or s.startswith("#") or s.startswith("[") or "=" not in s:
            continue
        k, _ = s.split("=", 1)
        key = k.strip()
        if key in remaining:
            indent = raw[: len(raw) - len(raw.lstrip())]
            lines[idx] = f"{indent}{key} = {remaining.pop(key)}"

    for key, val in remaining.items():
        lines.append(f"{key} = {val}")

    return ("\n".join(lines) + "\n") if lines else ""


def save_ini_edits(path: Path, changes: Mapping[str, str]) -> bool:
    """Atomically apply `changes` to an INI file. Returns True if modified on disk."""
    if not changes:
        return False
    original = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    updated = apply_ini_edits(original, changes)
    if updated == original:
        return False
    _atomic_write_text(path, updated)
    return True


def parse_bindings_ini(path: Path) -> list[tuple[str, str]]:
    """Return ordered `(control, binding)` pairs from `bindings.ini`."""
    if not path.is_file():
        return []
    out: list[tuple[str, str]] = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for raw in lines:
        s = raw.strip()
        if not s or s.startswith("#") or s.startswith(";") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        k, v = k.strip(), v.strip()
        if k:
            out.append((k, v))
    return out


def parse_play_script_state(play_script: Path) -> PlayScriptState:
    """Read MangoHud, Discord RPC, LARP_CONF, and active launch switches from `play-lalarp.sh`."""
    conf_path, switches = parse_play_lalarp_switches(play_script)
    if not play_script.is_file():
        return PlayScriptState(switches=switches)
    try:
        lines = play_script.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return PlayScriptState(conf_path=str(conf_path or ""), switches=switches)

    mangohud = False
    discord_rpc = False
    discord_app_id = "1445160676522856458"

    for raw in lines:
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        if re.match(r"^(?:export\s+)?MANGOHUD=(['\"]?)1\1(?:\s|$)", s):
            mangohud = True
        elif re.match(r"^(?:export\s+)?MANGOHUD=(['\"]?)0\1(?:\s|$)", s):
            mangohud = False
        m_rpc = re.match(r"^(?:export\s+)?RPC_APP_ID=(.+)$", s)
        if m_rpc:
            val = m_rpc.group(1).strip().strip("'\"")
            if val and val != "0":
                discord_rpc = True
                discord_app_id = val

    return PlayScriptState(
        mangohud=mangohud,
        discord_rpc=discord_rpc,
        discord_app_id=discord_app_id,
        conf_path=str(conf_path) if conf_path else "",
        switches=switches,
    )


def apply_play_script_edits(
    original_text: str,
    *,
    mangohud: bool | None = None,
    discord_rpc: bool | None = None,
    switch_updates: Mapping[str, str | None] | None = None,
) -> str:
    """Safely update MangoHud, Discord RPC, and active `exec ... larp.sh play` switches in `play-lalarp.sh`."""
    lines = original_text.splitlines()

    if mangohud is not None:
        target = f"export MANGOHUD={'1' if mangohud else '0'}"
        replaced = False
        for idx, raw in enumerate(lines):
            s = raw.strip()
            if re.match(r"^#?\s*(?:export\s+)?MANGOHUD=[01]", s):
                lines[idx] = target
                replaced = True
                break
        if not replaced:
            lines.insert(1 if lines and lines[0].startswith("#!") else 0, target)

    if discord_rpc is not None:
        replaced = False
        for idx, raw in enumerate(lines):
            s = raw.strip()
            if re.match(r"^#?\s*(?:export\s+)?RPC_APP_ID=", s):
                clean = s.lstrip("#").strip()
                if not clean.startswith("export "):
                    clean = f"export {clean}"
                lines[idx] = clean if discord_rpc else f"#{clean}"
                replaced = True
                break
        if not replaced and discord_rpc:
            lines.append("export RPC_APP_ID=1445160676522856458")

    if switch_updates:
        # Find the active (non-commented) `exec ... larp.sh play` block.
        start_idx = -1
        end_idx = -1
        for idx, raw in enumerate(lines):
            s = raw.strip()
            if s.startswith("#"):
                continue
            if s.startswith("exec ") and "larp.sh" in s:
                start_idx = idx
                end_idx = idx
                while end_idx < len(lines) and lines[end_idx].rstrip().endswith("\\"):
                    end_idx += 1
                break
        if start_idx >= 0:
            block_lines = lines[start_idx : end_idx + 1]
            # Parse existing tokens after `play`
            first = block_lines[0].strip()
            head_match = re.match(r"^(exec\s+.+?larp\.sh[\"']?\s+play)\b(.*)$", first)  # path may be quoted
            if head_match:
                exec_head = head_match.group(1)
                rest_tokens: list[str] = []
                tail = head_match.group(2).rstrip("\\").strip()
                if tail:
                    rest_tokens.extend(shlex.split(tail))
                for extra_line in block_lines[1:]:
                    cleaned = extra_line.strip().rstrip("\\").strip()
                    if cleaned:
                        rest_tokens.extend(shlex.split(cleaned))

                ordered_keys: list[str] = []
                kv_map: dict[str, str] = {}
                passthrough: list[str] = []
                for tok in rest_tokens:
                    if "=" in tok:
                        k, v = tok.split("=", 1)
                        if _KEY_RE.match(k):
                            if k not in kv_map:
                                ordered_keys.append(k)
                            kv_map[k] = v
                            continue
                    passthrough.append(tok)

                for k, v in switch_updates.items():
                    if not _KEY_RE.match(k):
                        continue
                    if v is None or v == "":
                        kv_map.pop(k, None)
                        if k in ordered_keys:
                            ordered_keys.remove(k)
                    else:
                        if k not in ordered_keys:
                            ordered_keys.append(k)
                        kv_map[k] = str(v)

                kv_tokens = [
                    f"{k}={kv_map[k] if re.match(r'^[A-Za-z0-9._:/+-]+$', kv_map[k]) else shlex.quote(kv_map[k])}"
                    for k in ordered_keys
                    if k in kv_map
                ]
                all_args = [*kv_tokens, *passthrough]
                if not all_args:
                    new_block = [exec_head]
                else:
                    new_block = [f"{exec_head} \\"]
                    # Pack up to 3 switches per line cleanly
                    for i in range(0, len(all_args), 3):
                        chunk = " ".join(all_args[i : i + 3])
                        suffix = " \\" if (i + 3) < len(all_args) else ""
                        new_block.append(f"    {chunk}{suffix}")
                lines[start_idx : end_idx + 1] = new_block

    return ("\n".join(lines) + "\n") if lines else ""


def save_play_script_edits(
    play_script: Path,
    *,
    mangohud: bool | None = None,
    discord_rpc: bool | None = None,
    switch_updates: Mapping[str, str | None] | None = None,
) -> bool:
    """Atomically update `play-lalarp.sh`. Returns True if modified."""
    if not play_script.is_file():
        return False
    original = play_script.read_text(encoding="utf-8", errors="replace")
    updated = apply_play_script_edits(
        original,
        mangohud=mangohud,
        discord_rpc=discord_rpc,
        switch_updates=switch_updates,
    )
    if updated == original:
        return False
    _atomic_write_text(play_script, updated)
    return True


def save_conf_file_edits(
    conf_path: Path,
    changes: Mapping[str, str | None],
    *,
    template_path: Path | None = None,
) -> bool:
    """Atomically edit `play-amd-pr4.conf` (or create from template if absent)."""
    if not changes:
        return False
    if conf_path.is_file():
        original = conf_path.read_text(encoding="utf-8", errors="replace")
    elif template_path is not None and template_path.is_file():
        original = template_path.read_text(encoding="utf-8", errors="replace")
    else:
        original = "# LaLarp Proton/runtime configuration\n"
    updated = apply_edits(original, changes)
    if updated == original and conf_path.is_file():
        return False
    _atomic_write_text(conf_path, updated)
    return True


def _sha256_quick(path: Path) -> str:
    h = hashlib.sha256()
    try:
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(262144), b""):
                h.update(chunk)
    except OSError:
        return ""
    return h.hexdigest()


def discover_larp_builds(repo: Path) -> list[LarpBinaryVariant]:
    """List `larp.exe` and saved `larp.exe.*` backup builds in `Larp-amd-pr4/bin/`."""
    layout = resolve_layout(repo)
    bin_dir = layout.runtime_dir / "bin"
    if not bin_dir.is_dir():
        return []

    primary = bin_dir / "larp.exe"
    primary_hash = _sha256_quick(primary) if primary.is_file() else ""
    variants: list[LarpBinaryVariant] = []

    for entry in sorted(bin_dir.glob("larp.exe*"), key=lambda p: (p.name != "larp.exe", p.name)):
        if not entry.is_file() or entry.is_symlink():
            continue
        try:
            st = entry.stat()
        except OSError:
            continue
        is_primary = entry.name == "larp.exe"
        is_active = is_primary or (bool(primary_hash) and _sha256_quick(entry) == primary_hash)
        variants.append(
            LarpBinaryVariant(
                name=entry.name,
                path=entry,
                size_bytes=st.st_size,
                mtime=st.st_mtime,
                is_active=is_active,
                is_primary=is_primary,
            )
        )
    return variants


def switch_larp_binary(repo: Path, variant_name: str) -> tuple[bool, str]:
    """Copy a saved `larp.exe.<tag>` onto `larp.exe` safely (backing up `larp.exe` first if unique)."""
    if "/" in variant_name or "\\" in variant_name or not variant_name.startswith("larp.exe."):
        return False, f"Invalid binary variant name: {variant_name}"
    layout = resolve_layout(repo)
    bin_dir = layout.runtime_dir / "bin"
    src = bin_dir / variant_name
    dst = bin_dir / "larp.exe"
    if not src.is_file():
        return False, f"Variant not found: {src}"

    # Preserve current larp.exe into larp.exe.bak if no existing variant matches its SHA-256.
    if dst.is_file():
        cur_hash = _sha256_quick(dst)
        known_hashes = {
            _sha256_quick(p)
            for p in bin_dir.glob("larp.exe.*")
            if p.is_file() and p.name != "larp.exe.bak"
        }
        if cur_hash and cur_hash not in known_hashes:
            bak = bin_dir / "larp.exe.bak"
            shutil.copy2(dst, bak)

    tmp = bin_dir / ".larp.exe.switch.tmp"
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)
    return True, f"Switched active larp.exe to {variant_name}."


def parse_play_log_summary(log_path: Path) -> PlayLogSummary:
    """Parse `Larp-amd-pr4/logs/play.log` for hardware facts, mods, FPS stats, and errors."""
    if not log_path.is_file():
        return PlayLogSummary(exists=False, path=log_path)
    try:
        size_bytes = log_path.stat().st_size
        raw_text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return PlayLogSummary(exists=False, path=log_path)

    gpu_adapter = ""
    rdna_gen = ""
    wave_lanes = ""
    fsr_versions = ""
    mods: list[str] = []
    sr_usable = 0
    ds_entries = 0
    ds_mb = 0
    samples: list[tuple[float, float, float, float, float, float]] = []
    long_50 = 0
    long_100 = 0
    longest_ms = 0.0
    errors: list[str] = []

    for raw in raw_text.splitlines():
        line = _ANSI_RE.sub("", raw).strip()
        if not line:
            continue

        if "selected high-performance adapter" in line and "adapter=" in line:
            m = re.search(r"adapter=(.+?)\s+vendor=", line)
            if m:
                gpu_adapter = m.group(1).strip()
        elif "shaders translated for waves of this many lanes" in line:
            m = re.search(r"lanes=(\d+)", line)
            if m:
                wave_lanes = m.group(1)
        elif "generation=" in line and "card=" in line:
            m = re.search(r'generation="([^"]+)"', line)
            if m:
                rdna_gen = m.group(1)
        elif line.startswith("dlss") and "FSR: FidelityFX loader" in line:
            m = re.search(r"upscaler versions ([^;]+)", line)
            if m:
                fsr_versions = m.group(1).strip()
        elif "mod loaded" in line and "mod_name=" in line:
            m = re.search(r"mod_name=([^\s]+)", line)
            if m and m.group(1) not in mods:
                mods.append(m.group(1))
        elif "shader replacements: folder read" in line:
            m = re.search(r"usable=(\d+)", line)
            if m:
                sr_usable = int(m.group(1))
        elif "dstorage store: read" in line:
            me = re.search(r"entries=(\d+)", line)
            mm = re.search(r"mb=(\d+)", line)
            if me:
                ds_entries = int(me.group(1))
            if mm:
                ds_mb = int(mm.group(1))

        m_host = _HOST_FRAME_RE.search(line)
        if m_host:
            draws = float(m_host.group("draws"))
            if draws >= 1000.0:
                samples.append(
                    (
                        float(m_host.group("fps")),
                        float(m_host.group("frame_ms")),
                        float(m_host.group("preparing_ms")),
                        float(m_host.group("copy_ms")),
                        float(m_host.group("gpu_wait_ms")),
                        draws,
                    )
                )
            continue

        if _STATS_FRAME_RE.search(line):
            d = {k: float(v) for k, v in _KV_FLOAT_RE.findall(line)}
            if d.get("draws", 0.0) >= 1000.0 and "fps" in d:
                samples.append(
                    (
                        d["fps"],
                        d.get("frame_ms", 0.0),
                        d.get("preparing_ms", 0.0),
                        d.get("copy_ms", 0.0),
                        d.get("gpu_wait_ms", 0.0),
                        d.get("draws", 0.0),
                    )
                )
            continue

        if _LONG_FRAME_RE.search(line):
            d = {k: float(v) for k, v in _KV_FLOAT_RE.findall(line)}
            ms = d.get("ms", 0.0)
            if ms >= 50.0:
                long_50 += 1
            if ms >= 100.0:
                long_100 += 1
            if ms > longest_ms:
                longest_ms = ms
            continue

        low = line.lower()
        if any(tok in low for tok in ("error", "panic", "fatal", "device removed", "device_lost", "unhandled exception")):
            if "error" in low and "radv is not a conformant" not in low:
                errors.append(line[:240])

    if samples:
        fps_vals = [s[0] for s in samples]
        avg_fps = statistics.mean(fps_vals)
        med_fps = statistics.median(fps_vals)
        min_fps = min(fps_vals)
        max_fps = max(fps_vals)
        avg_ms = statistics.mean(s[1] for s in samples)
        avg_prep = statistics.mean(s[2] for s in samples)
        avg_copy = statistics.mean(s[3] for s in samples)
        avg_gpu = statistics.mean(s[4] for s in samples)
        avg_draws = statistics.mean(s[5] for s in samples)
    else:
        avg_fps = med_fps = min_fps = max_fps = avg_ms = avg_prep = avg_copy = avg_gpu = avg_draws = 0.0

    return PlayLogSummary(
        exists=True,
        path=log_path,
        size_bytes=size_bytes,
        gpu_adapter=gpu_adapter,
        rdna_generation=rdna_gen,
        wave_lanes=wave_lanes,
        fsr_versions=fsr_versions,
        mods_loaded=tuple(mods),
        shader_replace_usable=sr_usable,
        dstorage_entries=ds_entries,
        dstorage_mb=ds_mb,
        sample_count=len(samples),
        avg_fps=avg_fps,
        median_fps=med_fps,
        min_fps=min_fps,
        max_fps=max_fps,
        avg_frame_ms=avg_ms,
        avg_preparing_ms=avg_prep,
        avg_copy_ms=avg_copy,
        avg_gpu_wait_ms=avg_gpu,
        avg_draws=avg_draws,
        long_frames_50ms=long_50,
        long_frames_100ms=long_100,
        longest_frame_ms=longest_ms,
        error_lines=tuple(errors[-8:]),
    )


def larp_settings_ini_path(repo: Path) -> Path:
    """Resolve `settings.ini` path for a LaLarp workspace."""
    return find_settings_ini(resolve_layout(repo))
