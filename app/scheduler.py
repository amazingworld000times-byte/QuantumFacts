from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
import uuid
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.config import BASE_DIR, env
from app.database import (
    create_job,
    get_all_settings,
    get_anchor,
    list_covered_story_hashes,
    update_job,
)
from app.github_ops import trigger_github_actions_render

logger = logging.getLogger("tamil_studio.scheduler")

SCHEDULE_PRESETS: dict[str, str] = {
    "6x_daily": "0 2,6,10,14,18,22 * * *",   # Every 4 hrs — MAX 6 videos/day (Short or Long single mode; 9,900/10,000 YT API units!)
    "4x_daily": "0 0,6,12,18 * * *",         # Every 6 hrs — 4 runs/day
    "3x_daily": "0 6,14,22 * * *",           # Every 8 hrs — MAX Both mode (3 Long + 3 Shorts = 6 videos/day; 9,900/10,000 YT API units!)
    "2x_daily": "0 9,19 * * *",              # Twice daily (9 AM & 7 PM) — 4 videos/day in Both mode (fits Private GitHub 2,000 min/mo)
    "daily": "0 18 * * *",                   # Every day at 6:00 PM
    "every_2_days": "0 18 */2 * *",          # Every 2 days at 6:00 PM
    "3x_week": "0 18 * * 1,3,5",             # Mon, Wed, Fri at 6:00 PM
    "weekly": "0 18 * * 0",                  # Sundays at 6:00 PM
}

scheduler = AsyncIOScheduler()
JOB_KEY = "periodic_news_video_job"


def build_runtime_config(
    settings: dict[str, Any],
    anchor: dict[str, Any],
    *,
    video_mode: str,
    custom_topic: str = "",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Build non-secret runtime payload sent to GitHub Actions or local worker."""
    enabled_feeds = [f["url"] for f in settings.get("rss_feeds", []) if f.get("enabled")]
    return {
        "video_mode": video_mode,
        "content_mode": settings.get("content_mode", "pov_life_finance"),
        "presentation_style": settings.get("presentation_style", "realistic_animated_pov"),
        "caption_style": settings.get("caption_style", "tanglish_karaoke"),
        "voice_modulation_style": settings.get("voice_modulation_style", "natural_storyteller"),
        "language": settings.get("language", "ta"),
        "target_long_minutes": int(settings.get("target_long_minutes", 10)),
        "target_short_seconds": int(settings.get("target_short_seconds", 55)),
        "anchor_ratio_percent": 0,
        "ai_broll_clip_count": int(settings.get("ai_broll_clip_count", 4)),
        "topic_niche": settings.get("topic_niche", ""),
        "custom_topic": custom_topic,
        "blocked_keywords": settings.get("blocked_keywords", ""),
        "rss_feeds": enabled_feeds,
        "covered_hashes": list_covered_story_hashes(limit=150),
        "youtube_privacy": settings.get("youtube_privacy", "private"),
        "youtube_category_id": str(settings.get("youtube_category_id", "27")),
        "contains_synthetic_media": bool(settings.get("contains_synthetic_media", True)),
        "delete_source_after_upload": bool(settings.get("delete_source_after_upload", True)),
        "channel_display_name": settings.get("channel_display_name", "QuantumFacts"),
        "default_hashtags": settings.get("default_hashtags", ""),
        "description_footer": settings.get("description_footer", ""),
        "llm_primary": settings.get("llm_primary", "gemini"),
        "gemini_model": settings.get("gemini_model", "gemini-3.1-flash-lite"),
        "groq_model": settings.get("groq_model", "qwen/qwen3.8-27b"),
        "tts_provider": settings.get("tts_provider", "gemini_tts"),
        "image_provider": settings.get("image_provider", "cloudflare_flux_realistic"),
        "hf_talking_head_space": "",
        "hf_talking_head_api_name": "",
        "hf_video_space": settings.get("hf_video_space", "multimodalart/wan2-1-fast"),
        "hf_video_api_name": settings.get("hf_video_api_name", ""),
        "hf_space_timeout_sec": int(settings.get("hf_space_timeout_sec", 140)),
        "enable_stock_broll": bool(settings.get("enable_stock_broll", True)),
        "dry_run": bool(dry_run),
        "anchor": {
            "id": anchor["id"],
            "name": anchor["name"],
            "gender": anchor.get("gender", "male"),
            "tts_voice": anchor["tts_voice"],
            "gemini_voice": anchor.get("gemini_voice", "Orus"),
            "voice_style": anchor.get("voice_style", "Natural everyday South Indian Tamil storyteller"),
            "tts_rate": anchor["tts_rate"],
            "tts_pitch": anchor["tts_pitch"],
            "bass_boost_db": int(anchor.get("bass_boost_db", 0)),
            "accent_color": anchor.get("accent_color", "#f5d033"),
        },
    }


async def dispatch_render_job(
    *,
    trigger_source: str = "manual",
    video_mode: str | None = None,
    anchor_id: str | None = None,
    content_mode: str | None = None,
    custom_topic: str = "",
    dry_run: bool = False,
    backend_override: str | None = None,
) -> dict[str, Any]:
    settings = get_all_settings()
    if content_mode:
        settings["content_mode"] = content_mode
    chosen_mode = video_mode or settings.get("video_mode", "both")
    chosen_anchor_id = anchor_id or settings.get("selected_anchor_id", "arjun_normal_male")
    anchor = get_anchor(chosen_anchor_id) or get_anchor("arjun_normal_male") or get_anchor("priya_natural_female")
    if not anchor:
        raise RuntimeError(f"Voice model '{chosen_anchor_id}' not found.")

    backend = backend_override or settings.get("execution_backend", "github_actions")
    job_id = f"job_{uuid.uuid4().hex[:10]}"

    create_job(
        {
            "id": job_id,
            "trigger_source": trigger_source,
            "backend": backend,
            "video_mode": chosen_mode,
            "anchor_id": chosen_anchor_id,
            "custom_topic": custom_topic,
            "dry_run": dry_run,
            "status": "dispatching",
        }
    )

    runtime_config = build_runtime_config(
        settings,
        anchor,
        video_mode=chosen_mode,
        custom_topic=custom_topic,
        dry_run=dry_run,
    )

    if backend == "github_actions":
        try:
            owner = settings.get("github_owner") or env.GITHUB_OWNER
            repo = settings.get("github_repo") or env.GITHUB_REPO
            branch = settings.get("github_branch") or env.GITHUB_BRANCH or "main"
            wf = settings.get("github_workflow_file") or "render_and_upload.yml"

            res = await trigger_github_actions_render(
                owner=owner,
                repo=repo,
                branch=branch,
                workflow_file=wf,
                job_payload={
                    "job_id": job_id,
                    "video_mode": chosen_mode,
                    "anchor_id": chosen_anchor_id,
                    "dry_run": dry_run,
                    "custom_topic": custom_topic,
                    "runtime_config": runtime_config,
                },
            )
            return update_job(
                job_id,
                {
                    "status": "dispatched_to_github",
                    "github_run_url": res["actions_url"],
                    "logs": f"Dispatched workflow '{wf}' on {owner}/{repo}@{branch}.",
                },
            ) or {"id": job_id}
        except Exception as exc:
            return update_job(
                job_id,
                {"status": "failed", "error_message": str(exc), "logs": f"Dispatch error: {exc}"},
            ) or {"id": job_id}
    else:
        # Run worker as a detached background subprocess on this host (for local tests or Oracle/VM fallback)
        cfg_path = BASE_DIR / "tmp_jobs" / f"{job_id}_config.json"
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(json.dumps(runtime_config, ensure_ascii=False, indent=2), encoding="utf-8")

        subprocess.Popen(
            [
                sys.executable,
                "-m",
                "app.worker.run_job",
                "--job-id",
                job_id,
                "--config-file",
                str(cfg_path),
                "--local-db",
            ],
            cwd=str(BASE_DIR),
        )
        return update_job(
            job_id,
            {"status": "running_local", "logs": "Started local background worker subprocess."},
        ) or {"id": job_id}


async def _scheduled_tick() -> None:
    logger.info("Scheduled periodic render tick triggered.")
    await dispatch_render_job(trigger_source="scheduled")


def sync_scheduler_from_settings() -> dict[str, Any]:
    settings = get_all_settings()
    enabled = bool(settings.get("scheduler_enabled", False))
    preset = settings.get("schedule_preset", "every_2_days")
    cron_expr = SCHEDULE_PRESETS.get(preset, settings.get("schedule_cron", "0 18 */2 * *"))
    if preset == "custom":
        cron_expr = settings.get("schedule_cron", "0 18 */2 * *")
    tz = settings.get("schedule_timezone", "Asia/Kolkata")

    if scheduler.get_job(JOB_KEY):
        scheduler.remove_job(JOB_KEY)

    next_run = None
    if enabled:
        trigger = CronTrigger.from_crontab(cron_expr, timezone=tz)
        job = scheduler.add_job(
            _scheduled_tick,
            trigger=trigger,
            id=JOB_KEY,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        if job.next_run_time:
            next_run = job.next_run_time.isoformat()

    return {"enabled": enabled, "cron": cron_expr, "timezone": tz, "next_run": next_run}


def get_scheduler_info() -> dict[str, Any]:
    settings = get_all_settings()
    job = scheduler.get_job(JOB_KEY)
    return {
        "enabled": bool(settings.get("scheduler_enabled", False)),
        "cron": settings.get("schedule_cron", "0 18 */2 * *"),
        "timezone": settings.get("schedule_timezone", "Asia/Kolkata"),
        "next_run": job.next_run_time.isoformat() if job and job.next_run_time else None,
    }
