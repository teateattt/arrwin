"""Application logging and native crash diagnostics."""

import faulthandler
import logging
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path


LOG_FILE_NAME = "arrwin.log"
_CRASH_STREAM = None


def log_file_path(base_dir=None):
    """Return the log path, placing it beside the executable when frozen."""
    if base_dir is not None:
        directory = Path(base_dir)
    elif getattr(sys, "frozen", False):
        directory = Path(sys.executable).resolve().parent
    else:
        directory = Path(__file__).resolve().parent
    return directory / LOG_FILE_NAME


def configure_logging(base_dir=None):
    """Configure rotating logs and faulthandler, returning the log path."""
    global _CRASH_STREAM

    path = log_file_path(base_dir)
    logger = logging.getLogger()
    logger.setLevel(logging.INFO)

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            path,
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter(
            "%(asctime)s | %(levelname)s | %(threadName)s | "
            "%(name)s | %(message)s"
        ))
        logger.handlers.clear()
        logger.addHandler(handler)
        logger.propagate = False

        _CRASH_STREAM = path.open("a", encoding="utf-8", buffering=1)
        faulthandler.enable(file=_CRASH_STREAM, all_threads=True)
    except Exception:
        logging.basicConfig(level=logging.INFO)
        logging.exception("初始化日志失败: %s", path)
        return path

    def handle_exception(exc_type, exc_value, exc_traceback):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
            return
        logger.critical(
            "未捕获异常",
            exc_info=(exc_type, exc_value, exc_traceback),
        )

    def handle_thread_exception(args):
        logger.critical(
            "后台线程未捕获异常: %s",
            args.thread.name if args.thread else "unknown",
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = handle_exception
    threading.excepthook = handle_thread_exception
    logger.info("日志初始化完成: %s", path)
    return path
