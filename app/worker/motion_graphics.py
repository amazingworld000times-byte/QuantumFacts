from __future__ import annotations

import logging
import math
import subprocess
import textwrap
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from app.worker.graphics import _fit_cover, _has_tamil_chars, _make_warm_comic_gradient, _text_width, hex_to_rgb, load_font

logger = logging.getLogger("tamil_studio.motion")


def _ease_out_cubic(t: float) -> float:
    x = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - x) ** 3


def _ease_out_back(t: float) -> float:
    x = max(0.0, min(1.0, t))
    c1 = 1.70158
    c3 = c1 + 1.0
    return 1.0 + c3 * ((x - 1.0) ** 3) + c1 * ((x - 1.0) ** 2)


def _prepare_blurred_backdrop(bg_image_path: Path | None, width: int, height: int) -> Image.Image:
    """Create a rich, softly blurred & subtly darkened comic backdrop so animated charts & questions pop."""
    if bg_image_path and bg_image_path.exists():
        try:
            raw = Image.open(bg_image_path).convert("RGB")
            fitted = _fit_cover(raw, width, height)
            blurred = fitted.filter(ImageFilter.GaussianBlur(radius=14))
            dark = Image.new("RGB", (width, height), (11, 15, 26))
            return Image.blend(blurred, dark, alpha=0.58)
        except Exception:
            pass
    return _make_warm_comic_gradient(width, height)


def _format_inr_short(val: float, suffix_hint: str = "") -> str:
    """Format animated counting rupee figures cleanly while respecting Crore / Lakh / K / plain numbers."""
    hint = (suffix_hint or "").lower()
    prefix = "₹" if ("₹" in hint or "rs" in hint or "lakh" in hint or "crore" in hint or "k" in hint) else ""
    if "crore" in hint or "cr" in hint:
        return f"{prefix}{val:.2f} Cr"
    if "lakh" in hint or re_has_l(hint):
        return f"{prefix}{val:.1f}L"
    if val >= 1000:
        return f"{prefix}{int(round(val)):,}"
    if float(val).is_integer():
        return f"{prefix}{int(round(val))}"
    return f"{prefix}{val:.1f}"


def re_has_l(s: str) -> bool:
    return "l " in s or s.endswith("l") or "l+" in s


def _pipe_frames_to_mp4(
    frame_iter,
    out_mp4: Path,
    width: int,
    height: int,
    fps: int = 30,
    total_frames: int = 0,
) -> Path:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}",
        "-r", str(fps),
        "-i", "-",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "20",
        "-pix_fmt", "yuv420p",
        "-an",
        str(out_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    written = 0
    last_bytes: bytes | None = None
    try:
        for img in frame_iter:
            last_bytes = img.tobytes()
            proc.stdin.write(last_bytes)
            written += 1
        # Reuse final settled frame bytes for the calm reading hold after all animations finish (4x faster!)
        if total_frames > written and last_bytes is not None:
            for _ in range(total_frames - written):
                proc.stdin.write(last_bytes)
        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="ignore") if proc.stderr else ""
        rc = proc.wait(timeout=180)
        if rc != 0:
            raise RuntimeError(f"Motion graphic FFmpeg failed (rc={rc}): {stderr[-500:]}")
    finally:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()
    return out_mp4


def _draw_ambient_glow(draw: ImageDraw.ImageDraw, width: int, height: int, progress: float, accent_rgb: tuple[int, int, int]) -> None:
    """Subtle drifting golden light orbs & grid sheen so the background is always alive."""
    ar, ag, ab = accent_rgb
    cx1 = int(width * (0.18 + 0.08 * math.sin(progress * math.pi * 2)))
    cy1 = int(height * (0.24 + 0.05 * math.cos(progress * math.pi * 2)))
    r1 = int(min(width, height) * 0.22)
    draw.ellipse([cx1 - r1, cy1 - r1, cx1 + r1, cy1 + r1], fill=(ar, ag, ab, 22))

    cx2 = int(width * (0.82 - 0.07 * math.sin(progress * math.pi * 2)))
    cy2 = int(height * (0.72 - 0.05 * math.cos(progress * math.pi * 2)))
    r2 = int(min(width, height) * 0.25)
    draw.ellipse([cx2 - r2, cy2 - r2, cx2 + r2, cy2 + r2], fill=(56, 189, 248, 18))


def render_animated_question_clip(
    out_mp4: Path,
    *,
    question_text: str,
    subtitle_hint: str = "THINK ABOUT THIS",
    bg_image_path: Path | None = None,
    duration: float = 4.5,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    accent_color: str = "#f5d033",
) -> Path:
    """
    30fps Animated Burning Question Beat:
      - Glowing '?' badge bounces in with spring overshoot
      - Golden accent bar sweeps smoothly left-to-right
      - Bold Question lines slide & fade up cleanly over blurred comic backdrop!
    """
    base_bg = _prepare_blurred_backdrop(bg_image_path, width, height)
    ar, ag, ab = hex_to_rgb(accent_color, (245, 208, 51))
    is_vertical = height > width
    total_frames = max(fps, int(round(duration * fps)))

    tag_font = load_font(int(height * (0.022 if not is_vertical else 0.018)), prefer_tamil=_has_tamil_chars(subtitle_hint))
    q_font = load_font(int(height * (0.050 if not is_vertical else 0.036)), prefer_tamil=_has_tamil_chars(question_text))
    badge_font = load_font(int(height * (0.068 if not is_vertical else 0.052)), prefer_tamil=False)

    wrap_cols = 30 if not is_vertical else 22
    lines = textwrap.wrap((question_text or "Who really wins after 10 years?").strip(), width=wrap_cols)[:4]
    line_h = int(height * (0.068 if not is_vertical else 0.048))

    anim_frames = min(total_frames, int(round(2.4 * fps)))

    def _frames():
        for f in range(anim_frames):
            t = f / float(fps)
            prog = f / max(1.0, total_frames - 1)
            canvas = base_bg.copy().convert("RGBA")
            ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            draw = ImageDraw.Draw(ov)
            _draw_ambient_glow(draw, width, height, prog, (ar, ag, ab))

            # Card container slides smoothly up
            card_p = _ease_out_cubic(t / 0.55)
            card_w = int(width * (0.78 if not is_vertical else 0.88))
            card_h = int(height * (0.50 if not is_vertical else 0.36))
            cx0 = (width - card_w) // 2
            cy0 = int((height - card_h) // 2 - (height * 0.05) + (1.0 - card_p) * 70)
            cx1, cy1 = cx0 + card_w, cy0 + card_h

            alpha_card = int(225 * card_p)
            draw.rounded_rectangle(
                [cx0, cy0, cx1, cy1],
                radius=30,
                fill=(13, 18, 30, alpha_card),
                outline=(ar, ag, ab, int(230 * card_p)),
                width=4,
            )

            # Spring-bouncing '?' emblem
            q_scale = _ease_out_back(max(0.0, (t - 0.12) / 0.50))
            rad = max(8, int(height * (0.055 if not is_vertical else 0.042) * q_scale))
            qcx = width // 2
            qcy = cy0 + int(height * (0.095 if not is_vertical else 0.068))
            if q_scale > 0.05:
                draw.ellipse([qcx - rad, qcy - rad, qcx + rad, qcy + rad], fill=(ar, ag, ab, 255))
                qw = _text_width(draw, "?", badge_font)
                draw.text((qcx - qw // 2, qcy - int(rad * 0.72)), "?", font=badge_font, fill=(14, 18, 30, 255))

            # Tag label
            tag_p = _ease_out_cubic(max(0.0, (t - 0.25) / 0.4))
            if tag_p > 0.02:
                tag_txt = (subtitle_hint or "THINK ABOUT THIS").upper()[:36]
                tw = _text_width(draw, tag_txt, tag_font)
                draw.text(
                    ((width - tw) // 2, qcy + rad + 18),
                    tag_txt,
                    font=tag_font,
                    fill=(ar, ag, ab, int(255 * tag_p)),
                )

            # Sweeping golden beam
            beam_p = _ease_out_cubic(max(0.0, (t - 0.30) / 0.55))
            beam_half = int((card_w * 0.28) * beam_p)
            beam_y = qcy + rad + int(height * (0.055 if not is_vertical else 0.042))
            if beam_half > 4:
                draw.rounded_rectangle([width // 2 - beam_half, beam_y, width // 2 + beam_half, beam_y + 5], radius=3, fill=(ar, ag, ab, 255))

            # Staggered question lines sliding up
            ty = beam_y + int(height * (0.036 if not is_vertical else 0.028))
            for idx, ln in enumerate(lines):
                lp = _ease_out_cubic(max(0.0, (t - 0.42 - idx * 0.16) / 0.42))
                if lp > 0.02:
                    lw = _text_width(draw, ln, q_font)
                    lx = (width - lw) // 2
                    ly = int(ty + (1.0 - lp) * 28)
                    draw.text((lx + 3, ly + 3), ln, font=q_font, fill=(0, 0, 0, int(190 * lp)))
                    draw.text((lx, ly), ln, font=q_font, fill=(255, 255, 255, int(255 * lp)))
                ty += line_h

            yield Image.alpha_composite(canvas, ov).convert("RGB")

    return _pipe_frames_to_mp4(_frames(), out_mp4, width, height, fps=fps, total_frames=total_frames)


def render_animated_comparison_chart_clip(
    out_mp4: Path,
    *,
    chart_title: str,
    left_label: str,
    left_value: float,
    left_display: str,
    right_label: str,
    right_value: float,
    right_display: str,
    winner_note: str = "",
    bg_image_path: Path | None = None,
    duration: float = 5.0,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    accent_color: str = "#f5d033",
) -> Path:
    """
    30fps Animated Side-by-Side Rupee Comparison Bar Chart:
      - Two bars grow smoothly from 0% to target height with ease-out animation
      - Live rupee numbers count up above each bar!
      - Glowing winner/insight pill bounces in at the climax!
    """
    base_bg = _prepare_blurred_backdrop(bg_image_path, width, height)
    ar, ag, ab = hex_to_rgb(accent_color, (245, 208, 51))
    is_vertical = height > width
    total_frames = max(fps, int(round(duration * fps)))

    lv = max(1.0, float(left_value or 1.0))
    rv = max(1.0, float(right_value or 1.0))
    max_v = max(lv, rv)
    l_ratio = lv / max_v
    r_ratio = rv / max_v

    title_font = load_font(int(height * (0.036 if not is_vertical else 0.027)), prefer_tamil=_has_tamil_chars(chart_title))
    val_font = load_font(int(height * (0.038 if not is_vertical else 0.028)), prefer_tamil=_has_tamil_chars(left_display + right_display))
    lbl_font = load_font(int(height * (0.025 if not is_vertical else 0.020)), prefer_tamil=_has_tamil_chars(left_label + right_label))
    win_font = load_font(int(height * (0.023 if not is_vertical else 0.018)), prefer_tamil=_has_tamil_chars(winner_note))

    anim_frames = min(total_frames, int(round(2.4 * fps)))

    def _frames():
        for f in range(anim_frames):
            t = f / float(fps)
            prog = f / max(1.0, total_frames - 1)
            canvas = base_bg.copy().convert("RGBA")
            ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            draw = ImageDraw.Draw(ov)
            _draw_ambient_glow(draw, width, height, prog, (ar, ag, ab))

            card_p = _ease_out_cubic(t / 0.45)
            card_w = int(width * (0.80 if not is_vertical else 0.88))
            card_h = int(height * (0.64 if not is_vertical else 0.48))
            cx0 = (width - card_w) // 2
            cy0 = int((height - card_h) // 2 - height * 0.04 + (1.0 - card_p) * 55)
            cx1, cy1 = cx0 + card_w, cy0 + card_h

            draw.rounded_rectangle(
                [cx0, cy0, cx1, cy1],
                radius=28,
                fill=(12, 17, 28, int(230 * card_p)),
                outline=(255, 255, 255, int(55 * card_p)),
                width=3,
            )

            # Title
            t_txt = (chart_title or "REAL COMPARISON").strip()[:44]
            tw = _text_width(draw, t_txt, title_font)
            draw.text(((width - tw) // 2, cy0 + int(card_h * 0.06)), t_txt, font=title_font, fill=(ar, ag, ab, int(255 * card_p)))

            # Baseline
            base_y = cy1 - int(card_h * 0.22)
            max_bar_h = int(card_h * 0.46)
            bar_w = int(card_w * (0.20 if not is_vertical else 0.26))
            draw.line([(cx0 + 55, base_y), (cx1 - 55, base_y)], fill=(148, 163, 184, 130), width=3)

            # Bar 1 (Left — Emerald/Teal)
            b1_p = _ease_out_cubic(max(0.0, (t - 0.25) / 1.15))
            b1_h = max(8, int(max_bar_h * l_ratio * b1_p))
            b1_x0 = cx0 + int(card_w * 0.27) - bar_w // 2
            b1_x1 = b1_x0 + bar_w
            draw.rounded_rectangle([b1_x0, base_y - b1_h, b1_x1, base_y], radius=16, fill=(16, 185, 129, 245), outline=(110, 231, 183, 255), width=3)

            # Animated counter for Left Bar
            l_cur_txt = left_display if b1_p >= 0.98 else _format_inr_short(lv * b1_p, left_display)
            lw = _text_width(draw, l_cur_txt, val_font)
            draw.text((b1_x0 + (bar_w - lw) // 2, base_y - b1_h - int(height * 0.055)), l_cur_txt, font=val_font, fill=(255, 255, 255, int(255 * min(1.0, b1_p * 2))))

            ll_w = _text_width(draw, left_label[:22], lbl_font)
            draw.text((b1_x0 + (bar_w - ll_w) // 2, base_y + 18), left_label[:22], font=lbl_font, fill=(226, 232, 240, 255))

            # Bar 2 (Right — Golden Amber / Coral)
            b2_p = _ease_out_cubic(max(0.0, (t - 0.55) / 1.15))
            b2_h = max(8, int(max_bar_h * r_ratio * b2_p))
            b2_x0 = cx0 + int(card_w * 0.73) - bar_w // 2
            b2_x1 = b2_x0 + bar_w
            r_col = (245, 208, 51, 245) if rv >= lv else (239, 68, 68, 240)
            r_out = (254, 240, 138, 255) if rv >= lv else (252, 165, 165, 255)
            draw.rounded_rectangle([b2_x0, base_y - b2_h, b2_x1, base_y], radius=16, fill=r_col, outline=r_out, width=3)

            r_cur_txt = right_display if b2_p >= 0.98 else _format_inr_short(rv * b2_p, right_display)
            rw = _text_width(draw, r_cur_txt, val_font)
            draw.text((b2_x0 + (bar_w - rw) // 2, base_y - b2_h - int(height * 0.055)), r_cur_txt, font=val_font, fill=(255, 255, 255, int(255 * min(1.0, b2_p * 2))))

            rl_w = _text_width(draw, right_label[:22], lbl_font)
            draw.text((b2_x0 + (bar_w - rl_w) // 2, base_y + 18), right_label[:22], font=lbl_font, fill=(226, 232, 240, 255))

            # Winner / Reality Callout Pill popping in!
            if winner_note.strip():
                wp = _ease_out_back(max(0.0, (t - 1.55) / 0.45))
                if wp > 0.05:
                    w_txt = winner_note.strip()[:52]
                    pill_w = min(card_w - 60, _text_width(draw, w_txt, win_font) + 54)
                    pill_h = int(height * (0.054 if not is_vertical else 0.040))
                    px0 = (width - pill_w) // 2
                    py0 = cy1 - pill_h - int(card_h * 0.035)
                    draw.rounded_rectangle(
                        [px0, py0, px0 + pill_w, py0 + pill_h],
                        radius=pill_h // 2,
                        fill=(ar, ag, ab, int(245 * min(1.0, wp))),
                    )
                    ww = _text_width(draw, w_txt, win_font)
                    draw.text(((width - ww) // 2, py0 + int(pill_h * 0.22)), w_txt, font=win_font, fill=(14, 18, 30, 255))

            yield Image.alpha_composite(canvas, ov).convert("RGB")

    return _pipe_frames_to_mp4(_frames(), out_mp4, width, height, fps=fps, total_frames=total_frames)


def render_animated_breakdown_bars_clip(
    out_mp4: Path,
    *,
    title: str,
    items: list[dict[str, Any]],
    bg_image_path: Path | None = None,
    duration: float = 5.0,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    accent_color: str = "#f5d033",
) -> Path:
    """
    30fps Animated Horizontal Breakdown Meters (Monthly Expense / Salary Split / Step-by-Step Math):
      - Rows stagger in every 0.35s, each meter filling smoothly left-to-right!
    """
    base_bg = _prepare_blurred_backdrop(bg_image_path, width, height)
    ar, ag, ab = hex_to_rgb(accent_color, (245, 208, 51))
    is_vertical = height > width
    total_frames = max(fps, int(round(duration * fps)))

    clean_items = (items or [])[:4]
    if not clean_items:
        clean_items = [
            {"label": "Rent & Living", "value": 40, "display": "40%", "color": "#ef4444"},
            {"label": "EMI & Bills", "value": 30, "display": "30%", "color": "#f59e0b"},
            {"label": "Smart SIP Savings", "value": 30, "display": "30%", "color": "#10b981"},
        ]
    max_v = max(1.0, max(float(it.get("value") or 1.0) for it in clean_items))
    palette = ["#ef4444", "#f59e0b", "#38bdf8", "#10b981"]

    title_font = load_font(int(height * (0.036 if not is_vertical else 0.026)), prefer_tamil=_has_tamil_chars(title))
    row_font = load_font(int(height * (0.027 if not is_vertical else 0.021)), prefer_tamil=True)
    val_font = load_font(int(height * (0.028 if not is_vertical else 0.022)), prefer_tamil=False)

    anim_frames = min(total_frames, int(round(2.4 * fps)))

    def _frames():
        for f in range(anim_frames):
            t = f / float(fps)
            prog = f / max(1.0, total_frames - 1)
            canvas = base_bg.copy().convert("RGBA")
            ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            draw = ImageDraw.Draw(ov)
            _draw_ambient_glow(draw, width, height, prog, (ar, ag, ab))

            card_p = _ease_out_cubic(t / 0.45)
            card_w = int(width * (0.80 if not is_vertical else 0.88))
            card_h = int(height * (0.64 if not is_vertical else 0.48))
            cx0 = (width - card_w) // 2
            cy0 = int((height - card_h) // 2 - height * 0.04 + (1.0 - card_p) * 55)
            cx1, cy1 = cx0 + card_w, cy0 + card_h

            draw.rounded_rectangle(
                [cx0, cy0, cx1, cy1],
                radius=28,
                fill=(12, 17, 28, int(232 * card_p)),
                outline=(ar, ag, ab, int(190 * card_p)),
                width=3,
            )

            t_txt = (title or "MONTHLY BREAKDOWN").strip()[:44]
            draw.text((cx0 + 48, cy0 + int(card_h * 0.07)), t_txt, font=title_font, fill=(ar, ag, ab, int(255 * card_p)))

            track_x0 = cx0 + 48
            track_x1 = cx1 - 48
            track_w = track_x1 - track_x0
            bar_h = int(height * (0.036 if not is_vertical else 0.026))
            row_gap = int((card_h * 0.74) / max(1, len(clean_items)))
            ry = cy0 + int(card_h * 0.21)

            for idx, it in enumerate(clean_items):
                rp = _ease_out_cubic(max(0.0, (t - 0.25 - idx * 0.35) / 0.75))
                lbl = str(it.get("label", f"Item {idx + 1}"))[:28]
                disp = str(it.get("display") or it.get("value", ""))[:20]
                ratio = max(0.08, float(it.get("value") or 1.0) / max_v)
                cr, cg, cb = hex_to_rgb(str(it.get("color") or palette[idx % len(palette)]), (245, 208, 51))

                if rp > 0.01:
                    draw.text((track_x0, ry), lbl, font=row_font, fill=(241, 245, 249, int(255 * min(1.0, rp * 2))))
                    vw = _text_width(draw, disp, val_font)
                    draw.text((track_x1 - vw, ry), disp, font=val_font, fill=(cr, cg, cb, int(255 * min(1.0, rp * 2))))

                    by0 = ry + int(height * (0.040 if not is_vertical else 0.030))
                    by1 = by0 + bar_h
                    draw.rounded_rectangle([track_x0, by0, track_x1, by1], radius=bar_h // 2, fill=(30, 41, 59, 220))
                    fill_w = max(bar_h, int(track_w * ratio * rp))
                    draw.rounded_rectangle([track_x0, by0, track_x0 + fill_w, by1], radius=bar_h // 2, fill=(cr, cg, cb, 250))

                ry += row_gap

            yield Image.alpha_composite(canvas, ov).convert("RGB")

    return _pipe_frames_to_mp4(_frames(), out_mp4, width, height, fps=fps, total_frames=total_frames)


def render_animated_rule_reveal_clip(
    out_mp4: Path,
    *,
    rule_tag: str,
    rule_title: str,
    rule_detail: str = "",
    bg_image_path: Path | None = None,
    duration: float = 4.5,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    accent_color: str = "#f5d033",
) -> Path:
    """
    30fps Animated Golden Rule / Conclusion Takeaway Beat:
      - Signature golden bar sweeps downward smoothly
      - Big RULE badge + punchy takeaway title & detail slide in with cubic ease-out!
    """
    base_bg = _prepare_blurred_backdrop(bg_image_path, width, height)
    ar, ag, ab = hex_to_rgb(accent_color, (245, 208, 51))
    is_vertical = height > width
    total_frames = max(fps, int(round(duration * fps)))

    tag_font = load_font(int(height * (0.028 if not is_vertical else 0.022)), prefer_tamil=_has_tamil_chars(rule_tag))
    head_font = load_font(int(height * (0.048 if not is_vertical else 0.034)), prefer_tamil=_has_tamil_chars(rule_title))
    sub_font = load_font(int(height * (0.028 if not is_vertical else 0.021)), prefer_tamil=_has_tamil_chars(rule_detail))

    head_lines = textwrap.wrap((rule_title or "Protect Your Future First").strip(), width=28 if not is_vertical else 22)[:3]
    sub_lines = textwrap.wrap((rule_detail or "").strip(), width=44 if not is_vertical else 30)[:2] if rule_detail else []

    anim_frames = min(total_frames, int(round(2.4 * fps)))

    def _frames():
        for f in range(anim_frames):
            t = f / float(fps)
            prog = f / max(1.0, total_frames - 1)
            canvas = base_bg.copy().convert("RGBA")
            ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            draw = ImageDraw.Draw(ov)
            _draw_ambient_glow(draw, width, height, prog, (ar, ag, ab))

            card_p = _ease_out_cubic(t / 0.45)
            card_w = int(width * (0.78 if not is_vertical else 0.88))
            card_h = int(height * (0.48 if not is_vertical else 0.34))
            cx0 = (width - card_w) // 2
            cy0 = int((height - card_h) // 2 - height * 0.05)
            cx1, cy1 = cx0 + card_w, cy0 + card_h

            draw.rounded_rectangle(
                [cx0, cy0, cx1, cy1],
                radius=26,
                fill=(14, 18, 28, int(235 * card_p)),
                outline=(255, 255, 255, int(45 * card_p)),
                width=2,
            )

            # Vertical golden bar sweeping downward
            bar_p = _ease_out_cubic(max(0.0, (t - 0.10) / 0.55))
            bar_h = int(card_h * bar_p)
            if bar_h > 6:
                draw.rounded_rectangle([cx0, cy0, cx0 + 18, cy0 + bar_h], radius=8, fill=(ar, ag, ab, 255))

            tx = cx0 + 54
            ty = cy0 + int(card_h * 0.12)

            # Golden pill badge sliding in from left
            tp = _ease_out_cubic(max(0.0, (t - 0.22) / 0.40))
            if tp > 0.02:
                tag_txt = (rule_tag or "GOLDEN RULE").upper()[:26]
                bw = _text_width(draw, tag_txt, tag_font) + 38
                bh = int(height * (0.050 if not is_vertical else 0.038))
                bx0 = int(tx - (1.0 - tp) * 55)
                draw.rounded_rectangle([bx0, ty, bx0 + bw, ty + bh], radius=12, fill=(ar, ag, ab, int(250 * tp)))
                draw.text((bx0 + 19, ty + int(bh * 0.18)), tag_txt, font=tag_font, fill=(14, 18, 30, int(255 * tp)))
            ty += int(height * (0.082 if not is_vertical else 0.060))

            # Rule title lines
            for idx, ln in enumerate(head_lines):
                hp = _ease_out_cubic(max(0.0, (t - 0.40 - idx * 0.14) / 0.42))
                if hp > 0.02:
                    lx = int(tx + (1.0 - hp) * 40)
                    draw.text((lx, ty), ln, font=head_font, fill=(255, 255, 255, int(255 * hp)))
                ty += int(height * (0.064 if not is_vertical else 0.044))

            ty += 12
            for idx, sl in enumerate(sub_lines):
                sp = _ease_out_cubic(max(0.0, (t - 0.72 - idx * 0.12) / 0.40))
                if sp > 0.02:
                    draw.text((tx, ty), sl, font=sub_font, fill=(203, 213, 225, int(245 * sp)))
                ty += int(height * (0.040 if not is_vertical else 0.030))

            yield Image.alpha_composite(canvas, ov).convert("RGB")

    return _pipe_frames_to_mp4(_frames(), out_mp4, width, height, fps=fps, total_frames=total_frames)
