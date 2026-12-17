"""
Studio V11 — Yearlong 100% Free Automatic GPU Container Engine via Kaggle Kernels API (30 Free GPU Hours / Week Forever!).

- Hardware: Dual NVIDIA T4 (2x16GB = 32GB VRAM) — resets EVERY Saturday 00:00 UTC, 1,560 free GPU hours/year forever!
- Zero credit card required — uses KAGGLE_API_TOKEN (KGAT_...) + KAGGLE_USERNAME from GitHub Secrets / .env.
- 100% Headless & Unattended (works 24/7 even with PC switched off):
    1. Packages episode manifest + Tamil audio + optional stills into private Kaggle dataset `{user}/qf-batch-input`.
    2. Pushes `kaggle_worker/animate_kaggle.py` via `kaggle kernels push` (`enable_gpu=true`, `enable_internet=true`).
    3. Polls `kaggle kernels status` cleanly until `complete`.
    4. Downloads rendered MP4s (`Ditto-TalkingHead` PyTorch + `RealVisXL V5.0 Lightning` stills) via `kaggle kernels output`.
- Fast Graceful Cascade: If Kaggle rejects push (e.g. brand-new account 24h cooldown or Friday quota reached),
  returns 0 in <5s so `run_job.py` seamlessly cascades to Lightning AI / HF ZeroGPU without failing!
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from app.config import BASE_DIR
from app.genres import get_genre
from app.worker.lightning_gpu import _build_sdxl_portrait_prompt, _is_foreground_speaker

logger = logging.getLogger("tamil_studio.kaggle_gpu")

KAGGLE_WORKER_SCRIPT = BASE_DIR / "kaggle_worker" / "animate_kaggle.py"
KAGGLE_TPU_WORKER_SCRIPT = BASE_DIR / "kaggle_worker" / "animate_kaggle_tpu.py"
DEFAULT_DATASET_SLUG = "qf-batch-input"
DEFAULT_KERNEL_SLUG = "qf-cinema-worker"
DEFAULT_TPU_KERNEL_SLUG = "qf-tpu-worker"


def _find_kaggle_bin() -> str | None:
    cand_venv = Path(sys.executable).parent / ("kaggle.exe" if os.name == "nt" else "kaggle")
    if cand_venv.exists():
        return str(cand_venv)
    return shutil.which("kaggle")


def _ensure_kaggle_auth_env() -> tuple[bool, str]:
    """Ensure Kaggle CLI credentials exist (KAGGLE_API_TOKEN KGAT_..., access_token file, or kaggle.json)."""
    user = os.getenv("KAGGLE_USERNAME", "").strip()
    tok = os.getenv("KAGGLE_API_TOKEN", "").strip()
    key = os.getenv("KAGGLE_KEY", "").strip()

    kdir = Path.home() / ".kaggle"
    acc_file = kdir / "access_token"
    json_file = kdir / "kaggle.json"

    if tok:
        try:
            kdir.mkdir(parents=True, exist_ok=True)
            acc_file.write_text(tok, encoding="utf-8")
            try:
                os.chmod(acc_file, 0o600)
            except Exception:
                pass
        except Exception:
            pass
    elif key and user and not json_file.exists():
        try:
            kdir.mkdir(parents=True, exist_ok=True)
            json_file.write_text(json.dumps({"username": user, "key": key}), encoding="utf-8")
            try:
                os.chmod(json_file, 0o600)
            except Exception:
                pass
        except Exception:
            pass

    if not user and json_file.exists():
        try:
            user = str(json.loads(json_file.read_text(encoding="utf-8")).get("username") or "").strip()
        except Exception:
            pass

    has_auth = bool(tok or key or acc_file.exists() or json_file.exists())
    return (has_auth and bool(user)), user


def is_kaggle_gpu_configured() -> bool:
    if os.getenv("DISABLE_KAGGLE_GPU", "").strip().lower() in ("1", "true", "yes"):
        return False
    if not KAGGLE_WORKER_SCRIPT.exists():
        return False
    if not _find_kaggle_bin():
        return False
    ok, _ = _ensure_kaggle_auth_env()
    return ok


def _run_kaggle_cli(args: list[str], *, timeout: int = 180) -> subprocess.CompletedProcess:
    kbin = _find_kaggle_bin()
    if not kbin:
        raise RuntimeError("kaggle CLI not installed in Python environment")
    env = dict(os.environ)
    return subprocess.run([kbin, *args], env=env, capture_output=True, text=True, timeout=timeout)


def _upload_batch_dataset(username: str, ds_slug: str, batch_dir: Path, tag: str) -> str:
    """Create or version the private Kaggle input dataset holding manifest.json + audio + stills."""
    ds_ref = f"{username}/{ds_slug}"
    meta = {
        "title": ds_slug,
        "id": ds_ref,
        "licenses": [{"name": "CC0-1.0"}],
    }
    (batch_dir / "dataset-metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    # Try updating existing dataset first (fastest path on repeated runs)
    ver = _run_kaggle_cli(["datasets", "version", "-p", str(batch_dir), "-m", f"batch {tag}", "--dir-mode", "zip"], timeout=240)
    combined = f"{ver.stdout or ''}\n{ver.stderr or ''}".strip()
    if ver.returncode != 0 or "404" in combined or "not found" in combined.lower():
        logger.info("Creating private Kaggle input dataset '%s' for first time...", ds_ref)
        cr = _run_kaggle_cli(["datasets", "create", "-p", str(batch_dir), "--dir-mode", "zip"], timeout=240)
        cr_out = f"{cr.stdout or ''}\n{cr.stderr or ''}".strip()
        if cr.returncode != 0 or "error" in cr_out.lower():
            raise RuntimeError(f"Kaggle dataset upload failed: {cr_out[:260]}")
    elif "error" in combined.lower() and "successfully" not in combined.lower():
        raise RuntimeError(f"Kaggle dataset version failed: {combined[:260]}")

    # Wait briefly for Kaggle backend to finish indexing the new tiny dataset version
    for _ in range(12):
        st = _run_kaggle_cli(["datasets", "status", ds_ref], timeout=30)
        st_txt = (st.stdout or st.stderr or "").strip().lower()
        if "ready" in st_txt:
            break
        time.sleep(3)
    return ds_ref


def _parse_kaggle_seconds(val: Any) -> float:
    """Parse Kaggle quota duration strings like '21600s' or '46482.881.0s' cleanly into seconds."""
    s = str(val or "").strip().rstrip("sS")
    m = re.match(r"^(\d+(?:\.\d+)?)", s)
    return float(m.group(1)) if m else 0.0


def check_kaggle_gpu_quota(min_remaining_sec: float = 300.0) -> tuple[bool, float, str]:
    """
    Pre-flight check against Kaggle's official quota_view() API BEFORE pushing a GPU kernel.
    Prevents 15-minute QUEUED hangs and 'Maximum batch GPU session count of 2 reached' lockups
    whenever the weekly free GPU quota is exhausted!
    """
    ok_auth, _ = _ensure_kaggle_auth_env()
    if not ok_auth:
        return False, 0.0, "Kaggle credentials not configured"
    try:
        from kaggle.api.kaggle_api_extended import KaggleApi

        api = KaggleApi()
        api.authenticate()
        raw = api.quota_view()
        if isinstance(raw, dict):
            data = raw
        else:
            raw_txt = raw if isinstance(raw, str) else str(raw)
            data = json.loads(raw_txt)
        gq = data.get("gpuQuota") or {}
        used_s = _parse_kaggle_seconds(gq.get("timeUsed"))
        allowed_s = _parse_kaggle_seconds(gq.get("totalTimeAllowed"))
        refresh = str(data.get("quotaRefreshTime") or "Saturday 00:00 UTC")
        if allowed_s > 0:
            rem_s = max(0.0, allowed_s - used_s)
            if rem_s < min_remaining_sec:
                return (
                    False,
                    rem_s,
                    f"Kaggle weekly GPU quota exhausted ({used_s/3600:.1f}h / {allowed_s/3600:.1f}h used; resets {refresh})",
                )
            return True, rem_s, f"Kaggle GPU quota ok ({rem_s/3600:.2f}h remaining; resets {refresh})"
    except Exception as exc:
        logger.debug("Kaggle quota_view check skipped (%s)", exc)
    return True, 3600.0, "Kaggle quota check unavailable; proceeding"


def _sync_run_kaggle_batch(
    *,
    job_id: str,
    prefix: str,
    scene_requests: list[dict[str, Any]],
    work_dir: Path,
    enable_lipsync: bool = True,
) -> dict[str, tuple[Path, Path | None, str, bool]]:
    """
    Upload manifest + audio to private Kaggle dataset -> push headless Dual-T4 GPU kernel ->
    poll status -> download rendered MP4s & Stage 0 stills.
    Returns mapping: shot_id -> (local_mp4_path, local_still_jpg_or_None, engine_label, is_lipsynced).
    """
    ok_auth, username = _ensure_kaggle_auth_env()
    if not scene_requests or not ok_auth:
        return {}

    quota_ok, rem_sec, quota_msg = check_kaggle_gpu_quota()
    if not quota_ok:
        raise RuntimeError(quota_msg)
    logger.info("%s", quota_msg)

    ds_slug = os.getenv("KAGGLE_DATASET_SLUG", DEFAULT_DATASET_SLUG).strip() or DEFAULT_DATASET_SLUG
    krn_slug = os.getenv("KAGGLE_KERNEL_SLUG", DEFAULT_KERNEL_SLUG).strip() or DEFAULT_KERNEL_SLUG
    kernel_ref = f"{username}/{krn_slug}"

    tag_clean = re.sub(r"[^a-z0-9_]", "", f"{prefix}_{job_id[-8:]}_{int(time.time()) % 10000}".lower())
    ds_stage_dir = work_dir / f"_kg_ds_{tag_clean}"
    krn_stage_dir = work_dir / f"_kg_krn_{tag_clean}"
    out_local_dir = work_dir / f"kaggle_out_{prefix}"
    ds_stage_dir.mkdir(parents=True, exist_ok=True)
    krn_stage_dir.mkdir(parents=True, exist_ok=True)
    out_local_dir.mkdir(parents=True, exist_ok=True)

    manifest_items: list[dict[str, Any]] = []
    gen_img_count = 0
    ls_count = 0
    try:
        for req in scene_requests:
            sid = str(req["id"])
            gen_img = bool(req.get("generate_image", False))
            img_name = ""
            src_img = Path(req["image_path"]) if req.get("image_path") else None
            if not gen_img and src_img and src_img.exists():
                img_name = f"{sid}_in{src_img.suffix or '.jpg'}"
                shutil.copy2(src_img, ds_stage_dir / img_name)
            else:
                gen_img = True
                gen_img_count += 1

            aud_name = ""
            src_aud = Path(req["audio_path"]) if req.get("audio_path") else None
            if src_aud and src_aud.exists():
                aud_name = f"{sid}_aud{src_aud.suffix or '.mp3'}"
                shutil.copy2(src_aud, ds_stage_dir / aud_name)

            want_ls = bool(enable_lipsync and req.get("lipsync", True) and bool(aud_name))
            if want_ls:
                ls_count += 1

            manifest_items.append(
                {
                    "id": sid,
                    "generate_image": gen_img,
                    "image": img_name,
                    "image_prompt": str(req.get("image_prompt") or req.get("prompt") or ""),
                    "audio": aud_name,
                    "lipsync": want_ls,
                    "emotion": str(req.get("emotion") or "neutral"),
                    "prompt": str(req.get("prompt") or ""),
                    "orientation": str(req.get("orientation") or "vertical"),
                    "seed": int(req.get("seed") or 42),
                    "max_audio_sec": float(req.get("max_audio_sec") or (12.0 if prefix.startswith("long") else 10.5)),
                    "wan_frames": int(req.get("wan_frames") or 65),
                }
            )

        if not manifest_items:
            return {}

        (ds_stage_dir / "manifest.json").write_text(
            json.dumps({"job_id": job_id, "prefix": prefix, "tag": tag_clean, "items": manifest_items}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        logger.info(
            "Uploading Kaggle Dual-T4 batch (%d scenes, stage0=%d, lipsync=%d) to %s/%s...",
            len(manifest_items), gen_img_count, ls_count, username, ds_slug,
        )
        ds_ref = _upload_batch_dataset(username, ds_slug, ds_stage_dir, tag_clean)

        # Stage kernel script + metadata (enable_gpu=true -> Dual NVIDIA T4, enable_internet=true -> HF weights)
        shutil.copy2(KAGGLE_WORKER_SCRIPT, krn_stage_dir / "animate_kaggle.py")
        k_meta = {
            "id": kernel_ref,
            "title": krn_slug,
            "code_file": "animate_kaggle.py",
            "language": "python",
            "kernel_type": "script",
            "is_private": "true",
            "enable_gpu": "true",
            "enable_tpu": "false",
            "enable_internet": "true",
            "dataset_sources": [ds_ref],
            "competition_sources": [],
            "kernel_sources": [],
            "model_sources": [],
        }
        (krn_stage_dir / "kernel-metadata.json").write_text(json.dumps(k_meta, indent=2), encoding="utf-8")

        push = _run_kaggle_cli(["kernels", "push", "-p", str(krn_stage_dir)], timeout=90)
        push_txt = f"{push.stdout or ''}\n{push.stderr or ''}".strip()
        if push.returncode != 0 or "push error" in push_txt.lower() or "too new" in push_txt.lower():
            raise RuntimeError(f"Kaggle kernel push rejected: {push_txt[:260]}")

        logger.info("Kaggle Dual-T4 GPU kernel '%s' launched (%s)...", kernel_ref, push_txt.splitlines()[0][:120])

        # Poll status cleanly (max 50 minutes total incl. queue, max 15 minutes stuck in QUEUED!)
        t0 = time.time()
        last_st = ""
        final_low = ""
        consec_err = 0
        saw_running = False
        time.sleep(10)
        while time.time() - t0 < 3000:
            st = _run_kaggle_cli(["kernels", "status", kernel_ref], timeout=45)
            st_txt = (st.stdout or st.stderr or "").strip()
            low = st_txt.lower()
            if st.returncode != 0 and "status" not in low:
                consec_err += 1
                if consec_err >= 8:
                    raise RuntimeError(f"Kaggle status poll failed repeatedly: {st_txt[:220]}")
                time.sleep(10)
                continue
            consec_err = 0
            if st_txt != last_st:
                logger.info("Kaggle kernel '%s' (%.0fs): %s", kernel_ref, time.time() - t0, st_txt[:160])
                last_st = st_txt
            final_low = low
            if "running" in low:
                saw_running = True
            if "complete" in low or "error" in low or "cancel" in low:
                break
            if not saw_running and "queued" in low and (time.time() - t0) > 900:
                # Auto-clean stuck queued kernel so zombie sessions NEVER pile up and hit the 2-session limit!
                try:
                    _run_kaggle_cli(["kernels", "delete", kernel_ref, "--yes"], timeout=45)
                except Exception:
                    pass
                raise RuntimeError(f"Kaggle kernel stayed QUEUED >15 min ({st_txt[:120]}) — cleared stuck queue slot")
            time.sleep(12)

        if "complete" not in final_low:
            # Pull log tail if available for clean diagnostics
            _run_kaggle_cli(["kernels", "output", kernel_ref, "-p", str(out_local_dir)], timeout=120)
            log_tail = ""
            for lf in out_local_dir.glob("*.log"):
                log_tail = lf.read_text(encoding="utf-8", errors="ignore")[-900:]
            raise RuntimeError(f"Kaggle kernel ended non-complete ({last_st}). Tail: {log_tail}")

        dl = _run_kaggle_cli(["kernels", "output", kernel_ref, "-p", str(out_local_dir)], timeout=300)
        if dl.returncode != 0:
            raise RuntimeError(f"Kaggle output download failed: {(dl.stderr or dl.stdout or '')[:240]}")

        meta_by_id: dict[str, tuple[str, bool]] = {}
        res_json = out_local_dir / "results.json"
        if res_json.exists():
            try:
                for row in json.loads(res_json.read_text(encoding="utf-8")):
                    if row.get("ok"):
                        meta_by_id[str(row["id"])] = (
                            str(row.get("engine") or "Kaggle Dual-T4 / Ditto-TalkingHead"),
                            bool(row.get("lipsynced", False)),
                        )
            except Exception:
                pass

        results_map: dict[str, tuple[Path, Path | None, str, bool]] = {}
        for item in manifest_items:
            sid = str(item["id"])
            local_mp4 = out_local_dir / f"{sid}.mp4"
            cand_still = out_local_dir / f"{sid}_still.jpg"
            local_still = cand_still if (cand_still.exists() and cand_still.stat().st_size > 10_000) else None
            if local_mp4.exists() and local_mp4.stat().st_size > 25_000:
                eng_lbl, is_ls = meta_by_id.get(sid, ("Kaggle Dual-T4 / Ditto-TalkingHead", False))
                results_map[sid] = (local_mp4, local_still, eng_lbl, is_ls)
        logger.info("Kaggle Dual-T4 downloaded %d/%d animated clip(s) in %.1fs ($0.00 cost!).", len(results_map), len(manifest_items), time.time() - t0)
        return results_map
    finally:
        shutil.rmtree(ds_stage_dir, ignore_errors=True)
        shutil.rmtree(krn_stage_dir, ignore_errors=True)


async def animate_scenes_batch_kaggle(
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
    Studio V11: Animate up to ai_video_budget[0] scenes in ONE headless Kaggle Dual-T4 GPU Job (30 Free GPU hrs/week!).
    Updates each item['img_1'], item['asset_1'], item['is_vid_1'], item['is_lipsynced_1'] in-place.
    """
    if not is_kaggle_gpu_configured() or ai_video_budget[0] <= 0:
        return 0

    from app.worker.visual_engine import validate_real_video_local

    genre = get_genre(config.get("content_mode", "how_machines_build_3d"))
    is_talking = genre["pipeline_kind"] in ("comedy_skit", "story_drama")
    enable_ls = bool(is_talking)
    # Studio V12: Prefer crisp Cloudflare FLUX-2-Klein-4B keyframes when already generated (far better hands & faces
    # than 5-step SDXL!), falling back to 8-step RealVisXL on Kaggle GPU only if no clean FLUX image exists!
    use_stage0 = bool(getattr(tracker, "cf_exhausted", False))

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
        need_s0_here = bool(use_stage0 or not has_img)
        idx = int(it["idx"])
        sc = it["sc"]
        aud_p = it.get("audio")
        base_prompt = str(sc.get("visual_prompt_1") or sc.get("comic_prompt_1") or sc.get("visual_prompt") or "")
        speaker = str(sc.get("speaker") or "")
        emotion = str(sc.get("emotion") or "neutral").replace("_", " ").strip()
        scene_has_speaker = _is_foreground_speaker(speaker, base_prompt, is_talking)
        img_prompt = _build_sdxl_portrait_prompt(
            scene_prompt=base_prompt,
            character_bible=character_bible,
            speaker=speaker,
            world_cue=str(genre.get("visual_world_cue") or ""),
            is_talking=scene_has_speaker,
        )
        if scene_has_speaker:
            img_prompt = (
                f"Single foreground speaking actor ({speaker}), chest-up medium 3/4 35mm cinema shot, "
                f"natural relaxed shoulders and hands, soft bokeh courtroom/room background, NO competing second face: {img_prompt}"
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
                "emotion": emotion or "neutral",
                "prompt": base_prompt[:240],
                "orientation": orientation,
                "seed": 42 + idx * 17 + int(it.get("redo_seed_offset") or 0),
                "max_audio_sec": 12.0 if prefix.startswith("long") else 10.5,
                "wan_frames": 65,
            }
        )
        item_by_id[sid] = it

    if not reqs:
        return 0

    try:
        out_map = await asyncio.to_thread(
            _sync_run_kaggle_batch,
            job_id=job_id,
            prefix=prefix,
            scene_requests=reqs,
            work_dir=work_dir,
            enable_lipsync=enable_ls,
        )
    except Exception as exc:
        msg = f"Kaggle Dual-T4 GPU batch skipped ({str(exc)[:260]})"
        logger.warning(msg)
        tracker.animation_notes.append(msg)
        return 0

    animated_ok = 0
    for sid, (mp4_p, still_p, eng_label, is_ls) in out_map.items():
        ok, reason = validate_real_video_local(mp4_p, min_width=320, min_dur=1.2)
        if not ok:
            logger.warning("Kaggle clip %s failed validation (%s)", sid, reason)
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
        ls_tag = " + REAL-TIME TAMIL LIP-SYNC" if is_ls else ""
        note_s = f"Animated real live-action{ls_tag} clip #{tracker.animated_clips_count} ({reason}) via {eng_label} ($0.00)!"
        logger.info(note_s)
        tracker.animation_notes.append(note_s)

    return animated_ok


def is_kaggle_tpu_configured() -> bool:
    ok_auth, _ = _ensure_kaggle_auth_env()
    return bool(ok_auth and _find_kaggle_bin() and KAGGLE_TPU_WORKER_SCRIPT.exists())


def check_kaggle_tpu_quota(min_remaining_sec: float = 300.0) -> tuple[bool, float, str]:
    """Pre-flight check against Kaggle's tpuQuota (20.0 FREE hours/week TPU v5e-8 resetting every Saturday!)."""
    ok_auth, _ = _ensure_kaggle_auth_env()
    if not ok_auth:
        return False, 0.0, "Kaggle credentials not configured"
    try:
        from kaggle.api.kaggle_api_extended import KaggleApi

        api = KaggleApi()
        api.authenticate()
        raw = api.quota_view()
        data = raw if isinstance(raw, dict) else json.loads(raw if isinstance(raw, str) else str(raw))
        tq = data.get("tpuQuota") or {}
        used_s = _parse_kaggle_seconds(tq.get("timeUsed"))
        allowed_s = _parse_kaggle_seconds(tq.get("totalTimeAllowed"))
        refresh = str(data.get("quotaRefreshTime") or "Saturday 00:00 UTC")
        if allowed_s > 0:
            rem_s = max(0.0, allowed_s - used_s)
            if rem_s < min_remaining_sec:
                return (
                    False,
                    rem_s,
                    f"Kaggle weekly TPU quota exhausted ({used_s/3600:.1f}h / {allowed_s/3600:.1f}h used; resets {refresh})",
                )
            return True, rem_s, f"Kaggle TPU v5e-8 quota ok ({rem_s/3600:.2f}h remaining; resets {refresh})"
    except Exception as exc:
        logger.debug("Kaggle TPU quota_view check skipped (%s)", exc)
    return True, 3600.0, "Kaggle TPU quota check unavailable; proceeding"


def _sync_run_kaggle_tpu_batch(
    *,
    job_id: str,
    prefix: str,
    scene_requests: list[dict[str, Any]],
    work_dir: Path,
) -> dict[str, tuple[Path, Path | None, str]]:
    """
    Studio V14 Tier-2 Yearlong Free Accelerator: Kaggle TPU v5e-8 (20 FREE hrs/week!).
    Uploads crisp keyframes to `{user}/qf-batch-input`, pushes `animate_kaggle_tpu.py` with
    `--accelerator TpuV5E8` (`LTX-Video-0.9.5` native bfloat16), polls cleanly, and downloads animated MP4s.
    """
    ok_auth, username = _ensure_kaggle_auth_env()
    if not scene_requests or not ok_auth:
        return {}

    quota_ok, _, quota_msg = check_kaggle_tpu_quota()
    if not quota_ok:
        raise RuntimeError(quota_msg)
    logger.info("%s", quota_msg)

    ds_slug = os.getenv("KAGGLE_DATASET_SLUG", DEFAULT_DATASET_SLUG).strip() or DEFAULT_DATASET_SLUG
    tpu_slug = os.getenv("KAGGLE_TPU_KERNEL_SLUG", DEFAULT_TPU_KERNEL_SLUG).strip() or DEFAULT_TPU_KERNEL_SLUG
    kernel_ref = f"{username}/{tpu_slug}"

    tag_clean = re.sub(r"[^a-z0-9_]", "", f"tpu_{prefix}_{job_id[-8:]}_{int(time.time()) % 10000}".lower())
    ds_stage_dir = work_dir / f"_kgtpu_ds_{tag_clean}"
    krn_stage_dir = work_dir / f"_kgtpu_krn_{tag_clean}"
    out_local_dir = work_dir / f"kaggle_tpu_out_{prefix}"
    ds_stage_dir.mkdir(parents=True, exist_ok=True)
    krn_stage_dir.mkdir(parents=True, exist_ok=True)
    out_local_dir.mkdir(parents=True, exist_ok=True)

    manifest_items: list[dict[str, Any]] = []
    try:
        for req in scene_requests:
            sid = str(req["id"])
            src_img = Path(req["image_path"]) if req.get("image_path") else None
            if not src_img or not src_img.exists():
                continue
            img_name = f"{sid}_in{src_img.suffix or '.jpg'}"
            shutil.copy2(src_img, ds_stage_dir / img_name)
            manifest_items.append(
                {
                    "id": sid,
                    "image": img_name,
                    "prompt": str(req.get("prompt") or ""),
                    "orientation": str(req.get("orientation") or "vertical"),
                    "seed": int(req.get("seed") or 42),
                }
            )

        if not manifest_items:
            return {}

        (ds_stage_dir / "manifest.json").write_text(
            json.dumps(
                {"job_id": job_id, "prefix": prefix, "tag": tag_clean, "ltx_frames": 73, "ltx_steps": 24, "items": manifest_items},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        logger.info("Uploading Kaggle TPU v5e-8 batch (%d scenes) to %s/%s...", len(manifest_items), username, ds_slug)
        ds_ref = _upload_batch_dataset(username, ds_slug, ds_stage_dir, tag_clean)

        shutil.copy2(KAGGLE_TPU_WORKER_SCRIPT, krn_stage_dir / "animate_kaggle_tpu.py")
        k_meta = {
            "id": kernel_ref,
            "title": tpu_slug,
            "code_file": "animate_kaggle_tpu.py",
            "language": "python",
            "kernel_type": "script",
            "is_private": "true",
            "enable_gpu": "false",
            "enable_tpu": "true",
            "machine_shape": "TpuV5E8",
            "enable_internet": "true",
            "dataset_sources": [ds_ref],
            "competition_sources": [],
            "kernel_sources": [],
            "model_sources": [],
        }
        (krn_stage_dir / "kernel-metadata.json").write_text(json.dumps(k_meta, indent=2), encoding="utf-8")

        push = _run_kaggle_cli(["kernels", "push", "-p", str(krn_stage_dir), "--accelerator", "TpuV5E8"], timeout=90)
        push_txt = f"{push.stdout or ''}\n{push.stderr or ''}".strip()
        if push.returncode != 0 or "push error" in push_txt.lower() or "too new" in push_txt.lower():
            raise RuntimeError(f"Kaggle TPU kernel push rejected: {push_txt[:260]}")

        logger.info("Kaggle TPU v5e-8 kernel '%s' launched (%s)...", kernel_ref, push_txt.splitlines()[0][:120])

        t0 = time.time()
        last_st = ""
        final_low = ""
        consec_err = 0
        saw_running = False
        time.sleep(10)
        while time.time() - t0 < 2700:
            st = _run_kaggle_cli(["kernels", "status", kernel_ref], timeout=45)
            st_txt = (st.stdout or st.stderr or "").strip()
            low = st_txt.lower()
            if st.returncode != 0 and "status" not in low:
                consec_err += 1
                if consec_err >= 8:
                    raise RuntimeError(f"Kaggle TPU status poll failed: {st_txt[:220]}")
                time.sleep(10)
                continue
            consec_err = 0
            if st_txt != last_st:
                logger.info("Kaggle TPU '%s' (%.0fs): %s", kernel_ref, time.time() - t0, st_txt[:160])
                last_st = st_txt
            final_low = low
            if "running" in low:
                saw_running = True
            if "complete" in low or "error" in low or "cancel" in low:
                break
            if not saw_running and "queued" in low and (time.time() - t0) > 720:
                try:
                    _run_kaggle_cli(["kernels", "delete", kernel_ref, "--yes"], timeout=45)
                except Exception:
                    pass
                raise RuntimeError(f"Kaggle TPU stayed QUEUED >12 min ({st_txt[:120]}) — cleared queue slot")
            time.sleep(12)

        if "complete" not in final_low:
            _run_kaggle_cli(["kernels", "output", kernel_ref, "-p", str(out_local_dir)], timeout=120)
            log_tail = ""
            for lf in out_local_dir.glob("*.log"):
                log_tail = lf.read_text(encoding="utf-8", errors="ignore")[-900:]
            raise RuntimeError(f"Kaggle TPU ended non-complete ({last_st}). Tail: {log_tail}")

        dl = _run_kaggle_cli(["kernels", "output", kernel_ref, "-p", str(out_local_dir)], timeout=300)
        if dl.returncode != 0:
            raise RuntimeError(f"Kaggle TPU output download failed: {(dl.stderr or dl.stdout or '')[:240]}")

        meta_by_id: dict[str, tuple[str, bool]] = {}
        res_json = out_local_dir / "results.json"
        if res_json.exists():
            try:
                for row in json.loads(res_json.read_text(encoding="utf-8")):
                    if row.get("ok"):
                        meta_by_id[str(row["id"])] = (
                            str(row.get("engine") or "Kaggle TPU v5e-8 / LTX-Video"),
                            bool(row.get("full_body_tpu", False)),
                        )
            except Exception:
                pass

        results_map: dict[str, tuple[Path, Path | None, str]] = {}
        for item in manifest_items:
            sid = str(item["id"])
            local_mp4 = out_local_dir / f"{sid}.mp4"
            cand_still = out_local_dir / f"{sid}_still.jpg"
            local_still = cand_still if (cand_still.exists() and cand_still.stat().st_size > 10_000) else None
            eng_lbl, is_real_tpu = meta_by_id.get(sid, ("Kaggle TPU v5e-8 / LTX-Video", True))
            if is_real_tpu and local_mp4.exists() and local_mp4.stat().st_size > 25_000:
                results_map[sid] = (local_mp4, local_still, eng_lbl)
        logger.info("Kaggle TPU v5e-8 downloaded %d/%d real LTX-Video clip(s) in %.1fs ($0.00!).", len(results_map), len(manifest_items), time.time() - t0)
        return results_map
    finally:
        shutil.rmtree(ds_stage_dir, ignore_errors=True)
        shutil.rmtree(krn_stage_dir, ignore_errors=True)


async def animate_scenes_batch_kaggle_tpu(
    *,
    job_id: str,
    prefix: str,
    active_items: list[dict[str, Any]],
    work_dir: Path,
    tracker: Any,
    ai_video_budget: list[int],
    orientation: str,
    animated_videos_out: list[tuple[Path, Path]] | None = None,
) -> int:
    """Animate up to ai_video_budget[0] scenes via free Kaggle TPU v5e-8 (20h/wk, LTX-Video-0.9.5 bf16)."""
    if not is_kaggle_tpu_configured() or ai_video_budget[0] <= 0:
        return 0

    from app.worker.visual_engine import validate_real_video_local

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
        sid = f"{prefix}_tpu_s{idx:02d}"
        reqs.append(
            {
                "id": sid,
                "image_path": str(img_p),
                "prompt": base_prompt[:240],
                "orientation": orientation,
                "seed": 42 + idx * 17 + int(it.get("redo_seed_offset") or 0),
            }
        )
        item_by_id[sid] = it

    if not reqs:
        return 0

    try:
        out_map = await asyncio.to_thread(
            _sync_run_kaggle_tpu_batch,
            job_id=job_id,
            prefix=prefix,
            scene_requests=reqs,
            work_dir=work_dir,
        )
    except Exception as exc:
        msg = f"Kaggle TPU v5e-8 batch skipped ({str(exc)[:260]})"
        logger.warning(msg)
        tracker.animation_notes.append(msg)
        return 0

    animated_ok = 0
    for sid, (mp4_p, still_p, eng_label) in out_map.items():
        ok, reason = validate_real_video_local(mp4_p, min_width=320, min_dur=1.2)
        if not ok:
            logger.warning("Kaggle TPU clip %s failed validation (%s)", sid, reason)
            continue
        it = item_by_id[sid]
        if still_p and still_p.exists():
            it["img_1"] = still_p
        it["asset_1"] = mp4_p
        it["is_vid_1"] = True
        it["is_lipsynced_1"] = False
        img_still = it.get("img_1")
        if animated_videos_out is not None and img_still and Path(img_still).exists():
            animated_videos_out.append((mp4_p, Path(img_still)))
        animated_ok += 1
        tracker.animated_clips_count += 1
        ai_video_budget[0] = max(0, ai_video_budget[0] - 1)
        note_s = f"Animated real 3D/cinema clip #{tracker.animated_clips_count} ({reason}) via {eng_label} ($0.00)!"
        logger.info(note_s)
        tracker.animation_notes.append(note_s)

    return animated_ok
