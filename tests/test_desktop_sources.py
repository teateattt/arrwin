import unittest
from unittest.mock import patch

from desktop_service import DesktopService


class PhysicalMonitorSourceTests(unittest.TestCase):
    def test_physical_monitors_use_return_value_enumeration(self):
        service = DesktopService(virtual_desktops_provider=lambda: [])
        monitors = [
            (101, 0, (0, 0, 1920, 1080)),
            (202, 0, (1920, 0, 3840, 1080)),
        ]

        with patch(
            "desktop_service.win32api.EnumDisplayMonitors",
            return_value=monitors,
        ):
            with patch(
                "desktop_service.win32api.GetMonitorInfo",
                side_effect=[
                    {"Work": (0, 0, 1920, 1040)},
                    {"Work": (1920, 0, 3840, 1040)},
                ],
            ):
                sources = service.physical_monitor_sources()

        self.assertEqual(
            [source["kind"] for source in sources],
            ["all", "monitor", "monitor"],
        )
        self.assertEqual(
            [source["id"] for source in sources[1:]],
            [101, 202],
        )

    def test_virtual_desktops_are_preferred_when_available(self):
        class FakeDesktop:
            def __init__(self, desktop_id):
                self.id = desktop_id

        service = DesktopService(
            virtual_desktops_provider=lambda: [
                FakeDesktop("desktop-a"),
                FakeDesktop("desktop-b"),
            ]
        )

        sources = service.refresh_sources()

        self.assertEqual(
            [source["kind"] for source in sources],
            ["all", "virtual", "virtual"],
        )
        self.assertEqual(sources[1]["id"], "DESKTOP-A")

    def test_window_matches_virtual_and_monitor_sources(self):
        class FakeDesktop:
            id = "desktop-a"

        class FakeAppView:
            desktop = FakeDesktop()

        service = DesktopService(
            virtual_desktops_provider=lambda: [],
            app_view_factory=lambda hwnd: FakeAppView(),
        )
        self.assertTrue(service.window_matches_source(
            10,
            {"kind": "virtual", "id": "DESKTOP-A"},
        ))
        with patch(
            "desktop_service.win32api.MonitorFromWindow",
            return_value=202,
        ):
            self.assertTrue(service.window_matches_source(
                10,
                {"kind": "monitor", "id": 202},
            ))


if __name__ == "__main__":
    unittest.main()
