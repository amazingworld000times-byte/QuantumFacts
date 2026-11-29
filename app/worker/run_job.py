from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import shutil
import sys
from pathlib import Path
from typing import Any

import httpx

from app.config import BASE_DIR, TMP_JOBS_DIR
from app.worker.cleanup import delete_job_workspace
from app.worker.graphics import (
    render_comic_fallback_card,
    render_pov_card_overlay_png,
    render_youtube_thumbnail,
)
from app.worker.news_finder import NewsStory, pick_best_story
from app.worker.script_writer import generate_storyboard
from app.worker.tts_engine import build_srt_file, synthesize_scenes_audio_consistent
from app.worker.video_assembler import (
    XFADE_SEC,
    build_image_scene_clip,
    build_scene_karaoke_ass,
    build_video_scene_clip,
    concatenate_clips,
)
from app.worker.visual_engine import QuotaTracker, acquire_comic_visual_for_scene
from app.worker.youtube_uploader import upload_video_to_youtube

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
        from app.database import init_db, record_covered_story, update_job

        init_db()
        update_job(job_id, payload)
        if payload.get("story_hash") and payload.get("story_title"):
            record_covered_story(
                payload["story_hash"],
                payload["story_title"],
                payload.get("story_url", ""),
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


async def _render_comic_sequence(
    *,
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
) -> tuple[list[Path], list[float], list[dict[str, Any]], list[Path]]:
    """Render a 100% faceless 2D comic sequence (Long 16:9 or Vertical Short 9:16) with deep bass voice + karaoke + cards."""
    anchor = config.get("anchor", {})
    accent_color = anchor.get("accent_color", "#f5d033")
    channel_name = config.get("channel_display_name", "QuantumFacts")
    tts_provider = config.get("tts_provider", "gemini_tts")
    gemini_voice = anchor.get("gemini_voice", "Charon")
    voice_style = anchor.get("voice_style", "Deep bass male Tamil storyteller")
    voice_mod_style = config.get("voice_modulation_style", "pov_deep_storyteller")
    bass_boost_db = int(anchor.get("bass_boost_db", 7))
    caption_style = config.get("caption_style", "tanglish_karaoke")
    orientation = "landscape" if width >= height else "portrait"

    clips: list[Path] = []
    clip_durations: list[float] = []
    srt_entries: list[dict[str, Any]] = []
    comic_stills: list[Path] = []
    elapsed = 0.0

    # Synthesize ALL scenes with ONE consistent deep-bass voice from start to finish!
    audio_paths = [work_dir / f"{prefix}_scene_{i:02d}.mp3" for i in range(1, len(scenes) + 1)]
    batch_sz = 6 if prefix == "short" else 5
    scene_durations = await synthesize_scenes_audio_consistent(
        scenes=scenes,
        out_paths=audio_paths,
        provider=tts_provider,
        voice=anchor.get("tts_voice", "ta-IN-ValluvarNeural"),
        gemini_voice=gemini_voice,
        voice_modulation_style=voice_mod_style,
        voice_style=voice_style,
        rate=anchor.get("tts_rate", "+6%"),
        pitch=anchor.get("tts_pitch", "-8Hz"),
        bass_boost_db=bass_boost_db,
        batch_size=batch_sz,
    )

    for idx, (sc, audio_path, dur) in enumerate(zip(scenes, audio_paths, scene_durations), start=1):
        if max_total_sec is not None and elapsed >= max_total_sec - 2.0:
            break

        if max_total_sec is not None:
            seg_dur = min(dur, max_total_sec - elapsed)
            if seg_dur < 1.5:
                break
        else:
            seg_dur = dur
        elapsed += seg_dur
        srt_entries.append({"duration": seg_dur, "narration": sc.get("narration", "")})

        # Acquire 2D Comic illustration (Cloudflare FLUX -> AI Horde -> HF FLUX -> Openverse Comic Filter)
        asset_path, is_video, comic_still = await acquire_comic_visual_for_scene(
            scene=sc,
            scene_idx=idx + (0 if prefix == "long" else 50),
            character_bible=character_bible,
            work_dir=work_dir,
            story_title=story.title,
            story_fallback_images=story.image_urls,
            config=config,
            tracker=tracker,
            ai_video_budget=ai_video_budget,
            orientation=orientation,
        )
        if comic_still and comic_still.exists():
            comic_stills.append(comic_still)

        if not asset_path or not asset_path.exists():
            asset_path = render_comic_fallback_card(
                work_dir / f"{prefix}_card_{idx:02d}.jpg",
                headline=sc.get("rule_text") or sc.get("metric_value") or story.title[:54],
                key_points=[sc.get("metric_label", ""), sc.get("rule_tag", ""), story.title[:68]],
                width=width,
                height=height,
                accent_color=accent_color,
                channel_name=channel_name,
            )
            is_video = False

        # Sleek POV Panam transparent metric/rule overlay (ZERO bulky news bar, ZERO anchor photo!)
        overlay_png = render_pov_card_overlay_png(
            work_dir / f"{prefix}_overlay_{idx:02d}.png",
            width=width,
            height=height,
            metric_label=sc.get("metric_label", ""),
            metric_value=sc.get("metric_value", ""),
            rule_tag=sc.get("rule_tag", ""),
            rule_text=sc.get("rule_text", ""),
            channel_name=channel_name,
            accent_color=accent_color,
        )

        # Word-by-word karaoke .ass captions (Tanglish or Tamil)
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
        tail_pad = XFADE_SEC if idx < len(scenes) else 0.15
        if is_video:
            built_p, built_dur = build_video_scene_clip(
                video_path=asset_path,
                audio_path=audio_path,
                overlay_png=overlay_png,
                out_mp4=clip_out,
                duration=seg_dur,
                ass_path=ass_path,
                width=width,
                height=height,
                pad_tail_sec=tail_pad,
            )
        else:
            built_p, built_dur = build_image_scene_clip(
                image_path=asset_path,
                audio_path=audio_path,
                overlay_png=overlay_png,
                out_mp4=clip_out,
                duration=seg_dur,
                ass_path=ass_path,
                width=width,
                height=height,
                motion_style=idx,
                pad_tail_sec=tail_pad,
            )
        clips.append(built_p)
        clip_durations.append(built_dur)

    return clips, clip_durations, srt_entries, comic_stills


async def run_pipeline(job_id: str, config: dict[str, Any], *, local_db: bool = False) -> dict[str, Any]:
    work_dir = TMP_JOBS_DIR / job_id
    work_dir.mkdir(parents=True, exist_ok=True)
    log_lines: list[str] = []

    def log(msg: str) -> None:
        logger.info("[%s] %s", job_id, msg)
        log_lines.append(msg)

    video_mode = config.get("video_mode", "both")
    content_mode = config.get("content_mode", "pov_life_finance")
    dry_run = bool(config.get("dry_run", False))
    delete_after = bool(config.get("delete_source_after_upload", True))
    anchor = config.get("anchor", {})
    accent_color = anchor.get("accent_color", "#f5d033")
    channel_name = config.get("channel_display_name", "QuantumFacts")
    tracker = QuotaTracker()

    result: dict[str, Any] = {
        "status": "running",
        "story_title": "",
        "story_url": "",
        "story_hash": "",
        "youtube_long_url": "",
        "youtube_short_url": "",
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

        # 1. Discover viral POV Life/Money story (or Worldwide Science story)
        log(f"Step 1/6: Discovering story (content_mode={content_mode}, voice={anchor.get('name', 'Arjun')})...")
        story = await pick_best_story(
            rss_feeds=config.get("rss_feeds") or [],
            covered_hashes=config.get("covered_hashes") or [],
            blocked_keywords=config.get("blocked_keywords", ""),
            custom_topic=config.get("custom_topic", ""),
            content_mode=content_mode,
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

        # 2. Write POV Panam 2D Comic Storyboard JSON (100% faceless, deep spoken Tamil, Tanglish karaoke, metric/rule cards!)
        log("Step 2/6: Writing POV Panam 2D comic storyboard with consistent characters & rupee math...")
        storyboard = await generate_storyboard(story, config)
        character_bible = str(storyboard.get("character_bible") or "")
        scenes = storyboard.get("scenes", [])
        short_scenes = storyboard.get("short_scenes", scenes[:6])
        log(f"Storyboard ready: {len(scenes)} long comic scenes, {len(short_scenes)} short scenes (ZERO anchor images).")

        ai_video_budget = [int(config.get("ai_broll_clip_count", 2))]
        all_comic_stills: list[Path] = []
        final_long_mp4: Path | None = None
        final_short_mp4: Path | None = None

        # 3. Render Long-Form 16:9 2D Comic POV Video
        if video_mode in ("long", "both"):
            await report_status(job_id, {"status": "rendering_long_video", "logs": "\n".join(log_lines)}, local_db=local_db)
            log("Step 3/6: Rendering 16:9 2D Comic POV video (Deep Bass voice + Karaoke captions + Metric/Rule cards + Cross-Dissolves)...")
            long_clips, long_durs, long_srt_entries, stills = await _render_comic_sequence(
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
            )
            all_comic_stills.extend(stills)
            srt_path = build_srt_file(long_srt_entries, work_dir / "long_subtitles.srt")
            final_long_mp4 = concatenate_clips(
                long_clips,
                work_dir / "final_long.mp4",
                clip_durations=long_durs,
                srt_path=srt_path,
                add_ambient_pad=True,
                smooth_xfade=True,
            )
            log(f"Long-Form rendered: {final_long_mp4.name} ({final_long_mp4.stat().st_size / (1024*1024):.2f} MB)")

        # 4. Render Vertical 9:16 2D Comic YouTube Short
        if video_mode in ("short", "both"):
            await report_status(job_id, {"status": "rendering_short_video", "logs": "\n".join(log_lines)}, local_db=local_db)
            log("Step 4/6: Rendering vertical 9:16 2D Comic Short (<= 58s, Deep Bass voice + Karaoke + Metric/Rule cards)...")
            max_short_sec = min(58.0, float(config.get("target_short_seconds", 55)))
            short_clips, short_durs, short_srt_entries, stills_s = await _render_comic_sequence(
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
                ai_video_budget=[0],  # Crisp 2D comic panels for Shorts!
            )
            all_comic_stills.extend(stills_s)
            if short_clips:
                short_srt = build_srt_file(short_srt_entries, work_dir / "short_subtitles.srt")
                final_short_mp4 = concatenate_clips(
                    short_clips,
                    work_dir / "final_short.mp4",
                    clip_durations=short_durs,
                    srt_path=short_srt,
                    add_ambient_pad=True,
                    smooth_xfade=True,
                )
                log(f"Short rendered: {final_short_mp4.name} ({final_short_mp4.stat().st_size / (1024*1024):.2f} MB)")

        # 5. 100% Faceless 2D Comic Comparison Thumbnail (ZERO Anchor Photo!)
        left_comic = all_comic_stills[0] if len(all_comic_stills) >= 1 else None
        right_comic = all_comic_stills[min(2, len(all_comic_stills) - 1)] if len(all_comic_stills) >= 2 else None
        thumb_path = render_youtube_thumbnail(
            work_dir / "thumbnail.jpg",
            headline=storyboard.get("thumbnail_headline", story.title[:36]),
            left_comic_path=left_comic,
            right_comic_path=right_comic,
            left_badge=storyboard.get("thumbnail_left_badge", ""),
            right_badge=storyboard.get("thumbnail_right_badge", ""),
            accent_color=accent_color,
            channel_name=channel_name,
        )

        # 6. Upload to YouTube OR stage preview files for GitHub Actions Artifact download (Dry Run)
        if dry_run:
            preview_dir = BASE_DIR / "preview_artifacts"
            preview_dir.mkdir(parents=True, exist_ok=True)
            staged = []
            for p in (final_long_mp4, final_short_mp4, thumb_path):
                if p and p.exists():
                    shutil.copy2(p, preview_dir / p.name)
                    staged.append(p.name)
            (preview_dir / "storyboard.json").write_text(json.dumps(storyboard, ensure_ascii=False, indent=2), encoding="utf-8")
            log(f"Step 5/6: Dry-run enabled — skipped YouTube upload. Staged preview for GitHub Actions download: {', '.join(staged)} (auto-deletes in 1 day).")
        else:
            await report_status(job_id, {"status": "uploading_youtube", "logs": "\n".join(log_lines)}, local_db=local_db)
            log("Step 5/6: Uploading to YouTube with containsSyntheticMedia=true...")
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
            if final_long_mp4 and final_long_mp4.exists():
                up_long = upload_video_to_youtube(
                    video_path=final_long_mp4,
                    title=storyboard.get("youtube_title", story.title),
                    description=full_desc,
                    tags=storyboard.get("tags", []),
                    category_id=config.get("youtube_category_id", "27"),
                    privacy_status=config.get("youtube_privacy", "private"),
                    contains_synthetic_media=bool(config.get("contains_synthetic_media", True)),
                    thumbnail_path=thumb_path,
                    token_json_str=token_json,
                )
                result["youtube_long_url"] = up_long["url"]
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
                        category_id=config.get("youtube_category_id", "27"),
                        privacy_status=config.get("youtube_privacy", "private"),
                        contains_synthetic_media=bool(config.get("contains_synthetic_media", True)),
                        thumbnail_path=None,
                        token_json_str=token_json,
                    )
                    result["youtube_short_url"] = up_short["url"]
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
        log("Pipeline finished successfully!")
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
