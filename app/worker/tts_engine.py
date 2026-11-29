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
    "Puck", "Aoede", "Kore", "Leda", "Sulafat", "Zephyr", "Charon", "Fenrir",
    "Callirrhoe", "Autonoe", "Despina", "Erinome", "Laomedeia", "Vindemiatrix",
}

EMOTION_DIRECTIONS: dict[str, tuple[str, str, str]] = {
    "shocked_hook": (
        "Energetic, amazed young Tamil YouTube storyteller (Margin Machi style). "
        "Punchy surprised rising intonation on questions, lively conversational rhythm, NEVER flat or robotic",
        "+13%",
        "+4Hz",
    ),
    "curious_question": (
        "Engaging curious Tamil YouTube explainer talking to a friend — warm Chennai Tamil flow, rising tone on questions",
        "+10%",
        "+2Hz",
    ),
    "dramatic_twist": (
        "Dramatic Tamil storyteller revealing a shocking twist — lower tone with suspense, pause on ellipses, burst with excitement",
        "+8%",
        "-1Hz",
    ),
    "excited_reveal": (
        "Enthusiastic upbeat Tamil YouTube host breaking down mind-blowing facts — animated pitch variation, smiling energy",
        "+12%",
        "+3Hz",
    ),
    "investigative_deepdive": (
        "Smart gripping Tamil explainer — confident storytelling with natural vocal highs and lows, conversational spoken cadence",
        "+10%",
        "+1Hz",
    ),
    "punchy_outro": (
        "Friendly high-energy Tamil YouTuber wrapping up with a warm punchy call-to-action",
        "+12%",
        "+3Hz",
    ),
}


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
    voice_name: str = "Aoede",
    emotion: str = "excited_reveal",
    modulation_style: str = "viral_tamil_explainer",
) -> None:
    """100% Free Expressive Modulated Tamil Voice via Gemini 2.5 Flash Preview TTS."""
    global _GEMINI_TTS_DAILY_EXHAUSTED
    if _GEMINI_TTS_DAILY_EXHAUSTED:
        raise RuntimeError("Gemini TTS daily free quota already reached")
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set")

    chosen_voice = voice_name if voice_name in GEMINI_TTS_VOICES else "Aoede"
    cue, _, _ = EMOTION_DIRECTIONS.get(emotion, EMOTION_DIRECTIONS["excited_reveal"])
    if modulation_style == "suspense_documentary":
        cue = f"Deep cinematic Tamil documentary narrator with dramatic pauses and rich vocal modulation. {cue}"
    elif modulation_style == "news_briefing":
        cue = f"Crisp energetic prime-time Tamil TV host with dynamic inflection. {cue}"

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-preview-tts:generateContent?key={api_key}"
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": (
                            f"[Voice direction: {cue}. Read ONLY the exact Tamil script below with natural human emotion, "
                            f"conversational pauses at '...' and paragraph breaks, and expressive pitch modulation. "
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
                                "-af",
                                "atempo=1.06,"
                                "highpass=f=85,"
                                "equalizer=f=3200:width_type=o:width=1.4:g=3,"
                                "acompressor=threshold=-16dB:ratio=3:attack=8:release=100,"
                                "loudnorm=I=-15:TP=-1.5:LRA=8",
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
                    # Transient per-minute limit (3 RPM) — wait cleanly and retry!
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
    """Find natural breath/pause midpoints in batched audio so scene cuts land cleanly between sentences."""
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
    """Split one continuous Gemini Expressive TTS batch cleanly across scenes at natural breath pauses."""
    total_dur = probe_media_duration(batch_mp3)
    if len(texts) == 1:
        batch_mp3.replace(out_paths[0])
        return [total_dur]

    char_weights = [max(10, len(t.strip())) for t in texts]
    total_chars = float(sum(char_weights))
    silences = _detect_silence_midpoints(batch_mp3)

    # Pick cut points closest to proportional character positions using real detected pauses
    cut_points = [0.0]
    cum = 0.0
    for w in char_weights[:-1]:
        cum += w
        target_t = total_dur * (cum / total_chars)
        # Snap to nearest real silence within +/- 2.5 seconds so we never chop a word!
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


async def _synthesize_edge_tts(text: str, out_mp3: Path, voice: str, rate: str, pitch: str) -> None:
    raw_mp3 = out_mp3.with_suffix(".raw.mp3")
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
    await communicate.save(str(raw_mp3))
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(raw_mp3),
                "-af",
                "highpass=f=85,equalizer=f=3200:width_type=o:width=1.4:g=3,"
                "acompressor=threshold=-16dB:ratio=3:attack=8:release=100,loudnorm=I=-15:TP=-1.5:LRA=8",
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
    voice: str = "ta-IN-PallaviNeural",
    gemini_voice: str = "Aoede",
    voice_modulation_style: str = "viral_tamil_explainer",
    rate: str = "+10%",
    pitch: str = "+2Hz",
    batch_size: int = 5,
) -> list[float]:
    """
    Synthesizes ALL scenes with ONE SINGLE CONSISTENT VOICE from start to finish!
    - Batches 4-6 scenes into a single Gemini Expressive TTS call (only 1 call for Shorts, 3-4 calls for 18-scene Long!)
    - Spaces batches gently to stay safely under Gemini Free Tier's 3 RPM cap (never switches speaker mid-video!)
    - If Gemini TTS daily free quota is exhausted, uses modulated edge-tts consistently across ALL scenes.
    """
    for p in out_paths:
        p.parent.mkdir(parents=True, exist_ok=True)

    # 1. Try Batched Gemini Expressive TTS first (1-4 API calls total instead of 18!)
    if provider == "gemini_tts" and os.getenv("GEMINI_API_KEY", "").strip() and not _GEMINI_TTS_DAILY_EXHAUSTED:
        try:
            all_durs: list[float] = []
            num_batches = (len(scenes) + batch_size - 1) // batch_size
            for b_idx in range(num_batches):
                if b_idx > 0:
                    # Respect Gemini Free Tier 3 RPM cleanly so batch #4 NEVER hits 429!
                    await asyncio.sleep(21.0)
                start = b_idx * batch_size
                end = min(len(scenes), start + batch_size)
                sub_scenes = scenes[start:end]
                sub_paths = out_paths[start:end]
                texts = [" ".join(str(s.get("narration", "")).split()).strip() for s in sub_scenes]
                combined = "\n\n...\n\n".join(texts)
                batch_mp3 = sub_paths[0].with_name(f"batch_{b_idx:02d}_{sub_paths[0].name}")
                dominant_emo = sub_scenes[0].get("emotion", "excited_reveal")
                await _synthesize_gemini_tts(
                    combined,
                    batch_mp3,
                    voice_name=gemini_voice or "Aoede",
                    emotion=dominant_emo,
                    modulation_style=voice_modulation_style,
                )
                durs = _split_batched_audio(batch_mp3, texts, sub_paths)
                all_durs.extend(durs)
            logger.info("Synthesized all %d scenes with 1 consistent Gemini Expressive TTS voice (%d API call(s))!", len(scenes), num_batches)
            return all_durs
        except Exception as exc:
            logger.warning("Batched Gemini TTS unavailable (%s); using consistent modulated edge-tts across ALL scenes so voice never changes mid-video.", exc)

    # 2. Consistent Modulated edge-tts fallback across ALL scenes (zero mid-video voice switch!)
    durs: list[float] = []
    edge_voice = voice if "-" in voice else "ta-IN-PallaviNeural"
    for sc, out_mp3 in zip(scenes, out_paths):
        clean_text = " ".join(str(sc.get("narration", "")).split()).strip()
        if not clean_text:
            _generate_silent_fallback(out_mp3, 2.0)
            durs.append(2.0)
            continue
        _, emo_rate, emo_pitch = EMOTION_DIRECTIONS.get(sc.get("emotion", "excited_reveal"), EMOTION_DIRECTIONS["excited_reveal"])
        try:
            await _synthesize_edge_tts(clean_text, out_mp3, edge_voice, emo_rate or rate, emo_pitch or pitch)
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
    voice: str = "ta-IN-PallaviNeural",
    gemini_voice: str = "Aoede",
    emotion: str = "excited_reveal",
    voice_modulation_style: str = "viral_tamil_explainer",
    rate: str = "+10%",
    pitch: str = "+2Hz",
) -> float:
    durs = await synthesize_scenes_audio_consistent(
        [{"narration": text, "emotion": emotion}],
        [out_mp3],
        provider=provider,
        voice=voice,
        gemini_voice=gemini_voice,
        voice_modulation_style=voice_modulation_style,
        rate=rate,
        pitch=pitch,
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
