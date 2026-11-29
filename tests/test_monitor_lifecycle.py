import unittest
from unittest.mock import patch

import win32con

import window_occlusion_monitor
from cursor_raise_monitor import CursorRaiseMonitor
from window_occlusion_monitor import (
    WindowOcclusionMonitor,
    _clear_topmost,
)


class FakeThread:
    def __init__(self, alive):
        self.alive = alive
        self.join_calls = []

    def is_alive(self):
        return self.alive

    def join(self, timeout=None):
        self.join_calls.append(timeout)


class MonitorLifecycleTests(unittest.TestCase):
    def test_occlusion_monitor_keeps_live_thread_after_timeout(self):
        monitor = WindowOcclusionMonitor()
        thread = FakeThread(alive=True)
        monitor._thread = thread

        self.assertFalse(monitor.stop(timeout=0.1))
        self.assertIs(monitor._thread, thread)
        self.assertEqual(thread.join_calls, [0.1])

    def test_cursor_monitor_keeps_live_thread_after_timeout(self):
        monitor = CursorRaiseMonitor()
        thread = FakeThread(alive=True)
        monitor._thread = thread

        self.assertFalse(monitor.stop(timeout=0.1))
        self.assertIs(monitor._thread, thread)
        self.assertEqual(thread.join_calls, [0.1])

    def test_completed_thread_reference_is_cleared(self):
        monitor = WindowOcclusionMonitor()
        monitor._thread = FakeThread(alive=False)

        self.assertTrue(monitor.stop(timeout=0.1))
        self.assertIsNone(monitor._thread)

    def test_clear_topmost_retries_until_style_is_removed(self):
        class FakeUser32:
            def __init__(self):
                self.calls = 0

            def SetWindowPos(self, *args):
                self.calls += 1
                return True

        fake_user32 = FakeUser32()
        with patch.object(window_occlusion_monitor, "_user32", fake_user32):
            with patch.object(
                window_occlusion_monitor.win32gui,
                "GetWindowLong",
                side_effect=[win32con.WS_EX_TOPMOST, 0],
            ):
                self.assertTrue(_clear_topmost(123, 0))

        self.assertEqual(fake_user32.calls, 2)


if __name__ == "__main__":
    unittest.main()
