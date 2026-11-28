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

YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]


def load_youtube_credentials(token_json_str: str | None = None) -> Credentials:
    raw = (token_json_str or os.getenv("YOUTUBE_TOKEN_JSON", "")).strip()
    if not raw:
        raise RuntimeError(
            "YOUTUBE_TOKEN_JSON is missing. Connect your YouTube channel in the GCP Dashboard and copy the token secret to GitHub Secrets."
        )
    data = json.loads(raw)
    creds = Credentials.from_authorized_user_info(data, scopes=YOUTUBE_SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
    return creds


def upload_video_to_youtube(
    *,
    video_path: Path,
    title: str,
    description: str,
    tags: list[str],
    category_id: str = "28",
    privacy_status: str = "private",
    contains_synthetic_media: bool = True,
    thumbnail_path: Path | None = None,
    token_json_str: str | None = None,
) -> dict[str, Any]:
    """Upload MP4 video to YouTube via Data API v3 with synthetic media disclosure and optional thumbnail."""
    creds = load_youtube_credentials(token_json_str)
    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)

    clean_tags = [t.strip().lstrip("#") for t in tags if t and t.strip()][:25]
    body = {
        "snippet": {
            "title": title[:99],
            "description": description[:4900],
            "tags": clean_tags,
            "categoryId": str(category_id or "28"),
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
            # Unverified channels may require phone verification to set custom thumbnails
            logger.warning("Thumbnail upload skipped (%s)", exc)

    return {"video_id": video_id, "url": video_url}
