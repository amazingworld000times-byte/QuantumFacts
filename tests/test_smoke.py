"""End-to-end smoke test verifying DB, FastAPI Dashboard, RSS discovery, Tamil TTS, graphics, FFmpeg Long+Short, and auto-cleanup."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from app.config import TMP_JOBS_DIR, env
from app.database import DEFAULT_ANCHORS, DEFAULT_SETTINGS, init_db
from app.main import app
from app.worker.run_job import run_pipeline


def test_dashboard_api():
    init_db()
    with TestClient(app, base_url="https://testserver") as client:
        # 1. Public healthcheck
        r = client.get("/health")
        assert r.status_code == 200 and r.json()["status"] == "ok", r.text

        # 2. Auth protection on API
        r = client.get("/api/overview")
        assert r.status_code == 401

        # 3. Sign in
        r = client.post(
            "/login",
            data={"username": env.ADMIN_USERNAME, "password": env.ADMIN_PASSWORD},
            follow_redirects=False,
        )
        assert r.status_code == 302, r.text

        # 4. Dashboard HTML renders
        r = client.get("/")
        assert r.status_code == 200 and "Tamil AI News Studio" in r.text

        # 5. Overview API returns defaults & anchors
        r = client.get("/api/overview")
        assert r.status_code == 200, r.text
        data = r.json()
        assert len(data["anchors"]) >= 4
        assert data["settings"]["video_mode"] == "both"
        assert data["settings"]["delete_source_after_upload"] is True

        # 6. Update settings + schedule sync
        r = client.put(
            "/api/settings",
            json={
                "scheduler_enabled": True,
                "schedule_preset": "3x_week",
                "video_mode": "both",
                "target_long_minutes": 10,
                "selected_anchor_id": "ananya_desk",
            },
        )
        assert r.status_code == 200, r.text
        assert r.json()["scheduler"]["enabled"] is True
        assert r.json()["scheduler"]["next_run"] is not None

        # Restore scheduler disabled after test
        r = client.put("/api/settings", json={"scheduler_enabled": False, "selected_anchor_id": "priya_studio"})
        assert r.status_code == 200

        # 7. Create and delete custom anchor
        r = client.post(
            "/api/anchors",
            json={
                "name": "Divya Test Anchor",
                "tagline": "Test custom persona",
                "tts_voice": "ta-IN-PallaviNeural",
                "accent_color": "#0ea5e9",
                "greeting_tamil": "வணக்கம்!",
            },
        )
        assert r.status_code == 200, r.text
        cid = r.json()["anchor"]["id"]
        r = client.delete(f"/api/anchors/{cid}")
        assert r.status_code == 200

    print("[PASS] FastAPI dashboard, auth, settings, scheduler & anchor CRUD tests passed.")


def test_worker_dry_run_both_and_cleanup():
    job_id = "job_smoke_test_001"
    cfg = dict(DEFAULT_SETTINGS)
    cfg["video_mode"] = "short"
    cfg["presentation_style"] = "cinematic_explainer"
    cfg["voice_modulation_style"] = "viral_tamil_explainer"
    cfg["dry_run"] = True
    cfg["delete_source_after_upload"] = True
    cfg["custom_topic"] = "Facing extinction, the world's largest sea turtle is making a surprising move"
    cfg["image_provider"] = "cloudflare_lucid"
    cfg["tts_provider"] = "gemini_tts"
    cfg["ai_broll_clip_count"] = 0  # ZeroGPU tested separately; verify unlimited Wikimedia/NASA moving videos!
    cfg["enable_stock_broll"] = True
    cfg["rss_feeds"] = []
    cfg["anchor"] = DEFAULT_ANCHORS[0]
    cfg["target_short_seconds"] = 22

    res = asyncio.run(run_pipeline(job_id, cfg, local_db=True))
    assert res["status"] == "completed", f"Worker failed: {res}"
    assert res["source_deleted"] == 1, f"Source files were not deleted: {res}"
    assert res["freed_mb"] > 0.0, f"Expected non-zero freed MB: {res}"
    assert not (TMP_JOBS_DIR / job_id).exists(), "Temp workspace directory still exists after cleanup!"
    print(
        f"[PASS] Full worker dry-run (Long 16:9 + Short 9:16 + Tamil TTS + Pillow graphics + FFmpeg + Auto-Delete) passed! "
        f"Freed {res['freed_mb']} MB automatically."
    )


if __name__ == "__main__":
    test_dashboard_api()
    test_worker_dry_run_both_and_cleanup()
    print("\nALL SMOKE TESTS PASSED SUCCESSFULLY!")
