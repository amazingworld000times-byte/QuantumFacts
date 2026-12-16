#!/usr/bin/env python3
"""
QuantumFacts Studio V11 — Yearlong 100% Free Kaggle Dual-T4 GPU Cinema Worker (30 Free GPU Hours / Week Forever!).

Executes headlessly inside Kaggle Notebooks via `kaggle kernels push` (enable_gpu=true, enable_internet=true):
  - Reads batch manifest + Tamil audio + optional stills from `/kaggle/input/qf-batch-input/`
  - Stage 0: `SG161222/RealVisXL_V5.0_Lightning` (FP16, 4 steps) generates consistent 35mm South Indian Tamil
    medium-wide / 3/4 cinema frames on T4 GPU (zero Cloudflare limits, consistent characters!).
  - Stage 1 (Foreground Speaking Actors): `antgroup/ditto-talkinghead` (`digital-avatar/ditto-talkinghead` PyTorch
    Motion-Space Diffusion + HuBERT Tamil audio + LivePortrait neural renderer + full-frame PutBack) delivers
    real-time ~25fps natural head turns, eye blinks, expressive emotions & crisp zero-jitter Tamil lip-sync!
  - Stage 1 (Wide / Non-Speaking Shots): Smooth organic 25fps 35mm camera dolly motion (zero hallucinated text!).
  - Saves `{sid}.mp4`, `{sid}_still.jpg`, and `results.json` to `/kaggle/working/`.
"""
from __future__ import annotations

import faulthandler
import gc
import json
import math
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

# Quiet noisy TF/Mediapipe/HF logs and prevent any hang from silently consuming quota
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("ORT_LOG_SEVERITY_LEVEL", "3")
faulthandler.enable(all_threads=True)

INPUT_CANDIDATES = [
    Path("/kaggle/input/qf-batch-input"),
    Path("/kaggle/input/datasets/paulrobinsons/qf-batch-input"),
]
WORK_DIR = Path("/kaggle/working")
DITTO_REPO_DIR = Path("/tmp/ditto-talkinghead")
DITTO_CKPT_DIR = Path("/tmp/ditto_checkpoints")

EMOTION_TO_DITTO_ID: dict[str, int] = {
    "angry": 0,
    "furious": 0,
    "frustrated": 0,
    "disgust": 1,
    "skeptical": 1,
    "fear": 2,
    "nervous": 2,
    "worried": 2,
    "happy": 3,
    "joy": 3,
    "joyful": 3,
    "amused": 3,
    "cheeky": 3,
    "playful": 3,
    "excited": 3,
    "warm": 3,
    "neutral": 4,
    "calm": 4,
    "serious": 4,
    "deadpan": 4,
    "curious": 4,
    "sad": 5,
    "emotional": 5,
    "heartfelt": 5,
    "surprised": 6,
    "shocked": 6,
    "amazed": 6,
}


def _find_input_dir() -> Path:
    for cand in INPUT_CANDIDATES:
        if (cand / "manifest.json").exists():
            return cand
    kaggle_in = Path("/kaggle/input")
    if kaggle_in.exists():
        for mf in kaggle_in.rglob("manifest.json"):
            return mf.parent
    raise FileNotFoundError("Could not find manifest.json in /kaggle/input/!")


def _run_cmd(cmd: list[str], *, check: bool = True, timeout: int = 600, cwd: str | None = None) -> subprocess.CompletedProcess:
    print(f"  $ {' '.join(cmd[:8])}{' ...' if len(cmd) > 8 else ''}", flush=True)
    return subprocess.run(cmd, check=check, timeout=timeout, cwd=cwd)


def _ensure_dependencies() -> None:
    """Install only missing lightweight Python dependencies needed for RealVisXL + Ditto-TalkingHead PyTorch."""
    t0 = time.time()
    need_pkgs: list[str] = []
    checks = [
        ("diffusers", "diffusers>=0.31.0"),
        ("transformers", "transformers>=4.45.0"),
        ("accelerate", "accelerate>=0.34.0"),
        ("huggingface_hub", "huggingface_hub>=0.26.0"),
        ("safetensors", "safetensors"),
        ("mediapipe", "mediapipe>=0.10.14"),
        ("onnxruntime", "onnxruntime"),
        ("filetype", "filetype"),
        ("colored", "colored"),
        ("imageio_ffmpeg", "imageio-ffmpeg"),
        ("librosa", "librosa"),
        ("skimage", "scikit-image"),
    ]
    for mod, spec in checks:
        try:
            __import__(mod)
        except Exception:
            need_pkgs.append(spec)

    if need_pkgs:
        print(f"[Kaggle V11] Installing {len(need_pkgs)} missing packages: {need_pkgs}", flush=True)
        _run_cmd([sys.executable, "-m", "pip", "install", "-q", "--no-input", *need_pkgs], timeout=300)
    print(f"[Kaggle V11] Dependencies ready in {time.time() - t0:.1f}s.", flush=True)


def _prepare_ditto_repo_and_weights() -> tuple[Path, Path]:
    """Clone antgroup/ditto-talkinghead and fetch ONLY the compact PyTorch weights (~2 GB, zero TensorRT!)."""
    t0 = time.time()
    if not (DITTO_REPO_DIR / "stream_pipeline_offline.py").exists():
        shutil.rmtree(DITTO_REPO_DIR, ignore_errors=True)
        _run_cmd(
            ["git", "clone", "--depth", "1", "https://github.com/antgroup/ditto-talkinghead.git", str(DITTO_REPO_DIR)],
            timeout=180,
        )

    from huggingface_hub import snapshot_download

    DITTO_CKPT_DIR.mkdir(parents=True, exist_ok=True)
    snapshot_download(
        repo_id="digital-avatar/ditto-talkinghead",
        local_dir=str(DITTO_CKPT_DIR),
        allow_patterns=[
            "ditto_cfg/v0.4_hubert_cfg_pytorch.pkl",
            "ditto_pytorch/*",
            "ditto_pytorch/**/*",
        ],
    )
    cfg_pkl = DITTO_CKPT_DIR / "ditto_cfg" / "v0.4_hubert_cfg_pytorch.pkl"
    data_root = DITTO_CKPT_DIR / "ditto_pytorch"
    if not cfg_pkl.exists() or not data_root.exists():
        raise FileNotFoundError(f"Ditto PyTorch weights missing under {DITTO_CKPT_DIR}")
    print(f"[Kaggle V11] Ditto-TalkingHead PyTorch weights ready in {time.time() - t0:.1f}s.", flush=True)
    return cfg_pkl, data_root


def _run_stage0_realvisxl(items: list[dict[str, Any]], in_dir: Path) -> dict[str, Path]:
    """Stage 0: Generate crisp 35mm South Indian Tamil cinema frames via RealVisXL V5.0 Lightning FP16 on T4."""
    import torch
    from PIL import Image, ImageOps

    resolved: dict[str, Path] = {}
    need_gen: list[dict[str, Any]] = []
    for it in items:
        sid = str(it["id"])
        existing_rel = str(it.get("image") or "").strip()
        existing_p = (in_dir / existing_rel) if existing_rel else None
        if not it.get("generate_image") and existing_p and existing_p.exists():
            resolved[sid] = existing_p
        else:
            need_gen.append(it)

    if not need_gen:
        return resolved

    print(f"[Kaggle V11/Stage 0] Generating {len(need_gen)} 35mm cinema frame(s) via RealVisXL V5.0 Lightning...", flush=True)
    t0 = time.time()
    from diffusers import DPMSolverMultistepScheduler, StableDiffusionXLPipeline

    pipe = StableDiffusionXLPipeline.from_pretrained(
        "SG161222/RealVisXL_V5.0_Lightning",
        torch_dtype=torch.float16,
        variant="fp16",
        use_safetensors=True,
    )
    pipe.scheduler = DPMSolverMultistepScheduler.from_config(
        pipe.scheduler.config,
        algorithm_type="sde-dpmsolver++",
        use_karras_sigmas=True,
    )
    if hasattr(pipe, "enable_vae_slicing"):
        pipe.enable_vae_slicing()
    elif hasattr(getattr(pipe, "vae", None), "enable_slicing"):
        pipe.vae.enable_slicing()
    if hasattr(pipe, "enable_vae_tiling"):
        pipe.enable_vae_tiling()
    elif hasattr(getattr(pipe, "vae", None), "enable_tiling"):
        pipe.vae.enable_tiling()
    pipe = pipe.to("cuda:0")

    neg_prompt = (
        "text, subtitles, watermark, logo, split screen, collage, deformed face, extra fingers, extra limbs, "
        "passport mugshot, dead stare, cartoon, anime, plastic skin, blurry, lowres, worst quality"
    )

    for idx, it in enumerate(need_gen, start=1):
        sid = str(it["id"])
        orient = str(it.get("orientation") or "vertical").lower()
        w, h = (768, 1344) if orient == "vertical" else (1344, 768)
        prompt = str(it.get("image_prompt") or it.get("prompt") or "35mm South Indian Tamil cinema scene").strip()
        seed = int(it.get("seed") or (42 + idx * 17))
        gen = torch.Generator(device="cuda:0").manual_seed(seed)
        st = time.time()
        with torch.inference_mode():
            im = pipe(
                prompt=prompt,
                negative_prompt=neg_prompt,
                width=w,
                height=h,
                num_inference_steps=5,
                guidance_scale=1.6,
                generator=gen,
            ).images[0]
        im = ImageOps.exif_transpose(im).convert("RGB")
        out_still = WORK_DIR / f"{sid}_still.jpg"
        im.save(out_still, "JPEG", quality=93)
        resolved[sid] = out_still
        print(f"  [Stage 0 {idx}/{len(need_gen)}] OK {sid} ({w}x{h}) in {time.time() - st:.1f}s", flush=True)

    del pipe
    gc.collect()
    torch.cuda.empty_cache()
    print(f"[Kaggle V11/Stage 0] Complete in {time.time() - t0:.1f}s.", flush=True)
    return resolved


def _prepare_wav_16k(src_audio: Path, out_wav: Path, max_sec: float = 12.0) -> float:
    """Convert scene dialogue MP3/WAV into clean 16kHz mono WAV and return exact duration in seconds."""
    ff = shutil.which("ffmpeg") or "ffmpeg"
    subprocess.run(
        [
            ff, "-y", "-i", str(src_audio),
            "-t", f"{max_sec:.2f}",
            "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
            str(out_wav),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    import librosa

    y, sr = librosa.load(str(out_wav), sr=16000, mono=True)
    return float(len(y)) / float(sr) if sr > 0 else 0.0


def _render_smooth_cinema_dolly_mp4(img_p: Path, out_mp4: Path, *, dur: float = 4.0, fps: int = 25, orient: str = "vertical") -> bool:
    """Smooth 25fps 35mm cinema dolly/breathing motion fallback for non-speaking or wide establishing shots (zero text!)."""
    ff = shutil.which("ffmpeg") or "ffmpeg"
    tw, th = (720, 1280) if orient == "vertical" else (1280, 720)
    frames = max(25, int(round(max(2.0, min(8.0, dur)) * fps)))
    vf = (
        f"scale={int(tw * 1.18)}:{int(th * 1.18)}:force_original_aspect_ratio=increase,"
        f"crop={int(tw * 1.18)}:{int(th * 1.18)},"
        f"zoompan=z='min(1.10,1.0+0.0007*on)':x='iw/2-(iw/zoom/2)+sin(on/35)*14':y='ih/2-(ih/zoom/2)':"
        f"d={frames}:s={tw}x{th}:fps={fps},format=yuv420p"
    )
    proc = subprocess.run(
        [
            ff, "-y", "-loop", "1", "-i", str(img_p),
            "-vf", vf,
            "-t", f"{frames / fps:.2f}",
            "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p", "-an",
            str(out_mp4),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    return proc.returncode == 0 and out_mp4.exists() and out_mp4.stat().st_size > 25_000


def _apply_subtle_cinema_breath(in_mp4: Path, out_mp4: Path, src_audio: Path | None) -> bool:
    """Re-encode Ditto MP4 to guaranteed H.264 yuv420p with subtle 35mm handheld camera breathing & clean AAC audio."""
    ff = shutil.which("ffmpeg") or "ffmpeg"
    # Very gentle 1.00 -> 1.035 organic camera drift so entire cinema frame breathes naturally (zero static backdrop!)
    vf = (
        "scale=trunc(iw/2)*2:trunc(ih/2)*2,"
        "crop=w='trunc(iw*0.97/2)*2':h='trunc(ih*0.97/2)*2':"
        "x='(iw-ow)/2 + (iw-ow)*0.35*sin(t*0.75)':y='(ih-oh)/2 + (ih-oh)*0.25*cos(t*0.55)',"
        "scale=trunc(iw/0.97/2)*2:trunc(ih/0.97/2)*2:flags=lanczos,format=yuv420p"
    )
    cmd = [ff, "-y", "-i", str(in_mp4)]
    if src_audio and src_audio.exists():
        cmd.extend(["-i", str(src_audio), "-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "192k", "-shortest"])
    else:
        cmd.extend(["-an"])
    cmd.extend(["-vf", vf, "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p", str(out_mp4)])
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    return proc.returncode == 0 and out_mp4.exists() and out_mp4.stat().st_size > 25_000


def _run_stage1_ditto(items: list[dict[str, Any]], resolved_images: dict[str, Path], in_dir: Path, cfg_pkl: Path, data_root: Path) -> list[dict[str, Any]]:
    """Stage 1: Run Ditto-TalkingHead PyTorch (Motion-Space Diffusion + HuBERT Tamil Lip-Sync) on every speaking scene."""
    import librosa
    import numpy as np
    import torch

    sys.path.insert(0, str(DITTO_REPO_DIR))
    from stream_pipeline_offline import StreamSDK

    print("[Kaggle V11/Stage 1] Loading Ditto-TalkingHead PyTorch StreamSDK on CUDA...", flush=True)
    t_load = time.time()
    sdk = StreamSDK(str(cfg_pkl), str(data_root))
    print(f"[Kaggle V11/Stage 1] StreamSDK ready in {time.time() - t_load:.1f}s.", flush=True)

    results: list[dict[str, Any]] = []
    tmp_dir = Path("/tmp/qf_ditto_work")
    tmp_dir.mkdir(parents=True, exist_ok=True)

    for idx, it in enumerate(items, start=1):
        sid = str(it["id"])
        img_p = resolved_images.get(sid)
        orient = str(it.get("orientation") or "vertical").lower()
        final_mp4 = WORK_DIR / f"{sid}.mp4"
        if not img_p or not img_p.exists():
            results.append({"id": sid, "ok": False, "error": "missing source image"})
            continue

        raw_aud = str(it.get("audio") or "").strip()
        src_audio = (in_dir / raw_aud) if raw_aud else None
        want_ls = bool(it.get("lipsync", True) and src_audio and src_audio.exists())
        emo_name = str(it.get("emotion") or "neutral").strip().lower().split()[0]
        emo_id = EMOTION_TO_DITTO_ID.get(emo_name, 4)

        t0 = time.time()
        if want_ls and src_audio is not None:
            try:
                wav_p = tmp_dir / f"{sid}_16k.wav"
                max_sec = float(it.get("max_audio_sec") or (7.5 if str(sid).startswith("long") else 11.5))
                aud_dur = _prepare_wav_16k(src_audio, wav_p, max_sec=max_sec)
                if aud_dur < 0.4:
                    raise ValueError(f"audio too short ({aud_dur:.2f}s)")

                raw_mp4 = tmp_dir / f"{sid}_ditto_raw.mp4"
                audio_arr, _ = librosa.core.load(str(wav_p), sr=16000)
                num_f = max(25, math.ceil(len(audio_arr) / 16000.0 * 25.0))

                sdk.setup(
                    str(img_p),
                    str(raw_mp4),
                    online_mode=False,
                    emo=emo_id,
                    sampling_timesteps=40,
                    max_size=1344,
                    crop_scale=2.3,
                    crop_flag_do_rot=True,
                )
                sdk.setup_Nd(N_d=num_f, fade_in=-1, fade_out=-1, ctrl_info={})
                aud_feat = sdk.wav2feat.wav2feat(audio_arr)
                sdk.audio2motion_queue.put(aud_feat)
                sdk.close()

                ditto_vid = Path(getattr(sdk, "tmp_output_path", "") or raw_mp4)
                if not ditto_vid.exists() or ditto_vid.stat().st_size < 15_000:
                    ditto_vid = raw_mp4
                if not ditto_vid.exists() or ditto_vid.stat().st_size < 15_000:
                    raise RuntimeError("Ditto produced empty video output")

                ok_enc = _apply_subtle_cinema_breath(ditto_vid, final_mp4, wav_p)
                if not ok_enc:
                    shutil.copy2(ditto_vid, final_mp4)

                dt = time.time() - t0
                print(
                    f"  [Ditto {idx}/{len(items)}] OK {sid} (dur={aud_dur:.2f}s, {num_f}f, emo={emo_id}, "
                    f"{final_mp4.stat().st_size // 1024} KB) in {dt:.1f}s!",
                    flush=True,
                )
                results.append(
                    {
                        "id": sid,
                        "ok": True,
                        "engine": "Kaggle Dual-T4 / Ditto-TalkingHead (PyTorch)",
                        "lipsynced": True,
                        "duration": round(aud_dur, 2),
                        "elapsed_s": round(dt, 1),
                    }
                )
                gc.collect()
                torch.cuda.empty_cache()
                continue
            except Exception as exc:
                print(f"  [Ditto {idx}/{len(items)}] WARN {sid} fallback to cinema motion ({str(exc)[:180]})", flush=True)
                gc.collect()
                torch.cuda.empty_cache()

        # Non-speaking establishing shot OR no foreground face detected -> clean 25fps cinema dolly motion (no hallucinations!)
        ok_fb = _render_smooth_cinema_dolly_mp4(img_p, final_mp4, dur=4.2, fps=25, orient=orient)
        dt = time.time() - t0
        results.append(
            {
                "id": sid,
                "ok": bool(ok_fb),
                "engine": "Kaggle Dual-T4 / RealVisXL Cinema Motion",
                "lipsynced": False,
                "duration": 4.2,
                "elapsed_s": round(dt, 1),
            }
        )
        print(f"  [Cinema {idx}/{len(items)}] {'OK' if ok_fb else 'FAIL'} {sid} (establishing motion) in {dt:.1f}s", flush=True)

    return results


def main() -> None:
    t_start = time.time()
    # Hard safety watchdog: never let a hung thread burn Kaggle weekly GPU quota!
    faulthandler.dump_traceback_later(900, exit=True)
    import torch

    n_gpu = torch.cuda.device_count()
    gpus = [torch.cuda.get_device_name(i) for i in range(n_gpu)]
    print(f"[Kaggle V11] Booted on {n_gpu} GPU(s): {gpus} | torch={torch.__version__}", flush=True)
    if n_gpu == 0:
        raise RuntimeError("No CUDA GPU attached to Kaggle kernel (check enable_gpu=true)!")

    in_dir = _find_input_dir()
    manifest = json.loads((in_dir / "manifest.json").read_text(encoding="utf-8"))
    items = list(manifest.get("items") or [])
    print(f"[Kaggle V11] Loaded manifest from {in_dir}: {len(items)} scene(s).", flush=True)

    _ensure_dependencies()
    resolved_images = _run_stage0_realvisxl(items, in_dir)

    want_any_lipsync = any(bool(it.get("lipsync", True) and it.get("audio")) for it in items)
    if want_any_lipsync:
        cfg_pkl, data_root = _prepare_ditto_repo_and_weights()
        results = _run_stage1_ditto(items, resolved_images, in_dir, cfg_pkl, data_root)
    else:
        results = []
        for it in items:
            sid = str(it["id"])
            img_p = resolved_images.get(sid)
            orient = str(it.get("orientation") or "vertical").lower()
            out_mp4 = WORK_DIR / f"{sid}.mp4"
            ok = bool(img_p and _render_smooth_cinema_dolly_mp4(img_p, out_mp4, dur=4.2, fps=25, orient=orient))
            results.append({"id": sid, "ok": ok, "engine": "Kaggle Dual-T4 / RealVisXL Cinema Motion", "lipsynced": False})

    (WORK_DIR / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    ok_cnt = sum(1 for r in results if r.get("ok"))
    ls_cnt = sum(1 for r in results if r.get("lipsynced"))
    print(f"[Kaggle V11] FINISHED {ok_cnt}/{len(items)} clips ({ls_cnt} Tamil lip-sync) in {time.time() - t_start:.1f}s!", flush=True)


if __name__ == "__main__":
    main()
