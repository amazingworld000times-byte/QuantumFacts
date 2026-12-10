"""
24/7 Serverless Batch AI Live-Action Video Animator via Lightning AI Jobs (Machine.L4 24GB / Wan 2.2 TI2V-5B).
- Runs 100% unattended inside GitHub Actions (even when your PC is switched off!).
- Animates ALL scenes of an episode in ONE single L4 GPU job (zero repeated cold starts, zero Cloudflare timeouts!).
- Lightning Job terminates automatically the exact second the batch finishes ($0.00 idle cost!).
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from app.config import BASE_DIR
from app.genres import get_genre

logger = logging.getLogger("tamil_studio.lightning_gpu")

ANIMATE_BATCH_SCRIPT = BASE_DIR / "lightning_worker" / "animate_batch.py"


def _find_lightning_cli() -> str:
    py_dir = Path(sys.executable).resolve().parent
    for name in ("lightning.exe", "lightning"):
        cand = py_dir / name
        if cand.exists():
            return str(cand)
    found = shutil.which("lightning")
    return found or "lightning"


def _ensure_lightning_auth_env() -> bool:
    """Ensure Lightning SDK/CLI has valid credentials from env (API key, auth token, or login JSON)."""
    if os.getenv("LIGHTNING_API_KEY", "").strip() or os.getenv("LIGHTNING_AUTH_TOKEN", "").strip():
        return True
    login_json_raw = os.getenv("LIGHTNING_LOGIN_JSON", "").strip()
    login_path = Path.home() / ".lightning" / "login.json"
    if login_json_raw:
        try:
            # Accept either raw JSON or base64-encoded JSON
            text = login_json_raw if login_json_raw.startswith("{") else base64.b64decode(login_json_raw).decode("utf-8")
            json.loads(text)  # validate
            login_path.parent.mkdir(parents=True, exist_ok=True)
            login_path.write_text(text, encoding="utf-8")
            try:
                os.chmod(login_path, 0o600)
            except Exception:
                pass
            return True
        except Exception as exc:
            logger.warning("Invalid LIGHTNING_LOGIN_JSON env secret: %s", exc)
            return False
    return login_path.exists()


def is_lightning_gpu_configured() -> bool:
    if os.getenv("DISABLE_LIGHTNING_GPU", "").strip().lower() in ("1", "true", "yes"):
        return False
    if not ANIMATE_BATCH_SCRIPT.exists():
        return False
    return _ensure_lightning_auth_env()


def _sync_run_lightning_batch(
    *,
    job_id: str,
    prefix: str,
    scene_requests: list[dict[str, Any]],
    work_dir: Path,
    machine_name: str = "L4",
    engine_pref: str = "wan22",
) -> dict[str, tuple[Path, str]]:
    """
    Upload scene stills -> run ONE Lightning L4 GPU Job (Wan 2.2 TI2V-5B) -> download animated MP4s -> clean up Drive.
    Returns mapping: shot_id -> (local_mp4_path, engine_label).
    """
    if not scene_requests or not _ensure_lightning_auth_env():
        return {}

    from lightning_sdk import Job, Machine

    org = os.getenv("LIGHTNING_ORG", "amazingworld000times-byte-org").strip()
    teamspace = os.getenv("LIGHTNING_TEAMSPACE", "general").strip()
    studio_name = os.getenv("LIGHTNING_STUDIO", "quantumfacts-wan22").strip()
    hf_token = os.getenv("HF_TOKEN", "").strip()
    lightning_cli = _find_lightning_cli()

    machine_key = (os.getenv("LIGHTNING_MACHINE", machine_name) or "L4").strip().upper()
    machine_obj = getattr(Machine, machine_key, Machine.L4)
    engine_choice = (os.getenv("LIGHTNING_VIDEO_ENGINE", engine_pref) or "wan22").strip().lower()

    tag_clean = f"qf_{prefix}_{job_id[-8:]}_{int(time.time()) % 10000}".lower().replace("-", "_")
    batch_dir = work_dir / f"lg_in_{tag_clean}"
    out_local_dir = work_dir / f"lg_out_{tag_clean}"
    if batch_dir.exists():
        shutil.rmtree(batch_dir, ignore_errors=True)
    batch_dir.mkdir(parents=True, exist_ok=True)
    out_local_dir.mkdir(parents=True, exist_ok=True)

    shutil.copy2(ANIMATE_BATCH_SCRIPT, batch_dir / "animate_batch.py")
    manifest: list[dict[str, Any]] = []
    for idx, req in enumerate(scene_requests, start=1):
        src_img = Path(req["image_path"])
        if not src_img.exists():
            continue
        fname = f"s_{idx:02d}{src_img.suffix or '.jpg'}"
        shutil.copy2(src_img, batch_dir / fname)
        manifest.append(
            {
                "id": str(req["id"]),
                "image": fname,
                "prompt": str(req["prompt"]),
                "orientation": str(req.get("orientation") or "landscape"),
                "num_frames": int(req.get("num_frames") or 73),
                "num_inference_steps": int(req.get("num_inference_steps") or 22),
                "guidance_scale": float(req.get("guidance_scale") or 5.0),
                "seed": int(req.get("seed") or (42 + idx * 19)),
            }
        )

    if not manifest:
        return {}

    (batch_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    remote_dir = f"lit://{org}/{teamspace}/uploads/qf_jobs/{tag_clean}"
    remote_fs = f"/teamspace/uploads/qf_jobs/{tag_clean}"

    logger.info(
        "Uploading %d scene(s) to Lightning Drive (%s) for %s batch animation...",
        len(manifest), remote_dir, machine_key,
    )
    up = subprocess.run([lightning_cli, "cp", "-r", str(batch_dir), remote_dir], capture_output=True, text=True, timeout=180)
    if up.returncode != 0:
        raise RuntimeError(f"Lightning upload failed (rc={up.returncode}): {(up.stderr or up.stdout)[:260]}")

    results_map: dict[str, tuple[Path, str]] = {}
    try:
        env_map = {"HF_TOKEN": hf_token} if hf_token else {}
        job_name = tag_clean.replace("_", "-")
        cmd = f"python3 {remote_fs}/animate_batch.py --job-dir {remote_fs} --out-dir ./qf_out --engine {engine_choice}"
        logger.info("Launching Lightning %s Job '%s' (%d scenes, engine=%s)...", machine_key, job_name, len(manifest), engine_choice)
        t0 = time.time()
        job = Job.run(
            name=job_name,
            studio=studio_name,
            machine=machine_obj,
            command=cmd,
            teamspace=teamspace,
            org=org,
            env=env_map,
        )

        # Brief settle pause + resilient polling (handles Lightning eventual-consistency 'does not exist' right after launch!)
        time.sleep(10)
        last_status = ""
        consec_err = 0
        final_st = "Unknown"
        cost = 0.0
        while time.time() - t0 < 2100:
            try:
                st = str(job.status)
                try:
                    cost = float(job.total_cost or 0.0)
                except Exception:
                    pass
                consec_err = 0
            except Exception as poll_exc:
                consec_err += 1
                logger.warning("Lightning Job '%s' transient poll error (%d/8): %s", job_name, consec_err, str(poll_exc)[:160])
                if consec_err >= 8:
                    raise
                time.sleep(10)
                continue
            final_st = st
            if st != last_status:
                logger.info("Lightning Job '%s' status=%s (elapsed=%.0fs, cost=$%.4f)", job_name, st, time.time() - t0, cost)
                last_status = st
            if st in ("Completed", "Failed", "Stopped"):
                break
            time.sleep(10)

        logger.info("Lightning Job '%s' finished: status=%s elapsed=%.1fs cost=$%.4f", job_name, final_st, time.time() - t0, cost)
        if final_st != "Completed":
            tail = ""
            try:
                tail = str(job.logs or "")[-800:]
            except Exception:
                pass
            raise RuntimeError(f"Lightning Job '{job_name}' ended with status={final_st}. Tail: {tail}")

        # Download animated MP4 outputs per-file using POSIX forward slashes (works cleanly on both Linux & Windows!)
        meta_by_id: dict[str, str] = {}
        res_local = out_local_dir / "results.json"
        try:
            job.teamspace.download_file(f"jobs/{job.name}/qf_out/results.json", str(res_local))
            if res_local.exists():
                for row in json.loads(res_local.read_text(encoding="utf-8")):
                    if row.get("ok"):
                        meta_by_id[str(row["id"])] = str(row.get("engine") or f"Lightning {machine_key}")
        except Exception:
            pass

        for item in manifest:
            sid = str(item["id"])
            local_mp4 = out_local_dir / f"{sid}.mp4"
            try:
                job.teamspace.download_file(f"jobs/{job.name}/qf_out/{sid}.mp4", str(local_mp4))
            except Exception as dl_exc:
                logger.warning("Could not download Lightning clip %s.mp4: %s", sid, dl_exc)
                continue
            if local_mp4.exists() and local_mp4.stat().st_size > 25_000:
                results_map[sid] = (local_mp4, meta_by_id.get(sid, f"Lightning {machine_key} / {engine_choice}"))
        return results_map
    finally:
        # Always delete temporary job files from Lightning Drive so storage stays clean!
        try:
            subprocess.run([lightning_cli, "rm", "-r", remote_dir], capture_output=True, timeout=60)
        except Exception:
            pass
        shutil.rmtree(batch_dir, ignore_errors=True)


async def animate_scenes_batch_lightning(
    *,
    job_id: str,
    prefix: str,
    active_items: list[dict[str, Any]],
    work_dir: Path,
    config: dict[str, Any],
    tracker: Any,
    ai_video_budget: list[int],
    orientation: str,
    animated_videos_out: list[tuple[Path, Path]] | None = None,
) -> int:
    """
    Animate up to ai_video_budget[0] scenes in ONE unattended Lightning L4 GPU Job!
    Updates each item['asset_1'], item['is_vid_1'] in-place and returns count of animated clips.
    """
    if not is_lightning_gpu_configured() or ai_video_budget[0] <= 0:
        return 0

    from app.worker.visual_engine import validate_real_video_local

    genre = get_genre(config.get("content_mode", "pov_life_finance"))
    is_talking = genre["pipeline_kind"] in ("comedy_skit", "story_drama")

    reqs: list[dict[str, Any]] = []
    item_by_id: dict[str, dict[str, Any]] = {}
    limit = int(ai_video_budget[0])

    for it in active_items:
        if len(reqs) >= limit:
            break
        if it.get("is_vid_1"):
            continue
        img_p = it.get("img_1")
        if not img_p or not Path(img_p).exists():
            continue
        idx = int(it["idx"])
        sc = it["sc"]
        base_prompt = str(sc.get("visual_prompt_1") or sc.get("comic_prompt_1") or sc.get("visual_prompt") or "")
        if is_talking:
            motion_prompt = (
                "Live-action 35mm Tamil cinema motion: the person speaks expressively with natural mouth movement, "
                "blinking eyes, subtle eyebrow raises, natural head nods and hand gestures, warm authentic film lighting: "
                f"{base_prompt[:240]}"
            )
        else:
            motion_prompt = (
                "Realistic 35mm live-action cinematic motion: natural human movement, eye blinks, expressive facial motion, "
                "living atmosphere and smooth gentle cinema dolly glide: "
                f"{base_prompt[:240]}"
            )
        sid = f"{prefix}_s{idx:02d}"
        reqs.append(
            {
                "id": sid,
                "image_path": str(img_p),
                "prompt": motion_prompt,
                "orientation": orientation,
                "num_frames": 61,
                "num_inference_steps": 18,
                "guidance_scale": 5.0,
                "seed": 42 + idx * 17,
            }
        )
        item_by_id[sid] = it

    if not reqs:
        return 0

    try:
        out_map = await asyncio.to_thread(
            _sync_run_lightning_batch,
            job_id=job_id,
            prefix=prefix,
            scene_requests=reqs,
            work_dir=work_dir,
        )
    except Exception as exc:
        msg = f"Lightning L4 batch GPU animation skipped ({str(exc)[:220]})"
        logger.warning(msg)
        tracker.animation_notes.append(msg)
        return 0

    animated_ok = 0
    for sid, (mp4_p, eng_label) in out_map.items():
        ok, reason = validate_real_video_local(mp4_p, min_width=320, min_dur=1.5)
        if not ok:
            logger.warning("Lightning clip %s failed validation (%s)", sid, reason)
            continue
        it = item_by_id[sid]
        it["asset_1"] = mp4_p
        it["is_vid_1"] = True
        img_still = it.get("img_1")
        if animated_videos_out is not None and img_still and Path(img_still).exists():
            animated_videos_out.append((mp4_p, Path(img_still)))
        animated_ok += 1
        tracker.animated_clips_count += 1
        ai_video_budget[0] = max(0, ai_video_budget[0] - 1)
        note_s = f"Animated real live-action clip #{tracker.animated_clips_count} ({reason}) via {eng_label}!"
        logger.info(note_s)
        tracker.animation_notes.append(note_s)

    return animated_ok
