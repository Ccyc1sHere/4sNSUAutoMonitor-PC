"""通用界面组件：圆角按钮、滑入提示、淡入动画。"""
from __future__ import annotations

import tkinter as tk
from typing import Callable, Optional

from themes import palette

_ANIM = {"enabled": True, "type": "slide", "duration": 180}


def set_animation_config(enabled: bool = True, anim_type: str = "slide", duration: int = 180):
    _ANIM["enabled"] = bool(enabled)
    _ANIM["type"] = anim_type or "slide"
    _ANIM["duration"] = max(40, min(1200, int(duration)))


def anim_config() -> dict:
    return _ANIM

FONT = "Microsoft YaHei UI"


def _hex_to_rgb(value: str):
    value = value.lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def _rgb_to_hex(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(x))) for x in rgb)


def mix_color(a: str, b: str, t: float) -> str:
    ra, rb = _hex_to_rgb(a), _hex_to_rgb(b)
    return _rgb_to_hex(tuple(ra[i] + (rb[i] - ra[i]) * t for i in range(3)))


def round_rect_points(x1, y1, x2, y2, r):
    r = min(r, max(0, (x2 - x1) / 2), max(0, (y2 - y1) / 2))
    return [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]


class RoundedButton(tk.Canvas):
    """Canvas 圆角按钮，支持悬停颜色过渡动画。"""

    def __init__(self, parent, text: str, command: Optional[Callable] = None,
                 width: int = 96, height: int = 34, radius: int = 10,
                 bg: str = "", fg: str = "",
                 hover_bg: Optional[str] = None, active_bg: Optional[str] = None,
                 disabled_bg: str = "", parent_bg: Optional[str] = None,
                 font=(FONT, 10, "bold"), border: str = "", padx: int = 10,
                 outline: str = ""):
        pal = palette()
        bg = bg or pal["primary"]
        fg = fg or pal["header_fg"]
        hover_bg = hover_bg or mix_color(bg, pal["card"], 0.20)
        disabled_bg = disabled_bg or pal["border"]
        try:
            pbg = parent_bg or parent.cget("bg")
        except Exception:
            pbg = pal["bg"]
        super().__init__(parent, width=width, height=height, bg=pbg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._text = text
        self._command = command
        self._width = width
        self._height = height
        self._radius = radius
        self._bg = bg
        self._fg = fg
        self._hover_bg = hover_bg
        self._active_bg = active_bg or mix_color(bg, "#000000", 0.12)
        self._disabled_bg = disabled_bg
        self._font = font
        self._border = border
        self._outline = outline
        self._enabled = True
        self._hovering = False
        self._pressed = False
        self._anim_job = None
        self._current_bg = bg

        self._shape = self.create_polygon(round_rect_points(1, 1, width - 1, height - 1, radius),
                                          smooth=True, splinesteps=24, fill=bg,
                                          outline=outline or bg)
        self._label = self.create_text(width / 2, height / 2 + 1, text=text, fill=fg,
                                       font=font, anchor="center")
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _on_enter(self, _e=None):
        if not self._enabled:
            return
        self._hovering = True
        self._animate_to(self._hover_bg)

    def _on_leave(self, _e=None):
        self._hovering = False
        self._pressed = False
        self._animate_to(self._bg if self._enabled else self._disabled_bg)

    def _on_press(self, _e=None):
        if not self._enabled:
            return
        self._pressed = True
        self._animate_to(self._active_bg, steps=3)

    def _on_release(self, event=None):
        if not self._enabled:
            return
        was_pressed = self._pressed
        self._pressed = False
        self._animate_to(self._hover_bg if self._hovering else self._bg, steps=4)
        if was_pressed and self._command:
            try:
                self._command()
            except Exception:
                pass

    def _animate_to(self, target: str, steps: int = 6):
        if self._anim_job:
            try:
                self.after_cancel(self._anim_job)
            except Exception:
                pass
            self._anim_job = None
        start = self._current_bg
        if start == target:
            self._paint(target)
            return
        if not _ANIM["enabled"] or steps <= 1:
            self._paint(target)
            return

        def step(i=1):
            self._anim_job = None
            try:
                if not self.winfo_exists():
                    return
            except Exception:
                return
            color = mix_color(start, target, i / steps)
            self._paint(color)
            if i < steps:
                delay = 14 if steps > 3 else 12
            self._anim_job = self.after(delay, lambda: step(i + 1))
        step(1)

    def _paint(self, color: str):
        self._current_bg = color
        try:
            self.itemconfigure(self._shape, fill=color, outline=self._outline or color)
        except Exception:
            pass

    def set_text(self, text: str):
        self._text = text
        try:
            self.itemconfigure(self._label, text=text)
        except Exception:
            pass

    def set_command(self, command: Optional[Callable]):
        self._command = command

    def set_colors(self, bg: Optional[str] = None, fg: Optional[str] = None,
                   hover_bg: Optional[str] = None):
        if bg:
            self._bg = bg
            self._hover_bg = hover_bg or mix_color(bg, palette()["card"], 0.20)
            self._active_bg = mix_color(bg, "#000000", 0.12)
            if self._enabled:
                self._paint(bg)
        if fg:
            self._fg = fg
            self.itemconfigure(self._label, fill=fg)

    def set_enabled(self, enabled: bool):
        self._enabled = enabled
        try:
            self.configure(cursor="hand2" if enabled else "arrow")
        except Exception:
            pass
        if enabled:
            self._animate_to(self._hover_bg if self._hovering else self._bg)
        else:
            self._paint(self._disabled_bg)
        self.itemconfigure(self._label, fill=self._fg if enabled else "#FFFFFF")

    def set_width(self, width: int):
        self.configure(width=width)
        self._width = width
        self.coords(self._shape, *round_rect_points(1, 1, width - 1, self._height - 1, self._radius))
        self.coords(self._label, width / 2, self._height / 2 + 1)


class PillTab(tk.Canvas):
    """筛选标签，选中时带圆角高亮，带颜色过渡。"""

    def __init__(self, parent, text: str, command: Callable, parent_bg: str = "",
                 width: int = 74, height: int = 32, radius: int = 16):
        pal = palette()
        parent_bg = parent_bg or pal["card"]
        super().__init__(parent, width=width, height=height, bg=parent_bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._text = text
        self._command = command
        self._width = width
        self._height = height
        self._selected = False
        self._hover = False
        self._anim_job = None
        self._current = parent_bg
        self._shape = self.create_polygon(round_rect_points(1, 1, width - 1, height - 1, radius),
                                          smooth=True, splinesteps=24, fill=parent_bg,
                                          outline=parent_bg)
        self._label = self.create_text(width / 2, height / 2 + 1, text=text,
                                       fill=pal["secondary"], font=(FONT, 9), anchor="center")
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonRelease-1>", lambda _e: self._command(self._text))

    def _enter(self, _e=None):
        self._hover = True
        self._refresh()

    def _leave(self, _e=None):
        self._hover = False
        self._refresh()

    def set_selected(self, selected: bool):
        self._selected = selected
        self._refresh()

    def _refresh(self):
        pal = palette()
        if self._selected:
            target_bg, target_fg = pal["primary"], pal["header_fg"]
            font = (FONT, 9, "bold")
        elif self._hover:
            target_bg, target_fg = pal["primary_soft"], pal["primary"]
            font = (FONT, 9)
        else:
            target_bg, target_fg = pal["card"], pal["secondary"]
            font = (FONT, 9)
        if self._anim_job:
            try:
                self.after_cancel(self._anim_job)
            except Exception:
                pass
        start = self._current
        if not _ANIM["enabled"]:
            self._current = target_bg
            self.itemconfigure(self._shape, fill=target_bg, outline=target_bg)
            self.itemconfigure(self._label, fill=target_fg, font=font)
            return

        def step(i=1, steps=5):
            self._anim_job = None
            try:
                if not self.winfo_exists():
                    return
            except Exception:
                return
            color = mix_color(start, target_bg, i / steps)
            self._current = color
            self.itemconfigure(self._shape, fill=color, outline=color)
            if i < steps:
                self._anim_job = self.after(12, lambda: step(i + 1))
            else:
                self.itemconfigure(self._label, fill=target_fg, font=font)
        step(1)


class ToastBanner:
    """窗口顶部滑入提示条。"""

    def __init__(self, root: tk.Tk):
        self.root = root
        pal = palette()
        self.frame = tk.Frame(root, bg=pal["primary"], highlightthickness=0)
        self.dot = tk.Frame(self.frame, bg="#FFFFFF", width=8, height=8)
        self.dot.pack(side=tk.LEFT, padx=(16, 10), pady=14)
        self.label = tk.Label(self.frame, text="", bg=pal["primary"], fg="#FFFFFF",
                              font=(FONT, 10), anchor="w", justify="left")
        self.label.pack(side=tk.LEFT, padx=(0, 14), pady=10)
        self.close = tk.Label(self.frame, text="×", bg=pal["primary"], fg="#DCE6FF",
                              font=(FONT, 13), cursor="hand2", padx=8)
        self.close.pack(side=tk.RIGHT)
        self.close.bind("<Button-1>", lambda _e: self.hide())
        self._job = None
        self._visible = False
        self._width = 520
        self._y = 0

    def _target_y(self) -> int:
        try:
            return max(110, int(self.root.winfo_height()) - 96)
        except Exception:
            return 680

    def show(self, text: str, kind: str = "info", duration: int = 3600):
        pal = palette()
        colors = {"info": pal["primary"], "success": pal["green"],
                  "warning": pal["gold"], "error": pal["red"]}
        bg = colors.get(kind, colors["info"])
        for widget in (self.frame, self.label, self.dot, self.close):
            widget.configure(bg=bg)
        self.label.configure(text=text, fg="#FFFFFF")
        self.close.configure(fg="#EAF1FF")
        self._cancel()
        try:
            width = min(max(360, self.root.winfo_width() - 160), 640)
            target = self._target_y()
            if not self._visible:
                self._y = target + 56
            self._width = width
            self.frame.place(relx=0.5, y=self._y, anchor="n", width=width)
            self.frame.lift()
            self._visible = True
            self._slide_to(target)
        except Exception:
            pass
        if not _ANIM["enabled"]:
            self._job = self.root.after(max(800, duration // 2), self.hide)
        else:
            self._job = self.root.after(duration, self.hide)

    def _slide_to(self, target_y: int, steps: int = 8):
        start = self._y

        def step(i=1):
            if not self._visible:
                return
            y = int(start + (target_y - start) * (i / steps))
            self._y = y
            try:
                self.frame.place_configure(y=y)
            except Exception:
                return
            if i < steps:
                self._job = self.root.after(14, lambda: step(i + 1))
        step(1)

    def hide(self):
        if not self._visible:
            return
        self._visible = False
        self._cancel()
        self._slide_to(self._target_y() + 56, steps=6)
        self._job = self.root.after(110, self._place_hidden)

    def _place_hidden(self):
        if not self._visible:
            try:
                self.frame.place_forget()
            except Exception:
                pass

    def _cancel(self):
        if self._job:
            try:
                self.root.after_cancel(self._job)
            except Exception:
                pass
            self._job = None


def fade_in(window, duration_ms: int = 180):
    """窗口淡入动画（失败时忽略）。"""
    if not _ANIM["enabled"]:
        return
    if duration_ms <= 0:
        return
    try:
        window.attributes("-alpha", 0.0)
    except Exception:
        return
    steps = 10
    interval = max(10, duration_ms // steps)

    def step(i=1):
        try:
            if not window.winfo_exists():
                return
            window.attributes("-alpha", min(1.0, i / steps))
            if i < steps:
                window.after(interval, lambda: step(i + 1))
        except Exception:
            pass
    window.after(10, step)


class ToggleSwitch(tk.Canvas):
    """现代开关，替代原生 Checkbutton。"""

    def __init__(self, parent, variable: tk.BooleanVar, command=None,
                 parent_bg: str = "", width: int = 44, height: int = 24):
        pal = palette()
        parent_bg = parent_bg or pal["card"]
        super().__init__(parent, width=width, height=height, bg=parent_bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.variable = variable
        self.command = command
        self._sw_w = width
        self._sw_h = height
        self._pos = 1.0 if variable.get() else 0.0
        self.bind("<ButtonRelease-1>", self._toggle)
        self._draw()

    def _draw(self):
        self.delete("all")
        pal = palette()
        w, h = self._sw_w, self._sw_h
        col = mix_color(pal["border"], pal["primary"], self._pos)
        r = h / 2.0
        self.create_polygon(round_rect_points(1, 1, w - 1, h - 1, r),
                            smooth=True, splinesteps=20, fill=col, outline=col)
        knob_r = h / 2.0 - 3.0
        x0 = 3.0 + self._pos * (w - h)
        cy = h / 2.0
        self.create_oval(x0, cy - knob_r, x0 + 2 * knob_r, cy + knob_r,
                         fill="#FFFFFF", outline="#FFFFFF")

    def _toggle(self, _e=None):
        self.variable.set(not self.variable.get())
        self._animate()
        if self.command:
            try:
                self.command()
            except Exception:
                pass

    def _animate(self):
        target = 1.0 if self.variable.get() else 0.0
        if not _ANIM["enabled"]:
            self._pos = target
            self._draw()
            return
        start = self._pos
        steps = 6

        def step(i=1):
            try:
                if not self.winfo_exists():
                    return
            except Exception:
                return
            self._pos = start + (target - start) * (i / steps)
            self._draw()
            if i < steps:
                self.after(12, lambda: step(i + 1))
        step(1)

    def refresh(self):
        self._pos = 1.0 if self.variable.get() else 0.0
        self._draw()
