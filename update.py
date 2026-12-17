"""从 GitHub Releases 更新 app.pyz；启动器版本不足时额外更新 launcher.exe。"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import ssl
import subprocess
import tempfile
import threading
import time
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter

import paths
from config import APP_DIR, Config
from version import APP_VERSION, GITHUB_REPO

API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"
UA = "4sAutoMonitorPC-Updater/1.2"
DEFAULT_PROXY_URL = "http://127.0.0.1:26561"
log = logging.getLogger("4sAutoNotice")


def _normalize_proxy(value: str) -> str:
    v = (value or "").strip()
    if not v:
        return ""
    if "://" not in v:
        v = "http://" + v
    return v.rstrip("/")


def _parse_proxy_server(server: str) -> dict:
    server = (server or "").strip()
    if not server:
        return {}
    out = {}
    if "=" in server:
        for part in server.split(";"):
            if "=" not in part:
                continue
            k, v = part.split("=", 1)
            k = k.strip().lower()
            v = _normalize_proxy(v)
            if not v:
                continue
            if k in ("http", "https"):
                out[k] = v
            elif k in ("socks", "socks5"):
                out["socks5"] = v
    else:
        v = _normalize_proxy(server)
        if v:
            out = {"http": v, "https": v}
    if out.get("http") and not out.get("https"):
        out["https"] = out["http"]
    return out


def _proxy_from_pac(url: str) -> dict:
    try:
        parsed = urlparse(url)
        if parsed.scheme == "file":
            path = urllib.request.url2pathname(parsed.path)
            text = Path(path).read_text(encoding="utf-8", errors="ignore")
        else:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(url, timeout=3) as resp:
                text = resp.read(200000).decode("utf-8", errors="ignore")
        candidates = re.findall(r"(?:PROXY|HTTPS)\s+([A-Za-z0-9_.\-\[\]:]+:\d+)", text, flags=re.I)
        if candidates:
            v = _normalize_proxy(candidates[0])
            return {"http": v, "https": v}
    except Exception:
        pass
    return {}


def _windows_registry_proxy() -> dict:
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Internet Settings")
        try:
            try:
                enable, _ = winreg.QueryValueEx(key, "ProxyEnable")
            except Exception:
                enable = 0
            server = ""
            try:
                server, _ = winreg.QueryValueEx(key, "ProxyServer")
            except Exception:
                pass
            pac = ""
            try:
                pac, _ = winreg.QueryValueEx(key, "AutoConfigURL")
            except Exception:
                pass
        finally:
            winreg.CloseKey(key)
        if enable and server:
            p = _parse_proxy_server(server)
            if p:
                return p
        if pac:
            p = _proxy_from_pac(pac)
            if p:
                return p
    except Exception:
        pass
    return {}


def _env_proxies() -> dict:
    try:
        raw = urllib.request.getproxies_environment()
    except Exception:
        raw = {}
    out = {}
    for k in ("http", "https"):
        v = raw.get(k) or raw.get(k.upper()) or raw.get("all") or raw.get("ALL")
        if v:
            v = _normalize_proxy(v)
            if v:
                out[k] = v
    if out.get("http") and not out.get("https"):
        out["https"] = out["http"]
    return out


def resolve_proxies(mode: str | None = None, custom_url: str | None = None,
                    cfg: Config | None = None) -> dict:
    if cfg is None:
        try:
            cfg = Config()
        except Exception:
            cfg = None
    if mode is None:
        mode = cfg.get("update_proxy_mode", "system") if cfg else "system"
    if custom_url is None:
        custom_url = cfg.get("update_proxy_url", DEFAULT_PROXY_URL) if cfg else DEFAULT_PROXY_URL
    mode = str(mode or "system").lower()
    if mode == "direct":
        return {}
    if mode == "custom":
        v = _normalize_proxy(custom_url or DEFAULT_PROXY_URL)
        return {"http": v, "https": v} if v else {}
    # system: Windows 注册表（含固定代理/PAC）优先，其次环境变量
    reg = _windows_registry_proxy()
    if reg:
        return reg
    env = _env_proxies()
    return env


def describe_proxy() -> dict:
    try:
        cfg = Config()
    except Exception:
        cfg = None
    mode = cfg.get("update_proxy_mode", "system") if cfg else "system"
    custom = cfg.get("update_proxy_url", DEFAULT_PROXY_URL) if cfg else DEFAULT_PROXY_URL
    proxies = resolve_proxies(mode, custom, cfg)
    return {"mode": mode, "custom": custom, "proxies": proxies,
            "trust_store": bool(cfg.get("update_trust_store", True)) if cfg else True}


class _SSLContextAdapter(HTTPAdapter):
    def __init__(self, *args, ssl_context=None, **kwargs):
        self._ssl_context = ssl_context
        super().__init__(*args, **kwargs)

    def init_poolmanager(self, *args, **kwargs):
        if self._ssl_context is not None:
            kwargs["ssl_context"] = self._ssl_context
        return super().init_poolmanager(*args, **kwargs)

    def proxy_manager_for(self, *args, **kwargs):
        if self._ssl_context is not None:
            kwargs["ssl_context"] = self._ssl_context
        return super().proxy_manager_for(*args, **kwargs)


def _make_session(proxies: dict, trust_store: bool = True) -> requests.Session:
    sess = requests.Session()
    sess.trust_env = False
    if proxies:
        sess.proxies.update(proxies)
    if trust_store:
        try:
            import truststore
            ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            sess.mount("https://", _SSLContextAdapter(ssl_context=ctx))
        except Exception:
            pass
    return sess


def _make_session_from_config():
    try:
        cfg = Config()
        mode = cfg.get("update_proxy_mode", "system")
        custom = cfg.get("update_proxy_url", DEFAULT_PROXY_URL)
        trust = bool(cfg.get("update_trust_store", True))
    except Exception:
        mode, custom, trust = "system", DEFAULT_PROXY_URL, True
    proxies = resolve_proxies(mode, custom)
    return _make_session(proxies, trust), proxies


def _friendly_error(exc: Exception) -> str:
    msg = str(exc)
    low = msg.lower()
    if isinstance(exc, requests.exceptions.SSLError) or "certificate" in low or "ssl" in low:
        return ("HTTPS 证书校验失败。若使用本地代理/加速器，请确认其证书已安装到 Windows 受信任根证书，"
                "或在设置→更新中改用“打开发布页”下载后“选择本地更新包”。")
    if (isinstance(exc, requests.exceptions.ProxyError) or "proxy" in low
            or "tunnel" in low or "502" in low or "407" in low):
        return (f"代理连接失败（{msg[:90]}）。请在设置→更新中选择“自定义代理”，"
                f"填写加速器显示的监听地址（如 {DEFAULT_PROXY_URL}），或改用浏览器下载后本地导入。")
    if isinstance(exc, requests.exceptions.Timeout) or "timed out" in low or "timeout" in low:
        return "连接 GitHub 超时。请检查代理/加速器是否可用，或在设置→更新中调整代理模式，或使用浏览器下载后本地导入。"
    if isinstance(exc, requests.exceptions.ConnectionError):
        return f"网络连接失败（{msg[:90]}）。请检查网络或代理设置，或使用浏览器下载后本地导入更新包。"
    return f"检查更新失败：{exc.__class__.__name__}: {msg[:120]}"


def _http_get(url: str, **kwargs):
    sess, _proxies = _make_session_from_config()
    try:
        return sess.get(url, **kwargs)
    finally:
        sess.close()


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
        resp = _http_get(url, timeout=(10, 20), headers={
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
        resp = _http_get(API_URL, timeout=(12, 25), headers={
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
    except Exception as exc:
        log.warning("检查更新失败: %r (proxy=%s)", exc, describe_proxy())
        info.error = _friendly_error(exc)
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
    sess, _proxies = _make_session_from_config()
    try:
        with sess:
            with sess.get(url, stream=True, timeout=(15, 60),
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
    except DownloadCancelled:
        try:
            if target.exists():
                target.unlink()
        except Exception:
            pass
        raise
    except Exception as exc:
        try:
            if target.exists():
                target.unlink()
        except Exception:
            pass
        if isinstance(exc, (requests.exceptions.SSLError, requests.exceptions.ProxyError,
                            requests.exceptions.ConnectionError, requests.exceptions.Timeout)):
            raise RuntimeError(_friendly_error(exc)) from exc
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


def validate_local_update(path: str | Path, current: str = APP_VERSION) -> tuple[str, Path]:
    """校验用户手动选择的 app.pyz：合法 zipapp、可读版本、版本高于当前，复制到临时目录。"""
    src = Path(path)
    if not src.exists() or not src.is_file():
        raise ValueError("所选文件不存在")
    size = src.stat().st_size
    if size < 100:
        raise ValueError("所选文件过小，不是有效的 app.pyz")
    if size > 60 * 1024 * 1024:
        raise ValueError("所选文件过大，不是有效的 app.pyz")
    if src.suffix.lower() not in (".pyz", ".zip", ".pyzw"):
        raise ValueError("请选择 .pyz 更新包")
    if not zipfile.is_zipfile(src):
        raise ValueError("不是有效的 app.pyz 程序包（zip 校验失败）")
    try:
        with zipfile.ZipFile(src) as zf:
            names = set(zf.namelist())
            for required in ("__main__.py", "main.py", "version.py"):
                if required not in names:
                    raise ValueError(f"更新包缺少必要文件：{required}")
            bad = zf.testzip()
            if bad:
                raise ValueError(f"更新包已损坏：{bad}")
            text = zf.read("version.py").decode("utf-8", "ignore")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"读取更新包失败：{exc}")
    match = re.search(r'APP_VERSION\s*=\s*["\']([^"\']+)["\']', text)
    if not match:
        raise ValueError("无法从更新包读取版本号")
    version = match.group(1).strip()
    if compare_versions(version, current) <= 0:
        raise ValueError(f"所选版本 v{version} 不高于当前版本 v{current}，无需更新")
    target = Path(tempfile.gettempdir()) / f"4sAutoMonitorPC-local-{version}.pyz"
    shutil.copy2(src, target)
    return version, target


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
