"""LarpPatched workspace upkeep: VERSION policy, install history, backups, merge queue and mods (pure stdlib).

Everything here reads the local-only planning folders (`maintenance/`, `backups/`, `mods/`) that sit beside
`lalarp-scan` and `Larp-amd-pr4`. The only writes are `bump_version` (rewrites the one-line `VERSION` file) and
`create_save_backup` (copies `Larp-amd-pr4/data` into a new `backups/<label>-<date>/` folder, never overwriting).
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_BACKUP_LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SHA_RE = re.compile(r"@\s*([0-9a-f]{7,40})\b")

BUMP_PARTS = ("patch", "minor", "major")


# --- VERSION policy -------------------------------------------------------------------------------------------


def parse_semver(text: str) -> tuple[int, int, int] | None:
    m = _SEMVER_RE.match(text.strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def bumped_semver(text: str, part: str) -> str:
    """Return `text` bumped by `part` (patch/minor/major) per AGENTS.md; raises ValueError if unparsable."""
    ver = parse_semver(text)
    if ver is None:
        raise ValueError(f"VERSION is not MAJOR.MINOR.PATCH: {text!r}")
    major, minor, patch = ver
    if part == "patch":
        return f"{major}.{minor}.{patch + 1}"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    if part == "major":
        return f"{major + 1}.0.0"
    raise ValueError(f"unknown bump part {part!r}")


def read_version(root: Path) -> str:
    try:
        return (root / "VERSION").read_text(encoding="utf-8").strip().lstrip("vV")
    except OSError:
        return ""


def bump_version(root: Path, part: str) -> tuple[str, str]:
    """Rewrite `<root>/VERSION`; returns (old, new). Leaves BUILD.txt alone (it records real builds only)."""
    old = read_version(root)
    new = bumped_semver(old, part)
    (root / "VERSION").write_text(new + "\n", encoding="utf-8")
    return old, new


@dataclass(frozen=True)
class BuildRecord:
    """Parsed `Larp-amd-pr4/BUILD.txt` (first line)."""

    raw: str = ""
    version: str = ""
    commit: str = ""
    branch: str = ""
    built_on: str = ""


def read_build_record(build_txt: Path) -> BuildRecord:
    try:
        raw = build_txt.read_text(encoding="utf-8", errors="replace").strip().splitlines()[0].strip()
    except (OSError, IndexError):
        return BuildRecord()
    version = ""
    m = re.match(r"^v?(\d+\.\d+\.\d+)", raw)
    if m:
        version = m.group(1)
    commit = ""
    m = re.search(r"commit\s+([0-9a-f]{7,40})", raw)
    if m:
        commit = m.group(1)
    branch = ""
    m = re.search(r"branch\s+(\S+?),?\s", raw + " ")
    if m:
        branch = m.group(1).rstrip(",")
    built_on = ""
    m = _DATE_RE.search(raw)
    if m:
        built_on = m.group(1)
    return BuildRecord(raw=raw, version=version, commit=commit, branch=branch, built_on=built_on)


# --- Install history (maintenance/RESTORE-*.md) & notes ---------------------------------------------------------


@dataclass(frozen=True)
class MaintenanceNote:
    path: Path
    kind: str  # rollback, patches, scan, plan, queue, other
    title: str
    when: str  # YYYY-MM-DD from the heading, else file mtime
    commit: str = ""

    @property
    def sort_key(self) -> tuple[str, str]:
        return self.when, self.path.name


def _note_kind(name: str) -> str:
    upper = name.upper()
    if upper.startswith("RESTORE-"):
        return "rollback"
    if upper.startswith("PATCHES"):
        return "patches"
    if "SCAN" in upper:
        return "scan"
    if "PLAN" in upper:
        return "plan"
    if upper.startswith("MERGE-QUEUE"):
        return "queue"
    return "other"


def _first_heading(path: Path) -> str:
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                s = line.strip()
                if s.startswith("#"):
                    return s.lstrip("#").strip()
                if s:
                    return s
    except OSError:
        pass
    return path.stem


def list_maintenance_notes(root: Path) -> list[MaintenanceNote]:
    """Return `maintenance/*.md` notes, newest first."""
    folder = root / "maintenance"
    if not folder.is_dir():
        return []
    notes: list[MaintenanceNote] = []
    for path in folder.glob("*.md"):
        title = _first_heading(path)
        m = _DATE_RE.search(title)
        if m:
            when = m.group(1)
        else:
            try:
                when = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")
            except OSError:
                when = ""
        sha = _SHA_RE.search(title)
        notes.append(
            MaintenanceNote(
                path=path,
                kind=_note_kind(path.name),
                title=title,
                when=when,
                commit=sha.group(1) if sha else "",
            )
        )
    notes.sort(key=lambda n: n.sort_key, reverse=True)
    return notes


# --- Merge queue ---------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class QueueItem:
    item: str
    source: str
    what: str
    status: str
    section: str = ""

    @property
    def state(self) -> str:
        s = self.status.lower()
        if not s and "declined" in self.section.lower():
            return "declined"
        if s.startswith("dropped"):
            return "dropped"
        if "inactive" in s:
            return "inactive"
        if s.startswith(("tested", "installed")):
            return "tested"
        if s.startswith(("built", "merged")):
            return "merged"
        return "queued"


def _is_separator(cells: list[str]) -> bool:
    return bool(cells) and all(c and set(c) <= set("-: ") for c in cells)


def parse_merge_queue(path: Path) -> list[QueueItem]:
    """Parse every Markdown table in `maintenance/MERGE-QUEUE.md`, mapping columns by header name."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    items: list[QueueItem] = []
    section = ""
    header: list[str] | None = None
    pending: list[str] | None = None
    for line in lines:
        s = line.strip()
        if s.startswith("#"):
            section = s.lstrip("#").strip()
            header = pending = None
            continue
        if not s.startswith("|"):
            header = pending = None
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if header is None:
            if pending is None:
                pending = [c.lower() for c in cells]
            elif _is_separator(cells):
                header, pending = pending, None
            continue
        row = dict(zip(header, cells))
        items.append(
            QueueItem(
                item=row.get("item") or row.get("pr") or cells[0],
                source=row.get("source", ""),
                what=row.get("what", ""),
                status=row.get("status", ""),
                section=section,
            )
        )
    return items


# --- Backups ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class BackupEntry:
    path: Path
    name: str
    label: str
    when: str
    size_bytes: int
    has_saves: bool


def _dir_size(path: Path) -> int:
    total = 0
    for dirpath, _dirs, files in os.walk(path):
        for fname in files:
            try:
                total += os.lstat(os.path.join(dirpath, fname)).st_size
            except OSError:
                pass
    return total


def list_backups(root: Path) -> list[BackupEntry]:
    """Return `backups/*` folders, newest first (date from the folder name, else mtime)."""
    folder = root / "backups"
    if not folder.is_dir():
        return []
    out: list[BackupEntry] = []
    for path in folder.iterdir():
        if not path.is_dir():
            continue
        m = _DATE_RE.search(path.name)
        if m:
            when = m.group(1)
            label = path.name.replace(m.group(1), "").strip("-_ ") or path.name
        else:
            try:
                when = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")
            except OSError:
                when = ""
            label = path.name
        out.append(
            BackupEntry(
                path=path,
                name=path.name,
                label=label.replace("-", " "),
                when=when,
                size_bytes=_dir_size(path),
                has_saves=(path / "data").is_dir(),
            )
        )
    out.sort(key=lambda b: (b.when, b.name), reverse=True)
    return out


def valid_backup_label(label: str) -> bool:
    return bool(_BACKUP_LABEL_RE.match(label))


def create_save_backup(root: Path, runtime_dir: Path, label: str, *, today: date | None = None) -> Path:
    """Copy `<runtime_dir>/data` into a new `backups/<label>-<YYYY-MM-DD>/data`. Never overwrites."""
    if not valid_backup_label(label):
        raise ValueError("Label may use letters, digits, '.', '_' and '-' only.")
    src = runtime_dir / "data"
    if not src.is_dir():
        raise FileNotFoundError(f"No saves folder at {src}")
    stamp = (today or date.today()).isoformat()
    dest = root / "backups" / f"{label}-{stamp}"
    if dest.exists():
        raise FileExistsError(f"{dest.name} already exists")
    dest.mkdir(parents=True)
    shutil.copytree(src, dest / "data", symlinks=True)
    return dest


# --- Mods ------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ModStatus:
    name: str
    path: Path
    title: str
    built: bool
    dll: Path | None
    has_build_script: bool
    has_bridge: bool


def list_mods(root: Path) -> list[ModStatus]:
    folder = root / "mods"
    if not folder.is_dir():
        return []
    mods: list[ModStatus] = []
    for path in sorted(p for p in folder.iterdir() if p.is_dir()):
        dlls = sorted(path.glob("*.dll"))
        readme = path / "README.md"
        title = path.name.replace("_", " ")
        if readme.is_file():
            heading = _first_heading(readme)
            if "Discord" in heading:
                title = "Discord Rich Presence"
            elif heading:
                title = heading.split("(")[0].strip()
        mods.append(
            ModStatus(
                name=path.name,
                path=path,
                title=title,
                built=bool(dlls),
                dll=dlls[0] if dlls else None,
                has_build_script=(path / "build-linux.sh").is_file(),
                has_bridge=(path / "bridge-service.sh").is_file(),
            )
        )
    return mods


# --- Snapshot --------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class WorkspaceSnapshot:
    root: Path
    version: str
    build: BuildRecord
    notes: tuple[MaintenanceNote, ...]
    queue: tuple[QueueItem, ...]
    backups: tuple[BackupEntry, ...]
    mods: tuple[ModStatus, ...]
    has_upstream_script: bool

    @property
    def rollbacks(self) -> tuple[MaintenanceNote, ...]:
        return tuple(n for n in self.notes if n.kind == "rollback")

    @property
    def version_matches_build(self) -> bool:
        """True when VERSION and BUILD.txt share MAJOR.MINOR (patch bumps cover launcher/tooling-only changes)."""
        a, b = parse_semver(self.version), parse_semver(self.build.version)
        return a is not None and b is not None and a[:2] == b[:2]


def inspect_workspace(root: Path, build_txt: Path) -> WorkspaceSnapshot:
    notes = list_maintenance_notes(root)
    return WorkspaceSnapshot(
        root=root,
        version=read_version(root),
        build=read_build_record(build_txt),
        notes=tuple(notes),
        queue=tuple(parse_merge_queue(root / "maintenance" / "MERGE-QUEUE.md")),
        backups=tuple(list_backups(root)),
        mods=tuple(list_mods(root)),
        has_upstream_script=(root / "maintenance" / "upstream-status.sh").is_file(),
    )
