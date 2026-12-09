"""Tkinter 桌面界面：登录、滑块验证码、活动列表、设置、详情。"""
from __future__ import annotations

import io
import logging
import os
import queue
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Callable, Optional

from PIL import Image, ImageTk

import notify
import update
from client import PlatformClient
from config import Config
from monitor import Monitor
from version import APP_VERSION

log = logging.getLogger("4sAutoNotice")

PRIMARY = "#245FE6"
PRIMARY_DARK = "#1A4FC7"
BG = "#F5F7FA"
WHITE = "#FFFFFF"
TEXT = "#1A1A1A"
SECONDARY = "#666666"
HINT = "#999999"
GOLD = "#E6A817"
GREEN = "#1AD3AB"
RED = "#F56C6C"
BORDER = "#EBEEF5"
FONT = "Microsoft YaHei UI"

SORT_LABELS = ["活动开始时间（早→晚）", "活动开始时间（晚→早）",
               "发布时间（新→旧）", "发布时间（旧→新）"]
FILTERS = ["全部", "未报名", "已报名", "审核中", "报名失败", "取消报名"]


def _fmt_ts(ts) -> str:
    try:
        if not ts:
            return "—"
        return datetime.fromtimestamp(int(ts)).strftime("%m-%d %H:%M")
    except Exception:
        return "—"


def center_window(win: tk.Toplevel, parent: tk.Misc,
                  width: int = 0, height: int = 0):
    """把弹窗放到父窗口中间，并限制在屏幕内。"""
    try:
        win.update_idletasks()
        w = width or win.winfo_reqwidth()
        h = height or win.winfo_reqheight()
        px = parent.winfo_rootx()
        py = parent.winfo_rooty()
        pw = max(1, parent.winfo_width())
        ph = max(1, parent.winfo_height())
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        x = max(0, min(px + max(0, (pw - w) // 2), sw - w))
        y = max(0, min(py + max(0, (ph - h) // 2), sh - h))
        win.geometry(f"{w}x{h}+{x}+{y}")
    except Exception:
        pass


class MainWindow:
    def __init__(self, root: tk.Tk, cfg: Config, client: PlatformClient,
                 monitor: Monitor, on_quit: Callable[[], None]):
        self.root = root
        self.cfg = cfg
        self.client = client
        self.monitor = monitor
        self.on_quit_callback = on_quit
        self.queue: queue.Queue = queue.Queue()
        self.items: list = []
        self.visible: list = []
        self.cards: dict = {}
        self.current_filter = "未报名"
        self.sort_primary = int(cfg.get("sort_primary", 0))
        self.sort_secondary = int(cfg.get("sort_secondary", 2))
        self.search_text = ""
        self.login_dialog = None
        self.captcha_dialog = None
        self.detail_dialog = None
        self._refreshing = False
        self._search_after = None
        self._last_render_key = None
        self._next_scan = 0
        self._email_status = "邮件未发送"
        monitor.on_scan = self.on_scan
        monitor.on_item_update = self.on_item_update
        monitor.on_enrich_done = self.on_enrich_done
        monitor.on_state = self.on_state
        monitor.on_email = self.on_email
        self._build()
        self._pump()
        self._tick()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._startup()

    # ============================================================ layout
    def _build(self):
        self.root.title("4s活动监控 - 电脑端")
        self.root.geometry("1080x760")
        self.root.minsize(860, 560)
        self.root.configure(bg=BG)
        try:
            self.root.iconbitmap(str(notify.ICON_PATH))
        except Exception:
            pass

        header = tk.Frame(self.root, bg=PRIMARY, height=62)
        header.pack(fill=tk.X)
        header.pack_propagate(False)

        tk.Label(header, text="活动广场", bg=PRIMARY, fg="white",
                 font=(FONT, 17, "bold")).pack(side=tk.LEFT, padx=(18, 10))
        self.lbl_state = tk.Label(header, text="准备中", bg=PRIMARY, fg="#DCE6FF",
                                  font=(FONT, 9))
        self.lbl_state.pack(side=tk.LEFT)

        self.btn_quit = self._header_button(header, "退出", self.on_quit)
        self.btn_settings = self._header_button(header, "设置", self.open_settings)
        self.btn_relogin = self._header_button(header, "重新登录", self.open_login)
        self.btn_refresh = self._header_button(header, "刷新", self.refresh)

        toolbar = tk.Frame(self.root, bg=WHITE, height=50)
        toolbar.pack(fill=tk.X)
        toolbar.pack_propagate(False)

        self.filter_buttons = {}
        for name in FILTERS:
            btn = tk.Button(toolbar, text=name, bd=0, relief=tk.FLAT,
                            bg=WHITE, fg=SECONDARY, font=(FONT, 9),
                            cursor="hand2", padx=10, pady=6,
                            command=lambda n=name: self.set_filter(n))
            btn.pack(side=tk.LEFT, padx=(4, 0), pady=8)
            self.filter_buttons[name] = btn

        right = tk.Frame(toolbar, bg=WHITE)
        right.pack(side=tk.RIGHT, padx=12)
        tk.Label(right, text="主排序", bg=WHITE, fg=HINT,
                 font=(FONT, 9)).pack(side=tk.LEFT)
        self.cmb_primary = ttk.Combobox(right, values=SORT_LABELS, width=20,
                                        state="readonly", font=(FONT, 9))
        self.cmb_primary.pack(side=tk.LEFT, padx=(4, 10))
        self.cmb_primary.current(max(0, min(3, self.sort_primary)))
        self.cmb_primary.bind("<<ComboboxSelected>>", lambda e: self._sort_changed())
        tk.Label(right, text="次排序", bg=WHITE, fg=HINT,
                 font=(FONT, 9)).pack(side=tk.LEFT)
        self.cmb_secondary = ttk.Combobox(right, values=SORT_LABELS, width=20,
                                          state="readonly", font=(FONT, 9))
        self.cmb_secondary.pack(side=tk.LEFT, padx=(4, 10))
        self.cmb_secondary.current(max(0, min(3, self.sort_secondary)))
        self.cmb_secondary.bind("<<ComboboxSelected>>", lambda e: self._sort_changed())

        search_box = tk.Frame(self.root, bg=BG)
        search_box.pack(fill=tk.X, padx=16, pady=(10, 2))
        self.var_search = tk.StringVar(value="")
        entry = tk.Entry(search_box, textvariable=self.var_search, bd=1,
                         relief=tk.SOLID, font=(FONT, 10), fg=TEXT,
                         highlightthickness=0)
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=5)
        entry.bind("<KeyRelease>", self._search_changed)
        tk.Button(search_box, text="清空", bd=0, bg=BG, fg=SECONDARY,
                  font=(FONT, 9), cursor="hand2",
                  command=lambda: (self.var_search.set(""), self._search_changed())
                  ).pack(side=tk.LEFT, padx=8)

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=(6, 0))
        self.canvas = tk.Canvas(body, bg=BG, highlightthickness=0)
        scroll = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.list_frame = tk.Frame(self.canvas, bg=BG)
        self.list_window = self.canvas.create_window((0, 0), window=self.list_frame,
                                                     anchor="nw")
        self.list_frame.bind("<Configure>", self._on_list_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)

        self.lbl_empty = tk.Label(self.list_frame, text="加载中...", bg=BG,
                                  fg=HINT, font=(FONT, 12))

        footer = tk.Frame(self.root, bg=WHITE, height=46)
        footer.pack(fill=tk.X, side=tk.BOTTOM)
        footer.pack_propagate(False)
        self.lbl_footer = tk.Label(footer, text="监控未启动", bg=WHITE, fg=SECONDARY,
                                   font=(FONT, 9), anchor="w")
        self.lbl_footer.pack(side=tk.LEFT, padx=14)
        tk.Label(footer, text="右键托盘图标可后台运行", bg=WHITE, fg=HINT,
                 font=(FONT, 8)).pack(side=tk.RIGHT, padx=14)

        # 重新排列，确保底部状态栏不会被可扩展的内容区挤出窗口
        footer.pack_forget()
        footer.pack(side=tk.BOTTOM, fill=tk.X)
        body.pack_forget()
        body.pack(fill=tk.BOTH, expand=True)

        self._update_filter_buttons()

    @staticmethod
    def _header_button(parent, text, command):
        btn = tk.Button(parent, text=text, bd=0, relief=tk.FLAT, bg=PRIMARY,
                        fg="white", activebackground=PRIMARY_DARK,
                        activeforeground="white", font=(FONT, 9),
                        cursor="hand2", padx=10, pady=6, command=command)
        btn.pack(side=tk.RIGHT, padx=(4, 12))
        return btn

    def _on_list_configure(self, _event):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        self.canvas.itemconfigure(self.list_window, width=event.width)

    def _on_mousewheel(self, event):
        try:
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        except Exception:
            pass

    # ============================================================ startup
    def _startup(self):
        self._update_login_button()
        if self.cfg.logged_in and not self.cfg.session_expired:
            self.monitor.start()
            self.refresh()
        else:
            self.show_empty("请先登录")
            if not self.cfg.logged_in:
                self.root.after(250, self.open_login)
        self._update_footer("监控未启动")

    # ============================================================ queue
    def _pump(self):
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                try:
                    if kind == "scan":
                        self._on_scan(payload)
                    elif kind == "item":
                        self._update_card(payload)
                    elif kind == "state":
                        self._on_state(payload)
                    elif kind == "email":
                        ok, msg = payload
                        self._email_status = "邮件：" + ("成功" if ok else "失败")
                        if not ok:
                            self.lbl_footer.configure(fg=RED)
                            self.lbl_footer.configure(
                                text=self.lbl_footer.cget("text") + " · " + str(msg)[:60])
                    elif kind == "list":
                        self._on_list(payload)
                    elif kind == "login":
                        self._on_login_result(payload)
                    elif kind == "captcha":
                        self._on_captcha(payload)
                    elif kind == "action":
                        self._on_action(payload)
                    elif kind == "enrich_done":
                        self.render(force=True)
                except Exception:
                    log.exception("UI 事件处理失败：%s", kind)
        except queue.Empty:
            pass
        except Exception:
            log.exception("UI 队列异常")
        finally:
            try:
                self.root.after(200, self._pump)
            except Exception:
                pass

    def _tick(self):
        if self._next_scan and not self._refreshing:
            remain = int(self._next_scan - time.time())
            if remain > 0:
                text = f"{remain // 60:02d}:{remain % 60:02d}"
                self.btn_refresh.configure(text=f"刷新 {text}")
            elif not self._refreshing:
                self.btn_refresh.configure(text="刷新")
        self.root.after(1000, self._tick)

    # ============================================================ monitor callbacks
    def on_scan(self, result):
        self.queue.put(("scan", result))

    def on_item_update(self, item):
        self.queue.put(("item", item))

    def on_enrich_done(self):
        self.queue.put(("enrich_done", None))

    def on_state(self, state):
        self.queue.put(("state", state))

    def on_email(self, ok, message):
        self.queue.put(("email", (ok, message)))

    def _on_scan(self, result):
        if result.get("expired"):
            self._set_state("登录已失效，请重新登录")
            self._update_login_button()
            self.show_empty("登录已失效，请点击右上角“重新登录”")
            return
        if result.get("error"):
            self._set_state("扫描失败：" + result["error"])
            return
        self.items = result.get("items") or []
        self._update_login_button()
        self.render(force=True)
        new_count = len(result.get("new") or [])
        self._set_state(f"扫描完成 · 新活动 {new_count} 条")

    def _on_state(self, state):
        self._next_scan = state.get("next_scan") or 0
        if not self._next_scan:
            self.btn_refresh.configure(text="刷新")
        status = state.get("status", "")
        self._set_state(status)
        parts = [f"状态：{status}"]
        if state.get("last_scan"):
            parts.append("上次：" + _fmt_ts(state["last_scan"]))
        if state.get("next_scan"):
            parts.append("下次：" + _fmt_ts(state["next_scan"]))
        if self._email_status:
            parts.append(self._email_status)
        self._update_footer(" · ".join(parts))

    def _set_state(self, text):
        self.lbl_state.configure(text=text)

    def _update_footer(self, text):
        self.lbl_footer.configure(text=text, fg=SECONDARY)

    # ============================================================ list
    def _on_list(self, fetch):
        self._refreshing = False
        self.btn_refresh.configure(text="刷新")
        if fetch.expired:
            self._set_state("登录已失效，请重新登录")
            self._update_login_button()
            self.show_empty("登录已失效，请点击右上角“重新登录”")
            return
        if fetch.error:
            self._set_state("加载失败：" + fetch.error)
            if not self.items:
                self.show_empty("加载失败\n" + fetch.error)
            return
        self.items = fetch.items
        self._update_login_button()
        self.render(force=True)
        self._set_state(f"已加载 {len(fetch.items)} 条活动")

    def refresh(self):
        if self._refreshing or not self.cfg.logged_in:
            return
        self._refreshing = True
        self.btn_refresh.configure(text="加载中...")
        self._set_state("正在加载活动...")

        def work():
            self.queue.put(("list", self.client.fetch_activities()))
        threading.Thread(target=work, daemon=True, name="Refresh").start()

    def show_empty(self, text):
        for w in self.list_frame.winfo_children():
            w.destroy()
        self.cards.clear()
        self.lbl_empty = tk.Label(self.list_frame, text=text, bg=BG,
                                  fg=HINT, font=(FONT, 12), pady=60)
        self.lbl_empty.pack(fill=tk.X)

    def set_filter(self, name):
        self.current_filter = name
        self._update_filter_buttons()
        self.render()

    def _update_filter_buttons(self):
        for name, btn in self.filter_buttons.items():
            active = name == self.current_filter
            btn.configure(bg=PRIMARY if active else WHITE,
                          fg="white" if active else SECONDARY,
                          font=(FONT, 9, "bold" if active else "normal"))

    def _sort_changed(self):
        self.sort_primary = int(self.cmb_primary.current())
        self.sort_secondary = int(self.cmb_secondary.current())
        self.cfg.update({"sort_primary": self.sort_primary,
                         "sort_secondary": self.sort_secondary})
        self.render(force=True)

    def _search_changed(self, _event=None):
        self.search_text = self.var_search.get().strip()
        if self._search_after:
            self.root.after_cancel(self._search_after)
        self._search_after = self.root.after(300, lambda: self.render(force=True))

    def _filtered(self):
        result = []
        keyword = self.search_text.lower()
        for item in self.items:
            if keyword and keyword not in str(item.get("name", "")).lower():
                continue
            status = str(item.get("status", ""))
            if self.current_filter == "未报名" and status != "4":
                continue
            if self.current_filter == "已报名" and status != "1":
                continue
            if self.current_filter == "审核中" and status != "0":
                continue
            if self.current_filter == "报名失败" and status != "2":
                continue
            if self.current_filter == "取消报名" and status != "3":
                continue
            result.append(item)

        def key_fn(item):
            k1 = self._sort_key(item, self.sort_primary)
            k2 = self._sort_key(item, self.sort_secondary)
            return (k1, k2, str(item.get("id", "")))

        result.sort(key=key_fn, reverse=False)
        return result

    @staticmethod
    def _sort_key(item, mode):
        activity = int(item.get("activity_start") or 0)
        publish = int(item.get("publish_time") or 0)
        # 通过取负数实现降序；缺失时间统一排到最后
        if mode == 0:
            return (1, 0) if activity <= 0 else (0, activity)
        if mode == 1:
            return (1, 0) if activity <= 0 else (0, -activity)
        if mode == 2:
            return (1, 0) if publish <= 0 else (0, -publish)
        if mode == 3:
            return (1, 0) if publish <= 0 else (0, publish)
        return (0, 0)

    def render(self, force=False):
        if not hasattr(self, "list_frame"):
            return
        visible = self._filtered()
        self.visible = visible
        key = (tuple(str(x.get("id")) for x in visible), self.current_filter,
               self.sort_primary, self.sort_secondary, self.search_text,
               tuple((x.get("name"), x.get("status"), x.get("activity_text"),
                      x.get("sign_text"), x.get("credits"), x.get("place"),
                      x.get("limit_text")) for x in visible))
        if not force and key == self._last_render_key:
            return
        self._last_render_key = key

        for w in self.list_frame.winfo_children():
            w.destroy()
        self.cards.clear()
        if not visible:
            self.lbl_empty = tk.Label(self.list_frame,
                                      text="暂无活动" if self.items else "暂无数据",
                                      bg=BG, fg=HINT, font=(FONT, 12), pady=60)
            self.lbl_empty.pack(fill=tk.X)
            return
        for item in visible:
            self._make_card(item)

    def _make_card(self, item):
        card = tk.Frame(self.list_frame, bg=WHITE, highlightbackground=BORDER,
                        highlightthickness=1)
        card.pack(fill=tk.X, pady=(0, 10))

        head = tk.Frame(card, bg=WHITE)
        head.pack(fill=tk.X, padx=14, pady=(12, 4))
        name = tk.Label(head, text=item.get("name", ""), bg=WHITE, fg=TEXT,
                        font=(FONT, 11, "bold"), anchor="w", justify="left")
        name.pack(side=tk.LEFT, fill=tk.X, expand=True)

        status = tk.Label(head, text=item.get("status_text", ""), bg=WHITE,
                          fg=self._status_color(item.get("status")),
                          font=(FONT, 9))
        status.pack(side=tk.LEFT, padx=(8, 10))

        btn = tk.Button(head, text="详情", bd=0, relief=tk.FLAT, bg=WHITE,
                        fg=PRIMARY, font=(FONT, 10, "bold"), cursor="hand2",
                        command=lambda: self.open_detail(item))
        btn.pack(side=tk.RIGHT)
        self._configure_action(item, btn)

        times = []
        if item.get("signup_text"):
            times.append("报名时间：" + item["signup_text"])
        if item.get("activity_text"):
            times.append("活动时间：" + item["activity_text"])
        if item.get("sign_text"):
            times.append("签到时间：" + item["sign_text"])
        lbl_time = tk.Label(card, text="\n".join(times) or "报名时间：—", bg=WHITE,
                            fg=SECONDARY, font=(FONT, 9), anchor="w", justify="left")
        lbl_time.pack(fill=tk.X, padx=14, pady=(2, 0))

        meta_bits = []
        if item.get("credits"):
            meta_bits.append("学分：" + str(item["credits"]))
        if item.get("place"):
            meta_bits.append("活动地点：" + str(item["place"]))
        lbl_meta = tk.Label(card, text="    ".join(meta_bits) or "学分：—    活动地点：—",
                            bg=WHITE, fg=SECONDARY, font=(FONT, 9),
                            anchor="w", justify="left")
        lbl_meta.pack(fill=tk.X, padx=14, pady=(3, 0))

        limit_text = item.get("limit_text") or "人数限额：—"
        lbl_limit = tk.Label(card, text=limit_text, bg=WHITE,
                             fg=RED if item.get("full") else SECONDARY,
                             font=(FONT, 9), anchor="w")
        lbl_limit.pack(fill=tk.X, padx=14, pady=(3, 10))

        self.cards[str(item.get("id"))] = {
            "activity": lbl_time, "meta": lbl_meta, "limit": lbl_limit,
            "status": status,
        }
        for widget in (card, head, name, lbl_time, lbl_meta, lbl_limit):
            widget.bind("<Button-1>", lambda _e, it=item: self.open_detail(it))

    def _status_color(self, status):
        return {"4": GOLD, "0": "#4A90E2", "1": GREEN,
                "2": RED, "3": HINT}.get(str(status), HINT)

    def _configure_action(self, item, button):
        status = str(item.get("status", ""))
        if status == "4" and item.get("full"):
            button.configure(text="已满额", fg=HINT,
                             command=lambda: self.open_detail(item))
        elif status == "4" and not item.get("register_flag"):
            button.configure(text="未到时间", fg=HINT,
                             command=lambda: self.open_detail(item))
        elif status in ("4", "3") and item.get("register_flag") and not item.get("full"):
            button.configure(text="重新报名" if status == "3" else "报名",
                             fg=PRIMARY,
                             command=lambda: self.register(item))
        elif status == "1" and item.get("cancel_register_flag"):
            button.configure(text="取消报名", fg=RED,
                             command=lambda: self.cancel(item))
        elif status == "0":
            button.configure(text="查看进度", command=lambda: self.open_detail(item))
        elif status == "2":
            button.configure(text="查看原因", command=lambda: self.open_detail(item))
        else:
            button.configure(text="详情", command=lambda: self.open_detail(item))

    def _update_card(self, item):
        card = self.cards.get(str(item.get("id")))
        if not card:
            return
        try:
            times = []
            if item.get("signup_text"):
                times.append("报名时间：" + item["signup_text"])
            if item.get("activity_text"):
                times.append("活动时间：" + item["activity_text"])
            if item.get("sign_text"):
                times.append("签到时间：" + item["sign_text"])
            card["activity"].configure(text="\n".join(times) or "报名时间：—")
            meta = []
            if item.get("credits"):
                meta.append("学分：" + str(item["credits"]))
            if item.get("place"):
                meta.append("活动地点：" + str(item["place"]))
            card["meta"].configure(text="    ".join(meta) or "学分：—    活动地点：—")
            if item.get("limit_text"):
                card["limit"].configure(text=item["limit_text"],
                                        fg=RED if item.get("full") else SECONDARY)
        except Exception:
            pass

    # ============================================================ actions
    def register(self, item):
        if not messagebox.askyesno("报名确认", f"确定报名：\n{item.get('name','')}？"):
            return
        self._set_state("正在报名...")
        threading.Thread(target=self._do_register, args=(item,), daemon=True).start()

    def _do_register(self, item):
        result = self.client.register(item.get("id"))
        self.root.after(0, lambda: self._after_action(result, "报名"))

    def cancel(self, item):
        if not messagebox.askyesno("取消报名", f"确定取消报名：\n{item.get('name','')}？"):
            return
        self._set_state("正在取消报名...")
        threading.Thread(target=self._do_cancel, args=(item,), daemon=True).start()

    def _do_cancel(self, item):
        result = self.client.cancel_register(item.get("register_id"))
        self.root.after(0, lambda: self._after_action(result, "取消报名"))

    def _after_action(self, result, action):
        if result.success:
            messagebox.showinfo(action, result.message or (action + "成功"))
            self.refresh()
        else:
            messagebox.showerror(action, result.message or (action + "失败"))
            if result.expired:
                self._update_login_button()
                self._set_state("登录已失效，请重新登录")

    # ============================================================ detail
    def open_detail(self, item):
        try:
            if self.detail_dialog is not None and self.detail_dialog.winfo_exists():
                self.detail_dialog.lift()
                return
        except Exception:
            self.detail_dialog = None
        DetailDialog(self, item)

    # ============================================================ login
    def _update_login_button(self):
        need = (not self.cfg.logged_in) or self.cfg.session_expired
        self.btn_relogin.configure(text="重新登录" if need else "账号")
        self.btn_relogin.configure(command=self.open_login if need else self.open_settings)

    def open_login(self):
        if self.login_dialog and self.login_dialog.winfo_exists():
            self.login_dialog.lift()
            return
        self.login_dialog = LoginDialog(self)

    def _on_login_result(self, result):
        self._update_login_button()
        if result.get("ok"):
            self.monitor.start()
            self.monitor.scan_now()
        self._set_state(result.get("message", ""))

    def _on_captcha(self, payload):
        if payload.get("error"):
            self._set_state(payload["error"])
            return
        self.captcha_dialog = CaptchaDialog(self, payload["challenge"], payload["callback"])

    def _on_action(self, action):
        if action == "show":
            self.show()
        elif action == "settings":
            self.open_settings()
        elif action == "scan":
            self.monitor.scan_now()
        elif action == "toggle":
            enabled = not bool(self.cfg.get("monitor_enabled", True))
            self.cfg.set("monitor_enabled", enabled)
            if enabled:
                self.monitor.scan_now()
            self._set_state("监控已恢复" if enabled else "监控已暂停")
        elif action == "quit":
            self.on_quit()

    # ============================================================ settings
    def open_settings(self):
        SettingsDialog(self)

    def apply_settings(self):
        self.sort_primary = int(self.cfg.get("sort_primary", 0))
        self.sort_secondary = int(self.cfg.get("sort_secondary", 2))
        self.cmb_primary.current(self.sort_primary)
        self.cmb_secondary.current(self.sort_secondary)
        self.render(force=True)
        self.monitor.scan_now()

    # ============================================================ window
    def on_close(self):
        if self.cfg.get("minimize_to_tray", True):
            self.hide()
        else:
            self.on_quit()

    def hide(self):
        self.root.withdraw()

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def on_quit(self):
        try:
            self.monitor.stop()
        except Exception:
            pass
        try:
            self.root.destroy()
        finally:
            if self.on_quit_callback:
                self.on_quit_callback()


class LoginDialog(tk.Toplevel):
    def __init__(self, app: MainWindow):
        super().__init__(app.root)
        self.app = app
        self.cfg = app.cfg
        self.client = app.client
        self.tenant_id = ""
        self.title("登录 - 4s活动监控")
        self.geometry("440x360")
        self.resizable(False, False)
        self.configure(bg=WHITE)
        self.transient(app.root)
        self.grab_set()
        try:
            self.iconbitmap(str(notify.ICON_PATH))
        except Exception:
            pass

        tk.Label(self, text="登录东软智慧教育平台", bg=WHITE, fg=TEXT,
                 font=(FONT, 15, "bold")).pack(pady=(22, 4))
        tk.Label(self, text="账号密码仅用于登录，密码使用 Windows DPAPI 加密保存",
                 bg=WHITE, fg=HINT, font=(FONT, 8)).pack()

        form = tk.Frame(self, bg=WHITE)
        form.pack(fill=tk.X, padx=36, pady=16)
        self.var_school = tk.StringVar(value=self.cfg.get("school", "成都东软学院"))
        self.var_user = tk.StringVar(value=self.cfg.get("username", ""))
        self.var_pass = tk.StringVar(value=self.cfg.password)
        self._field(form, "学校", self.var_school)
        self._field(form, "账号", self.var_user)
        self._field(form, "密码", self.var_pass, show="●")

        self.lbl_status = tk.Label(self, text="", bg=WHITE, fg=RED, font=(FONT, 9))
        self.lbl_status.pack()
        self.btn = tk.Button(self, text="登录", bg=PRIMARY, fg="white", bd=0,
                             font=(FONT, 11, "bold"), cursor="hand2",
                             padx=30, pady=8, command=self.do_login)
        self.btn.pack(pady=10)
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.after(20, lambda: center_window(self, app.root, 440, 360))

    def _field(self, parent, label, var, show=None):
        row = tk.Frame(parent, bg=WHITE)
        row.pack(fill=tk.X, pady=4)
        tk.Label(row, text=label, width=5, anchor="w", bg=WHITE, fg=SECONDARY,
                 font=(FONT, 9)).pack(side=tk.LEFT)
        entry = tk.Entry(row, textvariable=var, show=show, bd=1, relief=tk.SOLID,
                         font=(FONT, 10))
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4)
        return entry

    def do_login(self):
        school = self.var_school.get().strip()
        user = self.var_user.get().strip()
        password = self.var_pass.get()
        if not school or not user or not password:
            self.lbl_status.configure(text="请填写学校、账号和密码")
            return
        self.btn.configure(state=tk.DISABLED, text="登录中...")
        self.lbl_status.configure(text="正在获取验证码...", fg=SECONDARY)

        def work():
            tenant = self.tenant_id or self.client.resolve_tenant(school)
            if not tenant:
                self._ui(lambda: self._fail("无法识别学校，请检查学校名称"))
                return
            challenge = self.client.fetch_captcha(tenant)
            self._ui(lambda: self._show_captcha(challenge, school, user, password, tenant))
        threading.Thread(target=work, daemon=True).start()

    def _ui(self, fn):
        self.after(0, fn)

    def _fail(self, message):
        self.btn.configure(state=tk.NORMAL, text="登录")
        self.lbl_status.configure(text=message, fg=RED)

    def _show_captcha(self, challenge, school, user, password, tenant):
        if challenge.get("error"):
            self._fail(challenge["error"])
            return
        self.lbl_status.configure(text="请完成滑块验证", fg=SECONDARY)

        def verified(captcha):
            self._do_login(school, user, password, tenant, captcha)

        self.app.captcha_dialog = CaptchaDialog(self, challenge, verified,
                                                on_cancel=self._captcha_cancelled)

    def _captcha_cancelled(self):
        try:
            self.btn.configure(state=tk.NORMAL, text="登录")
            self.lbl_status.configure(text="已取消验证", fg=SECONDARY)
        except Exception:
            pass

    def _do_login(self, school, user, password, tenant, captcha):
        self.lbl_status.configure(text="正在登录...", fg=SECONDARY)
        self.btn.configure(state=tk.DISABLED, text="登录中...")

        def work():
            result = self.client.login(school, user, password, captcha, tenant)
            def done():
                if result.success:
                    self.cfg.set("school", school)
                    self.cfg.set("username", user)
                    self.cfg.password = password
                    self.app.login_dialog = None
                    self.destroy()
                    self.app._on_login_result({"ok": True, "message": "登录成功"})
                else:
                    self._fail(result.message or "登录失败")
                    if result.expired:
                        self.cfg.mark_expired()
            self._ui(done)
        threading.Thread(target=work, daemon=True).start()

    def cancel(self):
        try:
            if self.app.captcha_dialog is not None:
                self.app.captcha_dialog.destroy()
                self.app.captcha_dialog = None
        except Exception:
            pass
        try:
            self.grab_release()
        except Exception:
            pass
        self.destroy()
        self.app.login_dialog = None


class CaptchaDialog(tk.Toplevel):
    def __init__(self, parent, challenge: dict, callback: Callable[[str], None],
                 on_cancel: Optional[Callable[[], None]] = None):
        super().__init__(parent)
        self.parent = parent
        self.challenge = challenge
        self.callback = callback
        self.on_cancel = on_cancel
        self.title("滑块验证")
        self.resizable(False, False)
        self.configure(bg=WHITE)
        self.transient(parent)
        self.grab_set()
        try:
            self.iconbitmap(str(notify.ICON_PATH))
        except Exception:
            pass

        self.bg_image = Image.open(io.BytesIO(challenge["background"])).convert("RGBA")
        self.jigsaw_image = Image.open(io.BytesIO(challenge["jigsaw"])).convert("RGBA")
        width = 310
        scale = width / max(1, self.bg_image.width)
        height = max(120, int(self.bg_image.height * scale))
        self.canvas_w = width
        self.canvas_h = height
        self.bg_photo = ImageTk.PhotoImage(self.bg_image.resize((width, height), Image.LANCZOS))
        jw = max(24, int(self.jigsaw_image.width * scale))
        jh = max(24, int(self.jigsaw_image.height * scale))
        self.jigsaw_photo = ImageTk.PhotoImage(self.jigsaw_image.resize((jw, jh), Image.LANCZOS))
        self.jigsaw_w = jw
        self.jigsaw_h = jh

        self.canvas = tk.Canvas(self, width=width, height=height, bg="#DDD",
                                highlightthickness=0)
        self.canvas.pack(padx=16, pady=(16, 8))
        self.bg_id = self.canvas.create_image(0, 0, anchor="nw", image=self.bg_photo)
        self.jigsaw_id = self.canvas.create_image(0, 0, anchor="nw", image=self.jigsaw_photo)

        self.scale = tk.Scale(self, from_=0, to=1000, orient=tk.HORIZONTAL,
                              showvalue=False, length=width, bg=WHITE,
                              highlightthickness=0, command=self._move)
        self.scale.pack(padx=16, pady=4)
        self.scale.bind("<ButtonRelease-1>", lambda _e: self._verify())

        bar = tk.Frame(self, bg=WHITE)
        bar.pack(fill=tk.X, padx=16, pady=(4, 14))
        self.lbl_status = tk.Label(bar, text="向右拖动滑块", bg=WHITE, fg=SECONDARY,
                                   font=(FONT, 9))
        self.lbl_status.pack(side=tk.LEFT)
        tk.Button(bar, text="刷新", bd=0, bg=WHITE, fg=PRIMARY, cursor="hand2",
                  font=(FONT, 9), command=self.refresh).pack(side=tk.RIGHT)
        tk.Button(bar, text="取消", bd=0, bg=WHITE, fg=HINT, cursor="hand2",
                  font=(FONT, 9), command=self._close).pack(side=tk.RIGHT, padx=8)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(20, lambda: center_window(self, parent))

    def _close(self):
        try:
            self.parent.app.captcha_dialog = None
        except Exception:
            pass
        try:
            if self.on_cancel:
                self.on_cancel()
        except Exception:
            pass
        self.destroy()

    def _translation(self):
        fraction = self.scale.get() / 1000.0
        max_x = max(0, self.canvas_w - self.jigsaw_w)
        return fraction * max_x

    def _move(self, _value=None):
        x = self._translation()
        self.canvas.coords(self.jigsaw_id, x, 0)

    def _verify(self):
        if self.scale.get() < 30:
            self._move(0)
            return
        translation = self._translation()
        x = 310.0 * translation / max(1, self.canvas_w)
        self.lbl_status.configure(text="正在验证...", fg=SECONDARY)
        self.scale.configure(state=tk.DISABLED)

        def work():
            result = self.parent.app.client.verify_captcha(self.challenge, x)
            self.after(0, lambda: self._done(result))
        threading.Thread(target=work, daemon=True).start()

    def _done(self, result):
        if result.get("success"):
            self.lbl_status.configure(text="验证成功", fg=GREEN)
            try:
                self.grab_release()
            except Exception:
                pass
            captcha = result["verification"]
            try:
                self.parent.app.captcha_dialog = None
            except Exception:
                pass
            self.destroy()
            self.callback(captcha)
        else:
            self.lbl_status.configure(text=result.get("message", "验证失败"), fg=RED)
            self.scale.configure(state=tk.NORMAL)
            self.scale.set(0)
            self._move(0)

    def refresh(self):
        self.lbl_status.configure(text="正在获取验证码...", fg=SECONDARY)

        def work():
            ch = self.parent.app.client.fetch_captcha(self.challenge.get("tenant", ""))
            self.after(0, lambda: self._reload(ch))
        threading.Thread(target=work, daemon=True).start()

    def _reload(self, ch):
        if ch.get("error"):
            self.lbl_status.configure(text=ch["error"], fg=RED)
            return
        self.challenge = ch
        self.bg_image = Image.open(io.BytesIO(ch["background"])).convert("RGBA")
        self.jigsaw_image = Image.open(io.BytesIO(ch["jigsaw"])).convert("RGBA")
        scale = self.canvas_w / max(1, self.bg_image.width)
        height = max(120, int(self.bg_image.height * scale))
        self.canvas.configure(height=height)
        self.canvas_h = height
        self.bg_photo = ImageTk.PhotoImage(self.bg_image.resize(
            (self.canvas_w, height), Image.LANCZOS))
        jw = max(24, int(self.jigsaw_image.width * scale))
        jh = max(24, int(self.jigsaw_image.height * scale))
        self.jigsaw_photo = ImageTk.PhotoImage(self.jigsaw_image.resize((jw, jh), Image.LANCZOS))
        self.jigsaw_w, self.jigsaw_h = jw, jh
        self.canvas.itemconfigure(self.jigsaw_id, image=self.jigsaw_photo)
        self.canvas.coords(self.jigsaw_id, 0, 0)
        self.canvas.itemconfigure(self.bg_id, image=self.bg_photo)
        self.scale.configure(state=tk.NORMAL)
        self.scale.set(0)
        self.lbl_status.configure(text="向右拖动滑块", fg=SECONDARY)


class DetailDialog(tk.Toplevel):
    def __init__(self, app: MainWindow, item: dict):
        super().__init__(app.root)
        self.app = app
        self.item = item
        self.title("活动详情")
        self.geometry("680x620")
        self.configure(bg=WHITE)
        self.transient(app.root)
        try:
            self.iconbitmap(str(notify.ICON_PATH))
        except Exception:
            pass
        app.detail_dialog = self

        header = tk.Frame(self, bg=WHITE)
        header.pack(fill=tk.X, padx=18, pady=(16, 6))
        tk.Label(header, text=item.get("name", ""), bg=WHITE, fg=TEXT,
                 font=(FONT, 14, "bold"), wraplength=600, justify="left").pack(side=tk.LEFT, anchor="w")
        self.btn = tk.Button(header, text="", bd=0, bg=WHITE, fg=PRIMARY,
                             font=(FONT, 10, "bold"), cursor="hand2")
        self.btn.pack(side=tk.RIGHT)
        app._configure_action(item, self.btn)

        body = tk.Frame(self, bg=WHITE)
        body.pack(fill=tk.BOTH, expand=True, padx=18, pady=6)
        self.text = tk.Text(body, bg=WHITE, fg=TEXT, font=(FONT, 10),
                            bd=0, wrap=tk.WORD, spacing1=2, spacing3=3)
        scroll = ttk.Scrollbar(body, command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.text.insert(tk.END, self._item_text(item))
        self.text.configure(state=tk.DISABLED)

        footer = tk.Frame(self, bg=WHITE)
        footer.pack(fill=tk.X, padx=18, pady=(0, 14))
        tk.Button(footer, text="关闭", bd=0, bg=BG, fg=SECONDARY,
                  font=(FONT, 10), cursor="hand2", padx=18, pady=6,
                  command=self._close).pack(side=tk.RIGHT)

        footer.pack_forget()
        footer.pack(side=tk.BOTTOM, fill=tk.X)
        body.pack_forget()
        body.pack(fill=tk.BOTH, expand=True)

        threading.Thread(target=self._load_detail, daemon=True).start()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(20, lambda: center_window(self, app.root, 680, 620))

    def _close(self):
        try:
            self.app.detail_dialog = None
        except Exception:
            pass
        self.destroy()

    @staticmethod
    def _item_text(item):
        parts = []
        if item.get("signup_text"):
            parts.append("报名时间：" + item["signup_text"])
        if item.get("activity_text"):
            parts.append("活动时间：" + item["activity_text"])
        if item.get("sign_text"):
            parts.append("签到时间：" + item["sign_text"])
        if item.get("credits"):
            parts.append("学分：" + str(item["credits"]))
        if item.get("place"):
            parts.append("活动地点：" + str(item["place"]))
        if item.get("limit_text"):
            parts.append(item["limit_text"])
        if item.get("org"):
            parts.append("主办单位：" + item["org"])
        if item.get("type"):
            parts.append("活动类型：" + item["type"])
        return "\n".join(parts) + "\n\n正在加载详情...\n"

    def _load_detail(self):
        detail = self.app.client.fetch_detail(self.item.get("id"))
        self.after(0, lambda: self._show(detail))

    def _show(self, detail):
        if not self.winfo_exists():
            return
        if not detail:
            self.text.configure(state=tk.NORMAL)
            self.text.delete("1.0", tk.END)
            self.text.insert(tk.END, self._item_text(self.item).replace("正在加载详情...", "详情加载失败"))
            self.text.configure(state=tk.DISABLED)
            return
        lines = []
        if detail.get("activity_text"):
            lines.append("活动时间：" + detail["activity_text"])
        if detail.get("signup_text"):
            lines.append("报名时间：" + detail["signup_text"])
        if detail.get("sign_text"):
            lines.append("签到时间：" + detail["sign_text"])
        if detail.get("signout_text"):
            lines.append("签退时间：" + detail["signout_text"])
        if detail.get("credits"):
            lines.append("学分：" + detail["credits"])
        if detail.get("place"):
            lines.append("活动地点：" + detail["place"])
        if detail.get("limit_text"):
            lines.append(detail["limit_text"])
        if detail.get("org"):
            lines.append("主办单位：" + detail["org"])
        if detail.get("admin"):
            lines.append("管理人员：" + detail["admin"] + (
                "（" + detail.get("phone", "") + "）" if detail.get("phone") else ""))
        if detail.get("intro"):
            lines.append("\n活动简介：\n" + detail["intro"])
        if detail.get("criteria"):
            lines.append("\n报名条件/学分：")
            for c in detail["criteria"]:
                text = c.get("name", "")
                if c.get("credits"):
                    text += "  学分：" + c["credits"]
                if c.get("remark"):
                    text += "  " + c["remark"]
                lines.append("· " + text)
        if detail.get("files"):
            lines.append("\n附件：" + "、".join(detail["files"]))
        self.text.configure(state=tk.NORMAL)
        self.text.delete("1.0", tk.END)
        self.text.insert(tk.END, "\n".join(lines) or "暂无详情")
        self.text.configure(state=tk.DISABLED)


class SettingsDialog(tk.Toplevel):
    def __init__(self, app: MainWindow):
        super().__init__(app.root)
        self.app = app
        self.cfg = app.cfg
        self.title("设置")
        self.geometry("640x720")
        self.configure(bg=BG)
        self.transient(app.root)
        self.grab_set()
        try:
            self.iconbitmap(str(notify.ICON_PATH))
        except Exception:
            pass

        outer = tk.Frame(self, bg=BG)
        outer.pack(fill=tk.BOTH, expand=True)
        canvas = tk.Canvas(outer, bg=BG, highlightthickness=0)
        scroll = ttk.Scrollbar(outer, orient=tk.VERTICAL, command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        inner = tk.Frame(canvas, bg=BG)
        win = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win, width=e.width))
        self.settings_canvas = canvas
        self.settings_inner = inner

        self.var_interval = tk.IntVar(value=int(self.cfg.get("interval_min", 5)))
        self.var_start = tk.IntVar(value=int(self.cfg.get("scan_start_hour", 0)))
        self.var_end = tk.IntVar(value=int(self.cfg.get("scan_end_hour", 24)))
        self.var_monitor = tk.BooleanVar(value=bool(self.cfg.get("monitor_enabled", True)))
        self.var_enrich = tk.BooleanVar(value=bool(self.cfg.get("enrich_details", True)))
        self.var_toast = tk.BooleanVar(value=bool(self.cfg.get("toast_enabled", True)))
        self.var_suppress = tk.BooleanVar(value=bool(self.cfg.get("toast_suppress_fullscreen", True)))
        self.var_status = tk.BooleanVar(value=bool(self.cfg.get("notify_status_change", True)))
        self.var_email = tk.BooleanVar(value=bool(self.cfg.get("email_enabled", True)))
        self.var_host = tk.StringVar(value=str(self.cfg.get("smtp_host", "smtp.qq.com")))
        self.var_port = tk.StringVar(value=str(self.cfg.get("smtp_port", 465)))
        self.var_user = tk.StringVar(value=str(self.cfg.get("smtp_user", "227677545@qq.com")))
        self.var_code = tk.StringVar(value=self.cfg.smtp_code)
        self.var_to = tk.StringVar(value=str(self.cfg.get("email_to", "227677545@qq.com")))
        self.var_tray = tk.BooleanVar(value=bool(self.cfg.get("minimize_to_tray", True)))
        self.var_auto = tk.BooleanVar(value=bool(self.cfg.get("start_with_windows", False)))

        self._section(inner, "监控")
        box = self._box(inner)
        self._spin_row(box, "刷新间隔（分钟）", self.var_interval, 1, 1440)
        self._check_row(box, "启用后台监控", self.var_monitor)
        self._spin_row(box, "扫描开始（小时）", self.var_start, 0, 23)
        self._spin_row(box, "扫描结束（小时）", self.var_end, 0, 24)
        self._check_row(box, "列表补全活动时间/地点/学分（会额外请求）", self.var_enrich)
        tk.Label(box, text="默认 5 分钟；数值越小越耗流量，建议 5–30 分钟。",
                 bg=WHITE, fg=HINT, font=(FONT, 8), anchor="w").pack(fill=tk.X, padx=14, pady=(0, 10))

        self._section(inner, "Windows 通知")
        box = self._box(inner)
        self._check_row(box, "收到新活动时弹出 Win11 右下角通知", self.var_toast)
        self._check_row(box, "全屏任务时不弹窗（游戏/演示）", self.var_suppress)
        self._check_row(box, "报名状态变更时弹窗", self.var_status)

        self._section(inner, "邮件通知")
        box = self._box(inner)
        self._check_row(box, "新活动发送邮件", self.var_email)
        self._entry_row(box, "SMTP 服务器", self.var_host)
        self._entry_row(box, "端口", self.var_port)
        self._entry_row(box, "发件邮箱", self.var_user)
        self._entry_row(box, "SMTP 授权码", self.var_code, show="●")
        self._entry_row(box, "收件邮箱", self.var_to)
        note = ("QQ 邮箱需在“设置 → 账户 → POP3/SMTP 服务”开启并生成授权码；\n"
                "授权码不是 QQ 密码。默认收件人 227677545@qq.com。")
        tk.Label(box, text=note, bg=WHITE, fg=HINT, font=(FONT, 8),
                 justify="left", anchor="w").pack(fill=tk.X, padx=14, pady=(0, 8))
        test_row = tk.Frame(box, bg=WHITE)
        test_row.pack(fill=tk.X, padx=14, pady=(0, 10))
        tk.Button(test_row, text="发送测试邮件", bd=0, bg=BG, fg=PRIMARY,
                  font=(FONT, 9), cursor="hand2", padx=12, pady=4,
                  command=self.test_email).pack(side=tk.LEFT)
        self.lbl_test = tk.Label(test_row, text="", bg=WHITE, fg=SECONDARY, font=(FONT, 8))
        self.lbl_test.pack(side=tk.LEFT, padx=10)

        self._section(inner, "软件更新")
        box = self._box(inner)
        update_row = tk.Frame(box, bg=WHITE)
        update_row.pack(fill=tk.X, padx=14, pady=8)
        tk.Label(update_row, text=f"当前版本 v{APP_VERSION}", bg=WHITE, fg=TEXT,
                 font=(FONT, 9)).pack(side=tk.LEFT)
        self.btn_check_update = tk.Button(
            update_row, text="检查更新", bd=0, bg=BG, fg=PRIMARY,
            font=(FONT, 9, "bold"), cursor="hand2", padx=12, pady=4,
            command=self.check_update)
        self.btn_check_update.pack(side=tk.RIGHT)
        self.lbl_update_status = tk.Label(box, text="", bg=WHITE, fg=SECONDARY,
                                          font=(FONT, 8), anchor="w")
        self.lbl_update_status.pack(fill=tk.X, padx=14, pady=(0, 10))

        self._section(inner, "其他")
        box = self._box(inner)
        self._check_row(box, "关闭窗口时最小化到托盘", self.var_tray)
        self._check_row(box, "开机自动启动", self.var_auto)

        bar = tk.Frame(self, bg=WHITE)
        bar.pack(fill=tk.X, side=tk.BOTTOM)
        tk.Button(bar, text="保存", bg=PRIMARY, fg="white", bd=0,
                  font=(FONT, 10, "bold"), cursor="hand2", padx=24, pady=7,
                  command=self.save).pack(side=tk.RIGHT, padx=14, pady=10)
        tk.Button(bar, text="取消", bd=0, bg=WHITE, fg=SECONDARY,
                  font=(FONT, 10), cursor="hand2", padx=16, pady=7,
                  command=self.destroy).pack(side=tk.RIGHT, pady=10)

        bar.pack_forget()
        bar.pack(side=tk.BOTTOM, fill=tk.X)
        outer.pack_forget()
        outer.pack(fill=tk.BOTH, expand=True)
        self.after(20, lambda: center_window(self, app.root, 640, 720))
        self._bind_wheel_tree(self)

    def _bind_wheel_tree(self, widget):
        """让设置页内任意控件上的滚轮都滚动设置页，而不是主界面列表。"""
        try:
            widget.bind("<MouseWheel>", self._on_settings_wheel, add="+")
        except Exception:
            pass
        for child in widget.winfo_children():
            self._bind_wheel_tree(child)

    def _on_settings_wheel(self, event):
        try:
            step = -1 if getattr(event, "delta", 0) > 0 else 1
            self.settings_canvas.yview_scroll(step, "units")
        except Exception:
            pass
        return "break"

    def check_update(self):
        if not getattr(sys, "frozen", False):
            messagebox.showinfo(
                "软件更新",
                "自动更新仅支持打包后的 exe。\n源码运行时请手动替换程序。")
            return
        if not update.can_self_update():
            messagebox.showinfo(
                "软件更新",
                "当前程序所在目录不可写，无法自动替换。\n"
                "请把 exe 放到用户目录（例如桌面或 D 盘）后再试。")
            return
        self.btn_check_update.configure(state=tk.DISABLED, text="检查中...")
        self.lbl_update_status.configure(text="正在检查 GitHub Release...", fg=SECONDARY)

        def work():
            info = update.check_for_update(APP_VERSION)
            self.after(0, lambda: self._on_update_checked(info))
        threading.Thread(target=work, daemon=True, name="UpdateCheck").start()

    def _on_update_checked(self, info):
        try:
            self.btn_check_update.configure(state=tk.NORMAL, text="检查更新")
        except Exception:
            return
        if info.no_release:
            self.lbl_update_status.configure(text=info.error, fg=HINT)
            messagebox.showinfo("软件更新", "PC 仓库还没有发布正式 Release。")
            return
        if info.error:
            self.lbl_update_status.configure(text=info.error, fg=RED)
            messagebox.showerror("检查更新失败", info.error)
            return
        if not info.available:
            self.lbl_update_status.configure(
                text=f"已是最新版本 v{APP_VERSION}", fg=GREEN)
            messagebox.showinfo("软件更新", f"当前已是最新版本 v{APP_VERSION}。")
            return
        size = f"{info.app_size / 1024 / 1024:.2f} MB" if info.app_size else "未知"
        notes = (info.notes or "暂无更新说明").strip()
        if len(notes) > 1200:
            notes = notes[:1200] + "..."
        launcher_note = ""
        if info.launcher_required:
            launcher_note = (
                f"\n注意：此版本需要新版启动器（当前 v{info.current_launcher}，"
                f"需要 v{info.min_launcher}）。\n更新时会同时替换启动器并重启。\n")
        self.lbl_update_status.configure(
            text=f"发现新版本 v{info.version}", fg=PRIMARY)
        if messagebox.askyesno(
                "发现新版本",
                f"新版本：v{info.version}\n"
                f"程序包：{info.app_name}\n"
                f"大小：{size}\n"
                f"{launcher_note}\n"
                f"更新说明：\n{notes}\n\n"
                "是否下载并更新？"):
            self._download_update(info)

    def _download_update(self, info):
        win = tk.Toplevel(self)
        win.title("下载更新")
        win.geometry("440x150")
        win.resizable(False, False)
        win.configure(bg=WHITE)
        win.transient(self)
        win.grab_set()
        tk.Label(win, text=f"正在下载 v{info.version}", bg=WHITE, fg=TEXT,
                 font=(FONT, 10, "bold")).pack(pady=(20, 8))
        bar = ttk.Progressbar(win, maximum=100, length=380)
        bar.pack(padx=24)
        status = tk.Label(win, text="0%", bg=WHITE, fg=SECONDARY, font=(FONT, 9))
        status.pack(pady=6)
        cancel = threading.Event()

        def close():
            cancel.set()
            try:
                win.destroy()
            except Exception:
                pass
        tk.Button(win, text="取消", bd=0, bg=BG, fg=SECONDARY, font=(FONT, 9),
                  cursor="hand2", padx=12, pady=3, command=close).pack(pady=(0, 8))
        win.protocol("WM_DELETE_WINDOW", close)

        def progress(percent):
            def apply():
                if not win.winfo_exists():
                    return
                bar.configure(value=percent)
                status.configure(text=f"{percent}%")
            try:
                self.after(0, apply)
            except Exception:
                pass

        def status_text(text):
            try:
                self.after(0, lambda: win.winfo_exists() and status.configure(text=text))
            except Exception:
                pass

        def work():
            try:
                if info.launcher_required:
                    app_path = update.download_app(
                        info, lambda p: progress(int(p * 0.7)), cancel)
                    status_text("正在下载启动器...")
                    launcher_path = update.download_launcher(
                        info, lambda p: progress(70 + int(p * 0.3)), cancel)
                else:
                    app_path = update.download_app(info, progress, cancel)
                    launcher_path = None
            except update.DownloadCancelled:
                self.after(0, lambda w=win: self._download_cancelled(w))
            except Exception as exc:
                self.after(0, lambda w=win, e=exc: self._download_failed(w, e))
            else:
                self.after(0, lambda w=win, a=app_path, l=launcher_path:
                           self._download_done(w, a, l))
        threading.Thread(target=work, daemon=True, name="UpdateDownload").start()

    def _download_cancelled(self, win):
        try:
            win.destroy()
        except Exception:
            pass
        self.lbl_update_status.configure(text="已取消下载", fg=HINT)

    def _download_failed(self, win, exc):
        try:
            win.destroy()
        except Exception:
            pass
        messagebox.showerror("下载更新失败", str(exc))
        self.lbl_update_status.configure(text="下载失败", fg=RED)

    def _download_done(self, win, app_path, launcher_path):
        try:
            win.destroy()
        except Exception:
            pass
        extra = "将同时更新启动器。\n" if launcher_path else ""
        if not messagebox.askyesno(
                "下载完成",
                "更新包已下载完成。\n" + extra +
                "是否立即关闭程序、替换并重启？"):
            self.lbl_update_status.configure(text="更新包已下载，可在下次启动前手动替换", fg=GOLD)
            return
        if not update.can_self_update():
            messagebox.showinfo("软件更新", "当前不是启动器运行模式，无法自动替换。")
            return
        try:
            update.apply_update_and_restart(
                Path(app_path),
                Path(launcher_path) if launcher_path else None,
                os.getpid())
        except Exception as exc:
            messagebox.showerror("启动更新失败", str(exc))
            return
        self.destroy()
        self.app.on_quit()

    def _section(self, parent, title):
        tk.Label(parent, text=title, bg=BG, fg=HINT, font=(FONT, 9, "bold"),
                 anchor="w").pack(fill=tk.X, padx=16, pady=(14, 4))

    def _box(self, parent):
        box = tk.Frame(parent, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        box.pack(fill=tk.X, padx=16)
        return box

    def _check_row(self, parent, text, var):
        row = tk.Frame(parent, bg=WHITE)
        row.pack(fill=tk.X, padx=14, pady=4)
        tk.Checkbutton(row, text=text, variable=var, bg=WHITE, fg=TEXT,
                       font=(FONT, 9), anchor="w", activebackground=WHITE,
                       selectcolor=WHITE, bd=0, highlightthickness=0).pack(anchor="w")

    def _spin_row(self, parent, text, var, lo, hi):
        row = tk.Frame(parent, bg=WHITE)
        row.pack(fill=tk.X, padx=14, pady=4)
        tk.Label(row, text=text, bg=WHITE, fg=TEXT, font=(FONT, 9),
                 width=30, anchor="w").pack(side=tk.LEFT)
        tk.Spinbox(row, from_=lo, to=hi, textvariable=var, width=8,
                   font=(FONT, 9), bd=1, relief=tk.SOLID).pack(side=tk.LEFT)

    def _entry_row(self, parent, text, var, show=None):
        row = tk.Frame(parent, bg=WHITE)
        row.pack(fill=tk.X, padx=14, pady=4)
        tk.Label(row, text=text, bg=WHITE, fg=TEXT, font=(FONT, 9),
                 width=12, anchor="w").pack(side=tk.LEFT)
        tk.Entry(row, textvariable=var, show=show, font=(FONT, 9), bd=1,
                 relief=tk.SOLID).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=3)

    def test_email(self):
        self.lbl_test.configure(text="正在发送...", fg=SECONDARY)
        self._apply_fields(save=False)

        def done(ok, msg):
            self.after(0, lambda: self.lbl_test.configure(
                text=("发送成功" if ok else "失败：" + msg[:50]),
                fg=GREEN if ok else RED))
        notify.send_email_async(self.cfg,
                                "4s活动监控测试邮件",
                                "这是一封来自 4s活动监控电脑端的测试邮件。",
                                "<p>这是一封来自 <b>4s活动监控电脑端</b> 的测试邮件。</p>",
                                done)

    def _apply_fields(self, save=True):
        try:
            interval = max(1, min(1440, int(self.var_interval.get())))
        except Exception:
            interval = 5
        try:
            start = max(0, min(23, int(self.var_start.get())))
        except Exception:
            start = 0
        try:
            end = max(0, min(24, int(self.var_end.get())))
        except Exception:
            end = 24
        try:
            port = int(self.var_port.get())
        except Exception:
            port = 465
        self.cfg.update({
            "interval_min": interval,
            "scan_start_hour": start,
            "scan_end_hour": end,
            "monitor_enabled": self.var_monitor.get(),
            "enrich_details": self.var_enrich.get(),
            "toast_enabled": self.var_toast.get(),
            "toast_suppress_fullscreen": self.var_suppress.get(),
            "notify_status_change": self.var_status.get(),
            "email_enabled": self.var_email.get(),
            "smtp_host": self.var_host.get().strip(),
            "smtp_port": port,
            "smtp_user": self.var_user.get().strip(),
            "email_to": self.var_to.get().strip(),
            "minimize_to_tray": self.var_tray.get(),
            "start_with_windows": self.var_auto.get(),
        }, save=save)
        code = self.var_code.get()
        if save:
            self.cfg.smtp_code = code
        else:
            self.cfg.set_smtp_code_memory(code)
        return True

    def save(self):
        self._apply_fields(save=True)
        from winutil import set_autostart
        set_autostart(self.cfg.get("start_with_windows", False))
        self.destroy()
        self.app.apply_settings()
        messagebox.showinfo("设置", "设置已保存，监控将按新配置运行。")
