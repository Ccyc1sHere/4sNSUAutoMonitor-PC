"""主题与配色定义。"""
from __future__ import annotations

THEMES = {
    "classic": {
        "name": "经典蓝白", "primary": "#245FE6", "primary_dark": "#1A4FC7",
        "primary_soft": "#EEF4FF", "bg": "#F5F7FA", "card": "#FFFFFF",
        "text": "#1A1A1A", "secondary": "#666666", "hint": "#999999",
        "border": "#EBEEF5", "hover": "#F7FAFF", "gold": "#E6A817",
        "green": "#16A085", "red": "#E74C3C", "soft_btn": "#EEF1F6",
        "soft_btn_hover": "#E2E7F0", "header_fg": "#FFFFFF", "header_sub": "#D6E3FF",
    },
    "ocean": {
        "name": "深海蓝", "primary": "#1769E0", "primary_dark": "#0F52BA",
        "primary_soft": "#E6F0FF", "bg": "#EEF4FB", "card": "#FFFFFF",
        "text": "#10243E", "secondary": "#52657A", "hint": "#8A9BB0",
        "border": "#DCE6F2", "hover": "#F3F8FF", "gold": "#D99A00",
        "green": "#0E9F8A", "red": "#E05252", "soft_btn": "#E4EEF9",
        "soft_btn_hover": "#D5E4F5", "header_fg": "#FFFFFF", "header_sub": "#D6E8FF",
    },
    "forest": {
        "name": "森林绿", "primary": "#1F8A5B", "primary_dark": "#166B46",
        "primary_soft": "#E7F5EE", "bg": "#F1F7F3", "card": "#FFFFFF",
        "text": "#163325", "secondary": "#4F6B5B", "hint": "#8AA093",
        "border": "#DDEBE2", "hover": "#F2FAF6", "gold": "#C99A1A",
        "green": "#1F9D6B", "red": "#D9534F", "soft_btn": "#E4F0E9",
        "soft_btn_hover": "#D6E8DE", "header_fg": "#FFFFFF", "header_sub": "#D6F0E2",
    },
    "sunset": {
        "name": "暖阳橙", "primary": "#E06A2B", "primary_dark": "#B9501A",
        "primary_soft": "#FFF0E6", "bg": "#FFF7F1", "card": "#FFFFFF",
        "text": "#33221A", "secondary": "#7A6154", "hint": "#A69084",
        "border": "#F2E2D8", "hover": "#FFF3EA", "gold": "#D99A00",
        "green": "#2E9E7E", "red": "#D9534F", "soft_btn": "#F5E9E0",
        "soft_btn_hover": "#EEDDD1", "header_fg": "#FFFFFF", "header_sub": "#FFE1CC",
    },
    "sakura": {
        "name": "樱花粉", "primary": "#D95C8A", "primary_dark": "#B8436E",
        "primary_soft": "#FDEBF2", "bg": "#FFF5F8", "card": "#FFFFFF",
        "text": "#3A2430", "secondary": "#765A66", "hint": "#A68B97",
        "border": "#F5DDE6", "hover": "#FFF0F5", "gold": "#D9A000",
        "green": "#2E9E7E", "red": "#D9534F", "soft_btn": "#F7E5EC",
        "soft_btn_hover": "#F0D6E0", "header_fg": "#FFFFFF", "header_sub": "#FFE0EC",
    },
    "lavender": {
        "name": "莫兰迪紫", "primary": "#6C5CE7", "primary_dark": "#5546C8",
        "primary_soft": "#EFEDFF", "bg": "#F5F4FB", "card": "#FFFFFF",
        "text": "#27243D", "secondary": "#625D7A", "hint": "#9893AD",
        "border": "#E4E1F2", "hover": "#F4F2FF", "gold": "#C9971C",
        "green": "#1E9E8A", "red": "#D9534F", "soft_btn": "#E9E6F7",
        "soft_btn_hover": "#DDD8F0", "header_fg": "#FFFFFF", "header_sub": "#E4E0FF",
    },
    "mono": {
        "name": "极简灰", "primary": "#3A3F4B", "primary_dark": "#272B34",
        "primary_soft": "#EEF0F3", "bg": "#F4F5F7", "card": "#FFFFFF",
        "text": "#1F2329", "secondary": "#5F6672", "hint": "#9AA1AD",
        "border": "#E3E6EB", "hover": "#F7F8FA", "gold": "#B58900",
        "green": "#2E8B6E", "red": "#C94A4A", "soft_btn": "#E8EAEE",
        "soft_btn_hover": "#DBDEE4", "header_fg": "#FFFFFF", "header_sub": "#D9DDE4",
    },
    "midnight": {
        "name": "暗夜黑", "primary": "#4F8CFF", "primary_dark": "#2F6FE0",
        "primary_soft": "#1E2D48", "bg": "#0F1420", "card": "#171E2E",
        "text": "#EEF2FA", "secondary": "#A9B4C8", "hint": "#74809A",
        "border": "#263149", "hover": "#1D273B", "gold": "#F0B429",
        "green": "#2EC4A6", "red": "#FF6B6B", "soft_btn": "#222C40",
        "soft_btn_hover": "#2C3850", "header_fg": "#FFFFFF", "header_sub": "#C9DBFF",
    },
}

DEFAULT_THEME = "classic"
_current = DEFAULT_THEME


def set_theme(key: str):
    global _current
    _current = key if key in THEMES else DEFAULT_THEME
    return _current


def current_theme() -> str:
    return _current


def palette(key: str | None = None) -> dict:
    return THEMES.get(key or _current, THEMES[DEFAULT_THEME])


def is_default_theme(key: str | None = None) -> bool:
    return (key or _current) in ("classic", "midnight")
