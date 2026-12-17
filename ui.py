"""Tkinter 桌面界面：活动列表、账号、设置、登录/验证码、详情。"""
from __future__ import annotations

import io
import json
import logging
import os
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk
from typing import Callable, Optional

from PIL import Image, ImageTk

import background as bgmod
import notify
import themes
import update
from authwatch import SessionWatcher
from client import PlatformClient
from config import APP_DIR, DEFAULT_CONFIG, Config
from monitor import Monitor
from paths import launcher_version
from version import APP_VERSION
from widgets import (FONT, PillTab, RoundedButton, ToastBanner, ToggleSwitch,
                     anim_config, fade_in, mix_color, set_animation_config)

log = logging.getLogger("4sAutoNotice")

PRIMARY = "#245FE6"
PRIMARY_DARK = "#1A4FC7"
PRIMARY_SOFT = "#EEF4FF"
BG = "#F5F7FA"
WHITE = "#FFFFFF"
TEXT = "#1A1A1A"
SECONDARY = "#666666"
HINT = "#999999"
GOLD = "#E6A817"
GREEN = "#16A085"
RED = "#E74C3C"
BORDER = "#EBEEF5"
CARD_HOVER = "#F7FAFF"
PLATFORM_HOME_URL = "https://study.nsu.edu.cn/index"
PLATFORM_ACHIEVEMENT_URL = "https://study.nsu.edu.cn/qualityActive/myAchievement"
SOFT_BTN = "#EEF1F6"
SOFT_BTN_HOVER = "#E2E7F0"
HEADER_BTN = "#3B74F0"
HEADER_BTN_HOVER = "#5588F5"
HEADER_DARK = "#1A4FC7"
HEADER_DARK_HOVER = "#153FA6"
HEADER_FG = "#FFFFFF"
HEADER_SUB = "#D6E3FF"


def apply_theme(key: str) -> str:
    """切换界面配色（更新模块级颜色变量，需在重建界面前调用）。"""
    global PRIMARY, PRIMARY_DARK, PRIMARY_SOFT, BG, WHITE, TEXT, SECONDARY, HINT
    global GOLD, GREEN, RED, BORDER, CARD_HOVER, SOFT_BTN, SOFT_BTN_HOVER
    global HEADER_BTN, HEADER_BTN_HOVER, HEADER_DARK, HEADER_DARK_HOVER, HEADER_FG, HEADER_SUB
    key = themes.set_theme(key)
    pal = themes.palette(key)
    PRIMARY = pal["primary"]
    PRIMARY_DARK = pal["primary_dark"]
    PRIMARY_SOFT = pal["primary_soft"]
    BG = pal["bg"]
    WHITE = pal["card"]
    TEXT = pal["text"]
    SECONDARY = pal["secondary"]
    HINT = pal["hint"]
    GOLD = pal["gold"]
    GREEN = pal["green"]
    RED = pal["red"]
    BORDER = pal["border"]
    CARD_HOVER = pal["hover"]
    SOFT_BTN = pal["soft_btn"]
    SOFT_BTN_HOVER = pal["soft_btn_hover"]
    HEADER_BTN = mix_color(PRIMARY, "#FFFFFF", 0.16)
    HEADER_BTN_HOVER = mix_color(PRIMARY, "#FFFFFF", 0.30)
    HEADER_DARK = pal["primary_dark"]
    HEADER_DARK_HOVER = mix_color(PRIMARY_DARK, "#000000", 0.18)
    HEADER_FG = pal["header_fg"]
    HEADER_SUB = pal["header_sub"]
    return key

SORT_LABELS = ["活动开始时间（早→晚）", "活动开始时间（晚→早）",
               "发布时间（新→旧）", "发布时间（旧→新）"]
FILTERS = ["全部", "未报名", "已报名", "审核中", "报名失败", "取消报名"]
STATUS_COLORS = {"4": GOLD, "0": "#4A90E2", "1": GREEN, "2": RED, "3": HINT}
STATUS_BG = {"4": "#FFF8E6", "0": "#EAF3FF", "1": "#E8F8F4", "2": "#FDECEC", "3": "#F2F3F5"}


def _fmt_ts(ts) -> str:
    try:
        if not ts:
            return "—"
        return datetime.fromtimestamp(int(ts)).strftime("%m-%d %H:%M")
    except Exception:
        return "—"


def center_window(win: tk.Toplevel, parent: tk.Misc,
                  width: int = 0, height: int = 0):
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


def _load_icon(size: Optional[int] = None):
    try:
        if Path(notify.ICON_PATH).exists():
            img = Image.open(notify.ICON_PATH)
            if size:
                img = img.resize((size, size), Image.LANCZOS)
            return ImageTk.PhotoImage(img)
    except Exception:
        pass
    return None


class MainWindow:
    def __init__(self, root: tk.Tk, cfg: Config, client: PlatformClient,
                 monitor: Monitor, on_quit: Callable[[], None]):
        self.root = root
        self.cfg = cfg
        self.client = client
        self.monitor = monitor
        self.on_quit_callback = on_quit
        self.theme_key = apply_theme(cfg.get("theme", "classic"))
        set_animation_config(cfg.get("anim_enabled", True),
                             cfg.get("anim_type", "slide"),
                             cfg.get("anim_duration", 180))
        self.watcher = SessionWatcher(cfg, client)
        self.watcher.on_change = self.on_auth_change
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
        self.account_dialog = None
        self.settings_dialog = None

        self._refreshing = False
        self._search_after = None
        self._last_render_key = None
        self._next_scan = 0
        self._monitor_status = "未启动"
        self._email_status = "未发送"
        self._pulse = False
        self.current_page = "monitor"
        self._web_mode = "portal"
        self._web_current_url = PLATFORM_HOME_URL
        self._web_target_url = PLATFORM_HOME_URL
        self.web_widget = None
        self.web_core = None
        self._web_core_ready = False
        self._web_loaded_ok = False
        self._web_failed_state = False
        self._web_init_started = 0.0
        self._web_nav_started = 0.0
        self._web_last_src = ""
        self._bg_key = "#010203"
        self._bg_window = None
        self._bg_canvas = None
        self._bg_item = None
        self._bg_photo = None
        self._bg_active = False
        self._bg_applied_size = (0, 0)
        self._bg_job = None
        self._bg_seq = 0
        self._bg_parallax_job = None
        self._bg_sync_job = None
        self._bg_scope_applied = None
        self._bg_last_offset = (0.5, 0.5)
        self._bg_sig = self._background_signature()
        self._page_anim_job = None
        self._anim_page = None
        self._auth_state = ("valid" if cfg.logged_in and not cfg.session_expired
                            else ("expired" if cfg.session_expired else "logged_out"))

        monitor.on_scan = self.on_scan
        monitor.on_item_update = self.on_item_update
        monitor.on_enrich_done = self.on_enrich_done
        monitor.on_state = self.on_state
        monitor.on_email = self.on_email

        self._build()
        self.toast = ToastBanner(root)
        self._init_background()
        if not self.items:
            self.show_empty("加载中...")
        self._pump()
        self._tick()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._startup()

    # ============================================================ layout
    def _build(self):
        self.root.title("4S 活动监控 - 电脑端")
        self.root.geometry("1120x800")
        self.root.minsize(920, 620)
        self.root.configure(bg=BG)
        try:
            self.root.iconbitmap(str(notify.ICON_PATH))
        except Exception:
            pass
        self.root.bind("<FocusIn>", lambda _e: self.watcher.wake(), add="+")
        self.root.bind("<Configure>", self._on_root_configure_bg, add="+")

        # 顶栏
        header = tk.Frame(self.root, bg=PRIMARY, height=76)
        header.pack(fill=tk.X)
        header.pack_propagate(False)
        self._header_icon = _load_icon(34)
        icon_box = tk.Frame(header, bg=PRIMARY)
        icon_box.pack(side=tk.LEFT, padx=(20, 10))
        if self._header_icon:
            tk.Label(icon_box, image=self._header_icon, bg=PRIMARY).pack()
        title_box = tk.Frame(header, bg=PRIMARY)
        title_box.pack(side=tk.LEFT)
        tk.Label(title_box, text="4S 活动监控", bg=PRIMARY, fg="white",
                 font=(FONT, 17, "bold")).pack(anchor="w")
        self.lbl_header_sub = tk.Label(title_box, text="电脑端 · 正在启动",
                                       bg=PRIMARY, fg="#D6E3FF", font=(FONT, 9))
        self.lbl_header_sub.pack(anchor="w")

        self.btn_exit = RoundedButton(header, "退出", self.on_quit, width=68, height=34,
                                      bg=PRIMARY_DARK, fg="#FFFFFF", hover_bg=HEADER_DARK_HOVER,
                                      parent_bg=PRIMARY, font=(FONT, 9), radius=17)
        self.btn_exit.pack(side=tk.RIGHT, padx=(4, 18))
        self.btn_settings = RoundedButton(header, "设置", self.open_settings, width=80,
                                          height=34, bg=HEADER_BTN, fg="#FFFFFF",
                                          hover_bg=HEADER_BTN_HOVER, parent_bg=PRIMARY,
                                          font=(FONT, 9), radius=17)
        self.btn_settings.pack(side=tk.RIGHT, padx=4)
        self.btn_account = RoundedButton(header, "账号", self.open_account, width=80,
                                         height=34, bg=HEADER_BTN, fg="#FFFFFF",
                                         hover_bg=HEADER_BTN_HOVER, parent_bg=PRIMARY,
                                         font=(FONT, 9), radius=17)
        self.btn_account.pack(side=tk.RIGHT, padx=4)
        self.btn_refresh = RoundedButton(header, "刷新", self.on_refresh_clicked, width=116,
                                         height=34, bg=HEADER_BTN, fg="#FFFFFF",
                                         hover_bg=HEADER_BTN_HOVER, parent_bg=PRIMARY,
                                         font=(FONT, 9, "bold"), radius=17)
        self.btn_refresh.pack(side=tk.RIGHT, padx=4)

        # 主页面顶部切换：活动监控 / 我的成就 / 平台首页
        nav = tk.Frame(self.root, bg=WHITE, height=46,
                       highlightbackground=BORDER, highlightthickness=1)
        nav.pack(fill=tk.X)
        nav.pack_propagate(False)
        self.page_tabs = {}
        for idx, (key, label) in enumerate((("monitor", "活动监控"),
                                            ("achievement", "我的成就"),
                                            ("portal", "平台首页"))):
            tab = PillTab(nav, label, lambda _t, k=key: self.switch_page(k),
                          parent_bg=WHITE, width=116, height=34)
            tab.pack(side=tk.LEFT, padx=(14 if idx == 0 else 4, 0), pady=5)
            self.page_tabs[key] = tab

        # 底部状态栏（先于页面容器 pack）
        footer = tk.Frame(self.root, bg=WHITE, height=40,
                          highlightbackground=BORDER, highlightthickness=1)
        footer.pack(fill=tk.X, side=tk.BOTTOM)
        footer.pack_propagate(False)
        self.lbl_footer = tk.Label(footer, text="监控未启动", bg=WHITE, fg=SECONDARY,
                                   font=(FONT, 9), anchor="w")
        self.lbl_footer.pack(side=tk.LEFT, padx=16)
        tk.Label(footer, text=f"v{APP_VERSION} · 右键托盘可后台运行", bg=WHITE,
                 fg=HINT, font=(FONT, 8)).pack(side=tk.RIGHT, padx=16)

        # 页面容器
        self.page_host = tk.Frame(self.root, bg=BG)
        self.page_host.pack(fill=tk.BOTH, expand=True)
        self.monitor_page = tk.Frame(self.page_host, bg=BG)
        self.monitor_page.pack(fill=tk.BOTH, expand=True)
        self.web_page = tk.Frame(self.page_host, bg=BG)

        # 登录失效/未登录横幅
        self.banner = tk.Frame(self.root, bg="#FDECEC")
        self.lbl_banner = tk.Label(self.banner, text="", bg="#FDECEC", fg="#C0392B",
                                   font=(FONT, 9), anchor="w")
        self.lbl_banner.pack(side=tk.LEFT, padx=(16, 10), pady=9, fill=tk.X, expand=True)
        self.btn_banner = RoundedButton(self.banner, "重新登录", self.open_login,
                                        width=96, height=30, bg=RED, fg="#FFFFFF",
                                        hover_bg="#C0392B", parent_bg="#FDECEC",
                                        font=(FONT, 9), radius=15)
        self.btn_banner.pack(side=tk.RIGHT, padx=(4, 12), pady=5)

        # 统计卡片
        self.stats_frame = tk.Frame(self.monitor_page, bg=BG)
        self.stats_frame.pack(fill=tk.X, padx=20, pady=(14, 6))
        for i in range(4):
            self.stats_frame.grid_columnconfigure(i, weight=1)
        self.lbl_stat_monitor, self.lbl_monitor_dot = self._stat_card(
            self.stats_frame, 0, "监控状态", "未启动", HINT)
        self.lbl_stat_last, _ = self._stat_card(self.stats_frame, 1, "上次扫描", "—", PRIMARY)
        self.lbl_stat_total, _ = self._stat_card(self.stats_frame, 2, "活动总数", "0 条", GREEN)
        self.lbl_stat_email, _ = self._stat_card(self.stats_frame, 3, "邮件通知", "—", GOLD)

        # 工具栏
        toolbar = tk.Frame(self.monitor_page, bg=WHITE, highlightbackground=BORDER,
                           highlightthickness=1)
        toolbar.pack(fill=tk.X, padx=20, pady=(6, 0))
        filter_row = tk.Frame(toolbar, bg=WHITE)
        filter_row.pack(fill=tk.X, padx=12, pady=(10, 4))
        self.filter_tabs = {}
        for name in FILTERS:
            tab = PillTab(filter_row, name, self.set_filter, parent_bg=WHITE)
            tab.pack(side=tk.LEFT, padx=(0, 4))
            self.filter_tabs[name] = tab

        search_box = tk.Frame(filter_row, bg=WHITE, highlightbackground=BORDER,
                              highlightthickness=1)
        search_box.pack(side=tk.RIGHT, padx=(10, 0))
        tk.Label(search_box, text="搜索", bg=WHITE, fg=HINT, font=(FONT, 9)).pack(
            side=tk.LEFT, padx=(8, 4))
        self.var_search = tk.StringVar(value="")
        search_entry = tk.Entry(search_box, textvariable=self.var_search, bd=0,
                                relief=tk.FLAT, font=(FONT, 9), fg=TEXT,
                                bg=WHITE, width=20, highlightthickness=0)
        search_entry.pack(side=tk.LEFT, ipady=5)
        search_entry.bind("<KeyRelease>", self._search_changed)
        clear = tk.Label(search_box, text="×", bg=WHITE, fg=HINT, cursor="hand2",
                         font=(FONT, 11), padx=6)
        clear.pack(side=tk.LEFT)
        clear.bind("<Button-1>", lambda _e: (self.var_search.set(""), self._search_changed()))

        sort_row = tk.Frame(toolbar, bg=WHITE)
        sort_row.pack(fill=tk.X, padx=14, pady=(2, 10))
        self.lbl_count = tk.Label(sort_row, text="共 0 条", bg=WHITE, fg=HINT,
                                  font=(FONT, 9))
        self.lbl_count.pack(side=tk.LEFT)
        sort_right = tk.Frame(sort_row, bg=WHITE)
        sort_right.pack(side=tk.RIGHT)
        tk.Label(sort_right, text="主排序", bg=WHITE, fg=HINT,
                 font=(FONT, 9)).pack(side=tk.LEFT)
        self.cmb_primary = ttk.Combobox(sort_right, values=SORT_LABELS, width=19,
                                        state="readonly", font=(FONT, 9))
        self.cmb_primary.pack(side=tk.LEFT, padx=(4, 12))
        self.cmb_primary.current(max(0, min(3, self.sort_primary)))
        self.cmb_primary.bind("<<ComboboxSelected>>", lambda e: self._sort_changed())
        tk.Label(sort_right, text="次排序", bg=WHITE, fg=HINT,
                 font=(FONT, 9)).pack(side=tk.LEFT)
        self.cmb_secondary = ttk.Combobox(sort_right, values=SORT_LABELS, width=19,
                                          state="readonly", font=(FONT, 9))
        self.cmb_secondary.pack(side=tk.LEFT, padx=(4, 0))
        self.cmb_secondary.current(max(0, min(3, self.sort_secondary)))
        self.cmb_secondary.bind("<<ComboboxSelected>>", lambda e: self._sort_changed())

        # 活动列表
        body = tk.Frame(self.monitor_page, bg=BG)
        body.pack(fill=tk.BOTH, expand=True, padx=20, pady=(10, 10))
        self.canvas = tk.Canvas(body, bg=BG, highlightthickness=0)
        self._list_scroll = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self._on_canvas_yscroll)
        self._list_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)
        self._canvas_items = []
        self._empty_item = None
        self._content_height = 0
        self._bg_canvas_item = None
        self._bg_photo = None
        self.show_empty("加载中...")
        self._update_filter_buttons()
        self._build_web_page()
        self._update_page_tabs()

    # ============================================================ background / animation
    def _background_signature(self):
        keys = ("background_image", "background_mode", "background_blur",
                "background_overlay", "background_scope", "background_color",
                "background_gradient_start", "background_gradient_end",
                "background_tone", "theme")
        return tuple(self.cfg.get(k) for k in keys)

    def _has_background(self):
        if self.cfg.get("background_mode", "cover") in ("solid", "gradient"):
            return True
        return bool(self.cfg.get("background_image"))

    def _bg_scope_visible(self):
        if self.cfg.get("background_scope", "global") == "monitor" and self.current_page != "monitor":
            return False
        return True

    def _init_background(self):
        if not self._has_background():
            self._disable_background()
            return
        self._bg_active = True
        self._bg_applied_size = (0, 0)
        self._bg_scope_applied = None
        self._apply_bg_transparency(True)
        self.root.after(60, self._ensure_bg_window)
        self.root.after(180, self._sync_bg_window)
        self._bg_sync_tick()

    def _ensure_bg_window(self):
        if not self._bg_active:
            return
        if self._bg_window is None:
            try:
                win = tk.Toplevel(self.root)
                win.withdraw()
                win.overrideredirect(True)
                win.configure(bg="#000000")
                canvas = tk.Canvas(win, highlightthickness=0, bg="#000000")
                canvas.pack(fill=tk.BOTH, expand=True)
                canvas.bind("<MouseWheel>", self._on_mousewheel)
                canvas.bind("<Motion>", self._on_root_motion_bg)
                canvas.bind("<Button-1>", lambda e: self.root.focus_force())
                self._bg_window = win
                self._bg_canvas = canvas
            except Exception:
                self._bg_window = None
                self._bg_canvas = None
                return
        self._sync_bg_window()

    def _disable_background(self):
        self._bg_active = False
        self._bg_seq += 1
        if self._bg_job:
            try:
                self.root.after_cancel(self._bg_job)
            except Exception:
                pass
            self._bg_job = None
        if self._bg_sync_job:
            try:
                self.root.after_cancel(self._bg_sync_job)
            except Exception:
                pass
            self._bg_sync_job = None
        if self._bg_window is not None:
            try:
                self._bg_window.destroy()
            except Exception:
                pass
        self._bg_window = None
        self._bg_canvas = None
        self._bg_canvas_item = None
        self._bg_photo = None
        self._bg_applied_size = (0, 0)
        self._apply_bg_transparency(False)

    def _apply_bg_transparency(self, enabled: bool):
        key = self._bg_key if enabled else BG
        try:
            self.root.configure(bg=key)
        except Exception:
            pass
        for name in ("page_host", "monitor_page", "stats_frame", "web_page", "canvas"):
            w = getattr(self, name, None)
            if w is not None:
                try:
                    w.configure(bg=key)
                except Exception:
                    pass
        if hasattr(self, "canvas"):
            try:
                self.canvas.master.configure(bg=key)
            except Exception:
                pass
        try:
            self.root.attributes("-transparentcolor", self._bg_key if enabled else "")
        except Exception:
            pass
        self._bg_scope_applied = enabled

    def _hide_bg_window(self):
        if self._bg_window is not None:
            try:
                self._bg_window.withdraw()
            except Exception:
                pass

    def _refresh_bg_scope(self):
        if not self._bg_active:
            return
        visible = self._bg_scope_visible()
        want = bool(visible)
        if self._bg_scope_applied != want:
            self._apply_bg_transparency(want)
        if not want:
            self._hide_bg_window()
        else:
            self.root.after(20, self._sync_bg_window)
            self._schedule_bg_render(60)

    def _bg_root_geometry(self):
        return (self.root.winfo_rootx(), self.root.winfo_rooty(),
                max(1, self.root.winfo_width()), max(1, self.root.winfo_height()))

    def _sync_bg_window(self):
        if not self._bg_active:
            return
        try:
            visible = (self.root.state() not in ("withdrawn", "iconic")
                       and bool(self.root.winfo_viewable()) and self._bg_scope_visible())
            if not visible:
                if self._bg_scope_applied and not self._bg_scope_visible():
                    self._apply_bg_transparency(False)
                self._hide_bg_window()
                return
            if self._bg_window is None:
                return
            if self._bg_scope_applied is not True:
                self._apply_bg_transparency(True)
            x, y, w, h = self._bg_root_geometry()
            was_hidden = self._bg_window.state() == "withdrawn"
            if was_hidden:
                self._bg_window.deiconify()
            geo = f"{w}x{h}+{x}+{y}"
            self._bg_window.geometry(geo)
            if was_hidden:
                # overrideredirect 窗口 deiconify 后立即设置的位置可能被忽略，补一次
                self.root.after(20, lambda g=geo: self._bg_window is not None and self._bg_window.geometry(g))
            self._bg_window.lower(self.root)
            if (w, h) != self._bg_applied_size:
                self._schedule_bg_render(140)
        except Exception:
            pass

    def _bg_sync_tick(self):
        self._bg_sync_job = None
        if not self._bg_active:
            return
        try:
            self._sync_bg_window()
            self._bg_sync_job = self.root.after(280, self._bg_sync_tick)
        except Exception:
            pass

    def _on_root_configure_bg(self, event=None):
        if not self._bg_active:
            return
        try:
            self.root.after(10, self._sync_bg_window)
        except Exception:
            pass

    def _on_root_motion_bg(self, event):
        if (not self._bg_active or self.cfg.get("background_mode") != "parallax"
                or self.current_page != "monitor"):
            return
        try:
            w = max(1, self.root.winfo_width())
            h = max(1, self.root.winfo_height())
            ox = max(0.0, min(1.0, event.x / w))
            oy = max(0.0, min(1.0, event.y / h))
            q = (round(ox * 20) / 20.0, round(oy * 20) / 20.0)
            if q == self._bg_last_offset:
                return
            self._bg_last_offset = q
            if self._bg_parallax_job:
                try:
                    self.root.after_cancel(self._bg_parallax_job)
                except Exception:
                    pass
            self._bg_parallax_job = self.root.after(70, lambda: self._schedule_bg_render(0))
        except Exception:
            pass

    def _schedule_bg_render(self, delay=120):
        if not self._bg_active:
            return
        if self._bg_job:
            try:
                self.root.after_cancel(self._bg_job)
            except Exception:
                pass
        self._bg_job = self.root.after(max(0, int(delay)), self._start_bg_render)

    def _start_bg_render(self):
        self._bg_job = None
        if not self._bg_active or self._bg_window is None:
            return
        try:
            if self.root.state() in ("withdrawn", "iconic") or not self.root.winfo_viewable():
                return
            w = max(2, self.root.winfo_width())
            h = max(2, self.root.winfo_height())
            if w < 50 or h < 50:
                self._bg_job = self.root.after(150, self._start_bg_render)
                return
        except Exception:
            return
        self._bg_seq += 1
        seq = self._bg_seq
        cfg = self.cfg
        mode = cfg.get("background_mode", "cover")
        rel = cfg.get("background_image", "")
        blur = float(cfg.get("background_blur", 0) or 0)
        overlay = int(cfg.get("background_overlay", 35) or 0)
        tone = float(cfg.get("background_tone", 0.0) or 0.0)
        pal = themes.palette(self.theme_key)
        overlay_color = pal["bg"]
        bg_color = cfg.get("background_color", pal["bg"])
        g1 = cfg.get("background_gradient_start", pal["primary"])
        g2 = cfg.get("background_gradient_end", "#7B61FF")
        offset = self._bg_last_offset if mode == "parallax" else (0.5, 0.5)
        size = (w, h)

        def work():
            try:
                base = None
                if rel and mode not in ("solid", "gradient"):
                    base = bgmod.load_base(rel, APP_DIR)
                    if base is None:
                        self.queue.put(("bg_fail", (seq, "背景图丢失或损坏，已回退默认背景")))
                        return
                img = bgmod.render_background(
                    base, size, mode=mode, blur=blur, overlay=overlay,
                    overlay_color=overlay_color, bg_color=bg_color,
                    grad_start=g1, grad_end=g2, offset=offset, tone=tone)
                self.queue.put(("bg_done", (seq, img, size)))
            except Exception as exc:
                log.warning("背景渲染失败：%s", exc)
                self.queue.put(("bg_fail", (seq, "背景渲染失败，已回退默认背景")))
        threading.Thread(target=work, daemon=True, name="BgRender").start()

    def _bg_render_done(self, seq, img, size):
        if seq != self._bg_seq or not self._bg_active or self._bg_canvas is None:
            return
        try:
            from PIL import ImageTk
            photo = ImageTk.PhotoImage(img)
            self._bg_photo = photo
            canvas = self._bg_canvas
            canvas.delete("all")
            self._bg_canvas_item = canvas.create_image(0, 0, anchor="nw", image=photo)
            self._bg_applied_size = size
        except Exception as exc:
            log.warning("背景显示失败：%s", exc)

    def _bg_render_failed(self, seq, message):
        if seq != self._bg_seq:
            return
        log.warning(message)
        try:
            self.toast.show(message, "warning", 3200)
        except Exception:
            pass
        self._disable_background()

    def _page_bg_color(self):
        return self._bg_key if (self._bg_active and self._bg_scope_applied) else BG

    def _cancel_page_animation(self):
        if self._page_anim_job:
            try:
                self.root.after_cancel(self._page_anim_job)
            except Exception:
                pass
            self._page_anim_job = None
        veil = getattr(self, "_anim_veil", None)
        if veil is not None:
            try:
                veil.destroy()
            except Exception:
                pass
            self._anim_veil = None
        if self._anim_page is not None:
            page = self._anim_page
            self._anim_page = None
            try:
                page.place_forget()
            except Exception:
                pass
            try:
                if page.winfo_manager() != "pack":
                    page.pack(fill=tk.BOTH, expand=True)
            except Exception:
                pass

    def _animate_page_in(self, page):
        """页面切换动画：全程不透明，不使用窗口透明度，避免透出桌面。"""
        anim = anim_config()
        if not anim.get("enabled", True):
            return
        typ = anim.get("type", "slide")
        if typ == "none":
            return
        dur = max(60, int(anim.get("duration", 180)))
        do_slide = typ in ("slide", "both")
        do_veil = typ in ("fade", "both")
        self._anim_veil = None
        if do_veil:
            try:
                veil = tk.Frame(self.page_host, bg=BG)
                veil.place(x=0, y=0, relwidth=1, relheight=1)
                veil.lift()
                self._anim_veil = veil
            except Exception:
                veil = None
                self._anim_veil = None
            steps_v = max(5, dur // 16)

            def step_veil(i=1):
                self._page_anim_job = None
                try:
                    if veil is None or not veil.winfo_exists():
                        return
                    t = i / steps_v
                    ease = 1 - (1 - t) ** 3
                    # 不透明遮罩从下往上收起，露出页面，过程中不会露出桌面
                    veil.place_configure(y=int(-self.page_host.winfo_height() * ease))
                except Exception:
                    pass
                if i < steps_v:
                    self._page_anim_job = self.root.after(max(8, dur // steps_v), lambda: step_veil(i + 1))
                else:
                    try:
                        if veil is not None:
                            veil.destroy()
                    except Exception:
                        pass
                    self._anim_veil = None
                    if page is getattr(self, "monitor_page", None):
                        self.root.after_idle(self._reset_scroll_top)
            step_veil(1)
        if not do_slide:
            return
        offset0 = max(8, min(26, dur // 8))
        self._anim_page = page
        try:
            page.pack_forget()
            page.place(x=0, y=offset0, relwidth=1, relheight=1)
            if do_veil and self._anim_veil is not None:
                self._anim_veil.lift()
        except Exception:
            self._anim_page = None
            return
        steps = max(5, dur // 14)

        def step(i=1):
            self._page_anim_job = None
            try:
                t = i / steps
                ease = 1 - (1 - t) ** 3
                page.place_configure(y=int(offset0 * (1 - ease)))
            except Exception:
                pass
            if i < steps:
                self._page_anim_job = self.root.after(max(8, dur // steps), lambda: step(i + 1))
            else:
                try:
                    page.place_forget()
                    page.pack(fill=tk.BOTH, expand=True)
                except Exception:
                    pass
                self._anim_page = None
                if page is getattr(self, "monitor_page", None):
                    self.root.after_idle(self._reset_scroll_top)
        step(1)

    def rebuild_ui(self):
        """主题/背景/动画设置变化后重建主界面，保留正在运行的后台线程与队列。"""
        self._cancel_page_animation()
        old_page = self.current_page
        self._bg_seq += 1
        self._bg_active = False
        if self._bg_job:
            try:
                self.root.after_cancel(self._bg_job)
            except Exception:
                pass
            self._bg_job = None
        if self._bg_sync_job:
            try:
                self.root.after_cancel(self._bg_sync_job)
            except Exception:
                pass
            self._bg_sync_job = None
        if self._bg_parallax_job:
            try:
                self.root.after_cancel(self._bg_parallax_job)
            except Exception:
                pass
            self._bg_parallax_job = None
        self._bg_scope_applied = None
        if self._bg_window is not None:
            try:
                self._bg_window.destroy()
            except Exception:
                pass
        self._bg_window = None
        self._bg_canvas = None
        self._bg_photo = None
        self._bg_item = None
        self._bg_canvas_item = None
        self._canvas_items = []
        self._canvas_windows = []
        self._empty_item = None
        self._content_height = 0
        try:
            self.root.attributes("-transparentcolor", "")
            self.root.attributes("-alpha", 1.0)
        except Exception:
            pass
        for child in list(self.root.winfo_children()):
            try:
                child.destroy()
            except Exception:
                pass
        self.page_tabs = {}
        self.filter_tabs = {}
        self.cards = {}
        self.web_widget = None
        self.web_core = None
        self._web_core_ready = False
        self._web_loaded_ok = False
        self._web_failed_state = False
        self._web_last_src = ""
        self.root.configure(bg=BG)
        self._build()
        self.toast = ToastBanner(self.root)
        self._init_background()
        self._apply_auth_ui(self._auth_state, notify_change=False)
        self._refresh_stats()
        self._update_filter_buttons()
        self._update_page_tabs()
        self.render(force=True)
        if old_page != "monitor":
            self.current_page = "monitor"
            self.switch_page(old_page)

    # ============================================================ top pages
    def _update_page_tabs(self):
        for key, tab in self.page_tabs.items():
            tab.set_selected(key == self.current_page)

    def _build_web_page(self):
        bar = tk.Frame(self.web_page, bg=WHITE, highlightbackground=BORDER,
                       highlightthickness=1)
        bar.pack(fill=tk.X, padx=20, pady=(10, 0))
        btn_style = dict(height=30, radius=15, bg=SOFT_BTN, fg=TEXT,
                         hover_bg=SOFT_BTN_HOVER, parent_bg=WHITE, font=(FONT, 10))
        RoundedButton(bar, "←", self._web_go_back, width=36, **btn_style).pack(
            side=tk.LEFT, padx=(10, 4), pady=8)
        RoundedButton(bar, "→", self._web_go_forward, width=36, **btn_style).pack(
            side=tk.LEFT, padx=4, pady=8)
        RoundedButton(bar, "刷新", self._web_reload, width=54, **btn_style).pack(
            side=tk.LEFT, padx=4, pady=8)
        self.lbl_web_title = tk.Label(bar, text="", bg=WHITE, fg=TEXT,
                                      font=(FONT, 10, "bold"))
        self.lbl_web_title.pack(side=tk.LEFT, padx=(10, 6))
        self.lbl_web_url = tk.Label(bar, text="", bg=WHITE, fg=SECONDARY,
                                    font=(FONT, 9), anchor="w")
        self.lbl_web_url.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        RoundedButton(bar, "浏览器备用打开", self._open_external_web,
                      width=108, height=30, radius=15, bg=SOFT_BTN, fg=SECONDARY,
                      hover_bg=SOFT_BTN_HOVER, parent_bg=WHITE,
                      font=(FONT, 8)).pack(side=tk.RIGHT, padx=(0, 10), pady=8)

        self.web_host = tk.Frame(self.web_page, bg=WHITE)
        self.web_host.pack(fill=tk.BOTH, expand=True, padx=20, pady=(0, 10))

        self.web_loading = tk.Frame(self.web_host, bg=WHITE)
        tk.Label(self.web_loading, text="正在加载平台页面...", bg=WHITE, fg=SECONDARY,
                 font=(FONT, 11)).pack(pady=(90, 8))
        self.lbl_web_status = tk.Label(self.web_loading, text="", bg=WHITE, fg=HINT,
                                       font=(FONT, 9), wraplength=760, justify="center")
        self.lbl_web_status.pack()
        self.web_loading.pack(fill=tk.BOTH, expand=True)

        self.web_fallback = tk.Frame(self.web_host, bg=WHITE)
        self.lbl_web_fallback = tk.Label(self.web_fallback, text="", bg=WHITE,
                                         fg=SECONDARY, font=(FONT, 10),
                                         justify="center", wraplength=760)
        self.lbl_web_fallback.pack(pady=(80, 14))
        row = tk.Frame(self.web_fallback, bg=WHITE)
        row.pack()
        RoundedButton(row, "重试内嵌加载", self._retry_embedded_web, width=140,
                      height=36, radius=18, bg=PRIMARY, fg="#FFFFFF",
                      hover_bg=PRIMARY_DARK, parent_bg=WHITE,
                      font=(FONT, 9, "bold")).pack(side=tk.LEFT, padx=6)
        RoundedButton(row, "在系统浏览器打开", self._open_external_web, width=150,
                      height=36, radius=18, bg=SOFT_BTN, fg=SECONDARY,
                      hover_bg=SOFT_BTN_HOVER, parent_bg=WHITE,
                      font=(FONT, 9)).pack(side=tk.LEFT, padx=6)

    def switch_page(self, key: str):
        if key not in self.page_tabs or key == self.current_page:
            return
        self._cancel_page_animation()
        self.current_page = key
        self._update_page_tabs()
        for page in (self.monitor_page, self.web_page):
            try:
                page.pack_forget()
                page.place_forget()
            except Exception:
                pass
        self._refresh_bg_scope()
        if key == "monitor":
            self.monitor_page.pack(fill=tk.BOTH, expand=True)
            self.btn_refresh.set_text("刷新")
            self._animate_page_in(self.monitor_page)
            self.root.after_idle(self._reset_scroll_top)
            if self.cfg.logged_in and not self.cfg.session_expired and not self.items:
                self.refresh()
        else:
            self.web_page.pack(fill=tk.BOTH, expand=True)
            self._show_web_entry(key)
            self._animate_page_in(self.web_page)
            self.btn_refresh.set_text("刷新")

    def _show_web_entry(self, key: str):
        if key == "achievement":
            title = "我的成就"
            url = PLATFORM_ACHIEVEMENT_URL
        else:
            title = "平台首页"
            url = PLATFORM_HOME_URL
        self._web_mode = key
        self._web_target_url = url
        self._web_current_url = url
        self._web_last_src = ""
        self.lbl_web_title.configure(text=title)
        self.lbl_web_url.configure(text=url)
        if self._web_failed_state:
            self._retry_embedded_web()
            return
        if self.web_widget is None:
            self._start_web_widget()
        elif self.web_core is not None:
            self._push_tokens_and_load(url)

    def _start_web_widget(self):
        self._web_failed_state = False
        self.web_fallback.pack_forget()
        self.web_loading.pack(fill=tk.BOTH, expand=True)
        self.lbl_web_status.configure(text="正在初始化内嵌浏览器 WebView2...")
        if self.web_widget is not None:
            try:
                self.web_widget.destroy()
            except Exception:
                pass
            self.web_widget = None
            self.web_core = None
        self._web_core_ready = False
        self._web_loaded_ok = False
        try:
            self.web_host.update_idletasks()
            self.root.update_idletasks()
        except Exception:
            pass
        try:
            from tkwebview2.tkwebview2 import WebView2, have_runtime
        except Exception as exc:
            log.exception("tkwebview2 导入失败")
            self._web_fail("内嵌浏览器组件加载失败：" + str(exc))
            return
        try:
            if not have_runtime():
                raise RuntimeError("missing runtime")
        except Exception:
            self._web_fail("未检测到 Microsoft Edge WebView2 Runtime，无法内嵌显示平台页面。")
            return
        try:
            width = max(500, self.web_host.winfo_width() or 900)
            height = max(360, self.web_host.winfo_height() or 520)
            wv = WebView2(self.web_host, width, height)
            wv.pack(fill=tk.BOTH, expand=True)
            self.web_widget = wv
            self._web_init_started = time.time()
            self.web_loading.pack_forget()
            self._poll_web_core()
        except Exception as exc:
            log.exception("WebView2 创建失败")
            self._web_fail("内嵌浏览器初始化失败：" + str(exc))

    def _poll_web_core(self):
        wv = self.web_widget
        if wv is None:
            return
        core = getattr(wv, "core", None)
        if core is not None and not self._web_core_ready:
            self._web_core_ready = True
            self.web_core = core
            try:
                core.AddScriptToExecuteOnDocumentCreatedAsync(self._build_token_js())
            except Exception:
                pass
            try:
                wv.event_new_window(self._on_web_new_window)
            except Exception:
                pass
            url = self._web_target_url
            self.root.after(200, lambda: self._push_tokens_and_load(url))
            self._poll_web_url()
            return
        if not self._web_core_ready and time.time() - self._web_init_started > 15:
            self._web_fail("内嵌浏览器初始化超时（WebView2 未响应）。")
            return
        if not self._web_core_ready:
            self.root.after(200, self._poll_web_core)

    def _push_tokens_and_load(self, url: str):
        core = self.web_core
        if core is None:
            return
        self._web_target_url = url
        self._web_current_url = url
        self._web_last_src = ""
        self._web_loaded_ok = False
        self._web_nav_started = time.time()
        self.lbl_web_url.configure(text=url)
        try:
            core.ExecuteScriptAsync(self._build_token_js())
        except Exception:
            pass
        self.root.after(120, lambda: self._navigate_web(url))

    def _navigate_web(self, url: str):
        wv = self.web_widget
        if wv is None:
            return
        try:
            self.lbl_web_status.configure(text="正在加载 " + url)
            wv.load_url(url)
        except Exception as exc:
            log.warning("WebView2 导航失败：%s", exc)

    def _poll_web_url(self):
        wv = self.web_widget
        if wv is None:
            return
        core = self.web_core
        if core is not None:
            try:
                src = str(core.Source or "")
            except Exception:
                src = ""
            if src.startswith("http"):
                self._web_loaded_ok = True
                if src != self._web_last_src:
                    self._web_last_src = src
                    self._web_current_url = src
                    try:
                        self.lbl_web_url.configure(text=src)
                    except Exception:
                        pass
                try:
                    self.web_loading.pack_forget()
                except Exception:
                    pass
            elif (not self._web_loaded_ok and self._web_nav_started
                  and time.time() - self._web_nav_started > 18):
                self._web_fail("内嵌页面加载超时，WebView2 没有响应。")
                return
        self.root.after(500, self._poll_web_url)

    def _on_web_new_window(self, sender, args):
        try:
            args.Handled = True
            uri = str(args.Uri)
            if uri.startswith("http"):
                self.root.after(0, lambda u=uri: self._push_tokens_and_load(u))
        except Exception:
            pass

    def _web_go_back(self):
        core = self.web_core
        if core is None:
            if self._web_failed_state:
                self._retry_embedded_web()
            return
        try:
            if core.CanGoBack:
                core.GoBack()
        except Exception:
            pass

    def _web_go_forward(self):
        core = self.web_core
        if core is None:
            return
        try:
            if core.CanGoForward:
                core.GoForward()
        except Exception:
            pass

    def _web_reload(self):
        if self.current_page == "monitor":
            return
        core = self.web_core
        if core is not None:
            try:
                core.Reload()
                return
            except Exception:
                pass
        if self._web_failed_state or self.web_widget is None:
            self._retry_embedded_web()
        else:
            self._push_tokens_and_load(self._web_target_url)

    def _web_fail(self, message: str):
        log.warning("内嵌平台页面失败：%s", message)
        self._web_failed_state = True
        try:
            self.web_loading.pack_forget()
        except Exception:
            pass
        if self.web_widget is not None:
            try:
                self.web_widget.destroy()
            except Exception:
                pass
        self.web_widget = None
        self.web_core = None
        self._web_core_ready = False
        try:
            self.lbl_web_fallback.configure(
                text=message + "\n\n可以点击“重试内嵌加载”；如果仍失败，再使用系统浏览器备用打开。")
            self.web_fallback.pack(fill=tk.BOTH, expand=True)
        except Exception:
            pass

    def _retry_embedded_web(self):
        self._web_failed_state = False
        try:
            self.web_fallback.pack_forget()
        except Exception:
            pass
        self._start_web_widget()

    def _open_external_web(self):
        target = self._web_current_url
        try:
            if self.web_core is not None:
                src = str(self.web_core.Source or "")
                if src.startswith("http"):
                    target = src
        except Exception:
            pass
        try:
            webbrowser.open(target, new=2)
            self.toast.show("已在系统浏览器打开（备用方式）", "info", 2200)
        except Exception:
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(target)
                self.toast.show("无法打开浏览器，链接已复制", "warning", 2600)
            except Exception:
                pass

    def _copy_web_url(self):
        target = self._web_current_url
        try:
            if self.web_core is not None:
                src = str(self.web_core.Source or "")
                if src.startswith("http"):
                    target = src
        except Exception:
            pass
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(target)
            self.toast.show("链接已复制", "success", 1800)
        except Exception:
            pass

    def _build_token_js(self) -> str:
        data = {
            "access": self.cfg.access_token,
            "refresh": self.cfg.refresh_token,
            "tenant": self.cfg.tenant_id,
            "tenantName": self.cfg.session.get("tenant_name", ""),
            "username": self.cfg.get("username") or self.cfg.session.get("username", ""),
        }
        payload = json.dumps(data, ensure_ascii=True)
        return ("(function(){var d=" + payload + ";"
                "function put(k,v){if(v===undefined||v===null||v==='')return;"
                "try{localStorage.setItem(k,JSON.stringify({c:Date.now(),e:4102444800000,v:JSON.stringify(String(v))}));}catch(e){}}"
                "try{put('ACCESS_TOKEN',d.access);put('REFRESH_TOKEN',d.refresh);"
                "put('TENANT_ID',d.tenant);put('TENANT_NAME',d.tenantName);put('userName',d.username);}catch(e){}"
                "return 'ok';})()")

    def on_refresh_clicked(self):
        if self.current_page != "monitor":
            self._web_reload()
            return
        self.refresh()

    def _stat_card(self, parent, column: int, title: str, value: str, color: str):
        card = tk.Frame(parent, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        card.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 12, 0))
        inner = tk.Frame(card, bg=WHITE)
        inner.pack(fill=tk.X, padx=14, pady=10)
        tk.Label(inner, text=title, bg=WHITE, fg=HINT, font=(FONT, 8)).pack(anchor="w")
        line = tk.Frame(inner, bg=WHITE)
        line.pack(fill=tk.X, pady=(3, 0))
        dot = tk.Label(line, text="●", bg=WHITE, fg=color, font=(FONT, 8))
        dot.pack(side=tk.LEFT, padx=(0, 5))
        val = tk.Label(line, text=value, bg=WHITE, fg=TEXT, font=(FONT, 11, "bold"))
        val.pack(side=tk.LEFT)
        return val, dot

    def _on_canvas_yscroll(self, first, last):
        try:
            self._list_scroll.set(first, last)
            if self._bg_canvas_item is not None:
                self.canvas.coords(self._bg_canvas_item, 0, self.canvas.canvasy(0))
        except Exception:
            pass

    def _sync_list_scrollregion(self):
        try:
            self.canvas.update_idletasks()
            cw = max(1, self.canvas.winfo_width())
            ch = max(1, self.canvas.winfo_height())
            content_h = getattr(self, "_content_height", 0) or 0
            self.canvas.configure(scrollregion=(0, 0, cw, max(content_h, ch)))
            if self._bg_canvas_item is not None:
                self.canvas.coords(self._bg_canvas_item, 0, self.canvas.canvasy(0))
        except Exception:
            pass

    def _reset_scroll_top(self):
        try:
            self._sync_list_scrollregion()
            self.canvas.yview_moveto(0.0)
            self.root.after_idle(self._sync_list_scrollregion)
        except Exception:
            pass

    def _on_canvas_configure(self, event):
        width = max(240, event.width - 36)
        for item in list(getattr(self, "_canvas_items", [])):
            try:
                self.canvas.itemconfigure(item, width=width)
            except Exception:
                pass
        if getattr(self, "_empty_item", None) is not None:
            try:
                self.canvas.coords(self._empty_item, event.width // 2,
                                   max(90, event.height // 2 - 40))
            except Exception:
                pass
        self._sync_list_scrollregion()
        try:
            if (self._content_height or 0) <= event.height:
                self.canvas.yview_moveto(0.0)
        except Exception:
            pass
        self.root.after_idle(self._reflow_card_heights)
        if self._bg_active:
            self._schedule_bg_render(140)

    def _on_mousewheel(self, event):
        try:
            if self.current_page != "monitor":
                return "break"
            delta = int(getattr(event, "delta", 0) or 0)
            if delta == 0:
                return "break"
            first, last = self.canvas.yview()
            if delta > 0 and first <= 0.0:
                return "break"
            if delta < 0 and last >= 1.0:
                return "break"
            step = -int(delta / 120)
            if step == 0:
                step = -1 if delta > 0 else 1
            self.canvas.yview_scroll(step, "units")
        except Exception:
            pass
        return "break"

    # ============================================================ startup / auth
    def _startup(self):
        self._apply_auth_ui(self._auth_state, notify_change=False)
        self.watcher.start()
        self._email_status = self._email_summary()
        self.lbl_stat_email.configure(text=self._email_status)
        if self.cfg.logged_in and not self.cfg.session_expired:
            self.monitor.start()
            self.watcher.wake()
            self.refresh()
        else:
            self.show_empty("请先登录" if not self.cfg.logged_in else "登录已失效，请重新登录")
            if not self.cfg.logged_in and not self.cfg.session_expired:
                self.root.after(350, self.open_login)
        self._set_footer("监控未启动")
        self.root.after(60, lambda: fade_in(self.root, 220))

    def _email_summary(self) -> str:
        if not self.cfg.get("email_enabled", True):
            return "已关闭"
        if not (self.cfg.smtp_code and str(self.cfg.get("smtp_user") or "").strip()):
            return "未配置授权码"
        return "已开启"

    def _set_footer(self, text: str, color: str = SECONDARY):
        self.lbl_footer.configure(text=text, fg=color)

    def _set_banner(self, state: str):
        if state == "valid":
            self.banner.pack_forget()
            self.btn_account.set_text("账号")
            if self.btn_account._width != 80:
                self.btn_account.set_width(80)
            self.btn_account.set_colors(bg=HEADER_BTN, hover_bg=HEADER_BTN_HOVER)
            return
        if state == "expired":
            self.banner.configure(bg="#FDECEC")
            self.lbl_banner.configure(
                text="登录已失效：账号可能已在其他设备登录，后台监控已暂停。",
                bg="#FDECEC", fg="#C0392B")
            self.btn_banner.configure(bg="#FDECEC")
            self.btn_banner.set_text("重新登录")
            self.btn_banner.set_colors(bg=RED, hover_bg="#C0392B")
            self.btn_account.set_text("账号（已失效）")
            if self.btn_account._width != 124:
                self.btn_account.set_width(124)
            self.btn_account.set_colors(bg="#E74C3C", hover_bg="#C0392B")
        else:
            self.banner.configure(bg="#FFF7E6")
            self.lbl_banner.configure(text="尚未登录，登录后才能开始后台监控。",
                                      bg="#FFF7E6", fg="#8A5A00")
            self.btn_banner.configure(bg="#FFF7E6")
            self.btn_banner.set_text("立即登录")
            self.btn_banner.set_colors(bg=PRIMARY, hover_bg=PRIMARY_DARK)
            self.btn_account.set_text("账号")
            if self.btn_account._width != 80:
                self.btn_account.set_width(80)
            self.btn_account.set_colors(bg=HEADER_BTN, hover_bg=HEADER_BTN_HOVER)
        if not self.banner.winfo_ismapped():
            self.banner.pack(fill=tk.X, padx=20, pady=(10, 0), before=self.page_host)
        self.banner.lift()

    def _apply_auth_ui(self, state: str, notify_change: bool = True):
        old = self._auth_state
        self._auth_state = state
        self._set_banner(state)
        if state in ("expired", "logged_out"):
            self._next_scan = 0
            self.btn_refresh.set_text("刷新")
        if self.account_dialog is not None:
            try:
                self.account_dialog.refresh()
            except Exception:
                pass
        if notify_change and state != old:
            if state == "expired":
                self.toast.show("登录已失效：账号可能已在其他设备登录，监控已暂停", "error", 4500)
                self._set_footer("登录已失效，请重新登录", RED)
                try:
                    if not self.root.winfo_viewable():
                        threading.Thread(
                            target=notify.show_toast,
                            args=("登录已失效", "账号可能已在其他设备登录，请重新登录"),
                            daemon=True).start()
                except Exception:
                    pass
            elif state == "valid":
                self.toast.show("登录状态已恢复", "success", 2600)

    def on_auth_change(self, state: str):
        self.queue.put(("auth", state))

    def _on_auth_state(self, state: str):
        # 防止在退出登录/登录切换的竞态中，旧请求回包把状态改回 valid
        if state == "valid" and (not self.cfg.logged_in or self.cfg.session_expired):
            return
        if state == self._auth_state:
            return
        self._apply_auth_ui(state, notify_change=True)
        if state == "valid":
            if self.cfg.logged_in and not self.monitor.is_running():
                self.monitor.start()
            self.monitor.wake()
            self.watcher.wake()
        elif state in ("expired", "logged_out"):
            self.monitor.wake()

    def open_login(self):
        try:
            if self.login_dialog is not None and self.login_dialog.winfo_exists():
                self.login_dialog.lift()
                return
        except Exception:
            self.login_dialog = None
        self.login_dialog = LoginDialog(self)

    def _on_login_result(self, result: dict):
        self._apply_auth_ui("valid", notify_change=False)
        if result.get("ok"):
            self.monitor.start()
            self.watcher.wake()
            self.monitor.scan_now()
            self.refresh()
            self.toast.show(f"登录成功，欢迎 {self.cfg.get('username') or ''}", "success")
            self._set_footer("登录成功，正在同步活动...")
        else:
            self.toast.show(result.get("message", "登录失败"), "error")

    def open_account(self):
        try:
            if self.account_dialog is not None and self.account_dialog.winfo_exists():
                self.account_dialog.lift()
                self.account_dialog.refresh()
                return
        except Exception:
            self.account_dialog = None
        AccountDialog(self)

    def logout(self):
        if not messagebox.askyesno("退出登录", "退出后后台监控将暂停，确定退出当前账号？"):
            return
        self.cfg.clear_session(expired=False)
        self.items = []
        self.visible = []
        self.monitor.wake()
        self.watcher.wake()
        self._apply_auth_ui("logged_out", notify_change=False)
        self.show_empty("请先登录")
        self._refresh_stats()
        self._set_footer("已退出登录")
        self.toast.show("已退出登录", "info")
        try:
            if self.account_dialog is not None:
                self.account_dialog._close()
        except Exception:
            pass
        self.root.after(120, self.open_login)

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
                        self._email_status = "成功" if ok else "失败"
                        self.lbl_stat_email.configure(text=self._email_status,
                                                      fg=GREEN if ok else RED)
                        if not ok:
                            self._set_footer(f"状态：{self._monitor_status} · 邮件失败：{str(msg)[:50]}", RED)
                    elif kind == "list":
                        self._on_list(payload)
                    elif kind == "action":
                        self._on_action(payload)
                    elif kind == "auth":
                        self._on_auth_state(payload)
                    elif kind == "enrich_done":
                        self.render(force=True)
                    elif kind == "bg_done":
                        self._bg_render_done(*payload)
                    elif kind == "bg_fail":
                        self._bg_render_failed(*payload)
                except Exception:
                    log.exception("UI 事件处理失败：%s", kind)
        except queue.Empty:
            pass
        except Exception:
            log.exception("UI 队列异常")
        finally:
            try:
                self.root.after(150, self._pump)
            except Exception:
                pass

    def _tick(self):
        self._pulse = not self._pulse
        try:
            if "正在扫描" in self._monitor_status:
                self.lbl_monitor_dot.configure(fg=GOLD if self._pulse else "#F7D98A")
            if self.current_page != "monitor":
                if not self._refreshing:
                    self.btn_refresh.set_text("刷新")
            elif not self._refreshing:
                can_count = (self._next_scan > 0 and self.cfg.logged_in
                             and not self.cfg.session_expired
                             and bool(self.cfg.get("monitor_enabled", True))
                             and self._auth_state == "valid")
                if can_count:
                    remain = int(self._next_scan - time.time())
                    if remain > 0:
                        self.btn_refresh.set_text(f"刷新 {remain // 60:02d}:{remain % 60:02d}")
                    else:
                        self.btn_refresh.set_text("刷新")
                else:
                    self.btn_refresh.set_text("刷新")
        except Exception:
            pass
        self.root.after(500, self._tick)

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

    def _on_scan(self, result: dict):
        if result.get("expired"):
            self._apply_auth_ui("expired")
            return
        if result.get("error"):
            self._set_footer(f"扫描失败：{result['error']}", RED)
            self._update_monitor_stat("扫描异常", RED)
            return
        self.items = result.get("items") or []
        self._refresh_stats()
        self.render(force=True)
        new_items = result.get("new") or []
        changes = result.get("changes") or []
        if new_items:
            self.toast.show(f"发现 {len(new_items)} 个新活动：{new_items[0].get('name', '')}", "success", 4200)
        elif changes and self.cfg.get("notify_status_change", True):
            item, old, new = changes[0]
            text = f"报名状态变更：{item.get('name', '')} {old} → {new}"
            if len(changes) > 1:
                text += f" 等 {len(changes)} 条"
            self.toast.show(text, "info", 3600)

    def _on_state(self, state: dict):
        status = state.get("status", "")
        if status == "登录已失效" and self._auth_state != "expired":
            self._apply_auth_ui("expired")
        self._monitor_status = status
        self._next_scan = int(state.get("next_scan") or 0)
        if (status in ("监控已暂停", "登录已失效", "未登录", "不在扫描时段", "扫描异常，稍后重试")
                or not self.cfg.get("monitor_enabled", True)
                or self._auth_state != "valid"):
            self._next_scan = 0
        color = self._monitor_status_color(status)
        self._update_monitor_stat(status, color)
        try:
            self.lbl_header_sub.configure(text=f"电脑端 · {status}")
        except Exception:
            pass
        parts = [f"状态：{status}"]
        if state.get("last_scan"):
            self.lbl_stat_last.configure(text=_fmt_ts(state["last_scan"]))
            parts.append("上次：" + _fmt_ts(state["last_scan"]))
        if self._next_scan:
            parts.append("下次：" + _fmt_ts(self._next_scan))
        self._set_footer(" · ".join(parts))
        if not self._next_scan and not self._refreshing:
            self.btn_refresh.set_text("刷新")

    @staticmethod
    def _monitor_status_color(status: str) -> str:
        if "正在扫描" in status or "立即" in status:
            return GOLD
        if "等待" in status:
            return GREEN
        if "暂停" in status or "时段" in status:
            return GOLD
        if "失效" in status or "异常" in status or "未登录" in status:
            return RED
        return HINT

    def _update_monitor_stat(self, text: str, color: str):
        try:
            self.lbl_stat_monitor.configure(text=text)
            self.lbl_monitor_dot.configure(fg=color)
        except Exception:
            pass

    # ============================================================ list
    def _on_list(self, fetch):
        self._refreshing = False
        if fetch.expired:
            self._apply_auth_ui("expired")
            return
        if fetch.error:
            self._set_footer("加载失败：" + fetch.error, RED)
            if not self.items:
                self.show_empty("加载失败\n" + fetch.error)
            return
        self.items = fetch.items
        self._refresh_stats()
        self.render(force=True)
        self.toast.show(f"已加载 {len(fetch.items)} 条活动", "info", 1800)

    def refresh(self):
        if self._refreshing:
            return
        if not self.cfg.logged_in:
            self.open_login()
            return
        if self.cfg.session_expired or self._auth_state == "expired":
            self._apply_auth_ui("expired")
            self.open_login()
            return
        self._refreshing = True
        self.btn_refresh.set_text("刷新中...")
        self._set_footer("正在加载活动...")
        threading.Thread(
            target=lambda: self.queue.put(("list", self.client.fetch_activities())),
            daemon=True, name="Refresh").start()

    def _refresh_stats(self):
        self.lbl_stat_total.configure(text=f"{len(self.items)} 条")
        self.lbl_stat_last.configure(text=_fmt_ts(self.cfg.state.get("last_scan")))
        if self._email_status in ("未发送", ""):
            self._email_status = self._email_summary()
        self.lbl_stat_email.configure(text=self._email_status)
        self.lbl_header_sub.configure(text=f"电脑端 · {self._monitor_status}")

    def _show_empty_on_canvas(self, text: str):
        try:
            self.canvas.delete("content")
        except Exception:
            pass
        self._canvas_items = []
        self._canvas_windows = []
        self._empty_item = None
        self.cards.clear()
        cw = max(1, self.canvas.winfo_width())
        ch = max(1, self.canvas.winfo_height())
        pbg = self._page_bg_color()
        holder = tk.Frame(self.canvas, bg=pbg)
        tk.Label(holder, text="—", bg=pbg, fg="#C9D3E6", font=(FONT, 30)).pack()
        tk.Label(holder, text=text, bg=pbg, fg=HINT, font=(FONT, 11)).pack(pady=(4, 0))
        try:
            item = self.canvas.create_window(cw // 2, max(90, ch // 2 - 40), window=holder,
                                             anchor="center", tags=("content",))
            self._empty_item = item
        except Exception:
            pass
        self._content_height = ch
        self._reset_scroll_top()

    def show_empty(self, text: str):
        if not hasattr(self, "canvas"):
            return
        self._show_empty_on_canvas(text)

    def _reflow_card_heights(self):
        try:
            cw = max(240, self.canvas.winfo_width() - 36)
            y = 4
            for item, card in list(getattr(self, "_canvas_windows", [])):
                try:
                    self.canvas.itemconfigure(item, width=cw)
                    card.update_idletasks()
                    h = max(1, card.winfo_reqheight())
                    self.canvas.coords(item, 18, y)
                    y += h + 10
                except Exception:
                    pass
            self._content_height = y + 6
            self._sync_list_scrollregion()
        except Exception:
            pass

    def set_filter(self, name: str):
        self.current_filter = name
        self._update_filter_buttons()
        self.render(force=True)

    def _update_filter_buttons(self):
        for name, tab in self.filter_tabs.items():
            tab.set_selected(name == self.current_filter)

    def _sort_changed(self):
        self.sort_primary = int(self.cmb_primary.current())
        self.sort_secondary = int(self.cmb_secondary.current())
        self.cfg.update({"sort_primary": self.sort_primary,
                         "sort_secondary": self.sort_secondary})
        self.render(force=True)

    def _search_changed(self, _event=None):
        self.search_text = self.var_search.get().strip()
        if self._search_after:
            try:
                self.root.after_cancel(self._search_after)
            except Exception:
                pass
        self._search_after = self.root.after(280, lambda: self.render(force=True))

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
            return (self._sort_key(item, self.sort_primary),
                    self._sort_key(item, self.sort_secondary),
                    str(item.get("id", "")))
        result.sort(key=key_fn)
        return result

    @staticmethod
    def _sort_key(item, mode):
        activity = int(item.get("activity_start") or 0)
        publish = int(item.get("publish_time") or 0)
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
        if not hasattr(self, "canvas"):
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
        self.lbl_count.configure(text=f"共 {len(visible)} 条")
        try:
            self.canvas.delete("content")
        except Exception:
            pass
        self._canvas_items = []
        self._canvas_windows = []
        self._empty_item = None
        self.cards.clear()
        if not visible:
            self._show_empty_on_canvas("暂无符合条件的活动")
            return
        cw = max(300, self.canvas.winfo_width() - 36)
        y = 4
        for item in visible:
            try:
                y = self._make_card(item, y, cw) + 10
            except Exception:
                log.exception("创建活动卡片失败")
                y += 110
        self._content_height = y + 6
        self._reset_scroll_top()

    def _make_card(self, item: dict, y: int = 4, width: int = 900) -> int:
        card = tk.Frame(self.canvas, bg=WHITE, highlightbackground=BORDER,
                        highlightthickness=1)
        try:
            win_item = self.canvas.create_window(18, y, window=card, anchor="nw",
                                                 width=width, tags=("content",))
            self._canvas_items.append(win_item)
            self._canvas_windows.append((win_item, card))
        except Exception:
            log.exception("创建卡片窗口失败")
        status = str(item.get("status", ""))
        color = STATUS_COLORS.get(status, HINT)
        accent = tk.Frame(card, bg=color, width=4)
        accent.pack(side=tk.LEFT, fill=tk.Y)
        content = tk.Frame(card, bg=WHITE)
        content.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(12, 12), pady=(10, 10))

        head = tk.Frame(content, bg=WHITE)
        head.pack(fill=tk.X)
        name = tk.Label(head, text=item.get("name", ""), bg=WHITE, fg=TEXT,
                        font=(FONT, 11, "bold"), anchor="w", justify="left",
                        wraplength=max(260, width - 220))
        name.pack(side=tk.LEFT, fill=tk.X, expand=True)
        badge = tk.Label(head, text=item.get("status_text", ""),
                         bg=STATUS_BG.get(status, "#F2F3F5"), fg=color,
                         font=(FONT, 8, "bold"), padx=8, pady=2)
        badge.pack(side=tk.LEFT, padx=(8, 8))
        btn = RoundedButton(head, "详情", None, width=88, height=28, radius=14,
                            bg=PRIMARY_SOFT, fg=PRIMARY, hover_bg="#DCE8FF",
                            parent_bg=WHITE, font=(FONT, 9, "bold"))
        btn.pack(side=tk.RIGHT)
        self._configure_action(item, btn)

        grid = tk.Frame(content, bg=WHITE)
        grid.pack(fill=tk.X, pady=(8, 0))
        grid.grid_columnconfigure(0, weight=1)
        grid.grid_columnconfigure(1, weight=1)
        signup = tk.Label(grid, text="", bg=WHITE, fg=SECONDARY, font=(FONT, 9),
                          anchor="w", justify="left")
        signup.grid(row=0, column=0, sticky="w", pady=2)
        activity = tk.Label(grid, text="", bg=WHITE, fg=SECONDARY, font=(FONT, 9),
                            anchor="w", justify="left")
        activity.grid(row=0, column=1, sticky="w", pady=2, padx=(16, 0))
        sign = tk.Label(grid, text="", bg=WHITE, fg=SECONDARY, font=(FONT, 9),
                        anchor="w", justify="left")
        sign.grid(row=1, column=0, sticky="w", pady=2)
        meta = tk.Label(grid, text="", bg=WHITE, fg=SECONDARY, font=(FONT, 9),
                        anchor="w", justify="left")
        meta.grid(row=1, column=1, sticky="w", pady=2, padx=(16, 0))
        limit = tk.Label(grid, text="", bg=WHITE, fg=SECONDARY, font=(FONT, 9),
                         anchor="w", justify="left")
        limit.grid(row=2, column=0, columnspan=2, sticky="w", pady=(2, 0))

        self.cards[str(item.get("id"))] = {
            "signup": signup, "activity": activity, "sign": sign,
            "meta": meta, "limit": limit, "badge": badge,
        }
        self._fill_card_labels(item, self.cards[str(item.get("id"))])

        bg_widgets = [card, content, head, grid, name, signup, activity, sign, meta, limit]
        for widget in (card, accent, content, head, grid, name, signup, activity, sign, meta, limit):
            widget.bind("<Button-1>", lambda _e, it=item: self.open_detail(it))

        def on_enter(_e=None):
            for w in bg_widgets:
                try:
                    w.configure(bg=CARD_HOVER)
                except Exception:
                    pass
            try:
                btn.configure(bg=CARD_HOVER)
            except Exception:
                pass

        def on_leave(_e=None):
            for w in bg_widgets:
                try:
                    w.configure(bg=WHITE)
                except Exception:
                    pass
            try:
                btn.configure(bg=WHITE)
            except Exception:
                pass
        for widget in bg_widgets:
            widget.bind("<Enter>", on_enter, add="+")
            widget.bind("<Leave>", on_leave, add="+")
        try:
            card.update_idletasks()
            return y + max(1, card.winfo_reqheight())
        except Exception:
            return y + 110

    @staticmethod
    def _fill_card_labels(item: dict, card: dict):
        card["signup"].configure(text="报名：" + (item.get("signup_text") or "—"))
        card["activity"].configure(text="活动：" + (item.get("activity_text") or "—"))
        card["sign"].configure(text="签到：" + (item.get("sign_text") or "—"))
        bits = []
        if item.get("credits"):
            bits.append("学分 " + str(item["credits"]))
        if item.get("place"):
            bits.append(str(item["place"]))
        card["meta"].configure(text="信息：" + (" · ".join(bits) if bits else "—"))
        card["limit"].configure(text=item.get("limit_text") or "人数限额：—",
                                fg=RED if item.get("full") else SECONDARY)

    def _configure_action(self, item, button: RoundedButton):
        status = str(item.get("status", ""))
        if status == "4" and item.get("full"):
            button.set_text("已满额")
            button.set_colors(bg="#F2F3F5", fg=HINT)
            button.set_command(lambda: self.open_detail(item))
        elif status == "4" and not item.get("register_flag"):
            button.set_text("未到时间")
            button.set_colors(bg="#F2F3F5", fg=HINT)
            button.set_command(lambda: self.open_detail(item))
        elif status in ("4", "3") and item.get("register_flag") and not item.get("full"):
            button.set_text("重新报名" if status == "3" else "报名")
            button.set_colors(bg=PRIMARY, fg="#FFFFFF", hover_bg=PRIMARY_DARK)
            button.set_command(lambda: self.register(item))
        elif status == "1" and item.get("cancel_register_flag"):
            button.set_text("取消报名")
            button.set_colors(bg="#FDECEC", fg=RED, hover_bg="#FADBD8")
            button.set_command(lambda: self.cancel(item))
        elif status == "0":
            button.set_text("查看进度")
            button.set_command(lambda: self.open_detail(item))
        elif status == "2":
            button.set_text("查看原因")
            button.set_command(lambda: self.open_detail(item))
        else:
            button.set_text("详情")
            button.set_command(lambda: self.open_detail(item))

    def _update_card(self, item):
        card = self.cards.get(str(item.get("id")))
        if not card:
            return
        try:
            self._fill_card_labels(item, card)
            status = str(item.get("status", ""))
            card["badge"].configure(text=item.get("status_text", ""),
                                    bg=STATUS_BG.get(status, "#F2F3F5"),
                                    fg=STATUS_COLORS.get(status, HINT))
        except Exception:
            pass

    # ============================================================ actions
    def register(self, item):
        if not messagebox.askyesno("报名确认", f"确定报名：\n{item.get('name', '')}？"):
            return
        self._set_footer("正在报名...")
        threading.Thread(target=self._do_register, args=(item,), daemon=True).start()

    def _do_register(self, item):
        result = self.client.register(item.get("id"))
        self.root.after(0, lambda: self._after_action(result, "报名"))

    def cancel(self, item):
        if not messagebox.askyesno("取消报名", f"确定取消报名：\n{item.get('name', '')}？"):
            return
        self._set_footer("正在取消报名...")
        threading.Thread(target=self._do_cancel, args=(item,), daemon=True).start()

    def _do_cancel(self, item):
        result = self.client.cancel_register(item.get("register_id"))
        self.root.after(0, lambda: self._after_action(result, "取消报名"))

    def _after_action(self, result, action):
        if result.success:
            messagebox.showinfo(action, result.message or (action + "成功"))
            self.toast.show(result.message or (action + "成功"), "success")
            self.refresh()
        else:
            messagebox.showerror(action, result.message or (action + "失败"))
            if result.expired:
                self._apply_auth_ui("expired")

    # ============================================================ detail / settings
    def open_detail(self, item):
        try:
            if self.detail_dialog is not None and self.detail_dialog.winfo_exists():
                self.detail_dialog.lift()
                return
        except Exception:
            self.detail_dialog = None
        DetailDialog(self, item)

    def open_settings(self):
        try:
            if self.settings_dialog is not None and self.settings_dialog.winfo_exists():
                self.settings_dialog.lift()
                return
        except Exception:
            self.settings_dialog = None
        self.settings_dialog = SettingsDialog(self)

    def apply_settings(self):
        set_animation_config(self.cfg.get("anim_enabled", True),
                             self.cfg.get("anim_type", "slide"),
                             self.cfg.get("anim_duration", 180))
        new_theme = apply_theme(self.cfg.get("theme", "classic"))
        bg_sig = self._background_signature()
        theme_changed = new_theme != self.theme_key
        self.theme_key = new_theme
        if theme_changed or bg_sig != self._bg_sig:
            self._bg_sig = bg_sig
            self._bg_last_offset = (0.5, 0.5)
            self.rebuild_ui()
            try:
                self.toast.show("外观设置已应用", "success", 2400)
            except Exception:
                pass
            return
        self.sort_primary = int(self.cfg.get("sort_primary", 0))
        self.sort_secondary = int(self.cfg.get("sort_secondary", 2))
        self.cmb_primary.current(self.sort_primary)
        self.cmb_secondary.current(self.sort_secondary)
        self.render(force=True)
        self.watcher.wake()
        if not self.cfg.get("monitor_enabled", True):
            self._next_scan = 0
            self.btn_refresh.set_text("刷新")
            self._update_monitor_stat("监控已暂停", GOLD)
            self.monitor.wake()
        elif self.cfg.logged_in and not self.cfg.session_expired:
            self.monitor.wake()
            self.monitor.scan_now()
        else:
            self.monitor.wake()
        self._email_status = self._email_summary()
        self.lbl_stat_email.configure(text=self._email_status)

    def reset_defaults(self):
        preserve_keys = ("interval_min", "scan_start_hour", "scan_end_hour",
                         "email_enabled", "smtp_host", "smtp_port", "smtp_user",
                         "smtp_code", "email_to", "start_with_windows")
        reset = {k: v for k, v in DEFAULT_CONFIG.items() if k not in preserve_keys}
        for k in preserve_keys:
            reset[k] = self.cfg.get(k)
        reset["background_image"] = ""
        reset["theme"] = "classic"
        self.cfg.update(reset)
        try:
            from winutil import set_autostart
            set_autostart(bool(self.cfg.get("start_with_windows", False)))
        except Exception:
            pass
        self.apply_settings()
        try:
            self.toast.show("已恢复默认设置（保留时间与账号/邮箱配置）", "success", 3000)
        except Exception:
            pass

    # ============================================================ tray actions
    def _on_action(self, action: str):
        if action == "show":
            self.show()
        elif action == "account":
            self.open_account()
        elif action == "settings":
            self.open_settings()
        elif action == "scan":
            self.monitor.scan_now()
            if not self.cfg.get("monitor_enabled", True):
                self.toast.show("监控已暂停，请先在设置或托盘中恢复监控", "warning")
        elif action == "toggle":
            enabled = not bool(self.cfg.get("monitor_enabled", True))
            self.cfg.set("monitor_enabled", enabled)
            if enabled:
                self.monitor.wake()
                if self.cfg.logged_in and not self.cfg.session_expired:
                    self.monitor.scan_now()
                self.toast.show("监控已恢复", "success")
            else:
                self._next_scan = 0
                self.btn_refresh.set_text("刷新")
                self._update_monitor_stat("监控已暂停", GOLD)
                self._set_footer("状态：监控已暂停", GOLD)
                self.monitor.wake()
                self.toast.show("监控已暂停", "warning")
        elif action == "quit":
            self.on_quit()

    # ============================================================ window
    def on_close(self):
        if self.cfg.get("minimize_to_tray", True):
            self.hide()
        else:
            self.on_quit()

    def hide(self):
        self.root.withdraw()
        self._hide_bg_window()

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self._sync_bg_window()
        self.watcher.wake()

    def on_quit(self):
        try:
            if self._bg_job:
                self.root.after_cancel(self._bg_job)
                self._bg_job = None
            if self._bg_parallax_job:
                self.root.after_cancel(self._bg_parallax_job)
                self._bg_parallax_job = None
            if self._bg_sync_job:
                self.root.after_cancel(self._bg_sync_job)
                self._bg_sync_job = None
            if self._bg_window is not None:
                self._bg_window.destroy()
                self._bg_window = None
        except Exception:
            pass
        try:
            self.watcher.stop()
        except Exception:
            pass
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
        self.title("登录 - 4S 活动监控")
        self.geometry("460x560")
        self.resizable(False, False)
        self.configure(bg=BG)
        self.transient(app.root)
        self.grab_set()
        try:
            self.iconbitmap(str(notify.ICON_PATH))
        except Exception:
            pass

        card = tk.Frame(self, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        card.pack(fill=tk.BOTH, expand=True, padx=22, pady=22)
        self._icon = _load_icon(52)
        if self._icon:
            tk.Label(card, image=self._icon, bg=WHITE).pack(pady=(20, 6))
        tk.Label(card, text="登录东软智慧教育平台", bg=WHITE, fg=TEXT,
                 font=(FONT, 15, "bold")).pack()
        tk.Label(card, text="账号密码仅用于登录，使用 Windows DPAPI 加密保存",
                 bg=WHITE, fg=HINT, font=(FONT, 8)).pack(pady=(4, 14))

        form = tk.Frame(card, bg=WHITE)
        form.pack(fill=tk.X, padx=34)
        self.var_school = tk.StringVar(value=self.cfg.get("school", "成都东软学院"))
        self.var_user = tk.StringVar(value=self.cfg.get("username", ""))
        self.var_pass = tk.StringVar(value=self.cfg.password)
        self._field(form, "学校", self.var_school)
        self._field(form, "账号", self.var_user)
        pass_entry = self._field(form, "密码", self.var_pass, show="●")
        pass_entry.bind("<Return>", lambda _e: self.do_login())

        self.lbl_status = tk.Label(card, text="", bg=WHITE, fg=RED, font=(FONT, 9))
        self.lbl_status.pack(pady=(10, 4))
        self.btn_login = RoundedButton(card, "登录", self.do_login, width=260, height=40,
                                       radius=12, bg=PRIMARY, fg="#FFFFFF",
                                       hover_bg=PRIMARY_DARK, parent_bg=WHITE,
                                       font=(FONT, 11, "bold"))
        self.btn_login.pack(pady=(4, 6))
        cancel = tk.Label(card, text="暂不登录", bg=WHITE, fg=HINT, cursor="hand2",
                          font=(FONT, 9))
        cancel.pack(pady=(2, 14))
        cancel.bind("<Button-1>", lambda _e: self.cancel())
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.after(20, lambda: center_window(self, app.root, 460, 560))
        self.after(30, lambda: fade_in(self, 160))

    def _field(self, parent, label, var, show=None):
        tk.Label(parent, text=label, bg=WHITE, fg=SECONDARY,
                 font=(FONT, 9), anchor="w").pack(fill=tk.X, pady=(6, 3))
        box = tk.Frame(parent, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        box.pack(fill=tk.X)
        entry = tk.Entry(box, textvariable=var, show=show, bd=0, relief=tk.FLAT,
                         font=(FONT, 10), bg=WHITE, fg=TEXT, highlightthickness=0)
        entry.pack(fill=tk.X, padx=10, pady=8)
        return entry

    def do_login(self):
        school = self.var_school.get().strip()
        user = self.var_user.get().strip()
        password = self.var_pass.get()
        if not school or not user or not password:
            self.lbl_status.configure(text="请填写学校、账号和密码")
            return
        self.btn_login.set_enabled(False)
        self.btn_login.set_text("登录中...")
        self.lbl_status.configure(text="正在获取验证码...", fg=SECONDARY)

        def work():
            tenant = self.tenant_id or self.client.resolve_tenant(school)
            if not tenant:
                self.after(0, lambda: self._fail("无法识别学校，请检查学校名称"))
                return
            challenge = self.client.fetch_captcha(tenant)
            self.after(0, lambda: self._show_captcha(challenge, school, user, password, tenant))
        threading.Thread(target=work, daemon=True).start()

    def _fail(self, message):
        try:
            self.btn_login.set_enabled(True)
            self.btn_login.set_text("登录")
            self.lbl_status.configure(text=message, fg=RED)
        except Exception:
            pass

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
            self.btn_login.set_enabled(True)
            self.btn_login.set_text("登录")
            self.lbl_status.configure(text="已取消验证", fg=SECONDARY)
        except Exception:
            pass

    def _do_login(self, school, user, password, tenant, captcha):
        self.lbl_status.configure(text="正在登录...", fg=SECONDARY)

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
            self.after(0, done)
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
        try:
            self.destroy()
        except Exception:
            pass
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

        tk.Label(self, text="安全验证", bg=WHITE, fg=TEXT,
                 font=(FONT, 12, "bold")).pack(pady=(14, 6))
        self.canvas = tk.Canvas(self, width=width, height=height, bg="#DDD",
                                highlightthickness=0)
        self.canvas.pack(padx=16, pady=(0, 8))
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
        self.after(30, lambda: fade_in(self, 140))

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
        try:
            self.destroy()
        except Exception:
            pass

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


class AccountDialog(tk.Toplevel):
    """独立账号页：账号信息、登录状态、重新登录、退出登录。"""

    def __init__(self, app: MainWindow):
        super().__init__(app.root)
        self.app = app
        self.title("账号")
        self.geometry("560x520")
        self.resizable(False, False)
        self.configure(bg=BG)
        self.transient(app.root)
        try:
            self.iconbitmap(str(notify.ICON_PATH))
        except Exception:
            pass
        app.account_dialog = self

        tk.Label(self, text="账号", bg=BG, fg=TEXT, font=(FONT, 15, "bold"),
                 anchor="w").pack(fill=tk.X, padx=24, pady=(20, 10))

        card = tk.Frame(self, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        card.pack(fill=tk.X, padx=24)
        avatar = tk.Canvas(card, width=64, height=64, bg=WHITE, highlightthickness=0)
        avatar.pack(side=tk.LEFT, padx=(18, 12), pady=16)
        self.avatar = avatar
        self.avatar_id = avatar.create_oval(2, 2, 62, 62, fill=PRIMARY, outline=PRIMARY)
        self.avatar_text = avatar.create_text(32, 33, text="4", fill="white",
                                              font=(FONT, 22, "bold"))
        info = tk.Frame(card, bg=WHITE)
        info.pack(side=tk.LEFT, fill=tk.X, expand=True, pady=14)
        self.lbl_user = tk.Label(info, text="未登录", bg=WHITE, fg=TEXT,
                                 font=(FONT, 13, "bold"), anchor="w")
        self.lbl_user.pack(fill=tk.X)
        self.lbl_school = tk.Label(info, text="", bg=WHITE, fg=SECONDARY,
                                   font=(FONT, 9), anchor="w")
        self.lbl_school.pack(fill=tk.X, pady=(3, 0))
        self.lbl_status = tk.Label(info, text="", bg=WHITE, fg=HINT,
                                   font=(FONT, 9, "bold"), anchor="w")
        self.lbl_status.pack(fill=tk.X, pady=(4, 0))

        details = tk.Frame(self, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        details.pack(fill=tk.X, padx=24, pady=(12, 0))
        self.rows = {}
        for key, title in (("account", "当前账号"), ("school", "学校"),
                           ("tenant", "租户 ID"), ("monitor", "监控状态"),
                           ("last", "上次扫描"), ("version", "客户端版本")):
            row = tk.Frame(details, bg=WHITE)
            row.pack(fill=tk.X, padx=16, pady=7)
            tk.Label(row, text=title, bg=WHITE, fg=HINT, font=(FONT, 9),
                     width=10, anchor="w").pack(side=tk.LEFT)
            val = tk.Label(row, text="—", bg=WHITE, fg=TEXT, font=(FONT, 9),
                           anchor="w", justify="left")
            val.pack(side=tk.LEFT, fill=tk.X, expand=True)
            self.rows[key] = val

        tip = tk.Label(self, text="电脑端作为从端：被手机端顶下线后不会自动抢登，请手动重新登录。",
                       bg=BG, fg=HINT, font=(FONT, 8), wraplength=500, justify="left",
                       anchor="w")
        tip.pack(fill=tk.X, padx=26, pady=(12, 0))

        actions = tk.Frame(self, bg=BG)
        actions.pack(fill=tk.X, padx=24, pady=(16, 0))
        self.btn_login = RoundedButton(actions, "重新登录 / 切换账号", self._login,
                                       width=190, height=38, radius=12,
                                       bg=PRIMARY, fg="#FFFFFF", hover_bg=PRIMARY_DARK,
                                       parent_bg=BG, font=(FONT, 10, "bold"))
        self.btn_login.pack(side=tk.LEFT)
        self.btn_logout = RoundedButton(actions, "退出登录", self._logout, width=110,
                                        height=38, radius=12, bg="#FDECEC", fg=RED,
                                        hover_bg="#FADBD8", parent_bg=BG,
                                        font=(FONT, 10, "bold"))
        self.btn_logout.pack(side=tk.LEFT, padx=10)
        RoundedButton(actions, "关闭", self._close, width=84, height=38, radius=12,
                      bg="#E8ECF5", fg=SECONDARY, hover_bg="#DCE2EE", parent_bg=BG,
                      font=(FONT, 10)).pack(side=tk.RIGHT)

        self.refresh()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(20, lambda: center_window(self, app.root, 560, 520))
        self.after(30, lambda: fade_in(self, 140))

    def refresh(self):
        cfg = self.app.cfg
        logged_in = cfg.logged_in and not cfg.session_expired
        expired = cfg.session_expired
        username = cfg.get("username") or cfg.session.get("username") or "未登录"
        school = cfg.get("school") or cfg.session.get("tenant_name") or "—"
        status_text = "已登录" if logged_in else ("登录已失效" if expired else "未登录")
        status_color = GREEN if logged_in else (RED if expired else HINT)
        self.lbl_user.configure(text=username)
        self.lbl_school.configure(text=school)
        self.lbl_status.configure(text="● " + status_text, fg=status_color)
        initial = (username or "4")[:1].upper()
        color = PRIMARY if logged_in else (RED if expired else HINT)
        self.avatar.itemconfigure(self.avatar_id, fill=color, outline=color)
        self.avatar.itemconfigure(self.avatar_text, text=initial)
        self.rows["account"].configure(text=username)
        self.rows["school"].configure(text=school)
        self.rows["tenant"].configure(text=cfg.tenant_id or "—")
        self.rows["monitor"].configure(text=self.app._monitor_status)
        self.rows["last"].configure(text=_fmt_ts(cfg.state.get("last_scan")))
        lv = launcher_version()
        launcher = f"启动器 v{lv}" if lv else "源码运行"
        self.rows["version"].configure(text=f"v{APP_VERSION} · {launcher}")
        self.btn_login.set_text("重新登录 / 切换账号" if logged_in else "登录账号")
        self.btn_logout.set_enabled(logged_in or expired)

    def _login(self):
        self.app.open_login()

    def _logout(self):
        self.app.logout()

    def _close(self):
        try:
            self.grab_release()
        except Exception:
            pass
        self.app.account_dialog = None
        try:
            self.destroy()
        except Exception:
            pass


class DetailDialog(tk.Toplevel):
    def __init__(self, app: MainWindow, item: dict):
        super().__init__(app.root)
        self.app = app
        self.item = item
        self.title("活动详情")
        self.geometry("700x640")
        self.configure(bg=WHITE)
        self.transient(app.root)
        try:
            self.iconbitmap(str(notify.ICON_PATH))
        except Exception:
            pass
        app.detail_dialog = self

        header = tk.Frame(self, bg=WHITE)
        header.pack(fill=tk.X, padx=20, pady=(18, 6))
        tk.Label(header, text=item.get("name", ""), bg=WHITE, fg=TEXT,
                 font=(FONT, 14, "bold"), wraplength=520, justify="left").pack(
            side=tk.LEFT, anchor="w", fill=tk.X, expand=True)
        self.btn = RoundedButton(header, "详情", None, width=104, height=34, radius=17,
                                 bg=PRIMARY, fg="#FFFFFF", hover_bg=PRIMARY_DARK,
                                 parent_bg=WHITE, font=(FONT, 9, "bold"))
        self.btn.pack(side=tk.RIGHT)
        app._configure_action(item, self.btn)

        body = tk.Frame(self, bg=WHITE)
        self.text = tk.Text(body, bg=WHITE, fg=TEXT, font=(FONT, 10),
                            bd=0, wrap=tk.WORD, spacing1=2, spacing3=3,
                            highlightthickness=0)
        scroll = ttk.Scrollbar(body, command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.text.insert(tk.END, self._item_text(item))
        self.text.configure(state=tk.DISABLED)

        footer = tk.Frame(self, bg=WHITE)
        RoundedButton(footer, "关闭", self._close, width=88, height=34, radius=12,
                      bg=SOFT_BTN, fg=SECONDARY, hover_bg=SOFT_BTN_HOVER, parent_bg=WHITE,
                      font=(FONT, 10)).pack(side=tk.RIGHT)
        footer.pack(side=tk.BOTTOM, fill=tk.X, padx=20, pady=(0, 16))
        body.pack(fill=tk.BOTH, expand=True, padx=20, pady=6)

        threading.Thread(target=self._load_detail, daemon=True).start()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(20, lambda: center_window(self, app.root, 700, 640))
        self.after(30, lambda: fade_in(self, 140))

    def _close(self):
        try:
            self.app.detail_dialog = None
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass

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
        try:
            self.after(0, lambda: self._show(detail))
        except Exception:
            pass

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


class _EmailConfigView:
    """测试邮件用的临时配置快照，不修改主配置。"""

    def __init__(self, values: dict, code: str):
        self._values = values
        self._code = code

    def get(self, key, default=None):
        return self._values.get(key, default)

    @property
    def smtp_code(self):
        return self._code


class SettingsDialog(tk.Toplevel):
    """分类设置页：监控 / 通知 / 邮件 / 更新 / 其他。"""

    def __init__(self, app: MainWindow):
        super().__init__(app.root)
        self.app = app
        self.cfg = app.cfg
        self.setting_pages = {}
        self.nav_tabs = {}
        self.current_page = "monitor"
        self.title("设置")
        self.geometry("820x680")
        self.resizable(False, False)
        self.configure(bg=BG)
        self.transient(app.root)
        self.grab_set()
        try:
            self.iconbitmap(str(notify.ICON_PATH))
        except Exception:
            pass

        tk.Label(self, text="设置", bg=BG, fg=TEXT, font=(FONT, 15, "bold"),
                 anchor="w").pack(fill=tk.X, padx=24, pady=(18, 10))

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
        # 个性化
        self.var_theme_name = tk.StringVar(value=themes.palette(self.cfg.get("theme", "classic"))["name"])
        self.var_anim_enabled = tk.BooleanVar(value=bool(self.cfg.get("anim_enabled", True)))
        self._anim_labels = {"滑动": "slide", "淡入": "fade", "滑动+淡入": "both", "无": "none"}
        cur_anim = self.cfg.get("anim_type", "slide")
        self.var_anim_type = tk.StringVar(value=next((k for k, v in self._anim_labels.items() if v == cur_anim), "滑动"))
        self.var_anim_duration = tk.IntVar(value=int(self.cfg.get("anim_duration", 180)))
        self.var_bg_mode = tk.StringVar(value=bgmod.MODE_LABELS.get(self.cfg.get("background_mode", "cover"), "居中裁剪"))
        self.var_bg_blur = tk.IntVar(value=int(self.cfg.get("background_blur", 0)))
        self.var_bg_overlay = tk.IntVar(value=int(self.cfg.get("background_overlay", 35)))
        self.var_bg_scope = tk.StringVar(value="全局内容区" if self.cfg.get("background_scope", "global") != "monitor" else "仅活动监控页")
        self.var_bg_color = tk.StringVar(value=str(self.cfg.get("background_color", "#245FE6")))
        self.var_bg_grad_start = tk.StringVar(value=str(self.cfg.get("background_gradient_start", "#245FE6")))
        self.var_bg_grad_end = tk.StringVar(value=str(self.cfg.get("background_gradient_end", "#7B61FF")))
        self._bg_image_rel = str(self.cfg.get("background_image", "") or "")
        self._proxy_labels = {"跟随系统代理": "system", "直连": "direct", "自定义代理": "custom"}
        cur_proxy_mode = self.cfg.get("update_proxy_mode", "system")
        self.var_update_proxy = tk.StringVar(
            value=next((k for k, v in self._proxy_labels.items() if v == cur_proxy_mode), "跟随系统代理"))
        self.var_update_proxy_url = tk.StringVar(
            value=str(self.cfg.get("update_proxy_url", update.DEFAULT_PROXY_URL)))
        self.var_update_trust_store = tk.BooleanVar(
            value=bool(self.cfg.get("update_trust_store", True)))
        self.switches = []
        self._bg_loading = False

        bar = tk.Frame(self, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        bar.pack(fill=tk.X, side=tk.BOTTOM)
        RoundedButton(bar, "保存设置", self.save, width=118, height=36, radius=18,
                      bg=PRIMARY, fg="#FFFFFF", hover_bg=PRIMARY_DARK, parent_bg=WHITE,
                      font=(FONT, 10, "bold")).pack(side=tk.RIGHT, padx=(8, 16), pady=10)
        RoundedButton(bar, "取消", self._close, width=78, height=36, radius=18,
                      bg=SOFT_BTN, fg=SECONDARY, hover_bg=SOFT_BTN_HOVER, parent_bg=WHITE,
                      font=(FONT, 10)).pack(side=tk.RIGHT, pady=10)

        body = tk.Frame(self, bg=BG)
        body.pack(fill=tk.BOTH, expand=True, padx=24, pady=(0, 12))

        nav = tk.Frame(body, bg=BG, width=132)
        nav.pack(side=tk.LEFT, fill=tk.Y)
        nav.pack_propagate(False)
        for key, label in (("monitor", "监控"), ("notify", "通知"),
                           ("email", "邮件"), ("personal", "个性化"),
                           ("update", "更新"), ("other", "其他")):
            btn = PillTab(nav, label, lambda _t, k=key: self._show_page(k),
                          parent_bg=BG, width=118, height=38)
            btn.pack(anchor="w", pady=3)
            self.nav_tabs[key] = btn

        self.content_wrap = tk.Frame(body, bg=BG)
        self.content_wrap.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(16, 0))
        self.content_canvas = tk.Canvas(self.content_wrap, bg=BG, highlightthickness=0)
        cscroll = ttk.Scrollbar(self.content_wrap, orient=tk.VERTICAL,
                                command=self.content_canvas.yview)
        self.content_canvas.configure(yscrollcommand=cscroll.set)
        cscroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.content_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.content = tk.Frame(self.content_canvas, bg=BG)
        self._content_win = self.content_canvas.create_window((0, 0), window=self.content, anchor="nw")
        self.content.bind("<Configure>", lambda e: self.content_canvas.configure(
            scrollregion=self.content_canvas.bbox("all")))
        self.content_canvas.bind("<Configure>", lambda e: self.content_canvas.itemconfigure(
            self._content_win, width=e.width))

        self._build_monitor_page()
        self._build_notify_page()
        self._build_email_page()
        self._build_personal_page()
        self._build_update_page()
        self._build_other_page()
        self._bind_settings_wheel(self)
        self._show_page("monitor")

        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(20, lambda: center_window(self, app.root, 820, 680))
        self.after(30, lambda: fade_in(self, 150))

    # ------------------------------------------------------------ pages
    def _page(self, key: str):
        page = tk.Frame(self.content, bg=BG)
        self.setting_pages[key] = page
        return page

    def _card(self, parent):
        card = tk.Frame(parent, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        card.pack(fill=tk.X, pady=(0, 12))
        return card

    def _card_title(self, card, title: str, subtitle: str = ""):
        tk.Label(card, text=title, bg=WHITE, fg=TEXT, font=(FONT, 11, "bold"),
                 anchor="w").pack(fill=tk.X, padx=16, pady=(14, 2))
        if subtitle:
            tk.Label(card, text=subtitle, bg=WHITE, fg=HINT, font=(FONT, 8),
                     anchor="w", justify="left", wraplength=520).pack(fill=tk.X, padx=16, pady=(0, 6))

    def _check_row(self, parent, text, var):
        row = tk.Frame(parent, bg=WHITE)
        row.pack(fill=tk.X, padx=16, pady=6)
        lbl = tk.Label(row, text=text, bg=WHITE, fg=TEXT, font=(FONT, 9),
                       anchor="w", cursor="hand2")
        lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        sw = ToggleSwitch(row, var, parent_bg=WHITE)
        sw.pack(side=tk.RIGHT)
        self.switches.append(sw)

        def toggle(_e=None):
            var.set(not var.get())
            sw.refresh()
        lbl.bind("<Button-1>", toggle)
        return sw

    def _spin_row(self, parent, text, var, lo, hi):
        row = tk.Frame(parent, bg=WHITE)
        row.pack(fill=tk.X, padx=16, pady=6)
        tk.Label(row, text=text, bg=WHITE, fg=TEXT, font=(FONT, 9),
                 anchor="w").pack(side=tk.LEFT, fill=tk.X, expand=True)

        def change(delta):
            try:
                v = int(var.get())
            except Exception:
                v = lo
            var.set(max(lo, min(hi, v + delta)))

        ctrl = tk.Frame(row, bg=WHITE)
        ctrl.pack(side=tk.RIGHT)
        RoundedButton(ctrl, "−", lambda: change(-1), width=28, height=28, radius=14,
                      bg=SOFT_BTN, fg=TEXT, hover_bg=SOFT_BTN_HOVER, parent_bg=WHITE,
                      font=(FONT, 11, "bold")).pack(side=tk.LEFT)
        tk.Entry(ctrl, textvariable=var, width=6, justify="center", bd=0,
                 bg=WHITE, fg=TEXT, font=(FONT, 9, "bold"), highlightthickness=1,
                 highlightbackground=BORDER, highlightcolor=PRIMARY,
                 insertbackground=TEXT).pack(side=tk.LEFT, padx=6, ipady=4)
        RoundedButton(ctrl, "+", lambda: change(1), width=28, height=28, radius=14,
                      bg=SOFT_BTN, fg=TEXT, hover_bg=SOFT_BTN_HOVER, parent_bg=WHITE,
                      font=(FONT, 11, "bold")).pack(side=tk.LEFT)

    def _entry_row(self, parent, text, var, show=None):
        row = tk.Frame(parent, bg=WHITE)
        row.pack(fill=tk.X, padx=16, pady=6)
        tk.Label(row, text=text, bg=WHITE, fg=TEXT, font=(FONT, 9),
                 anchor="w").pack(side=tk.LEFT, fill=tk.X, expand=True)
        box = tk.Frame(row, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        box.pack(side=tk.RIGHT)
        tk.Entry(box, textvariable=var, show=show, font=(FONT, 9), bd=0,
                 bg=WHITE, fg=TEXT, width=24, highlightthickness=0,
                 insertbackground=TEXT).pack(padx=8, pady=5, fill=tk.X, expand=True)

    def _build_monitor_page(self):
        page = self._page("monitor")
        card = self._card(page)
        self._card_title(card, "刷新与扫描", "默认每 5 分钟扫描一次；修改后保存立即生效")
        self._spin_row(card, "刷新间隔（分钟）", self.var_interval, 1, 1440)
        self._check_row(card, "启用后台监控", self.var_monitor)
        self._spin_row(card, "扫描开始（小时）", self.var_start, 0, 23)
        self._spin_row(card, "扫描结束（小时）", self.var_end, 0, 24)
        tk.Label(card, text="时段支持跨天（如 23 → 6）；开始=结束表示全天。",
                 bg=WHITE, fg=HINT, font=(FONT, 8), anchor="w").pack(fill=tk.X, padx=16, pady=(0, 10))
        card2 = self._card(page)
        self._card_title(card2, "列表详情", "活动时间/地点/学分按需补全，缓存 12 小时")
        self._check_row(card2, "列表补全活动时间、地点、学分、发布时间", self.var_enrich)
        tk.Label(card2, text="补全在后台线程执行，每轮最多 20 条，不会阻塞扫描和界面。",
                 bg=WHITE, fg=HINT, font=(FONT, 8), anchor="w", justify="left",
                 wraplength=520).pack(fill=tk.X, padx=16, pady=(0, 10))

    def _build_notify_page(self):
        page = self._page("notify")
        card = self._card(page)
        self._card_title(card, "Windows 通知", "新活动邮件与弹窗互相独立，可分别开关")
        self._check_row(card, "收到新活动时弹出 Win11 右下角通知", self.var_toast)
        self._check_row(card, "全屏游戏/演示时不弹窗（邮件仍发送）", self.var_suppress)
        self._check_row(card, "报名状态变更时弹窗", self.var_status)
        tk.Label(card, text="全屏检测使用 Windows 通知状态接口；若系统开启专注助手，弹窗可能被系统隐藏。",
                 bg=WHITE, fg=HINT, font=(FONT, 8), anchor="w", justify="left",
                 wraplength=520).pack(fill=tk.X, padx=16, pady=(0, 10))

    def _build_email_page(self):
        page = self._page("email")
        card = self._card(page)
        self._card_title(card, "邮件通知", "新活动会立即发送到收件邮箱；需配置 QQ 邮箱 SMTP 授权码")
        self._check_row(card, "新活动发送邮件", self.var_email)
        self._entry_row(card, "SMTP 服务器", self.var_host)
        self._entry_row(card, "端口", self.var_port)
        self._entry_row(card, "发件邮箱", self.var_user)
        self._entry_row(card, "SMTP 授权码", self.var_code, show="●")
        self._entry_row(card, "收件邮箱", self.var_to)
        tk.Label(card,
                 text="QQ 邮箱：设置 → 账户 → POP3/IMAP/SMTP 服务 → 开启 SMTP 并生成授权码。\n"
                      "授权码不是 QQ 登录密码。默认收件人 227677545@qq.com。",
                 bg=WHITE, fg=HINT, font=(FONT, 8), justify="left", anchor="w").pack(
            fill=tk.X, padx=16, pady=(2, 8))
        row = tk.Frame(card, bg=WHITE)
        row.pack(fill=tk.X, padx=16, pady=(0, 12))
        RoundedButton(row, "发送测试邮件", self.test_email, width=126, height=32,
                      radius=16, bg=PRIMARY_SOFT, fg=PRIMARY, hover_bg="#DCE8FF",
                      parent_bg=WHITE, font=(FONT, 9, "bold")).pack(side=tk.LEFT)
        self.lbl_test = tk.Label(row, text="", bg=WHITE, fg=SECONDARY, font=(FONT, 8))
        self.lbl_test.pack(side=tk.LEFT, padx=10)

    def _theme_key_from_name(self, name: str) -> str:
        for k, v in themes.THEMES.items():
            if v.get("name") == name:
                return k
        return "classic"

    def _theme_preview(self):
        key = self._theme_key_from_name(self.cmb_theme.get())
        pal = themes.palette(key)
        self.lbl_theme_preview.configure(
            text=f"预览：主色 {pal['primary']} · 背景 {pal['bg']} · 卡片 {pal['card']} · 文字 {pal['text']}",
            fg=pal["primary"])

    def _build_personal_page(self):
        page = self._page("personal")
        # 主题
        card = self._card(page)
        self._card_title(card, "主题配色", "切换整套背景、卡片与字体配色；保存后界面立即刷新")
        row = tk.Frame(card, bg=WHITE)
        row.pack(fill=tk.X, padx=16, pady=(4, 4))
        tk.Label(row, text="配色主题", bg=WHITE, fg=TEXT, font=(FONT, 9)).pack(side=tk.LEFT)
        self.cmb_theme = ttk.Combobox(row, values=[v["name"] for v in themes.THEMES.values()],
                                      state="readonly", width=18, font=(FONT, 9))
        self.cmb_theme.set(self.var_theme_name.get())
        self.cmb_theme.pack(side=tk.LEFT, padx=10)
        self.cmb_theme.bind("<<ComboboxSelected>>", lambda e: self._theme_preview())
        self.lbl_theme_preview = tk.Label(card, text="", bg=WHITE, fg=HINT,
                                          font=(FONT, 8), anchor="w")
        self.lbl_theme_preview.pack(fill=tk.X, padx=16, pady=(2, 10))
        self._theme_preview()

        # 动画
        card = self._card(page)
        self._card_title(card, "界面动画", "控制页面切换、按钮悬停与提示条动画；快速连续点击会自动合并")
        self._check_row(card, "启用界面动画", self.var_anim_enabled)
        row = tk.Frame(card, bg=WHITE)
        row.pack(fill=tk.X, padx=16, pady=6)
        tk.Label(row, text="动画类型", bg=WHITE, fg=TEXT, font=(FONT, 9),
                 anchor="w").pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.cmb_anim_type = ttk.Combobox(row, values=["滑动", "淡入", "滑动+淡入", "无"],
                                          state="readonly", width=12, font=(FONT, 9))
        self.cmb_anim_type.set(self.var_anim_type.get())
        self.cmb_anim_type.pack(side=tk.RIGHT)
        self._spin_row(card, "动画时长（毫秒，80-600）", self.var_anim_duration, 80, 600)

        # 背景
        card = self._card(page)
        self._card_title(card, "全局背景图", "仅在软件内绘制，不修改系统壁纸；支持 JPG / PNG / WebP / BMP，不支持动态壁纸")
        row = tk.Frame(card, bg=WHITE)
        row.pack(fill=tk.X, padx=16, pady=(2, 4))
        self.lbl_bg_state = tk.Label(row, text="", bg=WHITE, fg=SECONDARY, font=(FONT, 9),
                                     anchor="w")
        self.lbl_bg_state.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.btn_bg_pick = RoundedButton(row, "选择图片", self._choose_background, width=86,
                                         height=30, radius=15, bg=PRIMARY, fg="#FFFFFF",
                                         hover_bg=PRIMARY_DARK, parent_bg=WHITE, font=(FONT, 9))
        self.btn_bg_pick.pack(side=tk.RIGHT, padx=(6, 0))
        RoundedButton(row, "清除", self._clear_background, width=58, height=30, radius=15,
                      bg=SOFT_BTN, fg=SECONDARY, hover_bg=SOFT_BTN_HOVER, parent_bg=WHITE,
                      font=(FONT, 9)).pack(side=tk.RIGHT)
        self._refresh_bg_state_label()

        row = tk.Frame(card, bg=WHITE)
        row.pack(fill=tk.X, padx=16, pady=6)
        tk.Label(row, text="适配模式", bg=WHITE, fg=TEXT, font=(FONT, 9)).pack(side=tk.LEFT)
        self.cmb_bg_mode = ttk.Combobox(row, values=[label for _k, label in bgmod.MODES],
                                        state="readonly", width=12, font=(FONT, 9))
        self.cmb_bg_mode.set(self.var_bg_mode.get())
        self.cmb_bg_mode.pack(side=tk.LEFT, padx=(8, 16))
        tk.Label(row, text="作用域", bg=WHITE, fg=TEXT, font=(FONT, 9)).pack(side=tk.LEFT)
        self.cmb_bg_scope = ttk.Combobox(row, values=["全局内容区", "仅活动监控页"],
                                         state="readonly", width=13, font=(FONT, 9))
        self.cmb_bg_scope.set(self.var_bg_scope.get())
        self.cmb_bg_scope.pack(side=tk.LEFT, padx=8)
        self._spin_row(card, "背景高斯模糊（0-30）", self.var_bg_blur, 0, 30)
        self._spin_row(card, "前景遮罩不透明度（0-90%）", self.var_bg_overlay, 0, 90)

        row = tk.Frame(card, bg=WHITE)
        row.pack(fill=tk.X, padx=16, pady=(4, 4))
        tk.Label(row, text="纯色 / 渐变颜色", bg=WHITE, fg=TEXT, font=(FONT, 9)).pack(side=tk.LEFT)
        self._color_swatch(row, "纯色", self.var_bg_color)
        self._color_swatch(row, "渐变起", self.var_bg_grad_start)
        self._color_swatch(row, "渐变止", self.var_bg_grad_end)
        tk.Label(card, text="平铺/模糊填充/视差计算量较高，按需选用；视差随鼠标轻微移动。窗口缩放、最小化恢复、跨屏移动时会自动重绘。",
                 bg=WHITE, fg=HINT, font=(FONT, 8), anchor="w", justify="left",
                 wraplength=560).pack(fill=tk.X, padx=16, pady=(2, 4))
        self.lbl_bg_info = tk.Label(card, text="", bg=WHITE, fg=HINT, font=(FONT, 8),
                                    anchor="w", justify="left", wraplength=560)
        self.lbl_bg_info.pack(fill=tk.X, padx=16, pady=(0, 10))

    def _refresh_bg_state_label(self):
        try:
            if self._bg_image_rel:
                self.lbl_bg_state.configure(text="当前背景：" + Path(self._bg_image_rel).name, fg=TEXT)
            else:
                self.lbl_bg_state.configure(text="当前背景：未选择图片（可使用纯色/渐变）", fg=HINT)
        except Exception:
            pass

    def _color_swatch(self, parent, text, var):
        btn = tk.Button(parent, text=text, font=(FONT, 8), fg="#1A1A1A", bg=var.get(),
                        relief=tk.FLAT, bd=0, padx=8, pady=3, cursor="hand2")

        def pick():
            res = colorchooser.askcolor(color=var.get(), title=text, parent=self)
            if res and res[1]:
                var.set(res[1])
                try:
                    btn.configure(bg=res[1])
                except Exception:
                    pass
        btn.configure(command=pick)
        btn.pack(side=tk.LEFT, padx=(8, 4))
        return btn

    def _choose_background(self):
        if getattr(self, "_bg_loading", False):
            return
        path = filedialog.askopenfilename(
            parent=self, title="选择背景图片",
            filetypes=[("图片文件", "*.jpg *.jpeg *.png *.webp *.bmp"),
                       ("所有文件", "*.*")])
        if not path:
            return
        self._bg_loading = True
        try:
            self.btn_bg_pick.set_enabled(False)
            self.btn_bg_pick.set_text("处理中...")
        except Exception:
            pass
        self.lbl_bg_info.configure(text="正在校验图片格式、压缩并保存到应用数据目录...", fg=SECONDARY)

        def work():
            try:
                rel = bgmod.store_image(path, APP_DIR)
                self.after(0, lambda r=rel: self._bg_choose_done(r))
            except Exception as exc:
                self.after(0, lambda e=exc: self._bg_choose_failed(str(e)))
        threading.Thread(target=work, daemon=True, name="BgImport").start()

    def _bg_choose_failed(self, message: str):
        self._bg_loading = False
        try:
            self.btn_bg_pick.set_enabled(True)
            self.btn_bg_pick.set_text("选择图片")
        except Exception:
            pass
        self.lbl_bg_info.configure(text="已拒绝：" + message, fg=RED)
        messagebox.showerror("背景图不可用", message, parent=self)

    def _bg_choose_done(self, rel: str):
        self._bg_loading = False
        try:
            self.btn_bg_pick.set_enabled(True)
            self.btn_bg_pick.set_text("选择图片")
        except Exception:
            pass
        self._bg_image_rel = rel
        self._refresh_bg_state_label()
        self.lbl_bg_info.configure(text="背景图已保存到应用数据目录（原文件删除不影响使用）。", fg=GREEN)
        # 自动检测背景与字体颜色对比度（仅默认浅色/深色方案）
        try:
            key = self._theme_key_from_name(self.cmb_theme.get())
            pal = themes.palette(key)
            base = bgmod.load_base(rel, APP_DIR)
            if base is not None and themes.is_default_theme(key):
                mode = self._bg_mode_from_label(self.cmb_bg_mode.get())
                try:
                    blur = float(self.var_bg_blur.get())
                except Exception:
                    blur = 0
                try:
                    overlay = int(self.var_bg_overlay.get())
                except Exception:
                    overlay = 35
                sample = bgmod.render_background(
                    base, (640, 360), mode=mode, blur=blur, overlay=overlay,
                    overlay_color=pal["bg"], bg_color=self.var_bg_color.get(),
                    grad_start=self.var_bg_grad_start.get(),
                    grad_end=self.var_bg_grad_end.get())
                ratio = bgmod.contrast_with_text(sample, pal["text"])
                if ratio < 3.0:
                    if messagebox.askyesno(
                            "背景与字体颜色过近",
                            f"当前背景与字体颜色对比度较低（{ratio:.2f}），可能影响阅读。\n"
                            "是否自动提高遮罩不透明度以提升可读性？", parent=self):
                        new_overlay = min(85, overlay + 25)
                        self.var_bg_overlay.set(new_overlay)
                        self.lbl_bg_info.configure(
                            text=f"对比度偏低，已自动把遮罩提高到 {new_overlay}%。", fg=GOLD)
        except Exception:
            pass

    def _clear_background(self):
        self._bg_image_rel = ""
        self._refresh_bg_state_label()
        self.lbl_bg_info.configure(text="已清除背景图；保存后生效。", fg=SECONDARY)

    @staticmethod
    def _bg_mode_from_label(label: str) -> str:
        for k, v in bgmod.MODES:
            if v == label:
                return k
        return "cover"

    def reset_defaults(self):
        if not messagebox.askyesno(
                "恢复默认设置",
                "将恢复默认主题、背景、动画与界面选项；\n保留账号、邮箱配置、扫描间隔与扫描时段。\n确定继续？",
                parent=self):
            return
        self._close()
        self.app.reset_defaults()

    def _build_update_page(self):
        page = self._page("update")
        card = self._card(page)
        self._card_title(card, "软件更新", "普通更新只替换 app.pyz；启动器不兼容时才更新启动器")
        row = tk.Frame(card, bg=WHITE)
        row.pack(fill=tk.X, padx=16, pady=(6, 4))
        lv = launcher_version()
        launcher = f"启动器 v{lv}" if lv else "源码运行"
        tk.Label(row, text=f"当前版本 v{APP_VERSION} · {launcher}", bg=WHITE, fg=TEXT,
                 font=(FONT, 9)).pack(side=tk.LEFT)
        self.btn_check_update = RoundedButton(row, "检查更新", self.check_update,
                                              width=104, height=32, radius=16,
                                              bg=PRIMARY, fg="#FFFFFF", hover_bg=PRIMARY_DARK,
                                              parent_bg=WHITE, font=(FONT, 9, "bold"))
        self.btn_check_update.pack(side=tk.RIGHT)
        self.lbl_update_status = tk.Label(card, text="", bg=WHITE, fg=SECONDARY,
                                          font=(FONT, 8), anchor="w", justify="left",
                                          wraplength=540)
        self.lbl_update_status.pack(fill=tk.X, padx=16, pady=(2, 6))
        brow = tk.Frame(card, bg=WHITE)
        brow.pack(fill=tk.X, padx=16, pady=(0, 12))
        RoundedButton(brow, "打开发布页", self.open_releases_page, width=104, height=32,
                      radius=16, bg=SOFT_BTN, fg=TEXT, hover_bg=SOFT_BTN_HOVER,
                      parent_bg=WHITE, font=(FONT, 9)).pack(side=tk.LEFT)
        RoundedButton(brow, "选择本地更新包", self.choose_local_update, width=126,
                      height=32, radius=16, bg=PRIMARY_SOFT, fg=PRIMARY,
                      hover_bg=BORDER, parent_bg=WHITE,
                      font=(FONT, 9, "bold")).pack(side=tk.LEFT, padx=8)

        card_net = self._card(page)
        self._card_title(card_net, "更新网络 / 代理",
                         "加速器开启时优先“跟随系统代理”；若为 PAC 模式或失败，可改用“自定义代理”填写监听端口")
        row = tk.Frame(card_net, bg=WHITE)
        row.pack(fill=tk.X, padx=16, pady=6)
        tk.Label(row, text="代理模式", bg=WHITE, fg=TEXT, font=(FONT, 9)).pack(side=tk.LEFT)
        self.cmb_update_proxy = ttk.Combobox(row, values=["跟随系统代理", "直连", "自定义代理"],
                                             state="readonly", width=13, font=(FONT, 9))
        self.cmb_update_proxy.set(self.var_update_proxy.get())
        self.cmb_update_proxy.pack(side=tk.LEFT, padx=(8, 14))
        tk.Label(row, text="自定义地址", bg=WHITE, fg=TEXT, font=(FONT, 9)).pack(side=tk.LEFT)
        box = tk.Frame(row, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        box.pack(side=tk.LEFT, padx=(8, 0), fill=tk.X, expand=True)
        tk.Entry(box, textvariable=self.var_update_proxy_url, font=(FONT, 9), bd=0,
                 bg=WHITE, fg=TEXT, highlightthickness=0,
                 insertbackground=TEXT).pack(fill=tk.X, padx=8, pady=5)
        self._check_row(card_net, "使用 Windows 证书库校验 HTTPS（代理 CA 已安装到系统时勾选）",
                        self.var_update_trust_store)
        self.lbl_proxy_hint = tk.Label(card_net, text="", bg=WHITE, fg=HINT, font=(FONT, 8),
                                       anchor="w", justify="left", wraplength=540)
        self.lbl_proxy_hint.pack(fill=tk.X, padx=16, pady=(2, 10))
        self._refresh_proxy_hint()

        card2 = self._card(page)
        self._card_title(card2, "更新机制")
        for line in ("· 更新只下载 app.pyz（约 200KB），校验 SHA-256 后替换并重启",
                     "· 如果新版需要新启动器，更新页会提示并同时替换 exe",
                     "· 旧 app.pyz 自动保留为 app.pyz.bak，启动失败时回退",
                     "· 代理/加速器导致在线更新失败时：点“打开发布页”在浏览器下载 app-*.pyz，",
                     "  再点“选择本地更新包”导入，全程不需要程序内网络",
                     "· 配置保存在 %APPDATA%\\4sAutoNotice，更新不会丢失登录与设置"):
            tk.Label(card2, text=line, bg=WHITE, fg=SECONDARY, font=(FONT, 9),
                     anchor="w", justify="left", wraplength=540).pack(fill=tk.X, padx=16, pady=2)
        tk.Frame(card2, bg=WHITE, height=6).pack()

    def _refresh_proxy_hint(self):
        try:
            info = update.describe_proxy()
            mode = info.get("mode", "system")
            proxies = info.get("proxies") or {}
            eff = proxies.get("https") or proxies.get("http") or ""
            if mode == "direct":
                label = "当前：直连（不使用代理）"
            elif mode == "custom":
                label = f"当前：自定义代理 {eff or self.var_update_proxy_url.get()}"
            else:
                label = ("当前：跟随系统代理 " + eff) if eff else "当前：系统未检测到代理，将尝试直连"
            self.lbl_proxy_hint.configure(text=label)
        except Exception:
            pass

    def open_releases_page(self):
        try:
            webbrowser.open(update.RELEASES_URL, new=2)
            self.lbl_update_status.configure(
                text="已打开浏览器发布页：请下载 app-x.y.z.pyz，再用“选择本地更新包”导入。", fg=SECONDARY)
        except Exception:
            messagebox.showinfo("发布页", update.RELEASES_URL, parent=self)

    def choose_local_update(self):
        if not update.can_self_update():
            messagebox.showinfo("本地更新", "当前不是 launcher + app.pyz 运行模式，无法自动替换。", parent=self)
            return
        path = filedialog.askopenfilename(
            parent=self, title="选择下载好的 app.pyz 更新包",
            filetypes=[("app.pyz 更新包", "*.pyz"), ("所有文件", "*.*")])
        if not path:
            return
        try:
            version, temp_path = update.validate_local_update(path, APP_VERSION)
        except Exception as exc:
            messagebox.showerror("更新包不可用", str(exc), parent=self)
            self.lbl_update_status.configure(text="本地更新包校验失败：" + str(exc), fg=RED)
            return
        size = temp_path.stat().st_size if temp_path.exists() else 0
        if not messagebox.askyesno(
                "确认本地更新",
                f"已选择 v{version} 更新包（{size / 1024:.0f} KB）。\n"
                f"将从 v{APP_VERSION} 更新到 v{version}，仅替换 app.pyz 并重启。\n"
                "注意：请确认该包与当前启动器版本兼容。是否继续？", parent=self):
            return
        try:
            update.apply_update_and_restart(temp_path, None, os.getpid())
        except Exception as exc:
            messagebox.showerror("启动更新失败", str(exc), parent=self)
            return
        self._close()
        self.app.on_quit()

    def _build_other_page(self):
        page = self._page("other")
        card = self._card(page)
        self._card_title(card, "常规")
        self._check_row(card, "关闭窗口时最小化到托盘", self.var_tray)
        self._check_row(card, "开机自动启动", self.var_auto)
        tk.Frame(card, bg=WHITE, height=8).pack()
        card_reset = self._card(page)
        self._card_title(card_reset, "恢复默认设置",
                         "恢复默认主题、背景、动画与界面选项；保留账号、邮箱配置、扫描间隔与扫描时段等参数")
        rr = tk.Frame(card_reset, bg=WHITE)
        rr.pack(fill=tk.X, padx=16, pady=(4, 12))
        RoundedButton(rr, "恢复默认设置", self.reset_defaults, width=128, height=34,
                      radius=17, bg="#FDECEC", fg=RED, hover_bg="#FADBD8",
                      parent_bg=WHITE, font=(FONT, 9, "bold")).pack(side=tk.RIGHT)
        card2 = self._card(page)
        self._card_title(card2, "关于")
        tk.Label(card2, text=f"4S 活动监控 电脑端 v{APP_VERSION}\n"
                             "接口与手机端一致 · 默认 5 分钟扫描 · 托盘后台常驻",
                 bg=WHITE, fg=SECONDARY, font=(FONT, 9), justify="left",
                 anchor="w").pack(fill=tk.X, padx=16, pady=(0, 12))

    def _show_page(self, key: str):
        self.current_page = key
        for page in self.setting_pages.values():
            page.pack_forget()
        self.setting_pages[key].pack(fill=tk.BOTH, expand=True)
        for k, tab in self.nav_tabs.items():
            tab.set_selected(k == key)
        try:
            self.content.update_idletasks()
            self.content_canvas.configure(scrollregion=self.content_canvas.bbox("all"))
            self.content_canvas.yview_moveto(0.0)
        except Exception:
            pass

    def _bind_settings_wheel(self, widget):
        try:
            widget.bind("<MouseWheel>", self._on_settings_wheel, add="+")
        except Exception:
            pass
        for child in widget.winfo_children():
            self._bind_settings_wheel(child)

    def _on_settings_wheel(self, event):
        try:
            delta = int(getattr(event, "delta", 0) or 0)
            first, last = self.content_canvas.yview()
            if delta > 0 and first <= 0.0:
                return "break"
            if delta < 0 and last >= 1.0:
                return "break"
            self.content_canvas.yview_scroll(-1 if delta > 0 else 1, "units")
        except Exception:
            pass
        return "break"

    def _close(self):
        try:
            self.grab_release()
        except Exception:
            pass
        self.app.settings_dialog = None
        try:
            self.destroy()
        except Exception:
            pass

    # ------------------------------------------------------------ actions
    def check_update(self):
        try:
            self._apply_fields(save=True)
            self._refresh_proxy_hint()
        except Exception:
            pass
        if not getattr(sys, "frozen", False) or not update.can_self_update():
            messagebox.showinfo(
                "软件更新",
                "自动更新仅支持打包后的 launcher + app.pyz 运行模式，\n"
                "且程序文件夹需要有写入权限。源码运行请手动替换程序。")
            return
        self.btn_check_update.set_enabled(False)
        self.btn_check_update.set_text("检查中...")
        self.lbl_update_status.configure(text="正在检查 GitHub Release...", fg=SECONDARY)

        def work():
            info = update.check_for_update(APP_VERSION)
            self.after(0, lambda: self._on_update_checked(info))
        threading.Thread(target=work, daemon=True, name="UpdateCheck").start()

    def _on_update_checked(self, info):
        try:
            self.btn_check_update.set_enabled(True)
            self.btn_check_update.set_text("检查更新")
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
            self.lbl_update_status.configure(text=f"已是最新版本 v{APP_VERSION}", fg=GREEN)
            messagebox.showinfo("软件更新", f"当前已是最新版本 v{APP_VERSION}。")
            return
        size = f"{info.app_size / 1024:.0f} KB" if info.app_size else "未知"
        notes = (info.notes or "暂无更新说明").strip()
        if len(notes) > 1000:
            notes = notes[:1000] + "..."
        launcher_note = ""
        if info.launcher_required:
            launcher_note = (
                f"\n注意：此版本需要新版启动器（当前 v{info.current_launcher}，"
                f"需要 v{info.min_launcher}）。\n更新时会同时下载并替换启动器。\n")
            self.lbl_update_status.configure(
                text=f"发现新版本 v{info.version}（需要更新启动器）", fg=GOLD)
        else:
            self.lbl_update_status.configure(text=f"发现新版本 v{info.version}", fg=PRIMARY)
        if messagebox.askyesno(
                "发现新版本",
                f"新版本：v{info.version}\n"
                f"程序包：{info.app_name}（{size}）\n"
                f"{launcher_note}\n更新说明：\n{notes}\n\n是否下载并更新？"):
            self._download_update(info)

    def _download_update(self, info):
        win = tk.Toplevel(self)
        win.title("下载更新")
        win.geometry("440x160")
        win.resizable(False, False)
        win.configure(bg=WHITE)
        win.transient(self)
        win.grab_set()
        tk.Label(win, text=f"正在下载 v{info.version}", bg=WHITE, fg=TEXT,
                 font=(FONT, 10, "bold")).pack(pady=(22, 8))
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
                try:
                    if win.winfo_exists():
                        bar.configure(value=percent)
                        status.configure(text=f"{percent}%")
                except Exception:
                    pass
            try:
                self.after(0, apply)
            except Exception:
                pass

        def status_text(text):
            def apply():
                try:
                    if win.winfo_exists():
                        status.configure(text=text)
                except Exception:
                    pass
            try:
                self.after(0, apply)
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
            self.lbl_update_status.configure(text="更新包已下载，可稍后重新检查更新", fg=GOLD)
            return
        if not update.can_self_update():
            messagebox.showinfo("软件更新", "当前不是 launcher + app.pyz 运行模式，无法自动替换。")
            return
        try:
            update.apply_update_and_restart(
                Path(app_path),
                Path(launcher_path) if launcher_path else None,
                os.getpid())
        except Exception as exc:
            messagebox.showerror("启动更新失败", str(exc))
            return
        self._close()
        self.app.on_quit()

    def test_email(self):
        self.lbl_test.configure(text="正在发送...", fg=SECONDARY)
        try:
            port = int(self.var_port.get())
        except Exception:
            port = 465
        email_cfg = _EmailConfigView({
            "smtp_host": self.var_host.get().strip(),
            "smtp_port": port,
            "smtp_user": self.var_user.get().strip(),
            "email_to": self.var_to.get().strip(),
        }, self.var_code.get().strip())

        def done(ok, msg):
            def apply():
                try:
                    self.lbl_test.configure(
                        text=("发送成功" if ok else "失败：" + msg[:50]),
                        fg=GREEN if ok else RED)
                except Exception:
                    pass
            try:
                self.after(0, apply)
            except Exception:
                pass
        notify.send_email_async(email_cfg,
                                "4S活动监控测试邮件",
                                "这是一封来自 4S活动监控电脑端的测试邮件。",
                                "<p>这是一封来自 <b>4S活动监控电脑端</b> 的测试邮件。</p>",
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
        try:
            anim_duration = max(80, min(600, int(self.var_anim_duration.get())))
        except Exception:
            anim_duration = 180
        try:
            bg_blur = max(0, min(30, int(self.var_bg_blur.get())))
        except Exception:
            bg_blur = 0
        try:
            bg_overlay = max(0, min(90, int(self.var_bg_overlay.get())))
        except Exception:
            bg_overlay = 35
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
            "theme": self._theme_key_from_name(self.cmb_theme.get()),
            "anim_enabled": bool(self.var_anim_enabled.get()),
            "anim_type": self._anim_labels.get(self.cmb_anim_type.get(), "slide"),
            "anim_duration": anim_duration,
            "background_mode": self._bg_mode_from_label(self.cmb_bg_mode.get()),
            "background_image": self._bg_image_rel,
            "background_blur": bg_blur,
            "background_overlay": bg_overlay,
            "background_scope": "monitor" if self.cmb_bg_scope.get() == "仅活动监控页" else "global",
            "background_color": self.var_bg_color.get(),
            "background_gradient_start": self.var_bg_grad_start.get(),
            "background_gradient_end": self.var_bg_grad_end.get(),
            "update_proxy_mode": self._proxy_labels.get(self.cmb_update_proxy.get(), "system"),
            "update_proxy_url": (self.var_update_proxy_url.get().strip()
                                 or update.DEFAULT_PROXY_URL),
            "update_trust_store": bool(self.var_update_trust_store.get()),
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
        self._close()
        self.app.apply_settings()
        self.app.toast.show("设置已保存", "success", 2200)
