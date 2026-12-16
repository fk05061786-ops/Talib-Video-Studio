"""Phase W2 UI tests: Transitions panel section + timeline wiring."""

import os
import unittest

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    HAS_QT = True
except Exception:  # pragma: no cover - environment without Qt
    HAS_QT = False


def clip_dict(cid, start, duration=2000):
    return {
        "id": cid,
        "name": f"{cid}.mp4",
        "path": "",
        "start": start,
        "duration": duration,
        "track_index": 0,
        "in_point_ms": 0,
        "out_point_ms": duration,
        "speed": 1.0,
    }


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestTransitionsW2UI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def _close(self, widget):
        widget.close()
        widget.deleteLater()
        self.app.processEvents()

    def _effects_panel(self):
        from src.ui.panels.workspace import EffectsPanel

        panel = EffectsPanel()
        panel.resize(420, 720)
        panel.show()
        self.app.processEvents()
        return panel

    def _timeline_with_pair(self):
        from src.ui.panels.timeline import TimelinePanel

        panel = TimelinePanel()
        panel.resize(1200, 420)
        panel.show()
        item_a = panel.add_clip_to_timeline(clip_dict("wa", 0), 0, 0)
        item_b = panel.add_clip_to_timeline(clip_dict("wb", 2000), 0, 2000)
        self.assertIsNotNone(item_a)
        self.assertIsNotNone(item_b)
        self.app.processEvents()
        return panel, item_a, item_b

    def _item(self, panel, cid):
        return next(
            it for it in panel._clips if str(it.clip_data.get("id")) == cid
        )

    # -- EffectsPanel Transitions section ----------------------------------

    def test_effects_panel_defaults(self):
        panel = self._effects_panel()
        try:
            self.assertEqual(panel.transition_settings(), (None, 500))
            self.assertEqual(panel._transition_preset.currentText(), "None")
            self.assertEqual(panel._transition_duration.minimum(), 200)
            self.assertEqual(panel._transition_duration.maximum(), 3000)
            self.assertEqual(panel._transition_apply_btn.text(), "Apply Transition")
            self.assertEqual(panel._transition_clear_btn.text(), "Clear Transition")
        finally:
            self._close(panel)

    def test_set_transition_settings_maps_kinds(self):
        panel = self._effects_panel()
        try:
            panel.set_transition_settings("fadeblack", 700)
            self.assertEqual(panel._transition_preset.currentText(), "Dip to Black")
            self.assertEqual(panel.transition_settings(), ("fadeblack", 700))
            # Legacy crossfade selects the Cross Dissolve (fade) preset.
            panel.set_transition_settings("crossfade")
            self.assertEqual(panel._transition_preset.currentText(), "Cross Dissolve")
            self.assertEqual(panel.transition_settings(), ("fade", 700))
            panel.set_transition_settings(None)
            self.assertEqual(panel._transition_preset.currentText(), "None")
            self.assertEqual(panel.transition_settings(), (None, 700))
        finally:
            self._close(panel)

    def test_apply_and_clear_buttons_emit(self):
        panel = self._effects_panel()
        try:
            applied = []
            cleared = []
            panel.transition_apply_requested.connect(
                lambda kind, ms: applied.append((kind, ms))
            )
            panel.transition_clear_requested.connect(lambda: cleared.append(True))
            panel.set_transition_settings("wipeleft", 900)
            panel._transition_apply_btn.click()
            self.app.processEvents()
            self.assertEqual(applied, [("wipeleft", 900)])
            panel._transition_clear_btn.click()
            self.app.processEvents()
            self.assertEqual(cleared, [True])
        finally:
            self._close(panel)

    # -- TimelinePanel set_transition ---------------------------------------

    def test_set_transition_creates_overlap_and_markers(self):
        panel, item_a, item_b = self._timeline_with_pair()
        try:
            data = panel.set_transition("wa", "wb", "wipeleft", 500)
            self.assertIsNotNone(data)
            self.assertEqual(data["kind"], "wipeleft")
            self.assertEqual(data["duration_ms"], 500)
            self.assertEqual(len(panel.get_transitions()), 1)
            # Second clip shifted left over the first clip's tail.
            b_data = self._item(panel, "wb").clip_data
            self.assertEqual(b_data["start"], 1500)
            # Badge markers carry the kind.
            self.assertEqual(item_a.transition_out_ms, 500)
            self.assertEqual(item_a.transition_out_kind, "wipeleft")
            self.assertEqual(item_b.transition_in_ms, 500)
            self.assertEqual(item_b.transition_in_kind, "wipeleft")
        finally:
            self._close(panel)

    def test_set_transition_replaces_and_undo_redo(self):
        panel, _a, _b = self._timeline_with_pair()
        try:
            panel.set_transition("wa", "wb", "wipeleft", 500)
            replaced = panel.set_transition("wa", "wb", "fadeblack", 300)
            self.assertIsNotNone(replaced)
            transitions = panel.get_transitions()
            self.assertEqual(len(transitions), 1)
            self.assertEqual(transitions[0]["kind"], "fadeblack")
            self.assertEqual(transitions[0]["duration_ms"], 300)

            self.assertTrue(panel.undo())
            self.app.processEvents()
            transitions = panel.get_transitions()
            self.assertEqual(len(transitions), 1)
            self.assertEqual(transitions[0]["kind"], "wipeleft")

            self.assertTrue(panel.redo())
            self.app.processEvents()
            transitions = panel.get_transitions()
            self.assertEqual(len(transitions), 1)
            self.assertEqual(transitions[0]["kind"], "fadeblack")
            self.assertEqual(self._item(panel, "wb").transition_in_kind, "fadeblack")
        finally:
            self._close(panel)

    def test_remove_transition_and_undo(self):
        panel, _a, _b = self._timeline_with_pair()
        try:
            panel.set_transition("wa", "wb", "circleopen", 600)
            removed = panel.remove_transition("wa", "wb")
            self.assertIsNotNone(removed)
            self.assertEqual(panel.get_transitions(), [])
            self.assertEqual(self._item(panel, "wb").transition_in_kind, "")
            self.assertTrue(panel.undo())
            self.app.processEvents()
            self.assertEqual(len(panel.get_transitions()), 1)
            self.assertEqual(panel.get_transitions()[0]["kind"], "circleopen")
        finally:
            self._close(panel)

    def test_invalid_kind_rejected_without_touching_clips(self):
        panel, _a, _b = self._timeline_with_pair()
        try:
            self.assertIsNone(panel.set_transition("wa", "wb", "wipe", 500))
            self.assertEqual(panel.get_transitions(), [])
            self.assertEqual(self._item(panel, "wb").clip_data["start"], 2000)
        finally:
            self._close(panel)

    def test_transition_pair_for_selection(self):
        panel, _a, _b = self._timeline_with_pair()
        try:
            panel.select_clips(["wa"])
            self.app.processEvents()
            self.assertEqual(panel.transition_pair_for_selection(), ("wa", "wb"))
            panel.select_clips(["wb"])
            self.app.processEvents()
            self.assertEqual(panel.transition_pair_for_selection(), ("wa", "wb"))
            panel.select_clips([])
            self.app.processEvents()
            self.assertIsNone(panel.transition_pair_for_selection())
        finally:
            self._close(panel)

    # -- MainWindow wiring ---------------------------------------------------

    def test_main_window_apply_and_clear_wiring(self):
        try:
            from src.ui.main_window import MainWindow

            window = MainWindow(config={})
        except Exception as exc:  # pragma: no cover - multimedia backend
            self.skipTest(f"MainWindow could not start offscreen: {exc}")
        try:
            window.show()
            self.app.processEvents()
            timeline = window._timeline_panel
            timeline.add_clip_to_timeline(clip_dict("ma", 0), 0, 0)
            timeline.add_clip_to_timeline(clip_dict("mb", 2000), 0, 2000)
            self.app.processEvents()
            timeline.select_clips(["ma"])
            self.app.processEvents()

            window._effects_panel.transition_apply_requested.emit("wipeleft", 500)
            self.app.processEvents()
            transitions = timeline.get_transitions()
            self.assertEqual(len(transitions), 1)
            self.assertEqual(transitions[0]["kind"], "wipeleft")
            self.assertEqual(transitions[0]["duration_ms"], 500)
            # Panel refresh shows the stored preset.
            self.assertEqual(
                window._effects_panel._transition_preset.currentText(), "Wipe Left"
            )

            window._effects_panel.transition_clear_requested.emit()
            self.app.processEvents()
            self.assertEqual(timeline.get_transitions(), [])
            self.assertEqual(
                window._effects_panel._transition_preset.currentText(), "None"
            )
        finally:
            # hide() not close(): adding clips dirties the project and
            # close() would block on the unsaved-changes modal prompt.
            window.hide()
            window.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
