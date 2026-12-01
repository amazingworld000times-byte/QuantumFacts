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


def _lang_instructions(lang: str) -> str:
    if lang == "ta":
        return """SPOKEN COLLOQUIAL TAMIL (பேச்சுத் தமிழ் — warm, relatable South Indian storytelling):
- STRICTLY FORBIDDEN: NEVER start with "வணக்கம் நண்பர்களே", "வணக்கம்", "ஹலோ", "Hi friends", or "Welcome to our channel".
- Speak like a warm, natural, relatable South Indian friend sharing a real-life story from the heart.
- Use natural spoken Tamil ("நான்", "என் ஃப்ரெண்ட்", "யோசிச்சு பாருங்க...", "உண்மையில என்ன நடந்துச்சுன்னா...", "இங்கதான் நிறைய பேர் ஏமாந்து போறோம்...") mixed naturally with everyday English words ("salary", "EMI", "rent", "SIP", "savings", "lifestyle", "reality", "peace of mind").
- Use ellipses (...) for natural conversational pauses.
- ALWAYS provide "caption_tanglish": clean readable Romanized Tanglish matching "narration" verbatim, preserving ₹ figures (e.g. ₹80,000, ₹1.5 Crore).
- CRITICAL FONT RULE: ALL visual card/chart/rule/question/thumbnail fields ("title", "subtitle", "question_text", "rule_detail", "winner_note", "metric_label", "metric_value", "rule_tag", "rule_text", "items[].label") MUST be written strictly in Latin/English/Tanglish + ₹ ONLY (zero Tamil script inside graphic cards — keep Tamil script ONLY in "narration"!)."""
    return """EMOTIONAL FIRST-PERSON YOUTUBE POV STORYTELLING ENGLISH:
- ZERO "Hi friends" or "Welcome back". Natural conversational storytelling with concrete numbers and ellipses (...).
- Set "caption_tanglish" to the clean English caption text matching "narration"."""


SCENE_SCHEMA_HELP = """Each scene object in "scenes" MUST contain ALL of these fields:
{
  "scene_number": 1,
  "emotion": "shocked_hook | pov_emotional | curious_question | dramatic_twist | excited_reveal | wisdom_rule | punchy_outro",
  "narration": "70-95 words of rich, unhurried spoken Tamil storytelling (complete sentences, never abrupt!)",
  "caption_tanglish": "Exact readable Tanglish matching narration with ₹ figures preserved",
  "visual_prompt_1": "Opening PHOTOREALISTIC 4K live-action cinematic film shot featuring character(s) from character_bible — describe exact real Indian/global setting, natural lighting, facial expression, action. STRICTLY NO cartoon/comic style, NO text/letters on papers or screens!",
  "visual_prompt_2": "SECOND COMPLETELY DIFFERENT photorealistic camera angle/location mid-sentence cut (e.g. close-up reaction, bustling street, office desk, apartment window, family dinner) — ZERO text/words inside image!",
  "visual_prompt_3": "THIRD distinct photorealistic closing B-roll or emotional shot for the end of this statement — ZERO cartoon, ZERO text inside image!",
  "motion_beat": {
    "kind": "question | comparison_chart | expense_meter | rule_reveal",
    "title": "Short punchy English/Tanglish heading (Latin+₹ ONLY, max 42 chars)",
    "subtitle": "Short context label (Latin ONLY, e.g. BURNING QUESTION, REALITY MATH, RULE 01)",
    "question_text": "Filled if kind==question (punchy English/Tanglish question, max 72 chars)",
    "left_label": "Filled if kind==comparison_chart (e.g. Chennai ₹80K)",
    "left_value": 12000,
    "left_display": "₹12,000 / mo",
    "right_label": "Filled if kind==comparison_chart (e.g. Coimbatore ₹45K)",
    "right_value": 21000,
    "right_display": "₹21,000 / mo",
    "higher_is_better": true,
    "winner_note": "Short verdict pill (Latin+₹ ONLY, e.g. Coimbatore saves 75% MORE every month!)",
    "items": [
      {"label": "Rent & Bills", "value": 24000, "display": "₹24,000", "color": "#ef4444"},
      {"label": "Food & Commute", "value": 16000, "display": "₹16,000", "color": "#f59e0b"},
      {"label": "Lifestyle & EMI", "value": 28000, "display": "₹28,000", "color": "#38bdf8"},
      {"label": "Actual Savings", "value": 12000, "display": "₹12,000", "color": "#10b981"}
    ],
    "rule_tag": "Filled if kind==rule_reveal (Latin ONLY, e.g. RULE 01)",
    "rule_detail": "Filled if kind==rule_reveal (1 crisp practical English/Tanglish sentence, Latin+₹ ONLY!)"
  },
  "metric_label": "Optional top-right card uppercase English label (e.g. MONTHLY RENT) or empty string",
  "metric_value": "Optional bold value (e.g. ₹24,000 / mo) or empty string",
  "rule_tag": "Optional top-left golden card tag (e.g. REALITY CHECK) or empty string",
  "rule_text": "Optional short English/Tanglish takeaway line or empty string",
  "stock_query_1": "2-3 concrete English real-video nouns for Beat 1/2 B-roll (e.g. chennai city traffic)",
  "stock_query_2": "2-3 DIFFERENT concrete English real-video nouns for Beat 3 B-roll (e.g. modern office laptop)"
}"""


async def _call_gemini(prompt: str, model: str) -> str:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set")
    ordered = [model, "gemini-3.1-flash-lite", "gemini-3-flash-preview"]
    models_to_try = list(dict.fromkeys(m for m in ordered if m))
    last_err: Exception | None = None
    async with httpx.AsyncClient(timeout=55.0) as client:
        for mdl in models_to_try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={api_key}"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.80,
                    "maxOutputTokens": 8192,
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
                        await asyncio.sleep(2.0 * (attempt + 1))
                        continue
                    break
                except Exception as exc:
                    last_err = RuntimeError(f"Gemini ({mdl}) exception: {exc}")
                    await asyncio.sleep(1.5)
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
    async with httpx.AsyncClient(timeout=55.0) as client:
        for mdl in models_to_try:
            payload = {
                "model": mdl,
                "temperature": 0.78,
                "max_tokens": 6000,
                "messages": [
                    {"role": "system", "content": "Return ONLY a valid raw JSON object matching the exact schema. No commentary."},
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


async def _call_llm_json(prompt: str, config: dict[str, Any]) -> dict[str, Any]:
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
            raw = await fn()
            return _extract_json_block(raw)
        except Exception as exc:
            last_err = exc
            logger.warning("LLM provider '%s' failed for chapter: %s", name, exc)
    raise RuntimeError(f"All free LLMs failed: {last_err}")


def _normalize_scene(sc: dict[str, Any], idx: int, story: NewsStory) -> dict[str, Any]:
    default_emotions = [
        "shocked_hook", "pov_emotional", "curious_question", "investigative_deepdive",
        "dramatic_twist", "excited_reveal", "wisdom_rule", "punchy_outro",
    ]
    sc["scene_number"] = idx + 1
    sc["type"] = "comic_scene"
    sc["narration"] = _strip_banned_intros(str(sc.get("narration", "")))
    if not sc.get("caption_tanglish"):
        sc["caption_tanglish"] = sc["narration"]
    else:
        sc["caption_tanglish"] = _strip_banned_intros(str(sc["caption_tanglish"]))
    sc["emotion"] = str(sc.get("emotion") or default_emotions[idx % len(default_emotions)])
    sq1 = str(sc.get("stock_query_1") or sc.get("stock_query") or "indian city street").strip()
    sq2 = str(sc.get("stock_query_2") or "").strip()
    if not sq2 or sq2.lower() == sq1.lower():
        sq2 = "modern office coffee desk" if "city" in sq1.lower() or "street" in sq1.lower() else "sunset city skyline"
    sc["stock_query"] = sq1
    sc["stock_query_1"] = sq1
    sc["stock_query_2"] = sq2

    p1 = str(sc.get("visual_prompt_1") or sc.get("comic_prompt_1") or sc.get("comic_scene_prompt") or sc.get("visual_prompt") or story.title).strip()
    p2 = str(sc.get("visual_prompt_2") or sc.get("comic_prompt_2") or "").strip()
    if not p2 or p2.lower() == p1.lower():
        p2 = f"Cinematic photorealistic close-up human reaction shot in warm natural daylight in the same setting: {p1[:180]}"
    p3 = str(sc.get("visual_prompt_3") or "").strip()
    if not p3 or p3.lower() in (p1.lower(), p2.lower()):
        p3 = f"Wide atmospheric establishing live-action cinema shot showing everyday Indian city life and context for: {sq2}"

    sc["visual_prompt_1"] = p1
    sc["visual_prompt_2"] = p2
    sc["visual_prompt_3"] = p3
    sc["comic_prompt_1"] = p1
    sc["comic_prompt_2"] = p2
    sc["comic_scene_prompt"] = p1
    sc["visual_prompt"] = p1

    sc["metric_label"] = str(sc.get("metric_label") or "").strip()[:36]
    sc["metric_value"] = str(sc.get("metric_value") or "").strip()[:28]
    sc["rule_tag"] = str(sc.get("rule_tag") or "").strip()[:28]
    sc["rule_text"] = str(sc.get("rule_text") or "").strip()[:90]

    mb = sc.get("motion_beat")
    if not isinstance(mb, dict) or mb.get("kind") not in ("question", "comparison_chart", "expense_meter", "rule_reveal"):
        # Synthesize a meaningful animated beat so EVERY statement ALWAYS has 2-3 animations!
        if sc["rule_tag"] or sc["rule_text"]:
            mb = {
                "kind": "rule_reveal",
                "rule_tag": sc["rule_tag"] or f"KEY LESSON",
                "title": sc["rule_text"] or story.title[:42],
                "rule_detail": sc["metric_value"] or "Real financial wisdom beats surface salary.",
            }
        elif "?" in sc["narration"] or idx in (1, 2):
            mb = {
                "kind": "question",
                "subtitle": "BURNING QUESTION",
                "question_text": (sc["caption_tanglish"].split("?")[0].strip()[-68:] + "?") if "?" in sc["caption_tanglish"] else story.title[:68],
            }
        else:
            mb = {
                "kind": "rule_reveal",
                "rule_tag": sc["metric_label"] or "REALITY CHECK",
                "title": sc["metric_value"] or story.title[:42],
                "rule_detail": sc["rule_text"] or "Look beyond the surface numbers.",
            }
    sc["motion_beat"] = mb
    return sc


async def _generate_3_act_long_story(story: NewsStory, config: dict[str, Any]) -> dict[str, Any]:
    """
    Generates a COMPLETE, DEEP, NON-ABRUPT 3-Act Tamil POV Story (14-15 full scenes, ~7-9 mins!):
      - Act 1 (5 scenes): Cold-open hook, characters, setup & burning questions
      - Act 2 (5 scenes): Line-by-line rupee math, animated breakdowns, comparisons & painful turning point
      - Act 3 (5 scenes): 10-year final verdict, 5 golden rules & heartfelt complete conclusion
    """
    lang = config.get("language", "ta")
    content_mode = config.get("content_mode", "pov_life_finance")
    lang_guide = _lang_instructions(lang)
    niche_hint = (
        "viral Tamil middle-class realistic live-action POV life, salary, finance & real-world comparison story"
        if content_mode == "pov_life_finance"
        else "gripping Tamil realistic 4K documentary science & world story"
    )

    # --- ACT 1: Metadata + Character Bible + Hook, Setup & Burning Questions (5 scenes) ---
    act1_prompt = f"""You are writing ACT 1 (Opening Hook, Character Setup & Burning Questions) of a FULL 8-minute {niche_hint}.
TOPIC: {story.title}
BRIEF: {story.summary}

{lang_guide}

REQUIREMENTS FOR ACT 1 — WRITE EXACTLY 5 RICH SCENES (scenes 1 to 5, 70-95 words of narration EACH!):
- Scene 1: Shocking cold-open POV contrast hook (0.0s, NO greeting!) — set up the two paths/choices immediately.
- Scene 2: Introduce the 2 relatable South Indian characters, their hometown/family dream, and why this decision felt huge.
- Scene 3: Ask the BIG BURNING QUESTIONS every viewer is thinking (motion_beat.kind MUST be "question"!).
- Scene 4: Show why the tempting option (higher salary / shiny lifestyle / loan) looks amazing at first glance (include a "comparison_chart" or "expense_meter"!).
- Scene 5: Plant the first subtle crack/doubt leading smoothly into Act 2's deep math breakdown!

{SCENE_SCHEMA_HELP}

Return ONLY valid JSON:
{{
  "character_bible": "Detailed visual description of 2 recurring modern South Indian characters (exact age, short hair, modern casual outfits like checkered button shirt / polo tee / dark trousers — NO festival silk robes! Keep identical across all 15 scenes!)",
  "youtube_title": "High-CTR Tamil+English viral POV title (max 92 chars)",
  "youtube_description": "Engaging 2-paragraph Tamil story summary + chapter highlights",
  "tags": ["QuantumFacts", "TamilFinance", "POV", "TamilStory", "MoneyLessonsTamil", "PersonalFinanceTamil"],
  "thumbnail_headline": "Short punchy 4-6 word Tanglish/English + ₹ hook (Latin script + ₹ only, e.g. ₹80K vs ₹45K — YAARU WINNER?)",
  "thumbnail_left_badge": "Short left pill (e.g. ₹45,000 COIMBATORE)",
  "thumbnail_right_badge": "Short right pill (e.g. ₹80,000 CHENNAI)",
  "short_title": "Viral Short title with #Shorts (max 88 chars)",
  "scenes": [ ...EXACTLY 5 SCENES... ]
}}"""

    act1 = await _call_llm_json(act1_prompt, config)
    char_bible = str(act1.get("character_bible") or "").strip()
    act1_scenes = act1.get("scenes") or []
    act1_recap = " ".join(str(s.get("caption_tanglish") or s.get("narration") or "")[:140] for s in act1_scenes[-2:])

    # --- ACT 2: Deep Explanations, Monthly Rupee Breakdown & Painful Turning Point (5 scenes) ---
    act2_prompt = f"""Continue writing ACT 2 (Deep Explanations, Line-by-Line Rupee Math & Emotional Turning Point) of this exact same story!
TOPIC: {story.title}
CHARACTER BIBLE (keep exact outfits & appearances): {char_bible}
WHERE ACT 1 ENDED: {act1_recap}

{lang_guide}

REQUIREMENTS FOR ACT 2 — WRITE EXACTLY 5 RICH SCENES (scenes 6 to 10, 75-95 words of narration EACH!):
- Scene 6: Detailed monthly expense breakdown of Path A with exact realistic rupee figures (motion_beat.kind MUST be "expense_meter" with 4 real items!).
- Scene 7: Detailed monthly expense & savings breakdown of Path B + head-to-head monthly net savings comparison (motion_beat.kind MUST be "comparison_chart"!).
- Scene 8: Year 3 reality — hidden emotional stress, commute/loneliness/relatives' pressure, and silent lifestyle creep!
- Scene 9: Year 5 shocking turning point / crisis moment (unexpected expense, EMI burden, or compounding inflection — motion_beat.kind = "question" or "expense_meter").
- Scene 10: Deep honest explanation of WHY smart, hardworking people fall into this exact financial illusion!

{SCENE_SCHEMA_HELP}

Return ONLY valid JSON:
{{
  "scenes": [ ...EXACTLY 5 SCENES (scene_number 6..10)... ]
}}"""

    act2 = await _call_llm_json(act2_prompt, config)
    act2_scenes = act2.get("scenes") or []
    act2_recap = " ".join(str(s.get("caption_tanglish") or s.get("narration") or "")[:140] for s in act2_scenes[-2:])

    # --- ACT 3: 10-Year Verdict, Practical Rules & Complete Heartfelt Conclusion (5 scenes) ---
    act3_prompt = f"""Finish writing ACT 3 (10-Year Verdict, Actionable Rules & Complete Emotional Conclusion) of this exact same story!
TOPIC: {story.title}
CHARACTER BIBLE (keep exact outfits & appearances): {char_bible}
WHERE ACT 2 ENDED: {act2_recap}

{lang_guide}

REQUIREMENTS FOR ACT 3 — WRITE EXACTLY 5 RICH SCENES (scenes 11 to 15, 75-95 words of narration EACH!):
- Scene 11: The 10-Year Final Net Worth & Peace-of-Mind Verdict directly answering Act 1's opening question! (motion_beat.kind MUST be "comparison_chart" with bold 10-year totals!).
- Scene 12: Golden Rules 1 & 2 explained clearly with real-life examples (motion_beat.kind MUST be "rule_reveal"!).
- Scene 13: Golden Rules 3 & 4 explained clearly (motion_beat.kind MUST be "rule_reveal"!).
- Scene 14: Balanced smart verdict — when Path A actually wins vs when Path B actually wins (nuanced, honest advice; motion_beat.kind = "rule_reveal").
- Scene 15: COMPLETE, WARM, UNHURRIED EMOTIONAL CONCLUSION — bring both friends back together 10 years later, deliver the unforgettable final life takeaway, and end with a thoughtful question asking viewers which path they'd choose in the comments! (NEVER end abruptly!)

{SCENE_SCHEMA_HELP}

Return ONLY valid JSON:
{{
  "scenes": [ ...EXACTLY 5 SCENES (scene_number 11..15)... ]
}}"""

    act3 = await _call_llm_json(act3_prompt, config)
    act3_scenes = act3.get("scenes") or []

    all_long_scenes = list(act1_scenes) + list(act2_scenes) + list(act3_scenes)
    logger.info(
        "3-Act Full Story generated: Act1=%d, Act2=%d, Act3=%d -> %d total long scenes!",
        len(act1_scenes), len(act2_scenes), len(act3_scenes), len(all_long_scenes),
    )

    return {
        "character_bible": char_bible,
        "youtube_title": act1.get("youtube_title", f"{story.title[:78]} | POV"),
        "youtube_description": act1.get("youtube_description", story.summary or story.title),
        "tags": act1.get("tags", ["QuantumFacts", "TamilFinance", "POV", "TamilStory", "MoneyLessonsTamil"]),
        "thumbnail_headline": act1.get("thumbnail_headline", story.title[:36]),
        "thumbnail_left_badge": act1.get("thumbnail_left_badge", "OPTION A"),
        "thumbnail_right_badge": act1.get("thumbnail_right_badge", "OPTION B"),
        "short_title": act1.get("short_title", f"{story.title[:70]} #Shorts"),
        "scenes": all_long_scenes,
    }


async def _generate_short_story(story: NewsStory, config: dict[str, Any], char_bible: str = "") -> list[dict[str, Any]]:
    """Generates a complete, non-abrupt 6-scene vertical Short (Hook -> Question -> Math -> Twist -> Rule -> Conclusion!)."""
    lang_guide = _lang_instructions(config.get("language", "ta"))
    prompt = f"""Write a COMPLETE, high-retention 52-second vertical YouTube Short (EXACTLY 6 scenes, 16-22 words EACH!) with a full mini-arc (Hook -> Question -> Math Comparison -> Twist -> Rule -> Satisfying Conclusion — NEVER abrupt!).
TOPIC: {story.title}
BRIEF: {story.summary}
{f"CHARACTER BIBLE: {char_bible}" if char_bible else ""}

{lang_guide}

Structure of the 6 scenes:
- Scene 1: Cold-open contrast hook (motion_beat.kind = "question")
- Scene 2: The hidden monthly cost reality (motion_beat.kind = "expense_meter")
- Scene 3: Side-by-side real savings comparison (motion_beat.kind = "comparison_chart")
- Scene 4: The 5-to-10-year emotional twist
- Scene 5: The #1 Golden Rule (motion_beat.kind = "rule_reveal")
- Scene 6: Complete memorable conclusion + viewer comment question!

{SCENE_SCHEMA_HELP}

Return ONLY valid JSON:
{{
  "character_bible": "Recurring realistic South Indian character appearance (age, hair, casual everyday clothes — zero comic/cartoon style)",
  "youtube_title": "High-CTR viral POV title",
  "thumbnail_headline": "Short 4-6 word hook",
  "thumbnail_left_badge": "OPTION A",
  "thumbnail_right_badge": "OPTION B",
  "short_title": "Viral Short title #Shorts",
  "scenes": [ ...EXACTLY 6 SHORT SCENES (16-22 words each)... ]
}}"""
    parsed = await _call_llm_json(prompt, config)
    return parsed


def _clean_storyboard(parsed: dict[str, Any], story: NewsStory) -> dict[str, Any]:
    char_bible = str(
        parsed.get("character_bible")
        or "Karthik: 27-year-old South Indian Tamil man, warm brown skin, short black hair, light stubble, wearing a neat sky-blue checkered shirt and dark trousers. Arjun: 27-year-old Tamil friend, wearing a warm mustard button shirt and wristwatch."
    ).strip()
    parsed["character_bible"] = char_bible

    for list_key in ("scenes", "short_scenes"):
        items = parsed.get(list_key) or []
        parsed[list_key] = [_normalize_scene(dict(sc), i, story) for i, sc in enumerate(items)]

    if not parsed.get("short_scenes"):
        parsed["short_scenes"] = parsed.get("scenes", [])[:6]

    parsed.setdefault("youtube_title", f"{story.title[:78]} | POV")
    parsed.setdefault("youtube_description", story.summary or story.title)
    parsed.setdefault("tags", ["QuantumFacts", "TamilFinance", "POV", "TamilStory", "MoneyLessonsTamil"])
    parsed.setdefault("thumbnail_headline", story.title[:36])
    parsed.setdefault("thumbnail_left_badge", "OPTION A")
    parsed.setdefault("thumbnail_right_badge", "OPTION B")
    parsed.setdefault("short_title", f"{parsed['youtube_title'][:76]} #Shorts")
    return parsed


def _fallback_storyboard(story: NewsStory, config: dict[str, Any]) -> dict[str, Any]:
    """Rich multi-beat POV Panam fallback with Questions, Expense Meters, Comparison Charts & Golden Rules."""
    char_bible = (
        "Karthik: 27-year-old South Indian Tamil man, warm brown skin, short black hair, neat light-blue checkered shirt and dark pants; "
        "Arjun: 27-year-old Tamil friend, trimmed beard, wearing a warm mustard button shirt and silver watch."
    )
    scenes = [
        {
            "scene_number": 1,
            "emotion": "shocked_hook",
            "narration": "2016-ல என் கையில ₹24,000 சம்பள ஆஃபர்... அதே நாள் என் ஃப்ரெண்டுக்கு துபாய்ல ₹1.5 லட்சம் ஆஃபர்! அன்னைக்கு எல்லாரும் சொன்னது ஒரே வார்த்தை: துபாய் போனவன் தான் ஜெயிப்பான்னு!",
            "caption_tanglish": "2016-la en kaiyila ₹24,000 salary offer... adhe naal en friend-ku Dubai-la ₹1.5 Lakh offer! Annaiku ellarum sonnadhu: Dubai ponavan thaan jeyippan-nu!",
            "comic_prompt_1": f"Warm sunlit Tirunelveli town street morning, {char_bible} Karthik holding a blank white paper thoughtfully beside a parked scooter",
            "comic_prompt_2": f"Close-up expressive reaction of Arjun smiling excitedly holding a dark passport cover near a sunlit window, warm golden glow",
            "motion_beat": {
                "kind": "question",
                "subtitle": "THE BIG QUESTION",
                "question_text": "₹24,000 Hometown vs ₹1.5 Lakh Dubai — 10 Years Later Who Really Won?",
            },
            "metric_label": "STARTING SALARY GAP",
            "metric_value": "₹24K vs ₹1.5L",
            "rule_tag": "",
            "rule_text": "",
            "stock_query": "south india street morning scooter",
        },
        {
            "scene_number": 2,
            "emotion": "investigative_deepdive",
            "narration": "ஆனா சம்பளத்தை மட்டும் பார்த்து ஏமாந்துடக் கூடாது... துபாய் மாச செலவைக் கணக்குப் போட்டுப் பார்த்தீங்கன்னா ஷாக் ஆயிடுவீங்க! வாடகை, சாப்பாடு, கார் EMI, ஊருக்கு அனுப்புற பணம் போக கையில மிஞ்சினது ரொம்ப கம்மி!",
            "caption_tanglish": "Aana salary-a mattum paarthu eemaandhuda koodaadhu... Dubai monthly expenses kanakku pottu paarthinganna shock aayiduvinga! Rent, food, car EMI poga kaiyila minjinadhu romba kammi!",
            "comic_prompt_1": f"Modern sunlit high-rise apartment interior, {char_bible} Arjun sitting at a table looking worried at blank utility receipts beside a mug",
            "comic_prompt_2": f"Warm cozy Tirunelveli family veranda at sunset, {char_bible} Karthik smiling peacefully drinking filter coffee with his smiling parents",
            "motion_beat": {
                "kind": "expense_meter",
                "title": "WHERE ₹1.5 LAKH ACTUALLY GOES",
                "items": [
                    {"label": "Rent & Utilities", "value": 52000, "display": "₹52,000", "color": "#ef4444"},
                    {"label": "Food & Transport", "value": 34000, "display": "₹34,000", "color": "#f59e0b"},
                    {"label": "Family & Lifestyle", "value": 44000, "display": "₹44,000", "color": "#38bdf8"},
                    {"label": "Actual Monthly Savings", "value": 20000, "display": "₹20,000", "color": "#10b981"},
                ],
            },
            "metric_label": "HIDDEN MONTHLY OUTFLOW",
            "metric_value": "₹1.30 Lakh / mo",
            "rule_tag": "REALITY CHECK",
            "rule_text": "High salary often hides silent lifestyle inflation",
            "stock_query": "dubai city skyline apartment",
        },
        {
            "scene_number": 3,
            "emotion": "excited_reveal",
            "narration": "இப்போ 10 வருஷம் கழிச்சு நிஜமான கணக்கைப் பாருங்க! ஊருல அமைதியா Step-Up SIP பண்ணின என் முதலீடு compounding-ல ₹48 லட்சத்தைத் தாண்டுச்சு... சொந்த வீடு, குடும்பத்தோட நிம்மதியான வாழ்க்கை!",
            "caption_tanglish": "Ippo 10 varusham kazhichu nijamana kanakka paarunga! Oorula amaidhiya Step-Up SIP pannina en investment compounding-la ₹48 Lakh thaanduchu... peace of mind!",
            "comic_prompt_1": f"Warm evening South Indian home study room, {char_bible} Karthik smiling confidently looking at a glowing laptop screen with warm lamp light",
            "comic_prompt_2": f"Dramatic dusk view of glittering Dubai skyscrapers from a quiet balcony, {char_bible} Arjun standing alone looking reflective over the city",
            "motion_beat": {
                "kind": "comparison_chart",
                "title": "10-YEAR REAL NET SAVINGS",
                "left_label": "Hometown + SIP",
                "left_value": 48,
                "left_display": "₹48 Lakh",
                "right_label": "Dubai (No Plan)",
                "right_value": 26,
                "right_display": "₹26 Lakh",
                "winner_note": "Disciplined SIP + Low Rent beats raw salary!",
            },
            "metric_label": "10 YEAR CORPUS",
            "metric_value": "₹48 Lakh+",
            "rule_tag": "",
            "rule_text": "",
            "stock_query": "indian family happy home sunset",
        },
        {
            "scene_number": 4,
            "emotion": "wisdom_rule",
            "narration": "பத்து வருஷம் கழிச்சு ரெண்டு பேரும் ஒண்ணா டீ குடிக்கும்போது ஒரு பெரிய உண்மை புரிஞ்சது... எங்க வேலை பார்க்குறோம்ங்கிறது முக்கியமில்ல, சம்பளம் வந்த அன்னைக்கே சேமிக்கிற பழக்கம் தான் வாழ்க்கையை ஜெயிக்க வைக்கும்! நீங்க எந்த வழியைத் தேர்ந்தெடுப்பீங்கன்னு கமெண்ட்ல சொல்லுங்க!",
            "caption_tanglish": "10 varusham kazhichu rendu perum onna tea kudikkumbodhu oru periya unmai purinjadhu... savings habit thaan vaazhkkaiya jeyikka vaikkum! Neenga endha path choose pannuvinga comment-la sollunga!",
            "comic_prompt_1": f"Golden hour South Indian lakeside park bench, {char_bible} both Karthik and Arjun smiling warmly sharing hot tea cups as mature friends",
            "comic_prompt_2": f"Hopeful warm sunrise over a peaceful Tamil Nadu town skyline with lush palm trees and golden clouds, uplifting graphic novel finale",
            "motion_beat": {
                "kind": "rule_reveal",
                "rule_tag": "GOLDEN RULE",
                "title": "Save First on Salary Day — Invest Before Lifestyle Grows!",
                "rule_detail": "Emergency fund + Step-Up SIP beats chasing salary alone.",
            },
            "metric_label": "FINAL VERDICT",
            "metric_value": "Habits > Salary",
            "rule_tag": "CONCLUSION",
            "rule_text": "Peace of mind + disciplined compounding wins long-term",
            "stock_query": "two friends sunset park tea",
        },
    ]
    return _clean_storyboard(
        {
            "character_bible": char_bible,
            "youtube_title": f"{story.title[:78]} | POV",
            "youtube_description": f"{story.title}\n\n{story.summary[:400]}",
            "tags": ["QuantumFacts", "TamilFinance", "POV", "TamilStory", "MoneyLessonsTamil"],
            "thumbnail_headline": "₹24K vs ₹1.5L — Yaaru Winner?",
            "thumbnail_left_badge": "₹24,000 HOMETOWN",
            "thumbnail_right_badge": "₹1.5L DUBAI",
            "short_title": f"{story.title[:70]} #Shorts",
            "scenes": scenes,
            "short_scenes": scenes,
        },
        story,
    )


async def generate_storyboard(story: NewsStory, config: dict[str, Any]) -> dict[str, Any]:
    mode = config.get("video_mode", "both")
    try:
        if mode in ("long", "both"):
            logger.info("Generating FULL 3-Act POV Panam storyboard (15 scenes: Questions -> Math -> Rules -> Conclusion)...")
            sb = await _generate_3_act_long_story(story, config)
            if mode == "both":
                try:
                    short_sb = await _generate_short_story(story, config, char_bible=sb.get("character_bible", ""))
                    if short_sb.get("scenes"):
                        sb["short_scenes"] = short_sb["scenes"]
                except Exception as exc:
                    logger.warning("Dedicated short storyboard failed (%s); distilling from 3-Act story.", exc)
                    all_sc = sb.get("scenes") or []
                    # Pick Hook + Question + Breakdown + Comparison + Rule + Conclusion so Short isn't abrupt!
                    picks = [0, 2, 5, 6, 10, len(all_sc) - 1]
                    sb["short_scenes"] = [all_sc[i] for i in dict.fromkeys(min(p, len(all_sc) - 1) for p in picks) if all_sc]
            return _clean_storyboard(sb, story)
        else:
            logger.info("Generating complete 6-scene multi-beat POV Short storyboard...")
            short_sb = await _generate_short_story(story, config)
            short_sb["short_scenes"] = short_sb.get("scenes", [])
            return _clean_storyboard(short_sb, story)
    except Exception as exc:
        logger.warning("3-Act/Short LLM storyboard generation failed (%s); using rich multi-beat fallback.", exc)
        return _fallback_storyboard(story, config)
