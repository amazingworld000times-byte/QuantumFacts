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
    render_broadcast_overlay_png,
    render_stat_card_image,
    render_youtube_thumbnail,
)
from app.worker.news_finder import NewsStory, pick_best_story
from app.worker.script_writer import generate_storyboard
from app.worker.tts_engine import build_srt_file, synthesize_scenes_audio_consistent
from app.worker.video_assembler import (
    build_image_scene_clip,
    build_video_scene_clip,
    concatenate_clips,
)
from app.worker.visual_engine import (
    QuotaTracker,
    acquire_anchor_assets,
    acquire_moving_video_for_scene,
    generate_hd_talking_anchor_clip,
)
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


async def _render_scene_sequence(
    *,
    scenes: list[dict[str, Any]],
    prefix: str,
    width: int,
    height: int,
    max_total_sec: float | None,
    work_dir: Path,
    story: NewsStory,
    config: dict[str, Any],
    tracker: QuotaTracker,
    ai_video_budget: list[int],
    anchor_portrait: Path,
    anchor_loop_mp4: Path | None,
) -> tuple[list[Path], list[dict[str, Any]], Path | None]:
    """Render a full sequence of fast-paced moving-video scenes (Long 16:9 or Vertical Short 9:16)."""
    anchor = config.get("anchor", {})
    accent_color = anchor.get("accent_color", "#9333ea")
    channel_name = config.get("channel_display_name", "QuantumFacts")
    anchor_name = anchor.get("name", "Priya")
    tts_provider = config.get("tts_provider", "gemini_tts")
    gemini_voice = anchor.get("gemini_voice", "Aoede")
    voice_mod_style = config.get("voice_modulation_style", "viral_tamil_explainer")
    pres_style = config.get("presentation_style", "cinematic_explainer")
    orientation = "landscape" if width >= height else "portrait"

    clips: list[Path] = []
    srt_entries: list[dict[str, Any]] = []
    first_topic_img: Path | None = None
    elapsed = 0.0

    # Synthesize ALL scenes in this video with ONE CONSISTENT VOICE (batched Gemini TTS -> zero mid-video switch!)
    audio_paths = [work_dir / f"{prefix}_scene_{i:02d}.mp3" for i in range(1, len(scenes) + 1)]
    batch_sz = 6 if prefix == "short" else 5
    scene_durations = await synthesize_scenes_audio_consistent(
        scenes=scenes,
        out_paths=audio_paths,
        provider=tts_provider,
        voice=anchor.get("tts_voice", "ta-IN-PallaviNeural"),
        gemini_voice=gemini_voice,
        voice_modulation_style=voice_mod_style,
        rate=anchor.get("tts_rate", "+10%"),
        pitch=anchor.get("tts_pitch", "+2Hz"),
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

        wants_anchor = (
            sc.get("type") == "anchor"
            and pres_style in ("hd_anchor_hook", "hd_anchor_mixed")
            and width >= height  # Keep HD anchor crisp in widescreen, full-screen moving video in vertical Shorts!
        )

        asset_path: Path | None = None
        is_video = False
        is_anchor_clip = False

        if wants_anchor:
            hd_anchor = generate_hd_talking_anchor_clip(
                anchor_loop_mp4=anchor_loop_mp4,
                audio_path=audio_path,
                out_mp4=work_dir / f"{prefix}_anchor_{idx:02d}.mp4",
                space_id=config.get("hf_talking_head_space", "fffiloni/LatentSync"),
                tracker=tracker,
                timeout_sec=int(config.get("hf_space_timeout_sec", 150)),
            )
            if hd_anchor and hd_anchor.exists():
                asset_path = hd_anchor
                is_video = True
                is_anchor_clip = True

        if not asset_path:
            asset_path, is_video, topic_still = await acquire_moving_video_for_scene(
                scene=sc,
                scene_idx=idx + (0 if prefix == "long" else 50),
                work_dir=work_dir,
                story_title=story.title,
                story_fallback_images=story.image_urls,
                config=config,
                tracker=tracker,
                ai_video_budget=ai_video_budget,
                orientation=orientation,
            )
            if topic_still and first_topic_img is None:
                first_topic_img = topic_still

        if not asset_path or not asset_path.exists():
            asset_path = render_stat_card_image(
                work_dir / f"{prefix}_card_{idx:02d}.jpg",
                headline=sc.get("on_screen_headline") or story.title,
                key_points=[story.title[:70], story.source],
                width=width,
                height=height,
                accent_color=accent_color,
                channel_name=channel_name,
            )
            is_video = False

        badge_text = "QUANTUMFACTS • SHORTS" if height > width else ("LIVE • AI ANCHOR" if is_anchor_clip else "QUANTUMFACTS • TAMIL")
        overlay_png = render_broadcast_overlay_png(
            work_dir / f"{prefix}_overlay_{idx:02d}.png",
            width=width,
            height=height,
            headline=sc.get("on_screen_headline", story.title[:48]),
            channel_name=channel_name,
            badge_text=badge_text,
            accent_color=accent_color,
            anchor_label=anchor_name if is_anchor_clip else "",
        )

        clip_out = work_dir / f"{prefix}_clip_{idx:02d}.mp4"
        if is_video:
            build_video_scene_clip(
                video_path=asset_path,
                audio_path=audio_path,
                overlay_png=overlay_png,
                out_mp4=clip_out,
                duration=seg_dur,
                width=width,
                height=height,
                pip_image_path=first_topic_img if is_anchor_clip else None,
                accent_color=accent_color,
            )
        else:
            build_image_scene_clip(
                image_path=asset_path,
                audio_path=audio_path,
                overlay_png=overlay_png,
                out_mp4=clip_out,
                duration=seg_dur,
                width=width,
                height=height,
                motion_style=idx,
                accent_color=accent_color,
            )
        clips.append(clip_out)

    return clips, srt_entries, first_topic_img


async def run_pipeline(job_id: str, config: dict[str, Any], *, local_db: bool = False) -> dict[str, Any]:
    work_dir = TMP_JOBS_DIR / job_id
    work_dir.mkdir(parents=True, exist_ok=True)
    log_lines: list[str] = []

    def log(msg: str) -> None:
        logger.info("[%s] %s", job_id, msg)
        log_lines.append(msg)

    video_mode = config.get("video_mode", "both")
    dry_run = bool(config.get("dry_run", False))
    delete_after = bool(config.get("delete_source_after_upload", True))
    anchor = config.get("anchor", {})
    accent_color = anchor.get("accent_color", "#9333ea")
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

        # 1. Discover latest worldwide amazing news
        log("Step 1/7: Discovering latest worldwide news from free RSS feeds...")
        story = await pick_best_story(
            rss_feeds=config.get("rss_feeds") or [],
            covered_hashes=config.get("covered_hashes") or [],
            blocked_keywords=config.get("blocked_keywords", ""),
            custom_topic=config.get("custom_topic", ""),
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

        # 2. Generate Margin-Machi style spoken Tamil storyboard JSON (NO 'Hi friends'!)
        log("Step 2/7: Writing energetic spoken-Tamil viral storyboard...")
        storyboard = await generate_storyboard(story, config)
        scenes = storyboard.get("scenes", [])
        short_scenes = storyboard.get("short_scenes", scenes[:6])
        log(f"Storyboard ready: {len(scenes)} long scenes, {len(short_scenes)} short scenes (style={config.get('presentation_style', 'cinematic_explainer')}).")

        # 3. Load anchor assets (for thumbnail + optional HD anchor mode)
        anchor_portrait, anchor_loop_mp4 = await acquire_anchor_assets(
            anchor, work_dir, tracker, image_provider=config.get("image_provider", "cloudflare_lucid")
        )

        ai_video_budget = [int(config.get("ai_broll_clip_count", 5))]
        first_topic_img: Path | None = None
        final_long_mp4: Path | None = None
        final_short_mp4: Path | None = None

        # 4. Render Long-Form 16:9 Moving Video
        if video_mode in ("long", "both"):
            await report_status(job_id, {"status": "rendering_long_video", "logs": "\n".join(log_lines)}, local_db=local_db)
            log("Step 4/7: Rendering full-screen 16:9 moving video with modulated spoken Tamil voice + beat...")
            long_clips, long_srt_entries, topic_img = await _render_scene_sequence(
                scenes=scenes,
                prefix="long",
                width=1920,
                height=1080,
                max_total_sec=None,
                work_dir=work_dir,
                story=story,
                config=config,
                tracker=tracker,
                ai_video_budget=ai_video_budget,
                anchor_portrait=anchor_portrait,
                anchor_loop_mp4=anchor_loop_mp4,
            )
            if topic_img:
                first_topic_img = topic_img
            srt_path = build_srt_file(long_srt_entries, work_dir / "long_subtitles.srt")
            final_long_mp4 = concatenate_clips(long_clips, work_dir / "final_long.mp4", srt_path=srt_path)
            log(f"Long-Form rendered: {final_long_mp4.name} ({final_long_mp4.stat().st_size / (1024*1024):.2f} MB)")

        # 5. Render Vertical 9:16 YouTube Short (100% Full-Screen Moving Videos, Fast Cuts!)
        if video_mode in ("short", "both"):
            await report_status(job_id, {"status": "rendering_short_video", "logs": "\n".join(log_lines)}, local_db=local_db)
            log("Step 5/7: Rendering full-screen vertical YouTube Short (9:16, <= 58s) with unique moving clips per scene...")
            max_short_sec = min(58.0, float(config.get("target_short_seconds", 55)))
            short_clips, short_srt_entries, topic_img_s = await _render_scene_sequence(
                scenes=short_scenes,
                prefix="short",
                width=1080,
                height=1920,
                max_total_sec=max_short_sec,
                work_dir=work_dir,
                story=story,
                config=config,
                tracker=tracker,
                ai_video_budget=ai_video_budget,
                anchor_portrait=anchor_portrait,
                anchor_loop_mp4=anchor_loop_mp4,
            )
            if topic_img_s and not first_topic_img:
                first_topic_img = topic_img_s
            if short_clips:
                short_srt = build_srt_file(short_srt_entries, work_dir / "short_subtitles.srt")
                final_short_mp4 = concatenate_clips(short_clips, work_dir / "final_short.mp4", srt_path=short_srt)
                log(f"Short rendered: {final_short_mp4.name} ({final_short_mp4.stat().st_size / (1024*1024):.2f} MB)")

        # 6. Custom High-CTR Thumbnail
        thumb_path = render_youtube_thumbnail(
            work_dir / "thumbnail.jpg",
            headline=storyboard.get("thumbnail_headline", story.title[:32]),
            anchor_portrait_path=anchor_portrait,
            topic_image_path=first_topic_img,
            accent_color=accent_color,
            channel_name=channel_name,
        )

        # 7. Upload to YouTube OR stage preview files for GitHub Actions Artifact download (Dry Run)!
        if dry_run:
            preview_dir = BASE_DIR / "preview_artifacts"
            preview_dir.mkdir(parents=True, exist_ok=True)
            staged = []
            for p in (final_long_mp4, final_short_mp4, thumb_path):
                if p and p.exists():
                    shutil.copy2(p, preview_dir / p.name)
                    staged.append(p.name)
            (preview_dir / "storyboard.json").write_text(json.dumps(storyboard, ensure_ascii=False, indent=2), encoding="utf-8")
            log(f"Step 6/7: Dry-run enabled — skipped YouTube upload. Staged preview for GitHub Actions download: {', '.join(staged)} (auto-deletes in 1 day).")
        else:
            await report_status(job_id, {"status": "uploading_youtube", "logs": "\n".join(log_lines)}, local_db=local_db)
            log("Step 6/7: Uploading to YouTube with containsSyntheticMedia=true...")
            token_json = os.getenv("YOUTUBE_TOKEN_JSON", "").strip()
            if not token_json and local_db:
                from app.database import get_youtube_auth

                yt_auth = get_youtube_auth()
                if yt_auth:
                    token_json = yt_auth.get("token_json", "")

            footer = config.get("description_footer", "")
            hashtags = config.get("default_hashtags", "")
            full_desc = f"{storyboard.get('youtube_description', story.title)}\n\nSource: {story.url}\n\n{footer}\n{hashtags}".strip()

            upload_warnings: list[str] = []
            if final_long_mp4 and final_long_mp4.exists():
                up_long = upload_video_to_youtube(
                    video_path=final_long_mp4,
                    title=storyboard.get("youtube_title", story.title),
                    description=full_desc,
                    tags=storyboard.get("tags", []),
                    category_id=config.get("youtube_category_id", "28"),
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
                        category_id=config.get("youtube_category_id", "28"),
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
            log(f"Step 7/7: Source & rendered media deleted={deleted} (freed {freed_mb:.2f} MB).")
            cfg_tmp = TMP_JOBS_DIR / f"{job_id}_config.json"
            if cfg_tmp.exists():
                cfg_tmp.unlink(missing_ok=True)
        else:
            log(f"Step 7/7: Auto-delete disabled; files kept in {work_dir}")

        result["logs"] = "\n".join(log_lines)
        await report_status(job_id, result, local_db=local_db)

    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Tamil AI News Studio Worker")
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
