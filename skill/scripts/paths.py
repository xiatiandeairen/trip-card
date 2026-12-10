"""XDG 目录：个人档案在 config，行程在 data，当前行程在 state，地图缓存和生成物在 cache。"""
import os
from pathlib import Path


def _xdg(var, default):
    return Path(os.environ.get(var) or os.path.expanduser(default)) / "trip-card"


CACHE = _xdg("XDG_CACHE_HOME", "~/.cache")


def profile_path():
    return _xdg("XDG_CONFIG_HOME", "~/.config") / "profile.json"


def data_dir():
    """行程数据的根目录，也是 git 仓库的根。"""
    return _xdg("XDG_DATA_HOME", "~/.local/share")


def trips_dir():
    return data_dir() / "trips"


def state_dir():
    return _xdg("XDG_STATE_HOME", "~/.local/state")
