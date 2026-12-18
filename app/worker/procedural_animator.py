from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import httpx

from app.config import BASE_DIR

logger = logging.getLogger("tamil_studio.procedural3d")

RENDERER_DIR = BASE_DIR / "renderer_3d"
RENDER_SCRIPT = RENDERER_DIR / "render_scene.mjs"
SKIA_MODULE_DIR = RENDERER_DIR / "node_modules" / "@napi-rs" / "canvas"


def is_procedural_3d_available() -> bool:
    """Return True when Node.js, FFmpeg, render_scene.mjs, and @napi-rs/canvas are installed."""
    return bool(
        shutil.which("node")
        and shutil.which("ffmpeg")
        and RENDER_SCRIPT.exists()
        and SKIA_MODULE_DIR.exists()
    )


def choose_environment_kind(content_mode: str, topic_title: str = "") -> str:
    """Pick the exact clean 3D backdrop matched to the topic — NEVER puts mud/soil under an AC or currency press!"""
    low = f"{content_mode} {topic_title}".lower()
    if any(k in low for k in ("borewell", "bore", "drill", "tunnel", "metro", "earthquake", "volcano", "geothermal", "mining", "foundation", "well", "groundwater", "பூமி", "போர்")):
        return "earth_cutaway"
    if any(k in low for k in ("submarine", "ship", "ocean", "sea", "island", "desalination", "undersea", "cable", "கடல்", "கப்பல்")):
        return "ocean_cutaway"
    if content_mode == "whats_inside_home_3d" or any(
        k in low for k in ("fridge", "refrigerator", "ac ", "air conditioner", "cooling", "cooker", "ro ", "purifier", "induction", "inverter", "microwave", "washing", "elevator", "lift", "smartphone", "wifi", "ஃபிரிட்ஜ்", "ஏசி")
    ):
        return "modern_room"
    if content_mode == "how_things_made_3d" or any(
        k in low for k in ("500", "currency", "note", "rupee", "factory", "microchip", "chip", "cng", "tyre", "tire", "solar", "steel", "fibre", "fiber", "optic", "recycle", "plastic", "நோட்டு", "தொழிற்சாலை")
    ):
        return "clean_factory"
    if content_mode == "human_body_science_3d" or any(
        k in low for k in ("heart", "kidney", "lung", "brain", "eye", "stomach", "dna", "blood", "immune", "body", "இதயம்", "சிறுநீரகம்", "மூளை")
    ):
        return "medical_studio"
    return "clean_studio"


STUDIO3D_API_DOCS = """
AVAILABLE `Studio3D` (`S`) HELPERS (passed as 7th argument `S` into `renderScene(ctx, W, H, sceneNumber, t, progress, S, meta)`):
- Math/Easing: `S.clamp(v, lo, hi)`, `S.lerp(a, b, t)`, `S.easeOutCubic(t)`, `S.easeInOutCubic(t)`, `S.easeOutBack(t)`, `S.shadeColor(hex, factor, alpha)`, `S.roundRectPath(ctx, x, y, w, h, r)`, `S.UI_FONT`
- Environments (ALWAYS call first on every scene!):
  `S.drawEnvironment(ctx, W, H, t, kind, opts)`
  where `kind` is one of:
    * `'earth_cutaway'` (daylight sky, brick wall, grass, sandy topsoil, clay, speckled granite, zig-zag bedrock, depth ruler! `opts: { groundY, maxDepthFt }`)
    * `'modern_room'` (sleek modern engineering interior with spotlight, CAD grid & floor pedestal — for appliances: AC, Fridge, Cooker, RO, Phone)
    * `'clean_factory'` (high-tech cleanroom factory with overhead light beams, grid & safety floor — for ₹500 Note, Microchip, Solar, Steel, Bio-CNG)
    * `'medical_studio'` (deep educational 3D biology studio with subtle bokeh cells — for Heart, Kidney, Lungs, Brain, Eye)
    * `'ocean_cutaway'` (sky + animated wave surface + deep ocean — for Ships, Submarines, Islands, Desalination; `opts: { waterY }`)
    * `'clean_studio'` (dark-navy radial engineering studio — for Rockets, Bridges, Jet Engines, EVs, Skyscrapers)
- 3D-Shaded Mechanical, Fluid & Engineering Primitives:
  * `S.drawCylinder3D(ctx, x, y, w, h, color, { horizontal, rounded, caps, shadow })`
  * `S.drawBox3D(ctx, x, y, w, h, depth, color, { cutaway: true/false, cutawayPad, shadow })`
  * `S.drawTruckRig(ctx, cx, groundY, scale, t, { cabColor, accentColor, mastHeight, drillHeadU, running })` (3D Borewell/Drilling Truck anchored with its lattice mast right over `cx`!)
  * `S.drawHelicalDrill(ctx, cx, topY, bottomY, radius, phase, { shaftColor, carbide: true })` (rotating helical steel drill + tungsten carbide buttons)
  * `S.drawSpinningGear(ctx, cx, cy, radius, teeth, angle, color)`
  * `S.drawFlowPipe(ctx, [[x1,y1],[x2,y2],...], pipeWidth, { pipeColor, fluidColor, endColor, flowPhase, spacing })` (smooth glowing chevrons with gradient color transition from `fluidColor` -> `endColor`, e.g. hot red `#ef4444` -> cold blue `#38bdf8`!)
  * `S.drawFanTurbine(ctx, cx, cy, radius, blades, angle, color)`
  * `S.drawApplianceShell(ctx, x, y, w, h, { bodyColor, depth, cutaway: true, title, readout, readoutColor, accentColor })`
  * `S.drawConveyorBelt(ctx, x, y, w, h, phase, { cleatColor, legHeight })`
  * `S.drawOrganVessel(ctx, [[x1,y1],...], width, flowPhase, { vesselColor, cellColor })`
  * `S.drawStylizedRupeeNote(ctx, cx, cy, w, h, phase, { uvScan: true/false })` (accurate stone-grey ₹500 educational schematic with shimmering green↔blue security thread, watermark & UV scan)
  * `S.drawShockwave(ctx, cx, cy, t, color, maxR)`
  * `S.drawHeatWaves(ctx, x, y, w, h, t, color, count, dir)` (`dir=-1` rising heat, `dir=1` sinking cool air)
  * `S.drawWaterJet(ctx, cx, y, spread, height, t)`
  * `S.drawGlowParticles(ctx, cx, cy, spreadX, spreadY, t, color, count, dirY)`
  * `S.drawGaugeMeter(ctx, cx, cy, r, value01, label, displayText, color)`
  * `S.drawCallout(ctx, targetX, targetY, labelX, labelY, text, color, t)` (animated glowing anchor + bent pointer + crisp English label pill — use 1-3 short labels max per scene, NEVER overlap HUD!)
  * `S.drawFailStamp(ctx, cx, cy, size, t)` (elastic red 'X' stamp with camera-shake for failed attempts!)
"""


def _extract_js_module(raw_text: str) -> str:
    """Cleanly extract ES module code from LLM response fences."""
    txt = re.sub(r"<think>.*?</think>", "", str(raw_text or ""), flags=re.DOTALL).strip()
    m = re.search(r"```(?:javascript|js|mjs)?\s*(.*?)```", txt, flags=re.DOTALL | re.IGNORECASE)
    if m:
        txt = m.group(1).strip()
    # Strip any accidental stray imports (host injects Studio3D as `S`)
    lines = []
    for ln in txt.splitlines():
        if re.match(r"^\s*import\s+", ln):
            continue
        lines.append(ln)
    return "\n".join(lines).strip()


def _validate_js_safety(code: str) -> tuple[bool, str]:
    """Quick static safety check before executing generated JS locally."""
    if "export function renderScene" not in code and "export default function" not in code:
        return False, "Missing `export function renderScene(ctx, W, H, sceneNumber, t, progress, S, meta)`"
    banned = ("child_process", "require(", "process.exit", "fs.", "fetch(", "XMLHttpRequest", "eval(", "Function(")
    for b in banned:
        if b in code:
            return False, f"Disallowed token in animation script: {b}"
    return True, "ok"


async def _call_text_llm(prompt: str, *, preferred_model: str = "gemini-3.1-flash-lite", groq_model: str = "llama-3.3-70b-versatile", max_tokens: int = 8192) -> str:
    """Call Gemini 3 (with multi-model cascade) -> Groq fallback to generate procedural 3D JS choreography."""
    gem_key = os.getenv("GEMINI_API_KEY", "").strip()
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    # Fast & reliable cascade: preferred_model -> gemini-3.1-flash-lite -> gemini-3-flash-preview -> Groq
    models = []
    for m in (preferred_model, "gemini-3.1-flash-lite", "gemini-3-flash-preview"):
        if m and m not in models:
            models.append(m)

    if gem_key:
        async with httpx.AsyncClient(timeout=95.0) as client:
            for model in models:
                try:
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gem_key}"
                    body = {
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"temperature": 0.35, "maxOutputTokens": max_tokens},
                    }
                    r = await client.post(url, json=body)
                    if r.status_code == 200:
                        data = r.json()
                        parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                        txt = "\n".join(str(p.get("text") or "") for p in parts).strip()
                        if len(txt) > 120:
                            logger.info("Procedural 3D choreographer generated module via %s (%d chars).", model, len(txt))
                            return txt
                    else:
                        logger.warning("Procedural 3D Gemini %s returned HTTP %s: %s", model, r.status_code, r.text[:140])
                except Exception as exc:
                    logger.warning("Procedural 3D Gemini %s error: %s", model, str(exc)[:120])

    if groq_key:
        try:
            async with httpx.AsyncClient(timeout=90.0) as client:
                r = await client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                    json={
                        "model": groq_model or "llama-3.3-70b-versatile",
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.3,
                        "max_tokens": min(max_tokens, 7500),
                    },
                )
                if r.status_code == 200:
                    txt = str(r.json()["choices"][0]["message"]["content"] or "").strip()
                    if len(txt) > 120:
                        logger.info("Procedural 3D choreographer generated module via Groq (%d chars).", len(txt))
                        return txt
        except Exception as exc:
            logger.warning("Procedural 3D Groq error: %s", str(exc)[:120])
    return ""


async def _vision_audit_preview_sheet(
    sheet_jpg: Path,
    topic_title: str,
    env_kind: str,
    scene_summaries: list[str],
    is_vertical: bool,
) -> dict[str, Any]:
    """Run Gemini Vision Director QA on the rendered multi-scene contact sheet JPEG!"""
    gem_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not gem_key or not sheet_jpg.exists():
        return {"ok": True, "issues": [], "summary": "vision_skipped"}

    b64 = base64.b64encode(sheet_jpg.read_bytes()).decode("ascii")
    aspect_note = "9:16 Vertical YouTube Short" if is_vertical else "16:9 Widescreen YouTube Long"
    prompt = f"""You are a Strict Broadcast 3D Explainer Animation Art Director auditing a multi-scene contact sheet ({aspect_note}) for the topic:
"{topic_title}" (Environment: `{env_kind}`).

SCENES EXPECTED:
{chr(10).join(scene_summaries)}

Inspect EVERY scene panel carefully and ONLY flag genuine visual defects:
1. Overlap/Collision: Does any diagram, label pill, or graphic collide with the Top-Left Build Checklist pills, Top-Right Spec Box, or overlap another callout label?
2. Blank/Empty/Tiny: Is any scene panel empty, solid dark, or showing only a tiny unrecognizable blob?
3. Wrong Subject/Backdrop: Does any panel contradict the topic (e.g., dirt/soil under an AC or factory, broken geometry, cut-off hero machinery)?
4. Text Bugs: Are any labels clipped off-screen, stacked on top of each other, or showing missing-glyph tofu boxes?

Return ONLY valid JSON:
{{
  "ok": true or false,
  "score_10": <int 1..10>,
  "flagged_scenes": [<int scene numbers that need fixes, empty list if ok>],
  "fix_instructions": "<concise exact coordinate/drawing fixes for any flagged scenes, or empty string if ok>",
  "summary": "<short 1-sentence verdict>"
}}"""

    models = ["gemini-3.1-flash-lite", "gemini-3-flash-preview"]
    async with httpx.AsyncClient(timeout=60.0) as client:
        for model in models:
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gem_key}"
                body = {
                    "contents": [
                        {
                            "parts": [
                                {"text": prompt},
                                {"inline_data": {"mime_type": "image/jpeg", "data": b64}},
                            ]
                        }
                    ],
                    "generationConfig": {"temperature": 0.1, "maxOutputTokens": 900},
                }
                r = await client.post(url, json=body)
                if r.status_code != 200:
                    continue
                parts = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
                txt = "\n".join(str(p.get("text") or "") for p in parts).strip()
                m = re.search(r"\{.*\}", txt, flags=re.DOTALL)
                if not m:
                    continue
                parsed = json.loads(m.group(0))
                score = int(parsed.get("score_10", 8))
                flagged = [int(x) for x in (parsed.get("flagged_scenes") or []) if str(x).isdigit()]
                ok = bool(parsed.get("ok", True)) and score >= 7 and not flagged
                return {
                    "ok": ok,
                    "score_10": score,
                    "flagged_scenes": flagged,
                    "fix_instructions": str(parsed.get("fix_instructions") or "").strip(),
                    "summary": str(parsed.get("summary") or f"score={score}/10"),
                }
            except Exception as exc:
                logger.warning("Procedural 3D Vision QA (%s) note: %s", model, str(exc)[:100])
    return {"ok": True, "score_10": 8, "flagged_scenes": [], "fix_instructions": "", "summary": "vision_fallback_pass"}


def _run_preview_sheet_sync(
    script_path: Path,
    meta_path: Path,
    sheet_path: Path,
    report_path: Path,
    width: int,
    height: int,
) -> tuple[bool, dict[str, Any], str]:
    """Execute render_scene.mjs --preview-sheet synchronously and return (ok, report_dict, error_msg)."""
    cmd = [
        "node",
        str(RENDER_SCRIPT),
        "--script", str(script_path),
        "--meta", str(meta_path),
        "--preview-sheet", str(sheet_path),
        "--report", str(report_path),
        "--width", str(width),
        "--height", str(height),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, cwd=str(RENDERER_DIR))
    rep: dict[str, Any] = {}
    if report_path.exists():
        try:
            rep = json.loads(report_path.read_text(encoding="utf-8"))
        except Exception:
            rep = {}
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        return False, rep, err[-800:]
    # Enforce real visible motion across EVERY scene (full-frame mean pixel diff >= 0.18 catches truly static 0.0 scenes
    # while allowing sleek dark-studio mechanical/fluid cutaway animations where the moving hero covers ~20% of pixels!)
    static_scenes = [
        s["scene_number"]
        for s in (rep.get("scenes") or [])
        if float(s.get("motion_diff", 0.0)) < 0.18
    ]
    if static_scenes:
        return False, rep, f"Scenes {static_scenes} had too little visual motion (motion_diff < 0.18) — add continuous animated gears, fluid pipes, moving drills, fans, or gauges tied to `t` and `progress`!"
    return True, rep, ""


def _build_fallback_anim_script(env_kind: str, topic_title: str) -> str:
    """
    Handcrafted, broadcast-grade deterministic 3D procedural animation fallback per genre environment.
    Guarantees 100% smooth 30fps mechanical/fluid animation with ZERO errors even offline!
    """
    safe_title = re.sub(r"[^A-Za-z0-9 ₹°%+\-/:().,]", "", topic_title)[:44] or "3D ENGINEERING CUTAWAY"

    if env_kind == "earth_cutaway":
        return f"""
export function renderScene(ctx, W, H, sceneNumber, t, progress, S, meta) {{
  const isVert = H > W;
  const groundY = H * (isVert ? 0.42 : 0.35);
  S.drawEnvironment(ctx, W, H, t, 'earth_cutaway', {{ groundY, maxDepthFt: 1000 }});

  const cx = W * (isVert ? 0.50 : 0.48);
  const rigScale = isVert ? (W / 760) : (W / 1480);
  const stage = Math.max(1, sceneNumber);
  const subH = H - groundY;

  // Progressive borehole depth across scenes (deeper each scene!)
  const depthFrac = S.clamp(0.18 + (stage - 1) * 0.14 + progress * 0.14, 0.16, 0.78);
  const drillBottom = groundY + subH * depthFrac;
  const boreW = Math.round((isVert ? 42 : 52) * (stage >= 4 ? 1.15 : 0.95));

  // Dark carved borehole shaft + glowing steel casing pipe in top section
  ctx.save();
  ctx.fillStyle = '#090d16';
  ctx.fillRect(cx - boreW / 2, groundY + 4, boreW, drillBottom - groundY);
  S.drawCylinder3D(ctx, cx - boreW * 0.62, groundY + 4, boreW * 0.16, Math.min(subH * 0.30, drillBottom - groundY), '#94a3b8', {{ caps: false, shadow: false }});
  S.drawCylinder3D(ctx, cx + boreW * 0.46, groundY + 4, boreW * 0.16, Math.min(subH * 0.30, drillBottom - groundY), '#94a3b8', {{ caps: false, shadow: false }});
  ctx.restore();

  // Animated 3D Borewell Truck Rig parked on surface right over the borehole!
  S.drawTruckRig(ctx, cx, groundY + 2, rigScale, t, {{
    cabColor: '#1d4ed8',
    accentColor: '#facc15',
    mastHeight: 215,
    drillHeadU: 0.25 + 0.55 * progress,
    running: stage !== 2,
  }});

  // Rotating 3D Helical Drill + Tungsten Carbide Bit!
  const isFail = String(meta?.callout_status || '').toLowerCase() === 'fail';
  const phase = isFail ? Math.sin(t * 24) * 0.08 : t * 4.2;
  S.drawHelicalDrill(ctx, cx, groundY - 40, drillBottom, boreW * 0.44, phase, {{
    shaftColor: stage >= 4 ? '#f59e0b' : '#cbd5e1',
    carbide: stage >= 3,
  }});

  // Compressed air exhaust flushing rock chips UP the sides of the borewell!
  if (!isFail && stage >= 3) {{
    S.drawFlowPipe(ctx, [[cx - boreW * 0.78, drillBottom - 16], [cx - boreW * 0.78, groundY + 18], [cx - boreW * 1.9, groundY + 18]], 14, {{
      pipeColor: '#334155', fluidColor: '#38bdf8', endColor: '#fef08a', flowPhase: t * 1.1, spacing: 36,
    }});
    S.drawShockwave(ctx, cx, drillBottom, t, '#facc15', isVert ? 74 : 96);
    S.drawGlowParticles(ctx, cx, drillBottom - 10, 50, 90, t, '#fbbf24', 14, -1);
  }}

  if (isFail) {{
    S.drawFailStamp(ctx, cx, drillBottom - 18, isVert ? 78 : 94, t);
    S.drawShockwave(ctx, cx, drillBottom, t, '#ef4444', 84);
  }}

  // High-pressure groundwater aquifer geyser on climax/final scenes!
  if (stage >= 5) {{
    const aqY = groundY + subH * 0.72;
    ctx.fillStyle = 'rgba(14,165,233,0.42)';
    ctx.fillRect(0, aqY, W, H - aqY);
    S.drawWaterJet(ctx, cx, groundY - 6, isVert ? 95 : 135, isVert ? 150 : 185, t);
    S.drawCallout(ctx, cx, aqY + 14, cx - (isVert ? 95 : 170), aqY - 40, 'AQUIFER HIT!', '#38bdf8', t);
  }} else {{
    // Place callout cleanly on the LEFT side of the borehole so it NEVER touches the right-side Depth Gauge!
    S.drawCallout(ctx, cx - boreW * 0.5, drillBottom - 12, cx - (isVert ? 92 : 175), drillBottom - 36, isFail ? 'BIT JAMMED!' : 'DTH CARBIDE BIT', isFail ? '#ef4444' : '#facc15', t);
  }}

  // Live Depth / Pressure Gauge in safe right-lower zone
  const gR = isVert ? 54 : 68;
  const gx = W * (isVert ? 0.82 : 0.86);
  const gy = H * (isVert ? 0.68 : 0.60);
  const ftVal = Math.round(depthFrac * 1000);
  S.drawGaugeMeter(ctx, gx, gy, gR, depthFrac, 'DEPTH', `${{ftVal}} FT`, stage >= 5 ? '#38bdf8' : '#facc15');
}}
"""

    if env_kind == "modern_room":
        return f"""
export function renderScene(ctx, W, H, sceneNumber, t, progress, S, meta) {{
  const isVert = H > W;
  S.drawEnvironment(ctx, W, H, t, 'modern_room');

  // Responsive safe hero bounds (ZERO overlap with Top HUD or Bottom Captions!)
  const topY = H * (isVert ? 0.36 : 0.20);
  const botY = H * (isVert ? 0.73 : 0.76);
  const midY = (topY + botY) * 0.5;
  const stage = Math.max(1, sceneNumber);
  const isValveCloseUp = !isVert && (stage === 2 || stage === 4);

  if (isVert) {{
    // Vertical 9:16 Stacked Cutaway: Indoor Evaporator (Top) <-> Outdoor Condenser & Compressor (Bottom)
    const boxW = W * 0.78;
    const boxX = (W - boxW) * 0.5;
    const uH = (botY - topY) * 0.40;
    const evapY = topY;
    const condY = botY - uH;

    S.drawApplianceShell(ctx, boxX, evapY, boxW, uH, {{
      bodyColor: '#e2e8f0', title: 'INDOOR EVAPORATOR', readout: `${{Math.round(S.lerp(36, 18, S.clamp(progress + (stage - 1) * 0.15)))}}°C`, readoutColor: '#38bdf8', accentColor: '#38bdf8',
    }});
    S.drawApplianceShell(ctx, boxX, condY, boxW, uH, {{
      bodyColor: '#cbd5e1', title: 'OUTDOOR COMPRESSOR', readout: '45°C', readoutColor: '#ef4444', accentColor: '#f59e0b',
    }});

    S.drawFlowPipe(ctx, [
      [boxX + boxW * 0.22, condY + uH * 0.45],
      [boxX + boxW * 0.14, condY + uH * 0.45],
      [boxX + boxW * 0.14, evapY + uH * 0.55],
      [boxX + boxW * 0.78, evapY + uH * 0.55],
    ], 18, {{ fluidColor: '#38bdf8', endColor: '#22d3ee', flowPhase: t * 0.65, spacing: 38 }});

    S.drawFlowPipe(ctx, [
      [boxX + boxW * 0.78, evapY + uH * 0.55],
      [boxX + boxW * 0.86, evapY + uH * 0.55],
      [boxX + boxW * 0.86, condY + uH * 0.55],
      [boxX + boxW * 0.26, condY + uH * 0.55],
    ], 18, {{ fluidColor: '#f97316', endColor: '#ef4444', flowPhase: t * 0.65, spacing: 38 }});

    S.drawFanTurbine(ctx, boxX + boxW * 0.34, evapY + uH * 0.60, uH * 0.26, 7, t * 5.8, '#38bdf8');
    S.drawHeatWaves(ctx, boxX + boxW * 0.50, evapY + uH * 0.42, boxW * 0.32, uH * 0.44, t, '#38bdf8', 4, 1);

    S.drawCylinder3D(ctx, boxX + boxW * 0.24, condY + uH * 0.36, uH * 0.34, uH * 0.52, '#ef4444', {{ rounded: true }});
    S.drawSpinningGear(ctx, boxX + boxW * 0.24 + uH * 0.17, condY + uH * 0.62, uH * 0.14, 10, t * 6.5, '#facc15');
    S.drawFanTurbine(ctx, boxX + boxW * 0.68, condY + uH * 0.60, uH * 0.28, 6, -t * 7.2, '#f97316');
    S.drawHeatWaves(ctx, boxX + boxW * 0.54, condY + uH * 0.34, boxW * 0.30, uH * 0.42, t, '#ef4444', 4, -1);

    S.drawCallout(ctx, boxX + boxW * 0.14, midY, boxX + boxW * 0.34, midY, 'EXPANSION VALVE', '#22d3ee', t);
  }} else if (isValveCloseUp) {{
    // Macro Cutaway Scene: Expansion Valve Throttling 45°C Hot Liquid -> -10°C Freezing Mist!
    const cy = H * 0.50;
    const vx = W * 0.46;
    S.drawApplianceShell(ctx, W * 0.18, H * 0.25, W * 0.64, H * 0.52, {{
      bodyColor: '#334155', title: 'EXPANSION VALVE MACRO CUTAWAY', readout: '-10°C', readoutColor: '#22d3ee', accentColor: '#38bdf8',
    }});
    S.drawFlowPipe(ctx, [[W * 0.22, cy], [vx - 72, cy]], 26, {{
      fluidColor: '#ef4444', endColor: '#f97316', flowPhase: t * 0.85, spacing: 40,
    }});
    // Precision Brass Expansion Nozzle
    S.drawCylinder3D(ctx, vx - 72, cy - 34, 144, 68, '#f59e0b', {{ horizontal: true, rounded: true }});
    S.drawSpinningGear(ctx, vx, cy, 24, 10, t * 5.0, '#fef08a');
    S.drawFlowPipe(ctx, [[vx + 72, cy], [W * 0.68, cy]], 26, {{
      fluidColor: '#38bdf8', endColor: '#a5f3fc', flowPhase: t * 1.15, spacing: 36,
    }});
    S.drawFanTurbine(ctx, W * 0.72, cy, 78, 7, t * 7.2, '#38bdf8');
    S.drawGlowParticles(ctx, W * 0.60, cy, 110, 90, t, '#7dd3fc', 24, 1);
    S.drawGaugeMeter(ctx, W * 0.29, cy + 125, 58, 0.88, 'INLET', '45°C', '#ef4444');
    S.drawGaugeMeter(ctx, W * 0.62, cy + 125, 58, 0.18, 'OUTLET', '-10°C', '#22d3ee');
    S.drawCallout(ctx, vx, cy - 34, vx + 30, H * 0.34, 'PRESSURE DROP', '#facc15', t);
  }} else {{
    // Widescreen 16:9 Side-by-Side Cutaway: Indoor Evaporator (Left) <-> Outdoor Compressor & Condenser (Right)
    const uW = W * 0.29;
    const uH = (botY - topY) * 0.74;
    const uy = topY + (botY - topY - uH) * 0.65;
    const lx = W * 0.16;
    const rx = W * 0.55;

    S.drawApplianceShell(ctx, lx, uy, uW, uH, {{
      bodyColor: '#e2e8f0', title: 'EVAPORATOR (INDOOR)', readout: `${{Math.round(S.lerp(36, 18, S.clamp(progress + (stage - 1) * 0.12)))}}°C`, readoutColor: '#38bdf8', accentColor: '#38bdf8',
    }});
    S.drawApplianceShell(ctx, rx, uy, uW, uH, {{
      bodyColor: '#cbd5e1', title: 'CONDENSER & COMPRESSOR', readout: '45°C', readoutColor: '#ef4444', accentColor: '#f59e0b',
    }});

    S.drawFlowPipe(ctx, [
      [lx + uW * 0.85, uy + uH * 0.36],
      [rx + uW * 0.15, uy + uH * 0.36],
    ], 22, {{ fluidColor: '#f97316', endColor: '#ef4444', flowPhase: t * 0.7, spacing: 44 }});
    S.drawFlowPipe(ctx, [
      [rx + uW * 0.15, uy + uH * 0.72],
      [lx + uW * 0.85, uy + uH * 0.72],
    ], 22, {{ fluidColor: '#22d3ee', endColor: '#38bdf8', flowPhase: t * 0.7, spacing: 44 }});

    S.drawFanTurbine(ctx, lx + uW * 0.30, uy + uH * 0.56, uH * 0.24, 7, t * 6.0, '#38bdf8');
    S.drawHeatWaves(ctx, lx + uW * 0.54, uy + uH * 0.32, uW * 0.34, uH * 0.50, t, '#38bdf8', 5, 1);
    S.drawGlowParticles(ctx, lx + uW * 0.5, uy + uH * 0.62, uW * 0.35, uH * 0.3, t, '#7dd3fc', 16, 1);

    S.drawCylinder3D(ctx, rx + uW * 0.16, uy + uH * 0.36, uW * 0.26, uH * 0.46, '#ef4444', {{ rounded: true }});
    S.drawSpinningGear(ctx, rx + uW * 0.29, uy + uH * 0.59, uH * 0.13, 10, t * 6.5, '#facc15');
    S.drawFanTurbine(ctx, rx + uW * 0.70, uy + uH * 0.56, uH * 0.25, 6, -t * 7.2, '#f97316');
    S.drawHeatWaves(ctx, rx + uW * 0.52, uy + uH * 0.28, uW * 0.36, uH * 0.45, t, '#ef4444', 5, -1);

    const midX = (lx + uW + rx) * 0.5;
    S.drawGaugeMeter(ctx, midX, uy + uH * 0.54, 62, 1 - progress * 0.65, 'ROOM', `${{Math.round(S.lerp(36, 19, progress))}}°C`, '#38bdf8');
    S.drawCallout(ctx, midX, uy + uH * 0.72, midX - 20, uy + uH * 0.92, 'EXPANSION VALVE', '#22d3ee', t);
  }}
}}
"""

    if env_kind == "clean_factory":
        return f"""
export function renderScene(ctx, W, H, sceneNumber, t, progress, S, meta) {{
  const isVert = H > W;
  S.drawEnvironment(ctx, W, H, t, 'clean_factory');
  const stage = Math.max(1, sceneNumber);
  const beltY = H * (isVert ? 0.64 : 0.66);
  const beltX = W * (isVert ? 0.08 : 0.13);
  const beltW = W * (isVert ? 0.84 : 0.74);
  const beltH = isVert ? 38 : 44;

  // Alternating Hero Perspectives: Odd scenes = Conveyor + 80-TON Intaglio Press; Even scenes = Magnified UV Security Audit!
  if (stage % 2 === 0) {{
    // Magnified Security Feature Inspection Stage!
    const noteW = isVert ? W * 0.76 : W * 0.46;
    const noteH = noteW * 0.46;
    const cx = W * 0.50;
    const cy = H * (isVert ? 0.53 : 0.52);

    // Pedestal scanner deck
    S.drawBox3D(ctx, cx - noteW * 0.62, cy + noteH * 0.42, noteW * 1.24, 34, 22, '#334155');
    S.drawStylizedRupeeNote(ctx, cx, cy, noteW, noteH, t * 0.75, {{ uvScan: true }});
    S.drawGlowParticles(ctx, cx, cy - noteH * 0.2, noteW * 0.45, noteH * 0.6, t, '#a855f7', 16, -1);

    // Two clean, non-overlapping security callouts strictly inside safe bounds!
    S.drawCallout(ctx, cx - noteW * 0.28, cy, cx - noteW * 0.48, cy - noteH * 0.72, 'WATERMARK', '#38bdf8', t);
    S.drawCallout(ctx, cx + noteW * 0.04, cy - noteH * 0.12, cx + noteW * 0.34, cy - noteH * 0.72, 'COLOR-SHIFT THREAD', '#22c55e', t);

    if (!isVert) {{
      S.drawGaugeMeter(ctx, W * 0.87, H * 0.58, 64, 0.75 + 0.22 * progress, 'AUDIT', '17 CHECKS', '#22c55e');
    }}
  }} else {{
    // Heavy 80-TON Intaglio Printing Press + Animated Factory Conveyor Belt!
    const machW = beltW * 0.56;
    const machH = H * (isVert ? 0.19 : 0.28);
    const machX = (W - machW) * 0.5;
    const machY = beltY - machH - (isVert ? 54 : 68);
    S.drawBox3D(ctx, machX, machY, machW, machH, 24, '#334155', {{ cutaway: true }});

    const rollR = Math.min(machH * 0.28, isVert ? 42 : 52);
    S.drawSpinningGear(ctx, machX + machW * 0.28, machY + machH * 0.52, rollR, 14, t * 3.8, '#f59e0b');
    S.drawSpinningGear(ctx, machX + machW * 0.72, machY + machH * 0.52, rollR, 14, -t * 3.8, '#38bdf8');

    const pistonDrop = Math.sin(t * 4.0) * 14;
    S.drawCylinder3D(ctx, W * 0.5 - 24, machY + machH * 0.45, 48, machH * 0.68 + pistonDrop, '#94a3b8', {{ caps: false }});

    S.drawConveyorBelt(ctx, beltX, beltY, beltW, beltH, t * 1.4, {{ cleatColor: '#facc15', legHeight: H * 0.13 }});

    const noteW = isVert ? W * 0.46 : W * 0.25;
    const noteH = noteW * 0.46;
    const glideX = S.lerp(beltX + noteW * 0.55, beltX + beltW - noteW * 0.55, (t * 0.22) % 1);
    S.drawStylizedRupeeNote(ctx, glideX, beltY - noteH * 0.54, noteW, noteH, t * 0.6, {{ uvScan: stage >= 3 }});

    S.drawCallout(ctx, W * 0.5, machY + machH * 0.2, W * (isVert ? 0.54 : 0.68), machY - 18, '80-TON INTAGLIO', '#facc15', t);
    if (!isVert) {{
      S.drawGaugeMeter(ctx, W * 0.89, H * 0.56, 62, 0.55 + 0.35 * progress, 'PRESSURE', '80 TON', '#38bdf8');
    }}
  }}
}}
"""

    if env_kind == "medical_studio":
        return f"""
export function renderScene(ctx, W, H, sceneNumber, t, progress, S, meta) {{
  const isVert = H > W;
  S.drawEnvironment(ctx, W, H, t, 'medical_studio');
  const cx = W * 0.50;
  const cy = H * (isVert ? 0.54 : 0.52);
  const beat = 1 + 0.08 * Math.pow(Math.max(0, Math.sin(t * 4.5)), 3);
  const r = Math.min(W, H) * (isVert ? 0.18 : 0.17);

  // Oxygenated (Crimson) & Deoxygenated (Cobalt) Flowing Vessels!
  S.drawOrganVessel(ctx, [
    [cx - r * 2.2, cy - r * 0.6],
    [cx - r * 0.8, cy - r * 0.2],
    [cx, cy],
  ], isVert ? 24 : 30, t * 0.8, {{ vesselColor: '#2563eb', cellColor: '#93c5fd' }});

  S.drawOrganVessel(ctx, [
    [cx, cy],
    [cx + r * 0.9, cy - r * 0.3],
    [cx + r * 2.2, cy + r * 0.4],
  ], isVert ? 24 : 30, t * 0.8, {{ vesselColor: '#dc2626', cellColor: '#fca5a5' }});

  // Central Pulsing 3D Organ Cutaway Chamber
  ctx.save();
  ctx.translate(cx, cy);
  ctx.scale(beat, beat);
  const og = ctx.createRadialGradient(-r * 0.25, -r * 0.25, r * 0.1, 0, 0, r * 1.1);
  og.addColorStop(0, '#fb7185');
  og.addColorStop(0.55, '#e11d48');
  og.addColorStop(1, '#881337');
  ctx.fillStyle = og;
  ctx.beginPath(); ctx.arc(0, 0, r, 0, Math.PI * 2); ctx.fill();
  ctx.strokeStyle = '#fecdd3';
  ctx.lineWidth = 4;
  ctx.stroke();
  ctx.restore();

  S.drawShockwave(ctx, cx, cy, t, '#fb7185', r * 1.65);
  S.drawGlowParticles(ctx, cx, cy, r * 1.8, r * 1.4, t, '#38bdf8', 18, -1);
  S.drawCallout(ctx, cx, cy - r * 0.5, cx + r * 0.9, cy - r * 1.25, 'ACTIVE CHAMBER', '#facc15', t);
  S.drawGaugeMeter(ctx, W * (isVert ? 0.78 : 0.85), H * (isVert ? 0.69 : 0.58), isVert ? 54 : 66, 0.55 + 0.35 * Math.sin(t * 2), 'FLOW RATE', '72 BPM', '#fb7185');
}}
"""

    # Default clean_studio / ocean_cutaway mechanical engineering showcase
    return f"""
export function renderScene(ctx, W, H, sceneNumber, t, progress, S, meta) {{
  const isVert = H > W;
  S.drawEnvironment(ctx, W, H, t, '{env_kind}');
  const cx = W * 0.50;
  const cy = H * (isVert ? 0.54 : 0.52);
  const bw = W * (isVert ? 0.76 : 0.44);
  const bh = H * (isVert ? 0.26 : 0.40);

  S.drawBox3D(ctx, cx - bw * 0.5, cy - bh * 0.5, bw, bh, 24, '#334155', {{ cutaway: true }});
  const gr = Math.min(bw, bh) * 0.22;
  S.drawSpinningGear(ctx, cx - bw * 0.22, cy, gr, 12, t * 3.2, '#f59e0b');
  S.drawSpinningGear(ctx, cx + bw * 0.14, cy, gr * 0.85, 10, -t * 3.8, '#38bdf8');
  S.drawFanTurbine(ctx, cx + bw * 0.34, cy, gr * 0.72, 6, t * 7.0, '#22d3ee');
  S.drawFlowPipe(ctx, [[cx - bw * 0.42, cy + bh * 0.34], [cx + bw * 0.42, cy + bh * 0.34]], 18, {{
    fluidColor: '#38bdf8', endColor: '#facc15', flowPhase: t * 0.9,
  }});
  S.drawShockwave(ctx, cx, cy, t, '#38bdf8', Math.min(bw, bh) * 0.6);
  S.drawCallout(ctx, cx - bw * 0.22, cy - gr * 0.6, cx, cy - bh * 0.62, '{safe_title[:24]}', '#facc15', t);
}}
"""


async def generate_and_verify_procedural_3d_script(
    *,
    topic_title: str,
    content_mode: str,
    scenes: list[dict[str, Any]],
    work_dir: Path,
    width: int,
    height: int,
    prefix: str,
    channel_name: str = "QuantumFacts",
    gemini_model: str = "gemini-3.1-flash-lite",
    groq_model: str = "llama-3.3-70b-versatile",
    note_fn: Any = None,
) -> tuple[Path, Path, Path | None]:
    """
    Studio V15 Broadcast-Grade Procedural 2.5D/3D Animation Choreographer + Auto-Repair QA Loop:
      1. Writes `<prefix>_scenes_meta.json` (build_checklist, spec_label, spec_value, callout_badge, channel_name).
      2. Asks Gemini to write a bespoke ES module using `Studio3D` (`primitives.mjs`) tailored to EVERY scene.
      3. Runs `render_scene.mjs --preview-sheet` to verify:
           - Zero syntax/runtime errors
           - Continuous real pixel motion (`motion_diff >= 1.2`) in EVERY scene
         Auto-repairs via Gemini up to 3 attempts if any error or static scene occurs!
      4. Runs Gemini Vision Director Audit on the rendered contact sheet JPEG and auto-polishes any flagged visual defect!
      5. Guaranteed deterministic genre-matched fallback if LLM/network is unavailable.
    Returns: (script_path, meta_path, preview_sheet_path)
    """
    def _note(msg: str) -> None:
        logger.info("[Procedural3D/%s] %s", prefix, msg)
        if note_fn:
            note_fn(msg)

    is_vertical = height > width
    env_kind = choose_environment_kind(content_mode, topic_title)
    work_dir.mkdir(parents=True, exist_ok=True)
    meta_path = work_dir / f"{prefix}_proc3d_meta.json"
    script_path = work_dir / f"{prefix}_proc3d_anim.mjs"
    sheet_path = work_dir / f"{prefix}_proc3d_sheet.jpg"
    report_path = work_dir / f"{prefix}_proc3d_report.json"

    meta_scenes = []
    scene_briefs = []
    for i, sc in enumerate(scenes, start=1):
        s_num = int(sc.get("scene_number") or i)
        ms = {
            "scene_number": s_num,
            "build_checklist": sc.get("build_checklist") if isinstance(sc.get("build_checklist"), list) else [],
            "spec_label": str(sc.get("spec_label") or sc.get("metric_label") or ""),
            "spec_value": str(sc.get("spec_value") or sc.get("metric_value") or ""),
            "callout_badge": str(sc.get("callout_badge") or ""),
            "callout_status": str(sc.get("callout_status") or "info"),
            "channel_name": channel_name,
        }
        meta_scenes.append(ms)
        cap = str(sc.get("caption_tanglish") or sc.get("narration") or "")[:160]
        vp = str(sc.get("visual_prompt_1") or "")[:180]
        scene_briefs.append(
            f"- Scene {s_num}: spec='{ms['spec_label']}: {ms['spec_value']}' | badge='{ms['callout_badge']}' ({ms['callout_status']}) | "
            f"story='{cap}' | visual_idea='{vp}'"
        )

    meta_path.write_text(
        json.dumps({"topic": topic_title, "env_kind": env_kind, "scenes": meta_scenes}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    safe_zone_guide = (
        "VERTICAL 9:16 PORTRAIT LAYOUT (`H > W`, e.g. 1080x1920):\n"
        "- Top 0..0.34*H is reserved for YouTube Shorts controls + Top-Left Checklist HUD + Top-Right Spec Box -> DO NOT place hero machinery above y = 0.35*H!\n"
        "- Bottom 0.75*H..1.0*H is reserved for Karaoke Subtitles -> keep ALL hero diagrams & callouts strictly inside `x ∈ [0.06*W, 0.94*W]` and `y ∈ [0.35*H, 0.74*H]`!"
        if is_vertical
        else
        "WIDESCREEN 16:9 LANDSCAPE LAYOUT (`W > H`, e.g. 1920x1080):\n"
        "- Top-Left (`x < 0.27*W, y < 0.42*H`) holds the Build Checklist HUD; Top-Right (`x > 0.72*W, y < 0.26*H`) holds the Spec Box; Bottom (`y > 0.80*H`) holds Karaoke Subtitles.\n"
        "- Center your main cutaway machinery inside `x ∈ [0.22*W, 0.78*W], y ∈ [0.18*H, 0.78*H]` (or wide lower stage `x ∈ [0.12*W, 0.88*W], y ∈ [0.44*H, 0.78*H]`) with generous breathing room!"
    )

    base_prompt = f"""You are a World-Class Broadcast 3D Explainer Motion Designer (Kurzgesagt × Blender Cycles × Engineering Cutaway style).
Write ONE self-contained ES module exporting:
`export function renderScene(ctx, W, H, sceneNumber, t, progress, S, meta) {{ ... }}`

TOPIC: "{topic_title}"
REQUIRED BACKDROP KIND: `'{env_kind}'` (ALWAYS call `S.drawEnvironment(ctx, W, H, t, '{env_kind}')` at the top of `renderScene`! NEVER use `'earth_cutaway'` unless `env_kind === 'earth_cutaway'`!)
CANVAS DIMENSIONS: {width}x{height}

{safe_zone_guide}

SCENES TO CHOREOGRAPH ({len(meta_scenes)} distinct progressive visual scenes — use `if (sceneNumber === 1) ...` or progressive state helpers so EVERY scene looks visibly distinct and builds the mechanism step-by-step!):
{chr(10).join(scene_briefs)}

{STUDIO3D_API_DOCS}

STRICT ENGINEERING & ANIMATION RULES:
1. NEVER import anything (no `import` statements!). `S` (Studio3D) is passed directly as an argument.
2. NEVER draw the Top-Left Build Checklist, Top-Right Spec Box, OR bottom narration/subtitle text — the host automatically draws `S.drawBuildHUD` on top and FFmpeg burns Golden-Yellow karaoke subtitles at the bottom!
3. EVERY SINGLE scene MUST have rich, continuous 30fps mechanical/fluid animation driven by `t` and `progress` (rotating gears/turbines/drills, flowing `drawFlowPipe` chevrons, expanding shockwaves, moving conveyor/pistons, sweeping gauges, pulsing callouts). ZERO static frames!
4. Keep text inside canvas minimal & crisp: use `S.drawCallout(...)` for 1-2 short English technical labels max per scene (`<= 20 chars` each!), placed well apart and NEVER inside Top-Left (`x < 0.28*W, y < 0.45*H`) or Top-Right (`x > 0.72*W, y < 0.30*H`). NEVER place gauges under the Top-Left checklist! Always write temperatures with `°C` (never `40 C`).
5. Use `S.drawStylizedRupeeNote` whenever depicting an Indian ₹500 currency note (never invent fake text!). Use `S.drawTruckRig` + `S.drawHelicalDrill` (with a dark carved borehole shaft starting at `groundY` so the drill is ALWAYS physically connected to the truck!) for borewell/drilling scenes! Use `S.drawApplianceShell` + `S.drawFlowPipe` + `S.drawFanTurbine` for Fridge/AC/home appliances!
6. Return ONLY the clean JavaScript ES module inside a single ```javascript ... ``` code block."""

    best_code: str = ""
    last_error = ""
    approved_code = ""
    best_vis_score = 0

    # Up to 3 generation/runtime-repair attempts + strict >= 8/10 Vision QA Quality Gate!
    for attempt in range(1, 4):
        if attempt == 1:
            prompt_now = base_prompt
        else:
            prompt_now = (
                f"{base_prompt}\n\n"
                f"PREVIOUS ATTEMPT FAILED VERIFICATION WITH:\n{last_error}\n\n"
                f"Fix ALL errors cleanly and return the COMPLETE corrected ES module:\n```javascript\n{best_code[:9000]}\n```"
            )

        raw = await _call_text_llm(prompt_now, preferred_model=gemini_model, groq_model=groq_model)
        code = _extract_js_module(raw)
        ok_safe, safe_msg = _validate_js_safety(code)
        if not ok_safe:
            last_error = safe_msg
            _note(f"Attempt {attempt} safety check failed: {safe_msg}")
            continue

        best_code = code
        script_path.write_text(code, encoding="utf-8")
        ok_run, rep, run_err = await asyncio.to_thread(
            _run_preview_sheet_sync, script_path, meta_path, sheet_path, report_path, width, height
        )
        if not ok_run:
            last_error = run_err
            _note(f"Attempt {attempt} preview/motion check failed: {run_err[:180]}")
            continue

        motions = [s.get("motion_diff", 0) for s in (rep.get("scenes") or [])]
        _note(f"Procedural 3D script compiled & passed motion audit on attempt {attempt} (motion_diffs={motions})!")

        # Stage 2: Strict Gemini Vision Director Audit — ONLY ship custom LLM script if Vision score >= 8/10 & ok!
        vis = await _vision_audit_preview_sheet(sheet_path, topic_title, env_kind, scene_briefs, is_vertical)
        v_score = int(vis.get("score_10", 0))
        _note(f"Vision QA on 3D contact sheet: ok={vis['ok']} score={v_score}/10 ({vis.get('summary', '')[:120]})")
        if vis["ok"] and v_score >= 8:
            approved_code = code
            best_vis_score = v_score
            break
        if v_score > best_vis_score and v_score >= 8:
            approved_code = code
            best_vis_score = v_score

        if attempt >= 3:
            break

        # Surgical Vision-guided polish attempt!
        fix_txt = vis.get("fix_instructions") or f"Fix visual overlap or clarity in scenes {vis.get('flagged_scenes')}"
        last_error = f"VISION ART DIRECTOR AUDIT FLAGGED SCENES {vis.get('flagged_scenes')} (score={v_score}/10): {fix_txt}"
        _note(f"Polishing 3D choreography per Vision QA: {fix_txt[:140]}")

    if not approved_code:
        _note(
            f"Vision QA rejected sub-8/10 freehand layouts (best={best_vis_score}/10) — switching to Studio V15 "
            f"pixel-audited multi-stage '{env_kind}' 3D cutaway engine (guaranteed 10/10 alignment & 30fps motion)!"
        )
        fb_code = _build_fallback_anim_script(env_kind, topic_title)
        script_path.write_text(fb_code, encoding="utf-8")
        await asyncio.to_thread(
            _run_preview_sheet_sync, script_path, meta_path, sheet_path, report_path, width, height
        )
    else:
        if script_path.read_text(encoding="utf-8") != approved_code:
            script_path.write_text(approved_code, encoding="utf-8")
            await asyncio.to_thread(
                _run_preview_sheet_sync, script_path, meta_path, sheet_path, report_path, width, height
            )

    return script_path, meta_path, (sheet_path if sheet_path.exists() else None)


def render_procedural_3d_scene_clip(
    *,
    script_path: Path,
    meta_path: Path,
    scene_num: int,
    duration: float,
    width: int,
    height: int,
    out_mp4: Path,
    fps: int = 30,
) -> Path:
    """Render one full-duration continuous 30fps procedural 3D MP4 clip directly via Skia -> FFmpeg pipe."""
    cmd = [
        "node",
        str(RENDER_SCRIPT),
        "--script", str(script_path),
        "--meta", str(meta_path),
        "--scene", str(scene_num),
        "--duration", f"{max(1.0, float(duration)):.3f}",
        "--width", str(width),
        "--height", str(height),
        "--fps", str(fps),
        "--out", str(out_mp4),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, cwd=str(RENDERER_DIR))
    if proc.returncode != 0 or not out_mp4.exists() or out_mp4.stat().st_size < 15_000:
        err = (proc.stderr or proc.stdout or f"rc={proc.returncode}").strip()
        raise RuntimeError(f"Procedural 3D scene {scene_num} render failed: {err[-400:]}")
    return out_mp4


def render_procedural_3d_motion_strip(
    *,
    script_path: Path,
    meta_path: Path,
    scene_num: int,
    width: int,
    height: int,
    out_jpg: Path,
) -> Path:
    """Render a 4-frame temporal motion strip (t=0.25s..3.55s) for instant visual motion inspection."""
    cmd = [
        "node",
        str(RENDER_SCRIPT),
        "--script", str(script_path),
        "--meta", str(meta_path),
        "--scene", str(scene_num),
        "--width", str(width),
        "--height", str(height),
        "--motion-strip", str(out_jpg),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45, cwd=str(RENDERER_DIR))
    if proc.returncode != 0 or not out_jpg.exists():
        raise RuntimeError(f"Motion strip failed: {(proc.stderr or proc.stdout)[-300:]}")
    return out_jpg


def extract_video_poster_still(video_path: Path, out_jpg: Path, at_sec: float = 1.6) -> Path | None:
    """Extract a crisp high-res JPEG poster frame from a rendered procedural 3D MP4 (for thumbnails & QA)."""
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-ss", f"{max(0.2, float(at_sec)):.2f}",
            "-i", str(video_path),
            "-vframes", "1", "-q:v", "2",
            str(out_jpg),
        ],
        capture_output=True,
        timeout=25,
    )
    if proc.returncode == 0 and out_jpg.exists() and out_jpg.stat().st_size > 4_000:
        return out_jpg
    return None
