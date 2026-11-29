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
    "வணக்கம்",
    "ஹலோ நண்பர்களே",
    "ஹலோ எவ்ரிஒன்",
    "hi friends",
    "hello friends",
    "welcome to our channel",
    "welcome back",
    "vanakkam nanbargale",
]


def _extract_json_block(text: str) -> dict[str, Any]:
    cleaned = text.strip()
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
    content_mode = config.get("content_mode", "pov_life_finance")
    lang = config.get("language", "ta")
    target_min = int(config.get("target_long_minutes", 10))

    if mode == "short":
        num_scenes = 6
        words_per_scene = "16-24"
        duration_hint = "50-56 seconds total — tight emotional POV cuts every 7-9 seconds!"
    else:
        num_scenes = max(12, min(16, int(target_min * 1.4)))
        words_per_scene = "60-85"
        duration_hint = f"around {target_min} minutes total with deep emotional storytelling & concrete math!"

    if content_mode == "pov_life_finance":
        story_role = (
            "You are a viral Tamil YouTube POV storyteller (EXACTLY in the hit style of 'POV Panam' & 'Margin Machi'). "
            "You turn relatable South Indian middle-class life, salary, career, abroad-vs-hometown, business economics, "
            "and money choices into an emotional, realistic FIRST-PERSON POV 2D comic story with real rupee math and "
            "practical life rules at the end."
        )
        title_example = "₹24,000 சம்பளம் vs Dubai ₹1.5 லட்சம்... 10 வருஷம் கழிச்சு யாரு ஜெயிச்சா? | POV"
    else:
        story_role = (
            "You are a viral Tamil YouTube 2D graphic-novel storyteller turning extraordinary real-world science, "
            "technology, and world discoveries into a gripping, visual 2D comic story with shocking facts and numbers."
        )
        title_example = "உலகையே ஷாக் ஆக்கிய கண்டுபிடிப்பு... நிஜமாவே இது சாத்தியமா? | Tamil"

    lang_guide = (
        """SPOKEN COLLOQUIAL TAMIL (பேச்சுத் தமிழ் — EXACTLY like 'POV Panam' viral Tamil storytelling!):
- STRICTLY FORBIDDEN: NEVER start with "வணக்கம் நண்பர்களே", "வணக்கம்", "ஹலோ", "Hi friends", or "Welcome to our channel".
- Start at 0.0 seconds with a gripping FIRST-PERSON COLD-OPEN HOOK (a concrete year, rupee salary, or emotional turning point!).
- Write how a calm, deep-voiced, relatable Tamil elder brother actually speaks from the heart — NOT textbook Tamil news!
  * USE authentic spoken Tamil: "நான்", "என் ஃப்ரெண்ட்", "யோசிச்சு பாருங்க...", "ஆனா அஞ்சு வருஷம் கழிச்சு தான் உண்மை புரிஞ்சது...", "மாச கடைசியில கையில மிஞ்சினது வெறும்...", "இங்கதான் நிறைய பேர் தப்பு பண்றோம்...".
  * Blend natural everyday English money/life words smoothly: "salary", "EMI", "rent", "SIP", "savings", "reality", "compound", "emergency fund", "peace of mind".
  * Use ellipses (...) for emotional deep-bass vocal pauses so the voiceover sounds deeply human and cinematic.
- ALSO PROVIDE "caption_tanglish" FOR EVERY SCENE:
  * An exact, easy-to-read Romanized Tanglish transcription of that scene's Tamil narration (e.g. "2016-la Tirunelveli-la oru private company-la ₹24,000 salary... aana en friend Dubai-ku ₹1.5 Lakh-ku ponan!").
  * Keep rupee numbers as ₹24,000 / ₹1.5 Lakh / ₹1.5 Crore so the karaoke renderer highlights numbers in bright yellow!"""
        if lang == "ta"
        else """EMOTIONAL FIRST-PERSON YOUTUBE POV STORYTELLING ENGLISH:
- ZERO "Hi friends" or "Welcome back". Start at 0.0s with an unforgettable turning point!
- Short, human, deeply relatable sentences with natural pauses (...) and concrete numbers.
- Set "caption_tanglish" to the clean English caption text matching "narration"."""
    )

    return f"""{story_role}

STORY BRIEF:
- Topic / Title: {story.title}
- Context / Summary: {story.summary}
- Source: {story.source}

VOICE & SCRIPT RULES:
{lang_guide}

2D COMIC STORYBOARD & VISUAL CONSISTENCY RULES:
1. Define a clear "character_bible" (1-2 recurring South Indian comic characters with exact hair, age, skin tone, and clothing so every scene features the SAME recognizable protagonist!).
2. Target length: {duration_hint}
3. Total scenes in "scenes": {num_scenes} scenes ({words_per_scene} words per scene).
4. Also provide 6 fast-cut high-retention scenes (16-22 words each, total ~52 seconds) in "short_scenes" for the vertical YouTube Short!
5. ZERO anchor desk scenes — 100% faceless 2D South Indian comic illustrations! Every scene MUST have "type": "comic_scene".
6. For EVERY scene, provide:
   - "emotion": one of ["pov_emotional", "shocked_hook", "curious_question", "dramatic_twist", "excited_reveal", "wisdom_rule", "punchy_outro"]
   - "narration": Spoken Tamil narration (NO banned greetings!)
   - "caption_tanglish": Exact readable Tanglish matching "narration" (with ₹ figures preserved!)
   - "comic_scene_prompt": Concrete visual description of a 2D comic panel in English featuring the character(s) from character_bible (location, emotion, action, lighting, props — NEVER ask for text/words/letters inside the artwork!).
   - "metric_label": Short uppercase English stat label for top-right glass notification card (e.g. "10 YEARS EARNED", "MONTHLY EMI", "NET WORTH YEAR 10") — use on key math scenes, otherwise ""!
   - "metric_value": Bold rupee/number figure for the notification card (e.g. "₹1.5 Crore+", "₹24,000 / mo", "₹65 Lakh Interest") — or "" when metric_label is ""!
   - "rule_tag": Short uppercase rule tag for top-left golden-bar callout card (e.g. "RULE 1", "THE TRAP", "REALITY CHECK", "KEY LESSON") — use on lesson/twist scenes, otherwise ""!
   - "rule_text": Concise 4-9 word takeaway line for the rule card (e.g. "Build 6-month emergency fund before any EMI") — or "" when rule_tag is ""!
   - "stock_query": 2-4 concrete English words for a real-world photographable place/subject (e.g. "dubai city skyline", "indian office desk laptop", "chennai street traffic", "family home kitchen coffee") — NEVER abstract words like "split screen", "chart", "comparison", or "calendar"!

Return ONLY valid raw JSON matching this exact schema:
{{
  "character_bible": "Karthik: 27-year-old South Indian Tamil man, warm brown skin, short black hair, light stubble, wearing a neat light-blue checkered shirt and dark trousers. Arjun: 27-year-old Tamil friend, clean-shaven, wearing a navy polo shirt and silver watch.",
  "youtube_title": "{title_example}",
  "youtube_description": "Engaging 2-paragraph spoken Tamil description with clear takeaway summary and chapter breakdown.",
  "tags": ["QuantumFacts", "TamilFinance", "POV", "MoneyLessonsTamil", "TamilStory", "SIPTamil"],
  "thumbnail_headline": "₹24K vs ₹1.5L — யாரு ஜெயிச்சா?",
  "thumbnail_left_badge": "₹24,000 HOMETOWN",
  "thumbnail_right_badge": "₹1.5L DUBAI",
  "short_title": "Viral Short title with #Shorts (max 88 chars)",
  "scenes": [
    {{
      "scene_number": 1,
      "type": "comic_scene",
      "emotion": "shocked_hook",
      "narration": "Cold-open spoken Tamil POV narration...",
      "caption_tanglish": "Exact Tanglish caption with ₹ figures...",
      "comic_scene_prompt": "Warm sunlit South Indian street corner, Karthik holding a paper job offer letter looking thoughtfully at a distant airport airplane...",
      "metric_label": "STARTING SALARY",
      "metric_value": "₹24,000 / mo",
      "rule_tag": "",
      "rule_text": "",
      "stock_query": "south india street morning office"
    }}
  ],
  "short_scenes": [
    {{
      "scene_number": 1,
      "type": "comic_scene",
      "emotion": "shocked_hook",
      "narration": "Fast 8-second POV hook...",
      "caption_tanglish": "Fast Tanglish hook...",
      "comic_scene_prompt": "Expressive 2D comic close-up of Karthik...",
      "metric_label": "10 YEAR GAP",
      "metric_value": "₹1.2 Crore",
      "rule_tag": "",
      "rule_text": "",
      "stock_query": "indian office desk calculator"
    }}
  ]
}}"""


async def _call_gemini(prompt: str, model: str) -> str:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set")
    ordered = [model, "gemini-3.1-flash-lite", "gemini-3-flash-preview"]
    models_to_try = list(dict.fromkeys(m for m in ordered if m))
    last_err: Exception | None = None
    async with httpx.AsyncClient(timeout=45.0) as client:
        for mdl in models_to_try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={api_key}"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.82,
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
    async with httpx.AsyncClient(timeout=50.0) as client:
        for mdl in models_to_try:
            payload = {
                "model": mdl,
                "temperature": 0.78,
                "messages": [
                    {
                        "role": "system",
                        "content": "Return ONLY a valid raw JSON object matching the requested schema. No extra text or markdown.",
                    },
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


def _clean_storyboard(parsed: dict[str, Any], story: NewsStory) -> dict[str, Any]:
    char_bible = str(
        parsed.get("character_bible")
        or "Karthik: 27-year-old South Indian Tamil man, warm brown skin, short black hair, neat light-blue checkered shirt and dark trousers."
    ).strip()
    parsed["character_bible"] = char_bible

    default_emotions = [
        "shocked_hook",
        "pov_emotional",
        "curious_question",
        "dramatic_twist",
        "excited_reveal",
        "wisdom_rule",
        "punchy_outro",
    ]
    for list_key in ("scenes", "short_scenes"):
        items = parsed.get(list_key) or []
        for idx, sc in enumerate(items):
            sc["type"] = "comic_scene"  # 100% faceless 2D comic — NEVER show an anchor!
            sc["narration"] = _strip_banned_intros(str(sc.get("narration", "")))
            if not sc.get("caption_tanglish"):
                sc["caption_tanglish"] = sc["narration"]
            else:
                sc["caption_tanglish"] = _strip_banned_intros(str(sc["caption_tanglish"]))
            sc.setdefault("emotion", default_emotions[idx % len(default_emotions)])
            sc.setdefault("stock_query", story.title[:40])
            raw_prompt = str(sc.get("comic_scene_prompt") or sc.get("visual_prompt") or story.title).strip()
            sc["comic_scene_prompt"] = raw_prompt
            sc["visual_prompt"] = raw_prompt
            sc["metric_label"] = str(sc.get("metric_label") or "").strip()[:36]
            sc["metric_value"] = str(sc.get("metric_value") or "").strip()[:28]
            sc["rule_tag"] = str(sc.get("rule_tag") or "").strip()[:28]
            sc["rule_text"] = str(sc.get("rule_text") or "").strip()[:90]
            sc.setdefault("on_screen_headline", sc["rule_text"] or sc["metric_value"] or story.title[:42])

    parsed.setdefault("short_scenes", (parsed.get("scenes") or [])[:6])
    parsed.setdefault("youtube_title", f"{story.title[:78]} | POV")
    parsed.setdefault("youtube_description", story.summary or story.title)
    parsed.setdefault("tags", ["QuantumFacts", "TamilFinance", "POV", "TamilStory", "MoneyLessonsTamil"])
    parsed.setdefault("thumbnail_headline", story.title[:36])
    parsed.setdefault("thumbnail_left_badge", "OPTION A")
    parsed.setdefault("thumbnail_right_badge", "OPTION B")
    parsed.setdefault("short_title", f"{parsed['youtube_title'][:76]} #Shorts")
    return parsed


def _fallback_storyboard(story: NewsStory, config: dict[str, Any]) -> dict[str, Any]:
    """Rich POV Panam style spoken-Tamil 2D comic fallback (ZERO banned intros, full metric/rule cards!)."""
    char_bible = (
        "Karthik: 27-year-old South Indian Tamil man, warm brown skin, short black hair, light stubble, "
        "wearing a neat sky-blue checkered button shirt and dark pants; Arjun: 27-year-old Tamil friend, "
        "clean-shaven, wearing a navy polo shirt and watch."
    )
    scenes = [
        {
            "scene_number": 1,
            "type": "comic_scene",
            "emotion": "shocked_hook",
            "narration": (
                "2016-ல என் கையில ₹24,000 சம்பள ஆஃபர் லெட்டர்... ஆனா அதே நாள், "
                "என் க்ளோஸ் ஃப்ரெண்டுக்கு துபாய்ல ₹1.5 லட்சம் சம்பள ஆஃபர் கிடைச்சது!"
            ),
            "caption_tanglish": (
                "2016-la en kaiyila ₹24,000 salary offer letter... aana adhe naal, "
                "en close friend-ku Dubai-la ₹1.5 Lakh salary offer kidachadhu!"
            ),
            "comic_scene_prompt": (
                f"Warm sunlit South Indian Tamil Nadu town street, {char_bible} Karthik holding a white job offer "
                "paper with a thoughtful expression while Arjun holds a passport smiling excitedly beside a scooter, "
                "soft warm afternoon glow"
            ),
            "metric_label": "STARTING SALARY GAP",
            "metric_value": "₹24K vs ₹1.5L",
            "rule_tag": "",
            "rule_text": "",
            "stock_query": "indian young men street conversation",
        },
        {
            "scene_number": 2,
            "type": "comic_scene",
            "emotion": "pov_emotional",
            "narration": (
                "அன்னைக்கு எல்லாரும் என்னைய பார்த்து சிரிச்சாங்க... ஊருலயே ₹24,000 வாங்கிட்டு என்ன பண்ணப் போறேன்னு "
                "கேட்டாங்க. ஆனா அமைதியா மாசம் ₹8,000 SIP-ல போட ஆரம்பிச்சேன்."
            ),
            "caption_tanglish": (
                "Annaiku ellarum ennaiya paarthu sirichanga... oorulaye ₹24,000 vaangitu enna panna porenu "
                "kettanga. Aana amaidhiya maasam ₹8,000 SIP-la poda aarambichen."
            ),
            "comic_scene_prompt": (
                f"Cozy sunlit South Indian middle-class home veranda, {char_bible} Karthik sitting peacefully with "
                "parents drinking filter coffee and writing monthly savings budget in a small notebook"
            ),
            "metric_label": "MONTHLY DISCIPLINED SIP",
            "metric_value": "₹8,000 / mo",
            "rule_tag": "RULE 1",
            "rule_text": "Save first on salary day, spend what remains",
            "stock_query": "indian family home coffee notebook",
        },
        {
            "scene_number": 3,
            "type": "comic_scene",
            "emotion": "dramatic_twist",
            "narration": (
                "ஆனா துபாய்ல இருந்த என் ஃப்ரெண்ட் கதை வேற... பெரிய சம்பளம் வந்தாலும் வாடகை, கார் EMI, "
                "உறவினர்கள் எதிர்பார்ப்புன்னு மாச கடைசியில சேமிப்பு ரொம்ப கம்மியாயிடுச்சு!"
            ),
            "caption_tanglish": (
                "Aana Dubai-la irundha en friend kadhai vera... periya salary vandhaalum rent, car EMI, "
                "relatives expectation-nu maasa kadaisiyila savings romba kammiyaayiduchu!"
            ),
            "comic_scene_prompt": (
                f"Dusk city skyline view from a small high-rise apartment window, {char_bible} Arjun sitting alone "
                "on a bed looking stressed at utility bills and phone calculator, warm sunset light outside"
            ),
            "metric_label": "10 YEARS EARNED",
            "metric_value": "₹1.5 Crore+",
            "rule_tag": "THE HIDDEN TRAP",
            "rule_text": "High income means nothing if lifestyle eats 85%",
            "stock_query": "dubai apartment skyline night stress",
        },
        {
            "scene_number": 4,
            "type": "comic_scene",
            "emotion": "wisdom_rule",
            "narration": (
                "பத்து வருஷம் கழிச்சு பார்த்தா தான் உண்மை புரிஞ்சது... எவ்வளவு சம்பாதிக்கிறோம்ங்கிறது முக்கியமில்ல, "
                "எவ்வளவு நிம்மதியா சேமிச்சு வளர்க்கிறோம்ங்கிறது தான் வாழ்க்கையில ஜெயிக்க வைக்கும்!"
            ),
            "caption_tanglish": (
                "10 varusham kazhichu paartha thaan unmai purinjadhu... evlo sambaadhikkirom-ngiradhu mukkiyam illa, "
                "evlo nimmadhiya save panni grow panrom-ngiradhu thaan vaazhkkaiyila jeyikka vaikkum!"
            ),
            "comic_scene_prompt": (
                f"Golden sunset at a quiet South Indian lakeside park bench, {char_bible} both Karthik and Arjun "
                "talking warmly as mature 37-year-old friends sharing tea, peaceful hopeful golden lighting"
            ),
            "metric_label": "10 YEAR WEALTH LESSON",
            "metric_value": "Savings > Salary",
            "rule_tag": "GOLDEN RULE",
            "rule_text": "Emergency fund + consistent SIP beats raw salary",
            "stock_query": "sunset park two friends talking",
        },
    ]
    return _clean_storyboard(
        {
            "character_bible": char_bible,
            "youtube_title": f"{story.title[:78]} | POV",
            "youtube_description": f"{story.title}\n\n{story.summary[:400]}",
            "tags": ["QuantumFacts", "TamilFinance", "POV", "TamilStory", "MoneyLessonsTamil", "SIPTamil"],
            "thumbnail_headline": "₹24K vs ₹1.5L — யாரு ஜெயிச்சா?",
            "thumbnail_left_badge": "₹24,000 HOMETOWN",
            "thumbnail_right_badge": "₹1.5L DUBAI",
            "short_title": f"{story.title[:70]} #Shorts",
            "scenes": scenes,
            "short_scenes": scenes,
        },
        story,
    )


async def generate_storyboard(story: NewsStory, config: dict[str, Any]) -> dict[str, Any]:
    prompt = _build_storyboard_prompt(story, config)
    primary = config.get("llm_primary", "gemini")
    gemini_model = config.get("gemini_model", "gemini-3.1-flash-lite")
    groq_model = config.get("groq_model", "qwen/qwen3.8-27b")

    providers = (
        [("gemini", lambda: _call_gemini(prompt, gemini_model)), ("groq", lambda: _call_groq(prompt, groq_model))]
        if primary == "gemini"
        else [("groq", lambda: _call_groq(prompt, groq_model)), ("gemini", lambda: _call_gemini(prompt, gemini_model))]
    )

    last_err: Exception | None = None
    for name, fn in providers:
        try:
            logger.info("Generating POV Panam 2D comic storyboard with free LLM: %s", name)
            raw = await fn()
            parsed = _extract_json_block(raw)
            if parsed.get("scenes"):
                return _clean_storyboard(parsed, story)
        except Exception as exc:
            last_err = exc
            logger.warning("LLM provider '%s' failed: %s", name, exc)

    logger.warning("All LLM providers unavailable (%s); using POV Panam spoken-Tamil fallback.", last_err)
    return _fallback_storyboard(story, config)
