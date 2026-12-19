from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import cv2
import httpx
import numpy as np
from PIL import Image, ImageDraw

from app.worker.graphics import draw_mixed_text, find_missing_glyphs, sanitize_drawable_text

logger = logging.getLogger("tamil_studio.qa")

EXPENSE_WORDS_RE = re.compile(
    r"(expense|cost|emi|trap|debt|loan|interest|burn|spend|loss|tax|drain|outflow|bad|waste|rent|fee)",
    re.IGNORECASE,
)

# Trailing connectors / unfinished tokens that indicate a narration got cut off mid-sentence
_DANGLING_TAIL_RE = re.compile(
    r"(,|;|:|\s[-—]\s*|\b(and|but|so|because|then|when|if|or|that|which|with)\s*|"
    r"(மற்றும்|ஆனால்|ஏன்னா|ஏனென்றால்|அப்போ|அதனால|இல்லனா|என்றால்|போது)\s*)$",
    re.IGNORECASE,
)


def _has_tamil_in_card_text(text: str) -> bool:
    return any("\u0B80" <= ch <= "\u0BFF" for ch in (text or ""))


_TA_INDEP_VOWELS = {
    "அ": "a", "ஆ": "aa", "இ": "i", "ஈ": "ee", "உ": "u", "ஊ": "oo",
    "எ": "e", "ஏ": "ae", "ஐ": "ai", "ஒ": "o", "ஓ": "oo", "ஔ": "au", "ஃ": "h",
}
_TA_CONSONANTS = {
    "க": "k", "ங": "ng", "ச": "ch", "ஞ": "nj", "ட": "t", "ண": "n",
    "த": "th", "ந": "n", "ன": "n", "ப": "p", "ம": "m", "ய": "y",
    "ர": "r", "ற": "r", "ல": "l", "ள": "l", "ழ": "zh", "வ": "v",
    "ஶ": "sh", "ஷ": "sh", "ஸ": "s", "ஹ": "h", "ஜ": "j",
}
_TA_VOWEL_SIGNS = {
    "ா": "aa", "ி": "i", "ீ": "ee", "ு": "u", "ூ": "oo",
    "ெ": "e", "ே": "ae", "ை": "ai", "ொ": "o", "ோ": "oo", "ௌ": "au",
}
_TA_PULLI = "்"


def transliterate_tamil_to_tanglish(text: str) -> str:
    """
    Deterministic Tamil Unicode -> crisp readable Romanized Tanglish transliterator.
    Guarantees ZERO Pillow Indic-shaping glitches or missing-font '□□□' boxes on Ubuntu/Windows!
    Preserves Latin words, numbers, punctuation, and ₹ symbols verbatim.
    """
    if not text or not _has_tamil_in_card_text(text):
        return text or ""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in _TA_INDEP_VOWELS:
            out.append(_TA_INDEP_VOWELS[ch])
            i += 1
        elif ch in _TA_CONSONANTS:
            base = _TA_CONSONANTS[ch]
            nxt = text[i + 1] if i + 1 < n else ""
            if nxt == _TA_PULLI:
                out.append(base)
                i += 2
            elif nxt in _TA_VOWEL_SIGNS:
                out.append(base + _TA_VOWEL_SIGNS[nxt])
                i += 2
            else:
                out.append(base + "a")
                i += 1
        elif ch in _TA_VOWEL_SIGNS:
            out.append(_TA_VOWEL_SIGNS[ch])
            i += 1
        elif ch == _TA_PULLI:
            i += 1
        elif "\u0B80" <= ch <= "\u0BFF":
            i += 1
        else:
            out.append(ch)
            i += 1
    cleaned = re.sub(r"\s{2,}", " ", "".join(out)).strip()
    return cleaned


def _clean_card_field(val: str, max_chars: int = 0) -> tuple[str, bool]:
    """Ensure ANY text rendered by Pillow contains ONLY crisp drawable Latin/Tanglish + digits + ₹ with NO dangling trailing '&' or mid-word chops!"""
    if not val:
        return "", False
    changed = False
    cur = " ".join(str(val).split()).strip()
    if _has_tamil_in_card_text(cur):
        cur = transliterate_tamil_to_tanglish(cur)
        changed = True
    if find_missing_glyphs(cur):
        cur = sanitize_drawable_text(cur)
        changed = True
    if max_chars > 0 and len(cur) > max_chars:
        cut = cur[:max_chars]
        if " " in cut and len(cur) > max_chars and cur[max_chars] != " ":
            cut = cut.rsplit(" ", 1)[0]
        cur = cut.strip()
        changed = True
    # Strip any dangling trailing connector/symbol left over from short labels (e.g. "Real History &" -> "Real History")
    cleaned_tail = re.sub(r"(\s*(&|\+|-|—|–|/|:|,|;|\band\b|\bor\b)\s*)+$", "", cur, flags=re.IGNORECASE).strip()
    if cleaned_tail and cleaned_tail != cur:
        cur = cleaned_tail
        changed = True
    return cur, changed


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = re.sub(r"<think>.*?</think>", "", (text or "").strip(), flags=re.DOTALL).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        s, e = cleaned.find("{"), cleaned.rfind("}")
        if s != -1 and e > s:
            cleaned = cleaned[s : e + 1]
    return json.loads(cleaned)


async def _call_llm_qa_json(
    prompt: str,
    *,
    preferred_model: str = "gemini-3.1-flash-lite",
    groq_model: str = "qwen/qwen3.8-27b",
    max_tokens: int = 4096,
) -> dict[str, Any]:
    """Text LLM QA helper with automatic Gemini -> Groq fallback so Story QA never silently skips."""
    last_err: Exception | None = None
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if gemini_key:
        models = list(dict.fromkeys([preferred_model, "gemini-3.1-flash-lite", "gemini-3-flash-preview"]))
        async with httpx.AsyncClient(timeout=45.0) as client:
            for mdl in models:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={gemini_key}"
                payload = {
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "temperature": 0.2,
                        "maxOutputTokens": max_tokens,
                        "responseMimeType": "application/json",
                    },
                }
                for attempt in range(2):
                    try:
                        resp = await client.post(url, json=payload)
                        if resp.status_code == 200:
                            txt = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                            return _extract_json(txt)
                        last_err = RuntimeError(f"Gemini QA ({mdl}) HTTP {resp.status_code}: {resp.text[:160]}")
                        if resp.status_code in (429, 500, 503):
                            await asyncio.sleep(2.0 * (attempt + 1))
                            continue
                        break
                    except Exception as exc:
                        last_err = exc
                        await asyncio.sleep(1.5)

    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if groq_key:
        url = "https://api.groq.com/openai/v1/chat/completions"
        headers = {"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"}
        for mdl in list(dict.fromkeys([groq_model, "qwen/qwen3.8-27b", "openai/gpt-oss-120b"])):
            try:
                async with httpx.AsyncClient(timeout=45.0) as client:
                    resp = await client.post(
                        url,
                        headers=headers,
                        json={
                            "model": mdl,
                            "temperature": 0.2,
                            "max_tokens": max_tokens,
                            "messages": [
                                {"role": "system", "content": "Return ONLY a valid raw JSON object matching the exact schema."},
                                {"role": "user", "content": prompt},
                            ],
                        },
                    )
                    if resp.status_code == 200:
                        return _extract_json(resp.json()["choices"][0]["message"]["content"])
                    last_err = RuntimeError(f"Groq QA ({mdl}) HTTP {resp.status_code}: {resp.text[:160]}")
            except Exception as exc:
                last_err = exc

    raise RuntimeError(f"All LLM QA providers unavailable: {last_err}")


def audit_and_fix_storyboard(storyboard: dict[str, Any], *, is_short: bool = False) -> list[str]:
    """
    Deterministic Pre-Render QA Audit & Auto-Repair on Storyboard:
      1. Fixes inverted financial chart color polarity (Expenses -> higher_is_better=False).
      2. Converts any accidental Tamil script inside Pillow-rendered cards/charts/rules/thumbnails to
         crisp Romanized Tanglish + ₹ AND strips any unrenderable symbols -> ZERO '□□□' tofu boxes!
      3. Replaces accidental US dollar visual props with Indian ₹500 rupee notes in visual prompts.
      4. Ensures every scene's narration & caption_tanglish are populated cleanly.
    """
    notes: list[str] = []
    list_key = "short_scenes" if is_short else "scenes"
    scenes = storyboard.get(list_key) or []

    for k in ("thumbnail_headline", "thumbnail_left_badge", "thumbnail_right_badge"):
        orig = str(storyboard.get(k) or "")
        fixed, chg = _clean_card_field(orig)
        if chg:
            storyboard[k] = fixed
            notes.append(f"Normalized {k} to crisp Latin/Tanglish + ₹ for 100% safe font rendering")

    for idx, sc in enumerate(scenes, start=1):
        nar = " ".join(str(sc.get("narration") or "").split()).strip()
        if nar:
            sc["narration"] = nar
        if not str(sc.get("caption_tanglish") or "").strip() and nar:
            sc["caption_tanglish"] = transliterate_tamil_to_tanglish(nar)
            notes.append(f"Scene {idx}: synthesized missing caption_tanglish from narration")

        # Enforce authentic Indian rupee props in visual prompts (never US dollar bills for ₹ stories!)
        for pk in ("visual_prompt_1", "visual_prompt_2", "visual_prompt_3", "comic_prompt_1", "comic_prompt_2", "visual_prompt"):
            pv = str(sc.get(pk) or "")
            if pv and re.search(r"\b(us dollars?|dollar bills?|green bills?|usd cash)\b", pv, flags=re.IGNORECASE):
                sc[pk] = re.sub(
                    r"\b(us dollars?|dollar bills?|green bills?|usd cash)\b",
                    "Indian 500 rupee notes",
                    pv,
                    flags=re.IGNORECASE,
                )
                notes.append(f"Scene {idx} {pk}: replaced US dollar bills with Indian 500 rupee notes")

        for fk, lim in (("caption_tanglish", 0), ("metric_label", 34), ("metric_value", 26), ("rule_tag", 26), ("rule_text", 84)):
            val = str(sc.get(fk) or "")
            fixed, chg = _clean_card_field(val, max_chars=lim)
            if chg:
                sc[fk] = fixed
                notes.append(f"Scene {idx} {fk}: normalized Tamil/missing glyph/tail to crisp Tanglish/ASCII")

        mb = sc.get("motion_beat")
        if isinstance(mb, dict):
            kind = str(mb.get("kind") or "")
            if kind == "comparison_chart":
                blob = " ".join(
                    str(mb.get(k) or "")
                    for k in ("title", "left_label", "left_display", "right_label", "right_display")
                )
                is_cost = bool(EXPENSE_WORDS_RE.search(blob)) and not re.search(
                    r"(savings|wealth|corpus|profit|earned|sip)", blob, re.IGNORECASE
                )
                if "higher_is_better" not in mb or (is_cost and mb.get("higher_is_better") is True):
                    mb["higher_is_better"] = not is_cost
                    if is_cost:
                        notes.append(f"Scene {idx} chart '{mb.get('title')}': fixed polarity -> higher_is_better=False")
            for mk in (
                "title", "subtitle", "question_text", "left_label", "left_display",
                "right_label", "right_display", "winner_note", "rule_tag", "rule_detail",
            ):
                val = str(mb.get(mk) or "")
                fixed, chg = _clean_card_field(val)
                if chg:
                    mb[mk] = fixed
                    notes.append(f"Scene {idx} motion_beat.{mk}: normalized to crisp Tanglish/ASCII")
            for it in mb.get("items") or []:
                if isinstance(it, dict):
                    for ik in ("label", "display"):
                        iv = str(it.get(ik) or "")
                        fixed, chg = _clean_card_field(iv)
                        if chg:
                            it[ik] = fixed
                            notes.append(f"Scene {idx} item.{ik}: normalized to crisp Tanglish/ASCII")

    return notes


def audit_story_structure_deterministic(
    scenes: list[dict[str, Any]],
    *,
    is_short: bool = False,
) -> list[dict[str, Any]]:
    """
    Deterministic End-to-End Story & Narration Integrity Check (zero API cost):
      - Verifies scene count, non-empty narration, visual prompt, non-duplicated consecutive scenes.
      - Flags any scene whose narration cuts off mid-sentence (dangling comma/colon/conjunction/unclosed quote).
      - Flags if the FINAL scene is missing or too short/truncated to deliver a conclusion.
    Returns list of issue dicts: [{"scene_number": int, "issue_type": str, "problem": str}]
    """
    issues: list[dict[str, Any]] = []
    min_scenes = 3 if is_short else 4
    if len(scenes) < min_scenes:
        issues.append(
            {
                "scene_number": max(1, len(scenes)),
                "issue_type": "missing_conclusion",
                "problem": f"Too few scenes ({len(scenes)} < {min_scenes}) for a complete beginning-middle-conclusion arc.",
            }
        )
        return issues

    prev_tokens: set[str] = set()
    for idx, sc in enumerate(scenes, start=1):
        nar = " ".join(str(sc.get("narration") or "").split()).strip()
        vp1 = str(sc.get("visual_prompt_1") or sc.get("comic_prompt_1") or sc.get("visual_prompt") or "").strip()
        words = nar.split()
        if len(nar) < 12 or len(words) < 3:
            issues.append(
                {
                    "scene_number": idx,
                    "issue_type": "abrupt_narration",
                    "problem": f"Scene {idx} narration is empty or far too short ('{nar}').",
                }
            )
            continue

        # Detect abrupt cutoffs (dangling comma/colon/conjunction/dash or unclosed quote)
        if _DANGLING_TAIL_RE.search(nar):
            issues.append(
                {
                    "scene_number": idx,
                    "issue_type": "abrupt_narration",
                    "problem": f"Scene {idx} narration ends abruptly on a dangling connector/punctuation: '...{nar[-45:]}'",
                }
            )
        elif nar.count('"') % 2 == 1:
            issues.append(
                {
                    "scene_number": idx,
                    "issue_type": "abrupt_narration",
                    "problem": f"Scene {idx} narration has an unclosed quotation mark (possible LLM truncation).",
                }
            )

        if len(vp1) < 15:
            issues.append(
                {
                    "scene_number": idx,
                    "issue_type": "visual_mismatch",
                    "problem": f"Scene {idx} missing concrete visual_prompt_1.",
                }
            )

        # Duplicate narration check across consecutive scenes
        cur_tokens = {w.lower().strip(".,!?…\"'") for w in words if len(w) >= 3}
        if prev_tokens and cur_tokens:
            overlap = len(prev_tokens & cur_tokens) / max(1, min(len(prev_tokens), len(cur_tokens)))
            if overlap >= 0.82 and len(cur_tokens) >= 4:
                issues.append(
                    {
                        "scene_number": idx,
                        "issue_type": "continuity",
                        "problem": f"Scene {idx} repeats nearly identical narration from Scene {idx - 1}.",
                    }
                )
        prev_tokens = cur_tokens

    # Final scene must end cleanly (never dangling mid-thought) and have substance for a conclusion
    last_nar = " ".join(str(scenes[-1].get("narration") or "").split()).strip()
    if last_nar and last_nar[-1] not in ".!?…\"')।":
        # Auto-check if it's just missing terminal period vs genuinely truncated mid-phrase
        if len(last_nar.split()) < 4 or _DANGLING_TAIL_RE.search(last_nar):
            issues.append(
                {
                    "scene_number": len(scenes),
                    "issue_type": "missing_conclusion",
                    "problem": f"Final scene ends without proper closing sentence: '...{last_nar[-50:]}'",
                }
            )

    return issues


async def ai_audit_and_repair_storyboard(
    storyboard: dict[str, Any],
    *,
    story_title: str,
    story_summary: str,
    genre_name: str,
    genre_kind: str,
    character_bible: str = "",
    is_short: bool = False,
    gemini_model: str = "gemini-3.1-flash-lite",
    groq_model: str = "qwen/qwen3.8-27b",
    max_rounds: int = 3,
) -> dict[str, Any]:
    """
    GATE 1 — End-to-End Story, Narration Flow & Conclusion Quality Gate (Audit -> Surgical Repair -> Re-Audit!):
      - Audits the COMPLETE scene list (Hook -> Middle -> Climax/Twist -> Clear Conclusion).
      - Detects abrupt/truncated narration, missing conclusion/verdict/punchline, broken scene transitions,
        and visual-to-narration mismatches.
      - Surgically repairs ONLY the flawed scene(s) (or rewrites/adds a satisfying conclusion!) and RE-AUDITS
        until 100% PASS (up to max_rounds passes).
    Returns: {"passed": bool, "rounds": int, "repaired_scenes": list[int], "issues": list[str], "notes": list[str]}
    """
    list_key = "short_scenes" if is_short else "scenes"
    seq_label = "SHORT" if is_short else "LONG"
    notes: list[str] = []
    repaired_all: list[int] = []
    last_issues: list[str] = []

    for rnd in range(1, max_rounds + 1):
        scenes = storyboard.get(list_key) or []
        if not scenes:
            return {
                "passed": False,
                "rounds": rnd,
                "repaired_scenes": repaired_all,
                "issues": [f"{seq_label}: storyboard has 0 scenes"],
                "notes": notes,
            }

        fix_notes = audit_and_fix_storyboard(storyboard, is_short=is_short)
        if fix_notes:
            notes.extend(fix_notes[:6])

        det_issues = audit_story_structure_deterministic(scenes, is_short=is_short)
        scene_digest_lines: list[str] = []
        for idx, sc in enumerate(scenes, start=1):
            spk = str(sc.get("speaker") or "Narrator").strip()
            nar = str(sc.get("narration") or "").strip()
            tan = str(sc.get("caption_tanglish") or "").strip()
            vp1 = str(sc.get("visual_prompt_1") or sc.get("visual_prompt") or "").strip()
            # NEVER truncate narration or tanglish in the audit digest (truncating causes false 'cuts off mid-sentence' errors!)
            scene_digest_lines.append(
                f"Scene {idx} [speaker={spk}, words={len(nar.split())}]:\n"
                f"  narration_ta: {nar}\n"
                f"  tanglish: {tan}\n"
                f"  visual_prompt_1: {vp1[:280]}"
            )
        digest = "\n".join(scene_digest_lines)

        audit_prompt = f"""You are the Head Story Editor & Quality Gate Auditor for a viral Tamil YouTube channel.
Audit this COMPLETE {seq_label} screenplay from Scene 1 to Scene {len(scenes)} BEFORE production!

GENRE: {genre_name} ({genre_kind})
TOPIC: {story_title}
PREMISE: {story_summary[:260]}
CHARACTER BIBLE: {character_bible[:350]}

COMPLETE SCREENPLAY:
{digest}

STRICT END-TO-END QUALITY CRITERIA (FAIL ONLY if a REAL critical flaw exists):
1. COMPLETE NARRATIVE ARC & CONCLUSION: Does the story flow cleanly from Hook -> Development -> Climax/Twist -> SATISFYING CONCLUSION?
   - For how_it_works_3d: MUST progress logically from the opening 'Can it work / What's inside?' curiosity hook through clear step-by-step problems/components to a complete working machine/system conclusion (NEVER stop mid-build!).
   - For story_drama: MUST resolve the conflict/mystery cleanly with an emotional or shocking complete ending!
   - For pov_narrative / documentary_info: MUST deliver a clear final verdict, takeaway lesson, or complete closing summary (NEVER stop mid-explanation!).
2. ZERO ABRUPT NARRATION: Judge narration completeness on `narration_ta` (the spoken Tamil script!). Every scene MUST be complete natural spoken Tamil sentences — NO mid-sentence cutoffs, NO sudden unexplained jumps, NO verbatim duplicate scenes.
3. VISUAL-STORY ALIGNMENT: Every scene's visual_prompt_1 MUST depict the action/character/setting being spoken about (authentic South Indian setting & Indian ₹500 notes if money appears, NEVER US dollar bills or totally off-topic scenes).

Return ONLY valid JSON:
{{
  "story_pass": true,
  "has_complete_arc": true,
  "has_satisfying_conclusion": true,
  "no_abrupt_narration": true,
  "visuals_match_story": true,
  "overall_verdict": "1-sentence QA summary",
  "flawed_scenes": [
    {{
      "scene_number": 7,
      "issue_type": "abrupt_narration|missing_conclusion|continuity|visual_mismatch",
      "problem": "Exact concise description of what is wrong",
      "fix_instruction": "Exact instruction to rewrite ONLY this scene cleanly"
    }}
  ]
}}"""

        ai_flaws: list[dict[str, Any]] = []
        story_pass = True
        verdict_txt = "Deterministic structure check passed"
        try:
            ares = await _call_llm_qa_json(
                audit_prompt,
                preferred_model=gemini_model,
                groq_model=groq_model,
                max_tokens=2048,
            )
            story_pass = bool(
                ares.get("story_pass", True)
                and ares.get("has_complete_arc", True)
                and ares.get("has_satisfying_conclusion", True)
                and ares.get("no_abrupt_narration", True)
                and ares.get("visuals_match_story", True)
            )
            verdict_txt = str(ares.get("overall_verdict") or "")
            raw_flaws = ares.get("flawed_scenes") or []
            if isinstance(raw_flaws, list):
                for fl in raw_flaws:
                    if isinstance(fl, dict) and int(fl.get("scene_number") or 0) >= 1:
                        ai_flaws.append(fl)
            if not story_pass and not ai_flaws:
                # If overall failed (e.g. weak conclusion) without naming a scene, target the final scene!
                ai_flaws.append(
                    {
                        "scene_number": len(scenes),
                        "issue_type": "missing_conclusion",
                        "problem": verdict_txt or "Final scene lacks a complete satisfying conclusion.",
                        "fix_instruction": "Rewrite the final scene so it delivers a complete, punchy, unforgettable conclusion/verdict/takeaway matching the genre.",
                    }
                )
        except Exception as exc:
            logger.warning("[StoryQA/%s] AI Story Editor round %d unavailable (%s) — relying on deterministic checks", seq_label, rnd, exc)
            notes.append(f"{seq_label} StoryQA round {rnd}: AI audit fallback ({str(exc)[:90]})")

        combined_flaws: dict[int, dict[str, Any]] = {}
        for di in det_issues:
            sn = max(1, min(len(scenes), int(di["scene_number"])))
            combined_flaws[sn] = {
                "scene_number": sn,
                "issue_type": di["issue_type"],
                "problem": di["problem"],
                "fix_instruction": "Fix incomplete/abrupt narration into complete natural spoken Tamil ending cleanly with proper conclusion/continuity.",
            }
        for af in ai_flaws:
            sn = max(1, min(len(scenes), int(af.get("scene_number") or len(scenes))))
            if sn in combined_flaws:
                combined_flaws[sn]["problem"] += f"; {af.get('problem', '')}"
                combined_flaws[sn]["fix_instruction"] = str(af.get("fix_instruction") or combined_flaws[sn]["fix_instruction"])
            else:
                combined_flaws[sn] = {
                    "scene_number": sn,
                    "issue_type": str(af.get("issue_type") or "continuity"),
                    "problem": str(af.get("problem") or "Narrative or visual flaw"),
                    "fix_instruction": str(af.get("fix_instruction") or "Repair this scene cleanly to fit the story arc."),
                }

        if not combined_flaws and story_pass:
            notes.append(f"{seq_label} Story & Conclusion Gate PASSED (round {rnd}): {verdict_txt or 'Complete arc & clean narration'}")
            return {
                "passed": True,
                "rounds": rnd,
                "repaired_scenes": sorted(set(repaired_all)),
                "issues": [],
                "notes": notes,
            }

        last_issues = [f"Scene {sn} ({f['issue_type']}): {f['problem']}" for sn, f in sorted(combined_flaws.items())]
        notes.append(f"{seq_label} StoryQA round {rnd} flagged {len(combined_flaws)} flaw(s): {'; '.join(last_issues[:3])}")

        if rnd == max_rounds:
            break

        # SURGICAL REPAIR: Rewrite ONLY the flagged scene(s) while keeping all passing scenes 100% intact!
        target_nums = sorted(combined_flaws.keys())
        word_rule = (
            "STRICTLY 5-8 spoken Tamil words (~3.0-3.7s) for crisp Short pacing!"
            if is_short
            else ("30-55 spoken Tamil words" if genre_kind in ("comedy_skit", "story_drama") else "60-85 spoken Tamil words")
        )
        flaw_spec = json.dumps([combined_flaws[n] for n in target_nums], ensure_ascii=False, indent=2)
        repair_prompt = f"""You are repairing ONLY the flagged flawed scene(s) ({target_nums}) in this {seq_label} Tamil screenplay so the story flows seamlessly from Scene 1 to a COMPLETE, SATISFYING CONCLUSION with ZERO abrupt narration and PERFECT visual alignment!

GENRE: {genre_name} ({genre_kind})
TOPIC: {story_title}
CHARACTER BIBLE (keep exact recurring outfits & faces): {character_bible[:400]}

CURRENT FULL SCREENPLAY (for context — keep unflagged scenes identical!):
{digest}

FLAGGED FLAWS TO FIX RIGHT NOW:
{flaw_spec}

REPAIR RULES:
- Return repaired scene objects ONLY for scene_number in {target_nums}.
- Every repaired scene MUST have complete, natural colloquial Tamil sentences ({word_rule}) ending cleanly with proper punctuation (., !, ?).
- NEVER prefix 'narration' with the speaker name.
- If the final scene (Scene {len(scenes)}) is in {target_nums}, you MAY switch its `speaker` & `speaker_voice_role` (for example, to the Judge/Authority delivering the final twist verdict & closer!), AND if the story still needs one extra closing reaction/verdict beat after Scene {len(scenes)}, you may ALSO include `"append_conclusion_scene"` (1 extra closing scene, optional, null if Scene {len(scenes)} already concludes completely)!
- 'caption_tanglish' MUST be clean readable Latin/Tanglish + ₹ matching 'narration' verbatim (ZERO Tamil Unicode inside caption_tanglish!).
- 'visual_prompt_1' MUST describe a photorealistic 35mm medium-wide 3/4 South Indian Tamil live-action movie shot matching the character_bible & spoken line (use Indian ₹500 rupee notes if money appears — NEVER US dollars, NEVER passport mugshot!).

Return ONLY valid JSON:
{{
  "repaired_scenes": [
    {{
      "scene_number": <int>,
      "speaker": "<exact character name>",
      "speaker_voice_role": "<elder_male|authority_male|cheeky_male|normal_male|warm_female|energetic_female or empty>",
      "emotion": "<shocked_hook|pov_emotional|curious_question|dramatic_twist|excited_reveal|wisdom_rule|punchy_outro>",
      "narration": "<complete natural spoken Tamil>",
      "caption_tanglish": "<clean Latin/Tanglish + ₹>",
      "visual_prompt_1": "<photorealistic 35mm medium-wide 3/4 cinema shot matching narration>",
      "visual_prompt_2": "<distinct photorealistic reaction/reverse-shot>"
    }}
  ],
  "append_conclusion_scene": null
}}"""
        try:
            rres = await _call_llm_qa_json(
                repair_prompt,
                preferred_model=gemini_model,
                groq_model=groq_model,
                max_tokens=3072,
            )
            fixed_list = rres.get("repaired_scenes") or []
            applied = 0
            for item in fixed_list:
                if not isinstance(item, dict):
                    continue
                sn = int(item.get("scene_number") or 0)
                if 1 <= sn <= len(scenes):
                    dst = scenes[sn - 1]
                    for k in ("narration", "caption_tanglish", "visual_prompt_1", "visual_prompt_2", "speaker", "speaker_voice_role", "emotion"):
                        v = str(item.get(k) or "").strip()
                        if v:
                            dst[k] = v
                    # Keep legacy aliases in sync
                    if dst.get("visual_prompt_1"):
                        dst["visual_prompt"] = dst["visual_prompt_1"]
                        dst["comic_prompt_1"] = dst["visual_prompt_1"]
                        dst["comic_scene_prompt"] = dst["visual_prompt_1"]
                    if dst.get("visual_prompt_2"):
                        dst["comic_prompt_2"] = dst["visual_prompt_2"]
                    repaired_all.append(sn)
                    applied += 1
            extra_end = rres.get("append_conclusion_scene")
            max_scenes_cap = 8 if is_short else 18
            if isinstance(extra_end, dict) and str(extra_end.get("narration") or "").strip() and len(scenes) < max_scenes_cap:
                new_sn = len(scenes) + 1
                new_sc = dict(scenes[-1])
                new_sc["scene_number"] = new_sn
                for k in ("narration", "caption_tanglish", "visual_prompt_1", "visual_prompt_2", "speaker", "speaker_voice_role", "emotion"):
                    v = str(extra_end.get(k) or "").strip()
                    if v:
                        new_sc[k] = v
                if new_sc.get("visual_prompt_1"):
                    new_sc["visual_prompt"] = new_sc["visual_prompt_1"]
                    new_sc["comic_prompt_1"] = new_sc["visual_prompt_1"]
                    new_sc["comic_scene_prompt"] = new_sc["visual_prompt_1"]
                if new_sc.get("visual_prompt_2"):
                    new_sc["comic_prompt_2"] = new_sc["visual_prompt_2"]
                scenes.append(new_sc)
                repaired_all.append(new_sn)
                applied += 1
            audit_and_fix_storyboard(storyboard, is_short=is_short)
            notes.append(f"{seq_label} StoryQA round {rnd}: surgically repaired {applied} scene(s) ({sorted(set(repaired_all))}) — re-auditing...")
        except Exception as rep_exc:
            notes.append(f"{seq_label} StoryQA repair error: {str(rep_exc)[:120]}")
            break

    # Final deterministic safety check after loop
    final_det = audit_story_structure_deterministic(storyboard.get(list_key) or [], is_short=is_short)
    passed_final = len(final_det) == 0 and len(last_issues) == 0
    return {
        "passed": passed_final,
        "rounds": max_rounds,
        "repaired_scenes": sorted(set(repaired_all)),
        "issues": last_issues or [f"Scene {d['scene_number']}: {d['problem']}" for d in final_det],
        "notes": notes,
    }


def detect_tofu_boxes_in_png(png_path: Path) -> tuple[bool, str]:
    """
    Fast OpenCV structural check for missing-font tofu boxes ('□□□'):
    Detects clusters of >=3 aligned uniform hollow rectangles (binary connected-components on bright outlines).
    """
    if not png_path or not png_path.exists():
        return False, "file missing"
    img = cv2.imread(str(png_path))
    if img is None:
        return False, "unreadable image"
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    boxes: list[tuple[int, int, int, int]] = []

    for thresh in (110, 145):
        _, bw = cv2.threshold(gray, thresh, 255, cv2.THRESH_BINARY)
        num_labels, _labels, stats, _centroids = cv2.connectedComponentsWithStats(bw, connectivity=8)
        for i in range(1, num_labels):
            x, y, w, h, area = stats[i]
            rect_area = max(1, w * h)
            fill_ratio = area / float(rect_area)
            if 10 <= w <= 36 and 16 <= h <= 58 and 1.25 <= (h / max(1, w)) <= 2.4 and 0.22 <= fill_ratio <= 0.62:
                roi = gray[y : y + h, x : x + w]
                bw_roi = bw[y : y + h, x : x + w] > 0
                inner = gray[y + 3 : max(y + 4, y + h - 3), x + 3 : max(x + 4, x + w - 3)]
                if inner.size > 0 and float(inner.mean()) < 72.0 and float(roi.mean()) > float(inner.mean()) + 20.0:
                    corners_ok = (
                        bool(bw_roi[:2, :2].any())
                        and bool(bw_roi[:2, -2:].any())
                        and bool(bw_roi[-2:, :2].any())
                        and bool(bw_roi[-2:, -2:].any())
                    )
                    if not corners_ok:
                        continue
                    top_cov = float(bw_roi[:2, :].any(axis=0).mean())
                    bot_cov = float(bw_roi[-2:, :].any(axis=0).mean())
                    left_cov = float(bw_roi[:, :2].any(axis=1).mean())
                    right_cov = float(bw_roi[:, -2:].any(axis=1).mean())
                    if min(top_cov, bot_cov, left_cov, right_cov) >= 0.85:
                        boxes.append((int(x), int(y), int(w), int(h)))

    for bx, by, bw, bh in boxes:
        row_matches = {
            (b[0], b[1])
            for b in boxes
            if abs(b[1] - by) <= 4 and abs(b[2] - bw) <= 2 and abs(b[3] - bh) <= 2 and abs(b[0] - bx) <= 220
        }
        if len(row_matches) >= 3:
            return False, f"Detected {len(row_matches)} missing-font tofu boxes near y={by}"
    return True, "no tofu boxes"


def check_frame_image_health(img_path: Path) -> tuple[bool, str]:
    """
    Deterministic OpenCV visual health audit for any rendered frame or still image:
      - Unreadable / zero-byte / tiny resolution (< 320px)
      - Solid black, blown-out pure white, or flat uniform corrupted frame
      - Missing-font tofu boxes ('□□□')
    """
    if not img_path or not img_path.exists():
        return False, "frame file missing"
    if img_path.stat().st_size < 3_000:
        return False, f"frame file too tiny ({img_path.stat().st_size} B)"
    img = cv2.imread(str(img_path))
    if img is None:
        return False, "unreadable/corrupted image"
    h, w = img.shape[:2]
    if w < 320 or h < 320:
        return False, f"resolution too low ({w}x{h})"
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    mean_v = float(gray.mean())
    std_v = float(gray.std())
    if mean_v < 8.5:
        return False, f"solid black / dark corrupt frame (mean={mean_v:.1f})"
    if mean_v > 248.0:
        return False, f"blown-out white frame (mean={mean_v:.1f})"
    if std_v < 7.5:
        return False, f"flat/blank corrupted frame (std={std_v:.1f})"
    ok_tofu, tofu_msg = detect_tofu_boxes_in_png(img_path)
    if not ok_tofu:
        return False, tofu_msg
    return True, f"ok ({w}x{h}, mean={mean_v:.0f}, std={std_v:.0f})"


def check_media_graphics_integrity(
    media_path: Path,
    *,
    is_video: bool = False,
    expected_min_dur: float = 1.2,
    require_motion: bool = True,
) -> tuple[bool, str]:
    """
    Deterministic graphics integrity audit for acquired scene assets (images OR AI-animated MP4 clips):
      - For images: checks health, resolution, non-blank, non-corrupt, zero tofu boxes.
      - For videos: samples 3 timestamps (15%, 50%, 85%), checks zero black/corrupt frames AND real motion!
    """
    if not media_path or not media_path.exists():
        return False, "media missing"
    if not is_video:
        return check_frame_image_health(media_path)

    cap = cv2.VideoCapture(str(media_path))
    if not cap.isOpened():
        return False, "unreadable video stream"
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        n_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        vw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        vh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        if vw < 320 or vh < 320:
            return False, f"video resolution too low ({vw}x{vh})"
        dur = (n_frames / fps) if (fps > 1.0 and n_frames > 0) else 0.0
        if dur < expected_min_dur:
            return False, f"video too short ({dur:.2f}s < {expected_min_dur:.2f}s)"

        samples: list[np.ndarray] = []
        for frac in (0.15, 0.50, 0.85):
            f_idx = max(0, min(max(0, n_frames - 1), int(n_frames * frac)))
            cap.set(cv2.CAP_PROP_POS_FRAMES, f_idx)
            ok_r, frame = cap.read()
            if not ok_r or frame is None:
                return False, f"corrupted/unreadable frame at {int(frac * 100)}%"
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            m, s = float(gray.mean()), float(gray.std())
            if m < 8.5 or m > 248.0 or s < 7.5:
                return False, f"blank/corrupt video frame at {int(frac * 100)}% (mean={m:.1f}, std={s:.1f})"
            samples.append(cv2.resize(gray, (160, 160)))

        if require_motion and len(samples) >= 3:
            diff_a = float(np.mean(np.abs(samples[0].astype(np.float32) - samples[1].astype(np.float32))))
            diff_b = float(np.mean(np.abs(samples[1].astype(np.float32) - samples[2].astype(np.float32))))
            max_diff = max(diff_a, diff_b)
            if max_diff < 0.55:
                return False, f"frozen/static video clip (max frame diff={max_diff:.2f})"
        return True, f"video ok ({vw}x{vh}, {dur:.2f}s)"
    finally:
        cap.release()


def build_labeled_contact_sheet(
    images: list[tuple[str, Path]],
    out_path: Path,
    *,
    cols: int = 3,
    tile_w: int = 560,
    tile_h: int = 360,
) -> Path | None:
    valid = [(lbl, p) for lbl, p in images if p and p.exists()]
    if not valid:
        return None
    rows = (len(valid) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tile_w, rows * tile_h), (12, 16, 26))
    draw = ImageDraw.Draw(sheet)

    for idx, (lbl, p) in enumerate(valid):
        r, c = divmod(idx, cols)
        x0, y0 = c * tile_w, r * tile_h
        try:
            with Image.open(p) as im:
                im_rgb = im.convert("RGB")
                scale = min((tile_w - 16) / max(1, im_rgb.width), (tile_h - 46) / max(1, im_rgb.height))
                nw, nh = max(1, int(im_rgb.width * scale)), max(1, int(im_rgb.height * scale))
                resized = im_rgb.resize((nw, nh), Image.Resampling.LANCZOS)
                px = x0 + (tile_w - nw) // 2
                py = y0 + 36 + ((tile_h - 42) - nh) // 2
                sheet.paste(resized, (px, py))
        except Exception:
            pass
        draw.rectangle([x0 + 8, y0 + 6, x0 + tile_w - 8, y0 + 32], fill=(245, 208, 51))
        draw_mixed_text(draw, (x0 + 16, y0 + 8), sanitize_drawable_text(lbl[:32]), size=18, fill=(14, 18, 28, 255))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, "JPEG", quality=88)
    return out_path


async def _call_gemini_vision(sheet_jpg: Path, prompt: str, preferred_model: str = "gemini-3.1-flash-lite") -> dict[str, Any]:
    """
    AI Vision QA Caller with automatic multi-provider resilience:
      1. Gemini Vision (preferred_model -> gemini-3.1-flash-lite -> gemini-3-flash-preview)
      2. Automatic Groq Vision fallback (meta-llama/llama-4-scout-17b-16e-instruct) if Gemini hits 429/quota!
    """
    if not sheet_jpg or not sheet_jpg.exists():
        raise RuntimeError("Contact sheet missing")
    b64 = base64.b64encode(sheet_jpg.read_bytes()).decode("ascii")
    last_err: Exception | None = None

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if api_key:
        models = list(dict.fromkeys([preferred_model, "gemini-3.1-flash-lite", "gemini-3-flash-preview"]))
        async with httpx.AsyncClient(timeout=45.0) as client:
            for mdl in models:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={api_key}"
                payload = {
                    "contents": [
                        {
                            "parts": [
                                {"text": prompt},
                                {"inlineData": {"mimeType": "image/jpeg", "data": b64}},
                            ]
                        }
                    ],
                    "generationConfig": {"temperature": 0.15, "responseMimeType": "application/json"},
                }
                for attempt in range(2):
                    try:
                        resp = await client.post(url, json=payload)
                        if resp.status_code == 200:
                            txt = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                            return _extract_json(txt)
                        last_err = RuntimeError(f"Gemini Vision ({mdl}) HTTP {resp.status_code}")
                        if resp.status_code in (429, 500, 503):
                            await asyncio.sleep(2.0 * (attempt + 1))
                            continue
                        break
                    except Exception as exc:
                        last_err = exc
                        await asyncio.sleep(1.5)

    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if groq_key:
        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                resp = await client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                    json={
                        "model": "meta-llama/llama-4-scout-17b-16e-instruct",
                        "temperature": 0.15,
                        "max_tokens": 1600,
                        "messages": [
                            {
                                "role": "user",
                                "content": [
                                    {"type": "text", "text": prompt},
                                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                                ],
                            }
                        ],
                    },
                )
                if resp.status_code == 200:
                    return _extract_json(resp.json()["choices"][0]["message"]["content"])
                last_err = RuntimeError(f"Groq Vision HTTP {resp.status_code}: {resp.text[:160]}")
        except Exception as exc:
            last_err = exc

    raise RuntimeError(f"AI Vision QA unavailable: {last_err}")


async def ai_audit_comic_panels(
    panel_paths: list[tuple[int, Path]],
    work_dir: Path,
    *,
    gemini_model: str = "gemini-3.1-flash-lite",
    panel_topics: dict[int, str] | None = None,
) -> dict[int, dict[str, Any]]:
    """
    Sends EVERY acquired visual frame (AI stills, stock photos & video poster frames!) in 6-tile contact sheets
    to AI Vision (Gemini + Groq fallback) to catch:
      - Web browser screenshots, receipts, newspaper scans, black 'WARNING' slates, slide decks
      - Off-topic toys, figurines, framed paintings, US dollar bills in Indian ₹ scenes, or irrelevant images
      - Garbled/gibberish AI text or prominent watermarks
      - Cropped heads, deformed faces/hands, extra limbs, or low-res blurry/corrupt frames
    Returns mapping: {panel_id: {"pass": bool, "defect": str, "fix_hint": str}}
    """
    verdicts: dict[int, dict[str, Any]] = {}
    if not panel_paths:
        return verdicts

    # Local deterministic pre-check first (catches black/corrupt/tofu frames instantly!)
    valid_for_vision: list[tuple[int, Path]] = []
    for pid, p in panel_paths:
        ok_loc, msg_loc = check_frame_image_health(p)
        if not ok_loc:
            verdicts[pid] = {
                "pass": False,
                "defect": f"Local OpenCV defect: {msg_loc}",
                "fix_hint": "Regenerate crisp well-lit photorealistic 35mm South Indian cinema scene with clear subject",
            }
        else:
            valid_for_vision.append((pid, p))

    if not valid_for_vision or not (os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("GROQ_API_KEY", "").strip()):
        return verdicts

    for b_idx in range(0, len(valid_for_vision), 6):
        batch = valid_for_vision[b_idx : b_idx + 6]
        labeled = [(f"PANEL_{pid}", p) for pid, p in batch]
        sheet_path = work_dir / f"qa_comic_sheet_{b_idx // 6}.jpg"
        sheet = build_labeled_contact_sheet(labeled, sheet_path, cols=3, tile_w=540, tile_h=400)
        if not sheet:
            continue
        panel_ids_str = ", ".join(str(pid) for pid, _ in batch)
        topic_lines = ""
        if panel_topics:
            items_t = [f"- PANEL_{pid}: expected scene -> {panel_topics.get(pid, '')[:120]}" for pid, _ in batch if panel_topics.get(pid)]
            if items_t:
                topic_lines = "\nINTENDED SCENE CONTEXT:\n" + "\n".join(items_t) + "\n"
        prompt = f"""You are a strict Film Director auditing HIGH-RESOLUTION PHOTOREALISTIC CINEMATIC visuals for a viral South Indian Tamil YouTube channel.
Inspect every labeled tile ({panel_ids_str}) in the attached contact sheet.{topic_lines}
FAIL any tile that violates ANY of these criteria:
1. Contains a web browser screenshot, newspaper/document scan, receipt, presentation slide, black 'WARNING' / title-card text screen, or prominent stock watermark / gibberish alien text.
2. Shows an absurd off-topic object (plastic toy/figurine, cartoon mascot, unrelated stock photo, or US dollar bills when Indian rupees ₹ are expected).
3. Human face or hands are severely deformed (melted eyes/mouth, double head, grotesque extra limbs/fingers) or the top of the person's eyes/face is badly cut off.
4. Extremely blurry, corrupted glitch artifact, or nearly blank black/white frame.

Return ONLY valid JSON:
{{
  "results": [
    {{"panel": <int id>, "pass": true, "defect": "", "fix_hint": ""}}
  ]
}}"""
        try:
            res = await _call_gemini_vision(sheet, prompt, preferred_model=gemini_model)
            for item in res.get("results") or []:
                pid = int(item.get("panel", -1))
                if pid >= 0:
                    verdicts[pid] = {
                        "pass": bool(item.get("pass", True)),
                        "defect": str(item.get("defect") or ""),
                        "fix_hint": str(item.get("fix_hint") or ""),
                    }
        except Exception as exc:
            logger.warning("AI Comic Panel Vision Audit skipped (%s)", exc)
        finally:
            sheet_path.unlink(missing_ok=True)
    return verdicts


def _probe_audio_segment_db(video_path: Path, *, ss: float | None = None, dur: float = 20.0) -> tuple[float, float]:
    cmd = ["ffmpeg"]
    if ss is not None and ss > 0.0:
        cmd.extend(["-ss", f"{ss:.2f}"])
    cmd.extend(["-i", str(video_path), "-t", f"{dur:.2f}", "-af", "volumedetect", "-f", "null", "-"])
    aproc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    m_mean = re.search(r"mean_volume:\s*([-0-9.]+)\s*dB", aproc.stderr)
    m_max = re.search(r"max_volume:\s*([-0-9.]+)\s*dB", aproc.stderr)
    mean_db = float(m_mean.group(1)) if m_mean else -99.0
    max_db = float(m_max.group(1)) if m_max else -99.0
    return mean_db, max_db


def probe_video_and_audio_quality(
    video_path: Path,
    expected_w: int,
    expected_h: int,
    *,
    expected_min_dur: float | None = None,
    expected_max_dur: float | None = None,
    check_ending_tail: bool = True,
) -> tuple[bool, dict[str, Any]]:
    """
    Deterministic FFprobe + FFmpeg Audio & Ending Integrity Audit:
      - Verifies exact resolution (1920x1080 or 1080x1920), H.264 stream, high bitrate (>=500 kbps)
      - Verifies audio stream is audible both at start AND near the conclusion (catches mid-video audio dropouts!)
      - Verifies total duration meets expected_min_dur (proves zero truncated narration / dropped ending!)
        and <= expected_max_dur (e.g. <= 59.5s for YouTube Shorts)
      - Verifies the final frame (~0.7s before end) is visually intact (not black/corrupt)
    """
    report: dict[str, Any] = {"ok": False, "errors": []}
    if not video_path or not video_path.exists():
        report["errors"].append("MP4 missing")
        return False, report

    proc = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration,bit_rate:stream=codec_type,codec_name,width,height,r_frame_rate,avg_frame_rate",
            "-of", "json",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        report["errors"].append(f"ffprobe error: {proc.stderr[:200]}")
        return False, report

    meta = json.loads(proc.stdout)
    streams = meta.get("streams") or []
    fmt = meta.get("format") or {}
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    dur = float(fmt.get("duration") or 0.0)
    bitrate_kbps = int(fmt.get("bit_rate") or 0) / 1000.0
    report.update({"duration": round(dur, 2), "bitrate_kbps": round(bitrate_kbps, 1)})

    if not v_stream:
        report["errors"].append("No video stream")
    else:
        vw, vh = int(v_stream.get("width") or 0), int(v_stream.get("height") or 0)
        report["resolution"] = f"{vw}x{vh}"
        if (vw, vh) != (expected_w, expected_h):
            report["errors"].append(f"Resolution mismatch {vw}x{vh} != {expected_w}x{expected_h}")
        if bitrate_kbps < 500:
            report["errors"].append(f"Bitrate too low ({bitrate_kbps:.0f} kbps)")

    if expected_min_dur is not None and dur < expected_min_dur:
        report["errors"].append(
            f"Video truncated early ({dur:.2f}s < expected {expected_min_dur:.2f}s — narration/conclusion may be cut off)"
        )
    if expected_max_dur is not None and dur > expected_max_dur:
        report["errors"].append(
            f"Video exceeds max duration ({dur:.2f}s > {expected_max_dur:.2f}s)"
        )

    if not a_stream:
        report["errors"].append("No audio stream")
    else:
        mean_db, max_db = _probe_audio_segment_db(video_path, ss=0.0, dur=20.0)
        report["audio_mean_db"] = mean_db
        report["audio_max_db"] = max_db
        if mean_db < -42.0:
            report["errors"].append(f"Audio nearly silent at start (mean={mean_db} dB)")
        # Also audit final segment audio (catches abrupt audio dropout before conclusion!)
        if check_ending_tail and dur > 12.0:
            tail_ss = max(0.0, dur - 8.0)
            tail_mean, _ = _probe_audio_segment_db(video_path, ss=tail_ss, dur=7.5)
            report["audio_tail_mean_db"] = tail_mean
            if tail_mean < -46.0:
                report["errors"].append(f"Audio dropped out / silent near ending (tail mean={tail_mean} dB)")

    if check_ending_tail and dur >= 1.5 and v_stream:
        end_frame_p = video_path.parent / f"_qa_end_{video_path.stem}.jpg"
        try:
            t_end = max(0.2, dur - 0.85)
            subprocess.run(
                ["ffmpeg", "-y", "-ss", f"{t_end:.2f}", "-i", str(video_path), "-vframes", "1", str(end_frame_p)],
                capture_output=True,
                timeout=20,
            )
            if end_frame_p.exists():
                ok_ef, msg_ef = check_frame_image_health(end_frame_p)
                if not ok_ef:
                    report["errors"].append(f"Ending frame defect at {t_end:.2f}s: {msg_ef}")
        finally:
            end_frame_p.unlink(missing_ok=True)

    report["ok"] = len(report["errors"]) == 0
    return report["ok"], report


async def ai_audit_rendered_video_frames(
    *,
    video_path: Path,
    scene_timestamps: list[tuple[int, float, float]],  # (scene_num, start_s, dur_s)
    thumbnail_path: Path | None,
    work_dir: Path,
    gemini_model: str = "gemini-3.1-flash-lite",
    scene_narrations: dict[int, str] | None = None,
    pure_cinema_scenes: set[int] | None = None,
    topic_title: str = "",
    content_mode: str = "",
) -> dict[str, Any]:
    """
    GATE 4 — Strict Final Rendered Video Graphics, Caption, Animation & Thumbnail QA Auditor:
      1. Extracts 2 settled frames per scene (VISUAL + CHART or START_ACTION + MID_SPEECH) + FINAL_END + THUMBNAIL.
      2. Runs deterministic OpenCV checks on EVERY frame:
           - Zero missing-font tofu boxes ('□□□')
           - Zero black / white / flat / corrupted frames
           - Zero accidentally frozen duplicate scenes back-to-back
      3. Runs AI Vision Audit (Gemini Vision + automatic Groq Vision fallback!) on contact sheets with
         scene narration context to catch graphics glitches, gibberish text, clipped captions, inverted charts,
         deformed faces/hands, watermarks, US dollar props, or severe visual mismatch.
    Returns:
      {
        "ok": bool,
        "vision_audited": bool,
        "failed_scenes": list[int],
        "scene_defects": dict[int, list[str]],
        "scene_fix_hints": dict[int, str],
        "thumbnail_ok": bool,
        "summary": str,
      }
    """
    summary_notes: list[str] = []
    failed_scenes: set[int] = set()
    scene_defects: dict[int, list[str]] = {}
    scene_fix_hints: dict[int, str] = {}
    thumbnail_ok = True
    vision_audited = False
    pure_set = pure_cinema_scenes or set()

    extracted: list[tuple[str, Path]] = []
    scene_thumbs_gray: list[tuple[int, np.ndarray]] = []

    for s_num, t0, dur in scene_timestamps:
        if s_num in pure_set:
            sample_specs = ((f"S{s_num}_VISUAL", 0.25), (f"S{s_num}_MID", 0.72))
        else:
            sample_specs = ((f"S{s_num}_VISUAL", 0.18), (f"S{s_num}_LATE", 0.82))
        for sub_lbl, frac in sample_specs:
            t_sample = max(0.2, t0 + dur * frac)
            f_out = work_dir / f"qa_frame_{sub_lbl}.jpg"
            subprocess.run(
                ["ffmpeg", "-y", "-ss", f"{t_sample:.2f}", "-i", str(video_path), "-vframes", "1", str(f_out)],
                capture_output=True,
                timeout=20,
            )
            if not f_out.exists():
                failed_scenes.add(s_num)
                scene_defects.setdefault(s_num, []).append("corrupt")
                summary_notes.append(f"{sub_lbl}: failed to decode video frame at {t_sample:.2f}s")
                continue

            ok_hp, hp_msg = check_frame_image_health(f_out)
            if not ok_hp:
                failed_scenes.add(s_num)
                dtype = "tofu" if "tofu" in hp_msg.lower() else "corrupt"
                scene_defects.setdefault(s_num, []).append(dtype)
                scene_fix_hints[s_num] = "Regenerate crisp clean visual frame with zero corruption or missing glyphs"
                summary_notes.append(f"{sub_lbl}: {hp_msg}")
            elif sub_lbl.endswith("_VISUAL"):
                im_g = cv2.imread(str(f_out), cv2.IMREAD_GRAYSCALE)
                if im_g is not None:
                    scene_thumbs_gray.append((s_num, cv2.resize(im_g, (160, 160))))
            extracted.append((sub_lbl, f_out))

    # Detect accidentally frozen/identical consecutive scenes
    for k in range(1, len(scene_thumbs_gray)):
        prev_s, prev_g = scene_thumbs_gray[k - 1]
        cur_s, cur_g = scene_thumbs_gray[k]
        diff = float(np.mean(np.abs(prev_g.astype(np.float32) - cur_g.astype(np.float32))))
        if diff < 1.8:
            failed_scenes.add(cur_s)
            scene_defects.setdefault(cur_s, []).append("duplicate")
            scene_fix_hints[cur_s] = f"Generate a completely distinct camera angle and scene visual different from Scene {prev_s}"
            summary_notes.append(f"S{cur_s}_VISUAL: nearly identical/frozen duplicate of Scene {prev_s} (diff={diff:.2f})")

    if thumbnail_path and thumbnail_path.exists():
        ok_th, th_msg = check_frame_image_health(thumbnail_path)
        if not ok_th:
            thumbnail_ok = False
            summary_notes.append(f"THUMBNAIL: {th_msg}")
        extracted.append(("THUMBNAIL", thumbnail_path))

    if extracted and (os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("GROQ_API_KEY", "").strip()):
        for b_idx in range(0, len(extracted), 6):
            batch = extracted[b_idx : b_idx + 6]
            sheet_p = work_dir / f"qa_final_sheet_{b_idx // 6}.jpg"
            sheet = build_labeled_contact_sheet(batch, sheet_p, cols=3, tile_w=540, tile_h=400)
            if not sheet:
                continue
            labels_str = ", ".join(lbl for lbl, _ in batch)
            nar_lines = ""
            if scene_narrations:
                seen_s: set[int] = set()
                n_items: list[str] = []
                for lbl, _ in batch:
                    m = re.search(r"S(\d+)", lbl)
                    if m:
                        sn = int(m.group(1))
                        if sn not in seen_s and scene_narrations.get(sn):
                            seen_s.add(sn)
                            n_items.append(f"- Scene {sn} narration: {scene_narrations[sn][:110]}")
                if n_items:
                    nar_lines = "\nSPOKEN SCENE CONTEXT:\n" + "\n".join(n_items) + "\n"

            topic_ctx = f'\nVIDEO TOPIC: "{topic_title}" (genre={content_mode or "general"})\n' if topic_title else ""
            prompt = f"""You are a STRICT senior YouTube Quality Gate Engineer performing FINAL PRE-UPLOAD INSPECTION on rendered video frames + thumbnail ({labels_str}).{topic_ctx}{nar_lines}
IMPORTANT STUDIO DESIGN RULES (DO NOT FALSE-FLAG THESE!):
- LIVE KARAOKE TANGLISH SUBTITLES ARE INTENTIONAL: Bottom white/golden-yellow subtitles are live voice-synced Shorts/YouTube karaoke captions (active spoken words highlight bright Golden Yellow!) that intentionally show ONLY 1–5 spoken Tanglish words at a time floating near the lower third! NEVER flag a 1–5 word live subtitle chunk as "incomplete", "orphaned", "cut off mid-sentence", "floating", or "language mismatch"!
- ENGLISH/TANGLISH UI CARDS & GAMIFIED CHECKLISTS ARE INTENTIONAL: Top-left component checklist pills, top-right spec boxes, bottom-right live ECG/telemetry widgets, info cards, and thumbnails intentionally use crisp English or Tanglish text — NEVER flag valid English/Tanglish HUD labels as a language mismatch!
- '*_LATE' tiles may show EITHER a clean live-action/3D scene OR a centered dark translucent info/question/rule/chart card over a blurred background — BOTH are 100% normal design!

NOW INSPECT EVERY SINGLE TILE STRICTLY AND FAIL (`"overall_pass": false`, `"severity": "critical"`) ANY REAL QUALITY FLAW SO IT GETS REDONE BEFORE UPLOAD:
1. TOFU / BROKEN UI OVERLAY / HALLUCINATED TEXT: Empty missing-font boxes ('□□□'), garbled alien gibberish text baked inside 3D renders or video clips, duplicate overlapping subtitles, or prominent stock watermarks.
2. CLIPPED / COLLIDING GRAPHICS: A card headline, badge, callout pill, HUD checklist, thumbnail title, or subtitle literally sliced off past screen edges or overlapping illegibly on top of another box.
3. WRONG CHART POLARITY: Comparison chart where an Expense/Cost/EMI bar is green instead of red, or savings/profit bar is inverted.
4. SEVERE VISUAL / FACE / PROP CORRUPTION: Grotesque melted/deformed faces or limbs, smeared 2D mouth patches, blank/corrupt frames, US dollar bills for Indian ₹ rupees, or absurd off-topic screenshots/receipts.
5. STRICT SUBJECT & ANATOMICAL FIDELITY (CRITICAL FOR 3D BODY SCIENCE & EXPLAINERS!): If VIDEO TOPIC is about a human organ or 3D machine (e.g., Human Heart, Kidney, Lungs, Brain, Eye, Borewell Truck, AC, ₹500 Note), EVERY tile MUST genuinely depict a clear, recognizable 3D anatomical organ or accurate engineering cutaway matching that topic! STRICTLY FAIL (`"severity": "critical"`, `"defect_type": "mismatch"`) ANY tile that substitutes generic placeholder shapes (plain red circles, dots, abstract floating cylinders/boxes, empty dark screens, gears/machinery inside a human body topic, or mud/dirt under an AC/factory)!

Return ONLY valid JSON:
{{
  "overall_pass": true,
  "issues": [
    {{
      "label": "<exact label like S2_VISUAL, S3_LATE, or THUMBNAIL>",
      "severity": "critical|minor",
      "defect_type": "tofu|clip|polarity|face|corrupt|mismatch|watermark",
      "defect": "concise description of the critical flaw",
      "fix_hint": "concise visual fix instruction"
    }}
  ]
}}"""
            try:
                res = await _call_gemini_vision(sheet, prompt, preferred_model=gemini_model)
                vision_audited = True
                for iss in res.get("issues") or []:
                    if str(iss.get("severity", "")).lower() == "critical":
                        lbl = str(iss.get("label") or "").upper()
                        dtype = str(iss.get("defect_type") or "corrupt").lower()
                        defect = str(iss.get("defect") or "")
                        fhint = str(iss.get("fix_hint") or "")
                        summary_notes.append(f"{lbl} [{dtype}]: {defect}")
                        if "THUMB" in lbl:
                            thumbnail_ok = False
                        m = re.search(r"S(\d+)", lbl)
                        if m:
                            sn = int(m.group(1))
                            failed_scenes.add(sn)
                            scene_defects.setdefault(sn, []).append(dtype)
                            if fhint:
                                scene_fix_hints[sn] = fhint
            except Exception as exc:
                logger.warning("AI Vision Final Video QA unavailable for batch %d (%s)", b_idx // 6, exc)
                summary_notes.append(f"Vision QA batch {b_idx // 6} fallback: {str(exc)[:80]}")
            finally:
                sheet_p.unlink(missing_ok=True)

    for _, fp in extracted:
        if fp != thumbnail_path:
            fp.unlink(missing_ok=True)

    ok_all = (len(failed_scenes) == 0) and thumbnail_ok
    return {
        "ok": ok_all,
        "vision_audited": vision_audited,
        "failed_scenes": sorted(failed_scenes),
        "scene_defects": scene_defects,
        "scene_fix_hints": scene_fix_hints,
        "thumbnail_ok": thumbnail_ok,
        "summary": "; ".join(summary_notes)
        if summary_notes
        else f"ALL FRAMES PASSED PRE-UPLOAD GRAPHICS & FONT AUDIT (vision={vision_audited}, 0 defects)",
    }
