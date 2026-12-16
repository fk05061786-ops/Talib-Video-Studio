"""Premiere Pro UI Phase 4: Lumetri Color sections, real Effect
Controls panel wired to render/clip state, token-only QSS polish
(PLAN Step 4.1 complete + Step 4.2 fragment/G13).

Renderer consumption is asserted on the real ffmpeg command string
(chromakey/drawtext/eq/volume/fade chains), panel edits on the real
emitted dicts, and timeline persistence through update_clip + undo.
"""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from src.core.grading import GradeSettings
from src.core.sequence_renderer import build_sequence_command, normalize_clips
from src.ui.colors import expand

ROOT = Path(__file__).resolve().parents[2]

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt, qInstallMessageHandler
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDockWidget

    HAS_QT = True
except Exception:  # pragma: no cover - environment without Qt
    HAS_QT = False


def _expanded_sheet() -> str:
    text = (ROOT / "src" / "ui" / "theme.qss").read_text(encoding="utf-8")
    for placeholder, name in (
        ("__SPIN_UP__", "spin_up.png"),
        ("__SPIN_DOWN__", "spin_down.png"),
    ):
        asset = (ROOT / "src" / "ui" / "assets" / name).as_posix()
        text = text.replace(placeholder, asset)
    return expand(text)


class TestPhase4Core(unittest.TestCase):
    def test_grade_has_exactly_six_fields_no_creative(self):
        # D2 lock: the engine grade has no Creative-style parameter,
        # so the Color panel must not grow a Creative section.
        self.assertEqual(
            set(GradeSettings().to_dict()),
            {
                "brightness",
                "contrast",
                "saturation",
                "vibrance",
                "warmth",
                "tint",
            },
        )

    @unittest.skipUnless(
        shutil.which("ffmpeg"), "ffmpeg not installed on PATH"
    )
    def test_renderer_consumes_effect_control_keys(self):
        # A real audio-bearing clip: volume/fade chains only appear
        # when the source actually has an audio stream.
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "clip.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "lavfi",
                    "-i", "testsrc=duration=2:size=64x48:rate=10",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                    "-c:v", "libx264", "-preset", "ultrafast",
                    "-c:a", "aac", "-shortest", str(source),
                ],
                capture_output=True,
                check=True,
            )
            clip = {
                "id": "fx",
                "name": "a.mp4",
                "path": str(source),
                "start": 0,
                "duration": 2000,
                "track_index": 0,
                "in_point_ms": 0,
                "out_point_ms": 2000,
                "speed": 1.0,
                "opacity": 0.8,
                "fade_in_ms": 400,
                "fade_out_ms": 300,
                "volume": 0.5,
                "chroma": {
                    "enabled": True,
                    "color": "green",
                    "similarity": 0.3,
                    "blend": 0.1,
                },
                "text_style": {
                    "text": "Hello",
                    "size": 40,
                    "position": "bottom",
                },
                "grade": {"brightness": 0.3, "contrast": 1.2},
            }
            usable, _ = normalize_clips([clip])
            command, _duration = build_sequence_command(
                usable,
                "out.mp4",
                fps=10,
                resolution="64x48",
                # The exporter builds this map via media_probe.has_audio;
                # build_sequence_command itself never probes.
                audio_clips={"fx": True},
            )
        chain = " ".join(command)
        self.assertIn("chromakey=", chain)
        self.assertIn("drawtext=", chain)
        self.assertIn("Hello", chain)
        self.assertIn("eq=", chain)
        self.assertIn("volume=", chain)
        # Clip fade_in_ms feeds the renderer's audio fades.
        self.assertIn("afade=t=in", chain)


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestPhase4Widgets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def _close(self, widget):
        widget.close()
        widget.deleteLater()
        self.app.processEvents()

    def _color_panel(self):
        from src.ui.panels.workspace import ColorPanel

        panel = ColorPanel()
        panel.resize(420, 520)
        panel.show()
        self.app.processEvents()
        return panel

    def _effect_panel(self):
        from src.ui.panels.workspace import EffectControlsPanel

        panel = EffectControlsPanel()
        panel.resize(420, 640)
        panel.show()
        self.app.processEvents()
        return panel

    @staticmethod
    def _full_clip():
        return {
            "id": "fx1",
            "name": "a.mp4",
            "path": "/tmp/a.mp4",
            "start": 1000,
            "duration": 6000,
            "track_index": 1,
            "in_point_ms": 500,
            "out_point_ms": 5500,
            "speed": 2.0,
            "opacity": 0.8,
            "fade_in_ms": 250,
            "fade_out_ms": 750,
            "volume": 0.5,
            "chroma": {
                "enabled": True,
                "color": "blue",
                "similarity": 0.35,
                "blend": 0.12,
            },
            "text_style": {"text": "Hello", "size": 40, "position": "bottom"},
            "grade": {"brightness": 0.4, "contrast": 1.3},
        }

    # -- Step 4.1 Lumetri Color sections ------------------------------

    def test_color_sections_collapse(self):
        panel = self._color_panel()
        try:
            self.assertTrue(panel._basic_header.isChecked())
            self.assertTrue(panel._lut_header.isChecked())
            # Regression (GUI probe): headers must paint their text,
            # not render as bare arrows (ToolButtonIconOnly default).
            self.assertEqual(panel._basic_header.text(), "Basic Correction")
            self.assertEqual(panel._lut_header.text(), "LUT")
            self.assertGreater(panel._basic_header.sizeHint().width(), 80)
            self.assertTrue(panel._basic_body.isVisible())
            self.assertTrue(panel._lut_body.isVisible())

            panel._basic_header.click()
            panel._lut_header.click()
            self.app.processEvents()
            self.assertTrue(panel._basic_body.isHidden())
            self.assertTrue(panel._lut_body.isHidden())
            # Headers stay visible so the section can be reopened.
            self.assertTrue(panel._basic_header.isVisible())
        finally:
            self._close(panel)

    def test_color_slider_double_click_resets(self):
        panel = self._color_panel()
        try:
            seen = []
            panel.grade_changed.connect(seen.append)
            slider = panel._sliders["brightness"]
            slider.setValue(50)
            self.app.processEvents()
            self.assertEqual(seen[-1]["brightness"], 0.5)

            QTest.mouseDClick(slider, Qt.LeftButton)
            self.app.processEvents()
            self.assertEqual(slider.value(), 0)
            self.assertEqual(seen[-1]["brightness"], 0.0)
        finally:
            self._close(panel)

    def test_color_grade_values_unchanged(self):
        panel = self._color_panel()
        try:
            panel.set_grade({"brightness": 0.5, "contrast": 1.5})
            self.app.processEvents()
            self.assertEqual(panel._sliders["brightness"].value(), 50)
            self.assertEqual(panel._sliders["contrast"].value(), 150)
            self.assertEqual(panel._readouts["brightness"].text(), "0.50")
            self.assertEqual(panel._readouts["contrast"].text(), "1.50")

            seen = []
            panel.grade_changed.connect(seen.append)
            panel._sliders["saturation"].setValue(150)
            self.app.processEvents()
            self.assertEqual(seen[-1]["saturation"], 1.5)
        finally:
            self._close(panel)

    # -- Step 4.2 Effect Controls -------------------------------------

    def test_effect_controls_reflect_clip(self):
        panel = self._effect_panel()
        try:
            panel.set_clip(self._full_clip())
            self.app.processEvents()
            self.assertEqual(panel._speed.value(), 2.0)
            self.assertEqual(panel._in_point.value(), 500)
            self.assertEqual(panel._out_point.value(), 5500)
            self.assertEqual(panel._text_field.text(), "Hello")
            self.assertEqual(panel._text_size.value(), 40)
            self.assertEqual(panel._text_pos.currentText(), "Bottom")
            self.assertTrue(panel._text_toggle.isChecked())
            self.assertEqual(panel._chroma_color.currentText(), "blue")
            self.assertEqual(panel._chroma_sim.value(), 35)
            self.assertEqual(panel._chroma_blend.value(), 12)
            self.assertTrue(panel._chroma_toggle.isChecked())
            self.assertEqual(panel._grade_sliders["brightness"].value(), 40)
            self.assertEqual(panel._grade_sliders["contrast"].value(), 130)
            self.assertTrue(panel._grade_toggle.isChecked())
            self.assertEqual(panel._opacity.value(), 80)
            self.assertEqual(panel._fade_in.value(), 250)
            self.assertEqual(panel._fade_out.value(), 750)
            self.assertTrue(panel._fade_toggle.isChecked())
            self.assertEqual(panel._volume.value(), 50)
            self.assertTrue(panel._audio_toggle.isChecked())
        finally:
            self._close(panel)

    def test_effect_controls_apply_emits_genuine_keys(self):
        panel = self._effect_panel()
        try:
            panel.set_clip(
                {
                    "id": "fx2",
                    "name": "b.mp4",
                    "path": "",
                    "start": 0,
                    "duration": 4000,
                    "track_index": 0,
                    "in_point_ms": 0,
                    "out_point_ms": 4000,
                    "speed": 1.0,
                }
            )
            self.app.processEvents()
            # All groups start off for a plain clip.
            self.assertFalse(panel._text_toggle.isChecked())
            self.assertFalse(panel._grade_toggle.isChecked())
            self.assertFalse(panel._chroma_toggle.isChecked())

            panel._text_toggle.setChecked(True)
            panel._text_field.setText("Title")
            panel._text_size.setValue(36)
            panel._text_pos.setCurrentText("Top")
            panel._chroma_toggle.setChecked(True)
            panel._chroma_color.setCurrentText("green")
            panel._chroma_sim.setValue(30)
            panel._chroma_blend.setValue(10)
            panel._grade_toggle.setChecked(True)
            panel._grade_sliders["brightness"].setValue(25)
            panel._fade_toggle.setChecked(True)
            panel._opacity.setValue(60)
            panel._fade_in.setValue(200)
            panel._audio_toggle.setChecked(True)
            panel._volume.setValue(175)

            seen = []
            panel.properties_changed.connect(seen.append)
            panel._apply()
            self.app.processEvents()
            self.assertEqual(len(seen), 1)
            sent = seen[0]
            self.assertEqual(sent["id"], "fx2")
            self.assertEqual(sent["speed"], 1.0)
            self.assertEqual(
                sent["chroma"],
                {
                    "enabled": True,
                    "color": "green",
                    "similarity": 0.3,
                    "blend": 0.1,
                },
            )
            self.assertEqual(sent["text_style"]["text"], "Title")
            self.assertEqual(sent["text_style"]["size"], 36)
            self.assertEqual(sent["text_style"]["position"], "top")
            self.assertEqual(sent["grade"]["brightness"], 0.25)
            self.assertEqual(sent["opacity"], 0.6)
            self.assertEqual(sent["fade_in_ms"], 200)
            self.assertEqual(sent["fade_out_ms"], 0)
            self.assertEqual(sent["volume"], 1.75)
        finally:
            self._close(panel)

    def test_effect_controls_toggle_off_neutral(self):
        panel = self._effect_panel()
        try:
            panel.set_clip(self._full_clip())
            self.app.processEvents()
            for toggle in (
                panel._text_toggle,
                panel._chroma_toggle,
                panel._grade_toggle,
                panel._fade_toggle,
                panel._audio_toggle,
            ):
                toggle.setChecked(False)

            seen = []
            panel.properties_changed.connect(seen.append)
            panel._apply()
            self.app.processEvents()
            sent = seen[0]
            self.assertIsNone(sent["text_style"])
            self.assertIsNone(sent["grade"])
            self.assertFalse(sent["chroma"]["enabled"])
            self.assertEqual(sent["opacity"], 1.0)
            self.assertEqual(sent["fade_in_ms"], 0)
            self.assertEqual(sent["fade_out_ms"], 0)
            self.assertEqual(sent["volume"], 1.0)
        finally:
            self._close(panel)

    def test_properties_alias_and_minimal_compat(self):
        from src.ui.panels.workspace import (
            EffectControlsPanel,
            PropertiesPanel,
        )

        self.assertIs(PropertiesPanel, EffectControlsPanel)
        panel = PropertiesPanel()
        panel.show()
        try:
            seen = []
            panel.properties_changed.connect(seen.append)
            panel.set_clip(
                {
                    "id": "keep",
                    "start": 0,
                    "duration": 3000,
                    "track_index": 0,
                    "in_point_ms": 0,
                    "out_point_ms": 3000,
                    "speed": 1.0,
                }
            )
            panel._speed.setValue(1.5)
            panel._apply()
            self.app.processEvents()
            self.assertEqual(seen[0]["id"], "keep")
            self.assertEqual(seen[0]["speed"], 1.5)
        finally:
            self._close(panel)

    def test_timeline_update_clip_persists_and_undo(self):
        from src.ui.panels.timeline import TimelinePanel

        panel = TimelinePanel()
        panel.resize(1200, 420)
        panel.show()
        try:
            clip = {
                "id": "p4_clip",
                "name": "a.mp4",
                "path": "",
                "duration": 6000,
                "in_point_ms": 0,
                "out_point_ms": 6000,
                "speed": 1.0,
            }
            item = panel.add_clip_to_timeline(clip, 1, 0)
            self.assertIsNotNone(item)
            self.app.processEvents()

            ok = panel.update_clip(
                "p4_clip",
                {
                    "opacity": 0.7,
                    "fade_in_ms": 250,
                    "fade_out_ms": 500,
                    "volume": 1.5,
                    "chroma": {
                        "enabled": True,
                        "color": "green",
                        "similarity": 0.5,
                        "blend": 0.2,
                    },
                    "text_style": {
                        "text": "Hi",
                        "size": 30,
                        "position": "bottom",
                    },
                    "grade": {"brightness": 0.4},
                },
            )
            self.assertTrue(ok)
            self.app.processEvents()
            data = item.clip_data
            self.assertEqual(data["opacity"], 0.7)
            self.assertEqual(data["fade_in_ms"], 250)
            self.assertEqual(data["fade_out_ms"], 500)
            self.assertEqual(data["volume"], 1.5)
            self.assertTrue(data["chroma"]["enabled"])
            self.assertEqual(data["chroma"]["similarity"], 0.5)
            self.assertEqual(data["text_style"]["text"], "Hi")
            self.assertEqual(data["text_style"]["size"], 30)
            self.assertEqual(data["grade"]["brightness"], 0.4)

            self.assertTrue(panel.undo())
            self.app.processEvents()
            # Undo restores by rebuilding items: refetch, do not
            # trust the pre-undo item reference.
            restored_item = next(
                it for it in panel._clips
                if it.clip_data.get("id") == "p4_clip"
            )
            restored = restored_item.clip_data
            self.assertIsNone(restored.get("text_style"))
            self.assertIsNone(restored.get("grade"))
            self.assertEqual(restored.get("opacity", 1.0), 1.0)
            self.assertEqual(restored.get("volume", 1.0), 1.0)
        finally:
            self._close(panel)

    def test_workspace_source_token_clean(self):
        source = (
            ROOT / "src" / "ui" / "panels" / "workspace.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn("setStyleSheet", source)
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", source))

    def test_qss_zero_parse_warnings_phase4(self):
        from src.ui.panels.workspace import (
            ColorPanel,
            EffectControlsPanel,
            EffectsPanel,
        )

        messages = []

        def handler(message, *args, **kwargs):
            messages.append(str(message))

        previous = qInstallMessageHandler(handler)
        widgets = []
        try:
            self.app.setStyleSheet(_expanded_sheet())
            for panel in (EffectsPanel(), ColorPanel(), EffectControlsPanel()):
                panel.show()
                widgets.append(panel)
            self.app.processEvents()
        finally:
            qInstallMessageHandler(previous)
            self.app.setStyleSheet("")
            for widget in widgets:
                self._close(widget)
        warnings = [m for m in messages if "Could not parse stylesheet" in m]
        self.assertEqual(warnings, [])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestPhase4MainWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.main_window import MainWindow

        self.window = MainWindow(config={})
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window._dirty = False
        self.window.close()
        self.app.processEvents()

    def test_effect_controls_dock_title_and_tab(self):
        from PySide6.QtCore import Qt

        dock = self.window.findChild(QDockWidget, "properties_dock")
        self.assertIsNotNone(dock)
        self.assertEqual(dock.windowTitle(), "Effect Controls")
        # Premiere 3-top layout: own right dock, tabified with Color —
        # no longer tabified with the Source Monitor.
        self.assertEqual(
            self.window.dockWidgetArea(dock), Qt.RightDockWidgetArea
        )
        source = self.window.findChild(QDockWidget, "source_monitor_dock")
        self.assertNotIn(dock, self.window.tabifiedDockWidgets(source))
        color = self.window.findChild(QDockWidget, "color_dock")
        # Qt reports no tab group for hidden docks; show it first.
        color.setVisible(True)
        self.assertIn(color, self.window.tabifiedDockWidgets(dock))

    def test_effects_preset_raises_effect_controls(self):
        self.assertTrue(self.window.apply_workspace_preset("effects"))
        self.assertEqual(self.window._active_workspace, "effects")
        dock = self.window.findChild(QDockWidget, "properties_dock")
        self.assertFalse(dock.isHidden())


if __name__ == "__main__":
    unittest.main()
