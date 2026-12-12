"""Adw.Application bootstrap for LaLarp Launcher."""

from __future__ import annotations

import logging
import os
import signal
import sys
from collections.abc import Sequence

from victory_launcher import config
from victory_launcher.core.cli import is_direct_play_invocation, run_direct_play


def _create_application():
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")

    from gi.repository import Adw, Gdk, Gio, GLib, Gtk

    class VictoryLauncherApplication(Adw.Application):
        """Single-window GNOME/Libadwaita desktop launcher for LaLarp."""

        def __init__(self) -> None:
            GLib.set_application_name("LaLarp")
            super().__init__(
                application_id=config.APP_ID,
                flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
                resource_base_path=config.PREFIX,
            )
            self._smoke = False
            self.add_main_option(
                "play",
                ord("p"),
                GLib.OptionFlags.NONE,
                GLib.OptionArg.NONE,
                "Immediately boot the game without opening the launcher window",
                None,
            )
            self.add_main_option(
                "run-stale",
                0,
                GLib.OptionFlags.NONE,
                GLib.OptionArg.NONE,
                "With --play, start an older victory.exe build (RUN_STALE=1)",
                None,
            )
            self.add_main_option(
                "no-gamescope",
                0,
                GLib.OptionFlags.NONE,
                GLib.OptionArg.NONE,
                "With --play, bypass saved Gamescope wrapper settings",
                None,
            )
            self.add_main_option(
                "repo",
                0,
                GLib.OptionFlags.NONE,
                GLib.OptionArg.STRING,
                "With --play, override the saved VIctory-xmem repository folder",
                "PATH",
            )
            self.add_main_option(
                "dry-run",
                0,
                GLib.OptionFlags.NONE,
                GLib.OptionArg.NONE,
                "With --play, print the resolved host command and exit",
                None,
            )
            self.add_main_option(
                "smoke",
                0,
                GLib.OptionFlags.HIDDEN,
                GLib.OptionArg.NONE,
                "Map window briefly and exit (for packaging verification)",
                None,
            )

        def do_handle_local_options(self, options: GLib.VariantDict) -> int:
            self._smoke = options.contains("smoke")
            return -1

        def do_startup(self) -> None:
            Adw.Application.do_startup(self)
            # LaLarp's "Dusk" theme is designed dark-first; a desktop forced to light still wins.
            Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.PREFER_DARK)
            display = Gdk.Display.get_default()
            if display is not None:
                theme = Gtk.IconTheme.get_for_display(display)
                theme.add_resource_path(f"{config.PREFIX}/icons")
                Gtk.Window.set_default_icon_name(config.APP_ID)
            self._add_actions()

        def _load_state_settings(self) -> Gio.Settings | None:
            schema_id = f"{config.APP_ID}.State"
            if (config.SCHEMADIR / "gschemas.compiled").is_file():
                src = Gio.SettingsSchemaSource.new_from_directory(
                    str(config.SCHEMADIR),
                    Gio.SettingsSchemaSource.get_default(),
                    False,
                )
                schema = src.lookup(schema_id, True)
                if schema is not None:
                    return Gio.Settings.new_full(schema, None, None)
            source = Gio.SettingsSchemaSource.get_default()
            if source is not None and source.lookup(schema_id, True) is not None:
                return Gio.Settings.new(schema_id)
            return None

        def do_activate(self) -> None:
            win = self.props.active_window
            if win is None:
                from victory_launcher.ui.window import VictoryLauncherWindow

                win = VictoryLauncherWindow(application=self, state=self._load_state_settings())
                win.connect("map", self._on_first_map)
            win.present()

        def _on_first_map(self, window: Adw.ApplicationWindow) -> None:
            window.disconnect_by_func(self._on_first_map)
            if self._smoke:
                GLib.timeout_add(400, self.quit)
                return
            window.start_background_services()  # type: ignore[attr-defined]

        def _add_actions(self) -> None:
            for name, cb, accels in (
                ("quit", self.quit, ["<Control>q"]),
                ("about", self._show_about, []),
                ("shortcuts", self._show_shortcuts, ["<Control>question"]),
            ):
                action = Gio.SimpleAction(name=name)
                action.connect("activate", lambda _a, _p, fn=cb: fn())
                self.add_action(action)
                if accels:
                    self.set_accels_for_action(f"app.{name}", accels)

            self.set_accels_for_action("win.refresh", ["<Control>r"])
            self.set_accels_for_action("win.toggle-play", ["<Control>p"])
            self.set_accels_for_action("win.open-benchmarks", ["<Control>b"])
            self.set_accels_for_action("win.search-settings", ["<Control>f"])

        def _show_shortcuts(self) -> None:
            builder = Gtk.Builder.new_from_resource(f"{config.PREFIX}/shortcuts-dialog.ui")
            dlg = builder.get_object("shortcuts_dialog")
            if dlg is not None:
                dlg.present(self.props.active_window)

        def _show_about(self) -> None:
            about = Adw.AboutDialog.new_from_appdata(
                f"{config.PREFIX}/{config.APP_ID}.metainfo.xml",
                config.VERSION,
            )
            about.set_application_name("LaLarp")
            about.set_application_icon(config.APP_ID)
            about.set_developers(["LarpPatched / LaLarp contributors"])
            about.set_copyright("© 2026 LaLarp / LarpPatched contributors")
            about.present(self.props.active_window)

    if config.GRESOURCE_PATH.is_file():
        Gio.resources_register(Gio.Resource.load(str(config.GRESOURCE_PATH)))
    return VictoryLauncherApplication()


def main(argv: Sequence[str] | None = None) -> int:
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    args = list(sys.argv if argv is None else argv)
    if is_direct_play_invocation(args[1:]):
        return run_direct_play(args[1:])

    logging.basicConfig(
        format="%(name)s: %(message)s",
        level=logging.DEBUG if os.environ.get("G_MESSAGES_DEBUG") else logging.WARNING,
    )
    return _create_application().run(args)
