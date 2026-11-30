from __future__ import annotations

import logging
import os
import textwrap
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw, ImageFilter, ImageFont

logger = logging.getLogger("tamil_studio.graphics")

FONT_CANDIDATES_TAMIL = [
    # Linux (GitHub Actions Ubuntu / GCP Debian with fonts-noto-core & fonts-noto-extra)
    "/usr/share/fonts/truetype/noto/NotoSansTamil-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansTamil-Regular.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansTamil-Bold.ttf",
    "/usr/share/fonts/truetype/lohit-tamil/Lohit-Tamil.ttf",
    # Windows (Nirmala UI Bold supports BOTH Tamil script & ₹ Rupee symbol cleanly!)
    "C:/Windows/Fonts/NirmalaB.ttf",
    "C:/Windows/Fonts/Nirmala.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]

FONT_CANDIDATES_LATIN = [
    # Linux Noto Sans Bold (supports ₹ cleanly!)
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    # Windows Segoe UI Bold / Nirmala Bold (both support ₹ cleanly!)
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/NirmalaB.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]


def _has_tamil_chars(text: str) -> bool:
    return any("\u0B80" <= ch <= "\u0BFF" for ch in text)


def load_font(size: int, prefer_tamil: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = FONT_CANDIDATES_TAMIL if prefer_tamil else FONT_CANDIDATES_LATIN + FONT_CANDIDATES_TAMIL
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def hex_to_rgb(hex_color: str, fallback: tuple[int, int, int] = (245, 208, 51)) -> tuple[int, int, int]:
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


def _make_warm_comic_gradient(width: int, height: int) -> Image.Image:
    img = Image.new("RGB", (width, height), (20, 22, 32))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        t = y / max(1, height - 1)
        cr = int(28 + t * 18)
        cg = int(24 + t * 14)
        cb = int(34 + t * 10)
        draw.line([(0, y), (width, y)], fill=(cr, cg, cb))
    return img


def _text_width(draw: ImageDraw.ImageDraw, text: str, font: Any) -> int:
    bbox = draw.textbbox((0, 0), text, font=font)
    return max(0, int(bbox[2] - bbox[0]))


def render_pov_card_overlay_png(
    out_path: Path,
    *,
    width: int = 1920,
    height: int = 1080,
    metric_label: str = "",
    metric_value: str = "",
    rule_tag: str = "",
    rule_text: str = "",
    channel_name: str = "QuantumFacts",
    accent_color: str = "#f5d033",
) -> Path:
    """
    Create a sleek transparent RGBA overlay replicating the exact 'POV Panam' visual style:
      - ZERO clunky bottom news bar! (Leaves bottom completely clean for burned-in karaoke captions)
      - Top-Right dark glassmorphic iOS-notification Metric Card (yellow ₹/★ badge + label + 'now' + bold white figure)
      - Top-Left dark charcoal Rule / Takeaway Card with thick golden-yellow (#F5D033) left accent bar
      - Minimal subtle watermark
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    is_vertical = height > width
    gold_r, gold_g, gold_b = hex_to_rgb(accent_color, (245, 208, 51))
    gold_fill = (gold_r, gold_g, gold_b, 255)

    pad_x = int(width * (0.038 if not is_vertical else 0.055))
    pad_y = int(height * (0.042 if not is_vertical else 0.095))  # Vertical Shorts safe zone below top UI

    # 1. Top-Right Glassmorphic iOS-Style Metric Notification Pill
    m_lbl = (metric_label or "").strip().upper()
    m_val = (metric_value or "").strip()
    if m_lbl or m_val:
        lbl_font = load_font(int(height * (0.0175 if not is_vertical else 0.0145)), prefer_tamil=_has_tamil_chars(m_lbl))
        val_font = load_font(int(height * (0.032 if not is_vertical else 0.025)), prefer_tamil=_has_tamil_chars(m_val))
        now_font = load_font(int(height * (0.0155 if not is_vertical else 0.013)), prefer_tamil=False)
        icon_font = load_font(int(height * (0.030 if not is_vertical else 0.024)), prefer_tamil=False)

        icon_d = int(height * (0.062 if not is_vertical else 0.048))
        lbl_w = _text_width(draw, m_lbl[:32], lbl_font)
        val_w = _text_width(draw, m_val[:26], val_font)
        content_w = max(lbl_w + 80, val_w + 30)
        card_w = min(int(width * (0.34 if not is_vertical else 0.88)), max(int(width * (0.22 if not is_vertical else 0.62)), icon_d + content_w + 62))
        card_h = int(height * (0.108 if not is_vertical else 0.082))

        x1 = width - pad_x
        x0 = x1 - card_w
        y0 = pad_y
        y1 = y0 + card_h

        # Soft shadow
        draw.rounded_rectangle([x0 + 5, y0 + 7, x1 + 5, y1 + 7], radius=24, fill=(0, 0, 0, 110))
        # Dark glassmorphic pill
        draw.rounded_rectangle(
            [x0, y0, x1, y1],
            radius=24,
            fill=(15, 20, 32, 224),
            outline=(255, 255, 255, 52),
            width=2,
        )

        # Golden circular icon badge (₹ for rupee metrics, crisp drawn star polygon otherwise — never missing glyph!)
        ix0 = x0 + 20
        iy0 = y0 + (card_h - icon_d) // 2
        draw.ellipse([ix0, iy0, ix0 + icon_d, iy0 + icon_d], fill=gold_fill)
        if any(k in m_val.upper() for k in ("₹", "RS", "LAKH", "CRORE", "K", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9")):
            glyph = "₹"
            gw = _text_width(draw, glyph, icon_font)
            draw.text((ix0 + (icon_d - gw) // 2, iy0 + int(icon_d * 0.16)), glyph, font=icon_font, fill=(18, 22, 34, 255))
        else:
            # Draw clean geometric bolt/diamond emblem (zero font-missing-glyph risk!)
            scx, scy = ix0 + icon_d // 2, iy0 + icon_d // 2
            sr = int(icon_d * 0.28)
            draw.polygon(
                [(scx, scy - sr), (scx + sr, scy), (scx, scy + sr), (scx - sr, scy)],
                fill=(18, 22, 34, 255),
            )

        tx = ix0 + icon_d + 18
        if m_lbl:
            draw.text((tx, y0 + int(card_h * 0.16)), m_lbl[:32], font=lbl_font, fill=(176, 188, 206, 255))
        now_w = _text_width(draw, "now", now_font)
        draw.text((x1 - now_w - 22, y0 + int(card_h * 0.17)), "now", font=now_font, fill=(148, 163, 184, 215))
        if m_val:
            draw.text((tx, y0 + int(card_h * 0.45)), m_val[:26], font=val_font, fill=(255, 255, 255, 255))

    # 2. Top-Left Golden-Accent Rule / Takeaway Card (stacks below metric on 9:16 portrait!)
    r_tag = (rule_tag or "").strip().upper()
    r_txt = (rule_text or "").strip()
    if r_tag or r_txt:
        tag_font = load_font(int(height * (0.019 if not is_vertical else 0.0155)), prefer_tamil=_has_tamil_chars(r_tag))
        body_font = load_font(int(height * (0.025 if not is_vertical else 0.020)), prefer_tamil=_has_tamil_chars(r_txt))

        wrap_cols = 34 if not is_vertical else 32
        lines = textwrap.wrap(r_txt, width=wrap_cols)[:2] if r_txt else []
        line_h = int(height * (0.034 if not is_vertical else 0.027))
        max_line_w = max([_text_width(draw, ln, body_font) for ln in lines] + [_text_width(draw, r_tag, tag_font) + 20, 260])

        card_w = min(int(width * (0.44 if not is_vertical else 0.88)), max_line_w + 64)
        card_h = int(height * (0.052 if not is_vertical else 0.042)) + max(1, len(lines)) * line_h + 18

        rx0 = pad_x
        ry0 = pad_y if not is_vertical else (pad_y + int(height * 0.105) if (m_lbl or m_val) else pad_y)
        rx1 = rx0 + card_w
        ry1 = ry0 + card_h

        # Soft drop shadow
        draw.rounded_rectangle([rx0 + 5, ry0 + 7, rx1 + 5, ry1 + 7], radius=18, fill=(0, 0, 0, 115))
        # Dark charcoal card
        draw.rounded_rectangle(
            [rx0, ry0, rx1, ry1],
            radius=18,
            fill=(16, 20, 30, 228),
            outline=(255, 255, 255, 38),
            width=2,
        )
        # Signature thick golden-yellow left bar (#F5D033)
        bar_w = 12 if not is_vertical else 10
        draw.rounded_rectangle([rx0, ry0, rx0 + bar_w, ry1], radius=6, fill=gold_fill)

        tx = rx0 + bar_w + 20
        ty = ry0 + 16
        if r_tag:
            draw.text((tx, ty), r_tag[:28], font=tag_font, fill=gold_fill)
            ty += int(height * (0.031 if not is_vertical else 0.024))
        for ln in lines:
            draw.text((tx, ty), ln, font=body_font, fill=(248, 250, 252, 255))
            ty += line_h

    # 3. Subtle Channel Watermark (unobtrusive, never blocks captions!)
    if channel_name:
        wm_font = load_font(int(height * (0.017 if not is_vertical else 0.014)), prefer_tamil=_has_tamil_chars(channel_name))
        wm_text = f"@{channel_name.replace(' ', '')}"
        wm_w = _text_width(draw, wm_text, wm_font)
        wm_x = width - pad_x - wm_w
        wm_y = height - int(height * (0.045 if not is_vertical else 0.04))
        draw.text((wm_x + 2, wm_y + 2), wm_text, font=wm_font, fill=(0, 0, 0, 110))
        draw.text((wm_x, wm_y), wm_text, font=wm_font, fill=(255, 255, 255, 130))

    canvas.save(out_path, "PNG")
    return out_path


def render_comic_fallback_card(
    out_path: Path,
    *,
    headline: str,
    key_points: Iterable[str],
    width: int = 1920,
    height: int = 1080,
    accent_color: str = "#f5d033",
    channel_name: str = "QuantumFacts",
) -> Path:
    """Clean warm graphic-novel fallback card only if all free image providers are unreachable."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas = _make_warm_comic_gradient(width, height)
    draw = ImageDraw.Draw(canvas, "RGBA")
    ar, ag, ab = hex_to_rgb(accent_color, (245, 208, 51))
    is_vertical = height > width

    mx = int(width * 0.07)
    my = int(height * (0.28 if is_vertical else 0.22))
    bottom_y = height - int(height * (0.26 if is_vertical else 0.22))
    draw.rounded_rectangle(
        [mx, my, width - mx, bottom_y],
        radius=28,
        fill=(18, 22, 34, 232),
        outline=(ar, ag, ab, 235),
        width=5,
    )
    draw.rounded_rectangle([mx, my, mx + 14, bottom_y], radius=8, fill=(ar, ag, ab, 255))

    title_size = int(width * (0.052 if is_vertical else 0.036))
    pt_size = int(width * (0.034 if is_vertical else 0.023))
    title_font = load_font(title_size, prefer_tamil=_has_tamil_chars(headline))
    pt_font = load_font(pt_size, prefer_tamil=True)

    wrap_title = 22 if is_vertical else 34
    wrap_pt = 32 if is_vertical else 48
    tx, ty = mx + 44, my + 48
    for ln in textwrap.wrap(headline or "POV Story", width=wrap_title)[:3]:
        draw.text((tx, ty), ln, font=title_font, fill=(255, 255, 255, 255))
        ty += int(title_size * 1.32)
    ty += 24
    for pt in [str(p).strip() for p in key_points if str(p).strip()][:3]:
        for pl in textwrap.wrap(f"• {pt}", width=wrap_pt)[:2]:
            if ty + pt_size < bottom_y - 24:
                draw.text((tx, ty), pl, font=pt_font, fill=(226, 232, 240, 255))
                ty += int(pt_size * 1.38)
        ty += 10

    canvas.save(out_path, "JPEG", quality=92)
    return out_path


def render_youtube_thumbnail(
    out_path: Path,
    *,
    headline: str,
    left_comic_path: Path | None = None,
    right_comic_path: Path | None = None,
    left_badge: str = "",
    right_badge: str = "",
    accent_color: str = "#f5d033",
    channel_name: str = "QuantumFacts",
) -> Path:
    """
    100% FACELESS 2D Comic Comparison YouTube Thumbnail (1280x720) — ZERO Anchor Photo!
    Splits two 2D comic panels side-by-side with bold golden 'VS' divider + huge outlined hook text.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    width, height = 1280, 720
    gold_rgb = hex_to_rgb(accent_color, (245, 208, 51))
    gr, gg, gb = gold_rgb
    canvas = _make_warm_comic_gradient(width, height)

    has_left = bool(left_comic_path and left_comic_path.exists())
    has_right = bool(right_comic_path and right_comic_path.exists() and right_comic_path != left_comic_path)

    if has_left and has_right:
        try:
            left_img = _fit_cover(Image.open(left_comic_path).convert("RGB"), 640, height)
            right_img = _fit_cover(Image.open(right_comic_path).convert("RGB"), 640, height)
            canvas.paste(left_img, (0, 0))
            canvas.paste(right_img, (640, 0))
        except Exception:
            pass
    elif has_left:
        try:
            hero_img = _fit_cover(Image.open(left_comic_path).convert("RGB"), width, height)
            canvas.paste(hero_img, (0, 0))
        except Exception:
            pass

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Bottom gradient scrim so huge yellow/white text pops cleanly on mobile!
    for y in range(int(height * 0.42), height):
        alpha = int(242 * ((y - height * 0.42) / (height * 0.58)))
        draw.line([(0, y), (width, y)], fill=(8, 11, 20, alpha))

    # Center split line + golden VS badge when showing two comic scenes
    if has_left and has_right:
        draw.rectangle([634, 0, 646, height], fill=(12, 15, 24, 255))
        draw.rectangle([637, 0, 643, height], fill=(gr, gg, gb, 255))
        cx, cy, rad = 640, 260, 52
        draw.ellipse([cx - rad - 5, cy - rad - 5, cx + rad + 5, cy + rad + 5], fill=(12, 15, 24, 255))
        draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(gr, gg, gb, 255))
        vs_font = load_font(44, prefer_tamil=False)
        vw = _text_width(draw, "VS", vs_font)
        draw.text((cx - vw // 2, cy - 26), "VS", font=vs_font, fill=(15, 18, 28, 255))

    # Top comparison badges
    badge_font = load_font(28, prefer_tamil=False)
    if left_badge.strip():
        lb = left_badge.strip().upper()[:20]
        bw = _text_width(draw, lb, badge_font) + 38
        draw.rounded_rectangle([32, 28, 32 + bw, 82], radius=14, fill=(15, 20, 32, 232), outline=(gr, gg, gb, 245), width=3)
        draw.text((51, 39), lb, font=badge_font, fill=(255, 255, 255, 255))

    if right_badge.strip():
        rb = right_badge.strip().upper()[:20]
        bw = _text_width(draw, rb, badge_font) + 38
        draw.rounded_rectangle([width - 32 - bw, 28, width - 32, 82], radius=14, fill=(220, 38, 38, 238), outline=(255, 255, 255, 220), width=3)
        draw.text((width - 32 - bw + 19, 39), rb, font=badge_font, fill=(255, 255, 255, 255))

    # Huge bold outlined headline across bottom center
    h_text = (headline or "REALITY CHECK | POV").strip()
    h_font = load_font(62, prefer_tamil=_has_tamil_chars(h_text))
    lines = textwrap.wrap(h_text, width=24)[:2]
    y_pos = height - (196 if len(lines) == 2 else 132)
    for idx, line in enumerate(lines):
        lw = _text_width(draw, line, h_font)
        x_pos = max(36, (width - lw) // 2)
        # Thick black comic stroke around text
        for ox in (-4, 0, 4):
            for oy in (-4, 0, 4):
                if ox or oy:
                    draw.text((x_pos + ox, y_pos + oy), line, font=h_font, fill=(0, 0, 0, 245))
        fill_col = (gr, gg, gb, 255) if idx == 0 else (255, 255, 255, 255)
        draw.text((x_pos, y_pos), line, font=h_font, fill=fill_col)
        y_pos += 82

    # Tiny POV pill bottom-right (dynamically sized so text never clips!)
    pov_font = load_font(22, prefer_tamil=False)
    pov_txt = f"{channel_name[:14]} • POV"
    pov_w = _text_width(draw, pov_txt, pov_font) + 32
    draw.rounded_rectangle([width - 28 - pov_w, height - 54, width - 28, height - 18], radius=10, fill=(15, 20, 32, 215))
    draw.text((width - 28 - pov_w + 16, height - 47), pov_txt, font=pov_font, fill=(226, 232, 240, 240))

    merged = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
    merged.save(out_path, "JPEG", quality=93)
    return out_path
