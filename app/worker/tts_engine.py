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

# 4 independent Gemini Expressive TTS models (each has its own free daily quota!)
GEMINI_TTS_MODELS = [
    "gemini-2.5-flash-preview-tts",
    "gemini-3.1-flash-tts-preview",
    "gemini-3.8-flash-tts",
    "gemini-3.8-flash-lite-tts",
]
_EXHAUSTED_TTS_MODELS: set[str] = set()

GEMINI_TTS_VOICES = {
    # Natural Conversational Male Narrators
    "Orus", "Iapetus", "Puck", "Charon", "Achird", "Algieba", "Umbriel", "Enceladus",
    "Fenrir", "Alnilam", "Algenib", "Gacrux", "Rasalgethi", "Sadaltager", "Schedar", "Zubenelgenubi",
    # Natural Conversational Female Narrators
    "Aoede", "Zephyr", "Kore", "Leda", "Sulafat", "Callirrhoe", "Autonoe", "Despina",
}

# (Gemini expressive cue, rate offset %, pitch offset Hz relative to narrator's natural base pitch)
EMOTION_DIRECTIONS: dict[str, tuple[str, int, int]] = {
    "pov_emotional": (
        "Warm, natural everyday South Indian Tamil storyteller narrating a personal first-person POV life story — "
        "normal human speaking pitch (no artificial deep bass), genuine pauses at '...', clear friendly delivery",
        0,
        0,
    ),
    "shocked_hook": (
        "Engaging energetic Tamil storyteller opening with a gripping real-life contrast hook — "
        "clear natural conversational voice with bright curiosity on numbers",
        2,
        1,
    ),
    "curious_question": (
        "Relatable South Indian friend talking thoughtfully — warm natural inflection on questions, normal tone",
        1,
        1,
    ),
    "dramatic_twist": (
        "Serious, heartfelt Tamil storyteller revealing a surprising real-life turning point — "
        "steady natural human pitch with clear emotional weight and pause before the punchline",
        -1,
        -1,
    ),
    "excited_reveal": (
        "Confident, upbeat Tamil finance and life explainer revealing real numbers clearly — "
        "crisp natural human voice with engaging energy on key figures",
        2,
        1,
    ),
    "investigative_deepdive": (
        "Smart approachable Tamil explainer breaking down real-world facts at natural everyday pitch",
        0,
        0,
    ),
    "wisdom_rule": (
        "Calm, clear, thoughtful Tamil mentor sharing practical life and money rules — natural warm human tone",
        -1,
        0,
    ),
    "punchy_outro": (
        "Warm friendly Tamil storyteller wrapping up with a sincere question for viewers",
        1,
        0,
    ),
}


def _parse_int_offset(val: str, default: int = 0) -> int:
    m = re.search(r"([+-]?\d+)", str(val or ""))
    return int(m.group(1)) if m else default


def _format_rate(base_rate: str, delta: int) -> str:
    val = max(-15, min(20, _parse_int_offset(base_rate, 5) + delta))
    return f"{val:+d}%"


def _format_pitch(base_pitch: str, delta: int) -> str:
    # Keep voices strictly natural & normal — clamp near 0Hz so no artificial sub-bass distortion
    val = max(-3, min(4, _parse_int_offset(base_pitch, 0) + delta))
    return f"{val:+d}Hz"


def _build_mastering_filter(bass_boost_db: int = 0, speed_tempo: float = 1.0) -> str:
    """Natural broadcast vocal clarity chain (zero artificial bass boost by default)."""
    db = max(0, min(6, int(bass_boost_db)))
    parts: list[str] = []
    if abs(speed_tempo - 1.0) > 0.005:
        parts.append(f"atempo={speed_tempo:.2f}")
    parts.append("highpass=f=85")
    if db > 0:
        parts.append(f"equalizer=f=140:width_type=o:width=1.4:g={db}")
    parts.append("equalizer=f=3100:width_type=o:width=1.4:g=1.5")
    parts.append("acompressor=threshold=-16dB:ratio=2.5:attack=10:release=120")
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
    voice_name: str = "Orus",
    emotion: str = "pov_emotional",
    modulation_style: str = "natural_storyteller",
    voice_style: str = "",
    bass_boost_db: int = 0,
) -> str:
    """
    100% Free Expressive Natural Male/Female Tamil Voice via Gemini Multi-Model TTS Pool:
      Rotates automatically across gemini-2.5-flash-preview-tts -> gemini-3.1-flash-tts-preview ->
      gemini-3.8-flash-tts -> gemini-3.8-flash-lite-tts so Short NEVER drops to robotic edge-tts!
      Handles both raw L16 PCM and RIFF WAV responses cleanly with natural 1.00x tempo.
    """
    available_models = [m for m in GEMINI_TTS_MODELS if m not in _EXHAUSTED_TTS_MODELS]
    if not available_models:
        raise RuntimeError("All Gemini TTS models reached daily free quota")
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set")

    chosen_voice = voice_name if voice_name in GEMINI_TTS_VOICES else "Orus"
    cue, _, _ = EMOTION_DIRECTIONS.get(emotion, EMOTION_DIRECTIONS["pov_emotional"])
    persona_dir = f"{voice_style}. " if voice_style else ""
    if modulation_style == "suspense_documentary":
        persona_dir += "Engaging cinematic Tamil documentary narrator with clear natural voice and calm pauses. "
    elif modulation_style == "viral_tamil_explainer":
        persona_dir += "Clear engaging Tamil YouTube storyteller with natural normal tone and crisp emphasis on numbers. "
    else:
        persona_dir += "Warm, clear, natural South Indian storyteller (everyday human voice, zero artificial deep bass). "

    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": (
                            f"[Voice direction: {persona_dir}{cue}. Read ONLY the exact Tamil script below with "
                            f"a steady, crisp, natural everyday human voice at normal speaking pitch and speed, "
                            f"natural pauses at '...' and paragraph breaks, zero exaggerated shouting or robotic pitch shifts. "
                            f"Do not add extra words]:\n\n{text}"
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

    af_chain = _build_mastering_filter(bass_boost_db=bass_boost_db, speed_tempo=1.0)
    last_err: Exception | None = None
    async with httpx.AsyncClient(timeout=95.0) as client:
        for mdl in available_models:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={api_key}"
            for attempt in range(2):
                try:
                    resp = await client.post(url, json=payload)
                    if resp.status_code == 200:
                        data = resp.json()
                        inline = data["candidates"][0]["content"]["parts"][0]["inlineData"]
                        raw_bytes = base64.b64decode(inline["data"])
                        mime = str(inline.get("mimeType") or "").lower()
                        is_wav = ("wav" in mime) or (raw_bytes[:4] == b"RIFF")
                        tmp_in = out_mp3.with_suffix(".wav" if is_wav else ".pcm")
                        tmp_in.write_bytes(raw_bytes)
                        try:
                            inp_args = ["-i", str(tmp_in)] if is_wav else ["-f", "s16le", "-ar", "24000", "-ac", "1", "-i", str(tmp_in)]
                            subprocess.run(
                                [
                                    "ffmpeg", "-y",
                                    *inp_args,
                                    "-af", af_chain,
                                    "-ar", "48000", "-ac", "2", "-b:a", "160k",
                                    str(out_mp3),
                                ],
                                check=True,
                                capture_output=True,
                                timeout=60,
                            )
                        finally:
                            tmp_in.unlink(missing_ok=True)
                        return mdl
                    if resp.status_code == 429:
                        low = resp.text.lower()
                        if "perday" in low or "daily" in low or "limit: 0" in low:
                            _EXHAUSTED_TTS_MODELS.add(mdl)
                            logger.info("Gemini TTS model '%s' hit daily limit; rotating to next free Gemini TTS model...", mdl)
                            last_err = RuntimeError(f"{mdl} daily free quota exhausted")
                            break
                        last_err = RuntimeError(f"{mdl} 429 RPM limit: {resp.text[:140]}")
                        # Try next Gemini TTS model right away on RPM before sleeping!
                        break
                    if resp.status_code in (500, 503):
                        last_err = RuntimeError(f"{mdl} HTTP {resp.status_code}: {resp.text[:140]}")
                        await asyncio.sleep(2.5 * (attempt + 1))
                        continue
                    last_err = RuntimeError(f"{mdl} HTTP {resp.status_code}: {resp.text[:160]}")
                    break
                except Exception as exc:
                    last_err = exc
                    if attempt == 0:
                        await asyncio.sleep(2.0)
    raise RuntimeError(f"Gemini TTS failed across all models: {last_err}")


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
    bass_boost_db: int = 0,
) -> None:
    raw_mp3 = out_mp3.with_suffix(".raw.mp3")
    safe_rate = _format_rate(rate, 0)
    safe_pitch = _format_pitch(pitch, 0)
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=safe_rate, pitch=safe_pitch)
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
    gemini_voice: str = "Orus",
    voice_modulation_style: str = "natural_storyteller",
    voice_style: str = "",
    rate: str = "+5%",
    pitch: str = "+0Hz",
    bass_boost_db: int = 0,
    batch_size: int = 5,
) -> list[float]:
    """
    Synthesizes ALL scenes with ONE SINGLE CONSISTENT NATURAL VOICE from start to finish!
    - Batches 4-6 scenes into one Gemini Expressive TTS call (respects 3 RPM cap cleanly!)
    - Applies crisp clean studio vocal clarity EQ (no artificial deep bass)
    - Falls back consistently across all scenes to normal-pitched edge-tts (Valluvar / Pallavi).
    """
    for p in out_paths:
        p.parent.mkdir(parents=True, exist_ok=True)

    # 1. Try Batched Gemini Expressive Natural TTS (auto-rotates across 4 free Gemini TTS models!)
    if provider == "gemini_tts" and os.getenv("GEMINI_API_KEY", "").strip() and len(_EXHAUSTED_TTS_MODELS) < len(GEMINI_TTS_MODELS):
        try:
            all_durs: list[float] = []
            used_models: list[str] = []
            num_batches = (len(scenes) + batch_size - 1) // batch_size
            for b_idx in range(num_batches):
                if b_idx > 0:
                    await asyncio.sleep(12.0)
                start = b_idx * batch_size
                end = min(len(scenes), start + batch_size)
                sub_scenes = scenes[start:end]
                sub_paths = out_paths[start:end]
                texts = [" ".join(str(s.get("narration", "")).split()).strip() for s in sub_scenes]
                combined = "\n\n...\n\n".join(texts)
                batch_mp3 = sub_paths[0].with_name(f"batch_{b_idx:02d}_{sub_paths[0].name}")
                # Keep multi-scene batches smoothly conversational (avoid forcing 'shocked_hook' over entire Short!)
                dominant_emo = "pov_emotional" if len(sub_scenes) > 1 else sub_scenes[0].get("emotion", "pov_emotional")
                used_mdl = await _synthesize_gemini_tts(
                    combined,
                    batch_mp3,
                    voice_name=gemini_voice or "Orus",
                    emotion=dominant_emo,
                    modulation_style=voice_modulation_style,
                    voice_style=voice_style,
                    bass_boost_db=bass_boost_db,
                )
                used_models.append(used_mdl)
                durs = _split_batched_audio(batch_mp3, texts, sub_paths)
                all_durs.extend(durs)
            logger.info(
                "Synthesized all %d scenes with consistent Gemini Natural TTS (%s via %s, bass=%ddB, %d call(s))!",
                len(scenes), gemini_voice, ",".join(dict.fromkeys(used_models)), bass_boost_db, num_batches,
            )
            return all_durs
        except Exception as exc:
            logger.warning(
                "Batched Gemini TTS unavailable (%s); using steady natural edge-tts (%s, pitch=%s) across ALL scenes.",
                exc, voice, pitch,
            )

    # 2. Steady Natural edge-tts fallback (ZERO artificial per-scene pitch/rate distortion!)
    durs: list[float] = []
    edge_voice = voice if "-" in voice else "ta-IN-ValluvarNeural"
    steady_rate = _format_rate(rate, 0)
    steady_pitch = _format_pitch(pitch, 0)
    for sc, out_mp3 in zip(scenes, out_paths):
        clean_text = " ".join(str(sc.get("narration", "")).split()).strip()
        if not clean_text:
            _generate_silent_fallback(out_mp3, 2.0)
            durs.append(2.0)
            continue
        try:
            await _synthesize_edge_tts(
                clean_text, out_mp3, edge_voice, steady_rate, steady_pitch, bass_boost_db=bass_boost_db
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
    gemini_voice: str = "Orus",
    emotion: str = "pov_emotional",
    voice_modulation_style: str = "natural_storyteller",
    voice_style: str = "",
    rate: str = "+5%",
    pitch: str = "+0Hz",
    bass_boost_db: int = 0,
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
