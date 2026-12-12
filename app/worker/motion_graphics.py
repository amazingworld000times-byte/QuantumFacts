from __future__ import annotations

import logging
import math
import re
import subprocess
import textwrap
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter

from app.worker.graphics import (
    _fit_cover,
    _make_warm_comic_gradient,
    draw_mixed_text,
    hex_to_rgb,
    measure_mixed_text,
    sanitize_drawable_text,
)

logger = logging.getLogger("tamil_studio.motion")

EXPENSE_KEYWORDS_RE = re.compile(
    r"(expense|cost|emi|trap|debt|loan|interest|burn|spend|loss|tax|drain|outflow|bad|waste|rent|fee)",
    re.IGNORECASE,
)


def _ease_out_cubic(t: float) -> float:
    x = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - x) ** 3


def _ease_out_back(t: float) -> float:
    x = max(0.0, min(1.0, t))
    c1 = 1.70158
    c3 = c1 + 1.0
    return 1.0 + c3 * ((x - 1.0) ** 3) + c1 * ((x - 1.0) ** 2)


def _prepare_blurred_backdrop(bg_image_path: Path | None, width: int, height: int) -> Image.Image:
    """Deeply blurred & rich dark bokeh comic backdrop so cards & charts look sleek with zero ghostly faces behind text."""
    if bg_image_path and bg_image_path.exists():
        try:
            raw = Image.open(bg_image_path).convert("RGB")
            fitted = _fit_cover(raw, width, height)
            blurred = fitted.filter(ImageFilter.GaussianBlur(radius=28))
            dark = Image.new("RGB", (width, height), (10, 14, 24))
            return Image.blend(blurred, dark, alpha=0.76)
        except Exception:
            pass
    return _make_warm_comic_gradient(width, height)


def _format_inr_short(val: float, suffix_hint: str = "") -> str:
    hint = (suffix_hint or "").lower()
    prefix = "₹" if ("₹" in hint or "rs" in hint or "lakh" in hint or "crore" in hint or "k" in hint) else ""
    if "crore" in hint or "cr" in hint:
        return f"{prefix}{val:.2f} Cr"
    if "lakh" in hint or "l " in hint or hint.endswith("l") or "l+" in hint:
        return f"{prefix}{val:.1f}L"
    if val >= 1000:
        return f"{prefix}{int(round(val)):,}"
    if float(val).is_integer():
        return f"{prefix}{int(round(val))}"
    return f"{prefix}{val:.1f}"


def _pipe_frames_to_mp4(
    frame_iter,
    out_mp4: Path,
    width: int,
    height: int,
    fps: int = 30,
    total_frames: int = 0,
) -> Path:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    err_log = out_mp4.with_suffix(".ffmpeg.log")
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}",
        "-r", str(fps),
        "-i", "-",
        "-c:v", "libx264",
        "-profile:v", "high",
        "-level", "4.2",
        "-preset", "veryfast",
        "-crf", "18",
        "-threads", "2",
        "-pix_fmt", "yuv420p",
        "-an",
        str(out_mp4),
    ]
    with open(err_log, "wb") as err_f:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=err_f)
        assert proc.stdin is not None
        written = 0
        last_bytes: bytes | None = None
        try:
            for img in frame_iter:
                last_bytes = img.tobytes()
                proc.stdin.write(last_bytes)
                written += 1
            if total_frames > written and last_bytes is not None:
                for _ in range(total_frames - written):
                    proc.stdin.write(last_bytes)
            proc.stdin.close()
            rc = proc.wait(timeout=180)
        finally:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
    stderr_txt = err_log.read_text(encoding="utf-8", errors="ignore") if err_log.exists() else ""
    err_log.unlink(missing_ok=True)
    if rc != 0:
        raise RuntimeError(f"Motion graphic FFmpeg failed (rc={rc}): {stderr_txt[-500:]}")
    return out_mp4


def _draw_ambient_glow(draw: ImageDraw.ImageDraw, width: int, height: int, progress: float, accent_rgb: tuple[int, int, int]) -> None:
    ar, ag, ab = accent_rgb
    cx1 = int(width * (0.18 + 0.08 * math.sin(progress * math.pi * 2)))
    cy1 = int(height * (0.24 + 0.05 * math.cos(progress * math.pi * 2)))
    r1 = int(min(width, height) * 0.22)
    draw.ellipse([cx1 - r1, cy1 - r1, cx1 + r1, cy1 + r1], fill=(ar, ag, ab, 22))

    cx2 = int(width * (0.82 - 0.07 * math.sin(progress * math.pi * 2)))
    cy2 = int(height * (0.72 - 0.05 * math.cos(progress * math.pi * 2)))
    r2 = int(min(width, height) * 0.25)
    draw.ellipse([cx2 - r2, cy2 - r2, cx2 + r2, cy2 + r2], fill=(56, 189, 248, 18))


def _resolve_comparison_colors(
    *,
    chart_title: str,
    left_label: str,
    left_value: float,
    left_display: str,
    right_label: str,
    right_value: float,
    right_display: str,
    higher_is_better: bool | None = None,
    left_color: str = "",
    right_color: str = "",
) -> tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]:
    """
    Ensure comparison bars NEVER invert financial good vs bad polarity:
      - Higher Expense / EMI / Debt / Cost -> RED (#ef4444)
      - Lower Expense OR Higher Savings / Wealth / SIP -> EMERALD GREEN (#10b981)
    """
    GREEN = ((16, 185, 129), (110, 231, 183))
    BLUE = ((56, 189, 248), (186, 230, 253))
    RED = ((239, 68, 68), (252, 165, 165))
    GOLD = ((245, 208, 51), (254, 240, 138))

    if left_color and right_color:
        lc = hex_to_rgb(left_color, GREEN[0])
        rc = hex_to_rgb(right_color, GOLD[0])
        return lc, lc, rc, rc

    blob = f"{chart_title} {left_label} {left_display} {right_label} {right_display}"
    if higher_is_better is None:
        is_cost_metric = bool(EXPENSE_KEYWORDS_RE.search(blob)) and not re.search(r"(savings|wealth|corpus|profit|earned|sip)", blob, re.IGNORECASE)
        higher_is_better = not is_cost_metric

    lv, rv = float(left_value), float(right_value)
    if higher_is_better:
        # Both positive savings/wealth: winner gets Emerald/Gold glow, smaller positive gets Sky Blue (NOT alarming Red!)
        l_pair = GREEN if lv >= rv else (RED if lv <= 0 else BLUE)
        r_pair = GOLD if rv >= lv else (RED if rv <= 0 else BLUE)
    else:
        # Lower expense/debt wins! High cost -> Red, Low cost -> Emerald Green
        l_pair = RED if lv > rv else GREEN
        r_pair = GREEN if rv <= lv else RED
    return l_pair[0], l_pair[1], r_pair[0], r_pair[1]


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
    preview_png: Path | None = None,
) -> Path:
    base_bg = _prepare_blurred_backdrop(bg_image_path, width, height)
    ar, ag, ab = hex_to_rgb(accent_color, (245, 208, 51))
    is_vertical = height > width
    total_frames = max(fps, int(round(duration * fps)))
    anim_frames = min(total_frames, int(round(2.4 * fps)))

    tag_sz = int(height * (0.022 if not is_vertical else 0.018))
    q_sz = int(height * (0.048 if not is_vertical else 0.034))
    badge_sz = int(height * (0.066 if not is_vertical else 0.050))

    clean_q = sanitize_drawable_text((question_text or "Who really wins after 10 years?").strip())
    clean_tag = sanitize_drawable_text((subtitle_hint or "THINK ABOUT THIS").upper()[:36])
    wrap_cols = 30 if not is_vertical else 22
    lines = textwrap.wrap(clean_q, width=wrap_cols)[:4]
    line_h = int(height * (0.066 if not is_vertical else 0.046))

    def _draw_at(t: float, prog: float) -> Image.Image:
        canvas = base_bg.copy().convert("RGBA")
        ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(ov)
        _draw_ambient_glow(draw, width, height, prog, (ar, ag, ab))

        card_p = _ease_out_cubic(t / 0.50)
        card_w = int(width * (0.78 if not is_vertical else 0.88))
        card_h = int(height * (0.50 if not is_vertical else 0.36))
        cx0 = (width - card_w) // 2
        cy0 = int((height - card_h) // 2 - (height * 0.05) + (1.0 - card_p) * 65)
        cx1, cy1 = cx0 + card_w, cy0 + card_h

        draw.rounded_rectangle(
            [cx0, cy0, cx1, cy1],
            radius=30,
            fill=(13, 18, 30, int(232 * card_p)),
            outline=(ar, ag, ab, int(235 * card_p)),
            width=4,
        )

        q_scale = _ease_out_back(max(0.0, (t - 0.12) / 0.45))
        rad = max(8, int(height * (0.055 if not is_vertical else 0.042) * q_scale))
        qcx = width // 2
        qcy = cy0 + int(height * (0.095 if not is_vertical else 0.068))
        if q_scale > 0.05:
            draw.ellipse([qcx - rad, qcy - rad, qcx + rad, qcy + rad], fill=(ar, ag, ab, 255))
            qw = measure_mixed_text(draw, "?", badge_sz)
            draw_mixed_text(draw, (qcx - qw // 2, qcy - int(rad * 0.72)), "?", size=badge_sz, fill=(14, 18, 30, 255))

        tag_p = _ease_out_cubic(max(0.0, (t - 0.22) / 0.38))
        if tag_p > 0.02:
            tw = measure_mixed_text(draw, clean_tag, tag_sz)
            draw_mixed_text(draw, ((width - tw) // 2, qcy + rad + 18), clean_tag, size=tag_sz, fill=(ar, ag, ab, int(255 * tag_p)))

        beam_p = _ease_out_cubic(max(0.0, (t - 0.28) / 0.50))
        beam_half = int((card_w * 0.28) * beam_p)
        beam_y = qcy + rad + int(height * (0.055 if not is_vertical else 0.042))
        if beam_half > 4:
            draw.rounded_rectangle([width // 2 - beam_half, beam_y, width // 2 + beam_half, beam_y + 5], radius=3, fill=(ar, ag, ab, 255))

        ty = beam_y + int(height * (0.036 if not is_vertical else 0.028))
        for idx, ln in enumerate(lines):
            lp = _ease_out_cubic(max(0.0, (t - 0.38 - idx * 0.14) / 0.40))
            if lp > 0.02:
                lw = measure_mixed_text(draw, ln, q_sz)
                lx = (width - lw) // 2
                ly = int(ty + (1.0 - lp) * 26)
                draw_mixed_text(draw, (lx + 3, ly + 3), ln, size=q_sz, fill=(0, 0, 0, int(190 * lp)))
                draw_mixed_text(draw, (lx, ly), ln, size=q_sz, fill=(255, 255, 255, int(255 * lp)))
            ty += line_h

        return Image.alpha_composite(canvas, ov).convert("RGB")

    if preview_png:
        _draw_at(duration, 1.0).save(preview_png, "PNG")

    def _frames():
        for f in range(anim_frames):
            yield _draw_at(f / float(fps), f / max(1.0, total_frames - 1))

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
    higher_is_better: bool | None = None,
    left_color: str = "",
    right_color: str = "",
    bg_image_path: Path | None = None,
    duration: float = 5.0,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    accent_color: str = "#f5d033",
    preview_png: Path | None = None,
) -> Path:
    base_bg = _prepare_blurred_backdrop(bg_image_path, width, height)
    ar, ag, ab = hex_to_rgb(accent_color, (245, 208, 51))
    is_vertical = height > width
    total_frames = max(fps, int(round(duration * fps)))
    anim_frames = min(total_frames, int(round(2.4 * fps)))

    lv = max(1.0, float(left_value or 1.0))
    rv = max(1.0, float(right_value or 1.0))
    max_v = max(lv, rv)
    l_ratio = lv / max_v
    r_ratio = rv / max_v

    l_col, l_out, r_col, r_out = _resolve_comparison_colors(
        chart_title=chart_title,
        left_label=left_label,
        left_value=lv,
        left_display=left_display,
        right_label=right_label,
        right_value=rv,
        right_display=right_display,
        higher_is_better=higher_is_better,
        left_color=left_color,
        right_color=right_color,
    )

    title_sz = int(height * (0.036 if not is_vertical else 0.027))
    val_sz = int(height * (0.035 if not is_vertical else 0.026))
    lbl_sz = int(height * (0.025 if not is_vertical else 0.020))
    win_sz = int(height * (0.023 if not is_vertical else 0.018))

    t_txt = sanitize_drawable_text((chart_title or "REAL COMPARISON").strip()[:44])
    clean_ll = sanitize_drawable_text((left_label or "Option A")[:22])
    clean_rl = sanitize_drawable_text((right_label or "Option B")[:22])
    clean_ld = sanitize_drawable_text(left_display)
    clean_rd = sanitize_drawable_text(right_display)
    clean_wn = sanitize_drawable_text((winner_note or "").strip()[:52])

    def _draw_at(t: float, prog: float) -> Image.Image:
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
            fill=(12, 17, 28, int(235 * card_p)),
            outline=(255, 255, 255, int(60 * card_p)),
            width=3,
        )

        tw = measure_mixed_text(draw, t_txt, title_sz)
        draw_mixed_text(draw, ((width - tw) // 2, cy0 + int(card_h * 0.06)), t_txt, size=title_sz, fill=(ar, ag, ab, int(255 * card_p)))

        base_y = cy1 - int(card_h * 0.22)
        max_bar_h = int(card_h * 0.45)
        bar_w = int(card_w * (0.20 if not is_vertical else 0.26))
        draw.line([(cx0 + 55, base_y), (cx1 - 55, base_y)], fill=(148, 163, 184, 140), width=3)

        b1_p = _ease_out_cubic(max(0.0, (t - 0.22) / 1.10))
        b1_h = max(10, int(max_bar_h * l_ratio * b1_p))
        b1_x0 = cx0 + int(card_w * 0.27) - bar_w // 2
        draw.rounded_rectangle([b1_x0, base_y - b1_h, b1_x0 + bar_w, base_y], radius=16, fill=(*l_col, 245), outline=(*l_out, 255), width=3)

        l_cur_txt = clean_ld if b1_p >= 0.98 else _format_inr_short(lv * b1_p, clean_ld)
        lw = measure_mixed_text(draw, l_cur_txt, val_sz)
        draw_mixed_text(draw, (b1_x0 + (bar_w - lw) // 2, base_y - b1_h - int(height * 0.052)), l_cur_txt, size=val_sz, fill=(255, 255, 255, int(255 * min(1.0, b1_p * 2))))

        ll_w = measure_mixed_text(draw, clean_ll, lbl_sz)
        draw_mixed_text(draw, (b1_x0 + (bar_w - ll_w) // 2, base_y + 18), clean_ll, size=lbl_sz, fill=(226, 232, 240, 255))

        b2_p = _ease_out_cubic(max(0.0, (t - 0.50) / 1.10))
        b2_h = max(10, int(max_bar_h * r_ratio * b2_p))
        b2_x0 = cx0 + int(card_w * 0.73) - bar_w // 2
        draw.rounded_rectangle([b2_x0, base_y - b2_h, b2_x0 + bar_w, base_y], radius=16, fill=(*r_col, 245), outline=(*r_out, 255), width=3)

        r_cur_txt = clean_rd if b2_p >= 0.98 else _format_inr_short(rv * b2_p, clean_rd)
        rw = measure_mixed_text(draw, r_cur_txt, val_sz)
        draw_mixed_text(draw, (b2_x0 + (bar_w - rw) // 2, base_y - b2_h - int(height * 0.052)), r_cur_txt, size=val_sz, fill=(255, 255, 255, int(255 * min(1.0, b2_p * 2))))

        rl_w = measure_mixed_text(draw, clean_rl, lbl_sz)
        draw_mixed_text(draw, (b2_x0 + (bar_w - rl_w) // 2, base_y + 18), clean_rl, size=lbl_sz, fill=(226, 232, 240, 255))

        if clean_wn:
            wp = _ease_out_back(max(0.0, (t - 1.50) / 0.45))
            if wp > 0.05:
                pill_w = min(card_w - 60, measure_mixed_text(draw, clean_wn, win_sz) + 56)
                pill_h = int(height * (0.052 if not is_vertical else 0.040))
                px0 = (width - pill_w) // 2
                py0 = cy1 - pill_h - int(card_h * 0.032)
                draw.rounded_rectangle([px0, py0, px0 + pill_w, py0 + pill_h], radius=pill_h // 2, fill=(ar, ag, ab, int(248 * min(1.0, wp))))
                ww = measure_mixed_text(draw, clean_wn, win_sz)
                draw_mixed_text(draw, ((width - ww) // 2, py0 + int(pill_h * 0.22)), clean_wn, size=win_sz, fill=(14, 18, 30, 255))

        return Image.alpha_composite(canvas, ov).convert("RGB")

    if preview_png:
        _draw_at(duration, 1.0).save(preview_png, "PNG")

    def _frames():
        for f in range(anim_frames):
            yield _draw_at(f / float(fps), f / max(1.0, total_frames - 1))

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
    preview_png: Path | None = None,
) -> Path:
    base_bg = _prepare_blurred_backdrop(bg_image_path, width, height)
    ar, ag, ab = hex_to_rgb(accent_color, (245, 208, 51))
    is_vertical = height > width
    total_frames = max(fps, int(round(duration * fps)))
    anim_frames = min(total_frames, int(round(2.4 * fps)))

    clean_items = (items or [])[:4]
    if not clean_items:
        clean_items = [
            {"label": "Rent & Bills", "value": 40, "display": "40%", "color": "#ef4444"},
            {"label": "EMI & Bills", "value": 30, "display": "30%", "color": "#f59e0b"},
            {"label": "Smart SIP Savings", "value": 30, "display": "30%", "color": "#10b981"},
        ]
    max_v = max(1.0, max(float(it.get("value") or 1.0) for it in clean_items))
    palette = ["#ef4444", "#f59e0b", "#38bdf8", "#10b981"]

    title_sz = int(height * (0.036 if not is_vertical else 0.026))
    row_sz = int(height * (0.027 if not is_vertical else 0.021))
    val_sz = int(height * (0.028 if not is_vertical else 0.022))
    t_txt = sanitize_drawable_text((title or "MONTHLY BREAKDOWN").strip()[:44])

    def _draw_at(t: float, prog: float) -> Image.Image:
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
            fill=(12, 17, 28, int(235 * card_p)),
            outline=(ar, ag, ab, int(195 * card_p)),
            width=3,
        )

        draw_mixed_text(draw, (cx0 + 48, cy0 + int(card_h * 0.07)), t_txt, size=title_sz, fill=(ar, ag, ab, int(255 * card_p)))

        track_x0 = cx0 + 48
        track_x1 = cx1 - 48
        track_w = track_x1 - track_x0
        bar_h = int(height * (0.036 if not is_vertical else 0.026))
        row_gap = int((card_h * 0.74) / max(1, len(clean_items)))
        ry = cy0 + int(card_h * 0.21)

        for idx, it in enumerate(clean_items):
            rp = _ease_out_cubic(max(0.0, (t - 0.20 - idx * 0.32) / 0.70))
            lbl = sanitize_drawable_text(str(it.get("label", f"Item {idx + 1}"))[:28])
            disp = sanitize_drawable_text(str(it.get("display") or it.get("value", ""))[:20])
            ratio = max(0.08, float(it.get("value") or 1.0) / max_v)
            cr, cg, cb = hex_to_rgb(str(it.get("color") or palette[idx % len(palette)]), (245, 208, 51))

            if rp > 0.01:
                a_txt = int(255 * min(1.0, rp * 2))
                draw_mixed_text(draw, (track_x0, ry), lbl, size=row_sz, fill=(241, 245, 249, a_txt))
                vw = measure_mixed_text(draw, disp, val_sz)
                draw_mixed_text(draw, (track_x1 - vw, ry), disp, size=val_sz, fill=(cr, cg, cb, a_txt))

                by0 = ry + int(height * (0.040 if not is_vertical else 0.030))
                by1 = by0 + bar_h
                draw.rounded_rectangle([track_x0, by0, track_x1, by1], radius=bar_h // 2, fill=(30, 41, 59, 225))
                fill_w = max(bar_h, int(track_w * ratio * rp))
                draw.rounded_rectangle([track_x0, by0, track_x0 + fill_w, by1], radius=bar_h // 2, fill=(cr, cg, cb, 250))

            ry += row_gap

        return Image.alpha_composite(canvas, ov).convert("RGB")

    if preview_png:
        _draw_at(duration, 1.0).save(preview_png, "PNG")

    def _frames():
        for f in range(anim_frames):
            yield _draw_at(f / float(fps), f / max(1.0, total_frames - 1))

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
    preview_png: Path | None = None,
) -> Path:
    base_bg = _prepare_blurred_backdrop(bg_image_path, width, height)
    ar, ag, ab = hex_to_rgb(accent_color, (245, 208, 51))
    is_vertical = height > width
    total_frames = max(fps, int(round(duration * fps)))
    anim_frames = min(total_frames, int(round(2.4 * fps)))

    tag_sz = int(height * (0.027 if not is_vertical else 0.021))
    head_sz = int(height * (0.046 if not is_vertical else 0.033))
    sub_sz = int(height * (0.027 if not is_vertical else 0.020))

    clean_tag = sanitize_drawable_text((rule_tag or "GOLDEN RULE").upper()[:26])
    clean_head = sanitize_drawable_text((rule_title or "Protect Your Future First").strip())
    clean_sub = sanitize_drawable_text((rule_detail or "").strip())

    head_lines = textwrap.wrap(clean_head, width=28 if not is_vertical else 22)[:3]
    if clean_sub:
        sub_wrap_w = 46 if not is_vertical else 34
        sub_lines = textwrap.wrap(clean_sub, width=sub_wrap_w)
        if len(sub_lines) > 3:
            sub_lines = textwrap.wrap(clean_sub, width=sub_wrap_w + 8)[:3]
            if sub_lines:
                sub_lines[-1] = re.sub(
                    r"(\s+(&|\+|-|—|–|/|:|,|;|\bto\b|\bof\b|\bin\b|\bfor\b|\bwith\b|\bfrom\b|\bat\b|\bby\b|\bon\b|\bthe\b|\ba\b|\ban\b|\band\b|\bor\b))+$",
                    "",
                    sub_lines[-1],
                    flags=re.IGNORECASE,
                ).strip()
    else:
        sub_lines = []

    def _draw_at(t: float, prog: float) -> Image.Image:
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
            fill=(14, 18, 28, int(238 * card_p)),
            outline=(255, 255, 255, int(48 * card_p)),
            width=2,
        )

        bar_p = _ease_out_cubic(max(0.0, (t - 0.10) / 0.50))
        bar_h = int(card_h * bar_p)
        if bar_h > 6:
            draw.rounded_rectangle([cx0, cy0, cx0 + 18, cy0 + bar_h], radius=8, fill=(ar, ag, ab, 255))

        tx = cx0 + 54
        ty = cy0 + int(card_h * 0.12)

        tp = _ease_out_cubic(max(0.0, (t - 0.20) / 0.38))
        if tp > 0.02:
            bw = measure_mixed_text(draw, clean_tag, tag_sz) + 38
            bh = int(height * (0.050 if not is_vertical else 0.038))
            bx0 = int(tx - (1.0 - tp) * 50)
            draw.rounded_rectangle([bx0, ty, bx0 + bw, ty + bh], radius=12, fill=(ar, ag, ab, int(250 * tp)))
            draw_mixed_text(draw, (bx0 + 19, ty + int(bh * 0.18)), clean_tag, size=tag_sz, fill=(14, 18, 30, int(255 * tp)))
        ty += int(height * (0.082 if not is_vertical else 0.060))

        for idx, ln in enumerate(head_lines):
            hp = _ease_out_cubic(max(0.0, (t - 0.36 - idx * 0.14) / 0.40))
            if hp > 0.02:
                lx = int(tx + (1.0 - hp) * 38)
                draw_mixed_text(draw, (lx, ty), ln, size=head_sz, fill=(255, 255, 255, int(255 * hp)))
            ty += int(height * (0.064 if not is_vertical else 0.044))

        ty += 12
        for idx, sl in enumerate(sub_lines):
            sp = _ease_out_cubic(max(0.0, (t - 0.65 - idx * 0.12) / 0.38))
            if sp > 0.02:
                draw_mixed_text(draw, (tx, ty), sl, size=sub_sz, fill=(203, 213, 225, int(245 * sp)))
            ty += int(height * (0.040 if not is_vertical else 0.030))

        return Image.alpha_composite(canvas, ov).convert("RGB")

    if preview_png:
        _draw_at(duration, 1.0).save(preview_png, "PNG")

    def _frames():
        for f in range(anim_frames):
            yield _draw_at(f / float(fps), f / max(1.0, total_frames - 1))

    return _pipe_frames_to_mp4(_frames(), out_mp4, width, height, fps=fps, total_frames=total_frames)
