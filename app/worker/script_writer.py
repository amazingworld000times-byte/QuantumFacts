from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

import httpx

from app.worker.news_finder import NewsStory

logger = logging.getLogger("tamil_studio.script")


def _extract_json_block(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def _build_storyboard_prompt(story: NewsStory, config: dict[str, Any]) -> str:
    mode = config.get("video_mode", "both")
    lang = config.get("language", "ta")
    target_min = int(config.get("target_long_minutes", 9))
    anchor_ratio = int(config.get("anchor_ratio_percent", 20))
    ai_broll_count = int(config.get("ai_broll_clip_count", 3))
    anchor = config.get("anchor", {})
    anchor_name = anchor.get("name", "Priya")
    greeting = anchor.get("greeting_tamil", "")
    niche = config.get("topic_niche", "Amazing worldwide science, technology, and true world news")

    if mode == "short":
        num_scenes = 5
        words_per_scene = "25-35"
        duration_hint = "50-58 seconds total (YouTube Short)"
    else:
        num_scenes = max(8, min(18, int(target_min * 1.5)))
        words_per_scene = "75-110"
        duration_hint = f"around {target_min} minutes total (YouTube Long-Form 8+ min for high retention)"

    anchor_scene_count = max(2, round(num_scenes * (anchor_ratio / 100.0)))
    lang_label = "natural, conversational, engaging Tamil (using Tamil script with natural modern Tamil phrasing, avoiding robotic literal translation)" if lang == "ta" else "engaging, vivid English"

    return f"""You are a top YouTube documentary & amazing-world-news producer creating a high-retention video for the channel "{config.get('channel_display_name', 'Tamil World Pulse AI')}".

SOURCE NEWS STORY:
- Headline: {story.title}
- Source: {story.source}
- Context: {story.summary}
- Niche focus: {niche}

PRODUCTION REQUIREMENTS:
- Narration language: {lang_label}
- Target length: {duration_hint}
- Total scenes: {num_scenes} scenes, with {words_per_scene} spoken words per scene.
- Anchor presenter: {anchor_name} (Greeting inspiration: "{greeting}")
- Scene types to mix naturally:
  1. "anchor": Exactly ~{anchor_scene_count} scenes (MUST include scene 1 hook, 1-2 mid-video transitions, and final outro). Keep anchor scenes punchy!
  2. "broll_video": Up to {ai_broll_count} cinematic hero cutaway scenes (visualized with AI short clips / HD stock video).
  3. "graphic": Editorial illustration / photo scenes with smooth camera zoom and lower-third headline.
  4. "stat_card": Crisp news infographic scenes with 3 short key bullet points on screen.
- Every visual_prompt MUST be in clear English, photorealistic editorial documentary style, safe for work, with NO text baked into the image.
- Every stock_query MUST be 2-4 simple English keywords for stock footage/Wikimedia lookup.
- Never fabricate false statistics; clearly frame theories or projections as expert estimates.
- Also provide 3-4 short punchy highlight lines for a 45-55s vertical YouTube Short ("short_scenes").

Return ONLY valid JSON matching this exact schema:
{{
  "youtube_title": "Catchy high-CTR title (Tamil + key English keyword, max 95 chars)",
  "youtube_description": "Engaging 2-paragraph summary in Tamil + source attribution",
  "tags": ["tag1", "tag2", "tag3", "tag4", "tag5", "tag6", "tag7", "tag8"],
  "thumbnail_headline": "3-5 punchy words for thumbnail banner",
  "short_title": "Punchy Shorts title with #Shorts (max 90 chars)",
  "scenes": [
    {{
      "scene_number": 1,
      "type": "anchor",
      "narration": "Spoken narration script...",
      "on_screen_headline": "Short crisp lower-third title",
      "visual_prompt": "Photorealistic editorial visual prompt in English",
      "stock_query": "short english keywords",
      "key_points": ["Point 1", "Point 2", "Point 3"]
    }}
  ],
  "short_scenes": [
    {{
      "scene_number": 1,
      "type": "anchor",
      "narration": "12-15 second punchy viral hook...",
      "on_screen_headline": "Hook banner",
      "visual_prompt": "Visual prompt in English",
      "stock_query": "keywords",
      "key_points": []
    }}
  ]
}}"""


async def _call_gemini(prompt: str, model: str) -> str:
    import asyncio

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set")
    # Try requested model + resilient fallback model on transient 503/429
    models_to_try = [model] + ([m for m in ("gemini-flash-latest", "gemini-3.1-flash-lite") if m != model])
    last_err: Exception | None = None
    async with httpx.AsyncClient(timeout=95.0) as client:
        for mdl in models_to_try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={api_key}"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.75,
                    "responseMimeType": "application/json",
                },
            }
            for attempt in range(2):
                resp = await client.post(url, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    return data["candidates"][0]["content"]["parts"][0]["text"]
                last_err = RuntimeError(f"Gemini API ({mdl}) error {resp.status_code}: {resp.text[:250]}")
                if resp.status_code in (429, 500, 503):
                    await asyncio.sleep(2.5 * (attempt + 1))
                    continue
                break
    raise RuntimeError(str(last_err or "Gemini API failed"))


async def _call_groq(prompt: str, model: str) -> str:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GROQ_API_KEY not set")
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": model,
        "temperature": 0.75,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "You return only valid JSON matching the requested schema."},
            {"role": "user", "content": prompt},
        ],
    }
    async with httpx.AsyncClient(timeout=90.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        if resp.status_code != 200:
            raise RuntimeError(f"Groq API error {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        return data["choices"][0]["message"]["content"]


def _fallback_storyboard(story: NewsStory, config: dict[str, Any]) -> dict[str, Any]:
    """Deterministic Tamil/English fallback storyboard when no LLM key is configured (e.g., offline dry-run)."""
    anchor = config.get("anchor", {})
    greeting = anchor.get(
        "greeting_tamil",
        "வணக்கம் நண்பர்களே! உலகத்தை ஆச்சரியப்படுத்தும் இன்றைய முக்கிய செய்தியை பார்க்கலாம்.",
    )
    lang = config.get("language", "ta")
    if lang == "ta":
        scenes = [
            {
                "scene_number": 1,
                "type": "anchor",
                "narration": f"{greeting} இன்று நாம் பார்க்கப் போகும் தலைப்பு: {story.title}. இந்த நிகழ்வு உலகம் முழுவதும் பெரும் கவனத்தை ஈர்த்துள்ளது.",
                "on_screen_headline": story.title[:65],
                "visual_prompt": f"Dramatic global news studio editorial background representing {story.title}, cinematic lighting, ultra detailed",
                "stock_query": "world news globe technology",
                "key_points": [],
            },
            {
                "scene_number": 2,
                "type": "graphic",
                "narration": f"முதலில் என்ன நடந்தது என்பதை சுருக்கமாகப் பார்ப்போம். {story.source} வெளியிட்டுள்ள தகவலின்படி, இந்த புதிய முன்னேற்றம் எதிர்காலத்தை மாற்றும் வல்லமை கொண்டதாகப் பார்க்கப்படுகிறது.",
                "on_screen_headline": "என்ன நடந்தது? — முக்கிய விவரம்",
                "visual_prompt": f"Photorealistic documentary wide shot illustrating {story.title}, cinematic 4k editorial photography",
                "stock_query": "science discovery laboratory future",
                "key_points": [],
            },
            {
                "scene_number": 3,
                "type": "stat_card",
                "narration": "இதில் கவனிக்க வேண்டிய மூன்று முக்கிய அம்சங்கள் உள்ளன. ஒன்று, இதன் உலகளாவிய தாக்கம். இரண்டு, அறிவியல் மற்றும் தொழில்நுட்ப வளர்ச்சி. மூன்று, சாதாரண மக்களுக்கு இதனால் கிடைக்கும் பயன்கள்.",
                "on_screen_headline": "3 முக்கிய அம்சங்கள்",
                "visual_prompt": f"High-tech global map visualization and futuristic data infographic representing {story.title}",
                "stock_query": "earth from space glowing network",
                "key_points": [
                    f"Source: {story.source}",
                    "Global scientific & technological impact",
                    "What comes next in the coming years",
                ],
            },
            {
                "scene_number": 4,
                "type": "anchor",
                "narration": "இந்த செய்தி குறித்த உங்கள் கருத்து என்ன என்பதை கீழே கமெண்ட் செய்யுங்கள். இதுபோன்ற ஆச்சரியமான உலகச் செய்திகளை தமிழில் தொடர்ந்து பார்க்க நமது சேனலை சப்ஸ்கிரைப் செய்யுங்கள். நன்றி!",
                "on_screen_headline": "உங்கள் கருத்தை கமெண்ட் செய்யுங்கள்!",
                "visual_prompt": "Warm cinematic news studio backdrop with soft teal and amber bokeh lights",
                "stock_query": "studio lights globe",
                "key_points": [],
            },
        ]
    else:
        scenes = [
            {
                "scene_number": 1,
                "type": "anchor",
                "narration": f"Welcome back! Today we're diving into an astonishing global headline: {story.title}.",
                "on_screen_headline": story.title[:65],
                "visual_prompt": f"Cinematic editorial photography representing {story.title}",
                "stock_query": "world science discovery",
                "key_points": [],
            },
            {
                "scene_number": 2,
                "type": "stat_card",
                "narration": f"According to {story.source}, experts say this development could change how we think about our future.",
                "on_screen_headline": "Key Highlights",
                "visual_prompt": f"Documentary visualization of {story.title}",
                "stock_query": "technology innovation future",
                "key_points": [f"Reported by {story.source}", "Worldwide impact", "Looking ahead"],
            },
            {
                "scene_number": 3,
                "type": "anchor",
                "narration": "What do you think about this story? Share your thoughts below and subscribe for more amazing world updates!",
                "on_screen_headline": "Subscribe for Daily World Stories",
                "visual_prompt": "Modern studio lights editorial background",
                "stock_query": "earth globe night",
                "key_points": [],
            },
        ]

    return {
        "youtube_title": f"{story.title[:70]} | Tamil Explained",
        "youtube_description": f"{story.title}\n\n{story.summary[:400]}\n\nSource: {story.source} ({story.url})",
        "tags": ["TamilNews", "WorldNewsTamil", "AmazingFacts", "ScienceTamil", "AIAnchor"],
        "thumbnail_headline": "AMAZING WORLD NEWS!",
        "short_title": f"{story.title[:68]} #Shorts",
        "scenes": scenes,
        "short_scenes": scenes[:3],
    }


async def generate_storyboard(story: NewsStory, config: dict[str, Any]) -> dict[str, Any]:
    prompt = _build_storyboard_prompt(story, config)
    primary = config.get("llm_primary", "gemini")
    gemini_model = config.get("gemini_model", "gemini-flash-latest")
    groq_model = config.get("groq_model", "openai/gpt-oss-120b")

    providers = (
        [("gemini", lambda: _call_gemini(prompt, gemini_model)), ("groq", lambda: _call_groq(prompt, groq_model))]
        if primary == "gemini"
        else [("groq", lambda: _call_groq(prompt, groq_model)), ("gemini", lambda: _call_gemini(prompt, gemini_model))]
    )

    last_err: Exception | None = None
    for name, fn in providers:
        try:
            logger.info("Generating storyboard with free LLM provider: %s", name)
            raw = await fn()
            parsed = _extract_json_block(raw)
            if parsed.get("scenes"):
                parsed.setdefault("short_scenes", parsed["scenes"][:3])
                parsed.setdefault("youtube_title", f"{story.title[:75]} | Tamil")
                parsed.setdefault("youtube_description", story.summary or story.title)
                parsed.setdefault("tags", ["TamilNews", "WorldNews", "AmazingFacts"])
                parsed.setdefault("thumbnail_headline", story.title[:32])
                parsed.setdefault("short_title", f"{parsed['youtube_title'][:78]} #Shorts")
                return parsed
        except Exception as exc:
            last_err = exc
            logger.warning("LLM provider '%s' failed: %s", name, exc)

    logger.warning("All LLM providers unavailable (%s); using deterministic fallback storyboard.", last_err)
    return _fallback_storyboard(story, config)
