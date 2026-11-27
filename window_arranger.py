"""Move selected windows into a staggered layout."""

from dataclasses import dataclass
import logging

import win32gui


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ArrangeResult:
    moved_count: int
    skipped_count: int


def arrange_windows(
    hwnds,
    offset,
    is_window=win32gui.IsWindow,
    get_window_rect=win32gui.GetWindowRect,
    move_window=win32gui.MoveWindow,
):
    """Move windows and continue when individual handles are invalid."""
    x = 0
    y = len(hwnds) * offset
    moved_count = 0
    skipped_count = 0

    for hwnd in hwnds:
        try:
            if not is_window(hwnd):
                skipped_count += 1
                continue
            rect = get_window_rect(hwnd)
            width = rect[2] - rect[0]
            height = rect[3] - rect[1]
            if width <= 0 or height <= 0:
                skipped_count += 1
                continue
            move_window(hwnd, x, y, width, height, True)
            moved_count += 1
        except Exception:
            skipped_count += 1
            logger.debug(
                "排列窗口失败: %s",
                hwnd,
                exc_info=True,
            )
            continue
        x += offset
        y -= offset

    return ArrangeResult(moved_count, skipped_count)
