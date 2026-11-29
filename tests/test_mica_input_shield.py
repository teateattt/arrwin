import unittest
from unittest.mock import patch

import win32con

import mica_input_shield
from mica_input_shield import (
    MICA_INPUT_DRAG_THRESHOLD,
    MICA_INPUT_SHIELD_ALPHA,
    build_input_shield_ex_style,
    drag_threshold_reached,
    post_caption_drag,
)


class MicaInputShieldStyleTests(unittest.TestCase):
    def test_shield_uses_nonzero_alpha(self):
        self.assertEqual(MICA_INPUT_SHIELD_ALPHA, 1)

    def test_shield_is_hit_testable_and_hidden_from_task_switching(self):
        style = build_input_shield_ex_style(win32con.WS_EX_TRANSPARENT)

        self.assertTrue(style & win32con.WS_EX_LAYERED)
        self.assertTrue(style & win32con.WS_EX_TOOLWINDOW)
        self.assertTrue(style & win32con.WS_EX_NOACTIVATE)
        self.assertFalse(style & win32con.WS_EX_TRANSPARENT)

    def test_drag_requires_threshold_movement(self):
        threshold = MICA_INPUT_DRAG_THRESHOLD
        self.assertFalse(
            drag_threshold_reached(
                (100, 100),
                (100 + threshold - 1, 100),
            )
        )
        self.assertTrue(
            drag_threshold_reached(
                (100, 100),
                (100 + threshold, 100),
            )
        )

    def test_caption_drag_is_posted_asynchronously(self):
        with patch.object(
            mica_input_shield.win32gui,
            "PostMessage",
            return_value=True,
        ) as post_message:
            result = post_caption_drag(123, (100, 200))

        self.assertTrue(result)
        post_message.assert_called_once_with(
            123,
            win32con.WM_NCLBUTTONDOWN,
            win32con.HTCAPTION,
            (200 << 16) | 100,
        )


if __name__ == "__main__":
    unittest.main()
