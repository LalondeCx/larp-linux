"""Tests for reading the real render pipeline of a benchmark run from its play.log."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from victory_launcher.core.benchmark import (
    RenderPipeline,
    find_run_play_log,
    parse_render_pipeline,
    upscaler_mode_for_ratio,
)

ESC = "\x1b"
LOG = f"""resolution     the title's output size this run: the title's own, its saved setting
{ESC}[2m2026-12-12T06:49:07Z{ESC}[0m INFO larp_gpu::dxgi: display: the mode reported to the title {ESC}[3mwidth{ESC}[0m=3840 {ESC}[3mheight{ESC}[0m=2160
2026-12-12T06:49:08Z INFO larp_gpu::host: swap chain: presenting to a window width=3840 height=2160 format=28 tearing=false buffers=3
2026-12-12T06:49:08Z INFO larp_gpu::host: swap chain: buffers made again for another size or format width=2560 height=1440 format=28 frame=2
2026-12-12T06:49:10Z INFO larp_gpu::fsr: FSR: the title's upscaler context made flags=0x29 max_render=1920x1088 max_upscale=3840x2160 headers="4.1.1" runs="4.1.2"
2026-12-12T06:49:10Z INFO larp_gpu::dlss: upscaler: the title made its FidelityFX context upscaler="FSR" flags=0x29 hdr=true max_render=1920x1088 max_upscale=3840x2160
2026-12-12T06:54:47Z INFO larp_gpu::bench: benchmark: done, closing folder=Z:\\x\\benchmark\\20261212-014902-rt-conf
2026-12-12T06:55:00Z INFO larp_gpu::fsr: FSR: the title's upscaler context made flags=0x29 max_render=640x360 max_upscale=1280x720 runs="9.9.9"
"""


class RenderPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_parses_what_the_game_rendered(self) -> None:
        log = self.root / "play.log"
        log.write_text(LOG)
        pipe = parse_render_pipeline(log)
        self.assertTrue(pipe.known)
        self.assertEqual(pipe.render, (1920, 1080))  # 1088 alignment folded back to the output's aspect
        self.assertEqual(pipe.output, (3840, 2160))
        self.assertEqual(pipe.present, (2560, 1440))
        self.assertEqual(pipe.version, "4.1.2")  # lines after "benchmark: done" are ignored
        self.assertEqual(pipe.upscaler_label, "FSR 4.1.2 Performance (2.0×)")
        self.assertEqual(pipe.chain_label, "1920×1080 → 3840×2160 → 2560×1440")
        self.assertIn("saved setting", pipe.source)

    def test_roundtrip_and_unknown(self) -> None:
        pipe = RenderPipeline("FSR", "4.1.2", (1920, 1080), (3840, 2160), (2560, 1440), "x")
        self.assertEqual(RenderPipeline.from_dict(pipe.to_dict()), pipe)
        self.assertFalse(RenderPipeline.from_dict(None).known)
        self.assertEqual(RenderPipeline().upscaler_label, "")

    def test_mode_bands(self) -> None:
        self.assertEqual(upscaler_mode_for_ratio(1.0), "Native AA")
        self.assertEqual(upscaler_mode_for_ratio(1 / 0.77), "Ultra Quality")
        self.assertEqual(upscaler_mode_for_ratio(1.5), "Quality")
        self.assertEqual(upscaler_mode_for_ratio(1.7), "Balanced")
        self.assertEqual(upscaler_mode_for_ratio(2.0), "Performance")
        self.assertEqual(upscaler_mode_for_ratio(3.0), "Ultra Performance")

    def test_find_run_play_log(self) -> None:
        run_dir = self.root / "benchmark" / "20261212-014902-rt-conf"
        run_dir.mkdir(parents=True)
        logs = self.root / "logs"
        logs.mkdir()
        (logs / "play.log").write_text(LOG)
        self.assertEqual(find_run_play_log(run_dir, logs), logs / "play.log")
        other = self.root / "benchmark" / "20261212-000000-rt-conf"
        other.mkdir()
        self.assertIsNone(find_run_play_log(other, logs))
        (run_dir / "play.log").write_text(LOG)
        self.assertEqual(find_run_play_log(run_dir, logs), run_dir / "play.log")


if __name__ == "__main__":
    unittest.main()
