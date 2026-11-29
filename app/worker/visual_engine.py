from __future__ import annotations

import base64
import logging
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from app.config import BASE_DIR
from app.worker.graphics import render_fallback_anchor_plate

logger = logging.getLogger("tamil_studio.visual")

UA_HEADER = {"User-Agent": "QuantumFactsStudio/2.0 (https://quantumfacts.ddnsfree.com; admin@quantumfacts.ddnsfree.com) httpx"}

CLOUDFLARE_IMAGE_MODELS = [
    "@cf/leonardo/lucid-origin",
    "@cf/leonardo/phoenix-1.0",
    "@cf/black-forest-labs/flux-1-schnell",
]


class QuotaTracker:
    """Tracks exhausted free daily quotas within a single render job so we never waste seconds retrying 429s."""

    def __init__(self) -> None:
        self.cf_exhausted = False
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
    return " ".join(words[:max_words]).strip() or "science nature earth"


async def download_file(url: str, out_path: Path, max_mb: int = 55) -> Path:
    async with httpx.AsyncClient(timeout=45.0, follow_redirects=True, headers=UA_HEADER) as client:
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
# 1. FREE ZERO-KEY REAL MOVING HD VIDEO SEARCH (Wikimedia + NASA + Pexels + Pixabay)
# ---------------------------------------------------------------------------

WIKIMEDIA_BAD_TITLE_WORDS = (
    "interview", "lecture", "speech", "conference", "talk", "presentation",
    "wikipedia", "wikimania", "logo", "intro", "outro", "podcast", "panel",
    "pronunciation", "sign_language", "asl_", "bsl_", "tutorial",
)

GENERIC_STOP_WORDS = {
    "dense", "mysterious", "blurred", "dark", "bright", "amazing", "secret",
    "modern", "ancient", "human", "figure", "pointing", "finger", "screen",
    "world", "global", "new", "old", "big", "small", "fast", "slow",
}


async def fetch_wikimedia_video(query: str, out_mp4: Path, tracker: QuotaTracker) -> Path | None:
    """100% Free, Zero-Key REAL HD moving video search on Wikimedia Commons with strict relevance filtering!"""
    raw_words = [w.lower() for w in re.sub(r"[^a-zA-Z0-9\s]", " ", query or "").split() if len(w) > 3]
    meaningful = [w for w in raw_words if w not in GENERIC_STOP_WORDS]
    if not meaningful:
        return None

    queries = []
    if len(meaningful) >= 2:
        queries.append(" ".join(meaningful[:3]))
        queries.append(" ".join(meaningful[:2]))
    else:
        queries.append(meaningful[0])
    queries = list(dict.fromkeys(queries))

    async with httpx.AsyncClient(timeout=20.0, headers=UA_HEADER) as client:
        for q in queries:
            q_tokens = [tok for tok in q.split() if len(tok) > 3]
            try:
                resp = await client.get(
                    "https://commons.wikimedia.org/w/api.php",
                    params={
                        "action": "query",
                        "generator": "search",
                        "gsrnamespace": 6,
                        "gsrsearch": f"filetype:video {q}",
                        "gsrlimit": 12,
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
                    title_low = str(p.get("title", "")).lower()
                    if any(bad in title_low for bad in WIKIMEDIA_BAD_TITLE_WORDS):
                        continue
                    # Strict relevance check: filename MUST contain at least one meaningful topic noun!
                    if q_tokens and not any(tok in title_low for tok in q_tokens):
                        continue
                    info = (p.get("imageinfo") or [{}])[0]
                    mime = str(info.get("mime", ""))
                    url = str(info.get("url", ""))
                    size = int(info.get("size") or 0)
                    if not url or url in tracker.used_urls:
                        continue
                    if mime in ("video/webm", "video/mp4") and 350_000 <= size <= 45_000_000:
                        score = sum(1 for tok in q_tokens if tok in title_low)
                        candidates.append((-score, abs(size - 6_000_000), url, mime, title_low))
                candidates.sort()
                for _, _, url, mime, title_low in candidates[:3]:
                    try:
                        ext = ".webm" if "webm" in mime else ".mp4"
                        raw_path = out_mp4.with_suffix(ext)
                        await download_file(url, raw_path, max_mb=48)
                        tracker.used_urls.add(url)
                        if ext != ".mp4":
                            subprocess.run(
                                [
                                    "ffmpeg", "-y", "-i", str(raw_path),
                                    "-t", "15", "-an",
                                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
                                    str(out_mp4),
                                ],
                                check=True,
                                capture_output=True,
                                timeout=90,
                            )
                            raw_path.unlink(missing_ok=True)
                        elif raw_path != out_mp4:
                            raw_path.replace(out_mp4)
                        logger.info("Acquired RELEVANT moving video from Wikimedia Commons (%s) for '%s'", title_low[:60], q)
                        return out_mp4
                    except Exception as exc:
                        logger.debug("Wikimedia video candidate skipped: %s", exc)
            except Exception as exc:
                logger.debug("Wikimedia video search skipped: %s", exc)
    return None


async def fetch_nasa_video(query: str, out_mp4: Path, tracker: QuotaTracker) -> Path | None:
    """100% Free, Zero-Key, Unlimited REAL 1080p Science/Earth/Space/Ocean videos from NASA!"""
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
                mp4_urls.sort(key=lambda u: 0 if "medium" in u else (1 if "small" in u else 2))
                for u in mp4_urls[:2]:
                    if u in tracker.used_urls:
                        continue
                    try:
                        await download_file(u, out_mp4, max_mb=45)
                        tracker.used_urls.add(href)
                        tracker.used_urls.add(u)
                        logger.info("Acquired REAL HD moving video from NASA Library for '%s'", q)
                        return out_mp4
                    except Exception:
                        continue
    except Exception as exc:
        logger.debug("NASA video lookup skipped: %s", exc)
    return None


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
                files = sorted(v.get("video_files", []), key=lambda f: abs((f.get("width") or 0) - 1280))
                for vf in files:
                    link = vf.get("link")
                    if link and link not in tracker.used_urls and vf.get("file_type") == "video/mp4":
                        await download_file(link, out_mp4)
                        tracker.used_urls.add(link)
                        logger.info("Acquired REAL HD video from Pexels for '%s'", q)
                        return out_mp4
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
                pick = vids.get("medium") or vids.get("large") or vids.get("small")
                link = pick.get("url") if pick else None
                if link and link not in tracker.used_urls:
                    await download_file(link, out_mp4)
                    tracker.used_urls.add(link)
                    logger.info("Acquired REAL HD video from Pixabay for '%s'", q)
                    return out_mp4
    except Exception as exc:
        logger.debug("Pixabay video lookup skipped: %s", exc)
    return None


# ---------------------------------------------------------------------------
# 2. FREE MULTI-SOURCE UNIQUE TOPIC IMAGE SEARCH (Openverse + Wikimedia + CF + HF FLUX)
# ---------------------------------------------------------------------------

async def fetch_openverse_image(query: str, out_path: Path, tracker: QuotaTracker) -> Path | None:
    """100% Free, Zero-Key, 800M+ real editorial/science/nature photo search via WordPress Openverse."""
    q = _clean_search_terms(query, 4)
    try:
        async with httpx.AsyncClient(timeout=20.0, headers=UA_HEADER) as client:
            resp = await client.get("https://api.openverse.org/v1/images/", params={"q": q, "page_size": 10})
            if resp.status_code != 200:
                return None
            for item in resp.json().get("results", []):
                u = item.get("url") or item.get("thumbnail")
                if not u or u in tracker.used_urls:
                    continue
                if (item.get("width") or 800) < 500:
                    continue
                try:
                    await download_file(u, out_path, max_mb=15)
                    tracker.used_urls.add(u)
                    logger.info("Acquired unique topic photo via Openverse for '%s'", q)
                    return out_path
                except Exception:
                    continue
    except Exception as exc:
        logger.debug("Openverse image search skipped: %s", exc)
    return None


async def fetch_wikimedia_image(query: str, out_path: Path, tracker: QuotaTracker) -> Path | None:
    q = _clean_search_terms(query, 4)
    try:
        async with httpx.AsyncClient(timeout=20.0, headers=UA_HEADER) as client:
            resp = await client.get(
                "https://commons.wikimedia.org/w/api.php",
                params={
                    "action": "query",
                    "generator": "search",
                    "gsrnamespace": 6,
                    "gsrsearch": q,
                    "gsrlimit": 10,
                    "prop": "imageinfo",
                    "iiprop": "url|mime",
                    "iiurlwidth": 1280,
                    "format": "json",
                },
            )
            if resp.status_code != 200:
                return None
            for p in resp.json().get("query", {}).get("pages", {}).values():
                info = (p.get("imageinfo") or [{}])[0]
                mime = info.get("mime", "")
                u = info.get("thumburl") or info.get("url", "")
                if not u or u in tracker.used_urls or mime not in ("image/jpeg", "image/png", "image/webp"):
                    continue
                try:
                    await download_file(u, out_path, max_mb=15)
                    tracker.used_urls.add(u)
                    logger.info("Acquired unique topic photo via Wikimedia Commons for '%s'", q)
                    return out_path
                except Exception:
                    continue
    except Exception as exc:
        logger.debug("Wikimedia image search skipped: %s", exc)
    return None


async def generate_image_cloudflare(prompt: str, out_path: Path, tracker: QuotaTracker, width: int = 1280, height: int = 720) -> Path:
    if tracker.cf_exhausted:
        raise RuntimeError("Cloudflare daily 10K neurons exhausted")
    account_id = os.getenv("CF_ACCOUNT_ID", "").strip()
    api_token = os.getenv("CF_API_TOKEN", "").strip()
    if not account_id or not api_token:
        raise RuntimeError("CF credentials not set")

    headers = {"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"}
    last_err: Exception | None = None
    async with httpx.AsyncClient(timeout=55.0) as client:
        for mdl in CLOUDFLARE_IMAGE_MODELS:
            url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{mdl}"
            payload: dict[str, Any] = {"prompt": prompt}
            if "lucid-origin" in mdl:
                payload["width"] = width
                payload["height"] = height
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code == 429:
                tracker.cf_exhausted = True
                raise RuntimeError("Cloudflare daily free 10,000 neurons exhausted (resets 00:00 UTC)")
            if resp.status_code != 200:
                last_err = RuntimeError(f"CF {mdl} HTTP {resp.status_code}")
                continue
            ctype = resp.headers.get("content-type", "")
            if "application/json" in ctype:
                b64_img = resp.json().get("result", {}).get("image", "")
                if not b64_img:
                    continue
                out_path.write_bytes(base64.b64decode(b64_img))
            else:
                out_path.write_bytes(resp.content)
            logger.info("Generated photorealistic AI image via Cloudflare %s", mdl)
            return out_path
    raise RuntimeError(f"Cloudflare failed: {last_err}")


def _sync_generate_image_hf_flux(prompt: str, out_path: Path, width: int, height: int) -> Path:
    hf_token = os.getenv("HF_TOKEN", "").strip() or None
    cl = _make_gradio_client("black-forest-labs/FLUX.1-schnell", hf_token)
    res = cl.predict(
        prompt=prompt, seed=42, randomize_seed=True,
        width=width, height=height, num_inference_steps=4, api_name="/infer",
    )
    img_path = res[0] if isinstance(res, (list, tuple)) else res
    if isinstance(img_path, dict):
        img_path = img_path.get("path") or img_path.get("url")
    if not img_path or not os.path.exists(str(img_path)):
        raise RuntimeError("HF FLUX returned no file")
    shutil.copy2(str(img_path), out_path)
    return out_path


async def acquire_unique_scene_image(
    *,
    prompt: str,
    stock_query: str,
    out_path: Path,
    tracker: QuotaTracker,
    image_provider: str = "cloudflare_lucid",
    fallback_urls: list[str] | None = None,
    width: int = 1280,
    height: int = 720,
) -> Path | None:
    """Guarantees a UNIQUE relevant visual for each scene (never repeating the same single pic!)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    enhanced_prompt = f"{prompt}, photorealistic 4k documentary cinematography, vivid lighting, ultra sharp, no text, no watermark"

    # 1. Cloudflare AI photorealistic image (when daily 10K neurons available)
    if image_provider in ("cloudflare_lucid", "cloudflare_flux") and not tracker.cf_exhausted:
        try:
            return await generate_image_cloudflare(enhanced_prompt, out_path, tracker, width=width, height=height)
        except Exception as exc:
            logger.debug("Cloudflare AI image skipped: %s", exc)

    # 2. Free Zero-Key Real Editorial Photos via Openverse (800M+ images, unique per query!)
    ov = await fetch_openverse_image(stock_query, out_path, tracker)
    if ov and ov.exists():
        return ov

    # 3. Free Zero-Key Wikimedia Commons High-Res Photos
    wm = await fetch_wikimedia_image(stock_query, out_path, tracker)
    if wm and wm.exists():
        return wm

    # 4. HF Free FLUX Space (only if ZeroGPU not exhausted)
    if not tracker.zerogpu_exhausted and os.getenv("HF_TOKEN", "").strip():
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(_sync_generate_image_hf_flux, enhanced_prompt, out_path, width, height).result(timeout=65)
        except Exception as exc:
            if "ZeroGPU" in str(exc) or "quota" in str(exc).lower():
                tracker.zerogpu_exhausted = True
            logger.debug("HF FLUX skipped: %s", exc)

    # 5. Story-level unused fallback URLs
    for url in fallback_urls or []:
        if url in tracker.used_urls:
            continue
        try:
            await download_file(url, out_path, max_mb=15)
            tracker.used_urls.add(url)
            return out_path
        except Exception:
            continue

    return None


# ---------------------------------------------------------------------------
# 3. AI MOVING VIDEO GENERATION (Wan 2.1 Fast / Wan 2.2 / LTX-2 Turbo / LTX Distilled)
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


def _sync_call_hf_i2v(space_id: str, image_path: Path | None, prompt: str, out_mp4: Path, camera_idx: int = 0) -> Path:
    from gradio_client import handle_file

    hf_token = os.getenv("HF_TOKEN", "").strip() or None
    cl = _make_gradio_client(space_id, hf_token)
    sl = space_id.lower()

    if "wan2-1-fast" in sl and image_path and image_path.exists():
        res = cl.predict(
            input_image=handle_file(str(image_path)),
            prompt=prompt,
            height=512,
            width=896,
            negative_prompt="blurry, static, low quality, text, watermark, distorted, deformed",
            duration_seconds=3.0,
            guidance_scale=1.0,
            steps=4,
            seed=42,
            randomize_seed=True,
            api_name="/generate_video",
        )
    elif "wan2-2" in sl and image_path and image_path.exists():
        res = cl.predict(
            input_image=handle_file(str(image_path)),
            prompt=prompt,
            steps=6,
            negative_prompt="blurry, static, low quality, text, watermark, distorted",
            duration_seconds=4.0,
            guidance_scale=1.0,
            guidance_scale_2=1.0,
            seed=42,
            randomize_seed=True,
            api_name="/generate_video",
        )
    elif "ltx-2-turbo" in sl and image_path and image_path.exists():
        cam = ["Zoom In", "Slide Left", "Slide Right", "Zoom Out"][camera_idx % 4]
        res = cl.predict(
            first_frame=handle_file(str(image_path)),
            end_frame=None,
            prompt=prompt,
            input_video=None,
            generation_mode="Image-to-Video",
            enhance_prompt=False,
            seed=10,
            randomize_seed=True,
            height=512,
            width=768,
            camera_lora=cam,
            audio_path=None,
            api_name="/generate_video",
        )
    else:
        # Lightricks/ltx-video-distilled fallback
        cl = _make_gradio_client("Lightricks/ltx-video-distilled", hf_token)
        if image_path and image_path.exists():
            res = cl.predict(
                prompt=prompt,
                negative_prompt="worst quality, blurry, jittery, distorted, text, watermark",
                input_image_filepath=handle_file(str(image_path)),
                input_video_filepath=None,
                height_ui=512, width_ui=768, mode="image-to-video", duration_ui=3,
                ui_frames_to_use=9, seed_ui=42, randomize_seed=True,
                ui_guidance_scale=1, improve_texture_flag=True, api_name="/image_to_video",
            )
        else:
            res = cl.predict(
                prompt=prompt,
                negative_prompt="worst quality, blurry, jittery, distorted, text, watermark",
                input_image_filepath=None, input_video_filepath=None,
                height_ui=512, width_ui=768, mode="text-to-video", duration_ui=3,
                ui_frames_to_use=9, seed_ui=42, randomize_seed=True,
                ui_guidance_scale=1, improve_texture_flag=True, api_name="/text_to_video",
            )

    found = _extract_video_path(res)
    if not found or not os.path.exists(found):
        raise RuntimeError(f"HF Video Space '{space_id}' returned no video")
    shutil.copy2(found, out_mp4)
    return out_mp4


def generate_hf_i2v_clip(
    *,
    space_id: str,
    image_path: Path | None,
    prompt: str,
    out_mp4: Path,
    tracker: QuotaTracker,
    camera_idx: int = 0,
    timeout_sec: int = 140,
) -> Path | None:
    """Turn a unique scene image into a REAL AI MOVING VIDEO CLIP via fast Free HF ZeroGPU Spaces."""
    if tracker.zerogpu_exhausted or not os.getenv("HF_TOKEN", "").strip():
        return None
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    candidates = list(
        dict.fromkeys(
            [
                space_id or "multimodalart/wan2-1-fast",
                "multimodalart/wan2-1-fast",
                "zerogpu-aoti/wan2-2-fp8da-aoti-faster",
                "alexnasa/ltx-2-TURBO",
            ]
        )
    )
    for sid in candidates:
        with ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(_sync_call_hf_i2v, sid, image_path, prompt, out_mp4, camera_idx)
            try:
                res = fut.result(timeout=timeout_sec)
                logger.info("Generated REAL AI moving video via %s", sid)
                return res
            except FuturesTimeout:
                logger.warning("HF Video Space '%s' timed out after %ss.", sid, timeout_sec)
            except Exception as exc:
                err_s = str(exc)
                if "ZeroGPU" in err_s or "quota" in err_s.lower():
                    tracker.zerogpu_exhausted = True
                    logger.warning("HF Free ZeroGPU daily quota reached (%s) — switching seamlessly to real HD video search!", err_s[:140])
                    return None
                logger.warning("HF Video Space '%s' skipped (%s).", sid, err_s[:140])
    return None


async def acquire_moving_video_for_scene(
    *,
    scene: dict[str, Any],
    scene_idx: int,
    work_dir: Path,
    story_title: str,
    story_fallback_images: list[str],
    config: dict[str, Any],
    tracker: QuotaTracker,
    ai_video_budget: list[int],
    orientation: str = "landscape",
) -> tuple[Path | None, bool, Path | None]:
    """
    ALWAYS aims for a REAL MOVING VIDEO (NOT a static slide!):
    1. Pexels / Pixabay Free HD Video (if keys set)
    2. Unique Scene Image -> AI Moving Video via HF ZeroGPU (Wan 2.1 Fast / Wan 2.2 / LTX-2 Turbo)
    3. Wikimedia Commons REAL HD Videos (Zero-Key, Unlimited!)
    4. NASA REAL 1080p Science/Earth/Space Videos (Zero-Key, Unlimited!)
    5. Final fallback: Unique Openverse / Wikimedia / AI Image (NEVER repeating the same pic!)
    Returns: (asset_path, is_video, optional_topic_still_for_thumbnail)
    """
    stock_query = str(scene.get("stock_query") or story_title)
    visual_prompt = str(scene.get("visual_prompt") or story_title)
    vid_out = work_dir / f"scene_{scene_idx:02d}_moving.mp4"
    img_out = work_dir / f"scene_{scene_idx:02d}_img.jpg"

    # First grab a unique topic photo (fast, zero-key via Openverse/Wikimedia or CF AI)
    topic_img = await acquire_unique_scene_image(
        prompt=visual_prompt,
        stock_query=stock_query,
        out_path=img_out,
        tracker=tracker,
        image_provider=config.get("image_provider", "cloudflare_lucid"),
        fallback_urls=story_fallback_images,
        width=1280 if orientation == "landscape" else 1080,
        height=720 if orientation == "landscape" else 1350,
    )

    # 1. Try AI Image-to-Video Animation (turns our unique topic image into a REAL moving AI video clip!)
    if ai_video_budget[0] > 0 and not tracker.zerogpu_exhausted:
        ai_vid = generate_hf_i2v_clip(
            space_id=config.get("hf_video_space", "multimodalart/wan2-1-fast"),
            image_path=topic_img,
            prompt=f"{visual_prompt}, smooth dynamic documentary camera movement, realistic motion",
            out_mp4=vid_out,
            tracker=tracker,
            camera_idx=scene_idx,
            timeout_sec=int(config.get("hf_space_timeout_sec", 140)),
        )
        if ai_vid and ai_vid.exists():
            ai_video_budget[0] -= 1
            return ai_vid, True, topic_img

    # 2. Try Pexels / Pixabay HD Stock Videos (if keys configured)
    if config.get("enable_stock_broll", True):
        px = await fetch_pexels_video(stock_query, vid_out, tracker, orientation=orientation)
        if px and px.exists():
            return px, True, topic_img
        pb = await fetch_pixabay_video(stock_query, vid_out, tracker)
        if pb and pb.exists():
            return pb, True, topic_img

        # 3. Zero-Key Unlimited REAL HD Moving Videos from Wikimedia Commons!
        wm_vid = await fetch_wikimedia_video(stock_query, vid_out, tracker)
        if wm_vid and wm_vid.exists():
            return wm_vid, True, topic_img

        # 4. Zero-Key Unlimited REAL 1080p Videos from NASA Video Library!
        nasa_vid = await fetch_nasa_video(stock_query, vid_out, tracker)
        if nasa_vid and nasa_vid.exists():
            return nasa_vid, True, topic_img

    # 5. Fallback to the unique topic photo (guaranteed unique per scene via tracker.used_urls!)
    return topic_img, False, topic_img


# ---------------------------------------------------------------------------
# 4. HD DIFFUSION ANCHOR ASSETS & HD LIP-SYNC ONLY (NO BLURRY 96x96 WAV2LIP!)
# ---------------------------------------------------------------------------

def _resolve_static_asset(url_or_path: str) -> Path | None:
    raw = (url_or_path or "").strip()
    if not raw:
        return None
    if raw.startswith("/static/"):
        candidate = BASE_DIR / "app" / raw.lstrip("/")
        if candidate.exists():
            return candidate
    local_p = Path(raw)
    if local_p.exists():
        return local_p
    return None


async def acquire_anchor_assets(anchor: dict[str, Any], work_dir: Path, tracker: QuotaTracker, image_provider: str) -> tuple[Path, Path | None]:
    work_dir.mkdir(parents=True, exist_ok=True)
    out_jpg = work_dir / "anchor_portrait.jpg"
    out_mp4 = work_dir / "anchor_studio_loop.mp4"

    vid_url = (anchor.get("video_preview_url") or "").strip()
    local_vid = _resolve_static_asset(vid_url)
    if local_vid:
        shutil.copy2(local_vid, out_mp4)
    elif vid_url.startswith("http"):
        try:
            await download_file(vid_url, out_mp4)
        except Exception:
            pass

    portrait_url = (anchor.get("portrait_url") or "").strip()
    local_img = _resolve_static_asset(portrait_url)
    if local_img:
        shutil.copy2(local_img, out_jpg)
    elif portrait_url.startswith("http"):
        try:
            await download_file(portrait_url, out_jpg)
        except Exception:
            pass

    if not out_jpg.exists():
        render_fallback_anchor_plate(
            out_jpg,
            anchor_name=anchor.get("name", "Priya"),
            accent_color=anchor.get("accent_color", "#9333ea"),
        )
    return out_jpg, (out_mp4 if out_mp4.exists() else None)


def generate_hd_talking_anchor_clip(
    *,
    anchor_loop_mp4: Path | None,
    audio_path: Path,
    out_mp4: Path,
    space_id: str,
    tracker: QuotaTracker,
    timeout_sec: int = 160,
) -> Path | None:
    """
    HD Diffusion Lip-Sync ONLY (fffiloni/LatentSync) — NEVER degrades video with blurry 96x96 Wav2Lip!
    If HD lip-sync quota is unavailable, returns None cleanly so the pipeline uses full-screen moving video.
    """
    if tracker.zerogpu_exhausted or not anchor_loop_mp4 or not anchor_loop_mp4.exists():
        return None
    hf_token = os.getenv("HF_TOKEN", "").strip()
    if not hf_token:
        return None

    target_space = (space_id or "fffiloni/LatentSync").strip()
    if target_space == "local_wav2lip_onnx":
        target_space = "fffiloni/LatentSync"

    def _call():
        from gradio_client import handle_file

        cl = _make_gradio_client(target_space, hf_token)
        res = cl.predict(
            input_video_path=handle_file(str(anchor_loop_mp4)),
            input_audio_path=handle_file(str(audio_path)),
            api_name="/generate_lip_sync_video",
        )
        found = _extract_video_path(res)
        if not found or not os.path.exists(found):
            raise RuntimeError("LatentSync returned no video")
        shutil.copy2(found, out_mp4)
        return out_mp4

    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            return pool.submit(_call).result(timeout=timeout_sec)
        except Exception as exc:
            err_s = str(exc)
            if "ZeroGPU" in err_s or "quota" in err_s.lower():
                tracker.zerogpu_exhausted = True
            logger.warning("HD LatentSync Anchor unavailable (%s) — skipping anchor for clean full-screen moving video.", err_s[:160])
            return None
