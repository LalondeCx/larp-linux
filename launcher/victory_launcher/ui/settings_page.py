"""Human-readable, searchable, proportional-width LaLarp & run.conf settings editor."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Pango", "1.0")

from gi.repository import Adw, Gio, GLib, GObject, Gtk, Pango

from victory_launcher.core.larp_config import (
    IniOptionEntry,
    PlayScriptState,
    larp_settings_ini_path,
    parse_bindings_ini,
    parse_ini_options,
    parse_play_script_state,
)
from victory_launcher.core.larp_layout import parse_conf_file, resolve_layout
from victory_launcher.core.recommendations import (
    needs_ui_plane_for_scaling,
    render_scale_exceeds_4k_budget,
)
from victory_launcher.core.run_conf import RunConfDocument
from victory_launcher.core.settings_catalog import (
    GROUP_DESCRIPTIONS,
    DisplaySetting,
    build_display_settings,
    group_display_settings,
)
from victory_launcher.ui.markup import esc, make_action_row, make_combo_row, make_entry_row, make_switch_row
from victory_launcher.ui.responsive import ProportionalBin, ResponsivePage


@dataclass(frozen=True)
class _LarpSwitchField:
    target: str  # "play_script" | "conf_file"
    key: str
    title: str
    subtitle: str
    kind: str  # "choice" | "bool" | "text"
    choices: tuple[tuple[str, str], ...] = ()


_LAUNCH_SWITCH_FIELDS: tuple[_LarpSwitchField, ...] = (
    _LarpSwitchField(
        "play_script",
        "LARP_RESOLUTION",
        "Output Resolution",
        "Render output size passed to larp.sh play (LARP_RESOLUTION).",
        "choice",
        (
            ("2560x1440", "2560×1440 (1440p)"),
            ("3840x2160", "3840×2160 (4K UHD)"),
            ("1920x1080", "1920×1080 (1080p)"),
            ("3440x1440", "3440×1440 (Ultrawide)"),
            ("5120x1440", "5120×1440 (Super Ultrawide)"),
            ("1664x936", "1664×936 (936p)"),
            ("1280x720", "1280×720 (720p)"),
        ),
    ),
    _LarpSwitchField(
        "play_script",
        "LARP_FRAME_RATE",
        "Frame-Rate Cap",
        "Target FPS cap enforced by larp.exe (30, 40, or 60).",
        "choice",
        (("60", "60 FPS"), ("40", "40 FPS"), ("30", "30 FPS")),
    ),
    _LarpSwitchField(
        "play_script",
        "LARP_UPSCALER",
        "Upscaler Backend",
        "Hardware upscaler replacing the title's built-in 2/3 scaler (Off uses title scaler).",
        "choice",
        (("fsr", "AMD FSR (FSR 4 / 3.1)"), ("dlss", "NVIDIA DLSS"), ("off", "Off (Title Built-in)")),
    ),
    _LarpSwitchField(
        "play_script",
        "LARP_UPSCALER_SCALE",
        "Upscaler Render Scale",
        "Internal render scale ratio when FSR or DLSS is active (1.0 = Native AA).",
        "choice",
        (
            ("1.0", "1.00× — Native AA"),
            ("0.77", "0.77× — Ultra Quality"),
            ("0.667", "0.667× — Quality"),
            ("0.58", "0.58× — Balanced"),
            ("0.5", "0.50× — Performance"),
            ("0.333", "0.333× — Ultra Performance"),
        ),
    ),
    _LarpSwitchField(
        "play_script",
        "TRANSFER_QUEUE",
        "RADV SDMA Transfer Queue",
        "Enables RADV_EXPERIMENTAL=transfer_queue for DMA buffer copies.",
        "bool",
    ),
    _LarpSwitchField(
        "play_script",
        "LARP_ASYNC_SUBMIT",
        "Async Command Submission",
        "Run submissions on worker thread (off lets send-as-prepared split run).",
        "bool",
    ),
    _LarpSwitchField(
        "play_script",
        "LARP_DSP_OVERLAP_SAVE",
        "Reverb DSP Overlap-Save",
        "PR 13 overlap-save reverb convolution (turn Off if dialogue audio crackles).",
        "bool",
    ),
    _LarpSwitchField(
        "play_script",
        "MANGOHUD",
        "MangoHud Performance Overlay",
        "Show compact MangoHud overlay (Shift_R+F12 toggles in-game).",
        "bool",
    ),
    _LarpSwitchField(
        "play_script",
        "DISCORD_RPC",
        "Discord Rich Presence",
        "Load discord_rpc.dll and set RPC_APP_ID in play-lalarp.sh.",
        "bool",
    ),
)

_CONF_FILE_FIELDS: tuple[_LarpSwitchField, ...] = (
    _LarpSwitchField(
        "conf_file",
        "TITLE_EXE",
        "Title Executable Path",
        "Path to unpacked game_scarlett_master.exe.",
        "text",
    ),
    _LarpSwitchField(
        "conf_file",
        "LARP_DIR",
        "LaLarp Runtime Directory",
        "Active Larp runtime folder (bin/, options.ini, data/, cache/).",
        "text",
    ),
    _LarpSwitchField(
        "conf_file",
        "PROTON",
        "Proton Runtime Folder",
        "Proton installation containing the `proton` executable.",
        "text",
    ),
    _LarpSwitchField(
        "conf_file",
        "CONSOLE",
        "Console Hardware Profile",
        "Xbox Series X (16+ GB VRAM) or Series S (8–12 GB VRAM / lower RAM).",
        "choice",
        (("series-x", "Xbox Series X"), ("series-s", "Xbox Series S")),
    ),
    _LarpSwitchField(
        "conf_file",
        "FRAME_RATE",
        "Default Conf Frame Rate",
        "Base FRAME_RATE fallback in play-amd-pr4.conf.",
        "choice",
        (("60", "60 FPS"), ("40", "40 FPS"), ("30", "30 FPS")),
    ),
    _LarpSwitchField(
        "conf_file",
        "STREAM_BUDGET",
        "Texture Streaming Budget (MB)",
        "Optional cap in MB (empty uses title default: 6236 SX / 3977 SS).",
        "text",
    ),
    _LarpSwitchField(
        "conf_file",
        "DRIVER_JSON",
        "Custom Vulkan Driver ICD JSON",
        "Optional patched RADV ICD JSON path (empty uses system driver).",
        "text",
    ),
    _LarpSwitchField(
        "conf_file",
        "WIN11",
        "Report Windows 11 to larp.exe",
        "Allows AMD FSR Frame Generation to initialize under Proton.",
        "bool",
    ),
    _LarpSwitchField(
        "conf_file",
        "INHIBIT_IDLE",
        "Prevent Screen Blank / Sleep",
        "Inhibits idle screen blanking during gamepad-only play.",
        "bool",
    ),
    _LarpSwitchField(
        "conf_file",
        "INTRO",
        "Keep Intro Video",
        "Keep the startup intro video instead of passing -skipToIIS.",
        "bool",
    ),
    _LarpSwitchField(
        "conf_file",
        "SWITCHES",
        "Extra Environment Switches",
        "Space-separated KEY=VALUE overrides passed to larp.exe (e.g. RADV_VICTORY_CU_MODE=1).",
        "text",
    ),
)


class _ChoiceOption(GObject.Object):
    """One selectable item in a setting dropdown (concise closed label + full popover detail)."""

    def __init__(self, raw_value: str | None, short_label: str, full_label: str) -> None:
        super().__init__()
        self.raw_value = raw_value
        self.short_label = short_label
        self.full_label = full_label
        if " — " in full_label:
            _, detail = full_label.split(" — ", 1)
            self.detail = detail.strip()
        elif full_label != short_label:
            self.detail = full_label
        else:
            self.detail = ""


def _build_selected_factory() -> Gtk.SignalListItemFactory:
    factory = Gtk.SignalListItemFactory()

    def _setup(_f: Gtk.SignalListItemFactory, list_item: Gtk.ListItem) -> None:
        lbl = Gtk.Label(
            xalign=1.0,
            halign=Gtk.Align.END,
            valign=Gtk.Align.CENTER,
            single_line_mode=True,
            ellipsize=Pango.EllipsizeMode.NONE,
        )
        lbl.add_css_class("combo-selected-value")
        list_item.set_child(lbl)

    def _bind(_f: Gtk.SignalListItemFactory, list_item: Gtk.ListItem) -> None:
        opt = list_item.get_item()
        lbl = list_item.get_child()
        if isinstance(opt, _ChoiceOption) and isinstance(lbl, Gtk.Label):
            lbl.set_label(opt.short_label)
            lbl.set_tooltip_text(opt.full_label)

    factory.connect("setup", _setup)
    factory.connect("bind", _bind)
    return factory


def _build_popover_factory() -> Gtk.SignalListItemFactory:
    factory = Gtk.SignalListItemFactory()

    def _setup(_f: Gtk.SignalListItemFactory, list_item: Gtk.ListItem) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.add_css_class("combo-popover-item")
        primary = Gtk.Label(xalign=0.0, wrap=True, max_width_chars=48)
        detail = Gtk.Label(xalign=0.0, wrap=True, max_width_chars=48)
        detail.add_css_class("combo-popover-detail")
        box.append(primary)
        box.append(detail)
        list_item.set_child(box)

    def _bind(_f: Gtk.SignalListItemFactory, list_item: Gtk.ListItem) -> None:
        opt = list_item.get_item()
        box = list_item.get_child()
        if isinstance(opt, _ChoiceOption) and isinstance(box, Gtk.Box):
            primary = box.get_first_child()
            detail = primary.get_next_sibling() if primary is not None else None
            if isinstance(primary, Gtk.Label):
                primary.set_label(opt.short_label)
            if isinstance(detail, Gtk.Label):
                if opt.detail:
                    detail.set_label(opt.detail)
                    detail.set_visible(True)
                else:
                    detail.set_label("")
                    detail.set_visible(False)

    factory.connect("setup", _setup)
    factory.connect("bind", _bind)
    return factory


class SettingsPage(Gtk.Box):
    """Plain-English grouped editor for LaLarp configs and legacy run.conf."""

    def __init__(
        self,
        *,
        on_save: Callable[[dict[str, str | None]], None],
        on_save_larp: Callable[[dict[tuple[str, str], str | None]], None] | None = None,
        on_reload: Callable[[], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._on_save = on_save
        self._on_save_larp = on_save_larp
        self._on_reload = on_reload

        self._doc: RunConfDocument | None = None
        self._display_settings: list[DisplaySetting] = []
        self._pending: dict[str, str | None] = {}
        self._larp_pending: dict[tuple[str, str], str | None] = {}
        self._larp_initial: dict[tuple[str, str], str] = {}
        self._rebuilding = False
        self._active_category = "all"
        self._row_index: list[tuple[Adw.PreferencesGroup, Gtk.Widget, str, str]] = []
        self._selected_factory = _build_selected_factory()
        self._popover_factory = _build_popover_factory()

        # --- Search Bar & Sub-category Pills ---
        top_bin = ProportionalBin()
        top_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=12, margin_bottom=6, hexpand=True)

        search_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, hexpand=True)
        self._search_entry = Gtk.SearchEntry(
            placeholder_text="Search settings by name, description, or variable (e.g. LARP_UPSCALER, shadow, wave_lanes)…",
            hexpand=True,
        )
        self._search_entry.connect("search-changed", self._on_search_changed)
        reload_btn = Gtk.Button(label="Reload from Disk", tooltip_text="Re-read configuration files without modifying them")
        reload_btn.connect("clicked", lambda _b: self._on_reload())
        search_box.append(self._search_entry)
        search_box.append(reload_btn)
        top_col.append(search_box)

        self._subtabs_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._subtabs_box.add_css_class("lalarp-subtabs")
        self._cat_buttons: dict[str, Gtk.ToggleButton] = {}
        first_btn: Gtk.ToggleButton | None = None
        for cat_id, label in (
            ("all", "All Settings"),
            ("launch", "Launch & Runtime"),
            ("options", "Layer (options.ini)"),
            ("graphics", "Graphics (settings.ini)"),
            ("controls", "Controls (bindings.ini)"),
        ):
            btn = Gtk.ToggleButton(label=label, active=(cat_id == "all"))
            if first_btn is not None:
                btn.set_group(first_btn)
            else:
                first_btn = btn
            btn.connect("toggled", self._on_category_toggled, cat_id)
            self._subtabs_box.append(btn)
            self._cat_buttons[cat_id] = btn
        self._subtabs_box.set_visible(False)
        top_col.append(self._subtabs_box)

        top_bin.set_child(top_col)
        self.append(top_bin)

        self._attention_banner = Adw.Banner(revealed=False)
        self.append(self._attention_banner)

        self._fg_banner = Adw.Banner(
            title="Frame Generation works best with Direct Frame Generation = On and Separate 4K HUD = 3840×2160.",
            button_label="Enable Companion Settings",
            revealed=False,
        )
        self._fg_banner.connect("button-clicked", self._on_apply_framegen_trio)
        self.append(self._fg_banner)

        self._ui_plane_banner = Adw.Banner(
            title="Running below 4K without Separate 4K HUD Plane = On — menus and HUD may not scale properly.",
            button_label="Enable 4K HUD",
            revealed=False,
        )
        self._ui_plane_banner.connect("button-clicked", self._on_enable_ui_plane)
        self.append(self._ui_plane_banner)

        self._render_scale_banner = Adw.Banner(
            title=(
                "Built-in Render Scale above 0.67 at 4K (3840×2160) automatically expands Pool 2 "
                "and transient page budgets (recommended: 16 GiB+ VRAM)."
            ),
            button_label="Reset Render Scale",
            revealed=False,
        )
        self._render_scale_banner.connect("button-clicked", self._on_reset_render_scale)
        self.append(self._render_scale_banner)

        self._hdr_banner = Adw.Banner(
            title=(
                "HDR10 Output needs an HDR-capable surface: enable Native Wayland (VICTORY_WAYLAND=1) "
                "on an HDR desktop, or enable Gamescope --hdr-enabled."
            ),
            button_label="Enable Native Wayland",
            revealed=False,
        )
        self._hdr_banner.connect("button-clicked", self._on_enable_wayland_for_hdr)
        self.append(self._hdr_banner)
        self._gamescope_hdr = False

        self._hwrt_banner = Adw.Banner(
            title=(
                "Hardware RT needs HWRT shader translation and pipeline warming after saving; "
                "enable Drop Overwritten Structures to keep VRAM bounded."
            ),
            button_label="Enable VRAM Reuse",
            revealed=False,
        )
        self._hwrt_banner.connect("button-clicked", self._on_enable_hwrt_reuse)
        self.append(self._hwrt_banner)

        # --- Scrollable Preferences Content ---
        self._scroll_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._prefs_page: ResponsivePage | None = None
        self.append(self._scroll_container)

        # --- Sticky Unsaved Changes Bar ---
        self._unsaved_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._unsaved_bar.add_css_class("unsaved-bar")
        self._unsaved_bar.set_visible(False)

        self._unsaved_label = Gtk.Label(label="", xalign=0, hexpand=True)
        self._unsaved_label.add_css_class("heading")
        discard_btn = Gtk.Button(label="Discard")
        discard_btn.connect("clicked", lambda _b: self.discard_changes())
        self._save_btn = Gtk.Button(label="Save Changes")
        self._save_btn.add_css_class("suggested-action")
        self._save_btn.connect("clicked", lambda _b: self.commit_changes())
        self._unsaved_bar.append(self._unsaved_label)
        self._unsaved_bar.append(discard_btn)
        self._unsaved_bar.append(self._save_btn)
        self.append(self._unsaved_bar)

    @property
    def display_settings(self) -> list[DisplaySetting]:
        return list(self._display_settings)

    @property
    def has_unsaved_changes(self) -> bool:
        return bool(self._pending or self._larp_pending)

    @property
    def content_page(self) -> ResponsivePage | None:
        return self._prefs_page

    def focus_search(self) -> None:
        self._search_entry.grab_focus()

    def load_document(self, doc: RunConfDocument) -> None:
        """Render `doc` freshly without modifying files on disk."""
        self._doc = doc
        self._pending.clear()
        self._larp_pending.clear()
        self._larp_initial.clear()
        self._display_settings = build_display_settings(doc.defaults)
        self._subtabs_box.set_visible(doc.is_larp)
        self._save_btn.set_label("Save Changes" if doc.is_larp else "Save to run.conf")
        self._rebuild_ui()
        self._refresh_banners()
        self._refresh_unsaved_bar()

    def discard_changes(self) -> None:
        if self._doc is None:
            return
        self._pending.clear()
        self._larp_pending.clear()
        self._rebuild_ui()
        self._refresh_banners()
        self._refresh_unsaved_bar()

    def commit_changes(self) -> None:
        if self._doc is not None and self._doc.is_larp:
            if self._larp_pending and self._on_save_larp is not None:
                self._on_save_larp(dict(self._larp_pending))
            return
        if not self._pending:
            return
        self._on_save(dict(self._pending))

    def _on_category_toggled(self, btn: Gtk.ToggleButton, cat_id: str) -> None:
        if btn.get_active():
            self._active_category = cat_id
            self._apply_search_filter()

    def _current_explicit(self, key: str) -> str | None:
        if key in self._pending:
            return self._pending[key]
        if self._doc is None:
            return None
        return self._doc.explicit.get(key)

    def _record_edit(self, key: str, value: str | None) -> bool:
        if self._doc is None:
            return False
        needs_rebuild = self._doc.record_setting_edit(self._pending, key, value)
        self._refresh_banners()
        self._refresh_unsaved_bar()
        return needs_rebuild

    def _record_larp_edit(self, target: str, key: str, value: str | None) -> None:
        norm = "" if value is None else str(value)
        initial = self._larp_initial.get((target, key), "")
        if norm == initial:
            self._larp_pending.pop((target, key), None)
        else:
            self._larp_pending[(target, key)] = value
        self._refresh_unsaved_bar()

    def _on_apply_framegen_trio(self, _banner: Adw.Banner) -> None:
        self._record_edit("VICTORY_FIDELITYFX_FRAMEGEN", "1")
        self._record_edit("VICTORY_FIDELITYFX_FRAMEGEN_DIRECT", "1")
        self._record_edit("VICTORY_UI_PLANE", "3840x2160")
        self._rebuild_ui()
        self._refresh_banners()
        self._refresh_unsaved_bar()

    def _on_enable_ui_plane(self, _banner: Adw.Banner) -> None:
        self._record_edit("VICTORY_UI_PLANE", "3840x2160")
        self._rebuild_ui()
        self._refresh_banners()
        self._refresh_unsaved_bar()

    def _on_reset_render_scale(self, _banner: Adw.Banner) -> None:
        self._record_edit("VICTORY_RENDER_SCALE", None)
        self._rebuild_ui()
        self._refresh_banners()
        self._refresh_unsaved_bar()

    def _on_enable_wayland_for_hdr(self, _banner: Adw.Banner) -> None:
        self._record_edit("VICTORY_WAYLAND", "1")
        self._rebuild_ui()
        self._refresh_banners()
        self._refresh_unsaved_bar()

    def set_gamescope_hdr(self, enabled: bool) -> None:
        self._gamescope_hdr = bool(enabled)
        self._refresh_banners()

    def _on_enable_hwrt_reuse(self, _banner: Adw.Banner) -> None:
        self._record_edit("VICTORY_HW_RT_REUSE", "1")
        self._rebuild_ui()
        self._refresh_banners()
        self._refresh_unsaved_bar()

    def _refresh_banners(self) -> None:
        if self._doc is None or self._doc.is_larp:
            self._attention_banner.set_revealed(False)
            self._fg_banner.set_revealed(False)
            self._ui_plane_banner.set_revealed(False)
            self._render_scale_banner.set_revealed(False)
            self._hdr_banner.set_revealed(False)
            self._hwrt_banner.set_revealed(False)
            return

        if self._doc.attention:
            first_key, first_reason = next(iter(self._doc.attention.items()))
            extra = f" (+{len(self._doc.attention) - 1} more)" if len(self._doc.attention) > 1 else ""
            self._attention_banner.set_title(f"Last start turned off {first_key}: {first_reason}{extra}")
            self._attention_banner.set_revealed(True)
        else:
            self._attention_banner.set_revealed(False)

        fg_val, _ = self._doc.effective_value("VICTORY_FIDELITYFX_FRAMEGEN", pending=self._pending)
        fg_dir, _ = self._doc.effective_value("VICTORY_FIDELITYFX_FRAMEGEN_DIRECT", pending=self._pending)
        ui_plane, _ = self._doc.effective_value("VICTORY_UI_PLANE", pending=self._pending)
        output_val, _ = self._doc.effective_value("VICTORY_OUTPUT", pending=self._pending)
        console_val, _ = self._doc.effective_value("CONSOLE", pending=self._pending)
        fsr_val, _ = self._doc.effective_value("VICTORY_FSR", pending=self._pending)
        xess_val, _ = self._doc.effective_value("VICTORY_XESS", pending=self._pending)
        render_scale_val, _ = self._doc.effective_value("VICTORY_RENDER_SCALE", pending=self._pending)
        hdr_val, _ = self._doc.effective_value("VICTORY_HDR", pending=self._pending)
        wayland_val, _ = self._doc.effective_value("VICTORY_WAYLAND", pending=self._pending)
        hwrt_val, _ = self._doc.effective_value("VICTORY_HW_RT", pending=self._pending)
        hwrt_reuse_val, _ = self._doc.effective_value("VICTORY_HW_RT_REUSE", pending=self._pending)

        need_fg_hint = fg_val == "1" and (fg_dir != "1" or ui_plane != "3840x2160")
        self._fg_banner.set_revealed(need_fg_hint)
        need_ui_hint = not need_fg_hint and needs_ui_plane_for_scaling(
            output=output_val,
            console=console_val,
            fsr=fsr_val,
            ui_plane=ui_plane,
        )
        self._ui_plane_banner.set_revealed(need_ui_hint)
        need_scale_hint = render_scale_exceeds_4k_budget(
            output=output_val,
            console=console_val,
            render_scale=render_scale_val,
        )
        if need_scale_hint:
            fsr_on = (fsr_val or "").strip().lower() not in ("", "0", "off", "false", "none")
            xess_on = (xess_val or "").strip().lower() not in ("", "0", "off", "false", "none")
            if xess_on or fsr_on:
                active_name = "Intel XeSS" if xess_on else "FSR 4"
                self._render_scale_banner.set_title(
                    f"Built-in Render Scale has no effect while {active_name} is active; if its DLLs are "
                    "missing, scales above 0.67 at 4K auto-expand Pool 2 (16 GiB+ VRAM recommended)."
                )
            else:
                self._render_scale_banner.set_title(
                    "Built-in Render Scale above 0.67 at 4K (3840×2160) automatically expands Pool 2 "
                    "and transient page budgets — 16 GiB+ VRAM is recommended for native 4K."
                )
        self._render_scale_banner.set_revealed(need_scale_hint)
        wayland_on = (wayland_val or "").strip().lower() in ("1", "true", "yes", "on")
        self._hdr_banner.set_revealed(hdr_val == "1" and not wayland_on and not self._gamescope_hdr)

        if hwrt_val == "1":
            if hwrt_reuse_val == "0":
                self._hwrt_banner.set_title(
                    "Disabling Drop Overwritten Structures (VICTORY_HW_RT_REUSE=0) with Hardware RT "
                    "lets structure VRAM grow unbounded; keep it enabled unless diagnosing."
                )
                self._hwrt_banner.set_button_label("Re-enable VRAM Reuse")
                self._hwrt_banner.set_revealed(True)
            elif "VICTORY_HW_RT" in self._pending:
                self._hwrt_banner.set_title(
                    "After saving, run Translate Shaders and Warm Pipelines on Play & Status (Run Needed Steps) for HWRT."
                )
                self._hwrt_banner.set_button_label("")
                self._hwrt_banner.set_revealed(True)
            else:
                self._hwrt_banner.set_revealed(False)
        elif self._pending.get("VICTORY_HW_RT") == "0":
            self._hwrt_banner.set_title(
                "Switching to Software RT fallback (VICTORY_HW_RT=0) uses the software-RT shader & pipeline cache."
            )
            self._hwrt_banner.set_button_label("")
            self._hwrt_banner.set_revealed(True)
        else:
            self._hwrt_banner.set_revealed(False)

    def _refresh_unsaved_bar(self) -> None:
        if self._doc is not None and self._doc.is_larp:
            count = len(self._larp_pending)
            if count > 0:
                noun = "setting" if count == 1 else "settings"
                self._unsaved_label.set_label(
                    f"{count} unsaved {noun} — comments and formatting in your LaLarp files stay intact"
                )
                self._unsaved_bar.set_visible(True)
            else:
                self._unsaved_bar.set_visible(False)
            return

        count = len(self._pending)
        if count > 0:
            noun = "setting" if count == 1 else "settings"
            self._unsaved_label.set_label(
                f"{count} unsaved {noun} — existing comments and other lines in run.conf stay intact"
            )
            self._unsaved_bar.set_visible(True)
        else:
            self._unsaved_bar.set_visible(False)

    def _rebuild_ui(self) -> None:
        self._rebuilding = True
        prev_scroll = 0.0
        try:
            if self._prefs_page is not None:
                vadj = self._prefs_page.get_vadjustment()
                if vadj is not None:
                    prev_scroll = vadj.get_value()
                self._scroll_container.remove(self._prefs_page)
            self._row_index.clear()

            page = ResponsivePage(max_width=1600)
            self._prefs_page = page
            self._scroll_container.append(page)

            if self._doc is None:
                empty = Adw.PreferencesGroup()
                empty.add(
                    Adw.StatusPage(
                        icon_name="preferences-system-symbolic",
                        title="No Workspace Selected",
                        description="Select your LarpPatched workspace folder to inspect and edit settings.",
                    )
                )
                page.add(empty)
                return

            if self._doc.is_larp:
                self._build_larp_ui(page)
                return

            grouped = group_display_settings(self._display_settings)
            known_keys = {item.key for item in self._display_settings}

            for group_name, items in grouped:
                group = Adw.PreferencesGroup(
                    title=esc(group_name),
                    description=esc(GROUP_DESCRIPTIONS.get(group_name, "")),
                )
                for item in items:
                    row = self._build_setting_row(item)
                    group.add(row)
                    haystack = f"{item.title} {item.summary} {item.upstream_help} {item.key} {group_name}".lower()
                    self._row_index.append((group, row, haystack, "all"))
                page.add(group)

            extra_keys = sorted(k for k in self._doc.explicit if k not in known_keys)
            if extra_keys:
                extra_group = Adw.PreferencesGroup(
                    title="Other Preserved run.conf Lines",
                    description="These extra variables in your run.conf are read and preserved untouched.",
                )
                for key in extra_keys:
                    val = self._doc.explicit[key]
                    row = make_action_row(key, val)
                    row.add_css_class("property")
                    row.set_subtitle_selectable(True)
                    extra_group.add(row)
                    self._row_index.append((extra_group, row, f"{key} {val} extra preserved".lower(), "all"))
                page.add(extra_group)
        finally:
            self._rebuilding = False
        self._apply_search_filter()
        if prev_scroll > 0.0 and self._prefs_page is not None:
            target_page = self._prefs_page

            def _restore_scroll() -> bool:
                if self._prefs_page is target_page:
                    vadj = target_page.get_vadjustment()
                    if vadj is not None:
                        vadj.set_value(prev_scroll)
                return False

            GLib.idle_add(_restore_scroll)

    # ------------------------------------------------------------------
    # LaLarp Multi-File Interactive Settings UI
    # ------------------------------------------------------------------

    def _build_larp_ui(self, page: ResponsivePage) -> None:
        assert self._doc is not None
        repo = self._doc.repo
        layout = resolve_layout(repo)
        script_state = parse_play_script_state(layout.play_script)
        conf_vals = parse_conf_file(layout.conf_file)

        # 1. play-lalarp.sh launch switches
        launch_grp = Adw.PreferencesGroup(
            title=esc(f"Launch Switches ({layout.play_script.name})"),
            description=esc(
                "Active flags passed on the exec larp.sh play command line plus MangoHud and Discord Rich Presence."
            ),
        )
        for field in _LAUNCH_SWITCH_FIELDS:
            if field.key == "MANGOHUD":
                cur_val = "1" if script_state.mangohud else "0"
            elif field.key == "DISCORD_RPC":
                cur_val = "1" if script_state.discord_rpc else "0"
            else:
                cur_val = script_state.switches.get(field.key, "")
            self._larp_initial[(field.target, field.key)] = cur_val
            eff_val = self._larp_pending.get((field.target, field.key), cur_val) or ""
            row = self._make_larp_field_row(field, eff_val)
            launch_grp.add(row)
            self._row_index.append((launch_grp, row, f"{field.title} {field.subtitle} {field.key} launch".lower(), "launch"))
        page.add(launch_grp)

        # 2. play-amd-pr4.conf runtime config
        conf_grp = Adw.PreferencesGroup(
            title=esc(f"Proton & Runtime Config ({layout.conf_file.name})"),
            description=esc(f"Stored at {layout.conf_file}"),
        )
        for field in _CONF_FILE_FIELDS:
            cur_val = conf_vals.get(field.key, "")
            self._larp_initial[(field.target, field.key)] = cur_val
            eff_val = self._larp_pending.get((field.target, field.key), cur_val) or ""
            row = self._make_larp_field_row(field, eff_val)
            conf_grp.add(row)
            self._row_index.append((conf_grp, row, f"{field.title} {field.subtitle} {field.key} proton conf".lower(), "launch"))
        page.add(conf_grp)

        # 3. options.ini (layer options)
        opt_entries = parse_ini_options(layout.options_ini)
        opt_grp = Adw.PreferencesGroup(
            title=esc(f"Runtime Options ({layout.options_ini.name})"),
            description=esc("Read by larp.exe at each launch (frame cap, stream budget, wave lanes, Darner M&K, FSR FG, heap_first_lane)."),
        )
        if not opt_entries:
            opt_grp.add(make_action_row("options.ini not found", str(layout.options_ini)))
        else:
            for entry in opt_entries:
                self._larp_initial[("options_ini", entry.key)] = entry.value
                eff_val = self._larp_pending.get(("options_ini", entry.key), entry.value) or entry.value
                row = self._make_ini_row("options_ini", entry, eff_val)
                opt_grp.add(row)
                self._row_index.append(
                    (opt_grp, row, f"{entry.title} {entry.description} {entry.key} options.ini".lower(), "options")
                )
        page.add(opt_grp)

        # 4. data/<title_id>/settings.ini (In-Game Graphics & F10 Menu)
        s_ini_path = larp_settings_ini_path(repo)
        ini_entries = parse_ini_options(s_ini_path)
        if not ini_entries:
            g_grp = Adw.PreferencesGroup(
                title=esc("In-Game Graphics (settings.ini)"),
                description=esc(f"Expected at {s_ini_path} — generated on first game launch."),
            )
            r = make_action_row("No settings.ini found yet", "Launch the game once or open the F10 menu to generate settings.ini.")
            g_grp.add(r)
            self._row_index.append((g_grp, r, "settings.ini graphics", "graphics"))
            page.add(g_grp)
        else:
            by_sec: dict[str, list[IniOptionEntry]] = {}
            for entry in ini_entries:
                by_sec.setdefault(entry.section, []).append(entry)
            for sec, items in by_sec.items():
                sec_title = (
                    "Graphics & Upscaling ([picture])"
                    if sec == "picture"
                    else (
                        "Advanced Engine Graphics ([untested])"
                        if sec == "untested"
                        else f"Layer Settings ([{sec}])"
                    )
                )
                g_grp = Adw.PreferencesGroup(
                    title=esc(sec_title),
                    description=esc(f"Mirrors F10 overlay settings in {s_ini_path.relative_to(layout.runtime_dir)}."),
                )
                for entry in items:
                    self._larp_initial[("settings_ini", entry.key)] = entry.value
                    eff_val = self._larp_pending.get(("settings_ini", entry.key), entry.value) or entry.value
                    row = self._make_ini_row("settings_ini", entry, eff_val)
                    g_grp.add(row)
                    self._row_index.append(
                        (
                            g_grp,
                            row,
                            f"{entry.title} {entry.description} {entry.key} {entry.env_override} {sec}".lower(),
                            "graphics",
                        )
                    )
                page.add(g_grp)

        # 5. bindings.ini (Darner Mouse & Keyboard Controls)
        bindings = parse_bindings_ini(layout.bindings_ini)
        ctrl_grp = Adw.PreferencesGroup(
            title=esc("Darner Mouse & Keyboard Bindings (bindings.ini)"),
            description=esc(
                "Used when darner_mouse = on in options.ini or LARP_MNK=1. Press Enter / Apply on any row to edit."
            ),
        )
        if not bindings:
            r = make_action_row("No bindings.ini found", str(layout.bindings_ini))
            ctrl_grp.add(r)
            self._row_index.append((ctrl_grp, r, "bindings controls", "controls"))
        else:
            for ctrl_key, ctrl_val in bindings:
                self._larp_initial[("bindings_ini", ctrl_key)] = ctrl_val
                eff_val = self._larp_pending.get(("bindings_ini", ctrl_key), ctrl_val) or ctrl_val
                er = make_entry_row(ctrl_key)
                er.set_text(eff_val)
                er.set_show_apply_button(True)
                er.set_tooltip_text(f"bindings.ini control: {ctrl_key}")
                tag = Gtk.Label(label="bindings.ini", valign=Gtk.Align.CENTER)
                tag.add_css_class("setting-key-tag")
                er.add_suffix(tag)

                def _on_bind_apply(row_w: Adw.EntryRow, k: str = ctrl_key) -> None:
                    if not self._rebuilding:
                        self._record_larp_edit("bindings_ini", k, row_w.get_text().strip())

                er.connect("apply", _on_bind_apply)
                ctrl_grp.add(er)
                self._row_index.append((ctrl_grp, er, f"{ctrl_key} {ctrl_val} bindings controls".lower(), "controls"))
        page.add(ctrl_grp)

    def _make_larp_field_row(self, field: _LarpSwitchField, current_val: str) -> Gtk.Widget:
        if field.kind == "bool":
            row = make_switch_row(field.title, field.subtitle)
            row.set_active(current_val.strip().lower() in ("1", "true", "on", "yes"))
            tag = Gtk.Label(label=field.key, valign=Gtk.Align.CENTER)
            tag.add_css_class("setting-key-tag")
            row.add_suffix(tag)

            def _on_toggled(sw: Adw.SwitchRow, _pspec: object, f: _LarpSwitchField = field) -> None:
                if not self._rebuilding:
                    self._record_larp_edit(f.target, f.key, "1" if sw.get_active() else "0")

            row.connect("notify::active", _on_toggled)
            return row

        if field.kind == "choice" and field.choices:
            store = Gio.ListStore.new(_ChoiceOption)
            raw_vals: list[str] = [val for val, _ in field.choices]
            for val, label in field.choices:
                short = label.split(" — ", 1)[0].strip()
                store.append(_ChoiceOption(val, short, label))
            if current_val and current_val not in raw_vals:
                raw_vals.append(current_val)
                store.append(_ChoiceOption(current_val, current_val, f"Custom ({current_val})"))
            sel_idx = raw_vals.index(current_val) if current_val in raw_vals else 0
            combo = make_combo_row(field.title, field.subtitle)
            combo.set_model(store)
            combo.set_factory(self._selected_factory)
            combo.set_list_factory(self._popover_factory)
            combo.set_selected(sel_idx)
            combo.set_tooltip_text(f"{field.target}: {field.key}")

            def _on_sel(r: Adw.ComboRow, _pspec: object, f: _LarpSwitchField = field, vals: list[str] = raw_vals) -> None:
                if self._rebuilding:
                    return
                idx = r.get_selected()
                if 0 <= idx < len(vals):
                    self._record_larp_edit(f.target, f.key, vals[idx])

            combo.connect("notify::selected", _on_sel)
            return combo

        er = make_entry_row(field.title)
        er.set_text(current_val)
        er.set_show_apply_button(True)
        er.set_tooltip_text(f"{field.subtitle}\n\nVariable: {field.key}")
        tag = Gtk.Label(label=field.key, valign=Gtk.Align.CENTER)
        tag.add_css_class("setting-key-tag")
        er.add_suffix(tag)

        def _on_apply(w: Adw.EntryRow, f: _LarpSwitchField = field) -> None:
            if not self._rebuilding:
                self._record_larp_edit(f.target, f.key, w.get_text().strip())

        er.connect("apply", _on_apply)
        return er

    def _make_ini_row(self, target: str, entry: IniOptionEntry, current_val: str) -> Gtk.Widget:
        sub_parts: list[str] = []
        if entry.description:
            sub_parts.append(entry.description)
        if entry.takes_effect:
            sub_parts.append(entry.takes_effect + ".")
        if entry.env_override:
            sub_parts.append(f"Env override: {entry.env_override}.")
        subtitle = " ".join(sub_parts)

        if entry.choices:
            store = Gio.ListStore.new(_ChoiceOption)
            raw_vals = list(entry.choices)
            for ch in raw_vals:
                store.append(_ChoiceOption(ch, ch, ch))
            if current_val and current_val not in raw_vals:
                raw_vals.append(current_val)
                store.append(_ChoiceOption(current_val, current_val, f"Custom ({current_val})"))
            sel_idx = raw_vals.index(current_val) if current_val in raw_vals else 0
            combo = make_combo_row(entry.title, subtitle)
            combo.set_model(store)
            combo.set_factory(self._selected_factory)
            combo.set_list_factory(self._popover_factory)
            combo.set_selected(sel_idx)
            combo.set_tooltip_text(f"{target} key: {entry.key}")
            key_lbl = Gtk.Label(label=entry.key, valign=Gtk.Align.CENTER)
            key_lbl.add_css_class("setting-key-tag")
            combo.add_suffix(key_lbl)

            def _on_ini_sel(
                r: Adw.ComboRow,
                _pspec: object,
                tgt: str = target,
                k: str = entry.key,
                vals: list[str] = raw_vals,
            ) -> None:
                if self._rebuilding:
                    return
                idx = r.get_selected()
                if 0 <= idx < len(vals):
                    self._record_larp_edit(tgt, k, vals[idx])

            combo.connect("notify::selected", _on_ini_sel)
            return combo

        er = make_entry_row(entry.title)
        er.set_text(current_val)
        er.set_show_apply_button(True)
        er.set_tooltip_text(f"{subtitle}\n\nKey: {entry.key}")
        key_lbl = Gtk.Label(label=entry.key, valign=Gtk.Align.CENTER)
        key_lbl.add_css_class("setting-key-tag")
        er.add_suffix(key_lbl)

        def _on_ini_apply(w: Adw.EntryRow, tgt: str = target, k: str = entry.key) -> None:
            if not self._rebuilding:
                self._record_larp_edit(tgt, k, w.get_text().strip())

        er.connect("apply", _on_ini_apply)
        return er

    # ------------------------------------------------------------------
    # Legacy run.conf Support (for non-LaLarp unit tests & checkouts)
    # ------------------------------------------------------------------

    def _build_setting_row(self, item: DisplaySetting) -> Gtk.Widget:
        assert self._doc is not None
        explicit_val = self._current_explicit(item.key)
        effective_val, source = self._doc.effective_value(item.key, pending=self._pending)
        if item.key == "VICTORY_PRESET":
            displayed_val = self._doc.display_preset_name(self._pending)
        elif explicit_val is not None:
            displayed_val = explicit_val
        elif source.startswith("preset:"):
            displayed_val = effective_val
        else:
            displayed_val = None

        subtitle_parts = [item.summary]
        if item.key == "VICTORY_PRESET":
            diverged = self._doc.preset_diverged_from(self._pending)
            if diverged is not None:
                subtitle_parts.append(
                    f"Customized from '{diverged}' preset — choose a named preset to reset, or edit any preset setting to save as Custom."
                )
        elif source.startswith("preset:") and explicit_val is None:
            preset_name = source.split(":", 1)[1]
            subtitle_parts.append(f"Set by '{preset_name}' preset.")
        if item.rewarms_pipelines:
            subtitle_parts.append("Note: changing this alters the shader/pipeline cache key.")
        subtitle_text = " ".join(subtitle_parts)

        tooltip = f"run.conf variable: {item.key}"
        if item.default_value:
            tooltip += f"  (default: {item.default_value})"
        if item.impacts:
            tooltip += f"\nImpact: {', '.join(item.impacts)}"
        if item.warning:
            tooltip += f"\nWarning: {item.warning}"

        if item.kind == "text" or not item.choices:
            entry_row = make_entry_row(item.title)
            entry_row.set_tooltip_text(f"{subtitle_text}\n\n{tooltip}")
            entry_row.set_text(displayed_val or "")
            entry_row.set_show_apply_button(True)

            def _on_apply(er: Adw.EntryRow, key: str = item.key) -> None:
                if self._rebuilding:
                    return
                if self._record_edit(key, er.get_text().strip()):
                    self._rebuild_ui()

            entry_row.connect("apply", _on_apply)
            key_lbl = Gtk.Label(label=item.key, valign=Gtk.Align.CENTER)
            key_lbl.add_css_class("setting-key-tag")
            entry_row.add_suffix(key_lbl)
            return entry_row

        store = Gio.ListStore.new(_ChoiceOption)
        raw_values: list[str | None] = [None, *item.choices]
        store.append(_ChoiceOption(None, item.short_label_for(None), item.label_for(None)))
        for choice in item.choices:
            store.append(_ChoiceOption(choice, item.short_label_for(choice), item.label_for(choice)))

        if displayed_val is not None and displayed_val not in item.choices:
            raw_values.append(displayed_val)
            full_custom = item.label_for(displayed_val)
            short_custom = item.short_label_for(displayed_val)
            if full_custom == displayed_val:
                full_custom = f"Custom ({displayed_val})"
                short_custom = f"Custom ({displayed_val})"
            store.append(_ChoiceOption(displayed_val, short_custom, full_custom))

        selected_idx = 0
        if displayed_val is not None:
            try:
                selected_idx = raw_values.index(displayed_val)
            except ValueError:
                selected_idx = 0

        combo = make_combo_row(item.title, subtitle_text)
        combo.set_model(store)
        combo.set_factory(self._selected_factory)
        combo.set_list_factory(self._popover_factory)
        combo.set_selected(selected_idx)
        combo.set_tooltip_text(tooltip)

        if item.warning:
            warn_chip = Gtk.Label(label="Broken", valign=Gtk.Align.CENTER)
            warn_chip.add_css_class("impact-chip")
            warn_chip.add_css_class("impact-chip-error")
            warn_chip.set_tooltip_text(item.warning)
            combo.add_suffix(warn_chip)

        if item.rewarms_pipelines:
            chip = Gtk.Label(label="Re-warms", valign=Gtk.Align.CENTER)
            chip.add_css_class("impact-chip")
            chip.add_css_class("impact-chip-warn")
            combo.add_suffix(chip)

        def _on_selected(
            row: Adw.ComboRow,
            _pspec: object,
            key: str = item.key,
            vals: list[str | None] = raw_values,
        ) -> None:
            if self._rebuilding:
                return
            idx = row.get_selected()
            if 0 <= idx < len(vals):
                if self._record_edit(key, vals[idx]):
                    self._rebuild_ui()

        combo.connect("notify::selected", _on_selected)
        return combo

    def _on_search_changed(self, _entry: Gtk.SearchEntry) -> None:
        self._apply_search_filter()

    def _apply_search_filter(self) -> None:
        query = self._search_entry.get_text().strip().lower()
        terms = [t for t in query.split() if t]
        cat = self._active_category if (self._doc is not None and self._doc.is_larp) else "all"
        group_visible: dict[Adw.PreferencesGroup, bool] = {}
        for group, row, haystack, row_cat in self._row_index:
            cat_ok = (cat == "all") or (row_cat == cat)
            text_ok = all(term in haystack for term in terms) if terms else True
            matched = cat_ok and text_ok
            row.set_visible(matched)
            if matched:
                group_visible[group] = True
            else:
                group_visible.setdefault(group, False)
        for group, vis in group_visible.items():
            group.set_visible(vis)
