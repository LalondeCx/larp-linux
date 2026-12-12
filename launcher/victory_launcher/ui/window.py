"""Main application window tailored to LarpPatched."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from victory_launcher import config, host
from victory_launcher.core.benchmark import (
    BenchmarkConfig,
    BenchmarkRun,
    FrameSample,
    GpuSample,
    build_benchmark_command,
    discover_benchmark_runs,
    find_primary_drm_device,
    parse_bench_dir_line,
    parse_bench_phase,
    parse_stats_frame_line,
    read_live_gpu_sample,
    save_launcher_telemetry,
)
from victory_launcher.core.cache_status import CacheReport, format_bytes, inspect_cache, prune_old_pipeline_caches
from victory_launcher.core.commands import (
    HostCommand,
    build_discord_rpc_command,
    build_radv_command,
    build_script_command,
    build_vkd3d_command,
    larp_init_command,
    profile_dir_path,
    run_script_command,
    zip_logs_command,
)
from victory_launcher.core.diagnostics import (
    DiagnosticReport,
    collect_report,
    report_filename,
    write_report,
)
from victory_launcher.core.gamescope import GamescopeOptions, build_gamescope_argv, describe_command
from victory_launcher.core.hardware import HardwareProfile
from victory_launcher.core.larp_config import (
    LarpBinaryVariant,
    PlayLogSummary,
    PlayScriptState,
    discover_larp_builds,
    larp_settings_ini_path,
    parse_play_log_summary,
    parse_play_script_state,
    save_conf_file_edits,
    save_ini_edits,
    save_play_script_edits,
    switch_larp_binary,
)
from victory_launcher.core.larp_layout import is_larp_workspace, read_build_version, resolve_layout
from victory_launcher.core.launcher_config import (
    LauncherConfig,
    detect_repo_candidates,
    validate_repo_dir,
)
from victory_launcher.core.readiness import ReadinessReport, inspect_readiness
from victory_launcher.core.recommendations import (
    generate_larp_recommendations,
    generate_recommendations,
)
from victory_launcher.core.run_conf import RunConfDocument
from victory_launcher.ui import dialogs
from victory_launcher.ui.benchmark_page import BenchmarkPage
from victory_launcher.ui.cache_page import CachePage
from victory_launcher.ui.dashboard_page import DashboardPage
from victory_launcher.ui.gamescope_page import GamescopePage
from victory_launcher.ui.hardware_page import HardwarePage
from victory_launcher.ui.prepare_page import PreparePage
from victory_launcher.ui.settings_page import SettingsPage
from victory_launcher.ui.workspace_page import WorkspacePage
from victory_launcher.core.workspace import (
    WorkspaceSnapshot,
    bump_version,
    bumped_semver,
    create_save_backup,
    inspect_workspace,
    read_version,
    valid_backup_label,
)

log = logging.getLogger(__name__)

SCOPE_POLL_INTERVAL_SECS = 3


@Gtk.Template(resource_path=f"{config.PREFIX}/ui/window.ui")
class VictoryLauncherWindow(Adw.ApplicationWindow):
    """Primary native Libadwaita window for LaLarp Launcher."""

    __gtype_name__ = "VictoryLauncherWindow"

    toast_overlay: Adw.ToastOverlay = Gtk.Template.Child()
    split_view: Adw.NavigationSplitView = Gtk.Template.Child()
    sidebar: Adw.Sidebar = Gtk.Template.Child()
    dashboard_item: Adw.SidebarItem = Gtk.Template.Child()
    benchmark_item: Adw.SidebarItem = Gtk.Template.Child()
    settings_item: Adw.SidebarItem = Gtk.Template.Child()
    gamescope_item: Adw.SidebarItem = Gtk.Template.Child()
    prepare_item: Adw.SidebarItem = Gtk.Template.Child()
    cache_item: Adw.SidebarItem = Gtk.Template.Child()
    hardware_item: Adw.SidebarItem = Gtk.Template.Child()
    workspace_item: Adw.SidebarItem = Gtk.Template.Child()
    content_page: Adw.NavigationPage = Gtk.Template.Child()
    content_stack: Gtk.Stack = Gtk.Template.Child()
    running_badge: Gtk.Label = Gtk.Template.Child()
    sidebar_version_chip: Gtk.Label = Gtk.Template.Child()
    sidebar_brand_sub: Gtk.Label = Gtk.Template.Child()
    header_version_badge: Gtk.Label = Gtk.Template.Child()
    header_gpu_badge: Gtk.Label = Gtk.Template.Child()
    host_access_banner: Adw.Banner = Gtk.Template.Child()

    dashboard_slot: Gtk.Box = Gtk.Template.Child()
    benchmark_slot: Gtk.Box = Gtk.Template.Child()
    settings_slot: Gtk.Box = Gtk.Template.Child()
    gamescope_slot: Gtk.Box = Gtk.Template.Child()
    prepare_slot: Gtk.Box = Gtk.Template.Child()
    cache_slot: Gtk.Box = Gtk.Template.Child()
    hardware_slot: Gtk.Box = Gtk.Template.Child()
    workspace_slot: Gtk.Box = Gtk.Template.Child()

    def __init__(self, *, application: Adw.Application, state: Gio.Settings | None) -> None:
        super().__init__(application=application)
        self._state = state
        self._cfg = LauncherConfig.load()
        self._repo: Path | None = None
        self._doc: RunConfDocument | None = None
        self._cache_report: CacheReport | None = None
        self._readiness: ReadinessReport | None = None
        self._expected_source_id: str = ""
        self._hw_profile: HardwareProfile | None = None
        self._power_profile: str = ""
        self._gamescope_installed: bool | None = None

        self._active_task: host.StreamingTask | None = None
        self._active_step_id: str = ""
        self._external_scopes: list[str] = []
        self._timers: list[int] = []

        # Live benchmark & GPU telemetry state
        self._benchmark_active: bool = False
        self._bench_drm_device: Path | None = None
        self._bench_drm_probed: bool = False
        self._bench_gpu_poll_busy: bool = False
        self._bench_start_mono: float = 0.0
        self._bench_route_origin_epoch: float | None = None
        self._bench_skip_s: float = 30.0
        self._bench_run_dir: Path | None = None
        self._bench_live_frames: list[FrameSample] = []
        self._bench_live_gpus: list[GpuSample] = []
        self._pending_bench_select_id: str = ""

        if self._state is not None:
            for key, prop in (("width", "default-width"), ("height", "default-height"), ("is-maximized", "maximized")):
                self._state.bind(key, self, prop, Gio.SettingsBindFlags.DEFAULT)

        self._items = {
            "dashboard": self.dashboard_item,
            "benchmark": self.benchmark_item,
            "settings": self.settings_item,
            "gamescope": self.gamescope_item,
            "prepare": self.prepare_item,
            "cache": self.cache_item,
            "hardware": self.hardware_item,
            "workspace": self.workspace_item,
        }
        self._section_titles = {
            "dashboard": "Play & Status",
            "benchmark": "Benchmarks",
            "settings": "LaLarp Settings",
            "gamescope": "Gamescope",
            "prepare": "Build & Toolchain",
            "cache": "Shaders & Cache",
            "hardware": "Hardware & Tuning",
            "workspace": "Upkeep & Backups",
        }
        self._ids = {item: key for key, item in self._items.items()}

        self._dashboard = DashboardPage(
            on_play=self.start_game,
            on_stop=self.stop_active,
            on_choose_repo=self.prompt_choose_repo,
            on_open_profile_dir=self.open_profile_dir,
            on_open_prepare=lambda: self.select_section("prepare"),
            on_open_settings=lambda: self.select_section("settings"),
            on_recheck_setup=self._recheck_setup_status,
            on_quick_step=self._handle_quick_step,
            on_quick_launch_change=self._apply_quick_launch_change,
            on_load_last_log=self._load_latest_play_log,
            on_create_report=self.create_diagnostic_report,
            on_zip_logs=self._run_zip_logs,
        )
        self._benchmark = BenchmarkPage(
            on_start_benchmark=self.start_benchmark,
            on_stop_benchmark=self.stop_active,
            on_open_settings=lambda: self.select_section("settings"),
            on_open_path=self._open_host_path,
            on_refresh_runs=lambda: self._refresh_benchmark_runs_async(notify=True),
            on_config_changed=self._on_benchmark_config_changed,
            on_toast=self.toast,
        )
        self._benchmark.load_config(BenchmarkConfig.from_mapping(self._cfg.benchmark))
        self._settings = SettingsPage(
            on_save=self._save_run_conf_edits,
            on_save_larp=self._save_larp_edits,
            on_reload=self._reload_run_conf_from_disk,
        )
        self._prepare = PreparePage(
            on_run_step=self._run_prepare_step,
            on_switch_binary=self._switch_larp_binary,
            on_stop_task=self.stop_active,
        )
        self._gamescope = GamescopePage(on_changed=self._on_gamescope_changed)
        self._gamescope.load_options(GamescopeOptions.from_mapping(self._cfg.gamescope))
        self._cache = CachePage(
            on_prune_clicked=self._prompt_prune_caches,
            on_warm_blobs=lambda: self._run_larp_cache_pass("LARP_WARM_BLOBS"),
            on_preload_pipelines=lambda: self._run_larp_cache_pass("LARP_PRELOAD"),
            on_refresh=self.refresh_all,
        )
        self._hardware = HardwarePage(
            on_apply_recommendations=self._apply_hardware_recommendations,
            on_decline_recommendations=self._decline_hardware_recommendations,
            on_rescan=self.scan_hardware_async,
            on_set_performance_profile=self._set_performance_power_profile,
        )

        self._workspace = WorkspacePage(
            on_bump_version=self._prompt_bump_version,
            on_run_upstream=self._run_upstream_status,
            on_backup_saves=self._prompt_backup_saves,
            on_build_mod=self._build_mod,
            on_open_path=self._open_host_path,
            on_refresh=self._refresh_workspace_async,
        )

        self.dashboard_slot.append(self._dashboard)
        self.benchmark_slot.append(self._benchmark)
        self.settings_slot.append(self._settings)
        self.gamescope_slot.append(self._gamescope)
        self.prepare_slot.append(self._prepare)
        self.cache_slot.append(self._cache)
        self.hardware_slot.append(self._hardware)
        self.workspace_slot.append(self._workspace)

        self._add_window_actions()

        last_section = self._state.get_string("last-section") if self._state is not None else "dashboard"
        if last_section not in self._items:
            last_section = "dashboard"
        self.select_section(last_section)
        self.sidebar.connect("notify::selected-item", self._on_sidebar_selection_changed)
        self.connect("close-request", self._on_close_request)

        self._resolve_initial_repo()

    def start_background_services(self) -> None:
        """Called once after window maps: probes host access, loads state, starts timers."""
        threading.Thread(target=self._probe_host_access_worker, daemon=True).start()
        self.refresh_all()
        self.scan_hardware_async()
        self.detect_gamescope_async()

        self._timers.append(GLib.timeout_add_seconds(SCOPE_POLL_INTERVAL_SECS, self._on_scope_poll_tick))
        self._timers.append(GLib.timeout_add_seconds(1, self._on_bench_telemetry_tick))

    def _on_close_request(self, _win: Gtk.Window) -> bool:
        for src in self._timers:
            GLib.source_remove(src)
        self._timers.clear()
        return False

    def _add_window_actions(self) -> None:
        actions = [
            ("refresh", lambda: self.refresh_all()),
            ("choose-repo", self.prompt_choose_repo),
            ("open-profile-dir", self.open_profile_dir),
            ("reload-conf", self._reload_run_conf_from_disk),
            ("toggle-play", self._toggle_play_action),
            ("open-benchmarks", lambda: self.select_section("benchmark")),
            ("search-settings", self._search_settings_shortcut),
            ("diagnostic-report", self.create_diagnostic_report),
            ("zip-logs", self._run_zip_logs),
        ]
        for name, cb in actions:
            act = Gio.SimpleAction(name=name)
            act.connect("activate", lambda _a, _p, fn=cb: fn())
            self.add_action(act)

    def _toggle_play_action(self) -> None:
        if self._is_anything_running():
            self.stop_active()
        elif self._readiness and self._readiness.can_play:
            self.start_game(False)

    def _search_settings_shortcut(self) -> None:
        self.select_section("settings")
        self._settings.focus_search()

    def toast(self, message: str, *, button_label: str = "", action_name: str = "") -> None:
        toast = Adw.Toast(title=message)
        if button_label and action_name:
            toast.set_button_label(button_label)
            toast.set_action_name(action_name)
        self.toast_overlay.add_toast(toast)

    # --- Sidebar Navigation ---

    def select_section(self, section: str) -> None:
        if section not in self._items:
            return
        idx = list(self._items.keys()).index(section)
        self.sidebar.set_selected(idx)
        self._show_section(section)

    @Gtk.Template.Callback()
    def on_sidebar_activated(self, _sidebar: Adw.Sidebar, _index: int) -> None:
        self.split_view.set_show_content(True)

    def _on_sidebar_selection_changed(self, sidebar: Adw.Sidebar, _pspec: object) -> None:
        item = sidebar.get_selected_item()
        section = self._ids.get(item)
        if section:
            self._show_section(section)

    def _show_section(self, section: str) -> None:
        self.content_stack.set_visible_child_name(section)
        self.content_page.set_title(self._section_titles.get(section, "LaLarp Launcher"))
        if self._state is not None:
            self._state.set_string("last-section", section)
        if section == "benchmark":
            self._trigger_live_gpu_poll()

    # --- Host Access Probe ---

    def _probe_host_access_worker(self) -> None:
        granted = host.probe_host_access()
        GLib.idle_add(self._apply_host_access_result, granted)

    def _apply_host_access_result(self, granted: bool) -> bool:
        self.host_access_banner.set_revealed(not granted)
        return GLib.SOURCE_REMOVE

    # --- Workspace Resolution & Loading ---

    def _resolve_initial_repo(self) -> None:
        if self._cfg.repo_path:
            ok, _ = validate_repo_dir(self._cfg.repo_path)
            if ok:
                self._repo = Path(self._cfg.repo_path).expanduser().resolve()
                return
        cands = detect_repo_candidates()
        if cands:
            self._repo = cands[0]
            self._cfg.repo_path = str(self._repo)
            try:
                self._cfg.save()
            except OSError:
                log.debug("Could not persist initial repo_path", exc_info=True)

    def prompt_choose_repo(self) -> None:
        dialogs.choose_folder(
            self,
            title="Select LarpPatched Workspace Folder",
            initial_path=str(self._repo) if self._repo else str(Path.home()),
            on_selected=self._set_repo_path,
        )

    def _set_repo_path(self, path: Path) -> None:
        if host.is_flatpak_portal_path(path):
            self.toast("Cannot resolve portal path.")
            return
        ok, msg = validate_repo_dir(path)
        if not ok:
            self.toast(msg)
            return
        self._repo = path.resolve()
        self._cfg.repo_path = str(self._repo)
        self._cfg.save()
        self.toast(f"Workspace set to {self._repo.name}")
        self.refresh_all()

    def open_profile_dir(self) -> None:
        if self._repo is None:
            self.toast("Select your workspace folder first.")
            return
        pdir = profile_dir_path(self._repo)
        ok, detail = host.open_directory(pdir, create=True)
        if ok:
            self.toast("Opened saves & data folder.")
            self.refresh_all()
        else:
            self.toast(detail)

    # --- Refreshing State ---

    def refresh_all(self, *, completed_step: str = "") -> None:
        if self._repo is None:
            self._dashboard.update_repo_and_readiness(None, None, None)
            self._dashboard.update_play_script_state(None, None)
            self._dashboard.update_session_summary(None)
            self._prepare.update_readiness(None)
            self._prepare.update_binary_variants([])
            self._cache.update_status(None, None)
            self._benchmark.set_runs([])
            self._workspace.update(None)
            self._workspace.set_bench_trend([])
            self.header_version_badge.set_visible(False)
            self.sidebar_version_chip.set_label("no repo")
            self._sync_benchmark_context()
            return

        repo = self._repo
        self._doc = RunConfDocument.load(repo)
        self._settings.load_document(self._doc)
        self._cache.set_scanning()
        doc = self._doc
        gamescope_hdr = bool(self._gamescope.options.enabled and self._gamescope.options.hdr)

        def _worker() -> None:
            layout = resolve_layout(repo)
            expected_id = host.query_expected_source_id(repo)
            cache = inspect_cache(repo)
            readiness = inspect_readiness(
                repo,
                doc,
                expected_source_id=expected_id,
                cache=cache,
                gamescope_hdr=gamescope_hdr,
            )
            scopes = host.query_active_scopes()
            play_state = parse_play_script_state(layout.play_script) if layout.is_larp else None
            log_summary = parse_play_log_summary(layout.last_log) if layout.is_larp else None
            variants = discover_larp_builds(repo) if layout.is_larp else []
            ver_str = read_build_version(repo)
            GLib.idle_add(
                self._apply_refresh_results,
                repo,
                expected_id,
                cache,
                readiness,
                scopes,
                play_state,
                log_summary,
                variants,
                ver_str,
            )

        threading.Thread(target=_worker, name="refresh-status", daemon=True).start()

    def _apply_refresh_results(
        self,
        repo: Path,
        expected_id: str,
        cache: CacheReport,
        readiness: ReadinessReport,
        scopes: list[str],
        play_state: PlayScriptState | None,
        log_summary: PlayLogSummary | None,
        variants: list[LarpBinaryVariant],
        ver_str: str,
    ) -> bool:
        if self._repo != repo:
            return GLib.SOURCE_REMOVE
        self._expected_source_id = expected_id
        self._cache_report = cache
        self._readiness = readiness
        self._external_scopes = scopes

        self._source_head = ver_str.split("(")[1].rstrip(")") if "(" in ver_str else ""
        if ver_str:
            self.sidebar_version_chip.set_label(ver_str.split(" ")[0])
            self.header_version_badge.set_label(ver_str)
            self.header_version_badge.set_visible(True)
        else:
            self.header_version_badge.set_visible(False)
        self.sidebar_brand_sub.set_label(repo.name)

        self._dashboard.update_repo_and_readiness(repo, self._doc, readiness)
        self._dashboard.update_play_script_state(self._doc, play_state)
        self._dashboard.update_session_summary(log_summary)
        self._prepare.update_readiness(readiness)
        self._prepare.update_binary_variants(variants)
        if self._doc is not None:
            output = self._doc.explicit.get("LARP_RESOLUTION") or self._doc.explicit.get("VICTORY_OUTPUT") or ""
            self._gamescope.set_game_output(output)
        self._cache.update_status(readiness.binary, cache)
        self._refresh_hardware_recommendations()
        self._sync_benchmark_context()
        self._refresh_benchmark_runs_async()
        self._refresh_workspace_async()
        self._sync_running_ui()
        return GLib.SOURCE_REMOVE

    def _reload_run_conf_from_disk(self) -> None:
        if self._repo is None:
            return
        self._doc = RunConfDocument.load(self._repo)
        self._settings.load_document(self._doc)
        self.toast("Reloaded configuration from disk.")
        self.refresh_all()

    def _save_run_conf_edits(self, edits: dict[str, str | None]) -> None:
        if self._repo is None or self._doc is None:
            return
        if self._doc.is_larp or is_larp_workspace(self._repo):
            return
        try:
            wrote = self._doc.save_changes(edits)
        except OSError as exc:
            self.toast(f"Could not write run.conf: {exc}")
            return
        self._settings.load_document(self._doc)
        self._sync_benchmark_context()
        self.toast("Saved changes to run.conf." if wrote else "run.conf already matched.")
        self.refresh_all()

    def _apply_quick_launch_change(self, state: dict[str, object]) -> None:
        if self._repo is None:
            return
        layout = resolve_layout(self._repo)
        if not layout.is_larp:
            return
        switch_updates: dict[str, str | None] = {
            "LARP_RESOLUTION": str(state["resolution"]),
            "LARP_FRAME_RATE": str(state["frame_rate"]),
            "LARP_UPSCALER": str(state["upscaler"]),
            "LARP_UPSCALER_SCALE": str(state["upscaler_scale"]) if state["upscaler"] in ("fsr", "dlss") else None,
            "TRANSFER_QUEUE": "1" if state["transfer_queue"] else "0",
        }
        try:
            save_play_script_edits(
                layout.play_script,
                mangohud=bool(state["mangohud"]),
                discord_rpc=bool(state["discord_rpc"]),
                switch_updates=switch_updates,
            )
            template = layout.source_repo / "scripts" / "linux" / "play.conf.example.sh"
            save_conf_file_edits(
                layout.conf_file,
                {
                    "CONSOLE": str(state["console"]),
                    "FRAME_RATE": str(state["frame_rate"]),
                    "TRANSFER_QUEUE": "1" if state["transfer_queue"] else "0",
                },
                template_path=template,
            )
        except OSError as exc:
            self.toast(f"Could not save quick launch setting: {exc}")
            return
        self._doc = RunConfDocument.load(self._repo)
        self._settings.load_document(self._doc)
        self._sync_benchmark_context()

    def _save_larp_edits(self, edits: dict[tuple[str, str], str | None]) -> None:
        if self._repo is None:
            return
        layout = resolve_layout(self._repo)
        play_switches: dict[str, str | None] = {}
        mangohud: bool | None = None
        discord_rpc: bool | None = None
        conf_edits: dict[str, str | None] = {}
        options_edits: dict[str, str] = {}
        settings_edits: dict[str, str] = {}
        bindings_edits: dict[str, str] = {}

        for (target, key), val in edits.items():
            if target == "play_script":
                if key == "MANGOHUD":
                    mangohud = val == "1"
                elif key == "DISCORD_RPC":
                    discord_rpc = val == "1"
                else:
                    play_switches[key] = val
            elif target == "conf_file":
                conf_edits[key] = val
            elif target == "options_ini" and val is not None:
                options_edits[key] = val
            elif target == "settings_ini" and val is not None:
                settings_edits[key] = val
            elif target == "bindings_ini" and val is not None:
                bindings_edits[key] = val

        wrote_any = False
        try:
            if mangohud is not None or discord_rpc is not None or play_switches:
                wrote_any |= save_play_script_edits(
                    layout.play_script,
                    mangohud=mangohud,
                    discord_rpc=discord_rpc,
                    switch_updates=play_switches or None,
                )
            if conf_edits:
                template = layout.source_repo / "scripts" / "linux" / "play.conf.example.sh"
                wrote_any |= save_conf_file_edits(layout.conf_file, conf_edits, template_path=template)
            if options_edits:
                wrote_any |= save_ini_edits(layout.options_ini, options_edits)
            if settings_edits:
                wrote_any |= save_ini_edits(larp_settings_ini_path(self._repo), settings_edits)
            if bindings_edits:
                wrote_any |= save_ini_edits(layout.bindings_ini, bindings_edits)
        except OSError as exc:
            self.toast(f"Could not save LaLarp configuration: {exc}")
            return

        self.toast("Saved LaLarp settings." if wrote_any else "Configuration already matched disk.")
        self.refresh_all()

    # --- Running Tasks & Process Polling ---

    def _is_anything_running(self) -> bool:
        return (self._active_task is not None and self._active_task.is_running) or bool(self._external_scopes)

    def _sync_running_ui(self) -> None:
        task_running = self._active_task is not None and self._active_task.is_running
        any_running = task_running or bool(self._external_scopes)
        label = (
            self._active_task.label
            if task_running and self._active_task is not None
            else ("Game running" if self._external_scopes else "")
        )

        self._dashboard.set_running_state(running=any_running, label=label, active_scopes=self._external_scopes)
        self._prepare.set_running(any_running, label)
        self._cache.set_game_running(any_running)
        self._workspace.set_task_running(any_running)
        self._benchmark.set_running_state(any_running=any_running, benchmark_running=self._benchmark_active and task_running)

        for cls in ("pill-running", "pill-neutral"):
            self.running_badge.remove_css_class(cls)
        if any_running:
            self.running_badge.set_label(f"Running · {label}" if label else "Running")
            self.running_badge.add_css_class("pill-running")
        else:
            self.running_badge.set_label("Stopped")
            self.running_badge.add_css_class("pill-neutral")

    def _on_scope_poll_tick(self) -> bool:
        def _worker() -> None:
            scopes = host.query_active_scopes()
            GLib.idle_add(self._apply_polled_scopes, scopes)

        threading.Thread(target=_worker, daemon=True).start()
        return GLib.SOURCE_CONTINUE

    def _apply_polled_scopes(self, scopes: list[str]) -> bool:
        if scopes != self._external_scopes:
            self._external_scopes = scopes
            self._sync_running_ui()
        return GLib.SOURCE_REMOVE

    def _start_streaming_task(
        self,
        label: str,
        cmd: HostCommand,
        *,
        on_finished: object = None,
        step_id: str = "",
    ) -> None:
        if self._is_anything_running():
            self.toast("A game or build task is already running.")
            return

        self._active_step_id = step_id
        banner = f"\n=== Starting {label} ===\n"
        self._dashboard.append_log(banner)
        self._prepare.append_log(banner)
        self._workspace.append_log(banner)

        def _on_line(line: str) -> None:
            GLib.idle_add(self._append_task_output, line)

        def _on_exit(code: int) -> None:
            GLib.idle_add(self._on_task_exited, label, code, on_finished)

        task = host.StreamingTask(label, cmd, on_line=_on_line, on_exit=_on_exit)
        self._active_task = task
        task.start()
        self._sync_running_ui()

    def _append_task_output(self, line: str) -> bool:
        self._dashboard.append_log(line)
        self._prepare.append_log(line)
        self._workspace.append_log(line)
        if self._benchmark_active:
            self._handle_benchmark_output_line(line)
        return GLib.SOURCE_REMOVE

    def _on_task_exited(self, label: str, code: int, on_finished: object) -> bool:
        footer = f"\n=== {label} exited with code {code} ===\n"
        self._dashboard.append_log(footer)
        self._prepare.append_log(footer)
        self._workspace.append_log(footer)
        completed_step = self._active_step_id
        self._active_step_id = ""
        self._active_task = None
        self._sync_running_ui()

        if callable(on_finished):
            on_finished(code)
            return GLib.SOURCE_REMOVE

        if code == 0:
            self.toast(f"{label} finished cleanly.")
        else:
            self.toast(f"{label} exited with code {code} — see log.", button_label="Create Report", action_name="win.diagnostic-report")
        self.refresh_all(completed_step=completed_step)
        return GLib.SOURCE_REMOVE

    def start_game(self, run_stale: bool = False) -> None:
        if self._repo is None:
            self.toast("Select your workspace folder first.")
            return
        wrapper: list[str] = []
        label = "LaLarp Play"
        opts = self._gamescope.options
        if opts.enabled:
            if self._gamescope_installed is False:
                self.toast("Gamescope is not installed. Install it, or turn it off on the Gamescope page.")
                return
            wrapper = self._gamescope_argv()
            label = "LaLarp Play (gamescope)"
        cmd = run_script_command(self._repo, "play", run_stale=run_stale, wrapper=wrapper)
        self._start_streaming_task(label, cmd)

    def _gamescope_argv(self) -> list[str]:
        output = ""
        if self._doc is not None:
            output = self._doc.explicit.get("LARP_RESOLUTION") or self._doc.explicit.get("VICTORY_OUTPUT") or ""
        return build_gamescope_argv(self._gamescope.options, game_output=output)

    # --- Benchmarks & Live GPU Telemetry ---

    def _sync_benchmark_context(self) -> None:
        can_play = bool(self._readiness is not None and self._readiness.can_play)
        gs_enabled = bool(self._gamescope.options.enabled)
        gs_wrapper = tuple(self._gamescope_argv()) if gs_enabled else ()
        self._benchmark.update_context(self._repo, self._doc, can_play=can_play, gamescope_enabled=gs_enabled, gamescope_wrapper=gs_wrapper)

    def _on_benchmark_config_changed(self, cfg: BenchmarkConfig) -> None:
        self._cfg.benchmark = cfg.to_mapping()
        self._cfg.save()

    def _open_host_path(self, path: Path) -> None:
        ok, detail = host.open_path(path)
        if not ok:
            self.toast(detail)

    def _refresh_benchmark_runs_async(self, *, notify: bool = False) -> None:
        repo = self._repo
        select_run_id = self._pending_bench_select_id
        self._pending_bench_select_id = ""
        if repo is None:
            self._benchmark.set_runs([])
            return

        def _worker() -> None:
            runs = discover_benchmark_runs(repo)
            GLib.idle_add(self._apply_benchmark_runs, repo, runs, select_run_id, notify)

        threading.Thread(target=_worker, name="scan-benchmarks", daemon=True).start()

    def _apply_benchmark_runs(self, repo: Path, runs: list[BenchmarkRun], select_run_id: str, notify: bool) -> bool:
        if self._repo != repo:
            return GLib.SOURCE_REMOVE
        self._benchmark.set_runs(runs, select_run_id=select_run_id)
        timed = sorted((r for r in runs if r.avg_fps > 0), key=lambda r: (r.timestamp is None, r.timestamp or 0, r.run_id))
        fps = [r.avg_fps for r in timed]
        latest = f"Latest {fps[-1]:.1f} FPS · {len(fps)} run(s)" if fps else ""
        self._workspace.set_bench_trend(fps, latest)
        if notify:
            self.toast(f"Loaded {len(runs)} benchmark run(s).")
        return GLib.SOURCE_REMOVE

    def _on_bench_telemetry_tick(self) -> bool:
        visible = self.content_stack.get_visible_child_name() == "benchmark"
        if visible or self._benchmark_active:
            self._trigger_live_gpu_poll()
        return GLib.SOURCE_CONTINUE

    def _trigger_live_gpu_poll(self) -> None:
        if self._bench_gpu_poll_busy:
            return
        self._bench_gpu_poll_busy = True
        active = self._benchmark_active
        start_mono = self._bench_start_mono

        def _worker() -> None:
            try:
                if not self._bench_drm_probed:
                    self._bench_drm_device = find_primary_drm_device()
                    self._bench_drm_probed = True
                elapsed = max(0.0, time.monotonic() - start_mono) if (active and start_mono > 0) else 0.0
                sample = read_live_gpu_sample(self._bench_drm_device, elapsed_s=elapsed)
            finally:
                GLib.idle_add(self._apply_live_gpu_sample, sample, active, elapsed)

        threading.Thread(target=_worker, name="poll-gpu", daemon=True).start()

    def _apply_live_gpu_sample(self, sample: GpuSample | None, for_active_bench: bool, elapsed: float) -> bool:
        self._bench_gpu_poll_busy = False
        if sample is not None:
            if for_active_bench and self._benchmark_active:
                self._bench_live_gpus.append(sample)
            self._benchmark.push_live_gpu_sample(sample)
            if for_active_bench and self._benchmark_active:
                self._benchmark.update_live_progress(elapsed_s=elapsed)
        return GLib.SOURCE_REMOVE

    def start_benchmark(self, cfg: BenchmarkConfig) -> None:
        if self._repo is None:
            self.toast("Select your workspace folder first.")
            return
        if self._is_anything_running():
            self.toast("Another game or build task is already running.")
            return
        wrapper: list[str] = []
        if cfg.use_gamescope:
            if not self._gamescope.options.enabled:
                self.toast("Enable Gamescope on the Gamescope page before wrapping benchmarks.")
                return
            if self._gamescope_installed is False:
                self.toast("Gamescope is not installed. Disable the Gamescope benchmark option.")
                return
            wrapper = self._gamescope_argv()

        self._cfg.benchmark = cfg.to_mapping()
        self._cfg.save()

        cmd = build_benchmark_command(self._repo, cfg, wrapper=wrapper)
        self._bench_run_dir = None
        self._bench_live_frames.clear()
        self._bench_live_gpus.clear()
        self._bench_route_origin_epoch = None
        self._bench_start_mono = time.monotonic()
        self._bench_skip_s = 30.0 if cfg.route in {"downtown", "drive"} else (60.0 if cfg.minutes >= 2 else 0.0)
        self._benchmark_active = True

        rt_tag = "RT On" if cfg.ray_tracing else "RT Off"
        label = f"Benchmark ({cfg.profile.label} · {rt_tag} · {cfg.minutes}m)"
        self._benchmark.begin_live_benchmark(cfg)
        self._start_streaming_task(label, cmd, on_finished=self._on_benchmark_finished)

    def _handle_benchmark_output_line(self, line: str) -> None:
        if self._bench_run_dir is None:
            found_dir = parse_bench_dir_line(line)
            if found_dir is not None:
                if not found_dir.is_absolute() and self._repo is not None:
                    found_dir = self._repo / found_dir
                self._bench_run_dir = found_dir

        phase = parse_bench_phase(line)
        if phase and "Running benchmark route" in phase and self._bench_route_origin_epoch is None:
            self._bench_route_origin_epoch = time.time()
            self._bench_start_mono = time.monotonic()
            self._bench_live_gpus.clear()

        parsed_frame = parse_stats_frame_line(line, origin_epoch=self._bench_route_origin_epoch)
        frame_sample: FrameSample | None = None
        elapsed_s: float | None = None
        if parsed_frame is not None:
            ep, raw_sample = parsed_frame
            if not (raw_sample.draws < 100.0 and raw_sample.fps > 200.0):
                if self._bench_route_origin_epoch is None:
                    self._bench_route_origin_epoch = ep if ep is not None else time.time()
                    self._bench_start_mono = time.monotonic()
                    self._bench_live_gpus.clear()
                    elapsed_s = 0.0
                elif ep is not None:
                    elapsed_s = max(0.0, ep - self._bench_route_origin_epoch)
                else:
                    elapsed_s = max(0.0, time.monotonic() - self._bench_start_mono)
                frame_sample = FrameSample(
                    elapsed_s=elapsed_s,
                    fps=raw_sample.fps,
                    frame_ms=raw_sample.frame_ms,
                    preparing_ms=raw_sample.preparing_ms,
                    gpu_wait_ms=raw_sample.gpu_wait_ms,
                    copy_ms=raw_sample.copy_ms,
                    draws=raw_sample.draws,
                    dropped=raw_sample.dropped,
                    in_window=(elapsed_s >= self._bench_skip_s),
                )
                self._bench_live_frames.append(frame_sample)

        self._benchmark.update_live_progress(phase=phase, elapsed_s=elapsed_s, frame_sample=frame_sample, log_line=line)

    def _on_benchmark_finished(self, code: int) -> None:
        self._benchmark_active = False
        run_dir = self._bench_run_dir
        frames = list(self._bench_live_frames)
        gpus = list(self._bench_live_gpus)
        self._bench_run_dir = None
        self._bench_live_frames.clear()
        self._bench_live_gpus.clear()
        self._sync_running_ui()

        def _persist_and_reload() -> None:
            select_id = ""
            if run_dir is not None and run_dir.is_dir():
                select_id = run_dir.name
                if frames or gpus:
                    try:
                        save_launcher_telemetry(run_dir, frames, gpus)
                    except OSError:
                        log.debug("Could not persist launcher_telemetry.json", exc_info=True)
            GLib.idle_add(self._after_benchmark_persisted, code, select_id)

        threading.Thread(target=_persist_and_reload, name="save-bench-telemetry", daemon=True).start()

    def _after_benchmark_persisted(self, code: int, select_id: str) -> bool:
        self.toast("Benchmark finished — graphs updated." if code == 0 else f"Benchmark stopped (exit code {code}).")
        if select_id:
            self._pending_bench_select_id = select_id
        self.refresh_all()
        return GLib.SOURCE_REMOVE

    # --- Gamescope ---

    def detect_gamescope_async(self) -> None:
        def _worker() -> None:
            installed, version = host.query_gamescope()
            GLib.idle_add(self._apply_gamescope_detection, installed, version)

        threading.Thread(target=_worker, name="detect-gamescope", daemon=True).start()

    def _apply_gamescope_detection(self, installed: bool, version: str) -> bool:
        self._gamescope_installed = installed
        self._gamescope.set_availability(installed, version)
        return GLib.SOURCE_REMOVE

    def _on_gamescope_changed(self, opts: GamescopeOptions) -> None:
        prev_hdr = bool(self._cfg.gamescope.get("enabled") and self._cfg.gamescope.get("hdr"))
        curr_hdr = bool(opts.enabled and opts.hdr)
        self._cfg.gamescope = opts.to_mapping()
        self._cfg.save()
        self._sync_benchmark_context()
        if prev_hdr != curr_hdr and self._repo is not None:
            self.refresh_all()

    # --- Stop / Prepare ---

    def stop_active(self) -> None:
        task = self._active_task

        def _worker() -> None:
            scopes = host.query_active_scopes()
            msg = "Stopping active task…"
            if scopes:
                ok, stop_msg = host.stop_active_scopes(scopes)
                msg = stop_msg if ok else f"Stop warning: {stop_msg}"
            if task is not None:
                task.terminate()
            GLib.idle_add(self._after_stop_requested, msg)

        threading.Thread(target=_worker, name="stop-game", daemon=True).start()

    def _after_stop_requested(self, msg: str) -> bool:
        self.toast(msg)
        self._dashboard.append_log(f"[launcher] {msg}\n")
        return GLib.SOURCE_REMOVE

    def _recheck_setup_status(self) -> None:
        if self._repo is None:
            self.toast("Select your workspace folder first.")
            return
        self.refresh_all()

    def _handle_quick_step(self, step_id: str) -> None:
        if step_id == "game":
            self.select_section("settings")
        elif step_id in ("build", "prefix", "vkd3d", "radv", "discord_rpc"):
            self._run_prepare_step(step_id)
        else:
            self.select_section("prepare")

    def _run_prepare_step(self, step_id: str) -> None:
        if self._repo is None:
            self.toast("Select your workspace folder first.")
            return
        if step_id == "build":
            cmd = build_script_command(self._repo)
            self._start_streaming_task("Build & Install LaLarp", cmd, step_id="build")
        elif step_id == "build_diag":
            cmd = build_script_command(self._repo, diag=True)
            self._start_streaming_task("Build & Install LaLarp (Diag)", cmd, step_id="build_diag")
        elif step_id == "prefix":
            cmd = larp_init_command(self._repo)
            self._start_streaming_task("Initialize Proton Prefix", cmd, step_id="prefix")
        elif step_id == "vkd3d":
            cmd = build_vkd3d_command(self._repo)
            self._start_streaming_task("Build Patched vkd3d-proton", cmd, step_id="vkd3d")
        elif step_id == "radv":
            cmd = build_radv_command(self._repo)
            self._start_streaming_task("Build Patched Mesa RADV", cmd, step_id="radv")
        elif step_id == "discord_rpc":
            cmd = build_discord_rpc_command(self._repo)
            self._start_streaming_task("Build Discord Rich Presence Mod", cmd, step_id="discord_rpc")

    # --- Workspace upkeep ---

    def _refresh_workspace_async(self) -> None:
        repo = self._repo
        if repo is None:
            return

        def _worker() -> None:
            layout = resolve_layout(repo)
            snap = inspect_workspace(layout.root, layout.build_txt) if layout.is_larp else None
            GLib.idle_add(self._apply_workspace_snapshot, repo, snap, layout.build_txt)

        threading.Thread(target=_worker, name="refresh-workspace", daemon=True).start()

    def _apply_workspace_snapshot(self, repo: Path, snap: WorkspaceSnapshot | None, build_txt: Path) -> bool:
        if self._repo == repo:
            self._workspace.update(snap, build_txt, getattr(self, "_source_head", ""))
        return GLib.SOURCE_REMOVE

    def _prompt_bump_version(self, part: str) -> None:
        if self._repo is None:
            self.toast("Select your workspace folder first.")
            return
        root = resolve_layout(self._repo).root
        old = read_version(root)
        try:
            new = bumped_semver(old, part)
        except ValueError as exc:
            self.toast(str(exc))
            return
        dialog = Adw.AlertDialog(
            heading=f"Bump VERSION to {new}?",
            body=(
                f"{root / 'VERSION'}: {old} → {new} ({part}).\n\n"
                "Benchmarks and reports pick the new version up on their next run. "
                "Larp-amd-pr4/BUILD.txt is left alone — it changes only when a new larp.exe is installed."
            ),
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("bump", f"Bump to {new}")
        dialog.set_response_appearance("bump", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def _on_response(_d: Adw.AlertDialog, response: str) -> None:
            if response != "bump":
                return
            try:
                prev, cur = bump_version(root, part)
            except (OSError, ValueError) as exc:
                self.toast(f"VERSION not changed: {exc}")
                return
            self.toast(f"VERSION bumped {prev} → {cur}")
            self.refresh_all()

        dialog.connect("response", _on_response)
        dialog.present(self)

    def _run_upstream_status(self, fetch: bool) -> None:
        if self._repo is None:
            self.toast("Select your workspace folder first.")
            return
        script = resolve_layout(self._repo).root / "maintenance" / "upstream-status.sh"
        if not script.is_file():
            self.toast("maintenance/upstream-status.sh not found.")
            return
        argv = ("bash", str(script)) if fetch else ("bash", str(script), "--no-fetch")
        label = "Upstream Status (fetch)" if fetch else "Upstream Status"
        self._start_streaming_task(label, HostCommand(argv=argv, cwd=script.parent), step_id="upstream")

    def _prompt_backup_saves(self) -> None:
        if self._repo is None:
            self.toast("Select your workspace folder first.")
            return
        if self._is_anything_running():
            self.toast("Stop the running game before backing up saves.")
            return
        layout = resolve_layout(self._repo)
        entry = Gtk.Entry(text="manual", placeholder_text="label (letters, digits, - _ .)")
        dialog = Adw.AlertDialog(
            heading="Back Up Saves?",
            body=(
                f"Copies {layout.runtime_dir / 'data'} into a new folder "
                f"{layout.root / 'backups'}/<label>-<date>/data. Existing backups are never overwritten."
            ),
            extra_child=entry,
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("backup", "Back Up")
        dialog.set_response_appearance("backup", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("backup")
        dialog.set_close_response("cancel")

        def _on_response(_d: Adw.AlertDialog, response: str) -> None:
            if response != "backup":
                return
            label = entry.get_text().strip()
            if not valid_backup_label(label):
                self.toast("Backup label may use letters, digits, '.', '_' and '-' only.")
                return

            def _worker() -> None:
                try:
                    dest = create_save_backup(layout.root, layout.runtime_dir, label)
                    msg = f"Saves backed up to backups/{dest.name}"
                except (OSError, ValueError) as exc:
                    msg = f"Backup failed: {exc}"
                GLib.idle_add(self._after_backup, msg)

            threading.Thread(target=_worker, name="backup-saves", daemon=True).start()

        dialog.connect("response", _on_response)
        dialog.present(self)

    def _after_backup(self, msg: str) -> bool:
        self.toast(msg)
        self._refresh_workspace_async()
        return GLib.SOURCE_REMOVE

    def _build_mod(self, name: str) -> None:
        if self._repo is None:
            self.toast("Select your workspace folder first.")
            return
        if name == "discord_rpc":
            self._run_prepare_step("discord_rpc")
            return
        mod_dir = resolve_layout(self._repo).root / "mods" / name
        cmd = HostCommand(argv=("bash", str(mod_dir / "build-linux.sh")), cwd=mod_dir)
        self._start_streaming_task(f"Build mod {name}", cmd, step_id=f"mod_{name}")

    def _switch_larp_binary(self, variant_name: str) -> None:
        if self._repo is None:
            return
        if self._is_anything_running():
            self.toast("Stop the running game before switching larp.exe.")
            return
        ok, msg = switch_larp_binary(self._repo, variant_name)
        self.toast(msg)
        if ok:
            self.refresh_all()

    def _run_larp_cache_pass(self, env_var: str) -> None:
        if self._repo is None:
            self.toast("Select your workspace folder first.")
            return
        cmd = run_script_command(self._repo, "play", extra_vars={env_var: "1"})
        label = "Warm Pipeline Blobs" if env_var == "LARP_WARM_BLOBS" else "Preload Pipelines"
        self._start_streaming_task(label, cmd, step_id=env_var.lower())

    def _run_zip_logs(self) -> None:
        if self._repo is None:
            self.toast("Select your workspace folder first.")
            return
        cmd = zip_logs_command(self._repo)
        self._start_streaming_task("Package LaLarp Logs (zip-logs)", cmd, step_id="zip-logs")

    def _load_latest_play_log(self) -> None:
        if self._repo is None:
            return
        last_log = resolve_layout(self._repo).last_log
        if not last_log.is_file():
            self.toast(f"No {last_log.name} found yet in {last_log.parent}.")
            return
        try:
            with last_log.open("rb") as fh:
                fh.seek(0, 2)
                size = fh.tell()
                start = max(0, size - 65536)
                fh.seek(start)
                tail = fh.read().decode("utf-8", errors="replace")
            header = f"--- Tail of {last_log.resolve()} ---\n"
            self._dashboard.set_log_text(header + tail)
        except OSError as exc:
            self.toast(f"Could not read {last_log.name}: {exc}")

    # --- Cache Pruning ---

    def _prompt_prune_caches(self) -> None:
        if self._repo is None or self._cache_report is None:
            return
        if self._is_anything_running():
            self.toast("Stop the running game before pruning caches.")
            return
        prunable = self._cache_report.prunable_folders
        if not prunable:
            self.toast("No old pipeline cache folders to prune.")
            return
        dialogs.show_prune_confirmation_dialog(
            self,
            prunable=prunable,
            active=self._cache_report.active_folder,
            on_confirm=self._execute_prune_caches,
        )

    def _execute_prune_caches(self) -> None:
        if self._repo is None:
            return
        repo = self._repo
        running = self._is_anything_running()

        def _worker() -> None:
            res = prune_old_pipeline_caches(repo, game_running=running)
            GLib.idle_add(self._after_prune_done, res)

        threading.Thread(target=_worker, name="prune-caches", daemon=True).start()

    def _after_prune_done(self, res: object) -> bool:
        from victory_launcher.core.cache_status import PruneResult

        assert isinstance(res, PruneResult)
        if res.removed:
            self.toast(f"Removed {len(res.removed)} old cache folder(s), freed {format_bytes(res.freed_bytes)}.")
        elif res.skipped:
            self.toast(res.skipped[0][1])
        self.refresh_all()
        return GLib.SOURCE_REMOVE

    # --- Hardware Detection & Tuning ---

    def scan_hardware_async(self) -> None:
        fallback_res = self._detect_gdk_resolution()

        def _worker() -> None:
            profile = host.detect_host_hardware(fallback_resolution=fallback_res)
            power_prof = host.query_power_profile()
            GLib.idle_add(self._apply_hardware_profile, profile, power_prof)

        threading.Thread(target=_worker, name="scan-hardware", daemon=True).start()

    def _detect_gdk_resolution(self) -> str:
        display = Gdk.Display.get_default()
        if display is None:
            return ""
        monitors = display.get_monitors()
        if monitors.get_n_items() <= 0:
            return ""
        mon = monitors.get_item(0)
        if mon is None:
            return ""
        geo = mon.get_geometry()
        scale = mon.get_scale_factor() or 1
        return f"{geo.width * scale}x{geo.height * scale}"

    def _apply_hardware_profile(self, profile: HardwareProfile, power_prof: str = "") -> bool:
        self._hw_profile = profile
        self._power_profile = power_prof
        self._benchmark.update_hardware(profile)
        self._hardware.update_power_profile(power_prof)
        short_gpu = profile.gpu.model.replace("AMD Radeon ", "").replace("NVIDIA GeForce ", "")
        if short_gpu:
            self.header_gpu_badge.set_label(short_gpu)
            self.header_gpu_badge.set_visible(True)
        self._refresh_hardware_recommendations()
        return GLib.SOURCE_REMOVE

    def _refresh_hardware_recommendations(self) -> None:
        if self._hw_profile is None:
            return
        if self._doc is not None and self._doc.is_larp:
            plan = generate_larp_recommendations(
                self._hw_profile,
                self._doc,
                power_profile=self._power_profile,
            )
        else:
            plan = generate_recommendations(self._hw_profile, self._doc)
        declined = self._cfg.declined_hardware_signature == self._hw_profile.signature
        self._hardware.update_plan(plan, self._settings.display_settings, declined=declined)

    def _apply_hardware_recommendations(self, edits: dict[str, str]) -> None:
        if self._repo is None or self._doc is None:
            return
        if self._doc.is_larp:
            larp_edits: dict[tuple[str, str], str | None] = {}
            conf_keys = {"CONSOLE", "STREAM_BUDGET", "FRAME_RATE"}
            for k, v in edits.items():
                if k in conf_keys:
                    larp_edits[("conf_file", k)] = v
                else:
                    larp_edits[("play_script", k)] = v
            self._save_larp_edits(larp_edits)
            return
        self._save_run_conf_edits({k: v for k, v in edits.items()})

    def _decline_hardware_recommendations(self) -> None:
        if self._hw_profile is None:
            return
        self._cfg.declined_hardware_signature = self._hw_profile.signature
        try:
            self._cfg.save()
        except OSError:
            pass
        self._refresh_hardware_recommendations()
        self.toast("Kept your current configuration.")

    def _set_performance_power_profile(self) -> None:
        def _worker() -> None:
            ok, msg = host.set_power_profile("performance")
            pp = host.query_power_profile()
            GLib.idle_add(self._after_power_profile_set, ok, msg, pp)

        threading.Thread(target=_worker, name="set-power-profile", daemon=True).start()

    def _after_power_profile_set(self, ok: bool, msg: str, pp: str) -> bool:
        self.toast(msg)
        if pp:
            self._power_profile = pp
            self._hardware.update_power_profile(pp)
            self._refresh_hardware_recommendations()
        return GLib.SOURCE_REMOVE

    def _hardware_summary(self) -> list[tuple[str, str]]:
        hw = self._hw_profile
        if hw is None:
            return []
        return [
            ("GPU", f"{hw.gpu.model} ({hw.gpu.vram_gb_label}, ReBAR: {hw.gpu.rebar.value})"),
            ("Driver", f"{hw.gpu.driver} {hw.gpu.driver_version}".strip()),
            ("CPU", f"{hw.cpu.model} ({hw.cpu.physical_cores}c/{hw.cpu.logical_threads}t)"),
            ("RAM", hw.ram_gb_label),
            ("Display", hw.display_resolution or "unknown"),
        ]

    # --- Diagnostic Report ---

    def create_diagnostic_report(self) -> None:
        repo = self._repo
        readiness_lines = (
            [f"[{item.status.value}] {item.title}: {item.summary}" for item in self._readiness.items]
            if self._readiness is not None
            else []
        )
        wrapper = ""
        if self._gamescope.options.enabled:
            wrapper = describe_command([*self._gamescope_argv(), "./play-lalarp.sh"])
        live_log = self._dashboard.get_log_text()
        hardware = self._hardware_summary()
        if self._gamescope.options.enabled:
            hardware.append(("Gamescope", "on"))
        self._dashboard.set_report_busy(True)

        def _worker() -> None:
            name = report_filename()
            try:
                report = collect_report(
                    repo,
                    runner=host.diagnostic_runner,
                    launcher_version=config.VERSION,
                    in_flatpak=host.in_flatpak(),
                    hardware_summary=hardware,
                    readiness_lines=readiness_lines,
                    gamescope_command=wrapper,
                    live_log=live_log,
                )
                out_dir = resolve_layout(repo).diagnostics_dir if repo is not None else Path.home()
                path = write_report(report, out_dir, name)
                GLib.idle_add(self._after_report, repo, report, path, "")
            except Exception as exc:  # noqa: BLE001
                log.exception("diagnostic report failed")
                GLib.idle_add(self._after_report, repo, None, None, str(exc))

        threading.Thread(target=_worker, name="diagnostic-report", daemon=True).start()

    def _after_report(
        self,
        repo: Path | None,
        report: DiagnosticReport | None,
        path: Path | None,
        error: str,
    ) -> bool:
        self._dashboard.set_report_busy(False)
        if report is None or path is None:
            self.toast(f"Could not create the report: {error}")
            return GLib.SOURCE_REMOVE
        text = report.text

        def _copy() -> None:
            display = Gdk.Display.get_default()
            if display is not None:
                display.get_clipboard().set(text)

        dialogs.show_diagnostic_report_dialog(
            self,
            report_path=path,
            highlights=report.highlights,
            on_copy=_copy,
        )
        return GLib.SOURCE_REMOVE
