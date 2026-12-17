#!/usr/bin/env python3
"""
QuantumFacts Studio V14 — Yearlong 100% Free 20 Hours/Week Kaggle TPU v5e-8 Video Animation Engine!
($0.00 Forever — Resets Every Saturday 00:00 UTC Alongside Your 6h/wk Kaggle GPU!)

Hardware: Kaggle TPU v5e-8 (8 x 16GB HBM + 330GB Host RAM, native bfloat16!)
Architecture (Zero-OOM Two-Phase TPU Execution):
  - Phase 1A (Host CPU 96-vCPU bfloat16): Pre-encodes ALL scene prompts with LTX-Video T5-XXL encoder
    using 0.0 GB TPU HBM, then frees T5 completely before touching TPU memory!
  - Phase 1B (TPU v5e native bfloat16 via torch_xla): Loads ONLY LTX-Video-0.9.5 2B transformer (~3.8 GB)
    + VAE (~0.8 GB) = ~4.6 GB total HBM on 16 GB TPU v5e chip!
  - Locks fixed bucket sizes (512x768 vertical / 768x512 landscape, 73 frames @ 24fps = 3.04s) so XLA
    compiles ONCE on Clip #1 and animates Clips #2..N at blazing TPU speed!
  - Upscales cleanly via Lanczos + subtle unsharp to 720x1280 / 1280x720 H.264 MP4 -> `/kaggle/working/{sid}.mp4`.
"""
from __future__ import annotations

import faulthandler
import gc
import importlib
import importlib.metadata
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("PJRT_DEVICE", "TPU")
faulthandler.enable(all_threads=True)

INPUT_CANDIDATES = [
    Path("/kaggle/input/qf-batch-input"),
    Path("/kaggle/input/datasets/paulrobinsons/qf-batch-input"),
]
WORK_DIR = Path("/kaggle/working")
LTX_MODEL_ID = "Lightricks/LTX-Video-0.9.5"


def _is_vertical_orient(orient: str) -> bool:
    return str(orient or "").strip().lower() in ("vertical", "portrait", "9:16", "short")


def _find_input_dir() -> Path:
    for cand in INPUT_CANDIDATES:
        if (cand / "manifest.json").exists():
            return cand
    kaggle_in = Path("/kaggle/input")
    if kaggle_in.exists():
        for mf in kaggle_in.rglob("manifest.json"):
            return mf.parent
    raise FileNotFoundError("Could not find manifest.json in /kaggle/input/!")


def _run_cmd(cmd: list[str], *, check: bool = True, timeout: int = 420) -> subprocess.CompletedProcess:
    print(f"  $ {' '.join(cmd[:8])}{' ...' if len(cmd) > 8 else ''}", flush=True)
    return subprocess.run(cmd, check=check, timeout=timeout)


def _ensure_dependencies() -> None:
    """Install only missing lightweight libs — NEVER overwrite Kaggle TPU VM's pre-installed torch/torch_xla!"""
    t0 = time.time()
    need_pkgs: list[str] = []

    try:
        dver = importlib.metadata.version("diffusers")
        parts = [int(p) for p in dver.split(".")[:2] if p.isdigit()]
        if len(parts) < 2 or (parts[0], parts[1]) < (0, 32):
            need_pkgs.append("diffusers>=0.32.2")
    except Exception:
        need_pkgs.append("diffusers>=0.32.2")

    checks = [
        ("transformers", "transformers>=4.46.0"),
        ("accelerate", "accelerate>=0.34.0"),
        ("huggingface_hub", "huggingface_hub>=0.26.0"),
        ("safetensors", "safetensors"),
        ("sentencepiece", "sentencepiece"),
        ("imageio_ffmpeg", "imageio-ffmpeg"),
    ]
    for mod, spec in checks:
        if importlib.util.find_spec(mod) is None:
            need_pkgs.append(spec)

    if need_pkgs:
        print(f"[Kaggle TPU V14] Installing {len(need_pkgs)} missing packages: {need_pkgs}", flush=True)
        _run_cmd([sys.executable, "-m", "pip", "install", "-q", "-U", "--no-input", *need_pkgs], timeout=360)
        importlib.invalidate_caches()

    # Guard against sentencepiece/protobuf mismatch if present
    try:
        import sentencepiece  # noqa: F401
    except Exception:
        _run_cmd([sys.executable, "-m", "pip", "install", "-q", "-U", "--no-input", "protobuf>=5.29.0", "sentencepiece"], timeout=180)
        importlib.invalidate_caches()

    print(f"[Kaggle TPU V14] Dependencies ready in {time.time() - t0:.1f}s.", flush=True)


def _get_tpu_device():
    """Obtain Kaggle TPU v5e device cleanly via torch_xla (works across torch_xla 2.4–2.9+)."""
    import torch

    try:
        import torch_xla

        if hasattr(torch_xla, "device"):
            dev = torch_xla.device()
            print(f"[Kaggle TPU V14] Attached via torch_xla.device(): {dev}", flush=True)
            return dev, torch_xla
    except Exception as exc:
        print(f"[Kaggle TPU V14] torch_xla.device() note: {exc}", flush=True)

    try:
        import torch_xla.core.xla_model as xm

        dev = xm.xla_device()
        print(f"[Kaggle TPU V14] Attached via xm.xla_device(): {dev}", flush=True)
        return dev, xm
    except Exception as exc:
        print(f"[Kaggle TPU V14] WARN torch_xla unavailable ({exc}); checking CUDA/CPU...", flush=True)
        if torch.cuda.is_available():
            return torch.device("cuda:0"), None
        return torch.device("cpu"), None


def _sync_xla(xla_mod: Any) -> None:
    if xla_mod is None:
        return
    try:
        if hasattr(xla_mod, "sync"):
            xla_mod.sync()
        elif hasattr(xla_mod, "mark_step"):
            xla_mod.mark_step()
    except Exception:
        pass


def _encode_and_upscale_frames(frames_uint8: Any, out_mp4: Path, *, is_vert: bool, fps: int = 24) -> bool:
    """Pipe (N, H, W, 3) uint8 RGB frames into FFmpeg -> Lanczos upscale + subtle unsharp -> crisp 720p H.264."""
    ff = shutil.which("ffmpeg") or "ffmpeg"
    h, w = int(frames_uint8.shape[1]), int(frames_uint8.shape[2])
    ew, eh = (w // 2) * 2, (h // 2) * 2
    if ew != w or eh != h:
        frames_uint8 = frames_uint8[:, :eh, :ew, :]
    tw, th = (720, 1280) if is_vert else (1280, 720)
    vf = (
        f"scale={tw}:{th}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={tw}:{th},"
        "unsharp=5:5:0.42:3:3:0.0,format=yuv420p"
    )
    proc = subprocess.Popen(
        [
            ff, "-y",
            "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{ew}x{eh}", "-r", str(fps), "-i", "-",
            "-vf", vf,
            "-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p",
            "-an", str(out_mp4),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None
    try:
        proc.stdin.write(frames_uint8.tobytes())
        proc.stdin.close()
    except Exception:
        pass
    proc.wait(timeout=180)
    return proc.returncode == 0 and out_mp4.exists() and out_mp4.stat().st_size > 25_000


def _render_smooth_dolly_fallback(img_p: Path, out_mp4: Path, *, is_vert: bool, dur: float = 3.5, fps: int = 24) -> bool:
    ff = shutil.which("ffmpeg") or "ffmpeg"
    tw, th = (720, 1280) if is_vert else (1280, 720)
    frames = max(24, int(round(dur * fps)))
    vf = (
        f"scale={int(tw * 1.14)}:{int(th * 1.14)}:force_original_aspect_ratio=increase,"
        f"crop={int(tw * 1.14)}:{int(th * 1.14)},"
        f"zoompan=z='min(1.08,1.0+0.0007*on)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d={frames}:s={tw}x{th}:fps={fps},format=yuv420p"
    )
    proc = subprocess.run(
        [
            ff, "-y", "-loop", "1", "-i", str(img_p),
            "-vf", vf, "-t", f"{frames / fps:.2f}",
            "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p", "-an",
            str(out_mp4),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    return proc.returncode == 0 and out_mp4.exists() and out_mp4.stat().st_size > 25_000


def main() -> None:
    t_start = time.time()
    faulthandler.dump_traceback_later(2400, exit=True)

    in_dir = _find_input_dir()
    manifest = json.loads((in_dir / "manifest.json").read_text(encoding="utf-8"))
    items = list(manifest.get("items") or [])
    print(f"[Kaggle TPU V14] Booted! Manifest from {in_dir}: {len(items)} scene(s).", flush=True)

    _ensure_dependencies()

    import numpy as np
    import torch
    from PIL import Image, ImageOps
    from diffusers import LTXImageToVideoPipeline

    tpu_dev, xla_mod = _get_tpu_device()
    print(f"[Kaggle TPU V14] torch={torch.__version__} | target_device={tpu_dev}", flush=True)

    # Resolve input images
    resolved_imgs: dict[str, Path] = {}
    for it in items:
        sid = str(it["id"])
        rel = str(it.get("image") or "").strip()
        p = (in_dir / rel) if rel else None
        if p and p.exists():
            out_still = WORK_DIR / f"{sid}_still.jpg"
            shutil.copy2(p, out_still)
            resolved_imgs[sid] = out_still

    valid_items = [it for it in items if str(it["id"]) in resolved_imgs]
    if not valid_items:
        raise RuntimeError("No valid input keyframes found in manifest for Kaggle TPU worker!")

    # Phase 1A: Encode ALL prompts on Kaggle TPU VM's massive 96-vCPU / 330 GB Host RAM (0.0 GB TPU HBM!)
    print(f"[Kaggle TPU V14] Phase 1A: Encoding {len(valid_items)} prompt(s) on Host CPU (bf16)...", flush=True)
    t_enc = time.time()
    neg_prompt = (
        "worst quality, inconsistent motion, blurry, jittery, distorted, morphing, flickering, "
        "text, subtitles, letters, numbers, watermarks, sudden cut"
    )
    te_pipe = LTXImageToVideoPipeline.from_pretrained(
        LTX_MODEL_ID,
        transformer=None,
        vae=None,
        torch_dtype=torch.bfloat16,
    )
    encoded_prompts: dict[str, tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]] = {}
    with torch.inference_mode():
        for it in valid_items:
            sid = str(it["id"])
            base_p = str(it.get("prompt") or "smooth 3D mechanical cutaway animation").strip()
            pos_p = (
                "Smooth crisp high-definition 3D cutaway engineering animation, steady controlled cinema camera glide, "
                "realistic mechanical parts rotating, fluids/dust moving cleanly, vibrant lighting, zero text or labels: "
                f"{base_p[:240]}"
            )
            pe, pam, npe, npam = te_pipe.encode_prompt(
                prompt=pos_p,
                negative_prompt=neg_prompt,
                do_classifier_free_guidance=True,
                num_videos_per_prompt=1,
                max_sequence_length=128,
                device=torch.device("cpu"),
                dtype=torch.bfloat16,
            )
            encoded_prompts[sid] = (pe.detach(), pam.detach(), npe.detach(), npam.detach())
    del te_pipe
    gc.collect()
    print(f"[Kaggle TPU V14] Phase 1A encoded {len(encoded_prompts)} prompt(s) in {time.time() - t_enc:.1f}s!", flush=True)

    # Phase 1B: Load ONLY LTX-Video 2B Transformer (~3.8 GB) + VAE (~0.8 GB) onto TPU v5e in native bfloat16!
    t_load = time.time()
    pipe = LTXImageToVideoPipeline.from_pretrained(
        LTX_MODEL_ID,
        text_encoder=None,
        tokenizer=None,
        torch_dtype=torch.bfloat16,
    )
    pipe.to(tpu_dev)
    _sync_xla(xla_mod)
    print(f"[Kaggle TPU V14] Phase 1B LTX-Video-0.9.5 2B loaded onto {tpu_dev} in {time.time() - t_load:.1f}s!", flush=True)

    results: list[dict[str, Any]] = []
    # Fixed frame count (8k + 1 = 73 frames @ 24fps = 3.04s) so XLA compiles ONCE across the entire batch!
    num_frames = int(manifest.get("ltx_frames") or 73)
    num_frames = max(41, min(97, ((num_frames - 1) // 8) * 8 + 1))
    num_steps = int(manifest.get("ltx_steps") or 24)

    for idx, it in enumerate(valid_items, start=1):
        sid = str(it["id"])
        img_p = resolved_imgs[sid]
        is_vert = _is_vertical_orient(it.get("orientation", "vertical"))
        # Exact multiples of 32 for LTX-Video + fixed bucket so XLA graph caches cleanly!
        w, h = (512, 768) if is_vert else (768, 512)
        final_mp4 = WORK_DIR / f"{sid}.mp4"
        t0 = time.time()

        if (time.time() - t_start) > 1950:
            print(f"  [TPU V14] Time guard reached at {idx}/{len(valid_items)}; finishing cleanly.", flush=True)
            break

        try:
            pil_im = ImageOps.exif_transpose(Image.open(img_p)).convert("RGB").resize((w, h), Image.Resampling.LANCZOS)
            pe, pam, npe, npam = encoded_prompts[sid]
            seed = int(it.get("seed") or (42 + idx * 17))
            gen = torch.Generator(device="cpu").manual_seed(seed)

            with torch.inference_mode():
                out_frames = pipe(
                    image=pil_im,
                    prompt_embeds=pe.to(tpu_dev),
                    prompt_attention_mask=pam.to(tpu_dev),
                    negative_prompt_embeds=npe.to(tpu_dev),
                    negative_prompt_attention_mask=npam.to(tpu_dev),
                    width=w,
                    height=h,
                    num_frames=num_frames,
                    num_inference_steps=num_steps,
                    guidance_scale=3.0,
                    decode_timestep=0.05,
                    decode_noise_scale=0.025,
                    generator=gen,
                ).frames[0]
            _sync_xla(xla_mod)

            if isinstance(out_frames, list):
                arr = np.stack([np.asarray(f.convert("RGB"), dtype=np.uint8) for f in out_frames], axis=0)
            else:
                arr = np.asarray(out_frames)
                if arr.dtype != np.uint8:
                    arr = np.clip(arr * 255.0 if arr.max() <= 1.5 else arr, 0, 255).astype(np.uint8)

            mean_v, std_v = float(arr.mean()), float(arr.std())
            if mean_v < 10.0 or std_v < 8.0:
                raise RuntimeError(f"LTX TPU frame health failed (mean={mean_v:.1f}, std={std_v:.1f})")

            ok_enc = _encode_and_upscale_frames(arr, final_mp4, is_vert=is_vert, fps=24)
            dt = time.time() - t0
            if ok_enc:
                print(
                    f"  [TPU LTX {idx}/{len(valid_items)}] OK {sid}: {w}x{h} -> 720p ({len(arr)}f = {len(arr)/24:.2f}s, "
                    f"{final_mp4.stat().st_size // 1024} KB) in {dt:.1f}s!",
                    flush=True,
                )
                results.append(
                    {
                        "id": sid,
                        "ok": True,
                        "engine": "Kaggle TPU v5e-8 (20h/wk Free) / LTX-Video-0.9.5 bf16",
                        "lipsynced": False,
                        "full_body_tpu": True,
                        "duration": round(len(arr) / 24.0, 2),
                        "elapsed_s": round(dt, 1),
                    }
                )
            else:
                raise RuntimeError("FFmpeg encode failed")
        except Exception as exc:
            print(f"  [TPU LTX {idx}/{len(valid_items)}] WARN {sid} failed ({str(exc)[:220]})", flush=True)
            ok_fb = _render_smooth_dolly_fallback(img_p, final_mp4, is_vert=is_vert)
            results.append(
                {
                    "id": sid,
                    "ok": bool(ok_fb),
                    "engine": "Kaggle TPU Fallback Dolly",
                    "lipsynced": False,
                    "full_body_tpu": False,
                    "error": str(exc)[:180],
                    "elapsed_s": round(time.time() - t0, 1),
                }
            )
        finally:
            gc.collect()

    (WORK_DIR / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    ok_cnt = sum(1 for r in results if r.get("ok"))
    tpu_cnt = sum(1 for r in results if r.get("full_body_tpu"))
    print(f"[Kaggle TPU V14] FINISHED {ok_cnt}/{len(valid_items)} clips (real_ltx_tpu={tpu_cnt}) in {time.time() - t_start:.1f}s!", flush=True)


if __name__ == "__main__":
    main()
