"""Virtual desktop and physical monitor source resolution."""

import logging

import win32api
import win32con

try:
    from pyvda import AppView as _DefaultAppView
    from pyvda import get_virtual_desktops as _default_virtual_desktops
except ImportError:
    _DefaultAppView = None
    _default_virtual_desktops = None


logger = logging.getLogger(__name__)
PYVDA_AVAILABLE = _default_virtual_desktops is not None


class DesktopService:
    """Resolve visible windows against virtual desktops or monitors."""

    def __init__(
        self,
        virtual_desktops_provider=None,
        app_view_factory=None,
    ):
        self._virtual_desktops_provider = (
            virtual_desktops_provider
            if virtual_desktops_provider is not None
            else _default_virtual_desktops
        )
        self._app_view_factory = (
            app_view_factory
            if app_view_factory is not None
            else _DefaultAppView
        )

    @property
    def virtual_desktops_available(self):
        return self._virtual_desktops_provider is not None

    @staticmethod
    def all_source():
        return {
            'kind': 'all',
            'id': None,
            'name': '全部桌面',
        }

    def refresh_sources(self):
        """Return all-desktop plus available virtual or physical sources."""
        if self._virtual_desktops_provider is not None:
            try:
                desktops = self._virtual_desktops_provider()
                if desktops:
                    sources = [self.all_source()]
                    for index, desktop in enumerate(desktops, 1):
                        sources.append({
                            'kind': 'virtual',
                            'id': str(desktop.id).upper(),
                            'name': f"桌面 {index}",
                        })
                    return sources
            except Exception:
                logger.exception("获取虚拟桌面失败，回退到物理显示器")
        return self.physical_monitor_sources()

    def physical_monitor_sources(self):
        """Return all-desktop plus each physical display."""
        sources = [self.all_source()]
        try:
            monitors = win32api.EnumDisplayMonitors(None, None)
        except Exception:
            logger.exception("枚举物理显示器失败")
            return sources

        for hmonitor, hdc, monitor_rect in monitors:
            del hdc, monitor_rect
            try:
                work_area = win32api.GetMonitorInfo(hmonitor).get('Work')
                if not work_area:
                    continue
                left, top, right, bottom = work_area
                sources.append({
                    'kind': 'monitor',
                    'id': int(hmonitor),
                    'name': (
                        f"显示器 {len(sources)} "
                        f"({right - left}x{bottom - top})"
                    ),
                })
            except Exception:
                logger.exception("获取物理显示器信息失败")
        return sources

    @staticmethod
    def resolve_source(selected_name, names, sources):
        """Resolve a combobox value to a desktop source."""
        if selected_name in names:
            index = names.index(selected_name)
            if index < len(sources):
                return sources[index]
        logger.warning(
            "无法解析桌面选择 %r，回退到全部桌面",
            selected_name,
        )
        return sources[0]

    def get_window_desktop_id(self, hwnd):
        """Return the uppercase virtual desktop id for a window."""
        if self._app_view_factory is None:
            return None
        try:
            app_view = self._app_view_factory(hwnd)
            return str(app_view.desktop.id).upper()
        except Exception:
            logger.debug("获取窗口虚拟桌面失败", exc_info=True)
            return None

    def window_matches_source(self, hwnd, source):
        """Return whether a window belongs to the selected source."""
        if source['kind'] == 'virtual':
            desktop_id = self.get_window_desktop_id(hwnd)
            return (
                desktop_id is not None
                and desktop_id == str(source['id']).upper()
            )
        if source['kind'] == 'monitor':
            try:
                current = win32api.MonitorFromWindow(
                    hwnd,
                    win32con.MONITOR_DEFAULTTONEAREST,
                )
                return int(current) == int(source['id'])
            except Exception:
                logger.debug("获取窗口显示器失败", exc_info=True)
                return False
        return True
