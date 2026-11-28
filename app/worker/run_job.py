from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

import httpx

from app.config import TMP_JOBS_DIR
from app.worker.cleanup import delete_job_workspace
from app.worker.graphics import (
    render_broadcast_overlay_png,
    render_stat_card_image,
    render_youtube_thumbnail,
)
from app.worker.news_finder import NewsStory, pick_best_story
from app.worker.script_writer import generate_storyboard
from app.worker.tts_engine import build_srt_file, synthesize_scene_audio
from app.worker.video_assembler import (
    build_image_scene_clip,
    build_vertical_short_split_clip,
    build_video_scene_clip,
    concatenate_clips,
)
from app.worker.visual_engine import (
    acquire_anchor_assets,
    acquire_scene_image,
    fetch_pexels_video,
    fetch_pixabay_video,
    generate_hf_i2v_clip,
    generate_talking_anchor_clip,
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
    """Update job status either in local SQLite DB or via GCP VM Dashboard Webhook."""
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


async def _prepare_visual_for_scene(
    *,
    scene: dict[str, Any],
    scene_idx: int,
    audio_path: Path,
    work_dir: Path,
    anchor_portrait: Path,
    anchor_loop_mp4: Path | None,
    story: NewsStory,
    config: dict[str, Any],
    ai_broll_budget: list[int],
) -> tuple[Path, bool, bool]:
    """
    Returns (asset_path, is_video, is_anchor_fallback_waveform).
    """
    stype = scene.get("type", "graphic")
    image_provider = config.get("image_provider", "cloudflare_lucid")
    hf_timeout = int(config.get("hf_space_timeout_sec", 180))
    accent_color = config.get("anchor", {}).get("accent_color", "#9333ea")
    channel_name = config.get("channel_display_name", "QuantumFacts")

    if stype == "anchor":
        talking_clip = generate_talking_anchor_clip(
            anchor_portrait=anchor_portrait,
            anchor_loop_mp4=anchor_loop_mp4,
            audio_path=audio_path,
            out_mp4=work_dir / f"scene_{scene_idx:02d}_anchor_talking.mp4",
            engine_choice=config.get("hf_talking_head_space", "local_wav2lip_onnx"),
            timeout_sec=hf_timeout,
        )
        if talking_clip and talking_clip.exists():
            return talking_clip, True, False
        return anchor_portrait, False, True

    # Acquire photorealistic 16:9 topic image first (used for Wan 2.2 I2V, stat card, or Ken Burns)
    raw_img = await acquire_scene_image(
        prompt=scene.get("visual_prompt") or story.title,
        out_path=work_dir / f"scene_{scene_idx:02d}_raw.jpg",
        image_provider=image_provider,
        fallback_urls=story.image_urls,
    )

    if stype == "broll_video":
        # 1. Animate our photorealistic scene image into a REAL moving cinematic video clip via Free Wan 2.2 / LTX!
        if ai_broll_budget[0] > 0:
            ai_vid = generate_hf_i2v_clip(
                space_id=config.get("hf_video_space", "zerogpu-aoti/wan2-2-fp8da-aoti-faster"),
                image_path=raw_img,
                prompt=f"{scene.get('visual_prompt', story.title)}, smooth cinematic documentary camera motion, realistic motion",
                out_mp4=work_dir / f"scene_{scene_idx:02d}_ai_broll.mp4",
                duration_seconds=4.0,
                timeout_sec=hf_timeout,
            )
            if ai_vid and ai_vid.exists():
                ai_broll_budget[0] -= 1
                return ai_vid, True, False

        # 2. Free HD Stock Video from Pexels / Pixabay
        if config.get("enable_stock_broll", True):
            q = scene.get("stock_query") or story.title
            stock_mp4 = await fetch_pexels_video(q, work_dir / f"scene_{scene_idx:02d}_stock.mp4")
            if not stock_mp4:
                stock_mp4 = await fetch_pixabay_video(q, work_dir / f"scene_{scene_idx:02d}_stock.mp4")
            if stock_mp4 and stock_mp4.exists():
                return stock_mp4, True, False

    if stype == "stat_card" or raw_img is None:
        card = render_stat_card_image(
            work_dir / f"scene_{scene_idx:02d}_card.jpg",
            headline=scene.get("on_screen_headline") or story.title,
            key_points=scene.get("key_points") or [story.source, story.title[:80]],
            bg_image_path=raw_img,
            accent_color=accent_color,
            channel_name=channel_name,
        )
        return card, False, False

    return raw_img, False, False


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
    anchor_name = anchor.get("name", "Priya")
    tts_provider = config.get("tts_provider", "gemini_tts")
    gemini_voice = anchor.get("gemini_voice", "Aoede")
    voice_style = anchor.get("voice_style", "Warm, engaging Tamil TV news anchor")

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

        # 2. Generate structured Tamil storyboard JSON via Free Gemini (with retries + Groq fallback)
        log("Step 2/7: Writing Tamil broadcast script & visual storyboard...")
        storyboard = await generate_storyboard(story, config)
        scenes = storyboard.get("scenes", [])
        short_scenes = storyboard.get("short_scenes", scenes[:3])
        log(f"Storyboard ready: {len(scenes)} long scenes, {len(short_scenes)} short scenes.")

        # 3. Acquire AI Tamil Anchor portrait + pre-animated Wan 2.2 studio loop
        log(f"Step 3/7: Preparing AI Tamil anchor studio assets ({anchor_name})...")
        anchor_portrait, anchor_loop_mp4 = await acquire_anchor_assets(
            anchor,
            work_dir,
            image_provider=config.get("image_provider", "cloudflare_lucid"),
        )
        log(f"Anchor assets ready (animated_loop={'YES' if anchor_loop_mp4 else 'NO'}).")

        # Generate one hero story graphic upfront so even Scene 1 Anchor has a live TV Newsroom PiP monitor!
        hero_pip_img = await acquire_scene_image(
            prompt=f"Editorial news broadcast photograph illustrating {story.title}",
            out_path=work_dir / "hero_pip_graphic.jpg",
            image_provider=config.get("image_provider", "cloudflare_lucid"),
            fallback_urls=story.image_urls,
        )

        ai_broll_budget = [int(config.get("ai_broll_clip_count", 3))]
        first_topic_image: Path | None = hero_pip_img
        final_long_mp4: Path | None = None
        final_short_mp4: Path | None = None

        # 4. Build Long-Form 16:9 Broadcast Video
        if video_mode in ("long", "both"):
            await report_status(job_id, {"status": "rendering_long_video", "logs": "\n".join(log_lines)}, local_db=local_db)
            log(f"Step 4/7: Synthesizing expressive Tamil voiceover ({tts_provider}/{gemini_voice}) & rendering Long-Form 16:9...")
            long_clips: list[Path] = []
            srt_entries: list[dict[str, Any]] = []

            for idx, sc in enumerate(scenes, start=1):
                audio_path = work_dir / f"long_scene_{idx:02d}.mp3"
                dur = await synthesize_scene_audio(
                    sc.get("narration", ""),
                    audio_path,
                    provider=tts_provider,
                    voice=anchor.get("tts_voice", "ta-IN-PallaviNeural"),
                    gemini_voice=gemini_voice,
                    voice_style=voice_style,
                    rate=anchor.get("tts_rate", "+4%"),
                    pitch=anchor.get("tts_pitch", "+0Hz"),
                )
                srt_entries.append({"duration": dur, "narration": sc.get("narration", "")})

                asset_path, is_video, use_wave = await _prepare_visual_for_scene(
                    scene=sc,
                    scene_idx=idx,
                    audio_path=audio_path,
                    work_dir=work_dir,
                    anchor_portrait=anchor_portrait,
                    anchor_loop_mp4=anchor_loop_mp4,
                    story=story,
                    config=config,
                    ai_broll_budget=ai_broll_budget,
                )
                if not is_video and sc.get("type") != "anchor" and first_topic_image is None:
                    first_topic_image = asset_path

                is_anchor_scene = sc.get("type") == "anchor"
                overlay_png = render_broadcast_overlay_png(
                    work_dir / f"long_overlay_{idx:02d}.png",
                    width=1920,
                    height=1080,
                    headline=sc.get("on_screen_headline", story.title),
                    channel_name=channel_name,
                    badge_text="LIVE • AI NEWS ANCHOR" if is_anchor_scene else "WORLD BRIEFING • TAMIL",
                    accent_color=accent_color,
                    anchor_label=anchor_name if is_anchor_scene else "",
                )
                clip_out = work_dir / f"long_clip_{idx:02d}.mp4"
                if is_video:
                    build_video_scene_clip(
                        video_path=asset_path,
                        audio_path=audio_path,
                        overlay_png=overlay_png,
                        out_mp4=clip_out,
                        duration=dur,
                        pip_image_path=first_topic_image if is_anchor_scene else None,
                        accent_color=accent_color,
                    )
                else:
                    build_image_scene_clip(
                        image_path=asset_path,
                        audio_path=audio_path,
                        overlay_png=overlay_png,
                        out_mp4=clip_out,
                        duration=dur,
                        motion_style=idx,
                        add_waveform=use_wave,
                        accent_color=accent_color,
                    )
                long_clips.append(clip_out)

            srt_path = build_srt_file(srt_entries, work_dir / "long_subtitles.srt")
            final_long_mp4 = concatenate_clips(long_clips, work_dir / "final_long.mp4", srt_path=srt_path)
            log(f"Long-Form video rendered: {final_long_mp4.name} ({final_long_mp4.stat().st_size / (1024*1024):.2f} MB)")

        # 5. Build Vertical 9:16 YouTube Short (with Lip-Synced AI Anchor!)
        if video_mode in ("short", "both"):
            await report_status(job_id, {"status": "rendering_short_video", "logs": "\n".join(log_lines)}, local_db=local_db)
            log("Step 5/7: Rendering vertical YouTube Short (9:16, <= 58s) with lip-synced Tamil anchor...")
            max_short_sec = min(58.0, float(config.get("target_short_seconds", 55)))
            short_clips: list[Path] = []
            short_srt_entries: list[dict[str, Any]] = []
            elapsed = 0.0

            for idx, sc in enumerate(short_scenes[:4], start=1):
                if elapsed >= max_short_sec - 3.0:
                    break
                audio_path = work_dir / f"short_scene_{idx:02d}.mp3"
                dur = await synthesize_scene_audio(
                    sc.get("narration", ""),
                    audio_path,
                    provider=tts_provider,
                    voice=anchor.get("tts_voice", "ta-IN-PallaviNeural"),
                    gemini_voice=gemini_voice,
                    voice_style=voice_style,
                    rate=anchor.get("tts_rate", "+6%"),
                    pitch=anchor.get("tts_pitch", "+0Hz"),
                )
                remaining = max_short_sec - elapsed
                seg_dur = min(dur, remaining)
                if seg_dur < 1.5:
                    break
                elapsed += seg_dur
                short_srt_entries.append({"duration": seg_dur, "narration": sc.get("narration", "")})

                top_img = first_topic_image if idx == 1 else None
                if not top_img:
                    top_img = await acquire_scene_image(
                        prompt=sc.get("visual_prompt") or story.title,
                        out_path=work_dir / f"short_top_{idx:02d}.jpg",
                        image_provider=config.get("image_provider", "cloudflare_lucid"),
                        fallback_urls=story.image_urls,
                        width=1080,
                        height=960,
                    )
                if not top_img:
                    top_img = render_stat_card_image(
                        work_dir / f"short_top_card_{idx:02d}.jpg",
                        headline=sc.get("on_screen_headline") or story.title,
                        key_points=[story.source, story.title[:70]],
                        width=1080,
                        height=960,
                        accent_color=accent_color,
                        channel_name=channel_name,
                    )

                # Real lip-synced Tamil anchor on EVERY Short segment via unlimited CPU Wav2Lip ONNX!
                anchor_talking = generate_talking_anchor_clip(
                    anchor_portrait=anchor_portrait,
                    anchor_loop_mp4=anchor_loop_mp4,
                    audio_path=audio_path,
                    out_mp4=work_dir / f"short_anchor_{idx:02d}.mp4",
                    engine_choice=config.get("hf_talking_head_space", "local_wav2lip_onnx"),
                    timeout_sec=int(config.get("hf_space_timeout_sec", 180)),
                )
                anchor_asset = anchor_talking if (anchor_talking and anchor_talking.exists()) else (anchor_loop_mp4 or anchor_portrait)
                anchor_is_vid = anchor_asset.suffix.lower() == ".mp4"

                s_clip = build_vertical_short_split_clip(
                    top_visual_path=top_img,
                    top_is_video=False,
                    anchor_visual_path=anchor_asset,
                    anchor_is_video=anchor_is_vid,
                    audio_path=audio_path,
                    out_mp4=work_dir / f"short_clip_{idx:02d}.mp4",
                    duration=seg_dur,
                    headline=sc.get("on_screen_headline", story.title),
                    channel_name=channel_name,
                    anchor_name=anchor_name,
                    accent_color=accent_color,
                    work_dir=work_dir,
                )
                short_clips.append(s_clip)

            if short_clips:
                short_srt = build_srt_file(short_srt_entries, work_dir / "short_subtitles.srt")
                final_short_mp4 = concatenate_clips(short_clips, work_dir / "final_short.mp4", srt_path=short_srt)
                log(f"Short video rendered: {final_short_mp4.name} ({final_short_mp4.stat().st_size / (1024*1024):.2f} MB)")

        # 6. Render custom high-CTR YouTube thumbnail
        thumb_path = render_youtube_thumbnail(
            work_dir / "thumbnail.jpg",
            headline=storyboard.get("thumbnail_headline", story.title[:36]),
            anchor_portrait_path=anchor_portrait,
            topic_image_path=first_topic_image,
            accent_color=accent_color,
            channel_name=channel_name,
        )

        # 7. Upload to YouTube (unless dry_run)
        if dry_run:
            log("Step 6/7: Dry-run enabled — skipping YouTube upload.")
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
