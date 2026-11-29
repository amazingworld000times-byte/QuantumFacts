from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import edge_tts
import httpx

logger = logging.getLogger("tamil_studio.tts")
_GEMINI_TTS_DAILY_EXHAUSTED = False

GEMINI_TTS_VOICES = {
    # Deep Bass & Rich Male Narrators (Primary!)
    "Charon", "Fenrir", "Orus", "Iapetus", "Alnilam", "Enceladus", "Umbriel", "Puck",
    "Achird", "Algieba", "Algenib", "Gacrux", "Rasalgethi", "Sadaltager", "Schedar", "Zubenelgenubi",
    # Female Narrator options (voice-only)
    "Aoede", "Kore", "Leda", "Sulafat", "Zephyr", "Callirrhoe", "Autonoe", "Despina",
}

# (Gemini expressive cue, rate offset %, pitch offset Hz relative to narrator's base pitch)
EMOTION_DIRECTIONS: dict[str, tuple[str, int, int]] = {
    "pov_emotional": (
        "Deep warm South Indian male Tamil storyteller narrating a personal first-person POV life story — "
        "heartfelt, calm weight, genuine human pauses at '...', NEVER robotic or news-anchor stiff",
        0,
        0,
    ),
    "shocked_hook": (
        "Deep resonant Tamil storyteller opening with a gripping cold-open contrast — "
        "strong intriguing emphasis on numbers and turning points, natural spoken Chennai Tamil cadence",
        2,
        1,
    ),
    "curious_question": (
        "Relatable Tamil elder brother talking thoughtfully to a friend — warm curious inflection on questions",
        1,
        1,
    ),
    "dramatic_twist": (
        "Intense deep-bass Tamil storyteller revealing a painful or shocking reality twist — "
        "slightly slower pace, lower serious tone, crisp pause before the punchline",
        -2,
        -2,
    ),
    "excited_reveal": (
        "Confident engaging Tamil finance & life storyteller revealing real numbers and math clearly — "
        "dynamic emphasis on rupee figures, warm energy",
        2,
        1,
    ),
    "investigative_deepdive": (
        "Smart grounded Tamil explainer breaking down real-world facts with clear natural highs and lows",
        0,
        0,
    ),
    "wisdom_rule": (
        "Calm, authoritative, wise deep-voiced Tamil mentor sharing practical life & money rules — "
        "steady resonant delivery with memorable pauses",
        -1,
        -1,
    ),
    "punchy_outro": (
        "Warm heartfelt Tamil storyteller wrapping up with a thought-provoking question for viewers",
        1,
        0,
    ),
}


def _parse_int_offset(val: str, default: int = 0) -> int:
    m = re.search(r"([+-]?\d+)", str(val or ""))
    return int(m.group(1)) if m else default


def _format_rate(base_rate: str, delta: int) -> str:
    val = max(-20, min(25, _parse_int_offset(base_rate, 6) + delta))
    return f"{val:+d}%"


def _format_pitch(base_pitch: str, delta: int) -> str:
    val = max(-18, min(10, _parse_int_offset(base_pitch, -8) + delta))
    return f"{val:+d}Hz"


def _build_mastering_filter(bass_boost_db: int = 7, speed_tempo: float = 1.0) -> str:
    db = max(0, min(12, int(bass_boost_db)))
    parts: list[str] = []
    if abs(speed_tempo - 1.0) > 0.005:
        parts.append(f"atempo={speed_tempo:.2f}")
    # Keep sub-bass fundamentals down to 55Hz for deep male voice warmth!
    parts.append("highpass=f=55" if db >= 4 else "highpass=f=80")
    if db > 0:
        parts.append(f"equalizer=f=110:width_type=o:width=1.6:g={db}")
        parts.append(f"equalizer=f=240:width_type=o:width=1.4:g={max(1, db // 3)}")
    parts.append("equalizer=f=3200:width_type=o:width=1.4:g=2")
    parts.append("acompressor=threshold=-16dB:ratio=3:attack=8:release=110")
    parts.append("loudnorm=I=-15:TP=-1.5:LRA=8")
    return ",".join(parts)


def probe_media_duration(media_path: Path) -> float:
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(media_path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {media_path}: {proc.stderr}")
    return max(0.5, float(proc.stdout.strip()))


async def _synthesize_gemini_tts(
    text: str,
    out_mp3: Path,
    voice_name: str = "Charon",
    emotion: str = "pov_emotional",
    modulation_style: str = "pov_deep_storyteller",
    voice_style: str = "",
    bass_boost_db: int = 7,
) -> None:
    """100% Free Expressive Deep-Bass Tamil Voice via Gemini 2.5 Flash Preview TTS."""
    global _GEMINI_TTS_DAILY_EXHAUSTED
    if _GEMINI_TTS_DAILY_EXHAUSTED:
        raise RuntimeError("Gemini TTS daily free quota already reached")
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set")

    chosen_voice = voice_name if voice_name in GEMINI_TTS_VOICES else "Charon"
    cue, _, _ = EMOTION_DIRECTIONS.get(emotion, EMOTION_DIRECTIONS["pov_emotional"])
    persona_dir = f"{voice_style}. " if voice_style else ""
    if modulation_style == "suspense_documentary":
        persona_dir += "Ultra-deep hypnotic cinematic Tamil documentary narrator with dramatic pauses. "
    elif modulation_style == "viral_tamil_explainer":
        persona_dir += "Punchy engaging Tamil YouTube storyteller (Margin Machi rhythm) with crisp emphasis on numbers. "
    else:
        persona_dir += "Warm, resonant deep-bass South Indian male POV storyteller (POV Panam style). "

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-preview-tts:generateContent?key={api_key}"
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": (
                            f"[Voice direction: {persona_dir}{cue}. Read ONLY the exact Tamil script below with "
                            f"rich deep human voice, natural conversational pauses at '...' and paragraph breaks, "
                            f"and genuine emotional modulation. Do not add extra words]:\n\n{text}"
                        )
                    }
                ]
            }
        ],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": chosen_voice}}
            },
        },
    }

    af_chain = _build_mastering_filter(bass_boost_db=bass_boost_db, speed_tempo=1.03)
    last_err: Exception | None = None
    async with httpx.AsyncClient(timeout=95.0) as client:
        for attempt in range(3):
            try:
                resp = await client.post(url, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    inline = data["candidates"][0]["content"]["parts"][0]["inlineData"]
                    pcm_bytes = base64.b64decode(inline["data"])
                    tmp_pcm = out_mp3.with_suffix(".pcm")
                    tmp_pcm.write_bytes(pcm_bytes)
                    try:
                        subprocess.run(
                            [
                                "ffmpeg", "-y",
                                "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", str(tmp_pcm),
                                "-af", af_chain,
                                "-ar", "48000", "-ac", "2", "-b:a", "160k",
                                str(out_mp3),
                            ],
                            check=True,
                            capture_output=True,
                            timeout=60,
                        )
                    finally:
                        tmp_pcm.unlink(missing_ok=True)
                    return
                if resp.status_code == 429:
                    low = resp.text.lower()
                    if "perday" in low or "daily" in low or "limit: 0" in low:
                        _GEMINI_TTS_DAILY_EXHAUSTED = True
                        raise RuntimeError("Gemini TTS daily free quota exhausted")
                    last_err = RuntimeError(f"Gemini TTS 429 RPM limit: {resp.text[:160]}")
                    await asyncio.sleep(22.0)
                    continue
                if resp.status_code in (500, 503):
                    last_err = RuntimeError(f"Gemini TTS HTTP {resp.status_code}: {resp.text[:160]}")
                    await asyncio.sleep(3.0 * (attempt + 1))
                    continue
                raise RuntimeError(f"Gemini TTS HTTP {resp.status_code}: {resp.text[:200]}")
            except Exception as exc:
                last_err = exc
                if _GEMINI_TTS_DAILY_EXHAUSTED:
                    break
                if attempt < 2:
                    await asyncio.sleep(3.0 * (attempt + 1))
    raise RuntimeError(f"Gemini TTS failed: {last_err}")


def _detect_silence_midpoints(audio_path: Path) -> list[float]:
    proc = subprocess.run(
        [
            "ffmpeg", "-i", str(audio_path),
            "-af", "silencedetect=noise=-32dB:d=0.35",
            "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
        timeout=45,
    )
    starts = [float(m) for m in re.findall(r"silence_start:\s*([0-9.]+)", proc.stderr)]
    ends = [float(m) for m in re.findall(r"silence_end:\s*([0-9.]+)", proc.stderr)]
    mids = []
    for s, e in zip(starts, ends):
        if s > 0.8:
            mids.append((s + e) / 2.0)
    return mids


def _split_batched_audio(batch_mp3: Path, texts: list[str], out_paths: list[Path]) -> list[float]:
    total_dur = probe_media_duration(batch_mp3)
    if len(texts) == 1:
        batch_mp3.replace(out_paths[0])
        return [total_dur]

    char_weights = [max(10, len(t.strip())) for t in texts]
    total_chars = float(sum(char_weights))
    silences = _detect_silence_midpoints(batch_mp3)

    cut_points = [0.0]
    cum = 0.0
    for w in char_weights[:-1]:
        cum += w
        target_t = total_dur * (cum / total_chars)
        valid = [s for s in silences if cut_points[-1] + 1.2 < s < total_dur - 1.0 and abs(s - target_t) <= 2.8]
        chosen = min(valid, key=lambda s: abs(s - target_t)) if valid else target_t
        chosen = max(cut_points[-1] + 1.0, min(total_dur - 0.8, chosen))
        cut_points.append(chosen)
    cut_points.append(total_dur)

    durations: list[float] = []
    for i, out_p in enumerate(out_paths):
        t0, t1 = cut_points[i], cut_points[i + 1]
        seg_dur = max(0.8, t1 - t0)
        subprocess.run(
            [
                "ffmpeg", "-y", "-ss", f"{t0:.3f}", "-t", f"{seg_dur:.3f}",
                "-i", str(batch_mp3),
                "-c:a", "libmp3lame", "-b:a", "160k", "-ar", "48000", "-ac", "2",
                str(out_p),
            ],
            check=True,
            capture_output=True,
            timeout=45,
        )
        durations.append(probe_media_duration(out_p))
    batch_mp3.unlink(missing_ok=True)
    return durations


async def _synthesize_edge_tts(
    text: str,
    out_mp3: Path,
    voice: str,
    rate: str,
    pitch: str,
    bass_boost_db: int = 7,
) -> None:
    raw_mp3 = out_mp3.with_suffix(".raw.mp3")
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
    await communicate.save(str(raw_mp3))
    af_chain = _build_mastering_filter(bass_boost_db=bass_boost_db, speed_tempo=1.0)
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(raw_mp3),
                "-af", af_chain,
                "-ar", "48000", "-ac", "2", "-b:a", "160k",
                str(out_mp3),
            ],
            check=True,
            capture_output=True,
            timeout=45,
        )
    finally:
        raw_mp3.unlink(missing_ok=True)


def _generate_silent_fallback(out_mp3: Path, seconds: float = 4.0) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
            "-t", f"{seconds:.2f}", "-q:a", "9", "-acodec", "libmp3lame", str(out_mp3),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )


async def synthesize_scenes_audio_consistent(
    scenes: list[dict[str, Any]],
    out_paths: list[Path],
    *,
    provider: str = "gemini_tts",
    voice: str = "ta-IN-ValluvarNeural",
    gemini_voice: str = "Charon",
    voice_modulation_style: str = "pov_deep_storyteller",
    voice_style: str = "",
    rate: str = "+6%",
    pitch: str = "-8Hz",
    bass_boost_db: int = 7,
    batch_size: int = 5,
) -> list[float]:
    """
    Synthesizes ALL scenes with ONE SINGLE CONSISTENT DEEP-BASS VOICE from start to finish!
    - Batches 4-6 scenes into one Gemini Expressive TTS call (respects 3 RPM cap cleanly!)
    - Applies warm sub-bass studio EQ (110Hz + 240Hz) so the male narrator sounds cinema-grade.
    - Falls back consistently across all scenes to deep-pitched edge-tts (ta-IN-ValluvarNeural) + sub-bass EQ.
    """
    for p in out_paths:
        p.parent.mkdir(parents=True, exist_ok=True)

    # 1. Try Batched Gemini Expressive Deep Bass TTS
    if provider == "gemini_tts" and os.getenv("GEMINI_API_KEY", "").strip() and not _GEMINI_TTS_DAILY_EXHAUSTED:
        try:
            all_durs: list[float] = []
            num_batches = (len(scenes) + batch_size - 1) // batch_size
            for b_idx in range(num_batches):
                if b_idx > 0:
                    await asyncio.sleep(21.0)
                start = b_idx * batch_size
                end = min(len(scenes), start + batch_size)
                sub_scenes = scenes[start:end]
                sub_paths = out_paths[start:end]
                texts = [" ".join(str(s.get("narration", "")).split()).strip() for s in sub_scenes]
                combined = "\n\n...\n\n".join(texts)
                batch_mp3 = sub_paths[0].with_name(f"batch_{b_idx:02d}_{sub_paths[0].name}")
                dominant_emo = sub_scenes[0].get("emotion", "pov_emotional")
                await _synthesize_gemini_tts(
                    combined,
                    batch_mp3,
                    voice_name=gemini_voice or "Charon",
                    emotion=dominant_emo,
                    modulation_style=voice_modulation_style,
                    voice_style=voice_style,
                    bass_boost_db=bass_boost_db,
                )
                durs = _split_batched_audio(batch_mp3, texts, sub_paths)
                all_durs.extend(durs)
            logger.info(
                "Synthesized all %d scenes with consistent Gemini Deep-Bass TTS (%s, +%ddB bass, %d call(s))!",
                len(scenes), gemini_voice, bass_boost_db, num_batches,
            )
            return all_durs
        except Exception as exc:
            logger.warning(
                "Batched Gemini TTS unavailable (%s); using consistent deep-bass edge-tts (%s, pitch=%s, +%ddB) across ALL scenes.",
                exc, voice, pitch, bass_boost_db,
            )

    # 2. Consistent Deep-Bass edge-tts across ALL scenes (never switches speaker mid-video!)
    durs: list[float] = []
    edge_voice = voice if "-" in voice else "ta-IN-ValluvarNeural"
    for sc, out_mp3 in zip(scenes, out_paths):
        clean_text = " ".join(str(sc.get("narration", "")).split()).strip()
        if not clean_text:
            _generate_silent_fallback(out_mp3, 2.0)
            durs.append(2.0)
            continue
        _, rate_delta, pitch_delta = EMOTION_DIRECTIONS.get(
            sc.get("emotion", "pov_emotional"), EMOTION_DIRECTIONS["pov_emotional"]
        )
        scene_rate = _format_rate(rate, rate_delta)
        scene_pitch = _format_pitch(pitch, pitch_delta)
        try:
            await _synthesize_edge_tts(
                clean_text, out_mp3, edge_voice, scene_rate, scene_pitch, bass_boost_db=bass_boost_db
            )
            durs.append(probe_media_duration(out_mp3))
        except Exception as exc:
            logger.warning("edge-tts failed (%s), timed silent fallback.", exc)
            approx = max(3.0, min(12.0, len(clean_text.split()) / 2.4))
            _generate_silent_fallback(out_mp3, approx)
            durs.append(probe_media_duration(out_mp3))
    return durs


async def synthesize_scene_audio(
    text: str,
    out_mp3: Path,
    *,
    provider: str = "gemini_tts",
    voice: str = "ta-IN-ValluvarNeural",
    gemini_voice: str = "Charon",
    emotion: str = "pov_emotional",
    voice_modulation_style: str = "pov_deep_storyteller",
    voice_style: str = "",
    rate: str = "+6%",
    pitch: str = "-8Hz",
    bass_boost_db: int = 7,
) -> float:
    durs = await synthesize_scenes_audio_consistent(
        [{"narration": text, "emotion": emotion}],
        [out_mp3],
        provider=provider,
        voice=voice,
        gemini_voice=gemini_voice,
        voice_modulation_style=voice_modulation_style,
        voice_style=voice_style,
        rate=rate,
        pitch=pitch,
        bass_boost_db=bass_boost_db,
        batch_size=1,
    )
    return durs[0]


def format_srt_timestamp(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    hrs, rem = divmod(ms, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{millis:03d}"


def build_srt_file(scene_entries: list[dict[str, Any]], srt_path: Path) -> Path:
    lines: list[str] = []
    idx = 1
    cursor = 0.0
    for entry in scene_entries:
        dur = float(entry["duration"])
        text = " ".join(str(entry.get("narration", "")).split())
        if not text:
            cursor += dur
            continue
        words = text.split()
        chunk_size = 6
        chunks = [" ".join(words[i : i + chunk_size]) for i in range(0, len(words), chunk_size)]
        per_chunk = dur / max(1, len(chunks))
        for c_idx, chunk in enumerate(chunks):
            t0 = cursor + c_idx * per_chunk
            t1 = cursor + (c_idx + 1) * per_chunk
            lines.append(f"{idx}\n{format_srt_timestamp(t0)} --> {format_srt_timestamp(t1)}\n{chunk}\n")
            idx += 1
        cursor += dur
    srt_path.write_text("\n".join(lines), encoding="utf-8")
    return srt_path
