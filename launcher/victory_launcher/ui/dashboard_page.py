"""Play & Status dashboard page for LaLarp: hero launch card, quick controls, session telemetry, readiness, and logs."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gtk, Pango

from victory_launcher import config
from victory_launcher.core.commands import profile_dir_path
from victory_launcher.core.larp_config import PlayLogSummary, PlayScriptState
from victory_launcher.core.larp_layout import read_build_version, resolve_layout
from victory_launcher.core.readiness import ReadinessReport, StepStatus
from victory_launcher.core.run_conf import RunConfDocument
from victory_launcher.ui.markup import esc, make_action_row
from victory_launcher.ui.responsive import ResponsivePage

_QUICK_RESOLUTIONS: tuple[tuple[str, str], ...] = (
    ("2560x1440", "1440p (2560×1440)"),
    ("3840x2160", "4K (3840×2160)"),
    ("1920x1080", "1080p (1920×1080)"),
    ("3440x1440", "UWQHD (3440×1440)"),
    ("5120x1440", "DQHD (5120×1440)"),
    ("1664x936", "936p (1664×936)"),
    ("1280x720", "720p (1280×720)"),
)

_QUICK_FPS: tuple[tuple[str, str], ...] = (
    ("60", "60 FPS Cap"),
    ("40", "40 FPS Cap"),
    ("30", "30 FPS Cap"),
)

_QUICK_UPSCALERS: tuple[tuple[str, str], ...] = (
    ("fsr", "AMD FSR"),
    ("dlss", "NVIDIA DLSS"),
    ("off", "Off (Title Built-in)"),
)

_QUICK_SCALES: tuple[tuple[str, str], ...] = (
    ("1.0", "1.00× Native AA"),
    ("0.77", "0.77× Ultra Quality"),
    ("0.667", "0.667× Quality"),
    ("0.58", "0.58× Balanced"),
    ("0.5", "0.50× Performance"),
)

_QUICK_CONSOLES: tuple[tuple[str, str], ...] = (
    ("series-x", "Xbox Series X"),
    ("series-s", "Xbox Series S"),
)


def _pill_class(status: StepStatus) -> tuple[str, str]:
    if status is StepStatus.OK:
        return "Ready", "pill-ok"
    if status is StepStatus.NEEDS_ACTION:
        return "Needed", "pill-error"
    if status is StepStatus.WARNING:
        return "Pending", "pill-warning"
    return "Optional", "pill-neutral"


class _MiniStatCard(Gtk.Box):
    """Compact telemetry card for the last play.log session."""

    def __init__(self, title: str, *, accent_cls: str) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
        self.add_css_class("card")
        self.add_css_class("lalarp-stat-card")
        self.add_css_class(accent_cls)

        eyebrow = Gtk.Label(label=title.upper(), xalign=0)
        eyebrow.add_css_class("bench-eyebrow")
        self._val = Gtk.Label(label="—", xalign=0)
        self._val.add_css_class("lalarp-stat-value")
        self._sub = Gtk.Label(label="", xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self._sub.add_css_class("caption")
        self._sub.add_css_class("dimmed")
        self.append(eyebrow)
        self.append(self._val)
        self.append(self._sub)

    def set_stat(self, value: str, subtitle: str) -> None:
        self._val.set_label(value)
        self._sub.set_label(subtitle)


class DashboardPage(Gtk.Box):
    """Main landing page for starting/stopping LaLarp, quick launch tweaks, session telemetry & logs."""

    def __init__(
        self,
        *,
        on_play: Callable[[bool], None],
        on_stop: Callable[[], None],
        on_choose_repo: Callable[[], None],
        on_open_profile_dir: Callable[[], None],
        on_open_prepare: Callable[[], None],
        on_open_settings: Callable[[], None],
        on_recheck_setup: Callable[[], None],
        on_quick_step: Callable[[str], None],
        on_quick_launch_change: Callable[[dict[str, object]], None],
        on_load_last_log: Callable[[], None],
        on_create_report: Callable[[], None],
        on_zip_logs: Callable[[], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._on_play = on_play
        self._on_stop = on_stop
        self._on_quick_step = on_quick_step
        self._on_quick_launch_change = on_quick_launch_change
        self._on_open_settings = on_open_settings
        self._running = False
        self._syncing_quick = False
        self._readiness: ReadinessReport | None = None
        self._readiness_action_buttons: list[Gtk.Button] = []

        self._page = ResponsivePage(max_width=1600)
        self.append(self._page)

        # --- Hero Launch Card ---
        hero_group = Adw.PreferencesGroup()
        hero_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        hero_card.add_css_class("card")
        hero_card.add_css_class("lalarp-hero-card")

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        emblem = Gtk.Image(icon_name=config.APP_ID, pixel_size=52, valign=Gtk.Align.CENTER)
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, valign=Gtk.Align.CENTER)

        title_line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._hero_title = Gtk.Label(label="LaLarp", xalign=0)
        self._hero_title.add_css_class("title-1")
        self._hero_ver_pill = Gtk.Label(label="", valign=Gtk.Align.CENTER)
        self._hero_ver_pill.add_css_class("status-pill")
        self._hero_ver_pill.add_css_class("pill-accent")
        self._hero_ver_pill.set_visible(False)
        title_line.append(self._hero_title)
        title_line.append(self._hero_ver_pill)

        self._hero_subtitle = Gtk.Label(
            label="Select your LarpPatched workspace folder to get started.",
            xalign=0,
            wrap=True,
        )
        self._hero_subtitle.add_css_class("dimmed")
        title_box.append(title_line)
        title_box.append(self._hero_subtitle)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, valign=Gtk.Align.CENTER)
        edit_cfg_btn = Gtk.Button(label="All Settings")
        edit_cfg_btn.add_css_class("pill")
        edit_cfg_btn.connect("clicked", lambda _b: self._on_open_settings())

        self._play_btn = Gtk.Button(label="Launch LaLarp")
        self._play_btn.add_css_class("pill")
        self._play_btn.add_css_class("lalarp-play-cta")
        self._play_btn.connect("clicked", self._on_primary_clicked)

        btn_box.append(edit_cfg_btn)
        btn_box.append(self._play_btn)

        top_row.append(emblem)
        top_row.append(title_box)
        top_row.append(btn_box)
        hero_card.append(top_row)

        # --- Quick Launch Controls Strip ---
        quick_strip = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        quick_strip.add_css_class("lalarp-quick-strip")
        self._quick_strip = quick_strip

        dropdown_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, hexpand=True)
        self._quick_res = self._make_quick_combo("Output Resolution", _QUICK_RESOLUTIONS)
        self._quick_fps = self._make_quick_combo("Frame Cap", _QUICK_FPS)
        self._quick_up = self._make_quick_combo("Upscaler", _QUICK_UPSCALERS)
        self._quick_scale = self._make_quick_combo("Render Scale", _QUICK_SCALES)
        self._quick_console = self._make_quick_combo("Console Target", _QUICK_CONSOLES)

        for field_box, dd in (
            self._quick_res,
            self._quick_fps,
            self._quick_up,
            self._quick_scale,
            self._quick_console,
        ):
            dd.connect("notify::selected", self._on_quick_dropdown_changed)
            dropdown_row.append(field_box)
        quick_strip.append(dropdown_row)

        toggles_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, hexpand=True)
        self._tgl_mangohud = Gtk.ToggleButton(label="MangoHud Overlay")
        self._tgl_mangohud.add_css_class("lalarp-toggle-pill")
        self._tgl_mangohud.set_tooltip_text("Toggle MANGOHUD=1 in play-lalarp.sh")
        self._tgl_mangohud.connect("toggled", self._on_quick_toggle_changed)

        self._tgl_discord = Gtk.ToggleButton(label="Discord Rich Presence")
        self._tgl_discord.add_css_class("lalarp-toggle-pill")
        self._tgl_discord.set_tooltip_text("Toggle RPC_APP_ID in play-lalarp.sh")
        self._tgl_discord.connect("toggled", self._on_quick_toggle_changed)

        self._tgl_transfer_q = Gtk.ToggleButton(label="RADV Transfer Queue")
        self._tgl_transfer_q.add_css_class("lalarp-toggle-pill")
        self._tgl_transfer_q.set_tooltip_text("Toggle TRANSFER_QUEUE=1 (SDMA copy queue)")
        self._tgl_transfer_q.connect("toggled", self._on_quick_toggle_changed)

        spacer = Gtk.Box(hexpand=True)
        hotkeys_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
        for key_txt, desc_txt in (("F9", "Perf"), ("F10", "Menu"), ("F6", "Mouse"), ("Alt+Enter", "Fullscreen")):
            k = Gtk.Label(label=key_txt)
            k.add_css_class("larp-kbd")
            d = Gtk.Label(label=desc_txt)
            d.add_css_class("caption")
            d.add_css_class("dimmed")
            hotkeys_box.append(k)
            hotkeys_box.append(d)

        toggles_row.append(self._tgl_mangohud)
        toggles_row.append(self._tgl_discord)
        toggles_row.append(self._tgl_transfer_q)
        toggles_row.append(spacer)
        toggles_row.append(hotkeys_box)
        quick_strip.append(toggles_row)

        hero_card.append(quick_strip)
        hero_group.add(hero_card)
        self._page.add(hero_group)

        # --- Last Session Telemetry (from Larp-amd-pr4/logs/play.log) ---
        self._session_group = Adw.PreferencesGroup(
            title=esc("Last Session Telemetry (play.log)"),
            description=esc("In-world frame statistics and active runtime facts from your latest play session."),
        )
        stat_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, homogeneous=True)
        self._stat_fps = _MiniStatCard("Average FPS", accent_cls="lalarp-stat-coral")
        self._stat_ms = _MiniStatCard("Frame / GPU Wait", accent_cls="lalarp-stat-cyan")
        self._stat_draws = _MiniStatCard("Draws / Frame", accent_cls="lalarp-stat-amber")
        self._stat_spikes = _MiniStatCard("Long Frames (>=50ms)", accent_cls="lalarp-stat-blue")
        stat_row.append(self._stat_fps)
        stat_row.append(self._stat_ms)
        stat_row.append(self._stat_draws)
        stat_row.append(self._stat_spikes)

        self._session_facts_lbl = Gtk.Label(label="", xalign=0, wrap=True)
        self._session_facts_lbl.add_css_class("caption")
        self._session_facts_lbl.add_css_class("dimmed")
        self._session_facts_lbl.set_margin_top(6)

        session_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        session_box.append(stat_row)
        session_box.append(self._session_facts_lbl)
        self._session_group.add(session_box)
        self._session_group.set_visible(False)
        self._page.add(self._session_group)

        # --- Readiness Group ---
        self._readiness_group = Adw.PreferencesGroup(
            title=esc("Runtime Readiness"),
            description=esc("Checks title executable, Proton prefix, vkd3d-proton, larp.exe, RADV, and caches."),
        )
        readiness_header_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
        recheck_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh Readiness Checks")
        recheck_btn.add_css_class("flat")
        recheck_btn.connect("clicked", lambda _b: on_recheck_setup())
        open_prep_btn = Gtk.Button(label="Build & Toolchain")
        open_prep_btn.add_css_class("flat")
        open_prep_btn.connect("clicked", lambda _b: on_open_prepare())
        readiness_header_btns.append(recheck_btn)
        readiness_header_btns.append(open_prep_btn)
        self._readiness_group.set_header_suffix(readiness_header_btns)
        self._readiness_rows: list[Gtk.Widget] = []
        self._page.add(self._readiness_group)

        # --- Workspace & Paths Group ---
        repo_group = Adw.PreferencesGroup(title=esc("Workspace & Paths"))

        self._repo_row = make_action_row("Workspace Folder", "Not configured")
        self._repo_row.set_subtitle_selectable(True)
        repo_btn = Gtk.Button(label="Change…", valign=Gtk.Align.CENTER)
        repo_btn.connect("clicked", lambda _b: on_choose_repo())
        self._repo_row.add_suffix(repo_btn)
        repo_group.add(self._repo_row)

        self._game_row = make_action_row("Title Executable (TITLE_EXE)", "Not configured")
        self._game_row.set_subtitle_selectable(True)
        repo_group.add(self._game_row)

        self._profile_dir_row = make_action_row("Saves & Data Folder", "Select your workspace first")
        self._profile_dir_row.set_subtitle_selectable(True)
        self._open_profile_btn = Gtk.Button(label="Open Folder", valign=Gtk.Align.CENTER)
        self._open_profile_btn.set_tooltip_text("Open the saves and settings directory in your file manager")
        self._open_profile_btn.set_sensitive(False)
        self._open_profile_btn.connect("clicked", lambda _b: on_open_profile_dir())
        self._profile_dir_row.add_suffix(self._open_profile_btn)
        repo_group.add(self._profile_dir_row)
        self._page.add(repo_group)

        # --- Live Output & Log ---
        log_group = Adw.PreferencesGroup(
            title=esc("Live Output & play.log"),
            description="Streaming output from Play, Build, and Toolchain commands, or the tail of Larp-amd-pr4/logs/play.log.",
        )
        log_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
        load_last_btn = Gtk.Button(label="Load play.log")
        load_last_btn.add_css_class("flat")
        load_last_btn.connect("clicked", lambda _b: on_load_last_log())
        copy_btn = Gtk.Button(icon_name="edit-copy-symbolic", tooltip_text="Copy Log")
        copy_btn.add_css_class("flat")
        copy_btn.connect("clicked", self._on_copy_log)
        clear_btn = Gtk.Button(icon_name="edit-clear-symbolic", tooltip_text="Clear Log")
        clear_btn.add_css_class("flat")
        clear_btn.connect("clicked", lambda _b: self.clear_log())
        log_actions.append(load_last_btn)
        log_actions.append(copy_btn)
        log_actions.append(clear_btn)
        log_group.set_header_suffix(log_actions)

        self._log_buffer = Gtk.TextBuffer()
        self._log_view = Gtk.TextView(
            buffer=self._log_buffer,
            editable=False,
            cursor_visible=False,
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            monospace=True,
        )
        self._log_view.add_css_class("log-view")

        scroller = Gtk.ScrolledWindow(
            min_content_height=220,
            max_content_height=340,
            vexpand=False,
            hexpand=True,
        )
        scroller.add_css_class("log-frame")
        scroller.set_child(self._log_view)
        self._log_scroller = scroller
        log_group.add(scroller)
        self._page.add(log_group)

        # --- Crash & Diagnostic Report Card ---
        diag_group = Adw.PreferencesGroup()
        diag_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        diag_card.add_css_class("card")
        diag_card.add_css_class("diagnostic-card")
        diag_icon = Gtk.Image(icon_name="dialog-warning-symbolic", pixel_size=28, valign=Gtk.Align.CENTER)
        diag_icon.add_css_class("diagnostic-icon")
        diag_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        diag_title = Gtk.Label(label="Need to share a crash or GPU log?", xalign=0, wrap=True)
        diag_title.add_css_class("heading")
        diag_body = Gtk.Label(
            label="Bundle play.log, launch scripts, hardware, and vulkaninfo into Larp-amd-pr4/diagnostics/, or run larp.exe zip-logs.",
            xalign=0,
            wrap=True,
        )
        diag_body.add_css_class("body")
        diag_text.append(diag_title)
        diag_text.append(diag_body)

        diag_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, valign=Gtk.Align.CENTER)
        zip_btn = Gtk.Button(label="zip-logs")
        zip_btn.add_css_class("pill")
        zip_btn.set_tooltip_text("Run larp.sh run zip-logs to create a redacted archive in Larp-amd-pr4/logs/")
        zip_btn.connect("clicked", lambda _b: on_zip_logs())
        self._report_btn = Gtk.Button(label="Create Diagnostic Report")
        self._report_btn.add_css_class("pill")
        self._report_btn.add_css_class("destructive-action")
        self._report_btn.connect("clicked", lambda _b: on_create_report())
        diag_btns.append(zip_btn)
        diag_btns.append(self._report_btn)

        diag_card.append(diag_icon)
        diag_card.append(diag_text)
        diag_card.append(diag_btns)
        diag_group.add(diag_card)
        self._page.add(diag_group)

    @staticmethod
    def _make_quick_combo(title: str, choices: tuple[tuple[str, str], ...]) -> tuple[Gtk.Box, Gtk.DropDown]:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
        box.add_css_class("lalarp-quick-field")
        lbl = Gtk.Label(label=title.upper(), xalign=0)
        lbl.add_css_class("bench-eyebrow")
        dd = Gtk.DropDown.new_from_strings([label for _, label in choices])
        dd.choices_values = [val for val, _ in choices]  # type: ignore[attr-defined]
        dd.set_hexpand(True)
        box.append(lbl)
        box.append(dd)
        return box, dd

    @staticmethod
    def _set_dropdown_value(dd: Gtk.DropDown, val: str) -> None:
        vals: list[str] = list(dd.choices_values)  # type: ignore[attr-defined]
        norm = val.strip().lower()
        for idx, candidate in enumerate(vals):
            if candidate.lower() == norm:
                dd.set_selected(idx)
                return
        # Handle float variants like "0.67" -> "0.667"
        if norm in ("1", "1.00"):
            for idx, candidate in enumerate(vals):
                if candidate == "1.0":
                    dd.set_selected(idx)
                    return

    @staticmethod
    def _get_dropdown_value(dd: Gtk.DropDown) -> str:
        vals: list[str] = list(dd.choices_values)  # type: ignore[attr-defined]
        idx = dd.get_selected()
        return vals[idx] if 0 <= idx < len(vals) else vals[0]

    def _on_quick_dropdown_changed(self, *_args: object) -> None:
        if self._syncing_quick:
            return
        self._emit_quick_launch_state()

    def _on_quick_toggle_changed(self, *_args: object) -> None:
        if self._syncing_quick:
            return
        self._emit_quick_launch_state()

    def _emit_quick_launch_state(self) -> None:
        up = self._get_dropdown_value(self._quick_up[1])
        self._quick_scale[0].set_sensitive(up in ("fsr", "dlss"))
        self._on_quick_launch_change(
            {
                "resolution": self._get_dropdown_value(self._quick_res[1]),
                "frame_rate": self._get_dropdown_value(self._quick_fps[1]),
                "upscaler": up,
                "upscaler_scale": self._get_dropdown_value(self._quick_scale[1]),
                "console": self._get_dropdown_value(self._quick_console[1]),
                "mangohud": self._tgl_mangohud.get_active(),
                "discord_rpc": self._tgl_discord.get_active(),
                "transfer_queue": self._tgl_transfer_q.get_active(),
            }
        )

    def _on_primary_clicked(self, _btn: Gtk.Button) -> None:
        if self._running:
            self._on_stop()
        else:
            self._on_play(False)

    def _on_copy_log(self, _btn: Gtk.Button) -> None:
        start, end = self._log_buffer.get_bounds()
        text = self._log_buffer.get_text(start, end, False)
        display = Gdk.Display.get_default()
        if display is not None:
            display.get_clipboard().set(text)

    def append_log(self, line: str) -> None:
        end_iter = self._log_buffer.get_end_iter()
        self._log_buffer.insert(end_iter, line)
        if self._log_buffer.get_line_count() > 4000:
            cut_start = self._log_buffer.get_start_iter()
            ok, cut_end = self._log_buffer.get_iter_at_line(1000)
            if ok:
                self._log_buffer.delete(cut_start, cut_end)
        adj = self._log_scroller.get_vadjustment()
        if adj is not None:
            adj.set_value(adj.get_upper() - adj.get_page_size())

    def set_log_text(self, text: str) -> None:
        self._log_buffer.set_text(text)
        adj = self._log_scroller.get_vadjustment()
        if adj is not None:
            adj.set_value(adj.get_upper() - adj.get_page_size())

    def clear_log(self) -> None:
        self._log_buffer.set_text("")

    def set_report_busy(self, busy: bool) -> None:
        self._report_btn.set_sensitive(not busy)
        self._report_btn.set_label("Collecting…" if busy else "Create Diagnostic Report")

    def get_log_text(self) -> str:
        start, end = self._log_buffer.get_bounds()
        return self._log_buffer.get_text(start, end, False)

    def set_running_state(self, *, running: bool, label: str = "", active_scopes: list[str] | None = None) -> None:
        self._running = running
        if running:
            self._play_btn.set_visible(True)
            self._play_btn.set_label("Stop Session")
            self._play_btn.remove_css_class("lalarp-play-cta")
            self._play_btn.add_css_class("destructive-action")
            self._play_btn.set_sensitive(True)
            scope_note = f" ({', '.join(active_scopes)})" if active_scopes else ""
            self._hero_subtitle.set_label(f"Running: {label or 'LaLarp session'}{scope_note}")
        else:
            self._play_btn.set_label("Launch LaLarp")
            self._play_btn.remove_css_class("destructive-action")
            self._play_btn.add_css_class("lalarp-play-cta")
            self._apply_readiness_to_hero()
        idle = not self._running
        self._quick_strip.set_sensitive(idle)
        for btn in self._readiness_action_buttons:
            btn.set_sensitive(idle)

    def update_play_script_state(self, doc: RunConfDocument | None, script_state: PlayScriptState | None) -> None:
        self._syncing_quick = True
        try:
            if doc is None:
                self._quick_strip.set_sensitive(False)
                return
            self._quick_strip.set_sensitive(not self._running)
            res = doc.explicit.get("LARP_RESOLUTION") or "2560x1440"
            fps = doc.explicit.get("LARP_FRAME_RATE") or doc.explicit.get("FRAME_RATE") or "60"
            up = (doc.explicit.get("LARP_UPSCALER") or "fsr").lower()
            scale = doc.explicit.get("LARP_UPSCALER_SCALE") or "0.667"
            console = (doc.explicit.get("CONSOLE") or "series-x").lower()

            self._set_dropdown_value(self._quick_res[1], res)
            self._set_dropdown_value(self._quick_fps[1], fps)
            self._set_dropdown_value(self._quick_up[1], up)
            self._set_dropdown_value(self._quick_scale[1], scale)
            self._set_dropdown_value(self._quick_console[1], console)
            self._quick_scale[0].set_sensitive(up in ("fsr", "dlss"))

            if script_state is not None:
                self._tgl_mangohud.set_active(script_state.mangohud)
                self._tgl_discord.set_active(script_state.discord_rpc)
                tq = script_state.switches.get("TRANSFER_QUEUE", doc.explicit.get("TRANSFER_QUEUE", "0"))
                self._tgl_transfer_q.set_active(tq == "1")
        finally:
            self._syncing_quick = False

    def update_session_summary(self, summary: PlayLogSummary | None) -> None:
        if summary is None or not summary.exists:
            self._session_group.set_visible(False)
            return
        has_perf = summary.sample_count > 0
        has_facts = bool(summary.gpu_adapter or summary.mods_loaded or summary.dstorage_entries)
        self._session_group.set_visible(has_perf or has_facts)
        if not (has_perf or has_facts):
            return

        if has_perf:
            self._stat_fps.set_stat(
                f"{summary.avg_fps:.1f} FPS",
                f"Median {summary.median_fps:.1f} · Range {summary.min_fps:.0f}–{summary.max_fps:.0f} ({summary.sample_count}s)",
            )
            self._stat_ms.set_stat(
                f"{summary.avg_frame_ms:.1f} ms",
                f"GPU {summary.avg_gpu_wait_ms:.1f} ms · Prep {summary.avg_preparing_ms:.1f} ms",
            )
            self._stat_draws.set_stat(
                f"{summary.avg_draws:,.0f}",
                f"Copy {summary.avg_copy_ms:.1f} ms/frame",
            )
            self._stat_spikes.set_stat(
                f"{summary.long_frames_50ms}",
                f">100 ms: {summary.long_frames_100ms} · Longest {summary.longest_frame_ms:.0f} ms"
                if summary.longest_frame_ms > 0
                else "No >50 ms spikes recorded",
            )
        else:
            self._stat_fps.set_stat("No samples", "Menu / startup only")
            self._stat_ms.set_stat("—", "No in-world frame windows")
            self._stat_draws.set_stat("—", "—")
            self._stat_spikes.set_stat("0", "—")

        facts: list[str] = []
        if summary.gpu_adapter:
            facts.append(f"GPU: {summary.gpu_adapter}")
        if summary.rdna_generation:
            facts.append(summary.rdna_generation)
        if summary.wave_lanes:
            facts.append(f"Wave{summary.wave_lanes}")
        if summary.mods_loaded:
            facts.append(f"Mods: {', '.join(summary.mods_loaded)}")
        if summary.shader_replace_usable:
            facts.append(f"Shader replacements: {summary.shader_replace_usable}")
        if summary.dstorage_entries:
            facts.append(f"DStorage: {summary.dstorage_entries:,} entries ({summary.dstorage_mb:,} MB)")
        self._session_facts_lbl.set_label("  ·  ".join(facts))

    def update_repo_and_readiness(
        self,
        repo: Path | None,
        doc: RunConfDocument | None,
        readiness: ReadinessReport | None,
    ) -> None:
        self._readiness = readiness
        self._repo_row.set_subtitle(str(repo) if repo else "Not configured")

        if repo is not None:
            ver = read_build_version(repo)
            if ver:
                self._hero_ver_pill.set_label(ver)
                self._hero_ver_pill.set_visible(True)
            else:
                self._hero_ver_pill.set_visible(False)
            pdir = profile_dir_path(repo)
            self._open_profile_btn.set_sensitive(True)
            if pdir.is_dir():
                try:
                    entries = sum(1 for _ in pdir.iterdir())
                except OSError:
                    entries = 0
                note = f" ({entries} item{'s' if entries != 1 else ''})" if entries else " (empty)"
                self._profile_dir_row.set_subtitle(esc(f"{pdir}{note}"))
            else:
                self._profile_dir_row.set_subtitle(esc(f"{pdir} (will be created when opened)"))
        else:
            self._hero_ver_pill.set_visible(False)
            self._profile_dir_row.set_subtitle("Workspace not configured")
            self._open_profile_btn.set_sensitive(False)

        if doc is None:
            self._game_row.set_subtitle("Workspace not configured")
        else:
            title_exe = doc.explicit.get("TITLE_EXE") or doc.explicit.get("GAME", "")
            self._game_row.set_subtitle(title_exe if title_exe else "Not set in play-amd-pr4.conf")

        for old in self._readiness_rows:
            self._readiness_group.remove(old)
        self._readiness_rows.clear()
        self._readiness_action_buttons.clear()

        if readiness is not None:
            if not readiness.game_dir_valid:
                self._readiness_group.set_description(esc("Set TITLE_EXE in LaLarp Settings or play-amd-pr4.conf."))
            elif not readiness.binary.exists:
                self._readiness_group.set_description(esc("Build larp.exe in Build & Toolchain before playing."))
            else:
                self._readiness_group.set_description(esc("All required runtime checks passed — ready to launch."))
            for item in readiness.items:
                row = make_action_row(item.title, item.summary)
                pill_text, pill_cls = _pill_class(item.status)
                pill = Gtk.Label(label=pill_text, valign=Gtk.Align.CENTER)
                pill.add_css_class("status-pill")
                pill.add_css_class(pill_cls)
                row.add_suffix(pill)
                if item.action_label and item.status in (StepStatus.NEEDS_ACTION, StepStatus.WARNING, StepStatus.OPTIONAL):
                    btn = Gtk.Button(label=item.action_label, valign=Gtk.Align.CENTER)
                    btn.connect("clicked", lambda _b, sid=item.step_id: self._on_quick_step(sid))
                    row.add_suffix(btn)
                    self._readiness_action_buttons.append(btn)
                self._readiness_group.add(row)
                self._readiness_rows.append(row)
        else:
            self._readiness_group.set_description(esc("Select your LarpPatched workspace to inspect readiness."))

        if not self._running:
            self._apply_readiness_to_hero()

    def _apply_readiness_to_hero(self) -> None:
        r = self._readiness
        self._play_btn.set_visible(True)
        if r is None:
            self._play_btn.set_sensitive(False)
            self._hero_subtitle.set_label("Select your LarpPatched workspace folder with Change… below.")
            return
        if r.can_play:
            self._play_btn.set_sensitive(True)
            layout = resolve_layout(r.repo)
            self._hero_subtitle.set_label(f"Ready to launch via {layout.play_script.name} → {layout.runtime_dir.name}")
        else:
            self._play_btn.set_sensitive(False)
            if not r.game_dir_valid:
                self._hero_subtitle.set_label("Configure TITLE_EXE in LaLarp Settings to enable Launch.")
            elif not r.binary.exists:
                self._hero_subtitle.set_label("larp.exe is missing — build it on the Build & Toolchain page.")
            else:
                self._hero_subtitle.set_label("Check Runtime Readiness below.")
