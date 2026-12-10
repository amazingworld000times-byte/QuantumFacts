"""
Studio V9 — 24/7 Serverless 2-Stage Live-Action + True Audio Lip-Sync Animator for Lightning AI Jobs (NVIDIA L4 22GB).

Stage 1 (Full Body, Eyes, Hands & Scene Motion):
  - Wan-AI/Wan2.2-TI2V-5B-Diffusers (on L4 22GB+ VRAM) or LTX-Video / SVD-XT fallback.
  - Generates real 24fps live-action cinema motion for every scene.

Stage 2 (Exact Millisecond Tamil Audio Lip-Sync — when scene audio + talking_scene are provided!):
  - ByteDance/LatentSync-1.6 (native 512x512 diffusion lip-sync using Whisper audio embeddings).
  - Smoothly ping-pongs Stage 1's animated video to match the EXACT duration of the scene's Tamil dialogue audio at 25fps,
    then runs LatentSync-1.6 so the speaking character's mouth moves in exact sync with every spoken Tamil syllable!
  - If a scene has no detectable face (e.g., wide scenic establishing shot), gracefully keeps Stage 1's pure Wan 2.2 video!
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


def _ffmpeg_bin() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def _ffprobe_duration(media_path: Path) -> float:
    try:
        import av  # type: ignore

        with av.open(str(media_path)) as c:
            if c.duration:
                return float(c.duration) / 1_000_000.0
    except Exception:
        pass
    try:
        ff = _ffmpeg_bin()
        proc = subprocess.run([ff, "-i", str(media_path)], capture_output=True, text=True)
        import re

        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr or "")
        if m:
            return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    except Exception:
        pass
    return 0.0


def ensure_wan_deps(need_lightning_sdk: bool = False) -> None:
    need_wan = False
    try:
        import diffusers  # noqa: F401
        import transformers  # noqa: F401
        import accelerate  # noqa: F401
        import sentencepiece  # noqa: F401
        import imageio_ffmpeg  # noqa: F401
        import cv2  # noqa: F401
        from diffusers import WanImageToVideoPipeline  # noqa: F401
    except Exception:
        need_wan = True
    need_sdk = False
    if need_lightning_sdk:
        try:
            import lightning_sdk  # noqa: F401
        except Exception:
            need_sdk = True
    if not need_wan and not need_sdk:
        return
    pkgs: list[str] = []
    if need_wan:
        pkgs.extend([
            "diffusers==0.36.0",
            "transformers==4.49.0",
            "accelerate==1.3.0",
            "huggingface-hub>=0.34.0,<1.0",
            "sentencepiece",
            "ftfy",
            "imageio>=2.36.0",
            "imageio-ffmpeg>=0.5.1",
            "opencv-python-headless",
        ])
    if need_sdk:
        pkgs.append("lightning-sdk>=2026.1.0")
    print(f"[StudioV9] Installing deps (keeping container torch/torchvision untouched): {' '.join(pkgs)}...", flush=True)
    t0 = time.time()
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    print(f"[StudioV9] Installed deps in {time.time() - t0:.1f}s!", flush=True)


def _fetch_latentsync_repo(ls_repo: Path) -> None:
    if (ls_repo / "configs" / "unet" / "stage2_512.yaml").exists():
        return
    git_bin = shutil.which("git")
    if git_bin:
        subprocess.run(
            [git_bin, "clone", "--depth", "1", "https://github.com/bytedance/LatentSync.git", str(ls_repo)],
            check=True,
        )
        return
    # Container images without git: download GitHub tarball cleanly via Python stdlib (~2 MB, <1s!)
    import tarfile
    import urllib.request

    tgz = Path("/tmp/latentsync_main.tar.gz")
    print("[StudioV9/LatentSync] Downloading LatentSync source tarball from GitHub...", flush=True)
    urllib.request.urlretrieve("https://github.com/bytedance/LatentSync/archive/refs/heads/main.tar.gz", str(tgz))
    extract_tmp = Path("/tmp/ls_extract")
    shutil.rmtree(extract_tmp, ignore_errors=True)
    with tarfile.open(tgz, "r:gz") as tf:
        tf.extractall(extract_tmp)
    extracted_dir = next(extract_tmp.glob("LatentSync-*"))
    shutil.rmtree(ls_repo, ignore_errors=True)
    shutil.move(str(extracted_dir), str(ls_repo))
    shutil.rmtree(extract_tmp, ignore_errors=True)
    tgz.unlink(missing_ok=True)


def setup_latentsync_env() -> tuple[Path, Path]:
    """
    Set up ByteDance/LatentSync-1.6 in an isolated Python 3.10 conda env on /tmp (350GB+ fast SSD).
    Returns (ls_python_exe, ls_repo_dir).
    """
    ls_repo = Path("/tmp/LatentSync")
    ls_env = Path("/tmp/ls_py310")
    ls_py = ls_env / "bin" / "python"
    ckpt_unet = ls_repo / "checkpoints" / "latentsync_unet.pt"
    ckpt_whisp = ls_repo / "checkpoints" / "whisper" / "tiny.pt"

    if ls_py.exists() and ckpt_unet.exists() and ckpt_whisp.exists():
        return ls_py, ls_repo

    t0 = time.time()
    print("[StudioV9/LatentSync] Setting up ByteDance/LatentSync-1.6 (Python 3.10 isolated env on SSD)...", flush=True)

    # 0. Ensure libGL, libglib2.0 & g++ (for insightface Cython extension) exist inside minimal PyTorch containers
    try:
        need_apt = (not shutil.which("g++")) or (not Path("/usr/lib/x86_64-linux-gnu/libGL.so.1").exists())
        if hasattr(os, "geteuid") and os.geteuid() == 0 and need_apt:
            print("[StudioV9/LatentSync] Installing container system libs (libgl1, libglib2.0-0, build-essential)...", flush=True)
            subprocess.run(
                ["bash", "-lc", "apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq libgl1 libglib2.0-0 build-essential"],
                capture_output=True,
                timeout=180,
            )
    except Exception:
        pass

    # 1. Fetch official LatentSync repo
    _fetch_latentsync_repo(ls_repo)

    # 2. Create Python 3.10 env with conda + conda-forge ffmpeg (fast & clean, zero Python version wheel conflicts!)
    conda_bin = (
        shutil.which("conda")
        or ("/opt/conda/bin/conda" if Path("/opt/conda/bin/conda").exists() else None)
        or "/home/zeus/miniconda3/bin/conda"
    )
    if not ls_py.exists():
        subprocess.run(
            [
                conda_bin, "create", "-y", "-q",
                "--override-channels", "-c", "conda-forge",
                "-p", str(ls_env), "python=3.10.13", "ffmpeg",
            ],
            check=True,
        )

    # 3. Install LatentSync 1.6 Python packages into ls_py310 (skip gradio/lpips UI bloat for faster setup!)
    pip_pkgs = [
        "torch==2.5.1",
        "torchvision==0.20.1",
        "numpy==1.26.4",
        "cython",
        "--extra-index-url", "https://download.pytorch.org/whl/cu121",
    ]
    subprocess.run([str(ls_py), "-m", "pip", "install", "-q"] + pip_pkgs, check=True)
    subprocess.run(
        [
            str(ls_py), "-m", "pip", "install", "-q",
            "diffusers==0.32.2",
            "transformers==4.48.0",
            "accelerate==0.26.1",
            "huggingface-hub==0.30.2",
            "einops==0.7.0",
            "omegaconf==2.3.0",
            "opencv-python-headless==4.9.0.80",
            "mediapipe==0.10.21",
            "python_speech_features==0.6",
            "librosa==0.10.1",
            "scenedetect==0.6.1",
            "ffmpeg-python==0.2.0",
            "imageio==2.31.1",
            "imageio-ffmpeg==0.5.1",
            "face-alignment==1.4.1",
            "numpy==1.26.4",
            "kornia==0.8.0",
            "insightface==0.7.3",
            "onnxruntime-gpu==1.21.0",
            "DeepCache==0.1.1",
            "decord==0.6.0",
            "matplotlib",
            "soundfile",
            "scipy",
            "tqdm",
            "av",
        ],
        check=True,
    )

    # 4. Download LatentSync-1.6 weights (~5 GB) directly via huggingface_hub
    if not (ckpt_unet.exists() and ckpt_whisp.exists()):
        dl_code = (
            "from huggingface_hub import hf_hub_download; "
            f"hf_hub_download('ByteDance/LatentSync-1.6', 'whisper/tiny.pt', local_dir='{ls_repo}/checkpoints'); "
            f"hf_hub_download('ByteDance/LatentSync-1.6', 'latentsync_unet.pt', local_dir='{ls_repo}/checkpoints'); "
            "print('LATENTSYNC_CKPTS_OK')"
        )
        subprocess.run([str(ls_py), "-c", dl_code], check=True)

    print(f"[StudioV9/LatentSync] Ready in {time.time() - t0:.1f}s!", flush=True)
    return ls_py, ls_repo


def _write_latentsync_batch_runner(ls_repo: Path) -> Path:
    """
    Writes a fast in-process batch runner into ls_repo so SD-VAE + LatentSync-1.6 UNet + Whisper + DeepCache
    load ONCE into L4 VRAM and lip-sync all 5-7 talking scenes back-to-back (~12-18s per scene instead of reloading!).
    """
    runner = ls_repo / "qf_batch_lipsync.py"
    runner.write_text(
        '''import gc
import json
import os
import shutil
import sys
import time
from pathlib import Path

import torch
from accelerate.utils import set_seed
from DeepCache import DeepCacheSDHelper
from diffusers import AutoencoderKL, DDIMScheduler
from omegaconf import OmegaConf

from latentsync.models.unet import UNet3DConditionModel
from latentsync.pipelines.lipsync_pipeline import LipsyncPipeline
from latentsync.whisper.audio2feature import Audio2Feature


def main() -> None:
    tasks_path = Path(sys.argv[1])
    out_json_path = Path(sys.argv[2])
    tasks = json.loads(tasks_path.read_text(encoding="utf-8"))
    if not tasks:
        out_json_path.write_text("{}", encoding="utf-8")
        return

    t_load = time.time()
    config = OmegaConf.load("configs/unet/stage2_512.yaml")
    is_fp16 = torch.cuda.is_available() and torch.cuda.get_device_capability()[0] > 7
    dtype = torch.float16 if is_fp16 else torch.float32

    scheduler = DDIMScheduler.from_pretrained("configs")
    whisper_path = "checkpoints/whisper/small.pt" if config.model.cross_attention_dim == 768 else "checkpoints/whisper/tiny.pt"
    audio_encoder = Audio2Feature(
        model_path=whisper_path,
        device="cuda",
        num_frames=config.data.num_frames,
        audio_feat_length=config.data.audio_feat_length,
    )
    vae = AutoencoderKL.from_pretrained("stabilityai/sd-vae-ft-mse", torch_dtype=dtype)
    vae.config.scaling_factor = 0.18215
    vae.config.shift_factor = 0

    unet, _ = UNet3DConditionModel.from_pretrained(
        OmegaConf.to_container(config.model),
        "checkpoints/latentsync_unet.pt",
        device="cpu",
    )
    unet = unet.to(dtype=dtype)

    pipeline = LipsyncPipeline(
        vae=vae,
        audio_encoder=audio_encoder,
        unet=unet,
        scheduler=scheduler,
    ).to("cuda")

    print(f"[StudioV9/LatentSync] Pipeline loaded in {time.time() - t_load:.1f}s (dtype={dtype})", flush=True)

    results = {}
    for idx, task in enumerate(tasks, start=1):
        sid = str(task["id"])
        vid_in = str(task["video_path"])
        aud_in = str(task["audio_path"])
        vid_out = str(task["video_out_path"])
        seed = int(task.get("seed") or 1247)
        steps = int(task.get("inference_steps") or 20)
        guidance = float(task.get("guidance_scale") or 1.5)
        tmp_dir = f"/tmp/ls_tmp_{sid}"
        t0 = time.time()
        helper = DeepCacheSDHelper(pipe=pipeline)
        helper.set_params(cache_interval=3, cache_branch_id=0)
        helper.enable()
        try:
            gc.collect()
            torch.cuda.empty_cache()
            set_seed(seed)
            pipeline(
                video_path=vid_in,
                audio_path=aud_in,
                video_out_path=vid_out,
                num_frames=config.data.num_frames,
                num_inference_steps=steps,
                guidance_scale=guidance,
                weight_dtype=dtype,
                width=config.data.resolution,
                height=config.data.resolution,
                mask_image_path=config.data.mask_image_path,
                temp_dir=tmp_dir,
            )
            dt = time.time() - t0
            ok = os.path.exists(vid_out) and os.path.getsize(vid_out) > 30_000
            results[sid] = {"ok": ok, "sec": round(dt, 1), "bytes": os.path.getsize(vid_out) if ok else 0}
            print(f"  [S2 {idx}/{len(tasks)}] LIP-SYNC {'OK' if ok else 'EMPTY'} {sid} in {dt:.1f}s!", flush=True)
        except Exception as exc:
            dt = time.time() - t0
            err = f"{type(exc).__name__}: {exc}"[:280]
            results[sid] = {"ok": False, "sec": round(dt, 1), "error": err}
            print(f"  [S2 {idx}/{len(tasks)}] Lip-sync skipped for {sid} ({dt:.1f}s): {err}", flush=True)
        finally:
            try:
                helper.disable()
            except Exception:
                pass
            if os.path.exists(tmp_dir):
                shutil.rmtree(tmp_dir, ignore_errors=True)

    out_json_path.write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
''',
        encoding="utf-8",
    )
    return runner


def _prepare_video_25fps(src_mp4: Path, dst_25fps_mp4: Path, ffmpeg_exe: str) -> None:
    """
    Convert Stage 1's 24fps Wan 2.2 video to clean 25fps yuv420p for LatentSync-1.6.
    LatentSync's native loop_video() runs InsightFace once on the unique frames and then smoothly
    ping-pongs them to match the exact Tamil speech Whisper frame count (zero audio/lip drift!).
    """
    cmd = [
        ffmpeg_exe, "-y", "-i", str(src_mp4),
        "-vf", "fps=25,format=yuv420p",
        "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
        str(dst_25fps_mp4),
    ]
    subprocess.run(cmd, check=True, capture_output=True, timeout=60)


def _prepare_audio_wav(src_audio: Path, dst_wav: Path, ffmpeg_exe: str) -> float:
    subprocess.run(
        [
            ffmpeg_exe, "-y", "-i", str(src_audio),
            "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le",
            str(dst_wav),
        ],
        check=True,
        capture_output=True,
        timeout=45,
    )
    return _ffprobe_duration(dst_wav)


def run_batch(
    job_dir: Path,
    out_dir: Path,
    engine_pref: str = "auto",
    enable_lipsync: bool = True,
    upload_prefix: str = "",
    teamspace_name: str = "general",
    org_name: str = "amazingworld000times-byte-org",
) -> None:
    os.environ["HF_XET_HIGH_PERFORMANCE"] = "1"
    os.environ.setdefault("HF_HOME", "/tmp/qf_hf_cache")
    os.environ.setdefault("HF_HUB_CACHE", "/tmp/qf_hf_cache/hub")

    ensure_wan_deps(need_lightning_sdk=bool(upload_prefix))

    import numpy as np
    import torch
    from diffusers.utils import export_to_video
    from PIL import Image, ImageOps

    if not torch.cuda.is_available():
        raise RuntimeError("No CUDA GPU attached to Lightning Job! Use Machine.L4 or Machine.T4.")

    gpu_name = torch.cuda.get_device_name(0)
    vram_gb = torch.cuda.get_device_properties(0).total_memory / (1024**3)
    cc_major, _ = torch.cuda.get_device_capability(0)
    print(
        f"[StudioV9] GPU={gpu_name} | VRAM={vram_gb:.1f}GB | sm_{cc_major} | pref={engine_pref} | lipsync={enable_lipsync}",
        flush=True,
    )

    manifest_path = job_dir / "manifest.json"
    items = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not items:
        print("[StudioV9] Empty manifest, exiting cleanly.", flush=True)
        return

    out_dir.mkdir(parents=True, exist_ok=True)
    stage0_dir = Path("/tmp/qf_stage0")
    stage0_dir.mkdir(parents=True, exist_ok=True)
    stage1_dir = Path("/tmp/qf_stage1")
    stage1_dir.mkdir(parents=True, exist_ok=True)

    # =========================================================================
    # STAGE 0: On-GPU Photorealistic Tamil Cinema Portraits (RealVisXL V5.0 Lightning!)
    # Eliminates Cloudflare 10k neuron exhaustion & random StockSnap fallback FOREVER!
    # =========================================================================
    def _has_clear_front_face(pil_image: "Image.Image") -> bool:
        try:
            import cv2  # type: ignore

            rgb = np.asarray(pil_image)
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            h_im, w_im = gray.shape[:2]
            cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
            min_w = max(72, int(w_im * 0.14))
            faces = cascade.detectMultiScale(gray, scaleFactor=1.08, minNeighbors=4, minSize=(min_w, min_w))
            for (fx, fy, fw, fh) in faces:
                if (fy + fh * 0.5) <= h_im * 0.78 and fw >= min_w:
                    return True
            return False
        except Exception:
            return True

    resolved_images: dict[str, Path] = {}
    need_gen_items: list[dict] = []
    for item in items:
        sid = str(item["id"])
        img_name = str(item.get("image") or "").strip()
        existing_p = (job_dir / img_name) if img_name else None
        if item.get("generate_image") or not existing_p or not existing_p.exists():
            need_gen_items.append(item)
        else:
            resolved_images[sid] = existing_p

    if need_gen_items:
        t_s0 = time.time()
        from diffusers import EulerDiscreteScheduler, StableDiffusionXLPipeline

        s0_model = "SG161222/RealVisXL_V5.0_Lightning"
        s0_dtype = torch.bfloat16 if cc_major >= 8 else torch.float16
        print(f"[StudioV9.1/Stage0] Loading {s0_model} ({s0_dtype}) for {len(need_gen_items)} Tamil cinema portrait(s)...", flush=True)
        sdxl = StableDiffusionXLPipeline.from_pretrained(
            s0_model,
            torch_dtype=s0_dtype,
            variant="fp16",
            use_safetensors=True,
            low_cpu_mem_usage=True,
        )
        # Official ByteDance SDXL-Lightning / RealVisXL Lightning scheduler: EulerDiscrete with trailing timesteps!
        # (Fixes harsh HDR / blown-out white forehead highlights caused by Karras sigmas on Lightning checkpoints!)
        sdxl.scheduler = EulerDiscreteScheduler.from_config(
            sdxl.scheduler.config,
            timestep_spacing="trailing",
        )
        if hasattr(sdxl, "vae") and hasattr(sdxl.vae, "enable_slicing"):
            sdxl.vae.enable_slicing()
        # Cast EVERY submodule uniformly to s0_dtype (fixes SG161222 text_encoder_2 float32/fp16 mismatch!)
        sdxl.to(device="cuda", dtype=s0_dtype)
        print(f"[StudioV9.1/Stage0] Loaded {s0_model} in {time.time() - t_s0:.1f}s!", flush=True)

        default_neg_img = (
            "cartoon, 3d render, anime, illustration, painting, harsh hdr, oversaturated, overexposed, "
            "white forehead patch, shiny plastic skin, harsh flash, western caucasian, modern skyscrapers, "
            "stock photo watermark, text, letters, logo, blurry, distorted face, extra fingers, "
            "cropped head, back of head, side profile, mask, sunglasses, lowres, ugly"
        )
        for idx0, item in enumerate(need_gen_items, start=1):
            sid = str(item["id"])
            orientation = str(item.get("orientation") or "portrait").strip().lower()
            iw, ih = (768, 1344) if orientation == "portrait" else (1344, 768)
            base_ip = str(item.get("image_prompt") or item.get("prompt") or "South Indian Tamil cinema portrait").strip()
            neg_ip = str(item.get("negative_image_prompt") or default_neg_img).strip()
            want_face = bool(enable_lipsync and item.get("lipsync", True))
            base_seed = int(item.get("seed") or (101 + idx0 * 31))

            best_img = None
            face_ok = False
            t_img = time.time()
            max_tries = 3 if want_face else 1
            for attempt in range(max_tries):
                p_cur = base_ip if attempt == 0 else (
                    f"Natural soft-lit close-up front-facing portrait looking at camera, full clear face centered, {base_ip}"
                )
                gen0 = torch.Generator(device="cuda").manual_seed(base_seed + attempt * 997)
                with torch.inference_mode():
                    cand = sdxl(
                        prompt=p_cur,
                        negative_prompt=neg_ip,
                        width=iw,
                        height=ih,
                        num_inference_steps=6,
                        guidance_scale=1.5,
                        generator=gen0,
                    ).images[0]
                best_img = cand
                if not want_face or _has_clear_front_face(cand):
                    face_ok = True
                    break
                print(f"  [S0 {idx0}/{len(need_gen_items)}] {sid} attempt {attempt + 1}: face not centered/front-facing, retrying...", flush=True)

            if best_img is not None:
                s0_jpg = stage0_dir / f"{sid}.jpg"
                still_out = out_dir / f"{sid}_still.jpg"
                best_img.convert("RGB").save(s0_jpg, format="JPEG", quality=94)
                shutil.copy2(s0_jpg, still_out)
                resolved_images[sid] = s0_jpg
                print(
                    f"  [S0 {idx0}/{len(need_gen_items)}] OK {sid}: {iw}x{ih} RealVisXL portrait "
                    f"(face_verified={face_ok}, {s0_jpg.stat().st_size // 1024} KB) in {time.time() - t_img:.1f}s!",
                    flush=True,
                )

        del sdxl
        gc.collect()
        torch.cuda.empty_cache()

    # =========================================================================
    # STAGE 1: Real Live-Action Cinema Motion (Wan 2.2 TI2V-5B on L4 22GB!)
    # =========================================================================
    t_load = time.time()
    vae = None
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

    print(f"[StudioV9/Stage1] Loaded {model_id} ({engine}) in {time.time() - t_load:.1f}s! Animating {len(items)} scene(s)...", flush=True)

    stage1_ok: dict[str, Path] = {}
    results_by_id: dict[str, dict] = {}
    ff_bin = _ffmpeg_bin()

    for idx, item in enumerate(items, start=1):
        sid = str(item["id"])
        img_p = resolved_images.get(sid) or (job_dir / str(item.get("image") or ""))
        s1_mp4 = stage1_dir / f"{sid}_s1.mp4"
        final_mp4 = out_dir / f"{sid}.mp4"
        if not img_p or not img_p.exists():
            print(f"  [S1 {idx}/{len(items)}] SKIP {sid}: image missing", flush=True)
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
                tw, th = (512, 896) if orientation == "portrait" else (896, 512)
                w, h = (tw // mod) * mod, (th // mod) * mod
                nf = max(25, min(81, ((int(item.get("num_frames") or 61) - 1) // 4) * 4 + 1))
                steps = max(14, min(32, int(item.get("num_inference_steps") or 18)))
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
                export_to_video(frames, str(s1_mp4), fps=24)
            elif engine == "ltx":
                w, h = (384, 640) if orientation == "portrait" else (640, 384)
                pil_fit = ImageOps.fit(pil_img, (w, h), Image.Resampling.LANCZOS)
                with torch.inference_mode():
                    frames = pipe(
                        image=pil_fit, prompt=prompt, negative_prompt=neg,
                        width=w, height=h, num_frames=65, num_inference_steps=22,
                        guidance_scale=3.5, decode_timestep=0.05, decode_noise_scale=0.025, generator=gen,
                    ).frames[0]
                export_to_video(frames, str(s1_mp4), fps=24)
            else:
                w, h = (448, 768) if orientation == "portrait" else (768, 448)
                pil_fit = ImageOps.fit(pil_img, (w, h), Image.Resampling.LANCZOS)
                with torch.inference_mode():
                    frames = pipe(
                        pil_fit, width=w, height=h, num_frames=25, num_inference_steps=20,
                        decode_chunk_size=4, motion_bucket_id=165, noise_aug_strength=0.04, generator=gen,
                    ).frames[0]
                raw_p = stage1_dir / f"{sid}_raw.mp4"
                export_to_video(frames, str(raw_p), fps=8)
                subprocess.run(
                    [
                        ff_bin, "-y", "-i", str(raw_p),
                        "-vf", "minterpolate=fps=24:mi_mode=blend",
                        "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
                        str(s1_mp4),
                    ],
                    check=True,
                    capture_output=True,
                )
                raw_p.unlink(missing_ok=True)

            shutil.copy2(s1_mp4, final_mp4)
            stage1_ok[sid] = s1_mp4
            dt = time.time() - t0
            print(f"  [S1 {idx}/{len(items)}] OK {sid}: {w}x{h} ({engine}, {s1_mp4.stat().st_size/1024:.0f} KB) in {dt:.1f}s!", flush=True)
            results_by_id[sid] = {
                "id": sid,
                "ok": True,
                "lipsynced": False,
                "engine": f"Lightning {gpu_name} / {model_id}",
                "sec": round(dt, 1),
            }
        except Exception as exc:
            print(f"  [S1 {idx}/{len(items)}] FAIL {sid}: {exc}", flush=True)
            results_by_id[sid] = {"id": sid, "ok": False, "lipsynced": False, "error": str(exc)[:240]}

    # Free Stage 1 Wan 2.2 VRAM COMPLETELY before Stage 2 LatentSync-1.6!
    del pipe, vae
    gc.collect()
    torch.cuda.empty_cache()

    # =========================================================================
    # STAGE 2: ByteDance/LatentSync-1.6 True Audio-Driven Tamil Lip-Sync!
    # =========================================================================
    lipsync_items = [
        it for it in items
        if enable_lipsync
        and it.get("lipsync", True)
        and it.get("audio")
        and str(it["id"]) in stage1_ok
        and (job_dir / str(it["audio"])).exists()
    ]
    if lipsync_items:
        try:
            ls_py, ls_repo = setup_latentsync_env()
            runner_py = _write_latentsync_batch_runner(ls_repo)
            ls_ffmpeg = str(ls_py.parent / "ffmpeg")
            if not os.path.exists(ls_ffmpeg):
                ls_ffmpeg = ff_bin

            ls_env = os.environ.copy()
            ls_env["PATH"] = f"{ls_py.parent}:{ls_env.get('PATH', '')}"
            ls_env["HF_HOME"] = os.environ.get("HF_HOME", "/tmp/qf_hf_cache")
            ls_env["PYTHONPATH"] = f"{ls_repo}:{ls_env.get('PYTHONPATH', '')}"

            ls_tasks = []
            aud_durs: dict[str, float] = {}
            for item in lipsync_items:
                sid = str(item["id"])
                s1_mp4 = stage1_ok[sid]
                src_audio = job_dir / str(item["audio"])
                wav_p = stage1_dir / f"{sid}_audio.wav"
                prep_mp4 = stage1_dir / f"{sid}_25fps.mp4"
                ls_out = stage1_dir / f"{sid}_lipsync.mp4"
                try:
                    aud_dur = _prepare_audio_wav(src_audio, wav_p, ls_ffmpeg)
                    if aud_dur < 0.8:
                        print(f"  [S2] SKIP {sid}: audio too short ({aud_dur:.2f}s)", flush=True)
                        continue
                    _prepare_video_25fps(s1_mp4, prep_mp4, ls_ffmpeg)
                    aud_durs[sid] = aud_dur
                    ls_tasks.append(
                        {
                            "id": sid,
                            "video_path": str(prep_mp4),
                            "audio_path": str(wav_p),
                            "video_out_path": str(ls_out),
                            "seed": int(item.get("seed") or 1247),
                            "inference_steps": 16,
                            "guidance_scale": 1.5,
                        }
                    )
                except Exception as prep_exc:
                    print(f"  [S2] Prep skipped for {sid} (keeping Wan 2.2): {str(prep_exc)[:200]}", flush=True)

            if ls_tasks:
                tasks_json = stage1_dir / "ls_tasks.json"
                results_json = stage1_dir / "ls_results.json"
                tasks_json.write_text(json.dumps(ls_tasks, indent=2), encoding="utf-8")
                print(
                    f"[StudioV9/Stage2] Running ByteDance/LatentSync-1.6 batch on {len(ls_tasks)} talking scene(s)...",
                    flush=True,
                )
                proc = subprocess.run(
                    [str(ls_py), str(runner_py), str(tasks_json), str(results_json)],
                    cwd=str(ls_repo),
                    env=ls_env,
                    timeout=max(600, len(ls_tasks) * 300),
                )
                if proc.returncode != 0:
                    print(f"[StudioV9/Stage2] Batch runner exited with rc={proc.returncode}", flush=True)
                if results_json.exists():
                    ls_res_map = json.loads(results_json.read_text(encoding="utf-8"))
                    for t_item in ls_tasks:
                        sid = str(t_item["id"])
                        ls_out = Path(t_item["video_out_path"])
                        final_mp4 = out_dir / f"{sid}.mp4"
                        r_info = ls_res_map.get(sid) or {}
                        if r_info.get("ok") and ls_out.exists() and ls_out.stat().st_size > 30_000:
                            shutil.copy2(ls_out, final_mp4)
                            results_by_id[sid]["lipsynced"] = True
                            results_by_id[sid]["engine"] = f"Lightning {gpu_name} / Wan2.2 + LatentSync-1.6"
                            results_by_id[sid]["lipsync_sec"] = r_info.get("sec", 0.0)
                            results_by_id[sid]["audio_sec"] = round(aud_durs.get(sid, 0.0), 2)
                        elif r_info.get("error"):
                            results_by_id[sid]["lipsync_note"] = str(r_info["error"])[:220]
        except Exception as setup_exc:
            print(f"[StudioV9/Stage2] LatentSync setup failed (all Wan 2.2 clips still preserved!): {str(setup_exc)[:300]}", flush=True)

    results = list(results_by_id.values())
    (out_dir / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    ok_cnt = sum(1 for r in results if r.get("ok"))
    ls_cnt = sum(1 for r in results if r.get("lipsynced"))
    print(f"[StudioV9] DONE: {ok_cnt}/{len(items)} real Wan 2.2 clips ({ls_cnt} Tamil audio lip-synced) on {gpu_name}!", flush=True)

    # When running as a serverless Container Job (1-year Service Account), upload outputs straight to Teamspace Drive!
    if upload_prefix:
        from lightning_sdk import Teamspace

        ts_obj = Teamspace(name=teamspace_name, org=org_name)
        rel_base = upload_prefix.strip("/")
        uploaded = 0
        for p in sorted(out_dir.iterdir()):
            if p.is_file() and (p.suffix in (".mp4", ".jpg") or p.name == "results.json"):
                remote_rel = f"{rel_base}/{p.name}"
                ts_obj.upload_file(str(p), remote_rel)
                uploaded += 1
        print(f"[StudioV9] Uploaded {uploaded} artifact file(s) to {org_name}/{teamspace_name}/{rel_base}!", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--job-dir", required=True)
    ap.add_argument("--out-dir", default="./qf_out")
    ap.add_argument("--engine", default="auto")
    ap.add_argument("--no-lipsync", action="store_true")
    ap.add_argument("--upload-prefix", default="")
    ap.add_argument("--teamspace", default="general")
    ap.add_argument("--org", default="amazingworld000times-byte-org")
    args = ap.parse_args()
    run_batch(
        Path(args.job_dir),
        Path(args.out_dir),
        engine_pref=args.engine,
        enable_lipsync=not args.no_lipsync,
        upload_prefix=args.upload_prefix,
        teamspace_name=args.teamspace,
        org_name=args.org,
    )


if __name__ == "__main__":
    main()
