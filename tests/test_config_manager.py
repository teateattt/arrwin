import json
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from config_manager import (
    MAX_WINDOW_HEIGHT,
    MAX_WINDOW_OFFSET,
    MAX_WINDOW_OPACITY,
    MAX_WINDOW_WIDTH,
    MIN_WINDOW_HEIGHT,
    MIN_WINDOW_OFFSET,
    MIN_WINDOW_OPACITY,
    MIN_WINDOW_WIDTH,
    ConfigManager,
)


class ConfigValidationTests(unittest.TestCase):
    def test_loaded_values_are_clamped(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(
                json.dumps({
                    "window_width": -1,
                    "window_height": 0,
                    "window_offset": 9999,
                    "window_opacity": 1,
                }),
                encoding="utf-8",
            )

            manager = ConfigManager(path)

            self.assertEqual(manager.get_window_width(), MIN_WINDOW_WIDTH)
            self.assertEqual(manager.get_window_height(), MIN_WINDOW_HEIGHT)
            self.assertEqual(manager.get_window_offset(), MAX_WINDOW_OFFSET)
            self.assertEqual(manager.get_window_opacity(), MIN_WINDOW_OPACITY)

    def test_setters_clamp_and_persist(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            manager = ConfigManager(path)

            self.assertTrue(manager.set_window_size(99999, -100))
            self.assertTrue(manager.set_window_offset(-10))
            self.assertTrue(manager.set_window_opacity(101))

            self.assertEqual(manager.get_window_width(), MAX_WINDOW_WIDTH)
            self.assertEqual(manager.get_window_height(), MIN_WINDOW_HEIGHT)
            self.assertEqual(manager.get_window_offset(), MIN_WINDOW_OFFSET)
            self.assertEqual(manager.get_window_opacity(), MAX_WINDOW_OPACITY)
            self.assertTrue(path.exists())

    def test_save_failure_records_error(self):
        with TemporaryDirectory() as directory:
            with redirect_stderr(StringIO()):
                manager = ConfigManager(Path(directory))
                self.assertFalse(manager.set_window_opacity(95))
            self.assertIsNotNone(manager.last_error)


if __name__ == "__main__":
    unittest.main()
