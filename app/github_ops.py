from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx

from app.config import BASE_DIR, env


def _run_git(args: list[str], cwd: Path = BASE_DIR) -> tuple[int, str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=60,
    )
    out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
    return proc.returncode, out.strip()


def get_git_status(branch: str | None = None) -> dict[str, Any]:
    target_branch = branch or env.GITHUB_BRANCH or "main"
    if not (BASE_DIR / ".git").exists():
        return {
            "is_git_repo": False,
            "branch": target_branch,
            "commit": "not-a-git-repo",
            "commit_message": "Initialize git & push to GitHub to enable remote pull.",
            "behind_count": 0,
            "dirty": False,
        }

    _, cur_branch = _run_git(["rev-parse", "--abbrev-ref", "HEAD"])
    _, cur_commit = _run_git(["rev-parse", "--short", "HEAD"])
    _, cur_msg = _run_git(["log", "-1", "--pretty=%s (%cr)"])
    _, porcelain = _run_git(["status", "--porcelain"])

    behind = 0
    fetch_rc, _ = _run_git(["fetch", "origin", target_branch])
    if fetch_rc == 0:
        rc, cnt = _run_git(["rev-list", "--count", f"HEAD..origin/{target_branch}"])
        if rc == 0 and cnt.isdigit():
            behind = int(cnt)

    return {
        "is_git_repo": True,
        "branch": cur_branch or target_branch,
        "commit": cur_commit,
        "commit_message": cur_msg,
        "behind_count": behind,
        "dirty": bool(porcelain.strip()),
    }


def pull_latest_from_github(branch: str | None = None, restart_service: bool = True) -> dict[str, Any]:
    target_branch = branch or env.GITHUB_BRANCH or "main"
    if not (BASE_DIR / ".git").exists():
        return {"ok": False, "output": "Current directory is not a Git repository."}

    logs: list[str] = []
    rc, out = _run_git(["fetch", "origin", target_branch])
    logs.append(f"$ git fetch origin {target_branch}\n{out}")
    if rc != 0:
        return {"ok": False, "output": "\n\n".join(logs)}

    rc, out = _run_git(["pull", "--ff-only", "origin", target_branch])
    logs.append(f"$ git pull --ff-only origin {target_branch}\n{out}")
    if rc != 0:
        return {"ok": False, "output": "\n\n".join(logs)}

    # Refresh lightweight dashboard dependencies if requirements file changed
    req_file = BASE_DIR / "requirements-dashboard.txt"
    if req_file.exists():
        pip_proc = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "-r", str(req_file)],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=180,
        )
        logs.append(f"$ pip install -r requirements-dashboard.txt (rc={pip_proc.returncode})\n{pip_proc.stdout}{pip_proc.stderr}".strip())

    restarted = False
    if restart_service and os.name == "posix":
        # Detached delayed restart so HTTP response finishes cleanly first
        service = env.SYSTEMD_SERVICE
        try:
            subprocess.Popen(
                ["bash", "-c", f"sleep 2 && sudo -n systemctl restart {service}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            restarted = True
            logs.append(f"Scheduled systemd service restart for '{service}' in 2 seconds.")
        except Exception as exc:
            logs.append(f"Auto-restart skipped ({exc}). Restart manually if needed.")

    return {
        "ok": True,
        "restarted": restarted,
        "status": get_git_status(target_branch),
        "output": "\n\n".join(logs),
    }


async def trigger_github_actions_render(
    *,
    owner: str,
    repo: str,
    branch: str,
    workflow_file: str,
    job_payload: dict[str, Any],
) -> dict[str, Any]:
    if not env.GITHUB_TOKEN:
        raise RuntimeError("GITHUB_TOKEN is missing in .env on the GCP VM.")
    if not owner or not repo:
        raise RuntimeError("GitHub owner and repo must be configured in Settings or .env.")

    url = f"https://api.github.com/repos/{owner}/{repo}/actions/workflows/{workflow_file}/dispatches"
    headers = {
        "Authorization": f"Bearer {env.GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    # Pass non-secret job configuration to GitHub Actions; all API keys stay strictly in GitHub Secrets!
    body = {
        "ref": branch or "main",
        "inputs": {
            "job_id": str(job_payload["job_id"]),
            "video_mode": str(job_payload["video_mode"]),
            "anchor_id": str(job_payload["anchor_id"]),
            "dry_run": "true" if job_payload.get("dry_run") else "false",
            "custom_topic": str(job_payload.get("custom_topic", ""))[:200],
            "config_json": json.dumps(job_payload["runtime_config"], ensure_ascii=False),
        },
    }

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(url, headers=headers, json=body)
        if resp.status_code not in (200, 201, 204):
            raise RuntimeError(f"GitHub Actions dispatch failed ({resp.status_code}): {resp.text}")

    actions_url = f"https://github.com/{owner}/{repo}/actions/workflows/{workflow_file}"
    return {"dispatched": True, "actions_url": actions_url}


def sync_github_actions_secret(
    *,
    secret_name: str,
    secret_value: str,
    owner: str | None = None,
    repo: str | None = None,
) -> dict[str, Any]:
    """
    Encrypt and update a GitHub Actions repository secret (e.g. YOUTUBE_TOKEN_JSON)
    automatically right after OAuth reconnect so zero manual GitHub Secret copy-paste is needed!
    """
    gh_token = env.GITHUB_TOKEN
    target_owner = owner or env.GITHUB_OWNER
    target_repo = repo or env.GITHUB_REPO
    if not gh_token or not target_owner or not target_repo:
        return {"ok": False, "detail": "GITHUB_TOKEN / GITHUB_OWNER / GITHUB_REPO not configured."}

    try:
        from nacl import encoding as nacl_encoding, public as nacl_public
    except Exception as exc:
        return {"ok": False, "detail": f"PyNaCl not installed ({exc})."}

    headers = {
        "Authorization": f"Bearer {gh_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    base_url = f"https://api.github.com/repos/{target_owner}/{target_repo}/actions/secrets"
    try:
        with httpx.Client(timeout=20.0) as client:
            pk_resp = client.get(f"{base_url}/public-key", headers=headers)
            if pk_resp.status_code != 200:
                return {"ok": False, "detail": f"Public key HTTP {pk_resp.status_code}: {pk_resp.text[:160]}"}
            pk_data = pk_resp.json()
            pub_key = nacl_public.PublicKey(pk_data["key"].encode("utf-8"), nacl_encoding.Base64Encoder())
            encrypted = base64.b64encode(nacl_public.SealedBox(pub_key).encrypt(secret_value.encode("utf-8"))).decode("utf-8")

            put_resp = client.put(
                f"{base_url}/{secret_name}",
                headers=headers,
                json={"encrypted_value": encrypted, "key_id": pk_data["key_id"]},
            )
            if put_resp.status_code not in (201, 204):
                return {"ok": False, "detail": f"Secret PUT HTTP {put_resp.status_code}: {put_resp.text[:160]}"}
            return {"ok": True, "detail": f"Synced {secret_name} to {target_owner}/{target_repo} GitHub Actions Secrets!"}
    except Exception as exc:
        return {"ok": False, "detail": str(exc)}
