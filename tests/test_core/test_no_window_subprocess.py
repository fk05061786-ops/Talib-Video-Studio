"""Bug 1 regression tests: no console windows from the windowed EXE.

The packaged app has no console, so every ffmpeg/ffprobe child spawned
without CREATE_NO_WINDOW flashes a black console window (reported on
every scrub/seek). Every subprocess spawn under ``src`` must therefore
pass ``creationflags=no_window_creationflags()``. The AST scan fails if
a future call site forgets the flag.
"""

import ast
import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from src.core.ffmpeg_runner import no_window_creationflags

SRC_DIR = Path(__file__).resolve().parents[2] / "src"
SPAWN_ATTRS = {"run", "Popen", "call", "check_output", "check_call"}


class TestNoWindowHelper(unittest.TestCase):
    def test_helper_value(self):
        if os.name == "nt":
            self.assertEqual(
                no_window_creationflags(), subprocess.CREATE_NO_WINDOW
            )
            self.assertEqual(subprocess.CREATE_NO_WINDOW, 0x08000000)
        else:
            self.assertEqual(no_window_creationflags(), 0)


class TestEverySpawnPassesCreationflags(unittest.TestCase):
    def test_ast_scan_src(self):
        offenders = []
        checked = 0
        for path in sorted(SRC_DIR.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                if not (
                    isinstance(func, ast.Attribute)
                    and func.attr in SPAWN_ATTRS
                    and isinstance(func.value, ast.Name)
                    and func.value.id == "subprocess"
                ):
                    continue
                checked += 1
                keywords = {kw.arg for kw in node.keywords}
                if "creationflags" not in keywords:
                    offenders.append(f"{path.relative_to(SRC_DIR)}:{node.lineno}")
        self.assertGreaterEqual(checked, 10)
        self.assertEqual(offenders, [])


class TestMediaProbePassesFlag(unittest.TestCase):
    def test_has_audio_spawns_without_window(self):
        from src.core import media_probe

        media_probe._has_audio_cached.cache_clear()
        seen = {}

        def fake_run(*args, **kwargs):
            seen.update(kwargs)
            return mock.Mock(returncode=0, stdout="1\n")

        with mock.patch.object(media_probe.subprocess, "run", fake_run):
            self.assertTrue(
                media_probe.has_audio("C:/nonexistent/clip.mp4", "ffprobe")
            )
        if os.name == "nt":
            self.assertEqual(
                seen.get("creationflags"), subprocess.CREATE_NO_WINDOW
            )


if __name__ == "__main__":
    unittest.main()
