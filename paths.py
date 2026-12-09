"""运行目录解析：兼容源码运行、launcher + app.pyz 运行。"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def app_home() -> Path:
    env = os.environ.get("AUTONOTICE_HOME")
    if env:
        return Path(env).resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


APP_HOME = app_home()
ASSETS_DIR = APP_HOME / "assets"


def app_pyz_path() -> Path | None:
    env = os.environ.get("AUTONOTICE_APP_PYZ")
    if env:
        return Path(env).resolve()
    argv = Path(sys.argv[0])
    if argv.suffix.lower() == ".pyz":
        return argv.resolve()
    return None


def launcher_path() -> Path | None:
    env = os.environ.get("AUTONOTICE_LAUNCHER")
    if env:
        return Path(env).resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve()
    return None


def launcher_version() -> int:
    try:
        return int(os.environ.get("AUTONOTICE_LAUNCHER_VERSION", "0") or 0)
    except Exception:
        return 0
