import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import app_logging


class LoggingPathTests(unittest.TestCase):
    def test_explicit_base_directory(self):
        with TemporaryDirectory() as directory:
            self.assertEqual(
                app_logging.log_file_path(directory),
                Path(directory) / "arrwin.log",
            )

    def test_frozen_log_is_next_to_executable(self):
        with TemporaryDirectory() as directory:
            executable = Path(directory) / "arrange_windows_gui.exe"
            with patch.object(app_logging.sys, "frozen", True, create=True):
                with patch.object(
                    app_logging.sys,
                    "executable",
                    str(executable),
                ):
                    self.assertEqual(
                        app_logging.log_file_path(),
                        executable.parent / "arrwin.log",
                    )


if __name__ == "__main__":
    unittest.main()
