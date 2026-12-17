"""4s活动监控 - 电脑端入口。"""
from __future__ import annotations

import ctypes
import logging
import sys

# WebView2 需要主线程为 STA；必须在导入 tkinter / pythonnet 之前调用
try:
    ctypes.windll.ole32.CoInitializeEx(None, 0x2)
except Exception:
    pass

import tkinter as tk

import notify
from client import PlatformClient
from config import Config
from monitor import Monitor
from ui import MainWindow
from winutil import acquire_single_instance, set_autostart

log = logging.getLogger("4sAutoNotice")
_TRAY = None


def start_tray(ui: MainWindow, cfg: Config):
    try:
        import pystray
        from PIL import Image
        image = Image.open(notify.ICON_PATH)
        menu = pystray.Menu(
            pystray.MenuItem("打开主界面", lambda: ui.queue.put(("action", "show")),
                             default=True),
            pystray.MenuItem("立即扫描", lambda: ui.queue.put(("action", "scan"))),
            pystray.MenuItem(
                lambda item: "恢复监控" if not cfg.get("monitor_enabled", True) else "暂停监控",
                lambda: ui.queue.put(("action", "toggle"))),
            pystray.MenuItem("账号", lambda: ui.queue.put(("action", "account"))),
            pystray.MenuItem("设置", lambda: ui.queue.put(("action", "settings"))),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", lambda: ui.queue.put(("action", "quit"))),
        )
        icon = pystray.Icon("4sAutoMonitorPC", image, "4s活动监控", menu)
        icon.run_detached()
        return icon
    except Exception as exc:
        log.warning("托盘创建失败，关闭窗口将直接退出：%s", exc)
        return None


def selftest() -> int:
    try:
        from config import dpapi_protect, dpapi_unprotect
        from crypto import encrypt_password, aes_ecb_pkcs7_encrypt
        from update import compare_versions
        assert notify.ICON_PATH.exists(), f"图标缺失：{notify.ICON_PATH}"
        assert compare_versions("1.1.0", "1.0.1") > 0
        assert compare_versions("v1.0.0", "1.1.0") < 0
        encrypted = encrypt_password("selftest")
        assert encrypted and len(encrypted) > 8
        assert aes_ecb_pkcs7_encrypt('{"x":1,"y":5}', "0123456789abcdef")
        assert dpapi_unprotect(dpapi_protect("中文密码")) == "中文密码"
        cfg = Config()
        assert 1 <= int(cfg.get("interval_min", 5)) <= 1440
        sample = {
            "infoId": "123", "activityName": "测试活动", "status": "4",
            "registerStartTime": 1767225600000, "registerEndTime": 1767312000000,
            "registerAndLimitPeople": "12/60",
        }
        item = PlatformClient.parse_activity(sample)
        assert item["id"] == "123" and item["name"] == "测试活动"
        assert item["limit_text"], item["limit_text"]
        print("selftest ok")
        print("fullscreen:", notify.is_fullscreen())
        return 0
    except Exception as exc:
        print("selftest failed:", exc)
        return 1


def main() -> int:
    notify.setup_logging()
    if "--selftest" in sys.argv:
        return selftest()
    if "--toast-test" in sys.argv:
        return 0 if notify.show_toast("4s活动监控", "打包版 Win11 弹窗测试") else 1
    if "--proxy-selftest" in sys.argv:
        try:
            import truststore  # noqa: F401
            import update as upd
            log.info("proxy selftest ok: %s", upd.describe_proxy())
            return 0
        except Exception:
            log.exception("proxy selftest failed")
            return 1
    if "--webview-selftest" in sys.argv:
        try:
            import clr  # noqa: F401
            import webview.platforms.edgechromium  # noqa: F401
            import tkwebview2.tkwebview2  # noqa: F401
            from webview.platforms.winforms import _is_chromium
            log.info("webview selftest ok, chromium=%s", _is_chromium())
            return 0
        except Exception:
            log.exception("webview selftest failed")
            return 1
    if not acquire_single_instance():
        ctypes.windll.user32.MessageBoxW(
            None, "4s活动监控电脑端已经在运行。\n请查看右下角托盘图标。",
            "4s活动监控", 0x40)
        return 0

    cfg = Config()
    set_autostart(cfg.get("start_with_windows", False))
    client = PlatformClient(cfg)
    monitor = Monitor(cfg, client)

    root = tk.Tk()
    root.report_callback_exception = lambda exc, value, tb: log.error(
        "界面回调异常", exc_info=(exc, value, tb))

    tray_holder = {"icon": None}

    def on_tray_stop():
        icon = tray_holder.get("icon")
        if icon:
            try:
                icon.stop()
            except Exception:
                pass

    ui = MainWindow(root, cfg, client, monitor, on_tray_stop)
    icon = start_tray(ui, cfg)
    tray_holder["icon"] = icon
    if icon is None:
        cfg.data["minimize_to_tray"] = False

    try:
        root.mainloop()
    finally:
        try:
            monitor.stop()
        except Exception:
            pass
        on_tray_stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
