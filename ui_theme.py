"""Sun Valley theme integration and native Windows chrome helpers."""

import ctypes
import logging
import sys
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

import win32con
import win32gui

logger = logging.getLogger(__name__)

try:
    import darkdetect
except ImportError:
    darkdetect = None

try:
    import pywinstyles
except ImportError:
    pywinstyles = None

try:
    import sv_ttk
except ImportError:
    sv_ttk = None


FONT_FAMILY = "Microsoft YaHei UI"
THEME_PREFERENCES = ("system", "light", "dark")
DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35
DWMWA_COLOR_DEFAULT = 0xFFFFFFFF
DWMWA_COLOR_NONE = 0xFFFFFFFE
CLIENT_TRANSPARENT_KEY = "#00ff00"
LWA_COLORKEY = 0x00000001
LWA_ALPHA = 0x00000002

PALETTES = {
    "light": {
        "window_bg": "#fafafa",
        "surface": "#ffffff",
        "surface_alt": "#f3f3f3",
        "text": "#1a1a1a",
        "muted": "#616161",
        "accent": "#005fb8",
        "accent_text": "#ffffff",
        "border": "#d9d9d9",
        "titlebar": "#fafafa",
        "titlebar_text": "#1a1a1a",
    },
    "dark": {
        "window_bg": "#1c1c1c",
        "surface": "#202020",
        "surface_alt": "#272727",
        "text": "#fafafa",
        "muted": "#b3b3b3",
        "accent": "#60cdff",
        "accent_text": "#000000",
        "border": "#3a3a3a",
        "titlebar": "#1c1c1c",
        "titlebar_text": "#ffffff",
    },
}


def normalize_theme_preference(preference):
    """Return a supported theme preference, defaulting to system mode."""
    normalized = str(preference or "system").strip().lower()
    if normalized not in THEME_PREFERENCES:
        return "system"
    return normalized


def detect_system_theme():
    """Detect the Windows app theme, falling back to light mode."""
    if darkdetect is not None:
        detected = darkdetect.theme()
        if detected:
            detected = str(detected).lower()
            if detected in ("light", "dark"):
                return detected

    if sys.platform == "win32":
        try:
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion"
                r"\Themes\Personalize",
            )
            try:
                value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            finally:
                winreg.CloseKey(key)
            return "light" if value else "dark"
        except (ImportError, OSError):
            pass
    return "light"


def resolve_theme_mode(preference="system", system_theme=None):
    """Resolve a user preference to the concrete light or dark theme."""
    normalized = normalize_theme_preference(preference)
    if normalized != "system":
        return normalized

    detected = system_theme or detect_system_theme()
    detected = str(detected).lower()
    return detected if detected in ("light", "dark") else "light"


def get_theme_palette(root):
    """Return the active semantic palette for a configured root window."""
    mode = getattr(root, "_arrwin_theme_mode", "light")
    return PALETTES.get(mode, PALETTES["light"])


def is_client_mica_active(root):
    """Return whether the client area should use the Windows 11 Mica base."""
    if not getattr(root, "_arrwin_client_mica_enabled", False):
        return False
    if sys.platform != "win32":
        return False
    try:
        return sys.getwindowsversion().build >= 22000
    except AttributeError:
        return False


def is_client_mica_applied(root):
    """Return whether the client-area Mica style was applied successfully."""
    return bool(getattr(root, "_arrwin_client_mica_applied", False))


def set_client_mica_applied(root, applied):
    """Record whether the native client-area Mica style is active."""
    root._arrwin_client_mica_applied = bool(applied)


def clear_client_transparent_color(root):
    """Remove any color key left by a previous Mica style application."""
    try:
        root.wm_attributes("-transparentcolor", "")
    except tk.TclError:
        pass


def get_switch_checkbutton_style(root):
    """Use the themed switch when available and a regular checkbox otherwise."""
    style = ttk.Style(root)
    try:
        layout = style.layout("Switch.TCheckbutton")
    except tk.TclError:
        layout = None
    return (
        "Strong.Switch.TCheckbutton"
        if layout
        else "Strong.TCheckbutton"
    )


def hex_to_rgb(color):
    """Convert a six-digit hex color to an RGB tuple."""
    value = str(color).strip().lstrip("#")
    if len(value) != 6:
        raise ValueError("expected a six-digit hex color")
    return tuple(
        int(value[index:index + 2], 16)
        for index in range(0, 6, 2)
    )


def opacity_to_alpha_byte(opacity):
    """Convert a visible opacity percentage into a nonzero alpha byte."""
    normalized = max(0.0, min(100.0, float(opacity)))
    return max(1, min(255, int(round(255.0 * normalized / 100.0))))


def apply_window_opacity(root, opacity, transparent_color=None):
    """Apply whole-window opacity without losing an existing color key."""
    if sys.platform != "win32":
        return False

    try:
        hwnd = get_tk_window_handle(root)
        ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        if not ex_style & win32con.WS_EX_LAYERED:
            win32gui.SetWindowLong(
                hwnd,
                win32con.GWL_EXSTYLE,
                ex_style | win32con.WS_EX_LAYERED,
            )

        flags = LWA_ALPHA
        color_key = 0
        if transparent_color:
            red, green, blue = hex_to_rgb(transparent_color)
            color_key = red | (green << 8) | (blue << 16)
            flags |= LWA_COLORKEY

        win32gui.SetLayeredWindowAttributes(
            hwnd,
            color_key,
            opacity_to_alpha_byte(opacity),
            flags,
        )
        return True
    except Exception as exc:
        logger.exception("应用窗口透明度失败")
        return False


def apply_app_theme(root, preference="system"):
    """Apply Sun Valley and the application's semantic ttk styles."""
    mode = resolve_theme_mode(preference)
    palette = PALETTES[mode]
    client_mica = is_client_mica_applied(root)
    surface_background = palette["window_bg"]

    if sv_ttk is not None:
        sv_ttk.set_theme(mode, root=root)
    else:
        ttk.Style(root).theme_use("clam")

    style = ttk.Style(root)
    style.configure(
        ".",
        font=(FONT_FAMILY, 10, "bold"),
    )
    style.configure(
        "TFrame",
        background=surface_background,
    )
    style.configure(
        "TLabel",
        background=surface_background,
        foreground=palette["text"],
    )
    style.configure(
        "Accent.TLabel",
        background=surface_background,
        foreground=palette["accent"],
    )
    style.configure(
        "Muted.TLabel",
        background=surface_background,
        foreground=palette["muted"],
    )
    style.configure(
        "Status.TLabel",
        background=(
            CLIENT_TRANSPARENT_KEY
            if client_mica
            else surface_background
        ),
        foreground=palette["text"],
        font=(FONT_FAMILY, 10, "bold"),
        padding=(8, 6),
    )
    style.configure(
        "Panel.TFrame",
        background=surface_background,
        borderwidth=0,
        relief="flat",
    )
    style.configure(
        "Mica.TFrame",
        background=(
            CLIENT_TRANSPARENT_KEY
            if client_mica
            else palette["window_bg"]
        ),
        borderwidth=0,
        relief="flat",
    )
    style.configure(
        "TLabelframe.Label",
        foreground=palette["text"],
        font=(FONT_FAMILY, 10, "bold"),
    )
    style.configure(
        "Strong.TButton",
        font=(FONT_FAMILY, 10, "bold"),
        foreground=palette["text"],
        padding=(10, 5),
    )
    style.map(
        "Strong.TButton",
        foreground=[
            ("disabled", palette["muted"]),
            ("pressed", palette["text"]),
            ("active", palette["text"]),
        ],
    )
    style.configure(
        "Accent.TButton",
        font=(FONT_FAMILY, 10, "bold"),
        foreground=palette["accent_text"],
        padding=(10, 5),
    )
    style.map(
        "Accent.TButton",
        foreground=[
            ("disabled", palette["muted"]),
            ("pressed", palette["accent_text"]),
            ("active", palette["accent_text"]),
        ],
    )
    style.configure(
        "Strong.TLabel",
        background=surface_background,
        font=(FONT_FAMILY, 10, "bold"),
        foreground=palette["text"],
    )
    style.configure(
        "Strong.TCheckbutton",
        font=(FONT_FAMILY, 10, "bold"),
        foreground=palette["text"],
        background=surface_background,
        padding=(0, 2),
    )
    style.map(
        "Strong.TCheckbutton",
        foreground=[
            ("disabled", palette["muted"]),
            ("pressed", palette["text"]),
            ("active", palette["text"]),
            ("!disabled", palette["text"]),
        ],
    )
    style.configure(
        "Strong.Switch.TCheckbutton",
        font=(FONT_FAMILY, 10, "bold"),
        foreground=palette["text"],
        background=surface_background,
        padding=(0, 2),
    )
    style.map(
        "Strong.Switch.TCheckbutton",
        foreground=[
            ("disabled", palette["muted"]),
            ("pressed", palette["text"]),
            ("active", palette["text"]),
            ("!disabled", palette["text"]),
        ],
    )
    style.configure(
        "TCombobox",
        font=(FONT_FAMILY, 10, "bold"),
    )
    style.configure(
        "Strong.TCombobox",
        font=(FONT_FAMILY, 10, "bold"),
        foreground=palette["text"],
        fieldbackground=palette["surface"],
        padding=(8, 4),
    )
    style.map(
        "Strong.TCombobox",
        foreground=[
            ("disabled", palette["muted"]),
            ("readonly", palette["text"]),
            ("focus", palette["text"]),
            ("active", palette["text"]),
        ],
        fieldbackground=[
            ("disabled", palette["surface_alt"]),
            ("readonly", palette["surface"]),
            ("focus", palette["surface"]),
            ("active", palette["surface"]),
        ],
    )
    root.option_add(
        "*TCombobox*Listbox.font",
        (FONT_FAMILY, 10, "bold"),
    )
    root.option_add(
        "*TCombobox*Listbox.background",
        palette["surface"],
    )
    root.option_add(
        "*TCombobox*Listbox.foreground",
        palette["text"],
    )
    root.option_add(
        "*TCombobox*Listbox.selectBackground",
        palette["accent"],
    )
    root.option_add(
        "*TCombobox*Listbox.selectForeground",
        palette["accent_text"],
    )

    if sv_ttk is None:
        style.configure(
            "Accent.TButton",
            background=palette["accent"],
        )

    root.configure(bg=surface_background)
    root._arrwin_theme_mode = mode
    root._arrwin_theme_palette = palette
    return mode


def refresh_combobox_popdown_style(root, combobox):
    """Update an existing Combobox popdown Listbox after a theme change."""
    palette = get_theme_palette(root)
    try:
        popdown = str(
            root.tk.call(
                "ttk::combobox::PopdownWindow",
                str(combobox),
            )
        )
        listbox = popdown + ".f.l"
        root.tk.call(
            listbox,
            "configure",
            "-font",
            "{{{0}}} 10 bold".format(FONT_FAMILY),
            "-background",
            palette["surface"],
            "-foreground",
            palette["text"],
            "-selectbackground",
            palette["accent"],
            "-selectforeground",
            palette["accent_text"],
        )
    except tk.TclError:
        pass


class SystemThemeFollower:
    """Poll Windows app theme while the main window is visible."""

    def __init__(
        self,
        root,
        preference="system",
        on_change=None,
        interval_ms=1500,
        initial_mode=None,
        theme_reader=None,
    ):
        self.root = root
        self.preference = normalize_theme_preference(preference)
        self.on_change = on_change
        self.interval_ms = interval_ms
        self._theme_reader = (
            theme_reader
            or (lambda: resolve_theme_mode(self.preference))
        )
        self._last_mode = initial_mode or self._theme_reader()
        self._after_id = None
        self._active = False

    @property
    def active(self):
        return self._active

    def start(self):
        if self._active:
            return
        self._active = True
        self._schedule()

    def suspend(self):
        self._active = False
        self._cancel_scheduled()

    def stop(self):
        self.suspend()

    def resume(self, refresh_now=True):
        if self._active:
            return
        if refresh_now:
            self.sync_now()
        self._active = True
        self._schedule()

    def sync_now(self):
        mode = self._theme_reader()
        if mode == self._last_mode:
            return mode

        self._last_mode = mode
        if self.on_change is not None:
            try:
                self.on_change(mode)
            except Exception:
                logger.exception("切换系统主题失败")
        return mode

    def _schedule(self):
        if not self._active or self._after_id is not None:
            return
        try:
            self._after_id = self.root.after(
                self.interval_ms,
                self._poll,
            )
        except tk.TclError:
            self._active = False

    def _cancel_scheduled(self):
        if self._after_id is None:
            return
        try:
            self.root.after_cancel(self._after_id)
        except tk.TclError:
            pass
        self._after_id = None

    def _poll(self):
        self._after_id = None
        if not self._active:
            return
        self.sync_now()
        self._schedule()


def enable_dpi_awareness():
    """Enable Windows system DPI awareness before creating Tk."""
    if sys.platform != "win32":
        return False

    try:
        result = ctypes.windll.shcore.SetProcessDpiAwareness(1)
        if result == 0:
            return True
    except (AttributeError, OSError):
        pass

    try:
        return bool(ctypes.windll.user32.SetProcessDPIAware())
    except (AttributeError, OSError):
        return False


def configure_tk_scaling(root):
    """Align Tk scaling and core fonts with the active system DPI."""
    try:
        pixels_per_inch = float(round(root.winfo_fpixels("1i")))
        if pixels_per_inch > 0:
            root.tk.call("tk", "scaling", pixels_per_inch / 72.0)
    except (tk.TclError, ValueError):
        pass

    for font_name in (
        "TkDefaultFont",
        "TkTextFont",
        "TkMenuFont",
        "TkHeadingFont",
        "TkCaptionFont",
        "TkTooltipFont",
    ):
        try:
            tkfont.Font(
                root=root,
                name=font_name,
                exists=True,
            ).configure(
                family=FONT_FAMILY,
                size=10,
                weight="bold",
            )
        except tk.TclError:
            pass


def get_tk_window_handle(root):
    """Return the top-level Win32 handle for a Tk root window."""
    root.update_idletasks()
    client_handle = int(root.winfo_id())
    parent_handle = int(
        ctypes.windll.user32.GetParent(client_handle)
    )
    return parent_handle or client_handle


def set_dwm_attribute(hwnd, attribute, value):
    """Set an integer DWM window attribute and return success."""
    data = ctypes.c_uint(value & 0xFFFFFFFF)
    result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
        hwnd,
        attribute,
        ctypes.byref(data),
        ctypes.sizeof(data),
    )
    return result == 0


class _DwmMargins(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


def set_client_frame_extension(hwnd, enabled):
    """Extend or restore the DWM frame across a Tk client area."""
    edge = -1 if enabled else 0
    margins = _DwmMargins(edge, edge, edge, edge)
    result = ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(
        hwnd,
        ctypes.byref(margins),
    )
    return result == 0


def apply_native_window_style(root):
    """Apply Mica, client frame extension, and native dark mode."""
    if sys.platform != "win32":
        set_client_mica_applied(root, False)
        return False
    if pywinstyles is None:
        set_client_mica_applied(root, False)
        clear_client_transparent_color(root)
        return False

    set_client_mica_applied(root, False)
    try:
        version = sys.getwindowsversion()
        mode = getattr(root, "_arrwin_theme_mode", "light")
        palette = get_theme_palette(root)
        hwnd = get_tk_window_handle(root)
        client_mica_enabled = is_client_mica_active(root)

        if version.build >= 22000:
            mica_applied = False
            if version.build >= 22621:
                # DWMSBT_MAINWINDOW (Mica).
                mica_applied = set_dwm_attribute(hwnd, 38, 2)
            if not mica_applied:
                pywinstyles.apply_style(root, "mica")

            set_dwm_attribute(
                hwnd,
                20,
                1 if mode == "dark" else 0,
            )
            # DWMWCP_ROUND.
            set_dwm_attribute(hwnd, 33, 2)
            # Keep the title bar transparent, but let Windows color the
            # active border from the current system accent setting.
            set_dwm_attribute(
                hwnd,
                DWMWA_CAPTION_COLOR,
                DWMWA_COLOR_NONE,
            )
            set_dwm_attribute(
                hwnd,
                DWMWA_BORDER_COLOR,
                DWMWA_COLOR_DEFAULT,
            )
            pywinstyles.change_title_color(
                root,
                palette["titlebar_text"],
            )
            if client_mica_enabled:
                root.wm_attributes(
                    "-transparentcolor",
                    CLIENT_TRANSPARENT_KEY,
                )
                set_client_mica_applied(root, True)
            else:
                clear_client_transparent_color(root)
            set_client_frame_extension(hwnd, False)
        else:
            clear_client_transparent_color(root)
            pywinstyles.apply_style(
                root,
                "dark" if mode == "dark" else "normal",
            )
        return True
    except Exception as exc:
        set_client_mica_applied(root, False)
        clear_client_transparent_color(root)
        logger.exception("应用 Windows 标题栏主题失败")
        return False
