from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from pathlib import Path
from typing import Any
from urllib.parse import quote

import cv2
import httpx
import numpy as np

logger = logging.getLogger("tamil_studio.visual")

UA_HEADER = {
    "User-Agent": "QuantumFactsStudio/4.0 (https://quantumfacts.ddnsfree.com; admin@quantumfacts.ddnsfree.com) httpx"
}

# Put flux-1-schnell FIRST (~110 neurons/img => ~85 FREE comic frames/day on Cloudflare 10K free tier!)
CLOUDFLARE_COMIC_MODELS = [
    "@cf/black-forest-labs/flux-1-schnell",
    "@cf/leonardo/phoenix-1.0",
]

POV_COMIC_STYLE_PREFIX = (
    "Masterpiece 2D graphic novel comic book illustration, warm South Indian golden daylight palette, "
    "razor-sharp clean black ink outlines, rich studio cel-shading, expressive human eyes and natural emotion, "
    "centered framing with generous headroom above characters, soft shallow depth-of-field background blur, "
    "strictly no text, no letters, no numbers, no speech bubbles, blank unmarked papers and screens, no watermark"
)

AI_HORDE_MODELS = [
    "Nova Flat XL",
    "Comic-Diffusion",
    "AlbedoBase XL (SDXL)",
    "Deliberate",
]

BAD_STOCK_TITLE_WORDS = (
    "chart", "graph", "diagram", "infographic", "filibuster", "statistics", "table",
    "screenshot", "logo", "icon", "meme", "poster", "flyer", "brochure", "text",
    "census", "election", "vote", "flag", "map", "document", "scan", "pdf",
)


class QuotaTracker:
    """Tracks exhausted free quotas within a single job so we never waste seconds retrying 429s."""

    def __init__(self) -> None:
        self.cf_exhausted = False
        self.horde_unavailable = False
        self.zerogpu_exhausted = False
        self.used_urls: set[str] = set()


def _make_gradio_client(space_id: str, hf_token: str | None):
    from gradio_client import Client

    try:
        return Client(space_id, token=hf_token, verbose=False)
    except TypeError:
        return Client(space_id, hf_token=hf_token, verbose=False)


def _clean_search_terms(query: str, max_words: int = 4) -> str:
    words = [w for w in re.sub(r"[^a-zA-Z0-9\s]", " ", query or "").split() if len(w) > 2]
    return " ".join(words[:max_words]).strip() or "india street city family"


async def download_file(url: str, out_path: Path, max_mb: int = 25) -> Path:
    async with httpx.AsyncClient(timeout=40.0, follow_redirects=True, headers=UA_HEADER) as client:
        async with client.stream("GET", url) as resp:
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code} for {url}")
            clen = int(resp.headers.get("content-length") or 0)
            if clen > max_mb * 1024 * 1024:
                raise RuntimeError(f"File too large ({clen / (1024*1024):.1f} MB)")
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
# 1. OPENCV 2D COMIC CEL-SHADING STYLIZER (For Stock Photo Fallback Consistency)
# ---------------------------------------------------------------------------

def apply_2d_comic_filter(image_path: Path, out_path: Path | None = None) -> Path:
    """Transform a fallback stock photo into a warm cel-shaded 2D graphic-novel illustration with crisp ink outlines."""
    target = out_path or image_path
    try:
        img = cv2.imread(str(image_path))
        if img is None:
            return image_path

        # Resize reasonably so bilateral filtering is super fast & crisp
        h, w = img.shape[:2]
        if max(h, w) > 1280:
            scale = 1280.0 / max(h, w)
            img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)

        # 1. Smooth regions into flat cel-shaded color blocks while preserving edges
        color = img.copy()
        for _ in range(3):
            color = cv2.bilateralFilter(color, d=9, sigmaColor=75, sigmaSpace=75)

        # Subtle color quantization (comic book cel bands) + warm golden South Indian daylight tint
        color = (color // 18) * 18 + 9
        hsv = cv2.cvtColor(color, cv2.COLOR_BGR2HSV).astype(np.float32)
        hsv[:, :, 1] = np.clip(hsv[:, :, 1] * 1.18, 0, 255)  # richer comic saturation
        hsv[:, :, 2] = np.clip(hsv[:, :, 2] * 1.04, 0, 255)
        color = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)

        # Gentle warm golden tint (subtle boost to R & G)
        warm = color.astype(np.float32)
        warm[:, :, 2] = np.clip(warm[:, :, 2] * 1.05, 0, 255)  # R
        warm[:, :, 1] = np.clip(warm[:, :, 1] * 1.02, 0, 255)  # G
        warm[:, :, 0] = np.clip(warm[:, :, 0] * 0.94, 0, 255)  # B
        color = warm.astype(np.uint8)

        # 2. Clean bold black ink outlines
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        gray_blur = cv2.medianBlur(gray, 5)
        edges = cv2.adaptiveThreshold(
            gray_blur,
            255,
            cv2.ADAPTIVE_THRESH_MEAN_C,
            cv2.THRESH_BINARY,
            blockSize=9,
            C=6,
        )
        edges_bgr = cv2.cvtColor(edges, cv2.COLOR_GRAY2BGR)
        comic = cv2.bitwise_and(color, edges_bgr)
        # Blend slightly so outlines aren't overly noisy on busy textures
        blended = cv2.addWeighted(comic, 0.78, color, 0.22, 0)

        cv2.imwrite(str(target), blended, [int(cv2.IMWRITE_JPEG_QUALITY), 93])
        return target
    except Exception as exc:
        logger.debug("2D comic filter skipped (%s)", exc)
        return image_path


# ---------------------------------------------------------------------------
# 2. HIGH-VOLUME FREE 2D COMIC IMAGE GENERATORS (Cloudflare FLUX -> AI Horde -> HF FLUX)
# ---------------------------------------------------------------------------

def build_comic_prompt(scene_prompt: str, character_bible: str = "", orientation: str = "landscape") -> str:
    framing = "widescreen 16:9 cinematic graphic novel panel" if orientation == "landscape" else "vertical 9:16 mobile comic panel"
    char_part = f"Characters: {character_bible.strip()[:220]}. " if character_bible.strip() else ""
    scene_part = scene_prompt.strip()[:360]
    return f"{POV_COMIC_STYLE_PREFIX}, {framing}. {char_part}Scene: {scene_part}"


async def generate_comic_cloudflare(prompt: str, out_path: Path, tracker: QuotaTracker) -> Path:
    if tracker.cf_exhausted:
        raise RuntimeError("Cloudflare daily 10K neurons exhausted")
    account_id = os.getenv("CF_ACCOUNT_ID", "").strip()
    api_token = os.getenv("CF_API_TOKEN", "").strip()
    if not account_id or not api_token:
        raise RuntimeError("CF credentials not set")

    headers = {"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"}
    last_err: Exception | None = None
    async with httpx.AsyncClient(timeout=55.0) as client:
        for mdl in CLOUDFLARE_COMIC_MODELS:
            url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{mdl}"
            payload: dict[str, Any] = {"prompt": prompt}
            if "flux-1-schnell" in mdl:
                payload["steps"] = 5  # Sweet spot: ultra-sharp ink lines (~211 neurons = ~47 free comic frames/day!)
            elif "phoenix" in mdl:
                payload["width"] = 1280
                payload["height"] = 720
                payload["num_steps"] = 20
            resp = await client.post(url, headers=headers, json=payload)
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
            logger.info("Generated 2D comic illustration via Cloudflare %s", mdl)
            return out_path
    raise RuntimeError(f"Cloudflare failed: {last_err}")


async def generate_comic_ai_horde(
    prompt: str,
    out_path: Path,
    tracker: QuotaTracker,
    *,
    orientation: str = "landscape",
    max_wait_sec: int = 55,
) -> Path | None:
    """100% Free Anonymous Community GPU Backup (AI Horde — zero API key required!)."""
    if tracker.horde_unavailable:
        return None
    horde_key = os.getenv("AI_HORDE_API_KEY", "").strip() or "0000000000"
    headers = {
        "apikey": horde_key,
        "Client-Agent": "QuantumFactsStudio:4.0:admin@quantumfacts.ddnsfree.com",
        "Content-Type": "application/json",
    }
    # Stay within anonymous kudos-free resolution cap (<= 512x512 or 768x448)
    w, h = (768, 448) if orientation == "landscape" else (448, 768)
    payload = {
        "prompt": f"{prompt} ### blurry, photorealistic photo, text, speech bubble, watermark, distorted face, extra fingers",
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
    req_id = ""
    try:
        async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
            resp = await client.post("https://aihorde.net/api/v2/generate/async", json=payload)
            if resp.status_code not in (200, 202):
                logger.debug("AI Horde submit HTTP %s: %s", resp.status_code, resp.text[:140])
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
                                await download_file(img_ref, out_path, max_mb=12)
                            else:
                                out_path.write_bytes(base64.b64decode(img_ref))
                            logger.info("Generated 2D comic illustration via AI Horde free GPU!")
                            return out_path
                    return None
                # Bail immediately if anonymous queue is busy so we never stall across 14 scenes!
                if elapsed >= 4 and int(cdata.get("wait_time") or 0) > 45:
                    await client.delete(f"https://aihorde.net/api/v2/generate/status/{req_id}")
                    tracker.horde_unavailable = True
                    logger.info("AI Horde queue busy (%ss), skipping for rest of job.", cdata.get("wait_time"))
                    return None
    except Exception as exc:
        logger.debug("AI Horde skipped: %s", exc)
    return None


def _sync_generate_comic_hf_flux(prompt: str, out_path: Path, width: int, height: int) -> Path:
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


async def generate_comic_pollinations(prompt: str, out_path: Path, width: int, height: int) -> Path | None:
    """Optional free Pollinations FLUX backup when POLLINATIONS_API_KEY is configured."""
    api_key = os.getenv("POLLINATIONS_API_KEY", "").strip()
    if not api_key:
        return None
    url = f"https://gen.pollinations.ai/image/{quote(prompt[:420])}?model=flux&width={width}&height={height}&nologo=true"
    try:
        async with httpx.AsyncClient(timeout=45.0, headers={"Authorization": f"Bearer {api_key}", **UA_HEADER}) as client:
            resp = await client.get(url)
            if resp.status_code == 200 and len(resp.content) > 8000 and "image" in resp.headers.get("content-type", ""):
                out_path.write_bytes(resp.content)
                logger.info("Generated 2D comic illustration via Pollinations FLUX!")
                return out_path
    except Exception as exc:
        logger.debug("Pollinations skipped: %s", exc)
    return None


# ---------------------------------------------------------------------------
# 3. ZERO-KEY UNLIMITED FALLBACK IMAGES + 2D COMIC FILTER
# ---------------------------------------------------------------------------

def _is_clean_photo_title(title: str) -> bool:
    low = (title or "").lower()
    return not any(b in low for b in BAD_STOCK_TITLE_WORDS)


async def fetch_openverse_image(query: str, out_path: Path, tracker: QuotaTracker) -> Path | None:
    q = _clean_search_terms(query, 4)
    try:
        async with httpx.AsyncClient(timeout=18.0, headers=UA_HEADER) as client:
            resp = await client.get(
                "https://api.openverse.org/v1/images/",
                params={"q": q, "category": "photograph", "page_size": 15},
            )
            if resp.status_code != 200:
                return None
            for item in resp.json().get("results", []):
                u = item.get("url") or item.get("thumbnail")
                if not u or u in tracker.used_urls or (item.get("width") or 800) < 550:
                    continue
                if not _is_clean_photo_title(str(item.get("title", ""))):
                    continue
                try:
                    await download_file(u, out_path, max_mb=15)
                    tracker.used_urls.add(u)
                    return out_path
                except Exception:
                    continue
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
                    "iiprop": "url|mime",
                    "iiurlwidth": 1280,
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
                    await download_file(u, out_path, max_mb=15)
                    tracker.used_urls.add(u)
                    return out_path
                except Exception:
                    continue
    except Exception as exc:
        logger.debug("Wikimedia image lookup skipped: %s", exc)
    return None


async def acquire_2d_comic_scene_image(
    *,
    scene_prompt: str,
    character_bible: str,
    stock_query: str,
    out_path: Path,
    tracker: QuotaTracker,
    image_provider: str = "cloudflare_flux_comic",
    fallback_urls: list[str] | None = None,
    orientation: str = "landscape",
) -> Path | None:
    """
    Guarantees a cohesive 2D South Indian comic-book illustration for EVERY scene!
    Order:
      1. Cloudflare Workers AI FLUX.1-schnell (~110 neurons = ~85 FREE comic frames/day!)
      2. Hugging Face Free FLUX.1-schnell Space (~40-50 FREE comic frames/day when ZeroGPU available!)
      3. Optional Pollinations FLUX (if POLLINATIONS_API_KEY set)
      4. AI Horde Free Community GPU (fast-bails in 4s if queue > 45s!)
      5. Openverse Photograph / Wikimedia unique scene transformed via OpenCV 2D Comic Cel-Shading Filter!
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    comic_prompt = build_comic_prompt(scene_prompt, character_bible, orientation=orientation)
    w, h = (1280, 720) if orientation == "landscape" else (768, 1344)

    # 1. Cloudflare FLUX.1-schnell (Primary — ~85-90 free comic frames/day!)
    if image_provider in ("cloudflare_flux_comic", "cloudflare_flux", "cloudflare_lucid") and not tracker.cf_exhausted:
        try:
            return await generate_comic_cloudflare(comic_prompt, out_path, tracker)
        except Exception as exc:
            logger.warning("Cloudflare comic generator skipped: %s", exc)

    # 2. Hugging Face Free FLUX.1-schnell Space (~40-50 free comic frames/day!)
    if image_provider in ("cloudflare_flux_comic", "hf_flux") and not tracker.zerogpu_exhausted and os.getenv("HF_TOKEN", "").strip():
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(_sync_generate_comic_hf_flux, comic_prompt, out_path, w, h).result(timeout=65)
        except Exception as exc:
            if "ZeroGPU" in str(exc) or "quota" in str(exc).lower():
                tracker.zerogpu_exhausted = True
            logger.debug("HF FLUX skipped: %s", exc)

    # 3. Optional Pollinations FLUX (if key present)
    poll_img = await generate_comic_pollinations(comic_prompt, out_path, w, h)
    if poll_img and poll_img.exists():
        return poll_img

    # 4. AI Horde Free GPU SDXL backup (fast bail if queue busy)
    if image_provider in ("cloudflare_flux_comic", "ai_horde") and not tracker.horde_unavailable:
        horde_img = await generate_comic_ai_horde(comic_prompt, out_path, tracker, orientation=orientation)
        if horde_img and horde_img.exists():
            return horde_img

    # 5. Zero-Key Openverse / Wikimedia clean scenic photograph -> OpenCV 2D comic cel-shaded illustration!
    for fetcher in (fetch_openverse_image, fetch_wikimedia_image):
        raw = await fetcher(stock_query, out_path, tracker)
        if raw and raw.exists():
            logger.info("Stylized Openverse/Wikimedia photo into 2D comic panel for '%s'", stock_query[:35])
            return apply_2d_comic_filter(raw, out_path)

    for url in fallback_urls or []:
        if url in tracker.used_urls:
            continue
        try:
            await download_file(url, out_path, max_mb=15)
            tracker.used_urls.add(url)
            return apply_2d_comic_filter(out_path, out_path)
        except Exception:
            continue

    return None


# ---------------------------------------------------------------------------
# 4. OPTIONAL 2D COMIC SUBTLE MOTION ANIMATION (Hero Scenes via Wan 2.1 Fast)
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


def _sync_call_hf_comic_i2v(space_id: str, image_path: Path, prompt: str, out_mp4: Path) -> Path:
    from gradio_client import handle_file

    hf_token = os.getenv("HF_TOKEN", "").strip() or None
    cl = _make_gradio_client(space_id, hf_token)
    res = cl.predict(
        input_image=handle_file(str(image_path)),
        prompt=f"Subtle smooth 2D comic animation, gentle blinking and atmospheric motion, preserve 2D ink art style: {prompt[:200]}",
        height=512,
        width=896,
        negative_prompt="photorealistic, 3d render, blurry, distorted face, text, watermark, glitch",
        duration_seconds=3.0,
        guidance_scale=1.0,
        steps=4,
        seed=42,
        randomize_seed=True,
        api_name="/generate_video",
    )
    found = _extract_video_path(res)
    if not found or not os.path.exists(found):
        raise RuntimeError(f"HF Comic I2V '{space_id}' returned no video")
    shutil.copy2(found, out_mp4)
    return out_mp4


def maybe_animate_comic_panel(
    *,
    image_path: Path | None,
    prompt: str,
    out_mp4: Path,
    space_id: str,
    tracker: QuotaTracker,
    timeout_sec: int = 120,
) -> Path | None:
    if tracker.zerogpu_exhausted or not image_path or not image_path.exists():
        return None
    if not os.getenv("HF_TOKEN", "").strip():
        return None
    target_space = (space_id or "multimodalart/wan2-1-fast").strip()
    if "wan2-1-fast" not in target_space.lower():
        target_space = "multimodalart/wan2-1-fast"
    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(_sync_call_hf_comic_i2v, target_space, image_path, prompt, out_mp4)
        try:
            res = fut.result(timeout=timeout_sec)
            logger.info("Animated 2D comic hero scene via %s!", target_space)
            return res
        except FuturesTimeout:
            logger.debug("Comic I2V timed out after %ss — keeping crisp 2D comic panel.", timeout_sec)
        except Exception as exc:
            err_s = str(exc)
            if "ZeroGPU" in err_s or "quota" in err_s.lower():
                tracker.zerogpu_exhausted = True
            logger.debug("Comic I2V skipped (%s) — keeping crisp 2D comic panel.", err_s[:120])
    return None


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
    """
    100% Faceless 2D Comic Panel acquisition (ZERO anchor photos anywhere!):
    Returns: (asset_path, is_video, comic_still_path)
    """
    scene_prompt = str(scene.get("comic_scene_prompt") or scene.get("visual_prompt") or story_title)
    stock_query = str(scene.get("stock_query") or story_title)
    img_out = work_dir / f"comic_{scene_idx:02d}.jpg"
    vid_out = work_dir / f"comic_{scene_idx:02d}_anim.mp4"

    comic_img = await acquire_2d_comic_scene_image(
        scene_prompt=scene_prompt,
        character_bible=character_bible,
        stock_query=stock_query,
        out_path=img_out,
        tracker=tracker,
        image_provider=config.get("image_provider", "cloudflare_flux_comic"),
        fallback_urls=story_fallback_images,
        orientation=orientation,
    )

    # Optional subtle 2D animation on opening/climax hero scenes (only when budget > 0 & ZeroGPU available)
    if (
        comic_img
        and comic_img.exists()
        and orientation == "landscape"
        and ai_video_budget[0] > 0
        and not tracker.zerogpu_exhausted
    ):
        anim = maybe_animate_comic_panel(
            image_path=comic_img,
            prompt=scene_prompt,
            out_mp4=vid_out,
            space_id=config.get("hf_video_space", "multimodalart/wan2-1-fast"),
            tracker=tracker,
            timeout_sec=int(config.get("hf_space_timeout_sec", 120)),
        )
        if anim and anim.exists():
            ai_video_budget[0] -= 1
            return anim, True, comic_img

    return comic_img, False, comic_img
