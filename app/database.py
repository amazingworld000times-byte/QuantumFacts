from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import DB_PATH, env
from app.genres import GENRE_BY_ID, GENRE_CATALOG

DEFAULT_RSS_FEEDS = [
    {"name": "Google News - India Personal Finance & Money", "url": "https://news.google.com/rss/search?q=India+salary+savings+middle+class+finance+OR+EMI+OR+SIP&hl=en-IN&gl=IN&ceid=IN:en", "enabled": True},
    {"name": "Google News - India Business & Economy", "url": "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=en-IN&gl=IN&ceid=IN:en", "enabled": True},
    {"name": "Google News - Amazing Science & Tech", "url": "https://news.google.com/rss/headlines/section/topic/SCIENCE?hl=en-US&gl=US&ceid=US:en", "enabled": True},
    {"name": "Google News - World Headlines", "url": "https://news.google.com/rss/headlines/section/topic/WORLD?hl=en-US&gl=US&ceid=US:en", "enabled": True},
    {"name": "ScienceDaily - Top Science", "url": "https://www.sciencedaily.com/rss/top/science.xml", "enabled": False},
    {"name": "BBC World Business", "url": "https://feeds.bbci.co.uk/news/business/rss.xml", "enabled": True},
]

DEFAULT_SETTINGS: dict[str, Any] = {
    # Schedule & Automation
    "scheduler_enabled": False,
    "schedule_preset": "every_2_days",
    "schedule_cron": "0 18 */2 * *",
    "schedule_timezone": "Asia/Kolkata",
    "execution_backend": "github_actions",

    # Video Format & Content (100% Faceless High-Res Realistic Multi-Genre Studio V8!)
    "video_mode": "both",
    "content_mode": "pov_life_finance",             # Any genre ID from app.genres.GENRE_CATALOG
    "visual_style": "realistic_cinema",             # realistic_cinema | realistic_lipsync | stylized_3d_cinema
    "episode_format": "auto_by_genre",              # auto_by_genre | focused_3_4m | deep_8_10m | shorts_focused
    "mixer_mode": "round_robin",                    # round_robin | weighted_mix | random_mix | single
    "mixer_cursor": 0,
    "mixer_last_genre": "",
    "auto_add_to_playlist": True,                   # Auto-create & add each video to its genre's YouTube playlist!
    "presentation_style": "realistic_animated_pov", # realistic_animated_pov (Multi-clip Realistic HD Video + Animated Motion + Charts + Karaoke Captions)
    "caption_style": "tanglish_karaoke",            # tanglish_karaoke | tamil_karaoke | off
    "voice_modulation_style": "natural_storyteller",# natural_storyteller | viral_tamil_explainer | suspense_documentary
    "language": "ta",
    "target_long_minutes": 10,
    "target_short_seconds": 55,
    "anchor_ratio_percent": 0,                      # ZERO anchor video/photo shown on screen! Voice only.
    "ai_broll_clip_count": 5,                       # Real live-action AI animated clips via free HF Wan 2.2 / EchoMimic (5 = Free 5m/day max; up to 24 with HF PRO!)
    "hf_lipsync_space": "fffiloni/EchoMimic",       # Live HF ZeroGPU audio-driven lip-sync (used when visual_style == realistic_lipsync)
    "selected_anchor_id": "arjun_normal_male",      # Default: Natural Normal Male Tamil Storyteller!
    "topic_niche": "Relatable Tamil middle-class money, salary vs abroad/city comparison, real-life economics, career choices, and smart financial lessons told as emotional first-person POV stories",
    "blocked_keywords": "suicide,self-harm,explicit,gambling,crypto scam,medical advice,legal advice",
    "rss_feeds": DEFAULT_RSS_FEEDS,

    # YouTube Publishing
    "youtube_privacy": "private",
    "youtube_category_id": "27",                    # 27 = Education (Top RPM for Tamil Finance/POV!)
    "contains_synthetic_media": True,
    "strict_pre_upload_qa": True,                   # Studio V10.1: Strict Story+Conclusion+Graphics QA Gate -> Redo flaws -> Upload ONLY on 100% PASS!
    "delete_source_after_upload": True,
    "channel_display_name": "QuantumFacts",
    "default_hashtags": "#QuantumFacts #TamilFinance #POV #TamilStory #MoneyLessonsTamil #SIP",
    "description_footer": "Subscribe to QuantumFacts (@QuantumFacts0010) for eye-opening Tamil POV life, money & real-world stories!\nDisclaimer: Stories & figures are for educational/entertainment illustration only.\nNote: This video uses AI-assisted realistic visuals, motion graphics and AI voice narration.",

    # Free AI Providers (High-Res Realistic Video + Image Stack)
    "llm_primary": "gemini",
    "gemini_model": "gemini-3.1-flash-lite",
    "groq_model": "qwen/qwen3.8-27b",
    "tts_provider": "gemini_tts",                   # gemini_tts | edge_tts (Valluvar / Pallavi normal voice)
    "image_provider": "cloudflare_flux_realistic",  # cloudflare_flux_realistic (Native 16:9 & 9:16 4K look) | ai_horde | hf_flux
    "hf_talking_head_space": "",                    # Unused (100% faceless, voice only!)
    "hf_talking_head_api_name": "",
    "hf_video_space": "zerogpu-aoti/wan2-2-fp8da-aoti-faster",
    "hf_video_api_name": "",
    "modal_video_url": env.MODAL_VIDEO_URL or "",
    "hf_space_timeout_sec": 145,
    "enable_stock_broll": True,                     # Enable real HD Wikimedia/NASA/Pexels/Pixabay video clips per sentence!

    # GitHub Repo Config
    "github_owner": env.GITHUB_OWNER or "amazingworld000times-byte",
    "github_repo": env.GITHUB_REPO or "QuantumFacts",
    "github_branch": env.GITHUB_BRANCH or "main",
    "github_workflow_file": "render_and_upload.yml",
}

# VOICE-ONLY NARRATOR MODELS (Zero anchor images/photos anywhere! Normal Natural Male & Female voices!)
DEFAULT_ANCHORS: list[dict[str, Any]] = [
    {
        "id": "arjun_normal_male",
        "name": "Arjun — Natural Storyteller (Male)",
        "tagline": "Clear, relatable normal male Tamil voice — ideal for everyday POV life & finance stories",
        "gender": "male",
        "tts_voice": "ta-IN-ValluvarNeural",
        "gemini_voice": "Orus",
        "voice_style": "Natural everyday South Indian male Tamil storyteller, clear warm friendly delivery at normal speaking pitch with heartfelt human pauses",
        "tts_rate": "+5%",
        "tts_pitch": "+0Hz",
        "bass_boost_db": 0,
        "portrait_prompt": "",
        "portrait_url": "",
        "video_preview_url": "",
        "voice_sample_url": "/static/voices/arjun_normal_male_sample.mp3",
        "accent_color": "#f5d033",
        "greeting_tamil": "",
        "is_builtin": 1,
    },
    {
        "id": "karthik_friendly_male",
        "name": "Karthik — Conversational Brother (Male)",
        "tagline": "Bright, friendly everyday male voice — sounds like a supportive friend talking over coffee",
        "gender": "male",
        "tts_voice": "ta-IN-ValluvarNeural",
        "gemini_voice": "Iapetus",
        "voice_style": "Warm friendly South Indian Tamil young man narrating a real-life POV story naturally at everyday pitch",
        "tts_rate": "+6%",
        "tts_pitch": "+1Hz",
        "bass_boost_db": 0,
        "portrait_prompt": "",
        "portrait_url": "",
        "video_preview_url": "",
        "voice_sample_url": "/static/voices/karthik_friendly_male_sample.mp3",
        "accent_color": "#38bdf8",
        "greeting_tamil": "",
        "is_builtin": 1,
    },
    {
        "id": "siddharth_explainer_male",
        "name": "Siddharth — Crisp Explainer (Male)",
        "tagline": "Sharp, energetic normal male voice — clear rupee math, salaries & science breakdowns",
        "gender": "male",
        "tts_voice": "ta-IN-ValluvarNeural",
        "gemini_voice": "Puck",
        "voice_style": "Crisp energetic South Indian male explainer breaking down real-world numbers and life lessons with natural clarity",
        "tts_rate": "+6%",
        "tts_pitch": "+2Hz",
        "bass_boost_db": 0,
        "portrait_prompt": "",
        "portrait_url": "",
        "video_preview_url": "",
        "voice_sample_url": "/static/voices/siddharth_explainer_male_sample.mp3",
        "accent_color": "#10b981",
        "greeting_tamil": "",
        "is_builtin": 1,
    },
    {
        "id": "priya_natural_female",
        "name": "Priya — Natural Storyteller (Female)",
        "tagline": "Warm, expressive normal female Tamil voice — emotional POV stories & everyday finance",
        "gender": "female",
        "tts_voice": "ta-IN-PallaviNeural",
        "gemini_voice": "Aoede",
        "voice_style": "Warm, natural South Indian female Tamil storyteller narrating emotional real-life POV stories with genuine human warmth",
        "tts_rate": "+5%",
        "tts_pitch": "+0Hz",
        "bass_boost_db": 0,
        "portrait_prompt": "",
        "portrait_url": "",
        "video_preview_url": "",
        "voice_sample_url": "/static/voices/priya_natural_female_sample.mp3",
        "accent_color": "#a855f7",
        "greeting_tamil": "",
        "is_builtin": 1,
    },
    {
        "id": "ananya_energetic_female",
        "name": "Ananya — Bright Explainer (Female)",
        "tagline": "Crisp, modern upbeat female voice — engaging hooks, questions & money clarity",
        "gender": "female",
        "tts_voice": "ta-IN-PallaviNeural",
        "gemini_voice": "Zephyr",
        "voice_style": "Bright confident modern South Indian female presenter explaining practical Tamil finance and science clearly",
        "tts_rate": "+6%",
        "tts_pitch": "+2Hz",
        "bass_boost_db": 0,
        "portrait_prompt": "",
        "portrait_url": "",
        "video_preview_url": "",
        "voice_sample_url": "/static/voices/ananya_energetic_female_sample.mp3",
        "accent_color": "#ec4899",
        "greeting_tamil": "",
        "is_builtin": 1,
    },
    {
        "id": "divya_warm_female",
        "name": "Divya — Calm Documentary (Female)",
        "tagline": "Steady, thoughtful female host — deep-dive explanations & memorable golden rules",
        "gender": "female",
        "tts_voice": "ta-IN-PallaviNeural",
        "gemini_voice": "Kore",
        "voice_style": "Calm composed South Indian female documentary narrator speaking spoken Tamil naturally with clear emphasis",
        "tts_rate": "+3%",
        "tts_pitch": "+0Hz",
        "bass_boost_db": 0,
        "portrait_prompt": "",
        "portrait_url": "",
        "video_preview_url": "",
        "voice_sample_url": "/static/voices/divya_warm_female_sample.mp3",
        "accent_color": "#f59e0b",
        "greeting_tamil": "",
        "is_builtin": 1,
    },
]

LEGACY_OLD_VISUAL_ANCHOR_IDS = (
    "priya_studio", "ananya_desk", "kavya_tech", "meera_docs",
    "arjun_deep_bass", "vikram_baritone", "karthik_pov", "siddharth_authority", "raghav_suspense", "priya_voice",
)

LEGACY_SETTING_MIGRATIONS = {
    "selected_anchor_id": {
        "priya_studio": "priya_natural_female",
        "ananya_desk": "ananya_energetic_female",
        "kavya_tech": "divya_warm_female",
        "meera_docs": "priya_natural_female",
        "arjun_deep_bass": "arjun_normal_male",
        "vikram_baritone": "karthik_friendly_male",
        "karthik_pov": "karthik_friendly_male",
        "siddharth_authority": "siddharth_explainer_male",
        "raghav_suspense": "arjun_normal_male",
        "priya_voice": "priya_natural_female",
    },
    "presentation_style": {
        "cinematic_explainer": "realistic_animated_pov",
        "hd_anchor_hook": "realistic_animated_pov",
        "hd_anchor_mixed": "realistic_animated_pov",
        "pov_2d_comic": "realistic_animated_pov",
    },
    "content_mode": {
        "world_amazing_comic": "world_amazing_realistic",
        "christmas_stories": "how_machines_build_3d",
        "christmas_info": "world_amazing_realistic",
        "tamil_court_comedy": "how_machines_build_3d",
        "tamil_everyday_comedy": "whats_inside_home_3d",
        "tamil_family_comedy": "how_things_made_3d",
    },
    "voice_modulation_style": {
        "pov_deep_storyteller": "natural_storyteller",
    },
    "image_provider": {
        "cloudflare_flux": "cloudflare_flux_realistic",
        "cloudflare_lucid": "cloudflare_flux_realistic",
        "cloudflare_flux_comic": "cloudflare_flux_realistic",
    },
    "hf_talking_head_space": {
        "TMElyralab/MuseTalk": "",
        "local_wav2lip_onnx": "",
        "fffiloni/LatentSync": "",
    },
    "hf_video_space": {
        "multimodalart/wan2-1-fast": "zerogpu-aoti/wan2-2-fp8da-aoti-faster",
    },
    "hf_lipsync_space": {
        "vinthony/SadTalker": "fffiloni/EchoMimic",
    },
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
                gender TEXT NOT NULL DEFAULT 'male',
                tts_voice TEXT NOT NULL DEFAULT 'ta-IN-ValluvarNeural',
                gemini_voice TEXT NOT NULL DEFAULT 'Orus',
                voice_style TEXT NOT NULL DEFAULT 'Natural everyday South Indian male Tamil storyteller',
                tts_rate TEXT NOT NULL DEFAULT '+5%',
                tts_pitch TEXT NOT NULL DEFAULT '+0Hz',
                bass_boost_db INTEGER NOT NULL DEFAULT 0,
                portrait_prompt TEXT NOT NULL DEFAULT '',
                portrait_url TEXT NOT NULL DEFAULT '',
                video_preview_url TEXT NOT NULL DEFAULT '',
                voice_sample_url TEXT NOT NULL DEFAULT '',
                accent_color TEXT NOT NULL DEFAULT '#f5d033',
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

            CREATE TABLE IF NOT EXISTS series_configs (
                genre_id TEXT PRIMARY KEY,
                enabled_in_mixer INTEGER NOT NULL DEFAULT 0,
                mixer_weight INTEGER NOT NULL DEFAULT 1,
                next_episode_number INTEGER NOT NULL DEFAULT 1,
                playlist_title TEXT NOT NULL DEFAULT '',
                playlist_id TEXT NOT NULL DEFAULT '',
                auto_playlist INTEGER NOT NULL DEFAULT 1,
                youtube_category_id TEXT NOT NULL DEFAULT '27',
                character_bible TEXT NOT NULL DEFAULT '',
                past_episodes_json TEXT NOT NULL DEFAULT '[]',
                updated_at TEXT NOT NULL
            );
            """
        )

        # Safe schema migration for existing GCP VM SQLite databases
        _ensure_column(conn, "anchors", "gender", "TEXT NOT NULL DEFAULT 'male'")
        _ensure_column(conn, "anchors", "gemini_voice", "TEXT NOT NULL DEFAULT 'Orus'")
        _ensure_column(conn, "anchors", "voice_style", "TEXT NOT NULL DEFAULT 'Natural Tamil storyteller'")
        _ensure_column(conn, "anchors", "bass_boost_db", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "anchors", "video_preview_url", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "anchors", "voice_sample_url", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "jobs", "content_mode", "TEXT NOT NULL DEFAULT 'pov_life_finance'")
        _ensure_column(conn, "jobs", "episode_number", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "jobs", "visual_style", "TEXT NOT NULL DEFAULT 'realistic_cinema'")
        _ensure_column(conn, "jobs", "playlist_id", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "jobs", "playlist_url", "TEXT NOT NULL DEFAULT ''")

        # Remove legacy visual-anchor and old deep-bass built-in rows and strip any anchor images everywhere!
        for old_id in LEGACY_OLD_VISUAL_ANCHOR_IDS:
            conn.execute("DELETE FROM anchors WHERE id = ?", (old_id,))
        conn.execute("UPDATE anchors SET portrait_url = '', video_preview_url = ''")

        now = utcnow_iso()
        for key, val in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                (key, json.dumps(val, ensure_ascii=False), now),
            )

        upgraded_from_comic = False
        for key, replacements in LEGACY_SETTING_MIGRATIONS.items():
            row = conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
            if row:
                try:
                    cur_val = json.loads(row["value_json"])
                except Exception:
                    cur_val = row["value_json"]
                if cur_val in replacements:
                    if key == "presentation_style":
                        upgraded_from_comic = True
                    conn.execute(
                        "UPDATE settings SET value_json = ?, updated_at = ? WHERE key = ?",
                        (json.dumps(replacements[cur_val], ensure_ascii=False), now, key),
                    )
        if upgraded_from_comic:
            for k_up, v_up in (("enable_stock_broll", True), ("ai_broll_clip_count", 4)):
                conn.execute(
                    "UPDATE settings SET value_json = ?, updated_at = ? WHERE key = ?",
                    (json.dumps(v_up), now, k_up),
                )

        for anchor in DEFAULT_ANCHORS:
            conn.execute(
                """
                INSERT INTO anchors
                (id, name, tagline, gender, tts_voice, gemini_voice, voice_style, tts_rate, tts_pitch,
                 bass_boost_db, portrait_prompt, portrait_url, video_preview_url, voice_sample_url,
                 accent_color, greeting_tamil, is_builtin, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', '', ?, ?, '', ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    tagline=excluded.tagline,
                    gender=excluded.gender,
                    tts_voice=excluded.tts_voice,
                    gemini_voice=excluded.gemini_voice,
                    voice_style=excluded.voice_style,
                    tts_rate=excluded.tts_rate,
                    tts_pitch=excluded.tts_pitch,
                    bass_boost_db=excluded.bass_boost_db,
                    portrait_url='',
                    video_preview_url='',
                    voice_sample_url=excluded.voice_sample_url,
                    accent_color=excluded.accent_color
                """,
                (
                    anchor["id"], anchor["name"], anchor["tagline"], anchor["gender"],
                    anchor["tts_voice"], anchor["gemini_voice"], anchor["voice_style"],
                    anchor["tts_rate"], anchor["tts_pitch"], anchor["bass_boost_db"],
                    anchor["voice_sample_url"], anchor["accent_color"],
                    anchor["is_builtin"], now,
                ),
            )

        # Remove retired Christmas & Comedy genres from series_configs so they disappear from UI & auto-mixer!
        for retired_gid in (
            "christmas_stories",
            "christmas_info",
            "tamil_court_comedy",
            "tamil_everyday_comedy",
            "tamil_family_comedy",
        ):
            conn.execute("DELETE FROM series_configs WHERE genre_id = ?", (retired_gid,))

        # Seed all 9 active Genres / Series configs without overwriting existing user customizations!
        for g in GENRE_CATALOG:
            conn.execute(
                """
                INSERT OR IGNORE INTO series_configs
                (genre_id, enabled_in_mixer, mixer_weight, next_episode_number, playlist_title,
                 playlist_id, auto_playlist, youtube_category_id, character_bible, past_episodes_json, updated_at)
                VALUES (?, ?, ?, 1, ?, '', 1, ?, ?, '[]', ?)
                """,
                (
                    g["id"],
                    1 if g.get("default_enabled_in_mixer") else 0,
                    int(g.get("default_weight", 1)),
                    g["default_playlist_title"],
                    str(g.get("default_category_id", "27")),
                    g.get("default_character_bible", ""),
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
            (id, name, tagline, gender, tts_voice, gemini_voice, voice_style, tts_rate, tts_pitch,
             bass_boost_db, portrait_prompt, portrait_url, video_preview_url, voice_sample_url,
             accent_color, greeting_tamil, is_builtin, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', '', ?, ?, '', ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                tagline=excluded.tagline,
                gender=excluded.gender,
                tts_voice=excluded.tts_voice,
                gemini_voice=excluded.gemini_voice,
                voice_style=excluded.voice_style,
                tts_rate=excluded.tts_rate,
                tts_pitch=excluded.tts_pitch,
                bass_boost_db=excluded.bass_boost_db,
                portrait_url='',
                video_preview_url='',
                voice_sample_url=excluded.voice_sample_url,
                accent_color=excluded.accent_color
            """,
            (
                anchor["id"],
                anchor["name"],
                anchor.get("tagline", ""),
                anchor.get("gender", "male"),
                anchor.get("tts_voice", "ta-IN-ValluvarNeural"),
                anchor.get("gemini_voice", "Orus"),
                anchor.get("voice_style", "Natural South Indian Tamil storyteller"),
                anchor.get("tts_rate", "+5%"),
                anchor.get("tts_pitch", "+0Hz"),
                int(anchor.get("bass_boost_db", 0)),
                anchor.get("voice_sample_url", ""),
                anchor.get("accent_color", "#f5d033"),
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
                dry_run, status, content_mode, episode_number, visual_style,
                playlist_id, playlist_url, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job["id"],
                job.get("trigger_source", "manual"),
                job.get("backend", "github_actions"),
                job.get("video_mode", "both"),
                job.get("anchor_id", "arjun_normal_male"),
                job.get("custom_topic", ""),
                int(bool(job.get("dry_run", False))),
                job.get("status", "queued"),
                str(job.get("content_mode", "pov_life_finance")),
                int(job.get("episode_number", 0) or 0),
                str(job.get("visual_style", "realistic_cinema")),
                str(job.get("playlist_id", "")),
                str(job.get("playlist_url", "")),
                now,
                now,
            ),
        )
    return get_job(job["id"], db_path) or job


def update_job(job_id: str, fields: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any] | None:
    allowed = {
        "status", "story_title", "story_url", "youtube_long_url",
        "youtube_short_url", "github_run_url", "source_deleted",
        "freed_mb", "logs", "error_message", "content_mode",
        "episode_number", "visual_style", "playlist_id", "playlist_url",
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


# ---------------------------------------------------------------------------
# V8 Multi-Genre Series, Mixer & Playlist Config Helpers
# ---------------------------------------------------------------------------

def _hydrate_series_row(genre_meta: dict[str, Any], row: dict[str, Any] | None) -> dict[str, Any]:
    r = row or {}
    raw_past = r.get("past_episodes_json") or "[]"
    try:
        past_eps = json.loads(raw_past) if isinstance(raw_past, str) else list(raw_past)
    except Exception:
        past_eps = []
    return {
        "genre_id": genre_meta["id"],
        "name": genre_meta["name"],
        "short_name": genre_meta["short_name"],
        "icon": genre_meta["icon"],
        "description": genre_meta["description"],
        "pipeline_kind": genre_meta["pipeline_kind"],
        "multi_speaker": bool(genre_meta.get("multi_speaker", False)),
        "is_series": bool(genre_meta.get("is_series", False)),
        "bgm_mood": genre_meta.get("bgm_mood", "warm_pov"),
        "hashtags": genre_meta.get("hashtags", ""),
        "default_episode_mode": genre_meta.get("default_episode_mode", "deep_8_10m"),
        "enabled_in_mixer": bool(r.get("enabled_in_mixer", 1 if genre_meta.get("default_enabled_in_mixer") else 0)),
        "mixer_weight": max(1, min(5, int(r.get("mixer_weight", genre_meta.get("default_weight", 1)) or 1))),
        "next_episode_number": max(1, int(r.get("next_episode_number", 1) or 1)),
        "playlist_title": str(r.get("playlist_title") or genre_meta["default_playlist_title"]),
        "playlist_id": str(r.get("playlist_id") or "").strip(),
        "playlist_url": f"https://www.youtube.com/playlist?list={str(r.get('playlist_id')).strip()}" if str(r.get("playlist_id") or "").strip() else "",
        "auto_playlist": bool(r.get("auto_playlist", 1)),
        "youtube_category_id": str(r.get("youtube_category_id") or genre_meta.get("default_category_id", "27")),
        "character_bible": str(r.get("character_bible") or genre_meta.get("default_character_bible", "")),
        "past_episodes": past_eps,
        "updated_at": str(r.get("updated_at") or ""),
    }


def list_series_configs(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_conn(db_path) as conn:
        rows = {r["genre_id"]: dict(r) for r in conn.execute("SELECT * FROM series_configs").fetchall()}
    return [_hydrate_series_row(g, rows.get(g["id"])) for g in GENRE_CATALOG]


def get_series_config(genre_id: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    g = GENRE_BY_ID.get(genre_id, GENRE_BY_ID["pov_life_finance"])
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM series_configs WHERE genre_id = ?", (g["id"],)).fetchone()
    return _hydrate_series_row(g, dict(row) if row else None)


def upsert_series_config(genre_id: str, updates: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    if genre_id not in GENRE_BY_ID:
        raise ValueError(f"Unknown genre_id: {genre_id}")
    cur = get_series_config(genre_id, db_path)
    enabled = int(bool(updates["enabled_in_mixer"])) if "enabled_in_mixer" in updates else int(cur["enabled_in_mixer"])
    weight = max(1, min(5, int(updates.get("mixer_weight", cur["mixer_weight"]) or 1)))
    next_ep = max(1, int(updates.get("next_episode_number", cur["next_episode_number"]) or 1))
    pl_title = str(updates.get("playlist_title", cur["playlist_title"])).strip() or GENRE_BY_ID[genre_id]["default_playlist_title"]
    pl_id = str(updates.get("playlist_id", cur["playlist_id"])).strip()
    auto_pl = int(bool(updates["auto_playlist"])) if "auto_playlist" in updates else int(cur["auto_playlist"])
    cat_id = str(updates.get("youtube_category_id", cur["youtube_category_id"])).strip() or GENRE_BY_ID[genre_id]["default_category_id"]
    char_bible = str(updates.get("character_bible", cur["character_bible"])).strip()
    past_eps = updates.get("past_episodes", cur["past_episodes"])
    if not isinstance(past_eps, list):
        past_eps = cur["past_episodes"]
    now = utcnow_iso()
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO series_configs
            (genre_id, enabled_in_mixer, mixer_weight, next_episode_number, playlist_title,
             playlist_id, auto_playlist, youtube_category_id, character_bible, past_episodes_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(genre_id) DO UPDATE SET
                enabled_in_mixer=excluded.enabled_in_mixer,
                mixer_weight=excluded.mixer_weight,
                next_episode_number=excluded.next_episode_number,
                playlist_title=excluded.playlist_title,
                playlist_id=excluded.playlist_id,
                auto_playlist=excluded.auto_playlist,
                youtube_category_id=excluded.youtube_category_id,
                character_bible=excluded.character_bible,
                past_episodes_json=excluded.past_episodes_json,
                updated_at=excluded.updated_at
            """,
            (
                genre_id, enabled, weight, next_ep, pl_title, pl_id,
                auto_pl, cat_id, char_bible, json.dumps(past_eps[-12:], ensure_ascii=False), now,
            ),
        )
    return get_series_config(genre_id, db_path)


def bulk_update_series_configs(items: list[dict[str, Any]], db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    for item in items:
        gid = str(item.get("genre_id") or "").strip()
        if gid in GENRE_BY_ID:
            upsert_series_config(gid, item, db_path)
    return list_series_configs(db_path)


def cache_series_playlist_id(genre_id: str, playlist_id: str, db_path: Path = DB_PATH) -> None:
    if not genre_id or not playlist_id or genre_id not in GENRE_BY_ID:
        return
    with get_conn(db_path) as conn:
        conn.execute(
            "UPDATE series_configs SET playlist_id = ?, updated_at = ? WHERE genre_id = ?",
            (playlist_id.strip(), utcnow_iso(), genre_id),
        )


def advance_series_episode(
    genre_id: str,
    *,
    episode_number: int,
    episode_title: str,
    episode_summary: str = "",
    playlist_id: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any] | None:
    if genre_id not in GENRE_BY_ID:
        return None
    cur = get_series_config(genre_id, db_path)
    past = list(cur.get("past_episodes") or [])
    ep_num = max(1, int(episode_number or cur["next_episode_number"]))
    # Avoid double-advancing if webhook fires twice for the same episode title
    if not any(int(p.get("episode", 0)) == ep_num and p.get("title") == episode_title for p in past):
        past.append(
            {
                "episode": ep_num,
                "title": str(episode_title or "")[:120],
                "summary": str(episode_summary or "")[:240],
                "completed_at": utcnow_iso(),
            }
        )
    next_ep = max(cur["next_episode_number"], ep_num + 1)
    updates: dict[str, Any] = {
        "next_episode_number": next_ep,
        "past_episodes": past[-12:],
    }
    if playlist_id:
        updates["playlist_id"] = playlist_id
    return upsert_series_config(genre_id, updates, db_path)


def _build_mixer_ring(series_list: list[dict[str, Any]], mixer_mode: str) -> list[dict[str, Any]]:
    enabled = [s for s in series_list if s.get("enabled_in_mixer")]
    if not enabled:
        return []
    if mixer_mode == "weighted_mix":
        # Smooth interleaved weighted schedule so same genre doesn't bunch up back-to-back!
        max_w = max(int(s.get("mixer_weight", 1)) for s in enabled)
        ring: list[dict[str, Any]] = []
        for layer in range(max_w):
            for s in enabled:
                if int(s.get("mixer_weight", 1)) > layer:
                    ring.append(s)
        return ring
    return enabled


def peek_mixer_queue(settings: dict[str, Any] | None = None, count: int = 6, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    st = settings or get_all_settings(db_path)
    mixer_mode = str(st.get("mixer_mode") or "round_robin")
    series_list = list_series_configs(db_path)
    if mixer_mode == "single":
        sel = get_series_config(st.get("content_mode", "pov_life_finance"), db_path)
        return [
            {
                "slot": i + 1,
                "genre_id": sel["genre_id"],
                "name": sel["name"],
                "short_name": sel["short_name"],
                "icon": sel["icon"],
                "episode_number": sel["next_episode_number"] + i if sel["is_series"] else 0,
                "playlist_title": sel["playlist_title"],
            }
            for i in range(count)
        ]

    ring = _build_mixer_ring(series_list, mixer_mode)
    if not ring:
        sel = get_series_config(st.get("content_mode", "pov_life_finance"), db_path)
        ring = [sel]

    cursor = int(st.get("mixer_cursor") or 0)
    ep_offsets: dict[str, int] = {}
    preview: list[dict[str, Any]] = []
    for i in range(count):
        s = ring[(cursor + i) % len(ring)]
        gid = s["genre_id"]
        off = ep_offsets.get(gid, 0)
        ep_offsets[gid] = off + 1
        preview.append(
            {
                "slot": i + 1,
                "genre_id": gid,
                "name": s["name"],
                "short_name": s["short_name"],
                "icon": s["icon"],
                "episode_number": (s["next_episode_number"] + off) if s["is_series"] else 0,
                "playlist_title": s["playlist_title"],
            }
        )
    return preview


def pick_next_mixer_genre(
    settings: dict[str, Any] | None = None,
    *,
    advance_cursor: bool = True,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    import random

    st = settings or get_all_settings(db_path)
    mixer_mode = str(st.get("mixer_mode") or "round_robin")
    series_list = list_series_configs(db_path)

    if mixer_mode == "single":
        return get_series_config(st.get("content_mode", "pov_life_finance"), db_path)

    ring = _build_mixer_ring(series_list, mixer_mode)
    if not ring:
        return get_series_config(st.get("content_mode", "pov_life_finance"), db_path)

    cursor = int(st.get("mixer_cursor") or 0)
    last_genre = str(st.get("mixer_last_genre") or "")

    if mixer_mode == "random_mix":
        pool = [s for s in ring if s["genre_id"] != last_genre] if len({x["genre_id"] for x in ring}) > 1 else ring
        chosen = random.choice(pool)
        next_cursor = (cursor + 1) % max(1, len(ring))
    else:
        chosen = ring[cursor % len(ring)]
        next_cursor = (cursor + 1) % max(1, len(ring))

    if advance_cursor:
        update_settings(
            {"mixer_cursor": next_cursor, "mixer_last_genre": chosen["genre_id"]},
            db_path=db_path,
        )
    return chosen
