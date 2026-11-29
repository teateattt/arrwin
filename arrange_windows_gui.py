"""Compatibility entry point for the Arrwin desktop application."""

import logging
import sys
import tkinter as tk

from app_logging import configure_logging
from desktop_service import PYVDA_AVAILABLE
from startup_manager import StartupManager, startup_requested
from tray_manager import (
    SingleInstanceGuard,
    set_windows_app_id,
    show_single_instance_message,
)
from ui_main import WindowArranger
from ui_theme import configure_tk_scaling, enable_dpi_awareness


logger = logging.getLogger(__name__)


def main():
    log_path = configure_logging()
    logger.info("Arrwin 启动，日志: %s", log_path)
    if not PYVDA_AVAILABLE:
        logger.warning("pyvda 不可用，将使用物理显示器")

    enable_dpi_awareness()
    startup_mode = startup_requested()
    set_windows_app_id()
    startup_manager = StartupManager()
    if getattr(sys, "frozen", False):
        try:
            startup_manager.sync_path()
        except Exception:
            logger.exception("更新自动启动路径失败")

    instance_guard = SingleInstanceGuard()
    if not instance_guard.acquire():
        if not startup_mode:
            show_single_instance_message()
        return

    try:
        root = tk.Tk()
        configure_tk_scaling(root)
        if startup_mode:
            root.withdraw()
        WindowArranger(
            root,
            startup_mode=startup_mode,
            startup_manager=startup_manager,
        )
        root.mainloop()
    finally:
        instance_guard.release()


__all__ = ["WindowArranger", "main"]


if __name__ == "__main__":
    main()
