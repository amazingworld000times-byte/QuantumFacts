from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from typing import Any

import httpx

from app.genres import CHARACTER_VOICE_ROLES, get_effective_episode_format, get_genre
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
    has_build_hud = isinstance(sc.get("build_checklist"), list) and len(sc.get("build_checklist") or []) > 0
    if not p2 or p2.lower() == p1.lower():
        if has_build_hud:
            p2 = f"Tight 3D CGI mechanical macro cutaway close-up zooming into the active internal components of: {p1[:180]}"
        else:
            p2 = f"Cinematic photorealistic close-up human reaction shot in warm natural daylight in the same setting: {p1[:180]}"
    p3 = str(sc.get("visual_prompt_3") or "").strip()
    if not p3 or p3.lower() in (p1.lower(), p2.lower()):
        if has_build_hud:
            p3 = f"Clean isometric 3D CGI exploded cutaway overview showing the complete working assembly for: {story.title[:100]}"
        else:
            p3 = f"Wide atmospheric establishing live-action cinema shot showing everyday Indian city life and context for: {sq2}"

    sc["visual_prompt_1"] = p1
    sc["visual_prompt_2"] = p2
    sc["visual_prompt_3"] = p3
    sc["comic_prompt_1"] = p1
    sc["comic_prompt_2"] = p2
    sc["comic_scene_prompt"] = p1
    sc["visual_prompt"] = p1

    def _trim_lbl(raw: Any, lim: int) -> str:
        s = " ".join(str(raw or "").split()).strip()
        if len(s) > lim:
            cut = s[:lim]
            if " " in cut and s[lim] != " ":
                cut = cut.rsplit(" ", 1)[0]
            s = cut.strip()
        return re.sub(r"(\s*(&|\+|-|—|–|/|:|,|;|\band\b|\bor\b)\s*)+$", "", s, flags=re.IGNORECASE).strip()

    sc["metric_label"] = _trim_lbl(sc.get("metric_label"), 34)
    sc["metric_value"] = _trim_lbl(sc.get("metric_value"), 26)
    sc["rule_tag"] = _trim_lbl(sc.get("rule_tag"), 26)
    sc["rule_text"] = _trim_lbl(sc.get("rule_text"), 84)
    sc["spec_label"] = _trim_lbl(sc.get("spec_label") or sc.get("metric_label"), 28)
    sc["spec_value"] = _trim_lbl(sc.get("spec_value") or sc.get("metric_value"), 24)
    sc["callout_badge"] = _trim_lbl(sc.get("callout_badge"), 32)
    c_st = str(sc.get("callout_status") or "info").strip().lower()
    sc["callout_status"] = c_st if c_st in ("info", "fail", "unlock", "done") else "info"
    raw_chk = sc.get("build_checklist")
    clean_chk: list[dict[str, str]] = []
    if isinstance(raw_chk, list):
        for item in raw_chk[:6]:
            if isinstance(item, dict):
                lbl = _trim_lbl(item.get("label"), 24)
                st = str(item.get("state") or "pending").strip().lower()
                if st not in ("pending", "done", "failed"):
                    st = "done" if st in ("complete", "completed", "checked", "ok", "pass", "true") else ("failed" if st in ("fail", "error", "x") else "pending")
                if lbl:
                    clean_chk.append({"label": lbl, "state": st})
    sc["build_checklist"] = clean_chk
    sc["speaker"] = str(sc.get("speaker") or "").strip()[:36]
    role = str(sc.get("speaker_voice_role") or "").strip()
    sc["speaker_voice_role"] = role if role in CHARACTER_VOICE_ROLES else ""
    sfx = str(sc.get("sfx_cue") or "none").strip().lower()
    sc["sfx_cue"] = sfx if sfx in ("gavel", "rimshot", "chime", "suspense_hit", "whoosh", "none") else "none"
    sc["skip_motion_beat"] = bool(sc.get("skip_motion_beat", False))

    mb = sc.get("motion_beat")
    if sc["skip_motion_beat"]:
        sc["motion_beat"] = None
    elif not isinstance(mb, dict) or mb.get("kind") not in ("question", "comparison_chart", "expense_meter", "rule_reveal"):
        # Synthesize a meaningful animated beat so documentary/POV scenes ALWAYS have dynamic motion graphics!
        if sc["rule_tag"] or sc["rule_text"]:
            mb = {
                "kind": "rule_reveal",
                "rule_tag": sc["rule_tag"] or "KEY INSIGHT",
                "title": sc["rule_text"] or story.title[:42],
                "rule_detail": sc["metric_value"] or story.title[:70],
            }
        elif "?" in sc["narration"] or idx in (1, 2):
            mb = {
                "kind": "question",
                "subtitle": "KEY QUESTION",
                "question_text": (sc["caption_tanglish"].split("?")[0].strip()[-68:] + "?") if "?" in sc["caption_tanglish"] else story.title[:68],
            }
        else:
            mb = {
                "kind": "rule_reveal",
                "rule_tag": sc["metric_label"] or "FASCINATING FACT",
                "title": sc["metric_value"] or story.title[:42],
                "rule_detail": sc["rule_text"] or story.title[:70],
            }
        sc["motion_beat"] = mb
    else:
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


def _format_series_continuity(config: dict[str, Any], genre: dict[str, Any]) -> str:
    ep_num = int(config.get("episode_number") or 0)
    past_eps = list(config.get("series_past_episodes") or [])[-5:]
    char_bible = str(config.get("series_character_bible") or genre.get("default_character_bible") or "").strip()
    parts: list[str] = []
    if genre.get("is_series") and ep_num > 0:
        parts.append(f"SERIES CONTINUITY: This is **Part {ep_num}** of the ongoing '{genre['name']}' series! Include 'Part {ep_num}' naturally in youtube_title and short_title.")
    if char_bible:
        parts.append(f"RECURRING CHARACTER & SET BIBLE (MUST stay visually identical across every single shot!):\n{char_bible}")
    if past_eps:
        recap_lines = "; ".join(f"Part {p.get('episode')}: {p.get('title')}" for p in past_eps)
        parts.append(f"PREVIOUS EPISODES (do NOT repeat these cases/plots; optional subtle 1-line callback allowed): {recap_lines}")
    return "\n".join(parts)


CINEMA_DIALOGUE_SCENE_SCHEMA = """Each scene object in "scenes" MUST contain ALL of these fields:
{
  "scene_number": 1,
  "speaker": "Exact character speaking in this shot (e.g. Judge Sundaram, Constable Velu, Lawyer Meena, Accused Mani, Narrator, Joseph, Mary, Inspector Raghavan)",
  "speaker_voice_role": "elder_male | authority_male | cheeky_male | normal_male | warm_female | energetic_female",
  "emotion": "shocked_hook | pov_emotional | curious_question | dramatic_twist | excited_reveal | wisdom_rule | punchy_outro",
  "sfx_cue": "gavel | rimshot | chime | suspense_hit | whoosh | none",
  "skip_motion_beat": true,
  "narration": "Pure spoken Tamil dialogue ONLY for this speaking character (NO speaker name prefix like 'Judge:' inside narration! Natural colloquial Tamil with ellipses '...' for comic/emotional timing!)",
  "caption_tanglish": "Exact clean Romanized Tanglish matching narration verbatim (Latin + ₹ ONLY!)",
  "visual_prompt_1": "Opening PHOTOREALISTIC 35mm Tamil live-action movie MEDIUM or MEDIUM-WIDE 3/4 shot (waist-up / knees-up, NEVER a stiff passport mugshot staring straight into the camera!) of the SPEAKING character in a rich, deep real-world South Indian environment (driveway, veranda, wood-paneled courtroom, tea shop, festive street) with natural eye-line looking toward their conversation partner, authentic recurring outfit from character_bible, real props (use Indian ₹500 rupee notes if cash appears — NEVER US dollars!), natural hand gesture & genuine emotion. ZERO text, ZERO letters, ZERO watermarks!",
  "visual_prompt_2": "SECOND distinct photorealistic live-action reverse-shot / 2-shot reaction (listening partner reacting in shock, amusement, or warmth in the same deep location). ZERO text, ZERO watermarks!",
  "visual_prompt_3": "Optional THIRD distinct camera angle in the same scene (e.g. dramatic over-the-shoulder or prop close-up like wooden gavel / Christmas glowing star / Indian rupee wallet). ZERO text!",
  "metric_label": "Optional tiny upper-right role badge in English/Latin ONLY (e.g. JUDGE SUNDARAM or CASE FILE) or empty string",
  "metric_value": "",
  "rule_tag": "",
  "rule_text": "",
  "stock_query_1": "2-3 concrete English cinema nouns (e.g. wooden courtroom gavel or warm christmas lights)",
  "stock_query_2": "2-3 concrete English cinema nouns"
}"""


async def _generate_comedy_skit_storyboard(story: NewsStory, config: dict[str, Any]) -> dict[str, Any]:
    """
    Generates a fast-paced, multi-character realistic Tamil Comedy Series screenplay
    (Court Comedy / Everyday Doctor-Office-School Comedy / Family & Tea-Shop Comedy)
    matching the pacing, character consistency & twist verdict of viral Tamil AI comedy skits!
    """
    genre = get_genre(config.get("content_mode", "tamil_court_comedy"))
    lang_guide = _lang_instructions(config.get("language", "ta"))
    ep_fmt = get_effective_episode_format(genre["id"], config.get("episode_format", "auto_by_genre"))
    ep_num = int(config.get("episode_number") or 1)
    continuity = _format_series_continuity(config, genre)
    is_deep = ep_fmt == "deep_8_10m"
    mode = config.get("video_mode", "both")

    char_bible_default = str(config.get("series_character_bible") or genre.get("default_character_bible") or "")
    comedy_rules = (
        f"GENRE: {genre['name']} — {genre['description']}\n"
        f"VISUAL WORLD: {genre['visual_world_cue']}\n"
        "COMEDY SCREENPLAY RULES:\n"
        "- Write hilarious, clean, clever Tamil SILĒDAI (wordplay/puns), KADI JOKES, and absurd everyday logic!\n"
        "- EVERY scene is spoken by ONE specific character so the camera cuts shot/reverse-shot cleanly AND Gemini TTS switches to that character's distinct voice!\n"
        "- Rotate speakers rapidly (Judge -> Constable -> Accused -> Lawyer -> Judge -> Witness -> Judge twist verdict!).\n"
        "- NEVER put the speaker's name inside 'narration' — put ONLY the pure spoken Tamil lines!\n"
        "- Build tension across funny absurd arguments, then deliver an UNFORGETTABLE UNEXPECTED TWIST / VERDICT punchline at the climax!\n"
        "- Use 'sfx_cue': 'gavel' on Judge's big calls/verdict, 'rimshot' on sharp kadi-joke punchlines, 'none' on normal lines.\n"
        "- ALWAYS set 'skip_motion_beat': true on comedy scenes so it plays like a pure realistic Tamil comedy short film (NO finance charts!).\n"
    )

    long_scenes: list[dict[str, Any]] = []
    meta_src: dict[str, Any] = {}

    if mode in ("long", "both"):
        if is_deep:
            # 2-Act 16-scene (~7-9 min) Comedy Episode with Double Twist / Extended Cross-Examination!
            p1 = f"""You are writing ACT 1 (Opening Cold Hook, Hilarious Setup & Rapid Cross-Examination — Scenes 1 to 8) of a 8-minute realistic Tamil comedy series episode!
TOPIC: {story.title}
PREMISE: {story.summary}
{continuity}
{comedy_rules}
{lang_guide}

WRITE EXACTLY 8 SCENES (42-60 spoken Tamil words each, alternating speakers sharply):
- Scene 1: Instant funny cold-open hook (0.0s, zero greetings!) launching straight into the bizarre dispute/situation!
- Scenes 2-7: Escalating hilarious multi-character debate filled with Tamil siledai puns, innocent absurd logic, and stunned reactions!
- Scene 8: Mid-episode cliffhanger objection / shocking twist piece of evidence leading straight into Act 2!

{CINEMA_DIALOGUE_SCENE_SCHEMA}

Return ONLY valid JSON:
{{
  "character_bible": "{char_bible_default.replace(chr(34), "'")}",
  "youtube_title": "Viral Tamil comedy title with emoji & Part {ep_num} (max 92 chars)",
  "youtube_description": "Fun bilingual Tamil + English comedy episode synopsis",
  "tags": ["TamilComedy", "TamilCourtComedy", "AIComedyTamil", "SiledaiJokes", "KadiJokes", "QuantumFacts"],
  "thumbnail_headline": "Punchy 3-5 word Tanglish/English hook (Latin ONLY, e.g. UNEXPECTED THEERPPU PART {ep_num}!)",
  "thumbnail_left_badge": "CASE OPEN",
  "thumbnail_right_badge": "PART {ep_num}",
  "short_title": "Hilarious Tamil Comedy Twist - Part {ep_num} #Shorts",
  "episode_summary": "1-sentence recap of this episode's plot & twist for future Part {ep_num + 1} continuity",
  "scenes": [ ...EXACTLY 8 SCENES... ]
}}"""
            act1 = await _call_llm_json(p1, config)
            meta_src = act1
            s1 = act1.get("scenes") or []
            recap = " ".join(f"{s.get('speaker', '')}: {str(s.get('caption_tanglish') or '')[:110]}" for s in s1[-3:])
            p2 = f"""Continue and finish ACT 2 (Climax Arguments, Unexpected Twist Verdict & Hilarious Ending — Scenes 9 to 16) of the EXACT SAME Tamil comedy episode!
TOPIC: {story.title}
{continuity}
WHERE ACT 1 ENDED: {recap}
{comedy_rules}
{lang_guide}

WRITE EXACTLY 8 SCENES (42-60 spoken Tamil words each):
- Scenes 9-12: Hilarious escalation where both sides dig themselves deeper with clever Tamil wordplay!
- Scenes 13-15: The UNEXPECTED TWIST VERDICT / PUNCHLINE — at first the characters celebrate thinking they won, then the hilarious real meaning hits them! (sfx_cue='gavel' or 'rimshot'!)
- Scene 16: Comedic stunned reaction + crisp closing laugh teasing Part {ep_num + 1} and asking viewers in Tamil which side was funnier!

{CINEMA_DIALOGUE_SCENE_SCHEMA}
Return ONLY valid JSON: {{ "scenes": [ ...EXACTLY 8 SCENES (scene_number 9..16)... ] }}"""
            act2 = await _call_llm_json(p2, config)
            long_scenes = list(s1) + list(act2.get("scenes") or [])
        else:
            # Focused 3-4 minute episode (EXACTLY 10 crisp scenes, 28-44 words each -> ~3m15s–4m00s matching EUWxYdeXmY8!)
            p_focus = f"""You are writing a FULL 3.5-minute realistic Tamil comedy episode (EXACTLY 10 crisp multi-character scenes — matching the tight 3:27 pacing of viral Tamil court comedy!)
TOPIC: {story.title}
PREMISE: {story.summary}
{continuity}
{comedy_rules}
{lang_guide}

WRITE EXACTLY 10 SCENES (28-44 spoken Tamil words EACH, switching speaking character almost every scene!):
- Scene 1: Instant cold-open conflict hook (0.0s, zero greeting!).
- Scenes 2-4: First bizarre argument & witty cross-questioning with Tamil wordplay.
- Scenes 5-7: Counter-argument & hilarious witness/evidence twist that confuses the room.
- Scenes 8-9: The UNEXPECTED TWIST VERDICT / PUNCHLINE — characters momentarily celebrate, then get hit with the hilarious real meaning! (use sfx_cue='gavel' or 'rimshot'!)
- Scene 10: Priceless final comedic reaction + warm 1-line teaser for Part {ep_num + 1}!

{CINEMA_DIALOGUE_SCENE_SCHEMA}

Return ONLY valid JSON:
{{
  "character_bible": "{char_bible_default.replace(chr(34), "'")}",
  "youtube_title": "Viral Tamil comedy title with emoji & Part {ep_num} (max 92 chars)",
  "youtube_description": "Fun bilingual Tamil + English comedy episode synopsis",
  "tags": ["TamilComedy", "TamilCourtComedy", "AIComedyTamil", "SiledaiJokes", "KadiJokes", "QuantumFacts"],
  "thumbnail_headline": "Punchy 3-5 word Tanglish/English hook (Latin ONLY, e.g. UNEXPECTED THEERPPU PART {ep_num}!)",
  "thumbnail_left_badge": "COMEDY SKIT",
  "thumbnail_right_badge": "PART {ep_num}",
  "short_title": "Hilarious Tamil Comedy Twist - Part {ep_num} #Shorts",
  "episode_summary": "1-sentence recap of this episode's plot & twist for future Part {ep_num + 1} continuity",
  "scenes": [ ...EXACTLY 10 SCENES... ]
}}"""
            meta_src = await _call_llm_json(p_focus, config)
            long_scenes = list(meta_src.get("scenes") or [])

    # Punchy 7-scene (~30-42s) Vertical Short (fast 3.5-5.0s alternating cinematic medium-wide 3/4 shots like viral Tamil AI comedy Shorts!)
    short_scenes: list[dict[str, Any]] = []
    if mode in ("short", "both"):
        short_prompt = f"""Write a super-punchy 30-second vertical Tamil Comedy Short (EXACTLY 7 fast scenes, STRICTLY 5-8 spoken Tamil words EACH = ~2.8-3.7 seconds per turn! NEVER write long speeches!) with snappy live-action shot/reverse-shot banter in rich real South Indian locations (medium-wide 3/4 shots with natural eye-lines & real props, NEVER passport mugshots!) and a killer twist punchline!
TOPIC: {story.title}
PREMISE: {story.summary}
{continuity}
{comedy_rules}
{lang_guide}

Structure of the 7 snappy scenes (EVERY scene MUST be a tight 1-line dialogue of 5-8 words in a realistic medium-wide 3/4 movie shot with natural eye-line & consistent outfit from character_bible!):
- Scene 1: Instant hilarious accusation/problem hook (0.0s)!
- Scenes 2-5: Rapid-fire back-and-forth wordplay exchanges switching speakers EVERY scene (Speaker A -> Speaker B -> Speaker A -> Speaker B)!
- Scene 6: The UNEXPECTED TWIST PUNCHLINE (sfx_cue='gavel' or 'rimshot')!
- Scene 7: Priceless stunned reaction & quick closer teasing Part {ep_num + 1}!

{CINEMA_DIALOGUE_SCENE_SCHEMA}
Return ONLY valid JSON:
{{
  "character_bible": "{char_bible_default.replace(chr(34), "'")}",
  "youtube_title": "Hilarious Tamil Comedy - Part {ep_num}",
  "thumbnail_headline": "UNEXPECTED TWIST PART {ep_num}!",
  "thumbnail_left_badge": "COMEDY",
  "thumbnail_right_badge": "PART {ep_num}",
  "short_title": "Unexpected Tamil Comedy Twist - Part {ep_num} #Shorts",
  "episode_summary": "Short comedy episode Part {ep_num} recap",
  "scenes": [ ...EXACTLY 7 SCENES... ]
}}"""
        try:
            short_res = await _call_llm_json(short_prompt, config)
            short_scenes = list(short_res.get("scenes") or [])
            if not meta_src:
                meta_src = short_res
        except Exception as exc:
            logger.warning("Dedicated comedy Short LLM failed (%s); selecting peak scenes from Long.", exc)
            if long_scenes:
                picks = [0, 1, 3, max(0, len(long_scenes) - 3), max(0, len(long_scenes) - 2), len(long_scenes) - 1]
                short_scenes = [long_scenes[i] for i in dict.fromkeys(min(p, len(long_scenes) - 1) for p in picks)]

    if not long_scenes and short_scenes:
        long_scenes = list(short_scenes)

    return {
        "character_bible": str(meta_src.get("character_bible") or char_bible_default),
        "youtube_title": meta_src.get("youtube_title", f"{story.title[:82]}"),
        "youtube_description": meta_src.get("youtube_description", story.summary or story.title),
        "tags": meta_src.get("tags", ["TamilComedy", "AIComedyTamil", "SiledaiJokes", "QuantumFacts"]),
        "thumbnail_headline": meta_src.get("thumbnail_headline", f"UNEXPECTED TWIST PART {ep_num}!"),
        "thumbnail_left_badge": meta_src.get("thumbnail_left_badge", genre["short_name"].upper()[:18]),
        "thumbnail_right_badge": meta_src.get("thumbnail_right_badge", f"PART {ep_num}"),
        "short_title": meta_src.get("short_title", f"{story.title[:70]} #Shorts"),
        "episode_summary": meta_src.get("episode_summary", story.summary[:220]),
        "scenes": long_scenes,
        "short_scenes": short_scenes or long_scenes[:6],
    }


async def _generate_story_drama_storyboard(story: NewsStory, config: dict[str, Any]) -> dict[str, Any]:
    """
    Generates cinematic multi-speaker Tamil Story Dramas:
      - Christmas Heartwarming & Miracle Stories (emotional warmth, festive glow, kindness & miracles!)
      - Tamil Mystery & Plot-Twist Short Stories (neo-noir suspense, detective clues & shocking twist!)
    """
    genre = get_genre(config.get("content_mode", "christmas_stories"))
    lang_guide = _lang_instructions(config.get("language", "ta"))
    ep_fmt = get_effective_episode_format(genre["id"], config.get("episode_format", "auto_by_genre"))
    ep_num = int(config.get("episode_number") or 1)
    continuity = _format_series_continuity(config, genre)
    is_deep = ep_fmt == "deep_8_10m"
    mode = config.get("video_mode", "both")
    is_christmas = genre["id"] == "christmas_stories"
    char_bible_default = str(config.get("series_character_bible") or genre.get("default_character_bible") or "")

    drama_rules = (
        f"GENRE: {genre['name']} — {genre['description']}\n"
        f"VISUAL WORLD: {genre['visual_world_cue']}\n"
        "CINEMATIC STORY DRAMA RULES:\n"
        + (
            "- Blend a warm Tamil Narrator ('warm_female' or 'authority_male') with REALISTIC CHARACTER DIALOGUE SCENES ('elder_male', 'warm_female', 'cheeky_male', 'normal_male')!\n"
            "- Evoke genuine December Christmas warmth: twinkling paper stars, rain-kissed evening streets, kindness, family love, hope, and an unforgettable heartwarming miracle!\n"
            "- Use sfx_cue='chime' on magical turning-point/miracle scenes, 'none' elsewhere.\n"
            if is_christmas
            else
            "- Blend gripping detective interrogation dialogue (Inspector Raghavan='authority_male', Anitha='energetic_female', Witness/Suspect='elder_male'/'cheeky_male') with taut narrator tension!\n"
            "- Plant 2 subtle visual clues early, then expose the shocking twist at the climax! Use sfx_cue='suspense_hit' on clue reveals and the twist.\n"
        )
        + "- NEVER prefix narration with speaker names. Set 'skip_motion_beat': true on all drama scenes so it plays like a pure realistic Tamil short film (NO finance charts!).\n"
    )

    long_scenes: list[dict[str, Any]] = []
    meta_src: dict[str, Any] = {}

    if mode in ("long", "both"):
        n_scenes = 14 if is_deep else 9
        words_range = "55-75" if is_deep else "38-52"
        if is_deep:
            p1 = f"""Write ACT 1 (Scenes 1 to 7 of 14, {words_range} words each) of an 8-minute realistic cinematic Tamil {genre['name']} episode!
TOPIC: {story.title}
PREMISE: {story.summary}
{continuity}
{drama_rules}
{lang_guide}
{CINEMA_DIALOGUE_SCENE_SCHEMA}
Return ONLY valid JSON:
{{
  "character_bible": "{char_bible_default.replace(chr(34), "'")}",
  "youtube_title": "High-CTR emotional/gripping Tamil title with Part {ep_num} (max 92 chars)",
  "youtube_description": "Engaging 2-paragraph Tamil + English story description",
  "tags": {json.dumps([t.lstrip('#') for t in genre.get('hashtags', '').split() if t][:6])},
  "thumbnail_headline": "Short emotional 4-5 word Tanglish/English hook (Latin ONLY!)",
  "thumbnail_left_badge": "{('CHRISTMAS STORY' if is_christmas else 'TAMIL MYSTERY')}",
  "thumbnail_right_badge": "PART {ep_num}",
  "short_title": "{story.title[:70]} #Shorts",
  "episode_summary": "1-sentence recap for Part {ep_num + 1} continuity",
  "scenes": [ ...EXACTLY 7 SCENES... ]
}}"""
            act1 = await _call_llm_json(p1, config)
            meta_src = act1
            s1 = act1.get("scenes") or []
            recap = " ".join(str(s.get("caption_tanglish") or "")[:120] for s in s1[-2:])
            p2 = f"""Finish ACT 2 (Scenes 8 to 14, {words_range} words each) — deliver the emotional climax, unforgettable twist/miracle, and a warm complete ending (NEVER abrupt)!
TOPIC: {story.title}
{continuity}
WHERE ACT 1 ENDED: {recap}
{drama_rules}
{lang_guide}
{CINEMA_DIALOGUE_SCENE_SCHEMA}
Return ONLY valid JSON: {{ "scenes": [ ...EXACTLY 7 SCENES (scene_number 8..14)... ] }}"""
            act2 = await _call_llm_json(p2, config)
            long_scenes = list(s1) + list(act2.get("scenes") or [])
        else:
            p_focus = f"""Write a COMPLETE 4-minute realistic cinematic Tamil {genre['name']} short film (EXACTLY {n_scenes} scenes, {words_range} words EACH!) with a deeply satisfying complete arc!
TOPIC: {story.title}
PREMISE: {story.summary}
{continuity}
{drama_rules}
{lang_guide}
{CINEMA_DIALOGUE_SCENE_SCHEMA}
Return ONLY valid JSON:
{{
  "character_bible": "{char_bible_default.replace(chr(34), "'")}",
  "youtube_title": "High-CTR emotional/gripping Tamil title with Part {ep_num} (max 92 chars)",
  "youtube_description": "Engaging 2-paragraph Tamil + English story description",
  "tags": {json.dumps([t.lstrip('#') for t in genre.get('hashtags', '').split() if t][:6])},
  "thumbnail_headline": "Short emotional 4-5 word Tanglish/English hook (Latin ONLY!)",
  "thumbnail_left_badge": "{('CHRISTMAS MIRACLE' if is_christmas else 'TWIST MYSTERY')}",
  "thumbnail_right_badge": "PART {ep_num}",
  "short_title": "{story.title[:70]} #Shorts",
  "episode_summary": "1-sentence recap for Part {ep_num + 1} continuity",
  "scenes": [ ...EXACTLY {n_scenes} SCENES... ]
}}"""
            meta_src = await _call_llm_json(p_focus, config)
            long_scenes = list(meta_src.get("scenes") or [])

    short_scenes: list[dict[str, Any]] = []
    if mode in ("short", "both"):
        sp = f"""Write a COMPLETE, deeply moving/gripping 32-second vertical Tamil Short (EXACTLY 7 cinematic scenes, STRICTLY 5-8 spoken Tamil words EACH = ~2.8-3.7 seconds per shot! NEVER write long paragraphs!) filmed as authentic 35mm medium-wide 3/4 movie shots in ONE consistent South Indian location (characters keeping identical outfits from character_bible, natural eye-lines toward each other, holding real props like Indian ₹500 rupee notes or glowing paper Christmas star — NEVER passport mugshots staring at camera, NEVER US dollars!) with a complete unforgettable ending!
TOPIC: {story.title}
PREMISE: {story.summary}
{continuity}
{drama_rules}
{lang_guide}
{CINEMA_DIALOGUE_SCENE_SCHEMA}
Return ONLY valid JSON:
{{
  "character_bible": "{char_bible_default.replace(chr(34), "'")}",
  "youtube_title": "{story.title[:80]}",
  "thumbnail_headline": "{('CHRISTMAS MIRACLE!' if is_christmas else 'SHOCKING TWIST!')}",
  "thumbnail_left_badge": "{genre['short_name'].upper()[:16]}",
  "thumbnail_right_badge": "PART {ep_num}",
  "short_title": "{story.title[:70]} #Shorts",
  "episode_summary": "Short story Part {ep_num} recap",
  "scenes": [ ...EXACTLY 7 SCENES... ]
}}"""
        try:
            short_res = await _call_llm_json(sp, config)
            short_scenes = list(short_res.get("scenes") or [])
            if not meta_src:
                meta_src = short_res
        except Exception as exc:
            logger.warning("Dedicated drama Short failed (%s); selecting key scenes from Long.", exc)
            if long_scenes:
                picks = [0, 1, max(0, len(long_scenes) // 2), max(0, len(long_scenes) - 2), len(long_scenes) - 1]
                short_scenes = [long_scenes[i] for i in dict.fromkeys(min(p, len(long_scenes) - 1) for p in picks)]

    if not long_scenes and short_scenes:
        long_scenes = list(short_scenes)

    return {
        "character_bible": str(meta_src.get("character_bible") or char_bible_default),
        "youtube_title": meta_src.get("youtube_title", story.title[:88]),
        "youtube_description": meta_src.get("youtube_description", story.summary or story.title),
        "tags": meta_src.get("tags", [t.lstrip("#") for t in genre.get("hashtags", "").split() if t] or ["QuantumFacts"]),
        "thumbnail_headline": meta_src.get("thumbnail_headline") or story.title,
        "thumbnail_left_badge": meta_src.get("thumbnail_left_badge", genre["short_name"].upper()[:16]),
        "thumbnail_right_badge": meta_src.get("thumbnail_right_badge", f"PART {ep_num}"),
        "short_title": meta_src.get("short_title", f"{story.title[:70]} #Shorts"),
        "episode_summary": meta_src.get("episode_summary", story.summary[:220]),
        "scenes": long_scenes,
        "short_scenes": short_scenes or long_scenes[:6],
    }


async def _generate_documentary_info_storyboard(story: NewsStory, config: dict[str, Any]) -> dict[str, Any]:
    """
    Generates realistic 4K cinema documentary/explainer episodes for:
      - Christmas Facts, History & Traditions Explained (christmas_info)
      - Amazing World & Science Facts (world_amazing_realistic)
      - Untold Tamil & World History / Legends (tamil_history_biographies)
      - AI, Tech & Future Explained (ai_tech_future)
    Uses genre-authentic animated fact/timeline/comparison beats (ZERO irrelevant finance jargon!).
    """
    genre = get_genre(config.get("content_mode", "christmas_info"))
    lang_guide = _lang_instructions(config.get("language", "ta"))
    ep_fmt = get_effective_episode_format(genre["id"], config.get("episode_format", "auto_by_genre"))
    ep_num = int(config.get("episode_number") or 0)
    continuity = _format_series_continuity(config, genre)
    is_deep = ep_fmt == "deep_8_10m"
    mode = config.get("video_mode", "both")
    char_bible_default = str(config.get("series_character_bible") or genre.get("default_character_bible") or "")
    part_suffix = f" - Part {ep_num}" if (genre.get("is_series") and ep_num > 0) else ""

    doc_rules = (
        f"GENRE: {genre['name']} — {genre['description']}\n"
        f"VISUAL WORLD: {genre['visual_world_cue']}\n"
        "REALISTIC DOCUMENTARY RULES:\n"
        "- Present real, accurate, mind-blowing facts, history, science, and traditions in warm, engaging spoken Tamil!\n"
        "- NEVER insert unrelated salary/EMI/SIP finance examples — ALL motion_beat cards (question / comparison_chart / expense_meter / rule_reveal) MUST showcase real facts, dates, timelines, countries, speeds, or key takeaways from THIS topic!\n"
        "- Every visual_prompt MUST describe photorealistic 4K live-action cinema footage matching the topic's exact era and location.\n"
    )

    long_scenes: list[dict[str, Any]] = []
    meta_src: dict[str, Any] = {}

    if mode in ("long", "both"):
        if is_deep:
            # Full 3-Act 12-scene (~7-9 min) Realistic Documentary
            p1 = f"""Write ACT 1 (Hook, Mystery & Origins — Scenes 1 to 4, 70-90 spoken Tamil words EACH!) of a 8-minute realistic 4K documentary!
TOPIC: {story.title}
BRIEF: {story.summary}
{continuity}
{doc_rules}
{lang_guide}
{SCENE_SCHEMA_HELP}
Return ONLY valid JSON:
{{
  "character_bible": "{char_bible_default.replace(chr(34), "'")}",
  "youtube_title": "High-CTR fascinating Tamil documentary title{part_suffix} (max 92 chars)",
  "youtube_description": "Engaging 2-paragraph Tamil + English documentary overview",
  "tags": {json.dumps([t.lstrip('#') for t in genre.get('hashtags', '').split() if t][:6])},
  "thumbnail_headline": "Short punchy 4-5 word Tanglish/English curiosity hook (Latin ONLY!)",
  "thumbnail_left_badge": "REAL HISTORY",
  "thumbnail_right_badge": "{(f'PART {ep_num}' if part_suffix else 'EXPLAINED')}",
  "short_title": "{story.title[:70]} #Shorts",
  "episode_summary": "1-sentence topic summary",
  "scenes": [ ...EXACTLY 4 SCENES... ]
}}"""
            act1 = await _call_llm_json(p1, config)
            meta_src = act1
            s1 = act1.get("scenes") or []
            r1 = " ".join(str(s.get("caption_tanglish") or "")[:120] for s in s1[-2:])
            p2 = f"""Continue ACT 2 (Deep Dive, Surprising Facts & Global Comparisons — Scenes 5 to 8, 70-90 words EACH!) of the exact same documentary!
TOPIC: {story.title}
WHERE ACT 1 ENDED: {r1}
{doc_rules}
{lang_guide}
{SCENE_SCHEMA_HELP}
Return ONLY valid JSON: {{ "scenes": [ ...EXACTLY 4 SCENES (scene_number 5..8)... ] }}"""
            act2 = await _call_llm_json(p2, config)
            s2 = act2.get("scenes") or []
            r2 = " ".join(str(s.get("caption_tanglish") or "")[:120] for s in s2[-2:])
            p3 = f"""Finish ACT 3 (Hidden Meaning, Modern Legacy & Complete Inspiring Conclusion — Scenes 9 to 12, 70-90 words EACH!)!
TOPIC: {story.title}
WHERE ACT 2 ENDED: {r2}
{doc_rules}
{lang_guide}
{SCENE_SCHEMA_HELP}
Return ONLY valid JSON: {{ "scenes": [ ...EXACTLY 4 SCENES (scene_number 9..12)... ] }}"""
            act3 = await _call_llm_json(p3, config)
            long_scenes = list(s1) + list(s2) + list(act3.get("scenes") or [])
        else:
            # Focused 3.5-4.5 min documentary (EXACTLY 7 crisp scenes, 45-62 words each!)
            p_focus = f"""Write a crisp, fascinating 4-minute realistic Tamil documentary (EXACTLY 7 scenes, 45-62 words EACH!) with a complete arc from shocking hook to memorable conclusion!
TOPIC: {story.title}
BRIEF: {story.summary}
{continuity}
{doc_rules}
{lang_guide}
{SCENE_SCHEMA_HELP}
Return ONLY valid JSON:
{{
  "character_bible": "{char_bible_default.replace(chr(34), "'")}",
  "youtube_title": "High-CTR fascinating Tamil documentary title{part_suffix} (max 92 chars)",
  "youtube_description": "Engaging 2-paragraph Tamil + English documentary overview",
  "tags": {json.dumps([t.lstrip('#') for t in genre.get('hashtags', '').split() if t][:6])},
  "thumbnail_headline": "Short punchy 4-5 word Tanglish/English curiosity hook (Latin ONLY!)",
  "thumbnail_left_badge": "{genre['short_name'].upper()[:16]}",
  "thumbnail_right_badge": "{(f'PART {ep_num}' if part_suffix else 'FACTS')}",
  "short_title": "{story.title[:70]} #Shorts",
  "episode_summary": "1-sentence topic summary",
  "scenes": [ ...EXACTLY 7 SCENES... ]
}}"""
            meta_src = await _call_llm_json(p_focus, config)
            long_scenes = list(meta_src.get("scenes") or [])

    short_scenes: list[dict[str, Any]] = []
    if mode in ("short", "both"):
        sp = f"""Write a mind-blowing 52-second vertical Tamil Facts Short (EXACTLY 6 scenes, 16-22 words EACH!) about this exact topic with a crisp hook, key facts, and complete closer!
TOPIC: {story.title}
BRIEF: {story.summary}
{doc_rules}
{lang_guide}
{SCENE_SCHEMA_HELP}
Return ONLY valid JSON:
{{
  "character_bible": "{char_bible_default.replace(chr(34), "'")}",
  "youtube_title": "{story.title[:82]}",
  "thumbnail_headline": "Short punchy 4-6 word Tanglish/English hook (complete words ONLY, NEVER cut mid-word!)",
  "thumbnail_left_badge": "{genre['short_name'].upper()[:16]}",
  "thumbnail_right_badge": "FACTS",
  "short_title": "{story.title[:70]} #Shorts",
  "episode_summary": "Short documentary recap",
  "scenes": [ ...EXACTLY 6 SCENES... ]
}}"""
        try:
            sres = await _call_llm_json(sp, config)
            short_scenes = list(sres.get("scenes") or [])
            if not meta_src:
                meta_src = sres
        except Exception as exc:
            logger.warning("Dedicated documentary Short failed (%s); distilling from Long.", exc)
            if long_scenes:
                picks = [0, 1, max(0, len(long_scenes) // 2), max(0, len(long_scenes) - 2), len(long_scenes) - 1]
                short_scenes = [long_scenes[i] for i in dict.fromkeys(min(p, len(long_scenes) - 1) for p in picks)]

    if not long_scenes and short_scenes:
        long_scenes = list(short_scenes)

    return {
        "character_bible": str(meta_src.get("character_bible") or char_bible_default),
        "youtube_title": meta_src.get("youtube_title", story.title[:88]),
        "youtube_description": meta_src.get("youtube_description", story.summary or story.title),
        "tags": meta_src.get("tags", [t.lstrip("#") for t in genre.get("hashtags", "").split() if t] or ["QuantumFacts"]),
        "thumbnail_headline": meta_src.get("thumbnail_headline") or story.title,
        "thumbnail_left_badge": meta_src.get("thumbnail_left_badge", genre["short_name"].upper()[:16]),
        "thumbnail_right_badge": meta_src.get("thumbnail_right_badge", f"PART {ep_num}" if part_suffix else "EXPLAINED"),
        "short_title": meta_src.get("short_title", f"{story.title[:70]} #Shorts"),
        "episode_summary": meta_src.get("episode_summary", story.summary[:220]),
        "scenes": long_scenes,
        "short_scenes": short_scenes or long_scenes[:6],
    }


async def _generate_how_it_works_3d_storyboard(story: NewsStory, config: dict[str, Any]) -> dict[str, Any]:
    """
    Studio V13 Signature 'Zero-to-Build / What's Inside' 3D Cutaway Explainer Engine!
    Inspired by viral Tamil 3D engineering explainers (e.g. Borewell Truck 1,000ft Zero-to-Build,
    Concrete Mixer, Power Plant, Fridge/AC Cutaway, ₹500 Note Factory, Inside Human Body):
      - Curiosity Hook Question -> Test Naive Attempt (FAIL 'X') -> Add Real Engineering Part ('✓') ->
        Next Obstacle -> Add Next Part ('✓') -> Final Complete Working System Revealed!
      - Every scene carries a progressive `build_checklist` rendered as the signature top-left HUD,
        plus `spec_label`/`spec_value` (e.g. DEPTH: 1,000 FT) and `callout_badge` (e.g. UNLOCKED: DTH HAMMER)!
      - Pure 3D CGI cutaway visuals (`skip_motion_beat: True` so 3D cutaways stay 100% continuous!).
    """
    genre = get_genre(config.get("content_mode", "how_machines_build_3d"))
    lang_guide = _lang_instructions(config.get("language", "ta"))
    ep_fmt = get_effective_episode_format(genre["id"], config.get("episode_format", "auto_by_genre"))
    ep_num = int(config.get("episode_number") or 0)
    continuity = _format_series_continuity(config, genre)
    is_deep = ep_fmt == "deep_8_10m"
    mode = config.get("video_mode", "both")
    char_bible_default = str(config.get("series_character_bible") or genre.get("default_character_bible") or "")
    part_suffix = f" - Part {ep_num}" if (genre.get("is_series") and ep_num > 0) else ""

    build3d_schema = """
EACH SCENE OBJECT MUST CONTAIN:
- "scene_number": integer (1..N)
- "emotion": one of ["shocked_hook", "curious_question", "dramatic_twist", "excited_reveal", "wisdom_rule", "punchy_outro"]
- "sfx_cue": one of ["whoosh", "chime", "suspense_hit", "none"]
- "skip_motion_beat": true (ALWAYS true — keep full-screen 3D cutaway visuals uninterrupted with our top-left Build Checklist HUD!)
- "narration": crisp, energetic conversational spoken Tamil (Colloquial Tamil + natural English engineering terms like 'Drill Pipe', 'Compressor', 'Turbine', 'Valve', 'Membrane'). Complete sentences ONLY!
- "caption_tanglish": exact clean readable Latin/Tanglish + numbers matching narration (ZERO Tamil script!).
- "build_checklist": array of 4 to 6 core engineering/science component objects tracking progress across the video!
    Example: [
      {"label": "Drill Pipe", "state": "done"},
      {"label": "Casing Pipe", "state": "done"},
      {"label": "DTH Hammer", "state": "pending"},
      {"label": "Compressor", "state": "pending"},
      {"label": "Tungsten Bit", "state": "pending"}
    ]
    RULES FOR build_checklist:
    * Use the SAME 4-6 component labels across ALL scenes so viewers watch them progressively unlock from "pending" -> "done"!
    * On a scene where a naive attempt FAILS, you may temporarily mark the current obstacle item as "failed" (red X) OR show the failure in callout_badge ("FAIL: BIT SNAPPED!", callout_status="fail"), then flip the real solution to "done" (green check) in the next scene!
    * In the FINAL scene, ALL checklist items MUST be "done"!
    * Labels MUST be short English/Tanglish (<= 22 chars, Latin ONLY — ZERO Tamil Unicode!).
- "spec_label": short uppercase top-right telemetry label (<= 22 chars Latin ONLY, e.g. "DEPTH", "PRESSURE", "TEMP", "STAGE 3")
- "spec_value": short punchy metric (<= 20 chars Latin ONLY, e.g. "1,000 FT", "60 BAR", "1,500 C", "100% READY")
- "callout_badge": short 2-4 word status badge (<= 26 chars Latin ONLY, e.g. "FAIL: SOIL COLLAPSED", "UNLOCKED: DTH HAMMER", "ALL 6 PARTS READY")
- "callout_status": one of ["fail", "unlock", "info"]
- "visual_prompt_1": ULTRA-SPECIFIC 3D CGI Blender cutaway scene description (bright daylight or clean studio lighting, sliced geological soil/rock cross-section or transparent half-cut machine/organ shell, cobalt-blue/yellow/brushed-steel parts, ZERO text/labels inside image, ZERO talking heads!).
- "visual_prompt_2": Tight 3D CGI mechanical/biological MACRO CLOSE-UP zooming directly into the active part being explained in this scene (e.g. rotating tungsten carbide buttons shattering granite rock, copper cooling coils, opening heart valve).
- "stock_query_1": 3-word English topic query (backup only).
- "stock_query_2": 3-word English detail query (backup only).
"""

    build3d_rules = (
        f"GENRE: {genre['name']} — {genre['description']}\n"
        f"VISUAL WORLD: {genre['visual_world_cue']}\n"
        "ZERO-TO-BUILD / WHAT'S INSIDE 3D EXPLAINER RULES:\n"
        "- Open Scene 1 with a super-relatable curiosity hook question ('Can a giant household drill dig a 1,000 ft borewell? Let's build one from ZERO!' / 'What is hiding inside...?').\n"
        "- Follow the addictive PROBLEM -> TEST -> FAILURE ('X') -> ADD REAL ENGINEERING PART ('✓') -> NEXT OBSTACLE -> FINAL COMPLETE WORKING SYSTEM progression!\n"
        "- Explain REAL accurate engineering/science physics in super simple, enthusiastic spoken Tamil that a 12-year-old AND an engineer both love.\n"
        "- NEVER invent unrelated salary/finance/EMI/SIP examples! Keep 100% focused on the machine/object/process/organ being built or sliced open.\n"
        "- Every visual_prompt MUST describe clean 3D CGI cutaway cross-sections or exploded mechanical/scientific macro views — NEVER talking people or random portraits!\n"
    )

    long_scenes: list[dict[str, Any]] = []
    meta_src: dict[str, Any] = {}

    if mode in ("long", "both"):
        if is_deep:
            p1 = f"""Write ACT 1 (Hook Question, First Naive Test Failure & First 2 Components — Scenes 1 to 4, 65-85 spoken Tamil words EACH!) of an 8-minute 3D Cutaway Zero-to-Build Tamil explainer!
TOPIC: {story.title}
BRIEF: {story.summary}
{continuity}
{build3d_rules}
{lang_guide}
{build3d_schema}
Return ONLY valid JSON:
{{
  "character_bible": "{char_bible_default.replace(chr(34), "'")}",
  "youtube_title": "Viral curiosity-hook Tamil 3D Build / What's Inside title{part_suffix} (max 92 chars)",
  "youtube_description": "Engaging 2-paragraph Tamil + English engineering explainer description",
  "tags": {json.dumps([t.lstrip('#') for t in genre.get('hashtags', '').split() if t][:6])},
  "thumbnail_headline": "Short punchy 4-5 word Tanglish/English curiosity hook (Latin ONLY!)",
  "thumbnail_left_badge": "WHAT'S INSIDE",
  "thumbnail_right_badge": "{(f'3D BUILD PT {ep_num}' if part_suffix else '3D CUTAWAY')}",
  "short_title": "{story.title[:70]} #Shorts",
  "episode_summary": "1-sentence engineering build summary",
  "scenes": [ ...EXACTLY 4 SCENES (scene_number 1..4)... ]
}}"""
            act1 = await _call_llm_json(p1, config)
            meta_src = act1
            s1 = act1.get("scenes") or []
            chk_ref = json.dumps((s1[-1].get("build_checklist") if s1 else []), ensure_ascii=False)
            r1 = " ".join(str(s.get("caption_tanglish") or "")[:120] for s in s1[-2:])
            p2 = f"""Continue ACT 2 (Harder Physical Obstacles, Mid-Build Failures & Unlocking Core Engineering Parts — Scenes 5 to 8, 65-85 words EACH!) of the exact same 3D Cutaway build!
TOPIC: {story.title}
WHERE ACT 1 ENDED: {r1}
KEEP EXACT SAME CHECKLIST LABELS AND ADVANCE PROGRESS FROM: {chk_ref}
{build3d_rules}
{lang_guide}
{build3d_schema}
Return ONLY valid JSON: {{ "scenes": [ ...EXACTLY 4 SCENES (scene_number 5..8)... ] }}"""
            act2 = await _call_llm_json(p2, config)
            s2 = act2.get("scenes") or []
            chk_ref2 = json.dumps((s2[-1].get("build_checklist") if s2 else []), ensure_ascii=False)
            r2 = " ".join(str(s.get("caption_tanglish") or "")[:120] for s in s2[-2:])
            p3 = f"""Finish ACT 3 (Final Breakthrough Component, Full 3D System Working Together & Mind-Blowing Conclusion — Scenes 9 to 12, 65-85 words EACH!)!
TOPIC: {story.title}
WHERE ACT 2 ENDED: {r2}
ADVANCE CHECKLIST SO ALL ITEMS ARE "done" BY SCENE 12 (previous state: {chk_ref2})
{build3d_rules}
{lang_guide}
{build3d_schema}
Return ONLY valid JSON: {{ "scenes": [ ...EXACTLY 4 SCENES (scene_number 9..12)... ] }}"""
            act3 = await _call_llm_json(p3, config)
            long_scenes = list(s1) + list(s2) + list(act3.get("scenes") or [])
        else:
            p_focus = f"""Write a super-tight, viral 4-minute 3D Cutaway Zero-to-Build Tamil explainer (EXACTLY 8 scenes, 45-62 spoken Tamil words EACH!) from curiosity hook -> naive failure -> component-by-component build unlocks -> complete working machine/system finale!
TOPIC: {story.title}
BRIEF: {story.summary}
{continuity}
{build3d_rules}
{lang_guide}
{build3d_schema}
Return ONLY valid JSON:
{{
  "character_bible": "{char_bible_default.replace(chr(34), "'")}",
  "youtube_title": "Viral curiosity-hook Tamil 3D Build / What's Inside title{part_suffix} (max 92 chars)",
  "youtube_description": "Engaging 2-paragraph Tamil + English engineering explainer description",
  "tags": {json.dumps([t.lstrip('#') for t in genre.get('hashtags', '').split() if t][:6])},
  "thumbnail_headline": "Short punchy 4-5 word Tanglish/English curiosity hook (Latin ONLY!)",
  "thumbnail_left_badge": "WHAT'S INSIDE",
  "thumbnail_right_badge": "{(f'3D BUILD PT {ep_num}' if part_suffix else '3D CUTAWAY')}",
  "short_title": "{story.title[:70]} #Shorts",
  "episode_summary": "1-sentence engineering build summary",
  "scenes": [ ...EXACTLY 8 SCENES (scene_number 1..8)... ]
}}"""
            meta_src = await _call_llm_json(p_focus, config)
            long_scenes = list(meta_src.get("scenes") or [])

    short_scenes: list[dict[str, Any]] = []
    if mode in ("short", "both"):
        sp = f"""Write a viral, fast-paced 55-second vertical 9:16 3D Cutaway Zero-to-Build Tamil Short (EXACTLY 6 scenes, 16-22 spoken Tamil words EACH!) matching the viral Borewell-build style:
Scene 1: Curiosity Hook Question + initial checklist ('pending').
Scenes 2-5: Fast Problem -> Fail ('X') -> Unlock real 3D component ('done') progression!
Scene 6: Complete working 3D system with ALL checklist items 'done' + crisp closer!
TOPIC: {story.title}
BRIEF: {story.summary}
{build3d_rules}
{lang_guide}
{build3d_schema}
Return ONLY valid JSON:
{{
  "character_bible": "{char_bible_default.replace(chr(34), "'")}",
  "youtube_title": "{story.title[:82]}",
  "thumbnail_headline": "Short punchy 4-5 word Tanglish/English hook (complete words ONLY!)",
  "thumbnail_left_badge": "3D CUTAWAY",
  "thumbnail_right_badge": "ZERO TO BUILD",
  "short_title": "{story.title[:70]} #Shorts",
  "episode_summary": "Short 3D cutaway build recap",
  "scenes": [ ...EXACTLY 6 SCENES (scene_number 1..6)... ]
}}"""
        try:
            sres = await _call_llm_json(sp, config)
            short_scenes = list(sres.get("scenes") or [])
            if not meta_src:
                meta_src = sres
        except Exception as exc:
            logger.warning("Dedicated 3D cutaway Short failed (%s); distilling from Long.", exc)
            if long_scenes:
                picks = [0, 1, max(0, len(long_scenes) // 3), max(0, (len(long_scenes) * 2) // 3), max(0, len(long_scenes) - 2), len(long_scenes) - 1]
                short_scenes = [long_scenes[i] for i in dict.fromkeys(min(p, len(long_scenes) - 1) for p in picks)]

    if not long_scenes and short_scenes:
        long_scenes = list(short_scenes)

    return {
        "character_bible": str(meta_src.get("character_bible") or char_bible_default),
        "youtube_title": meta_src.get("youtube_title", story.title[:88]),
        "youtube_description": meta_src.get("youtube_description", story.summary or story.title),
        "tags": meta_src.get("tags", [t.lstrip("#") for t in genre.get("hashtags", "").split() if t] or ["QuantumFacts"]),
        "thumbnail_headline": meta_src.get("thumbnail_headline") or story.title,
        "thumbnail_left_badge": meta_src.get("thumbnail_left_badge", "WHAT'S INSIDE"),
        "thumbnail_right_badge": meta_src.get("thumbnail_right_badge", f"PART {ep_num}" if part_suffix else "3D BUILD"),
        "short_title": meta_src.get("short_title", f"{story.title[:70]} #Shorts"),
        "episode_summary": meta_src.get("episode_summary", story.summary[:220]),
        "scenes": long_scenes,
        "short_scenes": short_scenes or long_scenes[:6],
    }


def _genre_fallback_storyboard(story: NewsStory, config: dict[str, Any]) -> dict[str, Any]:
    """Genre-aware emergency fallback so 3D explainers & documentaries NEVER fall back to Dubai finance!"""
    content_mode = config.get("content_mode", "how_machines_build_3d")
    genre = get_genre(content_mode)
    ep_num = int(config.get("episode_number") or 1)
    char_bible = str(config.get("series_character_bible") or genre.get("default_character_bible") or "")

    if genre["pipeline_kind"] == "how_it_works_3d":
        scenes = [
            {
                "scene_number": 1,
                "emotion": "shocked_hook",
                "sfx_cue": "whoosh",
                "skip_motion_beat": True,
                "narration": "ஒரு சாதாரண பெரிய டிரில்லிங் மெஷினை வச்சு ஆயிரம் அடி ஆழத்துக்கு போர் போட முடியுமா? வாங்க ஜீரோல இருந்து ஒரு போர் வண்டியை நாமளே பில்ட் பண்ணிப் பார்க்கலாம்!",
                "caption_tanglish": "Oru saadhaara periya drilling machine vachu 1,000 adi bore poda mudiyuma? Vaanga Zero-la irundhu oru bore vandi build panni paarkkalaam!",
                "build_checklist": [
                    {"label": "Drill Pipe", "state": "pending"},
                    {"label": "Casing Pipe", "state": "pending"},
                    {"label": "DTH Hammer", "state": "pending"},
                    {"label": "Tungsten Bit", "state": "pending"},
                ],
                "spec_label": "TARGET DEPTH",
                "spec_value": "1,000 FT",
                "callout_badge": "ZERO TO BUILD",
                "callout_status": "info",
                "visual_prompt_1": "Bright daylight South Indian residential yard 3D CGI cutaway showing a cordless drill beside deep vertical underground soil strata cross-section",
                "visual_prompt_2": "Close-up 3D CGI cutaway of layered sandy clay topsoil above dark brown earth and solid grey granite bedrock",
                "stock_query_1": "geological soil rock layers",
                "stock_query_2": "industrial drill steel machinery",
            },
            {
                "scene_number": 2,
                "emotion": "dramatic_twist",
                "sfx_cue": "suspense_hit",
                "skip_motion_beat": True,
                "narration": "முதல்ல மணலும் களிமண்ணும் இருக்குற பகுதியில வெறும் பைப்ப இறக்கினா பக்கவாட்டு மண் இடிஞ்சு விழுந்துடும்! அதனால சுழலுற ஸ்டீல் டிரில் பைப்பும் நீல கலர் கேசிங் பைப்பும் சேர்க்கிறோம்!",
                "caption_tanglish": "Mudhalla manalum kalimannum irukkura pagudhiyila verum pipe irakkina man idinju vizhundhudum! Adhanaala steel Drill Pipe-um blue Casing Pipe-um serkkirom!",
                "build_checklist": [
                    {"label": "Drill Pipe", "state": "done"},
                    {"label": "Casing Pipe", "state": "done"},
                    {"label": "DTH Hammer", "state": "pending"},
                    {"label": "Tungsten Bit", "state": "pending"},
                ],
                "spec_label": "DEPTH REACHED",
                "spec_value": "120 FT",
                "callout_badge": "UNLOCKED: CASING PIPE",
                "callout_status": "unlock",
                "visual_prompt_1": "Vertical 3D CGI subsurface geological cutaway of a bright cobalt-blue casing pipe lining a borehole shaft through sandy tan clay soil with threaded steel drill pipe spinning inside",
                "visual_prompt_2": "Macro 3D cutaway close-up of cobalt-blue rotary head driving heavy steel drill pipe joints cleanly downward",
                "stock_query_1": "blue steel industrial pipe",
                "stock_query_2": "heavy drilling rig engineering",
            },
            {
                "scene_number": 3,
                "emotion": "excited_reveal",
                "sfx_cue": "chime",
                "skip_motion_beat": True,
                "narration": "கீழே கடினமான கிரானைட் பாறை வந்ததும் சாதாரண பிட் உடைஞ்சுடும்! இப்போ ஹை பிரஷர் ஏர் கம்ப்ரஸர், டிடிஎச் ஹேமர், மற்றும் டங்ஸ்டன் கார்பைட் பற்கள் சேர்த்தா பாறையைத் தூளாக்கி ஆயிரம் அடியில தண்ணி எடுக்கும்!",
                "caption_tanglish": "Keezhe kadinamaana granite paarai vandhadhum normal bit odainjudum! Ippo Air Compressor, DTH Hammer & Tungsten Carbide teeth serthaa paaraiyai thoolaakki 1,000 adiyila thanni edukum!",
                "build_checklist": [
                    {"label": "Drill Pipe", "state": "done"},
                    {"label": "Casing Pipe", "state": "done"},
                    {"label": "DTH Hammer", "state": "done"},
                    {"label": "Tungsten Bit", "state": "done"},
                ],
                "spec_label": "BUILD COMPLETE",
                "spec_value": "1,000 FT OK",
                "callout_badge": "ALL 4 PARTS READY",
                "callout_status": "unlock",
                "visual_prompt_1": "Exploded 3D CGI cross-section inside speckled grey granite bedrock showing a steel DTH pneumatic hammer cylinder pounding a heavy tungsten carbide button drill bit with shockwave dust rings",
                "visual_prompt_2": "Full sunlit 3D CGI isometric view of a complete yellow and blue South Indian borewell drilling truck pumping crystal-clear underground water cleanly to the surface",
                "stock_query_1": "granite rock mining drill",
                "stock_query_2": "heavy yellow engineering truck",
            },
        ]
        return _clean_storyboard(
            {
                "character_bible": char_bible,
                "youtube_title": story.title[:88],
                "youtube_description": f"{story.title}\n\n{story.summary[:400]}",
                "tags": ["WhatsInsideTamil", "3DExplainerTamil", "EngineeringTamil", "QuantumFacts"],
                "thumbnail_headline": story.title[:38],
                "thumbnail_left_badge": "WHAT'S INSIDE",
                "thumbnail_right_badge": "3D BUILD",
                "short_title": f"{story.title[:70]} #Shorts",
                "episode_summary": story.summary[:220],
                "scenes": scenes,
                "short_scenes": scenes,
            },
            story,
        )

    if genre["pipeline_kind"] == "comedy_skit":
        scenes = [
            {
                "scene_number": 1,
                "speaker": "Constable Velu",
                "speaker_voice_role": "authority_male",
                "emotion": "shocked_hook",
                "sfx_cue": "gavel",
                "skip_motion_beat": True,
                "narration": "ஐயா நீதிபதி அவர்களே! இந்த ஆளு நகைக் கடையில திருடின செயினை அதே கடையில அடகு வைக்கப் போய் மாட்டிக்கிட்டான்!",
                "caption_tanglish": "Ayya Judge avargale! Indha aalu nagai kadaiyila thirudina chain-a adhe kadaiyila adagu vaikka poi maattikkittan!",
                "visual_prompt_1": f"Warm wood-paneled Tamil Nadu courtroom, {char_bible} Constable Velu gesturing dramatically toward accused Mani standing in witness box",
                "visual_prompt_2": f"Close-up reaction of Judge Sundaram raising one eyebrow in disbelief behind the carved wooden bench with wooden gavel",
                "stock_query_1": "courtroom wooden gavel",
                "stock_query_2": "courthouse interior hall",
            },
            {
                "scene_number": 2,
                "speaker": "Accused Mani",
                "speaker_voice_role": "cheeky_male",
                "emotion": "curious_question",
                "sfx_cue": "rimshot",
                "skip_motion_beat": True,
                "narration": "ஐயா இது திருட்டே இல்ல! எடுத்த பொருளை எடுத்த இடத்துலயே திருப்பிக் கொண்டு போய் வச்சா அதுக்குப் பேரு நேர்மை தானே ஐயா?",
                "caption_tanglish": "Ayya idhu thirutte illa! Edutha porula edutha idathulaye thiruppi kondu poi vacha adhukku peru nermai thaane Ayya?",
                "visual_prompt_1": f"Close-up of Accused Mani in courtroom witness box spreading both hands earnestly with innocent comedic expression",
                "visual_prompt_2": f"Lawyer Meena in black advocate coat blinking in stunned silence holding a blank case folder",
                "stock_query_1": "courtroom judge bench",
                "stock_query_2": "vintage courthouse wood",
            },
            {
                "scene_number": 3,
                "speaker": "Judge Sundaram",
                "speaker_voice_role": "elder_male",
                "emotion": "dramatic_twist",
                "sfx_cue": "gavel",
                "skip_motion_beat": True,
                "narration": "பலே அறிவாளி! உனக்கு அரசாங்கமே கைக்கும் காலுக்கும் இலவசமா தங்கச் செயின் மாதிரி விலங்கு போட்டு, பத்து வருஷம் இலவச சாப்பாடு கொடுக்கும்! அடுத்த பாகத்துல சந்திக்கலாம்!",
                "caption_tanglish": "Bale arivaali! Unakku arasaangame kaikkum kaalukkum ilavasama vilangu pottu 10 varusham free saappaadu kodukkum! Part 2-la sandhikkalaam!",
                "visual_prompt_1": f"Dramatic cinematic medium shot of Judge Sundaram smiling mischievously banging the wooden gavel on the courtroom desk",
                "visual_prompt_2": f"Hilarious shocked jaw-drop close-up of Accused Mani as Constable Velu grins proudly beside him in the sunlit courtroom",
                "stock_query_1": "wooden gavel court verdict",
                "stock_query_2": "indian courthouse architecture",
            },
        ]
        return _clean_storyboard(
            {
                "character_bible": char_bible,
                "youtube_title": f"{story.title[:82]}",
                "youtube_description": f"{story.title}\n\n{story.summary[:400]}",
                "tags": ["TamilCourtComedy", "TamilComedy", "SiledaiJokes", "QuantumFacts"],
                "thumbnail_headline": f"UNEXPECTED THEERPPU PART {ep_num}!",
                "thumbnail_left_badge": "COURT COMEDY",
                "thumbnail_right_badge": f"PART {ep_num}",
                "short_title": f"{story.title[:70]} #Shorts",
                "episode_summary": story.summary[:220],
                "scenes": scenes,
                "short_scenes": scenes,
            },
            story,
        )

    if genre["id"] == "christmas_stories":
        scenes = [
            {
                "scene_number": 1,
                "speaker": "Narrator",
                "speaker_voice_role": "warm_female",
                "emotion": "pov_emotional",
                "sfx_cue": "chime",
                "skip_motion_beat": True,
                "narration": "டிசம்பர் இருபத்தி நாலாம் தேதி நள்ளிரவு... மழை தூறிக்கிட்டிருந்த அந்தத் தெருவுல ஜோசப் பேக்கரியில ஒரே ஒரு கிறிஸ்துமஸ் கேக் மட்டும் மிச்சம் இருந்தது!",
                "caption_tanglish": "December 24 nalliravu... mazhai thoorikkittirundha andha theruvula Joseph bakery-la ore oru Christmas cake mattum micham irundhadhu!",
                "visual_prompt_1": f"Warm magical rainy December evening South Indian bakery storefront glowing with golden fairy lights and hanging paper Christmas star, {char_bible}",
                "visual_prompt_2": f"Close-up of young boy Samuel in red knit sweater peering warmly through misty glass window at a golden festive cake",
                "stock_query_1": "christmas lights evening glow",
                "stock_query_2": "warm bakery candles festive",
            },
            {
                "scene_number": 2,
                "speaker": "Joseph",
                "speaker_voice_role": "elder_male",
                "emotion": "pov_emotional",
                "sfx_cue": "chime",
                "skip_motion_beat": True,
                "narration": "வாப்பா தம்பி... மழையில ஏன் நிக்கிற? இந்த முழு கிறிஸ்துமஸ் கேக்கையும் அம்மாவுக்குக் கொண்டு போ! பகிர்ந்து கொடுக்குறதுல தான் உண்மையான கிறிஸ்துமஸ் சந்தோஷம் இருக்கு!",
                "caption_tanglish": "Vaappa thambi... mazhaiyila yen nikkira? Indha muzhu Christmas cake-aiyum ammaavukku kondu po! Pagirndhu kodukkuradhula thaan unmaiyaana Christmas sandhosham irukku!",
                "visual_prompt_1": f"Heartwarming cinematic shot of kind baker Joseph smiling gently handing a ribbon-tied box to joyful young boy Samuel under glowing golden star lights",
                "visual_prompt_2": f"Warm family table bathed in candlelight with glowing paper Christmas star twinkling outside the evening window",
                "stock_query_1": "christmas star night lights",
                "stock_query_2": "festive candles celebration warm",
            },
        ]
        return _clean_storyboard(
            {
                "character_bible": char_bible,
                "youtube_title": f"{story.title[:82]}",
                "youtube_description": f"{story.title}\n\n{story.summary[:400]}",
                "tags": ["TamilChristmasStory", "ChristmasMiracle", "TamilStory", "QuantumFacts"],
                "thumbnail_headline": f"CHRISTMAS MIRACLE PART {ep_num}!",
                "thumbnail_left_badge": "CHRISTMAS STORY",
                "thumbnail_right_badge": f"PART {ep_num}",
                "short_title": f"{story.title[:70]} #Shorts",
                "episode_summary": story.summary[:220],
                "scenes": scenes,
                "short_scenes": scenes,
            },
            story,
        )

    if genre["pipeline_kind"] == "documentary_info" and content_mode != "pov_life_finance":
        scenes = [
            {
                "scene_number": 1,
                "emotion": "shocked_hook",
                "narration": f"{story.title} — இதைப் பத்தி நிறைய பேருக்குத் தெரியாத ஆச்சரியமான உண்மைகளை இப்போ பார்க்கலாம்!",
                "caption_tanglish": f"{story.title[:65]} — idha pathi neraiya perukku theriyaadha unmaigalai ippo paarkkalaam!",
                "visual_prompt_1": f"{genre['visual_world_cue']}, breathtaking cinematic establishing shot for {story.title}",
                "visual_prompt_2": f"Detailed realistic cinema close-up illustrating {story.summary[:160]}",
                "motion_beat": {
                    "kind": "question",
                    "subtitle": genre["short_name"].upper(),
                    "question_text": story.title[:68],
                },
                "stock_query_1": "christmas lights cathedral night" if "christmas" in content_mode else "historic architecture sunlight",
                "stock_query_2": "winter starry night sky" if "christmas" in content_mode else "science earth space",
            },
            {
                "scene_number": 2,
                "emotion": "wisdom_rule",
                "narration": "வரலாறும் அறிவியலும் சேரும்போது தான் ஒரு பாரம்பரியத்தோட உண்மையான அழகு நமக்குப் புரியும்! உங்களுக்குப் பிடிச்ச விஷயத்தை கமெண்ட்ல சொல்லுங்க!",
                "caption_tanglish": "Varalaarum ariviyalum serumbodhu thaan oru paarambariyathoda unmaiyaana azhagu namakku puriyum! Comment-la sollunga!",
                "visual_prompt_1": f"Warm uplifting realistic documentary closing vista matching {genre['visual_world_cue']}",
                "visual_prompt_2": f"Golden hour panoramic cinema wide shot celebrating heritage, wonder, and discovery",
                "motion_beat": {
                    "kind": "rule_reveal",
                    "rule_tag": "KEY TAKEAWAY",
                    "title": story.title[:42],
                    "rule_detail": story.summary[:82],
                },
                "stock_query_1": "festive lights celebration" if "christmas" in content_mode else "sunrise mountain landscape",
                "stock_query_2": "candles night warm glow" if "christmas" in content_mode else "city night lights",
            },
        ]
        return _clean_storyboard(
            {
                "character_bible": char_bible,
                "youtube_title": story.title[:88],
                "youtube_description": f"{story.title}\n\n{story.summary[:400]}",
                "tags": [t.lstrip("#") for t in genre.get("hashtags", "").split() if t] or ["QuantumFacts"],
                "thumbnail_headline": story.title[:36],
                "thumbnail_left_badge": genre["short_name"].upper()[:16],
                "thumbnail_right_badge": "EXPLAINED",
                "short_title": f"{story.title[:70]} #Shorts",
                "episode_summary": story.summary[:220],
                "scenes": scenes,
                "short_scenes": scenes,
            },
            story,
        )

    return _fallback_storyboard(story, config)


async def generate_storyboard(story: NewsStory, config: dict[str, Any]) -> dict[str, Any]:
    mode = config.get("video_mode", "both")
    content_mode = config.get("content_mode", "how_machines_build_3d")
    genre = get_genre(content_mode)
    pipeline_kind = genre.get("pipeline_kind", "pov_narrative")
    try:
        if pipeline_kind == "how_it_works_3d":
            logger.info("Generating 3D CUTAWAY ZERO-TO-BUILD / WHAT'S INSIDE explainer storyboard (%s)...", genre["name"])
            sb = await _generate_how_it_works_3d_storyboard(story, config)
            return _clean_storyboard(sb, story)

        if pipeline_kind == "comedy_skit":
            logger.info("Generating realistic multi-speaker TAMIL COMEDY SERIES screenplay (%s)...", genre["name"])
            sb = await _generate_comedy_skit_storyboard(story, config)
            return _clean_storyboard(sb, story)

        if pipeline_kind == "story_drama":
            logger.info("Generating realistic multi-speaker CINEMA STORY DRAMA screenplay (%s)...", genre["name"])
            sb = await _generate_story_drama_storyboard(story, config)
            return _clean_storyboard(sb, story)

        if pipeline_kind == "documentary_info":
            logger.info("Generating realistic 4K DOCUMENTARY / INFO storyboard (%s)...", genre["name"])
            sb = await _generate_documentary_info_storyboard(story, config)
            return _clean_storyboard(sb, story)

        # Default Flagship POV Life & Finance 3-Act Engine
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
                    picks = [0, 2, 5, 6, 10, len(all_sc) - 1]
                    sb["short_scenes"] = [all_sc[i] for i in dict.fromkeys(min(p, len(all_sc) - 1) for p in picks) if all_sc]
            return _clean_storyboard(sb, story)
        else:
            logger.info("Generating complete 6-scene multi-beat POV Short storyboard...")
            short_sb = await _generate_short_story(story, config)
            short_sb["short_scenes"] = short_sb.get("scenes", [])
            return _clean_storyboard(short_sb, story)
    except Exception as exc:
        logger.warning("LLM storyboard generation failed for '%s' (%s); using genre-matched fallback.", content_mode, exc)
        return _genre_fallback_storyboard(story, config)
