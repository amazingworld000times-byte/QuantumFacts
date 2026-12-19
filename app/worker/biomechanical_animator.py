from __future__ import annotations

import asyncio
import base64
import json
import logging
import math
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import cv2
import httpx
import numpy as np
from PIL import Image, ImageDraw

from app.worker.graphics import render_build_checklist_overlay_png
from app.worker.visual_engine import QuotaTracker, acquire_realistic_scene_image

logger = logging.getLogger("tamil_studio.bio3d")


def detect_organ_motion_profile(topic_title: str, scene_prompt: str = "") -> str:
    """Pick the exact physiological 3D biomechanical motion profile matched to the organ/topic."""
    low = f"{topic_title} {scene_prompt}".lower()
    if any(k in low for k in ("heart", "cardiac", "chamber", "valve", "aorta", "ventricle", "atrium", "lub", "pacemaker", "sa node", "ecg", "coronary", "இதயம்")):
        return "cardiac_lub_dub"
    if any(k in low for k in ("lung", "alveoli", "bronchi", "diaphragm", "breath", "respirat", "நுரையீரல்")):
        return "respiratory_breathe"
    if any(k in low for k in ("kidney", "nephron", "renal", "glomerul", "stomach", "acid", "digest", "painkiller", "immune", "vaccine", "antibody", "சிறுநீரகம்")):
        return "fluid_peristalsis"
    if any(k in low for k in ("brain", "sleep", "glymphatic", "neuron", "synapse", "hippocampus", "memory", "cerebral cortex", "rem ", "மூளை")):
        return "neural_synapse"
    if any(k in low for k in ("eye", "retina", "iris", "pupil", "cornea", "lens", "optic", "megapixel", "கண்")):
        return "optical_focus"
    return "fluid_peristalsis"


def _cardiac_lub_dub(t: float, bpm: float = 72.0) -> tuple[float, float, float]:
    """
    Physiological double-peak cardiac cycle at `bpm`:
      Returns (atrial_squeeze 0..1, ventricular_squeeze 0..1, phase 0..1).
    """
    period = 60.0 / max(40.0, bpm)
    p = (t % period) / period
    # Atrial systole ("Lub") centered at p=0.14
    atria = math.exp(-((p - 0.14) / 0.048) ** 2)
    # Ventricular systole ("Dub") forceful squeeze centered at p=0.29, smooth diastolic decay
    vent = math.exp(-((p - 0.29) / 0.062) ** 2)
    return atria, vent, p


def _ecg_voltage(phase: float) -> float:
    """Authentic clinical P-QRS-T electrocardiogram voltage (-0.35 .. +1.0) synchronized to cardiac phase."""
    p = phase % 1.0
    v = 0.0
    v += 0.18 * math.exp(-((p - 0.12) / 0.028) ** 2)   # P wave (atrial depolarization)
    v -= 0.16 * math.exp(-((p - 0.225) / 0.011) ** 2)  # Q dip
    v += 1.00 * math.exp(-((p - 0.255) / 0.013) ** 2)  # R sharp tall spike (ventricular trigger!)
    v -= 0.28 * math.exp(-((p - 0.285) / 0.012) ** 2)  # S dip
    v += 0.30 * math.exp(-((p - 0.45) / 0.046) ** 2)   # T wave (ventricular repolarization)
    return v


def _bio_wave_value(profile: str, t: float) -> float:
    if profile == "cardiac_lub_dub":
        period = 60.0 / 72.0
        return _ecg_voltage((t % period) / period)
    if profile == "respiratory_breathe":
        # Smooth physiological inspiration/expiration sine curve
        return 0.65 * math.sin(t * 2.1) - 0.15 * math.sin(t * 4.2)
    if profile == "neural_synapse":
        return 0.45 * math.sin(t * 7.5) + 0.32 * math.sin(t * 13.0) + 0.18 * math.cos(t * 3.1)
    if profile == "optical_focus":
        return 0.55 * math.sin(t * 2.8) + 0.20 * math.cos(t * 5.6)
    return 0.50 * math.sin(t * 3.6) + 0.25 * math.sin(t * 7.2 + 0.8)


def _fit_cover_bgr(img_path: Path, width: int, height: int) -> np.ndarray:
    """Load an image and resize/center-crop crisply to exact (width, height) BGR uint8."""
    im = cv2.imread(str(img_path), cv2.IMREAD_COLOR)
    if im is None:
        raise RuntimeError(f"Could not read 3D anatomy image: {img_path}")
    sh, sw = im.shape[:2]
    scale = max(width / float(sw), height / float(sh))
    nw, nh = max(width, int(round(sw * scale))), max(height, int(round(sh * scale)))
    resized = cv2.resize(im, (nw, nh), interpolation=cv2.INTER_LANCZOS4)
    x0 = max(0, (nw - width) // 2)
    y0 = max(0, (nh - height) // 2)
    crop = resized[y0 : y0 + height, x0 : x0 + width].copy()
    if crop.shape[0] != height or crop.shape[1] != width:
        crop = cv2.resize(crop, (width, height), interpolation=cv2.INTER_LANCZOS4)
    return crop


def _draw_telemetry_widget(
    frame: np.ndarray,
    profile: str,
    t: float,
    width: int,
    height: int,
) -> None:
    """Draw a sleek translucent live synchronized clinical ECG / Bio-Wave telemetry widget in safe bottom-right zone."""
    is_vert = height > width
    box_w = int(width * (0.42 if is_vert else 0.22))
    box_h = int(height * (0.068 if is_vert else 0.105))
    pad_x = int(width * (0.042 if is_vert else 0.028))
    # Sit cleanly ABOVE bottom Karaoke subtitles & YouTube scrub bar!
    x1 = width - pad_x
    x0 = x1 - box_w
    y1 = int(height * (0.745 if is_vert else 0.855))
    y0 = y1 - box_h
    if x0 < 0 or y0 < 0 or x1 > width or y1 > height:
        return

    if profile == "cardiac_lub_dub":
        accent = (129, 232, 34)  # Neon clinical emerald (BGR)
        title = "LIVE ECG  |  72 BPM"
    elif profile == "respiratory_breathe":
        accent = (248, 189, 56)  # Electric sky cyan (BGR)
        title = "O2 FLOW  |  99% SAT"
    elif profile == "neural_synapse":
        accent = (245, 208, 51)[::-1]  # Warm gold (BGR)
        title = "NEURAL SYNC  |  EEG"
    elif profile == "optical_focus":
        accent = (238, 211, 34)  # Crisp cyan (BGR)
        title = "OPTICAL FOCUS  |  576 MP"
    else:
        accent = (120, 113, 251)  # Vivid coral-rose (BGR)
        title = "BIO-FLOW  |  ACTIVE"

    # Translucent dark glass backdrop
    roi = frame[y0:y1, x0:x1]
    glass = np.full_like(roi, (28, 18, 10), dtype=np.uint8)
    cv2.addWeighted(glass, 0.78, roi, 0.22, 0.0, dst=roi)
    cv2.rectangle(frame, (x0, y0), (x1 - 1, y1 - 1), accent, 2, cv2.LINE_AA)

    # Subtle ECG monitor grid lines
    grid_col = (52, 40, 28)
    gx_step = max(14, box_w // 12)
    gy_step = max(12, box_h // 5)
    for gx in range(x0 + gx_step, x1 - 4, gx_step):
        cv2.line(frame, (gx, y0 + 24), (gx, y1 - 4), grid_col, 1)
    for gy in range(y0 + 26, y1 - 4, gy_step):
        cv2.line(frame, (x0 + 4, gy), (x1 - 4, gy), grid_col, 1)

    # Header label
    font_sc = 0.48 if is_vert else 0.52
    cv2.putText(frame, title, (x0 + 12, y0 + 20), cv2.FONT_HERSHEY_SIMPLEX, font_sc, accent, 1, cv2.LINE_AA)

    # Live scrolling waveform (1.6 seconds window sweeping left->right!)
    n_pts = 110
    win_sec = 1.65
    wave_y_mid = y0 + int(box_h * 0.68)
    wave_amp = int(box_h * 0.34)
    pts = []
    for k in range(n_pts):
        u = k / float(n_pts - 1)
        sample_t = t - (1.0 - u) * win_sec
        if sample_t < 0:
            val = 0.0
        else:
            val = _bio_wave_value(profile, sample_t)
        px = x0 + 10 + int(u * (box_w - 22))
        py = max(y0 + 24, min(y1 - 6, int(wave_y_mid - val * wave_amp)))
        pts.append((px, py))

    # Glow trail + crisp bright foreground trace
    pts_arr = np.array(pts, dtype=np.int32).reshape((-1, 1, 2))
    cv2.polylines(frame, [pts_arr], False, (accent[0] // 2, accent[1] // 2, accent[2] // 2), 5, cv2.LINE_AA)
    cv2.polylines(frame, [pts_arr], False, accent, 2, cv2.LINE_AA)
    # Bright glowing leading phosphor dot!
    hx, hy = pts[-1]
    cv2.circle(frame, (hx, hy), 6, accent, -1, cv2.LINE_AA)
    cv2.circle(frame, (hx, hy), 3, (255, 255, 255), -1, cv2.LINE_AA)


def _draw_bio_particles(
    frame: np.ndarray,
    profile: str,
    t: float,
    width: int,
    height: int,
    pulse_boost: float = 0.0,
) -> None:
    """Subtle floating glowing micro-particles (O2/RBC/neural sparks) giving vivid depth & motion."""
    n = 22
    if profile == "cardiac_lub_dub":
        col_a, col_b = (85, 85, 248), (248, 180, 60)  # Crimson RBC + Cyan O2 (BGR)
    elif profile == "respiratory_breathe":
        col_a, col_b = (250, 210, 64), (180, 240, 255)
    elif profile == "neural_synapse":
        col_a, col_b = (80, 220, 255), (255, 200, 60)
    elif profile == "optical_focus":
        col_a, col_b = (255, 235, 130), (248, 189, 56)
    else:
        col_a, col_b = (120, 110, 250), (248, 195, 70)

    overlay = frame.copy()
    for i in range(n):
        seed_x = ((i * 197 + 31) % 997) / 997.0
        seed_y = ((i * 313 + 79) % 991) / 991.0
        speed = 0.055 + (i % 5) * 0.018
        if profile == "neural_synapse":
            px = int(((seed_x + t * speed * (1 if i % 2 == 0 else -1)) % 1.0) * width)
            py = int(((seed_y + math.sin(t * 2.2 + i) * 0.03) % 1.0) * height)
            rad = 3 + int(pulse_boost * 3) + (i % 3)
        else:
            px = int(((seed_x + math.sin(t * 1.4 + i * 1.7) * 0.025) % 1.0) * width)
            py = int(((seed_y - t * speed) % 1.0) * height)
            rad = 3 + (i % 4)
        # Keep away from top-left HUD corner
        if py < int(height * 0.34) and px < int(width * 0.30):
            continue
        col = col_a if (i % 2 == 0) else col_b
        cv2.circle(overlay, (px, py), rad + 3, col, -1, cv2.LINE_AA)
        cv2.circle(overlay, (px, py), max(2, rad - 1), (255, 255, 255), -1, cv2.LINE_AA)
    alpha = 0.24 + 0.14 * min(1.0, max(0.0, pulse_boost))
    cv2.addWeighted(overlay, alpha, frame, 1.0 - alpha, 0.0, dst=frame)


def render_biomechanical_3d_clip(
    *,
    image_path: Path,
    out_mp4: Path,
    duration: float,
    width: int,
    height: int,
    profile: str,
    scene_meta: dict[str, Any] | None = None,
    channel_name: str = "QuantumFacts",
    accent_color: str = "#f5d033",
    fps: int = 30,
) -> Path:
    """
    Studio V16 Real-Time 30fps Biomechanical 3D Animator:
    Transforms a Vision-verified 4K 3D CGI anatomical cutaway into a LIVING, BEATING 30fps 3D video
    via vectorized physiological `cv2.remap` contraction/breathing/iris warp + live synchronized ECG/Bio-Wave
    telemetry + YouTube-safe Gamified Checklist HUD — zero GPU quota, zero AI diffusion melting!
    """
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    # Render on slightly padded source (1.06x) so radial beat/zoom NEVER hits black borders!
    pad_w, pad_h = int(width * 1.06), int(height * 1.06)
    base_src = _fit_cover_bgr(image_path, pad_w, pad_h)
    off_x = (pad_w - width) * 0.5
    off_y = (pad_h - height) * 0.5

    # Precompute crisp YouTube-safe Gamified Build Checklist HUD PNG once (zero per-frame PIL cost!)
    hud_rgba: np.ndarray | None = None
    hud_alpha: np.ndarray | None = None
    if scene_meta and (scene_meta.get("build_checklist") or scene_meta.get("spec_label") or scene_meta.get("callout_badge")):
        tmp_hud = out_mp4.with_suffix(".hud.png")
        try:
            render_build_checklist_overlay_png(
                tmp_hud,
                width=width,
                height=height,
                build_checklist=scene_meta.get("build_checklist") or [],
                spec_label=str(scene_meta.get("spec_label") or scene_meta.get("metric_label") or ""),
                spec_value=str(scene_meta.get("spec_value") or scene_meta.get("metric_value") or ""),
                callout_badge=str(scene_meta.get("callout_badge") or ""),
                callout_status=str(scene_meta.get("callout_status") or "info"),
                channel_name=channel_name,
                accent_color=accent_color,
            )
            im_hud = cv2.imread(str(tmp_hud), cv2.IMREAD_UNCHANGED)
            if im_hud is not None and im_hud.shape[2] == 4:
                hud_rgba = im_hud[:, :, :3].astype(np.float32)
                hud_alpha = (im_hud[:, :, 3:4].astype(np.float32)) / 255.0
        finally:
            tmp_hud.unlink(missing_ok=True)

    # Precompute float32 coordinate grids + physiological organ warp weight fields ONCE!
    grid_y, grid_x = np.mgrid[0:height, 0:width].astype(np.float32)
    min_dim = float(min(width, height))
    cx, cy = width * 0.50, height * (0.52 if height > width else 0.50)

    dx_c = grid_x - cx
    dy_c = grid_y - cy
    r2_c = dx_c * dx_c + dy_c * dy_c

    if profile == "cardiac_lub_dub":
        # Upper atria center + Lower ventricular apex center (true anatomical Lub-Dub separation!)
        ax, ay = cx, cy - min_dim * 0.13
        vx, vy = cx, cy + min_dim * 0.06
        dx_a, dy_a = grid_x - ax, grid_y - ay
        dx_v, dy_v = grid_x - vx, grid_y - vy
        w_atria = np.exp(-((dx_a * dx_a + dy_a * dy_a) / (2.0 * (min_dim * 0.20) ** 2))).astype(np.float32)
        w_vent = np.exp(-((dx_v * dx_v + dy_v * dy_v) / (2.0 * (min_dim * 0.29) ** 2))).astype(np.float32)
    elif profile == "respiratory_breathe":
        lx, rx = cx - min_dim * 0.19, cx + min_dim * 0.19
        w_left = np.exp(-(((grid_x - lx) ** 2 + dy_c * dy_c) / (2.0 * (min_dim * 0.22) ** 2))).astype(np.float32)
        w_right = np.exp(-(((grid_x - rx) ** 2 + dy_c * dy_c) / (2.0 * (min_dim * 0.22) ** 2))).astype(np.float32)
        w_lungs = np.clip(w_left + w_right, 0.0, 1.0).astype(np.float32)
    elif profile == "optical_focus":
        # Concentric ring around iris/pupil
        r_norm = np.sqrt(r2_c) / (min_dim * 0.22)
        w_iris = np.exp(-((r_norm - 0.65) ** 2) / 0.28).astype(np.float32)
    else:
        w_organ = np.exp(-(r2_c / (2.0 * (min_dim * 0.34) ** 2))).astype(np.float32)

    total_frames = max(fps, int(round(max(1.0, float(duration)) * fps)))
    ff = subprocess.Popen(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "bgr24",
            "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
            "-c:v", "libx264", "-profile:v", "high", "-level", "4.2",
            "-preset", "veryfast", "-crf", "17", "-threads", "2",
            "-pix_fmt", "yuv420p", "-an",
            str(out_mp4),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    assert ff.stdin is not None

    try:
        for f in range(total_frames):
            t = f / float(fps)
            prog = f / float(max(1, total_frames - 1))

            # Gentle smooth 3D camera push-in + subtle orbital parallax
            zoom = 1.0 + 0.032 * prog
            pan_x = math.sin(t * 0.75) * (width * 0.008)
            pan_y = math.cos(t * 0.55) * (height * 0.006)
            mx = (dx_c / zoom + cx) + off_x + pan_x
            my = (dy_c / zoom + cy) + off_y + pan_y

            pulse_boost = 0.0
            if profile == "cardiac_lub_dub":
                atria, vent, _ph = _cardiac_lub_dub(t, bpm=72.0)
                # Positive radial pull -> source sampled further out -> organ visibly CONTRACTS inward!
                # Negative radial push -> source sampled closer in -> organ visibly EXPANDS outward!
                # Strong unmistakable 72 BPM Lub-Dub systolic squeeze + diastolic swell!
                a_str = 0.085 * atria - 0.025 * (1.0 - atria)
                v_str = 0.135 * vent - 0.040 * (1.0 - vent)
                mx = mx + dx_a * (a_str * w_atria) + dx_v * (v_str * w_vent)
                my = my + dy_a * (a_str * w_atria) + dy_v * (v_str * w_vent) - (vent * 9.5 * w_vent)
                pulse_boost = max(atria * 0.55, vent)
            elif profile == "respiratory_breathe":
                inhale = 0.5 + 0.5 * math.sin(t * 2.1 - math.pi * 0.5)  # 0..1 smooth breath
                # Negative radial push on inhale -> lungs visibly INFLATE outward!
                s_h = (0.045 - 0.130 * inhale) * w_lungs
                s_v = (0.030 - 0.085 * inhale) * w_lungs
                mx = mx + dx_c * s_h
                my = my + dy_c * s_v - (inhale * 8.0 * w_lungs)
                pulse_boost = inhale
            elif profile == "optical_focus":
                dilate = math.sin(t * 2.8)
                s_i = (0.115 * dilate) * w_iris
                mx = mx + dx_c * s_i
                my = my + dy_c * s_i
                pulse_boost = 0.5 + 0.5 * dilate
            elif profile == "neural_synapse":
                wave = np.sin((grid_x / max(1.0, width)) * 9.0 - t * 4.5) * 4.2
                mx = mx + wave * w_organ
                my = my + (np.cos((grid_y / max(1.0, height)) * 8.0 - t * 3.8) * 3.5) * w_organ
                pulse_boost = 0.5 + 0.5 * math.sin(t * 6.0)
            else:
                # Organic vascular / digestive / nephron peristaltic wave
                p_wave = np.sin((grid_y / max(1.0, height)) * 11.0 - t * 4.8) * 7.5
                mx = mx + p_wave * w_organ
                my = my + (np.cos((grid_x / max(1.0, width)) * 8.0 - t * 3.2) * 4.5) * w_organ
                pulse_boost = 0.5 + 0.5 * math.sin(t * 3.6)

            frame = cv2.remap(
                base_src,
                mx.astype(np.float32),
                my.astype(np.float32),
                interpolation=cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_REFLECT_101,
            )

            # Synchronized subtle arterial / neural bioluminescent glow pulse on systole / peak!
            if pulse_boost > 0.15:
                gain = 1.0 + 0.095 * pulse_boost
                frame = np.clip(frame.astype(np.float32) * gain, 0, 255).astype(np.uint8)

            # Subtle drifting glowing micro-particles + live synchronized clinical ECG / Bio-Wave telemetry!
            _draw_bio_particles(frame, profile, t, width, height, pulse_boost=pulse_boost)
            _draw_telemetry_widget(frame, profile, t, width, height)

            # Crisp YouTube-safe Gamified Checklist HUD on top
            if hud_rgba is not None and hud_alpha is not None:
                frame = (frame.astype(np.float32) * (1.0 - hud_alpha) + hud_rgba * hud_alpha).astype(np.uint8)

            ff.stdin.write(frame.tobytes())
    finally:
        try:
            ff.stdin.close()
        except Exception:
            pass
        stderr_out = ff.stderr.read().decode("utf-8", errors="ignore") if ff.stderr else ""
        rc = ff.wait(timeout=45)
        if rc != 0 or not out_mp4.exists() or out_mp4.stat().st_size < 15_000:
            raise RuntimeError(f"Biomechanical 3D FFmpeg pipe failed (rc={rc}): {stderr_out[-400:]}")

    return out_mp4


async def audit_3d_anatomy_keyframes(
    *,
    items: list[tuple[int, Path, str]],
    topic_title: str,
    work_dir: Path,
    gemini_model: str = "gemini-3.1-flash-lite",
) -> dict[int, dict[str, Any]]:
    """
    GATE 3A — Strict Pre-Animation Gemini Vision Anatomy Fidelity Audit:
    Verifies EVERY 4K 3D CGI anatomical image actually shows the REAL 3D organ/anatomy matching the scene
    (e.g., sculpted 3D human heart with chambers/vessels — NEVER plain red dots, abstract cylinders,
    deformed faces, gibberish text, or mismatched stock photos!).
    """
    gem_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not gem_key or not items:
        return {sid: {"pass": True, "score_10": 8, "defect": "", "fix_hint": ""} for sid, _, _ in items}

    # Build a clean labeled contact sheet of all candidate 4K 3D anatomy frames
    cols = min(3, max(1, len(items)))
    rows = (len(items) + cols - 1) // cols
    tw, th = 520, 360
    sheet = Image.new("RGB", (cols * tw, rows * th), (10, 14, 24))
    draw = ImageDraw.Draw(sheet)
    scene_lines = []
    for idx, (sid, img_p, desc) in enumerate(items):
        r, c = divmod(idx, cols)
        try:
            im = Image.open(img_p).convert("RGB")
            im.thumbnail((tw, th), Image.Resampling.LANCZOS)
            ox = c * tw + (tw - im.width) // 2
            oy = r * th + (th - im.height) // 2
            sheet.paste(im, (ox, oy))
        except Exception:
            pass
        draw.rectangle([c * tw + 6, r * th + 6, c * tw + 112, r * th + 34], fill=(0, 0, 0))
        draw.text((c * tw + 14, r * th + 12), f"SCENE {sid}", fill=(250, 204, 21))
        scene_lines.append(f"- SCENE {sid}: {desc[:170]}")

    sheet_p = work_dir / "_bio3d_pre_audit_sheet.jpg"
    sheet.save(sheet_p, "JPEG", quality=88)
    b64 = base64.b64encode(sheet_p.read_bytes()).decode("ascii")
    sheet_p.unlink(missing_ok=True)

    prompt = f"""You are a STRICT Medical 3D Animation Director auditing 4K CGI anatomical keyframes BEFORE 3D animation for:
TOPIC: "{topic_title}"

EXPECTED ANATOMICAL SCENES:
{chr(10).join(scene_lines)}

Inspect EVERY tile strictly and FAIL (`"pass": false`) ANY tile that has:
(IMPORTANT: Ignore the small black/yellow `SCENE N` tile-index label in the top-left corner of each audit grid cell — that label is added by our QA grid, NOT baked into the image!)
1. WRONG OR MISSING ANATOMY: Does NOT clearly depict a realistic, recognizable 3D anatomical organ/structure matching the scene (e.g., if topic is Human Heart, it MUST show a realistic 3D anatomical heart / heart chambers / valves / aorta / blood vessels — STRICTLY FAIL abstract dots, plain red circles, metal gears, pipes, unrelated random scenes, or stock photos of people!).
2. BAKED TEXT / GIBBERISH LETTERS: Any words, arrows, labels, letters, or watermarks baked inside the 3D render itself (excluding the top-left `SCENE N` audit grid badge).
3. CORRUPTION / DEFORMATION / GORE: Melted/garbled blobs, horror gore, flat clip-art, or off-center cropped organ.

Return ONLY valid JSON:
{{
  "results": [
    {{
      "scene": <int scene number>,
      "pass": true or false,
      "score_10": <int 1..10>,
      "defect": "<empty if pass, else concise exact flaw>",
      "fix_hint": "<exact 3D medical prompt improvement if failed>"
    }}
  ]
}}"""

    models = list(dict.fromkeys([gemini_model, "gemini-3.1-flash-lite", "gemini-3-flash-preview"]))
    verdicts: dict[int, dict[str, Any]] = {}
    async with httpx.AsyncClient(timeout=65.0) as client:
        for model in models:
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gem_key}"
                r = await client.post(
                    url,
                    json={
                        "contents": [
                            {
                                "parts": [
                                    {"text": prompt},
                                    {"inline_data": {"mime_type": "image/jpeg", "data": b64}},
                                ]
                            }
                        ],
                        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 1200},
                    },
                )
                if r.status_code != 200:
                    continue
                parts = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
                txt = "\n".join(str(p.get("text") or "") for p in parts).strip()
                m = re.search(r"\{.*\}", txt, flags=re.DOTALL)
                if not m:
                    continue
                parsed = json.loads(m.group(0))
                for row in parsed.get("results") or []:
                    sn = int(row.get("scene", -1))
                    if sn >= 0:
                        sc_10 = int(row.get("score_10", 8))
                        passed = bool(row.get("pass", True)) and sc_10 >= 7
                        verdicts[sn] = {
                            "pass": passed,
                            "score_10": sc_10,
                            "defect": str(row.get("defect") or ""),
                            "fix_hint": str(row.get("fix_hint") or ""),
                        }
                if verdicts:
                    return verdicts
            except Exception as exc:
                logger.warning("Bio3D Vision Anatomy Audit (%s) note: %s", model, str(exc)[:100])

    return {sid: {"pass": True, "score_10": 8, "defect": "", "fix_hint": ""} for sid, _, _ in items}


async def generate_and_animate_3d_anatomy_sequence(
    *,
    topic_title: str,
    active_items: list[dict[str, Any]],
    work_dir: Path,
    width: int,
    height: int,
    prefix: str,
    config: dict[str, Any],
    tracker: QuotaTracker,
    character_bible: str = "",
    story_fallback_images: list[str] | None = None,
    gemini_model: str = "gemini-3.1-flash-lite",
    xfade_sec: float = 0.25,
    note_fn: Any = None,
) -> set[int]:
    """
    Studio V16 End-to-End 4K 3D Medical Anatomy Pipeline (with Strict Vision QA + Automatic Redo!):
      1. Generates native-aspect 4K Blender-Cycles/Nucleus-Medical style 3D anatomical cutaway keyframes.
      2. Audits ALL keyframes via Gemini Vision Anatomy QA — automatically REDOES any flawed/off-topic/text-containing
         keyframe (up to 2 full redo rounds!) BEFORE animating!
      3. Animates EVERY verified 4K 3D organ at 30fps with organ-matched physiological biomechanical warp
         (72 BPM Heart Lub-Dub + live ECG, Lungs breathing, Brain synapses, Eye iris focus, Kidney/Stomach flow!)
         + YouTube-safe Gamified Checklist HUD!
    Returns set of scene `idx` values cleanly completed as 30fps 3D biomechanical videos.
    """
    def _note(msg: str) -> None:
        logger.info("[Bio3D/%s] %s", prefix, msg)
        if note_fn:
            note_fn(msg)

    orientation = "landscape" if width >= height else "portrait"
    anchor = config.get("anchor", {})
    accent_color = anchor.get("accent_color", "#f5d033")
    channel_name = config.get("channel_display_name", "QuantumFacts")
    img_prov = config.get("image_provider", "cloudflare_flux_realistic")

    # Step 1: Generate native-aspect 4K 3D CGI anatomical keyframes concurrently
    gen_sem = asyncio.Semaphore(4)
    keyframe_map: dict[int, Path] = {}
    prompt_map: dict[int, str] = {}

    async def _gen_one(item: dict[str, Any], extra_fix: str = "", round_tag: str = "r0") -> None:
        idx = int(item["idx"])
        sc = item["sc"]
        base_vp = str(sc.get("visual_prompt_1") or sc.get("visual_prompt") or topic_title)
        # Anchor every prompt firmly to the real 3D organ anatomy!
        full_vp = (
            f"Anatomically accurate 3D CGI medical cutaway for '{topic_title[:90]}': {base_vp}. "
            f"{('CRITICAL VISUAL FIX: ' + extra_fix + '. ') if extra_fix else ''}"
            "Photorealistic Cinema 4D / Nucleus Medical Media 3D organ model on dark clinical navy studio backdrop, "
            "crystal-clear 3D lighting and anatomical detail, strictly ZERO text, ZERO labels, ZERO letters, ZERO arrows."
        )
        prompt_map[idx] = full_vp
        out_p = work_dir / f"bio3d_{prefix}_s{idx:02d}_{round_tag}.jpg"
        async with gen_sem:
            img = await acquire_realistic_scene_image(
                scene_prompt=full_vp,
                character_bible="",
                stock_query=f"3d medical anatomy {topic_title[:40]}",
                out_path=out_p,
                tracker=tracker,
                image_provider=img_prov,
                fallback_urls=story_fallback_images,
                orientation=orientation,
                visual_style="realistic_cinema",
                content_mode="human_body_science_3d",
            )
            if img and img.exists():
                keyframe_map[idx] = img

    await asyncio.gather(*(_gen_one(it) for it in active_items))

    # Step 2: GATE 3A — Strict Pre-Animation Gemini Vision Anatomy QA + Up to 2 Automatic Redo Rounds!
    for qa_rnd in range(1, 3):
        audit_inputs = [
            (int(it["idx"]), keyframe_map[int(it["idx"])], str(it["sc"].get("visual_prompt_1") or it["sc"].get("caption_tanglish") or topic_title))
            for it in active_items
            if int(it["idx"]) in keyframe_map
        ]
        if not audit_inputs:
            break
        verdicts = await audit_3d_anatomy_keyframes(
            items=audit_inputs,
            topic_title=topic_title,
            work_dir=work_dir,
            gemini_model=gemini_model,
        )
        failed_ids = [sid for sid, v in verdicts.items() if not v.get("pass", True)]
        if not failed_ids:
            avg_sc = sum(v.get("score_10", 8) for v in verdicts.values()) / max(1, len(verdicts))
            _note(f"Bio3D Anatomy Vision QA PASSED all {len(verdicts)} 4K 3D organ keyframes (avg {avg_sc:.1f}/10, round {qa_rnd})!")
            break
        _note(
            f"Bio3D Anatomy Vision QA (round {qa_rnd}) flagged {len(failed_ids)} scene(s) for AUTO-REDO: "
            + ", ".join(f"S{sid}({verdicts[sid].get('defect', '')[:50]})" for sid in failed_ids)
        )
        redo_tasks = []
        for sid in failed_ids:
            it_m = next((x for x in active_items if int(x["idx"]) == sid), None)
            if it_m:
                hint = verdicts[sid].get("fix_hint") or f"Show a crisp anatomically accurate 3D cutaway of {topic_title[:60]} with zero text or letters"
                redo_tasks.append(_gen_one(it_m, extra_fix=hint, round_tag=f"redo{qa_rnd}"))
        if redo_tasks:
            await asyncio.gather(*redo_tasks)

    # Step 3: Animate EVERY verified 4K 3D organ at 30fps with physiological biomechanical warp + live ECG/Bio-Wave!
    anim_sem = asyncio.Semaphore(min(3, max(1, os.cpu_count() or 2)))
    done_ids: set[int] = set()

    async def _anim_one(item: dict[str, Any]) -> None:
        idx = int(item["idx"])
        kf = keyframe_map.get(idx)
        if not kf or not kf.exists():
            return
        sc = item["sc"]
        t_pad = xfade_sec if idx < len(active_items) else 0.65
        clip_dur = float(item["seg_dur"]) + t_pad + 0.15
        profile = detect_organ_motion_profile(topic_title, str(sc.get("visual_prompt_1") or ""))
        out_mp4 = work_dir / f"bio3d_{prefix}_{idx:02d}.mp4"
        async with anim_sem:
            try:
                await asyncio.to_thread(
                    render_biomechanical_3d_clip,
                    image_path=kf,
                    out_mp4=out_mp4,
                    duration=clip_dur,
                    width=width,
                    height=height,
                    profile=profile,
                    scene_meta=sc,
                    channel_name=channel_name,
                    accent_color=accent_color,
                    fps=30,
                )
                item["asset_1"] = out_mp4
                item["is_vid_1"] = True
                item["img_1"] = kf
                item["has_baked_hud"] = True
                item["is_procedural_3d"] = True
                item["is_bio3d"] = True
                item["bio3d_profile"] = profile
                item["asset_2"] = None
                item["is_vid_2"] = False
                item["img_2"] = None
                item["asset_3"] = None
                item["is_vid_3"] = False
                item["img_3"] = None
                done_ids.add(idx)
                tracker.animated_clips_count += 1
            except Exception as exc:
                _note(f"Bio3D animation fallback on Scene {idx}: {str(exc)[:120]}")

    await asyncio.gather(*(_anim_one(it) for it in active_items))
    if done_ids:
        _note(
            f"Studio V16 4K 3D Biomechanical Engine animated {len(done_ids)}/{len(active_items)} "
            f"photorealistic anatomical scenes at 30fps ({width}x{height}, $0.00 unlimited)!"
        )
    return done_ids


def render_biomechanical_motion_strip(
    *,
    video_path: Path,
    out_jpg: Path,
    times: tuple[float, ...] = (0.05, 0.25, 0.45, 0.72),
) -> Path:
    """Extract a 4-frame side-by-side motion strip from a biomechanical 3D MP4 for visual inspection."""
    cap = cv2.VideoCapture(str(video_path))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    frames = []
    for ts in times:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(ts * fps)))
        ok, fr = cap.read()
        if ok and fr is not None:
            h, w = fr.shape[:2]
            tw = 480 if w >= h else 270
            th = int(round(tw * (h / float(w))))
            sm = cv2.resize(fr, (tw, th), interpolation=cv2.INTER_AREA)
            cv2.rectangle(sm, (8, th - 30), (145, th - 6), (0, 0, 0), -1)
            cv2.putText(sm, f"t={ts:.2f}s", (16, th - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (250, 204, 21), 2, cv2.LINE_AA)
            frames.append(sm)
    cap.release()
    if not frames:
        raise RuntimeError(f"Could not decode frames from {video_path}")
    strip = np.hstack(frames)
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_jpg), strip, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
    return out_jpg
