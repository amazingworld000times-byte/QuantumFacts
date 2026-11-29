from __future__ import annotations

import asyncio
import base64
import logging
import os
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

# Margin Machi / Viral Tamil Explainer scene-by-scene vocal modulation cues!
EMOTION_DIRECTIONS: dict[str, tuple[str, str, str]] = {
    # emotion: (Gemini acting cue, edge-tts rate, edge-tts pitch)
    "shocked_hook": (
        "Energetic, amazed young Tamil YouTube storyteller (Margin Machi / Madan Gowri style). "
        "Start punchy and expressive with surprised rising intonation on the question, lively conversational rhythm, NEVER flat or robotic like a newsreader",
        "+14%",
        "+5Hz",
    ),
    "curious_question": (
        "Engaging, curious Tamil YouTube explainer talking directly to a friend — warm conversational Chennai Tamil flow, "
        "natural rising tone on questions, lively pace, zero monotone",
        "+10%",
        "+3Hz",
    ),
    "dramatic_twist": (
        "Dramatic Tamil storyteller revealing a shocking twist — lower your tone slightly with intrigue, "
        "pause cleanly at ellipses (...), then burst with amazed excitement on the twist",
        "+8%",
        "-1Hz",
    ),
    "excited_reveal": (
        "Enthusiastic, upbeat Tamil YouTube host breaking down mind-blowing numbers and facts — "
        "animated pitch variation, crisp energy, smiling voice",
        "+13%",
        "+4Hz",
    ),
    "investigative_deepdive": (
        "Smart, gripping Tamil business & science explainer — clear confident storytelling with natural vocal highs and lows, "
        "conversational spoken cadence, engaging pauses",
        "+10%",
        "+1Hz",
    ),
    "punchy_outro": (
        "Friendly, high-energy Tamil YouTuber wrapping up with a warm punchy call-to-action — bright upbeat ending",
        "+12%",
        "+4Hz",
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
    voice_name: str = "Puck",
    emotion: str = "excited_reveal",
    modulation_style: str = "viral_tamil_explainer",
) -> None:
    """100% Free Expressive Modulated Tamil Voice via Gemini 2.5 Flash Preview TTS."""
    global _GEMINI_TTS_DAILY_EXHAUSTED
    if _GEMINI_TTS_DAILY_EXHAUSTED:
        raise RuntimeError("Gemini TTS daily free quota already reached for this job")
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set")

    chosen_voice = voice_name if voice_name in GEMINI_TTS_VOICES else "Puck"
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
                        "text": f"[Voice direction: {cue}. Speak ONLY the exact text below with natural pauses and rich pitch modulation — do not add any intro or extra words]:\n\n{text}"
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
    async with httpx.AsyncClient(timeout=65.0) as client:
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
                        # Energetic 1.07x YouTube creator pace + warm studio mic EQ + tight broadcast compression
                        subprocess.run(
                            [
                                "ffmpeg", "-y",
                                "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", str(tmp_pcm),
                                "-af",
                                "silenceremove=start_periods=1:start_silence=0.05:start_threshold=-45dB,"
                                "atempo=1.07,"
                                "highpass=f=85,"
                                "equalizer=f=3200:width_type=o:width=1.4:g=3,"
                                "acompressor=threshold=-16dB:ratio=3:attack=8:release=100,"
                                "loudnorm=I=-15:TP=-1.5:LRA=8",
                                "-ar", "48000", "-ac", "2", "-b:a", "160k",
                                str(out_mp3),
                            ],
                            check=True,
                            capture_output=True,
                            timeout=45,
                        )
                    finally:
                        tmp_pcm.unlink(missing_ok=True)
                    return
                if resp.status_code == 429:
                    if "exceeded your current quota" in resp.text.lower():
                        _GEMINI_TTS_DAILY_EXHAUSTED = True
                        raise RuntimeError("Gemini TTS daily free quota exhausted")
                    last_err = RuntimeError(f"Gemini TTS HTTP 429: {resp.text[:160]}")
                    await asyncio.sleep(2.0 * (attempt + 1))
                    continue
                if resp.status_code in (500, 503):
                    last_err = RuntimeError(f"Gemini TTS HTTP {resp.status_code}: {resp.text[:160]}")
                    await asyncio.sleep(2.0 * (attempt + 1))
                    continue
                raise RuntimeError(f"Gemini TTS HTTP {resp.status_code}: {resp.text[:200]}")
            except Exception as exc:
                last_err = exc
                if attempt < 2:
                    await asyncio.sleep(2.0 * (attempt + 1))
    raise RuntimeError(f"Gemini TTS failed after retries: {last_err}")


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


async def synthesize_scene_audio(
    text: str,
    out_mp3: Path,
    *,
    provider: str = "gemini_tts",
    voice: str = "ta-IN-PallaviNeural",
    gemini_voice: str = "Aoede",
    emotion: str = "excited_reveal",
    voice_modulation_style: str = "viral_tamil_explainer",
    voice_style: str = "",
    rate: str = "+10%",
    pitch: str = "+2Hz",
) -> float:
    """Generate expressive modulated spoken Tamil narration and return exact duration in seconds."""
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    clean_text = " ".join(text.split()).strip()
    if not clean_text:
        _generate_silent_fallback(out_mp3, 2.0)
        return 2.0

    _, emo_rate, emo_pitch = EMOTION_DIRECTIONS.get(emotion, EMOTION_DIRECTIONS["excited_reveal"])

    # 1. Primary: Free Gemini Expressive Broadcast TTS with per-scene emotional modulation!
    if provider == "gemini_tts" and os.getenv("GEMINI_API_KEY", "").strip():
        try:
            await _synthesize_gemini_tts(
                clean_text,
                out_mp3,
                voice_name=gemini_voice or "Aoede",
                emotion=emotion,
                modulation_style=voice_modulation_style,
            )
            return probe_media_duration(out_mp3)
        except Exception as exc:
            logger.warning("Gemini Expressive TTS failed (%s), falling back to modulated edge-tts.", exc)

    # 2. Fallback: Modulated Free Unlimited edge-tts
    try:
        edge_voice = voice if "-" in voice else "ta-IN-PallaviNeural"
        await _synthesize_edge_tts(clean_text, out_mp3, edge_voice, emo_rate or rate, emo_pitch or pitch)
        return probe_media_duration(out_mp3)
    except Exception as exc:
        logger.warning("edge-tts failed (%s), using timed silent track.", exc)
        approx_sec = max(3.0, min(12.0, len(clean_text.split()) / 2.4))
        _generate_silent_fallback(out_mp3, approx_sec)
        return probe_media_duration(out_mp3)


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
