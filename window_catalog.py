"""Window enumeration, process metadata, and icon extraction."""

import ctypes
import logging
import threading

from PIL import Image
import psutil
import win32api
import win32gui
import win32process

from window_occlusion_monitor import is_current_process_window


WINDOW_ICON_CACHE_LIMIT = 256


logger = logging.getLogger(__name__)


def is_monochrome_icon(image, minimum_pixels=8, max_channel_span=24):
    """Return whether opaque icon pixels form a low-saturation image."""
    opaque_pixels = [
        pixel[:3]
        for pixel in image.getdata()
        if pixel[3] >= 200
    ]
    if len(opaque_pixels) < minimum_pixels:
        return False
    average_span = sum(
        max(pixel) - min(pixel)
        for pixel in opaque_pixels
    ) / len(opaque_pixels)
    return average_span <= max_channel_span


class WindowCatalog:
    """Collect regular window metadata without touching Tk."""

    def __init__(self, desktop_service, icon_cache_limit=WINDOW_ICON_CACHE_LIMIT):
        self.desktop_service = desktop_service
        self.icon_cache_limit = icon_cache_limit
        self._icon_cache = {}
        self._icon_cache_lock = threading.Lock()

    @property
    def icon_cache_size(self):
        with self._icon_cache_lock:
            return len(self._icon_cache)

    @staticmethod
    def is_normal_window(
        hwnd,
        screen_width=None,
        screen_height=None,
    ):
        """Return whether a handle looks like a selectable regular window."""
        if not win32gui.IsWindowVisible(hwnd):
            return False
        if win32gui.IsIconic(hwnd):
            return False
        title = win32gui.GetWindowText(hwnd)
        if not title:
            return False
        try:
            rect = win32gui.GetWindowRect(hwnd)
            width = rect[2] - rect[0]
            height = rect[3] - rect[1]
            if width < 200 or height < 200:
                return False
            if screen_width is None:
                screen_width = win32api.GetSystemMetrics(0)
            if screen_height is None:
                screen_height = win32api.GetSystemMetrics(1)
            return not (
                width > screen_width * 0.95
                and height > screen_height * 0.95
            )
        except Exception:
            logger.warning("检查窗口信息失败", exc_info=True)
            return False

    def get_visible_windows(self, source):
        """Enumerate windows matching one desktop or monitor source."""
        handles = []

        def callback(hwnd, _):
            if is_current_process_window(hwnd):
                return True
            if (
                self.is_normal_window(hwnd)
                and self.desktop_service.window_matches_source(hwnd, source)
            ):
                handles.append(hwnd)
            return True

        win32gui.EnumWindows(callback, None)
        return handles

    def get_window_process_info(self, hwnd):
        """Return process metadata for a window."""
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            cmdline = ""
            exe_path = None
            try:
                process = psutil.Process(pid)
                exe_path = process.exe()
                command = process.cmdline()
                cmdline = " ".join(command) if command else f"PID: {pid}"
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                cmdline = f"PID: {pid} (无法获取详细信息)"
            return {
                'pid': pid,
                'cmdline': cmdline,
                'exe_path': exe_path,
            }
        except Exception:
            logger.debug("获取进程信息失败", exc_info=True)
            return {
                'pid': 0,
                'cmdline': '未知',
                'exe_path': None,
            }

    def get_window_icon_image(
        self,
        exe_path,
        size=(20, 20),
        foreground_rgb=(26, 26, 26),
        theme_mode="light",
    ):
        """Extract a theme-tinted PIL icon with a process-wide cache."""
        if not exe_path:
            return None
        cache_key = (
            exe_path,
            tuple(size),
            tuple(foreground_rgb),
            theme_mode,
        )
        with self._icon_cache_lock:
            if cache_key in self._icon_cache:
                return self._icon_cache[cache_key]

        try:
            large_icons, small_icons = win32gui.ExtractIconEx(
                exe_path,
                0,
            )
            if not large_icons:
                return None
            hicon = large_icons[0]
            hbm_mask = None
            hbm_color = None
            try:
                _, _, _, hbm_mask, hbm_color = win32gui.GetIconInfo(hicon)
                if not hbm_color:
                    return None
                bitmap = win32gui.GetObject(hbm_color)
                width = bitmap.bmWidth
                height = abs(bitmap.bmHeight)
                header = self._bitmap_info_header(width, height)
                buffer = ctypes.create_string_buffer(width * height * 4)
                hdc = win32gui.GetDC(0)
                try:
                    result = ctypes.windll.gdi32.GetDIBits(
                        ctypes.c_void_p(int(hdc)),
                        ctypes.c_void_p(int(hbm_color)),
                        0,
                        height,
                        buffer,
                        ctypes.byref(header),
                        0,
                    )
                finally:
                    win32gui.ReleaseDC(0, hdc)
                if not result:
                    return None
                icon_image = Image.frombuffer(
                    'RGBA',
                    (width, height),
                    buffer.raw,
                    'raw',
                    'BGRA',
                    0,
                    1,
                )
                if is_monochrome_icon(icon_image):
                    alpha = icon_image.getchannel("A")
                    icon_image = Image.new(
                        "RGBA",
                        icon_image.size,
                        tuple(foreground_rgb) + (0,),
                    )
                    icon_image.putalpha(alpha)
                icon_image = icon_image.resize(
                    size,
                    Image.Resampling.LANCZOS,
                )
                with self._icon_cache_lock:
                    if len(self._icon_cache) >= self.icon_cache_limit:
                        self._icon_cache.clear()
                    self._icon_cache[cache_key] = icon_image
                return icon_image
            finally:
                if hbm_mask:
                    win32gui.DeleteObject(hbm_mask)
                if hbm_color:
                    win32gui.DeleteObject(hbm_color)
                for icon in (large_icons or []) + (small_icons or []):
                    win32gui.DestroyIcon(icon)
        except Exception:
            logger.debug("获取窗口图标失败: %s", exe_path, exc_info=True)
            return None

    @staticmethod
    def _bitmap_info_header(width, height):
        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", ctypes.c_uint32),
                ("biWidth", ctypes.c_int32),
                ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16),
                ("biBitCount", ctypes.c_uint16),
                ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32),
                ("biXPelsPerMeter", ctypes.c_int32),
                ("biYPelsPerMeter", ctypes.c_int32),
                ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32),
            ]

        header = BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        header.biWidth = width
        header.biHeight = -height
        header.biPlanes = 1
        header.biBitCount = 32
        return header

    def collect_rows(
        self,
        hwnds,
        foreground_rgb,
        theme_mode,
    ):
        """Collect render-ready row data away from the Tk thread."""
        rows = []
        skipped_count = 0
        for hwnd in hwnds:
            try:
                if not win32gui.IsWindow(hwnd):
                    skipped_count += 1
                    continue
                title = win32gui.GetWindowText(hwnd)
                rect = win32gui.GetWindowRect(hwnd)
                width = rect[2] - rect[0]
                height = rect[3] - rect[1]
                if width <= 0 or height <= 0:
                    skipped_count += 1
                    continue
                proc_info = self.get_window_process_info(hwnd)
                exe_path = proc_info.get('exe_path') or ''
                rows.append({
                    'hwnd': hwnd,
                    'title': title,
                    'width': width,
                    'height': height,
                    'pid': proc_info['pid'],
                    'cmdline': proc_info['cmdline'],
                    'exe_path': exe_path,
                    'icon_image': self.get_window_icon_image(
                        exe_path,
                        foreground_rgb=foreground_rgb,
                        theme_mode=theme_mode,
                    ),
                })
            except Exception:
                skipped_count += 1
                logger.debug(
                    "采集窗口信息失败: %s",
                    hwnd,
                    exc_info=True,
                )
        return rows, skipped_count
