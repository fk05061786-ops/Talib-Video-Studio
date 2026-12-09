"""Step 1 tests: Project-panel data model + .tvs ``media_bin`` persistence.

Round-trips bins, bin clips (including bin-only clips that never reached
the timeline and clips whose files are missing), saved clip order, display
names and bin assignment — all inside PROJECT_VERSION 1, with legacy files
(no ``media_bin`` key) still loading.
"""

import unittest
from datetime import datetime
from pathlib import Path

from src.app.project import MediaClip, Project
from src.core.project_file import (
    PROJECT_VERSION,
    ProjectDocument,
    ProjectError,
    deserialize_project,
    load_project,
    save_project,
    serialize_project,
)


def _clip(**overrides):
    values = dict(
        id="m1",
        name="a.mp4",
        path=Path("C:/media/a.mp4"),
        duration=12.5,
        resolution="1920x1080",
        fps=30.0,
        format="mp4",
        size=1234,
        imported_at=datetime(2026, 12, 1, 10, 30, 0),
    )
    values.update(overrides)
    return MediaClip(**values)


class TestMediaClipBinFields(unittest.TestCase):
    def test_new_fields_default_so_old_dicts_load(self):
        clip = _clip()
        self.assertEqual(clip.display_name, "")
        self.assertIsNone(clip.bin_id)
        self.assertEqual(clip.label, "a.mp4")

        old = clip.to_dict()
        del old["display_name"]
        del old["bin_id"]
        loaded = MediaClip.from_dict(old)
        self.assertEqual(loaded.display_name, "")
        self.assertIsNone(loaded.bin_id)

    def test_display_name_and_bin_round_trip_and_label(self):
        clip = _clip(display_name="Drone shot", bin_id="b1")
        self.assertEqual(clip.label, "Drone shot")
        loaded = MediaClip.from_dict(clip.to_dict())
        self.assertEqual(loaded.display_name, "Drone shot")
        self.assertEqual(loaded.bin_id, "b1")
        self.assertEqual(loaded.imported_at, clip.imported_at)


class TestBinHelpers(unittest.TestCase):
    def test_add_rename_remove_bin_keeps_clips(self):
        project = Project()
        first = project.add_bin("Wedding")
        second = project.add_bin("B-roll")
        self.assertNotEqual(first.id, second.id)

        clip = _clip(bin_id=first.id)
        project.media_clips.append(clip)

        self.assertTrue(project.rename_bin(second.id, "Travel"))
        self.assertEqual(project.get_bin(second.id).name, "Travel")
        self.assertFalse(project.rename_bin("nope", "X"))

        # Deleting a bin moves its clips to Unsorted; they are never deleted.
        self.assertTrue(project.remove_bin(first.id))
        self.assertIsNone(clip.bin_id)
        self.assertEqual(project.media_clips, [clip])
        self.assertFalse(project.remove_bin(first.id))

    def test_move_clips_sets_bin_id_only_and_validates(self):
        project = Project()
        wedding = project.add_bin("Wedding")
        clips = [_clip(id="m1"), _clip(id="m2"), _clip(id="m3")]
        project.media_clips = list(clips)

        # Unknown bin: nothing moves.
        self.assertEqual(project.move_clips(["m1"], "nope"), 0)
        self.assertIsNone(clips[0].bin_id)

        # Known bin: only bin_id changes; master order untouched.
        self.assertEqual(project.move_clips(["m1", "m3"], wedding.id), 2)
        self.assertEqual(
            [c.bin_id for c in project.media_clips],
            [wedding.id, None, wedding.id],
        )
        self.assertEqual(
            [c.id for c in project.media_clips], ["m1", "m2", "m3"]
        )
        # Already there: no-op count.
        self.assertEqual(project.move_clips(["m1"], wedding.id), 0)
        # Back to Unsorted with bin_id=None.
        self.assertEqual(project.move_clips(["m3"], None), 1)
        self.assertIsNone(clips[2].bin_id)


def _document():
    return ProjectDocument(
        name="Panel Step1",
        media_bin={
            "version": 1,
            "bins": [
                {"id": "b1", "name": "Wedding"},
                {"id": "b2", "name": "B-roll"},
            ],
            "clips": [
                {
                    "id": "m1",
                    "name": "a.mp4",
                    "display_name": "Drone shot",
                    "bin_id": "b1",
                    "path": "C:/media/a.mp4",
                    "duration": 12.5,
                    "resolution": "1920x1080",
                    "fps": 30.0,
                    "format": "mp4",
                    "size": 1234,
                    "imported_at": "2026-12-01T10:30:00",
                },
                {
                    # Bin-only clip: never on the timeline, file missing.
                    # It must survive save/reopen all the same.
                    "id": "m2",
                    "name": "gone.mp4",
                    "display_name": "",
                    "bin_id": None,
                    "path": "C:/media/gone.mp4",
                    "duration": 3.25,
                    "resolution": "1280x720",
                    "fps": 25.0,
                    "format": "mp4",
                    "size": 0,
                    "imported_at": "2026-12-01T11:00:00",
                },
                {
                    "id": "m3",
                    "name": "c.mp4",
                    "display_name": "",
                    "bin_id": "b2",
                    "path": "C:/media/c.mp4",
                    "duration": 7.0,
                    "resolution": "1920x1080",
                    "fps": 30.0,
                    "format": "mp4",
                    "size": 99,
                    "imported_at": "2026-12-01T12:00:00",
                },
            ],
        },
    )


class TestMediaBinPersistence(unittest.TestCase):
    def test_round_trip_preserves_bins_order_and_missing_clips(self):
        payload = serialize_project(_document())
        self.assertEqual(payload["version"], PROJECT_VERSION)
        self.assertEqual(PROJECT_VERSION, 1)

        restored = deserialize_project(payload)
        media_bin = restored.media_bin
        self.assertEqual(
            media_bin["bins"],
            [{"id": "b1", "name": "Wedding"}, {"id": "b2", "name": "B-roll"}],
        )
        # Saved order is the clips array order; nothing is dropped.
        self.assertEqual([c["id"] for c in media_bin["clips"]], ["m1", "m2", "m3"])
        missing = media_bin["clips"][1]
        self.assertEqual(missing["path"], "C:/media/gone.mp4")
        self.assertEqual(missing["duration"], 3.25)
        self.assertEqual(media_bin["clips"][0]["display_name"], "Drone shot")
        self.assertEqual(media_bin["clips"][2]["bin_id"], "b2")

    def test_save_and_load_file_round_trip(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "panel.tvs"
            ok, message = save_project(target, _document())
            self.assertTrue(ok, message)
            document, message = load_project(target)
            self.assertIsNotNone(document, message)
            self.assertEqual(
                [c["id"] for c in document.media_bin["clips"]],
                ["m1", "m2", "m3"],
            )

    def test_legacy_document_without_media_bin_loads_empty(self):
        payload = serialize_project(_document())
        del payload["media_bin"]  # a pre-Step-1 .tvs
        document = deserialize_project(payload)
        self.assertEqual(document.media_bin, {})

        # An empty section (default-built document) is also "absent", so
        # the legacy timeline fallback still runs for such files; only an
        # explicit clips list counts as persisted state.
        payload["media_bin"] = {}
        self.assertEqual(deserialize_project(payload).media_bin, {})

    def test_unknown_top_level_key_still_tolerated(self):
        payload = serialize_project(_document())
        payload["future_key"] = {"anything": True}
        document = deserialize_project(payload)  # must not raise
        self.assertEqual(len(document.media_bin["clips"]), 3)

    def test_malformed_entries_skipped_not_rejected(self):
        payload = serialize_project(_document())
        payload["media_bin"] = {
            "version": 1,
            "bins": [{"name": "no id"}, "junk", {"id": "b9", "name": "Keep"}],
            "clips": [
                {"id": "mX"},  # no path -> skipped
                {"path": "C:/media/no-id.mp4"},  # no id -> skipped
                {"id": "m9", "path": "C:/media/ok.mp4"},
            ],
        }
        document = deserialize_project(payload)
        self.assertEqual(document.media_bin["bins"], [{"id": "b9", "name": "Keep"}])
        self.assertEqual([c["id"] for c in document.media_bin["clips"]], ["m9"])

    def test_media_bin_wrong_type_is_a_project_error(self):
        payload = serialize_project(_document())
        payload["media_bin"] = ["not", "a", "dict"]
        with self.assertRaises(ProjectError):
            deserialize_project(payload)


if __name__ == "__main__":
    unittest.main()
