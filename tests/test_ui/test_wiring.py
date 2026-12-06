"""UI wiring tests. Dynamic tests run when PySide6 is installed."""

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


class TestStaticWiring(unittest.TestCase):
    """Source-level guards for connections that must exist."""

    def _source(self, relative: str) -> str:
        return (ROOT / relative).read_text(encoding="utf-8")

    def test_export_panel_buttons_connected(self):
        source = self._source("src/ui/panels/export_panel.py")
        for statement in (
            "self._export_btn.clicked.connect(self._start_export)",
            "self._cancel_btn.clicked.connect(self.cancel_export)",
            "self._generate_proxy_btn.clicked.connect(self._request_proxy)",
            "self._export_thread.progress.connect(self.update_progress)",
        ):
            self.assertIn(statement, source)

    def test_main_window_panels_and_ffmpeg_wired(self):
        source = self._source("src/ui/main_window.py")
        for statement in (
            "self._export_panel.set_ffmpeg_manager(self._ffmpeg_manager)",
            "self._export_panel.set_sequence_provider(self._sequence_export_data)",
            "sequence = self._sequence_export_data()",
            "self._export_panel._start_export()",
            "self._configure_ffmpeg_action.triggered.connect(self.configure_ffmpeg)",
            "self._color_panel.grade_changed.connect(self._apply_grade)",
            "self._media_bin_panel.clip_selected.connect(self._on_media_selected)",
            "self._effects_panel.effect_requested.connect(self._focus_panel)",
            "self._export_panel.export_settings_changed.connect(",
            '"defaults": export_kwargs(settings)',
            "self._properties_panel.properties_changed.connect(",
        ):
            self.assertIn(statement, source)
        for dock in (
            "media_bin_dock", "source_monitor_dock", "export_dock",
            "properties_dock", "color_dock", "effects_dock",
        ):
            self.assertIn(f'"{dock}"', source)

    def test_timeline_professional_editing_wiring(self):
        source = self._source("src/ui/panels/timeline.py")
        for statement in (
            "self.visibility_btn = QToolButton()",
            "def wheelEvent(self, event) -> None:",
            "def set_fps(self, fps: float) -> None:",
            "def zoom_at(self, factor: float, anchor_ms: Optional[float] = None) -> None:",
            "def select_all(self) -> None:",
            "def nudge_selected(self, delta_frames: int) -> None:",
            "self._cache.waveform(**self._params)",
            "self._cache.thumbnails(**self._params)",
            "self._asset_pool.start(worker)",
            "hidden_tracks=sorted(self._hidden_tracks)",
            "def view_state(self) -> Dict[str, float]:",
            "def apply_view_state(self, state: Optional[Dict[str, Any]]) -> None:",
            "def set_asset_bins(self, ffmpeg_bin: str, ffprobe_bin: str) -> None:",
            "def roll_selected(self, delta_frames: int) -> bool:",
            "def slip_selected(self, delta_frames: int) -> bool:",
            "def slide_selected(self, delta_frames: int) -> bool:",
            "def duplicate_selected(self) -> bool:",
            "def copy_selected(self) -> int:",
            "def paste_clips(self) -> bool:",
            "def add_marker(self, position_ms: Optional[int] = None, label: Optional[str] = None) -> bool:",
            "def add_track(self, track_type: str = \"video\") -> int:",
            "def set_track_height(self, height: int) -> None:",
        ):
            self.assertIn(statement, source)

    def test_professional_layout_wiring(self):
        source = self._source("src/ui/main_window.py")
        for statement in (
            "def _build_menu_bar(self) -> None:",
            "def workspace_state(self) -> dict:",
            "def apply_workspace_state(self, state: dict) -> bool:",
            "def reset_workspace(self) -> bool:",
            "def save_workspace(self) -> bool:",
            "def restore_workspace(self) -> bool:",
            '"workspace": self.workspace_state()',
            "self._dirty_label = QLabel(\"Saved\")",
            "self._panel_actions = {}",
            "def mark_dirty(self, *_args) -> None:",
            "def clear_dirty(self) -> None:",
            "def update_timeline_status(self) -> None:",
        ):
            self.assertIn(statement, source)

    def test_monitor_control_wiring(self):
        source = self._source("src/ui/player.py")
        for statement in (
            "self.prev_frame_btn = QPushButton",
            "self.next_frame_btn = QPushButton",
            "self.fullscreen_btn = QPushButton",
            "self.monitor_timecode = QLabel",
            "def _step_frame(self, delta: int) -> None:",
            "def _toggle_fullscreen(self, enabled: bool) -> None:",
            "def _on_preview_position(self, position_ms: int) -> None:",
            "engine.position_changed.connect(self._on_preview_position)",
        ):
            self.assertIn(statement, source)

    def test_timeline_ui_polish_wiring(self):
        source = self._source("src/ui/panels/timeline.py")
        for statement in (
            "self._track_height_spin = QSpinBox()",
            "def rename_marker_dialog(self) -> bool:",
            "def delete_marker_at_playhead(self) -> bool:",
            "points.update(int(marker[\"time_ms\"]) for marker in self._markers)",
            '"track_height": int(self._track_height)',
        ):
            self.assertIn(statement, source)
        theme = self._source("src/ui/theme.qss")
        for selector in (
            "QMenuBar::item",
            "QMenu::separator",
            "QLabel#dirty-status",
            "QLabel#timeline-status",
            "QToolTip",
        ):
            self.assertIn(selector, theme)

    def test_effect_refresh_wiring(self):
        source = self._source("src/ui/main_window.py")
        for statement in (
            "self._color_panel.grade_changed.connect(self._apply_grade)",
            "self._export_panel.export_settings_changed.connect(",
            "self._preview_engine.invalidate_cache()",
            "self._refresh_preview_after_edit()",
        ):
            self.assertIn(statement, source)
        panel = self._source("src/ui/panels/export_panel.py")
        for statement in (
            "slider.valueChanged.connect(self._emit_settings_changed)",
            "self._chroma_enabled.toggled.connect(self._emit_settings_changed)",
            "self._text_edit.textChanged.connect(self._emit_settings_changed)",
        ):
            self.assertIn(statement, panel)

    def test_preview_sync_wiring(self):
        source = self._source("src/ui/main_window.py")
        self.assertIn(
            "self._timeline_panel.playhead_moved.connect(self._sync_program_preview)",
            source,
        )
        player = self._source("src/ui/player.py")
        self.assertIn("def seek_to(self, position_ms: int) -> None:", player)

    def test_preview_engine_wiring(self):
        main_source = self._source("src/ui/main_window.py")
        for statement in (
            "from src.ui.preview_engine import PreviewEngine",
            "self._preview_engine = PreviewEngine(",
            "self._preview_engine.set_state_provider(self._sequence_export_data)",
            "self._preview_engine.frame_ready.connect(",
            "self._preview_engine.position_changed.connect(",
            "self._video_player.set_preview_engine(self._preview_engine)",
            "self._preview_engine.seek(frame_from_ms(position_ms, fps))",
            '"undo": self._shortcut_undo',
            '"redo": self._shortcut_redo',
            '"copy": self._shortcut_copy',
            '"paste": self._shortcut_paste',
            '"roll_edit": self._shortcut_roll_edit',
            '"slip_edit": self._shortcut_slip_edit',
            '"slide_edit": self._shortcut_slide_edit',
            '"duplicate": self._shortcut_duplicate',
            '"add_marker": self._shortcut_add_marker',
        ):
            self.assertIn(statement, main_source)
        player = self._source("src/ui/player.py")
        for statement in (
            "self._preview_widget = FrameDisplayWidget()",
            "def show_preview_frame(self, image) -> None:",
            "def set_preview_engine(self, engine) -> None:",
        ):
            self.assertIn(statement, player)
        engine = self._source("src/ui/preview_engine.py")
        for statement in (
            "class PreviewDecodeWorker(QThread)",
            "class PreviewAudioWorker(QThread)",
            "class PreviewEngine(QObject)",
            "from src.core.preview_audio import",
            "PcmStreamBuffer",
            "no_audio = Signal(int)",
            "worker.no_audio.connect(",
            "position_changed = Signal(int)",
            "from src.core.preview_pacing import FramePacer",
            "limit = 1 if not self._playing else None",
            "continuous=self._playing",
            "if generation != frame_generation or generation != self._generation:",
        ):
            self.assertIn(statement, engine)

    def test_workspace_panels_emit(self):
        source = self._source("src/ui/panels/workspace.py")
        self.assertIn("effect_requested = Signal(str)", source)
        self.assertIn("properties_changed = Signal(dict)", source)
        self.assertIn("grade_changed = Signal(dict)", source)


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestDynamicUIConnections(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def test_export_panel_buttons_trigger_actions(self):
        from src.ui.panels.export_panel import ExportPanel

        panel = ExportPanel()
        calls = []
        for button, name in (
            (panel._export_btn, "export"),
            (panel._generate_proxy_btn, "proxy"),
        ):
            button.clicked.disconnect()
            button.clicked.connect(lambda _checked=False, n=name: calls.append(n))
            button.click()
        self.assertEqual(calls, ["export", "proxy"])

    def test_color_panel_emits_grade(self):
        from src.ui.panels.workspace import ColorPanel

        panel = ColorPanel()
        received = []
        panel.grade_changed.connect(received.append)
        panel._sliders["brightness"].setValue(25)
        self.assertEqual(len(received), 1)
        self.assertAlmostEqual(received[0]["brightness"], 0.25)

    def test_effects_panel_emits_target(self):
        from src.ui.panels.workspace import EffectsPanel

        panel = EffectsPanel()
        panel.set_effects(["Color Grading"])
        received = []
        panel.effect_requested.connect(received.append)
        panel._list.setCurrentRow(0)
        panel._list.itemDoubleClicked.emit(panel._list.currentItem())
        self.assertEqual(received, ["color"])

    def test_properties_panel_emits_edits(self):
        from src.ui.panels.workspace import PropertiesPanel

        panel = PropertiesPanel()
        panel.set_clip(
            {
                "id": "clip1", "name": "clip", "path": "clip.mp4",
                "start": 0, "duration": 2000, "track_index": 1,
                "in_point_ms": 0, "out_point_ms": 2000, "speed": 1.0,
            }
        )
        received = []
        panel.properties_changed.connect(received.append)
        panel._speed.setValue(1.5)
        panel._apply()
        self.assertEqual(received[0]["id"], "clip1")
        self.assertEqual(received[0]["speed"], 1.5)

    def test_main_window_has_all_workspace_panels(self):
        try:
            from src.ui.main_window import MainWindow

            window = MainWindow(config={})
        except Exception as exc:  # pragma: no cover - multimedia backend
            self.skipTest(f"MainWindow could not start offscreen: {exc}")
        names = {dock.objectName() for dock in window.findChildren(
            __import__("PySide6.QtWidgets", fromlist=["QDockWidget"]).QDockWidget
        )}
        for name in (
            "media_bin_dock", "source_monitor_dock", "effects_dock",
            "properties_dock", "color_dock", "export_dock",
        ):
            self.assertIn(name, names)
        self.assertIsNotNone(window._timeline_panel)
        self.assertIsNotNone(window._video_player)
        window.close()

    def test_shortcut_filter_uses_focus_for_window_level_key_events(self):
        # Regression (real-app QA): on Windows, physical key input reaches
        # QApplication filters with the top-level QWindow as obj while the
        # spinbox holds keyboard focus. Ctrl+A / S must reach the focused
        # field, not dispatch timeline shortcuts (select-all / split).
        try:
            from src.ui.main_window import MainWindow

            window = MainWindow(config={})
        except Exception as exc:  # pragma: no cover - multimedia backend
            self.skipTest(f"MainWindow could not start offscreen: {exc}")
        try:
            from PySide6.QtCore import QEvent, Qt
            from PySide6.QtGui import QKeyEvent

            window.show()
            window.activateWindow()
            self.app.processEvents()
            window_obj = window.windowHandle()
            self.assertIsNotNone(window_obj)

            def key_event(key, modifiers, text):
                return QKeyEvent(QEvent.Type.KeyPress, key, modifiers, text)

            # Spinbox focused: bound keys must NOT be consumed/dispatched.
            window._properties_panel._speed.setFocus()
            self.app.processEvents()
            self.assertFalse(window.eventFilter(
                window_obj,
                key_event(Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier, "a"),
            ))
            self.assertFalse(window.eventFilter(
                window_obj,
                key_event(Qt.Key.Key_S, Qt.KeyboardModifier.NoModifier, "s"),
            ))
            # Timeline focused: 's' still dispatches (event consumed).
            window._timeline_panel.setFocus()
            self.app.processEvents()
            self.assertTrue(window.eventFilter(
                window_obj,
                key_event(Qt.Key.Key_S, Qt.KeyboardModifier.NoModifier, "s"),
            ))
        finally:
            window.close()

    def test_modifier_bits_uses_value_not_int(self):
        # Regression (Item 4): PySide6 6.12 event.modifiers() returns a
        # plain KeyboardModifier enum -- int() on it raises TypeError.
        # The conversion must go through .value for every combination.
        try:
            from src.ui.main_window import MainWindow
        except Exception as exc:  # pragma: no cover - multimedia backend
            self.skipTest(f"MainWindow could not start offscreen: {exc}")
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent

        def key_event(modifiers):
            return QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, modifiers, "a")

        ctrl = Qt.KeyboardModifier.ControlModifier
        shift = Qt.KeyboardModifier.ShiftModifier
        self.assertEqual(
            MainWindow._modifier_bits(
                key_event(Qt.KeyboardModifier.NoModifier)
            ),
            0,
        )
        self.assertEqual(
            MainWindow._modifier_bits(key_event(ctrl)), ctrl.value
        )
        self.assertEqual(
            MainWindow._modifier_bits(key_event(ctrl | shift)),
            ctrl.value | shift.value,
        )

        class _EnumLike:
            """Mimics KeyboardModifier: .value exists, int() raises."""

            value = ctrl.value

            def __int__(self):
                raise TypeError("int() argument must not be EnumLike")

        class _StubEvent:
            def modifiers(self):
                return _EnumLike()

        self.assertEqual(
            MainWindow._modifier_bits(_StubEvent()), ctrl.value
        )


if __name__ == "__main__":
    unittest.main()
