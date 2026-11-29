import unittest
from unittest.mock import patch

from arrange_windows_gui import WindowArranger


class PhysicalMonitorSourceTests(unittest.TestCase):
    def test_physical_monitors_use_return_value_enumeration(self):
        app = WindowArranger.__new__(WindowArranger)
        monitors = [
            (101, 0, (0, 0, 1920, 1080)),
            (202, 0, (1920, 0, 3840, 1080)),
        ]

        with patch(
            "arrange_windows_gui.win32api.EnumDisplayMonitors",
            return_value=monitors,
        ):
            with patch(
                "arrange_windows_gui.win32api.GetMonitorInfo",
                side_effect=[
                    {"Work": (0, 0, 1920, 1040)},
                    {"Work": (1920, 0, 3840, 1040)},
                ],
            ):
                sources = app._collect_physical_monitor_sources()

        self.assertEqual(
            [source["kind"] for source in sources],
            ["all", "monitor", "monitor"],
        )
        self.assertEqual(
            [source["id"] for source in sources[1:]],
            [101, 202],
        )


if __name__ == "__main__":
    unittest.main()
