"""
24/7 Serverless Batch AI Video Animator for Lightning AI Jobs (Machine.L4 24GB VRAM / Machine.T4 16GB VRAM).
Runs inside a Lightning Job launched automatically by GitHub Actions — animates ALL scenes of a video in ONE GPU boot,
writes crisp 24fps real live-action MP4 clips back to Teamspace Drive, and exits immediately ($0.00 idle cost!).
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def ensure_deps() -> None:
    try:
        import diffusers  # noqa: F401
        import transformers  # noqa: F401
        import accelerate  # noqa: F401
        import sentencepiece  # noqa: F401
        import imageio_ffmpeg  # noqa: F401
        from diffusers import WanImageToVideoPipeline  # noqa: F401
        return
    except Exception:
        pass
    print("[LightningBatch] Installing diffusers>=0.35.0 + video deps...", flush=True)
    t0 = time.time()
    subprocess.run(
        [
            sys.executable, "-m", "pip", "install", "-q", "--upgrade",
            "diffusers>=0.35.0", "transformers>=4.49.0,<5.0.0", "accelerate>=1.3.0",
            "sentencepiece", "ftfy", "imageio>=2.36.0", "imageio-ffmpeg>=0.5.1",
        ],
        check=True,
    )
    print(f"[LightningBatch] Installed deps in {time.time() - t0:.1f}s!", flush=True)


def run_batch(job_dir: Path, out_dir: Path, engine_pref: str = "auto") -> None:
    os.environ["HF_XET_HIGH_PERFORMANCE"] = "1"
    # Use the 360GB local SSD for Hugging Face cache (never consumes Teamspace Drive storage quota!)
    os.environ.setdefault("HF_HOME", "/tmp/qf_hf_cache")
    os.environ.setdefault("HF_HUB_CACHE", "/tmp/qf_hf_cache/hub")

    ensure_deps()

    import numpy as np
    import torch
    from diffusers.utils import export_to_video
    from PIL import Image, ImageOps

    if not torch.cuda.is_available():
        raise RuntimeError("No CUDA GPU attached to Lightning Job! Use Machine.L4 or Machine.T4.")

    gpu_name = torch.cuda.get_device_name(0)
    vram_gb = torch.cuda.get_device_properties(0).total_memory / (1024**3)
    cc_major, _ = torch.cuda.get_device_capability(0)
    print(f"[LightningBatch] GPU={gpu_name} | VRAM={vram_gb:.1f}GB | sm_{cc_major} | pref={engine_pref} | out={out_dir}", flush=True)

    manifest_path = job_dir / "manifest.json"
    items = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not items:
        print("[LightningBatch] Empty manifest, exiting cleanly.", flush=True)
        return

    out_dir.mkdir(parents=True, exist_ok=True)

    t_load = time.time()
    pref = (engine_pref or "auto").strip().lower()
    if pref == "wan22" or (pref == "auto" and vram_gb >= 20.0 and cc_major >= 8):
        from diffusers import AutoencoderKLWan, WanImageToVideoPipeline

        engine = "wan22"
        model_id = "Wan-AI/Wan2.2-TI2V-5B-Diffusers"
        vae = AutoencoderKLWan.from_pretrained(model_id, subfolder="vae", torch_dtype=torch.float32)
        pipe = WanImageToVideoPipeline.from_pretrained(
            model_id, vae=vae, torch_dtype=torch.bfloat16, low_cpu_mem_usage=True
        )
        pipe.enable_model_cpu_offload()
        if hasattr(pipe.vae, "enable_tiling"):
            pipe.vae.enable_tiling()
    elif pref == "ltx" or (pref == "auto" and vram_gb >= 14.0):
        from diffusers import LTXImageToVideoPipeline

        engine = "ltx"
        model_id = "Lightricks/LTX-Video-0.9.5"
        dtype = torch.bfloat16 if cc_major >= 8 else torch.float16
        pipe = LTXImageToVideoPipeline.from_pretrained(model_id, torch_dtype=dtype, low_cpu_mem_usage=True)
        pipe.enable_model_cpu_offload()
        if hasattr(pipe.vae, "enable_tiling"):
            pipe.vae.enable_tiling()
    else:
        from diffusers import StableVideoDiffusionPipeline

        engine = "svd_xt"
        model_id = "stabilityai/stable-video-diffusion-img2vid-xt"
        pipe = StableVideoDiffusionPipeline.from_pretrained(
            model_id, torch_dtype=torch.float16, variant="fp16", low_cpu_mem_usage=True
        )
        pipe.enable_model_cpu_offload()

    print(f"[LightningBatch] Loaded {model_id} ({engine}) in {time.time() - t_load:.1f}s! Animating {len(items)} scene(s)...", flush=True)

    results = []
    for idx, item in enumerate(items, start=1):
        sid = str(item["id"])
        img_p = job_dir / str(item["image"])
        out_p = out_dir / f"{sid}.mp4"
        if not img_p.exists():
            print(f"  [{idx}/{len(items)}] SKIP {sid}: image missing ({img_p})", flush=True)
            continue

        prompt = str(item.get("prompt") or "Live-action 35mm Tamil cinema motion, natural expressions, blinking eyes, smooth dolly").strip()
        neg = str(
            item.get("negative_prompt")
            or "static, still picture, frozen face, worst quality, blurry, jitter, flicker, distorted face, cartoon, anime, text, watermark"
        ).strip()
        orientation = str(item.get("orientation") or "landscape").strip().lower()
        seed = int(item.get("seed") or (42 + idx * 17))

        t0 = time.time()
        try:
            gc.collect()
            torch.cuda.empty_cache()
            pil_img = ImageOps.exif_transpose(Image.open(img_p)).convert("RGB")
            gen = torch.Generator(device="cuda").manual_seed(seed)

            if engine == "wan22":
                mod = int(pipe.vae_scale_factor_spatial * pipe.transformer.config.patch_size[1])
                tw, th = (480, 832) if orientation == "portrait" else (832, 480)
                w, h = (tw // mod) * mod, (th // mod) * mod
                nf = max(25, min(81, ((int(item.get("num_frames") or 73) - 1) // 4) * 4 + 1))
                steps = max(16, min(32, int(item.get("num_inference_steps") or 22)))
                pil_fit = ImageOps.fit(pil_img, (w, h), Image.Resampling.LANCZOS)
                with torch.inference_mode():
                    frames = pipe(
                        image=pil_fit,
                        prompt=prompt,
                        negative_prompt=neg,
                        width=w,
                        height=h,
                        num_frames=nf,
                        num_inference_steps=steps,
                        guidance_scale=float(item.get("guidance_scale") or 5.0),
                        generator=gen,
                    ).frames[0]
                export_to_video(frames, str(out_p), fps=24)
            elif engine == "ltx":
                w, h = (384, 640) if orientation == "portrait" else (640, 384)
                nf = 65
                pil_fit = ImageOps.fit(pil_img, (w, h), Image.Resampling.LANCZOS)
                with torch.inference_mode():
                    frames = pipe(
                        image=pil_fit,
                        prompt=prompt,
                        negative_prompt=neg,
                        width=w,
                        height=h,
                        num_frames=nf,
                        num_inference_steps=22,
                        guidance_scale=3.5,
                        decode_timestep=0.05,
                        decode_noise_scale=0.025,
                        generator=gen,
                    ).frames[0]
                export_to_video(frames, str(out_p), fps=24)
            else:
                w, h = (448, 768) if orientation == "portrait" else (768, 448)
                pil_fit = ImageOps.fit(pil_img, (w, h), Image.Resampling.LANCZOS)
                with torch.inference_mode():
                    frames = pipe(
                        pil_fit,
                        width=w,
                        height=h,
                        num_frames=25,
                        num_inference_steps=20,
                        decode_chunk_size=4,
                        motion_bucket_id=165,
                        noise_aug_strength=0.04,
                        generator=gen,
                    ).frames[0]
                raw_p = out_dir / f"{sid}_raw.mp4"
                export_to_video(frames, str(raw_p), fps=8)
                import imageio_ffmpeg as _iio_ff
                subprocess.run(
                    [
                        _iio_ff.get_ffmpeg_exe(), "-y", "-i", str(raw_p),
                        "-vf", "minterpolate=fps=24:mi_mode=blend",
                        "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
                        str(out_p),
                    ],
                    check=True,
                    capture_output=True,
                )
                raw_p.unlink(missing_ok=True)

            kb = out_p.stat().st_size / 1024.0
            dt = time.time() - t0
            print(f"  [{idx}/{len(items)}] OK {sid}: {w}x{h} ({engine}, {kb:.0f} KB) in {dt:.1f}s!", flush=True)
            results.append({"id": sid, "ok": True, "engine": f"Lightning {gpu_name} / {model_id}", "sec": round(dt, 1)})
        except Exception as exc:
            print(f"  [{idx}/{len(items)}] FAIL {sid}: {exc}", flush=True)
            results.append({"id": sid, "ok": False, "error": str(exc)[:240]})

    (out_dir / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    ok_cnt = sum(1 for r in results if r.get("ok"))
    print(f"[LightningBatch] DONE: {ok_cnt}/{len(items)} real live-action clips animated on {gpu_name}!", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--job-dir", required=True)
    ap.add_argument("--out-dir", default="./qf_out")
    ap.add_argument("--engine", default="auto")
    args = ap.parse_args()
    run_batch(Path(args.job_dir), Path(args.out_dir), engine_pref=args.engine)


if __name__ == "__main__":
    main()
