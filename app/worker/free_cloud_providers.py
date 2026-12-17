from __future__ import annotations

import asyncio
import base64
import logging
import os
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger("tamil_studio.free_cloud")

UA_HEADER = {
    "User-Agent": "QuantumFactsStudio/14.0 (https://quantumfacts.ddnsfree.com) httpx"
}


def is_nvidia_nim_configured() -> bool:
    return bool(os.getenv("NVIDIA_API_KEY", "").strip())


def is_modelscope_configured() -> bool:
    return bool(os.getenv("MODELSCOPE_API_TOKEN", "").strip())


def is_siliconflow_configured() -> bool:
    return bool(os.getenv("SILICONFLOW_API_KEY", "").strip())


def _img_to_data_uri(img_path: Path) -> str:
    raw = img_path.read_bytes()
    ext = img_path.suffix.lower().lstrip(".")
    mime = "image/png" if ext == "png" else "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


async def _download_asset(url: str, out_path: Path, max_mb: int = 60) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True, headers=UA_HEADER) as client:
        async with client.stream("GET", url) as resp:
            if resp.status_code != 200:
                raise RuntimeError(f"Download HTTP {resp.status_code}")
            total = 0
            with open(out_path, "wb") as fh:
                async for chunk in resp.aiter_bytes(131072):
                    total += len(chunk)
                    if total > max_mb * 1024 * 1024:
                        raise RuntimeError("Asset exceeds size limit")
                    fh.write(chunk)
    return out_path


# =============================================================================
# 1. NVIDIA NIM (build.nvidia.com — Free Developer Tier, No Credit Card!)
# =============================================================================

async def generate_image_nvidia_nim(
    prompt: str,
    out_path: Path,
    tracker: Any,
    *,
    width: int = 1024,
    height: int = 1024,
) -> Path | None:
    """Free NVIDIA NIM FLUX.1-schnell / FLUX.1-dev image generation (RPM rate-limited, no credit card)."""
    api_key = os.getenv("NVIDIA_API_KEY", "").strip()
    if not api_key or getattr(tracker, "nvidia_exhausted", False):
        return None

    from app.worker.visual_engine import validate_realistic_image_local

    # Keep dimensions inside NIM's clean supported aspect buckets (max 1024)
    w, h = (1024, 576) if width > height else ((576, 1024) if height > width else (1024, 1024))
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    endpoints = [
        (
            "https://ai.api.nvidia.com/v1/genai/black-forest-labs/flux.1-schnell",
            {"prompt": prompt[:950], "width": w, "height": h, "seed": 0, "steps": 4},
        ),
        (
            "https://ai.api.nvidia.com/v1/genai/black-forest-labs/flux.1-dev",
            {"prompt": prompt[:950], "mode": "base", "cfg_scale": 3.5, "width": w, "height": h, "seed": 0, "steps": 28},
        ),
    ]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(timeout=75.0) as client:
        for url, payload in endpoints:
            try:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code in (401, 402, 403):
                    tracker.nvidia_exhausted = True
                    logger.warning("NVIDIA NIM auth/quota unavailable (HTTP %d)", resp.status_code)
                    return None
                if resp.status_code == 429:
                    logger.warning("NVIDIA NIM rate-limited (HTTP 429); trying next provider")
                    return None
                if resp.status_code != 200:
                    continue
                data = resp.json()
                b64 = ""
                if isinstance(data.get("artifacts"), list) and data["artifacts"]:
                    b64 = str(data["artifacts"][0].get("base64") or "")
                elif data.get("image"):
                    b64 = str(data["image"])
                elif isinstance(data.get("data"), list) and data["data"]:
                    b64 = str(data["data"][0].get("b64_json") or "")
                if not b64:
                    continue
                if "," in b64[:60]:
                    b64 = b64.split(",", 1)[1]
                out_path.write_bytes(base64.b64decode(b64))
                ok, _ = validate_realistic_image_local(out_path)
                if ok:
                    logger.info("Generated 4K frame via NVIDIA NIM (%s, %dx%d)!", url.rsplit("/", 1)[-1], w, h)
                    return out_path
                out_path.unlink(missing_ok=True)
            except Exception as exc:
                logger.debug("NVIDIA NIM image candidate skipped (%s)", exc)
    return None


async def animate_video_nvidia_nim(
    image_path: Path,
    prompt: str,
    out_mp4: Path,
    tracker: Any,
    *,
    orientation: str = "portrait",
) -> Path | None:
    """Free NVIDIA NIM Video Generation (Stable Video Diffusion I2V / Cosmos3-Nano) — no credit card!"""
    api_key = os.getenv("NVIDIA_API_KEY", "").strip()
    if not api_key or getattr(tracker, "nvidia_exhausted", False) or not image_path.exists():
        return None

    from app.worker.visual_engine import validate_real_video_local

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    img_uri = _img_to_data_uri(image_path)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    res_token = "480_16_9" if orientation == "landscape" else "480_9_16"

    candidates = [
        (
            "NVIDIA NIM / Cosmos3-Nano I2V",
            "https://ai.api.nvidia.com/v1/cosmos/nvidia/cosmos3-nano",
            {
                "model_mode": "image2video",
                "prompt": f"Smooth 3D cutaway engineering and cinema motion, zero text: {prompt[:260]}",
                "image": img_uri,
                "num_inference_steps": 28,
                "guidance_scale": 5.5,
                "fps": 24,
                "resolution": res_token,
                "num_frames": 49,
            },
        ),
        (
            "NVIDIA NIM / Stable Video Diffusion",
            "https://ai.api.nvidia.com/v1/genai/stabilityai/stable-video-diffusion",
            {
                "image": img_uri,
                "cfg_scale": 2.5,
                "steps": 25,
                "seed": 42,
            },
        ),
    ]

    async with httpx.AsyncClient(timeout=150.0) as client:
        for lbl, url, payload in candidates:
            try:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code in (401, 402, 403):
                    tracker.nvidia_exhausted = True
                    return None
                if resp.status_code != 200:
                    continue
                data = resp.json()
                b64_vid = str(data.get("b64_video") or data.get("video") or "")
                if not b64_vid and isinstance(data.get("artifacts"), list) and data["artifacts"]:
                    b64_vid = str(data["artifacts"][0].get("base64") or "")
                if not b64_vid:
                    continue
                if "," in b64_vid[:60]:
                    b64_vid = b64_vid.split(",", 1)[1]
                out_mp4.write_bytes(base64.b64decode(b64_vid))
                ok, reason = validate_real_video_local(out_mp4, min_width=400, min_dur=1.2)
                if ok:
                    tracker.animated_clips_count = getattr(tracker, "animated_clips_count", 0) + 1
                    logger.info("Animated real video clip via %s (%s)!", lbl, reason)
                    return out_mp4
                out_mp4.unlink(missing_ok=True)
            except Exception as exc:
                logger.debug("%s skipped (%s)", lbl, exc)
    return None


# =============================================================================
# 2. MODELSCOPE (modelscope.ai — Daily Free Alibaba Inference Quota, No Card!)
# =============================================================================

async def generate_image_modelscope(
    prompt: str,
    out_path: Path,
    tracker: Any,
    *,
    width: int = 768,
    height: int = 1344,
) -> Path | None:
    """Free ModelScope daily inference image generator (Qwen-Image / FLUX async task API)."""
    token = os.getenv("MODELSCOPE_API_TOKEN", "").strip()
    if not token or getattr(tracker, "modelscope_exhausted", False):
        return None

    from app.worker.visual_engine import validate_realistic_image_local

    base_url = os.getenv("MODELSCOPE_BASE_URL", "https://api-inference.modelscope.cn").rstrip("/")
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    size_str = f"{width}x{height}"
    models = ["Qwen/Qwen-Image", "MusePublic/489_ckpt_FLUX_1"]

    async with httpx.AsyncClient(timeout=45.0) as client:
        for mdl in models:
            try:
                sub = await client.post(
                    f"{base_url}/v1/images/generations",
                    headers={**headers, "X-ModelScope-Async-Mode": "true"},
                    json={"model": mdl, "prompt": prompt[:950], "size": size_str},
                )
                if sub.status_code in (401, 403):
                    tracker.modelscope_exhausted = True
                    return None
                if sub.status_code == 429:
                    tracker.modelscope_exhausted = True
                    return None
                if sub.status_code not in (200, 202):
                    continue
                sdata = sub.json()
                # Handle sync immediate response OR async task_id polling
                img_url = ""
                if isinstance(sdata.get("images"), list) and sdata["images"]:
                    img_url = str(sdata["images"][0].get("url") or "")
                elif sdata.get("task_id"):
                    tid = str(sdata["task_id"])
                    for _ in range(30):
                        await asyncio.sleep(3)
                        poll = await client.get(
                            f"{base_url}/v1/tasks/{tid}",
                            headers={**headers, "X-ModelScope-Task-Type": "image_generation"},
                        )
                        if poll.status_code != 200:
                            continue
                        pdata = poll.json()
                        st = str(pdata.get("task_status") or pdata.get("status") or "").upper()
                        if st == "SUCCEED":
                            outs = pdata.get("output_images") or pdata.get("images") or []
                            if outs:
                                img_url = outs[0] if isinstance(outs[0], str) else str(outs[0].get("url") or "")
                            break
                        if st in ("FAILED", "CANCELED", "CANCELLED"):
                            break
                if img_url:
                    await _download_asset(img_url, out_path, max_mb=20)
                    ok, _ = validate_realistic_image_local(out_path)
                    if ok:
                        logger.info("Generated 4K frame via ModelScope (%s, %s)!", mdl, size_str)
                        return out_path
                    out_path.unlink(missing_ok=True)
            except Exception as exc:
                logger.debug("ModelScope %s skipped (%s)", mdl, exc)
    return None


# =============================================================================
# 3. SILICONFLOW (cloud.siliconflow.com — Free Starter Credits, Wan2.2 + FLUX!)
# =============================================================================

async def generate_image_siliconflow(
    prompt: str,
    out_path: Path,
    tracker: Any,
    *,
    width: int = 768,
    height: int = 1344,
) -> Path | None:
    """Free SiliconFlow FLUX.1-schnell image generation (OpenAI-compatible REST)."""
    api_key = os.getenv("SILICONFLOW_API_KEY", "").strip()
    if not api_key or getattr(tracker, "siliconflow_exhausted", False):
        return None

    from app.worker.visual_engine import validate_realistic_image_local

    base_url = os.getenv("SILICONFLOW_BASE_URL", "https://api.siliconflow.com").rstrip("/")
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    size_str = "1024x576" if width > height else "576x1024"
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f"{base_url}/v1/images/generations",
                headers=headers,
                json={
                    "model": "black-forest-labs/FLUX.1-schnell",
                    "prompt": prompt[:950],
                    "image_size": size_str,
                    "num_inference_steps": 4,
                },
            )
            if resp.status_code in (401, 402, 403, 429):
                tracker.siliconflow_exhausted = True
                return None
            if resp.status_code != 200:
                return None
            imgs = resp.json().get("images") or resp.json().get("data") or []
            if imgs and imgs[0].get("url"):
                await _download_asset(str(imgs[0]["url"]), out_path, max_mb=20)
                ok, _ = validate_realistic_image_local(out_path)
                if ok:
                    logger.info("Generated 4K frame via SiliconFlow FLUX.1-schnell (%s)!", size_str)
                    return out_path
                out_path.unlink(missing_ok=True)
    except Exception as exc:
        logger.debug("SiliconFlow image skipped (%s)", exc)
    return None


async def animate_video_siliconflow(
    image_path: Path,
    prompt: str,
    out_mp4: Path,
    tracker: Any,
    *,
    orientation: str = "portrait",
) -> Path | None:
    """Free SiliconFlow Wan2.2-I2V-A14B / Wan2.1-I2V async REST video generator."""
    api_key = os.getenv("SILICONFLOW_API_KEY", "").strip()
    if not api_key or getattr(tracker, "siliconflow_exhausted", False) or not image_path.exists():
        return None

    from app.worker.visual_engine import validate_real_video_local

    base_url = os.getenv("SILICONFLOW_BASE_URL", "https://api.siliconflow.com").rstrip("/")
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    img_uri = _img_to_data_uri(image_path)
    img_size = "1280x720" if orientation == "landscape" else "720x1280"
    models = ["Wan-AI/Wan2.2-I2V-A14B", "Wan-AI/Wan2.1-I2V-14B-720P"]

    async with httpx.AsyncClient(timeout=45.0) as client:
        for mdl in models:
            try:
                sub = await client.post(
                    f"{base_url}/v1/video/submit",
                    headers=headers,
                    json={
                        "model": mdl,
                        "prompt": f"Smooth 3D cutaway & cinema live motion, zero text: {prompt[:280]}",
                        "image": img_uri,
                        "image_size": img_size,
                        "seed": 42,
                    },
                )
                if sub.status_code in (401, 402, 403):
                    tracker.siliconflow_exhausted = True
                    return None
                if sub.status_code != 200:
                    continue
                req_id = str(sub.json().get("requestId") or "")
                if not req_id:
                    continue
                for _ in range(36):
                    await asyncio.sleep(5)
                    st_resp = await client.post(
                        f"{base_url}/v1/video/status",
                        headers=headers,
                        json={"requestId": req_id},
                    )
                    if st_resp.status_code != 200:
                        continue
                    sdata = st_resp.json()
                    status_low = str(sdata.get("status") or "").lower()
                    if status_low in ("succeed", "succeeded", "completed"):
                        vid_url = ""
                        results = sdata.get("results") or {}
                        if isinstance(results.get("videos"), list) and results["videos"]:
                            vid_url = str(results["videos"][0].get("url") or "")
                        elif isinstance(sdata.get("output"), dict):
                            vid_url = str(sdata["output"].get("url") or "")
                        if vid_url:
                            await _download_asset(vid_url, out_mp4, max_mb=60)
                            ok, reason = validate_real_video_local(out_mp4, min_width=400, min_dur=1.2)
                            if ok:
                                tracker.animated_clips_count = getattr(tracker, "animated_clips_count", 0) + 1
                                logger.info("Animated real video via SiliconFlow %s (%s)!", mdl, reason)
                                return out_mp4
                            out_mp4.unlink(missing_ok=True)
                        break
                    if status_low in ("failed", "error", "canceled", "cancelled"):
                        break
            except Exception as exc:
                logger.debug("SiliconFlow video %s skipped (%s)", mdl, exc)
    return None
