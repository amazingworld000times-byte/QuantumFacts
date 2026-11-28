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

GEMINI_TTS_VOICES = {
    "Aoede", "Kore", "Leda", "Sulafat", "Zephyr", "Puck", "Charon", "Fenrir",
    "Callirrhoe", "Autonoe", "Despina", "Erinome", "Laomedeia", "Vindemiatrix",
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
    style_hint: str = "Warm, engaging, natural Tamil television news anchor with clear pronunciation and broadcast pacing",
) -> None:
    """100% Free Expressive Broadcast Tamil Voice via Gemini 2.5 Flash Preview TTS."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set")

    chosen_voice = voice_name if voice_name in GEMINI_TTS_VOICES else "Aoede"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-preview-tts:generateContent?key={api_key}"
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": f"Speak naturally as a {style_hint}. Read ONLY the exact script below without adding extra words:\n\n{text}"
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
                        # Master 24kHz PCM -> crisp broadcast 48kHz stereo MP3 with gentle warmth/compression
                        subprocess.run(
                            [
                                "ffmpeg", "-y",
                                "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", str(tmp_pcm),
                                "-af", "highpass=f=80,acompressor=threshold=-18dB:ratio=2.5:attack=10:release=120,loudnorm=I=-16:TP=-1.5:LRA=9",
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
                if resp.status_code in (429, 500, 503):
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
                "-af", "highpass=f=80,acompressor=threshold=-18dB:ratio=2.5:attack=10:release=120,loudnorm=I=-16:TP=-1.5:LRA=9",
                "-ar", "48000", "-ac", "2", "-b:a", "160k",
                str(out_mp3),
            ],
            check=True,
            capture_output=True,
            timeout=45,
        )
    finally:
        raw_mp3.unlink(missing_ok=True)


def _synthesize_google_cloud_tts(text: str, out_mp3: Path, voice: str) -> None:
    from google.cloud import texttospeech

    client = texttospeech.TextToSpeechClient()
    synthesis_input = texttospeech.SynthesisInput(text=text)
    lang_code = "-".join(voice.split("-")[:2]) if "-" in voice else "ta-IN"
    voice_params = texttospeech.VoiceSelectionParams(
        language_code=lang_code,
        name=voice if voice.startswith(("ta-", "en-")) and "Neural" not in voice else "ta-IN-Wavenet-A",
    )
    audio_config = texttospeech.AudioConfig(audio_encoding=texttospeech.AudioEncoding.MP3)
    response = client.synthesize_speech(
        input=synthesis_input,
        voice=voice_params,
        audio_config=audio_config,
    )
    out_mp3.write_bytes(response.audio_content)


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
    voice_style: str = "Warm, engaging Tamil TV news presenter",
    rate: str = "+4%",
    pitch: str = "+0Hz",
) -> float:
    """Generate expressive broadcast Tamil/English narration audio and return exact duration in seconds."""
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    clean_text = " ".join(text.split()).strip()
    if not clean_text:
        _generate_silent_fallback(out_mp3, 2.0)
        return 2.0

    # 1. Primary: Free Gemini Expressive Broadcast TTS (natural emotion & Tamil prosody!)
    if provider == "gemini_tts" and os.getenv("GEMINI_API_KEY", "").strip():
        try:
            await _synthesize_gemini_tts(
                clean_text,
                out_mp3,
                voice_name=gemini_voice or "Aoede",
                style_hint=voice_style or "Warm, engaging Tamil TV news presenter",
            )
            return probe_media_duration(out_mp3)
        except Exception as exc:
            logger.warning("Gemini Expressive TTS failed (%s), falling back to free edge-tts.", exc)

    # 2. Optional Google Cloud TTS Always Free
    if provider == "google_cloud_tts" and os.getenv("GOOGLE_APPLICATION_CREDENTIALS"):
        try:
            _synthesize_google_cloud_tts(clean_text, out_mp3, voice)
            return probe_media_duration(out_mp3)
        except Exception as exc:
            logger.warning("Google Cloud TTS failed (%s), falling back to free edge-tts.", exc)

    # 3. Reliable Free Unlimited edge-tts
    try:
        edge_voice = voice if "-" in voice else "ta-IN-PallaviNeural"
        await _synthesize_edge_tts(clean_text, out_mp3, edge_voice, rate, pitch)
        return probe_media_duration(out_mp3)
    except Exception as exc:
        logger.warning("edge-tts failed (%s), using timed silent track for dry-run resilience.", exc)
        approx_sec = max(3.0, min(15.0, len(clean_text.split()) / 2.2))
        _generate_silent_fallback(out_mp3, approx_sec)
        return probe_media_duration(out_mp3)


def format_srt_timestamp(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    hrs, rem = divmod(ms, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{millis:03d}"


def build_srt_file(scene_entries: list[dict[str, Any]], srt_path: Path) -> Path:
    """Create chunked SRT subtitle file aligned with each scene's exact TTS duration."""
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
        chunk_size = 8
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
