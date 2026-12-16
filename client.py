"""平台 API 客户端：登录、验证码、活动列表、详情、报名。"""
from __future__ import annotations

import base64
import json
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional
from urllib.parse import quote

import requests

import crypto
from config import Config

BASE = "https://study.nsu.edu.cn"
API = BASE + "/web-api"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/142.0 Safari/537.36")
CAPTCHA_TYPE = "blockPuzzle"


@dataclass
class Resp:
    status: int = 0
    json: Any = None
    text: str = ""
    error: str = ""

    @property
    def ok(self):
        return self.error == "" and 200 <= self.status < 300 and self.json is not None


@dataclass
class FetchResult:
    items: list = field(default_factory=list)
    total: int = 0
    error: str = ""
    expired: bool = False


@dataclass
class ActionResult:
    success: bool = False
    message: str = ""
    expired: bool = False


class PlatformClient:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._lock = threading.RLock()
        self._http = requests.Session()
        self._http.headers.update({
            "Accept": "application/json, text/plain, */*",
            "User-Agent": UA,
            "Referer": BASE + "/qualityActive/activeSquareIndex",
        })

    # ------------------------------------------------------------ base
    def _raw(self, method: str, url: str, token: str = "", tenant: str = "",
             body: Optional[dict] = None) -> Resp:
        with self._lock:
            headers = {}
            if token:
                headers["authorization"] = "Bearer " + token
            if tenant:
                headers["tenant-id"] = tenant
            try:
                if method == "GET":
                    r = self._http.get(url, headers=headers, timeout=(10, 20))
                else:
                    r = self._http.post(url, headers=headers, json=body, timeout=(10, 20))
                text = r.text or ""
                try:
                    data = r.json()
                except Exception:
                    data = None
                return Resp(r.status_code, data, text[:2000], "")
            except Exception as exc:
                return Resp(0, None, "", f"网络请求失败：{exc.__class__.__name__}")

    def _request(self, method: str, url: str, body: Optional[dict] = None,
                 auth: bool = True, allow_refresh: bool = True) -> Resp:
        token = self.cfg.access_token if auth else ""
        tenant = self.cfg.tenant_id if auth else self.cfg.tenant_id
        resp = self._raw(method, url, token, tenant, body)
        if auth and resp.status == 401 and allow_refresh and self.cfg.refresh_token:
            if self.refresh_token():
                resp = self._raw(method, url, self.cfg.access_token,
                                 self.cfg.tenant_id, body)
        if auth and resp.status == 401:
            self.cfg.mark_expired()
        return resp

    # ------------------------------------------------------------ auth
    def resolve_tenant(self, name: str) -> str:
        if not name:
            return ""
        resp = self._raw("GET", API + "/system/tenant/get-id-by-name?name=" + quote(name))
        if not resp.ok:
            return ""
        data = resp.json.get("data") if isinstance(resp.json, dict) else None
        if isinstance(data, (str, int)):
            return str(data)
        if isinstance(data, dict):
            return str(data.get("id") or data.get("tenantId") or "")
        return ""

    def fetch_captcha(self, tenant_id: str) -> dict:
        body = {"captchaType": CAPTCHA_TYPE}
        resp = self._raw("POST", API + "/system/captcha/get?e=1",
                         tenant=tenant_id, body=body)
        if not resp.ok:
            return {"error": resp.error or "验证码请求失败"}
        js = resp.json
        if str(js.get("repCode", "")) != "0000":
            return {"error": js.get("repMsg") or "验证码获取失败"}
        data = js.get("repData") or {}
        token = data.get("token") or ""
        secret = crypto.decrypt_secret_key(data.get("secretKey") or "")
        if not secret:
            secret = data.get("secretKey") or ""
        bg = self._decode_image(data.get("originalImageBase64") or "")
        jigsaw = self._decode_image(data.get("jigsawImageBase64") or "")
        if not bg or not jigsaw:
            return {"error": "验证码图片解析失败"}
        if not token:
            return {"error": "验证码 token 为空"}
        return {"token": token, "secret": secret, "background": bg,
                "jigsaw": jigsaw, "tenant": tenant_id, "error": ""}

    def verify_captcha(self, challenge: dict, x: float) -> dict:
        token = challenge.get("token", "")
        secret = challenge.get("secret", "")
        tenant = challenge.get("tenant", "")
        if not token or not secret:
            return {"success": False, "message": "验证码已失效，请刷新"}
        point = json.dumps({"x": int(round(x)), "y": 5}, separators=(",", ":"))
        encrypted = crypto.aes_ecb_pkcs7_encrypt(point, secret)
        if not encrypted:
            return {"success": False, "message": "验证码参数生成失败"}
        body = {"captchaType": CAPTCHA_TYPE, "pointJson": encrypted, "token": token}
        resp = self._raw("POST", API + "/system/captcha/check", tenant=tenant, body=body)
        if not resp.ok:
            return {"success": False, "message": resp.error or "验证码校验失败"}
        if str(resp.json.get("repCode", "")) != "0000":
            return {"success": False, "message": resp.json.get("repMsg") or "验证码不正确"}
        verification = crypto.aes_ecb_pkcs7_encrypt(token + "---" + point, secret)
        if not verification:
            return {"success": False, "message": "登录凭证生成失败"}
        return {"success": True, "verification": verification}

    def login(self, school: str, username: str, password: str,
              captcha_verification: str, tenant_id: str) -> ActionResult:
        encrypted = crypto.encrypt_password(password)
        if not encrypted:
            return ActionResult(False, "密码加密失败")
        body = {
            "tenantName": school or "",
            "username": username or "",
            "password": encrypted,
            "captchaVerification": captcha_verification or "",
            "isPasswordEncrypt": True,
            "rememberMe": True,
        }
        resp = self._raw("POST", API + "/system/auth/login",
                         tenant=tenant_id, body=body)
        if not resp.ok:
            return ActionResult(False, resp.error or "登录请求失败")
        js = resp.json
        code = self._int(js.get("code"), -1)
        if code == 401 or code == 302 or code == -1:
            return ActionResult(False, js.get("msg") or "登录已失效", True)
        if code not in (0, 200):
            return ActionResult(False, js.get("msg") or "登录失败")
        data = js.get("data") or {}
        access = data.get("accessToken") or ""
        refresh = data.get("refreshToken") or ""
        if not access:
            return ActionResult(False, "登录未返回 Token")
        self.cfg.save_session(access, refresh, tenant_id, school, username)
        return ActionResult(True, "登录成功")

    def refresh_token(self) -> bool:
        refresh = self.cfg.refresh_token
        tenant = self.cfg.tenant_id
        if not refresh or not tenant:
            return False
        resp = self._raw("POST",
                         API + "/system/auth/refresh-token?refreshToken=" + quote(refresh),
                         tenant=tenant)
        if not resp.ok:
            return False
        js = resp.json
        if self._int(js.get("code"), -1) not in (0, 200):
            return False
        data = js.get("data") or {}
        access = data.get("accessToken") or ""
        if not access:
            return False
        self.cfg.update_tokens(access, data.get("refreshToken") or refresh)
        return True

    def check_session(self) -> dict:
        """轻量会话检查：只拉 1 条活动，用于 15 秒内发现被其他端顶下线。"""
        if not self.cfg.access_token:
            return {"ok": False, "expired": False}
        url = (API + "/activities/info/activitySquare"
               "?current=1&size=1&total=0&status=&activityName=")
        resp = self._request("GET", url)
        if self.cfg.session_expired or resp.status == 401:
            return {"ok": False, "expired": True}
        if not resp.ok:
            return {"ok": False, "expired": False, "error": resp.error}
        code = self._int(resp.json.get("code"), -1)
        if code in (401, 302):
            self.cfg.mark_expired()
            return {"ok": False, "expired": True}
        if code in (0, 200):
            return {"ok": True, "expired": False}
        return {"ok": False, "expired": False}

    # ------------------------------------------------------------ activities
    def fetch_activities(self) -> FetchResult:
        url = (API + "/activities/info/activitySquare"
               "?current=1&size=9999999&total=0&status=&activityName=")
        resp = self._request("GET", url)
        if not resp.ok:
            return FetchResult(error=resp.error or "活动列表请求失败",
                               expired=self.cfg.session_expired)
        js = resp.json
        code = self._int(js.get("code"), -1)
        if code == 401 or code == 302:
            self.cfg.mark_expired()
            return FetchResult(error=js.get("msg") or "登录已失效", expired=True)
        if code not in (0, 200):
            return FetchResult(error=js.get("msg") or "活动列表返回异常")
        data = js.get("data")
        arr, total = [], 0
        if isinstance(data, list):
            arr, total = data, len(data)
        elif isinstance(data, dict):
            for key in ("records", "list", "rows"):
                if isinstance(data.get(key), list):
                    arr = data[key]
                    break
            total = self._int(data.get("total"), len(arr))
        items = [self.parse_activity(x) for x in arr if isinstance(x, dict)]
        return FetchResult(items=items, total=total or len(items))

    def fetch_detail(self, info_id: str) -> dict:
        if not info_id:
            return {}
        resp = self._request("GET", API + "/activities/info/basicInfo?infoId=" + quote(str(info_id)))
        if not resp.ok:
            return {}
        js = resp.json
        if self._int(js.get("code"), -1) not in (0, 200):
            return {}
        data = js.get("data") or {}
        if not isinstance(data, dict):
            return {}
        return self.parse_detail(data)

    def register(self, info_id: str) -> ActionResult:
        resp = self._request("GET", API + "/activities/student/register/add?infoId=" + quote(str(info_id)))
        return self._action(resp, "报名成功", "报名失败")

    def cancel_register(self, register_id: str) -> ActionResult:
        resp = self._request("GET", API + "/activities/student/register/cancel?registerId="
                             + quote(str(register_id)))
        return self._action(resp, "取消成功", "取消失败")

    def _action(self, resp: Resp, ok_text: str, fail_text: str) -> ActionResult:
        if not resp.ok:
            return ActionResult(False, resp.error or fail_text, self.cfg.session_expired)
        code = self._int(resp.json.get("code"), -1)
        if code == 401 or code == 302:
            self.cfg.mark_expired()
            return ActionResult(False, "登录已失效", True)
        if code in (0, 200):
            return ActionResult(True, resp.json.get("msg") or ok_text)
        return ActionResult(False, resp.json.get("msg") or fail_text)

    # ------------------------------------------------------------ parsing
    @staticmethod
    def _int(value, default=0):
        try:
            return int(value)
        except Exception:
            return default

    @staticmethod
    def _bool(value):
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value != 0
        return str(value).strip().lower() in ("true", "1", "yes", "y")

    @staticmethod
    def _first(obj: dict, *keys):
        for key in keys:
            if key in obj and obj[key] is not None:
                text = str(obj[key])
                if text and text != "null":
                    return text
        return ""

    @staticmethod
    def _time_ms(value) -> int:
        if value is None:
            return 0
        try:
            v = int(float(value))
            return v if v > 0 else 0
        except Exception:
            pass
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return int(dt.timestamp() * 1000)
        except Exception:
            return 0

    @staticmethod
    def _fmt(ms: int) -> str:
        if not ms:
            return ""
        try:
            return datetime.fromtimestamp(ms / 1000).strftime("%m-%d %H:%M")
        except Exception:
            return ""

    @classmethod
    def _range(cls, start, end) -> str:
        a, b = cls._fmt(cls._time_ms(start)), cls._fmt(cls._time_ms(end))
        if a and b:
            return f"{a} - {b}"
        return a or b

    @classmethod
    def parse_activity(cls, o: dict) -> dict:
        info_id = cls._first(o, "infoId", "id")
        name = cls._first(o, "activityName", "name", "activeName", "title")
        status = cls._first(o, "status", "statusName")
        joined = cls._first(o, "registerAndLimitPeople")
        limit_people = cls._first(o, "limitPeople")
        people_num = cls._int(o.get("peopleNum"), 0)
        full = "已满" in joined
        if not full and "/" in joined:
            try:
                a, b = joined.split("/", 1)
                full = int(a.strip()) >= int(b.strip())
            except Exception:
                full = False
        total = ""
        joined_count = ""
        if "/" in joined:
            try:
                joined_count, total = [x.strip() for x in joined.split("/", 1)]
            except Exception:
                pass
        if not total and limit_people not in ("", "0", "1"):
            total = limit_people
        limit_text = ""
        if total:
            limit_text = f"人数限额：{total}人"
            if joined_count:
                limit_text += f"（已报 {joined_count}）"
            if full:
                limit_text += "（已满）"
        elif joined:
            limit_text = f"人数限额：{joined}" + ("（已满）" if full else "")
        return {
            "id": info_id,
            "name": name,
            "status": status,
            "status_text": cls.status_text(status),
            "full": full,
            "register_flag": cls._bool(o.get("registerFlag")),
            "cancel_register_flag": cls._bool(o.get("cancelRegisterFlag")),
            "register_id": cls._first(o, "regisgerId", "registerId"),
            "limit_text": limit_text,
            "limit_people": limit_people,
            "people_num": people_num,
            "signup_text": cls._range(o.get("registerStartTime"), o.get("registerEndTime")),
            "activity_text": cls._range(o.get("activityStartTime"), o.get("activityEndTime")),
            "sign_text": cls._range(o.get("signInStartTime"), o.get("signInEndTime"))
                         or cls._range(o.get("signOutStartTime"), o.get("signOutEndTime")),
            "credits": cls._first(o, "credits", "credit", "activityCredit", "creditCap"),
            "place": cls._first(o, "activityPlace", "place", "activityAddress", "address"),
            "publish_time": cls._time_ms(o.get("publishTime") or o.get("createTime")
                                         or o.get("releaseTime") or o.get("publishDate")
                                         or o.get("createDate")),
            "activity_start": cls._time_ms(o.get("activityStartTime") or o.get("activityBeginTime")),
            "logo": cls._first(o, "picUrl", "logoPath", "logo"),
            "org": cls._first(o, "sponsorName", "deptName", "orgName"),
            "type": cls._first(o, "activityCategoryName", "activityTypeName", "typeName"),
            "admin": cls._first(o, "adminName", "managerName"),
            "raw": o,
        }

    @classmethod
    def parse_detail(cls, d: dict) -> dict:
        criteria = []
        for c in (d.get("criteriaList") or []):
            if isinstance(c, dict):
                criteria.append({
                    "name": cls._first(c, "activityRewardName", "rewardName"),
                    "credits": cls._first(c, "credits", "credit"),
                    "remark": cls._first(c, "remark"),
                })
        credits = "/".join([c["credits"] for c in criteria if c.get("credits")])
        if not credits:
            credits = cls._first(d, "creditCap", "credits", "activityCredit")
        files = []
        for f in (d.get("fileInfoTList") or []):
            if isinstance(f, dict):
                files.append(cls._first(f, "fileName", "name"))
        return {
            "name": cls._first(d, "activityName"),
            "activity_text": cls._range(d.get("activityStartTime"), d.get("activityEndTime")),
            "signup_text": cls._range(d.get("registerStartTime"), d.get("registerEndTime")),
            "sign_text": cls._range(d.get("signInStartTime"), d.get("signInEndTime")),
            "signout_text": cls._range(d.get("signOutStartTime"), d.get("signOutEndTime")),
            "place": cls._first(d, "activityPlace", "place"),
            "credits": credits,
            "activity_start": cls._time_ms(d.get("activityStartTime") or d.get("activityBeginTime")),
            "publish_time": cls._time_ms(d.get("publishTime") or d.get("createTime")
                                         or d.get("releaseTime") or d.get("publishDate")
                                         or d.get("createDate")),
            "org": cls._first(d, "sponsorName", "undertakeNames"),
            "admin": cls._first(d, "adminName"),
            "phone": cls._first(d, "adminPhone"),
            "limit_text": cls._limit_from_detail(d),
            "intro": cls._first(d, "activityIntroduction", "introduction"),
            "criteria": criteria,
            "files": [x for x in files if x],
            "raw": d,
        }

    @classmethod
    def _limit_from_detail(cls, d: dict) -> str:
        total = cls._first(d, "limitPeople")
        people = cls._int(d.get("peopleNum"), 0)
        if total in ("", "0", "1"):
            return ""
        text = f"人数限额：{total}人"
        if people:
            text += f"（已报 {people}）"
        if people >= cls._int(total, 0) > 0:
            text += "（已满）"
        return text

    @staticmethod
    def status_text(status: str) -> str:
        return {"4": "未报名", "0": "审核中", "1": "已报名",
                "2": "报名失败", "3": "取消报名"}.get(str(status), "活动")

    @staticmethod
    def _decode_image(value: str) -> bytes:
        if not value:
            return b""
        try:
            if "," in value:
                value = value.split(",", 1)[1]
            return base64.b64decode(value)
        except Exception:
            return b""
