"""100% Free Unlimited Local CPU Lip-Sync using Wav2Lip-GAN ONNX on pre-animated Wan 2.2 studio loops."""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path

import cv2
import httpx
import numpy as np
from scipy import signal

logger = logging.getLogger("tamil_studio.lipsync")

WAV2LIP_ONNX_URL = "https://huggingface.co/bluefoxcreation/Wav2lip-Onnx/resolve/main/wav2lip_gan.onnx"
YUNET_ONNX_URL = "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
DEFAULT_MODEL_CACHE = Path.home() / ".cache" / "quantumfacts" / "wav2lip_gan.onnx"
DEFAULT_YUNET_CACHE = Path.home() / ".cache" / "quantumfacts" / "face_detection_yunet_2023mar.onnx"

_SESSION_CACHE = None
_YUNET_PATH_CACHE: Path | None = None


# ---------------------------------------------------------------------------
# Exact Wav2Lip Mel Spectrogram (pure numpy + scipy, zero librosa/numba bloat)
# ---------------------------------------------------------------------------

def _hz_to_mel(hz: np.ndarray | float) -> np.ndarray:
    return 2595.0 * np.log10(1.0 + np.asarray(hz, dtype=np.float64) / 700.0)


def _mel_to_hz(mel: np.ndarray | float) -> np.ndarray:
    return 700.0 * (10.0 ** (np.asarray(mel, dtype=np.float64) / 2595.0) - 1.0)


def _build_mel_basis(sr: int = 16000, n_fft: int = 800, n_mels: int = 80, fmin: float = 55.0, fmax: float = 7600.0) -> np.ndarray:
    n_freqs = n_fft // 2 + 1
    fftfreqs = np.linspace(0.0, sr / 2.0, n_freqs)
    mel_pts = np.linspace(_hz_to_mel(fmin), _hz_to_mel(fmax), n_mels + 2)
    hz_pts = _mel_to_hz(mel_pts)
    weights = np.zeros((n_mels, n_freqs), dtype=np.float32)
    for i in range(n_mels):
        lower, center, upper = hz_pts[i], hz_pts[i + 1], hz_pts[i + 2]
        left = (fftfreqs - lower) / max(1e-8, center - lower)
        right = (upper - fftfreqs) / max(1e-8, upper - center)
        weights[i] = np.maximum(0.0, np.minimum(left, right))
        # Slaney area normalization (matches librosa default used by Wav2Lip)
        enorm = 2.0 / max(1e-8, upper - lower)
        weights[i] *= enorm
    return weights


def _load_wav_16k(audio_path: Path) -> np.ndarray:
    tmp_wav = audio_path.with_suffix(".16k.raw")
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(audio_path),
                "-f", "f32le", "-acodec", "pcm_f32le", "-ar", "16000", "-ac", "1",
                str(tmp_wav),
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )
        wav = np.fromfile(str(tmp_wav), dtype=np.float32)
        return wav
    finally:
        tmp_wav.unlink(missing_ok=True)


def _compute_wav2lip_mel(wav: np.ndarray) -> np.ndarray:
    """Compute exact [80, T] normalized mel spectrogram matching Wav2Lip training."""
    preemp = np.append(wav[0:1], wav[1:] - 0.97 * wav[:-1]).astype(np.float32)
    _, _, Zxx = signal.stft(
        preemp,
        fs=16000,
        window="hann",
        nperseg=800,
        noverlap=600,  # hop = 200
        nfft=800,
        boundary="zeros",
        padded=True,
    )
    # Undo scipy's window-sum scaling so magnitude matches librosa.stft
    win_sum = np.sum(signal.windows.hann(800, sym=False))
    mag = np.abs(Zxx) * (win_sum / 2.0)
    mel_basis = _build_mel_basis()
    S = np.dot(mel_basis, mag)
    min_level = np.exp(-100.0 / 20.0 * np.log(10.0))
    S_db = 20.0 * np.log10(np.maximum(min_level, S)) - 20.0
    # Normalize to [-4, 4] (symmetric_mels=True, max_abs_value=4.0)
    norm = np.clip((2.0 * 4.0) * ((S_db - (-100.0)) / 100.0) - 4.0, -4.0, 4.0)
    return norm.astype(np.float32)


def _ensure_model(model_path: Path = DEFAULT_MODEL_CACHE) -> Path:
    # Also check project local cache data/models/wav2lip_gan.onnx
    local_candidate = Path(__file__).resolve().parent.parent.parent / "data" / "models" / "wav2lip_gan.onnx"
    if local_candidate.exists() and local_candidate.stat().st_size > 100_000_000:
        return local_candidate
    if model_path.exists() and model_path.stat().st_size > 100_000_000:
        return model_path
    model_path.parent.mkdir(parents=True, exist_ok=True)
    logger.info("Downloading wav2lip_gan.onnx (~145 MB, cached for future runs)...")
    tmp = model_path.with_suffix(".part")
    with httpx.stream("GET", WAV2LIP_ONNX_URL, follow_redirects=True, timeout=180.0) as resp:
        resp.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in resp.iter_bytes(262144):
                f.write(chunk)
    tmp.replace(model_path)
    return model_path


def _get_session():
    global _SESSION_CACHE
    if _SESSION_CACHE is None:
        import onnxruntime as ort

        model_path = _ensure_model()
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 4
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        _SESSION_CACHE = ort.InferenceSession(str(model_path), opts, providers=["CPUExecutionProvider"])
    return _SESSION_CACHE


def _ensure_yunet(yunet_path: Path = DEFAULT_YUNET_CACHE) -> Path:
    global _YUNET_PATH_CACHE
    if _YUNET_PATH_CACHE and _YUNET_PATH_CACHE.exists():
        return _YUNET_PATH_CACHE
    local_candidate = Path(__file__).resolve().parent.parent.parent / "data" / "models" / "face_detection_yunet_2023mar.onnx"
    if local_candidate.exists() and local_candidate.stat().st_size > 100_000:
        _YUNET_PATH_CACHE = local_candidate
        return local_candidate
    if yunet_path.exists() and yunet_path.stat().st_size > 100_000:
        _YUNET_PATH_CACHE = yunet_path
        return yunet_path
    yunet_path.parent.mkdir(parents=True, exist_ok=True)
    with httpx.stream("GET", YUNET_ONNX_URL, follow_redirects=True, timeout=60.0) as resp:
        resp.raise_for_status()
        with open(yunet_path, "wb") as f:
            for chunk in resp.iter_bytes(65536):
                f.write(chunk)
    _YUNET_PATH_CACHE = yunet_path
    return yunet_path


def _detect_face_box(
    frame_bgr: np.ndarray,
    prev_box: tuple[int, int, int, int] | None = None,
    detector=None,
) -> tuple[int, int, int, int]:
    """Detect face box (y1, y2, x1, x2) via OpenCV YuNet neural face detector (works on OpenCV 4 & 5)."""
    h, w = frame_bgr.shape[:2]
    try:
        if detector is None:
            yunet_file = _ensure_yunet()
            detector = cv2.FaceDetectorYN.create(str(yunet_file), "", (w, h), score_threshold=0.65, nms_threshold=0.3, top_k=5)
        _, faces = detector.detect(frame_bgr)
        if faces is not None and len(faces) > 0:
            # Pick highest-confidence / largest face
            best = max(faces, key=lambda f: float(f[2] * f[3]))
            x, y, fw, fh = int(best[0]), int(best[1]), int(best[2]), int(best[3])
            pad_top = int(fh * 0.08)
            pad_bot = int(fh * 0.16)
            pad_x = int(fw * 0.08)
            y1 = max(0, y - pad_top)
            y2 = min(h, y + fh + pad_bot)
            x1 = max(0, x - pad_x)
            x2 = min(w, x + fw + pad_x)
            box = (y1, y2, x1, x2)
            if prev_box is not None:
                box = tuple(int(0.75 * p + 0.25 * c) for p, c in zip(prev_box, box))  # type: ignore[assignment]
            return box
    except Exception as exc:
        logger.debug("YuNet face detection skipped: %s", exc)
    if prev_box is not None:
        return prev_box
    return (int(h * 0.12), int(h * 0.44), int(w * 0.43), int(w * 0.61))


def _make_lower_face_mask(fh: int, fw: int) -> np.ndarray:
    """Create a smooth feathered mask targeting ONLY the mouth/jaw lower-half so eyes & hair remain 100% HD sharp."""
    mask = np.zeros((fh, fw), dtype=np.float32)
    cy = int(fh * 0.72)
    cx = int(fw * 0.50)
    ry = max(4, int(fh * 0.24))
    rx = max(4, int(fw * 0.34))
    cv2.ellipse(mask, (cx, cy), (rx, ry), 0, 0, 360, 1.0, -1)
    k = max(5, (min(fh, fw) // 8) | 1)
    mask = cv2.GaussianBlur(mask, (k, k), 0)
    return mask[..., None]


def lipsync_anchor_video_cpu(
    *,
    anchor_loop_mp4: Path,
    audio_path: Path,
    out_mp4: Path,
    fps: int = 25,
    batch_size: int = 16,
) -> Path:
    """
    Lip-sync an animated anchor studio video loop (.mp4) to Tamil narration audio
    using Wav2Lip-GAN ONNX on CPU. Seamless ping-pong looping ensures zero jump cuts.
    """
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    sess = _get_session()

    # 1. Read all frames of the animated studio loop
    cap = cv2.VideoCapture(str(anchor_loop_mp4))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open anchor loop video: {anchor_loop_mp4}")
    base_frames: list[np.ndarray] = []
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        base_frames.append(fr)
    cap.release()
    if not base_frames:
        raise RuntimeError("Anchor loop video has 0 frames.")

    # Ping-pong sequence (forward + reverse) -> completely seamless infinite motion!
    pingpong = base_frames + base_frames[-2:0:-1] if len(base_frames) > 2 else base_frames
    h, w = pingpong[0].shape[:2]

    # Pre-detect smoothed face boxes for the pingpong cycle (create YuNet detector once!)
    boxes: list[tuple[int, int, int, int]] = []
    prev_box = None
    yunet_det = None
    try:
        yunet_det = cv2.FaceDetectorYN.create(str(_ensure_yunet()), "", (w, h), score_threshold=0.65, nms_threshold=0.3, top_k=5)
    except Exception:
        yunet_det = None
    for idx, fr in enumerate(pingpong):
        if idx % 3 == 0 or prev_box is None:
            prev_box = _detect_face_box(fr, prev_box, detector=yunet_det)
        boxes.append(prev_box)

    # 2. Compute audio mel chunks aligned to fps
    wav = _load_wav_16k(audio_path)
    mel = _compute_wav2lip_mel(wav)
    mel_step_size = 16
    mel_idx_multiplier = 80.0 / float(fps)
    mel_chunks: list[np.ndarray] = []
    i = 0
    while True:
        start_idx = int(i * mel_idx_multiplier)
        if start_idx + mel_step_size > mel.shape[1]:
            chunk = mel[:, max(0, mel.shape[1] - mel_step_size) :]
            if chunk.shape[1] < mel_step_size:
                chunk = np.pad(chunk, ((0, 0), (0, mel_step_size - chunk.shape[1])), mode="edge")
            mel_chunks.append(chunk)
            break
        mel_chunks.append(mel[:, start_idx : start_idx + mel_step_size])
        i += 1

    total_frames = len(mel_chunks)
    logger.info("Running CPU Wav2Lip-GAN ONNX on %d frames (%0.1fs @ %dfps)...", total_frames, total_frames / fps, fps)

    # 3. Write lip-synced frames to temp silent mp4, then mux crisp original audio
    raw_vid = out_mp4.with_suffix(".silent.mp4")
    writer = cv2.VideoWriter(str(raw_vid), cv2.VideoWriter_fourcc(*"mp4v"), float(fps), (w, h))

    for b_start in range(0, total_frames, batch_size):
        b_end = min(total_frames, b_start + batch_size)
        img_batch = []
        mel_batch = []
        meta = []
        for f_idx in range(b_start, b_end):
            p_idx = f_idx % len(pingpong)
            frame = pingpong[p_idx]
            y1, y2, x1, x2 = boxes[p_idx]
            face = cv2.resize(frame[y1:y2, x1:x2], (96, 96), interpolation=cv2.INTER_AREA)
            face_masked = face.copy()
            face_masked[48:, :] = 0
            combined = np.concatenate((face_masked, face), axis=2).astype(np.float32) / 255.0
            img_batch.append(np.transpose(combined, (2, 0, 1)))  # [6, 96, 96]
            mel_batch.append(mel_chunks[f_idx][None, :, :])       # [1, 80, 16]
            meta.append((frame, y1, y2, x1, x2))

        vid_in = np.asarray(img_batch, dtype=np.float32)
        mel_in = np.asarray(mel_batch, dtype=np.float32)
        pred = sess.run(["gen"], {"mel": mel_in, "vid": vid_in})[0]  # [B, 3, 96, 96]
        pred = np.clip(np.transpose(pred, (0, 2, 3, 1)) * 255.0, 0, 255).astype(np.uint8)

        for p_img, (orig_frame, y1, y2, x1, x2) in zip(pred, meta):
            out_fr = orig_frame.copy()
            fh, fw = y2 - y1, x2 - x1
            p_resized = cv2.resize(p_img, (fw, fh), interpolation=cv2.INTER_CUBIC)
            mask = _make_lower_face_mask(fh, fw)
            roi = out_fr[y1:y2, x1:x2].astype(np.float32)
            blended = roi * (1.0 - mask) + p_resized.astype(np.float32) * mask
            out_fr[y1:y2, x1:x2] = np.clip(blended, 0, 255).astype(np.uint8)
            writer.write(out_fr)

    writer.release()

    try:
        subprocess.run(
            [
                "ffmpeg", "-y",
                "-i", str(raw_vid),
                "-i", str(audio_path),
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-ar", "48000", "-b:a", "160k",
                "-shortest",
                str(out_mp4),
            ],
            check=True,
            capture_output=True,
            timeout=180,
        )
    finally:
        raw_vid.unlink(missing_ok=True)

    return out_mp4
