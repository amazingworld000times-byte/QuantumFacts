from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.config import BASE_DIR, env
from app.database import (
    create_job,
    get_all_settings,
    get_anchor,
    list_covered_story_hashes,
    list_jobs,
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

# CRITICAL for GCP e2-micro (shared burstable CPU + 2GB swap):
# Default APScheduler misfire_grace_time is only 1 second — any 1.1s CPU steal or swap stall silently dropped runs!
# Using 3600s (1 full hour) + a 3-minute missed-slot watchdog ensures scheduled slots NEVER silently vanish.
scheduler = AsyncIOScheduler(
    job_defaults={
        "misfire_grace_time": 3600,
        "coalesce": True,
        "max_instances": 1,
    }
)
JOB_KEY = "periodic_news_video_job"
WATCHDOG_JOB_KEY = "missed_slot_catchup_watchdog"
_SCHED_LOCK = asyncio.Lock()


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


def _find_most_recent_slot(cron_expr: str, tz_name: str, now_dt: datetime, lookback_minutes: int = 45) -> datetime | None:
    """Return the most recent scheduled cron fire time <= now_dt within the past lookback_minutes."""
    tz = ZoneInfo(tz_name)
    now_local = now_dt.astimezone(tz)
    window_start = now_local - timedelta(minutes=lookback_minutes)
    trigger = CronTrigger.from_crontab(cron_expr, timezone=tz)

    latest: datetime | None = None
    cursor = window_start
    for _ in range(32):
        nxt = trigger.get_next_fire_time(latest, cursor)
        if nxt is None or nxt > now_local:
            break
        latest = nxt
        cursor = nxt + timedelta(seconds=1)
    return latest


def _slot_already_dispatched(slot_dt: datetime) -> bool:
    """Check SQLite jobs table so we never double-fire a slot that already ran."""
    slot_utc = slot_dt.astimezone(timezone.utc)
    cutoff = slot_utc - timedelta(minutes=2)
    for j in list_jobs(limit=15):
        if j.get("trigger_source") not in ("scheduled", "scheduled_catchup"):
            continue
        raw_ts = j.get("created_at") or ""
        try:
            created = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            if created >= cutoff:
                return True
        except Exception:
            continue
    return False


async def _dispatch_with_retry(trigger_source: str = "scheduled") -> None:
    """Dispatch scheduled render with 3 retries on transient GitHub/network blips."""
    last_err: Exception | None = None
    for attempt in range(1, 4):
        try:
            res = await dispatch_render_job(trigger_source=trigger_source)
            logger.info("Scheduled job dispatched cleanly (%s, attempt=%d): %s", trigger_source, attempt, res.get("id"))
            return
        except Exception as exc:
            last_err = exc
            logger.warning("Scheduled dispatch attempt %d/3 failed (%s): %s", attempt, trigger_source, exc)
            if attempt < 3:
                await asyncio.sleep(15.0 * attempt)
    logger.error("Scheduled dispatch failed after 3 attempts (%s): %s", trigger_source, last_err)


async def _scheduled_tick() -> None:
    async with _SCHED_LOCK:
        settings = get_all_settings()
        if not bool(settings.get("scheduler_enabled", False)):
            return
        preset = settings.get("schedule_preset", "every_2_days")
        cron_expr = SCHEDULE_PRESETS.get(preset, settings.get("schedule_cron", "0 18 */2 * *"))
        if preset == "custom":
            cron_expr = settings.get("schedule_cron", "0 18 */2 * *")
        tz_name = settings.get("schedule_timezone", "Asia/Kolkata")
        slot = _find_most_recent_slot(cron_expr, tz_name, datetime.now(timezone.utc), lookback_minutes=45)
        if slot and _slot_already_dispatched(slot):
            logger.info("Scheduled slot %s already dispatched; skipping duplicate.", slot.isoformat())
            return
        logger.info("Scheduled periodic render tick triggered (slot=%s).", slot.isoformat() if slot else "now")
        await _dispatch_with_retry(trigger_source="scheduled")


async def _missed_slot_watchdog() -> None:
    """
    Runs every 3 minutes: if a scheduled cron time passed between 90s and 45m ago
    (e.g. VM reboot, systemd restart, or e2-micro CPU freeze) and no scheduled job exists
    in SQLite for that slot, automatically catches up and dispatches it!
    """
    async with _SCHED_LOCK:
        settings = get_all_settings()
        if not bool(settings.get("scheduler_enabled", False)):
            return
        preset = settings.get("schedule_preset", "every_2_days")
        cron_expr = SCHEDULE_PRESETS.get(preset, settings.get("schedule_cron", "0 18 */2 * *"))
        if preset == "custom":
            cron_expr = settings.get("schedule_cron", "0 18 */2 * *")
        tz_name = settings.get("schedule_timezone", "Asia/Kolkata")
        now_utc = datetime.now(timezone.utc)
        try:
            recent_slot = _find_most_recent_slot(cron_expr, tz_name, now_utc, lookback_minutes=45)
        except Exception as exc:
            logger.warning("Missed-slot watchdog cron parse skipped: %s", exc)
            return
        if not recent_slot:
            return
        age_sec = (now_utc - recent_slot.astimezone(timezone.utc)).total_seconds()
        # Wait 90s so normal on-time _scheduled_tick runs first cleanly without racing
        if age_sec < 90.0:
            return
        if _slot_already_dispatched(recent_slot):
            return
        logger.warning(
            "Missed-slot watchdog detected unexecuted slot %s (%.0fs ago) — auto-catching up now!",
            recent_slot.isoformat(), age_sec,
        )
        await _dispatch_with_retry(trigger_source="scheduled_catchup")


def sync_scheduler_from_settings() -> dict[str, Any]:
    settings = get_all_settings()
    enabled = bool(settings.get("scheduler_enabled", False))
    preset = settings.get("schedule_preset", "every_2_days")
    cron_expr = SCHEDULE_PRESETS.get(preset, settings.get("schedule_cron", "0 18 */2 * *"))
    if preset == "custom":
        cron_expr = settings.get("schedule_cron", "0 18 */2 * *")
    tz = settings.get("schedule_timezone", "Asia/Kolkata")

    for jid in (JOB_KEY, WATCHDOG_JOB_KEY):
        if scheduler.get_job(jid):
            scheduler.remove_job(jid)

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
            misfire_grace_time=3600,
        )
        scheduler.add_job(
            _missed_slot_watchdog,
            trigger=IntervalTrigger(minutes=3),
            id=WATCHDOG_JOB_KEY,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=180,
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
