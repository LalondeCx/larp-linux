"""Shader, DirectStorage, Image & Pipeline Blob Cache inspection and safe pruning page."""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

from victory_launcher.core.cache_status import CacheReport, format_bytes
from victory_launcher.core.readiness import BinaryStatus
from victory_launcher.ui.markup import esc, make_action_row
from victory_launcher.ui.responsive import ResponsivePage


class CachePage(Gtk.Box):
    """Displays LaLarp binary freshness, translated shaders, DStorage, images, and pipeline blob caches."""

    def __init__(
        self,
        *,
        on_prune_clicked: Callable[[], None],
        on_warm_blobs: Callable[[], None],
        on_preload_pipelines: Callable[[], None],
        on_refresh: Callable[[], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._on_prune_clicked = on_prune_clicked
        self._on_warm_blobs = on_warm_blobs
        self._on_preload_pipelines = on_preload_pipelines
        self._folder_rows: list[Gtk.Widget] = []
        self._game_running = False
        self._report: CacheReport | None = None

        page = ResponsivePage(max_width=1600)
        self.append(page)

        # --- Status Overview ---
        overview = Adw.PreferencesGroup(
            title=esc("LaLarp Cache Overview"),
            description="Inspects Larp-amd-pr4/cache/ (shaders, images, DirectStorage, and compiled pipeline blobs).",
        )
        refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Rescan Caches", valign=Gtk.Align.CENTER)
        refresh_btn.add_css_class("flat")
        refresh_btn.connect("clicked", lambda _b: on_refresh())
        overview.set_header_suffix(refresh_btn)

        self._binary_row = make_action_row("Installed Binary (larp.exe)", "Scanning…")
        self._binary_pill = Gtk.Label(label="…", valign=Gtk.Align.CENTER)
        self._binary_pill.add_css_class("status-pill")
        self._binary_row.add_suffix(self._binary_pill)
        overview.add(self._binary_row)

        self._shaders_row = make_action_row("Translated Shaders (cache/shaders/)", "Scanning…")
        overview.add(self._shaders_row)

        self._images_row = make_action_row("Image & DirectStorage Cache", "Scanning…")
        overview.add(self._images_row)

        self._warm_row = make_action_row("Active Pipeline Blob Store", "Scanning…")
        overview.add(self._warm_row)

        self._files_row = make_action_row("Pipeline Catalog & Tracking Files", "Scanning…")
        overview.add(self._files_row)
        page.add(overview)

        # --- LaLarp Cache Warming Actions ---
        actions_group = Adw.PreferencesGroup(
            title=esc("Pipeline Warming & Preload"),
            description=esc(
                "Run one-off LaLarp cache passes using LARP_WARM_BLOBS=1 or LARP_PRELOAD=1."
            ),
        )
        warm_blobs_row = make_action_row(
            "Warm Pipeline Blobs into Mesa Cache (LARP_WARM_BLOBS=1)",
            "Starts the game and compiles graphics pipelines for stored blobs to fill Mesa's 32 GB shader cache.",
        )
        self._warm_blobs_btn = Gtk.Button(label="Warm Blobs", valign=Gtk.Align.CENTER)
        self._warm_blobs_btn.connect("clicked", lambda _b: self._on_warm_blobs())
        warm_blobs_row.add_suffix(self._warm_blobs_btn)
        actions_group.add(warm_blobs_row)

        preload_row = make_action_row(
            "Preload Pipelines & Exit (LARP_PRELOAD=1)",
            "Compiles listed pipelines, writes blobs-index-v1.txt, and exits cleanly before gameplay.",
        )
        self._preload_btn = Gtk.Button(label="Preload & Exit", valign=Gtk.Align.CENTER)
        self._preload_btn.connect("clicked", lambda _b: self._on_preload_pipelines())
        preload_row.add_suffix(self._preload_btn)
        actions_group.add(preload_row)
        page.add(actions_group)

        # --- Pipeline Cache Folders List + Prune Action ---
        self._folders_group = Adw.PreferencesGroup(
            title="Pipeline Blob Folders (cache/pipelines/)",
            description=(
                "Each translator/shader revision stores compiled pipeline blobs (`blobs-*`). "
                "The newest active folder is always protected and cannot be pruned."
            ),
        )
        self._prune_btn = Gtk.Button(label="Prune Old Caches…", valign=Gtk.Align.CENTER)
        self._prune_btn.add_css_class("destructive-action")
        self._prune_btn.set_sensitive(False)
        self._prune_btn.connect("clicked", lambda _b: self._on_prune_clicked())
        self._folders_group.set_header_suffix(self._prune_btn)
        page.add(self._folders_group)

    def set_scanning(self) -> None:
        self._shaders_row.set_subtitle("Scanning cache/shaders/…")
        self._images_row.set_subtitle("Scanning cache/images/ and cache/dstorage/…")
        self._warm_row.set_subtitle("Scanning cache/pipelines/…")

    def set_game_running(self, running: bool) -> None:
        self._game_running = running
        self._warm_blobs_btn.set_sensitive(not running)
        self._preload_btn.set_sensitive(not running)
        self._refresh_prune_button()

    def update_status(self, binary: BinaryStatus | None, report: CacheReport | None) -> None:
        self._report = report

        for cls in ("pill-ok", "pill-error", "pill-warning", "pill-neutral"):
            self._binary_pill.remove_css_class(cls)
        if binary is None or not binary.exists:
            self._binary_row.set_subtitle("Binary not found — run Build & Install in Build & Toolchain.")
            self._binary_pill.set_label("Not Built")
            self._binary_pill.add_css_class("pill-error")
        elif binary.is_stale:
            self._binary_row.set_subtitle(
                f"Stale build ({binary.built_source_id or 'none'} ≠ HEAD {binary.expected_source_id}). Rebuild needed."
            )
            self._binary_pill.set_label("Outdated")
            self._binary_pill.add_css_class("pill-warning")
        else:
            self._binary_row.set_subtitle(
                f"Installed · {binary.exe_path}"
            )
            self._binary_pill.set_label("Ready")
            self._binary_pill.add_css_class("pill-ok")

        for old in self._folder_rows:
            self._folders_group.remove(old)
        self._folder_rows.clear()

        if report is None:
            self._shaders_row.set_subtitle("Workspace not configured.")
            self._images_row.set_subtitle("Workspace not configured.")
            self._warm_row.set_subtitle("Workspace not configured.")
            self._files_row.set_subtitle("—")
            self._refresh_prune_button()
            return

        if report.is_larp_cache:
            cs_note = f"created-shaders.bin: {format_bytes(report.created_shaders_bytes)}" if report.created_shaders_bytes else "created-shaders.bin not present"
            self._shaders_row.set_subtitle(
                f"{report.shader_file_count:,} translated shader files ({format_bytes(report.shader_bytes)}) · {cs_note}"
            )
            self._images_row.set_subtitle(
                f"{report.images_count:,} cached DLL images ({format_bytes(report.images_bytes)}) · "
                f"DirectStorage store: {format_bytes(report.dstorage_bytes)}"
            )
            active = report.active_folder
            if active is not None:
                self._warm_row.set_subtitle(
                    f"Active {active.name}: {active.pso_count:,} indexed/stored blobs "
                    f"({format_bytes(active.size_bytes)}) · {active.active_reason}"
                )
            else:
                self._warm_row.set_subtitle("No blobs-* pipeline cache folder exists yet.")
            cp_note = f"created-pipelines.bin: {format_bytes(report.created_pipelines_bytes)}" if report.created_pipelines_bytes else "created-pipelines.bin missing"
            self._files_row.set_subtitle(
                f"{cp_note} · drawn: {report.drawn_pipelines_lines:,} · "
                f"dispatched: {report.dispatched_pipelines_lines:,} · quad: {report.quad_pipelines_lines:,}"
            )
        else:
            ks_info = (
                f"known-shaders.bin: {format_bytes(report.known_shaders_bytes)}"
                if report.known_shaders_exists
                else "known-shaders.bin not present yet"
            )
            self._shaders_row.set_subtitle(
                f"{report.shader_file_count:,} translated files ({format_bytes(report.shader_bytes)}) · {ks_info}"
            )
            self._images_row.set_subtitle("Not used in this workspace layout.")
            active = report.active_folder
            if active is not None:
                self._warm_row.set_subtitle(
                    f"Active cache {active.key_hash}: {active.pso_count:,} compiled PSOs "
                    f"({format_bytes(active.size_bytes)}) · {active.active_reason}"
                )
            else:
                self._warm_row.set_subtitle("No native-* pipeline cache folder exists yet.")
            nid = "native-id.bin present" if report.native_id_exists else "native-id.bin missing"
            kp = (
                f"known-pipelines.bin {format_bytes(report.known_pipelines_bytes)}"
                if report.known_pipelines_exists
                else "known-pipelines.bin missing"
            )
            self._files_row.set_subtitle(
                f"{nid} · {kp} · warm-done: {report.warm_done_lines:,} · "
                f"warm-bad: {report.warm_bad_lines:,} · warm-refused: {report.warm_refused_lines:,}"
            )

        if not report.pipeline_folders:
            empty_row = make_action_row(
                "No Pipeline Cache Folders Found",
                "Launch the game once to populate cache/pipelines/.",
            )
            self._folders_group.add(empty_row)
            self._folder_rows.append(empty_row)
        else:
            unit_lbl = "blobs" if report.is_larp_cache else "PSOs"
            for folder in report.pipeline_folders:
                subtitle = (
                    f"{format_bytes(folder.size_bytes)} · {folder.pso_count:,} {unit_lbl} · "
                    f"Modified {folder.last_modified_iso}"
                )
                if folder.is_protected and folder.protected_reason:
                    subtitle = f"{subtitle} · {folder.protected_reason}"
                row = make_action_row(folder.name, subtitle)
                row.set_subtitle_selectable(True)
                if folder.is_active:
                    badge_label = "Active · Protected"
                    badge_cls = "pill-ok"
                elif folder.is_protected:
                    badge_label = "Protected"
                    badge_cls = "pill-ok"
                else:
                    badge_label = "Old Cache"
                    badge_cls = "pill-warning"
                badge = Gtk.Label(label=badge_label, valign=Gtk.Align.CENTER)
                badge.add_css_class("status-pill")
                badge.add_css_class(badge_cls)
                row.add_suffix(badge)
                self._folders_group.add(row)
                self._folder_rows.append(row)

        self._refresh_prune_button()

    def _refresh_prune_button(self) -> None:
        if self._report is None:
            self._prune_btn.set_sensitive(False)
            self._prune_btn.set_label("Prune Old Caches…")
            return
        prunable = self._report.prunable_folders
        if not prunable:
            self._prune_btn.set_sensitive(False)
            self._prune_btn.set_label("No Old Caches to Prune")
            self._prune_btn.set_tooltip_text("Only your active and protected pipeline cache folders are on disk.")
        elif self._game_running:
            self._prune_btn.set_sensitive(False)
            self._prune_btn.set_label("Stop Game to Prune")
            self._prune_btn.set_tooltip_text("Pruning is disabled while the game or pipeline warming is running.")
        else:
            self._prune_btn.set_sensitive(True)
            self._prune_btn.set_label(f"Prune {len(prunable)} Old ({format_bytes(self._report.prunable_bytes)})…")
            self._prune_btn.set_tooltip_text("Remove old unused pipeline caches while keeping the active folder safe.")
