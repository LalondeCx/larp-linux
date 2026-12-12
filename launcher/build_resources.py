#!/usr/bin/env python3
"""Compile GResource bundle and GSettings schemas for host Python execution."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

APP_ID = "io.github.tim_van_oudheusden.Xmemlauncher"
PREFIX_PATH = "/io/github/tim_van_oudheusden/Xmemlauncher"
VERSION = "0.3.0"


def _render(src: Path, dst: Path) -> None:
    text = src.read_text(encoding="utf-8")
    rendered = (
        text.replace("@APP_ID@", APP_ID)
        .replace("@PREFIX_PATH@", PREFIX_PATH)
        .replace("@VERSION@", VERSION)
    )
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(rendered, encoding="utf-8")


def main() -> None:
    root = Path(__file__).resolve().parent
    data_dir = root / "data"
    out_dir = root / "victory_launcher"
    schemas_dir = out_dir / "schemas"
    schemas_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="xmemlauncher-res-") as tmp:
        stage = Path(tmp)
        ui_stage = stage / "ui"
        ui_stage.mkdir(parents=True)

        shutil.copy2(data_dir / "ui" / "window.ui", ui_stage / "window.ui")
        shutil.copy2(data_dir / "ui" / "shortcuts-dialog.ui", ui_stage / "shortcuts-dialog.ui")
        _render(data_dir / "ui" / "style.css.txt", ui_stage / "style.css")
        icons_stage = stage / "icons"
        icons_stage.mkdir(parents=True, exist_ok=True)
        _render(data_dir / "icons" / "app-icon.svg.txt", icons_stage / f"{APP_ID}.svg")
        _render(data_dir / "icons" / "app-icon-symbolic.svg.txt", icons_stage / f"{APP_ID}-symbolic.svg")
        _render(data_dir / "metainfo.xml.txt", stage / f"{APP_ID}.metainfo.xml")
        _render(data_dir / "gresource.xml.txt", stage / "gresource.xml")

        subprocess.run(
            [
                "glib-compile-resources",
                "--sourcedir",
                str(stage),
                "--target",
                str(out_dir / "xmemlauncher.gresource"),
                str(stage / "gresource.xml"),
            ],
            check=True,
        )

        gschema = schemas_dir / f"{APP_ID}.gschema.xml"
        _render(data_dir / "gschema.xml.txt", gschema)
        subprocess.run(["glib-compile-schemas", str(schemas_dir)], check=True)
        print("Built:", out_dir / "xmemlauncher.gresource")
        print("Built:", schemas_dir / "gschemas.compiled")


if __name__ == "__main__":
    main()
