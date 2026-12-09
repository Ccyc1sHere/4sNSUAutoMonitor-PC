"""Windows 通知（右下角弹窗）、全屏检测与邮件发送。"""
from __future__ import annotations

import ctypes
import html
import logging
import smtplib
import subprocess
import threading
from ctypes import wintypes
from datetime import datetime
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from pathlib import Path

from config import Config, LOG_DIR

log = logging.getLogger("4sAutoNotice")

ICON_PATH = Path(__file__).resolve().parent / "assets" / "icon.ico"
POWERSHELL_AUMID = ("{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}"
                    "\\WindowsPowerShell\\v1.0\\powershell.exe")


def setup_logging():
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("4sAutoNotice")
    if root.handlers:
        return
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    try:
        from logging.handlers import RotatingFileHandler
        fh = RotatingFileHandler(LOG_DIR / "app.log", maxBytes=1024 * 1024,
                                 backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except Exception:
        pass
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root.addHandler(sh)


# ------------------------------------------------------------ fullscreen
def is_fullscreen() -> bool:
    """Win11: 有全屏应用/演示模式时返回 True。"""
    try:
        state = ctypes.c_int(0)
        hr = ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
        if hr == 0:
            # 2=busy/fullscreen, 3=D3D fullscreen, 4=presentation, 6=quiet time
            return state.value in (2, 3, 4, 6)
    except Exception:
        pass
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return False
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return False
        mon = user32.MonitorFromWindow(hwnd, 2)
        if not mon:
            return False
        info = ctypes.create_string_buffer(64)
        if not user32.GetMonitorInfoW(mon, ctypes.byref(info)):
            return False
        width = rect.right - rect.left
        height = rect.bottom - rect.top
        return width >= 0.98 * user32.GetSystemMetrics(0) and \
            height >= 0.98 * user32.GetSystemMetrics(1)
    except Exception:
        return False


# ------------------------------------------------------------ toast
def show_toast(title: str, body: str) -> bool:
    """Win11 右下角系统弹窗；失败时回退 PowerShell WinRT。"""
    try:
        from win11toast import toast
        kwargs = {"app_id": "4sAutoMonitorPC"}
        if ICON_PATH.exists():
            kwargs["icon"] = str(ICON_PATH)
        toast(title, body, **kwargs)
        return True
    except Exception as exc:
        log.warning("win11toast 调用失败，尝试 PowerShell：%s", exc)
    try:
        safe_title = html.escape(title)
        safe_body = html.escape(body)
        script = f"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType = WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml('<toast><visual><binding template="ToastGeneric"><text>{safe_title}</text><text>{safe_body}</text></binding></visual></toast>')
$toast = New-Object Windows.UI.Notifications.ToastNotification $xml
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{POWERSHELL_AUMID}').Show($toast)
"""
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                       timeout=12, creationflags=0x08000000,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception as exc:
        log.warning("PowerShell 弹窗也失败：%s", exc)
        return False


# ------------------------------------------------------------ email
def _smtp_send(cfg: Config, subject: str, text: str, html_body: str):
    host = str(cfg.get("smtp_host") or "smtp.qq.com").strip()
    try:
        port = int(cfg.get("smtp_port") or 465)
    except Exception:
        port = 465
    user = str(cfg.get("smtp_user") or "").strip()
    code = (cfg.smtp_code or "").strip()
    to_addr = str(cfg.get("email_to") or "227677545@qq.com").strip()
    if not user or not code:
        return False, "未配置发件邮箱或 SMTP 授权码"
    if not to_addr:
        return False, "收件邮箱为空"

    msg = MIMEMultipart("alternative")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = formataddr((str(Header("4s活动监控", "utf-8")), user))
    msg["To"] = to_addr
    msg.attach(MIMEText(text, "plain", "utf-8"))
    if html_body:
        msg.attach(MIMEText(html_body, "html", "utf-8"))

    last_error = ""
    for attempt in range(2):
        try:
            if port == 587:
                server = smtplib.SMTP(host, port, timeout=20)
                server.ehlo()
                server.starttls()
            else:
                server = smtplib.SMTP_SSL(host, port, timeout=20)
            server.login(user, code)
            server.sendmail(user, [to_addr], msg.as_string())
            server.quit()
            return True, "邮件发送成功"
        except Exception as exc:
            last_error = f"{exc.__class__.__name__}: {exc}"
            log.warning("邮件发送失败（第 %d 次）：%s", attempt + 1, last_error)
    return False, last_error or "邮件发送失败"


def send_email_async(cfg: Config, subject: str, text: str,
                     html_body: str = "", callback=None):
    def run():
        ok, message = _smtp_send(cfg, subject, text, html_body)
        if callback:
            try:
                callback(ok, message)
            except Exception:
                pass
    threading.Thread(target=run, daemon=True, name="EmailSend").start()


def build_new_email(items: list):
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    subject = f"【新活动】{len(items)} 个新活动 - {now}"
    lines = [f"发现 {len(items)} 个新活动（{now}）", ""]
    rows = []
    for i, item in enumerate(items, 1):
        lines.append(f"{i}. {item.get('name', '')}")
        if item.get("signup_text"):
            lines.append(f"   报名时间：{item['signup_text']}")
        if item.get("activity_text"):
            lines.append(f"   活动时间：{item['activity_text']}")
        if item.get("sign_text"):
            lines.append(f"   签到时间：{item['sign_text']}")
        meta = []
        if item.get("credits"):
            meta.append(f"学分：{item['credits']}")
        if item.get("place"):
            meta.append(f"地点：{item['place']}")
        if meta:
            lines.append("   " + " | ".join(meta))
        if item.get("limit_text"):
            lines.append(f"   {item['limit_text']}")
        lines.append("")
        rows.append(
            "<tr>"
            f"<td style='padding:8px;border-bottom:1px solid #eee'>{i}</td>"
            f"<td style='padding:8px;border-bottom:1px solid #eee'><b>{html.escape(item.get('name',''))}</b>"
            f"<br><span style='color:#666;font-size:12px'>报名：{html.escape(item.get('signup_text',''))}"
            f"<br>活动：{html.escape(item.get('activity_text',''))}"
            f"<br>地点：{html.escape(item.get('place',''))}　学分：{html.escape(item.get('credits',''))}"
            f"<br>{html.escape(item.get('limit_text',''))}</span></td>"
            "</tr>"
        )
    html_body = (
        "<div style='font-family:Microsoft YaHei,Arial;max-width:720px'>"
        f"<h2 style='color:#245FE6'>发现 {len(items)} 个新活动</h2>"
        f"<p style='color:#666'>{now}</p>"
        "<table style='border-collapse:collapse;width:100%'>"
        "<tr style='background:#F5F7FA'><th style='padding:8px;text-align:left'>#</th>"
        "<th style='padding:8px;text-align:left'>活动</th></tr>"
        + "".join(rows) + "</table></div>"
    )
    return subject, "\n".join(lines), html_body


def build_status_email(changes: list):
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    subject = f"【报名状态变更】{len(changes)} 条 - {now}"
    lines = [f"报名状态变更（{now}）", ""]
    for item, old, new in changes:
        lines.append(f"{item.get('name','')}：{old} → {new}")
    return subject, "\n".join(lines), ""
