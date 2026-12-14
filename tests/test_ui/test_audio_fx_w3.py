"""Phase W3 UI tests: Audio Enhancement group + timeline undo/redo."""

import os
import unittest

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    HAS_QT = True
except Exception:  # pragma: no cover - environment without Qt
    HAS_QT = False


def panel_clip(**overrides):
    data = {
        "id": "w3ui",
        "name": "a.wav",
        "path": "",
        "start": 0,
        "duration": 4000,
        "track_index": 1,
        "in_point_ms": 0,
        "out_point_ms": 4000,
    }
    data.update(overrides)
    return data


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestAudioFxW3UI(unittest.TestCase):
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
        panel.resize(420, 760)
        panel.show()
        self.app.processEvents()
        return panel

    def test_group_and_widget_ranges(self):
        panel = self._panel()
        try:
            self.assertEqual(panel._audio_fx_toggle.text(), "Audio Enhancement")
            self.assertEqual(panel._denoise_check.text(), "Noise Reduction (Denoise)")
            self.assertEqual(panel._denoise_strength.minimum(), 0)
            self.assertEqual(panel._denoise_strength.maximum(), 100)
            for slider in (panel._eq_bass, panel._eq_mid, panel._eq_treble):
                self.assertEqual(slider.minimum(), -12)
                self.assertEqual(slider.maximum(), 12)
            self.assertEqual(panel._duck_amount.minimum(), -24)
            self.assertEqual(panel._duck_amount.maximum(), 0)
            self.assertEqual(panel._audio_fx_reset_btn.text(), "Reset Audio FX")
            self.assertEqual(panel._denoise_check.objectName(), "denoise-check")
            self.assertEqual(panel._audio_fx_reset_btn.objectName(), "audio-fx-reset-btn")
        finally:
            self._close(panel)

    def test_set_clip_reflects_values(self):
        panel = self._panel()
        try:
            panel.set_clip(panel_clip(
                denoise_enabled=True, denoise_strength=75, eq_bass_db=6,
                eq_mid_db=-3, eq_treble_db=2, duck_under_dialogue=True,
                duck_amount_db=-18,
            ))
            self.app.processEvents()
            self.assertTrue(panel._denoise_check.isChecked())
            self.assertEqual(panel._denoise_strength.value(), 75)
            self.assertEqual(panel._denoise_strength_out.text(), "75%")
            self.assertEqual(panel._eq_bass.value(), 6)
            self.assertEqual(panel._eq_bass_out.text(), "6 dB")
            self.assertEqual(panel._eq_mid.value(), -3)
            self.assertEqual(panel._eq_treble.value(), 2)
            self.assertTrue(panel._duck_check.isChecked())
            self.assertEqual(panel._duck_amount.value(), -18)
            self.assertEqual(panel._duck_amount_out.text(), "-18 dB")
            self.assertTrue(panel._audio_fx_toggle.isChecked())
        finally:
            self._close(panel)

    def test_set_clip_clamps_values(self):
        panel = self._panel()
        try:
            panel.set_clip(panel_clip(
                denoise_strength=250, eq_bass_db=99, duck_amount_db=30,
            ))
            self.app.processEvents()
            self.assertEqual(panel._denoise_strength.value(), 100)
            self.assertEqual(panel._eq_bass.value(), 12)
            self.assertEqual(panel._duck_amount.value(), 0)
        finally:
            self._close(panel)

    def test_apply_emits_values(self):
        panel = self._panel()
        try:
            panel.set_clip(panel_clip(
                denoise_enabled=True, denoise_strength=75, eq_bass_db=6,
                duck_under_dialogue=True, duck_amount_db=-18,
            ))
            self.app.processEvents()
            seen = []
            panel.properties_changed.connect(seen.append)
            panel._apply()
            self.app.processEvents()
            self.assertEqual(len(seen), 1)
            emitted = seen[0]
            self.assertIs(emitted["denoise_enabled"], True)
            self.assertEqual(emitted["denoise_strength"], 75.0)
            self.assertEqual(emitted["eq_bass_db"], 6.0)
            self.assertEqual(emitted["eq_mid_db"], 0.0)
            self.assertIs(emitted["duck_under_dialogue"], True)
            self.assertEqual(emitted["duck_amount_db"], -18.0)
        finally:
            self._close(panel)

    def test_slider_alone_takes_effect_and_autochecks(self):
        panel = self._panel()
        try:
            panel.set_clip(panel_clip())
            self.app.processEvents()
            seen = []
            panel.properties_changed.connect(seen.append)
            panel._eq_bass.setValue(8)
            panel._apply()
            self.app.processEvents()
            self.assertEqual(seen[0]["eq_bass_db"], 8.0)
            self.assertTrue(panel._audio_fx_toggle.isChecked())

            panel._denoise_strength.setValue(60)
            panel._apply()
            self.app.processEvents()
            self.assertIs(seen[-1]["denoise_enabled"], True)
            self.assertEqual(seen[-1]["denoise_strength"], 60.0)
        finally:
            self._close(panel)

    def test_toggle_off_is_identity(self):
        panel = self._panel()
        try:
            panel.set_clip(panel_clip(
                denoise_enabled=True, denoise_strength=90, eq_bass_db=9,
                duck_under_dialogue=True, duck_amount_db=-20,
            ))
            self.app.processEvents()
            panel._audio_fx_toggle.setChecked(False)
            seen = []
            panel.properties_changed.connect(seen.append)
            panel._apply()
            self.app.processEvents()
            emitted = seen[0]
            self.assertIs(emitted["denoise_enabled"], False)
            self.assertEqual(emitted["denoise_strength"], 50.0)
            self.assertEqual(emitted["eq_bass_db"], 0.0)
            self.assertIs(emitted["duck_under_dialogue"], False)
            self.assertEqual(emitted["duck_amount_db"], -12.0)
        finally:
            self._close(panel)

    def test_reset_audio_fx_button(self):
        panel = self._panel()
        try:
            panel.set_clip(panel_clip(
                denoise_enabled=True, denoise_strength=90, eq_bass_db=9,
                eq_mid_db=-5, duck_under_dialogue=True, duck_amount_db=-20,
            ))
            self.app.processEvents()
            panel._audio_fx_reset_btn.click()
            self.app.processEvents()
            self.assertFalse(panel._denoise_check.isChecked())
            self.assertEqual(panel._denoise_strength.value(), 50)
            self.assertEqual(panel._eq_bass.value(), 0)
            self.assertEqual(panel._eq_mid.value(), 0)
            self.assertFalse(panel._duck_check.isChecked())
            self.assertEqual(panel._duck_amount.value(), -12)
        finally:
            self._close(panel)

    def test_timeline_update_and_undo_redo(self):
        from src.ui.panels.timeline import TimelinePanel

        panel = TimelinePanel()
        panel.resize(1200, 420)
        panel.show()
        try:
            item = panel.add_clip_to_timeline(panel_clip(id="w3a"), 0, 0)
            self.assertIsNotNone(item)
            self.app.processEvents()

            ok = panel.update_clip("w3a", {
                "denoise_enabled": True, "denoise_strength": 80,
                "eq_bass_db": 6, "eq_mid_db": -4, "eq_treble_db": 3,
                "duck_under_dialogue": True, "duck_amount_db": -18,
            })
            self.assertTrue(ok)
            self.app.processEvents()
            data = item.clip_data
            self.assertIs(data["denoise_enabled"], True)
            self.assertEqual(data["denoise_strength"], 80.0)
            self.assertEqual(data["eq_bass_db"], 6.0)
            self.assertEqual(data["eq_mid_db"], -4.0)
            self.assertEqual(data["eq_treble_db"], 3.0)
            self.assertIs(data["duck_under_dialogue"], True)
            self.assertEqual(data["duck_amount_db"], -18.0)

            self.assertTrue(panel.undo())
            self.app.processEvents()
            restored = next(
                it for it in panel._clips if it.clip_data.get("id") == "w3a"
            ).clip_data
            self.assertFalse(restored.get("denoise_enabled", False))
            self.assertEqual(restored.get("eq_bass_db", 0.0), 0.0)

            self.assertTrue(panel.redo())
            self.app.processEvents()
            redone = next(
                it for it in panel._clips if it.clip_data.get("id") == "w3a"
            ).clip_data
            self.assertIs(redone["denoise_enabled"], True)
            self.assertEqual(redone["duck_amount_db"], -18.0)

            # Out-of-range updates clamp rather than persisting raw values.
            ok = panel.update_clip("w3a", {
                "denoise_strength": 500, "eq_bass_db": 99, "duck_amount_db": 12,
            })
            self.assertTrue(ok)
            self.app.processEvents()
            clamped = next(
                it for it in panel._clips if it.clip_data.get("id") == "w3a"
            ).clip_data
            self.assertEqual(clamped["denoise_strength"], 100.0)
            self.assertEqual(clamped["eq_bass_db"], 12.0)
            self.assertEqual(clamped["duck_amount_db"], 0.0)
        finally:
            self._close(panel)


if __name__ == "__main__":
    unittest.main()
