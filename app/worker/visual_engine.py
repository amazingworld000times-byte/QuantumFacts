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

from app.config import BASE_DIR
from app.worker.graphics import render_fallback_anchor_plate

logger = logging.getLogger("tamil_studio.visual")

CLOUDFLARE_IMAGE_MODELS = [
    "@cf/leonardo/lucid-origin",
    "@cf/leonardo/phoenix-1.0",
    "@cf/black-forest-labs/flux-1-schnell",
]


def _make_gradio_client(space_id: str, hf_token: str | None):
    from gradio_client import Client

    try:
        return Client(space_id, token=hf_token, verbose=False)
    except TypeError:
        return Client(space_id, hf_token=hf_token, verbose=False)


async def generate_image_cloudflare(prompt: str, out_path: Path, width: int = 1280, height: int = 720) -> Path:
    """100% Free Cloudflare Workers AI cascade: Leonardo Lucid Origin -> Phoenix 1.0 -> FLUX Schnell."""
    account_id = os.getenv("CF_ACCOUNT_ID", "").strip()
    api_token = os.getenv("CF_API_TOKEN", "").strip()
    if not account_id or not api_token:
        raise RuntimeError("CF_ACCOUNT_ID or CF_API_TOKEN not set")

    headers = {"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"}
    last_err: Exception | None = None
    async with httpx.AsyncClient(timeout=65.0) as client:
        for mdl in CLOUDFLARE_IMAGE_MODELS:
            url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{mdl}"
            payload: dict[str, Any] = {"prompt": prompt}
            if "lucid-origin" in mdl:
                payload["width"] = width
                payload["height"] = height
            try:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code != 200:
                    last_err = RuntimeError(f"Cloudflare {mdl} HTTP {resp.status_code}: {resp.text[:160]}")
                    continue
                ctype = resp.headers.get("content-type", "")
                if "application/json" in ctype:
                    b64_img = resp.json().get("result", {}).get("image", "")
                    if not b64_img:
                        continue
                    out_path.write_bytes(base64.b64decode(b64_img))
                else:
                    out_path.write_bytes(resp.content)
                logger.info("Generated photorealistic image via Cloudflare %s", mdl)
                return out_path
            except Exception as exc:
                last_err = exc
    raise RuntimeError(f"Cloudflare image generation failed: {last_err}")


def _sync_generate_image_hf_flux(prompt: str, out_path: Path, width: int = 1280, height: int = 720) -> Path:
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
        raise RuntimeError("HF FLUX.1-schnell returned no file")
    shutil.copy2(str(img_path), out_path)
    return out_path


def generate_image_hf_flux_space(prompt: str, out_path: Path, width: int = 1280, height: int = 720, timeout_sec: int = 75) -> Path:
    """100% Free Hugging Face FLUX.1-schnell Space fallback when Cloudflare daily neurons reach limit."""
    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(_sync_generate_image_hf_flux, prompt, out_path, width, height)
        return fut.result(timeout=timeout_sec)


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
    image_provider: str = "cloudflare_lucid",
    fallback_urls: list[str] | None = None,
    width: int = 1280,
    height: int = 720,
) -> Path | None:
    """Acquire photorealistic 16:9 image using 100% free providers with multi-tier fallback."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    enhanced_prompt = (
        f"{prompt}, photorealistic 4k broadcast documentary cinematography, rich lighting, ultra sharp, no text, no watermark"
    )

    # 1. Cloudflare Workers AI (Leonardo Lucid Origin -> Phoenix 1.0 -> FLUX Schnell)
    if image_provider in ("cloudflare_lucid", "cloudflare_flux"):
        try:
            return await generate_image_cloudflare(enhanced_prompt, out_path, width=width, height=height)
        except Exception as exc:
            logger.debug("Cloudflare image cascade skipped: %s", exc)

    # 2. Hugging Face Free FLUX.1-schnell Space
    if image_provider in ("cloudflare_lucid", "cloudflare_flux", "hf_flux", "pollinations"):
        try:
            return generate_image_hf_flux_space(enhanced_prompt, out_path, width=width, height=height)
        except Exception as exc:
            logger.debug("HF FLUX Space skipped: %s", exc)

    # 3. Wikimedia / RSS public-domain real image fallback
    for url in fallback_urls or []:
        try:
            return await download_file(url, out_path)
        except Exception:
            continue

    return None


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


async def acquire_anchor_assets(anchor: dict[str, Any], work_dir: Path, image_provider: str) -> tuple[Path, Path | None]:
    """
    Returns (anchor_portrait_jpg, anchor_animated_loop_mp4_or_None).
    Built-in anchors already ship with HD Leonardo portraits + real Wan 2.2 animated studio loops in app/static/anchors/!
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    out_jpg = work_dir / "anchor_portrait.jpg"
    out_mp4 = work_dir / "anchor_studio_loop.mp4"

    # 1. Check bundled or uploaded animated studio video loop first
    vid_url = (anchor.get("video_preview_url") or "").strip()
    local_vid = _resolve_static_asset(vid_url)
    if local_vid:
        shutil.copy2(local_vid, out_mp4)
    elif vid_url.startswith("http"):
        try:
            await download_file(vid_url, out_mp4)
        except Exception as exc:
            logger.warning("Could not download anchor loop video (%s): %s", vid_url, exc)

    # 2. Check bundled or uploaded HD portrait image
    portrait_url = (anchor.get("portrait_url") or "").strip()
    local_img = _resolve_static_asset(portrait_url)
    if local_img:
        shutil.copy2(local_img, out_jpg)
    elif portrait_url.startswith("http"):
        try:
            await download_file(portrait_url, out_jpg)
        except Exception as exc:
            logger.warning("Could not download anchor portrait URL (%s): %s", portrait_url, exc)

    if not out_jpg.exists():
        prompt = anchor.get("portrait_prompt") or (
            "Ultra-photorealistic 4K television news broadcast portrait of a graceful young South Indian Tamil female anchor in a modern TV studio"
        )
        img = await acquire_scene_image(prompt, out_jpg, image_provider=image_provider, width=1280, height=720)
        if not img or not out_jpg.exists():
            render_fallback_anchor_plate(
                out_jpg,
                anchor_name=anchor.get("name", "Priya"),
                accent_color=anchor.get("accent_color", "#9333ea"),
            )

    # 3. If custom anchor has no animated loop yet, animate it once with Wan 2.2 Free Space!
    if not out_mp4.exists() and os.getenv("HF_TOKEN", "").strip():
        animated = generate_hf_i2v_clip(
            space_id="zerogpu-aoti/wan2-2-fp8da-aoti-faster",
            image_path=out_jpg,
            prompt="A graceful Tamil female TV news anchor at her studio desk, natural gentle blinking, warm smile, subtle breathing and slight head movement, static broadcast tripod camera",
            out_mp4=out_mp4,
            duration_seconds=4.0,
            timeout_sec=150,
        )
        if not animated:
            out_mp4 = None

    return out_jpg, (out_mp4 if out_mp4 and out_mp4.exists() else None)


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


def _sync_call_wan22_i2v(space_id: str, image_path: Path, prompt: str, duration_seconds: float, out_mp4: Path) -> Path:
    from gradio_client import handle_file

    hf_token = os.getenv("HF_TOKEN", "").strip() or None
    cl = _make_gradio_client(space_id, hf_token)
    res = cl.predict(
        input_image=handle_file(str(image_path)),
        prompt=prompt,
        steps=6,
        negative_prompt="blurry, distorted, static, low quality, text, watermark, bad anatomy, extra fingers",
        duration_seconds=float(max(2.0, min(5.0, duration_seconds))),
        guidance_scale=1.0,
        guidance_scale_2=1.0,
        seed=42,
        randomize_seed=True,
        api_name="/generate_video",
    )
    found = _extract_video_path_from_gradio_result(res)
    if not found or not os.path.exists(found):
        raise RuntimeError(f"Wan 2.2 Space '{space_id}' returned no video")
    shutil.copy2(found, out_mp4)
    return out_mp4


def _sync_call_ltx_distilled(image_path: Path | None, prompt: str, out_mp4: Path) -> Path:
    from gradio_client import handle_file

    hf_token = os.getenv("HF_TOKEN", "").strip() or None
    cl = _make_gradio_client("Lightricks/ltx-video-distilled", hf_token)
    if image_path and image_path.exists():
        res = cl.predict(
            prompt=prompt,
            negative_prompt="worst quality, inconsistent motion, blurry, jittery, distorted, text, watermark",
            input_image_filepath=handle_file(str(image_path)),
            input_video_filepath=None,
            height_ui=512,
            width_ui=768,
            mode="image-to-video",
            duration_ui=3,
            ui_frames_to_use=9,
            seed_ui=42,
            randomize_seed=True,
            ui_guidance_scale=1,
            improve_texture_flag=True,
            api_name="/image_to_video",
        )
    else:
        res = cl.predict(
            prompt=prompt,
            negative_prompt="worst quality, inconsistent motion, blurry, jittery, distorted, text, watermark",
            input_image_filepath=None,
            input_video_filepath=None,
            height_ui=512,
            width_ui=768,
            mode="text-to-video",
            duration_ui=3,
            ui_frames_to_use=9,
            seed_ui=42,
            randomize_seed=True,
            ui_guidance_scale=1,
            improve_texture_flag=True,
            api_name="/text_to_video",
        )
    found = _extract_video_path_from_gradio_result(res)
    if not found or not os.path.exists(found):
        raise RuntimeError("LTX-Video distilled returned no video")
    shutil.copy2(found, out_mp4)
    return out_mp4


def generate_hf_i2v_clip(
    *,
    space_id: str,
    image_path: Path | None,
    prompt: str,
    out_mp4: Path,
    duration_seconds: float = 4.0,
    timeout_sec: int = 180,
) -> Path | None:
    """Turn a photorealistic scene image into a real moving 4s cinematic video clip via Free HF ZeroGPU Spaces."""
    if not os.getenv("HF_TOKEN", "").strip():
        return None
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    primary = (space_id or "zerogpu-aoti/wan2-2-fp8da-aoti-faster").strip()

    # 1. Primary: Wan 2.2 Image-to-Video (fast ~45s ZeroGPU, 3.9K likes!)
    if image_path and image_path.exists() and "wan" in primary.lower():
        with ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(_sync_call_wan22_i2v, primary, image_path, prompt, duration_seconds, out_mp4)
            try:
                res = fut.result(timeout=timeout_sec)
                logger.info("Generated real cinematic AI B-roll via %s", primary)
                return res
            except Exception as exc:
                logger.warning("Primary HF Video Space '%s' skipped (%s); trying Lightricks/ltx-video-distilled...", primary, exc)

    # 2. Backup: Official Lightricks/ltx-video-distilled
    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(_sync_call_ltx_distilled, image_path, prompt, out_mp4)
        try:
            res = fut.result(timeout=timeout_sec)
            logger.info("Generated real cinematic AI B-roll via Lightricks/ltx-video-distilled")
            return res
        except FuturesTimeout:
            logger.warning("HF Video Space timed out after %ss; falling back to dynamic Ken Burns.", timeout_sec)
            return None
        except Exception as exc:
            logger.warning("HF Video Space unavailable (%s); falling back to dynamic Ken Burns.", exc)
            return None


def generate_talking_anchor_clip(
    *,
    anchor_portrait: Path,
    anchor_loop_mp4: Path | None,
    audio_path: Path,
    out_mp4: Path,
    engine_choice: str = "local_wav2lip_onnx",
    timeout_sec: int = 180,
) -> Path | None:
    """
    Generate real lip-synced AI Tamil news anchor video clip:
    1. Unlimited local CPU Wav2Lip-GAN ONNX on our real Wan 2.2 animated studio loop (ZERO ZeroGPU quota failures!)
    2. Optional external HF Space if explicitly chosen, with automatic failover to local Wav2Lip ONNX
    3. Final fallback: return the animated Wan 2.2 studio loop itself (still blinking & moving naturally!)
    """
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    choice = (engine_choice or "local_wav2lip_onnx").strip()

    # If user explicitly chose a custom HF Space (e.g., fffiloni/LatentSync), try it first
    if choice and choice != "local_wav2lip_onnx" and os.getenv("HF_TOKEN", "").strip():
        try:
            from gradio_client import handle_file

            cl = _make_gradio_client(choice, os.getenv("HF_TOKEN", "").strip())
            if "latentsync" in choice.lower() and anchor_loop_mp4 and anchor_loop_mp4.exists():
                res = cl.predict(
                    input_video_path=handle_file(str(anchor_loop_mp4)),
                    input_audio_path=handle_file(str(audio_path)),
                    api_name="/generate_lip_sync_video",
                )
                found = _extract_video_path_from_gradio_result(res)
                if found and os.path.exists(found):
                    shutil.copy2(found, out_mp4)
                    return out_mp4
        except Exception as exc:
            logger.warning("HF LipSync Space '%s' unavailable (%s); using unlimited local Wav2Lip-GAN ONNX!", choice, exc)

    # Primary Unlimited Free Engine: Local CPU Wav2Lip-GAN ONNX on Wan 2.2 animated studio loop!
    source_video = anchor_loop_mp4
    if not source_video or not source_video.exists():
        # Convert portrait into a gentle 4s studio clip so Wav2Lip can still lip-sync it cleanly
        import subprocess

        source_video = out_mp4.with_suffix(".base.mp4")
        subprocess.run(
            [
                "ffmpeg", "-y", "-loop", "1", "-t", "4", "-i", str(anchor_portrait),
                "-vf", "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,fps=25",
                "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                str(source_video),
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )

    try:
        from app.worker.lipsync_cpu import lipsync_anchor_video_cpu

        return lipsync_anchor_video_cpu(
            anchor_loop_mp4=source_video,
            audio_path=audio_path,
            out_mp4=out_mp4,
            fps=25,
        )
    except Exception as exc:
        logger.warning("Local Wav2Lip-GAN ONNX failed (%s); falling back to animated studio loop.", exc)
        if anchor_loop_mp4 and anchor_loop_mp4.exists():
            return anchor_loop_mp4
        return None
