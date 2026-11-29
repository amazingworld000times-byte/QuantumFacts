from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from typing import Any

import httpx

from app.worker.news_finder import NewsStory

logger = logging.getLogger("tamil_studio.script")

BANNED_GREETINGS = [
    "வணக்கம் நண்பர்களே",
    "வணக்கம்!",
    "ஹலோ நண்பர்களே",
    "ஹலோ எவ்ரிஒன்",
    "hi friends",
    "hello friends",
    "welcome to our channel",
    "welcome back",
]


def _extract_json_block(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    # Strip <think>...</think> blocks if model emits reasoning tokens (e.g. Qwen3)
    cleaned = re.sub(r"<think>.*?</think>", "", cleaned, flags=re.DOTALL).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def _strip_banned_intros(narration: str) -> str:
    txt = narration.strip()
    for bad in BANNED_GREETINGS:
        if txt.lower().startswith(bad.lower()):
            txt = txt[len(bad) :].lstrip(" !.,:-—")
    return txt


def _build_storyboard_prompt(story: NewsStory, config: dict[str, Any]) -> str:
    mode = config.get("video_mode", "both")
    pres_style = config.get("presentation_style", "cinematic_explainer")
    lang = config.get("language", "ta")
    target_min = int(config.get("target_long_minutes", 9))

    if mode == "short":
        num_scenes = 7
        words_per_scene = "16-24"
        duration_hint = "50-56 seconds total — FAST CUTS every 6-8 seconds!"
    else:
        num_scenes = max(12, min(20, int(target_min * 2)))
        words_per_scene = "55-80"
        duration_hint = f"around {target_min} minutes total with fast-paced visual changes!"

    if pres_style == "cinematic_explainer":
        scene_type_rule = (
            'ALL scenes MUST have "type": "broll_video" (100% full-screen moving AI video & real documentary footage — NO news anchor desk scenes!).'
        )
    elif pres_style == "hd_anchor_hook":
        scene_type_rule = (
            'Scene 1 ONLY has "type": "anchor" (short 6-8s punchy hook); ALL remaining scenes MUST have "type": "broll_video".'
        )
    else:
        scene_type_rule = (
            'Scene 1 and final scene have "type": "anchor"; ALL middle scenes MUST have "type": "broll_video".'
        )

    lang_guide = (
        """SPOKEN COLLOQUIAL TAMIL (பேச்சுத் தமிழ் — EXACTLY like Margin Machi / Almost Everything Tamil / Madan Gowri YouTube style!):
- STRICTLY FORBIDDEN: NEVER start with "வணக்கம் நண்பர்களே", "வணக்கம்", "ஹலோ", "Hi friends", "Welcome to our channel", or "இன்று நாம் பார்க்கப் போகும் தலைப்பு".
- Start at 0.0 seconds with a SHOCKING COLD-OPEN HOOK question or unbelievable fact!
- Write the way smart young Tamils ACTUALLY talk on viral YouTube videos — NOT textbook news Tamil!
  * USE natural spoken forms: "நடக்குது", "பண்ணிருக்கு", "யோசிச்சு பாருங்க...", "தெரியுமா?", "ஆனா இங்கதான் செம ட்விஸ்ட்!", "சொன்னா நம்ப மாட்டீங்க!", "இப்போ பாருங்க...", "நிஜமாவே ஷாக் ஆயிடுவீங்க!"
  * MIX natural everyday English words smoothly (Tanglish flow): "scientists", "shocking", "million", "secret", "data", "record", "research", "twist", "economics".
  * AVOID robotic formal words like "வெளியிட்டுள்ள தகவலின்படி", "குறிப்பிடத்தக்கது", "முக்கிய அம்சங்கள்", "கருத்தை கமெண்ட் செய்யுங்கள்".
  * Add natural rhythm cues: short sentences, ellipses (...) for suspense pauses, exclamation marks (!) for energy, and direct questions (?) for engagement!"""
        if lang == "ta"
        else """HIGH-ENERGY CONVERSATIONAL YOUTUBE EXPLAINER ENGLISH (Veritasium / Johnny Harris / Kurzgesagt style):
- ZERO "Hi friends", ZERO "Welcome back". Start at 0.0s with an irresistible cold-open hook!
- Short, punchy, expressive sentences with natural pauses (...), questions (?), and dramatic twists!"""
    )

    return f"""You are a viral Tamil YouTube storyteller creating a fast-paced, high-retention video about this real worldwide news story:

STORY:
- Headline: {story.title}
- Source: {story.source}
- Summary: {story.summary}

VOICE & SCRIPT STYLE:
{lang_guide}

STRUCTURE & VISUAL RULES:
- Target length: {duration_hint}
- Total scenes in "scenes": {num_scenes} scenes ({words_per_scene} words per scene).
- Also provide 6-7 fast-cut scenes (15-22 words each, total ~52 seconds) in "short_scenes" for the vertical YouTube Short!
- {scene_type_rule}
- EVERY SINGLE SCENE MUST HAVE:
  1. "emotion": one of ["shocked_hook", "curious_question", "dramatic_twist", "excited_reveal", "investigative_deepdive", "punchy_outro"] — vary emotions across scenes for rich voice modulation!
  2. "stock_query": A UNIQUE, SPECIFIC 2-4 word English visual search query for finding REAL moving HD footage/photos (NEVER repeat the same stock_query across scenes! Example: Scene 1="giant leatherback turtle swimming", Scene 2="deep blue ocean coral reef", Scene 3="marine biologist tracking ocean", Scene 4="world ocean currents satellite").
  3. "visual_prompt": A vivid, concrete English cinematic motion prompt describing real-world action (camera moving, subject moving, dramatic lighting, NO text/words in image).
  4. "on_screen_headline": Ultra-short 2-5 word punchy hook phrase for on-screen kinetic callout.

Return ONLY valid JSON:
{{
  "youtube_title": "Viral high-CTR title (spoken Tamil + English hook keyword, max 92 chars)",
  "youtube_description": "Engaging 2-paragraph summary in spoken Tamil + source link",
  "tags": ["TamilFacts", "QuantumFacts", "AmazingWorldTamil", "ScienceTamil", "ViralTamil"],
  "thumbnail_headline": "3-4 SHOCKING WORDS",
  "short_title": "Viral Short title with #Shorts (max 88 chars)",
  "scenes": [
    {{
      "scene_number": 1,
      "type": "broll_video",
      "emotion": "shocked_hook",
      "narration": "Cold-open shocking spoken Tamil hook...",
      "on_screen_headline": "3-5 word punchy hook",
      "stock_query": "unique specific english keywords",
      "visual_prompt": "Cinematic 4k moving camera shot of..."
    }}
  ],
  "short_scenes": [
    {{
      "scene_number": 1,
      "type": "broll_video",
      "emotion": "shocked_hook",
      "narration": "Fast 7-second viral cold-open hook...",
      "on_screen_headline": "3-4 word hook",
      "stock_query": "unique specific english keywords",
      "visual_prompt": "Cinematic moving shot of..."
    }}
  ]
}}"""


async def _call_gemini(prompt: str, model: str) -> str:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set")
    # Put fastest reliable models first (30s timeout each so a slow model never stalls the job!)
    ordered = [model, "gemini-3.1-flash-lite", "gemini-3-flash-preview"]
    models_to_try = list(dict.fromkeys(m for m in ordered if m))
    last_err: Exception | None = None
    async with httpx.AsyncClient(timeout=35.0) as client:
        for mdl in models_to_try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={api_key}"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.85,
                    "responseMimeType": "application/json",
                },
            }
            for attempt in range(2):
                try:
                    resp = await client.post(url, json=payload)
                    if resp.status_code == 200:
                        data = resp.json()
                        return data["candidates"][0]["content"]["parts"][0]["text"]
                    last_err = RuntimeError(f"Gemini ({mdl}) HTTP {resp.status_code}: {resp.text[:200]}")
                    if resp.status_code in (429, 500, 503):
                        await asyncio.sleep(1.5 * (attempt + 1))
                        continue
                    break
                except Exception as exc:
                    last_err = RuntimeError(f"Gemini ({mdl}) exception: {exc}")
                    await asyncio.sleep(1.0)
    raise RuntimeError(str(last_err or "Gemini API failed"))


async def _call_groq(prompt: str, model: str) -> str:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GROQ_API_KEY not set")
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    ordered = [model, "qwen/qwen3.8-27b", "openai/gpt-oss-120b"]
    models_to_try = list(dict.fromkeys(m for m in ordered if m))
    last_err: Exception | None = None
    # Note: Avoid strict response_format=json_object on Groq as it fails with HTTP 400 on Tamil UTF-8 quotes
    async with httpx.AsyncClient(timeout=40.0) as client:
        for mdl in models_to_try:
            payload = {
                "model": mdl,
                "temperature": 0.8,
                "messages": [
                    {"role": "system", "content": "Return ONLY a valid raw JSON object matching the user's schema. No markdown explanation."},
                    {"role": "user", "content": prompt},
                ],
            }
            try:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code == 200:
                    return resp.json()["choices"][0]["message"]["content"]
                last_err = RuntimeError(f"Groq ({mdl}) HTTP {resp.status_code}: {resp.text[:220]}")
            except Exception as exc:
                last_err = RuntimeError(f"Groq ({mdl}) exception: {exc}")
    raise RuntimeError(str(last_err or "Groq API failed"))


def _clean_storyboard(parsed: dict[str, Any], story: NewsStory, pres_style: str) -> dict[str, Any]:
    for list_key in ("scenes", "short_scenes"):
        items = parsed.get(list_key) or []
        for idx, sc in enumerate(items):
            sc["narration"] = _strip_banned_intros(str(sc.get("narration", "")))
            sc.setdefault("emotion", ["shocked_hook", "curious_question", "investigative_deepdive", "dramatic_twist", "excited_reveal", "punchy_outro"][idx % 6])
            sc.setdefault("stock_query", story.title[:40])
            sc.setdefault("visual_prompt", f"Cinematic moving footage of {sc['stock_query']}")
            sc.setdefault("on_screen_headline", story.title[:48])
            if pres_style == "cinematic_explainer":
                sc["type"] = "broll_video"
            elif pres_style == "hd_anchor_hook":
                sc["type"] = "anchor" if idx == 0 else "broll_video"
    parsed.setdefault("short_scenes", (parsed.get("scenes") or [])[:6])
    parsed.setdefault("youtube_title", f"{story.title[:72]} | Tamil")
    parsed.setdefault("youtube_description", story.summary or story.title)
    parsed.setdefault("tags", ["QuantumFacts", "TamilFacts", "AmazingWorldTamil", "ScienceTamil"])
    parsed.setdefault("thumbnail_headline", story.title[:30])
    parsed.setdefault("short_title", f"{parsed['youtube_title'][:76]} #Shorts")
    return parsed


def _fallback_storyboard(story: NewsStory, config: dict[str, Any]) -> dict[str, Any]:
    """Energetic cold-open spoken Tamil fallback (ZERO 'Hi friends / வணக்கம் நண்பர்களே'!)."""
    pres_style = config.get("presentation_style", "cinematic_explainer")
    topic_words = [w for w in re.sub(r"[^a-zA-Z0-9\s]", " ", story.title).split() if len(w) > 3]
    q1 = " ".join(topic_words[:3]) or "earth space science"
    q2 = " ".join(topic_words[1:4]) or "modern research laboratory"
    q3 = " ".join(topic_words[-3:]) or "ocean nature aerial"
    q4 = "world technology future city"

    scenes = [
        {
            "scene_number": 1,
            "type": "broll_video",
            "emotion": "shocked_hook",
            "narration": f"இது நிஜமாவே நடக்குதான்னு கேட்டா நீங்களே ஷாக் ஆயிடுவீங்க! {story.title} — உலகம் முழுக்க விஞ்ஞானிகளையே ஆச்சரியப்பட வச்ச சம்பவம் இது!",
            "on_screen_headline": "உலகையே ஷாக் ஆக்கிய சம்பவம்!",
            "stock_query": q1,
            "visual_prompt": f"Dramatic cinematic moving camera shot of {story.title}, glowing atmosphere, 4k documentary",
        },
        {
            "scene_number": 2,
            "type": "broll_video",
            "emotion": "curious_question",
            "narration": "யோசிச்சு பாருங்க... பல வருஷமா யாரும் எதிர்பார்க்காத ஒரு விஷயம் இப்போ கண் முன்னாடி நடக்குது. இதுக்குப் பின்னாடி இருக்கிற காரணம் என்ன தெரியுமா?",
            "on_screen_headline": "இது எப்படி நடந்துச்சு?",
            "stock_query": q2,
            "visual_prompt": f"Close-up cinematic documentary footage illustrating {q2}, moving lens, realistic lighting",
        },
        {
            "scene_number": 3,
            "type": "broll_video",
            "emotion": "dramatic_twist",
            "narration": f"ஆனா இங்கதான் செம ட்விஸ்ட்! {story.source} வெளியிட்ட புதிய data-வைப் பார்த்தா, இது நம்ம எதிர்காலத்தையே மொத்தமா மாத்தப் போகுதுன்னு தெரியுது!",
            "on_screen_headline": "இங்கதான் செம ட்விஸ்ட்!",
            "stock_query": q3,
            "visual_prompt": f"Sweeping aerial documentary shot showing {q3}, dynamic camera motion, ultra detailed",
        },
        {
            "scene_number": 4,
            "type": "broll_video",
            "emotion": "punchy_outro",
            "narration": "இது உங்க எதிர்பார்ப்பை மாத்திடுச்சா? உங்க கருத்தை கீழே கமெண்ட்ல தட்டி விடுங்க... இதுபோல இன்னும் செம உண்மைகளுக்கு உடனே Subscribe பண்ணுங்க!",
            "on_screen_headline": "உங்க கருத்து என்ன?",
            "stock_query": q4,
            "visual_prompt": "Futuristic illuminated Earth from orbit rotating smoothly, cinematic documentary finale",
        },
    ]
    return _clean_storyboard(
        {
            "youtube_title": f"{story.title[:68]} | நிஜமாவே ஷாக் ஆயிடுவீங்க!",
            "youtube_description": f"{story.title}\n\n{story.summary[:400]}\n\nSource: {story.source} ({story.url})",
            "tags": ["QuantumFacts", "TamilFacts", "AmazingWorldTamil", "ScienceTamil", "TamilExplained"],
            "thumbnail_headline": "SHOCKING DISCOVERY!",
            "short_title": f"{story.title[:68]} #Shorts",
            "scenes": scenes,
            "short_scenes": scenes,
        },
        story,
        pres_style,
    )


async def generate_storyboard(story: NewsStory, config: dict[str, Any]) -> dict[str, Any]:
    prompt = _build_storyboard_prompt(story, config)
    primary = config.get("llm_primary", "gemini")
    gemini_model = config.get("gemini_model", "gemini-3.1-flash-lite")
    groq_model = config.get("groq_model", "qwen/qwen3.8-27b")
    pres_style = config.get("presentation_style", "cinematic_explainer")

    providers = (
        [("gemini", lambda: _call_gemini(prompt, gemini_model)), ("groq", lambda: _call_groq(prompt, groq_model))]
        if primary == "gemini"
        else [("groq", lambda: _call_groq(prompt, groq_model)), ("gemini", lambda: _call_gemini(prompt, gemini_model))]
    )

    last_err: Exception | None = None
    for name, fn in providers:
        try:
            logger.info("Generating spoken-Tamil storyboard with free LLM provider: %s", name)
            raw = await fn()
            parsed = _extract_json_block(raw)
            if parsed.get("scenes"):
                return _clean_storyboard(parsed, story, pres_style)
        except Exception as exc:
            last_err = exc
            logger.warning("LLM provider '%s' failed: %s", name, exc)

    logger.warning("All LLM providers unavailable (%s); using energetic spoken-Tamil fallback.", last_err)
    return _fallback_storyboard(story, config)
