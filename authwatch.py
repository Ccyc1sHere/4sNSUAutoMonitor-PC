"""会话状态监视：尽快发现账号在另一端登录导致 PC 被顶下线。"""
from __future__ import annotations

import logging
import threading

from client import PlatformClient
from config import Config

log = logging.getLogger("4sAutoNotice")


class SessionWatcher:
    def __init__(self, cfg: Config, client: PlatformClient, interval: int = 15):
        self.cfg = cfg
        self.client = client
        self.interval = max(5, int(interval))
        self.on_change = None  # callable(state: "valid" | "expired" | "logged_out")
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None
        self._last_state = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="SessionWatch")
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()
        t = self._thread
        if t and t.is_alive():
            t.join(timeout=2)
        self._thread = None

    def wake(self):
        self._wake.set()

    def _emit(self, state: str):
        if state == self._last_state:
            return
        self._last_state = state
        if self.on_change:
            try:
                self.on_change(state)
            except Exception:
                pass

    def _loop(self):
        while not self._stop.is_set():
            try:
                if not self.cfg.logged_in:
                    self._emit("logged_out")
                    wait = 5
                elif self.cfg.session_expired:
                    self._emit("expired")
                    wait = 5
                else:
                    result = self.client.check_session()
                    if result.get("expired"):
                        self._emit("expired")
                        wait = 5
                    elif result.get("ok"):
                        self._emit("valid")
                        wait = self.interval
                    else:
                        # 网络异常不判定为掉线，稍后重试
                        wait = max(10, self.interval)
                self._wake.wait(timeout=wait)
                self._wake.clear()
            except Exception as exc:
                log.warning("会话检查异常：%s", exc)
                self._wake.wait(timeout=10)
                self._wake.clear()
        log.info("会话检查线程退出")
