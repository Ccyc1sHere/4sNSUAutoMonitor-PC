"""Windows 启动项与单实例辅助。"""
from __future__ import annotations

import ctypes
import logging
import sys
from pathlib import Path

log = logging.getLogger("4sAutoNotice")
_MUTEX = None


def acquire_single_instance() -> bool:
    global _MUTEX
    try:
        kernel32 = ctypes.windll.kernel32
        _MUTEX = kernel32.CreateMutexW(None, False, "Local\\4sAutoMonitorPC")
        return kernel32.GetLastError() != 183
    except Exception:
        return True


def startup_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    if pyw.exists():
        exe = pyw
    return f'"{exe}" "{Path(sys.argv[0]).resolve()}"'


def set_autostart(enabled: bool):
    try:
        import winreg
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0,
                            winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, "4sAutoMonitorPC", 0, winreg.REG_SZ,
                                  startup_command())
            else:
                try:
                    winreg.DeleteValue(key, "4sAutoMonitorPC")
                except FileNotFoundError:
                    pass
    except Exception as exc:
        log.warning("设置开机启动失败：%s", exc)
