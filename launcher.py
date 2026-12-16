"""启动器：加载 app/app.pyz；也负责在退出后替换 app.pyz / launcher.exe。"""
from __future__ import annotations

import ctypes
import os
import runpy
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

try:
    import launcher_deps  # noqa: F401
except Exception:
    pass

from launcher_version import LAUNCHER_VERSION
SYNCHRONIZE = 0x00100000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _log(message: str, log_path: Path | None = None):
    try:
        target = log_path
        if target is None:
            target = (Path(os.environ.get("APPDATA", str(Path.home())))
                      / "4sAutoNotice" / "logs" / "launcher.log")
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(message.rstrip() + "\n")
    except Exception:
        pass


def _message(title: str, text: str):
    try:
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x10)
    except Exception:
        pass


def _run(app: Path) -> int:
    sys.path.insert(0, str(app))
    try:
        runpy.run_path(str(app), run_name="__main__")
        return 0
    except SystemExit as exc:
        try:
            return int(exc.code or 0)
        except Exception:
            return 0


def _wait_process(pid: int, timeout_ms: int = 60000):
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(SYNCHRONIZE, False, int(pid))
        if not handle:
            return
        try:
            kernel32.WaitForSingleObject(handle, timeout_ms)
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        time.sleep(1)


def _copy_with_retry(source: Path, target: Path, attempts: int = 60) -> bool:
    for _ in range(attempts):
        try:
            shutil.copy2(source, target)
            return True
        except Exception:
            time.sleep(1)
    return False


def _apply_update(args: list[str]) -> int:
    """args: pid app new_app launcher new_launcher|- log"""
    if len(args) < 6:
        return 2
    pid = int(args[0])
    app = Path(args[1])
    new_app = Path(args[2])
    launcher = Path(args[3])
    new_launcher = None if args[4] == "-" else Path(args[4])
    log_path = Path(args[5])
    _log(f"开始更新 pid={pid} app={app} launcher={launcher}", log_path)
    _wait_process(pid)
    time.sleep(0.8)

    if app.exists():
        _copy_with_retry(app, app.with_suffix(app.suffix + ".bak"), 5)
    ok_app = _copy_with_retry(new_app, app)
    _log(f"app.pyz 替换 {'成功' if ok_app else '失败'}", log_path)

    if new_launcher:
        if launcher.exists():
            _copy_with_retry(launcher, launcher.with_suffix(launcher.suffix + ".bak"), 5)
        ok_launcher = _copy_with_retry(new_launcher, launcher)
        _log(f"launcher 替换 {'成功' if ok_launcher else '失败'}", log_path)

    try:
        subprocess.Popen([str(launcher)], close_fds=True,
                         creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP)
        _log("已启动新版本", log_path)
    except Exception:
        _log("启动新版本失败：\n" + traceback.format_exc(), log_path)
    return 0


def main() -> int:
    if len(sys.argv) >= 8 and sys.argv[1] == "--apply-update":
        return _apply_update(sys.argv[2:8])

    base = _base_dir()
    app = base / "app" / "app.pyz"
    backup = base / "app" / "app.pyz.bak"
    os.environ["AUTONOTICE_HOME"] = str(base)
    os.environ["AUTONOTICE_APP_PYZ"] = str(app)
    os.environ["AUTONOTICE_LAUNCHER"] = str(Path(sys.executable).resolve())
    os.environ["AUTONOTICE_LAUNCHER_VERSION"] = str(LAUNCHER_VERSION)
    try:
        os.chdir(base)
    except Exception:
        pass

    if not app.exists():
        _log(f"app.pyz 不存在：{app}")
        _message("4s活动监控", f"缺少程序文件：\n{app}\n\n请重新解压完整程序包。")
        return 1

    try:
        return _run(app)
    except Exception:
        _log("app.pyz 运行失败：\n" + traceback.format_exc())
        if backup.exists():
            _log("尝试回退 app.pyz.bak")
            # 清理刚从损坏的 app.pyz 导入的模块，避免回退时仍使用半加载代码
            for name, module in list(sys.modules.items()):
                try:
                    f = str(getattr(module, "__file__", "") or "")
                except Exception:
                    continue
                if str(app) in f:
                    sys.modules.pop(name, None)
            try:
                return _run(backup)
            except Exception:
                _log("回退也失败：\n" + traceback.format_exc())
        _message("4s活动监控", "程序启动失败。\n请查看日志：\n"
                 f"{Path(os.environ.get('APPDATA', '')) / '4sAutoNotice' / 'logs'}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
