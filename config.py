"""配置、会话与本地状态存储（Windows DPAPI 保护密码）。"""
from __future__ import annotations

import base64
import ctypes
import json
import os
import threading
from ctypes import wintypes
from pathlib import Path

APP_NAME = "4sAutoNotice"
APP_DIR = Path(os.environ.get("APPDATA") or Path.home()) / APP_NAME
CONFIG_PATH = APP_DIR / "config.json"
SESSION_PATH = APP_DIR / "session.json"
STATE_PATH = APP_DIR / "state.json"
CACHE_PATH = APP_DIR / "detail_cache.json"
LOG_DIR = APP_DIR / "logs"


# ---------------------------------------------------------------- DPAPI
class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char))]


def _make_blob(data: bytes):
    buf = ctypes.create_string_buffer(data, len(data))
    blob = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    return blob, buf


def dpapi_protect(text: str) -> str:
    if not text:
        return ""
    try:
        raw = text.encode("utf-8")
        blob_in, _buf = _make_blob(raw)
        blob_out = _DATA_BLOB()
        ok = ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(blob_in), None, None, None, None, 0,
            ctypes.byref(blob_out))
        if ok:
            encrypted = ctypes.string_at(blob_out.pbData, blob_out.cbData)
            ctypes.windll.kernel32.LocalFree(blob_out.pbData)
            return "dpapi:" + base64.b64encode(encrypted).decode("ascii")
    except Exception:
        pass
    # 兜底：至少不是明文
    return "b64:" + base64.b64encode(text.encode("utf-8")).decode("ascii")


def dpapi_unprotect(value: str) -> str:
    if not value:
        return ""
    try:
        if value.startswith("dpapi:"):
            raw = base64.b64decode(value[6:])
            blob_in, _buf = _make_blob(raw)
            blob_out = _DATA_BLOB()
            ok = ctypes.windll.crypt32.CryptUnprotectData(
                ctypes.byref(blob_in), None, None, None, None, 0,
                ctypes.byref(blob_out))
            if ok:
                plain = ctypes.string_at(blob_out.pbData, blob_out.cbData)
                ctypes.windll.kernel32.LocalFree(blob_out.pbData)
                return plain.decode("utf-8", "ignore")
        if value.startswith("b64:"):
            return base64.b64decode(value[4:]).decode("utf-8", "ignore")
    except Exception:
        pass
    return ""


def _read_json(path: Path, default):
    try:
        if path.exists():
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
    except Exception:
        pass
    return default


def _write_json(path: Path, obj):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        pass


DEFAULT_CONFIG = {
    "school": "成都东软学院",
    "username": "",
    "password": "",
    "interval_min": 5,
    "scan_start_hour": 0,
    "scan_end_hour": 24,
    "monitor_enabled": True,
    "sort_primary": 0,
    "sort_secondary": 2,
    "enrich_details": True,
    "toast_enabled": True,
    "toast_suppress_fullscreen": True,
    "notify_status_change": True,
    "email_enabled": True,
    "smtp_host": "smtp.qq.com",
    "smtp_port": 465,
    "smtp_user": "227677545@qq.com",
    "smtp_code": "",
    "email_to": "227677545@qq.com",
    "start_with_windows": False,
    "minimize_to_tray": True,
    "theme": "classic",
    "anim_enabled": True,
    "anim_type": "slide",
    "anim_duration": 180,
    "background_mode": "cover",
    "background_image": "",
    "background_blur": 0,
    "background_overlay": 35,
    "background_scope": "main",
    "background_color": "#F5F7FA",
    "background_gradient_start": "#245FE6",
    "background_gradient_end": "#7B61FF",
    "background_tone": 0.0,
    "background_auto_text": False,
    "update_proxy_mode": "system",
    "update_proxy_url": "http://127.0.0.1:26561",
    "update_trust_store": True,
}

DEFAULT_SESSION = {
    "access": "", "refresh": "", "tenant_id": "", "tenant_name": "",
    "username": "", "logged_in": False, "expired": False,
}

DEFAULT_STATE = {
    "known_ids": [],
    "known_statuses": {},
    "last_scan": 0,
    "fail_count": 0,
    "pending_emails": [],
}


class Config:
    def __init__(self):
        self._lock = threading.RLock()
        self.data = dict(DEFAULT_CONFIG)
        loaded = _read_json(CONFIG_PATH, {})
        if isinstance(loaded, dict):
            self.data.update(loaded)
        self.session = dict(DEFAULT_SESSION)
        loaded = _read_json(SESSION_PATH, {})
        if isinstance(loaded, dict):
            self.session.update(loaded)
        self.state = dict(DEFAULT_STATE)
        loaded = _read_json(STATE_PATH, {})
        if isinstance(loaded, dict):
            self.state.update(loaded)
        self.detail_cache = _read_json(CACHE_PATH, {})
        if not isinstance(self.detail_cache, dict):
            self.detail_cache = {}
        self._migrate()

    def _migrate(self):
        # 旧版本字段兼容
        if not isinstance(self.state.get("known_ids"), list):
            self.state["known_ids"] = []
        if not isinstance(self.state.get("known_statuses"), dict):
            self.state["known_statuses"] = {}
        if not isinstance(self.state.get("pending_emails"), list):
            self.state["pending_emails"] = []
        try:
            self.data["interval_min"] = max(1, min(1440, int(self.data.get("interval_min", 5))))
        except Exception:
            self.data["interval_min"] = 5

    # ------------------------------------------------------------ config
    def get(self, key, default=None):
        with self._lock:
            return self.data.get(key, DEFAULT_CONFIG.get(key, default))

    def set(self, key, value, save=True):
        with self._lock:
            self.data[key] = value
            if save:
                _write_json(CONFIG_PATH, self.data)

    def update(self, values: dict, save=True):
        with self._lock:
            self.data.update(values)
            if save:
                _write_json(CONFIG_PATH, self.data)

    def save(self):
        with self._lock:
            _write_json(CONFIG_PATH, self.data)

    @property
    def password(self) -> str:
        return dpapi_unprotect(self.data.get("password", ""))

    @password.setter
    def password(self, value: str):
        self.set("password", dpapi_protect(value))

    @property
    def smtp_code(self) -> str:
        return dpapi_unprotect(self.data.get("smtp_code", ""))

    @smtp_code.setter
    def smtp_code(self, value: str):
        self.set("smtp_code", dpapi_protect(value))

    def set_smtp_code_memory(self, value: str):
        """仅更新内存（用于“测试邮件”不落盘）。"""
        with self._lock:
            self.data["smtp_code"] = dpapi_protect(value)

    # ------------------------------------------------------------ session
    def save_session(self, access, refresh, tenant_id, tenant_name, username):
        with self._lock:
            self.session.update({
                "access": access or "", "refresh": refresh or "",
                "tenant_id": tenant_id or "", "tenant_name": tenant_name or "",
                "username": username or "", "logged_in": bool(access),
                "expired": False,
            })
            _write_json(SESSION_PATH, self.session)

    def update_tokens(self, access, refresh=None):
        with self._lock:
            self.session["access"] = access or ""
            if refresh is not None:
                self.session["refresh"] = refresh or ""
            self.session["logged_in"] = bool(access)
            self.session["expired"] = False
            _write_json(SESSION_PATH, self.session)

    def clear_session(self, expired=False):
        with self._lock:
            self.session = dict(DEFAULT_SESSION)
            self.session["expired"] = expired
            _write_json(SESSION_PATH, self.session)

    def mark_expired(self):
        with self._lock:
            self.session["expired"] = True
            self.session["logged_in"] = False
            _write_json(SESSION_PATH, self.session)

    @property
    def access_token(self):
        with self._lock:
            return self.session.get("access", "")

    @property
    def refresh_token(self):
        with self._lock:
            return self.session.get("refresh", "")

    @property
    def tenant_id(self):
        with self._lock:
            return self.session.get("tenant_id", "")

    @property
    def logged_in(self):
        with self._lock:
            return bool(self.session.get("logged_in")) and bool(self.session.get("access"))

    @property
    def session_expired(self):
        with self._lock:
            return bool(self.session.get("expired"))

    # -------------------------------------------------------------- state
    def known_ids(self):
        with self._lock:
            return set(str(x) for x in self.state.get("known_ids", []))

    def known_statuses(self):
        with self._lock:
            return dict(self.state.get("known_statuses", {}))

    def save_scan_state(self, known_ids, known_statuses, last_scan, fail_count=None):
        with self._lock:
            self.state["known_ids"] = list(known_ids)
            self.state["known_statuses"] = dict(known_statuses)
            self.state["last_scan"] = int(last_scan)
            if fail_count is not None:
                self.state["fail_count"] = int(fail_count)
            _write_json(STATE_PATH, self.state)

    def bump_fail(self):
        with self._lock:
            self.state["fail_count"] = int(self.state.get("fail_count", 0)) + 1
            _write_json(STATE_PATH, self.state)
            return self.state["fail_count"]

    def reset_fail(self):
        with self._lock:
            self.state["fail_count"] = 0
            _write_json(STATE_PATH, self.state)

    # ------------------------------------------------------------ emails
    def pending_emails(self):
        with self._lock:
            return list(self.state.get("pending_emails", []))

    def add_pending_email(self, item: dict):
        with self._lock:
            queue = list(self.state.get("pending_emails", []))
            queue.append(item)
            self.state["pending_emails"] = queue[-20:]
            _write_json(STATE_PATH, self.state)

    def set_pending_emails(self, items: list):
        with self._lock:
            self.state["pending_emails"] = list(items)[-20:]
            _write_json(STATE_PATH, self.state)

    # ------------------------------------------------------------ cache
    def get_detail(self, info_id: str):
        with self._lock:
            return self.detail_cache.get(str(info_id))

    def put_detail(self, info_id: str, value: dict, ts: int):
        with self._lock:
            self.detail_cache[str(info_id)] = dict(value, t=ts)
            if len(self.detail_cache) > 300:
                ordered = sorted(self.detail_cache.items(),
                                 key=lambda kv: kv[1].get("t", 0), reverse=True)
                self.detail_cache = dict(ordered[:300])
            _write_json(CACHE_PATH, self.detail_cache)
