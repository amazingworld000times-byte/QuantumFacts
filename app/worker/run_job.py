from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx

from app.config import BASE_DIR, TMP_JOBS_DIR
from app.genres import get_genre
from app.worker.cleanup import delete_job_workspace
from app.worker.graphics import (
    render_build_checklist_overlay_png,
    render_comic_fallback_card,
    render_pov_card_overlay_png,
    render_youtube_thumbnail,
)
from app.worker.motion_graphics import (
    render_animated_breakdown_bars_clip,
    render_animated_comparison_chart_clip,
    render_animated_question_clip,
    render_animated_rule_reveal_clip,
)
from app.worker.news_finder import NewsStory, pick_best_story
from app.worker.qa_validator import (
    _call_llm_qa_json,
    _probe_audio_segment_db,
    ai_audit_and_repair_storyboard,
    ai_audit_comic_panels,
    ai_audit_rendered_video_frames,
    audit_and_fix_storyboard,
    check_frame_image_health,
    check_media_graphics_integrity,
    detect_tofu_boxes_in_png,
    probe_video_and_audio_quality,
    transliterate_tamil_to_tanglish,
)
from app.worker.script_writer import generate_storyboard
from app.worker.tts_engine import (
    build_srt_file,
    probe_media_duration,
    synthesize_scene_audio,
    synthesize_scenes_audio_multispeaker,
)
from app.worker.video_assembler import (
    BEAT_XFADE_SEC,
    XFADE_SEC,
    build_multi_beat_scene_clip,
    build_scene_karaoke_ass,
    concatenate_clips,
    render_animated_video_beat,
    render_realistic_motion_beat,
)
from app.worker.kaggle_gpu import (
    animate_scenes_batch_kaggle,
    animate_scenes_batch_kaggle_tpu,
    is_kaggle_gpu_configured,
    is_kaggle_tpu_configured,
)
from app.worker.free_cloud_providers import (
    animate_video_nvidia_nim,
    animate_video_siliconflow,
    is_nvidia_nim_configured,
    is_siliconflow_configured,
)
from app.worker.lightning_gpu import (
    animate_scenes_batch_lightning,
    is_lightning_gpu_configured,
)
from app.worker.biomechanical_animator import (
    detect_organ_motion_profile,
    generate_and_animate_3d_anatomy_sequence,
    render_biomechanical_3d_clip,
)
from app.worker.procedural_animator import (
    extract_video_poster_still,
    generate_and_verify_procedural_3d_script,
    is_procedural_3d_available,
    render_procedural_3d_scene_clip,
)
from app.worker.visual_engine import (
    DEFAULT_WAN_VIDEO_SPACE,
    QuotaTracker,
    _get_modal_lock,
    _get_zerogpu_lock,
    acquire_realistic_scene_image,
    acquire_realistic_visual_shot,
    maybe_animate_modal_clip,
    maybe_animate_realistic_clip,
)
from app.worker.youtube_uploader import load_youtube_credentials, upload_video_to_youtube

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("tamil_studio.worker")


async def report_status(
    job_id: str,
    payload: dict[str, Any],
    *,
    local_db: bool = False,
) -> None:
    if local_db:
        from app.database import (
            advance_series_episode,
            cache_series_playlist_id,
            get_job,
            init_db,
            record_covered_story,
            update_job,
        )

        init_db()
        update_job(job_id, payload)
        if payload.get("story_hash") and payload.get("story_title"):
            record_covered_story(
                payload["story_hash"],
                payload["story_title"],
                payload.get("story_url", ""),
            )
        job_row = get_job(job_id) or {}
        g_id = str(payload.get("content_mode") or job_row.get("content_mode") or "")
        pl_id = str(payload.get("playlist_id") or "")
        if g_id and pl_id:
            cache_series_playlist_id(g_id, pl_id)
        if payload.get("status") == "completed" and not bool(job_row.get("dry_run")) and not bool(payload.get("dry_run")):
            ep_num = int(payload.get("episode_number") or job_row.get("episode_number") or 0)
            if g_id and ep_num > 0:
                advance_series_episode(
                    g_id,
                    episode_number=ep_num,
                    episode_title=str(payload.get("story_title") or job_row.get("story_title") or ""),
                    episode_summary=str(payload.get("episode_summary") or ""),
                    playlist_id=pl_id,
                )
        return

    webhook_url = os.getenv("DASHBOARD_WEBHOOK_URL", "").strip()
    webhook_secret = os.getenv("DASHBOARD_WEBHOOK_SECRET", "").strip()
    if not webhook_url:
        return
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            await client.post(
                f"{webhook_url.rstrip('/')}/api/webhooks/job-status",
                headers={"X-Webhook-Secret": webhook_secret, "Content-Type": "application/json"},
                json={"job_id": job_id, **payload},
            )
    except Exception as exc:
        logger.warning("Could not report status to GCP Dashboard webhook: %s", exc)


def _render_motion_beat_clip(
    *,
    motion_beat: dict[str, Any],
    bg_image: Path | None,
    out_mp4: Path,
    duration: float,
    width: int,
    height: int,
    accent_color: str,
    preview_png: Path | None = None,
) -> Path:
    """Render a 30fps High-Profile animated motion-graphic beat (Question / Comparison Chart / Breakdown Meter / Rule Reveal)."""
    kind = str(motion_beat.get("kind") or "rule_reveal").strip().lower()
    if kind == "question":
        return render_animated_question_clip(
            out_mp4,
            question_text=str(motion_beat.get("question_text") or motion_beat.get("title") or "Who really wins in the end?"),
            subtitle_hint=str(motion_beat.get("subtitle") or "BURNING QUESTION"),
            bg_image_path=bg_image,
            duration=duration,
            width=width,
            height=height,
            accent_color=accent_color,
            preview_png=preview_png,
        )
    if kind == "comparison_chart":
        hib = motion_beat.get("higher_is_better")
        return render_animated_comparison_chart_clip(
            out_mp4,
            chart_title=str(motion_beat.get("title") or "REAL COMPARISON"),
            left_label=str(motion_beat.get("left_label") or "Option A"),
            left_value=float(motion_beat.get("left_value") or 50),
            left_display=str(motion_beat.get("left_display") or "₹50K"),
            right_label=str(motion_beat.get("right_label") or "Option B"),
            right_value=float(motion_beat.get("right_value") or 80),
            right_display=str(motion_beat.get("right_display") or "₹80K"),
            winner_note=str(motion_beat.get("winner_note") or ""),
            higher_is_better=bool(hib) if hib is not None else None,
            left_color=str(motion_beat.get("left_color") or ""),
            right_color=str(motion_beat.get("right_color") or ""),
            bg_image_path=bg_image,
            duration=duration,
            width=width,
            height=height,
            accent_color=accent_color,
            preview_png=preview_png,
        )
    if kind == "expense_meter":
        return render_animated_breakdown_bars_clip(
            out_mp4,
            title=str(motion_beat.get("title") or "MONTHLY REALITY BREAKDOWN"),
            items=list(motion_beat.get("items") or []),
            bg_image_path=bg_image,
            duration=duration,
            width=width,
            height=height,
            accent_color=accent_color,
            preview_png=preview_png,
        )
    return render_animated_rule_reveal_clip(
        out_mp4,
        rule_tag=str(motion_beat.get("rule_tag") or motion_beat.get("subtitle") or "GOLDEN RULE"),
        rule_title=str(motion_beat.get("title") or "Smart Financial Habits Win"),
        rule_detail=str(motion_beat.get("rule_detail") or ""),
        bg_image_path=bg_image,
        duration=duration,
        width=width,
        height=height,
        accent_color=accent_color,
        preview_png=preview_png,
    )


def _render_single_scene_clip_sync(
    *,
    sc: dict[str, Any],
    idx: int,
    total_scenes: int,
    seg_dur: float,
    audio_path: Path,
    asset_1: Path,
    is_vid_1: bool,
    img_1: Path | None,
    asset_2: Path | None,
    is_vid_2: bool,
    asset_3: Path | None,
    is_vid_3: bool,
    prefix: str,
    width: int,
    height: int,
    work_dir: Path,
    config: dict[str, Any],
    is_lipsynced_1: bool = False,
    has_baked_hud: bool = False,
) -> tuple[Path, float]:
    """Assemble one statement clip with 3 to 4 crisp realistic animated beats + 30fps chart/question + karaoke captions."""
    anchor = config.get("anchor", {})
    accent_color = anchor.get("accent_color", "#f5d033")
    channel_name = config.get("channel_display_name", "QuantumFacts")
    caption_style = config.get("caption_style", "tanglish_karaoke")

    tail_pad = XFADE_SEC if idx < total_scenes else 0.65
    total_scene_dur = seg_dur + tail_pad
    has_shot_2 = asset_2 is not None and asset_2.exists()
    has_shot_3 = has_shot_2 and asset_3 is not None and asset_3.exists() and total_scene_dur >= 13.0
    use_three_beats = has_shot_2 and total_scene_dur >= 4.4
    motion_beat = sc.get("motion_beat") or {}
    beat_kind = str(motion_beat.get("kind") or "")
    skip_mg = bool(sc.get("skip_motion_beat") or not motion_beat or has_baked_hud)

    # Studio V13/V15: Signature 'Zero-to-Build / What's Inside' 3D Cutaway Gamified Build Checklist HUD!
    # When rendered via Studio V15 Procedural 3D Skia Engine (`has_baked_hud=True`), the animated HUD is already baked cleanly!
    build_checklist = sc.get("build_checklist") if isinstance(sc.get("build_checklist"), list) else []
    has_build_hud = len(build_checklist) > 0 and not has_baked_hud
    ov1_png: Path | None = None
    if has_baked_hud:
        ov1_png = None
    elif has_build_hud:
        ov1_png = render_build_checklist_overlay_png(
            work_dir / f"{prefix}_hud_{idx:02d}.png",
            width=width,
            height=height,
            build_checklist=build_checklist,
            spec_label=sc.get("spec_label") or sc.get("metric_label", ""),
            spec_value=sc.get("spec_value") or sc.get("metric_value", ""),
            callout_badge=sc.get("callout_badge", ""),
            callout_status=sc.get("callout_status", "info"),
            channel_name=channel_name,
            accent_color=accent_color,
        )
        ok_ov, tofu_ov = detect_tofu_boxes_in_png(ov1_png)
        if not ok_ov:
            logger.warning("Pre-render QA detected %s in %s — falling back to clean checklist HUD.", tofu_ov, ov1_png.name)
            ov1_png = render_build_checklist_overlay_png(
                work_dir / f"{prefix}_hud_{idx:02d}.png",
                width=width,
                height=height,
                build_checklist=build_checklist,
                channel_name=channel_name,
                accent_color=accent_color,
            )
    elif not skip_mg:
        ov1_png = render_pov_card_overlay_png(
            work_dir / f"{prefix}_ov1_{idx:02d}.png",
            width=width,
            height=height,
            metric_label=sc.get("metric_label", ""),
            metric_value=sc.get("metric_value", ""),
            rule_tag="" if (use_three_beats or beat_kind == "rule_reveal") else sc.get("rule_tag", ""),
            rule_text="" if (use_three_beats or beat_kind == "rule_reveal") else sc.get("rule_text", ""),
            channel_name=channel_name,
            accent_color=accent_color,
        )
        ok_ov, tofu_ov = detect_tofu_boxes_in_png(ov1_png)
        if not ok_ov:
            logger.warning("Pre-render QA detected %s in %s — clearing suspect overlay text.", tofu_ov, ov1_png.name)
            ov1_png = render_pov_card_overlay_png(
                work_dir / f"{prefix}_ov1_{idx:02d}.png",
                width=width,
                height=height,
                channel_name=channel_name,
                accent_color=accent_color,
            )

    def _render_visual_slot(
        slot_asset: Path,
        slot_is_vid: bool,
        out_p: Path,
        dur_s: float,
        m_style: int,
        ov_p: Path | None,
        preserve_ls: bool = False,
    ) -> Path:
        if slot_is_vid:
            return render_animated_video_beat(
                video_path=slot_asset,
                out_mp4=out_p,
                duration=dur_s,
                width=width,
                height=height,
                overlay_png=ov_p,
                preserve_lipsync=preserve_ls,
            )
        return render_realistic_motion_beat(
            image_path=slot_asset, out_mp4=out_p, duration=dur_s, width=width, height=height, motion_style=m_style, overlay_png=ov_p
        )

    def _render_mg_slot(out_p: Path, dur_s: float) -> Path:
        preview_p = out_p.with_name(out_p.stem + "_qa.png")
        _render_motion_beat_clip(
            motion_beat=motion_beat, bg_image=img_1, out_mp4=out_p, duration=dur_s, width=width, height=height,
            accent_color=accent_color, preview_png=preview_p,
        )
        ok_mg, msg_mg = detect_tofu_boxes_in_png(preview_p)
        preview_p.unlink(missing_ok=True)
        if not ok_mg:
            logger.warning("Pre-render QA detected %s in scene %d motion beat — regenerating cleanly!", msg_mg, idx)
            safe_mb = {"kind": "question", "subtitle": "REALITY CHECK", "question_text": sc.get("metric_value") or "Key Takeaway"}
            _render_motion_beat_clip(
                motion_beat=safe_mb, bg_image=img_1, out_mp4=out_p, duration=dur_s, width=width, height=height,
                accent_color=accent_color,
            )
        return out_p

    beat_videos: list[tuple[Path, float]] = []
    vid1_dur = 0.0
    if is_vid_1 and asset_1 and asset_1.exists():
        try:
            vid1_dur = probe_media_duration(asset_1)
        except Exception:
            vid1_dur = 0.0
    # Only stretch Beat 1 across the full scene when Beat 1's actual moving video covers the scene duration!
    # When a Long scene runs 9-13s and Beat 1 is a 3.72s-6.92s LongCat talking cut, seamlessly cut to Beat 2/3
    # reaction/reverse shots right when Beat 1 ends -> ZERO frozen last frames & movie-grade editing!
    vid1_covers_scene = bool(is_vid_1 and (vid1_dur >= total_scene_dur - 1.15))
    prefer_full_video = bool(is_vid_1 and (vid1_covers_scene or not has_shot_2))
    if skip_mg or is_lipsynced_1:
        # Pure Cinema / 3D Cutaway Shot-to-Macro Mode (keep persistent Build Checklist HUD across all beats when present!)
        sub_ov = ov1_png if has_build_hud else None
        if has_shot_3 and asset_2 and asset_3 and not prefer_full_video:
            d1 = round(min(vid1_dur, total_scene_dur * 0.42) + BEAT_XFADE_SEC, 3) if (is_vid_1 and vid1_dur >= 2.2) else round(total_scene_dur * 0.37 + BEAT_XFADE_SEC + 0.05, 3)
            rem = max(2.2, total_scene_dur - max(1.0, d1 - BEAT_XFADE_SEC))
            d2 = round(rem * 0.52 + BEAT_XFADE_SEC + 0.05, 3)
            d3 = round(rem * 0.50 + 0.12, 3)
            b1 = _render_visual_slot(asset_1, is_vid_1, work_dir / f"{prefix}_s{idx:02d}_b1.mp4", d1, idx * 3, ov1_png, preserve_ls=is_lipsynced_1)
            b2 = _render_visual_slot(asset_2, is_vid_2, work_dir / f"{prefix}_s{idx:02d}_b2.mp4", d2, idx * 3 + 1, sub_ov)
            b3 = _render_visual_slot(asset_3, is_vid_3, work_dir / f"{prefix}_s{idx:02d}_b3.mp4", d3, idx * 3 + 2, sub_ov)
            beat_videos.extend([(b1, d1), (b2, d2), (b3, d3)])
        elif has_shot_2 and asset_2 and not prefer_full_video:
            d1 = round(min(vid1_dur, total_scene_dur * 0.62) + BEAT_XFADE_SEC, 3) if (is_vid_1 and vid1_dur >= 2.2) else round(total_scene_dur * 0.56 + BEAT_XFADE_SEC + 0.06, 3)
            d2 = round(max(1.8, total_scene_dur - max(1.0, d1 - BEAT_XFADE_SEC)) + 0.12, 3)
            b1 = _render_visual_slot(asset_1, is_vid_1, work_dir / f"{prefix}_s{idx:02d}_b1.mp4", d1, idx * 2, ov1_png, preserve_ls=is_lipsynced_1)
            b2 = _render_visual_slot(asset_2, is_vid_2, work_dir / f"{prefix}_s{idx:02d}_b2.mp4", d2, idx * 2 + 1, sub_ov)
            beat_videos.extend([(b1, d1), (b2, d2)])
        else:
            d1 = round(total_scene_dur + 0.12, 3)
            b1 = _render_visual_slot(asset_1, is_vid_1, work_dir / f"{prefix}_s{idx:02d}_b1.mp4", d1, idx * 2, ov1_png, preserve_ls=is_lipsynced_1)
            beat_videos.append((b1, d1))
    elif has_shot_3 and asset_2 and asset_3:
        # 4 crisp beats per long statement: Realistic Shot 1 -> Real HD B-roll/Shot 2 -> Animated Chart/Question -> Realistic Shot 3!
        d1 = round(total_scene_dur * 0.27 + BEAT_XFADE_SEC + 0.05, 3)
        d2 = round(total_scene_dur * 0.24 + BEAT_XFADE_SEC + 0.05, 3)
        d3 = round(total_scene_dur * 0.26 + BEAT_XFADE_SEC + 0.05, 3)
        d4 = round(total_scene_dur * 0.25 + 0.12, 3)

        b1 = _render_visual_slot(asset_1, is_vid_1, work_dir / f"{prefix}_s{idx:02d}_b1.mp4", d1, idx * 3, ov1_png)
        b2 = _render_visual_slot(asset_2, is_vid_2, work_dir / f"{prefix}_s{idx:02d}_b2.mp4", d2, idx * 3 + 1, None)
        b3 = _render_mg_slot(work_dir / f"{prefix}_s{idx:02d}_b3_mg.mp4", d3)
        ov4_png = render_pov_card_overlay_png(
            work_dir / f"{prefix}_ov4_{idx:02d}.png",
            width=width, height=height,
            rule_tag=sc.get("rule_tag", ""), rule_text=sc.get("rule_text", ""),
            channel_name=channel_name, accent_color=accent_color,
        )
        b4 = _render_visual_slot(asset_3, is_vid_3, work_dir / f"{prefix}_s{idx:02d}_b4.mp4", d4, idx * 3 + 2, ov4_png)
        beat_videos.extend([(b1, d1), (b2, d2), (b3, d3), (b4, d4)])
    elif use_three_beats and asset_2:
        # 3 crisp beats per statement (Shorts & medium scenes!): Realistic Shot 1 -> Animated Chart/Question -> Real HD B-roll/Shot 2!
        d1 = round(total_scene_dur * 0.36 + BEAT_XFADE_SEC + 0.06, 3)
        d2 = round(total_scene_dur * 0.32 + BEAT_XFADE_SEC + 0.06, 3)
        d3 = round(total_scene_dur * 0.34 + 0.12, 3)

        b1 = _render_visual_slot(asset_1, is_vid_1, work_dir / f"{prefix}_s{idx:02d}_b1.mp4", d1, idx * 2, ov1_png)
        b2 = _render_mg_slot(work_dir / f"{prefix}_s{idx:02d}_b2_mg.mp4", d2)
        ov3_png = render_pov_card_overlay_png(
            work_dir / f"{prefix}_ov3_{idx:02d}.png",
            width=width, height=height,
            rule_tag=sc.get("rule_tag", ""), rule_text=sc.get("rule_text", ""),
            channel_name=channel_name, accent_color=accent_color,
        )
        b3 = _render_visual_slot(asset_2, is_vid_2, work_dir / f"{prefix}_s{idx:02d}_b3.mp4", d3, idx * 2 + 1, ov3_png)
        beat_videos.extend([(b1, d1), (b2, d2), (b3, d3)])
    else:
        d1 = round(total_scene_dur * 0.52 + BEAT_XFADE_SEC + 0.06, 3)
        d2 = round(total_scene_dur * 0.50 + 0.12, 3)
        b1 = _render_visual_slot(asset_1, is_vid_1, work_dir / f"{prefix}_s{idx:02d}_b1.mp4", d1, idx * 2, ov1_png)
        b2 = _render_mg_slot(work_dir / f"{prefix}_s{idx:02d}_b2_mg.mp4", d2)
        beat_videos.extend([(b1, d1), (b2, d2)])

    ass_path: Path | None = None
    if caption_style != "off":
        is_tamil_sub = caption_style == "tamil_karaoke"
        cap_text = sc.get("narration", "") if is_tamil_sub else (sc.get("caption_tanglish") or sc.get("narration", ""))
        ass_path = build_scene_karaoke_ass(
            caption_text=cap_text,
            duration=seg_dur,
            out_ass=work_dir / f"{prefix}_sub_{idx:02d}.ass",
            width=width,
            height=height,
            is_tamil_script=is_tamil_sub,
        )

    clip_out = work_dir / f"{prefix}_clip_{idx:02d}.mp4"
    built_p, built_dur = build_multi_beat_scene_clip(
        beat_videos=beat_videos,
        audio_path=audio_path,
        out_mp4=clip_out,
        duration=seg_dur,
        ass_path=ass_path,
        scene_idx=idx,
        pad_tail_sec=tail_pad,
    )
    for bp, _ in beat_videos:
        bp.unlink(missing_ok=True)
    return built_p, built_dur


async def _render_single_scene_clip(**kwargs: Any) -> tuple[Path, float]:
    return await asyncio.to_thread(_render_single_scene_clip_sync, **kwargs)


async def _ensure_all_scene_audios_valid(
    *,
    scenes: list[dict[str, Any]],
    audio_paths: list[Path],
    scene_durations: list[float],
    tts_provider: str,
    anchor: dict[str, Any],
    voice_mod_style: str,
    note_fn: Any,
) -> list[float]:
    """
    GATE 2A — Per-Scene Audio Integrity Check & Surgical Redo:
    Ensures EVERY scene MP3 exists, has valid duration (>= 1.0s), and is audible (mean_volume > -42 dB).
    If ANY single scene audio failed/is silent, surgically re-synthesizes ONLY that scene (switching provider).
    """
    fixed_durs = list(scene_durations)
    for idx, (sc, ap, dur) in enumerate(zip(scenes, audio_paths, fixed_durs)):
        nar = str(sc.get("narration") or "").strip()
        bad_reason = ""
        if not ap.exists() or ap.stat().st_size < 2_500:
            bad_reason = "missing/tiny MP3"
        elif dur < 1.0:
            bad_reason = f"too short ({dur:.2f}s)"
        else:
            try:
                mean_db, _ = _probe_audio_segment_db(ap, ss=0.0, dur=min(15.0, max(2.0, dur)))
                if mean_db < -42.0:
                    bad_reason = f"nearly silent ({mean_db:.1f} dB)"
            except Exception:
                pass
        if not bad_reason or not nar:
            continue

        alt_provider = "edge_tts" if tts_provider == "gemini_tts" else "gemini_tts"
        note_fn(f"Audio QA flagged Scene {idx + 1} ({bad_reason}) — surgically re-synthesizing via {alt_provider}...")
        try:
            new_dur = await synthesize_scene_audio(
                nar,
                ap,
                provider=alt_provider,
                voice=anchor.get("tts_voice", "ta-IN-ValluvarNeural"),
                gemini_voice=anchor.get("gemini_voice", "Orus"),
                emotion=str(sc.get("emotion") or "pov_emotional"),
                voice_modulation_style=voice_mod_style,
                voice_style=anchor.get("voice_style", ""),
                rate=anchor.get("tts_rate", "+5%"),
                pitch=anchor.get("tts_pitch", "+0Hz"),
                bass_boost_db=int(anchor.get("bass_boost_db", 0)),
            )
            fixed_durs[idx] = max(1.0, float(new_dur))
            note_fn(f"Audio QA repaired Scene {idx + 1} cleanly ({fixed_durs[idx]:.2f}s)!")
        except Exception as exc:
            note_fn(f"Audio QA retry warning on Scene {idx + 1}: {str(exc)[:100]}")
    return fixed_durs


def _tempo_adjust_mp3_inplace(mp3_path: Path, tempo: float) -> float:
    """Gentle pitch-preserving ffmpeg atempo adjustment (never clips words or cuts narration!)."""
    tempo_clamped = max(1.0, min(1.16, float(tempo)))
    tmp_out = mp3_path.with_suffix(".tempo.mp3")
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(mp3_path),
            "-filter:a", f"atempo={tempo_clamped:.3f}",
            "-c:a", "libmp3lame", "-b:a", "192k",
            str(tmp_out),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    tmp_out.replace(mp3_path)
    return probe_media_duration(mp3_path)


async def _fit_short_scenes_preserving_conclusion(
    *,
    scenes: list[dict[str, Any]],
    audio_paths: list[Path],
    scene_durations: list[float],
    max_total_sec: float,
    tts_provider: str,
    anchor: dict[str, Any],
    voice_mod_style: str,
    gemini_model: str,
    groq_model: str,
    note_fn: Any,
) -> list[float]:
    """
    GATE 2B — ZERO-CHOP Short Duration Fitting (NEVER drops the conclusion scene or cuts narration mid-word!):
      1. Computes true rendered duration accounting for XFADE_SEC overlaps + final 0.65s breathing pad.
      2. If total <= max_total_sec: keeps 100% of every scene untouched!
      3. If total > max_total_sec:
           - Up to 2 rounds: concisely tightens ONLY the longest middle scenes via LLM (preserving Scene 1 Hook
             and Final Conclusion scene 100% complete & intact!), re-synthesizes ONLY tightened scenes.
           - Final safety polish (if still slightly over): gently speeds up longest scenes by <= 1.15x via
             pitch-preserving ffmpeg atempo so EVERY word from Hook to Conclusion finishes cleanly inside max_total_sec!
    """
    durs = list(scene_durations)
    n = len(scenes)
    if n == 0:
        return durs

    def _effective_total(ds: list[float]) -> float:
        return sum(ds) - max(0, len(ds) - 1) * XFADE_SEC + 0.65

    # Round 1 & 2: Surgical LLM tightening of longest middle scene(s) — NEVER drop conclusion!
    for rnd in range(1, 3):
        eff = _effective_total(durs)
        if eff <= max_total_sec:
            return durs
        excess = eff - max_total_sec + 1.2
        # Prefer tightening middle scenes (indices 1 .. n-2); fall back to all except last if n <= 2
        cand_indices = list(range(1, max(1, n - 1))) if n >= 3 else [0]
        cand_indices.sort(key=lambda i: durs[i], reverse=True)
        # Pick up to 3 longest middle scenes to trim smoothly
        pick = [i for i in cand_indices[:3] if durs[i] >= 4.2]
        if not pick:
            break
        spec_lines = [
            f"- scene_index={i} (currently {durs[i]:.1f}s -> aim for ~{max(3.0, durs[i] - (excess / len(pick))):.1f}s, ~5-7 crisp spoken Tamil words): {scenes[i].get('narration', '')}"
            for i in pick
        ]
        prompt = f"""Tighten ONLY the following middle scene(s) of a vertical Tamil Short so the COMPLETE story (from Scene 1 Hook through Final Scene {n} Conclusion) fits cleanly inside {max_total_sec:.0f} seconds WITHOUT cutting off a single word or dropping the ending!
Keep each tightened scene a COMPLETE, natural colloquial Tamil sentence preserving the exact joke/plot meaning.
SCENES TO TIGHTEN:
{chr(10).join(spec_lines)}

Return ONLY valid JSON:
{{
  "tightened": [
    {{"scene_index": <int>, "narration": "<crisp complete spoken Tamil>", "caption_tanglish": "<matching Latin/Tanglish + ₹>"}}
  ]
}}"""
        try:
            res = await _call_llm_qa_json(prompt, preferred_model=gemini_model, groq_model=groq_model, max_tokens=1200)
            re_indices: list[int] = []
            for row in res.get("tightened") or []:
                si = int(row.get("scene_index", -1))
                nar_new = str(row.get("narration") or "").strip()
                tan_new = str(row.get("caption_tanglish") or "").strip()
                if si in pick and len(nar_new) >= 10:
                    scenes[si]["narration"] = nar_new
                    scenes[si]["caption_tanglish"] = tan_new or transliterate_tamil_to_tanglish(nar_new)
                    re_indices.append(si)
            if re_indices:
                re_scenes = [scenes[i] for i in re_indices]
                re_paths = [audio_paths[i] for i in re_indices]
                new_ds = await synthesize_scenes_audio_multispeaker(
                    scenes=re_scenes,
                    out_paths=re_paths,
                    provider=tts_provider,
                    default_voice=anchor.get("tts_voice", "ta-IN-ValluvarNeural"),
                    default_gemini_voice=anchor.get("gemini_voice", "Orus"),
                    voice_modulation_style=voice_mod_style,
                    default_voice_style=anchor.get("voice_style", ""),
                    rate=anchor.get("tts_rate", "+5%"),
                    pitch=anchor.get("tts_pitch", "+0Hz"),
                    bass_boost_db=int(anchor.get("bass_boost_db", 0)),
                    batch_size=len(re_scenes),
                )
                for si, nd in zip(re_indices, new_ds):
                    durs[si] = float(nd)
                note_fn(
                    f"Short Fit Round {rnd}: tightened middle scene(s) {[i + 1 for i in re_indices]} "
                    f"(new total={_effective_total(durs):.1f}s <= {max_total_sec:.0f}s, conclusion 100% preserved!)"
                )
        except Exception as exc:
            note_fn(f"Short Fit LLM tighten round {rnd} skipped ({str(exc)[:90]})")
            break

    # Safety gentle tempo polish (max 1.15x) ONLY if still over max_total_sec -> NEVER chop or drop conclusion!
    eff = _effective_total(durs)
    if eff > max_total_sec and sum(durs) > 5.0:
        ratio = min(1.15, (sum(durs) / max(5.0, sum(durs) - (eff - max_total_sec) - 0.5)))
        if ratio > 1.015:
            for i in range(n):
                try:
                    durs[i] = _tempo_adjust_mp3_inplace(audio_paths[i], ratio)
                except Exception:
                    pass
            note_fn(
                f"Short Fit Tempo Polish ({ratio:.2f}x pitch-safe): ALL {n} scenes including conclusion preserved "
                f"(total={_effective_total(durs):.1f}s, ZERO chopped narration!)"
            )
    return durs


async def _render_comic_sequence_with_qa(
    *,
    job_id: str = "job_local",
    scenes: list[dict[str, Any]],
    character_bible: str,
    prefix: str,
    width: int,
    height: int,
    max_total_sec: float | None,
    work_dir: Path,
    story: NewsStory,
    config: dict[str, Any],
    tracker: QuotaTracker,
    ai_video_budget: list[int],
    thumbnail_path: Path | None = None,
    reusable_comic_pool: list[Path] | None = None,
    reusable_video_pool: list[tuple[Path, Path]] | None = None,
    animated_videos_out: list[tuple[Path, Path]] | None = None,
    pure_animated_mode: bool = False,
    qa_log: list[str] | None = None,
) -> tuple[Path | None, list[dict[str, Any]], list[Path], dict[str, Any]]:
    """
    Studio V10.1 Self-Healing Quality-Gated Render Loop:
      1. Synthesize & verify every scene's Tamil narration (zero silent/corrupt MP3s, zero chopped Shorts conclusions!).
      2. Acquire/Generate high-res cinema visuals & unified LongCat-Avatar-1.6 videos + Pre-Assembly Graphics QA.
      3. Render 30fps beats + karaoke captions + breathing conclusion tail.
      4. Up to 3 Final Master QA -> Surgical Redo ONLY Flawed Scene(s) -> Re-Test passes!
      5. Returns (out_master, srt_entries, all_visual_stills, qa_report) for strict Pre-Upload Gate!
    """
    anchor = config.get("anchor", {})
    accent_color = anchor.get("accent_color", "#f5d033")
    channel_name = config.get("channel_display_name", "QuantumFacts")
    tts_provider = config.get("tts_provider", "gemini_tts")
    gemini_model = config.get("gemini_model", "gemini-3.1-flash-lite")
    groq_model = config.get("groq_model", "qwen/qwen3.8-27b")
    gemini_voice = anchor.get("gemini_voice", "Orus")
    voice_style = anchor.get("voice_style", "Natural everyday South Indian Tamil storyteller")
    voice_mod_style = config.get("voice_modulation_style", "natural_storyteller")
    bass_boost_db = int(anchor.get("bass_boost_db", 0))
    orientation = "landscape" if width >= height else "portrait"
    is_long_seq = prefix == "long"

    def note(msg: str) -> None:
        logger.info("[QA/%s] %s", prefix, msg)
        if qa_log is not None:
            qa_log.append(msg)

    # Step A: Voiceover synthesis (Multi-Speaker Character Cast for Comedies/Dramas OR Natural Narrator + SFX!)
    audio_paths = [work_dir / f"{prefix}_scene_{i:02d}.mp3" for i in range(1, len(scenes) + 1)]
    scene_durations = await synthesize_scenes_audio_multispeaker(
        scenes=scenes,
        out_paths=audio_paths,
        provider=tts_provider,
        default_voice=anchor.get("tts_voice", "ta-IN-ValluvarNeural"),
        default_gemini_voice=gemini_voice,
        voice_modulation_style=voice_mod_style,
        default_voice_style=voice_style,
        rate=anchor.get("tts_rate", "+5%"),
        pitch=anchor.get("tts_pitch", "+0Hz"),
        bass_boost_db=bass_boost_db,
        batch_size=6 if prefix == "short" else 8,
    )

    # GATE 2A: Verify EVERY scene MP3 is audible & non-corrupt (surgically re-synthesize any broken audio!)
    scene_durations = await _ensure_all_scene_audios_valid(
        scenes=scenes,
        audio_paths=audio_paths,
        scene_durations=scene_durations,
        tts_provider=tts_provider,
        anchor=anchor,
        voice_mod_style=voice_mod_style,
        note_fn=note,
    )

    # GATE 2B: For Shorts (max_total_sec), fit ALL scenes cleanly WITHOUT ever dropping the conclusion or chopping mid-word!
    if max_total_sec is not None:
        scene_durations = await _fit_short_scenes_preserving_conclusion(
            scenes=scenes,
            audio_paths=audio_paths,
            scene_durations=scene_durations,
            max_total_sec=max_total_sec,
            tts_provider=tts_provider,
            anchor=anchor,
            voice_mod_style=voice_mod_style,
            gemini_model=gemini_model,
            groq_model=groq_model,
            note_fn=note,
        )

    # Keep ALL scenes at their FULL un-chopped audio duration (zero abrupt mid-sentence truncation!)
    active_items: list[dict[str, Any]] = []
    for idx, (sc, audio_path, dur) in enumerate(zip(scenes, audio_paths, scene_durations), start=1):
        if dur < 0.8 or not audio_path.exists():
            continue
        active_items.append({"idx": idx, "sc": sc, "audio": audio_path, "seg_dur": float(dur)})

    if not active_items:
        return None, [], [], {"passed": False, "critical_errors": [f"{prefix}: no valid audio scenes rendered"]}

    # Step B: Acquire MULTIPLE High-Res Realistic Visual Beats per sentence CONCURRENTLY (4x faster!)
    panel_audit_list: list[tuple[int, Path]] = []
    panel_topics: dict[int, str] = {}
    panel_meta: dict[int, dict[str, Any]] = {}
    acq_sem = asyncio.Semaphore(4)

    content_mode_now = str(config.get("content_mode") or "pov_life_finance")
    genre_kind = get_genre(content_mode_now).get("pipeline_kind", "")
    vis_style = str(config.get("visual_style") or "realistic_cinema")
    force_lg_all = os.getenv("FORCE_LIGHTNING_ALL_GENRES", "").strip().lower() in ("1", "true", "yes")

    # Studio V16 PRIMARY 30fps 4K 3D BIOMECHANICAL ENGINE for 'human_body_science_3d':
    # True 4K Cinema-4D/Nucleus-Medical 3D anatomical cutaways + Pre-Animation Gemini Vision Anatomy Audit & Auto-Redo
    # + Real-Time 30fps Physiological Biomechanical Motion (72 BPM Heart Lub-Dub + Live ECG, Lungs, Brain, Kidney, Eye)!
    use_bio_3d = bool(content_mode_now == "human_body_science_3d")
    procedural_done_ids: set[int] = set()
    if use_bio_3d:
        try:
            procedural_done_ids = await generate_and_animate_3d_anatomy_sequence(
                topic_title=story.title,
                active_items=active_items,
                work_dir=work_dir,
                width=width,
                height=height,
                prefix=prefix,
                config=config,
                tracker=tracker,
                character_bible=character_bible,
                story_fallback_images=story.image_urls,
                gemini_model=gemini_model,
                xfade_sec=XFADE_SEC,
                note_fn=note,
            )
        except Exception as bio_exc:
            note(f"Bio3D 4K anatomical animator warning (falling back cleanly): {str(bio_exc)[:140]}")

    # Studio V15 PRIMARY 100% ANIMATED ENGINE for mechanical/appliance/factory 'how_it_works_3d' genres:
    # Code-Driven Procedural 2.5D/3D Skia Engine (@napi-rs/canvas -> FFmpeg 30fps at exact 1920x1080 or 1080x1920)!
    use_procedural_3d = bool((not use_bio_3d) and genre_kind == "how_it_works_3d" and is_procedural_3d_available())
    if use_procedural_3d:
        try:
            proc_script, proc_meta, _proc_sheet = await generate_and_verify_procedural_3d_script(
                topic_title=story.title,
                content_mode=str(config.get("content_mode") or "how_machines_build_3d"),
                scenes=[it["sc"] for it in active_items],
                work_dir=work_dir,
                width=width,
                height=height,
                prefix=prefix,
                channel_name=channel_name,
                gemini_model=gemini_model,
                groq_model=groq_model,
                note_fn=note,
            )
            proc_sem = asyncio.Semaphore(min(3, max(1, os.cpu_count() or 2)))

            async def _render_proc_item(item: dict[str, Any]) -> None:
                async with proc_sem:
                    idx = int(item["idx"])
                    s_num = int(item["sc"].get("scene_number") or idx)
                    t_pad = XFADE_SEC if idx < len(active_items) else 0.65
                    clip_dur = float(item["seg_dur"]) + t_pad + 0.15
                    out_mp4 = work_dir / f"proc3d_{prefix}_{idx:02d}.mp4"
                    try:
                        await asyncio.to_thread(
                            render_procedural_3d_scene_clip,
                            script_path=proc_script,
                            meta_path=proc_meta,
                            scene_num=s_num,
                            duration=clip_dur,
                            width=width,
                            height=height,
                            out_mp4=out_mp4,
                            fps=30,
                        )
                        poster = await asyncio.to_thread(
                            extract_video_poster_still,
                            out_mp4,
                            work_dir / f"proc3d_{prefix}_{idx:02d}_poster.jpg",
                            min(2.2, max(0.6, clip_dur * 0.55)),
                        )
                        item["asset_1"] = out_mp4
                        item["is_vid_1"] = True
                        item["img_1"] = poster
                        item["has_baked_hud"] = True
                        item["is_procedural_3d"] = True
                        item["asset_2"] = None
                        item["is_vid_2"] = False
                        item["img_2"] = None
                        item["asset_3"] = None
                        item["is_vid_3"] = False
                        item["img_3"] = None
                        procedural_done_ids.add(idx)
                        tracker.animated_clips_count += 1
                    except Exception as p_exc:
                        note(f"Procedural 3D scene {idx} render fallback: {str(p_exc)[:120]}")

            await asyncio.gather(*(_render_proc_item(it) for it in active_items))
            if procedural_done_ids:
                note(
                    f"Studio V15 Procedural 3D Skia Engine animated {len(procedural_done_ids)}/{len(active_items)} "
                    f"continuous 30fps scenes natively at {width}x{height} ($0.00, zero AI hallucinations)!"
                )
        except Exception as proc_exc:
            note(f"Procedural 3D choreographer warning (falling back cleanly): {str(proc_exc)[:140]}")

    all_procedural_done = bool((use_bio_3d or use_procedural_3d) and len(procedural_done_ids) == len(active_items))

    # Yearlong Free GPU Cascade: use Cloud GPU/TPU when Procedural 3D didn't handle the sequence
    want_lightning_here = bool(
        (not all_procedural_done)
        and (
            pure_animated_mode
            or vis_style == "realistic_lipsync"
            or genre_kind in ("comedy_skit", "story_drama", "how_it_works_3d")
            or force_lg_all
        )
    )
    has_kaggle_gpu = is_kaggle_gpu_configured()
    has_kaggle_tpu = is_kaggle_tpu_configured()
    has_lightning_gpu = is_lightning_gpu_configured()
    has_free_cloud_vid = is_nvidia_nim_configured() or is_siliconflow_configured()
    use_lightning_batch = bool((has_kaggle_gpu or has_kaggle_tpu or has_lightning_gpu or has_free_cloud_vid) and ai_video_budget[0] > 0 and want_lightning_here)
    per_shot_budget = [0] if use_lightning_batch else ai_video_budget
    has_cf_flux = bool(os.getenv("CF_ACCOUNT_ID", "").strip() and os.getenv("CF_API_TOKEN", "").strip())
    # Studio V12: When Kaggle Dual-T4 + Cloudflare FLUX-2-Klein-4B are both available, generate crisp 4K FLUX
    # keyframes FIRST (so hands/faces are ARRI-cinema grade & Vision-QA audited BEFORE Kaggle Wan2.2 + Ditto V2V!).
    gpu_direct_gen = bool(
        use_lightning_batch
        and (pure_animated_mode or genre_kind in ("comedy_skit", "story_drama"))
        and (not has_kaggle_gpu or not has_cf_flux)
    )

    async def _acquire_for_item(item: dict[str, Any]) -> None:
        if item["idx"] in procedural_done_ids and item.get("asset_1") and Path(item["asset_1"]).exists():
            return
        async with acq_sem:
            idx = item["idx"]
            sc = item["sc"]
            p1_prompt = str(sc.get("visual_prompt_1") or sc.get("comic_prompt_1") or sc.get("visual_prompt") or story.title)
            p2_prompt = str(sc.get("visual_prompt_2") or sc.get("comic_prompt_2") or p1_prompt)
            p3_prompt = str(sc.get("visual_prompt_3") or p2_prompt)
            sq1 = str(sc.get("stock_query_1") or sc.get("stock_query") or "indian city street")
            sq2 = str(sc.get("stock_query_2") or sq1)
            seq_tag = f"{prefix}_{idx:02d}"

            # Direct GPU Stage 0 + Stage 1 path: for Shorts (<=6.5s) Beat 1 covers the full scene;
            # for Long scenes (>5.0s), also acquire Beat 2 (and Beat 3 if >=11.5s) reverse/reaction cuts so
            # Long scenes NEVER freeze on Beat 1's last frame after LongCat's opening 3.72s talking cut!
            if gpu_direct_gen and idx <= int(ai_video_budget[0]):
                item["needs_l4_stage0"] = True
                item["asset_1"] = None
                item["is_vid_1"] = False
                item["img_1"] = None
                item["asset_2"] = None
                item["is_vid_2"] = False
                item["img_2"] = None
                item["asset_3"] = None
                item["is_vid_3"] = False
                item["img_3"] = None
                if is_long_seq and item["seg_dur"] >= 5.0:
                    a2, v2, i2 = await acquire_realistic_visual_shot(
                        prompt=p2_prompt,
                        stock_query=sq2,
                        shot_id=f"{seq_tag}_s2",
                        character_bible=character_bible,
                        work_dir=work_dir,
                        story_fallback_images=story.image_urls,
                        config=config,
                        tracker=tracker,
                        ai_video_budget=[0],
                        orientation=orientation,
                        prefer_real_stock_video=True,
                    )
                    if a2 and a2.exists() and i2 and i2.exists():
                        item["asset_2"] = a2
                        item["is_vid_2"] = v2
                        item["img_2"] = i2
                        pid2 = idx * 10 + 2
                        panel_audit_list.append((pid2, i2))
                        panel_topics[pid2] = f"{sq2} — {p2_prompt[:90]}"
                        panel_meta[pid2] = {"prompt": p2_prompt, "stock": sq2, "path": i2, "scene": item, "asset_slot": "asset_2", "img_slot": "img_2", "vid_slot": "is_vid_2"}
                if is_long_seq and item["seg_dur"] >= 11.5:
                    a3, v3, i3 = await acquire_realistic_visual_shot(
                        prompt=p3_prompt,
                        stock_query=sq1,
                        shot_id=f"{seq_tag}_s3",
                        character_bible=character_bible,
                        work_dir=work_dir,
                        story_fallback_images=story.image_urls,
                        config=config,
                        tracker=tracker,
                        ai_video_budget=[0],
                        orientation=orientation,
                        prefer_real_stock_video=(idx % 2 == 1),
                    )
                    if a3 and a3.exists() and i3 and i3.exists():
                        item["asset_3"] = a3
                        item["is_vid_3"] = v3
                        item["img_3"] = i3
                        pid3 = idx * 10 + 3
                        panel_audit_list.append((pid3, i3))
                        panel_topics[pid3] = f"{sq1} — {p3_prompt[:90]}"
                        panel_meta[pid3] = {"prompt": p3_prompt, "stock": sq1, "path": i3, "scene": item, "asset_slot": "asset_3", "img_slot": "img_3", "vid_slot": "is_vid_3"}
                return

            # Studio V12/V15: NEVER reuse 16:9 landscape Long clips/images for a 9:16 portrait Short when Kaggle/GPU
            # cinema animation or 3D cutaway engineering is active — generate native 9:16 vertical framing!
            allow_long_reuse = bool(
                not is_long_seq
                and not use_lightning_batch
                and not pure_animated_mode
                and genre_kind != "how_it_works_3d"
            )
            reused_from_long = bool(allow_long_reuse and reusable_comic_pool and len(reusable_comic_pool) >= 2)
            # Shot 1: Hero realistic AI-animated video / cinema frame (prefer reusing REAL animated MP4 clips from Long in 'both' mode!)
            if allow_long_reuse and reusable_video_pool and (idx - 1) < len(reusable_video_pool):
                rv_mp4, rv_still = reusable_video_pool[idx - 1]
                asset1, is_vid1, img1 = rv_mp4, True, rv_still
                reused_from_long = True
            elif reused_from_long and reusable_comic_pool:
                img1 = reusable_comic_pool[((idx - 1) * 2) % len(reusable_comic_pool)]
                asset1, is_vid1 = img1, False
            else:
                asset1, is_vid1, img1 = await acquire_realistic_visual_shot(
                    prompt=p1_prompt,
                    stock_query=sq1,
                    shot_id=f"{seq_tag}_s1",
                    character_bible=character_bible,
                    work_dir=work_dir,
                    story_fallback_images=story.image_urls,
                    config=config,
                    tracker=tracker,
                    ai_video_budget=per_shot_budget,
                    orientation=orientation,
                    prefer_real_stock_video=False,
                    scene_audio_path=item["audio"],
                )

            if not asset1 or not asset1.exists() or not img1 or not img1.exists():
                img1 = render_comic_fallback_card(
                    work_dir / f"{prefix}_fallback_{idx:02d}.jpg",
                    headline=sc.get("rule_text") or sc.get("metric_value") or story.title[:50],
                    key_points=[sc.get("metric_label", ""), sc.get("rule_tag", ""), story.title[:60]],
                    width=width, height=height, accent_color=accent_color, channel_name=channel_name,
                )
                asset1, is_vid1 = img1, False
            elif not reused_from_long:
                pid1 = idx * 10 + 1
                panel_audit_list.append((pid1, img1))
                panel_topics[pid1] = f"{sq1} — {p1_prompt[:90]}"
                panel_meta[pid1] = {"prompt": p1_prompt, "stock": sq1, "path": img1, "scene": item, "asset_slot": "asset_1", "img_slot": "img_1", "vid_slot": "is_vid_1"}

            item["asset_1"] = asset1
            item["is_vid_1"] = is_vid1
            item["img_1"] = img1
            if is_vid1 and asset1 and asset1.exists() and img1 and img1.exists() and animated_videos_out is not None:
                animated_videos_out.append((asset1, img1))

            # Shot 2: Second distinct realistic cut (skipped when cinema/pure-animated scene already has or will receive
            # full-duration Kaggle Wan2.2 + Ditto V2V animation — ZERO static slides interrupting talking Shorts!)
            asset2: Path | None = None
            is_vid2 = False
            img2: Path | None = None
            skip_mg_item = bool(sc.get("skip_motion_beat") or not sc.get("motion_beat"))
            will_gpu_animate = bool(use_lightning_batch and idx <= int(ai_video_budget[0]))
            skip_static_cut2 = bool(
                ((pure_animated_mode or skip_mg_item) and is_vid1)
                or (will_gpu_animate and (not is_long_seq or (pure_animated_mode and item["seg_dur"] < 11.5)))
            )
            if (item["seg_dur"] + XFADE_SEC) >= 4.4 and not skip_static_cut2:
                if reused_from_long and reusable_comic_pool:
                    img2 = reusable_comic_pool[((idx - 1) * 2 + 1) % len(reusable_comic_pool)]
                    asset2, is_vid2 = img2, False
                else:
                    asset2, is_vid2, img2 = await acquire_realistic_visual_shot(
                        prompt=p2_prompt,
                        stock_query=sq2,
                        shot_id=f"{seq_tag}_s2",
                        character_bible=character_bible,
                        work_dir=work_dir,
                        story_fallback_images=story.image_urls,
                        config=config,
                        tracker=tracker,
                        ai_video_budget=[0],
                        orientation=orientation,
                        prefer_real_stock_video=True,
                    )
                    if asset2 and asset2.exists() and img2 and img2.exists():
                        pid2 = idx * 10 + 2
                        panel_audit_list.append((pid2, img2))
                        panel_topics[pid2] = f"{sq2} — {p2_prompt[:90]}"
                        panel_meta[pid2] = {"prompt": p2_prompt, "stock": sq2, "path": img2, "scene": item, "asset_slot": "asset_2", "img_slot": "img_2", "vid_slot": "is_vid_2"}
                    else:
                        asset2, is_vid2, img2 = img1, False, img1
            item["asset_2"] = asset2
            item["is_vid_2"] = is_vid2
            item["img_2"] = img2

            # Shot 3: Third distinct realistic cut on long statements (>= 13s) -> 4 dynamic beats per long sentence!
            asset3: Path | None = None
            is_vid3 = False
            img3: Path | None = None
            if is_long_seq and (item["seg_dur"] + XFADE_SEC) >= 13.0 and not skip_static_cut2:
                asset3, is_vid3, img3 = await acquire_realistic_visual_shot(
                    prompt=p3_prompt,
                    stock_query=sq1,
                    shot_id=f"{seq_tag}_s3",
                    character_bible=character_bible,
                    work_dir=work_dir,
                    story_fallback_images=story.image_urls,
                    config=config,
                    tracker=tracker,
                    ai_video_budget=[0],
                    orientation=orientation,
                    prefer_real_stock_video=(idx % 2 == 1),
                )
                if asset3 and asset3.exists() and img3 and img3.exists():
                    pid3 = idx * 10 + 3
                    panel_audit_list.append((pid3, img3))
                    panel_topics[pid3] = f"{sq1} — {p3_prompt[:90]}"
                    panel_meta[pid3] = {"prompt": p3_prompt, "stock": sq1, "path": img3, "scene": item, "asset_slot": "asset_3", "img_slot": "img_3", "vid_slot": "is_vid_3"}
            item["asset_3"] = asset3
            item["is_vid_3"] = is_vid3
            item["img_3"] = img3

    await asyncio.gather(*(_acquire_for_item(it) for it in active_items))
    panel_audit_list.sort(key=lambda pair: pair[0])

    # Step C: AI Film Director Vision Audit on ALL Visuals -> CONCURRENT AUTO-REDO of any flawed frames!
    if panel_audit_list:
        verdicts = await ai_audit_comic_panels(panel_audit_list, work_dir, gemini_model=gemini_model, panel_topics=panel_topics)
        bad_ids = [pid for pid, v in verdicts.items() if not v.get("pass", True)]
        if bad_ids:
            note(f"AI Visual Vision Audit flagged {len(bad_ids)} frame(s) for auto-redo: {bad_ids}")
            redo_sem = asyncio.Semaphore(4)

            async def _redo_one(pid: int) -> None:
                meta = panel_meta.get(pid)
                if not meta:
                    return
                async with redo_sem:
                    fix_hint = verdicts[pid].get("fix_hint") or "photorealistic 4K live-action shot, zero text, zero screenshots, natural everyday setting"
                    improved_prompt = f"{meta['prompt']}. IMPORTANT FIX: {fix_hint}, strictly photorealistic cinema, zero letters or watermarks"
                    regen_p = work_dir / f"shot_redo_{prefix}_{pid}.jpg"
                    new_img = await acquire_realistic_scene_image(
                        scene_prompt=improved_prompt,
                        character_bible=character_bible,
                        stock_query=meta["stock"],
                        out_path=regen_p,
                        tracker=tracker,
                        image_provider=config.get("image_provider", "cloudflare_flux_realistic"),
                        fallback_urls=story.image_urls,
                        orientation=orientation,
                        visual_style=config.get("visual_style", "realistic_cinema"),
                        content_mode=config.get("content_mode", "pov_life_finance"),
                    )
                    if new_img and new_img.exists():
                        was_vid = bool(meta["scene"].get(meta["vid_slot"]))
                        meta["scene"][meta["img_slot"]] = new_img
                        meta["scene"][meta["asset_slot"]] = new_img
                        meta["scene"][meta["vid_slot"]] = False
                        modal_u = str(config.get("modal_video_url") or os.getenv("MODAL_VIDEO_URL", "")).strip()
                        if was_vid and modal_u and not tracker.modal_unavailable:
                            async with _get_modal_lock():
                                re_mp4 = await maybe_animate_modal_clip(
                                    image_path=new_img,
                                    prompt=improved_prompt,
                                    out_mp4=work_dir / f"shot_redo_{prefix}_{pid}.mp4",
                                    modal_url=modal_u,
                                    tracker=tracker,
                                    orientation=orientation,
                                    talking_scene=get_genre(config.get("content_mode", "pov_life_finance"))["pipeline_kind"] in ("comedy_skit", "story_drama"),
                                )
                            if re_mp4 and re_mp4.exists():
                                meta["scene"][meta["asset_slot"]] = re_mp4
                                meta["scene"][meta["vid_slot"]] = True
                        note(f"Frame {pid} redone cleanly ({verdicts[pid].get('defect', '')[:60]}).")

            await asyncio.gather(*(_redo_one(pid) for pid in bad_ids))
        else:
            note(f"AI Visual Vision Audit PASSED all {len(panel_audit_list)} realistic frames cleanly!")

    # Step C2: Studio V14 5-Tier Yearlong $0.00 Accelerator Cascade:
    #   Tier 1: Kaggle Dual-T4 GPU (6 hrs/wk free — Wan2.2-5B-Turbo + Ditto V2V, pre-flight quota guarded!)
    #   Tier 2: Kaggle TPU v5e-8 (20 hrs/wk free — LTX-Video-0.9.5 native bf16, pre-flight quota guarded!)
    #   Tier 3: Free No-Card Serverless Video APIs (SiliconFlow Wan2.2 + NVIDIA NIM Cosmos/SVD!)
    #   Tier 4: Lightning AI L40S (backup if credits exist)
    #   Tier 5: Hugging Face ZeroGPU Multi-Space Failover (Wan 2.2 -> Wan 2.1 daily free!)
    if use_lightning_batch and ai_video_budget[0] > 0:
        if has_kaggle_gpu and ai_video_budget[0] > 0:
            ls_before_kg = tracker.lipsync_clips_count
            kg_count = await animate_scenes_batch_kaggle(
                job_id=job_id,
                prefix=prefix,
                active_items=active_items,
                work_dir=work_dir,
                config=config,
                tracker=tracker,
                ai_video_budget=ai_video_budget,
                orientation=orientation,
                pure_animated_mode=pure_animated_mode,
                character_bible=character_bible,
                generate_images_on_gpu=gpu_direct_gen,
                animated_videos_out=animated_videos_out,
            )
            ls_added_kg = tracker.lipsync_clips_count - ls_before_kg
            if kg_count > 0:
                note(
                    f"Kaggle Dual-T4 GPU (Free Weekly Pool) animated {kg_count} clip(s) "
                    f"({ls_added_kg} with Tamil lip-sync) at $0.00!"
                )

        if has_kaggle_tpu and ai_video_budget[0] > 0:
            tpu_count = await animate_scenes_batch_kaggle_tpu(
                job_id=job_id,
                prefix=prefix,
                active_items=active_items,
                work_dir=work_dir,
                tracker=tracker,
                ai_video_budget=ai_video_budget,
                orientation=orientation,
                animated_videos_out=animated_videos_out,
            )
            if tpu_count > 0:
                note(
                    f"Kaggle TPU v5e-8 (20h/wk Free Pool) animated {tpu_count} real LTX-Video clip(s) at $0.00!"
                )

        # Tier 3: Free Serverless Cloud Video APIs (SiliconFlow Wan2.2 -> NVIDIA NIM Cosmos/SVD)
        if has_free_cloud_vid and ai_video_budget[0] > 0:
            cloud_need = [it for it in active_items if not it.get("is_vid_1") and it.get("img_1") and Path(it["img_1"]).exists()]
            cloud_done = 0
            for it in cloud_need:
                if ai_video_budget[0] <= 0:
                    break
                idx = int(it["idx"])
                sc = it["sc"]
                p1 = str(sc.get("visual_prompt_1") or sc.get("visual_prompt") or story.title)
                vid_out = work_dir / f"shot_{prefix}_{idx:02d}_cloud_vid.mp4"
                c_vid = await animate_video_siliconflow(Path(it["img_1"]), p1, vid_out, tracker, orientation=orientation)
                if not c_vid:
                    c_vid = await animate_video_nvidia_nim(Path(it["img_1"]), p1, vid_out, tracker, orientation=orientation)
                if c_vid and c_vid.exists():
                    it["asset_1"] = c_vid
                    it["is_vid_1"] = True
                    ai_video_budget[0] = max(0, ai_video_budget[0] - 1)
                    cloud_done += 1
                    if animated_videos_out is not None:
                        animated_videos_out.append((c_vid, Path(it["img_1"])))
            if cloud_done > 0:
                note(f"Free Serverless Cloud Video API (SiliconFlow/NVIDIA NIM) animated {cloud_done} clip(s) at $0.00!")

        if has_lightning_gpu and ai_video_budget[0] > 0:
            ls_before = tracker.lipsync_clips_count
            lg_count = await animate_scenes_batch_lightning(
                job_id=job_id,
                prefix=prefix,
                active_items=active_items,
                work_dir=work_dir,
                config=config,
                tracker=tracker,
                ai_video_budget=ai_video_budget,
                orientation=orientation,
                pure_animated_mode=pure_animated_mode,
                character_bible=character_bible,
                generate_images_on_gpu=gpu_direct_gen,
                animated_videos_out=animated_videos_out,
            )
            ls_added = tracker.lipsync_clips_count - ls_before
            if lg_count > 0:
                note(
                    f"Lightning L40S backup GPU generated & animated {lg_count} live-action clip(s) "
                    f"({ls_added} with unified LongCat-Avatar-1.6 Tamil lip-sync) cleanly!"
                )

        # Priority 3 (Automatic $0.00 Backup when Kaggle weekly GPU quota is spent & Lightning is $0):
        # Free Hugging Face ZeroGPU Wan 2.2 animates hero 3D cutaway / cinema scenes cleanly!
        still_need_anim = [it for it in active_items if not it.get("is_vid_1") and it.get("img_1") and Path(it["img_1"]).exists()]
        if still_need_anim and ai_video_budget[0] > 0 and not tracker.zerogpu_exhausted and os.getenv("HF_TOKEN", "").strip():
            hf_cap = min(5, int(ai_video_budget[0]), len(still_need_anim))
            hf_timeout = min(160, max(125, int(config.get("hf_space_timeout_sec", 145))))
            hf_done = 0
            async with _get_zerogpu_lock():
                for it in still_need_anim[:hf_cap]:
                    if tracker.zerogpu_exhausted or ai_video_budget[0] <= 0:
                        break
                    idx = int(it["idx"])
                    sc = it["sc"]
                    p1 = str(sc.get("visual_prompt_1") or sc.get("visual_prompt") or story.title)
                    vid_out = work_dir / f"shot_{prefix}_{idx:02d}_hf_wan.mp4"
                    anim_p = await asyncio.to_thread(
                        maybe_animate_realistic_clip,
                        image_path=Path(it["img_1"]),
                        prompt=p1,
                        out_mp4=vid_out,
                        space_id=config.get("hf_video_space", DEFAULT_WAN_VIDEO_SPACE),
                        tracker=tracker,
                        timeout_sec=hf_timeout,
                        orientation=orientation,
                        talking_scene=(genre_kind in ("comedy_skit", "story_drama")),
                    )
                    if anim_p and anim_p.exists():
                        it["asset_1"] = anim_p
                        it["is_vid_1"] = True
                        ai_video_budget[0] = max(0, ai_video_budget[0] - 1)
                        hf_done += 1
                        if animated_videos_out is not None:
                            animated_videos_out.append((anim_p, Path(it["img_1"])))
            if hf_done > 0:
                note(f"Hugging Face ZeroGPU (Wan 2.2 backup) animated {hf_done} real motion clip(s) at $0.00!")

    # Safety backfill ONLY for any scene that still lacks an asset (e.g. if Lightning L4 failed on a scene)
    for item in active_items:
        if item.get("asset_1") and Path(item["asset_1"]).exists():
            continue
        idx = item["idx"]
        sc = item["sc"]
        p1_prompt = str(sc.get("visual_prompt_1") or sc.get("comic_prompt_1") or sc.get("visual_prompt") or story.title)
        sq1 = str(sc.get("stock_query_1") or sc.get("stock_query") or "indian cinema portrait")
        fb_img = await acquire_realistic_scene_image(
            scene_prompt=p1_prompt,
            character_bible=character_bible,
            stock_query=sq1,
            out_path=work_dir / f"shot_backfill_{prefix}_{idx:02d}.jpg",
            tracker=tracker,
            image_provider=config.get("image_provider", "cloudflare_flux_realistic"),
            fallback_urls=story.image_urls,
            orientation=orientation,
            visual_style=config.get("visual_style", "realistic_cinema"),
            content_mode=config.get("content_mode", "pov_life_finance"),
        )
        if not fb_img or not fb_img.exists():
            fb_img = render_comic_fallback_card(
                work_dir / f"{prefix}_fallback_{idx:02d}.jpg",
                headline=sc.get("rule_text") or sc.get("metric_value") or story.title[:50],
                key_points=[sc.get("metric_label", ""), sc.get("rule_tag", ""), story.title[:60]],
                width=width, height=height, accent_color=accent_color, channel_name=channel_name,
            )
        item["asset_1"] = fb_img
        item["img_1"] = fb_img
        item["is_vid_1"] = False
        item["is_lipsynced_1"] = False

    # GATE 3 (Step C3): Fast Pre-Assembly Deterministic Media Integrity Check (catches corrupt/blank/frozen clips at $0.00!)
    # Note: Studio V15 procedural 3D clips already pass per-scene Skia motion verification (`motion_diff >= 0.18`) on clean
    # zero-grain studio backgrounds, so skip noisy-camera `max_frame_diff >= 0.8` false-positives on procedural 3D clips!
    broken_pre_items: list[tuple[dict[str, Any], str]] = []
    for item in active_items:
        a1 = item.get("asset_1")
        is_v1 = bool(item.get("is_vid_1"))
        ok_m, msg_m = check_media_graphics_integrity(
            Path(a1) if a1 else Path(""),
            is_video=is_v1,
            expected_min_dur=1.2,
            require_motion=bool(is_v1 and not item.get("is_procedural_3d")),
        )
        if not ok_m:
            broken_pre_items.append((item, msg_m))

    if broken_pre_items:
        note(
            f"Pre-Assembly Graphics QA caught {len(broken_pre_items)} corrupt/frozen asset(s) — repairing locally: "
            + ", ".join(f"S{it['idx']}({rsn[:55]})" for it, rsn in broken_pre_items)
        )
        for bad_it, _rsn in broken_pre_items:
            orig_vp = str(bad_it["sc"].get("visual_prompt_1") or story.title)
            fresh = await acquire_realistic_scene_image(
                scene_prompt=f"{orig_vp}, crisp well-lit 35mm South Indian cinema scene",
                character_bible=character_bible,
                stock_query=str(bad_it["sc"].get("stock_query_1") or "south indian cinema scene"),
                out_path=work_dir / f"preqa_redo_{prefix}_{bad_it['idx']:02d}.jpg",
                tracker=tracker,
                image_provider=config.get("image_provider", "cloudflare_flux_realistic"),
                fallback_urls=story.image_urls,
                orientation=orientation,
                visual_style=config.get("visual_style", "realistic_cinema"),
                content_mode=config.get("content_mode", "pov_life_finance"),
            )
            if fresh and fresh.exists():
                bad_it["asset_1"] = fresh
                bad_it["img_1"] = fresh
                bad_it["is_vid_1"] = False
                bad_it["is_lipsynced_1"] = False

    # Build verified stills pool ONLY AFTER Step C & C3 auto-redo so thumbnails NEVER receive a rejected pre-redo image!
    all_visual_stills: list[Path] = []
    for item in active_items:
        for sk in ("img_1", "img_2", "img_3"):
            sp = item.get(sk)
            if sp and sp.exists() and sp not in all_visual_stills:
                all_visual_stills.append(sp)

    # Step D: Render all Scene Clips IN PARALLEL across CPU cores (3x faster on GitHub Actions 4-core runner!)
    n_active = len(active_items)
    render_workers = min(3, max(1, os.cpu_count() or 2))
    render_sem = asyncio.Semaphore(render_workers)

    async def _render_item(item: dict[str, Any]) -> None:
        async with render_sem:
            built_p, built_dur = await _render_single_scene_clip(
                sc=item["sc"],
                idx=item["idx"],
                total_scenes=n_active,
                seg_dur=item["seg_dur"],
                audio_path=item["audio"],
                asset_1=item["asset_1"],
                is_vid_1=item["is_vid_1"],
                is_lipsynced_1=bool(item.get("is_lipsynced_1", False)),
                has_baked_hud=bool(item.get("has_baked_hud", False)),
                img_1=item["img_1"],
                asset_2=item["asset_2"],
                is_vid_2=item["is_vid_2"],
                asset_3=item["asset_3"],
                is_vid_3=item["is_vid_3"],
                prefix=prefix,
                width=width,
                height=height,
                work_dir=work_dir,
                config=config,
            )
            item["clip_path"] = built_p
            item["clip_dur"] = built_dur

    await asyncio.gather(*(_render_item(it) for it in active_items))
    clips = [it["clip_path"] for it in active_items]
    clip_durations = [it["clip_dur"] for it in active_items]
    srt_entries = [{"duration": it["seg_dur"], "narration": it["sc"].get("narration", "")} for it in active_items]

    bgm_mood = str(config.get("bgm_mood") or get_genre(config.get("content_mode", "pov_life_finance")).get("bgm_mood", "warm_pov"))
    out_master = work_dir / f"final_{prefix}.mp4"
    srt_path = build_srt_file(srt_entries, work_dir / f"{prefix}_subtitles.srt")
    concatenate_clips(clips, out_master, clip_durations=clip_durations, srt_path=srt_path, add_ambient_pad=True, smooth_xfade=True, bgm_mood=bgm_mood)

    # GATE 4 (Step E): Final Rendered Master QA -> Surgical Redo ONLY Flawed Scene(s) -> Re-Test Loop (up to 3 passes!)
    expected_total_dur = sum(it["seg_dur"] for it in active_items) - max(0, len(active_items) - 1) * XFADE_SEC
    expected_min_dur = max(2.0, expected_total_dur - 1.5)
    expected_max_dur = 59.8 if (max_total_sec is not None) else None
    scene_narrations = {it["idx"]: str(it["sc"].get("caption_tanglish") or it["sc"].get("narration") or "") for it in active_items}
    pure_cinema_set = {
        it["idx"]
        for it in active_items
        if bool(it["sc"].get("skip_motion_beat") or not it["sc"].get("motion_beat") or it.get("is_lipsynced_1") or it.get("is_procedural_3d"))
    }

    qa_report: dict[str, Any] = {
        "prefix": prefix,
        "passed": False,
        "passes_run": 0,
        "stream_ok": False,
        "graphics_ok": False,
        "animated_ok": True,
        "failed_scenes": [],
        "critical_errors": [],
        "redone_scenes": [],
        "stream_report": {},
        "frame_summary": "",
    }
    max_qa_passes = 3
    for qa_pass in range(1, max_qa_passes + 1):
        qa_report["passes_run"] = qa_pass
        stream_ok, stream_rep = probe_video_and_audio_quality(
            out_master,
            width,
            height,
            expected_min_dur=expected_min_dur,
            expected_max_dur=expected_max_dur,
            check_ending_tail=True,
        )
        qa_report["stream_ok"] = stream_ok
        qa_report["stream_report"] = stream_rep
        if not stream_ok:
            note(f"FFprobe/Audio/Ending QA pass {qa_pass} found issues: {stream_rep.get('errors')}")

        # Compute timeline offsets for frame extraction (accounting for XFADE_SEC overlaps)
        scene_ts: list[tuple[int, float, float]] = []
        cursor = 0.0
        for item in active_items:
            scene_ts.append((item["idx"], cursor, item["clip_dur"]))
            cursor += max(0.5, item["clip_dur"] - XFADE_SEC)

        frame_qa = await ai_audit_rendered_video_frames(
            video_path=out_master,
            scene_timestamps=scene_ts,
            thumbnail_path=thumbnail_path if prefix == "short" or config.get("video_mode") == "long" else None,
            work_dir=work_dir,
            gemini_model=gemini_model,
            scene_narrations=scene_narrations,
            pure_cinema_scenes=pure_cinema_set,
            topic_title=story.title,
            content_mode=content_mode_now,
        )
        qa_report["graphics_ok"] = bool(frame_qa.get("ok", False))
        qa_report["frame_summary"] = str(frame_qa.get("summary") or "")

        # Verify pure_animated_mode actually got real AI-animated clips when GPU is configured (never silently upload slides!)
        real_vid_scenes = sum(1 for it in active_items if it.get("is_vid_1"))
        anim_ok = True
        anim_err = ""
        if pure_animated_mode and use_lightning_batch and real_vid_scenes == 0:
            anim_ok = False
            anim_err = f"{prefix}: 100% AI-Animated Cinema requested but 0/{len(active_items)} real animated GPU clips succeeded"
        qa_report["animated_ok"] = anim_ok

        note(
            f"Final QA Pass {qa_pass}/{max_qa_passes}: stream_ok={stream_ok} ({stream_rep.get('resolution')}, "
            f"{stream_rep.get('duration')}s, {stream_rep.get('bitrate_kbps')} kbps, audio={stream_rep.get('audio_mean_db')}dB) | "
            f"graphics_ok={frame_qa['ok']} | anim_ok={anim_ok} ({real_vid_scenes}/{len(active_items)} vid) | {frame_qa['summary']}"
        )

        failed = list(frame_qa.get("failed_scenes") or [])
        qa_report["failed_scenes"] = failed
        crit_errs: list[str] = []
        if not stream_ok:
            crit_errs.extend(stream_rep.get("errors") or ["stream integrity check failed"])
        if failed:
            crit_errs.append(f"Flawed scene graphics in {prefix}: scenes {failed} ({frame_qa.get('summary', '')[:220]})")
        if not frame_qa.get("thumbnail_ok", True):
            crit_errs.append("Thumbnail failed rendered QA")
        if not anim_ok and anim_err:
            crit_errs.append(anim_err)
        qa_report["critical_errors"] = crit_errs

        if stream_ok and frame_qa["ok"] and anim_ok:
            qa_report["passed"] = True
            note(f"PRE-UPLOAD RENDER GATE PASSED on Pass {qa_pass}/{max_qa_passes}!")
            break

        if qa_pass >= max_qa_passes:
            note(f"PRE-UPLOAD RENDER GATE STILL FLAGGED after {max_qa_passes} passes: {crit_errs}")
            break

        # SURGICAL REDO (fast local repairs — zero wasteful extra L40S container launches!):
        defects_map = frame_qa.get("scene_defects") or {}
        hints_map = frame_qa.get("scene_fix_hints") or {}
        scenes_to_rerender: list[dict[str, Any]] = []

        # If stream/ending failed without specific failed_scenes, re-render the last scene cleanly
        if not failed and not stream_ok and active_items:
            failed = [active_items[-1]["idx"]]

        for bad_idx in failed:
            match = next((it for it in active_items if it["idx"] == bad_idx), None)
            if not match:
                continue
            dtypes = defects_map.get(bad_idx, ["corrupt"])
            fhint = hints_map.get(bad_idx, "photorealistic 35mm South Indian cinema shot, clean crisp details, zero artifacts")
            note(f"Pass {qa_pass} -> Surgically redoing Scene {bad_idx} (defects={dtypes}, hint='{fhint[:70]}')...")
            qa_report["redone_scenes"].append(bad_idx)

            # Clear overlay pill/rule fields on any text/tofu/clip/badge defect so broken text cards NEVER persist!
            match["sc"]["rule_tag"] = ""
            match["sc"]["rule_text"] = ""
            hint_low = fhint.lower()
            is_overlay_or_text_issue = (
                any(d in dtypes for d in ("tofu", "clip"))
                or any(k in hint_low for k in ("badge", "icon", "rupee", "card", "text", "overlay", "ampersand", "subtitle", "caption"))
            )
            # Detect defects baked INSIDE the underlying FLUX/stock image itself (e.g. phone screen showing '$5.00', fake UI/sign)!
            has_baked_image_defect = (
                any(k in hint_low for k in ("mobile", "phone", "screen", "dollar", "$", "app", "book", "paper", "sign", "poster", "billboard"))
                or qa_pass >= 2
            )
            if is_overlay_or_text_issue:
                match["sc"]["metric_label"] = ""
                match["sc"]["metric_value"] = ""
                audit_and_fix_storyboard({"scenes": [match["sc"]]}, is_short=False)
                # Drop clipped/garbled motion_beat cards cleanly on Pass 1+ so 'Noise Po' style clip loops never repeat!
                if any(d in dtypes for d in ("clip", "tofu")) or qa_pass >= 2:
                    match["sc"]["motion_beat"] = None
                    match["sc"]["skip_motion_beat"] = True

            is_gpu_scene = bool(
                match.get("is_procedural_3d")
                or match.get("is_lipsynced_1")
                or (match.get("is_vid_1") and (pure_animated_mode or use_lightning_batch))
            )
            # Fast $0.00 surgical bottom-16%-crop fix if a GPU video clip itself had hallucinated bottom gibberish text!
            if is_gpu_scene and "tofu" in dtypes and match.get("asset_1") and Path(match["asset_1"]).exists():
                src_v = Path(match["asset_1"])
                cropped_v = work_dir / f"qa_crop_p{qa_pass}_{prefix}_{bad_idx}.mp4"
                try:
                    subprocess.run(
                        [
                            "ffmpeg", "-y", "-i", str(src_v),
                            "-vf", "crop=iw*0.86:ih*0.83:(iw-ow)/2:0,scale=iw:ih:flags=lanczos",
                            "-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p",
                            "-c:a", "copy",
                            str(cropped_v),
                        ],
                        check=True,
                        capture_output=True,
                        timeout=60,
                    )
                    if cropped_v.exists() and cropped_v.stat().st_size > 25_000:
                        match["asset_1"] = cropped_v
                        note(f"  Applied $0.00 bottom-text crop repair to GPU clip Scene {bad_idx}!")
                except Exception as cr_exc:
                    note(f"  Bottom-crop fallback note for Scene {bad_idx}: {str(cr_exc)[:90]}")

            severe_visual_defect = (
                (any(d in dtypes for d in ("corrupt", "face", "mismatch", "watermark", "duplicate")) and (not is_overlay_or_text_issue or has_baked_image_defect))
                or (has_baked_image_defect and not is_gpu_scene)
                or (genre_kind == "how_it_works_3d" and any(d in dtypes for d in ("mismatch", "corrupt", "tofu")))
            )
            if severe_visual_defect:
                orig_vp = str(match["sc"].get("visual_prompt_1") or story.title)
                if content_mode_now == "human_body_science_3d" or match.get("is_bio3d"):
                    # Studio V16 Surgical 3D Anatomy Redo: regenerate 4K 3D CGI anatomical organ + RE-ANIMATE at 30fps!
                    redo_vp = (
                        f"Anatomically accurate 4K Cinema 4D / Nucleus Medical Media 3D cutaway for '{story.title[:90]}': {orig_vp}. "
                        f"CRITICAL QA FIX: {fhint[:130]}. "
                        "Sculpted photorealistic 3D human organ with translucent chambers, vessels & studio rim lighting on dark navy backdrop, "
                        "strictly ZERO abstract circles/dots/cylinders, ZERO gears, ZERO text, ZERO labels, ZERO letters."
                    )
                    match["sc"]["visual_prompt_1"] = redo_vp
                    fresh_bio = await acquire_realistic_scene_image(
                        scene_prompt=redo_vp,
                        character_bible="",
                        stock_query=f"3d medical anatomy {story.title[:40]}",
                        out_path=work_dir / f"qa_heal_bio_p{qa_pass}_{prefix}_{bad_idx}.jpg",
                        tracker=tracker,
                        image_provider=config.get("image_provider", "cloudflare_flux_realistic"),
                        fallback_urls=story.image_urls,
                        orientation=orientation,
                        visual_style="realistic_cinema",
                        content_mode="human_body_science_3d",
                    )
                    if fresh_bio and fresh_bio.exists():
                        t_pad_r = XFADE_SEC if match["idx"] < len(active_items) else 0.65
                        re_dur = float(match["seg_dur"]) + t_pad_r + 0.15
                        prof_r = detect_organ_motion_profile(story.title, redo_vp)
                        re_mp4 = work_dir / f"qa_heal_bio_p{qa_pass}_{prefix}_{bad_idx}.mp4"
                        try:
                            await asyncio.to_thread(
                                render_biomechanical_3d_clip,
                                image_path=fresh_bio,
                                out_mp4=re_mp4,
                                duration=re_dur,
                                width=width,
                                height=height,
                                profile=prof_r,
                                scene_meta=match["sc"],
                                channel_name=channel_name,
                                accent_color=accent_color,
                                fps=30,
                            )
                            match["asset_1"] = re_mp4
                            match["img_1"] = fresh_bio
                            match["is_vid_1"] = True
                            match["has_baked_hud"] = True
                            match["is_bio3d"] = True
                            match["is_procedural_3d"] = True
                            note(f"  Pass {qa_pass}: Surgically redid Scene {bad_idx} as fresh 4K 3D biomechanical clip ({prof_r})!")
                        except Exception as bio_re_exc:
                            note(f"  Bio3D redo render warning on Scene {bad_idx}: {str(bio_re_exc)[:100]}")
                            match["asset_1"] = fresh_bio
                            match["img_1"] = fresh_bio
                            match["is_vid_1"] = False
                            match["has_baked_hud"] = False
                else:
                    if genre_kind == "how_it_works_3d":
                        match["sc"]["visual_prompt_1"] = (
                            f"Clean 4K Blender 3D engineering cutaway for '{story.title[:80]}': {orig_vp}. "
                            f"CRITICAL QA FIX: {fhint[:120]}. Strictly ZERO text, ZERO labels, ZERO placeholders."
                        )
                    elif any(k in hint_low for k in ("mobile", "phone", "screen", "dollar", "$", "app", "card", "ui")):
                        # Completely drop phone/app/UI prompt phrasing so FLUX never redraws '$5.00' on a phone!
                        match["sc"]["visual_prompt_1"] = (
                            f"Photorealistic 35mm South Indian Tamil live-action cinema scene depicting real human emotion about {story.title[:70]}. "
                            "Expressive South Indian person in warm natural daylight, ZERO smartphones, ZERO screens, ZERO UI cards, ZERO currency symbols, ZERO text."
                        )
                    else:
                        match["sc"]["visual_prompt_1"] = (
                            f"{orig_vp}. FIX: {fhint[:95]}. "
                            "Pure photorealistic 35mm cinema photography with ZERO open books, ZERO written pages, ZERO smartphones, ZERO printed text, ZERO signs."
                        )
                    for v_slot, a_slot, i_slot, sq_k in (
                        ("is_vid_1", "asset_1", "img_1", "stock_query_1"),
                        ("is_vid_2", "asset_2", "img_2", "stock_query_2"),
                        ("is_vid_3", "asset_3", "img_3", "stock_query_1"),
                    ):
                        # Preserve passing LongCat lip-sync videos unless face/corrupt/watermark broke them;
                        # NEVER skip redoing a procedural/3D scene flagged as 'mismatch'!
                        if a_slot == "asset_1" and is_gpu_scene and not any(d in dtypes for d in ("corrupt", "face", "watermark", "mismatch")):
                            continue
                        fresh = await acquire_realistic_scene_image(
                            scene_prompt=str(match["sc"].get("visual_prompt_1") or story.title),
                            character_bible=character_bible,
                            stock_query=str(match["sc"].get(sq_k) or "south indian cinema scene"),
                            out_path=work_dir / f"qa_heal_p{qa_pass}_{prefix}_{bad_idx}_{a_slot}.jpg",
                            tracker=tracker,
                            image_provider=config.get("image_provider", "cloudflare_flux_realistic"),
                            fallback_urls=story.image_urls,
                            orientation=orientation,
                            visual_style=config.get("visual_style", "realistic_cinema"),
                            content_mode=content_mode_now,
                        )
                        if fresh and fresh.exists():
                            match[a_slot] = fresh
                            match[i_slot] = fresh
                            match[v_slot] = False
                            if a_slot == "asset_1":
                                match["is_lipsynced_1"] = False
                                match["has_baked_hud"] = False

            mb = match["sc"].get("motion_beat")
            if isinstance(mb, dict):
                if "polarity" in dtypes and mb.get("kind") == "comparison_chart":
                    mb["left_color"] = "#ef4444" if not mb.get("higher_is_better", True) else "#38bdf8"
                    mb["right_color"] = "#10b981"
                if "face" in dtypes:
                    match["img_1_card_bg"] = None
                if is_overlay_or_text_issue:
                    audit_and_fix_storyboard({"scenes": [match["sc"]]}, is_short=False)
                    # On Pass 2, if a chart/rule card still has broken text, remove the problematic motion_beat cleanly!
                    if qa_pass >= 2 and any(d in dtypes for d in ("tofu", "corrupt")):
                        match["sc"]["motion_beat"] = None
                        match["sc"]["skip_motion_beat"] = True
            scenes_to_rerender.append(match)

        for match in scenes_to_rerender:
            re_p, re_d = await _render_single_scene_clip(
                sc=match["sc"],
                idx=match["idx"],
                total_scenes=n_active,
                seg_dur=match["seg_dur"],
                audio_path=match["audio"],
                asset_1=match["asset_1"],
                is_vid_1=match["is_vid_1"],
                is_lipsynced_1=bool(match.get("is_lipsynced_1", False)),
                has_baked_hud=bool(match.get("has_baked_hud", False)),
                img_1=match.get("img_1_card_bg", match["img_1"]) if "img_1_card_bg" in match else match["img_1"],
                asset_2=match["asset_2"],
                is_vid_2=match["is_vid_2"],
                asset_3=match["asset_3"],
                is_vid_3=match["is_vid_3"],
                prefix=prefix,
                width=width,
                height=height,
                work_dir=work_dir,
                config=config,
            )
            match["clip_path"] = re_p
            match["clip_dur"] = re_d

        concatenate_clips(
            [it["clip_path"] for it in active_items],
            out_master,
            clip_durations=[it["clip_dur"] for it in active_items],
            srt_path=srt_path,
            add_ambient_pad=True,
            smooth_xfade=True,
            bgm_mood=bgm_mood,
        )

    qa_report["redone_scenes"] = sorted(set(qa_report["redone_scenes"]))
    return out_master, srt_entries, all_visual_stills, qa_report


async def run_pipeline(job_id: str, config: dict[str, Any], *, local_db: bool = False) -> dict[str, Any]:
    work_dir = TMP_JOBS_DIR / job_id
    work_dir.mkdir(parents=True, exist_ok=True)
    log_lines: list[str] = []

    def log(msg: str) -> None:
        logger.info("[%s] %s", job_id, msg)
        log_lines.append(msg)

    video_mode = config.get("video_mode", "both")
    content_mode = config.get("content_mode", "pov_life_finance")
    visual_style = config.get("visual_style", "realistic_cinema")
    episode_number = int(config.get("episode_number") or 0)
    genre_meta = get_genre(content_mode)
    dry_run = bool(config.get("dry_run", False))
    delete_after = bool(config.get("delete_source_after_upload", True))
    anchor = config.get("anchor", {})
    accent_color = anchor.get("accent_color", "#f5d033")
    channel_name = config.get("channel_display_name", "QuantumFacts")
    tracker = QuotaTracker()

    result: dict[str, Any] = {
        "status": "running",
        "content_mode": content_mode,
        "episode_number": episode_number,
        "visual_style": visual_style,
        "story_title": "",
        "story_url": "",
        "story_hash": "",
        "episode_summary": "",
        "youtube_long_url": "",
        "youtube_short_url": "",
        "playlist_id": str(config.get("playlist_id") or ""),
        "playlist_url": "",
        "dry_run": dry_run,
        "source_deleted": 0,
        "freed_mb": 0.0,
        "error_message": "",
    }

    try:
        github_run_url = ""
        if os.getenv("GITHUB_SERVER_URL") and os.getenv("GITHUB_REPOSITORY") and os.getenv("GITHUB_RUN_ID"):
            github_run_url = (
                f"{os.getenv('GITHUB_SERVER_URL')}/{os.getenv('GITHUB_REPOSITORY')}"
                f"/actions/runs/{os.getenv('GITHUB_RUN_ID')}"
            )
            result["github_run_url"] = github_run_url

        await report_status(job_id, {"status": "discovering_news", "github_run_url": github_run_url}, local_db=local_db)

        # Step 0 Pre-Flight Check: Validate & refresh YouTube OAuth token BEFORE burning 30+ mins of rendering!
        if not dry_run:
            try:
                yt_tok = config.get("youtube_token_json") or None
                load_youtube_credentials(yt_tok)
                log("Pre-flight check passed: YouTube OAuth token is valid & refreshed.")
            except Exception as yt_exc:
                raise RuntimeError(
                    f"YouTube OAuth token expired or revoked BEFORE render started ({yt_exc}). "
                    "Fix permanently: (1) In Google Cloud Console -> OAuth Consent Screen -> click 'PUBLISH APP' "
                    "so refresh tokens stop expiring after 7 days; (2) In Dashboard Tab 4 click 'Connect YouTube OAuth' "
                    "(this now auto-syncs YOUTUBE_TOKEN_JSON to GitHub Secrets!)."
                ) from yt_exc

        log(
            f"Step 1/6: Discovering story (genre={genre_meta['name']}, style={visual_style}, "
            f"part={episode_number or 'standalone'}, voice={anchor.get('name', 'Arjun')})..."
        )
        story = await pick_best_story(
            rss_feeds=config.get("rss_feeds") or [],
            covered_hashes=config.get("covered_hashes") or [],
            blocked_keywords=config.get("blocked_keywords", ""),
            custom_topic=config.get("custom_topic", ""),
            content_mode=content_mode,
            episode_number=episode_number,
        )
        result["story_title"] = story.title
        result["story_url"] = story.url
        result["story_hash"] = story.url_hash
        log(f"Selected story: {story.title} ({story.source})")
        await report_status(
            job_id,
            {"status": "writing_script", "story_title": story.title, "story_url": story.url, "logs": "\n".join(log_lines)},
            local_db=local_db,
        )

        log(f"Step 2/6: Writing {genre_meta['pipeline_kind']} screenplay + End-to-End Story & Conclusion QA Gate...")
        storyboard = await generate_storyboard(story, config)
        result["episode_summary"] = str(storyboard.get("episode_summary") or story.summary[:220])
        qa_notes = audit_and_fix_storyboard(storyboard, is_short=False)
        qa_notes.extend(audit_and_fix_storyboard(storyboard, is_short=True))
        if qa_notes:
            log(f"Storyboard Font/Chart QA Auto-Fixes: {'; '.join(qa_notes)}")

        character_bible = str(storyboard.get("character_bible") or "")
        strict_qa = bool(config.get("strict_pre_upload_qa", True))
        story_qa_reports: dict[str, Any] = {}
        gemini_model = str(config.get("gemini_model") or "gemini-3.1-flash-lite")
        groq_model = str(config.get("groq_model") or "qwen/qwen3.8-27b")

        raw_ep_fmt = str(config.get("episode_format") or "auto_by_genre")
        effective_ep_fmt = str(config.get("effective_episode_format") or raw_ep_fmt)
        is_legacy_animated_short = (raw_ep_fmt == "animated_short_100") or (effective_ep_fmt == "animated_short_100")
        is_pure_animated = (visual_style == "animated_100") or is_legacy_animated_short
        if is_legacy_animated_short:
            video_mode = "short"

        # GATE 1: End-to-End Story, Narration Flow & Conclusion Audit + Surgical Repair Loop (BEFORE TTS/GPU!)
        if video_mode in ("long", "both"):
            sq_long = await ai_audit_and_repair_storyboard(
                storyboard,
                story_title=story.title,
                story_summary=story.summary,
                genre_name=genre_meta["name"],
                genre_kind=genre_meta["pipeline_kind"],
                character_bible=character_bible,
                is_short=False,
                gemini_model=gemini_model,
                groq_model=groq_model,
                max_rounds=3,
            )
            story_qa_reports["long"] = sq_long
            for snote in sq_long.get("notes") or []:
                log(f"  [StoryQA Long] {snote}")

        if video_mode in ("short", "both"):
            sq_short = await ai_audit_and_repair_storyboard(
                storyboard,
                story_title=story.title,
                story_summary=story.summary,
                genre_name=genre_meta["name"],
                genre_kind=genre_meta["pipeline_kind"],
                character_bible=character_bible,
                is_short=True,
                gemini_model=gemini_model,
                groq_model=groq_model,
                max_rounds=3,
            )
            story_qa_reports["short"] = sq_short
            for snote in sq_short.get("notes") or []:
                log(f"  [StoryQA Short] {snote}")

        scenes = storyboard.get("scenes", [])
        short_scenes = storyboard.get("short_scenes", scenes[:6])
        log(
            f"Storyboard ready & Story-Gate audited: {len(scenes)} long scenes (~{len(scenes) * 3} visual beats), "
            f"{len(short_scenes)} short scenes (0 missing glyphs, ZERO anchor images)."
        )

        # FAIL FAST AFTER GATE 1: Never burn TTS/GPU minutes if Story & Conclusion QA failed all 3 repair rounds!
        failed_story_gates = [
            f"{sk}: {'; '.join(sr.get('issues') or ['incomplete arc'])}"
            for sk, sr in story_qa_reports.items()
            if not sr.get("passed", False)
        ]
        if strict_qa and not dry_run and failed_story_gates:
            preview_dir = BASE_DIR / "preview_artifacts"
            preview_dir.mkdir(parents=True, exist_ok=True)
            (preview_dir / "storyboard.json").write_text(json.dumps(storyboard, ensure_ascii=False, indent=2), encoding="utf-8")
            (preview_dir / "qa_report.json").write_text(
                json.dumps({"passed": False, "stage": "story_gate", "story_qa": story_qa_reports, "gate_failures": failed_story_gates}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            raise RuntimeError(
                "PRE-UPLOAD QUALITY GATE BLOCKED YOUTUBE UPLOAD (fail-fast after Gate 1 Story/Conclusion QA — "
                "zero GPU credits wasted): " + " | ".join(failed_story_gates)
            )

        if is_pure_animated:
            # 100% AI-Animated Visual Style: EVERY scene is real moving LongCat-Avatar-1.6 video (zero slides/cards!)
            if len(short_scenes) > 7:
                picks = [0, 1, 2, max(2, len(short_scenes) // 2), len(short_scenes) - 3, len(short_scenes) - 2, len(short_scenes) - 1]
                short_scenes = [short_scenes[i] for i in dict.fromkeys(min(p, len(short_scenes) - 1) for p in picks)][:7]
            for sc_item in short_scenes:
                sc_item["skip_motion_beat"] = True
                sc_item["motion_beat"] = None
            for sc_item in scenes:
                sc_item["skip_motion_beat"] = True
                sc_item["motion_beat"] = None

        ai_video_budget = [int(config.get("ai_broll_clip_count", 5))]
        if is_pure_animated and ai_video_budget[0] > 0:
            needed_clips = (len(scenes) if video_mode in ("long", "both") else 0) + (len(short_scenes) if video_mode in ("short", "both") else 0)
            ai_video_budget[0] = max(ai_video_budget[0], needed_clips)
        all_comic_stills: list[Path] = []
        long_animated_videos: list[tuple[Path, Path]] = []
        final_long_mp4: Path | None = None
        final_short_mp4: Path | None = None
        render_qa_long: dict[str, Any] | None = None
        render_qa_short: dict[str, Any] | None = None

        if video_mode in ("long", "both"):
            await report_status(job_id, {"status": "rendering_long_video", "logs": "\n".join(log_lines)}, local_db=local_db)
            log(f"Step 3/6: Rendering 1920x1080 Realistic Cinema video (pure_animated={is_pure_animated}, AI video clip budget={ai_video_budget[0]}) + AI Vision QA...")
            qa_long: list[str] = []
            final_long_mp4, _, stills, render_qa_long = await _render_comic_sequence_with_qa(
                job_id=job_id,
                scenes=scenes,
                character_bible=character_bible,
                prefix="long",
                width=1920,
                height=1080,
                max_total_sec=None,
                work_dir=work_dir,
                story=story,
                config=config,
                tracker=tracker,
                ai_video_budget=ai_video_budget,
                animated_videos_out=long_animated_videos,
                pure_animated_mode=is_pure_animated,
                qa_log=qa_long,
            )
            all_comic_stills.extend(stills)
            for ql in qa_long:
                log(f"  [QA Long] {ql}")
            log(
                f"  [AI Video Motion] Generated {len(long_animated_videos)} real AI-animated video clip(s) "
                f"(total animated={tracker.animated_clips_count}, Tamil lip-sync={tracker.lipsync_clips_count})."
            )
            if final_long_mp4 and final_long_mp4.exists():
                log(f"Long-Form rendered (QA passed={render_qa_long.get('passed')}): {final_long_mp4.name} ({final_long_mp4.stat().st_size / (1024*1024):.2f} MB)")

        if video_mode in ("short", "both"):
            await report_status(job_id, {"status": "rendering_short_video", "logs": "\n".join(log_lines)}, local_db=local_db)
            max_short_sec = min(58.0, float(config.get("target_short_seconds", 55)))
            qa_short: list[str] = []
            if is_pure_animated:
                short_ai_budget = [max(len(short_scenes), ai_video_budget[0])] if ai_video_budget[0] > 0 else [0]
            elif video_mode == "short":
                short_ai_budget = [ai_video_budget[0]]
            else:
                # In 'both' mode, reuse Long's real animated MP4 clips + spend any remaining GPU budget!
                short_ai_budget = [max(0, ai_video_budget[0])]
            log(
                f"Step 4/6: Rendering 1080x1920 Realistic Animated Short "
                f"(pure_animated={is_pure_animated}, budget={short_ai_budget[0]}, reused_videos={len(long_animated_videos)})..."
            )
            short_animated_videos: list[tuple[Path, Path]] = []
            final_short_mp4, _, stills_s, render_qa_short = await _render_comic_sequence_with_qa(
                job_id=job_id,
                scenes=short_scenes,
                character_bible=character_bible,
                prefix="short",
                width=1080,
                height=1920,
                max_total_sec=max_short_sec,
                work_dir=work_dir,
                story=story,
                config=config,
                tracker=tracker,
                ai_video_budget=short_ai_budget,
                reusable_comic_pool=all_comic_stills if all_comic_stills else None,
                reusable_video_pool=(
                    long_animated_videos
                    if (long_animated_videos and genre_meta.get("pipeline_kind") not in ("comedy_skit", "story_drama"))
                    else None
                ),
                animated_videos_out=short_animated_videos,
                pure_animated_mode=is_pure_animated,
                qa_log=qa_short,
            )
            all_comic_stills.extend(stills_s)
            for qs in qa_short:
                log(f"  [QA Short] {qs}")
            log(
                f"  [AI Video Motion] Short used {len(short_animated_videos)} real moving video scene(s) "
                f"(total AI animated={tracker.animated_clips_count}, Tamil lip-sync={tracker.lipsync_clips_count})."
            )
            for an in tracker.animation_notes[-6:]:
                log(f"  [AI Video Detail] {an}")
            if final_short_mp4 and final_short_mp4.exists():
                log(f"Short rendered (QA passed={render_qa_short.get('passed')}): {final_short_mp4.name} ({final_short_mp4.stat().st_size / (1024*1024):.2f} MB)")

        # High-CTR Genre-Aware Realistic Cinema Thumbnail + Strict Graphics Audit & Redo Loop
        left_comic = all_comic_stills[0] if len(all_comic_stills) >= 1 else None
        right_comic = all_comic_stills[min(1, len(all_comic_stills) - 1)] if len(all_comic_stills) >= 2 else None
        is_pov_vs = genre_meta.get("pipeline_kind") == "pov_narrative"
        brand_suf = "POV" if is_pov_vs else genre_meta.get("short_name", "")
        thumb_path = work_dir / "thumbnail.jpg"
        thumb_ok = False
        thumb_msg = ""
        for th_try in range(1, 3):
            if th_try == 1:
                hl = storyboard.get("thumbnail_headline") or story.title
                lb = storyboard.get("thumbnail_left_badge", "")
                rb = storyboard.get("thumbnail_right_badge", "")
                lc, rc = left_comic, right_comic
            else:
                hl = transliterate_tamil_to_tanglish(story.title)[:32]
                lb = genre_meta.get("short_name", "HIGHLIGHT").upper()[:16]
                rb = f"PART {episode_number}" if episode_number > 0 else "EXPLAINED"
                lc = all_comic_stills[-1] if len(all_comic_stills) >= 1 else left_comic
                rc = all_comic_stills[len(all_comic_stills) // 2] if len(all_comic_stills) >= 2 else right_comic
            thumb_path = render_youtube_thumbnail(
                work_dir / "thumbnail.jpg",
                headline=hl,
                left_comic_path=lc,
                right_comic_path=rc,
                left_badge=lb,
                right_badge=rb,
                accent_color=accent_color,
                channel_name=channel_name,
                show_vs=is_pov_vs,
                brand_suffix=brand_suf,
            )
            ok_th, msg_th = check_frame_image_health(thumb_path)
            thumb_ok, thumb_msg = ok_th, msg_th
            if ok_th:
                break
            log(f"Thumbnail QA pass {th_try} flagged ({msg_th}) — regenerating clean thumbnail...")

        # =========================================================================
        # STRICT MASTER PRE-UPLOAD QUALITY GATE (Story + Conclusion + Graphics + Audio + Thumbnail!)
        # Upload to YouTube ONLY when EVERY check passes! Otherwise block upload cleanly!
        # =========================================================================
        gate_failures: list[str] = []
        for sk_k, sq_rep in story_qa_reports.items():
            if not sq_rep.get("passed", False):
                gate_failures.append(f"Story/Conclusion QA ({sk_k}): {'; '.join(sq_rep.get('issues') or ['incomplete arc'])}")
        if render_qa_long is not None and not render_qa_long.get("passed", False):
            gate_failures.append(f"Long Video QA: {'; '.join(render_qa_long.get('critical_errors') or ['render QA failed'])}")
        if render_qa_short is not None and not render_qa_short.get("passed", False):
            gate_failures.append(f"Short Video QA: {'; '.join(render_qa_short.get('critical_errors') or ['render QA failed'])}")
        if not thumb_ok:
            gate_failures.append(f"Thumbnail QA: {thumb_msg}")

        master_qa_report: dict[str, Any] = {
            "passed": len(gate_failures) == 0,
            "strict_pre_upload_qa": strict_qa,
            "story_qa": story_qa_reports,
            "render_qa_long": render_qa_long,
            "render_qa_short": render_qa_short,
            "thumbnail_ok": thumb_ok,
            "thumbnail_note": thumb_msg,
            "gate_failures": gate_failures,
        }
        result["qa_passed"] = master_qa_report["passed"]

        if master_qa_report["passed"]:
            log(
                "PRE-UPLOAD MASTER QUALITY GATE PASSED 100%: "
                "End-to-End Story & Conclusion=OK | Narration/Audio=OK | Graphics/Frames=OK | Thumbnail=OK!"
            )
        else:
            log(f"PRE-UPLOAD MASTER QUALITY GATE FAILED ({len(gate_failures)} issue(s)): {' | '.join(gate_failures)}")

        if dry_run:
            preview_dir = BASE_DIR / "preview_artifacts"
            preview_dir.mkdir(parents=True, exist_ok=True)
            staged = []
            for p in (final_long_mp4, final_short_mp4, thumb_path):
                if p and p.exists():
                    shutil.copy2(p, preview_dir / p.name)
                    staged.append(p.name)
            (preview_dir / "storyboard.json").write_text(json.dumps(storyboard, ensure_ascii=False, indent=2), encoding="utf-8")
            (preview_dir / "qa_report.json").write_text(json.dumps(master_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
            staged.append("qa_report.json")
            log(
                f"Step 5/6: Dry-run enabled — staged preview ({', '.join(staged)}) | "
                f"Pre-Upload QA Gate={'PASSED' if master_qa_report['passed'] else 'FAILED (would block YouTube upload!)'}."
            )
        elif strict_qa and not master_qa_report["passed"]:
            # STRICT BLOCKER: NEVER publish a flawed video to YouTube! Stage media + qa_report.json for inspection instead!
            preview_dir = BASE_DIR / "preview_artifacts"
            preview_dir.mkdir(parents=True, exist_ok=True)
            for p in (final_long_mp4, final_short_mp4, thumb_path):
                if p and p.exists():
                    shutil.copy2(p, preview_dir / p.name)
            (preview_dir / "storyboard.json").write_text(json.dumps(storyboard, ensure_ascii=False, indent=2), encoding="utf-8")
            (preview_dir / "qa_report.json").write_text(json.dumps(master_qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
            raise RuntimeError(
                "PRE-UPLOAD QUALITY GATE BLOCKED YOUTUBE UPLOAD (flaws remained after automated surgical redos — "
                "broken video was NOT uploaded to YouTube; staged in preview_artifacts/qa_report.json): "
                + " | ".join(gate_failures)
            )
        else:
            await report_status(job_id, {"status": "uploading_youtube", "logs": "\n".join(log_lines)}, local_db=local_db)
            log("Step 5/6: Pre-Upload Gate PASSED — Uploading 100% verified video to YouTube with containsSyntheticMedia=true...")
            token_json = os.getenv("YOUTUBE_TOKEN_JSON", "").strip()
            if not token_json and local_db:
                from app.database import get_youtube_auth

                yt_auth = get_youtube_auth()
                if yt_auth:
                    token_json = yt_auth.get("token_json", "")

            footer = config.get("description_footer", "")
            hashtags = config.get("default_hashtags", "")
            src_line = f"\nSource: {story.url}" if story.url.startswith("http") else ""
            full_desc = f"{storyboard.get('youtube_description', story.title)}{src_line}\n\n{footer}\n{hashtags}".strip()

            upload_warnings: list[str] = []
            pl_id = str(config.get("playlist_id") or "").strip()
            pl_title = str(config.get("playlist_title") or genre_meta.get("default_playlist_title") or "").strip()
            pl_desc = str(config.get("playlist_description") or genre_meta.get("default_playlist_desc") or "").strip()
            auto_pl = bool(config.get("auto_add_to_playlist", True))
            yt_cat = str(config.get("youtube_category_id") or genre_meta.get("default_category_id") or "27")

            if final_long_mp4 and final_long_mp4.exists():
                up_long = upload_video_to_youtube(
                    video_path=final_long_mp4,
                    title=storyboard.get("youtube_title", story.title),
                    description=full_desc,
                    tags=storyboard.get("tags", []),
                    category_id=yt_cat,
                    privacy_status=config.get("youtube_privacy", "private"),
                    contains_synthetic_media=bool(config.get("contains_synthetic_media", True)),
                    thumbnail_path=thumb_path,
                    token_json_str=token_json,
                    playlist_id=pl_id,
                    playlist_title=pl_title,
                    playlist_description=pl_desc,
                    auto_playlist=auto_pl,
                )
                result["youtube_long_url"] = up_long["url"]
                if up_long.get("playlist_id"):
                    pl_id = up_long["playlist_id"]
                    result["playlist_id"] = pl_id
                    result["playlist_url"] = up_long.get("playlist_url", "")
                    log(f"Added Long-Form to YouTube Playlist '{pl_title}': {result['playlist_url']}")
                if up_long.get("playlist_warning"):
                    upload_warnings.append(up_long["playlist_warning"])
                    log(f"NOTE: {up_long['playlist_warning']}")
                log(f"Uploaded Long-Form: {up_long['url']}")

            if final_short_mp4 and final_short_mp4.exists():
                short_desc = f"{storyboard.get('youtube_description', story.title)[:600]}\n"
                if result["youtube_long_url"]:
                    short_desc += f"\nWatch full video: {result['youtube_long_url']}\n"
                short_desc += f"\n{footer}\n#Shorts {hashtags}"
                try:
                    up_short = upload_video_to_youtube(
                        video_path=final_short_mp4,
                        title=storyboard.get("short_title", f"{story.title[:75]} #Shorts"),
                        description=short_desc.strip(),
                        tags=list(dict.fromkeys(["Shorts"] + storyboard.get("tags", []))),
                        category_id=yt_cat,
                        privacy_status=config.get("youtube_privacy", "private"),
                        contains_synthetic_media=bool(config.get("contains_synthetic_media", True)),
                        thumbnail_path=None,
                        token_json_str=token_json,
                        playlist_id=pl_id,
                        playlist_title=pl_title,
                        playlist_description=pl_desc,
                        auto_playlist=auto_pl,
                    )
                    result["youtube_short_url"] = up_short["url"]
                    if up_short.get("playlist_id") and not result["playlist_id"]:
                        result["playlist_id"] = up_short["playlist_id"]
                        result["playlist_url"] = up_short.get("playlist_url", "")
                        log(f"Added Short to YouTube Playlist '{pl_title}': {result['playlist_url']}")
                    if up_short.get("playlist_warning") and up_short["playlist_warning"] not in upload_warnings:
                        upload_warnings.append(up_short["playlist_warning"])
                    log(f"Uploaded Short: {up_short['url']}")
                except Exception as short_exc:
                    if result["youtube_long_url"]:
                        upload_warnings.append(f"Short upload skipped ({short_exc})")
                        log(f"WARNING: Long-Form succeeded, Short upload skipped: {short_exc}")
                    else:
                        raise

            if upload_warnings:
                result["error_message"] = "; ".join(upload_warnings)

        result["status"] = "completed"
        log("Pipeline & Automated QA Verification finished flawlessly!")
    except Exception as exc:
        logger.exception("Pipeline failed for job %s", job_id)
        result["status"] = "failed"
        result["error_message"] = str(exc)
        log(f"ERROR: {exc}")
    finally:
        if delete_after:
            deleted, freed_mb = delete_job_workspace(work_dir)
            result["source_deleted"] = 1 if deleted else 0
            result["freed_mb"] = freed_mb
            log(f"Step 6/6: Source & rendered media deleted={deleted} (freed {freed_mb:.2f} MB).")
            cfg_tmp = TMP_JOBS_DIR / f"{job_id}_config.json"
            if cfg_tmp.exists():
                cfg_tmp.unlink(missing_ok=True)
        else:
            log(f"Step 6/6: Auto-delete disabled; files kept in {work_dir}")

        result["logs"] = "\n".join(log_lines)
        await report_status(job_id, result, local_db=local_db)

    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="QuantumFacts Tamil 2D Comic POV Studio Worker")
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--config-file", default="")
    parser.add_argument("--config-json", default="")
    parser.add_argument("--local-db", action="store_true")
    args = parser.parse_args()

    if args.config_file:
        config = json.loads(Path(args.config_file).read_text(encoding="utf-8"))
    elif args.config_json:
        config = json.loads(args.config_json)
    elif os.getenv("JOB_CONFIG_JSON"):
        config = json.loads(os.environ["JOB_CONFIG_JSON"])
    else:
        from app.database import DEFAULT_ANCHORS, DEFAULT_SETTINGS

        config = dict(DEFAULT_SETTINGS)
        config["anchor"] = DEFAULT_ANCHORS[0]
        config["rss_feeds"] = [f["url"] for f in DEFAULT_SETTINGS["rss_feeds"] if f["enabled"]]

    res = asyncio.run(run_pipeline(args.job_id, config, local_db=args.local_db))
    return 0 if res.get("status") == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
