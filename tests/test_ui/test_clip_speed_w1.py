"""Phase W1 UI tests: Speed / Duration group + timeline undo/redo."""

import os
import unittest

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QPushButton

    HAS_QT = True
except Exception:  # pragma: no cover - environment without Qt
    HAS_QT = False


def panel_clip(**overrides):
    data = {
        "id": "w1ui",
        "name": "a.mp4",
        "path": "",
        "start": 0,
        "duration": 4000,
        "track_index": 0,
        "in_point_ms": 0,
        "out_point_ms": 4000,
        "speed": 1.0,
    }
    data.update(overrides)
    return data


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestClipSpeedW1UI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def _close(self, widget):
        widget.close()
        widget.deleteLater()
        self.app.processEvents()

    def _panel(self):
        from src.ui.panels.workspace import EffectControlsPanel

        panel = EffectControlsPanel()
        panel.resize(420, 720)
        panel.show()
        self.app.processEvents()
        return panel

    def test_set_clip_reflects_speed_and_smooth(self):
        panel = self._panel()
        try:
            panel.set_clip(panel_clip(speed=2.0, smooth_slowmo=True))
            self.app.processEvents()
            self.assertEqual(panel._speed.value(), 2.0)
            self.assertTrue(panel._smooth_slowmo.isChecked())
            self.assertTrue(panel._speed_toggle.isChecked())
            self.assertEqual(
                panel._smooth_slowmo.text(),
                "Smooth Slow-Mo (Optical Flow / minterpolate)",
            )
        finally:
            self._close(panel)

    def test_presets_set_spin(self):
        panel = self._panel()
        try:
            panel.set_clip(panel_clip())
            self.app.processEvents()
            buttons = {
                b.text(): b
                for b in panel.findChildren(QPushButton)
                if b.text() in ("0.25x", "0.5x", "1.0x", "2.0x")
            }
            self.assertEqual(set(buttons), {"0.25x", "0.5x", "1.0x", "2.0x"})
            for text, expected in (
                ("0.25x", 0.25), ("0.5x", 0.5), ("1.0x", 1.0), ("2.0x", 2.0),
            ):
                buttons[text].click()
                self.app.processEvents()
                self.assertEqual(panel._speed.value(), expected)
        finally:
            self._close(panel)

    def test_reset_speed_button(self):
        panel = self._panel()
        try:
            panel.set_clip(panel_clip(speed=0.5, smooth_slowmo=True))
            self.app.processEvents()
            panel._speed_reset_btn.click()
            self.app.processEvents()
            self.assertEqual(panel._speed.value(), 1.0)
            self.assertFalse(panel._smooth_slowmo.isChecked())
            self.assertEqual(panel._speed_reset_btn.text(), "Reset Speed")
        finally:
            self._close(panel)

    def test_apply_emits_speed_and_smooth(self):
        panel = self._panel()
        try:
            panel.set_clip(panel_clip(speed=0.5, smooth_slowmo=True))
            self.app.processEvents()
            seen = []
            panel.properties_changed.connect(seen.append)
            panel._apply()
            self.app.processEvents()
            self.assertEqual(len(seen), 1)
            self.assertEqual(seen[0]["speed"], 0.5)
            self.assertIs(seen[0]["smooth_slowmo"], True)
        finally:
            self._close(panel)

    def test_spin_value_alone_takes_effect(self):
        # Existing compat contract: setting _speed directly (no toggle
        # click) must be enough for Apply to emit the new speed.
        panel = self._panel()
        try:
            panel.set_clip(panel_clip(speed=1.0))
            self.app.processEvents()
            seen = []
            panel.properties_changed.connect(seen.append)
            panel._speed.setValue(1.5)
            panel._apply()
            self.app.processEvents()
            self.assertEqual(seen[0]["speed"], 1.5)
            self.assertIs(seen[0]["smooth_slowmo"], False)
        finally:
            self._close(panel)

    def test_group_title_visible(self):
        panel = self._panel()
        try:
            self.assertEqual(panel._speed_toggle.text(), "Speed / Duration")
            self.assertEqual(panel._speed.minimum(), 0.25)
            self.assertEqual(panel._speed.maximum(), 4.0)
        finally:
            self._close(panel)

    def test_timeline_update_duration_neighbor_undo_redo(self):
        from src.ui.panels.timeline import TimelinePanel

        panel = TimelinePanel()
        panel.resize(1200, 420)
        panel.show()
        try:
            first = panel_clip(
                id="w1a", duration=4000, out_point_ms=4000, speed=1.0,
            )
            neighbour = panel_clip(
                id="w1b", duration=2000, start=4000,
                out_point_ms=2000, speed=1.0,
            )
            neighbour["start"] = 4000
            item = panel.add_clip_to_timeline(first, 0, 0)
            other = panel.add_clip_to_timeline(neighbour, 0, 4000)
            self.assertIsNotNone(item)
            self.app.processEvents()

            ok = panel.update_clip(
                "w1a", {"speed": 0.5, "smooth_slowmo": True}
            )
            self.assertTrue(ok)
            self.app.processEvents()
            data = item.clip_data
            self.assertEqual(data["speed"], 0.5)
            self.assertIs(data["smooth_slowmo"], True)
            self.assertEqual(data["duration"], 8000)
            self.assertEqual(data["in_point_ms"], 0)
            self.assertEqual(data["out_point_ms"], 4000)
            self.assertEqual(data.get("start", data.get("start_ms", 0)), 0)
            # Neighbour untouched.
            self.assertEqual(other.clip_data["duration"], 2000)
            self.assertEqual(
                other.clip_data.get("start", other.clip_data.get("start_ms")),
                4000,
            )
            self.assertEqual(other.clip_data["speed"], 1.0)

            self.assertTrue(panel.undo())
            self.app.processEvents()
            restored = next(
                it for it in panel._clips if it.clip_data.get("id") == "w1a"
            ).clip_data
            self.assertEqual(restored["speed"], 1.0)
            self.assertEqual(restored["duration"], 4000)
            self.assertFalse(restored.get("smooth_slowmo", False))

            self.assertTrue(panel.redo())
            self.app.processEvents()
            redone = next(
                it for it in panel._clips if it.clip_data.get("id") == "w1a"
            ).clip_data
            self.assertEqual(redone["speed"], 0.5)
            self.assertEqual(redone["duration"], 8000)
            self.assertIs(redone["smooth_slowmo"], True)
        finally:
            self._close(panel)


if __name__ == "__main__":
    unittest.main()
