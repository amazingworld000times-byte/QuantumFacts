"""
Studio V10 — 24/7 Serverless Unified Full-Body Audio-to-Video Cinema Engine for Lightning AI Jobs.

Primary Architecture (--engine longcat_avatar, default on Machine.L40S 48GB):
  - Stage 0 (Photorealistic South Indian Cinema Keyframes):
      SG161222/RealVisXL_V5.0_Lightning (bfloat16, EulerDiscrete trailing, 6 steps, guidance=1.5)
      Generates medium-wide & 3/4 cinema frames in deep real environments with natural character eye-lines
      (NO stiff passport mugshots, NO Cloudflare 429 fallback!).
  - Stage 1 (Unified Full-Body + Facial Acting + Exact Tamil Lip-Sync — ONE PASS!):
      meituan-longcat/LongCat-Video-Avatar-1.6 (INT8 weight-only DiT + 8-step DMD/OPSD mixed LoRA +
      native Whisper-Large-v3 Tamil audio encoder, 25fps autoregressive forward continuation).
      Animates full body, hands, props, head turns, jaw, cheeks, eyebrows, eyes & exact Tamil lips in ONE
      coherent forward pass matching exact speech duration (ZERO ping-pong rewind, ZERO pasted-on 2D mouth mask!).

Legacy Fallback (--engine wan22 / ltx / svd_xt on Machine.L4 24GB):
  - Preserved cleanly for explicit override / fallback runs.
"""
from __future__ import annotations

import argparse
import gc
import json
import math
import os
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path
from typing import Any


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


def _ensure_system_ffmpeg_libs() -> None:
    try:
        need_ff = not shutil.which("ffmpeg")
        need_snd = not Path("/usr/lib/x86_64-linux-gnu/libsndfile.so.1").exists()
        if hasattr(os, "geteuid") and os.geteuid() == 0 and (need_ff or need_snd):
            print("[StudioV10] Installing container system libs (ffmpeg, libsndfile1)...", flush=True)
            subprocess.run(
                ["bash", "-lc", "apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ffmpeg libsndfile1"],
                capture_output=True,
                timeout=180,
            )
    except Exception as exc:
        print(f"[StudioV10] Optional apt-get note: {exc}", flush=True)


def ensure_base_deps(engine_pref: str, need_lightning_sdk: bool = False) -> None:
    """Install core Python packages while keeping container PyTorch/TorchVision/CUDA untouched."""
    is_longcat = engine_pref in ("longcat_avatar", "longcat", "avatar", "avatar16", "auto")
    pkgs: list[str] = []

    def _missing(mod: str) -> bool:
        try:
            __import__(mod)
            return False
        except Exception:
            return True

    if is_longcat:
        want = [
            ("diffusers", "diffusers==0.35.1"),
            ("transformers", "transformers==4.49.0"),
            ("accelerate", "accelerate==1.3.0"),
            ("huggingface_hub", "huggingface-hub>=0.34.0,<1.0"),
            ("safetensors", "safetensors"),
            ("einops", "einops==0.8.0"),
            ("ftfy", "ftfy==6.2.0"),
            ("sentencepiece", "sentencepiece"),
            ("loguru", "loguru"),
            ("psutil", "psutil"),
            ("av", "av"),
            ("cv2", "opencv-python-headless"),
            ("imageio", "imageio>=2.36.0"),
            ("imageio_ffmpeg", "imageio-ffmpeg>=0.5.1"),
            ("librosa", "librosa"),
            ("soundfile", "soundfile"),
            ("scipy", "scipy"),
            ("soxr", "soxr"),
            ("pyloudnorm", "pyloudnorm"),
        ]
    else:
        want = [
            ("diffusers", "diffusers==0.36.0"),
            ("transformers", "transformers==4.49.0"),
            ("accelerate", "accelerate==1.3.0"),
            ("huggingface_hub", "huggingface-hub>=0.34.0,<1.0"),
            ("sentencepiece", "sentencepiece"),
            ("ftfy", "ftfy"),
            ("imageio", "imageio>=2.36.0"),
            ("imageio_ffmpeg", "imageio-ffmpeg>=0.5.1"),
            ("cv2", "opencv-python-headless"),
        ]
    for mod, spec in want:
        if _missing(mod):
            pkgs.append(spec)
    if need_lightning_sdk and _missing("lightning_sdk"):
        # Pin 2026.12.2: 2026.12.10 broke Service Account Organization resolution in Teamspace(name=..., org=...)!
        pkgs.append("lightning-sdk==2026.12.2")

    if not pkgs:
        return
    print(f"[StudioV10] Installing deps (keeping container torch untouched): {' '.join(pkgs)}...", flush=True)
    t0 = time.time()
    # Keep numpy<2.0 to avoid ABI mismatches with librosa/av/opencv
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "numpy<2.0", *pkgs], check=True)
    print(f"[StudioV10] Installed deps in {time.time() - t0:.1f}s!", flush=True)


def _install_flash_attn_or_xformers() -> bool:
    """
    Install prebuilt flash_attn 2.7.4.post1 wheel matching exact container Python + PyTorch + CXX11 ABI (~4s, zero compile!).
    Returns True if FlashAttention-2 is ready, False if falling back to xformers.
    """
    try:
        import flash_attn  # noqa: F401

        print(f"[StudioV10/LongCat] flash_attn already installed ({getattr(flash_attn, '__version__', 'ok')}).", flush=True)
        return True
    except Exception:
        pass

    import torch

    py_tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
    torch_mm = ".".join(torch.__version__.split(".")[:2])
    abi_tag = "TRUE" if bool(getattr(torch._C, "_GLIBCXX_USE_CXX11_ABI", False)) else "FALSE"
    whl_name = f"flash_attn-2.7.4.post1+cu12torch{torch_mm}cxx11abi{abi_tag}-{py_tag}-{py_tag}-linux_x86_64.whl"
    whl_url = f"https://github.com/Dao-AILab/flash-attention/releases/download/v2.7.4.post1/{whl_name}"
    print(f"[StudioV10/LongCat] Installing prebuilt FlashAttention-2 wheel: {whl_name}...", flush=True)
    t0 = time.time()
    res = subprocess.run(
        [sys.executable, "-m", "pip", "install", "-q", "--no-deps", whl_url],
        capture_output=True,
        text=True,
    )
    if res.returncode == 0:
        try:
            import flash_attn  # noqa: F401

            print(f"[StudioV10/LongCat] FlashAttention-2 ready in {time.time() - t0:.1f}s!", flush=True)
            return True
        except Exception as imp_exc:
            print(f"[StudioV10/LongCat] flash_attn import check failed ({imp_exc}); falling back to xformers...", flush=True)
    else:
        print(f"[StudioV10/LongCat] Prebuilt flash_attn wheel unavailable ({res.stderr[:220]}); falling back to xformers...", flush=True)

    # Fallback: xformers (LongCat Attention natively supports enable_xformers=True!)
    try:
        import xformers.ops  # noqa: F401

        return False
    except Exception:
        print("[StudioV10/LongCat] Installing xformers fallback...", flush=True)
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-deps", "xformers"], check=True)
        return False


def _fetch_longcat_repo(repo_dir: Path) -> None:
    if (repo_dir / "longcat_video" / "pipeline_longcat_video_avatar.py").exists():
        return
    git_bin = shutil.which("git")
    if git_bin:
        subprocess.run(
            [git_bin, "clone", "--depth", "1", "https://github.com/meituan-longcat/LongCat-Video.git", str(repo_dir)],
            check=True,
        )
        return
    tgz = Path("/tmp/longcat_video_main.tar.gz")
    print("[StudioV10/LongCat] Downloading LongCat-Video source tarball from GitHub...", flush=True)
    urllib.request.urlretrieve("https://github.com/meituan-longcat/LongCat-Video/archive/refs/heads/main.tar.gz", str(tgz))
    extract_tmp = Path("/tmp/lc_extract")
    shutil.rmtree(extract_tmp, ignore_errors=True)
    with tarfile.open(tgz, "r:gz") as tf:
        tf.extractall(extract_tmp)
    extracted_dir = next(extract_tmp.glob("LongCat-Video-*"))
    shutil.rmtree(repo_dir, ignore_errors=True)
    shutil.move(str(extracted_dir), str(repo_dir))
    shutil.rmtree(extract_tmp, ignore_errors=True)
    tgz.unlink(missing_ok=True)


def _download_longcat_weights(weights_root: Path) -> tuple[Path, Path]:
    """
    Selectively download ONLY required weights (~47 GB total, skipping ~53 GB of unused BF16/Flax/T2V weights!):
      - LongCat-Video: tokenizer/, text_encoder/, vae/
      - LongCat-Video-Avatar-1.6: base_model_int8/, loraA/, loraB/, scheduler/, whisper-large-v3 (safetensors only!)
    """
    from huggingface_hub import snapshot_download

    base_dir = weights_root / "LongCat-Video"
    avatar_dir = weights_root / "LongCat-Video-Avatar-1.6"
    base_dir.mkdir(parents=True, exist_ok=True)
    avatar_dir.mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    print("[StudioV10/LongCat] Downloading shared tokenizer + UMT5 text_encoder + Wan VAE...", flush=True)
    snapshot_download(
        repo_id="meituan-longcat/LongCat-Video",
        local_dir=str(base_dir),
        allow_patterns=["tokenizer/*", "text_encoder/*", "vae/*"],
    )
    print(f"[StudioV10/LongCat] Shared base ready in {time.time() - t0:.1f}s!", flush=True)

    t1 = time.time()
    print("[StudioV10/LongCat] Downloading LongCat-Video-Avatar-1.6 (INT8 DiT + DMD/OPSD LoRAs + Whisper-Large-v3)...", flush=True)
    snapshot_download(
        repo_id="meituan-longcat/LongCat-Video-Avatar-1.6",
        local_dir=str(avatar_dir),
        allow_patterns=[
            "base_model_int8/*",
            "loraA/*",
            "loraB/*",
            "scheduler/*",
            "whisper-large-v3/config.json",
            "whisper-large-v3/generation_config.json",
            "whisper-large-v3/preprocessor_config.json",
            "whisper-large-v3/tokenizer*",
            "whisper-large-v3/vocab.json",
            "whisper-large-v3/merges.txt",
            "whisper-large-v3/normalizer.json",
            "whisper-large-v3/added_tokens.json",
            "whisper-large-v3/special_tokens_map.json",
            "whisper-large-v3/model.safetensors",
        ],
    )
    print(f"[StudioV10/LongCat] Avatar-1.6 INT8 weights ready in {time.time() - t1:.1f}s!", flush=True)
    return base_dir, avatar_dir


def _load_quantized_dit_lowmem(avatar_dir: Path, cp_split_hw: list[int], use_flashattn2: bool) -> Any:
    """
    Low-RAM loader for LongCat-Video-Avatar-1.6 INT8 DiT:
    Uses meta-device construction + assign=True shard loading (~16 GB CPU RAM instead of 54+ GB naive FP32 init!).
    """
    import torch
    import torch.nn as nn
    from safetensors.torch import load_file

    from longcat_video.modules.avatar.longcat_video_dit_avatar import LongCatVideoAvatarTransformer3DModel
    from longcat_video.modules.quantization import DEFAULT_SKIP_PATTERNS, QuantizedLinear

    q_dir = avatar_dir / "base_model_int8"
    cfg = json.loads((q_dir / "config.json").read_text(encoding="utf-8"))
    for k in ("_class_name", "architectures", "_diffusers_version", "model_max_length"):
        cfg.pop(k, None)
    cfg["cp_split_hw"] = cp_split_hw
    cfg["enable_flashattn3"] = False
    cfg["enable_flashattn2"] = bool(use_flashattn2)
    cfg["enable_xformers"] = not bool(use_flashattn2)

    with torch.device("meta"):
        model = LongCatVideoAvatarTransformer3DModel(**cfg)
        modules_to_replace: dict[str, QuantizedLinear] = {}
        for name, module in model.named_modules():
            if isinstance(module, nn.Linear):
                if not any(pat in name for pat in DEFAULT_SKIP_PATTERNS):
                    modules_to_replace[name] = QuantizedLinear(
                        module.in_features, module.out_features, bias=(module.bias is not None)
                    )
        for name, ql in modules_to_replace.items():
            parts = name.split(".")
            parent = model
            for part in parts[:-1]:
                parent = getattr(parent, part)
            setattr(parent, parts[-1], ql)

    index_path = q_dir / "quantized_model.safetensors.index.json"
    state_dict: dict[str, torch.Tensor] = {}
    if index_path.exists():
        idx_data = json.loads(index_path.read_text(encoding="utf-8"))
        shard_files = sorted(set(idx_data["weight_map"].values()))
    else:
        shard_files = sorted(f.name for f in q_dir.glob("*.safetensors") if "index" not in f.name)

    for sf in shard_files:
        state_dict.update(load_file(str(q_dir / sf), device="cpu"))

    model.load_state_dict(state_dict, strict=True, assign=True)
    del state_dict
    gc.collect()
    model.eval()

    for _, module in model.named_modules():
        if isinstance(module, QuantizedLinear):
            continue
        for _, param in module.named_parameters(recurse=False):
            if param.dtype == torch.float32:
                param.data = param.data.to(torch.bfloat16)
    return model


def _strip_hallucinated_bottom_text(frames_uint8: Any, src_pil: Any) -> Any:
    """
    Safety guard against distilled video models occasionally hallucinating white gibberish subtitles
    in the bottom 15% center band: compares high-contrast bright-pixel surge in bottom-center vs
    clean Stage 0 image; if detected, cleanly crops bottom 15% and Lanczos-rescales back to WxH!
    """
    import cv2
    import numpy as np

    if frames_uint8 is None or len(frames_uint8) < 5:
        return frames_uint8
    h, w = frames_uint8.shape[1], frames_uint8.shape[2]
    src_np = np.asarray(src_pil.resize((w, h)))
    y0, y1 = int(h * 0.82), int(h * 0.98)
    x0, x1 = int(w * 0.15), int(w * 0.85)
    src_band = cv2.cvtColor(src_np[y0:y1, x0:x1], cv2.COLOR_RGB2GRAY)
    src_bright = float((src_band > 225).mean())

    # Check 3 mid/late frames for sudden bright white text strokes in bottom center
    surge_hits = 0
    for fi in (len(frames_uint8) // 4, len(frames_uint8) // 2, (len(frames_uint8) * 3) // 4):
        band = cv2.cvtColor(frames_uint8[fi, y0:y1, x0:x1], cv2.COLOR_RGB2GRAY)
        bright_ratio = float((band > 225).mean())
        edges = cv2.Canny(band, 120, 240)
        edge_ratio = float((edges > 0).mean())
        if (bright_ratio - src_bright) >= 0.015 and edge_ratio >= 0.035:
            surge_hits += 1

    if surge_hits >= 2:
        crop_h = int(h * 0.84)
        crop_w = int(w * 0.84)
        cx0 = (w - crop_w) // 2
        cleaned = np.empty_like(frames_uint8)
        for i in range(len(frames_uint8)):
            sub = frames_uint8[i, 0:crop_h, cx0 : cx0 + crop_w]
            cleaned[i] = cv2.resize(sub, (w, h), interpolation=cv2.INTER_LANCZOS4)
        print(f"    [V10/SubtitleGuard] Detected & cleanly cropped hallucinated bottom text band ({w}x{h})!", flush=True)
        return cleaned
    return frames_uint8


def _encode_frames_with_audio(
    frames_uint8: Any,
    out_mp4: Path,
    audio_path: Path | None,
    fps: int,
    ffmpeg_exe: str,
) -> None:
    """Encode [T, H, W, 3] uint8 RGB frames into crisp H.264 25fps MP4 (muxed with exact Tamil audio if provided)."""
    import imageio

    tmp_vid = out_mp4.with_suffix(".raw.mp4")
    writer = imageio.get_writer(
        str(tmp_vid),
        fps=fps,
        codec="libx264",
        quality=None,
        ffmpeg_params=["-crf", "17", "-preset", "fast", "-pix_fmt", "yuv420p"],
    )
    try:
        for fr in frames_uint8:
            writer.append_data(fr)
    finally:
        writer.close()

    if audio_path and audio_path.exists():
        subprocess.run(
            [
                ffmpeg_exe, "-y",
                "-i", str(tmp_vid),
                "-i", str(audio_path),
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
                "-shortest",
                "-movflags", "+faststart",
                str(out_mp4),
            ],
            check=True,
            capture_output=True,
            timeout=90,
        )
        tmp_vid.unlink(missing_ok=True)
    else:
        shutil.move(str(tmp_vid), str(out_mp4))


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


def _run_stage1_longcat_avatar(
    *,
    items: list[dict[str, Any]],
    resolved_images: dict[str, Path],
    job_dir: Path,
    out_dir: Path,
    stage1_dir: Path,
    enable_lipsync: bool,
    gpu_name: str,
    ff_bin: str,
) -> dict[str, dict[str, Any]]:
    """
    Studio V10 Primary Engine: meituan-longcat/LongCat-Video-Avatar-1.6 (INT8 + 8-Step DMD/OPSD LoRA + Whisper-Large-v3).
    - Pre-encodes all prompts with UMT5-XXL and immediately frees 11.3 GB VRAM BEFORE loading DiT!
    - Generates 25fps full-body + hands + head + jaw + eyebrows + exact Tamil lip-sync forward for full audio duration!
    """
    import librosa
    import numpy as np
    import PIL.Image
    import torch
    import torch.distributed as dist
    from PIL import ImageOps
    from transformers import AutoTokenizer, UMT5EncoderModel

    t_setup = time.time()
    use_fa2 = _install_flash_attn_or_xformers()
    lc_repo = Path("/tmp/LongCat-Video")
    _fetch_longcat_repo(lc_repo)
    if str(lc_repo) not in sys.path:
        sys.path.insert(0, str(lc_repo))

    weights_root = Path("/tmp/lc_weights")
    base_dir, avatar_dir = _download_longcat_weights(weights_root)

    from longcat_video.audio_process import get_audio_encoder, get_audio_feature_extractor
    from longcat_video.context_parallel import context_parallel_util
    from longcat_video.modules.autoencoder_kl_wan import AutoencoderKLWan
    from longcat_video.modules.scheduling_flow_match_euler_discrete import FlowMatchEulerDiscreteScheduler
    from longcat_video.pipeline_longcat_video_avatar import LongCatVideoAvatarPipeline

    # 1. Single-GPU distributed init required by LongCat context_parallel_util
    if not dist.is_initialized():
        os.environ["RANK"] = "0"
        os.environ["WORLD_SIZE"] = "1"
        os.environ["MASTER_ADDR"] = "127.0.0.1"
        os.environ["MASTER_PORT"] = "29507"
        torch.cuda.set_device(0)
        dist.init_process_group(backend="nccl", init_method="tcp://127.0.0.1:29507", rank=0, world_size=1)
    context_parallel_util.init_context_parallel(context_parallel_size=1, global_rank=0, world_size=1)
    cp_split_hw = context_parallel_util.get_optimal_split(1)

    # 2. Pre-encode ALL scene prompts with UMT5-XXL first, then FREE 11.3 GB VRAM + 22 GB RAM!
    t_txt = time.time()
    print(f"[StudioV10/LongCat] Pre-encoding {len(items)} scene prompt(s) with UMT5-XXL (then freeing 11GB VRAM)...", flush=True)
    tokenizer = AutoTokenizer.from_pretrained(str(base_dir), subfolder="tokenizer")
    text_encoder = UMT5EncoderModel.from_pretrained(str(base_dir), subfolder="text_encoder", torch_dtype=torch.bfloat16)
    d_model = int(text_encoder.config.d_model)
    text_encoder = text_encoder.to("cuda")
    text_encoder.eval()

    # Build minimal helper pipe just to reuse LongCat's exact _get_t5_prompt_embeds normalization!
    def _encode_one_prompt(prompt_str: str, max_seq: int = 512) -> tuple[torch.Tensor, torch.Tensor]:
        import html
        import re as _re
        import ftfy

        s = ftfy.fix_text(prompt_str or "")
        s = html.unescape(html.unescape(s))
        s = _re.sub(r"\s+", " ", s).strip()
        text_inputs = tokenizer(
            [s],
            padding="max_length",
            max_length=max_seq,
            truncation=True,
            add_special_tokens=True,
            return_attention_mask=True,
            return_tensors="pt",
        )
        ids = text_inputs.input_ids.to("cuda")
        mask = text_inputs.attention_mask.to("cuda")
        with torch.inference_mode():
            embeds = text_encoder(ids, mask).last_hidden_state
        embeds = embeds.to(dtype=torch.bfloat16).unsqueeze(1).cpu()
        return embeds, mask.cpu()

    cached_embeds: dict[str, tuple[torch.Tensor, torch.Tensor]] = {}
    for item in items:
        p_txt = str(item.get("prompt") or "Photorealistic 35mm South Indian Tamil live-action cinema scene.").strip()
        if p_txt not in cached_embeds:
            cached_embeds[p_txt] = _encode_one_prompt(p_txt)

    del text_encoder
    gc.collect()
    torch.cuda.empty_cache()
    print(f"[StudioV10/LongCat] Pre-encoded {len(cached_embeds)} unique prompt(s) in {time.time() - t_txt:.1f}s & freed UMT5 VRAM!", flush=True)

    # 3. Load INT8 DiT + 8-step Mixed DMD/OPSD LoRAs + Wan VAE + Whisper-Large-v3
    t_dit = time.time()
    print(f"[StudioV10/LongCat] Loading INT8 DiT + DMD/OPSD 8-step LoRAs (flash_attn2={use_fa2})...", flush=True)
    dit = _load_quantized_dit_lowmem(avatar_dir, cp_split_hw=cp_split_hw, use_flashattn2=use_fa2)
    dit = dit.to("cuda")

    dmd_lora = str(avatar_dir / "loraA" / "lora.safetensors")
    opsd_lora = str(avatar_dir / "loraB" / "lora.safetensors")
    dit.load_lora(dmd_lora, "dmd", multiplier=1.0, lora_network_dim=128, lora_network_alpha=64)
    dit.load_lora(opsd_lora, "opsd", multiplier=1.0, lora_network_dim=128, lora_network_alpha=64)
    for ln in dit.lora_dict.values():
        ln.to(device="cuda", dtype=torch.bfloat16)
    dit.enable_lora_mix("dmd", "opsd", 1.0, 4)

    vae = AutoencoderKLWan.from_pretrained(str(base_dir), subfolder="vae", torch_dtype=torch.bfloat16).to("cuda")
    scheduler = FlowMatchEulerDiscreteScheduler.from_pretrained(str(avatar_dir), subfolder="scheduler")
    whisper_dir = str(avatar_dir / "whisper-large-v3")
    audio_encoder = get_audio_encoder(whisper_dir, "avatar-v1.5").to("cuda")
    audio_feature_extractor = get_audio_feature_extractor(whisper_dir, "avatar-v1.5")

    class _DummyTextEncoder:
        def __init__(self, dm: int):
            self.config = type("Cfg", (), {"d_model": dm})()
            self.dtype = torch.bfloat16

        def to(self, *args: Any, **kwargs: Any) -> "_DummyTextEncoder":
            return self

    pipe = LongCatVideoAvatarPipeline(
        tokenizer=tokenizer,
        text_encoder=_DummyTextEncoder(d_model),
        vae=vae,
        scheduler=scheduler,
        dit=dit,
        audio_encoder=audio_encoder,
        audio_feature_extractor=audio_feature_extractor,
        model_type="avatar-v1.5",
    )
    pipe.to("cuda")

    # Override encode_prompt to serve our pre-encoded cached UMT5 tensors (zero UMT5 VRAM needed!)
    def _cached_encode_prompt(
        prompt: Any,
        negative_prompt: Any = None,
        do_classifier_free_guidance: bool = False,
        num_videos_per_prompt: int = 1,
        max_sequence_length: int = 512,
        device: Any = None,
        dtype: Any = None,
    ):
        key = prompt[0] if isinstance(prompt, list) else str(prompt)
        emb_cpu, mask_cpu = cached_embeds.get(key) or next(iter(cached_embeds.values()))
        dev = device or torch.device("cuda")
        dt = dtype or torch.bfloat16
        emb = emb_cpu.to(device=dev, dtype=dt)
        msk = mask_cpu.to(device=dev)
        if do_classifier_free_guidance:
            return emb, msk, torch.zeros_like(emb), torch.zeros_like(msk)
        return emb, msk, None, None

    pipe.encode_prompt = _cached_encode_prompt  # type: ignore[method-assign]

    alloc_gb = torch.cuda.memory_allocated() / (1024**3)
    print(
        f"[StudioV10/LongCat] Full Avatar-1.6 INT8 8-step pipeline ready in {time.time() - t_dit:.1f}s "
        f"(total setup {time.time() - t_setup:.1f}s, VRAM={alloc_gb:.1f}GB)!",
        flush=True,
    )

    # 4. Generate unified full-body + lip-synced cinema video for every scene!
    save_fps = 25
    audio_stride = 1
    num_frames = 93
    num_cond_frames = 13
    step_frames = num_frames - num_cond_frames  # 80 new frames = 3.20s per extra segment
    indices = torch.arange(5) - 2
    neg_prompt = (
        "static, still picture, frozen face, passport mugshot, blurred details, subtitles, text, watermark, "
        "overexposed, worst quality, low quality, deformed, distorted hands, extra fingers, cartoon, anime"
    )

    results_by_id: dict[str, dict[str, Any]] = {}
    for idx, item in enumerate(items, start=1):
        sid = str(item["id"])
        img_p = resolved_images.get(sid) or (job_dir / str(item.get("image") or ""))
        final_mp4 = out_dir / f"{sid}.mp4"
        if not img_p or not img_p.exists():
            print(f"  [V10 {idx}/{len(items)}] SKIP {sid}: image missing", flush=True)
            continue

        prompt = str(item.get("prompt") or "Photorealistic 35mm South Indian Tamil live-action cinema scene.").strip()
        seed = int(item.get("seed") or (42 + idx * 17))
        raw_aud_name = str(item.get("audio") or "").strip()
        src_audio = (job_dir / raw_aud_name) if raw_aud_name else None
        has_audio = bool(enable_lipsync and item.get("lipsync", True) and src_audio and src_audio.exists())

        t0 = time.time()
        try:
            gc.collect()
            torch.cuda.empty_cache()

            pil_img = ImageOps.exif_transpose(PIL.Image.open(img_p)).convert("RGB")
            wav_p: Path | None = None
            if has_audio and src_audio is not None:
                wav_p = stage1_dir / f"{sid}_16k.wav"
                aud_dur = _prepare_audio_wav(src_audio, wav_p, ff_bin)
                speech_array, sr = librosa.load(str(wav_p), sr=16000, mono=True)
                speech_array = speech_array.astype(np.float32, copy=False)
                peak = float(np.max(np.abs(speech_array))) if speech_array.size else 0.0
                if peak > 1e-4:
                    speech_array = speech_array * (0.92 / peak)
                if aud_dur <= 0.1:
                    aud_dur = len(speech_array) / 16000.0
                # Exact forward continuation count (ZERO ping-pong!): 1 seg=3.72s, 2 seg=6.92s (bounded by max_segments=2 for fast, low-cost L40S runs!)
                max_seg = max(1, min(4, int(item.get("max_segments") or 2)))
                num_segments = max(1, min(max_seg, 1 + math.ceil(max(0.0, aud_dur - 3.60) / (step_frames / save_fps))))
            else:
                sr = 16000
                aud_dur = 3.72
                num_segments = 1
                speech_array = np.zeros(int(5.0 * sr), dtype=np.float32)

            gen_dur = num_frames / save_fps + (num_segments - 1) * step_frames / save_fps
            need_samples = math.ceil((gen_dur + 1.0) * sr)
            if len(speech_array) < need_samples:
                speech_array = np.pad(speech_array, (0, need_samples - len(speech_array)), mode="constant")

            full_audio_emb = pipe.get_audio_embedding(
                speech_array,
                fps=save_fps * audio_stride,
                device="cuda",
                sample_rate=sr,
                model_type="avatar-v1.5",
                use_loudness_norm=False,
            )

            # Segment 1 (AI2V — Image + Audio + Prompt -> 93 frames @ 25fps = 3.72s)
            gen = torch.Generator(device="cuda").manual_seed(seed)
            a_start = 0
            a_end = a_start + audio_stride * num_frames
            c_idx = torch.arange(a_start, a_end, audio_stride).unsqueeze(1) + indices.unsqueeze(0)
            c_idx = torch.clamp(c_idx, min=0, max=full_audio_emb.shape[0] - 1)
            audio_emb = full_audio_emb[c_idx][None, ...].to("cuda")

            print(
                f"  [V10 {idx}/{len(items)}] Generating {sid} (audio={aud_dur:.2f}s, segments={num_segments}, 8-step INT8)...",
                flush=True,
            )
            with torch.inference_mode():
                output, latent = pipe.generate_ai2v(
                    image=pil_img,
                    prompt=prompt,
                    negative_prompt=neg_prompt,
                    resolution="480p",
                    num_frames=num_frames,
                    num_inference_steps=8,
                    text_guidance_scale=1.0,
                    audio_guidance_scale=1.0,
                    output_type="both",
                    generator=gen,
                    audio_emb=audio_emb,
                    use_distill=True,
                )
            video_array = (output[0] * 255.0).clip(0, 255).astype(np.uint8)
            del output
            torch.cuda.empty_cache()

            h_out, w_out = video_array.shape[1], video_array.shape[2]
            current_video = [PIL.Image.fromarray(fr) for fr in video_array]
            ref_latent = latent[:, :, :1].clone()

            total_frames_max = len(video_array) + max(0, num_segments - 1) * step_frames
            all_frames = np.empty((total_frames_max, h_out, w_out, 3), dtype=np.uint8)
            cursor = len(video_array)
            all_frames[:cursor] = video_array

            # Segments 2..N (AVC — Seamless autoregressive forward continuation, ZERO ping-pong!)
            for seg_i in range(1, num_segments):
                a_start = a_start + audio_stride * step_frames
                a_end = a_start + audio_stride * num_frames
                c_idx = torch.arange(a_start, a_end, audio_stride).unsqueeze(1) + indices.unsqueeze(0)
                c_idx = torch.clamp(c_idx, min=0, max=full_audio_emb.shape[0] - 1)
                audio_emb = full_audio_emb[c_idx][None, ...].to("cuda")

                with torch.inference_mode():
                    seg_out, latent = pipe.generate_avc(
                        video=current_video,
                        video_latent=latent,
                        prompt=prompt,
                        negative_prompt=neg_prompt,
                        height=h_out,
                        width=w_out,
                        num_frames=num_frames,
                        num_cond_frames=num_cond_frames,
                        num_inference_steps=8,
                        text_guidance_scale=1.0,
                        audio_guidance_scale=1.0,
                        generator=gen,
                        output_type="both",
                        use_kv_cache=False,
                        offload_kv_cache=False,
                        enhance_hf=False,
                        audio_emb=audio_emb,
                        ref_latent=ref_latent,
                        ref_img_index=10,
                        mask_frame_range=0,
                        use_distill=True,
                    )
                new_arr = (seg_out[0] * 255.0).clip(0, 255).astype(np.uint8)
                del seg_out
                torch.cuda.empty_cache()

                appended = new_arr[num_cond_frames:]
                all_frames[cursor : cursor + len(appended)] = appended
                cursor += len(appended)
                current_video = [PIL.Image.fromarray(fr) for fr in new_arr]

            # Trim cleanly to match exact Tamil audio duration (plus tiny 4-frame crossfade tail)
            if has_audio:
                target_n = min(cursor, max(25, math.ceil(aud_dur * save_fps) + 4))
            else:
                target_n = cursor
            final_frames = _strip_hallucinated_bottom_text(all_frames[:target_n], pil_img)
            _encode_frames_with_audio(final_frames, final_mp4, src_audio if has_audio else None, save_fps, ff_bin)

            dt = time.time() - t0
            print(
                f"  [V10 {idx}/{len(items)}] OK {sid}: {w_out}x{h_out} @ {save_fps}fps "
                f"({target_n} frames = {target_n / save_fps:.2f}s, {num_segments} seg, "
                f"lipsync={has_audio}, {final_mp4.stat().st_size // 1024} KB) in {dt:.1f}s!",
                flush=True,
            )
            results_by_id[sid] = {
                "id": sid,
                "ok": True,
                "lipsynced": bool(has_audio),
                "engine": f"Lightning {gpu_name} / LongCat-Video-Avatar-1.6 (INT8 8-Step)",
                "sec": round(dt, 1),
                "audio_sec": round(aud_dur, 2),
                "segments": num_segments,
                "resolution": f"{w_out}x{h_out}",
            }
        except Exception as exc:
            dt = time.time() - t0
            print(f"  [V10 {idx}/{len(items)}] FAIL {sid} ({dt:.1f}s): {exc}", flush=True)
            results_by_id[sid] = {"id": sid, "ok": False, "lipsynced": False, "error": str(exc)[:300]}

    if dist.is_initialized():
        try:
            dist.destroy_process_group()
        except Exception:
            pass
    return results_by_id


def _run_stage1_wan22_legacy(
    *,
    items: list[dict[str, Any]],
    resolved_images: dict[str, Path],
    job_dir: Path,
    out_dir: Path,
    stage1_dir: Path,
    engine_pref: str,
    gpu_name: str,
    vram_gb: float,
    cc_major: int,
    ff_bin: str,
) -> dict[str, dict[str, Any]]:
    """Legacy fallback engine (Wan 2.2 TI2V-5B / LTX / SVD-XT) when explicitly requested on 24GB L4."""
    import torch
    from diffusers.utils import export_to_video
    from PIL import Image, ImageOps

    t_load = time.time()
    vae = None
    pref = (engine_pref or "wan22").strip().lower()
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
    elif pref == "ltx":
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

    print(f"[StudioV10/Fallback] Loaded {model_id} ({engine}) in {time.time() - t_load:.1f}s!", flush=True)
    results_by_id: dict[str, dict[str, Any]] = {}
    for idx, item in enumerate(items, start=1):
        sid = str(item["id"])
        img_p = resolved_images.get(sid) or (job_dir / str(item.get("image") or ""))
        final_mp4 = out_dir / f"{sid}.mp4"
        if not img_p or not img_p.exists():
            continue
        prompt = str(item.get("prompt") or "Live-action 35mm Tamil cinema motion").strip()
        neg = "static, still picture, frozen face, worst quality, blurry, jitter, cartoon, anime, text, watermark"
        orientation = str(item.get("orientation") or "portrait").strip().lower()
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
                pil_fit = ImageOps.fit(pil_img, (w, h), Image.Resampling.LANCZOS)
                with torch.inference_mode():
                    frames = pipe(
                        image=pil_fit, prompt=prompt, negative_prompt=neg,
                        width=w, height=h, num_frames=61, num_inference_steps=18,
                        guidance_scale=5.0, generator=gen,
                    ).frames[0]
                export_to_video(frames, str(final_mp4), fps=24)
            elif engine == "ltx":
                w, h = (384, 640) if orientation == "portrait" else (640, 384)
                pil_fit = ImageOps.fit(pil_img, (w, h), Image.Resampling.LANCZOS)
                with torch.inference_mode():
                    frames = pipe(
                        image=pil_fit, prompt=prompt, negative_prompt=neg,
                        width=w, height=h, num_frames=65, num_inference_steps=22,
                        guidance_scale=3.5, decode_timestep=0.05, decode_noise_scale=0.025, generator=gen,
                    ).frames[0]
                export_to_video(frames, str(final_mp4), fps=24)
            else:
                w, h = (448, 768) if orientation == "portrait" else (768, 448)
                pil_fit = ImageOps.fit(pil_img, (w, h), Image.Resampling.LANCZOS)
                with torch.inference_mode():
                    frames = pipe(
                        pil_fit, width=w, height=h, num_frames=25, num_inference_steps=20,
                        decode_chunk_size=4, motion_bucket_id=165, noise_aug_strength=0.04, generator=gen,
                    ).frames[0]
                export_to_video(frames, str(final_mp4), fps=8)
            dt = time.time() - t0
            results_by_id[sid] = {
                "id": sid,
                "ok": True,
                "lipsynced": False,
                "engine": f"Lightning {gpu_name} / {model_id}",
                "sec": round(dt, 1),
            }
        except Exception as exc:
            results_by_id[sid] = {"id": sid, "ok": False, "lipsynced": False, "error": str(exc)[:240]}
    del pipe, vae
    gc.collect()
    torch.cuda.empty_cache()
    return results_by_id


def run_batch(
    job_dir: Path,
    out_dir: Path,
    engine_pref: str = "longcat_avatar",
    enable_lipsync: bool = True,
    upload_prefix: str = "",
    teamspace_name: str = "general",
    org_name: str = "amazingworld000times-byte-org",
) -> None:
    os.environ["HF_XET_HIGH_PERFORMANCE"] = "1"
    os.environ.setdefault("HF_HOME", "/tmp/qf_hf_cache")
    os.environ.setdefault("HF_HUB_CACHE", "/tmp/qf_hf_cache/hub")

    _ensure_system_ffmpeg_libs()
    ensure_base_deps(engine_pref=engine_pref, need_lightning_sdk=bool(upload_prefix))

    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("No CUDA GPU attached to Lightning Job! Use Machine.L40S or Machine.L4.")

    gpu_name = torch.cuda.get_device_name(0)
    vram_gb = torch.cuda.get_device_properties(0).total_memory / (1024**3)
    cc_major, _ = torch.cuda.get_device_capability(0)
    pref = (engine_pref or "longcat_avatar").strip().lower()
    use_longcat = (pref in ("longcat_avatar", "longcat", "avatar", "avatar16")) or (pref == "auto" and vram_gb >= 38.0)
    print(
        f"[StudioV10] GPU={gpu_name} | VRAM={vram_gb:.1f}GB | sm_{cc_major} | "
        f"pref={pref} | active_engine={'longcat_avatar' if use_longcat else pref} | audio_sync={enable_lipsync}",
        flush=True,
    )

    manifest_path = job_dir / "manifest.json"
    items = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not items:
        print("[StudioV10] Empty manifest, exiting cleanly.", flush=True)
        return

    out_dir.mkdir(parents=True, exist_ok=True)
    stage0_dir = Path("/tmp/qf_stage0")
    stage0_dir.mkdir(parents=True, exist_ok=True)
    stage1_dir = Path("/tmp/qf_stage1")
    stage1_dir.mkdir(parents=True, exist_ok=True)

    # =========================================================================
    # STAGE 0: On-GPU Photorealistic South Indian Cinema Keyframes (RealVisXL V5.0 Lightning!)
    # Medium-wide & 3/4 cinema framing in real environments (NO passport mugshots!)
    # =========================================================================
    resolved_images: dict[str, Path] = {}
    need_gen_items: list[dict[str, Any]] = []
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
        print(f"[StudioV10/Stage0] Loading {s0_model} ({s0_dtype}) for {len(need_gen_items)} cinema keyframe(s)...", flush=True)
        sdxl = StableDiffusionXLPipeline.from_pretrained(
            s0_model,
            torch_dtype=s0_dtype,
            variant="fp16",
            use_safetensors=True,
            low_cpu_mem_usage=True,
        )
        sdxl.scheduler = EulerDiscreteScheduler.from_config(
            sdxl.scheduler.config,
            timestep_spacing="trailing",
        )
        if hasattr(sdxl, "vae") and hasattr(sdxl.vae, "enable_slicing"):
            sdxl.vae.enable_slicing()
        sdxl.to(device="cuda", dtype=s0_dtype)
        print(f"[StudioV10/Stage0] Loaded {s0_model} in {time.time() - t_s0:.1f}s!", flush=True)

        default_neg_img = (
            "passport photo, ID mugshot, staring dead-on at camera, blank studio wall, flat yellow bokeh background, "
            "cartoon, 3d render, anime, illustration, painting, harsh hdr, oversaturated, overexposed, "
            "white forehead patch, shiny plastic skin, US dollars, dollar bills, western caucasian, "
            "stock photo watermark, text, letters, logo, blurry, distorted face, extra fingers, "
            "back of head, headless, mask, sunglasses, lowres, ugly"
        )
        for idx0, item in enumerate(need_gen_items, start=1):
            sid = str(item["id"])
            orientation = str(item.get("orientation") or "portrait").strip().lower()
            iw, ih = (768, 1344) if orientation == "portrait" else (1344, 768)
            base_ip = str(item.get("image_prompt") or item.get("prompt") or "35mm South Indian Tamil cinema medium shot").strip()
            neg_ip = str(item.get("negative_image_prompt") or default_neg_img).strip()
            base_seed = int(item.get("seed") or (101 + idx0 * 31))

            t_img = time.time()
            gen0 = torch.Generator(device="cuda").manual_seed(base_seed)
            with torch.inference_mode():
                best_img = sdxl(
                    prompt=base_ip,
                    negative_prompt=neg_ip,
                    width=iw,
                    height=ih,
                    num_inference_steps=6,
                    guidance_scale=1.5,
                    generator=gen0,
                ).images[0]

            s0_jpg = stage0_dir / f"{sid}.jpg"
            still_out = out_dir / f"{sid}_still.jpg"
            best_img.convert("RGB").save(s0_jpg, format="JPEG", quality=94)
            shutil.copy2(s0_jpg, still_out)
            resolved_images[sid] = s0_jpg
            print(
                f"  [S0 {idx0}/{len(need_gen_items)}] OK {sid}: {iw}x{ih} RealVisXL cinema keyframe "
                f"({s0_jpg.stat().st_size // 1024} KB) in {time.time() - t_img:.1f}s!",
                flush=True,
            )

        del sdxl
        gc.collect()
        torch.cuda.empty_cache()

    # =========================================================================
    # STAGE 1: Unified Full-Body Audio-to-Video (LongCat-Video-Avatar-1.6) or Legacy Fallback
    # =========================================================================
    ff_bin = _ffmpeg_bin()
    if use_longcat:
        results_by_id = _run_stage1_longcat_avatar(
            items=items,
            resolved_images=resolved_images,
            job_dir=job_dir,
            out_dir=out_dir,
            stage1_dir=stage1_dir,
            enable_lipsync=enable_lipsync,
            gpu_name=gpu_name,
            ff_bin=ff_bin,
        )
    else:
        results_by_id = _run_stage1_wan22_legacy(
            items=items,
            resolved_images=resolved_images,
            job_dir=job_dir,
            out_dir=out_dir,
            stage1_dir=stage1_dir,
            engine_pref=pref,
            gpu_name=gpu_name,
            vram_gb=vram_gb,
            cc_major=cc_major,
            ff_bin=ff_bin,
        )

    results = list(results_by_id.values())
    (out_dir / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    ok_cnt = sum(1 for r in results if r.get("ok"))
    ls_cnt = sum(1 for r in results if r.get("lipsynced"))
    print(f"[StudioV10] DONE: {ok_cnt}/{len(items)} cinema clips ({ls_cnt} unified Tamil audio-synced) on {gpu_name}!", flush=True)

    # Pure-Python Teamspace Drive upload of all outputs (compatible with both 2026.12.2 & 2026.12.10+!)
    if upload_prefix:
        from lightning_sdk import Teamspace

        rel_base = upload_prefix.strip("/")
        ts_obj = None
        for opener in (
            lambda: Teamspace(name=teamspace_name, org=org_name),
            lambda: Teamspace(name=teamspace_name),
            lambda: Teamspace(),
        ):
            try:
                ts_obj = opener()
                break
            except Exception:
                continue
        if ts_obj is None:
            raise RuntimeError(f"Could not resolve Teamspace '{org_name}/{teamspace_name}' for upload!")
        uploaded = 0
        for p in sorted(out_dir.iterdir()):
            if p.is_file() and (p.suffix in (".mp4", ".jpg") or p.name == "results.json"):
                remote_rel = f"{rel_base}/{p.name}"
                try:
                    ts_obj.upload_file(str(p), remote_rel, progress_bar=False)
                except TypeError:
                    ts_obj.upload_file(str(p), remote_rel)
                uploaded += 1
        print(f"[StudioV10] Uploaded {uploaded} artifact file(s) to {org_name}/{teamspace_name}/{rel_base}!", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--job-dir", required=True)
    ap.add_argument("--out-dir", default="./qf_out")
    ap.add_argument("--engine", default="longcat_avatar")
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
