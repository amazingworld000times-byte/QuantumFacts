from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

from app.auth import (
    SESSION_COOKIE_NAME,
    SESSION_MAX_AGE_SECONDS,
    create_session_token,
    get_current_user,
    require_admin,
    verify_admin_credentials,
    verify_github_signature,
    verify_webhook_secret,
)
from app.config import BASE_DIR, env
from app.database import (
    advance_series_episode,
    bulk_update_series_configs,
    cache_series_playlist_id,
    delete_anchor,
    get_all_settings,
    get_anchor,
    get_job,
    get_youtube_auth,
    init_db,
    list_anchors,
    list_jobs,
    list_series_configs,
    peek_mixer_queue,
    record_covered_story,
    save_youtube_auth,
    update_job,
    update_settings,
    upsert_anchor,
)
from app.genres import EPISODE_FORMATS, GENRE_CATALOG, MIXER_MODES, VISUAL_STYLES
from app.github_ops import get_git_status, pull_latest_from_github, sync_github_actions_secret
from app.worker.colab_notebook import build_free_gpu_notebook_json
from app.scheduler import (
    SCHEDULE_PRESETS,
    dispatch_render_job,
    get_scheduler_info,
    scheduler,
    sync_scheduler_from_settings,
)
from app.worker.youtube_uploader import YOUTUBE_SCOPES, delete_youtube_video, list_channel_playlists, token_has_playlist_scope

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("tamil_studio.api")

# Allow http://localhost OAuth during local development (production GCP VM should use HTTPS via Caddy)
if env.PUBLIC_BASE_URL.startswith("http://localhost") or env.PUBLIC_BASE_URL.startswith("http://127.0.0.1"):
    os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    # Auto-seed YouTube OAuth token into SQLite if provided in .env (zero extra OAuth needed on VM)
    env_yt_token = os.getenv("YOUTUBE_TOKEN_JSON", "").strip()
    if env_yt_token and not get_youtube_auth():
        try:
            from app.worker.youtube_uploader import load_youtube_credentials

            creds = load_youtube_credentials(env_yt_token)
            yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
            ch_resp = yt.channels().list(part="snippet", mine=True).execute()
            items = ch_resp.get("items", [])
            ch_id = items[0]["id"] if items else ""
            ch_title = items[0]["snippet"]["title"] if items else "Connected Channel"
            save_youtube_auth(ch_id, ch_title, creds.to_json())
            logger.info("Imported YouTube channel from env: %s (%s)", ch_title, ch_id)
        except Exception as exc:
            logger.warning("Could not import YOUTUBE_TOKEN_JSON from env: %s", exc)
    if not scheduler.running:
        import asyncio as _asyncio

        scheduler._eventloop = _asyncio.get_running_loop()
        scheduler.start()
    sync_scheduler_from_settings()
    logger.info("Tamil AI News Studio dashboard started.")
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)


app = FastAPI(title="QuantumFacts — Tamil Realistic POV Video Studio", lifespan=lifespan)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "app" / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))


def _compute_asset_version() -> str:
    h = hashlib.sha1()
    for rel in ("app/static/app.js", "app/static/style.css"):
        p = BASE_DIR / rel
        if p.exists():
            h.update(p.read_bytes())
    return h.hexdigest()[:10]


ASSET_VERSION = _compute_asset_version()
GPU_WORKER_META: dict[str, Any] = {}


def _disk_stats() -> dict[str, Any]:
    usage = shutil.disk_usage(str(BASE_DIR))
    return {
        "total_gb": round(usage.total / (1024**3), 2),
        "used_gb": round(usage.used / (1024**3), 2),
        "free_gb": round(usage.free / (1024**3), 2),
        "used_percent": round((usage.used / max(1, usage.total)) * 100, 1),
    }


def _env_key_presence() -> dict[str, bool]:
    return {
        "GITHUB_TOKEN": bool(env.GITHUB_TOKEN),
        "YOUTUBE_OAUTH": bool(env.YOUTUBE_CLIENT_ID and env.YOUTUBE_CLIENT_SECRET),
        "GEMINI_API_KEY": bool(env.GEMINI_API_KEY),
        "GROQ_API_KEY": bool(env.GROQ_API_KEY),
        "HF_TOKEN": bool(env.HF_TOKEN),
        "KAGGLE_GPU_TPU_26H": bool(os.getenv("KAGGLE_API_TOKEN") or (Path.home() / ".kaggle" / "access_token").exists()),
        "NVIDIA_NIM_FREE": bool(os.getenv("NVIDIA_API_KEY")),
        "MODELSCOPE_FREE": bool(os.getenv("MODELSCOPE_API_TOKEN")),
        "SILICONFLOW_FREE": bool(os.getenv("SILICONFLOW_API_KEY")),
        "LIGHTNING_L4_GPU": bool(env.LIGHTNING_API_KEY or env.LIGHTNING_LOGIN_JSON or (Path.home() / ".lightning" / "login.json").exists()),
        "MODAL_VIDEO_GPU": bool(env.MODAL_VIDEO_URL or get_all_settings().get("modal_video_url")),
        "CLOUDFLARE_AI": bool(env.CF_ACCOUNT_ID and env.CF_API_TOKEN),
        "PEXELS_API_KEY": bool(env.PEXELS_API_KEY),
        "PIXABAY_API_KEY": bool(env.PIXABAY_API_KEY),
    }


# ---------------------------------------------------------------------------
# Health & Auth Pages
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    return {"status": "ok", "service": "tamil-ai-news-studio"}


@app.get("/privacy", response_class=HTMLResponse)
async def privacy_policy_page():
    return HTMLResponse(
        """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>QuantumFacts Studio — Privacy Policy</title>
        <style>body{font-family:system-ui,sans-serif;max-width:760px;margin:48px auto;padding:0 20px;line-height:1.65;background:#0b1120;color:#e2e8f0}h1,h2{color:#f8fafc}a{color:#38bdf8}</style>
        </head><body><h1>QuantumFacts Studio — Privacy Policy</h1>
        <p><strong>Effective Date:</strong> December 2026</p>
        <p>QuantumFacts Studio is a private automation tool operated solely by the channel owner to render and publish original educational videos to the owner's own YouTube channel via the YouTube Data API v3.</p>
        <h2>Data Accessed</h2>
        <p>The application requests only YouTube Data API v3 scopes (<code>youtube</code>, <code>youtube.upload</code>, and <code>youtube.readonly</code>) strictly to upload videos/thumbnails, organize uploaded videos into the owner's series playlists, and display the connected channel title inside the private admin dashboard.</p>
        <h2>Data Storage &amp; Sharing</h2>
        <p>OAuth credentials are stored exclusively on the owner's private server and private GitHub Actions secrets. No user data is sold, shared with third parties, or accessed for any other account. Temporary rendered media files are automatically deleted immediately after upload.</p>
        <h2>Contact</h2>
        <p>For questions or token revocation requests, contact <a href="mailto:amazingworld000times@gmail.com">amazingworld000times@gmail.com</a> or revoke access anytime in <a href="https://myaccount.google.com/permissions">Google Account Permissions</a>.</p>
        </body></html>"""
    )


@app.get("/terms", response_class=HTMLResponse)
async def terms_of_service_page():
    return HTMLResponse(
        """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>QuantumFacts Studio — Terms of Service</title>
        <style>body{font-family:system-ui,sans-serif;max-width:760px;margin:48px auto;padding:0 20px;line-height:1.65;background:#0b1120;color:#e2e8f0}h1{color:#f8fafc}a{color:#38bdf8}</style>
        </head><body><h1>QuantumFacts Studio — Terms of Service</h1>
        <p>QuantumFacts Studio is a private self-hosted publishing tool operated exclusively by the QuantumFacts channel administrator in compliance with the <a href="https://www.youtube.com/t/terms">YouTube Terms of Service</a> and <a href="https://policies.google.com/privacy">Google Privacy Policy</a>.</p>
        </body></html>"""
    )


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if get_current_user(request):
        return RedirectResponse(url="/", status_code=302)
    resp = templates.TemplateResponse(request, "login.html", {"error": "", "asset_version": ASSET_VERSION})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/login")
async def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    if not verify_admin_credentials(username, password):
        return templates.TemplateResponse(
            request, "login.html", {"error": "Invalid username or password.", "asset_version": ASSET_VERSION}, status_code=401
        )
    resp = RedirectResponse(url="/", status_code=302)
    resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=create_session_token(username),
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
        secure=env.PUBLIC_BASE_URL.startswith("https://"),
    )
    return resp


@app.post("/logout")
async def logout():
    resp = RedirectResponse(url="/login", status_code=302)
    resp.delete_cookie(SESSION_COOKIE_NAME)
    return resp


@app.get("/", response_class=HTMLResponse)
async def dashboard_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    resp = templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "username": user,
            "public_base_url": env.PUBLIC_BASE_URL,
            "schedule_presets": SCHEDULE_PRESETS,
            "asset_version": ASSET_VERSION,
        },
    )
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------------------------------------------------------------------
# Overview & Settings API
# ---------------------------------------------------------------------------

@app.get("/api/overview")
async def api_overview(_user: str = Depends(require_admin)):
    settings = get_all_settings()
    yt = get_youtube_auth()
    yt_tok = yt.get("token_json", "") if yt else ""
    return {
        "settings": settings,
        "anchors": list_anchors(),
        "jobs": list_jobs(limit=25),
        "series": list_series_configs(),
        "mixer_preview": peek_mixer_queue(settings, count=6),
        "genres": GENRE_CATALOG,
        "visual_styles": list(VISUAL_STYLES.values()),
        "episode_formats": list(EPISODE_FORMATS.values()),
        "mixer_modes": list(MIXER_MODES.values()),
        "scheduler": get_scheduler_info(),
        "disk": _disk_stats(),
        "git": get_git_status(settings.get("github_branch")),
        "env_keys": _env_key_presence(),
        "gpu_worker": {
            "video_url": str(settings.get("modal_video_url") or env.MODAL_VIDEO_URL or ""),
            "gpu_name": str(GPU_WORKER_META.get("gpu_name") or ""),
            "model_id": str(GPU_WORKER_META.get("model_id") or ""),
            "registered_at": str(GPU_WORKER_META.get("registered_at") or ""),
        },
        "youtube": {
            "connected": bool(yt and yt_tok),
            "has_playlist_scope": token_has_playlist_scope(yt_tok),
            "channel_id": yt.get("channel_id", "") if yt else "",
            "channel_title": yt.get("channel_title", "") if yt else "",
            "updated_at": yt.get("updated_at", "") if yt else "",
        },
    }


# ---------------------------------------------------------------------------
# V8 Multi-Genre Series, Auto-Mixer & Playlist API
# ---------------------------------------------------------------------------

@app.get("/api/series")
async def api_list_series(_user: str = Depends(require_admin)):
    settings = get_all_settings()
    return {
        "series": list_series_configs(),
        "mixer_preview": peek_mixer_queue(settings, count=6),
        "mixer_mode": settings.get("mixer_mode", "round_robin"),
        "visual_style": settings.get("visual_style", "realistic_cinema"),
        "episode_format": settings.get("episode_format", "auto_by_genre"),
        "auto_add_to_playlist": bool(settings.get("auto_add_to_playlist", True)),
    }


@app.put("/api/series")
async def api_save_series(request: Request, _user: str = Depends(require_admin)):
    payload = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Expected JSON object.")
    setting_updates: dict[str, Any] = {}
    for k in ("mixer_mode", "visual_style", "episode_format", "auto_add_to_playlist", "hf_lipsync_space", "content_mode"):
        if k in payload:
            setting_updates[k] = payload[k]
    if payload.get("reset_mixer_cursor"):
        setting_updates["mixer_cursor"] = 0
    if setting_updates:
        update_settings(setting_updates)
    items = payload.get("series")
    if isinstance(items, list):
        bulk_update_series_configs(items)
    settings = get_all_settings()
    return {
        "ok": True,
        "series": list_series_configs(),
        "mixer_preview": peek_mixer_queue(settings, count=6),
        "settings": settings,
    }


@app.post("/api/series/preset")
async def api_apply_series_preset(request: Request, _user: str = Depends(require_admin)):
    body = await request.json()
    preset = str(body.get("preset") or "").strip()
    cur = list_series_configs()
    updates: list[dict[str, Any]] = []
    mixer_mode = "weighted_mix"
    if preset == "understanding_boost":
        for s in cur:
            gid = s["genre_id"]
            if gid == "how_machines_build_3d":
                updates.append({"genre_id": gid, "enabled_in_mixer": True, "mixer_weight": 3})
            elif gid in ("whats_inside_home_3d", "how_things_made_3d", "human_body_science_3d"):
                updates.append({"genre_id": gid, "enabled_in_mixer": True, "mixer_weight": 2})
            elif gid == "pov_life_finance":
                updates.append({"genre_id": gid, "enabled_in_mixer": True, "mixer_weight": 1})
            else:
                updates.append({"genre_id": gid, "enabled_in_mixer": False, "mixer_weight": 1})
    elif preset == "explainers_mix":
        mixer_mode = "round_robin"
        picks = {
            "how_machines_build_3d",
            "whats_inside_home_3d",
            "how_things_made_3d",
            "human_body_science_3d",
            "world_amazing_realistic",
            "ai_tech_future",
        }
        for s in cur:
            updates.append({"genre_id": s["genre_id"], "enabled_in_mixer": s["genre_id"] in picks, "mixer_weight": 1})
    elif preset == "enable_all":
        mixer_mode = "round_robin"
        for s in cur:
            updates.append({"genre_id": s["genre_id"], "enabled_in_mixer": True, "mixer_weight": 1})
    elif preset in ("build_finance_science", "understanding_all"):
        mixer_mode = "weighted_mix"
        picks = {
            "how_machines_build_3d": 3,
            "whats_inside_home_3d": 2,
            "how_things_made_3d": 2,
            "human_body_science_3d": 1,
            "pov_life_finance": 2,
            "world_amazing_realistic": 1,
        }
        for s in cur:
            gid = s["genre_id"]
            updates.append({"genre_id": gid, "enabled_in_mixer": gid in picks, "mixer_weight": picks.get(gid, 1)})
    else:
        raise HTTPException(status_code=400, detail=f"Unknown preset: {preset}")

    bulk_update_series_configs(updates)
    update_settings({"mixer_mode": mixer_mode, "mixer_cursor": 0})
    settings = get_all_settings()
    return {
        "ok": True,
        "series": list_series_configs(),
        "mixer_preview": peek_mixer_queue(settings, count=6),
        "settings": settings,
    }


@app.get("/api/youtube/playlists")
async def api_list_youtube_playlists(_user: str = Depends(require_admin)):
    yt = get_youtube_auth()
    if not yt or not yt.get("token_json"):
        raise HTTPException(status_code=404, detail="No YouTube channel connected yet.")
    try:
        pls = list_channel_playlists(yt["token_json"])
        return {
            "ok": True,
            "has_playlist_scope": token_has_playlist_scope(yt["token_json"]),
            "playlists": pls,
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not fetch YouTube playlists: {exc}") from exc


@app.delete("/api/youtube/videos/{video_id}")
async def api_delete_youtube_video(video_id: str, _user: str = Depends(require_admin)):
    yt = get_youtube_auth()
    if not yt or not yt.get("token_json"):
        raise HTTPException(status_code=404, detail="No YouTube channel connected yet.")
    try:
        return delete_youtube_video(video_id, yt["token_json"])
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not delete YouTube video {video_id}: {exc}") from exc


@app.get("/api/settings")
async def api_get_settings(_user: str = Depends(require_admin)):
    return {"settings": get_all_settings(), "scheduler": get_scheduler_info()}


@app.put("/api/settings")
async def api_update_settings(request: Request, _user: str = Depends(require_admin)):
    payload = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Expected JSON object.")
    # Apply cron preset automatically if user selected a non-custom preset
    preset = payload.get("schedule_preset")
    if preset in SCHEDULE_PRESETS:
        payload["schedule_cron"] = SCHEDULE_PRESETS[preset]

    updated = update_settings(payload)
    try:
        sched_info = sync_scheduler_from_settings()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid cron expression or timezone: {exc}") from exc
    return {"ok": True, "settings": updated, "scheduler": sched_info}


# ---------------------------------------------------------------------------
# Anchor Personas API
# ---------------------------------------------------------------------------

@app.get("/api/anchors")
async def api_list_anchors(_user: str = Depends(require_admin)):
    return {"anchors": list_anchors()}


@app.post("/api/anchors")
async def api_upsert_anchor(request: Request, _user: str = Depends(require_admin)):
    data = await request.json()
    name = str(data.get("name", "")).strip()
    if not name:
        raise HTTPException(status_code=400, detail="Anchor name is required.")
    raw_id = str(data.get("id", "")).strip()
    if not raw_id:
        slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:28]
        raw_id = f"custom_{slug or 'anchor'}"
    data["id"] = raw_id
    saved = upsert_anchor(data)
    return {"ok": True, "anchor": saved}


@app.delete("/api/anchors/{anchor_id}")
async def api_delete_anchor(anchor_id: str, _user: str = Depends(require_admin)):
    ok = delete_anchor(anchor_id)
    if not ok:
        raise HTTPException(status_code=400, detail="Cannot delete built-in voice model or voice model not found.")
    return {"ok": True}


# ---------------------------------------------------------------------------
# Jobs & Manual Trigger API
# ---------------------------------------------------------------------------

@app.post("/api/jobs/trigger")
async def api_trigger_job(request: Request, _user: str = Depends(require_admin)):
    body = await request.json()
    job = await dispatch_render_job(
        trigger_source="manual_mixer" if body.get("use_mixer") or body.get("content_mode") == "__mixer__" else "manual",
        video_mode=body.get("video_mode"),
        anchor_id=body.get("anchor_id"),
        content_mode=body.get("content_mode"),
        visual_style=body.get("visual_style"),
        episode_format=body.get("episode_format"),
        use_mixer=bool(body.get("use_mixer", False)),
        custom_topic=str(body.get("custom_topic", "")).strip(),
        dry_run=bool(body.get("dry_run", False)),
        backend_override=body.get("backend"),
    )
    return {"ok": True, "job": job}


@app.get("/api/jobs")
async def api_list_jobs(_user: str = Depends(require_admin)):
    return {"jobs": list_jobs(limit=30)}


@app.get("/api/jobs/{job_id}")
async def api_get_job(job_id: str, _user: str = Depends(require_admin)):
    job = get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return {"job": job}


# ---------------------------------------------------------------------------
# YouTube Channel OAuth 2.0 Flow (Connect Once -> Export Token for GitHub Secrets)
# ---------------------------------------------------------------------------

def _youtube_oauth_flow() -> Flow:
    if not env.YOUTUBE_CLIENT_ID or not env.YOUTUBE_CLIENT_SECRET:
        raise HTTPException(
            status_code=400,
            detail="Set YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET in .env first.",
        )
    client_config = {
        "web": {
            "client_id": env.YOUTUBE_CLIENT_ID,
            "client_secret": env.YOUTUBE_CLIENT_SECRET,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [f"{env.PUBLIC_BASE_URL}/oauth/youtube/callback"],
        }
    }
    return Flow.from_client_config(
        client_config,
        scopes=YOUTUBE_SCOPES,
        redirect_uri=f"{env.PUBLIC_BASE_URL}/oauth/youtube/callback",
    )


@app.get("/oauth/youtube/start")
async def youtube_oauth_start(_user: str = Depends(require_admin)):
    flow = _youtube_oauth_flow()
    auth_url, _state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )
    return RedirectResponse(url=auth_url)


@app.get("/oauth/youtube/callback")
async def youtube_oauth_callback(request: Request, code: str = "", _user: str = Depends(require_admin)):
    if not code:
        raise HTTPException(status_code=400, detail="Missing OAuth authorization code.")
    flow = _youtube_oauth_flow()
    flow.fetch_token(code=code)
    creds = flow.credentials

    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
    ch_resp = youtube.channels().list(part="snippet", mine=True).execute()
    items = ch_resp.get("items", [])
    ch_id = items[0]["id"] if items else ""
    ch_title = items[0]["snippet"]["title"] if items else "Connected Channel"

    token_json = creds.to_json()
    save_youtube_auth(ch_id, ch_title, token_json)
    settings = get_all_settings()
    sync_res = sync_github_actions_secret(
        secret_name="YOUTUBE_TOKEN_JSON",
        secret_value=token_json,
        owner=settings.get("github_owner") or env.GITHUB_OWNER,
        repo=settings.get("github_repo") or env.GITHUB_REPO,
    )
    logger.info("YouTube OAuth connected for '%s'; GitHub Secret sync: %s", ch_title, sync_res)
    return RedirectResponse(url="/#youtube", status_code=302)


@app.get("/api/youtube/export-secret")
async def api_export_youtube_secret(_user: str = Depends(require_admin)):
    yt = get_youtube_auth()
    if not yt or not yt.get("token_json"):
        raise HTTPException(status_code=404, detail="No YouTube channel connected yet.")
    return {
        "secret_name": "YOUTUBE_TOKEN_JSON",
        "channel_title": yt["channel_title"],
        "value": yt["token_json"],
    }


# ---------------------------------------------------------------------------
# GitHub Pull Updater & Webhooks
# ---------------------------------------------------------------------------

@app.get("/api/system/git-status")
async def api_git_status(_user: str = Depends(require_admin)):
    settings = get_all_settings()
    return get_git_status(settings.get("github_branch"))


@app.post("/api/system/git-pull")
async def api_git_pull(request: Request, _user: str = Depends(require_admin)):
    body = {}
    try:
        body = await request.json()
    except Exception:
        pass
    settings = get_all_settings()
    branch = body.get("branch") or settings.get("github_branch") or env.GITHUB_BRANCH
    restart = bool(body.get("restart", True))
    res = pull_latest_from_github(branch=branch, restart_service=restart)
    return JSONResponse(res, status_code=200 if res.get("ok") else 500)


@app.post("/api/webhooks/github-push")
async def webhook_github_push(request: Request):
    raw = await request.body()
    sig = request.headers.get("X-Hub-Signature-256", "")
    if not verify_github_signature(raw, sig):
        raise HTTPException(status_code=403, detail="Invalid GitHub webhook signature.")
    settings = get_all_settings()
    res = pull_latest_from_github(branch=settings.get("github_branch"), restart_service=True)
    return res


@app.post("/api/webhooks/deploy-pull")
async def webhook_deploy_pull(_ok: None = Depends(verify_webhook_secret)):
    """Triggered automatically by local scripts/deploy_push.ps1 right after pushing to GitHub."""
    settings = get_all_settings()
    res = pull_latest_from_github(branch=settings.get("github_branch"), restart_service=True)
    return JSONResponse(res, status_code=200 if res.get("ok") else 500)


@app.post("/api/webhooks/sync-youtube-token")
async def webhook_sync_youtube_token(request: Request, _ok: None = Depends(verify_webhook_secret)):
    """Allows local scripts/get_youtube_token.py to push a freshly authorized YouTube OAuth token to VM + GitHub."""
    payload = await request.json()
    ch_id = str(payload.get("channel_id", "")).strip()
    ch_title = str(payload.get("channel_title", "Connected Channel")).strip()
    token_json = str(payload.get("token_json", "")).strip()
    if not token_json:
        raise HTTPException(status_code=400, detail="token_json required.")
    save_youtube_auth(ch_id, ch_title, token_json)
    settings = get_all_settings()
    sync_res = sync_github_actions_secret(
        secret_name="YOUTUBE_TOKEN_JSON",
        secret_value=token_json,
        owner=settings.get("github_owner") or env.GITHUB_OWNER,
        repo=settings.get("github_repo") or env.GITHUB_REPO,
    )
    logger.info("Synced YouTube OAuth token via webhook for '%s'; GitHub Secret sync: %s", ch_title, sync_res)
    return {"ok": True, "channel_id": ch_id, "channel_title": ch_title, "github_sync": sync_res}


@app.post("/api/webhooks/job-status")
async def webhook_job_status(request: Request, _ok: None = Depends(verify_webhook_secret)):
    payload = await request.json()
    job_id = str(payload.get("job_id", "")).strip()
    if not job_id:
        raise HTTPException(status_code=400, detail="job_id required.")
    updated = update_job(job_id, payload)
    if payload.get("story_hash") and payload.get("story_title"):
        record_covered_story(
            str(payload["story_hash"]),
            str(payload["story_title"]),
            str(payload.get("story_url", "")),
        )
    job_row = updated or get_job(job_id) or {}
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
    return {"ok": True, "job": updated}


# ---------------------------------------------------------------------------
# Zero-Card Free GPU Video Worker (Google Colab T4 / Kaggle / Modal Auto-Link)
# ---------------------------------------------------------------------------

@app.post("/api/gpu-worker/register")
async def api_gpu_worker_register(request: Request, _ok: None = Depends(verify_webhook_secret)):
    """Called automatically by the 1-click Colab/Kaggle GPU notebook when its Cloudflare tunnel opens."""
    payload = await request.json()
    video_url = str(payload.get("video_url") or "").strip()
    if not video_url.startswith("https://"):
        raise HTTPException(status_code=400, detail="video_url must start with https://")
    gpu_name = str(payload.get("gpu_name") or "Free GPU").strip()[:80]
    model_id = str(payload.get("model_id") or "LTX-Video-0.9.5").strip()[:100]
    current = get_all_settings()
    clip_cnt = max(10, int(current.get("ai_broll_clip_count") or 5))
    update_settings({"modal_video_url": video_url, "ai_broll_clip_count": clip_cnt})
    GPU_WORKER_META.clear()
    GPU_WORKER_META.update(
        {
            "video_url": video_url,
            "gpu_name": gpu_name,
            "model_id": model_id,
            "registered_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    logger.info("Registered Free GPU Video Worker: %s (%s / %s)", video_url, gpu_name, model_id)
    return {"ok": True, "video_url": video_url, "gpu_name": gpu_name, "model_id": model_id, "ai_broll_clip_count": clip_cnt}


@app.post("/api/gpu-worker/ping")
async def api_gpu_worker_ping(_user: str = Depends(require_admin)):
    """Live health ping against the currently configured Colab/Kaggle/Modal Free GPU video server."""
    settings = get_all_settings()
    video_url = str(settings.get("modal_video_url") or env.MODAL_VIDEO_URL or "").strip()
    if not video_url:
        return {"online": False, "error": "No GPU video endpoint URL set yet. Run the 1-Click Free GPU Notebook first."}
    secret = (env.MODAL_VIDEO_SECRET or env.DASHBOARD_WEBHOOK_SECRET or "").strip()
    t0 = time.time()
    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
            resp = await client.post(video_url, json={"health": True, "secret": secret})
        ms = int((time.time() - t0) * 1000)
        if resp.status_code == 200:
            data = resp.json() if "json" in (resp.headers.get("content-type", "").lower()) else {}
            if data.get("gpu") or data.get("model"):
                GPU_WORKER_META.update(
                    {
                        "video_url": video_url,
                        "gpu_name": str(data.get("gpu") or GPU_WORKER_META.get("gpu_name") or "Free GPU"),
                        "model_id": str(data.get("model") or GPU_WORKER_META.get("model_id") or ""),
                    }
                )
            return {
                "online": True,
                "latency_ms": ms,
                "gpu": data.get("gpu", ""),
                "model": data.get("model", ""),
                "clips_served": data.get("clips_served", 0),
                "video_url": video_url,
            }
        return {"online": False, "latency_ms": ms, "error": f"HTTP {resp.status_code}: {resp.text[:160]}"}
    except Exception as exc:
        return {"online": False, "error": str(exc)[:180]}


@app.get("/api/gpu-worker/notebook")
async def api_gpu_worker_notebook(_user: str = Depends(require_admin)):
    """Download a pre-wired 1-Click Google Colab / Kaggle Free GPU Video Server notebook (.ipynb)."""
    video_secret = (env.MODAL_VIDEO_SECRET or env.DASHBOARD_WEBHOOK_SECRET or "").strip()
    nb_json = build_free_gpu_notebook_json(
        dashboard_url=env.PUBLIC_BASE_URL,
        webhook_secret=env.DASHBOARD_WEBHOOK_SECRET,
        video_secret=video_secret,
        hf_token=env.HF_TOKEN,
    )
    return Response(
        content=nb_json.encode("utf-8"),
        media_type="application/x-ipynb+json",
        headers={
            "Content-Disposition": 'attachment; filename="QuantumFacts_Free_GPU_Video_Server.ipynb"',
            "Cache-Control": "no-store",
        },
    )
