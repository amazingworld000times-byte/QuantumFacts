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
    enable_lipsync: bool = True,
) -> dict[str, tuple[Path, Path | None, str, bool]]:
    """
    Upload scene prompts/stills (+ scene Tamil audio for Stage 2 ByteDance/LatentSync-1.6 lip-sync!) ->
    run ONE Lightning L4 GPU Job (Stage 0 RealVisXL Portraits -> Stage 1 Wan 2.2 TI2V-5B -> Stage 2 LatentSync-1.6)
    -> download animated MP4s + sharp Stage 0 stills -> clean up Drive.
    Returns mapping: shot_id -> (local_mp4_path, local_still_jpg_or_None, engine_label, is_lipsynced).
    """
    if not scene_requests or not _ensure_lightning_auth_env():
        return {}

    from lightning_sdk import Job, Machine

    org = os.getenv("LIGHTNING_ORG", "amazingworld000times-byte-org").strip()
    teamspace = os.getenv("LIGHTNING_TEAMSPACE", "general").strip()
    docker_image = os.getenv("LIGHTNING_DOCKER_IMAGE", "pytorch/pytorch:2.5.1-cuda12.1-cudnn9-runtime").strip()
    hf_token = os.getenv("HF_TOKEN", "").strip()
    api_key = os.getenv("LIGHTNING_API_KEY", "").strip()
    lightning_cli = _find_lightning_cli()
    cli_env = os.environ.copy()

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
    lipsync_requested = 0
    gen_img_count = 0
    for idx, req in enumerate(scene_requests, start=1):
        gen_on_gpu = bool(req.get("generate_image", False))
        fname = ""
        if not gen_on_gpu:
            raw_img = req.get("image_path")
            if raw_img and Path(raw_img).exists():
                src_img = Path(raw_img)
                fname = f"s_{idx:02d}{src_img.suffix or '.jpg'}"
                shutil.copy2(src_img, batch_dir / fname)
            else:
                gen_on_gpu = True
        if gen_on_gpu:
            gen_img_count += 1

        aud_fname = ""
        want_ls = bool(enable_lipsync and req.get("lipsync", True))
        raw_aud = req.get("audio_path")
        if want_ls and raw_aud and Path(raw_aud).exists():
            src_aud = Path(raw_aud)
            aud_fname = f"a_{idx:02d}{src_aud.suffix or '.mp3'}"
            shutil.copy2(src_aud, batch_dir / aud_fname)
            lipsync_requested += 1
        else:
            want_ls = False

        manifest.append(
            {
                "id": str(req["id"]),
                "image": fname,
                "generate_image": gen_on_gpu,
                "image_prompt": str(req.get("image_prompt") or req["prompt"]),
                "audio": aud_fname,
                "lipsync": want_ls,
                "prompt": str(req["prompt"]),
                "orientation": str(req.get("orientation") or "landscape"),
                "num_frames": int(req.get("num_frames") or 61),
                "num_inference_steps": int(req.get("num_inference_steps") or 18),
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
        "Uploading %d scene(s) (stage0_portraits=%d, lipsync=%d) to Lightning Drive (%s) for %s batch...",
        len(manifest), gen_img_count, lipsync_requested, remote_dir, machine_key,
    )
    up = subprocess.run([lightning_cli, "cp", "-r", str(batch_dir), remote_dir], env=cli_env, capture_output=True, text=True, timeout=180)
    if up.returncode != 0:
        raise RuntimeError(f"Lightning upload failed (rc={up.returncode}): {(up.stderr or up.stdout)[:260]}")

    results_map: dict[str, tuple[Path, Path | None, str, bool]] = {}
    try:
        env_map: dict[str, str] = {}
        if hf_token:
            env_map["HF_TOKEN"] = hf_token
        if api_key:
            env_map["LIGHTNING_API_KEY"] = api_key
        job_name = tag_clean.replace("_", "-")
        remote_out_rel = f"uploads/qf_jobs/{tag_clean}/out"
        ls_flag = "" if (enable_lipsync and lipsync_requested > 0) else " --no-lipsync"
        cmd = (
            f"python3 {remote_fs}/animate_batch.py --job-dir {remote_fs} --out-dir /tmp/qf_out "
            f"--engine {engine_choice}{ls_flag} "
            f"--upload-prefix {remote_out_rel} --teamspace {teamspace} --org {org}"
        )
        logger.info(
            "Launching Lightning %s Container Job '%s' (%d scenes, stage0=%d, lipsync=%d, engine=%s, image=%s)...",
            machine_key, job_name, len(manifest), gen_img_count, lipsync_requested, engine_choice, docker_image,
        )
        t0 = time.time()
        job = Job.run(
            name=job_name,
            image=docker_image,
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
        while time.time() - t0 < 3600:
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

        # Download animated MP4 + Stage 0 sharp still JPG outputs per-file using POSIX forward slashes!
        meta_by_id: dict[str, tuple[str, bool]] = {}
        res_local = out_local_dir / "results.json"
        try:
            job.teamspace.download_file(f"{remote_out_rel}/results.json", str(res_local))
            if res_local.exists():
                for row in json.loads(res_local.read_text(encoding="utf-8")):
                    if row.get("ok"):
                        meta_by_id[str(row["id"])] = (
                            str(row.get("engine") or f"Lightning {machine_key}"),
                            bool(row.get("lipsynced", False)),
                        )
        except Exception:
            pass

        for item in manifest:
            sid = str(item["id"])
            local_mp4 = out_local_dir / f"{sid}.mp4"
            local_still: Path | None = None
            if item.get("generate_image"):
                cand_still = out_local_dir / f"{sid}_still.jpg"
                try:
                    job.teamspace.download_file(f"{remote_out_rel}/{sid}_still.jpg", str(cand_still))
                    if cand_still.exists() and cand_still.stat().st_size > 10_000:
                        local_still = cand_still
                except Exception:
                    pass
            try:
                job.teamspace.download_file(f"{remote_out_rel}/{sid}.mp4", str(local_mp4))
            except Exception as dl_exc:
                logger.warning("Could not download Lightning clip %s.mp4: %s", sid, dl_exc)
                continue
            if local_mp4.exists() and local_mp4.stat().st_size > 25_000:
                eng_lbl, is_ls = meta_by_id.get(sid, (f"Lightning {machine_key} / {engine_choice}", False))
                results_map[sid] = (local_mp4, local_still, eng_lbl, is_ls)
        return results_map
    finally:
        # Always delete temporary job files from Lightning Drive so storage stays clean!
        try:
            subprocess.run([lightning_cli, "rm", "-r", remote_dir], env=cli_env, capture_output=True, timeout=60)
        except Exception:
            pass
        shutil.rmtree(batch_dir, ignore_errors=True)


def _build_sdxl_portrait_prompt(
    *,
    scene_prompt: str,
    character_bible: str,
    speaker: str,
    world_cue: str,
    is_talking: bool,
) -> str:
    """
    Craft a tight <=55-word SDXL RealVisXL V5.0 Lightning prompt that fits 100% INSIDE CLIP's 77-token window
    so the character face, South Indian Tamil ethnicity, costume, and festive/story set NEVER get truncated!
    """
    sp = " ".join((scene_prompt or "").split()).strip()
    wc = " ".join((world_cue or "").split()).strip()
    spk = " ".join((speaker or "").split()).strip()
    if is_talking:
        lead = f"35mm close-up front-facing South Indian Tamil cinema portrait of {spk or 'Tamil speaker'} looking at camera, "
    else:
        lead = "35mm photorealistic South Indian Tamil cinema still, "
    # Keep total under ~55 words (~68 tokens) so ZERO ending detail gets clipped!
    body = sp[:190]
    tail = f", {wc[:65]}" if wc else ""
    words = f"{lead}{body}{tail}, natural skin, cinema bokeh".split()
    return " ".join(words[:56])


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
    pure_animated_mode: bool = False,
    character_bible: str = "",
    generate_images_on_gpu: bool = False,
    animated_videos_out: list[tuple[Path, Path]] | None = None,
) -> int:
    """
    Animate up to ai_video_budget[0] scenes in ONE unattended Lightning L4 GPU Job
    (Stage 0 RealVisXL Tamil Portraits -> Stage 1 Wan 2.2 -> Stage 2 ByteDance LatentSync-1.6 lip-sync)!
    Updates each item['img_1'], item['asset_1'], item['is_vid_1'], item['is_lipsynced_1'] in-place.
    """
    if not is_lightning_gpu_configured() or ai_video_budget[0] <= 0:
        return 0

    from app.worker.visual_engine import validate_real_video_local

    genre = get_genre(config.get("content_mode", "pov_life_finance"))
    is_talking = genre["pipeline_kind"] in ("comedy_skit", "story_drama")
    enable_ls = bool(is_talking or pure_animated_mode)
    use_stage0 = bool(generate_images_on_gpu or pure_animated_mode or is_talking or getattr(tracker, "cf_exhausted", False))

    reqs: list[dict[str, Any]] = []
    item_by_id: dict[str, dict[str, Any]] = {}
    limit = int(ai_video_budget[0])

    for it in active_items:
        if len(reqs) >= limit:
            break
        if it.get("is_vid_1"):
            continue
        img_p = it.get("img_1")
        has_img = bool(img_p and Path(img_p).exists())
        need_s0_here = bool(use_stage0 or it.get("needs_l4_stage0") or not has_img)
        idx = int(it["idx"])
        sc = it["sc"]
        aud_p = it.get("audio")
        base_prompt = str(sc.get("visual_prompt_1") or sc.get("comic_prompt_1") or sc.get("visual_prompt") or "")
        speaker = str(sc.get("speaker") or "")
        img_prompt = _build_sdxl_portrait_prompt(
            scene_prompt=base_prompt,
            character_bible=character_bible,
            speaker=speaker,
            world_cue=str(genre.get("visual_world_cue") or ""),
            is_talking=is_talking,
        )
        if is_talking:
            motion_prompt = (
                "Live-action 35mm South Indian Tamil cinema close-up: the character speaks expressively facing the camera "
                "with natural blinking eyes, animated eyebrows, gentle head nods, slight hand/shoulder gestures, keeping "
                f"full face steady, clear and front-facing in warm cinema lighting: {base_prompt[:220]}"
            )
        else:
            motion_prompt = (
                "Realistic 35mm live-action cinematic motion: natural human movement, eye blinks, expressive facial motion, "
                "living atmosphere and smooth gentle cinema dolly glide: "
                f"{base_prompt[:220]}"
            )
        sid = f"{prefix}_s{idx:02d}"
        reqs.append(
            {
                "id": sid,
                "image_path": str(img_p) if (has_img and not need_s0_here) else "",
                "generate_image": need_s0_here,
                "image_prompt": img_prompt,
                "audio_path": str(aud_p) if (aud_p and Path(aud_p).exists()) else "",
                "lipsync": bool(enable_ls and aud_p and Path(aud_p).exists()),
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
            enable_lipsync=enable_ls,
        )
    except Exception as exc:
        msg = f"Lightning L4 batch GPU animation skipped ({str(exc)[:220]})"
        logger.warning(msg)
        tracker.animation_notes.append(msg)
        return 0

    animated_ok = 0
    for sid, (mp4_p, still_p, eng_label, is_ls) in out_map.items():
        ok, reason = validate_real_video_local(mp4_p, min_width=320, min_dur=1.2)
        if not ok:
            logger.warning("Lightning clip %s failed validation (%s)", sid, reason)
            continue
        it = item_by_id[sid]
        if still_p and still_p.exists():
            it["img_1"] = still_p
        it["asset_1"] = mp4_p
        it["is_vid_1"] = True
        it["is_lipsynced_1"] = bool(is_ls)
        img_still = it.get("img_1")
        if animated_videos_out is not None and img_still and Path(img_still).exists():
            animated_videos_out.append((mp4_p, Path(img_still)))
        animated_ok += 1
        tracker.animated_clips_count += 1
        if is_ls:
            tracker.lipsync_clips_count += 1
        ai_video_budget[0] = max(0, ai_video_budget[0] - 1)
        ls_tag = " + TRUE TAMIL LIP-SYNC" if is_ls else ""
        note_s = f"Animated real live-action{ls_tag} clip #{tracker.animated_clips_count} ({reason}) via {eng_label}!"
        logger.info(note_s)
        tracker.animation_notes.append(note_s)

    return animated_ok
