"""Regression guards for effect models, history and project persistence."""

import sys
import tempfile
import types
import unittest
from pathlib import Path

try:
    import PySide6.QtCore  # noqa: F401

    _NEED_QT_STUB = False
except ImportError:
    _NEED_QT_STUB = True

if _NEED_QT_STUB and "PySide6.QtCore" not in sys.modules:
    qt_core = types.ModuleType("PySide6.QtCore")

    class _QThread:
        def __init__(self, parent=None):
            pass

    class _Signal:
        def __init__(self, *args, **kwargs):
            pass

        def connect(self, *args, **kwargs):
            pass

        def emit(self, *args, **kwargs):
            pass

    qt_core.QThread = _QThread
    qt_core.Signal = _Signal
    qt_package = types.ModuleType("PySide6")
    qt_package.QtCore = qt_core
    sys.modules["PySide6"] = qt_package
    sys.modules["PySide6.QtCore"] = qt_core

from src.core.preview_command import build_composed_preview_command
from src.core.preview_timeline import timeline_revision
from src.core.project_file import ProjectDocument, load_project, save_project
from src.core.sequence_renderer import build_sequence_command, normalize_clips
from src.core.undo import TimelineState, UndoStack


class TestEffectEngine(unittest.TestCase):
    def test_disabled_effects_are_bypassed(self):
        clip = {
            "id": "a",
            "name": "a",
            "path": __file__,
            "start": 0,
            "duration": 1000,
            "track_index": 0,
            "in_point_ms": 0,
            "out_point_ms": 1000,
            "speed": 1.0,
            "opacity": 1.0,
            "pos_x": 0,
            "pos_y": 0,
        }
        state = TimelineState(clips=[clip])
        preview = " ".join(
            build_composed_preview_command(
                state, 0, 10, "64x48", "full", frame_limit=1
            ).argv
        )
        usable, _ = normalize_clips([clip])
        command, _ = build_sequence_command(usable, "out.mp4", fps=10, resolution="64x48")
        export = " ".join(command)
        for chain in (preview, export):
            self.assertNotIn("eq=", chain)
            self.assertNotIn("chromakey=", chain)
            self.assertNotIn("drawtext=", chain)
            self.assertNotIn("colorchannelmixer=", chain)

    def test_revision_tracks_effect_parameters(self):
        clip = {
            "id": "a",
            "path": __file__,
            "start": 0,
            "duration": 1000,
            "in_point_ms": 0,
            "out_point_ms": 1000,
            "track_index": 0,
        }
        base = timeline_revision(TimelineState(clips=[clip]))
        changes = (
            {"grade": {"brightness": 0.2}},
            {"chroma": {"enabled": True, "color": "green"}},
            {"text_style": {"text": "Hi"}},
            {"opacity": 0.5},
            {"pos_x": 12},
        )
        for change in changes:
            changed = dict(clip)
            changed.update(change)
            self.assertNotEqual(
                base, timeline_revision(TimelineState(clips=[changed])), change
            )

    def test_undo_redo_preserves_effect_settings(self):
        effect_clip = {
            "id": "a",
            "grade": {"brightness": 0.3},
            "chroma": {"enabled": True, "color": "blue"},
            "text_style": {"text": "Hi"},
            "opacity": 0.5,
            "pos_x": 9,
            "pos_y": 7,
        }
        before = TimelineState(clips=[{**effect_clip, "opacity": 1.0}])
        after = TimelineState(clips=[effect_clip])
        stack = UndoStack()
        self.assertTrue(stack.push("effect", before, after))
        undone = stack.undo()
        self.assertIsNotNone(undone)
        self.assertEqual(undone.before.clips[0], before.clips[0])
        redone = stack.redo()
        self.assertIsNotNone(redone)
        self.assertEqual(redone.after.clips[0], after.clips[0])

    def test_project_file_preserves_effect_settings(self):
        clip = {
            "id": "a",
            "path": "media/a.mp4",
            "start": 0,
            "duration": 1000,
            "grade": {"brightness": 0.25, "saturation": 1.2},
            "chroma": {"enabled": True, "color": "blue", "similarity": 0.3},
            "text_style": {"text": "Hi", "position": "top"},
            "opacity": 0.6,
            "pos_x": 4,
            "pos_y": 8,
        }
        document = ProjectDocument(
            name="Effects",
            timeline=TimelineState(clips=[clip]),
            export_settings={
                "grade": {"contrast": 1.1},
                "chroma": {"enabled": False},
                "text_style": {"text": "Global"},
            },
            text_style={"text": "Global"},
        )
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "effects.tvs"
            ok, message = save_project(target, document)
            self.assertTrue(ok, message)
            loaded, info = load_project(target)
            self.assertIsNotNone(loaded, info)
            restored = loaded.timeline.clips[0]
            self.assertEqual(restored["grade"], clip["grade"])
            self.assertEqual(restored["chroma"], clip["chroma"])
            self.assertEqual(restored["text_style"], clip["text_style"])
            self.assertEqual(restored["opacity"], 0.6)
            self.assertEqual((restored["pos_x"], restored["pos_y"]), (4, 8))
            self.assertEqual(loaded.export_settings["grade"], {"contrast": 1.1})
            self.assertEqual(loaded.export_settings["chroma"], {"enabled": False})


if __name__ == "__main__":
    unittest.main()
