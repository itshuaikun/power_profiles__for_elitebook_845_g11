from __future__ import annotations

import unittest

from power_profile.models import BUILTIN_PRESETS
from power_profile.tui import _build_preset_button_map


class TuiHelpersTest(unittest.TestCase):
    def test_build_preset_button_map_uses_textual_safe_ids(self) -> None:
        button_map = _build_preset_button_map(BUILTIN_PRESETS)

        self.assertEqual(len(button_map), len(BUILTIN_PRESETS))
        self.assertEqual(set(button_map.values()), set(BUILTIN_PRESETS))
        for button_id in button_map:
            self.assertTrue(button_id.startswith("preset_"))
            self.assertNotIn(":", button_id)

