from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import DB_PATH, env

DEFAULT_RSS_FEEDS = [
    {"name": "Google News - Amazing Science & Tech", "url": "https://news.google.com/rss/headlines/section/topic/SCIENCE?hl=en-US&gl=US&ceid=US:en", "enabled": True},
    {"name": "Google News - World Headlines", "url": "https://news.google.com/rss/headlines/section/topic/WORLD?hl=en-US&gl=US&ceid=US:en", "enabled": True},
    {"name": "Google News - Technology", "url": "https://news.google.com/rss/headlines/section/topic/TECHNOLOGY?hl=en-US&gl=US&ceid=US:en", "enabled": True},
    {"name": "ScienceDaily - Top Science", "url": "https://www.sciencedaily.com/rss/top/science.xml", "enabled": True},
    {"name": "NASA Breaking News", "url": "https://www.nasa.gov/rss/dyn/breaking_news.rss", "enabled": True},
    {"name": "BBC World News", "url": "https://feeds.bbci.co.uk/news/world/rss.xml", "enabled": True},
    {"name": "Google News - India Top Stories", "url": "https://news.google.com/rss?hl=en-IN&gl=IN&ceid=IN:en", "enabled": False},
]

DEFAULT_SETTINGS: dict[str, Any] = {
    # Schedule & Automation
    "scheduler_enabled": False,
    "schedule_preset": "every_2_days",  # daily, every_2_days, 3x_week, weekly, custom
    "schedule_cron": "0 18 */2 * *",    # Default: 6:00 PM IST every 2 days
    "schedule_timezone": "Asia/Kolkata",
    "execution_backend": "github_actions",  # github_actions | local

    # Video Format & Content
    "video_mode": "both",               # both | long | short
    "language": "ta",                   # ta (Tamil) | en (English)
    "target_long_minutes": 9,           # 8-12 min unlocks YouTube mid-roll ads
    "target_short_seconds": 55,         # < 60s vertical Short
    "anchor_ratio_percent": 20,         # % of scenes using AI Tamil Anchor (saves HF ZeroGPU quota)
    "ai_broll_clip_count": 3,           # Number of short AI video B-roll clips via HF Space (0-8)
    "selected_anchor_id": "priya_studio",
    "topic_niche": "Amazing worldwide science, technology, space, mega-projects, and astonishing true world stories explained clearly in engaging Tamil",
    "blocked_keywords": "suicide,self-harm,explicit,gambling,crypto scam,medical advice,legal advice",
    "rss_feeds": DEFAULT_RSS_FEEDS,

    # YouTube Publishing
    "youtube_privacy": "private",       # private (safe default until OAuth audit) | unlisted | public
    "youtube_category_id": "28",        # 28 = Science & Technology, 25 = News & Politics, 27 = Education
    "contains_synthetic_media": True,   # Required YouTube AI disclosure flag
    "delete_source_after_upload": True, # Always wipe source/temp/rendered files after upload
    "channel_display_name": "QuantumFacts",
    "default_hashtags": "#QuantumFacts #TamilNews #WorldNewsTamil #AmazingFactsTamil #ScienceTamil #AIAnchor",
    "description_footer": "Subscribe to QuantumFacts (@QuantumFacts0010) for amazing worldwide science, tech & real-world stories in Tamil!\nNote: This video features an AI-generated Tamil anchor and AI-assisted visuals.",

    # Free AI Providers (All Zero-Cost Defaults)
    "llm_primary": "gemini",            # gemini | groq
    "gemini_model": "gemini-2.5-flash",
    "groq_model": "llama-3.3-70b-versatile",
    "tts_provider": "edge_tts",         # edge_tts | google_cloud_tts
    "image_provider": "cloudflare_flux", # cloudflare_flux | pollinations | stock_only
    "hf_talking_head_space": "TMElyralab/MuseTalk",
    "hf_talking_head_api_name": "",     # Auto-discover when blank
    "hf_video_space": "Lightricks/LTX-Video",
    "hf_video_api_name": "",            # Auto-discover when blank
    "hf_space_timeout_sec": 180,
    "enable_stock_broll": True,         # Pexels + Pixabay + Wikimedia Commons

    # GitHub Repo Config (overrides .env if set in UI)
    "github_owner": env.GITHUB_OWNER or "amazingworld000times-byte",
    "github_repo": env.GITHUB_REPO or "QuantumFacts",
    "github_branch": env.GITHUB_BRANCH,
    "github_workflow_file": "render_and_upload.yml",
}

DEFAULT_ANCHORS: list[dict[str, Any]] = [
    {
        "id": "priya_studio",
        "name": "Priya (Modern Studio)",
        "tagline": "Warm Tamil storyteller in purple embroidered kurti & teal studio",
        "tts_voice": "ta-IN-PallaviNeural",
        "tts_rate": "+4%",
        "tts_pitch": "+0Hz",
        "portrait_prompt": (
            "Ultra-realistic editorial broadcast portrait of a graceful young South Indian Tamil woman news presenter "
            "in her mid-20s wearing an elegant purple embroidered kurti, subtle gold chain, small stud earrings, "
            "clipped wireless lapel microphone, sitting in a warm cinematic teal-and-amber home YouTube news studio "
            "with soft bokeh lamp and potted plant behind her, natural warm smile, direct eye contact, 85mm lens, 4k"
        ),
        "portrait_url": "",
        "accent_color": "#9333ea",
        "greeting_tamil": "வணக்கம் நண்பர்களே! உலகத்தை ஆச்சரியப்படுத்தும் இன்றைய முக்கிய செய்தியை பார்க்கலாம்.",
        "is_builtin": 1,
    },
    {
        "id": "ananya_desk",
        "name": "Ananya (Breaking News Desk)",
        "tagline": "Crisp prime-time TV news anchor in royal blue silk saree",
        "tts_voice": "ta-IN-PallaviNeural",
        "tts_rate": "+6%",
        "tts_pitch": "+1Hz",
        "portrait_prompt": (
            "Ultra-realistic television studio portrait of a poised young South Indian Tamil female news anchor "
            "wearing a crisp royal blue and gold border silk saree, neat hair, subtle jewelry, seated at a sleek "
            "modern global newsroom anchor desk with softly blurred world map screens behind her, confident friendly "
            "expression, professional studio key lighting, 85mm broadcast camera look"
        ),
        "portrait_url": "",
        "accent_color": "#2563eb",
        "greeting_tamil": "வணக்கம்! உலக அளவில் இன்று அனைவரையும் திரும்பிப் பார்க்க வைத்த அதிசய செய்தி இதோ.",
        "is_builtin": 1,
    },
    {
        "id": "kavya_tech",
        "name": "Kavya (Tech & Space Explainer)",
        "tagline": "Smart modern science/tech host in emerald blazer",
        "tts_voice": "ta-IN-PallaviNeural",
        "tts_rate": "+5%",
        "tts_pitch": "+0Hz",
        "portrait_prompt": (
            "Ultra-realistic portrait of a charismatic young South Indian Tamil woman science and technology presenter "
            "wearing a smart emerald green blazer over a cream top, subtle earrings, modern minimalist futuristic "
            "studio background with soft cyan rim lighting, engaging intelligent smile, looking directly into camera, 4k"
        ),
        "portrait_url": "",
        "accent_color": "#059669",
        "greeting_tamil": "ஹலோ எவ்ரிஒன்! அறிவியல் மற்றும் டெக்னாலஜி உலகில் நடந்த அசத்தலான புதிய சாதனையைப் பார்ப்போம்.",
        "is_builtin": 1,
    },
    {
        "id": "meera_docs",
        "name": "Meera (Mystery & Documentary)",
        "tagline": "Cinematic documentary narrator in warm maroon attire",
        "tts_voice": "ta-IN-PallaviNeural",
        "tts_rate": "+0%",
        "tts_pitch": "-2Hz",
        "portrait_prompt": (
            "Ultra-realistic cinematic portrait of a young South Indian Tamil female documentary storyteller wearing "
            "a maroon handloom kurti, seated in a cozy atmospheric study with warm tungsten lamp glow and soft "
            "bookshelf bokeh behind her, expressive thoughtful eyes, natural skin texture, filmic lighting, 85mm lens"
        ),
        "portrait_url": "",
        "accent_color": "#dc2626",
        "greeting_tamil": "வணக்கம்! இன்று நாம் பார்க்கப் போகும் இந்த உண்மைச் சம்பவம் உங்களை நிச்சயம் ஆச்சரியப்படுத்தும்.",
        "is_builtin": 1,
    },
]


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_conn(db_path: Path = DB_PATH):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(db_path: Path = DB_PATH) -> None:
    with get_conn(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS anchors (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                tagline TEXT NOT NULL DEFAULT '',
                tts_voice TEXT NOT NULL DEFAULT 'ta-IN-PallaviNeural',
                tts_rate TEXT NOT NULL DEFAULT '+4%',
                tts_pitch TEXT NOT NULL DEFAULT '+0Hz',
                portrait_prompt TEXT NOT NULL DEFAULT '',
                portrait_url TEXT NOT NULL DEFAULT '',
                accent_color TEXT NOT NULL DEFAULT '#9333ea',
                greeting_tamil TEXT NOT NULL DEFAULT '',
                is_builtin INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                trigger_source TEXT NOT NULL,
                backend TEXT NOT NULL,
                video_mode TEXT NOT NULL,
                anchor_id TEXT NOT NULL,
                custom_topic TEXT NOT NULL DEFAULT '',
                dry_run INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'queued',
                story_title TEXT NOT NULL DEFAULT '',
                story_url TEXT NOT NULL DEFAULT '',
                youtube_long_url TEXT NOT NULL DEFAULT '',
                youtube_short_url TEXT NOT NULL DEFAULT '',
                github_run_url TEXT NOT NULL DEFAULT '',
                source_deleted INTEGER NOT NULL DEFAULT 0,
                freed_mb REAL NOT NULL DEFAULT 0.0,
                logs TEXT NOT NULL DEFAULT '',
                error_message TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS covered_stories (
                url_hash TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                source_url TEXT NOT NULL,
                covered_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS youtube_auth (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                channel_id TEXT NOT NULL DEFAULT '',
                channel_title TEXT NOT NULL DEFAULT '',
                token_json TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );
            """
        )

        now = utcnow_iso()
        for key, val in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                (key, json.dumps(val, ensure_ascii=False), now),
            )

        for anchor in DEFAULT_ANCHORS:
            conn.execute(
                """
                INSERT OR IGNORE INTO anchors
                (id, name, tagline, tts_voice, tts_rate, tts_pitch, portrait_prompt,
                 portrait_url, accent_color, greeting_tamil, is_builtin, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    anchor["id"],
                    anchor["name"],
                    anchor["tagline"],
                    anchor["tts_voice"],
                    anchor["tts_rate"],
                    anchor["tts_pitch"],
                    anchor["portrait_prompt"],
                    anchor["portrait_url"],
                    anchor["accent_color"],
                    anchor["greeting_tamil"],
                    anchor["is_builtin"],
                    now,
                ),
            )


def get_all_settings(db_path: Path = DB_PATH) -> dict[str, Any]:
    result = dict(DEFAULT_SETTINGS)
    with get_conn(db_path) as conn:
        for row in conn.execute("SELECT key, value_json FROM settings"):
            try:
                result[row["key"]] = json.loads(row["value_json"])
            except json.JSONDecodeError:
                result[row["key"]] = row["value_json"]
    return result


def update_settings(updates: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    now = utcnow_iso()
    with get_conn(db_path) as conn:
        for key, val in updates.items():
            if key in DEFAULT_SETTINGS:
                conn.execute(
                    """
                    INSERT INTO settings (key, value_json, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at
                    """,
                    (key, json.dumps(val, ensure_ascii=False), now),
                )
    return get_all_settings(db_path)


def list_anchors(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT * FROM anchors ORDER BY is_builtin DESC, created_at ASC").fetchall()
        return [dict(r) for r in rows]


def get_anchor(anchor_id: str, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM anchors WHERE id = ?", (anchor_id,)).fetchone()
        return dict(row) if row else None


def upsert_anchor(anchor: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    now = utcnow_iso()
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO anchors
            (id, name, tagline, tts_voice, tts_rate, tts_pitch, portrait_prompt,
             portrait_url, accent_color, greeting_tamil, is_builtin, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                tagline=excluded.tagline,
                tts_voice=excluded.tts_voice,
                tts_rate=excluded.tts_rate,
                tts_pitch=excluded.tts_pitch,
                portrait_prompt=excluded.portrait_prompt,
                portrait_url=excluded.portrait_url,
                accent_color=excluded.accent_color,
                greeting_tamil=excluded.greeting_tamil
            """,
            (
                anchor["id"],
                anchor["name"],
                anchor.get("tagline", ""),
                anchor.get("tts_voice", "ta-IN-PallaviNeural"),
                anchor.get("tts_rate", "+4%"),
                anchor.get("tts_pitch", "+0Hz"),
                anchor.get("portrait_prompt", ""),
                anchor.get("portrait_url", ""),
                anchor.get("accent_color", "#9333ea"),
                anchor.get("greeting_tamil", ""),
                int(anchor.get("is_builtin", 0)),
                now,
            ),
        )
    return get_anchor(anchor["id"], db_path) or anchor


def delete_anchor(anchor_id: str, db_path: Path = DB_PATH) -> bool:
    with get_conn(db_path) as conn:
        cur = conn.execute("DELETE FROM anchors WHERE id = ? AND is_builtin = 0", (anchor_id,))
        return cur.rowcount > 0


def create_job(job: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    now = utcnow_iso()
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO jobs (
                id, trigger_source, backend, video_mode, anchor_id, custom_topic,
                dry_run, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job["id"],
                job.get("trigger_source", "manual"),
                job.get("backend", "github_actions"),
                job.get("video_mode", "both"),
                job.get("anchor_id", "priya_studio"),
                job.get("custom_topic", ""),
                int(bool(job.get("dry_run", False))),
                job.get("status", "queued"),
                now,
                now,
            ),
        )
    return get_job(job["id"], db_path) or job


def update_job(job_id: str, fields: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any] | None:
    allowed = {
        "status", "story_title", "story_url", "youtube_long_url",
        "youtube_short_url", "github_run_url", "source_deleted",
        "freed_mb", "logs", "error_message",
    }
    clean = {k: v for k, v in fields.items() if k in allowed}
    if not clean:
        return get_job(job_id, db_path)
    clean["updated_at"] = utcnow_iso()
    sets = ", ".join(f"{k} = ?" for k in clean)
    params = list(clean.values()) + [job_id]
    with get_conn(db_path) as conn:
        conn.execute(f"UPDATE jobs SET {sets} WHERE id = ?", params)
    return get_job(job_id, db_path)


def get_job(job_id: str, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return dict(row) if row else None


def list_jobs(limit: int = 30, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]


def record_covered_story(url_hash: str, title: str, source_url: str, db_path: Path = DB_PATH) -> None:
    with get_conn(db_path) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO covered_stories (url_hash, title, source_url, covered_at) VALUES (?, ?, ?, ?)",
            (url_hash, title, source_url, utcnow_iso()),
        )


def list_covered_story_hashes(limit: int = 500, db_path: Path = DB_PATH) -> list[str]:
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT url_hash FROM covered_stories ORDER BY covered_at DESC LIMIT ?", (limit,)).fetchall()
        return [r["url_hash"] for r in rows]


def save_youtube_auth(channel_id: str, channel_title: str, token_json: str, db_path: Path = DB_PATH) -> None:
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO youtube_auth (id, channel_id, channel_title, token_json, updated_at)
            VALUES (1, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                channel_id=excluded.channel_id,
                channel_title=excluded.channel_title,
                token_json=excluded.token_json,
                updated_at=excluded.updated_at
            """,
            (channel_id, channel_title, token_json, utcnow_iso()),
        )


def get_youtube_auth(db_path: Path = DB_PATH) -> dict[str, Any] | None:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM youtube_auth WHERE id = 1").fetchone()
        return dict(row) if row else None
