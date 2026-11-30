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
BEAT_XFADE_SEC = 0.32
INTRA_TRANSITIONS = ["smoothleft", "fade", "smoothright", "wipeleft", "dissolve"]

HIGHLIGHT_WORD_RE = re.compile(
    r"(₹|\d|lakh|crore|sip|emi|salary|dubai|rent|loan|rule|debt|tax|profit|loss|interest|fund|bank|gold|free|zero|pov|chennai|coimbatore|savings|peace)",
    re.IGNORECASE,
)


def _run_ffmpeg(cmd: list[str], timeout: int = 420) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg failed:\nCMD: {' '.join(cmd)}\nERR: {proc.stderr[-900:]}")


def _escape_ffmpeg_filter_path(path: Path) -> str:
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
    """Word-by-word karaoke .ass subtitle file (white spoken, #FACC15 golden-yellow numbers/keywords, gray upcoming)."""
    clean = " ".join(str(caption_text or "").split()).strip()
    if not clean:
        return None

    is_vertical = height > width
    if os.name == "nt":
        font_name = "Nirmala UI" if is_tamil_script else "Segoe UI"
    else:
        font_name = "Noto Sans Tamil" if is_tamil_script else "Noto Sans"

    font_size = int(height * (0.044 if not is_vertical else 0.032))
    margin_v = int(height * (0.062 if not is_vertical else 0.160))
    margin_lr = int(width * (0.08 if not is_vertical else 0.07))
    outline_px = 4.4 if not is_vertical else 3.8

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Karaoke,{font_name},{font_size},&H00FFFFFF,&H009AA4B2,&H00080A10,&H78000000,-1,0,0,0,100,100,0.4,0,1,{outline_px},2.2,2,{margin_lr},{margin_lr},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    words = clean.split()
    chunk_size = 7 if not is_vertical else 5
    chunks = [words[i : i + chunk_size] for i in range(0, len(words), chunk_size)]
    if not chunks:
        return None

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
                parts.append(f"{{\\kf{cs}\\1c&H0015CCFA&}}{safe_w}{{\\1c&H00FFFFFF&}}")
            else:
                parts.append(f"{{\\kf{cs}}}{safe_w}")

        events.append(f"Dialogue: 0,{_ass_time(t0)},{_ass_time(t1)},Karaoke,,0,0,0,,{' '.join(parts)}")

    out_ass.parent.mkdir(parents=True, exist_ok=True)
    out_ass.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return out_ass


def generate_pov_story_bgm_wav(out_wav: Path, duration_sec: float, bpm: float = 78.0) -> Path:
    """Warm emotional lo-fi felt-piano + gentle deep sub-bass storytelling score."""
    sr = 48000
    dur = max(4.0, float(duration_sec) + 1.0)
    n_samples = int(sr * dur)
    t = np.linspace(0.0, dur, n_samples, endpoint=False, dtype=np.float32)

    beat_dur = 60.0 / bpm
    bar_dur = beat_dur * 4.0
    bar_idx = (np.floor(t / bar_dur).astype(np.int32)) % 4
    bar_t = t - np.floor(t / bar_dur) * bar_dur

    bass_roots = np.array([110.00, 87.31, 130.81, 98.00], dtype=np.float32)
    mid_notes = np.array([261.63, 220.00, 293.66, 246.94], dtype=np.float32)
    top_notes = np.array([329.63, 329.63, 392.00, 329.63], dtype=np.float32)

    root_f = bass_roots[bar_idx]
    mid_f = mid_notes[bar_idx]
    top_f = top_notes[bar_idx]

    chord_env = (1.0 - np.exp(-bar_t * 14.0)) * np.exp(-bar_t * 0.72)
    piano = chord_env * (
        0.22 * np.sin(2.0 * np.pi * root_f * 2.0 * t)
        + 0.16 * np.sin(2.0 * np.pi * mid_f * t)
        + 0.12 * np.sin(2.0 * np.pi * top_f * t)
        + 0.04 * np.sin(4.0 * np.pi * mid_f * t)
    )
    pad_env = (1.0 - np.exp(-bar_t * 4.0)) * np.exp(-bar_t * 0.25)
    sub_pad = 0.18 * pad_env * np.sin(2.0 * np.pi * root_f * t)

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


def _dynamic_comic_motion_expr(motion_style: int, frames: int, width: int, height: int, fps: int) -> str:
    """
    6 crisp, energetic 2D comic camera animations biased toward the upper-third (y=0.30)
    so South Indian comic faces & heads are NEVER cropped on 16:9 widescreen!
    """
    style = motion_style % 6
    f_max = max(1, frames - 1)
    if style == 0:
        # Smooth cinematic push-in toward upper-center subject
        return f"zoompan=z='1.02+0.12*on/{f_max}':x='iw/2-(iw/zoom/2)':y='(ih-ih/zoom)*0.30':d={frames}:s={width}x{height}:fps={fps}"
    if style == 1:
        # Dramatic pull-back reveal
        return f"zoompan=z='1.15-0.12*on/{f_max}':x='iw/2-(iw/zoom/2)':y='(ih-ih/zoom)*0.30':d={frames}:s={width}x{height}:fps={fps}"
    if style == 2:
        # Smooth left-to-right comic pan
        return f"zoompan=z='1.12':x='(iw-iw/zoom)*on/{f_max}':y='(ih-ih/zoom)*0.28':d={frames}:s={width}x{height}:fps={fps}"
    if style == 3:
        # Smooth right-to-left comic pan
        return f"zoompan=z='1.12':x='(iw-iw/zoom)*(1-on/{f_max})':y='(ih-ih/zoom)*0.28':d={frames}:s={width}x{height}:fps={fps}"
    if style == 4:
        # Vertical tilt-up reveal
        return f"zoompan=z='1.12':x='iw/2-(iw/zoom/2)':y='(ih-ih/zoom)*(0.55-0.35*on/{f_max})':d={frames}:s={width}x{height}:fps={fps}"
    # Punchy eased impact zoom
    return f"zoompan=z='1.0+0.14*sqrt(on/{f_max})':x='iw/2-(iw/zoom/2)':y='(ih-ih/zoom)*0.30':d={frames}:s={width}x{height}:fps={fps}"


def render_comic_beat_video(
    *,
    image_path: Path,
    out_mp4: Path,
    duration: float,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    motion_style: int = 0,
    overlay_png: Path | None = None,
) -> Path:
    """
    Render a single silent, razor-sharp 30fps animated 2D comic shot (3.5-6.5s) with:
      - Lanczos HD upscale + subtle unsharp mask (keeps FLUX black ink outlines super crisp at 1080p!)
      - Dynamic animated camera push/pan/tilt (never static!)
      - Animated smooth glide-in for the iOS metric / golden rule overlay!
    """
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    frames = max(fps, int(round(duration * fps)))
    scale_w, scale_h = int(width * 1.16), int(height * 1.16)
    kb = _dynamic_comic_motion_expr(motion_style, frames, width, height, fps)

    if overlay_png and overlay_png.exists():
        # Smooth animated slide-and-fade entrance for the metric/rule overlay (glides cleanly from t=0.18s -> 0.65s!)
        fc = (
            f"[0:v]scale={scale_w}:{scale_h}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={scale_w}:{scale_h}:(iw-{scale_w})/2:(ih-{scale_h})*0.30,"
            f"unsharp=5:5:0.45:3:3:0.20,{kb},format=rgba[bg];"
            f"[1:v]format=rgba,fade=t=in:st=0.15:d=0.38:alpha=1[ov];"
            f"[bg][ov]overlay=x='if(lt(t,0.15),{int(width*0.06)},if(lt(t,0.62),{int(width*0.06)}*pow(1-(t-0.15)/0.47,3),0))':y=0,"
            f"format=yuv420p[vout]"
        )
        cmd = [
            "ffmpeg", "-y",
            "-loop", "1", "-t", f"{duration:.3f}", "-i", str(image_path),
            "-loop", "1", "-t", f"{duration:.3f}", "-i", str(overlay_png),
            "-filter_complex", fc,
            "-map", "[vout]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-t", f"{duration:.3f}",
            "-an",
            str(out_mp4),
        ]
    else:
        fc = (
            f"[0:v]scale={scale_w}:{scale_h}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={scale_w}:{scale_h}:(iw-{scale_w})/2:(ih-{scale_h})*0.30,"
            f"unsharp=5:5:0.45:3:3:0.20,{kb},format=yuv420p[vout]"
        )
        cmd = [
            "ffmpeg", "-y",
            "-loop", "1", "-t", f"{duration:.3f}", "-i", str(image_path),
            "-filter_complex", fc,
            "-map", "[vout]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-t", f"{duration:.3f}",
            "-an",
            str(out_mp4),
        ]
    _run_ffmpeg(cmd)
    return out_mp4


def render_animated_video_beat(
    *,
    video_path: Path,
    out_mp4: Path,
    duration: float,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    overlay_png: Path | None = None,
) -> Path:
    """Normalize an AI-animated 2D comic video clip (Wan 2.1) into a silent 30fps beat."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    if overlay_png and overlay_png.exists():
        fc = (
            f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={width}:{height},fps={fps},format=rgba[bg];"
            f"[1:v]format=rgba,fade=t=in:st=0.15:d=0.38:alpha=1[ov];"
            f"[bg][ov]overlay=0:0,format=yuv420p[vout]"
        )
        cmd = [
            "ffmpeg", "-y",
            "-stream_loop", "-1", "-i", str(video_path),
            "-loop", "1", "-t", f"{duration:.3f}", "-i", str(overlay_png),
            "-filter_complex", fc,
            "-map", "[vout]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-t", f"{duration:.3f}",
            "-an",
            str(out_mp4),
        ]
    else:
        fc = (
            f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={width}:{height},fps={fps},format=yuv420p[vout]"
        )
        cmd = [
            "ffmpeg", "-y",
            "-stream_loop", "-1", "-i", str(video_path),
            "-filter_complex", fc,
            "-map", "[vout]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-t", f"{duration:.3f}",
            "-an",
            str(out_mp4),
        ]
    _run_ffmpeg(cmd)
    return out_mp4


def build_multi_beat_scene_clip(
    *,
    beat_videos: list[tuple[Path, float]],
    audio_path: Path,
    out_mp4: Path,
    duration: float,
    ass_path: Path | None = None,
    scene_idx: int = 0,
    pad_tail_sec: float = XFADE_SEC,
) -> tuple[Path, float]:
    """
    Combine 2-3 distinct visual beats (Comic Shot 1 -> 30fps Animated Chart/Question/Rule -> Comic Shot 2)
    into ONE seamless statement clip with:
      - Smooth varied intra-scene xfade transitions (smoothleft / fade / wipeleft / smoothright)
      - Continuous rock-steady word-by-word karaoke captions burned on top across ALL beats!
      - Exact voiceover audio + clean breathing tail so inter-scene dissolves never cut words!
    """
    if not beat_videos:
        raise ValueError("build_multi_beat_scene_clip requires at least 1 beat video.")

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    total_dur = duration + max(0.0, pad_tail_sec)
    ass_stage = f",ass='{_escape_ffmpeg_filter_path(ass_path)}'" if (ass_path and ass_path.exists()) else ""

    inputs: list[str] = []
    for p, _ in beat_videos:
        inputs.extend(["-i", str(p)])
    audio_inp_idx = len(beat_videos)
    inputs.extend(["-i", str(audio_path)])

    filter_parts: list[str] = []
    if len(beat_videos) == 1:
        filter_parts.append(f"[0:v]setpts=PTS-STARTPTS{ass_stage},format=yuv420p[vout]")
    else:
        cur_v = "0:v"
        cum_d = beat_videos[0][1]
        for bi in range(1, len(beat_videos)):
            d_i = beat_videos[bi][1]
            fd = min(BEAT_XFADE_SEC, max(0.15, min(cum_d, d_i) * 0.22))
            offset = max(0.1, cum_d - fd)
            trans = INTRA_TRANSITIONS[(scene_idx + bi) % len(INTRA_TRANSITIONS)]
            nxt_v = f"bv{bi}"
            filter_parts.append(f"[{cur_v}][{bi}:v]xfade=transition={trans}:duration={fd:.3f}:offset={offset:.3f}[{nxt_v}]")
            cur_v = nxt_v
            cum_d = offset + d_i
        filter_parts.append(f"[{cur_v}]setpts=PTS-STARTPTS{ass_stage},format=yuv420p[vout]")

    filter_parts.append(
        f"[{audio_inp_idx}:a]apad=pad_dur={pad_tail_sec + 0.15:.2f},atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS[aout]"
    )

    cmd = [
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", ";".join(filter_parts),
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

    cmd = [
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", ";".join(v_parts + a_parts),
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
    """Assemble all multi-beat scene clips via hierarchical cross-dissolves + warm POV felt-piano BGM."""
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
        _run_ffmpeg(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(raw_merged)])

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
