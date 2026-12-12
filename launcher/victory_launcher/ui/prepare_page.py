"""Build & Toolchain page for LaLarp: build larp.exe, init prefix, build vkd3d/RADV/Discord RPC, swap binaries."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

from victory_launcher.core.cache_status import format_bytes
from victory_launcher.core.larp_config import LarpBinaryVariant
from victory_launcher.core.larp_layout import read_build_version, resolve_layout
from victory_launcher.core.readiness import ReadinessReport, StepStatus
from victory_launcher.ui.markup import esc, make_action_row
from victory_launcher.ui.responsive import ResponsivePage


def _step_badge(status: StepStatus) -> tuple[str, str]:
    if status is StepStatus.OK:
        return "Ready", "pill-ok"
    if status is StepStatus.NEEDS_ACTION:
        return "Needed", "pill-error"
    if status is StepStatus.WARNING:
        return "Pending", "pill-warning"
    return "Optional", "pill-neutral"


class PreparePage(Gtk.Box):
    """Build, toolchain, and binary variant management page for LaLarp."""

    def __init__(
        self,
        *,
        on_run_step: Callable[[str], None],
        on_switch_binary: Callable[[str], None],
        on_stop_task: Callable[[], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._on_run_step = on_run_step
        self._on_switch_binary = on_switch_binary
        self._on_stop_task = on_stop_task
        self._task_running = False
        self._step_buttons: list[Gtk.Button] = []
        self._variant_rows: list[Gtk.Widget] = []
        self._variant_buttons: list[Gtk.Button] = []

        page = ResponsivePage(max_width=1600)
        self.append(page)

        # --- Active Build Overview ---
        auto_group = Adw.PreferencesGroup(
            title=esc("LaLarp Build & Toolchain"),
            description=esc(
                "Compile larp.exe, larp_pages.so, and shader replacements from lalarp-scan, or build vkd3d-proton and patched RADV."
            ),
        )
        self._auto_row = make_action_row("Active Build Status", "Checking workspace status…")
        self._build_txt_row = make_action_row("BUILD.txt Metadata", "—")
        self._build_txt_row.set_subtitle_selectable(True)

        auto_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, valign=Gtk.Align.CENTER)
        self._stop_btn = Gtk.Button(label="Stop")
        self._stop_btn.add_css_class("destructive-action")
        self._stop_btn.set_visible(False)
        self._stop_btn.connect("clicked", lambda _b: self._on_stop_task())

        self._diag_build_btn = Gtk.Button(label="Build Diag")
        self._diag_build_btn.set_tooltip_text("Run build.sh --install --diag (with diagnostics feature)")
        self._diag_build_btn.connect("clicked", lambda _b: self._on_run_step("build_diag"))

        self._build_top_btn = Gtk.Button(label="Build & Install")
        self._build_top_btn.add_css_class("suggested-action")
        self._build_top_btn.connect("clicked", lambda _b: self._on_run_step("build"))

        auto_btns.append(self._stop_btn)
        auto_btns.append(self._diag_build_btn)
        auto_btns.append(self._build_top_btn)
        self._auto_row.add_suffix(auto_btns)
        auto_group.add(self._auto_row)
        auto_group.add(self._build_txt_row)
        self._step_buttons.extend([self._build_top_btn, self._diag_build_btn])
        page.add(auto_group)

        # --- Toolchain Steps ---
        steps_group = Adw.PreferencesGroup(title=esc("Toolchain & Dependencies"))
        self._step_rows: dict[str, tuple[Adw.ActionRow, Gtk.Label, Gtk.Button]] = {}
        step_defs = [
            (
                "build",
                "1. Build & Install LaLarp (build.sh --install)",
                "Compiles release larp.exe, larp_pages.so, and shader-replace DXILs into Larp-amd-pr4/bin/.",
                "Build & Install",
            ),
            (
                "prefix",
                "2. Initialize Proton Prefix (larp.sh init)",
                "Creates or verifies the Proton compatdata prefix configured in play-amd-pr4.conf.",
                "Init Prefix",
            ),
            (
                "vkd3d",
                "3. Build Patched vkd3d-proton (build-vkd3d.sh)",
                "Builds pinned vkd3d-proton with dxil-spirv structurizer fix into Larp-amd-pr4/bin/.",
                "Build vkd3d",
            ),
            (
                "radv",
                "4. Build Patched Mesa RADV (build-radv.sh)",
                "Builds local Mesa RADV with radv-cu-mode.patch.txt (for RADV_VICTORY_CU_MODE=1).",
                "Build RADV",
            ),
            (
                "discord_rpc",
                "5. Build Discord Rich Presence Mod (discord_rpc.dll)",
                "Compiles mods/discord_rpc/discord_rpc.dll via build-linux.sh.",
                "Build Mod",
            ),
        ]
        for step_id, title, subtitle, btn_label in step_defs:
            row = make_action_row(title, subtitle)
            pill = Gtk.Label(label="…", valign=Gtk.Align.CENTER)
            pill.add_css_class("status-pill")
            pill.add_css_class("pill-neutral")
            btn = Gtk.Button(label=btn_label, valign=Gtk.Align.CENTER)
            btn.connect("clicked", lambda _b, sid=step_id: self._on_run_step(sid))
            row.add_suffix(pill)
            row.add_suffix(btn)
            steps_group.add(row)
            self._step_rows[step_id] = (row, pill, btn)
            self._step_buttons.append(btn)
        page.add(steps_group)

        # --- Saved Binary Variants Switcher ---
        self._variants_group = Adw.PreferencesGroup(
            title=esc("Saved larp.exe Builds (Larp-amd-pr4/bin/)"),
            description=esc("Switch active larp.exe between installed build variants (e.g. facefix, perf2, scan1211)."),
        )
        page.add(self._variants_group)

        # --- Live Build Console ---
        console_group = Adw.PreferencesGroup(
            title=esc("Live Toolchain Output"),
            description="Streaming output from build.sh, larp.sh init, build-vkd3d.sh, and build-radv.sh.",
        )
        clear_btn = Gtk.Button(icon_name="edit-clear-symbolic", tooltip_text="Clear Output")
        clear_btn.add_css_class("flat")
        clear_btn.connect("clicked", lambda _b: self.clear_log())
        console_group.set_header_suffix(clear_btn)

        self._log_buffer = Gtk.TextBuffer()
        self._log_view = Gtk.TextView(
            buffer=self._log_buffer,
            editable=False,
            cursor_visible=False,
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            monospace=True,
        )
        self._log_view.add_css_class("log-view")
        scroller = Gtk.ScrolledWindow(min_content_height=220, max_content_height=360, hexpand=True)
        scroller.add_css_class("log-frame")
        scroller.set_child(self._log_view)
        self._scroller = scroller
        console_group.add(scroller)
        page.add(console_group)

    def _set_pill(self, pill: Gtk.Label, status: StepStatus) -> None:
        label, cls = _step_badge(status)
        pill.set_label(label)
        for old in ("pill-ok", "pill-error", "pill-warning", "pill-neutral"):
            pill.remove_css_class(old)
        pill.add_css_class(cls)

    def update_readiness(self, readiness: ReadinessReport | None) -> None:
        if readiness is None:
            self._auto_row.set_subtitle("Select a valid LarpPatched workspace first.")
            self._build_txt_row.set_subtitle("—")
            self._build_top_btn.set_sensitive(False)
            self._diag_build_btn.set_sensitive(False)
            return

        layout = resolve_layout(readiness.repo)
        ver = read_build_version(readiness.repo)
        if layout.build_txt.is_file():
            try:
                btxt = layout.build_txt.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                btxt = ""
            self._build_txt_row.set_subtitle(btxt or "Empty BUILD.txt")
        else:
            self._build_txt_row.set_subtitle(f"{ver} (no BUILD.txt in {layout.runtime_dir.name})")

        by_id = {item.step_id: item for item in readiness.items}
        for step_id, (row, pill, _btn) in self._step_rows.items():
            item = by_id.get(step_id)
            if item is not None:
                row.set_subtitle(esc(item.summary))
                self._set_pill(pill, item.status)
            elif step_id == "vkd3d":
                pref = by_id.get("prefix")
                if pref is not None:
                    self._set_pill(pill, pref.status)
            elif step_id == "discord_rpc":
                mod_dll = readiness.repo / "mods" / "discord_rpc" / "discord_rpc.dll"
                if mod_dll.is_file():
                    row.set_subtitle(esc(f"Built: {mod_dll}"))
                    self._set_pill(pill, StepStatus.OK)
                else:
                    row.set_subtitle("Not built yet — optional Discord Rich Presence mod.")
                    self._set_pill(pill, StepStatus.OPTIONAL)

        if readiness.binary.exists:
            self._auto_row.set_subtitle(esc(f"{ver or 'Ready'} · {readiness.binary.exe_path}"))
        else:
            self._auto_row.set_subtitle("Binary not built yet — click Build & Install.")
        self._build_top_btn.set_sensitive(not self._task_running)
        self._diag_build_btn.set_sensitive(not self._task_running)

    def update_binary_variants(self, variants: list[LarpBinaryVariant]) -> None:
        for old in self._variant_rows:
            self._variants_group.remove(old)
        self._variant_rows.clear()
        self._variant_buttons.clear()

        if not variants:
            row = make_action_row("No larp.exe binaries found", "Build LaLarp or check Larp-amd-pr4/bin/.")
            self._variants_group.add(row)
            self._variant_rows.append(row)
            return

        for var in variants:
            subtitle = f"{format_bytes(var.size_bytes)} · Modified {var.modified_iso}"
            row = make_action_row(var.name, subtitle)
            if var.is_primary:
                pill = Gtk.Label(label="Active Binary", valign=Gtk.Align.CENTER)
                pill.add_css_class("status-pill")
                pill.add_css_class("pill-accent")
                row.add_suffix(pill)
            elif var.is_active:
                pill = Gtk.Label(label="Matches Active", valign=Gtk.Align.CENTER)
                pill.add_css_class("status-pill")
                pill.add_css_class("pill-ok")
                row.add_suffix(pill)
            else:
                btn = Gtk.Button(label="Use This Build", valign=Gtk.Align.CENTER)
                btn.set_sensitive(not self._task_running)
                btn.connect("clicked", lambda _b, name=var.name: self._on_switch_binary(name))
                row.add_suffix(btn)
                self._variant_buttons.append(btn)
            self._variants_group.add(row)
            self._variant_rows.append(row)

    def set_running(self, running: bool, label: str = "") -> None:
        self._task_running = running
        self._stop_btn.set_visible(running)
        if running:
            self._auto_row.set_subtitle(f"Running: {label}…")
        for btn in self._step_buttons:
            btn.set_sensitive(not running)
        for btn in self._variant_buttons:
            btn.set_sensitive(not running)

    def append_log(self, line: str) -> None:
        end_iter = self._log_buffer.get_end_iter()
        self._log_buffer.insert(end_iter, line)
        if self._log_buffer.get_line_count() > 4000:
            start = self._log_buffer.get_start_iter()
            ok, cut = self._log_buffer.get_iter_at_line(1000)
            if ok:
                self._log_buffer.delete(start, cut)
        adj = self._scroller.get_vadjustment()
        if adj is not None:
            adj.set_value(adj.get_upper() - adj.get_page_size())

    def clear_log(self) -> None:
        self._log_buffer.set_text("")
