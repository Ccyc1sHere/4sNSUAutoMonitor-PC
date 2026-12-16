"""从 GitHub Releases 更新 app.pyz；启动器版本不足时额外更新 launcher.exe。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import requests

import paths
from config import APP_DIR
from version import APP_VERSION, GITHUB_REPO

API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
UA = "4sAutoMonitorPC-Updater/1.1"


@dataclass
class UpdateInfo:
    available: bool = False
    no_release: bool = False
    error: str = ""
    version: str = ""
    tag: str = ""
    notes: str = ""
    app_name: str = ""
    app_url: str = ""
    app_size: int = 0
    app_digest: str = ""
    launcher_name: str = ""
    launcher_url: str = ""
    launcher_size: int = 0
    launcher_digest: str = ""
    min_launcher: int = 1
    current_launcher: int = 0
    launcher_required: bool = False


class DownloadCancelled(Exception):
    pass


def parse_version(value: str):
    if not value:
        return ()
    match = re.search(r"(\d+(?:\.\d+)*)", str(value))
    if not match:
        return ()
    try:
        return tuple(int(x) for x in match.group(1).split("."))
    except Exception:
        return ()


def compare_versions(left, right) -> int:
    a = tuple(left) if isinstance(left, (tuple, list)) else parse_version(left)
    b = tuple(right) if isinstance(right, (tuple, list)) else parse_version(right)
    if not a or not b:
        return 0
    length = max(len(a), len(b))
    for i in range(length):
        av = a[i] if i < len(a) else 0
        bv = b[i] if i < len(b) else 0
        if av > bv:
            return 1
        if av < bv:
            return -1
    return 0


def _json_asset(url: str) -> dict:
    try:
        resp = requests.get(url, timeout=(10, 20), headers={
            "Accept": "application/json",
            "User-Agent": UA,
        })
        if resp.status_code == 200:
            text = resp.content.decode("utf-8-sig", "ignore")
            data = json.loads(text)
            return data if isinstance(data, dict) else {}
    except Exception:
        pass
    return {}


def check_for_update(current: str = APP_VERSION) -> UpdateInfo:
    info = UpdateInfo(current_launcher=paths.launcher_version())
    try:
        resp = requests.get(API_URL, timeout=(10, 20), headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": UA,
        })
        if resp.status_code == 404:
            info.no_release = True
            info.error = "PC 仓库暂无正式 Release"
            return info
        if resp.status_code != 200:
            info.error = f"GitHub 返回 {resp.status_code}"
            return info
        data = resp.json()
        info.tag = data.get("tag_name") or ""
        info.notes = data.get("body") or ""
        info.version = ".".join(str(x) for x in parse_version(info.tag))
        if not info.version:
            info.error = f"无法解析版本号：{info.tag}"
            return info

        assets = data.get("assets") or []
        manifest_url = ""
        launcher_asset = None
        for asset in assets:
            name = (asset.get("name") or "").lower()
            url = asset.get("browser_download_url") or ""
            if name == "manifest.json":
                manifest_url = url
            elif name.endswith(".pyz") and not info.app_url:
                info.app_name = asset.get("name") or ""
                info.app_url = url
                info.app_size = int(asset.get("size") or 0)
                info.app_digest = asset.get("digest") or ""
            elif name.endswith(".exe") and launcher_asset is None:
                launcher_asset = asset

        manifest = _json_asset(manifest_url) if manifest_url else {}
        if manifest:
            info.min_launcher = int(manifest.get("min_launcher") or 1)
            if manifest.get("app_sha256"):
                info.app_digest = "sha256:" + str(manifest["app_sha256"]).lower()
            if manifest.get("notes"):
                info.notes = manifest["notes"]
            launcher_name = manifest.get("launcher_asset") or ""
            if launcher_name:
                for asset in assets:
                    if asset.get("name") == launcher_name:
                        launcher_asset = asset
                        break
            if manifest.get("launcher_sha256"):
                info.launcher_digest = "sha256:" + str(manifest["launcher_sha256"]).lower()

        if launcher_asset:
            info.launcher_name = launcher_asset.get("name") or ""
            info.launcher_url = launcher_asset.get("browser_download_url") or ""
            info.launcher_size = int(launcher_asset.get("size") or 0)
            if not info.launcher_digest:
                info.launcher_digest = launcher_asset.get("digest") or ""

        if not info.app_url:
            info.error = "最新 Release 中没有 app.pyz"
            return info
        info.launcher_required = info.min_launcher > info.current_launcher
        if info.launcher_required and not info.launcher_url:
            info.error = "此版本需要新版启动器，但 Release 未提供 launcher.exe"
            return info
        info.available = compare_versions(info.version, current) > 0
        return info
    except requests.exceptions.SSLError:
        info.error = "无法验证 GitHub 证书，请检查代理/VPN 或系统时间"
        return info
    except Exception as exc:
        info.error = f"检查更新失败：{exc.__class__.__name__}"
        return info


def _download(url: str, suffix: str, size: int, digest: str,
              progress=None, cancel: threading.Event | None = None) -> Path:
    target = Path(tempfile.gettempdir()) / f"4sAutoMonitorPC-update-{int(time.time())}{suffix}"
    if target.exists():
        try:
            target.unlink()
        except Exception:
            pass
    downloaded = 0
    sha = hashlib.sha256()
    try:
        with requests.get(url, stream=True, timeout=(15, 60),
                          headers={"User-Agent": UA}) as resp:
            if resp.status_code != 200:
                raise RuntimeError(f"下载失败 HTTP {resp.status_code}")
            total = int(resp.headers.get("Content-Length") or size or 0)
            with open(target, "wb") as fh:
                for chunk in resp.iter_content(chunk_size=64 * 1024):
                    if cancel is not None and cancel.is_set():
                        raise DownloadCancelled()
                    if not chunk:
                        continue
                    fh.write(chunk)
                    sha.update(chunk)
                    downloaded += len(chunk)
                    if progress and total > 0:
                        progress(min(100, int(downloaded * 100 / total)))
        if size and downloaded != size:
            raise RuntimeError(f"下载大小不一致：{downloaded}/{size}")
        if digest.startswith("sha256:"):
            expected = digest.split(":", 1)[1].lower()
            if sha.hexdigest().lower() != expected:
                raise RuntimeError("下载文件校验失败")
        if not target.exists() or target.stat().st_size < 100:
            raise RuntimeError("更新文件异常")
        return target
    except Exception:
        try:
            if target.exists():
                target.unlink()
        except Exception:
            pass
        raise


def download_app(info: UpdateInfo, progress=None,
                 cancel: threading.Event | None = None) -> Path:
    if not info.app_url:
        raise ValueError("app.pyz 下载地址为空")
    return _download(info.app_url, ".pyz", info.app_size, info.app_digest, progress, cancel)


def download_launcher(info: UpdateInfo, progress=None,
                      cancel: threading.Event | None = None) -> Path | None:
    if not info.launcher_required:
        return None
    if not info.launcher_url:
        raise ValueError("启动器下载地址为空")
    return _download(info.launcher_url, ".exe", info.launcher_size,
                     info.launcher_digest, progress, cancel)


def can_self_update() -> bool:
    return (paths.app_pyz_path() is not None
            and paths.launcher_path() is not None
            and paths.app_pyz_path().exists())


def apply_update_and_restart(new_app: Path, new_launcher: Path | None = None,
                             pid: int | None = None) -> Path:
    """启动启动器的 --apply-update 模式：等待退出、替换 app.pyz/launcher、重启。"""
    app_path = paths.app_pyz_path()
    launcher_path = paths.launcher_path()
    if not app_path or not launcher_path:
        raise RuntimeError("当前不是 launcher + app.pyz 运行模式")
    pid = int(pid or os.getpid())
    log_dir = APP_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "update.log"

    updater = launcher_path
    if new_launcher:
        # 运行中的 launcher 自身无法被覆盖，复制一份到临时目录执行替换。
        updater = Path(tempfile.gettempdir()) / f"4sAutoMonitorPC-updater-{pid}.exe"
        shutil.copy2(launcher_path, updater)

    args = [
        str(updater), "--apply-update", str(pid), str(app_path),
        str(new_app), str(launcher_path),
        str(new_launcher) if new_launcher else "-", str(log_path),
    ]
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(args, creationflags=flags, close_fds=True)
    return updater
