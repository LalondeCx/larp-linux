"""Workspace layout resolution for LarpPatched workspaces and standalone checkouts."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

_ASSIGN_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
_KV_SWITCH_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)=([^\s\\]+)")


@dataclass(frozen=True)
class WorkspaceLayout:
    """Resolved paths for either a LarpPatched workspace or a VIctory-xmem checkout."""

    root: Path
    is_larp: bool
    source_repo: Path
    runtime_dir: Path
    conf_file: Path
    benchmark_dir: Path
    perf_dir: Path
    logs_dir: Path
    last_log: Path
    cache_dir: Path
    data_dir: Path
    diagnostics_dir: Path
    play_script: Path
    larp_script: Path
    build_script: Path
    bench_script: Path
    installed_exe: Path
    built_exe: Path
    options_ini: Path
    bindings_ini: Path
    version_file: Path
    build_txt: Path


def find_settings_ini(layout: WorkspaceLayout) -> Path:
    """Return the active `settings.ini` path (preferring `data/<title_id>/settings.ini`)."""
    direct = layout.data_dir / "settings.ini"
    if layout.data_dir.is_dir():
        preferred = layout.data_dir / "7952987A" / "settings.ini"
        if preferred.is_file():
            return preferred
        for cand in sorted(layout.data_dir.glob("*/settings.ini")):
            if cand.is_file():
                return cand
    return direct


def _unquote(val: str) -> str:
    val = val.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
        return val[1:-1]
    return val


def _strip_inline_comment(rhs: str) -> str:
    in_single = False
    in_double = False
    for i, ch in enumerate(rhs):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            return rhs[:i].rstrip()
    return rhs.strip()


def _expand_shell_vars(val: str, env: dict[str, str]) -> str:
    home = str(Path.home())
    out = val.replace("$HOME", home).replace("${HOME}", home)
    for k, v in env.items():
        out = out.replace(f"${{{k}}}", v).replace(f"${k}", v)
    return out


def parse_conf_file(path: Path) -> dict[str, str]:
    """Read key=value shell assignments from a `play-*.conf` file without executing it."""
    if not path.is_file():
        return {}
    vals: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}
    for line in lines:
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = _ASSIGN_RE.match(s)
        if not m:
            continue
        key, rhs = m.group(1), m.group(2)
        rhs = _unquote(_strip_inline_comment(rhs))
        vals[key] = _expand_shell_vars(rhs, vals)
    return vals


def parse_play_lalarp_switches(play_script: Path) -> tuple[Path | None, dict[str, str]]:
    """Extract `LARP_CONF` and `exec ... larp.sh play VAR=VAL` switches from `play-lalarp.sh`."""
    if not play_script.is_file():
        return None, {}
    conf_path: Path | None = None
    switches: dict[str, str] = {}
    env: dict[str, str] = {}
    try:
        lines = play_script.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None, {}

    in_exec = False
    for raw in lines:
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        m = _ASSIGN_RE.match(s)
        if m and not in_exec:
            k, rhs = m.group(1), _unquote(_strip_inline_comment(m.group(2)))
            expanded = _expand_shell_vars(rhs, env)
            env[k] = expanded
            if k == "LARP_CONF":
                conf_path = Path(expanded).expanduser()
            continue
        if s.startswith("exec ") and "larp.sh" in s:
            in_exec = True
        if in_exec:
            for km in _KV_SWITCH_RE.finditer(s):
                switches[km.group(1)] = _unquote(km.group(2))
            if not s.endswith("\\"):
                in_exec = False
    return conf_path, switches


def is_larp_workspace(repo: Path) -> bool:
    """Return True when `repo` uses the LarpPatched / lalarp layout instead of VIctory-xmem."""
    return (
        (repo / "play-lalarp.sh").is_file()
        and (repo / "lalarp-scan" / "scripts" / "linux" / "larp.sh").is_file()
    ) or (repo / "scripts" / "linux" / "larp.sh").is_file()


def resolve_layout(repo: Path) -> WorkspaceLayout:
    """Resolve active source, runtime, log, cache, and benchmark paths for `repo`."""
    if is_larp_workspace(repo):
        if (repo / "play-lalarp.sh").is_file() and (repo / "lalarp-scan").is_dir():
            source_repo = repo / "lalarp-scan"
            play_script = repo / "play-lalarp.sh"
        else:
            source_repo = repo
            play_script = repo / "scripts" / "linux" / "larp.sh"

        conf_from_script, _ = parse_play_lalarp_switches(play_script)
        env_conf = os.environ.get("LARP_CONF")
        default_pr4 = Path.home() / ".local" / "share" / "larp-proton" / "play-amd-pr4.conf"
        default_plain = Path.home() / ".local" / "share" / "larp-proton" / "play.conf"
        if env_conf:
            conf_file = Path(env_conf).expanduser()
        elif conf_from_script is not None and conf_from_script.is_file():
            conf_file = conf_from_script
        elif default_pr4.is_file():
            conf_file = default_pr4
        else:
            conf_file = conf_from_script or default_plain

        conf_vals = parse_conf_file(conf_file)
        larp_dir_str = os.environ.get("LARP_DIR") or conf_vals.get("LARP_DIR") or ""
        if larp_dir_str:
            runtime_dir = Path(larp_dir_str).expanduser()
        elif (repo / "Larp-amd-pr4").is_dir():
            runtime_dir = repo / "Larp-amd-pr4"
        else:
            runtime_dir = source_repo / "local"

        logs_dir = runtime_dir / "logs"
        return WorkspaceLayout(
            root=repo,
            is_larp=True,
            source_repo=source_repo,
            runtime_dir=runtime_dir,
            conf_file=conf_file,
            benchmark_dir=runtime_dir / "benchmark",
            perf_dir=runtime_dir / "perf",
            logs_dir=logs_dir,
            last_log=logs_dir / "play.log",
            cache_dir=runtime_dir / "cache",
            data_dir=runtime_dir / "data",
            diagnostics_dir=runtime_dir / "diagnostics",
            play_script=play_script,
            larp_script=source_repo / "scripts" / "linux" / "larp.sh",
            build_script=source_repo / "scripts" / "linux" / "build.sh",
            bench_script=repo / "tools" / "bench-run.sh",
            installed_exe=runtime_dir / "bin" / "larp.exe",
            built_exe=source_repo / "target" / "x86_64-pc-windows-msvc" / "release" / "larp.exe",
            options_ini=runtime_dir / "options.ini",
            bindings_ini=runtime_dir / "bindings.ini",
            version_file=(repo / "VERSION") if (repo / "VERSION").is_file() else (source_repo / "VERSION"),
            build_txt=runtime_dir / "BUILD.txt",
        )

    local = repo / "local"
    logs_dir = local / "run"
    return WorkspaceLayout(
        root=repo,
        is_larp=False,
        source_repo=repo,
        runtime_dir=local,
        conf_file=repo / "run.conf",
        benchmark_dir=local / "benchmark",
        perf_dir=local / "perf",
        logs_dir=logs_dir,
        last_log=logs_dir / "last.log",
        cache_dir=local / "cache",
        data_dir=local / "data",
        diagnostics_dir=local / "diagnostics",
        play_script=repo / "run.sh",
        larp_script=repo / "run.sh",
        build_script=repo / "build.sh",
        bench_script=repo / "run.sh",
        installed_exe=repo / "target" / "x86_64-pc-windows-msvc" / "release" / "victory.exe",
        built_exe=repo / "target" / "x86_64-pc-windows-msvc" / "release" / "victory.exe",
        options_ini=repo / "run.conf",
        bindings_ini=repo / "bindings.ini",
        version_file=repo / "VERSION",
        build_txt=repo / "BUILD.txt",
    )


def read_build_version(repo: Path | None) -> str:
    """Return the active build version string (e.g. `v0.1.0 (1d464035)`)."""
    if repo is None:
        return ""
    layout = resolve_layout(repo)
    semver = ""
    for cand in (layout.version_file, layout.root / "VERSION", layout.source_repo / "VERSION"):
        if cand.is_file():
            try:
                semver = cand.read_text(encoding="utf-8", errors="replace").strip().lstrip("vV")
            except OSError:
                semver = ""
            if semver:
                break

    git_sha = ""
    git_target = layout.source_repo if (layout.source_repo / ".git").exists() else layout.root
    if (git_target / ".git").exists():
        try:
            proc = subprocess.run(
                ["git", "-C", str(git_target), "rev-parse", "--short=8", "HEAD"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            if proc.returncode == 0:
                git_sha = proc.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            git_sha = ""

    if semver and git_sha:
        return f"v{semver} ({git_sha})"
    if semver:
        return f"v{semver}"
    if git_sha:
        return git_sha
    return ""
