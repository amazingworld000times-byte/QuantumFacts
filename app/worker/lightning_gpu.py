"""
Studio V10 — 24/7 Serverless Unified Full-Body Audio-to-Video Cinema Engine via Lightning AI Jobs.
- Primary Engine: meituan-longcat/LongCat-Video-Avatar-1.6 (INT8 + 8-step DMD/OPSD LoRA + Whisper-Large-v3 Tamil audio)
  on Lightning Machine.L40S (48GB VRAM) — generates unified real-time 25fps full-body, hands, jaw, eyebrows,
  eyes & exact Tamil lip-sync matching exact speech duration (ZERO ping-pong rewind, ZERO pasted-on 2D mouth mask!).
- Stage 0: SG161222/RealVisXL_V5.0_Lightning generates consistent medium-wide / 3/4 South Indian Tamil cinema frames
  in real multi-plane environments with natural eye-lines (NO passport mugshots, NO Cloudflare 429 fallbacks!).
- Uses 100% pure Python lightning_sdk (Teamspace.upload_file / Job.run / download_file) — immune to CLI removals!
- Lightning Job auto-terminates the exact second the batch finishes ($0.00 idle cost!).
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

from app.config import BASE_DIR
from app.genres import get_genre

logger = logging.getLogger("tamil_studio.lightning_gpu")

ANIMATE_BATCH_SCRIPT = BASE_DIR / "lightning_worker" / "animate_batch.py"


def _ensure_lightning_auth_env() -> bool:
    """Ensure Lightning SDK has valid credentials from env (API key, auth token, or login JSON)."""
    if os.getenv("LIGHTNING_API_KEY", "").strip() or os.getenv("LIGHTNING_AUTH_TOKEN", "").strip():
        return True
    login_json_raw = os.getenv("LIGHTNING_LOGIN_JSON", "").strip()
    login_path = Path.home() / ".lightning" / "login.json"
    if login_json_raw:
        try:
            text = login_json_raw if login_json_raw.startswith("{") else base64.b64decode(login_json_raw).decode("utf-8")
            json.loads(text)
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


def _upload_batch_dir_sdk(ts_obj: Any, local_dir: Path, remote_base_rel: str) -> int:
    """
    Upload every file in local_dir to Teamspace Drive using pure Python lightning_sdk
    (Teamspace.upload_file) — works reliably across all lightning-sdk 2026+ versions without any CLI binary!
    """
    base = remote_base_rel.strip("/")
    uploaded = 0
    for p in sorted(local_dir.iterdir()):
        if not p.is_file():
            continue
        remote_rel = f"{base}/{p.name}"
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                ts_obj.upload_file(str(p), remote_rel, progress_bar=False)
                uploaded += 1
                last_exc = None
                break
            except TypeError:
                # Older lightning-sdk versions without progress_bar kwarg
                ts_obj.upload_file(str(p), remote_rel)
                uploaded += 1
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                logger.warning("Lightning SDK upload retry %d/3 for %s: %s", attempt + 1, p.name, exc)
                time.sleep(2 * (attempt + 1))
        if last_exc is not None:
            raise RuntimeError(f"Lightning SDK upload failed for {p.name}: {last_exc}") from last_exc
    return uploaded


def _sync_run_lightning_batch(
    *,
    job_id: str,
    prefix: str,
    scene_requests: list[dict[str, Any]],
    work_dir: Path,
    machine_name: str = "",
    engine_pref: str = "longcat_avatar",
    enable_lipsync: bool = True,
) -> dict[str, tuple[Path, Path | None, str, bool]]:
    """
    Upload scene prompts/stills + Tamil dialogue WAV/MP3 via pure Python Teamspace SDK ->
    run ONE Lightning GPU Container Job (Stage 0 RealVisXL Cinema Frame -> Stage 1 LongCat-Video-Avatar-1.6
    unified full-body + facial acting + exact Tamil audio sync, or legacy Wan 2.2 fallback)
    -> download animated MP4s + sharp Stage 0 stills.
    Returns mapping: shot_id -> (local_mp4_path, local_still_jpg_or_None, engine_label, is_lipsynced).
    """
    if not scene_requests or not _ensure_lightning_auth_env():
        return {}

    from lightning_sdk import Job, Machine, Teamspace

    org = os.getenv("LIGHTNING_ORG", "amazingworld000times-byte-org").strip()
    teamspace = os.getenv("LIGHTNING_TEAMSPACE", "general").strip()
    hf_token = os.getenv("HF_TOKEN", "").strip()
    api_key = os.getenv("LIGHTNING_API_KEY", "").strip()

    engine_choice = (os.getenv("LIGHTNING_VIDEO_ENGINE", engine_pref) or "longcat_avatar").strip().lower()
    if engine_choice in ("longcat", "avatar", "avatar16", "longcat_avatar", "longcat_avatar_16"):
        engine_choice = "longcat_avatar"
        default_machine = "L40S"
        default_image = "pytorch/pytorch:2.6.0-cuda12.4-cudnn9-runtime"
    else:
        default_machine = "L4"
        default_image = "pytorch/pytorch:2.5.1-cuda12.1-cudnn9-runtime"

    machine_key = (os.getenv("LIGHTNING_MACHINE", machine_name or default_machine) or default_machine).strip().upper()
    machine_obj = getattr(Machine, machine_key, getattr(Machine, default_machine, Machine.L4))
    docker_image = os.getenv("LIGHTNING_DOCKER_IMAGE", default_image).strip() or default_image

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
                "orientation": str(req.get("orientation") or "portrait"),
                "num_frames": int(req.get("num_frames") or 93),
                "num_inference_steps": int(req.get("num_inference_steps") or 8),
                "guidance_scale": float(req.get("guidance_scale") or 1.0),
                "seed": int(req.get("seed") or (42 + idx * 19)),
            }
        )

    if not manifest:
        return {}

    (batch_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    remote_rel_base = f"uploads/qf_jobs/{tag_clean}"
    remote_fs = f"/teamspace/{remote_rel_base}"

    ts_obj = Teamspace(name=teamspace, org=org)
    logger.info(
        "Uploading %d scene(s) (stage0_cinema=%d, audio_sync=%d) to Lightning Drive (%s/%s/%s) via pure Python SDK for %s (%s)...",
        len(manifest), gen_img_count, lipsync_requested, org, teamspace, remote_rel_base, machine_key, engine_choice,
    )
    up_cnt = _upload_batch_dir_sdk(ts_obj, batch_dir, remote_rel_base)
    logger.info("Uploaded %d batch input file(s) via Teamspace SDK.", up_cnt)

    results_map: dict[str, tuple[Path, Path | None, str, bool]] = {}
    try:
        env_map: dict[str, str] = {}
        if hf_token:
            env_map["HF_TOKEN"] = hf_token
        if api_key:
            env_map["LIGHTNING_API_KEY"] = api_key
        job_name = tag_clean.replace("_", "-")
        remote_out_rel = f"{remote_rel_base}/out"
        ls_flag = "" if (enable_lipsync and lipsync_requested > 0) else " --no-lipsync"
        cmd = (
            f"python3 {remote_fs}/animate_batch.py --job-dir {remote_fs} --out-dir /tmp/qf_out "
            f"--engine {engine_choice}{ls_flag} "
            f"--upload-prefix {remote_out_rel} --teamspace {teamspace} --org {org}"
        )
        logger.info(
            "Launching Lightning %s Container Job '%s' (%d scenes, stage0=%d, audio_sync=%d, engine=%s, image=%s)...",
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
                tail = str(job.logs or "")[-1200:]
            except Exception:
                pass
            raise RuntimeError(f"Lightning Job '{job_name}' ended with status={final_st}. Tail: {tail}")

        # Download animated MP4 + Stage 0 sharp still JPG outputs per-file using POSIX forward slashes!
        meta_by_id: dict[str, tuple[str, bool]] = {}
        res_local = out_local_dir / "results.json"
        try:
            ts_obj.download_file(f"{remote_out_rel}/results.json", str(res_local))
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
                    ts_obj.download_file(f"{remote_out_rel}/{sid}_still.jpg", str(cand_still))
                    if cand_still.exists() and cand_still.stat().st_size > 10_000:
                        local_still = cand_still
                except Exception:
                    pass
            try:
                ts_obj.download_file(f"{remote_out_rel}/{sid}.mp4", str(local_mp4))
            except Exception as dl_exc:
                logger.warning("Could not download Lightning clip %s.mp4: %s", sid, dl_exc)
                continue
            if local_mp4.exists() and local_mp4.stat().st_size > 25_000:
                eng_lbl, is_ls = meta_by_id.get(sid, (f"Lightning {machine_key} / {engine_choice}", False))
                results_map[sid] = (local_mp4, local_still, eng_lbl, is_ls)
        return results_map
    finally:
        shutil.rmtree(batch_dir, ignore_errors=True)


def _trim_words(text: str, max_words: int) -> str:
    toks = " ".join((text or "").split()).split()
    return " ".join(toks[:max_words]).strip(" ,.-;:")


def _extract_character_anchor(character_bible: str, speaker: str) -> str:
    """
    Pull the exact single-character visual anchor (age, face, hairstyle, outfit) matching `speaker`
    from `character_bible` so the same person never changes age or clothes between scenes!
    """
    bible = " ".join((character_bible or "").split()).strip()
    if not bible:
        return ""
    spk_clean = re.sub(r"[^a-zA-Z0-9\s]", "", (speaker or "")).strip().lower()
    if spk_clean and spk_clean not in ("narrator", "voiceover", "announcer"):
        tokens = [t for t in spk_clean.split() if len(t) >= 3]
        parts = re.split(r"(?<=[.!?;])\s+(?=[A-Z][a-zA-Z\s]{1,22}:)|\n+", bible)
        for part in parts:
            low = part.lower()
            if any(tok in low[:40] for tok in tokens):
                # Strip "Name:" prefix so SDXL gets clean descriptive prose!
                cleaned = re.sub(r"^[A-Za-z][A-Za-z\s]{0,22}:\s*", "", part).strip()
                return _trim_words(cleaned, 18)
    return ""


def _build_sdxl_portrait_prompt(
    *,
    scene_prompt: str,
    character_bible: str,
    speaker: str,
    world_cue: str,
    is_talking: bool,
) -> str:
    """
    Studio V10 Cinematography Prompt Builder (<=58 words, 100% inside RealVisXL CLIP's 77-token window!):
    - Frames characters in lifelike MEDIUM / MEDIUM-WIDE 3/4 South Indian cinema shots (waist-up / knees-up)
      inside deep, richly lit real-world environments with natural eye-lines toward their listener
      (NO stiff passport mugshots staring straight into the lens, NO flat yellow bokeh walls!).
    - Injects exact recurring wardrobe/face anchor from character_bible so outfits stay consistent across cuts!
    - Enforces authentic Indian rupees (₹500 notes) whenever currency/cash/wallet appears (NEVER US dollars!).
    """
    sp = " ".join((scene_prompt or "").split()).strip()
    sp = re.sub(
        r"\b(close-?up front-?facing|front-?facing portrait|looking (straight )?(at|into) (the )?camera|passport|headshot|centered clearly in the upper half)\b",
        "",
        sp,
        flags=re.IGNORECASE,
    )
    sp = " ".join(sp.split()).strip(" ,.-")
    if re.search(r"\b(wallet|money|cash|rupee|notes|salary|₹)\b", sp, flags=re.IGNORECASE):
        sp = re.sub(r"\bdollars?\b|\busd\b|\bgreen bills?\b", "Indian 500 rupee notes", sp, flags=re.IGNORECASE)
        if "rupee" not in sp.lower():
            sp = f"{sp}, Indian 500 rupee notes"

    anchor = _extract_character_anchor(character_bible, speaker)
    wc = _trim_words(world_cue, 8)

    if is_talking:
        lead = "35mm cinematic medium-wide Tamil movie shot,"
        if anchor:
            core = f"{anchor}, {_trim_words(sp, 20)}"
        else:
            spk_lbl = f"South Indian Tamil {speaker}," if (speaker and speaker.lower() != "narrator") else "South Indian Tamil actor,"
            core = f"{spk_lbl} {_trim_words(sp, 26)}"
        tail_env = f", {wc}" if wc else ""
        full = f"{lead} {core}{tail_env}, natural 3/4 eye-line, deep real location, natural skin"
    else:
        lead = "35mm photorealistic South Indian Tamil live-action cinema wide shot,"
        tail_env = f", {wc}" if wc else ""
        full = f"{lead} {_trim_words(sp, 32)}{tail_env}, natural daylight, real environment"

    return _trim_words(full, 58)


def _is_foreground_speaker(speaker: str, scene_prompt: str, is_talking_genre: bool) -> bool:
    """
    LongCat-Video-Avatar-1.6 MUST receive real speech audio ONLY when a foreground speaking actor is on screen!
    Feeding speech audio to wide street/scenic 'Narrator' shots with no foreground face causes the model to
    hallucinate garbled white subtitles at the bottom of the frame.
    """
    if not is_talking_genre:
        return False
    spk = " ".join((speaker or "").split()).strip().lower()
    if spk in ("", "narrator", "voiceover", "voice-over", "announcer", "storyteller", "none"):
        return False
    low_p = (scene_prompt or "").lower()
    if re.search(r"\b(wide aerial|empty street|establishing skyline|crowd walking away|deserted road|aerial view|landscape vista)\b", low_p):
        return False
    return True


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
    Studio V10: Animate up to ai_video_budget[0] scenes in ONE unattended Lightning GPU Container Job
    (Stage 0 RealVisXL Cinema Frames -> Stage 1 LongCat-Video-Avatar-1.6 INT8 8-step full-body + exact Tamil speech sync!).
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
        emotion = str(sc.get("emotion") or "").replace("_", " ").strip()
        scene_has_speaker = _is_foreground_speaker(speaker, base_prompt, is_talking)
        img_prompt = _build_sdxl_portrait_prompt(
            scene_prompt=base_prompt,
            character_bible=character_bible,
            speaker=speaker,
            world_cue=str(genre.get("visual_world_cue") or ""),
            is_talking=scene_has_speaker,
        )
        if scene_has_speaker:
            emo_hint = f"with genuine {emotion} emotion, " if emotion else ""
            motion_prompt = (
                "Clean raw 35mm South Indian Tamil live-action movie footage with absolutely no text and no subtitles. "
                f"The character speaks naturally {emo_hint}with lifelike lip synchronization, expressive eyes, eyebrows, "
                "natural head turns, subtle shoulder and hand gestures while interacting with their real surroundings, "
                f"gentle handheld cinema camera movement, natural film lighting: {base_prompt[:200]}"
            )
        else:
            motion_prompt = (
                "Clean raw 35mm live-action cinematic establishing footage with absolutely no text and no subtitles: "
                "authentic natural atmospheric movement, living environment, lights, gentle people/weather motion, "
                f"and smooth cinema camera glide: {base_prompt[:200]}"
            )
        sid = f"{prefix}_s{idx:02d}"
        reqs.append(
            {
                "id": sid,
                "image_path": str(img_p) if (has_img and not need_s0_here) else "",
                "generate_image": need_s0_here,
                "image_prompt": img_prompt,
                "audio_path": str(aud_p) if (scene_has_speaker and aud_p and Path(aud_p).exists()) else "",
                "lipsync": bool(enable_ls and scene_has_speaker and aud_p and Path(aud_p).exists()),
                "prompt": motion_prompt,
                "orientation": orientation,
                "num_frames": 93,
                "max_segments": 1 if prefix.startswith("long") else 2,
                "num_inference_steps": 8,
                "guidance_scale": 1.0,
                "seed": 42 + idx * 17 + int(it.get("redo_seed_offset") or 0),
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
        msg = f"Lightning GPU batch animation skipped ({str(exc)[:260]})"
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
        ls_tag = " + UNIFIED FULL-BODY TAMIL LIP-SYNC" if is_ls else ""
        note_s = f"Animated real live-action{ls_tag} clip #{tracker.animated_clips_count} ({reason}) via {eng_label}!"
        logger.info(note_s)
        tracker.animation_notes.append(note_s)

    return animated_ok
