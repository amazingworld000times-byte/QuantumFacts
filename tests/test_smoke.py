"""End-to-end V4 smoke test: Dashboard (voice-only), 6 deep bass voice samples, POV 2D Comic pipeline, karaoke captions, metric/rule cards, comic thumbnail & auto-cleanup."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from app.config import BASE_DIR, TMP_JOBS_DIR, env
from app.database import DEFAULT_ANCHORS, DEFAULT_SETTINGS, init_db
from app.main import app
from app.worker.run_job import run_pipeline


def test_dashboard_api():
    init_db()
    with TestClient(app, base_url="https://testserver") as client:
        # 1. Public healthcheck
        r = client.get("/health")
        assert r.status_code == 200 and r.json()["status"] == "ok", r.text

        # 2. Auth protection
        r = client.get("/api/overview")
        assert r.status_code == 401

        # 3. Sign in
        r = client.post(
            "/login",
            data={"username": env.ADMIN_USERNAME, "password": env.ADMIN_PASSWORD},
            follow_redirects=False,
        )
        assert r.status_code == 302, r.text

        # 4. Dashboard HTML renders with zero portrait upload controls
        r = client.get("/")
        assert r.status_code == 200 and "QuantumFacts" in r.text
        assert "upload-portrait" not in r.text

        # 5. Overview API returns 6 voice-only models (zero portrait_url / video_preview_url)
        r = client.get("/api/overview")
        assert r.status_code == 200, r.text
        data = r.json()
        assert len(data["anchors"]) >= 6
        male_voices = [a for a in data["anchors"] if a.get("gender") == "male"]
        assert len(male_voices) >= 5, f"Expected >=5 deep bass male voices, got {len(male_voices)}"
        for a in data["anchors"]:
            assert not a.get("portrait_url"), f"Anchor image must be empty: {a}"
            assert not a.get("video_preview_url"), f"Anchor video must be empty: {a}"
            if a.get("voice_sample_url"):
                sr = client.get(a["voice_sample_url"])
                assert sr.status_code == 200 and len(sr.content) > 5000, f"Sample missing: {a['voice_sample_url']}"

        assert data["settings"]["content_mode"] == "pov_life_finance"
        assert data["settings"]["caption_style"] == "tanglish_karaoke"
        assert data["settings"]["delete_source_after_upload"] is True

        # 6. Update settings + schedule sync
        r = client.put(
            "/api/settings",
            json={
                "scheduler_enabled": True,
                "schedule_preset": "3x_week",
                "video_mode": "both",
                "content_mode": "pov_life_finance",
                "caption_style": "tanglish_karaoke",
                "selected_anchor_id": "vikram_baritone",
            },
        )
        assert r.status_code == 200, r.text
        assert r.json()["scheduler"]["enabled"] is True
        assert r.json()["scheduler"]["next_run"] is not None

        # Restore defaults
        r = client.put("/api/settings", json={"scheduler_enabled": False, "selected_anchor_id": "arjun_deep_bass"})
        assert r.status_code == 200

        # 7. Create and delete custom deep bass male voice model
        r = client.post(
            "/api/anchors",
            json={
                "name": "Surya Test Bass (Male)",
                "gender": "male",
                "tagline": "Test custom deep bass voice",
                "gemini_voice": "Fenrir",
                "tts_voice": "ta-IN-ValluvarNeural",
                "tts_pitch": "-10Hz",
                "bass_boost_db": 8,
                "accent_color": "#f5d033",
            },
        )
        assert r.status_code == 200, r.text
        saved_v = r.json()["anchor"]
        assert not saved_v.get("portrait_url")
        cid = saved_v["id"]
        r = client.delete(f"/api/anchors/{cid}")
        assert r.status_code == 200

    print("[PASS] FastAPI dashboard, voice-only models (5 deep bass male + 1 female), zero anchor photos, sample MP3s & CRUD passed.")


def test_worker_v4_pov_comic_dry_run():
    job_id = "job_smoke_v4_pov"
    cfg = dict(DEFAULT_SETTINGS)
    cfg["video_mode"] = "short"
    cfg["content_mode"] = "pov_life_finance"
    cfg["caption_style"] = "tanglish_karaoke"
    cfg["voice_modulation_style"] = "pov_deep_storyteller"
    cfg["dry_run"] = True
    cfg["delete_source_after_upload"] = True
    cfg["custom_topic"] = "₹24,000 Hometown Salary vs Dubai ₹1.5 Lakh — 10 Years Later Who Won? (POV)"
    cfg["image_provider"] = "cloudflare_flux_comic"
    cfg["tts_provider"] = "gemini_tts"
    cfg["ai_broll_clip_count"] = 0
    cfg["rss_feeds"] = []
    cfg["anchor"] = DEFAULT_ANCHORS[0]  # Arjun — Deep Bass Storyteller (Male)
    cfg["target_short_seconds"] = 24

    res = asyncio.run(run_pipeline(job_id, cfg, local_db=True))
    assert res["status"] == "completed", f"Worker failed: {res}"
    assert res["source_deleted"] == 1, f"Source files were not deleted: {res}"
    assert res["freed_mb"] > 0.0, f"Expected non-zero freed MB: {res}"
    assert not (TMP_JOBS_DIR / job_id).exists(), "Temp workspace directory still exists after cleanup!"

    preview_dir = BASE_DIR / "preview_artifacts"
    assert (preview_dir / "final_short.mp4").exists(), "Preview Short MP4 not staged!"
    assert (preview_dir / "thumbnail.jpg").exists(), "Preview 2D Comic Thumbnail not staged!"
    assert (preview_dir / "storyboard.json").exists(), "Storyboard JSON not staged!"
    print(
        f"[PASS] Full V4 POV 2D Comic worker dry-run (Deep Bass Male Voice + 2D Comic Art + Karaoke Captions + Metric/Rule Cards + Comic Thumbnail + Auto-Delete) passed! "
        f"Freed {res['freed_mb']} MB automatically."
    )


if __name__ == "__main__":
    test_dashboard_api()
    test_worker_v4_pov_comic_dry_run()
    print("\nALL V4 SMOKE TESTS PASSED SUCCESSFULLY!")
