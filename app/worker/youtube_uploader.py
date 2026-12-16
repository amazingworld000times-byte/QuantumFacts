from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

logger = logging.getLogger("tamil_studio.youtube")

# Full youtube scope unlocks automatic playlist creation & adding videos to series playlists!
YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]

PLAYLIST_WRITE_SCOPES = {
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.force-ssl",
}


def token_has_playlist_scope(token_json_str: str | None = None) -> bool:
    raw = (token_json_str or os.getenv("YOUTUBE_TOKEN_JSON", "")).strip()
    if not raw:
        return False
    try:
        data = json.loads(raw)
        scopes = set(data.get("scopes") or [])
        return bool(scopes & PLAYLIST_WRITE_SCOPES)
    except Exception:
        return False


def load_youtube_credentials(token_json_str: str | None = None) -> Credentials:
    raw = (token_json_str or os.getenv("YOUTUBE_TOKEN_JSON", "")).strip()
    if not raw:
        raise RuntimeError(
            "YOUTUBE_TOKEN_JSON is missing. Connect your YouTube channel in the GCP Dashboard and copy the token secret to GitHub Secrets."
        )
    data = json.loads(raw)
    # Preserve the token's originally granted scopes so existing tokens never fail refresh before re-consent!
    granted_scopes = data.get("scopes") or YOUTUBE_SCOPES
    creds = Credentials.from_authorized_user_info(data, scopes=granted_scopes)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
    return creds


def list_channel_playlists(token_json_str: str | None = None, max_results: int = 50) -> list[dict[str, str]]:
    """Fetch existing YouTube playlists on the connected channel."""
    creds = load_youtube_credentials(token_json_str)
    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
    resp = youtube.playlists().list(
        part="snippet,contentDetails,status",
        mine=True,
        maxResults=min(50, max(1, int(max_results))),
    ).execute()
    out: list[dict[str, str]] = []
    for item in resp.get("items") or []:
        pid = item.get("id", "")
        snip = item.get("snippet") or {}
        if pid:
            out.append(
                {
                    "id": pid,
                    "title": str(snip.get("title") or ""),
                    "url": f"https://www.youtube.com/playlist?list={pid}",
                    "privacy": str((item.get("status") or {}).get("privacyStatus") or "public"),
                    "item_count": str((item.get("contentDetails") or {}).get("itemCount") or 0),
                }
            )
    return out


def ensure_youtube_playlist(
    youtube: Any,
    *,
    playlist_id: str = "",
    playlist_title: str = "",
    description: str = "",
    privacy_status: str = "public",
) -> tuple[str, str]:
    """Find an existing matching YouTube playlist or create it cleanly (zero duplicates)."""
    clean_pid = (playlist_id or "").strip()
    clean_title = (playlist_title or "").strip()[:145]

    if clean_pid:
        try:
            chk = youtube.playlists().list(part="snippet", id=clean_pid).execute()
            if chk.get("items"):
                return clean_pid, f"https://www.youtube.com/playlist?list={clean_pid}"
            logger.warning("Configured playlist_id '%s' was not found on channel; searching/creating by title.", clean_pid)
        except Exception as exc:
            logger.warning("Could not verify playlist_id '%s' (%s); falling back to title lookup.", clean_pid, exc)

    if not clean_title:
        return "", ""

    # Search channel playlists by normalized title first so we never create duplicates
    try:
        resp = youtube.playlists().list(part="snippet", mine=True, maxResults=50).execute()
        target_low = clean_title.lower()
        for item in resp.get("items") or []:
            t = str((item.get("snippet") or {}).get("title") or "").strip()
            if t.lower() == target_low and item.get("id"):
                pid = str(item["id"])
                logger.info("Matched existing YouTube playlist '%s' (%s).", t, pid)
                return pid, f"https://www.youtube.com/playlist?list={pid}"
    except Exception as exc:
        logger.warning("Could not list existing playlists (%s); attempting direct create.", exc)

    pl_privacy = privacy_status if privacy_status in ("private", "unlisted", "public") else "public"
    body = {
        "snippet": {
            "title": clean_title,
            "description": (description or f"Automated series playlist: {clean_title}")[:4800],
            "defaultLanguage": "ta",
        },
        "status": {
            "privacyStatus": pl_privacy,
        },
    }
    created = youtube.playlists().insert(part="snippet,status", body=body).execute()
    pid = str(created.get("id") or "")
    if not pid:
        return "", ""
    url = f"https://www.youtube.com/playlist?list={pid}"
    logger.info("Created new YouTube playlist '%s': %s", clean_title, url)
    return pid, url


def add_video_to_playlist(youtube: Any, playlist_id: str, video_id: str) -> bool:
    if not playlist_id or not video_id:
        return False
    body = {
        "snippet": {
            "playlistId": playlist_id,
            "resourceId": {
                "kind": "youtube#video",
                "videoId": video_id,
            },
        }
    }
    try:
        youtube.playlistItems().insert(part="snippet", body=body).execute()
        logger.info("Added video %s to YouTube playlist %s", video_id, playlist_id)
        return True
    except Exception as exc:
        err_s = str(exc)
        if "alreadyExists" in err_s or "409" in err_s and "already exists" in err_s.lower():
            logger.info("Video %s is already in YouTube playlist %s (409 alreadyExists treated as OK).", video_id, playlist_id)
            return True
        raise


def upload_video_to_youtube(
    *,
    video_path: Path,
    title: str,
    description: str,
    tags: list[str],
    category_id: str = "27",
    privacy_status: str = "private",
    contains_synthetic_media: bool = True,
    thumbnail_path: Path | None = None,
    token_json_str: str | None = None,
    playlist_id: str = "",
    playlist_title: str = "",
    playlist_description: str = "",
    auto_playlist: bool = True,
) -> dict[str, Any]:
    """Upload MP4 video to YouTube via Data API v3 with synthetic media disclosure, thumbnail & auto-playlist."""
    creds = load_youtube_credentials(token_json_str)
    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)

    clean_tags = [t.strip().lstrip("#") for t in tags if t and t.strip()][:25]
    body = {
        "snippet": {
            "title": title[:99],
            "description": description[:4900],
            "tags": clean_tags,
            "categoryId": str(category_id or "27"),
            "defaultLanguage": "ta",
        },
        "status": {
            "privacyStatus": privacy_status if privacy_status in ("private", "unlisted", "public") else "private",
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": bool(contains_synthetic_media),
        },
    }

    media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True, chunksize=8 * 1024 * 1024)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            logger.info("YouTube upload progress: %d%%", int(status.progress() * 100))

    video_id = response["id"]
    video_url = f"https://www.youtube.com/watch?v={video_id}"
    logger.info("Uploaded YouTube video: %s", video_url)

    if thumbnail_path and thumbnail_path.exists():
        try:
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/jpeg"),
            ).execute()
            logger.info("Uploaded custom thumbnail for %s", video_id)
        except Exception as exc:
            logger.warning("Thumbnail upload skipped (%s)", exc)

    resolved_pid = ""
    resolved_purl = ""
    playlist_warning = ""
    if auto_playlist and (playlist_id or playlist_title):
        if not token_has_playlist_scope(token_json_str):
            playlist_warning = (
                "Video uploaded, but auto-playlist needs YouTube playlist scope: "
                "click 'Connect YouTube OAuth' once in Dashboard Tab 5 to grant playlist permission."
            )
            logger.warning(playlist_warning)
        else:
            try:
                resolved_pid, resolved_purl = ensure_youtube_playlist(
                    youtube,
                    playlist_id=playlist_id,
                    playlist_title=playlist_title,
                    description=playlist_description,
                    privacy_status=privacy_status if privacy_status in ("private", "unlisted", "public") else "public",
                )
                if resolved_pid:
                    add_video_to_playlist(youtube, resolved_pid, video_id)
            except Exception as pl_exc:
                playlist_warning = f"Playlist assignment skipped ({pl_exc})"
                logger.warning(playlist_warning)

    return {
        "video_id": video_id,
        "url": video_url,
        "playlist_id": resolved_pid,
        "playlist_url": resolved_purl,
        "playlist_warning": playlist_warning,
    }


def delete_youtube_video(video_id: str, token_json_str: str | None = None) -> dict[str, Any]:
    """Delete an uploaded video from the connected YouTube channel (requires full youtube scope)."""
    vid = (video_id or "").strip()
    if not vid:
        raise ValueError("video_id is required")
    creds = load_youtube_credentials(token_json_str)
    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
    info = youtube.videos().list(part="snippet", id=vid).execute()
    items = info.get("items") or []
    title = items[0]["snippet"]["title"] if items else ""
    if not items:
        return {"ok": True, "video_id": vid, "deleted": False, "title": "", "note": "Video already deleted or not found."}
    youtube.videos().delete(id=vid).execute()
    logger.info("Deleted YouTube video %s (%s)", vid, title)
    return {"ok": True, "video_id": vid, "deleted": True, "title": title}
