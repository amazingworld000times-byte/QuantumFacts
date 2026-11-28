from __future__ import annotations

import base64
import logging
import os
import shutil
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from app.worker.graphics import render_fallback_anchor_plate

logger = logging.getLogger("tamil_studio.visual")


async def generate_image_cloudflare_flux(prompt: str, out_path: Path) -> Path:
    """100% Free Cloudflare Workers AI (10,000 free neurons/day, no card required)."""
    account_id = os.getenv("CF_ACCOUNT_ID", "").strip()
    api_token = os.getenv("CF_API_TOKEN", "").strip()
    if not account_id or not api_token:
        raise RuntimeError("CF_ACCOUNT_ID or CF_API_TOKEN not set")

    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    headers = {"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"}
    payload = {"prompt": prompt, "num_steps": 4}

    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        if resp.status_code != 200:
            raise RuntimeError(f"Cloudflare Flux error {resp.status_code}: {resp.text[:250]}")
        ctype = resp.headers.get("content-type", "")
        if "application/json" in ctype:
            b64_img = resp.json().get("result", {}).get("image", "")
            if not b64_img:
                raise RuntimeError("Cloudflare Flux returned empty image field")
            out_path.write_bytes(base64.b64decode(b64_img))
        else:
            out_path.write_bytes(resp.content)
    return out_path


async def generate_image_pollinations(prompt: str, out_path: Path, width: int = 1280, height: int = 720) -> Path:
    """Free zero-key image generation fallback via Pollinations.ai."""
    encoded = quote(prompt[:450])
    url = f"https://image.pollinations.ai/prompt/{encoded}?width={width}&height={height}&nologo=true&model=flux"
    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        resp = await client.get(url)
        if resp.status_code != 200 or len(resp.content) < 5000:
            raise RuntimeError(f"Pollinations error {resp.status_code}")
        out_path.write_bytes(resp.content)
    return out_path


async def download_file(url: str, out_path: Path) -> Path:
    async with httpx.AsyncClient(
        timeout=45.0,
        follow_redirects=True,
        headers={"User-Agent": "TamilAINewsStudio/1.0 (https://github.com/tamil-ai-news-studio; news-bot@localhost) httpx"},
    ) as client:
        resp = await client.get(url)
        if resp.status_code != 200 or len(resp.content) < 2000:
            raise RuntimeError(f"Failed to download {url} ({resp.status_code})")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(resp.content)
    return out_path


async def fetch_pexels_video(query: str, out_path: Path, orientation: str = "landscape") -> Path | None:
    api_key = os.getenv("PEXELS_API_KEY", "").strip()
    if not api_key:
        return None
    url = f"https://api.pexels.com/videos/search?query={quote(query)}&per_page=3&orientation={orientation}"
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(url, headers={"Authorization": api_key})
            if resp.status_code != 200:
                return None
            videos = resp.json().get("videos", [])
            for v in videos:
                files = sorted(
                    v.get("video_files", []),
                    key=lambda f: abs((f.get("width") or 0) - 1280),
                )
                for vf in files:
                    link = vf.get("link")
                    if link and vf.get("file_type") == "video/mp4":
                        return await download_file(link, out_path)
    except Exception as exc:
        logger.debug("Pexels video lookup skipped: %s", exc)
    return None


async def fetch_pixabay_video(query: str, out_path: Path) -> Path | None:
    api_key = os.getenv("PIXABAY_API_KEY", "").strip()
    if not api_key:
        return None
    url = f"https://pixabay.com/api/videos/?key={api_key}&q={quote(query)}&per_page=3"
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                return None
            for hit in resp.json().get("hits", []):
                vids = hit.get("videos", {})
                pick = vids.get("medium") or vids.get("large") or vids.get("small")
                if pick and pick.get("url"):
                    return await download_file(pick["url"], out_path)
    except Exception as exc:
        logger.debug("Pixabay video lookup skipped: %s", exc)
    return None


async def acquire_scene_image(
    prompt: str,
    out_path: Path,
    *,
    image_provider: str = "cloudflare_flux",
    fallback_urls: list[str] | None = None,
    width: int = 1280,
    height: int = 720,
) -> Path | None:
    """Acquire an image using 100% free providers with clean cascading fallback."""
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # 1. Cloudflare Workers AI Free Flux (10k neurons/day)
    if image_provider == "cloudflare_flux":
        try:
            return await generate_image_cloudflare_flux(prompt, out_path)
        except Exception as exc:
            logger.debug("Cloudflare Flux skipped: %s", exc)

    # 2. Pollinations.ai free image generation
    if image_provider in ("cloudflare_flux", "pollinations"):
        try:
            return await generate_image_pollinations(prompt, out_path, width=width, height=height)
        except Exception as exc:
            logger.debug("Pollinations skipped: %s", exc)

    # 3. Wikimedia / RSS public-domain image fallback
    for url in fallback_urls or []:
        try:
            return await download_file(url, out_path)
        except Exception:
            continue

    return None


async def acquire_anchor_portrait(anchor: dict[str, Any], out_path: Path, image_provider: str) -> Path:
    """Load custom anchor portrait (local/URL) or generate one with free AI image API."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    portrait_url = (anchor.get("portrait_url") or "").strip()

    if portrait_url:
        local_candidate = Path(portrait_url)
        if local_candidate.exists():
            shutil.copy2(local_candidate, out_path)
            return out_path
        if portrait_url.startswith("http"):
            try:
                return await download_file(portrait_url, out_path)
            except Exception as exc:
                logger.warning("Could not download anchor portrait URL (%s): %s", portrait_url, exc)

    prompt = anchor.get("portrait_prompt") or (
        "Photorealistic broadcast portrait of a young South Indian Tamil woman TV news anchor in a modern studio"
    )
    img = await acquire_scene_image(prompt, out_path, image_provider=image_provider, width=1024, height=1024)
    if img and img.exists():
        return img

    return render_fallback_anchor_plate(
        out_path,
        anchor_name=anchor.get("name", "Priya AI"),
        accent_color=anchor.get("accent_color", "#9333ea"),
    )


def _extract_video_path_from_gradio_result(result: Any) -> str | None:
    if isinstance(result, str) and os.path.exists(result):
        return result
    if isinstance(result, dict):
        for k in ("video", "path", "url"):
            v = result.get(k)
            if isinstance(v, str) and (os.path.exists(v) or v.startswith("http")):
                return v
    if isinstance(result, (list, tuple)):
        for item in result:
            found = _extract_video_path_from_gradio_result(item)
            if found:
                return found
    return None


def _sync_call_hf_talking_head(
    space_id: str,
    api_name: str,
    portrait_path: Path,
    audio_path: Path,
    out_mp4: Path,
) -> Path:
    from gradio_client import Client, handle_file

    hf_token = os.getenv("HF_TOKEN", "").strip() or None
    client = Client(space_id, hf_token=hf_token)

    # Try explicit api_name first; otherwise inspect endpoints for an image/video + audio signature
    endpoints = [api_name] if api_name else ["/inference", "/generate", "/predict", "/run"]
    last_err: Exception | None = None
    for ep in endpoints:
        try:
            res = client.predict(handle_file(str(portrait_path)), handle_file(str(audio_path)), api_name=ep)
            found = _extract_video_path_from_gradio_result(res)
            if found and os.path.exists(found):
                shutil.copy2(found, out_mp4)
                return out_mp4
        except Exception as exc:
            last_err = exc
            continue
    raise RuntimeError(f"HF Talking-Head Space '{space_id}' did not return a video clip: {last_err}")


def _sync_call_hf_short_video(
    space_id: str,
    api_name: str,
    prompt: str,
    out_mp4: Path,
) -> Path:
    from gradio_client import Client

    hf_token = os.getenv("HF_TOKEN", "").strip() or None
    client = Client(space_id, hf_token=hf_token)

    endpoints = [api_name] if api_name else ["/text_to_video", "/generate", "/predict"]
    last_err: Exception | None = None
    for ep in endpoints:
        try:
            res = client.predict(prompt, api_name=ep)
            found = _extract_video_path_from_gradio_result(res)
            if found and os.path.exists(found):
                shutil.copy2(found, out_mp4)
                return out_mp4
        except Exception as exc:
            last_err = exc
            continue
    raise RuntimeError(f"HF Video Space '{space_id}' did not return a video clip: {last_err}")


def generate_hf_talking_head_clip(
    *,
    space_id: str,
    api_name: str,
    portrait_path: Path,
    audio_path: Path,
    out_mp4: Path,
    timeout_sec: int = 180,
) -> Path | None:
    """Invoke a Free Hugging Face Space for talking-head lip-sync; returns None cleanly if busy/unavailable."""
    if not space_id.strip():
        return None
    if not os.getenv("HF_TOKEN", "").strip():
        logger.info("HF_TOKEN not set; skipping Hugging Face Space talking-head call (will use animated studio fallback).")
        return None

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(_sync_call_hf_talking_head, space_id, api_name, portrait_path, audio_path, out_mp4)
        try:
            return fut.result(timeout=timeout_sec)
        except FuturesTimeout:
            logger.warning("HF Talking-Head Space '%s' timed out after %ss; falling back to animated studio presenter.", space_id, timeout_sec)
            return None
        except Exception as exc:
            logger.warning("HF Talking-Head Space '%s' unavailable (%s); falling back to animated studio presenter.", space_id, exc)
            return None


def generate_hf_broll_video_clip(
    *,
    space_id: str,
    api_name: str,
    prompt: str,
    out_mp4: Path,
    timeout_sec: int = 180,
) -> Path | None:
    """Invoke a Free Hugging Face Space (e.g. LTX-Video / Wan) for a short AI B-roll clip; returns None if busy."""
    if not space_id.strip() or not os.getenv("HF_TOKEN", "").strip():
        return None
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(_sync_call_hf_short_video, space_id, api_name, prompt, out_mp4)
        try:
            return fut.result(timeout=timeout_sec)
        except FuturesTimeout:
            logger.warning("HF Video Space '%s' timed out after %ss; falling back to stock/Ken Burns.", space_id, timeout_sec)
            return None
        except Exception as exc:
            logger.warning("HF Video Space '%s' unavailable (%s); falling back to stock/Ken Burns.", space_id, exc)
            return None
