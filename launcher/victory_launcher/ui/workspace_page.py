"""Workspace & Upkeep page: VERSION policy, upstream status, merge queue, install history, backups and mods."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk, Pango

from victory_launcher.core.cache_status import format_bytes
from victory_launcher.core.workspace import QueueItem, WorkspaceSnapshot
from victory_launcher.ui.charts import SparklineWidget
from victory_launcher.ui.markup import esc, make_action_row, make_expander_row
from victory_launcher.ui.responsive import ResponsivePage

_QUEUE_PILLS = {
    "tested": ("Tested", "pill-ok"),
    "merged": ("Merged", "pill-cyan"),
    "queued": ("Queued", "pill-accent"),
    "inactive": ("Inactive", "pill-warning"),
    "declined": ("Declined", "pill-neutral"),
    "dropped": ("Dropped", "pill-neutral"),
}

_NOTE_ICONS = {
    "patches": "document-edit-symbolic",
    "scan": "system-search-symbolic",
    "plan": "view-list-ordered-symbolic",
    "queue": "view-list-bullet-symbolic",
    "other": "text-x-generic-symbolic",
}


def _pill(text: str, cls: str) -> Gtk.Label:
    lbl = Gtk.Label(label=text, valign=Gtk.Align.CENTER)
    lbl.add_css_class("status-pill")
    lbl.add_css_class(cls)
    return lbl


def _icon_button(icon: str, tip: str, cb: Callable[[], None]) -> Gtk.Button:
    btn = Gtk.Button(icon_name=icon, tooltip_text=tip, valign=Gtk.Align.CENTER)
    btn.add_css_class("flat")
    btn.connect("clicked", lambda _b: cb())
    return btn


class _Fact(Gtk.Box):
    """Eyebrow + monospace value cell used in the build-line hero."""

    def __init__(self, eyebrow: str) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        self.add_css_class("lalarp-fact")
        head = Gtk.Label(label=eyebrow.upper(), xalign=0)
        head.add_css_class("lalarp-eyebrow")
        self.value = Gtk.Label(label="—", xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE, selectable=True)
        self.value.add_css_class("lalarp-mono")
        self.append(head)
        self.append(self.value)


class WorkspacePage(Gtk.Box):
    """Project upkeep for the LarpPatched workspace (local-only planning folders)."""

    def __init__(
        self,
        *,
        on_bump_version: Callable[[str], None],
        on_run_upstream: Callable[[bool], None],
        on_backup_saves: Callable[[], None],
        on_build_mod: Callable[[str], None],
        on_open_path: Callable[[Path], None],
        on_refresh: Callable[[], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._on_open_path = on_open_path
        self._on_build_mod = on_build_mod
        self._root: Path | None = None
        self._dynamic: dict[str, list[Gtk.Widget]] = {"queue": [], "history": [], "backups": [], "mods": [], "notes": []}
        self._task_buttons: list[Gtk.Button] = []

        page = ResponsivePage(max_width=1600)
        self.append(page)

        # --- Build line hero ---------------------------------------------------------------------------------------
        hero_group = Adw.PreferencesGroup()
        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        hero.add_css_class("card")
        hero.add_css_class("lalarp-hero-card")

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18)
        ver_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        eyebrow = Gtk.Label(label="BUILD LINE", xalign=0)
        eyebrow.add_css_class("lalarp-eyebrow")
        self._version_lbl = Gtk.Label(label="v—", xalign=0)
        self._version_lbl.add_css_class("lalarp-version-display")
        ver_box.append(eyebrow)
        ver_box.append(self._version_lbl)

        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True, valign=Gtk.Align.CENTER)
        self._sync_pill = _pill("…", "pill-neutral")
        self._sync_pill.set_halign(Gtk.Align.START)
        self._build_raw = Gtk.Label(label="", xalign=0, wrap=True, selectable=True)
        self._build_raw.add_css_class("dimmed")
        self._build_raw.add_css_class("caption")
        mid.append(self._sync_pill)
        mid.append(self._build_raw)

        trend_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER)
        trend_box.set_size_request(220, -1)
        trend_head = Gtk.Label(label="BENCHMARK AVG FPS", xalign=0)
        trend_head.add_css_class("lalarp-eyebrow")
        self._trend = SparklineWidget(color_key="purple", height=48, max_points=20)
        self._trend_lbl = Gtk.Label(label="No runs yet", xalign=0)
        self._trend_lbl.add_css_class("caption")
        self._trend_lbl.add_css_class("dimmed")
        trend_box.append(trend_head)
        trend_box.append(self._trend)
        trend_box.append(self._trend_lbl)

        top.append(ver_box)
        top.append(mid)
        top.append(trend_box)
        hero.append(top)

        facts = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, homogeneous=True)
        facts.add_css_class("lalarp-fact-strip")
        self._fact_commit = _Fact("Installed commit")
        self._fact_branch = _Fact("Branch")
        self._fact_built = _Fact("Built on")
        self._fact_rollback = _Fact("Rollback points")
        for f in (self._fact_commit, self._fact_branch, self._fact_built, self._fact_rollback):
            facts.append(f)
        hero.append(facts)

        bump_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bump_lbl = Gtk.Label(label="Bump VERSION", xalign=0, hexpand=True)
        bump_lbl.add_css_class("heading")
        bump_row.append(bump_lbl)
        for part, label, tip in (
            ("patch", "Patch", "Launcher/tooling/script fixes, minor local tweaks"),
            ("minor", "Minor", "New larp.exe / larp_pages.so release builds, upstream merges"),
            ("major", "Major", "Major rebases or breaking runtime/layout overhauls"),
        ):
            btn = Gtk.Button(label=label, tooltip_text=tip)
            btn.add_css_class("pill")
            if part == "minor":
                btn.add_css_class("lalarp-accent-button")
            btn.connect("clicked", lambda _b, p=part: on_bump_version(p))
            bump_row.append(btn)
        self._open_build_btn = _icon_button("document-open-symbolic", "Open BUILD.txt", lambda: None)
        bump_row.append(self._open_build_btn)
        hero.append(bump_row)

        hero_group.add(hero)
        page.add(hero_group)

        # --- Upstream sync -------------------------------------------------------------------------------------------
        up_group = Adw.PreferencesGroup(
            title=esc("Upstream Sync"),
            description=esc(
                "Runs maintenance/upstream-status.sh: base (larpcity/larp), larp-amd, carried patches, "
                "VIctory-Linux, Mesa, vkd3d-proton and Proton. It only updates remote-tracking refs."
            ),
        )
        up_row = make_action_row("Upstream status report", "maintenance/upstream-status.sh")
        self._up_quick = Gtk.Button(label="Check (no fetch)", valign=Gtk.Align.CENTER)
        self._up_quick.connect("clicked", lambda _b: on_run_upstream(False))
        self._up_fetch = Gtk.Button(label="Fetch & Check", valign=Gtk.Align.CENTER)
        self._up_fetch.add_css_class("suggested-action")
        self._up_fetch.connect("clicked", lambda _b: on_run_upstream(True))
        self._task_buttons += [self._up_quick, self._up_fetch]
        up_row.add_suffix(self._up_quick)
        up_row.add_suffix(self._up_fetch)
        up_group.add(up_row)

        log_frame = Gtk.Frame()
        log_frame.add_css_class("log-frame")
        log_frame.set_margin_top(10)
        self._log_buffer = Gtk.TextBuffer()
        self._log_buffer.set_text("Run a check to see what changed upstream since our last merge.\n")
        log_view = Gtk.TextView(buffer=self._log_buffer, editable=False, monospace=True, cursor_visible=False)
        log_view.add_css_class("log-view")
        log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._scroller = Gtk.ScrolledWindow(min_content_height=180, max_content_height=360, propagate_natural_height=True)
        self._scroller.set_child(log_view)
        log_frame.set_child(self._scroller)
        up_group.add(log_frame)
        page.add(up_group)

        # --- Merge queue ---------------------------------------------------------------------------------------------
        self._queue_group = Adw.PreferencesGroup(
            title=esc("Merge Queue"),
            description=esc("maintenance/MERGE-QUEUE.md — picks marked for merge, build and in-game test."),
        )
        self._queue_counts = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        q_head = Gtk.Box(spacing=6)
        q_head.append(self._queue_counts)
        self._queue_open = _icon_button("document-open-symbolic", "Open MERGE-QUEUE.md", lambda: None)
        q_head.append(self._queue_open)
        self._queue_group.set_header_suffix(q_head)
        page.add(self._queue_group)

        # --- Install history -----------------------------------------------------------------------------------------
        self._history_group = Adw.PreferencesGroup(
            title=esc("Install History & Rollback"),
            description=esc("Each maintenance/RESTORE-*.md note records one installed build and how to roll it back."),
        )
        page.add(self._history_group)

        # --- Backups -------------------------------------------------------------------------------------------------
        self._backups_group = Adw.PreferencesGroup(
            title=esc("Save Backups"),
            description=esc("backups/<label>-<date>/ — copies of Larp-amd-pr4/data taken before risky installs."),
        )
        b_head = Gtk.Box(spacing=6)
        self._backup_btn = Gtk.Button(label="Back Up Saves Now…", valign=Gtk.Align.CENTER)
        self._backup_btn.add_css_class("suggested-action")
        self._backup_btn.connect("clicked", lambda _b: on_backup_saves())
        self._backups_open = _icon_button("folder-open-symbolic", "Open backups folder", lambda: None)
        b_head.append(self._backup_btn)
        b_head.append(self._backups_open)
        self._backups_group.set_header_suffix(b_head)
        page.add(self._backups_group)

        # --- Mods ----------------------------------------------------------------------------------------------------
        self._mods_group = Adw.PreferencesGroup(
            title=esc("Mods"),
            description=esc("Native mods under mods/ built with their build-linux.sh."),
        )
        page.add(self._mods_group)

        # --- Notes ---------------------------------------------------------------------------------------------------
        self._notes_group = Adw.PreferencesGroup(
            title=esc("Planning Notes"),
            description=esc("Local-only maintenance notes: carried patches, scans and sync plans."),
        )
        refresh = _icon_button("view-refresh-symbolic", "Rescan workspace", on_refresh)
        self._notes_group.set_header_suffix(refresh)
        page.add(self._notes_group)

    # --- helpers -----------------------------------------------------------------------------------------------------

    def _clear(self, key: str, group: Adw.PreferencesGroup) -> None:
        for w in self._dynamic[key]:
            group.remove(w)
        self._dynamic[key] = []

    def _add(self, key: str, group: Adw.PreferencesGroup, row: Gtk.Widget) -> None:
        group.add(row)
        self._dynamic[key].append(row)

    def _rebind(self, btn: Gtk.Button, path: Path) -> None:
        handler = getattr(btn, "_lalarp_handler", None)
        if handler is not None:
            btn.disconnect(handler)
        btn._lalarp_handler = btn.connect("clicked", lambda _b: self._on_open_path(path))  # type: ignore[attr-defined]
        btn.set_sensitive(path.exists())

    # --- public API ----------------------------------------------------------------------------------------------------

    def set_task_running(self, running: bool) -> None:
        for btn in self._task_buttons:
            btn.set_sensitive(not running)
        for w in self._dynamic["mods"]:
            for child in getattr(w, "_lalarp_buttons", ()):
                child.set_sensitive(not running)

    def append_log(self, line: str) -> None:
        self._log_buffer.insert(self._log_buffer.get_end_iter(), line)
        if self._log_buffer.get_line_count() > 3000:
            ok, cut = self._log_buffer.get_iter_at_line(800)
            if ok:
                self._log_buffer.delete(self._log_buffer.get_start_iter(), cut)
        adj = self._scroller.get_vadjustment()
        if adj is not None:
            adj.set_value(adj.get_upper() - adj.get_page_size())

    def set_bench_trend(self, values: Sequence[float], latest_label: str = "") -> None:
        if not values:
            self._trend.set_values([], y_max=60)
            self._trend_lbl.set_label("No runs yet")
            return
        self._trend._max_points = max(2, min(20, len(values)))  # spread short histories across the tile
        self._trend.set_values(list(values), y_max=max(60.0, max(values) * 1.1))
        self._trend_lbl.set_label(latest_label or f"Latest {values[-1]:.1f} FPS · {len(values)} runs")

    def update(self, snap: WorkspaceSnapshot | None, build_txt: Path | None = None, source_head: str = "") -> None:
        self._root = snap.root if snap else None
        for key, group in (
            ("queue", self._queue_group),
            ("history", self._history_group),
            ("backups", self._backups_group),
            ("mods", self._mods_group),
            ("notes", self._notes_group),
        ):
            self._clear(key, group)
        child = self._queue_counts.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._queue_counts.remove(child)
            child = nxt

        for cls in ("pill-ok", "pill-warning", "pill-neutral", "pill-error"):
            self._sync_pill.remove_css_class(cls)

        if snap is None:
            self._version_lbl.set_label("v—")
            self._sync_pill.set_label("No workspace")
            self._sync_pill.add_css_class("pill-neutral")
            self._build_raw.set_label("")
            return

        b = snap.build
        self._version_lbl.set_label(f"v{snap.version or '?'}")
        if not b.raw:
            self._sync_pill.set_label("No BUILD.txt record")
            self._sync_pill.add_css_class("pill-warning")
        elif source_head and b.commit and not source_head.startswith(b.commit[:7]):
            self._sync_pill.set_label(f"lalarp-scan HEAD {source_head[:8]} is not installed (build {b.commit[:8]})")
            self._sync_pill.add_css_class("pill-warning")
        elif snap.version_matches_build:
            same = snap.version == b.version
            self._sync_pill.set_label(
                "VERSION matches installed build" if same else f"Tooling patch v{snap.version} on larp.exe build v{b.version}"
            )
            self._sync_pill.add_css_class("pill-ok")
        else:
            self._sync_pill.set_label(f"VERSION v{snap.version} · installed build v{b.version or '?'}")
            self._sync_pill.add_css_class("pill-warning")
        self._build_raw.set_label(b.raw or "Larp-amd-pr4/BUILD.txt not found.")
        self._fact_commit.value.set_label(b.commit or "—")
        self._fact_branch.value.set_label(b.branch or "—")
        self._fact_built.value.set_label(b.built_on or "—")
        self._fact_rollback.value.set_label(str(len(snap.rollbacks)))
        if build_txt is not None:
            self._rebind(self._open_build_btn, build_txt)

        # Merge queue
        maint = snap.root / "maintenance"
        self._rebind(self._queue_open, maint / "MERGE-QUEUE.md")
        counts: dict[str, int] = {}
        for item in snap.queue:
            counts[item.state] = counts.get(item.state, 0) + 1
        for state in ("tested", "merged", "queued", "inactive", "declined", "dropped"):
            if counts.get(state):
                label, cls = _QUEUE_PILLS[state]
                self._queue_counts.append(_pill(f"{counts[state]} {label.lower()}", cls))
        if not snap.queue:
            self._add("queue", self._queue_group, make_action_row("Queue is empty", "No MERGE-QUEUE.md table rows."))
        for item in snap.queue:
            self._add("queue", self._queue_group, self._queue_row(item))

        # Install history
        current = b.commit
        if not snap.rollbacks:
            self._add("history", self._history_group, make_action_row("No RESTORE notes yet", str(maint)))
        for i, note in enumerate(snap.rollbacks):
            row = make_action_row(note.title, f"{note.when} · {note.path.name}")
            row.add_css_class("lalarp-timeline-row")
            dot = Gtk.Box(valign=Gtk.Align.CENTER)
            dot.add_css_class("lalarp-timeline-dot")
            if note.commit and current and note.commit.startswith(current[:7]):
                dot.add_css_class("lalarp-timeline-live")
                row.add_suffix(_pill("Installed", "pill-ok"))
            elif i == 0:
                dot.add_css_class("lalarp-timeline-recent")
            row.add_prefix(dot)
            if note.commit:
                chip = Gtk.Label(label=note.commit[:8], valign=Gtk.Align.CENTER)
                chip.add_css_class("lalarp-commit-chip")
                row.add_suffix(chip)
            row.add_suffix(_icon_button("document-open-symbolic", "Open rollback notes", lambda p=note.path: self._on_open_path(p)))
            self._add("history", self._history_group, row)

        # Backups
        self._rebind(self._backups_open, snap.root / "backups")
        if not snap.backups:
            self._add("backups", self._backups_group, make_action_row("No backups yet", str(snap.root / "backups")))
        for bk in snap.backups:
            row = make_action_row(bk.label.capitalize(), f"{bk.when} · {format_bytes(bk.size_bytes)} · {bk.name}")
            row.add_prefix(Gtk.Image(icon_name="drive-multidisk-symbolic"))
            if bk.has_saves:
                row.add_suffix(_pill("Saves", "pill-cyan"))
            row.add_suffix(_icon_button("folder-open-symbolic", "Open backup folder", lambda p=bk.path: self._on_open_path(p)))
            self._add("backups", self._backups_group, row)

        # Mods
        if not snap.mods:
            self._add("mods", self._mods_group, make_action_row("No mods found", str(snap.root / "mods")))
        for mod in snap.mods:
            sub = f"mods/{mod.name}"
            if mod.dll is not None:
                sub += f" · {mod.dll.name}"
            if mod.has_bridge:
                sub += " · Linux bridge service"
            row = make_action_row(mod.title, sub)
            row.add_prefix(Gtk.Image(icon_name="application-x-addon-symbolic"))
            row.add_suffix(_pill("Built" if mod.built else "Not built", "pill-ok" if mod.built else "pill-warning"))
            buttons: list[Gtk.Button] = []
            if mod.has_build_script:
                bb = Gtk.Button(label="Rebuild" if mod.built else "Build", valign=Gtk.Align.CENTER)
                bb.connect("clicked", lambda _b, n=mod.name: self._on_build_mod(n))
                row.add_suffix(bb)
                buttons.append(bb)
            row.add_suffix(_icon_button("folder-open-symbolic", "Open mod folder", lambda p=mod.path: self._on_open_path(p)))
            row._lalarp_buttons = buttons  # type: ignore[attr-defined]
            self._add("mods", self._mods_group, row)

        # Notes
        others = [n for n in snap.notes if n.kind not in ("rollback", "queue")]
        if not others:
            self._add("notes", self._notes_group, make_action_row("No notes", str(maint)))
        for note in others:
            row = make_action_row(note.title, f"{note.when} · {note.path.name}")
            row.add_prefix(Gtk.Image(icon_name=_NOTE_ICONS.get(note.kind, "text-x-generic-symbolic")))
            row.set_activatable(True)
            row.connect("activated", lambda _r, p=note.path: self._on_open_path(p))
            row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
            self._add("notes", self._notes_group, row)

    def _queue_row(self, item: QueueItem) -> Gtk.Widget:
        label, cls = _QUEUE_PILLS.get(item.state, ("Queued", "pill-accent"))
        title = item.what or item.item
        sub = " · ".join(x for x in (item.item if item.what else "", item.source) if x)
        row = make_expander_row(title, sub)
        row.add_suffix(_pill(label, cls))
        if item.status:
            detail = make_action_row("Status", item.status)
            row.add_row(detail)
        if item.section and "declined" in item.section.lower():
            row.add_row(make_action_row("Section", item.section))
        row.set_enable_expansion(bool(item.status) or bool(item.section and "declined" in item.section.lower()))
        return row
