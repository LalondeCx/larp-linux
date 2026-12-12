"""Writing launch-switch edits back into play-lalarp.sh."""

from __future__ import annotations

import unittest

from victory_launcher.core.larp_config import apply_play_script_edits

_SCRIPT = """#!/bin/bash
export MANGOHUD=1
#exec "$HOME/old/scripts/linux/larp.sh" play \\
exec "$HOME/Projects/LarpPatched/lalarp-scan/scripts/linux/larp.sh" play \\
    TRANSFER_QUEUE=1 LARP_RESOLUTION=2560x1440 LARP_FRAME_RATE=60 \\
    LARP_UPSCALER=fsr LARP_UPSCALER_SCALE=0.77
"""


class PlayScriptEditTests(unittest.TestCase):
    def test_switch_edit_with_quoted_larp_sh_path(self) -> None:
        out = apply_play_script_edits(_SCRIPT, switch_updates={"LARP_FRAME_RATE": "40", "TRANSFER_QUEUE": "0"})
        self.assertIn("LARP_FRAME_RATE=40", out)
        self.assertIn("TRANSFER_QUEUE=0", out)
        self.assertNotIn("LARP_FRAME_RATE=60", out)
        self.assertIn('#exec "$HOME/old/scripts/linux/larp.sh" play \\', out)
        self.assertIn('exec "$HOME/Projects/LarpPatched/lalarp-scan/scripts/linux/larp.sh" play \\', out)
        self.assertIn("LARP_UPSCALER_SCALE=0.77", out)

    def test_switch_edit_with_unquoted_path(self) -> None:
        src = "exec /opt/larp/scripts/linux/larp.sh play LARP_FRAME_RATE=60\n"
        out = apply_play_script_edits(src, switch_updates={"LARP_FRAME_RATE": "30"})
        self.assertIn("LARP_FRAME_RATE=30", out)


if __name__ == "__main__":
    unittest.main()
