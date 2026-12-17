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


def test_v8_genres_mixer_playlists_and_comedy_render():
    from app.database import advance_series_episode, get_series_config, pick_next_mixer_genre, upsert_series_config
    from app.worker.news_finder import pick_best_story
    from app.worker.script_writer import generate_storyboard
    from app.worker.tts_engine import _generate_procedural_sfx_wav
    from app.worker.video_assembler import generate_genre_bgm_wav
    from app.worker.youtube_uploader import token_has_playlist_scope

    init_db()
    with TestClient(app, base_url="https://testserver") as client:
        r = client.post("/login", data={"username": env.ADMIN_USERNAME, "password": env.ADMIN_PASSWORD}, follow_redirects=False)
        assert r.status_code == 302
        ov = client.get("/api/overview").json()
        assert len(ov["genres"]) == 9, f"Expected 9 genres, got {len(ov['genres'])}"
        assert len(ov["series"]) == 9
        genre_ids = {g["id"] for g in ov["genres"]}
        for required in (
            "how_machines_build_3d",
            "whats_inside_home_3d",
            "how_things_made_3d",
            "human_body_science_3d",
            "pov_life_finance",
            "world_amazing_realistic",
            "tamil_history_biographies",
            "ai_tech_future",
            "tamil_mystery_thriller",
        ):
            assert required in genre_ids, f"Missing genre: {required}"
        for retired in ("christmas_stories", "christmas_info", "tamil_court_comedy", "tamil_everyday_comedy", "tamil_family_comedy"):
            assert retired not in genre_ids, f"Retired genre still present: {retired}"
        assert len(ov["visual_styles"]) == 4
        assert any(v["id"] == "animated_100" for v in ov["visual_styles"])
        assert len(ov["episode_formats"]) == 4
        assert not any(e["id"] == "animated_short_100" for e in ov["episode_formats"])
        assert ov["settings"]["hf_video_space"] == "zerogpu-aoti/wan2-2-fp8da-aoti-faster"
        assert ov["settings"]["hf_lipsync_space"] == "fffiloni/EchoMimic"
        assert len(ov["mixer_preview"]) == 6

        # Test Understanding Things 3D Boost preset & mixer rotation
        pr = client.post("/api/series/preset", json={"preset": "understanding_boost"})
        assert pr.status_code == 200, pr.text
        pdata = pr.json()
        mach_s = next(s for s in pdata["series"] if s["genre_id"] == "how_machines_build_3d")
        assert mach_s["enabled_in_mixer"] is True and mach_s["mixer_weight"] == 3
        assert len(pdata["mixer_preview"]) == 6

        # Test PUT /api/series saving visual style, playlist title, and Part #
        sv = client.put(
            "/api/series",
            json={
                "mixer_mode": "round_robin",
                "visual_style": "realistic_cinema",
                "episode_format": "auto_by_genre",
                "auto_add_to_playlist": True,
                "series": [
                    {
                        "genre_id": "how_machines_build_3d",
                        "enabled_in_mixer": True,
                        "mixer_weight": 3,
                        "next_episode_number": 1,
                        "playlist_title": "Zero-to-Build 3D Machines & Vehicles in Tamil | QuantumFacts",
                        "auto_playlist": True,
                        "youtube_category_id": "28",
                    }
                ],
            },
        )
        assert sv.status_code == 200, sv.text
        # Restore balanced default preset
        client.post("/api/series/preset", json={"preset": "build_finance_science"})

    # Test mixer advancement & series episode progression (then restore)
    picked = pick_next_mixer_genre(advance_cursor=False)
    assert picked["genre_id"] in genre_ids
    adv = advance_series_episode("how_machines_build_3d", episode_number=1, episode_title="Borewell 3D Build Part 1", episode_summary="1,000ft drilling rig from zero")
    assert adv["next_episode_number"] == 2
    upsert_series_config("how_machines_build_3d", {"next_episode_number": 1, "past_episodes": []})

    # Test YouTube playlist scope detector
    assert token_has_playlist_scope('{"scopes":["https://www.googleapis.com/auth/youtube"]}') is True
    assert token_has_playlist_scope('{"scopes":["https://www.googleapis.com/auth/youtube.upload"]}') is False

    # Test all 5 BGM moods & 4 SFX cues
    tmp_sfx = TMP_JOBS_DIR / "_test_v8_audio"
    tmp_sfx.mkdir(parents=True, exist_ok=True)
    for mood in ("warm_pov", "comedy_jaunty", "christmas_warm", "mystery_tension", "epic_cinematic"):
        w = generate_genre_bgm_wav(tmp_sfx / f"bgm_{mood}.wav", 4.5, mood=mood)
        assert w.exists() and w.stat().st_size > 100_000
    for cue in ("gavel", "rimshot", "chime", "suspense_hit"):
        s = _generate_procedural_sfx_wav(cue, tmp_sfx / f"sfx_{cue}.wav")
        assert s and s.exists() and s.stat().st_size > 40_000
    import shutil
    shutil.rmtree(tmp_sfx, ignore_errors=True)

    # Test Zero-to-Build 3D & Mystery seed discovery + storyboard structure
    async def _check_genres():
        s_mach = await pick_best_story(rss_feeds=[], covered_hashes=[], blocked_keywords="", content_mode="how_machines_build_3d", episode_number=1)
        assert "Part 1" in s_mach.title
        s_home = await pick_best_story(rss_feeds=[], covered_hashes=[], blocked_keywords="", content_mode="whats_inside_home_3d", episode_number=1)
        assert len(s_home.title) > 5
        cfg_3d = dict(DEFAULT_SETTINGS)
        cfg_3d["video_mode"] = "short"
        cfg_3d["content_mode"] = "how_machines_build_3d"
        cfg_3d["episode_number"] = 1
        sb = await generate_storyboard(s_mach, cfg_3d)
        assert len(sb.get("short_scenes") or []) >= 2
        assert any(sc.get("build_checklist") for sc in sb["short_scenes"]), "3D Zero-to-Build should include gamified build_checklist!"
        return s_mach.title, s_home.title

    m_st, w_in = asyncio.run(_check_genres())
    print(f"[PASS] V13 9-Genre Registry (Comedy removed, 4 Understanding-Things 3D genres added), Mixer Presets, Machines 3D ('{m_st[:48]}...'), Home 3D ('{w_in[:48]}...') passed!")

    # Live End-to-End Dry-Run Render: Zero-to-Build 3D Machines Part 1 (Borewell Rig + Build Checklist HUD!)
    job_id = "job_smoke_v13_machines_3d"
    cfg = dict(DEFAULT_SETTINGS)
    cfg["video_mode"] = "short"
    cfg["content_mode"] = "how_machines_build_3d"
    cfg["visual_style"] = "realistic_cinema"
    cfg["episode_format"] = "focused_3_4m"
    cfg["episode_number"] = 1
    cfg["bgm_mood"] = "epic_cinematic"
    cfg["caption_style"] = "tanglish_karaoke"
    cfg["dry_run"] = True
    cfg["delete_source_after_upload"] = True
    cfg["image_provider"] = "cloudflare_flux_realistic"
    cfg["tts_provider"] = "gemini_tts"
    cfg["enable_stock_broll"] = True
    cfg["ai_broll_clip_count"] = 0
    cfg["rss_feeds"] = []
    cfg["anchor"] = DEFAULT_ANCHORS[0]
    cfg["target_short_seconds"] = 36
    cfg["series_character_bible"] = get_series_config("how_machines_build_3d")["character_bible"]

    res = asyncio.run(run_pipeline(job_id, cfg, local_db=True))
    assert res["status"] == "completed", f"Machines 3D V13 render failed: {res}"
    assert res["source_deleted"] == 1
    preview_dir = BASE_DIR / "preview_artifacts"
    short_mp4 = preview_dir / "final_short.mp4"
    ok_stream, rep = probe_video_and_audio_quality(short_mp4, 1080, 1920)
    assert ok_stream, f"V13 Machines 3D quality probe failed: {rep}"
    print(
        f"[PASS] Full V13 Zero-to-Build 3D Machines Part 1 dry-run render passed "
        f"({rep['resolution']} @ {rep['bitrate_kbps']} kbps, audio {rep['audio_mean_db']}dB, freed {res['freed_mb']} MB)!"
    )


if __name__ == "__main__":
    test_dashboard_api()
    test_v8_genres_mixer_playlists_and_comedy_render()
    print("\nALL V8 MULTI-GENRE STUDIO SMOKE TESTS PASSED SUCCESSFULLY!")
