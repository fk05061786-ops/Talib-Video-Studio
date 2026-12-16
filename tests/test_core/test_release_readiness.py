"""Release-readiness checks: dependency split, app advertisements, spec.

These guard the packaging cleanup where PyInstaller used to sit in the
runtime requirements and ``src.app.__all__`` advertised a ``settings``
module that does not exist.
"""

import re
import unittest
from pathlib import Path

import src.app

ROOT = Path(__file__).resolve().parents[2]


class TestRequirementsSplit(unittest.TestCase):
    def test_runtime_requirements_has_no_build_tools(self) -> None:
        text = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
        self.assertIn("pyside6", text)
        self.assertNotIn("pyinstaller", text)
        self.assertNotIn("pytest", text)

    def test_dev_requirements_has_build_tools_and_pins(self) -> None:
        text = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
        lowered = text.lower()
        self.assertIn("pyinstaller", lowered)
        self.assertIn("pytest", lowered)
        self.assertIn("-r requirements.txt", lowered)
        # Clean constraints, not bare names.
        self.assertRegex(text, r"(?i)pyinstaller>=")
        runtime = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertRegex(runtime, r"(?i)pyside6>=.*,<")


class TestAppAdvertisement(unittest.TestCase):
    def test_all_advertised_modules_exist(self) -> None:
        for name in src.app.__all__:
            module_file = ROOT / "src" / "app" / f"{name}.py"
            self.assertTrue(module_file.is_file(), f"src.app.{name} missing")

    def test_settings_not_advertised(self) -> None:
        self.assertNotIn("settings", src.app.__all__)


class TestSpecAndIgnore(unittest.TestCase):
    def test_spec_hiddenimports_sound(self) -> None:
        spec = (ROOT / "talib_video_studio.spec").read_text(encoding="utf-8")
        imports = re.findall(r'"(src\.[\w.]+)"', spec)
        self.assertEqual(len(imports), len(set(imports)), "duplicate hiddenimports")
        self.assertIn("src.app.startup", imports)

    def test_ffmpeg_binaries_ignored(self) -> None:
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("bin/*.exe", ignore)
        self.assertTrue((ROOT / "bin" / ".gitkeep").is_file())


if __name__ == "__main__":
    unittest.main()
