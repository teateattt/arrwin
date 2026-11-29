import unittest
from unittest.mock import patch

from PIL import Image

from window_catalog import WindowCatalog, is_monochrome_icon


class FakeDesktopService:
    def window_matches_source(self, hwnd, source):
        del source
        return hwnd == 10


class WindowCatalogTests(unittest.TestCase):
    def test_monochrome_icon_detection(self):
        gray = Image.new("RGBA", (4, 4), (128, 128, 128, 255))
        color = Image.new("RGBA", (4, 4), (220, 20, 20, 255))

        self.assertTrue(is_monochrome_icon(gray, minimum_pixels=4))
        self.assertFalse(is_monochrome_icon(color, minimum_pixels=4))

    def test_collect_rows_keeps_metadata_without_tk(self):
        catalog = WindowCatalog(FakeDesktopService())
        catalog.get_window_process_info = lambda hwnd: {
            "pid": 123,
            "cmdline": "app.exe --test",
            "exe_path": "C:\\app.exe",
        }
        catalog.get_window_icon_image = lambda *args, **kwargs: "icon"

        with patch(
            "window_catalog.win32gui.IsWindow",
            side_effect=lambda hwnd: hwnd != 0,
        ):
            with patch(
                "window_catalog.win32gui.GetWindowText",
                return_value="Test Window",
            ):
                with patch(
                    "window_catalog.win32gui.GetWindowRect",
                    return_value=(0, 0, 800, 600),
                ):
                    rows, skipped = catalog.collect_rows(
                        [10, 0],
                        foreground_rgb=(255, 255, 255),
                        theme_mode="dark",
                    )

        self.assertEqual(skipped, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["hwnd"], 10)
        self.assertEqual(rows[0]["icon_image"], "icon")


if __name__ == "__main__":
    unittest.main()
