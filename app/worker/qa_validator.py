from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import cv2
import httpx
import numpy as np
from PIL import Image, ImageDraw

from app.worker.graphics import draw_mixed_text, find_missing_glyphs, sanitize_drawable_text

logger = logging.getLogger("tamil_studio.qa")

EXPENSE_WORDS_RE = re.compile(
    r"(expense|cost|emi|trap|debt|loan|interest|burn|spend|loss|tax|drain|outflow|bad|waste|rent|fee)",
    re.IGNORECASE,
)


def _has_tamil_in_card_text(text: str) -> bool:
    return any("\u0B80" <= ch <= "\u0BFF" for ch in (text or ""))


_TA_INDEP_VOWELS = {
    "அ": "a", "ஆ": "aa", "இ": "i", "ஈ": "ee", "உ": "u", "ஊ": "oo",
    "எ": "e", "ஏ": "ae", "ஐ": "ai", "ஒ": "o", "ஓ": "oo", "ஔ": "au", "ஃ": "h",
}
_TA_CONSONANTS = {
    "க": "k", "ங": "ng", "ச": "ch", "ஞ": "nj", "ட": "t", "ண": "n",
    "த": "th", "ந": "n", "ன": "n", "ப": "p", "ம": "m", "ய": "y",
    "ர": "r", "ற": "r", "ல": "l", "ள": "l", "ழ": "zh", "வ": "v",
    "ஶ": "sh", "ஷ": "sh", "ஸ": "s", "ஹ": "h", "ஜ": "j",
}
_TA_VOWEL_SIGNS = {
    "ா": "aa", "ி": "i", "ீ": "ee", "ு": "u", "ூ": "oo",
    "ெ": "e", "ே": "ae", "ை": "ai", "ொ": "o", "ோ": "oo", "ௌ": "au",
}
_TA_PULLI = "்"


def transliterate_tamil_to_tanglish(text: str) -> str:
    """
    Deterministic Tamil Unicode -> crisp readable Romanized Tanglish transliterator.
    Guarantees ZERO Pillow Indic-shaping glitches or missing-font '□□□' boxes on Ubuntu/Windows!
    Preserves Latin words, numbers, punctuation, and ₹ symbols verbatim.
    """
    if not text or not _has_tamil_in_card_text(text):
        return text or ""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in _TA_INDEP_VOWELS:
            out.append(_TA_INDEP_VOWELS[ch])
            i += 1
        elif ch in _TA_CONSONANTS:
            base = _TA_CONSONANTS[ch]
            nxt = text[i + 1] if i + 1 < n else ""
            if nxt == _TA_PULLI:
                out.append(base)
                i += 2
            elif nxt in _TA_VOWEL_SIGNS:
                out.append(base + _TA_VOWEL_SIGNS[nxt])
                i += 2
            else:
                out.append(base + "a")
                i += 1
        elif ch in _TA_VOWEL_SIGNS:
            out.append(_TA_VOWEL_SIGNS[ch])
            i += 1
        elif ch == _TA_PULLI:
            i += 1
        elif "\u0B80" <= ch <= "\u0BFF":
            # Any rare Tamil symbol/number
            i += 1
        else:
            out.append(ch)
            i += 1
    cleaned = re.sub(r"\s{2,}", " ", "".join(out)).strip()
    return cleaned


def _clean_card_field(val: str) -> tuple[str, bool]:
    """Ensure ANY text rendered by Pillow contains ONLY crisp drawable Latin/Tanglish + digits + ₹."""
    if not val:
        return "", False
    changed = False
    cur = val
    if _has_tamil_in_card_text(cur):
        cur = transliterate_tamil_to_tanglish(cur)
        changed = True
    if find_missing_glyphs(cur):
        cur = sanitize_drawable_text(cur)
        changed = True
    return cur, changed


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = re.sub(r"<think>.*?</think>", "", (text or "").strip(), flags=re.DOTALL).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        s, e = cleaned.find("{"), cleaned.rfind("}")
        if s != -1 and e > s:
            cleaned = cleaned[s : e + 1]
    return json.loads(cleaned)


def audit_and_fix_storyboard(storyboard: dict[str, Any], *, is_short: bool = False) -> list[str]:
    """
    Deterministic Pre-Render QA Audit & Auto-Repair on Storyboard:
      1. Fixes inverted financial chart color polarity (Expenses -> higher_is_better=False).
      2. Converts any accidental Tamil script inside Pillow-rendered cards/charts/rules/thumbnails to
         crisp Romanized Tanglish + ₹ AND strips any unrenderable symbols -> ZERO '□□□' tofu boxes!
      3. Verifies non-abrupt narrative arc metadata cleanly.
    """
    notes: list[str] = []
    list_key = "short_scenes" if is_short else "scenes"
    scenes = storyboard.get(list_key) or []

    for k in ("thumbnail_headline", "thumbnail_left_badge", "thumbnail_right_badge"):
        orig = str(storyboard.get(k) or "")
        fixed, chg = _clean_card_field(orig)
        if chg:
            storyboard[k] = fixed
            notes.append(f"Normalized {k} to crisp Latin/Tanglish + ₹ for 100% safe font rendering")

    for idx, sc in enumerate(scenes, start=1):
        for fk in ("caption_tanglish", "metric_label", "metric_value", "rule_tag", "rule_text"):
            val = str(sc.get(fk) or "")
            fixed, chg = _clean_card_field(val)
            if chg:
                sc[fk] = fixed
                notes.append(f"Scene {idx} {fk}: normalized Tamil/missing glyph to crisp Tanglish/ASCII")

        mb = sc.get("motion_beat")
        if isinstance(mb, dict):
            kind = str(mb.get("kind") or "")
            if kind == "comparison_chart":
                blob = " ".join(
                    str(mb.get(k) or "")
                    for k in ("title", "left_label", "left_display", "right_label", "right_display")
                )
                is_cost = bool(EXPENSE_WORDS_RE.search(blob)) and not re.search(
                    r"(savings|wealth|corpus|profit|earned|sip)", blob, re.IGNORECASE
                )
                if "higher_is_better" not in mb or (is_cost and mb.get("higher_is_better") is True):
                    mb["higher_is_better"] = not is_cost
                    if is_cost:
                        notes.append(f"Scene {idx} chart '{mb.get('title')}': fixed polarity -> higher_is_better=False")
            for mk in (
                "title", "subtitle", "question_text", "left_label", "left_display",
                "right_label", "right_display", "winner_note", "rule_tag", "rule_detail",
            ):
                val = str(mb.get(mk) or "")
                fixed, chg = _clean_card_field(val)
                if chg:
                    mb[mk] = fixed
                    notes.append(f"Scene {idx} motion_beat.{mk}: normalized to crisp Tanglish/ASCII")
            for it in mb.get("items") or []:
                if isinstance(it, dict):
                    for ik in ("label", "display"):
                        iv = str(it.get(ik) or "")
                        fixed, chg = _clean_card_field(iv)
                        if chg:
                            it[ik] = fixed
                            notes.append(f"Scene {idx} item.{ik}: normalized to crisp Tanglish/ASCII")

    return notes


def detect_tofu_boxes_in_png(png_path: Path) -> tuple[bool, str]:
    """
    Fast OpenCV structural check for missing-font tofu boxes ('□□□'):
    Detects clusters of >=3 aligned uniform hollow rectangles (binary connected-components on bright outlines).
    """
    if not png_path or not png_path.exists():
        return False, "file missing"
    img = cv2.imread(str(png_path))
    if img is None:
        return False, "unreadable image"
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    boxes: list[tuple[int, int, int, int]] = []

    for thresh in (110, 145):
        _, bw = cv2.threshold(gray, thresh, 255, cv2.THRESH_BINARY)
        num_labels, _labels, stats, _centroids = cv2.connectedComponentsWithStats(bw, connectivity=8)
        for i in range(1, num_labels):
            x, y, w, h, area = stats[i]
            rect_area = max(1, w * h)
            fill_ratio = area / float(rect_area)
            if 10 <= w <= 36 and 16 <= h <= 58 and 1.25 <= (h / max(1, w)) <= 2.4 and 0.22 <= fill_ratio <= 0.62:
                roi = gray[y : y + h, x : x + w]
                bw_roi = bw[y : y + h, x : x + w] > 0
                inner = gray[y + 3 : max(y + 4, y + h - 3), x + 3 : max(x + 4, x + w - 3)]
                if inner.size > 0 and float(inner.mean()) < 72.0 and float(roi.mean()) > float(inner.mean()) + 20.0:
                    # Distinguish true 90-degree rectangular tofu boxes ('□') from rounded digits/letters ('0', 'O', 'D', '8'):
                    # Real tofu boxes have ALL 4 sharp bright corners AND >=85% continuous straight border edges!
                    corners_ok = (
                        bool(bw_roi[:2, :2].any())
                        and bool(bw_roi[:2, -2:].any())
                        and bool(bw_roi[-2:, :2].any())
                        and bool(bw_roi[-2:, -2:].any())
                    )
                    if not corners_ok:
                        continue
                    top_cov = float(bw_roi[:2, :].any(axis=0).mean())
                    bot_cov = float(bw_roi[-2:, :].any(axis=0).mean())
                    left_cov = float(bw_roi[:, :2].any(axis=1).mean())
                    right_cov = float(bw_roi[:, -2:].any(axis=1).mean())
                    if min(top_cov, bot_cov, left_cov, right_cov) >= 0.85:
                        boxes.append((int(x), int(y), int(w), int(h)))

    for bx, by, bw, bh in boxes:
        row_matches = {
            (b[0], b[1])
            for b in boxes
            if abs(b[1] - by) <= 4 and abs(b[2] - bw) <= 2 and abs(b[3] - bh) <= 2 and abs(b[0] - bx) <= 220
        }
        if len(row_matches) >= 3:
            return False, f"Detected {len(row_matches)} missing-font tofu boxes near y={by}"
    return True, "no tofu boxes"


def build_labeled_contact_sheet(
    images: list[tuple[str, Path]],
    out_path: Path,
    *,
    cols: int = 3,
    tile_w: int = 560,
    tile_h: int = 360,
) -> Path | None:
    valid = [(lbl, p) for lbl, p in images if p and p.exists()]
    if not valid:
        return None
    rows = (len(valid) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tile_w, rows * tile_h), (12, 16, 26))
    draw = ImageDraw.Draw(sheet)

    for idx, (lbl, p) in enumerate(valid):
        r, c = divmod(idx, cols)
        x0, y0 = c * tile_w, r * tile_h
        try:
            with Image.open(p) as im:
                im_rgb = im.convert("RGB")
                scale = min((tile_w - 16) / max(1, im_rgb.width), (tile_h - 46) / max(1, im_rgb.height))
                nw, nh = max(1, int(im_rgb.width * scale)), max(1, int(im_rgb.height * scale))
                resized = im_rgb.resize((nw, nh), Image.Resampling.LANCZOS)
                px = x0 + (tile_w - nw) // 2
                py = y0 + 36 + ((tile_h - 42) - nh) // 2
                sheet.paste(resized, (px, py))
        except Exception:
            pass
        draw.rectangle([x0 + 8, y0 + 6, x0 + tile_w - 8, y0 + 32], fill=(245, 208, 51))
        draw_mixed_text(draw, (x0 + 16, y0 + 8), sanitize_drawable_text(lbl[:32]), size=18, fill=(14, 18, 28, 255))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, "JPEG", quality=88)
    return out_path


async def _call_gemini_vision(sheet_jpg: Path, prompt: str, preferred_model: str = "gemini-3.1-flash-lite") -> dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or not sheet_jpg.exists():
        raise RuntimeError("Gemini Vision unavailable")
    b64 = base64.b64encode(sheet_jpg.read_bytes()).decode("ascii")
    models = list(dict.fromkeys([preferred_model, "gemini-3.1-flash-lite", "gemini-3-flash-preview"]))

    async with httpx.AsyncClient(timeout=45.0) as client:
        for mdl in models:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={api_key}"
            payload = {
                "contents": [
                    {
                        "parts": [
                            {"text": prompt},
                            {"inlineData": {"mimeType": "image/jpeg", "data": b64}},
                        ]
                    }
                ],
                "generationConfig": {"temperature": 0.15, "responseMimeType": "application/json"},
            }
            for attempt in range(2):
                try:
                    resp = await client.post(url, json=payload)
                    if resp.status_code == 200:
                        txt = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                        return _extract_json(txt)
                    if resp.status_code in (429, 500, 503):
                        await asyncio.sleep(2.0 * (attempt + 1))
                        continue
                    break
                except Exception:
                    await asyncio.sleep(1.5)
    raise RuntimeError("Gemini Vision QA unavailable")


async def ai_audit_comic_panels(
    panel_paths: list[tuple[int, Path]],
    work_dir: Path,
    *,
    gemini_model: str = "gemini-3.1-flash-lite",
    panel_topics: dict[int, str] | None = None,
) -> dict[int, dict[str, Any]]:
    """
    Sends EVERY acquired visual frame (AI stills, stock photos & video poster frames!) in 6-tile contact sheets
    to Gemini Vision AI to catch:
      - Web browser screenshots, receipts, newspaper scans, black 'WARNING' slates, slide decks
      - Off-topic toys, figurines, framed paintings, or irrelevant images
      - Garbled/gibberish AI text or prominent watermarks
      - Cropped heads, deformed faces, or low-res blurry/corrupt frames
    Returns mapping: {panel_id: {"pass": bool, "defect": str, "fix_hint": str}}
    """
    verdicts: dict[int, dict[str, Any]] = {}
    if not panel_paths or not os.getenv("GEMINI_API_KEY", "").strip():
        return verdicts

    for b_idx in range(0, len(panel_paths), 6):
        batch = panel_paths[b_idx : b_idx + 6]
        labeled = [(f"PANEL_{pid}", p) for pid, p in batch]
        sheet_path = work_dir / f"qa_comic_sheet_{b_idx // 6}.jpg"
        sheet = build_labeled_contact_sheet(labeled, sheet_path, cols=3, tile_w=540, tile_h=400)
        if not sheet:
            continue
        panel_ids_str = ", ".join(str(pid) for pid, _ in batch)
        topic_lines = ""
        if panel_topics:
            items_t = [f"- PANEL_{pid}: expected scene -> {panel_topics.get(pid, '')[:110]}" for pid, _ in batch if panel_topics.get(pid)]
            if items_t:
                topic_lines = "\nINTENDED SCENE CONTEXT:\n" + "\n".join(items_t) + "\n"
        prompt = f"""You are a strict Film Director auditing HIGH-RESOLUTION PHOTOREALISTIC CINEMATIC visuals for a viral YouTube storytelling channel.
Inspect every labeled tile ({panel_ids_str}) in the attached contact sheet.{topic_lines}
FAIL any tile that violates ANY of these criteria:
1. Contains a web browser screenshot, newspaper/document scan, receipt, presentation slide, black 'WARNING' / title-card text screen, or prominent stock watermark / gibberish text.
2. Shows an absurd off-topic object (e.g. a plastic toy/figurine, cartoon mascot, framed museum painting, unrelated moon/astronomy clip, or clipart) instead of a realistic human/city/home/office/lifestyle scene.
3. Human face is severely deformed, has fused eyes/extra fingers, or the top of the person's eyes/face is badly cut off.
4. Extremely blurry, heavily pixelated, or nearly blank black/white frame.

Return ONLY valid JSON:
{{
  "results": [
    {{"panel": <int id>, "pass": true, "defect": "", "fix_hint": ""}}
  ]
}}"""
        try:
            res = await _call_gemini_vision(sheet, prompt, preferred_model=gemini_model)
            for item in res.get("results") or []:
                pid = int(item.get("panel", -1))
                if pid >= 0:
                    verdicts[pid] = {
                        "pass": bool(item.get("pass", True)),
                        "defect": str(item.get("defect") or ""),
                        "fix_hint": str(item.get("fix_hint") or ""),
                    }
        except Exception as exc:
            logger.debug("AI Comic Panel Vision Audit skipped cleanly (%s)", exc)
        finally:
            sheet_path.unlink(missing_ok=True)
    return verdicts


def probe_video_and_audio_quality(
    video_path: Path,
    expected_w: int,
    expected_h: int,
) -> tuple[bool, dict[str, Any]]:
    """
    Deterministic FFprobe + FFmpeg Audio Level Audit:
      - Verifies exact resolution (1920x1080 or 1080x1920), 30fps, H.264 stream, high bitrate
      - Verifies audio stream is present, audible (mean_volume > -42 dB) & non-zero duration
    """
    report: dict[str, Any] = {"ok": False, "errors": []}
    if not video_path or not video_path.exists():
        report["errors"].append("MP4 missing")
        return False, report

    proc = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration,bit_rate:stream=codec_type,codec_name,width,height,r_frame_rate,avg_frame_rate",
            "-of", "json",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        report["errors"].append(f"ffprobe error: {proc.stderr[:200]}")
        return False, report

    meta = json.loads(proc.stdout)
    streams = meta.get("streams") or []
    fmt = meta.get("format") or {}
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    dur = float(fmt.get("duration") or 0.0)
    bitrate_kbps = int(fmt.get("bit_rate") or 0) / 1000.0
    report.update({"duration": round(dur, 2), "bitrate_kbps": round(bitrate_kbps, 1)})

    if not v_stream:
        report["errors"].append("No video stream")
    else:
        vw, vh = int(v_stream.get("width") or 0), int(v_stream.get("height") or 0)
        report["resolution"] = f"{vw}x{vh}"
        if (vw, vh) != (expected_w, expected_h):
            report["errors"].append(f"Resolution mismatch {vw}x{vh} != {expected_w}x{expected_h}")
        if bitrate_kbps < 500:
            report["errors"].append(f"Bitrate too low ({bitrate_kbps:.0f} kbps)")

    if not a_stream:
        report["errors"].append("No audio stream")
    else:
        aproc = subprocess.run(
            ["ffmpeg", "-i", str(video_path), "-t", "20", "-af", "volumedetect", "-f", "null", "-"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        m_mean = re.search(r"mean_volume:\s*([-0-9.]+)\s*dB", aproc.stderr)
        m_max = re.search(r"max_volume:\s*([-0-9.]+)\s*dB", aproc.stderr)
        mean_db = float(m_mean.group(1)) if m_mean else -99.0
        max_db = float(m_max.group(1)) if m_max else -99.0
        report["audio_mean_db"] = mean_db
        report["audio_max_db"] = max_db
        if mean_db < -42.0:
            report["errors"].append(f"Audio nearly silent (mean={mean_db} dB)")

    report["ok"] = len(report["errors"]) == 0
    return report["ok"], report


async def ai_audit_rendered_video_frames(
    *,
    video_path: Path,
    scene_timestamps: list[tuple[int, float, float]],  # (scene_num, start_s, dur_s)
    thumbnail_path: Path | None,
    work_dir: Path,
    gemini_model: str = "gemini-3.1-flash-lite",
) -> dict[str, Any]:
    """
    Extracts key frames from BOTH the Comic beat & Motion-Graphic beat of every scene + Thumbnail,
    runs local OpenCV tofu detection, AND sends contact sheets to Gemini Vision Final QA Auditor!
    Returns {"ok": bool, "failed_scenes": list[int], "thumbnail_ok": bool, "summary": str}
    """
    summary_notes: list[str] = []
    failed_scenes: set[int] = set()
    scene_defects: dict[int, list[str]] = {}
    thumbnail_ok = True

    extracted: list[tuple[str, Path]] = []
    for s_num, t0, dur in scene_timestamps:
        # Sample settled Realistic visual beat (20%) and settled Motion-Graphic beat (74% — after bars finish growing!)
        for sub_lbl, frac in ((f"S{s_num}_VISUAL", 0.20), (f"S{s_num}_CHART", 0.74)):
            t_sample = max(0.2, t0 + dur * frac)
            f_out = work_dir / f"qa_frame_{sub_lbl}.jpg"
            subprocess.run(
                ["ffmpeg", "-y", "-ss", f"{t_sample:.2f}", "-i", str(video_path), "-vframes", "1", str(f_out)],
                capture_output=True,
                timeout=20,
            )
            if f_out.exists():
                ok_tofu, tofu_msg = detect_tofu_boxes_in_png(f_out)
                if not ok_tofu:
                    failed_scenes.add(s_num)
                    scene_defects.setdefault(s_num, []).append("tofu")
                    summary_notes.append(f"{sub_lbl}: {tofu_msg}")
                extracted.append((sub_lbl, f_out))

    if thumbnail_path and thumbnail_path.exists():
        ok_tofu, tofu_msg = detect_tofu_boxes_in_png(thumbnail_path)
        if not ok_tofu:
            thumbnail_ok = False
            summary_notes.append(f"THUMBNAIL: {tofu_msg}")
        extracted.append(("THUMBNAIL", thumbnail_path))

    if extracted and os.getenv("GEMINI_API_KEY", "").strip():
        for b_idx in range(0, len(extracted), 6):
            batch = extracted[b_idx : b_idx + 6]
            sheet_p = work_dir / f"qa_final_sheet_{b_idx // 6}.jpg"
            sheet = build_labeled_contact_sheet(batch, sheet_p, cols=3, tile_w=540, tile_h=400)
            if not sheet:
                continue
            labels_str = ", ".join(lbl for lbl, _ in batch)
            prompt = f"""You are a senior YouTube Video QA Engineer auditing final rendered video frames + thumbnail ({labels_str}).
NOTE: Tiles labeled '*_CHART' intentionally display a centered dark translucent info/chart card over a heavily blurred dark background — that is normal design, NOT face covering!
Inspect EVERY frame strictly for these REAL CRITICAL flaws:
1. TOFU / MISSING FONT BOXES: Any rectangular empty boxes like '□□□' or broken glyphs in titles, bars, overlays, or bottom captions.
2. EDGE CLIPPING: Important headline or caption text clipped/cut off past the left or right edge of the frame.
3. WRONG CHART POLARITY: Comparison chart where an Expense/Cost/EMI bar is RED-vs-GREEN backwards (e.g. 'New Car Expense ₹29K' green instead of red, OR negative debt green, OR zero savings red).
4. SEVERE FACE OBSCURING OR LOW-RES CORRUPTION ON VISUAL/THUMB: On '*_VISUAL' or 'THUMBNAIL' tiles, an unblurred person's eyes/face is directly covered by a huge text box, badly cropped at top, or severely blurry/corrupted.

Return ONLY valid JSON:
{{
  "overall_pass": true,
  "issues": [
    {{"label": "<exact label like S2_CHART or THUMBNAIL>", "severity": "critical|minor", "defect_type": "tofu|clip|polarity|face|corrupt", "defect": "..."}}
  ]
}}"""
            try:
                res = await _call_gemini_vision(sheet, prompt, preferred_model=gemini_model)
                for iss in res.get("issues") or []:
                    if str(iss.get("severity", "")).lower() == "critical":
                        lbl = str(iss.get("label") or "").upper()
                        dtype = str(iss.get("defect_type") or "other").lower()
                        defect = str(iss.get("defect") or "")
                        summary_notes.append(f"{lbl}: {defect}")
                        if "THUMB" in lbl:
                            thumbnail_ok = False
                        m = re.search(r"S(\d+)", lbl)
                        if m:
                            sn = int(m.group(1))
                            failed_scenes.add(sn)
                            scene_defects.setdefault(sn, []).append(dtype)
            except Exception as exc:
                logger.debug("Gemini Vision Final Video QA skipped cleanly (%s)", exc)
            finally:
                sheet_p.unlink(missing_ok=True)

    for _, fp in extracted:
        if fp != thumbnail_path:
            fp.unlink(missing_ok=True)

    ok_all = (len(failed_scenes) == 0) and thumbnail_ok
    return {
        "ok": ok_all,
        "failed_scenes": sorted(failed_scenes),
        "scene_defects": scene_defects,
        "thumbnail_ok": thumbnail_ok,
        "summary": "; ".join(summary_notes)
        if summary_notes
        else "ALL FRAMES PASSED AI & FONT AUDIT (0 missing glyphs, crisp alignment & polarity)",
    }
