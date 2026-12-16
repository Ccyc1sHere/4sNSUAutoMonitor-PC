"""后台扫描调度：稳定性优先，异常不退出，失败退避。"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime

import notify
from client import PlatformClient
from config import Config

log = logging.getLogger("4sAutoNotice")
DETAIL_TTL = 12 * 3600
ENRICH_MAX = 20


class Monitor:
    def __init__(self, cfg: Config, client: PlatformClient):
        self.cfg = cfg
        self.client = client
        self.on_scan = None          # callable(result)
        self.on_item_update = None   # callable(item)
        self.on_enrich_done = None   # callable()
        self.on_state = None         # callable(state dict)
        self.on_email = None         # callable(ok, message)

        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None
        self._enrich_lock = threading.Lock()
        self._email_lock = threading.Lock()
        self._last_result = None
        self._next_scan = 0
        self._status_text = "未启动"

    # ------------------------------------------------------------ control
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="ActivityScan")
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()
        t = self._thread
        if t and t.is_alive():
            t.join(timeout=5)
        self._thread = None

    def scan_now(self):
        if not self.cfg.logged_in or self.cfg.session_expired:
            self._wake.set()
            return
        if not self.cfg.get("monitor_enabled", True):
            self._next_scan = 0
            self._emit_state("监控已暂停")
            return
        self._next_scan = 0
        self._wake.set()
        self._emit_state("立即扫描")

    def wake(self):
        """唤醒循环重新评估状态（暂停/恢复/设置变更）。"""
        self._wake.set()

    def is_running(self):
        return bool(self._thread and self._thread.is_alive())

    @property
    def last_result(self):
        return self._last_result

    # ------------------------------------------------------------ loop
    def _loop(self):
        log.info("扫描线程启动")
        while not self._stop.is_set():
            try:
                if not self.cfg.logged_in:
                    self._next_scan = 0
                    self._emit_state("未登录")
                    self._wait(5)
                    continue
                if self.cfg.session_expired:
                    self._next_scan = 0
                    self._emit_state("登录已失效")
                    self._wait(10)
                    continue
                if not self.cfg.get("monitor_enabled", True):
                    self._next_scan = 0
                    self._emit_state("监控已暂停")
                    self._wait(5)
                    continue
                if not self._in_window():
                    self._next_scan = 0
                    self._emit_state("不在扫描时段")
                    self._wait(300)
                    continue

                self._next_scan = 0
                self._emit_state("正在扫描")
                started = time.time()
                result = self._scan()
                self._last_result = result
                self._notify(result)
                self._flush_pending_email()

                # 扫描期间可能被暂停/退出登录/被顶下线，必须立即停止倒计时
                if not self.cfg.logged_in or self.cfg.session_expired or result.get("expired"):
                    self._next_scan = 0
                    self._emit_state("登录已失效" if self.cfg.session_expired else "未登录")
                    self._wait(5)
                    continue
                if not self.cfg.get("monitor_enabled", True):
                    self._next_scan = 0
                    self._emit_state("监控已暂停")
                    self._wait(5)
                    continue

                interval = max(1, int(self.cfg.get("interval_min", 5))) * 60
                if result.get("error"):
                    fail = int(self.cfg.state.get("fail_count", 1))
                    delay = min(interval, max(60, 60 * (2 ** min(max(fail - 1, 0), 3))))
                else:
                    delay = max(20, interval - (time.time() - started))
                self._next_scan = time.time() + delay
                self._emit_state("等待下次扫描")
                self._wait(delay)
            except Exception as exc:
                log.exception("扫描循环异常，已忽略并继续：%s", exc)
                self._next_scan = 0
                self._emit_state("扫描异常，稍后重试")
                self._wait(60)
        log.info("扫描线程退出")

    def _wait(self, seconds: float):
        self._wake.wait(timeout=max(0.5, seconds))
        self._wake.clear()

    def _in_window(self) -> bool:
        try:
            start = int(self.cfg.get("scan_start_hour", 0))
            end = int(self.cfg.get("scan_end_hour", 24))
        except Exception:
            return True
        hour = datetime.now().hour
        if start == end:
            return True
        if start < end:
            return start <= hour < end
        return hour >= start or hour < end

    # ------------------------------------------------------------ scan
    def _scan(self) -> dict:
        result = {"items": [], "total": 0, "new": [], "changes": [],
                  "error": "", "expired": False, "first": False,
                  "time": int(time.time())}
        fetch = self.client.fetch_activities()
        if fetch.expired:
            self.cfg.mark_expired()
            result["expired"] = True
            result["error"] = fetch.error or "登录已失效"
            self._emit_state("登录已失效")
            return result
        if fetch.error:
            self.cfg.bump_fail()
            result["error"] = fetch.error
            return result

        items = fetch.items
        known = self.cfg.known_ids()
        old_status = self.cfg.known_statuses()
        first = len(known) == 0
        new_items = []
        changes = []
        status_new = dict(old_status)

        for item in items:
            iid = str(item.get("id") or "")
            if not iid:
                continue
            self._apply_cache(item)
            if iid not in known:
                known.add(iid)
                if not first:
                    new_items.append(item)
            else:
                old = old_status.get(iid)
                if old is not None and old != str(item.get("status", "")):
                    changes.append((item,
                                    PlatformClient.status_text(old),
                                    item.get("status_text", "")))
            status_new[iid] = str(item.get("status", ""))

        now = int(time.time())
        self.cfg.save_scan_state(sorted(known), status_new, now, fail_count=0)
        # 新活动先同步补全少量详情，保证邮件/弹窗里能带上活动时间、地点、学分
        if new_items and self.cfg.get("enrich_details", True):
            try:
                self._enrich_sync(new_items, 5)
            except Exception as exc:
                log.warning("新活动详情补全失败：%s", exc)
            if self.cfg.session_expired:
                result["expired"] = True
                result["error"] = "登录已失效"
                return result
        result.update(items=items, total=fetch.total, new=new_items,
                      changes=changes, first=first)
        log.info("扫描完成：%d 条，新活动 %d 条，状态变化 %d 条",
                 len(items), len(new_items), len(changes))
        self._enrich_async(items)
        return result

    def _enrich_sync(self, items: list, limit: int):
        count = 0
        for item in items:
            if count >= limit or self._stop.is_set() or self.cfg.session_expired:
                break
            if item.get("activity_text") and item.get("place") \
                    and item.get("credits") and item.get("publish_time") \
                    and item.get("activity_start"):
                continue
            cached = self.cfg.get_detail(item.get("id"))
            if cached and time.time() - int(cached.get("t", 0)) <= DETAIL_TTL:
                self._merge_detail(item, cached)
                continue
            detail = self.client.fetch_detail(item.get("id"))
            if not detail:
                continue
            self._merge_detail(item, detail)
            self.cfg.put_detail(item.get("id"), {
                "activity_text": item.get("activity_text", ""),
                "sign_text": item.get("sign_text", ""),
                "place": item.get("place", ""),
                "credits": item.get("credits", ""),
                "activity_start": item.get("activity_start", 0),
                "publish_time": item.get("publish_time", 0),
            }, int(time.time()))
            count += 1
            time.sleep(0.15)

    @staticmethod
    def _merge_detail(item: dict, source: dict):
        for key in ("activity_text", "sign_text", "place", "credits"):
            if not item.get(key) and source.get(key):
                item[key] = source[key]
        if not item.get("activity_start") and source.get("activity_start"):
            item["activity_start"] = source["activity_start"]
        if not item.get("publish_time") and source.get("publish_time"):
            item["publish_time"] = source["publish_time"]

    # ------------------------------------------------------------ cache
    def _apply_cache(self, item: dict):
        cached = self.cfg.get_detail(item.get("id"))
        if not cached:
            return
        try:
            if time.time() - int(cached.get("t", 0)) > DETAIL_TTL:
                return
        except Exception:
            return
        for src, dst in (("activity_text", "activity_text"),
                         ("sign_text", "sign_text"),
                         ("place", "place"),
                         ("credits", "credits")):
            if not item.get(dst) and cached.get(src):
                item[dst] = cached[src]
        if not item.get("activity_start") and cached.get("activity_start"):
            item["activity_start"] = cached["activity_start"]
        if not item.get("publish_time") and cached.get("publish_time"):
            item["publish_time"] = cached["publish_time"]

    def _enrich_async(self, items: list):
        if not self.cfg.get("enrich_details", True):
            return
        if not self._enrich_lock.acquire(blocking=False):
            return

        def run():
            try:
                count = 0
                for item in items:
                    if self._stop.is_set() or count >= ENRICH_MAX:
                        break
                    if self.cfg.session_expired:
                        break
                    if item.get("activity_text") and item.get("place") \
                            and item.get("credits") and item.get("publish_time") \
                            and item.get("activity_start"):
                        continue
                    cached = self.cfg.get_detail(item.get("id"))
                    if cached and time.time() - int(cached.get("t", 0)) <= DETAIL_TTL:
                        self._merge_detail(item, cached)
                        if self.on_item_update:
                            self.on_item_update(item)
                        continue
                    detail = self.client.fetch_detail(item.get("id"))
                    if not detail:
                        continue
                    self._merge_detail(item, detail)
                    self.cfg.put_detail(item.get("id"), {
                        "activity_text": item.get("activity_text", ""),
                        "sign_text": item.get("sign_text", ""),
                        "place": item.get("place", ""),
                        "credits": item.get("credits", ""),
                        "activity_start": item.get("activity_start", 0),
                        "publish_time": item.get("publish_time", 0),
                    }, int(time.time()))
                    count += 1
                    if self.on_item_update:
                        self.on_item_update(item)
                    time.sleep(0.15)
            except Exception as exc:
                log.warning("详情补全异常：%s", exc)
            finally:
                self._enrich_lock.release()
                if self.on_enrich_done:
                    try:
                        self.on_enrich_done()
                    except Exception:
                        pass

        threading.Thread(target=run, daemon=True, name="DetailEnrich").start()

    # ------------------------------------------------------------ notify
    def _email_configured(self) -> bool:
        return bool(self.cfg.smtp_code and
                    str(self.cfg.get("smtp_user") or "").strip() and
                    str(self.cfg.get("email_to") or "").strip())

    def _notify(self, result: dict):
        if self.on_scan:
            try:
                self.on_scan(result)
            except Exception:
                pass
        if result.get("first") or result.get("error"):
            return
        new_items = result.get("new") or []
        if new_items:
            if self.cfg.get("toast_enabled", True):
                if not (self.cfg.get("toast_suppress_fullscreen", True) and notify.is_fullscreen()):
                    names = "、".join([x.get("name", "") for x in new_items[:3]])
                    body = names + (" 等" if len(new_items) > 3 else "")
                    threading.Thread(target=notify.show_toast,
                                     args=(f"发现 {len(new_items)} 个新活动", body),
                                     daemon=True).start()
            if self.cfg.get("email_enabled", True):
                if self._email_configured():
                    subject, text, html_body = notify.build_new_email(new_items)
                    self._send_email(subject, text, html_body)
                else:
                    if self.on_email:
                        try:
                            self.on_email(False, "未配置 SMTP 授权码，邮件未发送")
                        except Exception:
                            pass
        changes = result.get("changes") or []
        if changes and self.cfg.get("notify_status_change", True):
            if not (self.cfg.get("toast_suppress_fullscreen", True) and notify.is_fullscreen()):
                item, old, new = changes[0]
                body = f"{item.get('name','')}：{old} → {new}"
                if len(changes) > 1:
                    body += f" 等 {len(changes)} 条"
                threading.Thread(target=notify.show_toast,
                                 args=("报名状态变更", body), daemon=True).start()

    def _send_email(self, subject: str, text: str, html_body: str = ""):
        def send():
            with self._email_lock:
                ok, message = notify._smtp_send(self.cfg, subject, text, html_body)
            if ok:
                log.info("邮件发送成功：%s", subject)
            else:
                log.warning("邮件发送失败：%s", message)
                self.cfg.add_pending_email({"subject": subject, "text": text,
                                            "html": html_body, "ts": int(time.time())})
            if self.on_email:
                try:
                    self.on_email(ok, message)
                except Exception:
                    pass
        threading.Thread(target=send, daemon=True, name="EmailSend").start()

    def _flush_pending_email(self):
        if not self.cfg.get("email_enabled", True):
            return
        if not self._email_configured():
            return
        pending = self.cfg.pending_emails()
        if not pending:
            return

        def run():
            with self._email_lock:
                pending = self.cfg.pending_emails()
                for item in pending:
                    ok, message = notify._smtp_send(
                        self.cfg, item.get("subject", "新活动"),
                        item.get("text", ""), item.get("html", ""))
                    if ok:
                        current = self.cfg.pending_emails()
                        try:
                            current.remove(item)
                        except ValueError:
                            pass
                        self.cfg.set_pending_emails(current)
                    else:
                        if self.on_email:
                            try:
                                self.on_email(False, message)
                            except Exception:
                                pass
                        break
        threading.Thread(target=run, daemon=True, name="EmailRetry").start()

    # ------------------------------------------------------------ state
    def _emit_state(self, status: str):
        self._status_text = status
        if self.on_state:
            try:
                self.on_state({
                    "status": status,
                    "next_scan": self._next_scan,
                    "last_scan": int(self.cfg.state.get("last_scan", 0)),
                    "logged_in": self.cfg.logged_in,
                    "expired": self.cfg.session_expired,
                    "running": self.is_running(),
                })
            except Exception:
                pass
