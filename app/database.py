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
    "schedule_preset": "every_2_days",
    "schedule_cron": "0 18 */2 * *",
    "schedule_timezone": "Asia/Kolkata",
    "execution_backend": "github_actions",

    # Video Format & Content
    "video_mode": "both",
    "presentation_style": "cinematic_explainer",  # cinematic_explainer (Full Moving Video, Margin Machi style!) | hd_anchor_hook | hd_anchor_mixed
    "voice_modulation_style": "viral_tamil_explainer",  # viral_tamil_explainer | suspense_documentary | news_briefing
    "language": "ta",
    "target_long_minutes": 9,
    "target_short_seconds": 55,
    "anchor_ratio_percent": 20,
    "ai_broll_clip_count": 5,
    "selected_anchor_id": "priya_studio",
    "topic_niche": "Amazing worldwide science, technology, business economics, space, mega-projects, and astonishing real-world stories explained in energetic spoken Tamil (Margin Machi style)",
    "blocked_keywords": "suicide,self-harm,explicit,gambling,crypto scam,medical advice,legal advice",
    "rss_feeds": DEFAULT_RSS_FEEDS,

    # YouTube Publishing
    "youtube_privacy": "private",
    "youtube_category_id": "28",
    "contains_synthetic_media": True,
    "delete_source_after_upload": True,
    "channel_display_name": "QuantumFacts",
    "default_hashtags": "#QuantumFacts #TamilFacts #AmazingWorldTamil #ScienceTamil #TamilExplained #Shorts",
    "description_footer": "Subscribe to QuantumFacts (@QuantumFacts0010) for mind-blowing worldwide science, tech & real-world stories in spoken Tamil!\nNote: This video uses AI-assisted visuals and voice synthesis.",

    # Free AI Providers (Upgraded Fast & Reliable Zero-Cost Defaults)
    "llm_primary": "gemini",
    "gemini_model": "gemini-3.1-flash-lite",
    "groq_model": "qwen/qwen3.8-27b",
    "tts_provider": "gemini_tts",
    "image_provider": "cloudflare_lucid",
    "hf_talking_head_space": "fffiloni/LatentSync",
    "hf_talking_head_api_name": "",
    "hf_video_space": "multimodalart/wan2-1-fast",
    "hf_video_api_name": "",
    "hf_space_timeout_sec": 150,
    "enable_stock_broll": True,

    # GitHub Repo Config
    "github_owner": env.GITHUB_OWNER or "amazingworld000times-byte",
    "github_repo": env.GITHUB_REPO or "QuantumFacts",
    "github_branch": env.GITHUB_BRANCH or "main",
    "github_workflow_file": "render_and_upload.yml",
}

DEFAULT_ANCHORS: list[dict[str, Any]] = [
    {
        "id": "priya_studio",
        "name": "Priya (Global Newsroom)",
        "tagline": "Graceful Tamil TV anchor in royal purple silk saree at glass studio desk",
        "tts_voice": "ta-IN-PallaviNeural",
        "gemini_voice": "Aoede",
        "voice_style": "Warm, charismatic, expressive Tamil television news anchor",
        "tts_rate": "+4%",
        "tts_pitch": "+0Hz",
        "portrait_prompt": (
            "Ultra-photorealistic 4K television news broadcast frame of a graceful young South Indian Tamil woman "
            "news anchor in her mid-20s wearing an elegant royal purple embroidered silk saree and subtle gold jewelry, "
            "seated at a sleek glass newsroom desk in a modern teal-and-warm-amber studio with softly blurred global map "
            "monitors in background, natural confident warm smile, direct eye contact, 85mm lens"
        ),
        "portrait_url": "/static/anchors/priya_studio.jpg",
        "video_preview_url": "/static/anchors/priya_studio.mp4",
        "voice_sample_url": "/static/anchors/priya_studio_sample.mp3",
        "accent_color": "#9333ea",
        "greeting_tamil": "வணக்கம் நண்பர்களே! நான் பிரியா. குவாண்டம் ஃபேக்ட்ஸ் உலகச் செய்திகளுக்கு வரவேற்கிறோம்.",
        "is_builtin": 1,
    },
    {
        "id": "ananya_desk",
        "name": "Ananya (Breaking News Desk)",
        "tagline": "Authoritative prime-time TV news anchor in emerald & gold silk saree",
        "tts_voice": "ta-IN-PallaviNeural",
        "gemini_voice": "Kore",
        "voice_style": "Crisp, authoritative, prime-time Tamil breaking news TV anchor",
        "tts_rate": "+6%",
        "tts_pitch": "+1Hz",
        "portrait_prompt": (
            "Ultra-photorealistic 4K television breaking news broadcast frame of a poised young South Indian Tamil woman "
            "news anchor wearing an emerald green and gold silk saree, small bindi, lapel mic, seated at a sleek dark blue "
            "prime-time newsroom anchor desk with glowing red-and-blue global news monitors blurred behind her, 85mm lens"
        ),
        "portrait_url": "/static/anchors/ananya_desk.jpg",
        "video_preview_url": "/static/anchors/ananya_desk.mp4",
        "voice_sample_url": "/static/anchors/ananya_desk_sample.mp3",
        "accent_color": "#059669",
        "greeting_tamil": "வணக்கம்! நான் அனன்யா. உலகத்தை அதிர வைத்த இன்றைய முக்கிய செய்தி இதோ.",
        "is_builtin": 1,
    },
    {
        "id": "kavya_tech",
        "name": "Kavya (Tech & Space Studio)",
        "tagline": "Energetic modern science & space host in tailored royal navy blazer",
        "tts_voice": "ta-IN-PallaviNeural",
        "gemini_voice": "Leda",
        "voice_style": "Energetic, smart, enthusiastic Tamil science and technology show presenter",
        "tts_rate": "+5%",
        "tts_pitch": "+0Hz",
        "portrait_prompt": (
            "Ultra-photorealistic 4K television science and tech show broadcast frame of a charismatic young South Indian Tamil "
            "woman presenter wearing a royal navy tailored blazer over an ivory top, lapel mic, seated at a futuristic glass desk "
            "with glowing cyan holograms and space earth screen softly blurred behind her, bright smile, studio lighting"
        ),
        "portrait_url": "/static/anchors/kavya_tech.jpg",
        "video_preview_url": "/static/anchors/kavya_tech.mp4",
        "voice_sample_url": "/static/anchors/kavya_tech_sample.mp3",
        "accent_color": "#2563eb",
        "greeting_tamil": "ஹலோ நண்பர்களே! நான் காவியா. அறிவியல் மற்றும் டெக்னாலஜி உலகின் புதிய அதிசயத்தைப் பார்ப்போம்.",
        "is_builtin": 1,
    },
    {
        "id": "meera_docs",
        "name": "Meera (Documentary Studio)",
        "tagline": "Calm cinematic documentary narrator in maroon handloom kurti",
        "tts_voice": "ta-IN-PallaviNeural",
        "gemini_voice": "Sulafat",
        "voice_style": "Deep, calm, captivating Tamil documentary storyteller",
        "tts_rate": "+0%",
        "tts_pitch": "-2Hz",
        "portrait_prompt": (
            "Ultra-photorealistic 4K documentary studio broadcast frame of a young South Indian Tamil female storyteller "
            "wearing an elegant deep maroon handloom embroidered kurti, lapel mic, seated at a warm wooden desk in a cinematic "
            "cozy study studio with warm tungsten lamp bokeh and soft teal accent lighting behind her, 85mm cinema lens"
        ),
        "portrait_url": "/static/anchors/meera_docs.jpg",
        "video_preview_url": "/static/anchors/meera_docs.mp4",
        "voice_sample_url": "/static/anchors/meera_docs_sample.mp3",
        "accent_color": "#dc2626",
        "greeting_tamil": "வணக்கம்! நான் மீரா. இன்று நாம் பார்க்கப் போகும் இந்த உண்மைக் கதை உங்களை ஆச்சரியப்படுத்தும்.",
        "is_builtin": 1,
    },
]

# Legacy dead/slow Space IDs & blurry Wav2Lip to auto-upgrade on existing VM DBs
LEGACY_SETTING_MIGRATIONS = {
    "hf_talking_head_space": {
        "TMElyralab/MuseTalk": "fffiloni/LatentSync",
        "local_wav2lip_onnx": "fffiloni/LatentSync",
    },
    "hf_video_space": {
        "Lightricks/LTX-Video": "multimodalart/wan2-1-fast",
        "zerogpu-aoti/wan2-2-fp8da-aoti-faster": "multimodalart/wan2-1-fast",
    },
    "tts_provider": {"edge_tts": "gemini_tts"},
    "image_provider": {"cloudflare_flux": "cloudflare_lucid"},
    "gemini_model": {
        "gemini-2.5-flash": "gemini-3.1-flash-lite",
        "gemini-flash-latest": "gemini-3.1-flash-lite",
    },
    "groq_model": {
        "llama-3.3-70b-versatile": "qwen/qwen3.8-27b",
        "openai/gpt-oss-120b": "qwen/qwen3.8-27b",
    },
}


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


def _ensure_column(conn: sqlite3.Connection, table: str, col: str, ddl: str) -> None:
    cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if col not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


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
                gemini_voice TEXT NOT NULL DEFAULT 'Aoede',
                voice_style TEXT NOT NULL DEFAULT 'Warm, engaging Tamil TV news anchor',
                tts_rate TEXT NOT NULL DEFAULT '+4%',
                tts_pitch TEXT NOT NULL DEFAULT '+0Hz',
                portrait_prompt TEXT NOT NULL DEFAULT '',
                portrait_url TEXT NOT NULL DEFAULT '',
                video_preview_url TEXT NOT NULL DEFAULT '',
                voice_sample_url TEXT NOT NULL DEFAULT '',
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

        # Seamless schema migration for existing GCP VM SQLite databases
        _ensure_column(conn, "anchors", "gemini_voice", "TEXT NOT NULL DEFAULT 'Aoede'")
        _ensure_column(conn, "anchors", "voice_style", "TEXT NOT NULL DEFAULT 'Warm, engaging Tamil TV news anchor'")
        _ensure_column(conn, "anchors", "video_preview_url", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "anchors", "voice_sample_url", "TEXT NOT NULL DEFAULT ''")

        now = utcnow_iso()
        for key, val in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                (key, json.dumps(val, ensure_ascii=False), now),
            )

        # Auto-migrate known broken legacy settings (dead HF Spaces / deprecated models)
        for key, replacements in LEGACY_SETTING_MIGRATIONS.items():
            row = conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
            if row:
                try:
                    cur_val = json.loads(row["value_json"])
                except Exception:
                    cur_val = row["value_json"]
                if cur_val in replacements:
                    conn.execute(
                        "UPDATE settings SET value_json = ?, updated_at = ? WHERE key = ?",
                        (json.dumps(replacements[cur_val], ensure_ascii=False), now, key),
                    )

        for anchor in DEFAULT_ANCHORS:
            existing = conn.execute("SELECT portrait_url, video_preview_url, voice_sample_url FROM anchors WHERE id = ?", (anchor["id"],)).fetchone()
            if not existing:
                conn.execute(
                    """
                    INSERT INTO anchors
                    (id, name, tagline, tts_voice, gemini_voice, voice_style, tts_rate, tts_pitch,
                     portrait_prompt, portrait_url, video_preview_url, voice_sample_url,
                     accent_color, greeting_tamil, is_builtin, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        anchor["id"], anchor["name"], anchor["tagline"], anchor["tts_voice"],
                        anchor["gemini_voice"], anchor["voice_style"], anchor["tts_rate"], anchor["tts_pitch"],
                        anchor["portrait_prompt"], anchor["portrait_url"], anchor["video_preview_url"],
                        anchor["voice_sample_url"], anchor["accent_color"], anchor["greeting_tamil"],
                        anchor["is_builtin"], now,
                    ),
                )
            else:
                # Populate upgraded built-in animated video previews & voices if empty on existing VM DB
                conn.execute(
                    """
                    UPDATE anchors SET
                        portrait_url = CASE WHEN portrait_url = '' THEN ? ELSE portrait_url END,
                        video_preview_url = CASE WHEN video_preview_url = '' THEN ? ELSE video_preview_url END,
                        voice_sample_url = CASE WHEN voice_sample_url = '' THEN ? ELSE voice_sample_url END,
                        gemini_voice = CASE WHEN gemini_voice = '' OR gemini_voice = 'Aoede' THEN ? ELSE gemini_voice END,
                        voice_style = CASE WHEN voice_style = '' THEN ? ELSE voice_style END
                    WHERE id = ?
                    """,
                    (
                        anchor["portrait_url"], anchor["video_preview_url"], anchor["voice_sample_url"],
                        anchor["gemini_voice"], anchor["voice_style"], anchor["id"],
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
            (id, name, tagline, tts_voice, gemini_voice, voice_style, tts_rate, tts_pitch,
             portrait_prompt, portrait_url, video_preview_url, voice_sample_url,
             accent_color, greeting_tamil, is_builtin, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                tagline=excluded.tagline,
                tts_voice=excluded.tts_voice,
                gemini_voice=excluded.gemini_voice,
                voice_style=excluded.voice_style,
                tts_rate=excluded.tts_rate,
                tts_pitch=excluded.tts_pitch,
                portrait_prompt=excluded.portrait_prompt,
                portrait_url=excluded.portrait_url,
                video_preview_url=excluded.video_preview_url,
                voice_sample_url=excluded.voice_sample_url,
                accent_color=excluded.accent_color,
                greeting_tamil=excluded.greeting_tamil
            """,
            (
                anchor["id"],
                anchor["name"],
                anchor.get("tagline", ""),
                anchor.get("tts_voice", "ta-IN-PallaviNeural"),
                anchor.get("gemini_voice", "Aoede"),
                anchor.get("voice_style", "Warm, engaging Tamil TV news anchor"),
                anchor.get("tts_rate", "+4%"),
                anchor.get("tts_pitch", "+0Hz"),
                anchor.get("portrait_prompt", ""),
                anchor.get("portrait_url", ""),
                anchor.get("video_preview_url", ""),
                anchor.get("voice_sample_url", ""),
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
