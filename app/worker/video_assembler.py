from __future__ import annotations

import logging
import os
import re
import subprocess
import wave
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger("tamil_studio.ffmpeg")

XFADE_SEC = 0.35

HIGHLIGHT_WORD_RE = re.compile(
    r"(₹|\d|lakh|crore|sip|emi|salary|dubai|rent|loan|rule|debt|tax|profit|loss|interest|fund|bank|gold|free|zero|crore\+|pov)",
    re.IGNORECASE,
)


def _run_ffmpeg(cmd: list[str], timeout: int = 420) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg failed:\nCMD: {' '.join(cmd)}\nERR: {proc.stderr[-900:]}")


def _escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape absolute path cleanly for FFmpeg filter arguments on both Windows (C\\:/...) and Linux."""
    posix = path.resolve().as_posix()
    return posix.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def _ass_time(seconds: float) -> str:
    s = max(0.0, float(seconds))
    hrs = int(s // 3600)
    rem = s - hrs * 3600
    mins = int(rem // 60)
    sec = rem - mins * 60
    return f"{hrs}:{mins:02d}:{sec:05.2f}"


def _ass_escape(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def build_scene_karaoke_ass(
    *,
    caption_text: str,
    duration: float,
    out_ass: Path,
    width: int = 1920,
    height: int = 1080,
    is_tamil_script: bool = False,
) -> Path | None:
    """
    Generate an exact 'POV Panam' style word-by-word karaoke .ass subtitle file:
      - Bottom-center bold rounded typography with thick black ink stroke (NO bulky bar!)
      - Spoken words turn crisp bright white; ₹ figures & key finance words glow golden-yellow (#FACC15)!
      - Upcoming words remain gently dimmed silver-gray so viewer's eyes track naturally.
    """
    clean = " ".join(str(caption_text or "").split()).strip()
    if not clean:
        return None

    is_vertical = height > width
    if os.name == "nt":
        font_name = "Nirmala UI" if is_tamil_script else "Segoe UI"
    else:
        font_name = "Noto Sans Tamil" if is_tamil_script else "Noto Sans"

    font_size = int(height * (0.044 if not is_vertical else 0.032))
    margin_v = int(height * (0.068 if not is_vertical else 0.165))
    margin_lr = int(width * (0.09 if not is_vertical else 0.075))
    outline_px = 4.2 if not is_vertical else 3.8

    # ASS colors are &HAABBGGRR (Primary = spoken crisp white, Secondary = upcoming dimmed gray)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Karaoke,{font_name},{font_size},&H00FFFFFF,&H009AA4B2,&H000A0C12,&H78000000,-1,0,0,0,100,100,0.4,0,1,{outline_px},2.2,2,{margin_lr},{margin_lr},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    words = clean.split()
    chunk_size = 7 if not is_vertical else 5
    chunks = [words[i : i + chunk_size] for i in range(0, len(words), chunk_size)]
    if not chunks:
        return None

    # Keep captions strictly within spoken portion (excluding trailing xfade breathing tail)
    usable_dur = max(0.8, duration - 0.12)
    chunk_weights = [sum(max(2, len(w)) for w in ch) for ch in chunks]
    total_w = float(sum(chunk_weights)) or 1.0

    events: list[str] = []
    cursor = 0.05
    for ch, cw in zip(chunks, chunk_weights):
        ch_dur = usable_dur * (cw / total_w)
        t0 = cursor
        t1 = min(duration - 0.04, cursor + ch_dur)
        cursor = t1

        word_weights = [max(2, len(w)) for w in ch]
        w_sum = float(sum(word_weights)) or 1.0
        total_cs = max(10, int(round((t1 - t0) * 100)))

        parts: list[str] = []
        used_cs = 0
        for wi, (w, ww) in enumerate(zip(ch, word_weights)):
            if wi == len(ch) - 1:
                cs = max(4, total_cs - used_cs)
            else:
                cs = max(4, int(round(total_cs * (ww / w_sum))))
                used_cs += cs
            safe_w = _ass_escape(w)
            if HIGHLIGHT_WORD_RE.search(w):
                # Golden yellow highlight (#FACC15 -> BGR 15CCFA) when spoken!
                parts.append(f"{{\\kf{cs}\\1c&H0015CCFA&}}{safe_w}{{\\1c&H00FFFFFF&}}")
            else:
                parts.append(f"{{\\kf{cs}}}{safe_w}")

        line_txt = " ".join(parts)
        events.append(f"Dialogue: 0,{_ass_time(t0)},{_ass_time(t1)},Karaoke,,0,0,0,,{line_txt}")

    out_ass.parent.mkdir(parents=True, exist_ok=True)
    out_ass.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return out_ass


def generate_pov_story_bgm_wav(out_wav: Path, duration_sec: float, bpm: float = 76.0) -> Path:
    """
    Synthesize a warm, emotional lo-fi felt-piano + gentle deep sub-bass storytelling score
    (ideal for 'POV Panam' middle-class life & finance stories — never distracts from deep male voice!).
    """
    sr = 48000
    dur = max(4.0, float(duration_sec) + 1.0)
    n_samples = int(sr * dur)
    t = np.linspace(0.0, dur, n_samples, endpoint=False, dtype=np.float32)

    beat_dur = 60.0 / bpm
    bar_dur = beat_dur * 4.0
    bar_idx = (np.floor(t / bar_dur).astype(np.int32)) % 4
    bar_t = t - np.floor(t / bar_dur) * bar_dur

    # Emotional storytelling chord progression: Am9 -> Fmaj7 -> Cmaj9 -> G6
    bass_roots = np.array([110.00, 87.31, 130.81, 98.00], dtype=np.float32)  # A2, F2, C3, G2
    mid_notes = np.array([261.63, 220.00, 293.66, 246.94], dtype=np.float32)  # C4, A3, D4, B3
    top_notes = np.array([329.63, 329.63, 392.00, 329.63], dtype=np.float32)  # E4, E4, G4, E4

    root_f = bass_roots[bar_idx]
    mid_f = mid_notes[bar_idx]
    top_f = top_notes[bar_idx]

    # 1. Soft felt-piano chord swell at the start of every bar
    chord_env = (1.0 - np.exp(-bar_t * 14.0)) * np.exp(-bar_t * 0.72)
    piano = chord_env * (
        0.22 * np.sin(2.0 * np.pi * root_f * 2.0 * t)
        + 0.16 * np.sin(2.0 * np.pi * mid_f * t)
        + 0.12 * np.sin(2.0 * np.pi * top_f * t)
        + 0.04 * np.sin(4.0 * np.pi * mid_f * t)
    )

    # 2. Gentle warm sub-bass pad
    pad_env = (1.0 - np.exp(-bar_t * 4.0)) * np.exp(-bar_t * 0.25)
    sub_pad = 0.18 * pad_env * np.sin(2.0 * np.pi * root_f * t)

    # 3. Delicate reflective high piano arpeggio pulse on beats 1, 2, 3, 4
    beat_idx = np.floor(t / beat_dur).astype(np.int32)
    beat_t = t - beat_idx * beat_dur
    arp_ratios = np.array([2.0, 2.5, 3.0, 2.5], dtype=np.float32)
    arp_f = mid_f * arp_ratios[beat_idx % 4]
    arp_env = np.exp(-beat_t * 4.2) * np.isin(beat_idx % 4, [0, 2, 3]).astype(np.float32)
    arp = 0.055 * arp_env * np.sin(2.0 * np.pi * arp_f * t)

    mix = np.tanh((piano + sub_pad + arp) * 0.85) * 0.42

    fade_n = min(int(sr * 1.5), n_samples // 4)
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


def _gentle_comic_motion_expr(motion_style: int, frames: int, width: int, height: int, fps: int) -> str:
    """Subtle, classy 2D comic panel camera push/drift (1.00 -> 1.06, never dizzying!)."""
    style = motion_style % 4
    f_max = max(1, frames - 1)
    if style == 0:
        return f"zoompan=z='1.0+0.065*on/{f_max}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"
    if style == 1:
        return f"zoompan=z='1.065-0.06*on/{f_max}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"
    if style == 2:
        return f"zoompan=z='1.06':x='(iw-iw/zoom)*on/{f_max}':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"
    return f"zoompan=z='1.06':x='(iw-iw/zoom)*(1-on/{f_max})':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"


def build_image_scene_clip(
    *,
    image_path: Path,
    audio_path: Path,
    overlay_png: Path,
    out_mp4: Path,
    duration: float,
    ass_path: Path | None = None,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    motion_style: int = 0,
    pad_tail_sec: float = XFADE_SEC,
) -> tuple[Path, float]:
    """
    Build a 2D Comic Panel scene clip with gentle camera drift + metric/rule overlay + burned-in karaoke captions!
    Adds a clean `pad_tail_sec` silence tail so downstream cross-dissolves NEVER clip spoken words.
    """
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    total_dur = duration + max(0.0, pad_tail_sec)
    frames = max(fps, int(round(total_dur * fps)))
    scale_w, scale_h = int(width * 1.12), int(height * 1.12)
    kb = _gentle_comic_motion_expr(motion_style, frames, width, height, fps)

    ass_stage = f",ass='{_escape_ffmpeg_filter_path(ass_path)}'" if (ass_path and ass_path.exists()) else ""
    filter_complex = (
        f"[0:v]scale={scale_w}:{scale_h}:force_original_aspect_ratio=increase,"
        f"crop={scale_w}:{scale_h},{kb},format=rgba[bg];"
        f"[bg][2:v]overlay=0:0{ass_stage},format=yuv420p[vout];"
        f"[1:a]apad=pad_dur={pad_tail_sec + 0.1:.2f},atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS[aout]"
    )
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-t", f"{total_dur:.3f}", "-i", str(image_path),
        "-i", str(audio_path),
        "-loop", "1", "-t", f"{total_dur:.3f}", "-i", str(overlay_png),
        "-filter_complex", filter_complex,
        "-map", "[vout]",
        "-map", "[aout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "160k",
        "-t", f"{total_dur:.3f}",
        "-movflags", "+faststart",
        str(out_mp4),
    ]
    _run_ffmpeg(cmd)
    return out_mp4, total_dur


def build_video_scene_clip(
    *,
    video_path: Path,
    audio_path: Path,
    overlay_png: Path,
    out_mp4: Path,
    duration: float,
    ass_path: Path | None = None,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    pad_tail_sec: float = XFADE_SEC,
) -> tuple[Path, float]:
    """Full-screen animated 2D comic clip with metric/rule overlay + burned-in karaoke captions."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    total_dur = duration + max(0.0, pad_tail_sec)
    ass_stage = f",ass='{_escape_ffmpeg_filter_path(ass_path)}'" if (ass_path and ass_path.exists()) else ""
    filter_complex = (
        f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},fps={fps},format=rgba[vid];"
        f"[vid][2:v]overlay=0:0{ass_stage},format=yuv420p[vout];"
        f"[1:a]apad=pad_dur={pad_tail_sec + 0.1:.2f},atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS[aout]"
    )
    cmd = [
        "ffmpeg", "-y",
        "-stream_loop", "-1", "-i", str(video_path),
        "-i", str(audio_path),
        "-loop", "1", "-t", f"{total_dur:.3f}", "-i", str(overlay_png),
        "-filter_complex", filter_complex,
        "-map", "[vout]",
        "-map", "[aout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "160k",
        "-t", f"{total_dur:.3f}",
        "-movflags", "+faststart",
        str(out_mp4),
    ]
    _run_ffmpeg(cmd)
    return out_mp4, total_dur


def _xfade_batch(clips_with_durs: list[tuple[Path, float]], out_mp4: Path, fade_sec: float = XFADE_SEC) -> tuple[Path, float]:
    """Smoothly cross-dissolve 1..5 normalized clips with zero audio overlap clipping!"""
    if len(clips_with_durs) == 1:
        p, d = clips_with_durs[0]
        if p != out_mp4:
            _run_ffmpeg(["ffmpeg", "-y", "-i", str(p), "-c", "copy", str(out_mp4)])
        return out_mp4, d

    inputs: list[str] = []
    for p, _ in clips_with_durs:
        inputs.extend(["-i", str(p)])

    v_parts: list[str] = []
    a_parts: list[str] = []
    cur_v = "0:v"
    cur_a = "0:a"
    cum_dur = clips_with_durs[0][1]

    for idx in range(1, len(clips_with_durs)):
        d_i = clips_with_durs[idx][1]
        fd = min(fade_sec, max(0.15, min(cum_dur, d_i) * 0.25))
        offset = max(0.05, cum_dur - fd)
        next_v = f"xv{idx}"
        next_a = f"xa{idx}"
        v_parts.append(f"[{cur_v}][{idx}:v]xfade=transition=fade:duration={fd:.3f}:offset={offset:.3f}[{next_v}]")
        a_parts.append(f"[{cur_a}][{idx}:a]acrossfade=d={fd:.3f}:c1=tri:c2=tri[{next_a}]")
        cur_v = next_v
        cur_a = next_a
        cum_dur = offset + d_i

    fc = ";".join(v_parts + a_parts)
    cmd = [
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", fc,
        "-map", f"[{cur_v}]",
        "-map", f"[{cur_a}]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "160k",
        "-movflags", "+faststart",
        str(out_mp4),
    ]
    _run_ffmpeg(cmd)
    return out_mp4, cum_dur


def concatenate_clips(
    clip_paths: list[Path],
    out_mp4: Path,
    *,
    clip_durations: list[float] | None = None,
    srt_path: Path | None = None,
    add_ambient_pad: bool = True,
    smooth_xfade: bool = True,
) -> Path:
    """
    Assemble all comic scene clips using hierarchical smooth cross-dissolves (max 5 inputs per FFmpeg pass -> fast & low RAM!)
    and mix the warm emotional POV lo-fi felt-piano score gently underneath the deep bass male voiceover.
    """
    if not clip_paths:
        raise ValueError("No scene clips provided to concatenate.")

    from app.worker.tts_engine import probe_media_duration

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    raw_merged = out_mp4.parent / f"{out_mp4.stem}_merged.mp4"

    if smooth_xfade and len(clip_paths) > 1:
        durs = clip_durations if (clip_durations and len(clip_durations) == len(clip_paths)) else [probe_media_duration(p) for p in clip_paths]
        items: list[tuple[Path, float]] = list(zip(clip_paths, durs))
        stage = 0
        tmp_batches: list[Path] = []
        try:
            while len(items) > 1:
                next_items: list[tuple[Path, float]] = []
                for g_idx in range(0, len(items), 5):
                    group = items[g_idx : g_idx + 5]
                    if len(items) <= 5:
                        target = raw_merged
                    else:
                        target = out_mp4.parent / f"{out_mp4.stem}_xf_s{stage}_g{g_idx}.mp4"
                        tmp_batches.append(target)
                    merged_p, merged_d = _xfade_batch(group, target, fade_sec=XFADE_SEC)
                    next_items.append((merged_p, merged_d))
                items = next_items
                stage += 1
        finally:
            for tb in tmp_batches:
                tb.unlink(missing_ok=True)
    else:
        concat_txt = out_mp4.parent / f"{out_mp4.stem}_concat.txt"
        concat_txt.write_text("\n".join(f"file '{p.resolve().as_posix()}'" for p in clip_paths), encoding="utf-8")
        _run_ffmpeg(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(raw_merged)]
        )

    if add_ambient_pad:
        total_dur = probe_media_duration(raw_merged)
        bgm_wav = generate_pov_story_bgm_wav(out_mp4.parent / f"{out_mp4.stem}_pov_bgm.wav", total_dur)
        try:
            cmd = [
                "ffmpeg", "-y",
                "-i", str(raw_merged),
                "-i", str(bgm_wav),
                "-filter_complex",
                "[1:a]volume=0.11[bgm];"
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
            raw_merged.unlink(missing_ok=True)
    else:
        raw_merged.replace(out_mp4)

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
