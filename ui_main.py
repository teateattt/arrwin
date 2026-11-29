"""Main Tk application window and UI lifecycle."""

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk, messagebox
import logging
import os
import threading
import queue
from PIL import ImageTk
from desktop_service import DesktopService
from window_occlusion_monitor import (
    WindowOcclusionMonitor,
    format_monitor_event,
)
from window_catalog import WindowCatalog
from window_arranger import arrange_windows
from cursor_raise_monitor import CursorRaiseMonitor
from config_manager import (
    ConfigManager,
    MAX_WINDOW_OFFSET,
    MAX_WINDOW_OPACITY,
    MIN_WINDOW_HEIGHT,
    MIN_WINDOW_OFFSET,
    MIN_WINDOW_OPACITY,
    MIN_WINDOW_WIDTH,
)
from mica_input_shield import MicaInputShield
from startup_manager import StartupManager
from tray_manager import (
    APP_TITLE,
    TrayController,
    resource_path,
)
from ui_theme import (
    CLIENT_TRANSPARENT_KEY,
    FONT_FAMILY,
    SystemThemeFollower,
    apply_app_theme,
    apply_native_window_style,
    apply_window_opacity,
    get_theme_palette,
    get_switch_checkbutton_style,
    hex_to_rgb,
    is_client_mica_applied,
    normalize_theme_preference,
    refresh_combobox_popdown_style,
)


STARTUP_INITIALIZATION_DELAY_MS = 20_000
WINDOW_TITLE = "Arrwin"
WINDOW_LIST_ROW_HEIGHT = 30
WINDOW_LIST_TOP_PADDING = 3
WINDOW_RENDER_BATCH_SIZE = 16

logger = logging.getLogger(__name__)


class WindowArranger:
    def __init__(
        self,
        root,
        startup_mode=False,
        startup_manager=None,
        theme_mode="system",
    ):
        self.root = root
        self.window_list = []  # 存储 (hwnd, title, var) 的列表
        self.window_rows = {}
        self.window_list_icons = {}
        self.desktop_service = DesktopService()
        self.window_catalog = WindowCatalog(self.desktop_service)
        self.window_refresh_events = queue.Queue()
        self._window_refresh_running = False
        self._window_refresh_pending = False
        self._window_refresh_poll_id = None
        self._window_render_active = False
        self._window_render_queue = []
        self._window_render_selected = set()
        self._window_render_skipped = 0
        self._window_render_index = 0
        self._window_icon_photo_cache = {}
        self._window_list_content_height = 1
        self.config_manager = ConfigManager()  # 初始化配置管理器
        self.startup_mode = startup_mode
        self.startup_manager = startup_manager or StartupManager()
        self.theme_preference = normalize_theme_preference(theme_mode)
        self.theme_mode = theme_mode
        self.theme_follower = None
        self._initial_width = None  # 记录初始宽度
        self._initial_height = None  # 记录初始高度
        self._is_resizing = False  # 是否正在调整大小
        self.desktop_var = tk.StringVar(value='全部桌面')  # 当前选择的桌面
        self.desktop_sources = []
        self.monitor_events = queue.Queue()
        self.tray_events = queue.Queue()
        self.occlusion_monitor = None
        self.cursor_raise_monitor = None
        self.tray_controller = None
        self.mica_input_shield = None
        self._in_tray = False
        self._exiting = False
        self._tray_hint_shown = False
        self._last_window_state = 'normal'
        self._startup_initialization_id = None
        self._opacity_save_id = None
        self._mica_shield_sync_id = None

        # 绑定窗口大小改变事件
        self.root.bind('<Configure>', self.on_window_configure)
        # 绑定鼠标释放事件
        self.root.bind('<ButtonRelease-1>', self.on_mouse_release)
        self.root.bind('<Unmap>', self.on_window_unmap)
        self.root.bind('<Map>', self.on_window_map)

        self.setup_ui()
        self.theme_follower = SystemThemeFollower(
            self.root,
            preference=self.theme_preference,
            on_change=self.on_system_theme_changed,
            initial_mode=self.theme_mode,
        )
        self.root.after_idle(self.apply_window_native_style)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
        tray_started = self.start_tray()
        self.root.after(250, self.poll_monitor_events)
        self.root.after(100, self.poll_tray_events)
        if self.startup_mode and tray_started:
            self._in_tray = True
            self.root.withdraw()
            self.status_var.set(
                '已从 Windows 启动，正在等待后台初始化...'
            )
            self._startup_initialization_id = self.root.after(
                STARTUP_INITIALIZATION_DELAY_MS,
                self.finish_startup_initialization,
            )
        else:
            self.refresh_monitor_list()
            self.refresh_window_list()
            if self.startup_mode:
                self.root.deiconify()
                self.status_var.set(
                    '系统托盘不可用，已显示主窗口'
                )
            self.root.after(0, self.start_saved_monitors)
            if self.theme_preference == 'system':
                self.theme_follower.start()
        self.root.after(120, self.schedule_mica_input_shield_sync)

    def on_window_configure(self, event):
        """窗口配置改变事件（开始调整大小时）"""
        if event.widget != self.root or self._in_tray:
            return

        state = self.root.state()
        if state in ('normal', 'zoomed'):
            self._last_window_state = state

        current_width = self.root.winfo_width()
        current_height = self.root.winfo_height()
        if self._initial_width is None:
            self._initial_width = current_width
            self._initial_height = current_height
        if current_width != self._initial_width or current_height != self._initial_height:
            self._is_resizing = True
        self.schedule_mica_input_shield_sync()

    def on_window_map(self, event):
        if event.widget != self.root:
            return
        self.schedule_mica_input_shield_sync()

    def on_window_unmap(self, event):
        """Minimize to the notification area instead of the taskbar."""
        if event.widget != self.root:
            return
        self.hide_mica_input_shield()
        if self._in_tray or self._exiting:
            return
        self.root.after_idle(self.hide_if_minimized)

    def apply_window_native_style(self):
        """Apply native styles and create or refresh the Mica input floor."""
        if self._exiting or not self._root_exists():
            return
        apply_native_window_style(self.root)
        self.refresh_client_mica_surfaces()
        self.apply_current_window_opacity()
        self.ensure_mica_input_shield()
        self.schedule_mica_input_shield_sync()

    def refresh_client_mica_surfaces(self):
        """Apply visible surfaces only after native Mica succeeds or falls back."""
        if self._exiting or not self._root_exists():
            return
        applied = is_client_mica_applied(self.root)
        if getattr(self.root, "_arrwin_ui_mica_applied", None) != applied:
            self.theme_mode = apply_app_theme(self.root, self.theme_mode)
            self.root._arrwin_ui_mica_applied = applied
            refresh_combobox_popdown_style(
                self.root,
                self.desktop_combobox,
            )
        palette = get_theme_palette(self.root)
        client_surface = (
            CLIENT_TRANSPARENT_KEY
            if applied
            else palette['window_bg']
        )
        self.background_canvas.configure(bg=client_surface)
        self.window_list_canvas.configure(bg=palette['window_bg'])
        self.root.after_idle(self.layout_background_content)

    def apply_current_window_opacity(self):
        try:
            opacity = int(round(self.opacity_var.get()))
        except (AttributeError, tk.TclError, TypeError, ValueError):
            opacity = self.config_manager.get_window_opacity()
        apply_window_opacity(
            self.root,
            opacity,
            (
                CLIENT_TRANSPARENT_KEY
                if is_client_mica_applied(self.root)
                else None
            ),
        )

    def ensure_mica_input_shield(self):
        if (
            self.mica_input_shield is not None
            or not is_client_mica_applied(self.root)
        ):
            return
        try:
            palette = get_theme_palette(self.root)
            self.mica_input_shield = MicaInputShield(
                self.root,
                background=palette['window_bg'],
            )
        except Exception as exc:
            logger.exception("创建 Mica 输入底板失败")

    def schedule_mica_input_shield_sync(self):
        if self._exiting or self._mica_shield_sync_id is not None:
            return
        try:
            self._mica_shield_sync_id = self.root.after_idle(
                self.sync_mica_input_shield
            )
        except tk.TclError:
            pass

    def sync_mica_input_shield(self):
        self._mica_shield_sync_id = None
        if self._exiting:
            return
        if self.mica_input_shield is None:
            self.ensure_mica_input_shield()
        if self.mica_input_shield is None:
            return
        if self._in_tray:
            self.mica_input_shield.hide()
            return
        try:
            state = self.root.state()
        except tk.TclError:
            return
        if state in ('normal', 'zoomed'):
            self.mica_input_shield.show()
        else:
            self.mica_input_shield.hide()

    def hide_mica_input_shield(self):
        if self.mica_input_shield is not None:
            self.mica_input_shield.hide()

    def hide_if_minimized(self):
        if self._in_tray or self._exiting:
            return
        try:
            if self.root.state() == 'iconic':
                self.hide_to_tray()
        except tk.TclError:
            pass

    def start_tray(self):
        tray = TrayController(
            resource_path('assets', 'arrwin-icon.png'),
            on_show=lambda: self.tray_events.put('show'),
            on_exit=lambda: self.tray_events.put('exit'),
            title=APP_TITLE,
        )
        if tray.start():
            self.tray_controller = tray
            return True
        return False

    def hide_to_tray(self):
        if self._exiting:
            return
        if self.tray_controller is None or not self.tray_controller.is_running:
            self.exit_app()
            return
        if self._in_tray:
            return

        if self.theme_follower is not None:
            self.theme_follower.suspend()

        try:
            state = self.root.state()
            if state in ('normal', 'zoomed'):
                self._last_window_state = state
            self._in_tray = True
            self.hide_mica_input_shield()
            self.root.withdraw()
        except tk.TclError:
            self._in_tray = False
            return

        if not self._tray_hint_shown:
            self.tray_controller.notify(
                '程序仍在系统托盘中运行。双击托盘图标可恢复窗口，'
                '右键可选择退出。'
            )
            self._tray_hint_shown = True

    def show_from_tray(self):
        if self._exiting:
            return
        try:
            if (
                self.theme_follower is not None
                and self.theme_preference == 'system'
            ):
                self.theme_follower.sync_now()
            self._in_tray = False
            self.root.deiconify()
            if self._last_window_state == 'zoomed':
                self.root.state('zoomed')
            self.root.lift()
            self.root.focus_force()
            self.root.after_idle(self.apply_window_native_style)
            if (
                self.theme_follower is not None
                and self.theme_preference == 'system'
            ):
                self.theme_follower.resume(refresh_now=False)
        except tk.TclError:
            pass

    def poll_tray_events(self):
        while True:
            try:
                event = self.tray_events.get_nowait()
            except queue.Empty:
                break

            if event == 'show':
                self.show_from_tray()
            elif event == 'exit':
                self.exit_app()
                return

        if not self._exiting:
            self.root.after(100, self.poll_tray_events)

    def on_mouse_release(self, event):
        """鼠标释放事件（调整大小结束后）"""
        if self._is_resizing:
            # 获取实际窗口尺寸
            actual_width = self.root.winfo_width()
            actual_height = self.root.winfo_height()
            logger.debug(
                "保存窗口尺寸: %sx%s",
                actual_width,
                actual_height,
            )
            self.config_manager.set_window_size(actual_width, actual_height)
            self._initial_width = actual_width
            self._initial_height = actual_height
            self._is_resizing = False

    def update_window_title(self, *args):
        """Mirror the current status text into the native title bar."""
        del args
        status = str(self.status_var.get()).strip()
        title = "{0} - {1}".format(WINDOW_TITLE, status)
        self.root.title(title if status else WINDOW_TITLE)

    def on_system_theme_changed(self, mode):
        """Reapply the theme and theme-dependent controls at runtime."""
        if self._exiting or mode == self.theme_mode:
            return

        try:
            first_visible = self.window_list_canvas.yview()[0]
        except (AttributeError, tk.TclError):
            first_visible = None

        self.theme_mode = apply_app_theme(self.root, mode)
        palette = get_theme_palette(self.root)
        client_surface = (
            CLIENT_TRANSPARENT_KEY
            if is_client_mica_applied(self.root)
            else palette['window_bg']
        )
        if hasattr(self, 'background_canvas'):
            self.background_canvas.configure(
                bg=client_surface,
            )
        if hasattr(self, 'window_list_canvas'):
            self.window_list_canvas.configure(
                bg=palette['window_bg'],
            )
        refresh_combobox_popdown_style(
            self.root,
            self.desktop_combobox,
        )
        self.refresh_window_list()
        self.root.after_idle(self.layout_background_content)
        if first_visible is not None:
            self.root.after_idle(
                lambda: self.window_list_canvas.yview_moveto(
                    first_visible
                )
            )
        self.root.after_idle(self.apply_window_native_style)

    def on_background_canvas_configure(self, event):
        if event.widget is not self.background_canvas:
            return
        self.layout_background_content()

    def layout_background_content(self):
        """Place content sections above the native client backdrop."""
        if self._exiting or not self._root_exists():
            return
        required = (
            'background_canvas',
            'settings_frame',
            'action_frame',
            'invert_selection_button',
            'deselect_all_button',
            'refresh_list_button',
            'window_list_canvas',
            'list_scrollbar',
        )
        if not all(hasattr(self, name) for name in required):
            return

        self.background_canvas.update_idletasks()
        width = self.background_canvas.winfo_width()
        height = self.background_canvas.winfo_height()
        if width < 200 or height < 300:
            return

        margin = 12
        gap = 10
        available_width = max(200, width - 2 * margin)
        settings_height = self.settings_frame.winfo_reqheight()
        action_height = self.action_frame.winfo_reqheight()
        controls_height = max(
            self.invert_selection_button.winfo_reqheight(),
            self.deselect_all_button.winfo_reqheight(),
            self.refresh_list_button.winfo_reqheight(),
        )
        scrollbar_width = self.list_scrollbar.winfo_reqwidth()

        controls_y = margin + settings_height + gap
        list_top = controls_y + controls_height + gap
        action_y = max(
            list_top + 100,
            height - margin - action_height,
        )
        list_height = max(100, action_y - gap - list_top)

        self.settings_frame.place(
            x=margin,
            y=margin,
            width=available_width,
        )
        right_edge = margin + available_width
        refresh_width = self.refresh_list_button.winfo_reqwidth()
        deselect_width = self.deselect_all_button.winfo_reqwidth()
        refresh_x = right_edge - refresh_width
        deselect_x = refresh_x - gap - deselect_width
        invert_x = margin + int(available_width * 0.28)
        self.invert_selection_button.place(
            x=invert_x,
            y=controls_y,
        )
        self.deselect_all_button.place(
            x=deselect_x,
            y=controls_y,
        )
        self.refresh_list_button.place(
            x=refresh_x,
            y=controls_y,
        )
        list_width = max(
            120,
            available_width - scrollbar_width,
        )
        self.window_list_canvas.place(
            x=margin,
            y=list_top,
            width=list_width,
            height=list_height,
        )
        self.list_scrollbar.place(
            x=margin + list_width,
            y=list_top,
            height=list_height,
        )
        self.action_frame.place(
            relx=0.5,
            y=action_y,
            anchor='n',
        )

    def on_list_canvas_scroll(self, *args):
        self.window_list_canvas.yview(*args)

    def on_list_canvas_configure(self, event):
        if event.widget is not self.window_list_canvas:
            return
        self.update_window_list_scrollregion()

    def update_window_list_scrollregion(self):
        canvas = self.window_list_canvas
        width = max(1, canvas.winfo_width())
        height = max(
            self._window_list_content_height,
            canvas.winfo_height(),
            1,
        )
        canvas.configure(scrollregion=(0, 0, width, height))

    def setup_ui(self):
        """初始化界面"""
        self.root._arrwin_client_mica_enabled = (
            self.config_manager.get_experimental_client_mica()
        )
        self.theme_mode = apply_app_theme(
            self.root,
            self.theme_preference,
        )
        palette = get_theme_palette(self.root)
        switch_style = get_switch_checkbutton_style(self.root)

        self.root.title(WINDOW_TITLE)
        try:
            self.root.iconbitmap(resource_path('assets', 'arrwin.ico'))
        except tk.TclError:
            pass

        # 从配置文件加载窗口尺寸
        width = max(
            self.config_manager.get_window_width(),
            MIN_WINDOW_WIDTH,
        )
        height = self.config_manager.get_window_height()
        self.root.geometry(f'{width}x{height}')
        self.root.minsize(MIN_WINDOW_WIDTH, MIN_WINDOW_HEIGHT)
        self.root.resizable(True, True)

        client_surface = (
            CLIENT_TRANSPARENT_KEY
            if is_client_mica_applied(self.root)
            else palette['window_bg']
        )
        # 客户区使用颜色键透出桌面，内容区块置于其上层
        self.background_canvas = tk.Canvas(
            self.root,
            highlightthickness=0,
            borderwidth=0,
            bg=client_surface,
        )
        self.background_canvas.grid(
            row=0,
            column=0,
            sticky=(tk.W, tk.E, tk.N, tk.S),
        )
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        self.background_canvas.bind(
            '<Configure>',
            self.on_background_canvas_configure,
        )

        # 设置区域
        self.settings_frame = ttk.Frame(
            self.background_canvas,
            style='Panel.TFrame',
            padding="12",
        )
        self.settings_frame.columnconfigure(1, weight=1)
        settings_frame = self.settings_frame

        # 偏移量设置
        ttk.Label(
            settings_frame,
            text='窗口偏移量 (像素):',
            style='Strong.TLabel',
        ).grid(row=0, column=0, sticky=tk.W, padx=(0, 10))
        self.offset_var = tk.IntVar(
            value=self.config_manager.get_window_offset()
        )
        offset_spinbox = ttk.Spinbox(
            settings_frame,
            from_=MIN_WINDOW_OFFSET,
            to=MAX_WINDOW_OFFSET,
            textvariable=self.offset_var,
            width=10,
            increment=5
        )
        offset_spinbox.grid(row=0, column=1, sticky=tk.W, padx=(0, 20))
        offset_spinbox.configure(command=self.on_window_offset_changed)
        offset_spinbox.bind('<FocusOut>', self.on_window_offset_changed)
        offset_spinbox.bind('<Return>', self.on_window_offset_changed)

        # 操作说明
        info_label = ttk.Label(
            settings_frame,
            text='提示: 在接近左上角的位置，窗口阶梯排列，不改变窗口大小',
            font=(FONT_FAMILY, 10),
            style='Muted.TLabel',
        )
        info_label.grid(
            row=0,
            column=2,
            columnspan=2,
            sticky=tk.W,
        )

        # 桌面选择下拉框（新添加）
        ttk.Label(
            settings_frame,
            text='选择桌面:',
            style='Strong.TLabel',
        ).grid(row=1, column=0, sticky=tk.W, padx=(0, 10), pady=(10, 0))
        self.desktop_combobox = ttk.Combobox(
            settings_frame,
            textvariable=self.desktop_var,
            state='readonly',
            width=20,
            style='Strong.TCombobox',
            font=(FONT_FAMILY, 10, 'bold'),
        )
        self.desktop_combobox.grid(row=1, column=1, sticky=tk.W, padx=(0, 20), pady=(10, 0))
        # 绑定选择变化事件
        self.desktop_combobox.bind('<<ComboboxSelected>>', self.on_desktop_changed)
        ttk.Label(
            settings_frame,
            text='透明度:',
            style='Strong.TLabel',
        ).grid(
            row=1,
            column=2,
            sticky=tk.E,
            padx=(0, 8),
            pady=(10, 0),
        )
        self.opacity_var = tk.DoubleVar(
            value=self.config_manager.get_window_opacity()
        )
        opacity_controls = ttk.Frame(
            settings_frame,
            style='Panel.TFrame',
        )
        opacity_controls.grid(
            row=1,
            column=3,
            sticky=tk.W,
            pady=(10, 0),
        )
        self.opacity_scale = ttk.Scale(
            opacity_controls,
            from_=MIN_WINDOW_OPACITY,
            to=MAX_WINDOW_OPACITY,
            orient=tk.HORIZONTAL,
            length=110,
            variable=self.opacity_var,
            command=self.on_opacity_changed,
        )
        self.opacity_scale.pack(side=tk.LEFT)
        self.opacity_value_label = ttk.Label(
            opacity_controls,
            text='{0}%'.format(int(self.opacity_var.get())),
            width=5,
            anchor=tk.W,
            style='Strong.TLabel',
        )
        self.opacity_value_label.pack(side=tk.LEFT, padx=(6, 0))

        # 自动显示被完全遮挡的窗口
        ttk.Label(
            settings_frame,
            text='遮挡监控:',
            style='Strong.TLabel',
        ).grid(
            row=2,
            column=0,
            sticky=tk.W,
            padx=(0, 10),
            pady=(10, 0)
        )
        self.auto_raise_var = tk.BooleanVar(
            value=self.config_manager.get_auto_raise_enabled()
        )
        self.auto_raise_check = ttk.Checkbutton(
            settings_frame,
            text='自动显示被完全遮挡的窗口',
            variable=self.auto_raise_var,
            command=self.toggle_auto_monitor,
            style=switch_style,
        )
        self.auto_raise_check.grid(
            row=2,
            column=1,
            columnspan=2,
            sticky=tk.W,
            padx=(0, 20),
            pady=(10, 0)
        )

        self.overlap_nudge_var = tk.BooleanVar(
            value=self.config_manager.get_auto_raise_nudge_overlap()
        )
        self.overlap_nudge_check = ttk.Checkbutton(
            settings_frame,
            text='完全重叠时错开标题栏',
            variable=self.overlap_nudge_var,
            command=self.on_overlap_nudge_changed,
            style='Strong.TCheckbutton',
        )
        self.overlap_nudge_check.grid(
            row=3,
            column=2,
            sticky=tk.W,
            pady=(10, 0)
        )
        self.auto_raise_exclude_self_var = tk.BooleanVar(
            value=self.config_manager.get_auto_raise_exclude_self()
        )
        self.auto_raise_exclude_self_check = ttk.Checkbutton(
            settings_frame,
            text='排除本程序自身窗口',
            variable=self.auto_raise_exclude_self_var,
            command=self.on_auto_exclude_self_changed,
            style='Strong.TCheckbutton',
        )
        self.auto_raise_exclude_self_check.grid(
            row=3,
            column=1,
            sticky=tk.W,
            padx=(0, 20),
            pady=(10, 0)
        )
        self.update_auto_option_states()

        ttk.Label(
            settings_frame,
            text='Ctrl 悬停提升:',
            style='Strong.TLabel',
        ).grid(
            row=4,
            column=0,
            sticky=tk.W,
            padx=(0, 10),
            pady=(10, 0)
        )
        self.ctrl_move_raise_var = tk.BooleanVar(
            value=self.config_manager.get_ctrl_move_raise_enabled()
        )
        self.ctrl_move_raise_check = ttk.Checkbutton(
            settings_frame,
            text='启用 Ctrl 悬停提升',
            variable=self.ctrl_move_raise_var,
            command=self.toggle_ctrl_move_raise,
            style=switch_style,
        )
        self.ctrl_move_raise_check.grid(
            row=4,
            column=1,
            columnspan=2,
            sticky=tk.W,
            padx=(0, 20),
            pady=(10, 0)
        )

        self.ctrl_move_required_var = tk.BooleanVar(
            value=self.config_manager.get_ctrl_move_required()
        )
        self.ctrl_move_required_check = ttk.Checkbutton(
            settings_frame,
            text='必须移动鼠标后触发',
            variable=self.ctrl_move_required_var,
            command=self.on_ctrl_move_required_changed,
            style='Strong.TCheckbutton',
        )
        self.ctrl_move_required_check.grid(
            row=5,
            column=1,
            sticky=tk.W,
            padx=(0, 20),
            pady=(10, 0)
        )

        self.ctrl_move_raise_activate_var = tk.BooleanVar(
            value=self.config_manager.get_ctrl_move_raise_activate()
        )
        self.ctrl_move_raise_activate_check = ttk.Checkbutton(
            settings_frame,
            text='提升时同时激活目标窗口',
            variable=self.ctrl_move_raise_activate_var,
            command=self.on_ctrl_move_activate_changed,
            style='Strong.TCheckbutton',
        )
        self.ctrl_move_raise_activate_check.grid(
            row=5,
            column=2,
            sticky=tk.W,
            pady=(10, 0)
        )

        self.ctrl_move_raise_exclude_self_var = tk.BooleanVar(
            value=self.config_manager.get_ctrl_move_raise_exclude_self()
        )
        self.ctrl_move_raise_exclude_self_check = ttk.Checkbutton(
            settings_frame,
            text='排除本程序自身窗口',
            variable=self.ctrl_move_raise_exclude_self_var,
            command=self.on_ctrl_exclude_self_changed,
            style='Strong.TCheckbutton',
        )
        self.ctrl_move_raise_exclude_self_check.grid(
            row=6,
            column=1,
            columnspan=2,
            sticky=tk.W,
            padx=(0, 20),
            pady=(10, 0)
        )
        self.update_ctrl_option_states()

        ttk.Label(
            settings_frame,
            text='系统启动:',
            style='Strong.TLabel',
        ).grid(
            row=7,
            column=0,
            sticky=tk.W,
            padx=(0, 10),
            pady=(10, 0)
        )
        startup_enabled = False
        try:
            startup_enabled = self.startup_manager.is_enabled()
        except Exception as exc:
            logger.warning("读取自动启动设置失败", exc_info=True)
        self.startup_var = tk.BooleanVar(value=startup_enabled)
        self.startup_check = ttk.Checkbutton(
            settings_frame,
            text='登录 Windows 时自动启动',
            variable=self.startup_var,
            command=self.toggle_startup,
            style=switch_style,
        )
        self.startup_check.grid(
            row=7,
            column=1,
            columnspan=2,
            sticky=tk.W,
            padx=(0, 20),
            pady=(10, 0)
        )

        # 窗口列表操作按钮直接放在背景画布上
        self.invert_selection_button = ttk.Button(
            self.background_canvas,
            text='反选',
            command=self.invert_selection,
            width=10,
            style='Strong.TButton',
        )
        self.deselect_all_button = ttk.Button(
            self.background_canvas,
            text='全不选',
            command=self.deselect_all,
            width=10,
            style='Strong.TButton',
        )
        self.refresh_list_button = ttk.Button(
            self.background_canvas,
            text='刷新列表',
            command=self.refresh_window_list,
            width=10,
            style='Strong.TButton',
        )

        # 列表本身直接放在背景画布上
        self.window_list_canvas = tk.Canvas(
            self.background_canvas,
            highlightthickness=0,
            borderwidth=0,
            bg=palette['window_bg'],
        )
        canvas = self.window_list_canvas
        self.list_scrollbar = ttk.Scrollbar(
            self.background_canvas,
            orient="vertical",
            command=self.on_list_canvas_scroll,
        )
        canvas.configure(yscrollcommand=self.list_scrollbar.set)
        canvas.bind(
            '<Configure>',
            self.on_list_canvas_configure,
            add='+',
        )

        # 鼠标滚轮支持
        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1*(event.delta/120)), "units")
        canvas.bind_all("<MouseWheel>", _on_mousewheel)

        # 操作按钮区域
        self.action_frame = ttk.Frame(
            self.background_canvas,
            style='Mica.TFrame',
        )
        action_frame = self.action_frame

        # 开始排列按钮
        self.arrange_btn = ttk.Button(
            action_frame,
            text='开始排列',
            command=self.arrange_selected_windows,
            width=20,
            style='Accent.TButton',
        )
        self.arrange_btn.grid(row=0, column=0, padx=(0, 10))

        # 退出按钮
        ttk.Button(
            action_frame,
            text='退出',
            command=self.exit_app,
            width=10,
            style='Strong.TButton',
        ).grid(row=0, column=1)

        # 状态文字显示在原生标题栏
        self.status_var = tk.StringVar(value='就绪')
        self.status_var.trace_add(
            'write',
            self.update_window_title,
        )
        self.update_window_title()
        self.root.after_idle(self.layout_background_content)

    def _root_exists(self):
        try:
            return bool(self.root.winfo_exists())
        except tk.TclError:
            return False

    def start_saved_monitors(self):
        """Restore monitor state after the window has been created."""
        if self.auto_raise_var.get():
            self.start_auto_monitor()
        if self.ctrl_move_raise_var.get():
            self.start_ctrl_move_monitor()

    def finish_startup_initialization(self):
        """Load window data and monitors after the login startup delay."""
        self._startup_initialization_id = None
        if self._exiting:
            return
        self.status_var.set('后台初始化完成，正在恢复监控...')
        self.refresh_monitor_list()
        self.refresh_window_list()
        self.start_saved_monitors()

    def toggle_startup(self):
        enabled = self.startup_var.get()
        try:
            self.startup_manager.set_enabled(enabled)
        except Exception as exc:
            self.startup_var.set(not enabled)
            messagebox.showerror(
                '错误',
                '更新自动启动设置失败：\n{0}'.format(exc)
            )
            self.status_var.set('自动启动设置更新失败')
            return

        if enabled:
            self.status_var.set('已启用登录 Windows 时自动启动')
        else:
            self.status_var.set('已关闭登录 Windows 时自动启动')

    def on_window_offset_changed(self, event=None):
        del event
        try:
            offset = max(
                MIN_WINDOW_OFFSET,
                min(MAX_WINDOW_OFFSET, int(self.offset_var.get())),
            )
        except (tk.TclError, TypeError, ValueError):
            offset = self.config_manager.get_window_offset()
        self.offset_var.set(offset)
        self.config_manager.set_window_offset(offset)

    def on_opacity_changed(self, value=None):
        del value
        try:
            opacity = max(
                MIN_WINDOW_OPACITY,
                min(
                    MAX_WINDOW_OPACITY,
                    int(round(self.opacity_var.get())),
                ),
            )
        except (tk.TclError, TypeError, ValueError):
            opacity = self.config_manager.get_window_opacity()

        self.opacity_var.set(opacity)
        self.opacity_value_label.configure(
            text='{0}%'.format(opacity),
        )
        self.apply_current_window_opacity()

        if self._opacity_save_id is not None:
            try:
                self.root.after_cancel(self._opacity_save_id)
            except tk.TclError:
                pass
        self._opacity_save_id = self.root.after(
            250,
            self.save_opacity_setting,
        )

    def save_opacity_setting(self):
        self._opacity_save_id = None
        self.config_manager.set_window_opacity(
            int(self.opacity_var.get())
        )

    def update_auto_option_states(self):
        state = tk.NORMAL if self.auto_raise_var.get() else tk.DISABLED
        self.overlap_nudge_check.configure(state=state)
        self.auto_raise_exclude_self_check.configure(state=state)

    def update_ctrl_option_states(self):
        state = (
            tk.NORMAL
            if self.ctrl_move_raise_var.get()
            else tk.DISABLED
        )
        self.ctrl_move_required_check.configure(state=state)
        self.ctrl_move_raise_activate_check.configure(state=state)
        self.ctrl_move_raise_exclude_self_check.configure(state=state)

    def toggle_auto_monitor(self):
        enabled = self.auto_raise_var.get()
        self.config_manager.set_auto_raise_enabled(enabled)
        self.update_auto_option_states()
        if enabled:
            self.start_auto_monitor()
        else:
            if self.stop_auto_monitor():
                self.status_var.set('遮挡监控已暂停')

    def on_overlap_nudge_changed(self):
        enabled = self.overlap_nudge_var.get()
        self.config_manager.set_auto_raise_nudge_overlap(enabled)
        if self.occlusion_monitor is not None:
            self.occlusion_monitor.nudge_overlap = enabled

    def on_auto_exclude_self_changed(self):
        enabled = self.auto_raise_exclude_self_var.get()
        self.config_manager.set_auto_raise_exclude_self(enabled)
        if self.occlusion_monitor is not None:
            self.occlusion_monitor.exclude_own_window = enabled

    def toggle_ctrl_move_raise(self):
        enabled = self.ctrl_move_raise_var.get()
        self.config_manager.set_ctrl_move_raise_enabled(enabled)
        self.update_ctrl_option_states()
        if enabled:
            self.start_ctrl_move_monitor()
        else:
            if self.stop_ctrl_move_monitor():
                self.status_var.set('Ctrl 悬停提升已暂停')

    def on_ctrl_move_required_changed(self):
        required = self.ctrl_move_required_var.get()
        self.config_manager.set_ctrl_move_required(required)
        if self.cursor_raise_monitor is not None:
            self.cursor_raise_monitor.require_movement = required

    def on_ctrl_move_activate_changed(self):
        enabled = self.ctrl_move_raise_activate_var.get()
        self.config_manager.set_ctrl_move_raise_activate(enabled)
        if self.cursor_raise_monitor is not None:
            self.cursor_raise_monitor.activate_window = enabled

    def on_ctrl_exclude_self_changed(self):
        enabled = self.ctrl_move_raise_exclude_self_var.get()
        self.config_manager.set_ctrl_move_raise_exclude_self(enabled)
        if self.cursor_raise_monitor is not None:
            self.cursor_raise_monitor.exclude_own_window = enabled

    def start_ctrl_move_monitor(self):
        if (
            self.cursor_raise_monitor is not None
            and self.cursor_raise_monitor.is_running
        ):
            return

        try:
            self.cursor_raise_monitor = CursorRaiseMonitor(
                event_callback=self.monitor_events.put,
                activate_window=self.ctrl_move_raise_activate_var.get(),
                require_movement=self.ctrl_move_required_var.get(),
                exclude_own_window=self.ctrl_move_raise_exclude_self_var.get(),
            )
            self.cursor_raise_monitor.start()
            self.status_var.set('Ctrl 悬停提升启动中...')
        except Exception as exc:
            self.cursor_raise_monitor = None
            self.ctrl_move_raise_var.set(False)
            self.config_manager.set_ctrl_move_raise_enabled(False)
            self.update_ctrl_option_states()
            messagebox.showerror(
                '错误',
                '启动 Ctrl 悬停提升失败：\n{0}'.format(exc)
            )
            self.status_var.set('Ctrl 悬停提升启动失败')

    def stop_ctrl_move_monitor(self):
        if self.cursor_raise_monitor is None:
            return True
        try:
            stopped = self.cursor_raise_monitor.stop()
        except Exception as exc:
            self.status_var.set(
                f'Ctrl 悬停监控停止失败：{exc}'
            )
            return False
        if not stopped:
            self.status_var.set('Ctrl 悬停监控线程仍在退出，请稍后重试')
            return False
        self.cursor_raise_monitor = None
        return True

    def start_auto_monitor(self):
        if self.occlusion_monitor is not None and self.occlusion_monitor.is_running:
            return

        try:
            self.occlusion_monitor = WindowOcclusionMonitor(
                event_callback=self.monitor_events.put,
                nudge_overlap=self.overlap_nudge_var.get(),
                exclude_own_window=self.auto_raise_exclude_self_var.get(),
            )
            self.occlusion_monitor.start()
            self.status_var.set('遮挡监控启动中...')
        except Exception as exc:
            self.occlusion_monitor = None
            self.auto_raise_var.set(False)
            self.config_manager.set_auto_raise_enabled(False)
            self.update_auto_option_states()
            messagebox.showerror('错误', f'启动遮挡监控失败：\n{exc}')
            self.status_var.set('遮挡监控启动失败')

    def stop_auto_monitor(self):
        if self.occlusion_monitor is None:
            return True
        try:
            stopped = self.occlusion_monitor.stop()
        except Exception as exc:
            self.status_var.set(f'遮挡监控停止失败：{exc}')
            return False
        if not stopped:
            self.status_var.set('遮挡监控线程仍在退出，请稍后重试')
            return False
        self.occlusion_monitor = None
        return True

    def poll_monitor_events(self):
        while True:
            try:
                event = self.monitor_events.get_nowait()
            except queue.Empty:
                break

            if event.kind in (
                'started',
                'stopped',
                'paused',
                'resumed',
                'raised',
                'error',
            ):
                if event.kind == 'error':
                    logger.error(
                        "监控事件: %s",
                        format_monitor_event(event),
                    )
                else:
                    logger.info(
                        "监控事件: %s",
                        format_monitor_event(event),
                    )
                self.status_var.set(format_monitor_event(event))

        if not self._exiting:
            self.root.after(250, self.poll_monitor_events)

    def exit_app(self):
        if self._exiting:
            return
        self._exiting = True
        for after_id in (
            self._window_refresh_poll_id,
            self._mica_shield_sync_id,
            self._startup_initialization_id,
        ):
            if after_id is None:
                continue
            try:
                self.root.after_cancel(after_id)
            except tk.TclError:
                pass
        self._window_refresh_poll_id = None
        self._mica_shield_sync_id = None
        self._startup_initialization_id = None
        if self._opacity_save_id is not None:
            try:
                self.root.after_cancel(self._opacity_save_id)
            except tk.TclError:
                pass
            self.save_opacity_setting()
        if self.theme_follower is not None:
            self.theme_follower.stop()
            self.theme_follower = None
        if self.tray_controller is not None:
            self.tray_controller.stop()
            self.tray_controller = None
        self.stop_auto_monitor()
        self.stop_ctrl_move_monitor()
        self.hide_mica_input_shield()
        if self.mica_input_shield is not None:
            self.mica_input_shield.destroy()
            self.mica_input_shield = None
        self.root.destroy()

    def is_normal_window(self, hwnd):
        """Return whether the catalog considers this a regular window."""
        return self.window_catalog.is_normal_window(hwnd)

    def refresh_monitor_list(self):
        """Refresh virtual desktops or physical monitor fallbacks."""
        self._set_desktop_sources(
            self.desktop_service.refresh_sources()
        )

    @staticmethod
    def _all_desktop_source():
        return {
            'kind': 'all',
            'id': None,
            'name': '全部桌面',
        }

    def _set_desktop_sources(self, sources):
        current = self.desktop_var.get()
        self.desktop_sources = sources
        names = [source['name'] for source in sources]
        self.desktop_combobox['values'] = names
        if current not in names:
            self.desktop_var.set(names[0])
        logger.info(
            "检测到 %s 个桌面或显示器来源",
            len(sources) - 1,
        )

    def _collect_physical_monitor_sources(self):
        """Return the all-desktop entry plus every physical monitor."""
        return self.desktop_service.physical_monitor_sources()

    def get_window_desktop_id(self, hwnd):
        """获取窗口所属的虚拟桌面 ID"""
        return self.desktop_service.get_window_desktop_id(hwnd)

    def on_desktop_changed(self, event=None):
        """当桌面选择改变时"""
        selected = self.desktop_var.get()
        logger.info("桌面选择改变: %s", selected)
        self.refresh_window_list()

    def get_window_icon_image(
        self,
        exe_path,
        size=(20, 20),
        foreground_rgb=(26, 26, 26),
        theme_mode="light",
    ):
        """Delegate icon extraction to the worker-safe catalog."""
        return self.window_catalog.get_window_icon_image(
            exe_path,
            size=size,
            foreground_rgb=foreground_rgb,
            theme_mode=theme_mode,
        )

    def get_window_process_info(self, hwnd):
        """Delegate process metadata lookup to the catalog."""
        return self.window_catalog.get_window_process_info(hwnd)

    def get_visible_windows(self):
        """Return windows for the current desktop source."""
        names = list(self.desktop_combobox['values'])
        source = self.desktop_service.resolve_source(
            self.desktop_var.get(),
            names,
            self.desktop_sources,
        )
        return self.window_catalog.get_visible_windows(source)

    def refresh_window_list(self):
        """Start an asynchronous window-list refresh."""
        if self._exiting:
            return
        if self._window_refresh_running or self._window_render_active:
            self._window_refresh_pending = True
            return

        try:
            hwnds = self.get_visible_windows()
        except Exception:
            logger.exception("枚举可见窗口失败")
            self.status_var.set('刷新窗口列表失败')
            return

        selected = {
            hwnd
            for hwnd, _, var in self.window_list
            if var.get()
        }
        palette = get_theme_palette(self.root)
        foreground_rgb = hex_to_rgb(palette["text"])
        theme_mode = self.theme_mode
        self._window_refresh_running = True
        self.status_var.set('正在刷新窗口列表...')
        thread = threading.Thread(
            target=self._collect_window_rows,
            args=(
                hwnds,
                selected,
                foreground_rgb,
                theme_mode,
            ),
            name="window-catalog-refresh",
            daemon=True,
        )
        thread.start()
        self._window_refresh_poll_id = self.root.after(
            50,
            self.poll_window_refresh_events,
        )

    def _collect_window_rows(
        self,
        hwnds,
        selected,
        foreground_rgb,
        theme_mode,
    ):
        rows, skipped_count = self.window_catalog.collect_rows(
            hwnds,
            foreground_rgb,
            theme_mode,
        )
        self.window_refresh_events.put((
            rows,
            skipped_count,
            selected,
            theme_mode,
        ))

    def poll_window_refresh_events(self):
        if self._exiting:
            return
        try:
            result = self.window_refresh_events.get_nowait()
        except queue.Empty:
            self._window_refresh_poll_id = self.root.after(
                75,
                self.poll_window_refresh_events,
            )
            return

        self._window_refresh_poll_id = None
        self._window_refresh_running = False
        rows, skipped_count, selected, theme_mode = result
        self._begin_window_render(rows, skipped_count, selected, theme_mode)

    def _begin_window_render(self, rows, skipped_count, selected, theme_mode):
        self._window_render_active = True
        self.arrange_btn.configure(state=tk.DISABLED)
        self._window_render_queue = rows
        self._window_render_selected = selected
        self._window_render_skipped = skipped_count
        self._window_render_index = 0
        self._window_render_theme_mode = theme_mode
        self._window_list_content_height = max(
            1,
            WINDOW_LIST_TOP_PADDING * 2
            + len(rows) * WINDOW_LIST_ROW_HEIGHT,
        )

        for row in self.window_rows.values():
            checkbox_widget = row.get('checkbox_widget')
            if checkbox_widget is not None:
                try:
                    checkbox_widget.destroy()
                except tk.TclError:
                    pass
        self.window_list_canvas.delete('window_row')
        self.window_rows.clear()
        self.window_list_icons.clear()
        self.window_list.clear()

        self._window_render_palette = get_theme_palette(self.root)
        self._window_render_normal_font = tkfont.Font(
            root=self.root,
            family=FONT_FAMILY,
            size=10,
        )
        self._window_render_accent_font = tkfont.Font(
            root=self.root,
            family=FONT_FAMILY,
            size=10,
            weight='bold',
        )
        self._window_render_canvas_width = max(
            self.window_list_canvas.winfo_width(),
            1,
        )
        self._render_next_window_batch()

    def _render_next_window_batch(self):
        if self._exiting:
            return
        total = len(self._window_render_queue)
        start = self._window_render_index
        end = min(start + WINDOW_RENDER_BATCH_SIZE, total)
        for row_index in range(start, end):
            self._render_window_row(
                self._window_render_queue[row_index],
                row_index,
            )
        self._window_render_index = end
        self.update_window_list_scrollregion()

        if end < total:
            self.root.after(1, self._render_next_window_batch)
            return
        self._finish_window_render()

    def _render_window_row(self, data, row_index):
        canvas = self.window_list_canvas
        palette = self._window_render_palette
        normal_font = self._window_render_normal_font
        accent_font = self._window_render_accent_font
        hwnd = data['hwnd']
        var = tk.BooleanVar(
            value=hwnd in self._window_render_selected,
        )
        self.window_list.append((hwnd, data['title'], var))

        row_tag = 'window_row_{0}'.format(hwnd)
        tags = (row_tag, 'window_row')
        y = (
            WINDOW_LIST_TOP_PADDING
            + row_index * WINDOW_LIST_ROW_HEIGHT
            + WINDOW_LIST_ROW_HEIGHT / 2
        )
        checkbox_left = 12
        checkbox_widget = ttk.Checkbutton(
            canvas,
            variable=var,
            style='Strong.TCheckbutton',
            takefocus=False,
        )
        checkbox_widget.update_idletasks()
        checkbox_window = canvas.create_window(
            checkbox_left,
            y,
            anchor=tk.W,
            window=checkbox_widget,
        )
        checkbox_width = max(checkbox_widget.winfo_reqwidth(), 14)

        icon_x = checkbox_left + checkbox_width + 6
        text_x = icon_x
        exe_path = data['exe_path']
        icon = self._get_tk_window_icon(
            exe_path,
            data['icon_image'],
        )
        if icon:
            canvas.create_image(
                icon_x,
                y,
                anchor=tk.W,
                image=icon,
                tags=tags,
            )
            self.window_list_icons[hwnd] = icon
            text_x = icon_x + 26

        current_x = text_x
        if exe_path:
            exe_name = os.path.basename(exe_path)
            canvas.create_text(
                current_x,
                y,
                text=exe_name,
                font=accent_font,
                fill=palette['accent'],
                anchor=tk.W,
                tags=tags,
            )
            current_x += accent_font.measure(exe_name) + 6

        base_text = (
            f"{data['title']} ({data['width']}x{data['height']}) "
            f"| [{hwnd}] | PID: {data['pid']}"
        )
        canvas.create_text(
            current_x,
            y,
            text=base_text,
            font=normal_font,
            fill=palette['text'],
            anchor=tk.W,
            tags=tags,
        )
        current_x += normal_font.measure(base_text)

        cmdline = data['cmdline']
        if (
            cmdline
            and len(cmdline) <= 80
            and current_x < self._window_render_canvas_width - 12
        ):
            canvas.create_text(
                current_x,
                y,
                text=f" | {cmdline}",
                font=normal_font,
                fill=palette['muted'],
                anchor=tk.W,
                tags=tags,
            )

        self.window_rows[hwnd] = {
            'var': var,
            'checkbox_window': checkbox_window,
            'checkbox_widget': checkbox_widget,
        }
        canvas.tag_bind(
            row_tag,
            '<Button-1>',
            lambda event, selected_hwnd=hwnd: (
                self.toggle_window_selection(selected_hwnd)
            ),
        )

    def _get_tk_window_icon(self, exe_path, icon_image):
        if icon_image is None:
            return None
        cache_key = (exe_path, self._window_render_theme_mode)
        cached = self._window_icon_photo_cache.get(cache_key)
        if cached is not None:
            return cached
        photo = ImageTk.PhotoImage(icon_image, master=self.root)
        self._window_icon_photo_cache[cache_key] = photo
        return photo

    def _finish_window_render(self):
        self._window_render_active = False
        self.arrange_btn.configure(state=tk.NORMAL)
        rendered_count = len(self._window_render_queue)
        self._window_list_content_height = max(
            1,
            WINDOW_LIST_TOP_PADDING * 2
            + rendered_count * WINDOW_LIST_ROW_HEIGHT,
        )
        self.update_window_list_scrollregion()
        status = f'找到 {rendered_count} 个可见窗口'
        if self._window_render_skipped:
            status += (
                f"，跳过 {self._window_render_skipped} 个已失效窗口"
            )
        self.status_var.set(status)

        if self._window_refresh_pending:
            self._window_refresh_pending = False
            self.root.after_idle(self.refresh_window_list)

    def toggle_window_selection(self, hwnd):
        """Toggle one Canvas-rendered window row."""
        row = self.window_rows.get(hwnd)
        if row is None:
            return
        row['var'].set(not row['var'].get())

    def update_window_checkbox(self, hwnd):
        """Keep the embedded ttk checkbox synchronized with its variable."""
        row = self.window_rows.get(hwnd)
        if row is None:
            return
        checked = bool(row['var'].get())
        state = 'selected' if checked else '!selected'
        row['checkbox_widget'].state([state])

    def update_all_window_checkboxes(self):
        for hwnd in self.window_rows:
            self.update_window_checkbox(hwnd)

    def invert_selection(self):
        """反转所有窗口的选中状态"""
        for hwnd, title, var in self.window_list:
            var.set(not var.get())
        self.update_all_window_checkboxes()

    def deselect_all(self):
        """全不选所有窗口"""
        for hwnd, title, var in self.window_list:
            var.set(False)
        self.update_all_window_checkboxes()

    def arrange_selected_windows(self):
        """排列选中的窗口"""
        # 获取选中的窗口
        selected_hwnds = []
        for hwnd, title, var in self.window_list:
            if var.get():
                selected_hwnds.append(hwnd)

        if not selected_hwnds:
            messagebox.showwarning('提示', '请至少选择一个窗口！')
            return

        # 获取偏移量
        offset = self.offset_var.get()
        count = len(selected_hwnds)

        # 确认对话框
        reply = messagebox.askyesno(
            '确认操作',
            f'即将排列 {count} 个窗口，偏移量为 {offset} 像素。\n确定要继续吗？'
        )

        if not reply:
            return

        # 执行窗口排列
        try:
            self.status_var.set(f'正在排列 {count} 个窗口...')
            result = arrange_windows(selected_hwnds, offset)
            status = f'成功排列 {result.moved_count} 个窗口'
            if result.skipped_count:
                status += f'，跳过 {result.skipped_count} 个窗口'
            self.status_var.set(status)
            messagebox.showinfo('完成', status)

        except Exception as e:
            logger.exception("排列窗口时发生错误")
            messagebox.showerror('错误', f'排列窗口时发生错误：\n{str(e)}')
            self.status_var.set('排列失败')
