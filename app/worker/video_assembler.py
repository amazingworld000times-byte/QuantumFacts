from __future__ import annotations

import logging
import subprocess
import wave
from pathlib import Path

import numpy as np

from app.worker.graphics import render_broadcast_overlay_png

logger = logging.getLogger("tamil_studio.ffmpeg")


def _run_ffmpeg(cmd: list[str], timeout: int = 360) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg failed:\nCMD: {' '.join(cmd)}\nERR: {proc.stderr[-800:]}")


def generate_youtube_beat_wav(out_wav: Path, duration_sec: float, bpm: float = 108.0) -> Path:
    """
    Synthesize a crisp, rhythmic, non-intrusive YouTube investigative explainer beat
    (soft punchy kick pulse + rhythmic bassline + warm atmospheric marimba pluck — Margin Machi vibe!).
    """
    sr = 48000
    dur = max(4.0, float(duration_sec) + 1.0)
    n_samples = int(sr * dur)
    t = np.linspace(0.0, dur, n_samples, endpoint=False, dtype=np.float32)

    beat_dur = 60.0 / bpm
    step_dur = beat_dur / 2.0  # eighth-note groove
    step_idx = np.floor(t / step_dur).astype(np.int32)
    step_t = t - step_idx * step_dur

    # 1. Soft muted kick on beats 0, 3, 4 (syncopated modern YouTube explainer groove)
    kick_mask = np.isin(step_idx % 8, [0, 3, 4]).astype(np.float32)
    kick_env = np.exp(-step_t * 22.0) * kick_mask
    kick_freq = 48.0 + 90.0 * np.exp(-step_t * 35.0)
    kick = 0.24 * kick_env * np.sin(2.0 * np.pi * kick_freq * step_t)

    # 2. Subtle crisp hi-hat tick on off-beats
    rng = np.random.default_rng(42)
    hat_noise = rng.standard_normal(n_samples).astype(np.float32)
    hat_mask = ((step_idx % 2) == 1).astype(np.float32)
    hat_env = np.exp(-step_t * 65.0) * hat_mask
    hat = 0.035 * hat_env * hat_noise

    # 3. Warm investigative plucked bass / synth progression (Am -> F -> C -> G, 2 bars per chord)
    bar_idx = (step_idx // 8) % 4
    chord_roots = np.array([110.0, 87.31, 130.81, 98.0], dtype=np.float32)  # A2, F2, C3, G2
    root_f = chord_roots[bar_idx]
    bass_mask = np.isin(step_idx % 8, [0, 2, 3, 6]).astype(np.float32)
    bass_env = np.exp(-step_t * 8.5) * bass_mask
    bass = 0.16 * bass_env * (np.sin(2.0 * np.pi * root_f * t) + 0.35 * np.sin(4.0 * np.pi * root_f * t))

    # 4. Gentle high marimba curiosity pulse on 8th notes
    arp_mult = np.array([2.0, 2.5, 3.0, 2.5, 2.0, 3.0, 4.0, 3.0], dtype=np.float32)
    arp_f = root_f * arp_mult[step_idx % 8] * 2.0
    arp_env = np.exp(-step_t * 14.0)
    arp = 0.055 * arp_env * np.sin(2.0 * np.pi * arp_f * t)

    mix = np.tanh((kick + hat + bass + arp) * 0.9) * 0.45
    # Smooth fade-in and fade-out
    fade_n = min(int(sr * 1.2), n_samples // 4)
    mix[:fade_n] *= np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
    mix[-fade_n:] *= np.linspace(1.0, 0.0, fade_n, dtype=np.float32)

    pcm16 = np.clip(mix * 32767.0, -32767, 32767).astype(np.int16)
    stereo = np.repeat(pcm16[:, None], 2, axis=1)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(stereo.tobytes())
    return out_wav


def _ken_burns_expr(motion_style: int, frames: int, width: int, height: int, fps: int) -> str:
    style = motion_style % 4
    f_max = max(1, frames - 1)
    if style == 0:
        return f"zoompan=z='1.0+0.14*on/{f_max}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"
    if style == 1:
        return f"zoompan=z='1.16-0.14*on/{f_max}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"
    if style == 2:
        return f"zoompan=z='1.14':x='(iw-iw/zoom)*on/{f_max}':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"
    return f"zoompan=z='1.14':x='(iw-iw/zoom)*(1-on/{f_max})':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"


def build_image_scene_clip(
    *,
    image_path: Path,
    audio_path: Path,
    overlay_png: Path,
    out_mp4: Path,
    duration: float,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    motion_style: int = 0,
    add_waveform: bool = False,
    accent_color: str = "#9333ea",
) -> Path:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    frames = max(fps, int(round(duration * fps)))
    scale_w, scale_h = int(width * 1.22), int(height * 1.22)
    kb = _ken_burns_expr(motion_style, frames, width, height, fps)
    filter_complex = (
        f"[0:v]scale={scale_w}:{scale_h}:force_original_aspect_ratio=increase,"
        f"crop={scale_w}:{scale_h},{kb},format=rgba[bg];"
        f"[bg][2:v]overlay=0:0,format=yuv420p[vout]"
    )
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-t", f"{duration:.3f}", "-i", str(image_path),
        "-i", str(audio_path),
        "-loop", "1", "-t", f"{duration:.3f}", "-i", str(overlay_png),
        "-filter_complex", filter_complex,
        "-map", "[vout]",
        "-map", "1:a",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "160k",
        "-t", f"{duration:.3f}",
        "-movflags", "+faststart",
        str(out_mp4),
    ]
    _run_ffmpeg(cmd)
    return out_mp4


def build_video_scene_clip(
    *,
    video_path: Path,
    audio_path: Path,
    overlay_png: Path,
    out_mp4: Path,
    duration: float,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    pip_image_path: Path | None = None,
    accent_color: str = "#9333ea",
) -> Path:
    """Full-screen HD moving video clip (16:9 or 9:16) with crisp overlay and exact voiceover sync."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    hex_border = (accent_color or "#9333ea").lstrip("#")

    if pip_image_path and pip_image_path.exists() and width > height:
        pip_w, pip_h = int(width * 0.27), int(height * 0.27)
        pip_x, pip_y = int(width * 0.038), int(height * 0.145)
        filter_complex = (
            f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},fps={fps},format=rgba[vid];"
            f"[3:v]scale={pip_w}:{pip_h}:force_original_aspect_ratio=increase,"
            f"crop={pip_w}:{pip_h},pad=iw+8:ih+8:4:4:color=0x{hex_border},format=rgba[pip];"
            f"[vid][pip]overlay={pip_x}:{pip_y}[vpip];"
            f"[vpip][2:v]overlay=0:0,format=yuv420p[vout]"
        )
        cmd = [
            "ffmpeg", "-y",
            "-stream_loop", "-1", "-i", str(video_path),
            "-i", str(audio_path),
            "-loop", "1", "-t", f"{duration:.3f}", "-i", str(overlay_png),
            "-loop", "1", "-t", f"{duration:.3f}", "-i", str(pip_image_path),
            "-filter_complex", filter_complex,
            "-map", "[vout]",
            "-map", "1:a",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "160k",
            "-t", f"{duration:.3f}",
            "-movflags", "+faststart",
            str(out_mp4),
        ]
    else:
        filter_complex = (
            f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},fps={fps},format=rgba[vid];"
            f"[vid][2:v]overlay=0:0,format=yuv420p[vout]"
        )
        cmd = [
            "ffmpeg", "-y",
            "-stream_loop", "-1", "-i", str(video_path),
            "-i", str(audio_path),
            "-loop", "1", "-t", f"{duration:.3f}", "-i", str(overlay_png),
            "-filter_complex", filter_complex,
            "-map", "[vout]",
            "-map", "1:a",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "160k",
            "-t", f"{duration:.3f}",
            "-movflags", "+faststart",
            str(out_mp4),
        ]

    _run_ffmpeg(cmd)
    return out_mp4


def concatenate_clips(
    clip_paths: list[Path],
    out_mp4: Path,
    *,
    srt_path: Path | None = None,
    add_ambient_pad: bool = True,
) -> Path:
    """Concatenate normalized clips and mix crisp rhythmic YouTube investigative beat underneath narration."""
    if not clip_paths:
        raise ValueError("No scene clips provided to concatenate.")

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    concat_txt = out_mp4.parent / f"{out_mp4.stem}_concat.txt"
    lines = [f"file '{p.resolve().as_posix()}'" for p in clip_paths]
    concat_txt.write_text("\n".join(lines), encoding="utf-8")

    raw_concat = out_mp4.parent / f"{out_mp4.stem}_raw.mp4"
    _run_ffmpeg(
        [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0",
            "-i", str(concat_txt),
            "-c", "copy",
            str(raw_concat),
        ]
    )

    if add_ambient_pad:
        from app.worker.tts_engine import probe_media_duration

        total_dur = probe_media_duration(raw_concat)
        bgm_wav = generate_youtube_beat_wav(out_mp4.parent / f"{out_mp4.stem}_beat.wav", total_dur)
        try:
            cmd = [
                "ffmpeg", "-y",
                "-i", str(raw_concat),
                "-i", str(bgm_wav),
                "-filter_complex",
                "[1:a]volume=0.14[bgm];"
                "[0:a][bgm]amix=inputs=2:duration=first:dropout_transition=2,loudnorm=I=-15:TP=-1.5:LRA=8[aout]",
                "-map", "0:v",
                "-map", "[aout]",
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
                "-movflags", "+faststart",
                str(out_mp4),
            ]
            _run_ffmpeg(cmd)
        finally:
            bgm_wav.unlink(missing_ok=True)
    else:
        raw_concat.replace(out_mp4)

    if srt_path and srt_path.exists() and srt_path.stat().st_size > 10:
        muxed = out_mp4.parent / f"{out_mp4.stem}_sub.mp4"
        try:
            _run_ffmpeg(
                [
                    "ffmpeg", "-y",
                    "-i", str(out_mp4),
                    "-i", str(srt_path),
                    "-c:v", "copy", "-c:a", "copy", "-c:s", "mov_text",
                    "-metadata:s:s:0", "language=tam",
                    str(muxed),
                ]
            )
            muxed.replace(out_mp4)
        except Exception as exc:
            logger.debug("Soft SRT mux skipped: %s", exc)

    return out_mp4
