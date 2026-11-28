from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Any

from app.worker.graphics import render_broadcast_overlay_png

logger = logging.getLogger("tamil_studio.ffmpeg")


def _run_ffmpeg(cmd: list[str], timeout: int = 300) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg failed:\nCMD: {' '.join(cmd)}\nERR: {proc.stderr[-800:]}")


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
    add_waveform: bool = False,
    accent_color: str = "#9333ea",
) -> Path:
    """Animate a still image with smooth Ken Burns zoom + broadcast overlay + exact TTS audio."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    frames = max(fps, int(round(duration * fps)))
    hex_wave = (accent_color or "#9333ea").lstrip("#")

    # Smooth subtle slow zoom-in on 1.1x scaled frame to avoid jitter
    scale_w, scale_h = int(width * 1.15), int(height * 1.15)
    zoom_filter = (
        f"[0:v]scale={scale_w}:{scale_h}:force_original_aspect_ratio=increase,"
        f"crop={scale_w}:{scale_h},"
        f"zoompan=z='min(zoom+0.0005,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps},"
        f"format=rgba[bg];"
    )

    if add_waveform:
        wave_w = int(width * 0.28)
        wave_h = int(height * 0.065)
        wave_x = width - wave_w - int(width * 0.045)
        wave_y = height - int(height * 0.24)
        filter_complex = (
            f"{zoom_filter}"
            f"[1:a]showwaves=s={wave_w}x{wave_h}:mode=cline:colors=0x{hex_wave}@0.85:rate={fps},format=rgba[wv];"
            f"[bg][wv]overlay={wave_x}:{wave_y}[bgw];"
            f"[bgw][2:v]overlay=0:0,format=yuv420p[vout]"
        )
    else:
        filter_complex = (
            f"{zoom_filter}"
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
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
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
) -> Path:
    """Normalize a video clip (HF talking-head or AI/stock B-roll), loop/trim to audio duration, and apply overlay."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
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
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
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
    """Concatenate normalized clips into one final MP4 with soft subtle newsroom background pad."""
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
        # Mix a ultra-subtle synthetic low-volume broadcast ambient drone (-28 dB) under voiceover
        cmd = [
            "ffmpeg", "-y",
            "-i", str(raw_concat),
            "-f", "lavfi", "-i", "anoisesrc=color=pink:amplitude=0.008:r=48000",
            "-filter_complex",
            "[1:a]lowpass=f=320,highpass=f=60,volume=0.35[pad];"
            "[0:a][pad]amix=inputs=2:duration=first:dropout_transition=2,loudnorm=I=-16:TP=-1.5:LRA=11[aout]",
            "-map", "0:v",
            "-map", "[aout]",
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
            "-movflags", "+faststart",
            str(out_mp4),
        ]
        _run_ffmpeg(cmd)
    else:
        raw_concat.replace(out_mp4)

    # Optionally attach soft SRT subtitle stream (YouTube also reads uploaded/embedded tracks cleanly)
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


def build_vertical_short_split_clip(
    *,
    top_visual_path: Path,
    top_is_video: bool,
    anchor_visual_path: Path,
    anchor_is_video: bool,
    audio_path: Path,
    out_mp4: Path,
    duration: float,
    headline: str,
    channel_name: str,
    anchor_name: str,
    accent_color: str,
    work_dir: Path,
) -> Path:
    """Build a 1080x1920 vertical YouTube Short segment: Top = News Visual/B-Roll, Bottom = AI Tamil Anchor."""
    width, height = 1080, 1920
    half_h = height // 2
    overlay_png = render_broadcast_overlay_png(
        work_dir / f"{out_mp4.stem}_voverlay.png",
        width=width,
        height=height,
        headline=headline,
        channel_name=channel_name,
        badge_text="TAMIL WORLD SHORTS",
        accent_color=accent_color,
        anchor_label=anchor_name,
    )

    top_in = ["-stream_loop", "-1", "-i", str(top_visual_path)] if top_is_video else ["-loop", "1", "-t", f"{duration:.3f}", "-i", str(top_visual_path)]
    bot_in = ["-stream_loop", "-1", "-i", str(anchor_visual_path)] if anchor_is_video else ["-loop", "1", "-t", f"{duration:.3f}", "-i", str(anchor_visual_path)]

    filter_complex = (
        f"[0:v]scale={width}:{half_h}:force_original_aspect_ratio=increase,crop={width}:{half_h},fps=30[top];"
        f"[1:v]scale={width}:{half_h}:force_original_aspect_ratio=increase,crop={width}:{half_h},fps=30[bot];"
        f"[top][bot]vstack=inputs=2,format=rgba[stacked];"
        f"[stacked][3:v]overlay=0:0,format=yuv420p[vout]"
    )

    cmd = [
        "ffmpeg", "-y",
        *top_in,
        *bot_in,
        "-i", str(audio_path),
        "-loop", "1", "-t", f"{duration:.3f}", "-i", str(overlay_png),
        "-filter_complex", filter_complex,
        "-map", "[vout]",
        "-map", "2:a",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
        "-t", f"{duration:.3f}",
        "-movflags", "+faststart",
        str(out_mp4),
    ]
    _run_ffmpeg(cmd)
    return out_mp4
