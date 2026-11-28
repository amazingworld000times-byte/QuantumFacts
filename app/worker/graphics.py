from __future__ import annotations

import logging
import os
import textwrap
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw, ImageFilter, ImageFont

logger = logging.getLogger("tamil_studio.graphics")

FONT_CANDIDATES_TAMIL = [
    # Linux (GitHub Actions Ubuntu / GCP Debian with fonts-noto-core)
    "/usr/share/fonts/truetype/noto/NotoSansTamil-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansTamil-Regular.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansTamil-Bold.ttf",
    "/usr/share/fonts/truetype/lohit-tamil/Lohit-Tamil.ttf",
    # Windows
    "C:/Windows/Fonts/NirmalaB.ttf",
    "C:/Windows/Fonts/Nirmala.ttf",
    "C:/Windows/Fonts/latha.ttf",
    # Fallback sans
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]

FONT_CANDIDATES_LATIN = [
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]


def _has_tamil_chars(text: str) -> bool:
    return any("\u0B80" <= ch <= "\u0BFF" for ch in text)


def load_font(size: int, prefer_tamil: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = FONT_CANDIDATES_TAMIL if prefer_tamil else FONT_CANDIDATES_LATIN + FONT_CANDIDATES_TAMIL
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def hex_to_rgb(hex_color: str, fallback: tuple[int, int, int] = (147, 51, 234)) -> tuple[int, int, int]:
    h = (hex_color or "").strip().lstrip("#")
    if len(h) == 6:
        try:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
        except ValueError:
            return fallback
    return fallback


def _fit_cover(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    src_w, src_h = img.size
    scale = max(target_w / max(1, src_w), target_h / max(1, src_h))
    new_w, new_h = int(round(src_w * scale)), int(round(src_h * scale))
    resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    left = (new_w - target_w) // 2
    top = (new_h - target_h) // 2
    return resized.crop((left, top, left + target_w, top + target_h))


def _make_studio_gradient(width: int, height: int, accent_rgb: tuple[int, int, int]) -> Image.Image:
    img = Image.new("RGB", (width, height), (11, 15, 28))
    draw = ImageDraw.Draw(img)
    r, g, b = accent_rgb
    for y in range(height):
        t = y / max(1, height - 1)
        cr = int(10 + t * (r * 0.16))
        cg = int(15 + t * (g * 0.16))
        cb = int(30 + t * (b * 0.22))
        draw.line([(0, y), (width, y)], fill=(cr, cg, cb))
    return img


def render_broadcast_overlay_png(
    out_path: Path,
    *,
    width: int = 1920,
    height: int = 1080,
    headline: str = "",
    channel_name: str = "Tamil World Pulse AI",
    badge_text: str = "WORLD STORY • AI ANCHOR",
    accent_color: str = "#9333ea",
    anchor_label: str = "",
) -> Path:
    """Create a transparent RGBA PNG news broadcast overlay (bug + lower-third ticker)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    ar, ag, ab = hex_to_rgb(accent_color)
    is_vertical = height > width

    # Top-left live/world story badge
    pad_x = int(width * 0.035)
    pad_y = int(height * 0.035)
    badge_font = load_font(int(height * (0.021 if not is_vertical else 0.018)), prefer_tamil=False)
    channel_font = load_font(int(height * (0.022 if not is_vertical else 0.019)), prefer_tamil=_has_tamil_chars(channel_name))

    draw.rounded_rectangle(
        [pad_x, pad_y, pad_x + int(width * (0.24 if not is_vertical else 0.56)), pad_y + int(height * 0.048)],
        radius=12,
        fill=(ar, ag, ab, 225),
    )
    draw.text((pad_x + 18, pad_y + int(height * 0.011)), badge_text[:30], font=badge_font, fill=(255, 255, 255, 255))

    # Top-right channel bug
    ch_box_w = int(width * (0.22 if not is_vertical else 0.36))
    draw.rounded_rectangle(
        [width - pad_x - ch_box_w, pad_y, width - pad_x, pad_y + int(height * 0.048)],
        radius=12,
        fill=(15, 23, 42, 200),
        outline=(255, 255, 255, 60),
        width=2,
    )
    draw.text(
        (width - pad_x - ch_box_w + 18, pad_y + int(height * 0.011)),
        channel_name[:22],
        font=channel_font,
        fill=(248, 250, 252, 245),
    )

    # Lower-third headline banner
    if headline.strip():
        bar_h = int(height * (0.125 if not is_vertical else 0.11))
        bar_y = height - bar_h - int(height * (0.045 if not is_vertical else 0.12))
        bar_x0 = pad_x
        bar_x1 = width - pad_x

        draw.rounded_rectangle(
            [bar_x0, bar_y, bar_x1, bar_y + bar_h],
            radius=16,
            fill=(10, 15, 30, 215),
            outline=(ar, ag, ab, 220),
            width=3,
        )
        # Left accent strip
        draw.rounded_rectangle([bar_x0, bar_y, bar_x0 + 14, bar_y + bar_h], radius=6, fill=(ar, ag, ab, 255))

        if anchor_label:
            tag_font = load_font(int(height * 0.019), prefer_tamil=_has_tamil_chars(anchor_label))
            draw.text((bar_x0 + 32, bar_y + 12), anchor_label.upper()[:35], font=tag_font, fill=(216, 180, 254, 255))

        h_font = load_font(int(height * (0.032 if not is_vertical else 0.025)), prefer_tamil=_has_tamil_chars(headline))
        wrapped = textwrap.wrap(headline.strip(), width=58 if not is_vertical else 30)[:2]
        text_y = bar_y + (44 if anchor_label else 24)
        for line in wrapped:
            draw.text((bar_x0 + 32, text_y), line, font=h_font, fill=(255, 255, 255, 255))
            text_y += int(height * (0.04 if not is_vertical else 0.032))

    canvas.save(out_path, "PNG")
    return out_path


def render_stat_card_image(
    out_path: Path,
    *,
    headline: str,
    key_points: Iterable[str],
    bg_image_path: Path | None = None,
    width: int = 1920,
    height: int = 1080,
    accent_color: str = "#9333ea",
    channel_name: str = "Tamil World Pulse AI",
) -> Path:
    """Render a crisp broadcast infographic/stat card combining background imagery + key facts."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    accent_rgb = hex_to_rgb(accent_color)
    canvas = _make_studio_gradient(width, height, accent_rgb)

    if bg_image_path and bg_image_path.exists():
        try:
            bg = Image.open(bg_image_path).convert("RGB")
            bg = _fit_cover(bg, width, height).filter(ImageFilter.GaussianBlur(radius=8))
            canvas = Image.blend(canvas, bg, alpha=0.35)
        except Exception as exc:
            logger.debug("Could not blend bg image: %s", exc)

    draw = ImageDraw.Draw(canvas, "RGBA")
    ar, ag, ab = accent_rgb

    # Main frosted infographic card
    margin_x = int(width * 0.07)
    margin_y = int(height * 0.14)
    draw.rounded_rectangle(
        [margin_x, margin_y, width - margin_x, height - int(height * 0.14)],
        radius=28,
        fill=(12, 18, 34, 215),
        outline=(ar, ag, ab, 210),
        width=4,
    )

    # Inset thumbnail image on the right side (for horizontal cards)
    text_max_w = width - 2 * margin_x - 100
    if bg_image_path and bg_image_path.exists() and width > height:
        try:
            inset_w = int(width * 0.31)
            inset_h = int(height * 0.50)
            inset = _fit_cover(Image.open(bg_image_path).convert("RGB"), inset_w, inset_h)
            ix = width - margin_x - inset_w - 48
            iy = margin_y + int((height * 0.72 - inset_h) / 2)
            canvas.paste(inset, (ix, iy))
            draw.rectangle([ix, iy, ix + inset_w, iy + inset_h], outline=(ar, ag, ab, 220), width=4)
            text_max_w = ix - margin_x - 80
        except Exception:
            pass

    title_font = load_font(int(height * 0.045), prefer_tamil=_has_tamil_chars(headline))
    pt_font = load_font(int(height * 0.031), prefer_tamil=True)
    badge_font = load_font(int(height * 0.022), prefer_tamil=False)

    tx = margin_x + 56
    ty = margin_y + 48
    draw.rounded_rectangle([tx, ty, tx + 260, ty + 46], radius=10, fill=(ar, ag, ab, 235))
    draw.text((tx + 20, ty + 10), "KEY FACTS • BRIEFING", font=badge_font, fill=(255, 255, 255, 255))
    ty += 76

    wrap_chars = max(24, int(text_max_w / max(12, int(height * 0.024))))
    for line in textwrap.wrap(headline or "Key Highlights", width=wrap_chars)[:3]:
        draw.text((tx, ty), line, font=title_font, fill=(255, 255, 255, 255))
        ty += int(height * 0.058)

    ty += 24
    points = [str(p).strip() for p in key_points if str(p).strip()][:4]
    if not points:
        points = ["Verified global news briefing", "Explained clearly in Tamil", channel_name]

    for i, pt in enumerate(points, start=1):
        draw.ellipse([tx, ty + 6, tx + 38, ty + 44], fill=(ar, ag, ab, 240))
        draw.text((tx + 12, ty + 10), str(i), font=badge_font, fill=(255, 255, 255, 255))
        pt_lines = textwrap.wrap(pt, width=max(26, wrap_chars + 6))[:2]
        py = ty + 4
        for pl in pt_lines:
            draw.text((tx + 56, py), pl, font=pt_font, fill=(226, 232, 240, 255))
            py += int(height * 0.042)
        ty = max(ty + 68, py + 22)

    canvas.save(out_path, "JPEG", quality=92)
    return out_path


def render_fallback_anchor_plate(
    out_path: Path,
    *,
    anchor_name: str,
    accent_color: str = "#9333ea",
    channel_name: str = "Tamil World Pulse AI",
    width: int = 1280,
    height: int = 720,
) -> Path:
    """Fallback stylized studio plate if image generation APIs are completely offline."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    accent_rgb = hex_to_rgb(accent_color)
    canvas = _make_studio_gradient(width, height, accent_rgb)
    draw = ImageDraw.Draw(canvas, "RGBA")
    ar, ag, ab = accent_rgb

    # Glowing newsroom halo behind silhouette
    cx, cy = width // 2, int(height * 0.44)
    for r_mult, alpha in [(0.34, 45), (0.24, 70), (0.16, 95)]:
        rad = int(height * r_mult)
        draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(ar, ag, ab, alpha))

    # Minimal broadcast presenter silhouette emblem
    head_r = int(height * 0.11)
    draw.ellipse([cx - head_r, cy - head_r - 30, cx + head_r, cy + head_r - 30], fill=(241, 245, 249, 230))
    draw.pieslice(
        [cx - int(width * 0.16), cy + head_r - 20, cx + int(width * 0.16), height + 120],
        start=180,
        end=360,
        fill=(226, 232, 240, 220),
    )

    f_big = load_font(int(height * 0.055), prefer_tamil=False)
    f_sub = load_font(int(height * 0.028), prefer_tamil=False)
    draw.text((64, height - 150), anchor_name, font=f_big, fill=(255, 255, 255, 255))
    draw.text((64, height - 88), f"{channel_name} • AI NEWS PRESENTER", font=f_sub, fill=(216, 180, 254, 255))

    canvas.save(out_path, "JPEG", quality=92)
    return out_path


def render_youtube_thumbnail(
    out_path: Path,
    *,
    headline: str,
    anchor_portrait_path: Path | None,
    topic_image_path: Path | None,
    accent_color: str = "#9333ea",
    channel_name: str = "Tamil World Pulse AI",
) -> Path:
    """Render a 1280x720 high-CTR YouTube thumbnail combining topic graphic + AI anchor + bold headline."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    width, height = 1280, 720
    accent_rgb = hex_to_rgb(accent_color)
    ar, ag, ab = accent_rgb
    canvas = _make_studio_gradient(width, height, accent_rgb)

    # Left half: Topic dramatic visual
    if topic_image_path and topic_image_path.exists():
        try:
            left_img = _fit_cover(Image.open(topic_image_path).convert("RGB"), 760, height)
            canvas.paste(left_img, (0, 0))
        except Exception:
            pass

    # Right half: AI Tamil anchor portrait
    if anchor_portrait_path and anchor_portrait_path.exists():
        try:
            right_img = _fit_cover(Image.open(anchor_portrait_path).convert("RGB"), 560, height)
            canvas.paste(right_img, (width - 560, 0))
        except Exception:
            pass

    # Gradient vignette for readable bold text
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for y in range(int(height * 0.45), height):
        alpha = int(235 * ((y - height * 0.45) / (height * 0.55)))
        draw.line([(0, y), (width, y)], fill=(8, 12, 24, alpha))

    # Divider glow line
    draw.rectangle([715, 0, 725, height], fill=(ar, ag, ab, 230))

    # Top-left breaking badge
    b_font = load_font(30, prefer_tamil=False)
    draw.rounded_rectangle([36, 32, 360, 86], radius=12, fill=(220, 38, 38, 245))
    draw.text((56, 42), "WORLD NEWS • TAMIL", font=b_font, fill=(255, 255, 255, 255))

    # Bold headline banner across bottom-left
    h_text = (headline or "AMAZING WORLD STORY").upper()
    h_font = load_font(58, prefer_tamil=_has_tamil_chars(h_text))
    lines = textwrap.wrap(h_text, width=19)[:2]
    y_pos = height - 210
    for line in lines:
        # Shadow + main text
        draw.text((44, y_pos + 4), line, font=h_font, fill=(0, 0, 0, 230))
        draw.text((40, y_pos), line, font=h_font, fill=(250, 204, 21, 255))
        y_pos += 74

    c_font = load_font(26, prefer_tamil=_has_tamil_chars(channel_name))
    draw.text((42, height - 54), channel_name, font=c_font, fill=(226, 232, 240, 230))

    merged = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
    merged.save(out_path, "JPEG", quality=93)
    return out_path
