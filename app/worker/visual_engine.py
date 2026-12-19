from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from pathlib import Path
from typing import Any
from urllib.parse import quote

import cv2
import httpx
import numpy as np

from app.genres import get_genre

logger = logging.getLogger("tamil_studio.visual")

UA_HEADER = {
    "User-Agent": "QuantumFactsStudio/7.0 (https://quantumfacts.ddnsfree.com; admin@quantumfacts.ddnsfree.com) httpx"
}

# Native-aspect-ratio low-neuron FLUX.2-klein-4b FIRST (~105-150 neurons = ~65-85 FREE 16:9 / 9:16 frames/day!)
CLOUDFLARE_REALISTIC_MODELS = [
    "@cf/black-forest-labs/flux-2-klein-4b",
    "@cf/black-forest-labs/flux-1-schnell",
    "@cf/black-forest-labs/flux-2-klein-9b",
    "@cf/leonardo/phoenix-1.0",
]
CLOUDFLARE_COMIC_MODELS = CLOUDFLARE_REALISTIC_MODELS

REALISTIC_CINEMA_STYLE_PREFIX = (
    "ULTRA HIGH RESOLUTION, 4K realistic live-action Tamil cinema film still shot on ARRI Alexa 35mm cinema lens, "
    "natural cinematic lighting, authentic realistic human skin texture and vivid expressive faces, "
    "shallow depth-of-field film bokeh, balanced medium-wide framing with generous headroom above heads, "
    "strictly NO cartoon, NO anime, NO comic illustration, NO drawing, NO text, NO words, NO letters, NO numbers, "
    "NO watermarks, blank unmarked paper and screens"
)
STYLIZED_3D_CINEMA_PREFIX = (
    "ULTRA HIGH RESOLUTION 4K stylized 3D animated cinema still in modern Pixar/feature-film quality, "
    "expressive South Indian characters with warm studio rim lighting, rich textures, clean depth-of-field, "
    "balanced framing with generous headroom above heads, strictly NO text, NO words, NO letters, NO watermarks"
)
CUTAWAY_3D_EXPLAINER_PREFIX = (
    "ULTRA HIGH RESOLUTION 4K clean 3D CGI Blender engineering and science cutaway animation still, "
    "crisp daylight or bright modern studio lighting matched strictly to the exact topic environment, vibrant industrial colors "
    "(cobalt blue machinery, bright yellow accents, brushed steel pipes, half-sliced transparent 3D shell revealing precise internal mechanisms), "
    "clean cutaway explainer composition with generous breathing room in top-left corner, "
    "strictly NO random dirt/mud slabs unless underground drilling, NO deformed people, NO text, NO words, NO letters, NO numbers, NO labels, NO arrows, NO watermarks"
)
MEDICAL_3D_ANATOMY_PREFIX = (
    "ULTRA HIGH RESOLUTION 4K Cinema 4D and Blender Cycles photorealistic 3D medical anatomy cutaway illustration in Nucleus Medical Media documentary quality, "
    "anatomically accurate sculpted translucent 3D human organ cross-section with rich realistic subsurface scattering, glossy myocardial/organic tissue lighting, "
    "vivid oxygenated crimson arteries and deoxygenated sapphire-blue veins, deep clean dark navy-blue clinical studio backdrop with subtle volumetric rim light, "
    "centered single hero organ composition with clean empty dark navy studio background around all 4 corners (zero stray decorative sub-organs or floating inset bubbles in corners), "
    "strictly NO cartoon, NO flat 2D vector, NO plain circles or abstract geometric cylinders, NO industrial gears or metal pipes, NO blood gore, "
    "NO human face or talking head, NO text, NO words, NO letters, NO numbers, NO arrows, NO labels, NO watermarks"
)
POV_COMIC_STYLE_PREFIX = REALISTIC_CINEMA_STYLE_PREFIX

AI_HORDE_MODELS = [
    "ICBINP - I Can't Believe It's Not Photography",
    "AbsoluteReality",
    "Deliberate",
    "Dreamshaper",
]

BAD_STOCK_TITLE_WORDS = (
    "chart", "graph", "diagram", "infographic", "filibuster", "statistics", "table",
    "screenshot", "logo", "icon", "meme", "poster", "flyer", "brochure", "text",
    "census", "election", "vote", "flag", "map", "document", "scan", "pdf",
    "receipt", "invoice", "bill", "newspaper", "cartoon", "clipart", "vector",
    "newsreel", "1920", "1930", "1940", "1950", "1960", "silent film",
    "warning", "graphic", "discretion", "lecture", "speech", "interview", "tutorial",
    "presentation", "slide", "sign language", "pronunciation", "wiki", "demo", "test",
    "screen", "recording", "software", "game", "animation", "blender", "credits",
    "trailer", "hearing", "senate", "parliament", "conference", "press", "trove",
    "painting", "framed", "museum", "toy", "figurine", "doll", "plush", "moon", "eclipse",
)

CONCRETE_VIDEO_SCENE_WORDS = (
    "city", "street", "traffic", "skyline", "dubai", "chennai", "mumbai", "india",
    "office", "train", "airport", "building", "sunset", "coffee", "market", "highway",
    "beach", "park", "home", "house", "car", "bridge", "night", "rain", "river",
    "forest", "mountain", "ocean", "earth", "space", "planet", "rocket", "road",
    "village", "town", "apartment", "balcony", "cafe", "desk", "laptop", "metro",
)

SCIENCE_SPACE_WORDS = (
    "space", "planet", "galaxy", "rocket", "nasa", "earth", "ocean", "climate",
    "mars", "moon", "sun", "solar", "star", "satellite", "telescope", "volcano",
    "asteroid", "science", "orbit", "universe", "hurricane", "glacier",
)


class QuotaTracker:
    """Tracks exhausted free quotas, real animated clips produced, and already-used URLs within a single job."""

    def __init__(self) -> None:
        self.cf_exhausted = False
        self.horde_unavailable = False
        self.zerogpu_exhausted = False
        self.modal_unavailable = False
        self.nvidia_exhausted = False
        self.modelscope_exhausted = False
        self.siliconflow_exhausted = False
        self.used_urls: set[str] = set()
        self.animated_clips_count: int = 0
        self.lipsync_clips_count: int = 0
        self.animation_notes: list[str] = []


# Serialize ALL Hugging Face ZeroGPU & Modal calls cleanly (1 warm container = zero double cold-starts!)
_HF_ZEROGPU_LOCK: asyncio.Lock | None = None
_MODAL_VIDEO_LOCK: asyncio.Lock | None = None


def _get_zerogpu_lock() -> asyncio.Lock:
    global _HF_ZEROGPU_LOCK
    if _HF_ZEROGPU_LOCK is None:
        _HF_ZEROGPU_LOCK = asyncio.Lock()
    return _HF_ZEROGPU_LOCK


def _get_modal_lock() -> asyncio.Lock:
    global _MODAL_VIDEO_LOCK
    if _MODAL_VIDEO_LOCK is None:
        _MODAL_VIDEO_LOCK = asyncio.Lock()
    return _MODAL_VIDEO_LOCK


def _make_gradio_client(space_id: str, hf_token: str | None):
    from gradio_client import Client

    try:
        return Client(space_id, token=hf_token, verbose=False)
    except TypeError:
        return Client(space_id, hf_token=hf_token, verbose=False)


def _clean_search_terms(query: str, max_words: int = 4) -> str:
    words = [w for w in re.sub(r"[^a-zA-Z0-9\s]", " ", query or "").split() if len(w) > 2]
    return " ".join(words[:max_words]).strip() or "modern city street office"


def _is_clean_photo_title(title: str) -> bool:
    low = (title or "").lower()
    return not any(b in low for b in BAD_STOCK_TITLE_WORDS)


async def download_file(url: str, out_path: Path, max_mb: int = 40) -> Path:
    async with httpx.AsyncClient(timeout=40.0, follow_redirects=True, headers=UA_HEADER) as client:
        async with client.stream("GET", url) as resp:
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code} for {url}")
            clen = int(resp.headers.get("content-length") or 0)
            if clen > max_mb * 1024 * 1024:
                raise RuntimeError(f"File too large ({clen / (1024 * 1024):.1f} MB)")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            total = 0
            with open(out_path, "wb") as f:
                async for chunk in resp.aiter_bytes(131072):
                    total += len(chunk)
                    if total > max_mb * 1024 * 1024:
                        raise RuntimeError("Exceeded max download size")
                    f.write(chunk)
            if total < 4000:
                out_path.unlink(missing_ok=True)
                raise RuntimeError("Downloaded file too small")
    return out_path


# ---------------------------------------------------------------------------
# 1. REALISTIC PHOTO POLISH & QUALITY GATES (ZERO CARTOON FILTER!)
# ---------------------------------------------------------------------------

def polish_realistic_photo(image_path: Path, out_path: Path | None = None) -> Path:
    """Gentle cinema color/contrast polish preserving crisp high-resolution realistic photography."""
    target = out_path or image_path
    try:
        img = cv2.imread(str(image_path))
        if img is None:
            return image_path
        # Mild CLAHE on luminance for crisp cinematic dynamic range (zero cartoon/bilateral blur!)
        lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=1.35, tileGridSize=(8, 8))
        l_enh = clahe.apply(l_ch)
        enhanced = cv2.cvtColor(cv2.merge((l_enh, a_ch, b_ch)), cv2.COLOR_LAB2BGR)
        blended = cv2.addWeighted(enhanced, 0.45, img, 0.55, 0)
        cv2.imwrite(str(target), blended, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
        return target
    except Exception as exc:
        logger.debug("Photo polish skipped (%s)", exc)
        return image_path


def apply_2d_comic_filter(image_path: Path, out_path: Path | None = None) -> Path:
    """Legacy alias kept for compatibility — now performs clean realistic cinema polish only."""
    return polish_realistic_photo(image_path, out_path)


def validate_realistic_image_local(img_path: Path, min_dim: int = 500, *, allow_dark_studio: bool = False) -> tuple[bool, str]:
    """Deterministic pixel-level quality gate: rejects low-res, blurry, white screenshots/documents, and black text slates."""
    if not img_path or not img_path.exists():
        return False, "file missing"
    img = cv2.imread(str(img_path))
    if img is None:
        return False, "corrupt/unreadable image"
    h, w = img.shape[:2]
    if min(w, h) < min_dim:
        return False, f"resolution too small ({w}x{h} < {min_dim})"
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    std_val = float(np.std(gray))
    if std_val < 14.0:
        return False, f"nearly blank/flat image (std={std_val:.1f})"
    # Reject white-background web screenshots, receipts, newspaper scans & document pages!
    white_ratio = float(np.mean(gray > 236))
    if white_ratio > 0.42:
        return False, f"white document/screenshot detected (white={white_ratio:.2f})"
    # Reject black warning/title/credits slates (allow dark clinical studio backdrops for 3D anatomy renders!)
    black_ratio = float(np.mean(gray < 18))
    max_black = 0.78 if allow_dark_studio else 0.50
    if black_ratio > max_black:
        return False, f"black text-slate/dark screen detected (black={black_ratio:.2f})"
    lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    if lap_var < 20.0:
        return False, f"excessively blurry image (lap_var={lap_var:.1f})"
    return True, f"ok ({w}x{h}, std={std_val:.1f}, sharp={lap_var:.1f})"


validate_comic_image_local = validate_realistic_image_local


def validate_real_video_local(video_path: Path, min_width: int = 640, min_dur: float = 1.6) -> tuple[bool, str]:
    """Verify downloaded stock/AI video clip has a readable HD video stream and decent duration."""
    if not video_path or not video_path.exists():
        return False, "video missing"
    try:
        proc = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=width,height:format=duration",
                "-of", "json",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if proc.returncode != 0:
            return False, "ffprobe failed"
        meta = json.loads(proc.stdout)
        streams = meta.get("streams") or []
        if not streams:
            return False, "no video stream"
        w = int(streams[0].get("width") or 0)
        h = int(streams[0].get("height") or 0)
        dur = float((meta.get("format") or {}).get("duration") or 0.0)
        if max(w, h) < min_width or min(w, h) < 360:
            return False, f"low-res video ({w}x{h})"
        if dur < min_dur:
            return False, f"clip too short ({dur:.2f}s)"
        return True, f"ok ({w}x{h}, {dur:.2f}s)"
    except Exception as exc:
        return False, str(exc)


def extract_video_poster_still(video_path: Path, out_jpg: Path) -> Path | None:
    """Extract one sharp frame from a video clip for blurred motion-graphic backgrounds or QA."""
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-ss", "0.45", "-i", str(video_path),
                "-vframes", "1", "-q:v", "2", str(out_jpg),
            ],
            capture_output=True,
            timeout=20,
            check=True,
        )
        if out_jpg.exists() and out_jpg.stat().st_size > 4000:
            return out_jpg
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# 2. FREE REAL HD MOVING VIDEO FETCHERS (Pexels -> Pixabay -> NASA -> Wikimedia)
# ---------------------------------------------------------------------------

async def fetch_pexels_video(query: str, out_mp4: Path, tracker: QuotaTracker, orientation: str = "landscape") -> Path | None:
    api_key = os.getenv("PEXELS_API_KEY", "").strip()
    if not api_key:
        return None
    q = _clean_search_terms(query, 3)
    url = f"https://api.pexels.com/videos/search?query={quote(q)}&per_page=8&orientation={orientation}"
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(url, headers={"Authorization": api_key})
            if resp.status_code != 200:
                return None
            for v in resp.json().get("videos", []):
                files = sorted(
                    v.get("video_files", []),
                    key=lambda f: abs((f.get("width") or 0) - (1920 if orientation == "landscape" else 1080)),
                )
                for vf in files:
                    link = vf.get("link")
                    if link and link not in tracker.used_urls and vf.get("file_type") == "video/mp4":
                        try:
                            await download_file(link, out_mp4, max_mb=35)
                            ok, _ = validate_real_video_local(out_mp4, min_width=720)
                            if ok:
                                tracker.used_urls.add(link)
                                logger.info("Acquired REAL HD video from Pexels for '%s'", q)
                                return out_mp4
                            out_mp4.unlink(missing_ok=True)
                        except Exception:
                            out_mp4.unlink(missing_ok=True)
    except Exception as exc:
        logger.debug("Pexels video lookup skipped: %s", exc)
    return None


async def fetch_pixabay_video(query: str, out_mp4: Path, tracker: QuotaTracker) -> Path | None:
    api_key = os.getenv("PIXABAY_API_KEY", "").strip()
    if not api_key:
        return None
    q = _clean_search_terms(query, 3)
    url = f"https://pixabay.com/api/videos/?key={api_key}&q={quote(q)}&per_page=8"
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                return None
            for hit in resp.json().get("hits", []):
                vids = hit.get("videos", {})
                pick = vids.get("large") or vids.get("medium") or vids.get("small")
                link = pick.get("url") if pick else None
                if link and link not in tracker.used_urls:
                    try:
                        await download_file(link, out_mp4, max_mb=35)
                        ok, _ = validate_real_video_local(out_mp4, min_width=720)
                        if ok:
                            tracker.used_urls.add(link)
                            logger.info("Acquired REAL HD video from Pixabay for '%s'", q)
                            return out_mp4
                        out_mp4.unlink(missing_ok=True)
                    except Exception:
                        out_mp4.unlink(missing_ok=True)
    except Exception as exc:
        logger.debug("Pixabay video lookup skipped: %s", exc)
    return None


async def fetch_nasa_video(query: str, out_mp4: Path, tracker: QuotaTracker) -> Path | None:
    """Free zero-key 1080p Science/Earth/Space videos from NASA (only for science/nature queries)."""
    low = (query or "").lower()
    if not any(w in low for w in SCIENCE_SPACE_WORDS):
        return None
    q = _clean_search_terms(query, 3)
    try:
        async with httpx.AsyncClient(timeout=20.0, headers=UA_HEADER) as client:
            resp = await client.get("https://images-api.nasa.gov/search", params={"q": q, "media_type": "video", "page_size": 8})
            if resp.status_code != 200:
                return None
            for item in resp.json().get("collection", {}).get("items", []):
                href = item.get("href")
                if not href or href in tracker.used_urls:
                    continue
                assets = (await client.get(href)).json()
                mp4_urls = [u for u in assets if isinstance(u, str) and u.endswith(".mp4") and ("medium" in u or "orig" in u or "small" in u)]
                mp4_urls.sort(key=lambda u: 0 if "medium" in u else (1 if "orig" in u else 2))
                for u in mp4_urls[:2]:
                    if u in tracker.used_urls:
                        continue
                    try:
                        await download_file(u, out_mp4, max_mb=40)
                        ok, _ = validate_real_video_local(out_mp4, min_width=720)
                        if ok:
                            tracker.used_urls.add(href)
                            tracker.used_urls.add(u)
                            logger.info("Acquired REAL HD video from NASA Library for '%s'", q)
                            return out_mp4
                        out_mp4.unlink(missing_ok=True)
                    except Exception:
                        out_mp4.unlink(missing_ok=True)
    except Exception as exc:
        logger.debug("NASA video lookup skipped: %s", exc)
    return None


async def fetch_wikimedia_video(query: str, out_mp4: Path, tracker: QuotaTracker) -> Path | None:
    """Free zero-key REAL HD moving video search on Wikimedia Commons with strict visual frame & title filtering."""
    low_q = (query or "").lower()
    if not any(w in low_q for w in CONCRETE_VIDEO_SCENE_WORDS):
        return None
    queries = [_clean_search_terms(query, 3), _clean_search_terms(query, 2)]
    queries = list(dict.fromkeys(q for q in queries if q and len(q) >= 4))

    async with httpx.AsyncClient(timeout=20.0, headers=UA_HEADER) as client:
        for q in queries:
            try:
                resp = await client.get(
                    "https://commons.wikimedia.org/w/api.php",
                    params={
                        "action": "query",
                        "generator": "search",
                        "gsrnamespace": 6,
                        "gsrsearch": f"filetype:video {q}",
                        "gsrlimit": 10,
                        "prop": "imageinfo",
                        "iiprop": "url|mime|size",
                        "format": "json",
                    },
                )
                if resp.status_code != 200:
                    continue
                pages = resp.json().get("query", {}).get("pages", {})
                candidates = []
                for p in pages.values():
                    title = str(p.get("title", ""))
                    if not _is_clean_photo_title(title):
                        continue
                    info = (p.get("imageinfo") or [{}])[0]
                    mime = str(info.get("mime", ""))
                    url = str(info.get("url", ""))
                    size = int(info.get("size") or 0)
                    if not url or url in tracker.used_urls:
                        continue
                    if mime in ("video/webm", "video/mp4") and 400_000 <= size <= 38_000_000:
                        candidates.append((size, url, mime))
                candidates.sort(key=lambda x: abs(x[0] - 8_000_000))
                for _, url, mime in candidates[:2]:
                    ext = ".webm" if "webm" in mime else ".mp4"
                    raw_path = out_mp4.with_suffix(ext)
                    probe_jpg = out_mp4.with_suffix(".probe.jpg")
                    try:
                        await download_file(url, raw_path, max_mb=40)
                        if ext != ".mp4":
                            subprocess.run(
                                [
                                    "ffmpeg", "-y", "-loglevel", "error", "-i", str(raw_path),
                                    "-t", "12", "-an",
                                    "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
                                    str(out_mp4),
                                ],
                                check=True,
                                capture_output=True,
                                timeout=75,
                            )
                            raw_path.unlink(missing_ok=True)
                        elif raw_path != out_mp4:
                            raw_path.replace(out_mp4)
                        ok, reason = validate_real_video_local(out_mp4, min_width=720)
                        if ok:
                            # Visually inspect poster frame immediately to reject black WARNING slates / white slides!
                            poster = extract_video_poster_still(out_mp4, probe_jpg)
                            ok_vis, vis_reason = validate_realistic_image_local(poster, min_dim=480) if poster else (False, "no poster")
                            probe_jpg.unlink(missing_ok=True)
                            if ok_vis:
                                tracker.used_urls.add(url)
                                logger.info("Acquired REAL HD video from Wikimedia Commons (%s) for '%s'", reason, q)
                                return out_mp4
                            logger.debug("Rejected Wikimedia video frame (%s) for '%s'", vis_reason, q)
                        out_mp4.unlink(missing_ok=True)
                    except Exception as exc:
                        raw_path.unlink(missing_ok=True)
                        probe_jpg.unlink(missing_ok=True)
                        out_mp4.unlink(missing_ok=True)
                        logger.debug("Wikimedia video candidate skipped: %s", exc)
            except Exception as exc:
                logger.debug("Wikimedia video search skipped: %s", exc)
    return None


async def acquire_real_hd_video_clip(
    query: str,
    out_mp4: Path,
    tracker: QuotaTracker,
    *,
    orientation: str = "landscape",
) -> Path | None:
    """Try free real moving HD stock videos (Pexels -> Pixabay -> NASA -> Wikimedia Commons)."""
    for fn in (
        lambda: fetch_pexels_video(query, out_mp4, tracker, orientation=orientation),
        lambda: fetch_pixabay_video(query, out_mp4, tracker),
        lambda: fetch_nasa_video(query, out_mp4, tracker),
        lambda: fetch_wikimedia_video(query, out_mp4, tracker),
    ):
        res = await fn()
        if res and res.exists():
            return res
    return None


# ---------------------------------------------------------------------------
# 3. HIGH-RES PHOTOREALISTIC CINEMA GENERATORS (Cloudflare FLUX.2 -> HF -> AI Horde -> HD Photos)
# ---------------------------------------------------------------------------

def build_realistic_prompt(
    scene_prompt: str,
    character_bible: str = "",
    orientation: str = "landscape",
    *,
    visual_style: str = "realistic_cinema",
    content_mode: str = "pov_life_finance",
) -> str:
    genre = get_genre(content_mode)
    world_cue = str(genre.get("visual_world_cue") or "").strip()
    is_3d = (visual_style or "").strip() == "stylized_3d_cinema"
    is_cutaway_3d = genre.get("pipeline_kind") == "how_it_works_3d"
    is_talking = genre.get("pipeline_kind") in ("comedy_skit", "story_drama")
    if content_mode == "human_body_science_3d":
        base_prefix = MEDICAL_3D_ANATOMY_PREFIX
    elif is_cutaway_3d:
        base_prefix = CUTAWAY_3D_EXPLAINER_PREFIX
    elif is_3d:
        base_prefix = STYLIZED_3D_CINEMA_PREFIX
    else:
        base_prefix = REALISTIC_CINEMA_STYLE_PREFIX
    framing = (
        "cinematic 16:9 widescreen 4K shot with clean headroom"
        if orientation == "landscape"
        else "vertical 9:16 4K composition with open top-left breathing space above main cutaway subject"
    )
    if is_talking and (visual_style in ("animated_100", "realistic_lipsync") or genre.get("pipeline_kind") == "comedy_skit"):
        framing += (
            ", single foreground speaking actor chest-up medium 3/4 35mm cinema framing, "
            "clear expressive face looking toward camera, natural relaxed shoulders and hands (no awkward raised hands), "
            "soft shallow-depth bokeh background with NO competing second foreground face"
        )
    world_part = f"World & Materials: {world_cue[:210]}. " if world_cue else ""
    char_part = f"Cast: {character_bible.strip()[:260]}. " if (character_bible.strip() and not is_cutaway_3d) else ""
    scene_part = scene_prompt.strip()[:380]
    return f"{base_prefix}, {framing}. {world_part}{char_part}Scene: {scene_part}"


build_comic_prompt = build_realistic_prompt


async def generate_realistic_cloudflare(
    prompt: str,
    out_path: Path,
    tracker: QuotaTracker,
    *,
    width: int = 1344,
    height: int = 768,
) -> Path:
    if tracker.cf_exhausted:
        raise RuntimeError("Cloudflare daily 10K neurons exhausted")
    account_id = os.getenv("CF_ACCOUNT_ID", "").strip()
    api_token = os.getenv("CF_API_TOKEN", "").strip()
    if not account_id or not api_token:
        raise RuntimeError("CF credentials not set")

    last_err: Exception | None = None
    async with httpx.AsyncClient(timeout=65.0) as client:
        for mdl in CLOUDFLARE_REALISTIC_MODELS:
            url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{mdl}"
            if "flux-2" in mdl:
                resp = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {api_token}"},
                    data={"prompt": prompt, "width": str(width), "height": str(height)},
                )
            else:
                payload: dict[str, Any] = {"prompt": prompt}
                if "flux-1-schnell" in mdl:
                    payload["steps"] = 6
                elif "phoenix" in mdl:
                    payload["width"] = width
                    payload["height"] = height
                    payload["num_steps"] = 20
                resp = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"},
                    json=payload,
                )

            if resp.status_code == 429:
                tracker.cf_exhausted = True
                raise RuntimeError("Cloudflare daily free 10,000 neurons exhausted (resets 00:00 UTC)")
            if resp.status_code != 200:
                last_err = RuntimeError(f"CF {mdl} HTTP {resp.status_code}: {resp.text[:160]}")
                continue
            ctype = resp.headers.get("content-type", "")
            if "application/json" in ctype:
                b64_img = resp.json().get("result", {}).get("image", "")
                if not b64_img:
                    continue
                out_path.write_bytes(base64.b64decode(b64_img))
            else:
                out_path.write_bytes(resp.content)
            logger.info("Generated 4K realistic cinema frame via Cloudflare %s (%dx%d)", mdl, width, height)
            return out_path
    raise RuntimeError(f"Cloudflare failed: {last_err}")


generate_comic_cloudflare = generate_realistic_cloudflare


async def generate_realistic_ai_horde(
    prompt: str,
    out_path: Path,
    tracker: QuotaTracker,
    *,
    orientation: str = "landscape",
    max_wait_sec: int = 55,
) -> Path | None:
    if tracker.horde_unavailable:
        return None
    horde_key = os.getenv("AI_HORDE_API_KEY", "").strip() or "0000000000"
    headers = {
        "apikey": horde_key,
        "Client-Agent": "QuantumFactsStudio:7.0:admin@quantumfacts.ddnsfree.com",
        "Content-Type": "application/json",
    }
    w, h = (768, 448) if orientation == "landscape" else (448, 768)
    payload = {
        "prompt": f"{prompt} ### cartoon, comic, anime, illustration, blurry, text, watermark, deformed face, extra fingers",
        "params": {
            "width": w,
            "height": h,
            "steps": 22,
            "cfg_scale": 7.0,
            "sampler_name": "k_euler_a",
            "n": 1,
        },
        "models": AI_HORDE_MODELS,
        "nsfw": False,
        "censor_nsfw": True,
        "r2": True,
    }
    try:
        async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
            resp = await client.post("https://aihorde.net/api/v2/generate/async", json=payload)
            if resp.status_code not in (200, 202):
                if resp.status_code in (401, 403, 429):
                    tracker.horde_unavailable = True
                return None
            req_id = resp.json().get("id", "")
            if not req_id:
                return None
            elapsed = 0
            while elapsed < max_wait_sec:
                await asyncio.sleep(4)
                elapsed += 4
                chk = await client.get(f"https://aihorde.net/api/v2/generate/check/{req_id}")
                if chk.status_code != 200:
                    continue
                cdata = chk.json()
                if cdata.get("faulted"):
                    return None
                if cdata.get("done"):
                    st = await client.get(f"https://aihorde.net/api/v2/generate/status/{req_id}")
                    if st.status_code == 200:
                        gens = st.json().get("generations") or []
                        if gens and gens[0].get("img"):
                            img_ref = gens[0]["img"]
                            if img_ref.startswith("http"):
                                await download_file(img_ref, out_path, max_mb=15)
                            else:
                                out_path.write_bytes(base64.b64decode(img_ref))
                            logger.info("Generated photorealistic frame via AI Horde free GPU!")
                            return out_path
                    return None
                if elapsed >= 4 and int(cdata.get("wait_time") or 0) > 45:
                    await client.delete(f"https://aihorde.net/api/v2/generate/status/{req_id}")
                    tracker.horde_unavailable = True
                    return None
    except Exception as exc:
        logger.debug("AI Horde skipped: %s", exc)
    return None


def _sync_generate_realistic_hf_flux(prompt: str, out_path: Path, width: int, height: int) -> Path:
    hf_token = os.getenv("HF_TOKEN", "").strip() or None
    cl = _make_gradio_client("black-forest-labs/FLUX.1-schnell", hf_token)
    res = cl.predict(
        prompt=prompt,
        seed=42,
        randomize_seed=True,
        width=width,
        height=height,
        num_inference_steps=4,
        api_name="/infer",
    )
    img_path = res[0] if isinstance(res, (list, tuple)) else res
    if isinstance(img_path, dict):
        img_path = img_path.get("path") or img_path.get("url")
    if not img_path or not os.path.exists(str(img_path)):
        raise RuntimeError("HF FLUX returned no file")
    shutil.copy2(str(img_path), out_path)
    return out_path


async def generate_realistic_pollinations(prompt: str, out_path: Path, width: int, height: int) -> Path | None:
    api_key = os.getenv("POLLINATIONS_API_KEY", "").strip()
    if not api_key:
        return None
    url = f"https://gen.pollinations.ai/image/{quote(prompt[:420])}?model=flux&width={width}&height={height}&nologo=true"
    try:
        async with httpx.AsyncClient(timeout=45.0, headers={"Authorization": f"Bearer {api_key}", **UA_HEADER}) as client:
            resp = await client.get(url)
            if resp.status_code == 200 and len(resp.content) > 8000 and "image" in resp.headers.get("content-type", ""):
                out_path.write_bytes(resp.content)
                return out_path
    except Exception as exc:
        logger.debug("Pollinations skipped: %s", exc)
    return None


# ---------------------------------------------------------------------------
# 4. ZERO-KEY HIGH-RESOLUTION REAL PHOTOGRAPHY FALLBACK (NO CARTOON FILTER!)
# ---------------------------------------------------------------------------

async def fetch_openverse_image(query: str, out_path: Path, tracker: QuotaTracker, orientation: str = "landscape") -> Path | None:
    """
    Fetch curated high-resolution DSLR realistic photography via Openverse:
      1. Curated professional sources FIRST ('stocksnap', 'wikimedia') — ZERO random Flickr toys or web screenshots!
      2. Strictly enforces white-page / black-slate rejection and high resolution (>= 900px).
    """
    raw_terms = _clean_search_terms(query, 4).split()
    queries = [" ".join(raw_terms)]
    if len(raw_terms) >= 2:
        queries.append(" ".join(raw_terms[:2]))
    want_aspect = "wide" if orientation == "landscape" else "tall"
    try:
        async with httpx.AsyncClient(timeout=18.0, headers=UA_HEADER) as client:
            for src_filter in ("stocksnap", "wikimedia"):
                for q in dict.fromkeys(queries):
                    for aspect_param in (want_aspect, None):
                        params: dict[str, Any] = {
                            "q": q,
                            "source": src_filter,
                            "category": "photograph",
                            "page_size": 12,
                        }
                        if aspect_param:
                            params["aspect_ratio"] = aspect_param
                        resp = await client.get("https://api.openverse.org/v1/images/", params=params)
                        if resp.status_code != 200:
                            continue
                        items = sorted(
                            resp.json().get("results", []),
                            key=lambda it: int(it.get("width") or 0) * int(it.get("height") or 0),
                            reverse=True,
                        )
                        for item in items:
                            u = item.get("url") or item.get("thumbnail")
                            w = int(item.get("width") or 0)
                            h = int(item.get("height") or 0)
                            if not u or u in tracker.used_urls or max(w, h) < 900 or min(w, h) < 520:
                                continue
                            if not _is_clean_photo_title(str(item.get("title", ""))):
                                continue
                            try:
                                await download_file(u, out_path, max_mb=18)
                                ok, _ = validate_realistic_image_local(out_path, min_dim=500)
                                if ok:
                                    tracker.used_urls.add(u)
                                    logger.info("Acquired curated HD photo (%s %dx%d) for '%s'", src_filter, w, h, q[:36])
                                    return out_path
                                out_path.unlink(missing_ok=True)
                            except Exception:
                                out_path.unlink(missing_ok=True)
    except Exception as exc:
        logger.debug("Openverse lookup skipped: %s", exc)
    return None


async def fetch_wikimedia_image(query: str, out_path: Path, tracker: QuotaTracker) -> Path | None:
    q = _clean_search_terms(query, 4)
    try:
        async with httpx.AsyncClient(timeout=18.0, headers=UA_HEADER) as client:
            resp = await client.get(
                "https://commons.wikimedia.org/w/api.php",
                params={
                    "action": "query",
                    "generator": "search",
                    "gsrnamespace": 6,
                    "gsrsearch": q,
                    "gsrlimit": 12,
                    "prop": "imageinfo",
                    "iiprop": "url|mime|size",
                    "iiurlwidth": 1600,
                    "format": "json",
                },
            )
            if resp.status_code != 200:
                return None
            for p in resp.json().get("query", {}).get("pages", {}).values():
                if not _is_clean_photo_title(str(p.get("title", ""))):
                    continue
                info = (p.get("imageinfo") or [{}])[0]
                mime = info.get("mime", "")
                u = info.get("thumburl") or info.get("url", "")
                if not u or u in tracker.used_urls or mime not in ("image/jpeg", "image/png", "image/webp"):
                    continue
                try:
                    await download_file(u, out_path, max_mb=18)
                    ok, _ = validate_realistic_image_local(out_path, min_dim=500)
                    if ok:
                        tracker.used_urls.add(u)
                        return out_path
                    out_path.unlink(missing_ok=True)
                except Exception:
                    out_path.unlink(missing_ok=True)
    except Exception as exc:
        logger.debug("Wikimedia image lookup skipped: %s", exc)
    return None


async def acquire_realistic_scene_image(
    *,
    scene_prompt: str,
    character_bible: str,
    stock_query: str,
    out_path: Path,
    tracker: QuotaTracker,
    image_provider: str = "cloudflare_flux_realistic",
    fallback_urls: list[str] | None = None,
    orientation: str = "landscape",
    visual_style: str = "realistic_cinema",
    content_mode: str = "pov_life_finance",
) -> Path | None:
    """
    Guarantees a HIGH-RESOLUTION PHOTOREALISTIC (or 3D Cinema) still (native 16:9 or 9:16):
      1. Cloudflare Workers AI FLUX.2-klein-4b (native 1344x768 or 768x1344!)
      2. Hugging Face Free FLUX.1-schnell Space
      3. Optional Pollinations FLUX
      4. Clean High-Res Openverse / Wikimedia Photography
      5. AI Horde Photorealistic SDXL Free GPU
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cinema_prompt = build_realistic_prompt(
        scene_prompt,
        character_bible,
        orientation=orientation,
        visual_style=visual_style,
        content_mode=content_mode,
    )
    w, h = (1344, 768) if orientation == "landscape" else (768, 1344)

    # 1. Cloudflare FLUX.2-klein-4b / FLUX.1-schnell
    if image_provider in ("cloudflare_flux_realistic", "cloudflare_flux_comic", "cloudflare_flux", "cloudflare_lucid") and not tracker.cf_exhausted:
        try:
            res = await generate_realistic_cloudflare(cinema_prompt, out_path, tracker, width=w, height=h)
            ok, reason = validate_realistic_image_local(res, allow_dark_studio=(content_mode == "human_body_science_3d"))
            if ok:
                return res
            logger.warning("Local image QA rejected Cloudflare frame (%s), retrying once...", reason)
            return await generate_realistic_cloudflare(cinema_prompt, out_path, tracker, width=w, height=h)
        except Exception as exc:
            logger.warning("Cloudflare realistic generator skipped: %s", exc)

    # 1B. Free No-Card Serverless Overflow Cascade when Cloudflare daily 10K neurons hit 429:
    #     NVIDIA NIM (free RPM FLUX.1) -> ModelScope (daily free Qwen-Image/FLUX) -> SiliconFlow (FLUX.1-schnell)
    if tracker.cf_exhausted:
        from app.worker.free_cloud_providers import (
            generate_image_modelscope,
            generate_image_nvidia_nim,
            generate_image_siliconflow,
        )

        for cloud_fn in (
            lambda: generate_image_nvidia_nim(cinema_prompt, out_path, tracker, width=w, height=h),
            lambda: generate_image_modelscope(cinema_prompt, out_path, tracker, width=w, height=h),
            lambda: generate_image_siliconflow(cinema_prompt, out_path, tracker, width=w, height=h),
        ):
            c_res = await cloud_fn()
            if c_res and c_res.exists():
                return c_res

    # 2. Hugging Face Free FLUX.1-schnell Space — used when user chose 'hf_flux' OR as automatic overflow
    # whenever Cloudflare's daily 10K free neurons hit 429 (prevents falling back to mismatched StockSnap photos!).
    if (image_provider == "hf_flux" or tracker.cf_exhausted) and not tracker.zerogpu_exhausted and os.getenv("HF_TOKEN", "").strip():
        try:
            async with _get_zerogpu_lock():
                res_hf = await asyncio.to_thread(_sync_generate_realistic_hf_flux, cinema_prompt, out_path, w, h)
                if res_hf and res_hf.exists():
                    logger.info("Generated 4K realistic/3D frame via HF FLUX.1-schnell backup (%dx%d)", w, h)
                    return res_hf
        except Exception as exc:
            if "ZeroGPU" in str(exc) or "quota" in str(exc).lower():
                tracker.zerogpu_exhausted = True
            logger.warning("HF FLUX skipped: %s", exc)

    # 3. Optional Pollinations FLUX
    poll_img = await generate_realistic_pollinations(cinema_prompt, out_path, w, h)
    if poll_img and poll_img.exists():
        return poll_img

    # 4. AI Horde Free GPU backup BEFORE stock photos for character stories & 3D cutaways
    # (NEVER substitute random Western StockSnap photos for 3D mechanical cutaways or Tamil story characters!)
    genre_kind = get_genre(content_mode).get("pipeline_kind", "")
    is_character_story = genre_kind in ("comedy_skit", "story_drama", "how_it_works_3d")
    if is_character_story and not tracker.horde_unavailable:
        horde_img = await generate_realistic_ai_horde(cinema_prompt, out_path, tracker, orientation=orientation)
        if horde_img and horde_img.exists():
            return horde_img

    # 5. Curated High-Resolution DSLR StockSnap / Wikimedia Photography (documentary / non-character backup)
    for fetcher in (
        lambda: fetch_openverse_image(stock_query, out_path, tracker, orientation=orientation),
        lambda: fetch_wikimedia_image(stock_query, out_path, tracker),
    ):
        raw = await fetcher()
        if raw and raw.exists():
            return polish_realistic_photo(raw, out_path)

    # 6. AI Horde Free GPU backup for non-character genres if stock failed too
    if (not is_character_story) and image_provider in ("cloudflare_flux_realistic", "cloudflare_flux_comic", "ai_horde") and not tracker.horde_unavailable:
        horde_img = await generate_realistic_ai_horde(cinema_prompt, out_path, tracker, orientation=orientation)
        if horde_img and horde_img.exists():
            return horde_img

    for url in fallback_urls or []:
        if url in tracker.used_urls:
            continue
        try:
            await download_file(url, out_path, max_mb=15)
            ok, _ = validate_realistic_image_local(out_path, min_dim=480)
            if ok:
                tracker.used_urls.add(url)
                return polish_realistic_photo(out_path, out_path)
        except Exception:
            continue

    return None


acquire_2d_comic_scene_image = acquire_realistic_scene_image


# ---------------------------------------------------------------------------
# 5. FREE AI REALISTIC MOTION ANIMATION (HF Wan 2.1 Fast — supports 16:9 & 9:16!)
# ---------------------------------------------------------------------------

def _extract_video_path(result: Any) -> str | None:
    if isinstance(result, str) and os.path.exists(result):
        return result
    if isinstance(result, dict):
        for k in ("video", "path", "url"):
            v = result.get(k)
            if isinstance(v, str) and (os.path.exists(v) or v.startswith("http")):
                return v
    if isinstance(result, (list, tuple)):
        for item in result:
            found = _extract_video_path(item)
            if found:
                return found
    return None


DEFAULT_WAN_VIDEO_SPACE = "zerogpu-aoti/wan2-2-fp8da-aoti-faster"
FALLBACK_WAN_VIDEO_SPACE = "multimodalart/wan2-1-fast"
DEFAULT_LIPSYNC_SPACE = "fffiloni/EchoMimic"


def _is_zerogpu_quota_error(msg: str) -> bool:
    low = (msg or "").lower()
    return (
        "exceeded your free zerogpu quota" in low
        or "zerogpu quota" in low
        or ("zerogpu" in low and "quota" in low)
        or "subscribe to hugging face pro" in low
    )


def _sync_call_hf_realistic_i2v(
    space_id: str,
    image_path: Path,
    prompt: str,
    out_mp4: Path,
    orientation: str = "landscape",
    talking_scene: bool = False,
) -> Path:
    from gradio_client import handle_file

    hf_token = os.getenv("HF_TOKEN", "").strip() or None
    cl = _make_gradio_client(space_id, hf_token)
    if talking_scene:
        motion_prompt = (
            "Live-action 35mm Tamil cinema motion: the person speaks expressively with natural mouth movement, "
            "blinking eyes, subtle eyebrow raises, natural head nods and hand gestures, warm authentic film lighting: "
            f"{prompt[:220]}"
        )
    else:
        motion_prompt = (
            "Realistic 35mm live-action cinematic motion: natural human movement, eye blinks, expressive facial motion, "
            "living background atmosphere and smooth gentle cinema dolly camera glide: "
            f"{prompt[:220]}"
        )

    low_sp = (space_id or "").lower()
    if "wan2-2" in low_sp or "wan2.2" in low_sp:
        # Verified live signature for zerogpu-aoti/wan2-2-fp8da-aoti-faster (Wan 2.2 14B FP8 Faster!)
        res = cl.predict(
            input_image=handle_file(str(image_path)),
            prompt=motion_prompt,
            steps=6,
            negative_prompt="static, still picture, frozen face, cartoon, anime, jitter, flicker, distorted face, text, watermark, blurry",
            duration_seconds=3.5,
            guidance_scale=1.0,
            guidance_scale_2=1.0,
            seed=42,
            randomize_seed=True,
            api_name="/generate_video",
        )
    else:
        # Verified signature for multimodalart/wan2-1-fast
        vw, vh = (832, 480) if orientation == "landscape" else (480, 832)
        res = cl.predict(
            input_image=handle_file(str(image_path)),
            prompt=motion_prompt,
            height=vh,
            width=vw,
            negative_prompt="static, still picture, cartoon, anime, comic, jitter, shaky camera, flicker, distorted face, text, watermark, blurry",
            duration_seconds=3.0,
            guidance_scale=1.0,
            steps=4,
            seed=42,
            randomize_seed=True,
            api_name="/generate_video",
        )
    found = _extract_video_path(res)
    if not found or not os.path.exists(found):
        raise RuntimeError(f"HF Realistic I2V '{space_id}' returned no video")
    shutil.copy2(found, out_mp4)
    return out_mp4


def maybe_animate_realistic_clip(
    *,
    image_path: Path | None,
    prompt: str,
    out_mp4: Path,
    space_id: str,
    tracker: QuotaTracker,
    timeout_sec: int = 140,
    orientation: str = "landscape",
    talking_scene: bool = False,
) -> Path | None:
    if tracker.zerogpu_exhausted or not image_path or not image_path.exists():
        return None
    if not os.getenv("HF_TOKEN", "").strip():
        return None

    primary_space = (space_id or DEFAULT_WAN_VIDEO_SPACE).strip()
    spaces_to_try = list(dict.fromkeys([primary_space, DEFAULT_WAN_VIDEO_SPACE, FALLBACK_WAN_VIDEO_SPACE]))

    for target_space in spaces_to_try:
        if tracker.zerogpu_exhausted:
            break
        logger.info("Animating live-action AI video clip via %s (timeout=%ss)...", target_space, timeout_sec)
        with ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(
                _sync_call_hf_realistic_i2v,
                target_space,
                image_path,
                prompt,
                out_mp4,
                orientation,
                talking_scene,
            )
            try:
                res = fut.result(timeout=timeout_sec)
                ok, reason = validate_real_video_local(res, min_width=400, min_dur=1.5)
                if ok:
                    tracker.animated_clips_count += 1
                    msg = f"Animated real AI video clip #{tracker.animated_clips_count} ({reason}) via {target_space}!"
                    logger.info(msg)
                    tracker.animation_notes.append(msg)
                    return res
                res.unlink(missing_ok=True)
                logger.warning("AI video clip from %s failed validation (%s)", target_space, reason)
            except FuturesTimeout:
                msg = f"AI video space {target_space} timed out after {timeout_sec}s"
                logger.warning("%s — trying fallback.", msg)
                tracker.animation_notes.append(msg)
            except Exception as exc:
                err_s = str(exc)
                if _is_zerogpu_quota_error(err_s):
                    tracker.zerogpu_exhausted = True
                    msg = f"HF ZeroGPU daily free quota reached on {target_space} ({err_s[:120]})"
                    logger.warning(msg)
                    tracker.animation_notes.append(msg)
                    return None
                logger.warning("AI video space %s failed (%s) — trying next space.", target_space, err_s[:160])
    return None


maybe_animate_comic_panel = maybe_animate_realistic_clip


def _prepare_echomimic_wav(audio_path: Path, out_wav: Path, max_sec: float = 4.6) -> Path:
    """Trim scene audio to a crisp 4.6s 16kHz mono WAV (110 frames @ 24fps >= EchoMimic's 100-frame min!)."""
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(audio_path),
            "-t", f"{max_sec:.2f}",
            "-ar", "16000", "-ac", "1",
            str(out_wav),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    return out_wav


def _sync_call_hf_lipsync(space_id: str, image_path: Path, audio_path: Path, out_mp4: Path) -> Path:
    from gradio_client import handle_file

    hf_token = os.getenv("HF_TOKEN", "").strip() or None
    target_sp = (space_id or DEFAULT_LIPSYNC_SPACE).strip()
    if "sadtalker" in target_sp.lower():
        # vinthony/SadTalker is BUILD_ERROR on HF; auto-route to live EchoMimic!
        target_sp = DEFAULT_LIPSYNC_SPACE

    wav_clip = out_mp4.with_name(f"{out_mp4.stem}_em.wav")
    try:
        _prepare_echomimic_wav(audio_path, wav_clip, max_sec=4.6)
        cl = _make_gradio_client(target_sp, hf_token)
        # Verified live signature for fffiloni/EchoMimic (length >= 100!)
        res = cl.predict(
            uploaded_img=handle_file(str(image_path)),
            uploaded_audio=handle_file(str(wav_clip)),
            width=512,
            height=512,
            length=108,
            seed=420,
            facemask_dilation_ratio=0.1,
            facecrop_dilation_ratio=0.5,
            context_frames=12,
            context_overlap=3,
            cfg=2.5,
            steps=18,
            sample_rate=16000,
            fps=24,
            device="cuda",
            api_name="/generate_video",
        )
        found = _extract_video_path(res)
        if not found or not os.path.exists(found):
            raise RuntimeError(f"HF Lip-Sync '{target_sp}' returned no video")
        shutil.copy2(found, out_mp4)
        return out_mp4
    finally:
        wav_clip.unlink(missing_ok=True)


def maybe_animate_lipsync_clip(
    *,
    image_path: Path | None,
    audio_path: Path | None,
    out_mp4: Path,
    space_id: str,
    tracker: QuotaTracker,
    timeout_sec: int = 140,
) -> Path | None:
    """Live audio-driven lip-sync via free HF ZeroGPU EchoMimic (when visual_style == 'realistic_lipsync')."""
    if tracker.zerogpu_exhausted or not image_path or not image_path.exists() or not audio_path or not audio_path.exists():
        return None
    if not os.getenv("HF_TOKEN", "").strip():
        return None
    target_sp = (space_id or DEFAULT_LIPSYNC_SPACE).strip()
    if "sadtalker" in target_sp.lower():
        target_sp = DEFAULT_LIPSYNC_SPACE
    logger.info("Generating audio-driven lip-sync close-up via %s (timeout=%ss)...", target_sp, timeout_sec)
    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(_sync_call_hf_lipsync, target_sp, image_path, audio_path, out_mp4)
        try:
            res = fut.result(timeout=timeout_sec)
            ok, reason = validate_real_video_local(res, min_width=240, min_dur=1.2)
            if ok:
                tracker.lipsync_clips_count += 1
                tracker.animated_clips_count += 1
                msg = f"Generated real EchoMimic lip-sync clip #{tracker.lipsync_clips_count} ({reason}) via {target_sp}!"
                logger.info(msg)
                tracker.animation_notes.append(msg)
                return res
            res.unlink(missing_ok=True)
        except FuturesTimeout:
            logger.warning("HF lip-sync (%s) timed out after %ss — falling back to Wan 2.2 / cinema motion.", target_sp, timeout_sec)
        except Exception as exc:
            err_s = str(exc)
            if _is_zerogpu_quota_error(err_s):
                tracker.zerogpu_exhausted = True
                msg = f"HF ZeroGPU daily quota reached during lip-sync ({err_s[:120]})"
                logger.warning(msg)
                tracker.animation_notes.append(msg)
                return None
            logger.warning("HF lip-sync (%s) skipped (%s) — falling back to Wan 2.2.", target_sp, err_s[:150])
    return None


async def maybe_animate_modal_clip(
    *,
    image_path: Path | None,
    prompt: str,
    out_mp4: Path,
    modal_url: str,
    tracker: QuotaTracker,
    orientation: str = "landscape",
    talking_scene: bool = False,
) -> Path | None:
    """
    Animate a realistic frame into 24fps live-action Wan 2.2 TI2V-5B video via user's FREE Modal ($30/mo) GPU endpoint!
    First call warms the L40S container (~90-180s on very first run); subsequent scenes finish in ~25-35s each!
    """
    url = (modal_url or os.getenv("MODAL_VIDEO_URL", "")).strip()
    if tracker.modal_unavailable or not url or not image_path or not image_path.exists():
        return None
    secret = (os.getenv("MODAL_VIDEO_SECRET", "") or os.getenv("DASHBOARD_WEBHOOK_SECRET", "")).strip()
    if talking_scene:
        motion_prompt = (
            "Live-action 35mm Tamil cinema motion: the person speaks expressively with natural mouth movement, "
            "blinking eyes, subtle eyebrow raises, natural head nods and hand gestures, warm authentic film lighting: "
            f"{prompt[:240]}"
        )
    else:
        motion_prompt = (
            "Realistic 35mm live-action cinematic motion: natural human movement, eye blinks, expressive facial motion, "
            "living atmosphere and smooth gentle cinema dolly glide: "
            f"{prompt[:240]}"
        )
    img_b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    payload: dict[str, Any] = {
        "image_b64": img_b64,
        "prompt": motion_prompt,
        "negative_prompt": "static, still picture, frozen face, cartoon, anime, blurry, jitter, flicker, distorted face, extra fingers, text, watermark, subtitles",
        "orientation": orientation,
        "num_frames": 73,
        "num_inference_steps": 24,
        "guidance_scale": 5.0,
        "async": True,
    }
    if secret:
        payload["secret"] = secret

    logger.info("Animating live-action AI video clip via Remote Free GPU (%s)...", orientation)
    try:
        async with httpx.AsyncClient(timeout=360.0, follow_redirects=True) as client:
            resp = await client.post(url, json=payload)

            # Support async job polling (prevents Cloudflare Tunnel 100s HTTP 524 timeouts!)
            if resp.status_code == 202 and "json" in (resp.headers.get("content-type", "").lower()):
                job_info = resp.json()
                jid = str(job_info.get("job_id") or "").strip()
                if not jid:
                    raise RuntimeError(f"Remote GPU returned 202 without job_id: {resp.text[:160]}")
                base_u = url.rsplit("/animate", 1)[0].rstrip("/")
                poll_url = f"{base_u}/result/{jid}"
                headers_poll = {"X-Video-Secret": secret} if secret else {}
                logger.info("Remote GPU accepted async job %s — polling for animated MP4...", jid)
                deadline = time.time() + 330.0
                while time.time() < deadline:
                    await asyncio.sleep(4.0)
                    pr = await client.get(poll_url, headers=headers_poll, timeout=30.0)
                    if pr.status_code == 202:
                        continue
                    resp = pr
                    break
                else:
                    raise RuntimeError(f"Remote GPU async job {jid} timed out after 330s")

        if resp.status_code == 200 and len(resp.content) > 25_000 and "video" in (resp.headers.get("content-type", "").lower()):
            out_mp4.parent.mkdir(parents=True, exist_ok=True)
            out_mp4.write_bytes(resp.content)
            ok, reason = validate_real_video_local(out_mp4, min_width=320, min_dur=1.5)
            if ok:
                tracker.animated_clips_count += 1
                gpu_tag = resp.headers.get("X-GPU-Engine") or "Remote Free GPU"
                msg = f"Animated real live-action clip #{tracker.animated_clips_count} ({reason}) via {gpu_tag}!"
                logger.info(msg)
                tracker.animation_notes.append(msg)
                return out_mp4
            out_mp4.unlink(missing_ok=True)
            logger.warning("Remote GPU video failed local validation (%s)", reason)
            return None
        err_preview = resp.text[:200] if resp.text else f"HTTP {resp.status_code}"
        if resp.status_code in (401, 402, 403, 404):
            tracker.modal_unavailable = True
        msg = f"Remote GPU returned HTTP {resp.status_code}: {err_preview}"
        logger.warning(msg)
        tracker.animation_notes.append(msg)
    except Exception as exc:
        msg = f"Remote GPU call failed: {str(exc)[:180]}"
        logger.warning(msg)
        tracker.animation_notes.append(msg)
    return None


async def acquire_realistic_visual_shot(
    *,
    prompt: str,
    stock_query: str,
    shot_id: str,
    character_bible: str,
    work_dir: Path,
    story_fallback_images: list[str],
    config: dict[str, Any],
    tracker: QuotaTracker,
    ai_video_budget: list[int],
    orientation: str = "landscape",
    prefer_real_stock_video: bool = False,
    scene_audio_path: Path | None = None,
) -> tuple[Path | None, bool, Path | None]:
    """
    Acquire ONE high-resolution visual shot (real HD moving video, sequential HF Wan 2.2 / EchoMimic AI video,
    or native high-res cinema still ready for zero-jitter subpixel camera glide).
    Returns: (asset_path, is_video, poster_still_path)
    """
    vid_out = work_dir / f"shot_{shot_id}_vid.mp4"
    img_out = work_dir / f"shot_{shot_id}_still.jpg"
    enable_stock_vid = bool(config.get("enable_stock_broll", True))
    visual_style = str(config.get("visual_style") or "realistic_cinema")
    content_mode = str(config.get("content_mode") or "pov_life_finance")
    genre = get_genre(content_mode)
    is_talking = genre["pipeline_kind"] in ("comedy_skit", "story_drama")
    # 3D Cutaway explainers & 3D Cinema need consistent 3D mechanical visuals rather than random stock footage!
    allow_stock_here = (
        enable_stock_vid
        and (visual_style != "stylized_3d_cinema")
        and (genre["pipeline_kind"] not in ("comedy_skit", "how_it_works_3d"))
    )

    # Option A: Real moving HD B-roll video (for B-roll cuts on documentaries/POV or when Cloudflare quota exhausted)
    if allow_stock_here and (prefer_real_stock_video or tracker.cf_exhausted):
        real_vid = await acquire_real_hd_video_clip(stock_query, vid_out, tracker, orientation=orientation)
        if real_vid and real_vid.exists():
            poster = extract_video_poster_still(real_vid, img_out)
            return real_vid, True, poster

    # Option B: Generate high-res native cinema still (Cloudflare FLUX.2 / Pollinations / Openverse HD / AI Horde — NEVER burns ZeroGPU!)
    still = await acquire_realistic_scene_image(
        scene_prompt=prompt,
        character_bible=character_bible,
        stock_query=stock_query,
        out_path=img_out,
        tracker=tracker,
        image_provider=config.get("image_provider", "cloudflare_flux_realistic"),
        fallback_urls=story_fallback_images,
        orientation=orientation,
        visual_style=visual_style,
        content_mode=content_mode,
    )

    # Option C0: PRIMARY — Modal Free Serverless GPU ($30/mo free credits, Wan 2.2 TI2V-5B on L40S — zero 1-run/day wall!)
    modal_url = str(config.get("modal_video_url") or os.getenv("MODAL_VIDEO_URL", "")).strip()
    if still and still.exists() and modal_url and ai_video_budget[0] > 0 and not tracker.modal_unavailable:
        async with _get_modal_lock():
            if ai_video_budget[0] > 0 and not tracker.modal_unavailable:
                ai_video_budget[0] -= 1
                m_vid = await maybe_animate_modal_clip(
                    image_path=still,
                    prompt=prompt,
                    out_mp4=vid_out,
                    modal_url=modal_url,
                    tracker=tracker,
                    orientation=orientation,
                    talking_scene=is_talking,
                )
                if m_vid and m_vid.exists():
                    return m_vid, True, still
                if not tracker.modal_unavailable:
                    ai_video_budget[0] += 1

    # Option C: BACKUP — Sequential HF ZeroGPU Real AI Video Animation (EchoMimic Lip-Sync -> Wan 2.2 14B -> Wan 2.1!)
    if still and still.exists() and ai_video_budget[0] > 0 and not tracker.zerogpu_exhausted:
        hf_timeout = min(160, max(125, int(config.get("hf_space_timeout_sec", 140))))
        async with _get_zerogpu_lock():
            if ai_video_budget[0] > 0 and not tracker.zerogpu_exhausted:
                # C1: Audio-driven EchoMimic Lip-Sync fallback when user selected 'animated_100' or 'realistic_lipsync'
                if visual_style in ("animated_100", "realistic_lipsync") and scene_audio_path and scene_audio_path.exists():
                    ls_space = str(config.get("hf_talking_head_space") or config.get("hf_lipsync_space") or DEFAULT_LIPSYNC_SPACE).strip()
                    ai_video_budget[0] -= 1
                    ls_vid = await asyncio.to_thread(
                        maybe_animate_lipsync_clip,
                        image_path=still,
                        audio_path=scene_audio_path,
                        out_mp4=vid_out,
                        space_id=ls_space,
                        tracker=tracker,
                        timeout_sec=hf_timeout,
                    )
                    if ls_vid and ls_vid.exists():
                        return ls_vid, True, still
                    if not tracker.zerogpu_exhausted:
                        ai_video_budget[0] += 1

                # C2: Wan 2.2 14B / Wan 2.1 Real Live-Action Motion Animation!
                if ai_video_budget[0] > 0 and not tracker.zerogpu_exhausted:
                    ai_video_budget[0] -= 1
                    anim = await asyncio.to_thread(
                        maybe_animate_realistic_clip,
                        image_path=still,
                        prompt=prompt,
                        out_mp4=vid_out,
                        space_id=config.get("hf_video_space", DEFAULT_WAN_VIDEO_SPACE),
                        tracker=tracker,
                        timeout_sec=hf_timeout,
                        orientation=orientation,
                        talking_scene=is_talking,
                    )
                    if anim and anim.exists():
                        return anim, True, still
                    if not tracker.zerogpu_exhausted:
                        ai_video_budget[0] += 1

    return still, False, still


async def acquire_comic_visual_for_scene(
    *,
    scene: dict[str, Any],
    scene_idx: int,
    character_bible: str,
    work_dir: Path,
    story_title: str,
    story_fallback_images: list[str],
    config: dict[str, Any],
    tracker: QuotaTracker,
    ai_video_budget: list[int],
    orientation: str = "landscape",
) -> tuple[Path | None, bool, Path | None]:
    """Compatibility wrapper calling acquire_realistic_visual_shot for Shot 1."""
    scene_prompt = str(
        scene.get("visual_prompt_1")
        or scene.get("comic_prompt_1")
        or scene.get("comic_scene_prompt")
        or scene.get("visual_prompt")
        or story_title
    )
    stock_query = str(scene.get("stock_query_1") or scene.get("stock_query") or story_title)
    return await acquire_realistic_visual_shot(
        prompt=scene_prompt,
        stock_query=stock_query,
        shot_id=f"{scene_idx:03d}_a",
        character_bible=character_bible,
        work_dir=work_dir,
        story_fallback_images=story_fallback_images,
        config=config,
        tracker=tracker,
        ai_video_budget=ai_video_budget,
        orientation=orientation,
        prefer_real_stock_video=False,
    )
