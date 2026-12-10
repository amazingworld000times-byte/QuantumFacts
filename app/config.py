from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

ANCHOR_UPLOADS_DIR = DATA_DIR / "anchors"
ANCHOR_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

TMP_JOBS_DIR = BASE_DIR / "tmp_jobs"
TMP_JOBS_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "studio.db"


class EnvConfig:
    ADMIN_USERNAME: str = os.getenv("ADMIN_USERNAME", "admin")
    ADMIN_PASSWORD: str = os.getenv("ADMIN_PASSWORD", "admin123")
    SESSION_SECRET: str = os.getenv("SESSION_SECRET", "dev-insecure-change-me-immediately")
    PUBLIC_BASE_URL: str = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")

    DASHBOARD_WEBHOOK_SECRET: str = os.getenv("DASHBOARD_WEBHOOK_SECRET", "dev-webhook-secret")
    GITHUB_WEBHOOK_SECRET: str = os.getenv("GITHUB_WEBHOOK_SECRET", "")

    GITHUB_OWNER: str = os.getenv("GITHUB_OWNER", "")
    GITHUB_REPO: str = os.getenv("GITHUB_REPO", "")
    GITHUB_BRANCH: str = os.getenv("GITHUB_BRANCH", "main")
    GITHUB_TOKEN: str = os.getenv("GITHUB_TOKEN", "")

    YOUTUBE_CLIENT_ID: str = os.getenv("YOUTUBE_CLIENT_ID", "")
    YOUTUBE_CLIENT_SECRET: str = os.getenv("YOUTUBE_CLIENT_SECRET", "")

    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
    HF_TOKEN: str = os.getenv("HF_TOKEN", "")
    LIGHTNING_API_KEY: str = os.getenv("LIGHTNING_API_KEY", "")
    LIGHTNING_LOGIN_JSON: str = os.getenv("LIGHTNING_LOGIN_JSON", "")
    LIGHTNING_ORG: str = os.getenv("LIGHTNING_ORG", "amazingworld000times-byte-org")
    LIGHTNING_TEAMSPACE: str = os.getenv("LIGHTNING_TEAMSPACE", "general")
    LIGHTNING_STUDIO: str = os.getenv("LIGHTNING_STUDIO", "quantumfacts-wan22")
    MODAL_VIDEO_URL: str = os.getenv("MODAL_VIDEO_URL", "")
    MODAL_VIDEO_SECRET: str = os.getenv("MODAL_VIDEO_SECRET", "")
    CF_ACCOUNT_ID: str = os.getenv("CF_ACCOUNT_ID", "")
    CF_API_TOKEN: str = os.getenv("CF_API_TOKEN", "")
    PEXELS_API_KEY: str = os.getenv("PEXELS_API_KEY", "")
    PIXABAY_API_KEY: str = os.getenv("PIXABAY_API_KEY", "")

    SYSTEMD_SERVICE: str = os.getenv("SYSTEMD_SERVICE", "tamil-news-dashboard")


env = EnvConfig()
