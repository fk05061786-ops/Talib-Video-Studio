"""Tests for Qt-free workspace layout persistence helpers.

These run without PySide6: they only cover the payload encoding/validation
that the main window stores inside the project ``view`` dictionary.
"""

import unittest

from src.core.workspace_state import (
    decode_dock_state,
    encode_dock_state,
    normalize_workspace,
)


class WorkspaceStateTests(unittest.TestCase):
    def test_dock_state_round_trip(self):
        payload = b"\x00\x01binary dock state"
        encoded = encode_dock_state(payload)
        self.assertIsInstance(encoded, str)
        self.assertEqual(decode_dock_state(encoded), payload)

    def test_decode_rejects_malformed_payload(self):
        self.assertIsNone(decode_dock_state("not base64!!"))
        self.assertIsNone(decode_dock_state(""))

    def test_normalize_keeps_valid_fields(self):
        state = {
            "docks": encode_dock_state(b"dock"),
            "splitter": [600, 400],
            "panels": {"media_bin_dock": True, "export_dock": False},
        }
        result = normalize_workspace(state)
        self.assertEqual(result["docks"], state["docks"])
        self.assertEqual(result["splitter"], [600, 400])
        self.assertEqual(
            result["panels"],
            {"media_bin_dock": True, "export_dock": False},
        )

    def test_normalize_drops_malformed_fields(self):
        result = normalize_workspace(
            {
                "docks": "***",
                "splitter": [1, 2, 3],
                "panels": "not-a-dict",
            }
        )
        self.assertEqual(result, {})

    def test_normalize_clamps_negative_sizes(self):
        result = normalize_workspace({"splitter": [-10, 250]})
        self.assertEqual(result["splitter"], [0, 250])

    def test_normalize_rejects_non_dict(self):
        self.assertEqual(normalize_workspace(None), {})
        self.assertEqual(normalize_workspace([1, 2]), {})


if __name__ == "__main__":
    unittest.main()
