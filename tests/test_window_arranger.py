import unittest
from unittest.mock import patch

from window_arranger import arrange_windows


class WindowArrangerTests(unittest.TestCase):
    def test_moves_valid_windows_and_skips_invalid_handles(self):
        moved = []

        with patch("window_arranger.logger"):
            result = arrange_windows(
                [11, 0, 22],
                offset=35,
                is_window=lambda hwnd: hwnd != 0,
                get_window_rect=lambda hwnd: (0, 0, 500, 400),
                move_window=lambda *args: moved.append(args),
            )

        self.assertEqual(result.moved_count, 2)
        self.assertEqual(result.skipped_count, 1)
        self.assertEqual(
            moved,
            [
                (11, 0, 105, 500, 400, True),
                (22, 35, 70, 500, 400, True),
            ],
        )


if __name__ == "__main__":
    unittest.main()
