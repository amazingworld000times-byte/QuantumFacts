from __future__ import annotations

import logging
import os
import re
import struct
import textwrap
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger("tamil_studio.graphics")

FONT_CANDIDATES_TAMIL = [
    # Linux (GitHub Actions Ubuntu / GCP Debian with fonts-noto-core, fonts-noto-extra & fonts-lohit-taml)
    "/usr/share/fonts/truetype/noto/NotoSansTamil-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansTamil-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansTamilUI-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansTamilUI-Regular.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansTamil-Bold.ttf",
    "/usr/share/fonts/truetype/lohit-tamil/Lohit-Tamil.ttf",
    # Windows (Nirmala UI Bold supports BOTH Tamil script & ₹ Rupee symbol cleanly!)
    "C:/Windows/Fonts/NirmalaB.ttf",
    "C:/Windows/Fonts/Nirmala.ttf",
]

FONT_CANDIDATES_LATIN = [
    # Linux Noto Sans Bold / DejaVu Sans Bold (support Latin + Digits + ₹ cleanly!)
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    # Windows Segoe UI Bold / Nirmala Bold
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/NirmalaB.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]


def _is_tamil_char(ch: str) -> bool:
    return "\u0B80" <= ch <= "\u0BFF"


def _has_tamil_chars(text: str) -> bool:
    return any(_is_tamil_char(ch) for ch in text)


@lru_cache(maxsize=32)
def _read_ttf_codepoints(font_path: str) -> frozenset[int]:
    """Pure-Python TrueType/OpenType cmap parser to guarantee 0 missing-glyph (tofu) boxes."""
    codes: set[int] = set()
    try:
        data = Path(font_path).read_bytes()
        offset = 0
        if data[:4] == b"ttcf":
            # TrueType collection -> read first font offset
            offset = struct.unpack(">I", data[12:16])[0]
        num_tables = struct.unpack(">H", data[offset + 4 : offset + 6])[0]
        cmap_off = 0
        for i in range(num_tables):
            rec = offset + 12 + i * 16
            tag = data[rec : rec + 4]
            if tag == b"cmap":
                cmap_off = struct.unpack(">I", data[rec + 8 : rec + 12])[0]
                break
        if not cmap_off:
            return frozenset()

        num_sub = struct.unpack(">H", data[cmap_off + 2 : cmap_off + 4])[0]
        sub_offsets: list[tuple[int, int]] = []
        for i in range(num_sub):
            srec = cmap_off + 4 + i * 8
            plat, enc, rel = struct.unpack(">HHI", data[srec : srec + 8])
            sub_offsets.append((0 if (plat, enc) in ((3, 10), (0, 4)) else 1 if (plat, enc) in ((3, 1), (0, 3)) else 2, cmap_off + rel))
        sub_offsets.sort()

        for _, soff in sub_offsets:
            fmt = struct.unpack(">H", data[soff : soff + 2])[0]
            if fmt == 4:
                seg_count = struct.unpack(">H", data[soff + 6 : soff + 8])[0] // 2
                end_pos = soff + 14
                start_pos = end_pos + seg_count * 2 + 2
                delta_pos = start_pos + seg_count * 2
                range_pos = delta_pos + seg_count * 2
                for s in range(seg_count):
                    end_c = struct.unpack(">H", data[end_pos + s * 2 : end_pos + s * 2 + 2])[0]
                    start_c = struct.unpack(">H", data[start_pos + s * 2 : start_pos + s * 2 + 2])[0]
                    id_delta = struct.unpack(">h", data[delta_pos + s * 2 : delta_pos + s * 2 + 2])[0]
                    id_ro = struct.unpack(">H", data[range_pos + s * 2 : range_pos + s * 2 + 2])[0]
                    if start_c == 0xFFFF:
                        break
                    if id_ro == 0:
                        for cp in range(start_c, end_c + 1):
                            if (cp + id_delta) & 0xFFFF != 0:
                                codes.add(cp)
                    else:
                        for cp in range(start_c, end_c + 1):
                            glyph_off = range_pos + s * 2 + id_ro + 2 * (cp - start_c)
                            if glyph_off + 2 <= len(data):
                                gid = struct.unpack(">H", data[glyph_off : glyph_off + 2])[0]
                                if gid != 0:
                                    codes.add(cp)
                if codes:
                    break
            elif fmt == 12:
                n_groups = struct.unpack(">I", data[soff + 12 : soff + 16])[0]
                gpos = soff + 16
                for _ in range(n_groups):
                    sc, ec, sgid = struct.unpack(">III", data[gpos : gpos + 12])
                    gpos += 12
                    if sc <= 0x10FFFF:
                        for cp in range(sc, min(ec, 0xFFFF) + 1):
                            codes.add(cp)
                if codes:
                    break
    except Exception as exc:
        logger.debug("Could not parse cmap for %s: %s", font_path, exc)
    return frozenset(codes)


@lru_cache(maxsize=2)
def _discover_linux_system_fonts() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Dynamically locate Tamil & Latin TTFs under /usr/share/fonts on Ubuntu/Debian."""
    tamil_found: list[str] = []
    latin_found: list[str] = []
    root = Path("/usr/share/fonts")
    if root.exists():
        for fp in sorted(root.rglob("*.ttf")):
            name_low = fp.name.lower()
            p_str = str(fp)
            if "tamil" in name_low or "lohit-tamil" in name_low:
                tamil_found.append(p_str)
            elif any(k in name_low for k in ("notosans-bold", "dejavusans-bold", "liberationsans-bold", "notosans-regular")):
                latin_found.append(p_str)
    # Put Bold variants first
    tamil_found.sort(key=lambda s: (0 if "bold" in s.lower() else 1, s))
    latin_found.sort(key=lambda s: (0 if "bold" in s.lower() else 1, s))
    return tuple(tamil_found), tuple(latin_found)


@lru_cache(maxsize=4)
def _available_fonts(prefer_tamil: bool) -> tuple[str, ...]:
    dyn_ta, dyn_lat = _discover_linux_system_fonts()
    ta_list = list(FONT_CANDIDATES_TAMIL) + list(dyn_ta)
    lat_list = list(FONT_CANDIDATES_LATIN) + list(dyn_lat)
    ordered = (ta_list + lat_list) if prefer_tamil else (lat_list + ta_list)
    seen: list[str] = []
    for p in ordered:
        if os.path.exists(p) and p not in seen:
            seen.append(p)
    return tuple(seen)


@lru_cache(maxsize=128)
def _cached_pil_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size=max(8, int(size)))


def _best_font_path_for_char(ch: str) -> str | None:
    cp = ord(ch)
    prefer_ta = _is_tamil_char(ch)
    for path in _available_fonts(prefer_ta):
        cps = _read_ttf_codepoints(path)
        if cps and cp in cps:
            return path
    return None


def find_missing_glyphs(text: str) -> list[str]:
    """Return any visible non-whitespace characters missing from ALL installed TrueType fonts."""
    missing: list[str] = []
    for ch in text or "":
        if ch.isspace():
            continue
        if _best_font_path_for_char(ch) is None and ch not in missing:
            missing.append(ch)
    return missing


def sanitize_drawable_text(text: str) -> str:
    """Replace unsupported decorative symbols cleanly so NO '□' tofu boxes can ever render."""
    if not text:
        return ""
    replacements = {
        "★": "*",
        "☆": "*",
        "●": "-",
        "•": "-",
        "→": "->",
        "—": "-",
        "–": "-",
        "’": "'",
        "‘": "'",
        "“": '"',
        "”": '"',
    }
    out_chars: list[str] = []
    for ch in text:
        if ch.isspace():
            out_chars.append(ch)
            continue
        if _best_font_path_for_char(ch) is not None:
            out_chars.append(ch)
        elif ch in replacements and _best_font_path_for_char(replacements[ch]) is not None:
            out_chars.append(replacements[ch])
        else:
            # Strip unknown emoji/symbol instead of drawing a broken box!
            continue
    return "".join(out_chars)


def _split_script_runs(text: str, size: int) -> list[tuple[str, Any]]:
    clean = sanitize_drawable_text(text)
    if not clean:
        return []
    runs: list[tuple[str, str | None]] = []
    cur_text: list[str] = []
    cur_path: str | None = None

    for ch in clean:
        # Keep whitespace attached to the current run
        if ch.isspace() and cur_text:
            cur_text.append(ch)
            continue
        target_path = _best_font_path_for_char(ch)
        if cur_path is None:
            cur_path = target_path
            cur_text.append(ch)
        elif target_path == cur_path:
            cur_text.append(ch)
        else:
            runs.append(("".join(cur_text), cur_path))
            cur_path = target_path
            cur_text = [ch]
    if cur_text:
        runs.append(("".join(cur_text), cur_path))

    result: list[tuple[str, Any]] = []
    for txt, fp in runs:
        fnt = _cached_pil_font(fp, size) if fp else ImageFont.load_default()
        result.append((txt, fnt))
    return result


def measure_mixed_text(draw: ImageDraw.ImageDraw, text: str, size: int) -> int:
    """Exact pixel advance width across mixed Tamil + Latin + ₹ script runs."""
    runs = _split_script_runs(text, size)
    if not runs:
        return 0
    total = 0.0
    for txt, fnt in runs:
        try:
            total += float(draw.textlength(txt, font=fnt))
        except Exception:
            bbox = draw.textbbox((0, 0), txt, font=fnt)
            total += max(0.0, float(bbox[2] - bbox[0]))
    return int(round(total))


def draw_mixed_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    *,
    size: int,
    fill: tuple[int, int, int, int] | tuple[int, int, int] = (255, 255, 255, 255),
    stroke_width: int = 0,
    stroke_fill: tuple[int, int, int, int] | None = None,
) -> None:
    """
    Draw mixed Tamil / English / Digit / ₹ text cleanly along a single visual baseline
    with ZERO tofu missing-glyph boxes!
    """
    runs = _split_script_runs(text, size)
    if not runs:
        return
    x, top_y = float(xy[0]), float(xy[1])
    baseline_y = top_y + float(size) * 0.88
    for txt, fnt in runs:
        kwargs: dict[str, Any] = {"font": fnt, "fill": fill}
        if stroke_width > 0 and stroke_fill is not None:
            kwargs["stroke_width"] = stroke_width
            kwargs["stroke_fill"] = stroke_fill
        try:
            draw.text((x, baseline_y), txt, anchor="ls", **kwargs)
        except Exception:
            draw.text((x, top_y), txt, **kwargs)
        try:
            x += float(draw.textlength(txt, font=fnt))
        except Exception:
            bbox = draw.textbbox((0, 0), txt, font=fnt)
            x += max(0.0, float(bbox[2] - bbox[0]))


def load_font(size: int, prefer_tamil: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in _available_fonts(prefer_tamil):
        try:
            return _cached_pil_font(path, size)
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
    # Preserve top of portrait images cleanly so character hair/forehead is NEVER cut off!
    bias = 0.08 if src_h > src_w and target_h <= target_w else 0.22
    top = int((new_h - target_h) * bias)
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


def _clean_pill_text(text: str, max_chars: int) -> str:
    """Word-boundary trimmer for overlay pills/cards — NEVER leaves mid-word chops or dangling '&' / '-'!"""
    s = sanitize_drawable_text(" ".join(str(text or "").split()).strip())
    if len(s) > max_chars:
        cut = s[:max_chars]
        if " " in cut and s[max_chars] != " ":
            cut = cut.rsplit(" ", 1)[0]
        s = cut.strip()
    cleaned = re.sub(r"(\s*(&|\+|-|—|–|/|:|,|;|\band\b|\bor\b)\s*)+$", "", s, flags=re.IGNORECASE).strip()
    return cleaned or s


_MONEY_METRIC_RE = re.compile(
    r"(₹|\brs\.?\b|\binr\b|\blakh\b|\bcrore\b|\bsalary\b|\bemi\b|\brent\b|\bsip\b|\bsavings?\b|\bexpense\b|\bcost\b|\btax\b|\bfee\b|\bprice\b|\bincome\b|\bbudget\b|\bcorpus\b|\bprofit\b|\bloss\b|\bdebt\b|\bloan\b)",
    re.IGNORECASE,
)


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
    Sleek transparent RGBA overlay ('POV Panam' style):
      - ZERO missing-glyph boxes (uses draw_mixed_text across all runs!)
      - Top-Right glassmorphic iOS Metric Notification Pill (placed safely in upper margin)
      - Top-Left golden-accent Rule Card (cleanly sized so faces remain uncovered!)
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    is_vertical = height > width
    gold_r, gold_g, gold_b = hex_to_rgb(accent_color, (245, 208, 51))
    gold_fill = (gold_r, gold_g, gold_b, 255)

    pad_x = int(width * (0.036 if not is_vertical else 0.055))
    pad_y = int(height * (0.040 if not is_vertical else 0.088))

    # 1. Top-Right Glassmorphic iOS-Style Metric Notification Pill
    m_lbl = _clean_pill_text((metric_label or "").upper(), 32)
    m_val = _clean_pill_text(metric_value or "", 26)
    if m_lbl or m_val:
        lbl_sz = int(height * (0.0175 if not is_vertical else 0.0145))
        val_sz = int(height * (0.031 if not is_vertical else 0.024))
        now_sz = int(height * (0.015 if not is_vertical else 0.013))
        icon_sz = int(height * (0.030 if not is_vertical else 0.024))

        icon_d = int(height * (0.060 if not is_vertical else 0.048))
        lbl_w = measure_mixed_text(draw, m_lbl, lbl_sz)
        val_w = measure_mixed_text(draw, m_val, val_sz)
        content_w = max(lbl_w + 84, val_w + 30)
        card_w = min(
            int(width * (0.34 if not is_vertical else 0.88)),
            max(int(width * (0.22 if not is_vertical else 0.62)), icon_d + content_w + 64),
        )
        card_h = int(height * (0.106 if not is_vertical else 0.080))

        x1 = width - pad_x
        x0 = x1 - card_w
        y0 = pad_y
        y1 = y0 + card_h

        draw.rounded_rectangle([x0 + 5, y0 + 7, x1 + 5, y1 + 7], radius=24, fill=(0, 0, 0, 110))
        draw.rounded_rectangle(
            [x0, y0, x1, y1],
            radius=24,
            fill=(15, 20, 32, 228),
            outline=(255, 255, 255, 55),
            width=2,
        )

        ix0 = x0 + 20
        iy0 = y0 + (card_h - icon_d) // 2
        draw.ellipse([ix0, iy0, ix0 + icon_d, iy0 + icon_d], fill=gold_fill)
        # ONLY show ₹ Rupee icon for actual Indian currency/finance metrics — NEVER for dates (Dec 25) or years (336 AD)!
        is_money_card = bool(_MONEY_METRIC_RE.search(f"{m_lbl} {m_val}"))
        if is_money_card:
            gw = measure_mixed_text(draw, "₹", icon_sz)
            draw_mixed_text(
                draw, (ix0 + (icon_d - gw) // 2, iy0 + int(icon_d * 0.20)), "₹", size=icon_sz, fill=(18, 22, 34, 255)
            )
        else:
            scx, scy = ix0 + icon_d // 2, iy0 + icon_d // 2
            sr = int(icon_d * 0.28)
            draw.polygon([(scx, scy - sr), (scx + sr, scy), (scx, scy + sr), (scx - sr, scy)], fill=(18, 22, 34, 255))

        tx = ix0 + icon_d + 18
        now_w = measure_mixed_text(draw, "now", now_sz)
        max_lbl_px = max(80, (x1 - now_w - 34) - tx)
        max_val_px = max(80, (x1 - 22) - tx)
        if m_lbl:
            cur_lsz = lbl_sz
            while measure_mixed_text(draw, m_lbl, cur_lsz) > max_lbl_px and cur_lsz > 12:
                cur_lsz -= 2
            draw_mixed_text(draw, (tx, y0 + int(card_h * 0.17)), m_lbl, size=cur_lsz, fill=(176, 188, 206, 255))
        draw_mixed_text(draw, (x1 - now_w - 22, y0 + int(card_h * 0.17)), "now", size=now_sz, fill=(148, 163, 184, 220))
        if m_val:
            cur_vsz = val_sz
            while measure_mixed_text(draw, m_val, cur_vsz) > max_val_px and cur_vsz > 14:
                cur_vsz -= 2
            draw_mixed_text(draw, (tx, y0 + int(card_h * 0.48)), m_val, size=cur_vsz, fill=(255, 255, 255, 255))

    # 2. Top-Left Golden-Accent Rule Card
    r_tag = _clean_pill_text((rule_tag or "").upper(), 26)
    r_txt = _clean_pill_text(rule_text or "", 84)
    if r_tag or r_txt:
        tag_sz = int(height * (0.0185 if not is_vertical else 0.015))
        body_sz = int(height * (0.023 if not is_vertical else 0.019))

        wrap_cols = 32 if not is_vertical else 30
        lines = textwrap.wrap(r_txt, width=wrap_cols)[:2] if r_txt else []
        line_h = int(height * (0.032 if not is_vertical else 0.025))
        max_line_w = max(
            [measure_mixed_text(draw, ln, body_sz) for ln in lines] + [measure_mixed_text(draw, r_tag, tag_sz) + 20, 240]
        )

        card_w = min(int(width * (0.40 if not is_vertical else 0.86)), max_line_w + 60)
        card_h = int(height * (0.048 if not is_vertical else 0.040)) + max(1, len(lines)) * line_h + 16

        rx0 = pad_x
        ry0 = pad_y if not is_vertical else (pad_y + int(height * 0.098) if (m_lbl or m_val) else pad_y)
        rx1 = rx0 + card_w
        ry1 = ry0 + card_h

        draw.rounded_rectangle([rx0 + 5, ry0 + 7, rx1 + 5, ry1 + 7], radius=18, fill=(0, 0, 0, 115))
        draw.rounded_rectangle(
            [rx0, ry0, rx1, ry1],
            radius=18,
            fill=(16, 20, 30, 232),
            outline=(255, 255, 255, 42),
            width=2,
        )
        bar_w = 12 if not is_vertical else 10
        draw.rounded_rectangle([rx0, ry0, rx0 + bar_w, ry1], radius=6, fill=gold_fill)

        tx = rx0 + bar_w + 18
        ty = ry0 + 16
        max_rule_px = max(120, (rx1 - 20) - tx)
        if r_tag:
            cur_tsz = tag_sz
            while measure_mixed_text(draw, r_tag, cur_tsz) > max_rule_px and cur_tsz > 12:
                cur_tsz -= 2
            draw_mixed_text(draw, (tx, ty), r_tag, size=cur_tsz, fill=gold_fill)
            ty += int(height * (0.030 if not is_vertical else 0.023))
        for ln in lines:
            cur_bsz = body_sz
            while measure_mixed_text(draw, ln, cur_bsz) > max_rule_px and cur_bsz > 14:
                cur_bsz -= 2
            draw_mixed_text(draw, (tx, ty), ln, size=cur_bsz, fill=(248, 250, 252, 255))
            ty += line_h

    # 3. Subtle Channel Watermark
    if channel_name:
        wm_sz = int(height * (0.017 if not is_vertical else 0.014))
        wm_text = sanitize_drawable_text(f"@{channel_name.replace(' ', '')}")
        wm_w = measure_mixed_text(draw, wm_text, wm_sz)
        wm_x = width - pad_x - wm_w
        wm_y = height - int(height * (0.042 if not is_vertical else 0.038))
        draw_mixed_text(draw, (wm_x + 2, wm_y + 2), wm_text, size=wm_sz, fill=(0, 0, 0, 115))
        draw_mixed_text(draw, (wm_x, wm_y), wm_text, size=wm_sz, fill=(255, 255, 255, 135))

    canvas.save(out_path, "PNG")
    return out_path


def render_build_checklist_overlay_png(
    out_path: Path,
    *,
    width: int = 1920,
    height: int = 1080,
    build_checklist: list[dict[str, Any]] | None = None,
    spec_label: str = "",
    spec_value: str = "",
    callout_badge: str = "",
    callout_status: str = "info",
    channel_name: str = "QuantumFacts",
    accent_color: str = "#f5d033",
) -> Path:
    """
    Studio V13 Signature 'Zero-to-Build / What's Inside' 3D Cutaway HUD Overlay:
      - Top-Left stacked gamified component checklist pills:
          * pending -> charcoal pill + '?' badge
          * done    -> emerald-tinted pill + crisp vector green checkmark
          * failed  -> crimson-tinted pill + crisp vector red 'X'
      - Top-Right clean Spec / Depth / Layer Pill (e.g. '1,000 FT DEPTH' or 'STAGE 3: GRANITE')
      - Optional crisp Callout Pill below Spec Pill (green unlock / red fail / gold insight)
      - 100% vector status icons + Latin/Tanglish draw_mixed_text -> ZERO tofu boxes!
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    is_vertical = height > width
    gold_r, gold_g, gold_b = hex_to_rgb(accent_color, (245, 208, 51))
    gold_fill = (gold_r, gold_g, gold_b, 255)

    pad_x = int(width * (0.028 if not is_vertical else 0.042))
    # Studio V15: Start 9:16 Shorts HUD at 13.8% from top so YouTube Shorts Pause/Mute/Menu icons NEVER cover checklist!
    pad_y = int(height * (0.036 if not is_vertical else 0.138))

    # 1. Top-Left Gamified Build Checklist Stack (max 6 crisp pills!)
    steps = [s for s in (build_checklist or []) if isinstance(s, dict) and str(s.get("label") or "").strip()][:6]
    if steps:
        pill_h = int(height * (0.048 if not is_vertical else 0.035))
        pill_gap = int(height * (0.010 if not is_vertical else 0.008))
        font_sz = int(height * (0.0215 if not is_vertical else 0.0165))
        icon_d = int(pill_h * 0.66)
        max_pill_w = int(width * (0.28 if not is_vertical else 0.46))

        cur_y = pad_y
        for st in steps:
            lbl = _clean_pill_text(str(st.get("label") or ""), 24)
            state = str(st.get("state") or "pending").strip().lower()
            if state in ("done", "complete", "completed", "checked", "pass", "ok", "true"):
                bg_rgba = (12, 42, 30, 224)
                border_rgba = (34, 197, 94, 225)
                circle_rgba = (34, 197, 94, 255)
                txt_rgba = (236, 253, 245, 255)
                mode = "done"
            elif state in ("failed", "fail", "error", "broken", "x"):
                bg_rgba = (56, 16, 20, 228)
                border_rgba = (239, 68, 68, 235)
                circle_rgba = (239, 68, 68, 255)
                txt_rgba = (254, 226, 226, 255)
                mode = "failed"
            else:
                bg_rgba = (18, 24, 38, 214)
                border_rgba = (148, 163, 184, 110)
                circle_rgba = (71, 85, 105, 235)
                txt_rgba = (203, 213, 225, 235)
                mode = "pending"

            cur_fsz = font_sz
            avail_txt_w = max_pill_w - icon_d - 34
            while measure_mixed_text(draw, lbl, cur_fsz) > avail_txt_w and cur_fsz > 12:
                cur_fsz -= 2
            tw = measure_mixed_text(draw, lbl, cur_fsz)
            pill_w = min(max_pill_w, max(int(width * (0.14 if not is_vertical else 0.28)), icon_d + tw + 38))

            px0, py0 = pad_x, cur_y
            px1, py1 = px0 + pill_w, py0 + pill_h
            rad = pill_h // 2
            draw.rounded_rectangle([px0 + 3, py0 + 4, px1 + 3, py1 + 4], radius=rad, fill=(0, 0, 0, 105))
            draw.rounded_rectangle([px0, py0, px1, py1], radius=rad, fill=bg_rgba, outline=border_rgba, width=2)

            cx = px0 + int(pill_h * 0.52)
            cy = py0 + pill_h // 2
            ir = icon_d // 2
            draw.ellipse([cx - ir, cy - ir, cx + ir, cy + ir], fill=circle_rgba)

            # Crisp vector status glyph (ZERO font dependency!)
            if mode == "done":
                p1 = (cx - int(ir * 0.44), cy + int(ir * 0.04))
                p2 = (cx - int(ir * 0.10), cy + int(ir * 0.40))
                p3 = (cx + int(ir * 0.48), cy - int(ir * 0.34))
                draw.line([p1, p2, p3], fill=(10, 22, 16, 255), width=max(3, int(ir * 0.28)), joint="curve")
            elif mode == "failed":
                d = int(ir * 0.38)
                lw = max(3, int(ir * 0.26))
                draw.line([(cx - d, cy - d), (cx + d, cy + d)], fill=(255, 255, 255, 255), width=lw)
                draw.line([(cx + d, cy - d), (cx - d, cy + d)], fill=(255, 255, 255, 255), width=lw)
            else:
                q_sz = max(12, int(icon_d * 0.72))
                qw = measure_mixed_text(draw, "?", q_sz)
                draw_mixed_text(draw, (cx - qw // 2, cy - int(q_sz * 0.56)), "?", size=q_sz, fill=(241, 245, 249, 255))

            tx = cx + ir + 12
            ty = py0 + max(4, (pill_h - int(cur_fsz * 1.05)) // 2)
            draw_mixed_text(draw, (tx, ty), lbl, size=cur_fsz, fill=txt_rgba)
            cur_y = py1 + pill_gap

    # 2. Top-Right Spec / Depth / Stage Pill
    s_lbl = _clean_pill_text((spec_label or "").upper(), 28)
    s_val_raw = re.sub(r"\b(\d+)\s*C\b", r"\1°C", str(spec_value or ""))
    s_val = _clean_pill_text(s_val_raw, 24)
    right_y_bottom = pad_y
    if s_lbl or s_val:
        lbl_sz = int(height * (0.016 if not is_vertical else 0.013))
        val_sz = int(height * (0.029 if not is_vertical else 0.022))
        lw = measure_mixed_text(draw, s_lbl, lbl_sz)
        vw = measure_mixed_text(draw, s_val, val_sz)
        box_w = min(
            int(width * (0.30 if not is_vertical else 0.44)),
            max(int(width * (0.16 if not is_vertical else 0.30)), max(lw, vw) + 44),
        )
        box_h = int(height * (0.092 if not is_vertical else 0.068))
        x1 = width - pad_x
        x0 = x1 - box_w
        y0 = pad_y
        y1 = y0 + box_h
        draw.rounded_rectangle([x0 + 4, y0 + 5, x1 + 4, y1 + 5], radius=18, fill=(0, 0, 0, 110))
        draw.rounded_rectangle(
            [x0, y0, x1, y1],
            radius=18,
            fill=(15, 22, 36, 228),
            outline=gold_fill,
            width=2,
        )
        tx = x0 + 20
        max_px = box_w - 36
        if s_lbl:
            cur_lsz = lbl_sz
            while measure_mixed_text(draw, s_lbl, cur_lsz) > max_px and cur_lsz > 11:
                cur_lsz -= 2
            draw_mixed_text(draw, (tx, y0 + int(box_h * 0.16)), s_lbl, size=cur_lsz, fill=gold_fill)
        if s_val:
            cur_vsz = val_sz
            while measure_mixed_text(draw, s_val, cur_vsz) > max_px and cur_vsz > 13:
                cur_vsz -= 2
            draw_mixed_text(draw, (tx, y0 + int(box_h * 0.46)), s_val, size=cur_vsz, fill=(255, 255, 255, 255))
        right_y_bottom = y1 + int(height * 0.014)

    # 3. Optional Status / Callout Badge (e.g. FAIL: BIT SNAPPED! / UNLOCKED: DTH HAMMER)
    c_txt = _clean_pill_text(callout_badge or "", 32)
    if c_txt:
        cst = str(callout_status or "info").strip().lower()
        if cst in ("fail", "failed", "error"):
            c_bg = (153, 27, 27, 236)
            c_bd = (248, 113, 113, 255)
            c_fg = (255, 255, 255, 255)
        elif cst in ("unlock", "done", "pass", "ok"):
            c_bg = (6, 95, 70, 236)
            c_bd = (52, 211, 153, 255)
            c_fg = (236, 253, 245, 255)
        else:
            c_bg = (24, 30, 48, 232)
            c_bd = gold_fill
            c_fg = (254, 249, 195, 255)

        c_sz = int(height * (0.020 if not is_vertical else 0.0155))
        max_cw = int(width * (0.30 if not is_vertical else 0.44))
        while measure_mixed_text(draw, c_txt, c_sz) > (max_cw - 32) and c_sz > 12:
            c_sz -= 2
        cw = min(max_cw, measure_mixed_text(draw, c_txt, c_sz) + 34)
        ch = int(height * (0.046 if not is_vertical else 0.036))
        cx1 = width - pad_x
        cx0 = cx1 - cw
        cy0 = right_y_bottom
        cy1 = cy0 + ch
        draw.rounded_rectangle([cx0 + 3, cy0 + 4, cx1 + 3, cy1 + 4], radius=14, fill=(0, 0, 0, 100))
        draw.rounded_rectangle([cx0, cy0, cx1, cy1], radius=14, fill=c_bg, outline=c_bd, width=2)
        draw_mixed_text(draw, (cx0 + 17, cy0 + max(4, (ch - int(c_sz * 1.05)) // 2)), c_txt, size=c_sz, fill=c_fg)

    # 4. Subtle Channel Watermark
    if channel_name:
        wm_sz = int(height * (0.017 if not is_vertical else 0.014))
        wm_text = sanitize_drawable_text(f"@{channel_name.replace(' ', '')}")
        wm_w = measure_mixed_text(draw, wm_text, wm_sz)
        wm_x = width - pad_x - wm_w
        wm_y = height - int(height * (0.042 if not is_vertical else 0.038))
        draw_mixed_text(draw, (wm_x + 2, wm_y + 2), wm_text, size=wm_sz, fill=(0, 0, 0, 115))
        draw_mixed_text(draw, (wm_x, wm_y), wm_text, size=wm_sz, fill=(255, 255, 255, 135))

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
    """Clean warm graphic-novel fallback card only if all image providers fail (zero tofu boxes!)."""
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

    title_sz = int(width * (0.050 if is_vertical else 0.036))
    pt_sz = int(width * (0.033 if is_vertical else 0.023))
    wrap_title = 22 if is_vertical else 34
    wrap_pt = 32 if is_vertical else 48
    tx, ty = mx + 44, my + 48
    clean_hl = sanitize_drawable_text(headline or "POV Story")
    for ln in textwrap.wrap(clean_hl, width=wrap_title)[:3]:
        draw_mixed_text(draw, (tx, ty), ln, size=title_sz, fill=(255, 255, 255, 255))
        ty += int(title_sz * 1.32)
    ty += 24
    for pt in [sanitize_drawable_text(str(p).strip()) for p in key_points if str(p).strip()][:3]:
        for pl in textwrap.wrap(f"- {pt}", width=wrap_pt)[:2]:
            if ty + pt_sz < bottom_y - 24:
                draw_mixed_text(draw, (tx, ty), pl, size=pt_sz, fill=(226, 232, 240, 255))
                ty += int(pt_sz * 1.38)
        ty += 10

    canvas.save(out_path, "JPEG", quality=93)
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
    show_vs: bool = True,
    brand_suffix: str = "POV",
) -> Path:
    """
    100% FACELESS 2D Comic Comparison YouTube Thumbnail (1280x720) — ZERO Anchor Photo & ZERO Tofu/Corrupted Fonts!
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

    for y in range(int(height * 0.42), height):
        alpha = int(242 * ((y - height * 0.42) / (height * 0.58)))
        draw.line([(0, y), (width, y)], fill=(8, 11, 20, alpha))

    if has_left and has_right:
        draw.rectangle([634, 0, 646, height], fill=(12, 15, 24, 255))
        draw.rectangle([637, 0, 643, height], fill=(gr, gg, gb, 255))
        if show_vs:
            cx, cy, rad = 640, 260, 52
            draw.ellipse([cx - rad - 5, cy - rad - 5, cx + rad + 5, cy + rad + 5], fill=(12, 15, 24, 255))
            draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(gr, gg, gb, 255))
            vw = measure_mixed_text(draw, "VS", 44)
            draw_mixed_text(draw, (cx - vw // 2, cy - 26), "VS", size=44, fill=(15, 18, 28, 255))

    badge_sz = 27
    if left_badge.strip():
        lb = sanitize_drawable_text(left_badge.strip().upper()[:20])
        bw = measure_mixed_text(draw, lb, badge_sz) + 38
        draw.rounded_rectangle([32, 28, 32 + bw, 82], radius=14, fill=(15, 20, 32, 232), outline=(gr, gg, gb, 245), width=3)
        draw_mixed_text(draw, (51, 39), lb, size=badge_sz, fill=(255, 255, 255, 255))

    if right_badge.strip():
        rb = sanitize_drawable_text(right_badge.strip().upper()[:20])
        bw = measure_mixed_text(draw, rb, badge_sz) + 38
        draw.rounded_rectangle([width - 32 - bw, 28, width - 32, 82], radius=14, fill=(220, 38, 38, 238), outline=(255, 255, 255, 220), width=3)
        draw_mixed_text(draw, (width - 32 - bw + 19, 39), rb, size=badge_sz, fill=(255, 255, 255, 255))

    raw_hl = sanitize_drawable_text((headline or "REALITY CHECK | POV").strip())
    # If a full long title was passed as fallback, cleanly split at '?'/'—'/'|' or trim at word boundary (ZERO mid-word chops!)
    if len(raw_hl) > 52:
        for sep in ("?", " — ", " | ", " - ", ":"):
            if sep in raw_hl:
                part = raw_hl.split(sep, 1)[0].strip() + ("?" if sep == "?" else "")
                if 12 <= len(part) <= 52:
                    raw_hl = part
                    break
        if len(raw_hl) > 52:
            raw_hl = _clean_pill_text(raw_hl, 50)
    h_text = raw_hl
    h_sz = 56
    # Fit full headline cleanly within max 2 lines & inside 1180px width without truncating any words!
    words = h_text.split()
    lines = textwrap.wrap(h_text, width=28)
    while len(lines) > 2 and h_sz > 38:
        h_sz -= 4
        lines = textwrap.wrap(h_text, width=int(28 * (56 / h_sz)))
    lines = lines[:2]
    y_pos = height - (186 if len(lines) == 2 else 128)
    for idx, line in enumerate(lines):
        cur_sz = h_sz
        lw = measure_mixed_text(draw, line, cur_sz)
        while lw > width - 80 and cur_sz > 34:
            cur_sz -= 3
            lw = measure_mixed_text(draw, line, cur_sz)
        x_pos = max(36, (width - lw) // 2)
        fill_col = (gr, gg, gb, 255) if idx == 0 else (255, 255, 255, 255)
        draw_mixed_text(
            draw,
            (x_pos, y_pos),
            line,
            size=cur_sz,
            fill=fill_col,
            stroke_width=4,
            stroke_fill=(0, 0, 0, 248),
        )
        y_pos += int(cur_sz * 1.38)

    tag_label = f"{channel_name[:14]} - {brand_suffix[:16]}" if brand_suffix else channel_name[:18]
    pov_txt = sanitize_drawable_text(tag_label)
    pov_w = measure_mixed_text(draw, pov_txt, 22) + 32
    draw.rounded_rectangle([width - 28 - pov_w, height - 54, width - 28, height - 18], radius=10, fill=(15, 20, 32, 220))
    draw_mixed_text(draw, (width - 28 - pov_w + 16, height - 47), pov_txt, size=22, fill=(226, 232, 240, 240))

    merged = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
    merged.save(out_path, "JPEG", quality=94)
    return out_path
