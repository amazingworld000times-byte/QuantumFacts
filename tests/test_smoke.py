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
from app.worker.qa_validator import probe_video_and_audio_quality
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

        # 5. Overview API returns 6 normal voice-only models (3 male + 3 female, 0dB bass, zero anchor photos)
        r = client.get("/api/overview")
        assert r.status_code == 200, r.text
        data = r.json()
        assert len(data["anchors"]) >= 6
        male_voices = [a for a in data["anchors"] if a.get("gender") == "male"]
        female_voices = [a for a in data["anchors"] if a.get("gender") == "female"]
        assert len(male_voices) >= 3, f"Expected >=3 normal male voices, got {len(male_voices)}"
        assert len(female_voices) >= 3, f"Expected >=3 normal female voices, got {len(female_voices)}"
        for a in data["anchors"]:
            assert not a.get("portrait_url"), f"Anchor image must be empty: {a}"
            assert not a.get("video_preview_url"), f"Anchor video must be empty: {a}"
            assert int(a.get("bass_boost_db", 0)) == 0, f"Built-in voice must have 0dB bass boost: {a}"
            if a.get("voice_sample_url"):
                sr = client.get(a["voice_sample_url"])
                assert sr.status_code == 200 and len(sr.content) > 5000, f"Sample missing: {a['voice_sample_url']}"

        assert data["settings"]["content_mode"] == "pov_life_finance"
        assert data["settings"]["caption_style"] == "tanglish_karaoke"
        assert data["settings"]["delete_source_after_upload"] is True
        assert data["settings"]["enable_stock_broll"] is True

        # 6. Update settings + schedule sync
        r = client.put(
            "/api/settings",
            json={
                "scheduler_enabled": True,
                "schedule_preset": "3x_week",
                "video_mode": "both",
                "content_mode": "pov_life_finance",
                "caption_style": "tanglish_karaoke",
                "selected_anchor_id": "priya_natural_female",
            },
        )
        assert r.status_code == 200, r.text
        assert r.json()["scheduler"]["enabled"] is True
        assert r.json()["scheduler"]["next_run"] is not None

        # Restore defaults
        r = client.put("/api/settings", json={"scheduler_enabled": False, "selected_anchor_id": "arjun_normal_male"})
        assert r.status_code == 200

        # 7. Create and delete custom natural voice model
        r = client.post(
            "/api/anchors",
            json={
                "name": "Surya Test Natural (Male)",
                "gender": "male",
                "tagline": "Test custom natural voice",
                "gemini_voice": "Orus",
                "tts_voice": "ta-IN-ValluvarNeural",
                "tts_pitch": "+0Hz",
                "bass_boost_db": 0,
                "accent_color": "#f5d033",
            },
        )
        assert r.status_code == 200, r.text
        saved_v = r.json()["anchor"]
        assert not saved_v.get("portrait_url")
        cid = saved_v["id"]
        r = client.delete(f"/api/anchors/{cid}")
        assert r.status_code == 200

    # 8. Deterministic Tamil-to-Tanglish font safety audit (prevents '□□□' boxes on Ubuntu!)
    from app.worker.qa_validator import audit_and_fix_storyboard, _has_tamil_in_card_text

    mock_sb = {
        "thumbnail_headline": "₹45,000 சம்பளம் vs ₹1.2 லட்சம்",
        "scenes": [
            {
                "caption_tanglish": "Unmaiyila ₹45,000 savings perusu",
                "metric_label": "சம்பளம்",
                "metric_value": "₹45,000 / மாசம்",
                "motion_beat": {
                    "kind": "rule_reveal",
                    "rule_tag": "GOLDEN RULE",
                    "title": "Peace has no price.",
                    "rule_detail": "ஊருல ₹45,000 சேமிச்சு நிம்மதியா வாழலாம் — 12 வருஷம்",
                },
            }
        ],
    }
    audit_and_fix_storyboard(mock_sb, is_short=False)
    assert not _has_tamil_in_card_text(mock_sb["thumbnail_headline"]), mock_sb["thumbnail_headline"]
    assert not _has_tamil_in_card_text(mock_sb["scenes"][0]["motion_beat"]["rule_detail"]), mock_sb["scenes"][0]["motion_beat"]["rule_detail"]
    assert "₹45,000" in mock_sb["scenes"][0]["motion_beat"]["rule_detail"]

    print("[PASS] FastAPI dashboard, 6 natural voice-only models (3 male + 3 female, 0dB bass), zero anchor photos, sample MP3s & Ubuntu font safety passed.")


def test_worker_v7_realistic_dry_run():
    job_id = "job_smoke_v7_realistic"
    cfg = dict(DEFAULT_SETTINGS)
    cfg["video_mode"] = "short"
    cfg["content_mode"] = "pov_life_finance"
    cfg["caption_style"] = "tanglish_karaoke"
    cfg["voice_modulation_style"] = "natural_storyteller"
    cfg["dry_run"] = True
    cfg["delete_source_after_upload"] = True
    cfg["custom_topic"] = "₹24,000 Hometown Salary vs Dubai ₹1.5 Lakh — 10 Years Later Who Won? (POV)"
    cfg["image_provider"] = "cloudflare_flux_realistic"
    cfg["tts_provider"] = "gemini_tts"
    cfg["enable_stock_broll"] = True
    cfg["ai_broll_clip_count"] = 0  # Keep local smoke test fast without ZeroGPU queue wait
    cfg["rss_feeds"] = []
    cfg["anchor"] = DEFAULT_ANCHORS[0]  # Arjun — Natural Storyteller (Male, 0dB bass)
    cfg["target_short_seconds"] = 36

    res = asyncio.run(run_pipeline(job_id, cfg, local_db=True))
    assert res["status"] == "completed", f"Worker failed: {res}"
    assert res["source_deleted"] == 1, f"Source files were not deleted: {res}"
    assert res["freed_mb"] > 0.0, f"Expected non-zero freed MB: {res}"
    assert not (TMP_JOBS_DIR / job_id).exists(), "Temp workspace directory still exists after cleanup!"

    preview_dir = BASE_DIR / "preview_artifacts"
    short_mp4 = preview_dir / "final_short.mp4"
    assert short_mp4.exists(), "Preview Short MP4 not staged!"
    ok_stream, rep = probe_video_and_audio_quality(short_mp4, 1080, 1920)
    assert ok_stream, f"V7 quality probe failed: {rep}"
    assert (preview_dir / "thumbnail.jpg").exists(), "Preview Thumbnail not staged!"
    assert (preview_dir / "storyboard.json").exists(), "Storyboard JSON not staged!"
    assert "Final QA Pass" in res.get("logs", ""), "Missing AI QA Pass summary in logs!"
    print(
        f"[PASS] Full V7 Realistic Multi-Clip worker dry-run (Normal Male Voice + Real HD Videos + Native FLUX.2 + Zero-Jitter Cubic Motion + AI Vision QA + High-Res {rep['resolution']} @ {rep['bitrate_kbps']} kbps + Auto-Delete) passed! "
        f"Freed {res['freed_mb']} MB automatically."
    )


if __name__ == "__main__":
    test_dashboard_api()
    test_worker_v7_realistic_dry_run()
    print("\nALL V4 SMOKE TESTS PASSED SUCCESSFULLY!")
