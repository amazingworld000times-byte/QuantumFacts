import base64
import io
import os
import tempfile
import time
from typing import Any

import modal

MODEL_ID = "Wan-AI/Wan2.2-TI2V-5B-Diffusers"
CACHE_DIR = "/cache/huggingface"

# Persistent volume caches Wan 2.2 TI2V-5B weights forever (no re-download after 1st run!)
hf_cache_vol = modal.Volume.from_name("quantumfacts-wan22-cache", create_if_missing=True)

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg", "git")
    .pip_install(
        "torch==2.6.0",
        "torchvision==0.21.0",
        index_url="https://download.pytorch.org/whl/cu124",
    )
    .pip_install(
        "diffusers>=0.35.0",
        "transformers>=4.49.0",
        "accelerate>=1.3.0",
        "sentencepiece>=0.2.0",
        "ftfy>=6.2.0",
        "imageio>=2.36.0",
        "imageio-ffmpeg>=0.5.1",
        "Pillow>=10.4.0",
        "numpy>=1.26.0",
        "hf-transfer>=0.1.9",
        "fastapi[standard]>=0.115.0",
    )
    .env(
        {
            "HF_HOME": CACHE_DIR,
            "HF_HUB_CACHE": f"{CACHE_DIR}/hub",
            "HF_HUB_ENABLE_HF_TRANSFER": "1",
        }
    )
)

app = modal.App("quantumfacts-wan22-video", image=image)


@app.cls(
    gpu="L4",
    volumes={"/cache": hf_cache_vol},
    secrets=[modal.Secret.from_name("quantumfacts-video-secret")],
    scaledown_window=90,  # Stays warm across consecutive scenes, then scales to $0/sec!
    timeout=600,
    startup_timeout=600,
    max_containers=2,
)
class Wan22VideoEngine:
    @modal.enter()
    def load_model(self) -> None:
        import torch
        from diffusers import AutoencoderKLWan, WanImageToVideoPipeline

        t0 = time.time()
        print(f"[Modal/Wan2.2] Loading {MODEL_ID} onto L4 24GB GPU (cache={CACHE_DIR})...")
        vae = AutoencoderKLWan.from_pretrained(
            MODEL_ID,
            subfolder="vae",
            torch_dtype=torch.float32,
        )
        self.pipe = WanImageToVideoPipeline.from_pretrained(
            MODEL_ID,
            vae=vae,
            torch_dtype=torch.bfloat16,
        )
        # 24GB VRAM safety: CPU offload moves T5 text encoder out of VRAM before DiT denoising
        self.pipe.enable_model_cpu_offload()
        if hasattr(self.pipe.vae, "enable_tiling"):
            self.pipe.vae.enable_tiling()
        hf_cache_vol.commit()
        print(f"[Modal/Wan2.2] Model loaded and ready on L4 GPU in {time.time() - t0:.1f}s!")

    def _generate_mp4_bytes(self, payload: dict[str, Any]) -> bytes:
        import numpy as np
        import torch
        from diffusers.utils import export_to_video
        from PIL import Image, ImageOps

        prompt = str(payload.get("prompt") or "Realistic live-action cinematic motion, natural human expressions").strip()
        negative_prompt = str(
            payload.get("negative_prompt")
            or (
                "static, still picture, frozen face, worst quality, low quality, blurry, jitter, flicker, "
                "distorted face, deformed hands, extra fingers, cartoon, anime, text, watermark, subtitles"
            )
        ).strip()
        orientation = str(payload.get("orientation") or "landscape").strip().lower()
        num_frames = int(payload.get("num_frames") or 73)
        # Wan 2.2 requires num_frames = 4k + 1 (e.g. 49, 61, 73, 81)
        num_frames = max(25, min(97, ((num_frames - 1) // 4) * 4 + 1))
        steps = max(12, min(40, int(payload.get("num_inference_steps") or 24)))
        guidance = float(payload.get("guidance_scale") or 5.0)
        seed = int(payload.get("seed") or int(time.time()) % 2147483647)

        image_b64 = str(payload.get("image_b64") or "").strip()
        if not image_b64:
            raise ValueError("image_b64 is required for Image-to-Video generation.")

        raw_img = base64.b64decode(image_b64)
        pil_img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw_img))).convert("RGB")

        # Snap cleanly to Wan 2.2 VAE + patch_size multiples (typically 32px)
        mod_value = int(self.pipe.vae_scale_factor_spatial * self.pipe.transformer.config.patch_size[1])
        if orientation == "portrait":
            target_w, target_h = 480, 832
        else:
            target_w, target_h = 832, 480
        width = max(mod_value * 8, (target_w // mod_value) * mod_value)
        height = max(mod_value * 8, (target_h // mod_value) * mod_value)
        pil_img = ImageOps.fit(pil_img, (width, height), Image.Resampling.LANCZOS)

        t0 = time.time()
        gen = torch.Generator(device="cuda").manual_seed(seed)
        with torch.inference_mode():
            frames = self.pipe(
                image=pil_img,
                prompt=prompt,
                negative_prompt=negative_prompt,
                height=height,
                width=width,
                num_frames=num_frames,
                guidance_scale=guidance,
                num_inference_steps=steps,
                generator=gen,
            ).frames[0]

        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
            out_path = tf.name
        try:
            export_to_video(frames, out_path, fps=24)
            with open(out_path, "rb") as f:
                mp4_bytes = f.read()
        finally:
            if os.path.exists(out_path):
                os.unlink(out_path)

        print(
            f"[Modal/Wan2.2] Generated {width}x{height} ({num_frames} frames @ 24fps, {steps} steps, "
            f"{len(mp4_bytes) / 1024:.1f} KB) in {time.time() - t0:.1f}s!"
        )
        return mp4_bytes

    @modal.fastapi_endpoint(method="POST")
    def animate(self, payload: dict):
        from fastapi import Response
        from fastapi.responses import JSONResponse

        expected = os.environ.get("MODAL_VIDEO_SECRET", "").strip()
        if expected:
            provided = str((payload or {}).get("secret") or "").strip()
            if provided != expected:
                return JSONResponse({"error": "Unauthorized"}, status_code=401)

        if (payload or {}).get("health"):
            return JSONResponse({"ok": True, "model": MODEL_ID, "gpu": "L4"})

        try:
            mp4_bytes = self._generate_mp4_bytes(payload or {})
            return Response(content=mp4_bytes, media_type="video/mp4")
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=500)
