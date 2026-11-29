"""Input floor for a color-keyed Mica client window."""

import tkinter as tk

import win32api
import win32con
import win32gui

from ui_theme import get_tk_window_handle


MICA_INPUT_SHIELD_ALPHA = 1
MICA_INPUT_DRAG_THRESHOLD = 4
LWA_ALPHA = 0x00000002


def build_input_shield_ex_style(ex_style):
    """Return styles for a hit-testable but visually hidden input floor."""
    return (
        ex_style
        | win32con.WS_EX_LAYERED
        | win32con.WS_EX_TOOLWINDOW
        | win32con.WS_EX_NOACTIVATE
    ) & ~win32con.WS_EX_TRANSPARENT


def drag_threshold_reached(start, current, threshold=MICA_INPUT_DRAG_THRESHOLD):
    """Return whether pointer movement is large enough to start a drag."""
    if start is None or current is None:
        return False
    delta_x = int(current[0]) - int(start[0])
    delta_y = int(current[1]) - int(start[1])
    return delta_x * delta_x + delta_y * delta_y >= threshold * threshold


def post_caption_drag(hwnd, screen_point):
    """Queue a native caption drag after the current Tk callback returns."""
    x, y = screen_point
    lparam = ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)
    return bool(
        win32gui.PostMessage(
            hwnd,
            win32con.WM_NCLBUTTONDOWN,
            win32con.HTCAPTION,
            lparam,
        )
    )


class MicaInputShield:
    """Consume pointer input that passes through color-keyed Mica pixels."""

    def __init__(self, root, background="#000000"):
        self.root = root
        self._main_hwnd = get_tk_window_handle(root)
        self._destroyed = False
        self._visible = False
        self._drag_start = None
        self._drag_started = False

        self._window = tk.Toplevel(root)
        self._window.withdraw()
        self._window.overrideredirect(True)
        self._window.configure(bg=background)
        self._window.title("Arrwin Mica Input Shield")
        self._window.update_idletasks()

        self._hwnd = get_tk_window_handle(self._window)
        ex_style = win32gui.GetWindowLong(
            self._hwnd,
            win32con.GWL_EXSTYLE,
        )
        win32gui.SetWindowLong(
            self._hwnd,
            win32con.GWL_EXSTYLE,
            build_input_shield_ex_style(ex_style),
        )
        win32gui.SetLayeredWindowAttributes(
            self._hwnd,
            0,
            MICA_INPUT_SHIELD_ALPHA,
            LWA_ALPHA,
        )
        self._window.bind(
            "<Button-1>",
            self._on_mouse_press,
            add="+",
        )
        self._window.bind(
            "<B1-Motion>",
            self._on_mouse_motion,
            add="+",
        )
        self._window.bind(
            "<ButtonRelease-1>",
            self._on_mouse_release,
            add="+",
        )

    def show(self):
        """Show the shield directly below the main client area."""
        if self._destroyed:
            return False
        if (
            not win32gui.IsWindow(self._main_hwnd)
            or not win32gui.IsWindowVisible(self._main_hwnd)
        ):
            self.hide()
            return False

        left, top = win32gui.ClientToScreen(self._main_hwnd, (0, 0))
        client_rect = win32gui.GetClientRect(self._main_hwnd)
        width = client_rect[2] - client_rect[0]
        height = client_rect[3] - client_rect[1]
        if width <= 0 or height <= 0:
            self.hide()
            return False

        try:
            if not self._visible:
                self._window.deiconify()
                self._window.update_idletasks()
                self._visible = True

            return bool(
                win32gui.SetWindowPos(
                    self._hwnd,
                    self._main_hwnd,
                    left,
                    top,
                    width,
                    height,
                    win32con.SWP_NOACTIVATE
                    | win32con.SWP_NOOWNERZORDER
                    | win32con.SWP_SHOWWINDOW,
                )
            )
        except Exception:
            self.hide()
            return False

    def hide(self):
        """Hide the shield without destroying it."""
        if self._destroyed:
            return
        try:
            self._window.withdraw()
        except tk.TclError:
            pass
        self._visible = False

    def destroy(self):
        """Destroy the shield window."""
        if self._destroyed:
            return
        self._destroyed = True
        try:
            self._window.destroy()
        except tk.TclError:
            pass

    def _on_mouse_press(self, event=None):
        del event
        self._drag_start = win32api.GetCursorPos()
        self._drag_started = False
        try:
            win32gui.SetCapture(self._hwnd)
        except Exception:
            pass
        self._activate_main()
        return "break"

    def _on_mouse_motion(self, event=None):
        del event
        if self._drag_start is None or self._drag_started:
            return "break"
        current = win32api.GetCursorPos()
        if not drag_threshold_reached(self._drag_start, current):
            return "break"

        self._drag_started = True
        self._release_capture()
        post_caption_drag(self._main_hwnd, current)
        self._reset_drag()
        self._window.after(50, self.show)
        return "break"

    def _on_mouse_release(self, event=None):
        del event
        self._release_capture()
        self._reset_drag()
        self._window.after_idle(self.show)
        return "break"

    def _activate_main(self):
        try:
            if (
                win32gui.IsWindow(self._main_hwnd)
                and not win32gui.IsIconic(self._main_hwnd)
            ):
                win32gui.BringWindowToTop(self._main_hwnd)
                win32gui.SetForegroundWindow(self._main_hwnd)
                self.root.focus_force()
                self._window.after_idle(self.show)
        except Exception:
            pass

    def _release_capture(self):
        try:
            if win32gui.GetCapture() == self._hwnd:
                win32gui.ReleaseCapture()
        except Exception:
            pass

    def _reset_drag(self):
        self._drag_start = None
        self._drag_started = False
