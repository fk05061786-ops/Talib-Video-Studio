"""Project-panel Step 2: search, sort, List/Icon views, multi-select.

Covers the panel shell from PROJECT_PANEL_PLAN Step 2: toolbar filters
are view-only (master clip order untouched), MultiSelection works
with Ctrl/Shift mouse clicks, the Details pane summarizes a
multi-selection, plain single clicks still emit ``clip_selected`` (the
source-monitor load), icon mode shows real thumbnails, and the view
state round-trips through ``view_state``/``apply_view_state``. The
multi-select mime test pins the Bug 3 drag contract.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
MB = 1024 * 1024


def _make_red_clip(path: Path) -> None:
    subprocess.run(
        [
            FFMPEG, "-y", "-f", "lavfi", "-i", "color=c=red:s=160x120:r=10:d=1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path),
        ],
        capture_output=True, check=True, timeout=60,
    )


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestMediaBinProjectPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.app.project import MediaClip
        from src.ui.panels.media_bin import MediaBinPanel

        self.tmp = Path(tempfile.mkdtemp(prefix="mediabin_panel2_"))
        self._MediaClip = MediaClip
        self.panel = MediaBinPanel()
        self.panel.resize(360, 640)
        self.panel.show()
        self.clips = self._make_clips()
        self.panel.set_clips(self.clips)

    def tearDown(self):
        self.panel._thumb_pool.waitForDone(5000)
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _clip(self, clip_id, name, **overrides):
        values = {
            "id": clip_id,
            "name": name,
            "path": self.tmp / name,
            "duration": 1.0,
            "resolution": "1920x1080",
            "fps": 30.0,
            "format": "mp4",
            "size": MB,
            "imported_at": datetime(2026, 1, 1, 12, 0, 0),
        }
        values.update(overrides)
        return self._MediaClip(**values)

    def _make_clips(self):
        for name in ("beach.mp4", "city.mp4", "forest.mp4", "desert.mp4"):
            (self.tmp / name).write_bytes(b"x")
        return [
            self._clip(
                "a", "beach.mp4", duration=12.5, fps=30.0, size=int(4.2 * MB),
                imported_at=datetime(2026, 1, 3, 12, 0, 0),
            ),
            self._clip(
                "b", "city.mp4", display_name="City timelapse hero",
                duration=3.0, fps=24.0, size=2 * MB,
                imported_at=datetime(2026, 1, 1, 12, 0, 0),
                bin_id="bin1",
            ),
            self._clip(
                "c", "forest.mp4", duration=30.0, fps=60.0, size=9 * MB,
                imported_at=datetime(2026, 1, 2, 12, 0, 0),
            ),
            self._clip(
                "d", "desert.mp4", duration=7.25, fps=25.0, size=int(1.5 * MB),
                imported_at=datetime(2026, 1, 4, 12, 0, 0),
            ),
        ]

    def _visible_ids(self, panel=None):
        from PySide6.QtCore import Qt

        panel = panel or self.panel
        return [
            panel._clip_list.item(row).data(Qt.UserRole)
            for row in range(panel._clip_list.count())
        ]

    def _click_row(self, panel, row, modifiers=None):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        item = panel._clip_list.item(row)
        point = panel._clip_list.visualItemRect(item).center()
        QTest.mouseClick(
            panel._clip_list.viewport(),
            Qt.LeftButton,
            modifiers or Qt.NoModifier,
            point,
        )
        self.app.processEvents()

    def _set_sort(self, key):
        combo = self.panel._sort_combo
        combo.setCurrentIndex(combo.findData(key))
        self.app.processEvents()

    # -- list rendering -------------------------------------------------

    def test_list_text_format_and_extended_selection(self):
        from PySide6.QtWidgets import QListWidget

        self.assertEqual(
            self.panel._clip_list.selectionMode(),
            QListWidget.MultiSelection,
        )
        texts = [
            self.panel._clip_list.item(row).text()
            for row in range(self.panel._clip_list.count())
        ]
        # Default sort is Name A–Z: beach, City timelapse hero, desert, forest.
        self.assertEqual(self._visible_ids(), ["a", "b", "d", "c"])
        self.assertIn("beach.mp4 • 12.50s • 30fps • 1920x1080 • 4.2 MB", texts)

    def test_search_filters_by_label_and_name_case_insensitive(self):
        self.panel._search_edit.setText("CITY")
        self.app.processEvents()
        self.assertEqual(self._visible_ids(), ["b"])

        self.panel._search_edit.setText("timelapse")
        self.app.processEvents()
        self.assertEqual(self._visible_ids(), ["b"])

        self.panel._search_edit.setText("FOR")
        self.app.processEvents()
        self.assertEqual(self._visible_ids(), ["c"])

        self.panel._search_edit.setText("")
        self.app.processEvents()
        self.assertEqual(
            sorted(self._visible_ids()), ["a", "b", "c", "d"], "clear restores all"
        )

    # -- sorting ---------------------------------------------------------

    def test_sort_orders_and_master_order_untouched(self):
        self._set_sort("duration_asc")
        self.assertEqual(self._visible_ids(), ["b", "d", "a", "c"])
        self._set_sort("duration_desc")
        self.assertEqual(self._visible_ids(), ["c", "a", "d", "b"])
        self._set_sort("size")
        self.assertEqual(self._visible_ids(), ["d", "b", "a", "c"])
        self._set_sort("fps")
        self.assertEqual(self._visible_ids(), ["b", "d", "a", "c"])
        self._set_sort("date")
        self.assertEqual(self._visible_ids(), ["b", "c", "a", "d"])
        self._set_sort("name")
        self.assertEqual(self._visible_ids(), ["a", "b", "d", "c"])
        # Master order (saved order) is never mutated by view sorting.
        self.assertEqual(
            [clip.id for clip in self.panel._clips], ["a", "b", "c", "d"]
        )

    # -- multi-select -----------------------------------------------------

    def test_ctrl_shift_mouse_multiselect_and_details(self):
        from PySide6.QtCore import Qt

        self._click_row(self.panel, 0)
        self._click_row(self.panel, 2, Qt.ControlModifier)
        self._click_row(self.panel, 3, Qt.ShiftModifier)

        selected = self.panel.get_selected_clips()
        self.assertEqual([clip.id for clip in selected], ["a", "d", "c"])
        self.assertEqual(
            self.panel._detail_name.text(), "3 clips selected"
        )
        # Compat API stays: get_selected_clip() follows the current item.
        self.assertEqual(self.panel.get_selected_clip().id, "c")

    def test_plain_click_emits_but_ctrl_click_does_not_remit(self):
        from PySide6.QtCore import Qt

        emitted = []
        self.panel.clip_selected.connect(lambda data: emitted.append(data["id"]))
        self._click_row(self.panel, 0)
        self.assertEqual(emitted, ["a"], "plain click loads source monitor")
        self._click_row(self.panel, 2, Qt.ControlModifier)
        self.assertEqual(emitted, ["a"], "ctrl-click must not reload source")
        self.assertEqual(len(self.panel.get_selected_clips()), 2)

    def test_selection_preserved_across_set_clips_and_sort_change(self):
        from PySide6.QtCore import Qt

        self._click_row(self.panel, 0)
        self._click_row(self.panel, 1, Qt.ControlModifier)
        self.assertEqual(
            [c.id for c in self.panel.get_selected_clips()], ["a", "b"]
        )

        self.panel.set_clips(list(self.clips))
        self.assertEqual(
            [c.id for c in self.panel.get_selected_clips()], ["a", "b"],
            "set_clips rebuild must preserve selection ids",
        )

        self._set_sort("duration_desc")
        self.assertEqual(
            [c.id for c in self.panel.get_selected_clips()], ["a", "b"]
        )

    # -- bins strip ---------------------------------------------------------

    def test_bins_strip_counts_and_unsorted_filter(self):
        self.assertEqual(self.panel._all_bin_btn.text(), "All Clips (4)")
        self.assertEqual(self.panel._unsorted_bin_btn.text(), "Unsorted (3)")

        self.panel._unsorted_bin_btn.click()
        self.app.processEvents()
        self.assertEqual(sorted(self._visible_ids()), ["a", "c", "d"])

        self.panel._all_bin_btn.click()
        self.app.processEvents()
        self.assertEqual(len(self._visible_ids()), 4)

    # -- icon mode ----------------------------------------------------------

    def test_icon_mode_toggle_and_slider(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QListView

        self.assertFalse(self.panel._icon_size_slider.isEnabled())
        self.panel._icon_view_btn.click()
        self.app.processEvents()

        self.assertEqual(self.panel._clip_list.viewMode(), QListView.IconMode)
        self.assertTrue(self.panel._icon_size_slider.isEnabled())
        # Icon-mode item text is the label plus a duration badge line.
        lines = self.panel._clip_list.item(0).text().splitlines()
        self.assertEqual(lines[0], "beach.mp4")
        self.assertGreaterEqual(len(lines), 2)
        self.assertRegex(lines[1], r"^\d{2}:\d{2}:\d{2}$")

        self.panel._icon_size_slider.setValue(160)
        self.app.processEvents()
        self.assertEqual(self.panel._clip_list.iconSize(), self.panel._clip_list.iconSize())
        self.assertEqual(self.panel._clip_list.iconSize().width(), 160)
        self.assertEqual(self.panel._clip_list.iconSize().height(), 160)

        self.panel._list_view_btn.click()
        self.app.processEvents()
        self.assertEqual(self.panel._clip_list.viewMode(), QListView.ListMode)
        self.assertFalse(self.panel._icon_size_slider.isEnabled())
        self.assertEqual(Qt.Horizontal, self.panel._icon_size_slider.orientation())

    @unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not available")
    def test_icon_mode_shows_real_thumbnail(self):
        from src.core.media_cache import MediaAssetCache

        clip_path = self.tmp / "red.mp4"
        _make_red_clip(clip_path)
        clip = self._clip(
            "r", "red.mp4", duration=1.0, fps=10.0, resolution="160x120",
            size=clip_path.stat().st_size,
        )
        self.panel._asset_cache = MediaAssetCache(folder=self.tmp / "cache")
        self.panel.set_clips([clip])
        self.panel._icon_view_btn.click()
        self.app.processEvents()

        self.assertTrue(self.panel._thumb_pool.waitForDone(30000))
        self.app.processEvents()

        item = self.panel._clip_list.item(0)
        self.assertFalse(item.icon().isNull(), "icon-mode item has no thumbnail")

    # -- view state ---------------------------------------------------------

    def test_view_state_round_trip(self):
        from PySide6.QtWidgets import QListView

        self.panel._unsorted_bin_btn.click()
        self._set_sort("duration_desc")
        self.panel._icon_view_btn.click()
        self.panel._icon_size_slider.setValue(144)
        self.app.processEvents()

        state = self.panel.view_state()
        self.assertEqual(
            state,
            {
                "mode": "icon",
                "sort": "duration_desc",
                "icon_size": 144,
                "selected_bin_id": "unsorted",
            },
        )

        from src.ui.panels.media_bin import MediaBinPanel

        other = MediaBinPanel()
        self.addCleanup(other.deleteLater)
        other.set_clips(list(self.clips))
        other.apply_view_state(state)
        self.app.processEvents()

        self.assertEqual(other._view_mode, "icon")
        self.assertEqual(other._sort_mode, "duration_desc")
        self.assertEqual(other._icon_size, 144)
        self.assertEqual(other._bin_filter, "unsorted")
        self.assertEqual(other._clip_list.viewMode(), QListView.IconMode)
        self.assertEqual(other._icon_size_slider.value(), 144)
        self.assertEqual(other._sort_combo.currentData(), "duration_desc")
        self.assertEqual(self._visible_ids(other), ["c", "a", "d"])

    def test_apply_view_state_tolerates_bad_values(self):
        self.panel.apply_view_state(None)
        self.panel.apply_view_state("junk")
        self.panel.apply_view_state(
            {"mode": "grid", "sort": "nope", "icon_size": "abc",
             "selected_bin_id": "xyz"}
        )
        self.assertEqual(self.panel._view_mode, "list")
        self.assertEqual(self.panel._sort_mode, "name")
        self.assertEqual(self.panel._bin_filter, "all")

        self.panel.apply_view_state({"icon_size": 9999})
        self.assertEqual(self.panel._icon_size, 192)

    # -- Bug 3 drag contract with multi-select ------------------------------

    def test_multi_select_mime_carries_all_urls(self):
        from PySide6.QtCore import Qt

        lst = self.panel._clip_list
        lst.setCurrentItem(lst.item(0))
        for row in (0, 1):
            lst.item(row).setSelected(True)

        mime = lst.mimeData(lst.selectedIndexes())
        urls = [Path(url.toLocalFile()).as_posix() for url in mime.urls()]
        expected = [
            (self.tmp / name).resolve().as_posix()
            for name in ("beach.mp4", "city.mp4")
        ]
        self.assertEqual(urls, expected)
        payload = bytes(mime.data("application/x-talib-clip")).decode("utf-8")
        self.assertEqual(
            [Path(line).as_posix() for line in payload.splitlines() if line],
            expected,
        )
        self.assertTrue(lst.dragEnabled())

    # -- Step 3 bins: rows, CRUD intent, drag-to-bin -------------------------

    def _set_panel_bins(self, panel=None):
        from src.app.project import Bin

        panel = panel or self.panel
        panel.set_bins(
            [Bin(id="bin1", name="Wedding"), Bin(id="b2", name="Travel")]
        )
        return panel

    def test_set_bins_rows_counts_and_named_filter(self):
        self._set_panel_bins()
        self.assertEqual(
            self.panel._bin_buttons["bin1"].text(), "Wedding (1)"
        )
        self.assertEqual(self.panel._bin_buttons["b2"].text(), "Travel (0)")
        self.assertEqual(self.panel._all_bin_btn.text(), "All Clips (4)")
        self.assertEqual(self.panel._unsorted_bin_btn.text(), "Unsorted (3)")

        self.panel._bin_buttons["bin1"].click()
        self.app.processEvents()
        self.assertEqual(self._visible_ids(), ["b"])

        self.panel._bin_buttons["b2"].click()
        self.app.processEvents()
        self.assertEqual(self._visible_ids(), [])

        self.panel._all_bin_btn.click()
        self.app.processEvents()
        self.assertEqual(len(self._visible_ids()), 4)

    def test_new_bin_dialog_emits_name_and_guards(self):
        from unittest.mock import patch

        import src.ui.panels.media_bin as mb_module

        created = []
        self.panel.bin_created.connect(created.append)

        with patch.object(
            mb_module.QInputDialog, "getText", return_value=("Alpha", True)
        ):
            self.panel._on_new_bin_clicked()
        self.assertEqual(created, ["Alpha"])

        with patch.object(
            mb_module.QInputDialog, "getText", return_value=("", False)
        ):
            self.panel._on_new_bin_clicked()
        with patch.object(
            mb_module.QInputDialog, "getText", return_value=("   ", True)
        ):
            self.panel._on_new_bin_clicked()
        self.assertEqual(created, ["Alpha"], "cancel/blank must not emit")

    def test_rename_bin_dialog_emits_current_name_prefilled(self):
        from unittest.mock import patch

        import src.ui.panels.media_bin as mb_module

        self._set_panel_bins()
        renamed = []
        self.panel.rename_bin_requested.connect(
            lambda bid, name: renamed.append((bid, name))
        )
        calls = []

        def fake_get_text(*args, **kwargs):
            calls.append((args, kwargs))
            return ("Vows", True)

        with patch.object(mb_module.QInputDialog, "getText", fake_get_text):
            self.panel._prompt_rename_bin("bin1")
        self.assertEqual(renamed, [("bin1", "Vows")])
        self.assertEqual(calls[0][1].get("text"), "Wedding")

    def test_delete_bin_confirm_wording_and_emit(self):
        from unittest.mock import patch

        from PySide6.QtWidgets import QMessageBox

        import src.ui.panels.media_bin as mb_module

        self._set_panel_bins()
        deleted = []
        self.panel.delete_bin_requested.connect(deleted.append)
        seen = {}

        def fake_question(parent, title, text, buttons, default):
            seen["title"] = title
            seen["text"] = text
            return QMessageBox.Yes

        with patch.object(mb_module.QMessageBox, "question", fake_question):
            self.panel._prompt_delete_bin("bin1")
        self.assertEqual(deleted, ["bin1"])
        self.assertIn("Wedding", seen["text"])
        self.assertIn("Unsorted", seen["text"])
        self.assertIn("NOT be deleted", seen["text"])

        with patch.object(
            mb_module.QMessageBox, "question", return_value=QMessageBox.No
        ):
            self.panel._prompt_delete_bin("bin1")
        self.assertEqual(deleted, ["bin1"], "declined confirm must not emit")

    def test_bin_row_context_menu_policy_and_double_click_rename(self):
        from unittest.mock import patch

        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent

        import src.ui.panels.media_bin as mb_module

        self._set_panel_bins()
        button = self.panel._bin_buttons["bin1"]
        self.assertEqual(button.contextMenuPolicy(), Qt.CustomContextMenu)

        renamed = []
        self.panel.rename_bin_requested.connect(
            lambda bid, name: renamed.append((bid, name))
        )
        event = QMouseEvent(
            QEvent.MouseButtonDblClick,
            QPointF(5, 5),
            Qt.LeftButton,
            Qt.LeftButton,
            Qt.NoModifier,
        )
        with patch.object(
            mb_module.QInputDialog, "getText", return_value=("Double", True)
        ):
            self.assertTrue(self.app.sendEvent(button, event))
        self.app.processEvents()
        self.assertEqual(renamed, [("bin1", "Double")])

    def test_drop_mime_on_bin_and_unsorted_emits_move_ids(self):
        from PySide6.QtCore import QPointF, Qt, QUrl
        from PySide6.QtCore import QMimeData
        from PySide6.QtGui import QDragEnterEvent, QDropEvent

        self._set_panel_bins()
        moves = []
        self.panel.move_clips_requested.connect(
            lambda ids, bid: moves.append((list(ids), bid))
        )

        def drop_on(widget, names):
            mime = QMimeData()
            mime.setUrls(
                [
                    QUrl.fromLocalFile(str((self.tmp / name).resolve()))
                    for name in names
                ]
            )
            # Qt only dispatches dropEvent to the current drop widget, which is
            # set by an accepted DragEnter (the real drag manager sends both).
            enter = QDragEnterEvent(
                QPointF(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier
            )
            self.app.sendEvent(widget, enter)
            event = QDropEvent(
                QPointF(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier
            )
            self.app.sendEvent(widget, event)
            self.app.processEvents()

        # Unknown paths are skipped; known ones keep mime order.
        drop_on(
            self.panel._bin_buttons["bin1"],
            ["beach.mp4", "nope.mp4", "forest.mp4"],
        )
        self.assertEqual(moves, [(["a", "c"], "bin1")])

        drop_on(self.panel._unsorted_bin_btn, ["desert.mp4"])
        self.assertEqual(moves[-1], (["d"], None))

        # All Clips is filter-only: drops there are a no-op.
        drop_on(self.panel._all_bin_btn, ["beach.mp4"])
        self.assertEqual(len(moves), 2)

    def test_view_state_named_bin_round_trip_and_fallback(self):
        from src.ui.panels.media_bin import MediaBinPanel

        self._set_panel_bins()
        self.panel._bin_buttons["bin1"].click()
        self.app.processEvents()
        state = self.panel.view_state()
        self.assertEqual(state["selected_bin_id"], "bin1")

        other = MediaBinPanel()
        self.addCleanup(other.deleteLater)
        other.set_clips(list(self.clips))
        self._set_panel_bins(other)
        other.apply_view_state(state)
        self.app.processEvents()
        self.assertEqual(other._bin_filter, "bin1")
        self.assertEqual(self._visible_ids(other), ["b"])
        self.assertTrue(other._bin_buttons["bin1"].isChecked())

        # Removing the active bin falls back to All Clips.
        self.panel.set_bins([])
        self.assertEqual(self.panel._bin_filter, "all")
        self.assertEqual(len(self._visible_ids()), 4)
        self.assertTrue(self.panel._all_bin_btn.isChecked())

    def test_panel_creation_has_no_qss_parse_warnings(self):
        from PySide6.QtCore import qInstallMessageHandler

        from src.ui.panels.media_bin import MediaBinPanel

        messages = []

        def handler(mode, context, message):
            messages.append(message)

        previous = qInstallMessageHandler(handler)
        try:
            probe = MediaBinPanel()
            probe.set_bins([])
            probe.show()
            self.app.processEvents()
        finally:
            qInstallMessageHandler(previous)
            probe.close()
            probe.deleteLater()
            self.app.processEvents()
        parse_warnings = [
            m for m in messages if "Could not parse stylesheet" in m
        ]
        self.assertEqual(parse_warnings, [])

    # -- Step 4: bulk action buttons (remove / proxy) ------------------------

    def test_action_buttons_enable_and_emit_in_row_order(self):
        panel = self.panel
        self.assertFalse(panel._remove_btn.isEnabled())
        self.assertFalse(panel._proxy_btn.isEnabled())

        removed = []
        proxied = []
        panel.remove_clips_requested.connect(removed.append)
        panel.proxy_clips_requested.connect(proxied.append)

        lst = panel._clip_list
        lst.setCurrentItem(lst.item(0))
        lst.item(0).setSelected(True)
        lst.item(2).setSelected(True)
        self.app.processEvents()
        self.assertTrue(panel._remove_btn.isEnabled())
        self.assertTrue(panel._proxy_btn.isEnabled())

        by_id = {clip.id: clip for clip in self.clips}
        panel._proxy_btn.click()
        self.assertEqual(
            proxied[0],
            [str(by_id["a"].path), str(by_id["d"].path)],
        )
        panel._remove_btn.click()
        self.assertEqual(removed[0], ["a", "d"])

        lst.clearSelection()
        self.app.processEvents()
        self.assertFalse(panel._remove_btn.isEnabled())
        self.assertFalse(panel._proxy_btn.isEnabled())

    def test_x_talib_clip_single_path_payload_unchanged(self):
        lst = self.panel._clip_list
        lst.clearSelection()
        lst.setCurrentItem(lst.item(1))
        lst.item(1).setSelected(True)

        mime = lst.mimeData(lst.selectedIndexes())
        payload = bytes(mime.data("application/x-talib-clip")).decode("utf-8")
        self.assertEqual(
            Path(payload).as_posix(),
            (self.tmp / "city.mp4").resolve().as_posix(),
        )
        self.assertNotIn("\n", payload)


    # -- Step 5: offline badge, clip context menu, properties ------------

    def test_offline_badge_and_details_status(self):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor

        from src.ui.colors import PALETTE

        gone = self._clip("gone", "gone.mp4")
        self.panel.set_clips(self.clips + [gone])
        self.app.processEvents()
        item = None
        for row in range(self.panel._clip_list.count()):
            candidate = self.panel._clip_list.item(row)
            if candidate.data(Qt.UserRole) == "gone":
                item = candidate
        self.assertIsNotNone(item)
        self.assertTrue(item.text().startswith("⚠ OFFLINE — gone.mp4"))
        self.assertEqual(item.foreground().color(), QColor(PALETTE["danger"]))

        self.panel._clip_list.setCurrentItem(item)
        item.setSelected(True)
        self.panel._selected_clip = gone
        self.panel._update_details()
        info = self.panel._detail_info.text()
        self.assertIn("Status: Missing — file not found", info)
        self.assertIn(str(gone.path), info)

    def test_clip_context_menu_actions_and_bulk_labels(self):
        from unittest.mock import patch

        from src.ui.panels import media_bin as mb

        renamed = []
        revealed = []
        proxied = []
        self.panel.rename_clip_requested.connect(
            lambda cid, name: renamed.append((cid, name))
        )
        self.panel.reveal_clip_requested.connect(revealed.append)
        self.panel.proxy_clips_requested.connect(proxied.append)

        clip_a = self.clips[0]
        menu = self.panel._build_clip_menu(clip_a, [clip_a])
        texts = [a.text() for a in menu.actions() if not a.isSeparator()]
        self.assertEqual(
            texts,
            [
                "Rename…",
                "Reveal in Explorer",
                "Add to Timeline",
                "Generate Proxy",
                "Remove from Project…",
                "Properties…",
            ],
        )
        with patch.object(
            mb.QInputDialog, "getText", return_value=("Beach Sunset", True)
        ):
            menu.actions()[0].trigger()
        self.assertEqual(renamed, [("a", "Beach Sunset")])
        self.assertTrue((self.tmp / "beach.mp4").is_file())

        menu.actions()[1].trigger()
        self.assertEqual(revealed, [str(clip_a.path)])

        self.panel._clip_list.item(0).setSelected(True)
        self.panel._clip_list.item(1).setSelected(True)
        targets = self.panel.get_selected_clips()
        menu2 = self.panel._build_clip_menu(clip_a, targets)
        texts2 = [a.text() for a in menu2.actions() if not a.isSeparator()]
        self.assertIn("Add to Timeline (2 clips)", texts2)
        self.assertIn("Generate Proxy (2 clips)", texts2)
        self.assertIn("Remove from Project… (2 clips)", texts2)
        proxy_action = [
            a for a in menu2.actions() if a.text().startswith("Generate Proxy")
        ][0]
        proxy_action.trigger()
        self.assertEqual(len(proxied), 1)
        self.assertEqual(len(proxied[0]), 2)

    def test_clip_properties_action_opens_dialog(self):
        from unittest.mock import patch

        from src.ui.panels import media_bin as mb

        clip_a = self.clips[0]
        with patch.object(
            mb.ClipPropertiesDialog, "exec", return_value=0
        ) as mock_exec:
            menu = self.panel._build_clip_menu(clip_a, [clip_a])
            props = [a for a in menu.actions() if a.text() == "Properties…"][0]
            props.trigger()
        mock_exec.assert_called()


    def test_active_bin_id_mapping(self):
        self.assertIsNone(self.panel.active_bin_id())  # All Clips
        self.panel._unsorted_bin_btn.click()
        self.app.processEvents()
        self.assertIsNone(self.panel.active_bin_id())  # Unsorted
        self._set_panel_bins()
        self.panel._bin_buttons["bin1"].click()
        self.app.processEvents()
        self.assertEqual(self.panel.active_bin_id(), "bin1")
        self.panel.set_bins([])
        self.assertIsNone(self.panel.active_bin_id())


if __name__ == "__main__":
    unittest.main()
