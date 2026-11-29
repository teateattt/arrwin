"""JSON-backed application settings with editable defaults."""

import json
import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


DEFAULT_CONFIG = {
    "window_width": 820,
    "window_height": 680,
    "window_offset": 35,
    "window_opacity": 100,
    "auto_raise_enabled": False,
    "auto_raise_nudge_overlap": False,
    "auto_raise_exclude_self": True,
    "ctrl_move_raise_enabled": False,
    "ctrl_move_required": True,
    "ctrl_move_raise_activate": False,
    "ctrl_move_raise_exclude_self": True,
    "experimental_client_mica": True,
}

MIN_WINDOW_OPACITY = 92
MAX_WINDOW_OPACITY = 100
MIN_WINDOW_WIDTH = 820
MAX_WINDOW_WIDTH = 16384
MIN_WINDOW_HEIGHT = 600
MAX_WINDOW_HEIGHT = 16384
MIN_WINDOW_OFFSET = 10
MAX_WINDOW_OFFSET = 200


def clamp_int(value, minimum, maximum):
    """Clamp an integer-like value to an inclusive range."""
    return max(minimum, min(maximum, int(value)))


def default_config_path():
    if getattr(sys, "frozen", False):
        base_dir = Path(sys.executable).resolve().parent
    else:
        base_dir = Path(__file__).resolve().parent
    return base_dir / "config.json"


class ConfigManager:
    """Read and persist all settings in one editable JSON file."""

    def __init__(self, config_path=None):
        self.last_error = None
        self.config_path = (
            Path(config_path)
            if config_path is not None
            else default_config_path()
        )
        self.config = self.load_config()

    def _normalize_config(self, loaded):
        config = dict(DEFAULT_CONFIG)
        config.update(loaded)
        for name, default_value in DEFAULT_CONFIG.items():
            value = config.get(name, default_value)
            if isinstance(default_value, bool):
                if isinstance(value, bool):
                    config[name] = value
                elif value in (0, 1):
                    config[name] = bool(value)
                else:
                    config[name] = default_value
            elif isinstance(default_value, int):
                try:
                    config[name] = int(value)
                except (TypeError, ValueError):
                    config[name] = default_value
        config["window_width"] = clamp_int(
            config["window_width"],
            MIN_WINDOW_WIDTH,
            MAX_WINDOW_WIDTH,
        )
        config["window_height"] = clamp_int(
            config["window_height"],
            MIN_WINDOW_HEIGHT,
            MAX_WINDOW_HEIGHT,
        )
        config["window_offset"] = clamp_int(
            config["window_offset"],
            MIN_WINDOW_OFFSET,
            MAX_WINDOW_OFFSET,
        )
        config["window_opacity"] = clamp_int(
            config["window_opacity"],
            MIN_WINDOW_OPACITY,
            MAX_WINDOW_OPACITY,
        )
        return config

    def load_config(self):
        if not self.config_path.exists():
            config = dict(DEFAULT_CONFIG)
            self.config = config
            self.save_config()
            return config

        try:
            with self.config_path.open("r", encoding="utf-8") as handle:
                loaded = json.load(handle)
            if not isinstance(loaded, dict):
                raise ValueError("配置根节点必须是 JSON 对象")
            return self._normalize_config(loaded)
        except Exception as exc:
            logger.exception("读取配置文件失败，使用默认值")
            return dict(DEFAULT_CONFIG)

    def save_config(self):
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            temporary_path = self.config_path.with_suffix(
                self.config_path.suffix + ".tmp"
            )
            with temporary_path.open("w", encoding="utf-8") as handle:
                json.dump(
                    self.config,
                    handle,
                    ensure_ascii=False,
                    indent=2,
                )
                handle.write("\n")
            os.replace(temporary_path, self.config_path)
            self.last_error = None
            return True
        except Exception as exc:
            self.last_error = str(exc)
            logger.exception("保存配置文件失败")
            return False

    def _get_bool(self, name):
        return bool(self.config.get(name, DEFAULT_CONFIG[name]))

    def _set_bool(self, name, enabled):
        self.config[name] = bool(enabled)
        return self.save_config()

    def get_window_width(self):
        return clamp_int(
            self.config.get(
                "window_width",
                DEFAULT_CONFIG["window_width"],
            ),
            MIN_WINDOW_WIDTH,
            MAX_WINDOW_WIDTH,
        )

    def get_window_height(self):
        return clamp_int(
            self.config.get(
                "window_height",
                DEFAULT_CONFIG["window_height"],
            ),
            MIN_WINDOW_HEIGHT,
            MAX_WINDOW_HEIGHT,
        )

    def set_window_size(self, width, height):
        self.config["window_width"] = clamp_int(
            width,
            MIN_WINDOW_WIDTH,
            MAX_WINDOW_WIDTH,
        )
        self.config["window_height"] = clamp_int(
            height,
            MIN_WINDOW_HEIGHT,
            MAX_WINDOW_HEIGHT,
        )
        return self.save_config()

    def get_window_offset(self):
        return clamp_int(
            self.config.get(
                "window_offset",
                DEFAULT_CONFIG["window_offset"],
            ),
            MIN_WINDOW_OFFSET,
            MAX_WINDOW_OFFSET,
        )

    def set_window_offset(self, offset):
        self.config["window_offset"] = clamp_int(
            offset,
            MIN_WINDOW_OFFSET,
            MAX_WINDOW_OFFSET,
        )
        return self.save_config()

    def get_window_opacity(self):
        opacity = int(self.config.get(
            "window_opacity",
            DEFAULT_CONFIG["window_opacity"],
        ))
        return clamp_int(
            opacity,
            MIN_WINDOW_OPACITY,
            MAX_WINDOW_OPACITY,
        )

    def set_window_opacity(self, opacity):
        self.config["window_opacity"] = clamp_int(
            opacity,
            MIN_WINDOW_OPACITY,
            MAX_WINDOW_OPACITY,
        )
        return self.save_config()

    def get_auto_raise_enabled(self):
        return self._get_bool("auto_raise_enabled")

    def set_auto_raise_enabled(self, enabled):
        self._set_bool("auto_raise_enabled", enabled)

    def get_auto_raise_nudge_overlap(self):
        return self._get_bool("auto_raise_nudge_overlap")

    def set_auto_raise_nudge_overlap(self, enabled):
        self._set_bool("auto_raise_nudge_overlap", enabled)

    def get_auto_raise_exclude_self(self):
        return self._get_bool("auto_raise_exclude_self")

    def set_auto_raise_exclude_self(self, enabled):
        self._set_bool("auto_raise_exclude_self", enabled)

    def get_ctrl_move_raise_enabled(self):
        return self._get_bool("ctrl_move_raise_enabled")

    def set_ctrl_move_raise_enabled(self, enabled):
        self._set_bool("ctrl_move_raise_enabled", enabled)

    def get_ctrl_move_required(self):
        return self._get_bool("ctrl_move_required")

    def set_ctrl_move_required(self, required):
        self._set_bool("ctrl_move_required", required)

    def get_ctrl_move_raise_activate(self):
        return self._get_bool("ctrl_move_raise_activate")

    def set_ctrl_move_raise_activate(self, enabled):
        self._set_bool("ctrl_move_raise_activate", enabled)

    def get_ctrl_move_raise_exclude_self(self):
        return self._get_bool("ctrl_move_raise_exclude_self")

    def set_ctrl_move_raise_exclude_self(self, enabled):
        self._set_bool("ctrl_move_raise_exclude_self", enabled)

    def get_experimental_client_mica(self):
        return self._get_bool("experimental_client_mica")

    def set_experimental_client_mica(self, enabled):
        self._set_bool("experimental_client_mica", enabled)
