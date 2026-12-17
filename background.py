"""应用内背景图：校验、持久化、压缩与多模式渲染（纯应用内，不调用系统壁纸 API）。"""
from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

ALLOWED = {
    ".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG",
    ".webp": "WEBP", ".bmp": "BMP",
}
SUPPORTED_FORMATS = {"JPEG", "PNG", "WEBP", "BMP"}
MAX_PIXELS = 16_000_000
MAX_SOURCE_BYTES = 15 * 1024 * 1024
MAX_FINAL_BYTES = 10 * 1024 * 1024
MAX_DIM = 3840

MODES = [
    ("stretch", "拉伸填充"),
    ("fit", "适应居中"),
    ("tile", "平铺"),
    ("cover", "居中裁剪"),
    ("smart", "智能裁剪"),
    ("blur_fill", "模糊填充"),
    ("parallax", "视差"),
    ("gradient", "渐变"),
    ("solid", "纯色"),
]
MODE_LABELS = dict(MODES)

_base_cache: dict[str, tuple[float, Image.Image]] = {}


class BackgroundError(Exception):
    pass


def _hex_rgb(value: str, fallback=(245, 247, 250)):
    try:
        s = (value or "").strip().lstrip("#")
        if len(s) == 3:
            s = "".join(ch * 2 for ch in s)
        if len(s) >= 6:
            return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:
        pass
    return fallback


def _open_checked(path: Path) -> Image.Image:
    ext = path.suffix.lower()
    if ext not in ALLOWED:
        raise BackgroundError("仅支持 JPG / PNG / WebP / BMP 静态图片，不支持动态壁纸或该格式")
    try:
        with Image.open(path) as probe:
            probe.verify()
        img = Image.open(path)
        img.load()
    except Exception as exc:
        raise BackgroundError("图片读取失败：文件损坏、伪装扩展名或不是有效图片（%s）" % exc.__class__.__name__)
    actual = (img.format or "").upper()
    if actual not in SUPPORTED_FORMATS:
        raise BackgroundError("不支持的图片实际格式：%s" % (actual or "未知"))
    if actual != ALLOWED[ext]:
        # JPEG 允许 .jpeg，其余必须与实际格式一致
        raise BackgroundError("扩展名与实际文件格式不一致（扩展名 %s，实际 %s），已拒绝" % (ext, actual))
    if getattr(img, "is_animated", False) or getattr(img, "n_frames", 1) > 1:
        raise BackgroundError("不支持动态壁纸（GIF / 动态 WebP 等），已拒绝")
    return img


def _normalize_image(img: Image.Image, source_bytes: int) -> tuple[Image.Image, str, int]:
    has_alpha = img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)
    if has_alpha:
        img = img.convert("RGBA")
    else:
        img = img.convert("RGB")
    width, height = img.size
    need_compress = (width * height > MAX_PIXELS or source_bytes > MAX_SOURCE_BYTES
                     or max(width, height) > MAX_DIM)
    if not need_compress:
        fmt = "PNG" if img.mode == "RGBA" else "JPEG"
        return img, fmt, 90
    scale = min(MAX_DIM / max(1, width), MAX_DIM / max(1, height))
    if width * height > MAX_PIXELS:
        scale = min(scale, (MAX_PIXELS / float(width * height)) ** 0.5)
    scale = min(1.0, scale)
    new_size = (max(1, int(width * scale)), max(1, int(height * scale)))
    img = img.resize(new_size, Image.LANCZOS)
    # 先尝试保留 alpha 的 PNG；过大则转 JPEG 再压
    if img.mode == "RGBA":
        try:
            return img, "PNG", 90
        except Exception:
            pass
    return img, "JPEG", 86


def _save_compressed(img: Image.Image, target: Path):
    """保存并限制最终大小；仍过大则返回 False。"""
    fmt = "PNG" if img.mode == "RGBA" else "JPEG"
    for quality, scale in ((90, 1.0), (85, 1.0), (80, 0.9), (75, 0.8), (70, 0.7), (65, 0.6)):
        work = img
        if scale < 1.0:
            work = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.LANCZOS)
        tmp = target.with_suffix(target.suffix + ".tmp")
        try:
            if fmt == "PNG":
                work.save(tmp, format="PNG", optimize=True)
            else:
                rgb = work.convert("RGB") if work.mode != "RGB" else work
                rgb.save(tmp, format="JPEG", quality=quality, optimize=True)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass
            continue
        if tmp.exists() and tmp.stat().st_size <= MAX_FINAL_BYTES:
            os.replace(tmp, target)
            return True
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
    return False


def store_image(source: str, app_dir: Path) -> str:
    """校验、必要时压缩并复制到应用数据目录；返回相对 APP_DIR 的路径。"""
    src = Path(source)
    if not src.exists() or not src.is_file():
        raise BackgroundError("图片文件不存在")
    ext = src.suffix.lower()
    if ext not in ALLOWED:
        raise BackgroundError("仅支持 JPG / PNG / WebP / BMP 静态图片")
    size = src.stat().st_size
    if size <= 0:
        raise BackgroundError("图片文件为空")
    img = _open_checked(src)
    orig_w, orig_h = img.size
    src_bytes = size
    img, fmt, _q = _normalize_image(img, src_bytes)
    # 需要压缩的情形：分辨率/体积超过阈值
    need_compress = (orig_w * orig_h > MAX_PIXELS or src_bytes > MAX_SOURCE_BYTES
                     or max(orig_w, orig_h) > MAX_DIM)
    out_dir = Path(app_dir) / "backgrounds"
    out_dir.mkdir(parents=True, exist_ok=True)
    data = img.tobytes() if img.width * img.height < 4_000_000 else str((orig_w, orig_h, src_bytes)).encode()
    digest = hashlib.sha1(data).hexdigest()[:10]
    if need_compress:
        out_ext = ".png" if fmt == "PNG" else ".jpg"
    else:
        out_ext = ".jpg" if ext in (".jpg", ".jpeg") else ext
    target = out_dir / f"bg_{digest}{out_ext}"
    try:
        if need_compress:
            if not _save_compressed(img, target):
                raise BackgroundError("图片过大且无法压缩到可接受大小，已拒绝")
        else:
            shutil.copy2(src, target)
        if target.stat().st_size > MAX_FINAL_BYTES:
            target.unlink(missing_ok=True)
            raise BackgroundError("图片处理后仍过大，已拒绝")
    except BackgroundError:
        raise
    except Exception as exc:
        raise BackgroundError("保存背景图失败：%s" % exc)
    return f"backgrounds/{target.name}"


def resolve_image(rel: str, app_dir: Path) -> Path | None:
    if not rel:
        return None
    try:
        rel_path = Path(rel)
        if rel_path.is_absolute() or ".." in rel_path.parts:
            return None
        path = Path(app_dir) / rel_path
        return path if path.exists() and path.is_file() else None
    except Exception:
        return None


def load_base(rel: str, app_dir: Path) -> Image.Image | None:
    path = resolve_image(rel, app_dir)
    if path is None:
        return None
    try:
        mtime = path.stat().st_mtime
        key = str(path)
        hit = _base_cache.get(key)
        if hit and hit[0] == mtime:
            return hit[1]
        img = Image.open(path)
        img.load()
        img = img.convert("RGBA") if img.mode in ("RGBA", "LA", "P") else img.convert("RGB")
        if len(_base_cache) > 6:
            _base_cache.clear()
        _base_cache[key] = (mtime, img)
        return img
    except Exception:
        return None


def _gradient(size, c1, c2):
    w, h = size
    top, bottom = _hex_rgb(c1, (36, 95, 230)), _hex_rgb(c2, (123, 97, 255))
    grad = Image.new("RGB", (1, h))
    px = grad.load()
    for y in range(h):
        t = y / max(1, h - 1)
        px[0, y] = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
    return grad.resize((w, h))


def _smart_center(img: Image.Image):
    """用亮度+边缘能量估算主体中心，失败时回退中心。"""
    try:
        small = img.convert("L").resize((64, 64))
        edges = small.filter(ImageFilter.FIND_EDGES)
        sp = small.load()
        ep = edges.load()
        sx = sy = total = 0.0
        for y in range(64):
            for x in range(64):
                weight = (ep[x, y] * 0.7 + sp[x, y] * 0.3) ** 2
                sx += x * weight
                sy += y * weight
                total += weight
        if total <= 0:
            return (0.5, 0.5)
        cx = min(0.85, max(0.15, (sx / total) / 63.0))
        cy = min(0.85, max(0.15, (sy / total) / 63.0))
        return (cx, cy)
    except Exception:
        return (0.5, 0.5)


def _fit(img: Image.Image, size):
    w, h = size
    scale = min(w / max(1, img.width), h / max(1, img.height))
    nw, nh = max(1, int(img.width * scale)), max(1, int(img.height * scale))
    resized = img.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new("RGBA" if img.mode == "RGBA" else "RGB", size, (0, 0, 0, 0) if img.mode == "RGBA" else (0, 0, 0))
    canvas.paste(resized, ((w - nw) // 2, (h - nh) // 2), resized if resized.mode == "RGBA" else None)
    return canvas


def _cover(img: Image.Image, size, centering=(0.5, 0.5)):
    return ImageOps.fit(img, size, method=Image.LANCZOS, centering=centering)


def _tile(img: Image.Image, size):
    w, h = size
    canvas = img.copy()
    # 小图按平板尺寸平铺；大图先缩到不超过窗口大小，避免只显示局部
    if img.width > w or img.height > h:
        scale = min(w / img.width, h / img.height, 1.0)
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.LANCZOS)
    tw, th = img.size
    out = Image.new("RGBA" if img.mode == "RGBA" else "RGB", size)
    for y in range(0, h, max(1, th)):
        for x in range(0, w, max(1, tw)):
            out.paste(img, (x, y))
    return out


def render_background(img: Image.Image | None, size, mode: str = "cover", blur: float = 0,
                      overlay: int = 35, overlay_color: str = "#F5F7FA",
                      bg_color: str = "#F5F7FA", grad_start: str = "#245FE6",
                      grad_end: str = "#7B61FF", offset=(0.5, 0.5),
                      tone: float = 0.0) -> Image.Image:
    w, h = max(1, int(size[0])), max(1, int(size[1]))
    size = (w, h)
    base_rgb = _hex_rgb(bg_color, (245, 247, 250))
    if mode == "solid":
        out = Image.new("RGB", size, base_rgb)
    elif mode == "gradient":
        out = _gradient(size, grad_start, grad_end)
    elif img is None:
        out = Image.new("RGB", size, base_rgb)
    else:
        work = img
        if mode == "stretch":
            out = work.resize(size, Image.LANCZOS)
        elif mode == "fit":
            fg = _fit(work, size)
            bg = Image.new("RGBA" if fg.mode == "RGBA" else "RGB", size, base_rgb + (255,) if fg.mode == "RGBA" else base_rgb)
            if fg.mode == "RGBA":
                bg.alpha_composite(fg)
            else:
                bg.paste(fg, (0, 0))
            out = bg
        elif mode == "tile":
            out = _tile(work, size)
        elif mode == "smart":
            out = _cover(work, size, _smart_center(work))
        elif mode == "blur_fill":
            bg = _cover(work, size).filter(ImageFilter.GaussianBlur(max(10, min(w, h) // 28)))
            fg = _fit(work, size)
            if fg.mode == "RGBA":
                bg = bg.convert("RGBA")
                bg.alpha_composite(fg)
                out = bg
            else:
                bg = bg.convert("RGB")
                bg.paste(fg, (0, 0))
                out = bg
        elif mode == "parallax":
            scale = 1.16
            sw, sh = max(w, int(w * scale)), max(h, int(h * scale))
            big = _cover(work, (sw, sh))
            ox, oy = offset
            max_dx, max_dy = sw - w, sh - h
            sx = int(max(0, min(max_dx, max_dx * (0.5 + (ox - 0.5) * 0.9))))
            sy = int(max(0, min(max_dy, max_dy * (0.5 + (oy - 0.5) * 0.9))))
            out = big.crop((sx, sy, sx + w, sy + h))
        else:  # cover
            out = _cover(work, size)
        out = out.convert("RGB") if out.mode == "RGBA" and mode not in ("fit", "blur_fill") else out
    if blur and blur > 0 and mode not in ("solid", "gradient"):
        try:
            radius = float(blur) * max(1.0, min(w, h) / 800.0)
            out = out.filter(ImageFilter.GaussianBlur(radius))
        except Exception:
            pass
    if tone and abs(tone) > 0.01:
        try:
            out = ImageEnhance.Brightness(out).enhance(1.0 + tone)
        except Exception:
            pass
    if overlay and overlay > 0:
        try:
            ov = Image.new("RGBA", size, _hex_rgb(overlay_color, base_rgb) + (int(max(0, min(100, overlay)) * 2.55),))
            base = out.convert("RGBA")
            base.alpha_composite(ov)
            out = base.convert("RGB")
        except Exception:
            pass
    return out.convert("RGB")


def average_luminance(img: Image.Image) -> float:
    try:
        small = img.convert("L").resize((32, 32))
        px = list(small.getdata())
        return sum(px) / max(1, len(px))
    except Exception:
        return 128.0


def relative_luminance_rgb(rgb) -> float:
    def channel(v):
        v = v / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast_with_text(bg_image: Image.Image, text_hex: str) -> float:
    lum = average_luminance(bg_image) / 255.0
    l1 = relative_luminance_rgb(_hex_rgb(text_hex, (26, 26, 26)))
    l2 = (lum / 12.92) if lum <= 0.03928 else (((lum + 0.055) / 1.055) ** 2.4)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)
