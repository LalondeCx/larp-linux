"""Unit tests for LarpPatched workspace layout, log parsing, and host UI assets."""

from __future__ import annotations

import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from victory_launcher import config
from victory_launcher.core.benchmark import (
    BenchmarkConfig,
    BenchmarkProfile,
    build_benchmark_command,
    parse_bench_dir_line,
    parse_stats_frame_line,
    summarize_my_config,
)
from victory_launcher.core.commands import build_script_command, run_script_command
from victory_launcher.core.larp_layout import is_larp_workspace, read_build_version, resolve_layout
from victory_launcher.core.launcher_config import validate_repo_dir
from victory_launcher.core.run_conf import RunConfDocument


class LarpWorkspaceTests(unittest.TestCase):
    def test_parses_larp_gpu_host_frame_log_line(self) -> None:
        line = (
            "2026-12-12T05:12:17.043641Z  INFO larp_gpu::host: 49.7 fps, 20.1 ms/frame "
            "(1.9 ms preparing: copies 0.1 ms 0.5 MB; 12.4 ms on the GPU; 0.0 ms copying back 0.0 MB), "
            "6412 draws/frame; dropped per frame: 0 without a host pipeline (0 being made), 0 indirect executions"
        )
        parsed = parse_stats_frame_line(line)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        epoch, sample = parsed
        self.assertIsNotNone(epoch)
        self.assertAlmostEqual(sample.fps, 49.7)
        self.assertAlmostEqual(sample.frame_ms, 20.1)
        self.assertAlmostEqual(sample.preparing_ms, 1.9)
        self.assertAlmostEqual(sample.copy_ms, 0.1)
        self.assertAlmostEqual(sample.gpu_wait_ms, 12.4)
        self.assertAlmostEqual(sample.draws, 6412.0)

    def test_synthetic_larp_workspace_commands_and_conf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "lalarp-scan" / "scripts" / "linux").mkdir(parents=True)
            (root / "lalarp-scan" / "scripts" / "linux" / "larp.sh").write_text("#!/bin/bash\n", encoding="utf-8")
            (root / "lalarp-scan" / "scripts" / "linux" / "build.sh").write_text("#!/bin/bash\n", encoding="utf-8")
            (root / "Larp-amd-pr4" / "cache").mkdir(parents=True)
            (root / "tools").mkdir()
            (root / "tools" / "bench-run.sh").write_text("#!/bin/bash\n", encoding="utf-8")
            conf = root / "test-play.conf"
            conf.write_text(f'LARP_DIR="{root / "Larp-amd-pr4"}"\nTITLE_EXE="/games/title.exe"\n', encoding="utf-8")
            (root / "play-lalarp.sh").write_text(
                f'export LARP_CONF="{conf}"\nexec "$HOME/lalarp-scan/scripts/linux/larp.sh" play \\\n'
                '    TRANSFER_QUEUE=1 LARP_RESOLUTION=2560x1440 LARP_UPSCALER=fsr LARP_UPSCALER_SCALE=0.77\n',
                encoding="utf-8",
            )

            self.assertTrue(is_larp_workspace(root))
            ok, _ = validate_repo_dir(root)
            self.assertTrue(ok)
            layout = resolve_layout(root)
            self.assertEqual(layout.runtime_dir, root / "Larp-amd-pr4")
            self.assertEqual(layout.conf_file, conf)

            doc = RunConfDocument.load(root)
            self.assertTrue(doc.is_larp)
            self.assertEqual(doc.explicit.get("VICTORY_OUTPUT"), "2560x1440")
            self.assertEqual(doc.explicit.get("VICTORY_FSR"), "ultra-quality")
            self.assertFalse(doc.save_changes({"VICTORY_FSR": "balanced"}))
            self.assertFalse((root / "run.conf").exists())
            summary = summarize_my_config(doc)
            self.assertEqual(summary.resolution, "2560×1440")
            self.assertEqual(summary.upscaler, "FSR Ultra Quality 0.77×")

            play_cmd = run_script_command(root, "play")
            self.assertIn(str(root / "play-lalarp.sh"), play_cmd.argv)

            build_cmd = build_script_command(root)
            self.assertIn("--install", build_cmd.argv)

            bench_cmd = build_benchmark_command(
                root,
                BenchmarkConfig(profile=BenchmarkProfile.BUILDWATCH, ray_tracing=False, route="downtown", minutes=2),
            )
            self.assertIn(str(root / "tools" / "bench-run.sh"), bench_cmd.argv)
            self.assertEqual(bench_cmd.argv[-1], "nort")
            self.assertEqual(bench_cmd.env["BENCH_PROFILE"], "buildwatch")
            self.assertEqual(bench_cmd.env["LARP_BENCH_ROUTE"], "downtown")
            self.assertEqual(bench_cmd.env["LARP_BENCH_MINUTES"], "2")

            self.assertEqual(
                parse_bench_dir_line("Benchmark (LaLarp): Results: /tmp/b1"),
                Path("/tmp/b1"),
            )

    def test_host_ui_xml_and_compiled_resources_exist(self) -> None:
        launcher_root = Path(__file__).resolve().parents[1]
        for ui_file in ("window.ui", "shortcuts-dialog.ui"):
            p = launcher_root / "data" / "ui" / ui_file
            self.assertTrue(p.is_file(), f"Missing {p}")
            ET.fromstring(p.read_text(encoding="utf-8"))
        self.assertTrue(config.GRESOURCE_PATH.is_file(), f"Missing {config.GRESOURCE_PATH}")
        self.assertTrue((config.SCHEMADIR / "gschemas.compiled").is_file())

    def test_workspace_version_file_and_reader(self) -> None:
        workspace_root = Path(__file__).resolve().parents[2]
        self.assertTrue((workspace_root / "VERSION").is_file())
        ver = read_build_version(workspace_root)
        self.assertTrue(ver.startswith("v0."), f"Unexpected version: {ver!r}")


if __name__ == "__main__":
    unittest.main()
