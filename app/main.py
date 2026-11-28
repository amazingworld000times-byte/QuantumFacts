from __future__ import annotations

import json
import logging
import os
import re
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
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
from app.config import ANCHOR_UPLOADS_DIR, BASE_DIR, env
from app.database import (
    delete_anchor,
    get_all_settings,
    get_anchor,
    get_job,
    get_youtube_auth,
    init_db,
    list_anchors,
    list_jobs,
    record_covered_story,
    save_youtube_auth,
    update_job,
    update_settings,
    upsert_anchor,
)
from app.github_ops import get_git_status, pull_latest_from_github
from app.scheduler import (
    SCHEDULE_PRESETS,
    dispatch_render_job,
    get_scheduler_info,
    scheduler,
    sync_scheduler_from_settings,
)
from app.worker.youtube_uploader import YOUTUBE_SCOPES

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
        scheduler.start()
    sync_scheduler_from_settings()
    logger.info("Tamil AI News Studio dashboard started.")
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)


app = FastAPI(title="Tamil AI News Studio Dashboard", lifespan=lifespan)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "app" / "static")), name="static")
app.mount("/media/anchors", StaticFiles(directory=str(ANCHOR_UPLOADS_DIR)), name="anchor_media")
templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))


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


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if get_current_user(request):
        return RedirectResponse(url="/", status_code=302)
    return templates.TemplateResponse(request, "login.html", {"error": ""})


@app.post("/login")
async def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    if not verify_admin_credentials(username, password):
        return templates.TemplateResponse(
            request, "login.html", {"error": "Invalid username or password."}, status_code=401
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
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "username": user,
            "public_base_url": env.PUBLIC_BASE_URL,
            "schedule_presets": SCHEDULE_PRESETS,
        },
    )


# ---------------------------------------------------------------------------
# Overview & Settings API
# ---------------------------------------------------------------------------

@app.get("/api/overview")
async def api_overview(_user: str = Depends(require_admin)):
    settings = get_all_settings()
    yt = get_youtube_auth()
    return {
        "settings": settings,
        "anchors": list_anchors(),
        "jobs": list_jobs(limit=25),
        "scheduler": get_scheduler_info(),
        "disk": _disk_stats(),
        "git": get_git_status(settings.get("github_branch")),
        "env_keys": _env_key_presence(),
        "youtube": {
            "connected": bool(yt and yt.get("token_json")),
            "channel_id": yt.get("channel_id", "") if yt else "",
            "channel_title": yt.get("channel_title", "") if yt else "",
            "updated_at": yt.get("updated_at", "") if yt else "",
        },
    }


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
        raise HTTPException(status_code=400, detail="Cannot delete built-in anchor or anchor not found.")
    return {"ok": True}


@app.post("/api/anchors/{anchor_id}/upload-portrait")
async def api_upload_anchor_portrait(
    anchor_id: str,
    file: UploadFile = File(...),
    _user: str = Depends(require_admin),
):
    anchor = get_anchor(anchor_id)
    if not anchor:
        raise HTTPException(status_code=404, detail="Anchor not found.")
    ext = Path(file.filename or "portrait.jpg").suffix.lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        raise HTTPException(status_code=400, detail="Upload a JPG, PNG, or WEBP portrait.")
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", anchor_id)
    dest = ANCHOR_UPLOADS_DIR / f"{safe_id}{ext}"
    content = await file.read()
    if len(content) > 8 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Image too large (max 8 MB).")
    dest.write_bytes(content)

    # Save publicly reachable URL so GitHub Actions runner can also fetch it if PUBLIC_BASE_URL is public
    public_portrait_url = f"{env.PUBLIC_BASE_URL}/media/anchors/{dest.name}"
    anchor["portrait_url"] = public_portrait_url
    updated = upsert_anchor(anchor)
    return {"ok": True, "portrait_url": public_portrait_url, "anchor": updated}


# ---------------------------------------------------------------------------
# Jobs & Manual Trigger API
# ---------------------------------------------------------------------------

@app.post("/api/jobs/trigger")
async def api_trigger_job(request: Request, _user: str = Depends(require_admin)):
    body = await request.json()
    job = await dispatch_render_job(
        trigger_source="manual",
        video_mode=body.get("video_mode"),
        anchor_id=body.get("anchor_id"),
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

    save_youtube_auth(ch_id, ch_title, creds.to_json())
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
    return {"ok": True, "job": updated}
