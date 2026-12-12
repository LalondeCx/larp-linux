"""Tests for victory_launcher.core.workspace (VERSION policy, notes, merge queue, backups, mods)."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path

from victory_launcher.core.workspace import (
    bump_version,
    bumped_semver,
    create_save_backup,
    inspect_workspace,
    list_backups,
    parse_merge_queue,
    read_build_record,
    valid_backup_label,
)

QUEUE = """# Marked for merge and test. Local only

| Item | Source | What | Merge note | Status |
|---|---|---|---|---|
| c726e095 | larpcity | perf: cache | clean | tested 12-11: ran clean |
| d6310f96 | larpcity | perf: retain | clean | dropped: already in our tree |
| pool | vodka | outlines | hunks | installed; INACTIVE here |
| abc1234 | larpcity | new thing | clean | |

## From the PR scan: declined by the user

| PR | What | Merge note |
|---|---|---|
| larpcity #2112 | perf: batch transitions | clean |
"""


class WorkspaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_bumped_semver(self) -> None:
        self.assertEqual(bumped_semver("0.1.0", "patch"), "0.1.1")
        self.assertEqual(bumped_semver("v0.1.4", "minor"), "0.2.0")
        self.assertEqual(bumped_semver("0.9.3", "major"), "1.0.0")
        with self.assertRaises(ValueError):
            bumped_semver("0.1", "patch")
        with self.assertRaises(ValueError):
            bumped_semver("0.1.0", "huge")

    def test_bump_version_writes_file(self) -> None:
        (self.root / "VERSION").write_text("0.1.0\n")
        self.assertEqual(bump_version(self.root, "patch"), ("0.1.0", "0.1.1"))
        self.assertEqual((self.root / "VERSION").read_text(), "0.1.1\n")

    def test_build_record(self) -> None:
        p = self.root / "BUILD.txt"
        p.write_text(
            "v0.1.0 — larp.exe built 2026-12-12 from lalarp-scan branch local/bench-launcher, "
            "commit 1d464035 (Windows x64, MSVC)\n"
        )
        rec = read_build_record(p)
        self.assertEqual((rec.version, rec.commit, rec.branch, rec.built_on),
                         ("0.1.0", "1d464035", "local/bench-launcher", "2026-12-12"))
        self.assertEqual(read_build_record(self.root / "missing").raw, "")

    def test_merge_queue_states(self) -> None:
        p = self.root / "q.md"
        p.write_text(QUEUE)
        states = [(q.item, q.state) for q in parse_merge_queue(p)]
        self.assertEqual(
            states,
            [
                ("c726e095", "tested"),
                ("d6310f96", "dropped"),
                ("pool", "inactive"),
                ("abc1234", "queued"),
                ("larpcity #2112", "declined"),
            ],
        )

    def test_backup_never_overwrites(self) -> None:
        runtime = self.root / "Larp-amd-pr4"
        (runtime / "data" / "7952987A").mkdir(parents=True)
        (runtime / "data" / "7952987A" / "save.bin").write_bytes(b"x" * 10)
        dest = create_save_backup(self.root, runtime, "pre-test", today=date(2026, 12, 12))
        self.assertEqual(dest.name, "pre-test-2026-12-12")
        self.assertTrue((dest / "data" / "7952987A" / "save.bin").is_file())
        with self.assertRaises(FileExistsError):
            create_save_backup(self.root, runtime, "pre-test", today=date(2026, 12, 12))
        with self.assertRaises(ValueError):
            create_save_backup(self.root, runtime, "../escape", today=date(2026, 12, 12))
        backups = list_backups(self.root)
        self.assertEqual(len(backups), 1)
        self.assertTrue(backups[0].has_saves)
        self.assertEqual(backups[0].when, "2026-12-12")
        self.assertEqual(backups[0].size_bytes, 10)

    def test_valid_backup_label(self) -> None:
        self.assertTrue(valid_backup_label("pre-bench_2"))
        self.assertFalse(valid_backup_label(""))
        self.assertFalse(valid_backup_label("a/b"))
        self.assertFalse(valid_backup_label(".hidden"))

    def test_inspect_workspace(self) -> None:
        (self.root / "VERSION").write_text("0.1.0\n")
        maint = self.root / "maintenance"
        maint.mkdir()
        (maint / "RESTORE-x.md").write_text("# X build (local/x @ 1d464035), installed 2026-12-12\n")
        (maint / "PATCHES.md").write_text("# What this fork carries\n")
        (maint / "MERGE-QUEUE.md").write_text(QUEUE)
        (maint / "upstream-status.sh").write_text("#!/bin/bash\n")
        mod = self.root / "mods" / "discord_rpc"
        mod.mkdir(parents=True)
        (mod / "README.md").write_text("# Some Discord Rich Presence (`discord_rpc`)\n")
        (mod / "build-linux.sh").write_text("")
        build = self.root / "BUILD.txt"
        build.write_text("v0.1.0 — larp.exe built 2026-12-12 from lalarp-scan branch b, commit 1d464035\n")
        snap = inspect_workspace(self.root, build)
        self.assertTrue(snap.version_matches_build)
        (self.root / "VERSION").write_text("0.1.3\n")
        self.assertTrue(inspect_workspace(self.root, build).version_matches_build)
        (self.root / "VERSION").write_text("0.2.0\n")
        self.assertFalse(inspect_workspace(self.root, build).version_matches_build)
        self.assertTrue(snap.has_upstream_script)
        self.assertEqual(len(snap.rollbacks), 1)
        self.assertEqual(snap.rollbacks[0].commit, "1d464035")
        self.assertEqual(snap.mods[0].title, "Discord Rich Presence")
        self.assertFalse(snap.mods[0].built)
        self.assertEqual(len(snap.queue), 5)


if __name__ == "__main__":
    unittest.main()
