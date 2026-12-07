"""One-click local YouTube OAuth helper for QuantumFacts.
Uses your ALREADY-REGISTERED http://localhost:8000/oauth/youtube/callback URI,
reads YOUTUBE_CLIENT_ID & YOUTUBE_CLIENT_SECRET automatically from .env,
and auto-syncs the fresh token to local .env + GitHub Actions Secrets + live GCP VM Dashboard!
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

import httpx
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

from app.config import env
from app.github_ops import sync_github_actions_secret

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]
REDIRECT_URI = "http://localhost:8000/oauth/youtube/callback"


def _extract_code(user_input: str) -> str:
    raw = user_input.strip()
    if "code=" in raw:
        parsed = urlparse(raw)
        params = parse_qs(parsed.query)
        if "code" in params:
            return params["code"][0]
    return raw


def _update_local_env_token(token_json: str) -> bool:
    env_path = ROOT_DIR / ".env"
    if not env_path.exists():
        return False
    text = env_path.read_text(encoding="utf-8")
    new_line = f"YOUTUBE_TOKEN_JSON={token_json}"
    if re.search(r"^YOUTUBE_TOKEN_JSON=.*$", text, flags=re.MULTILINE):
        updated = re.sub(r"^YOUTUBE_TOKEN_JSON=.*$", lambda _m: new_line, text, flags=re.MULTILINE)
    else:
        updated = text.rstrip("\n") + "\n" + new_line + "\n"
    env_path.write_text(updated, encoding="utf-8")
    return True


def main() -> None:
    print("=== QuantumFacts 1-Click YouTube OAuth Token Refresher & Auto-Sync ===\n")
    client_id = (env.YOUTUBE_CLIENT_ID or "").strip() or input("Paste YOUTUBE_CLIENT_ID     : ").strip()
    client_secret = (env.YOUTUBE_CLIENT_SECRET or "").strip() or input("Paste YOUTUBE_CLIENT_SECRET : ").strip()
    if not client_id or not client_secret:
        print("Error: Both Client ID and Client Secret are required.")
        sys.exit(1)

    print("Loaded YOUTUBE_CLIENT_ID & YOUTUBE_CLIENT_SECRET automatically from .env!")
    client_config = {
        "web": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [REDIRECT_URI],
        }
    }

    flow = Flow.from_client_config(client_config, scopes=SCOPES, redirect_uri=REDIRECT_URI)
    auth_url, _state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )

    auth_code_holder: dict[str, str] = {}

    class CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path != "/oauth/youtube/callback":
                self.send_response(404)
                self.end_headers()
                return
            params = parse_qs(parsed.query)
            if "error" in params:
                auth_code_holder["error"] = params["error"][0]
                msg = f"OAuth Error: {auth_code_holder['error']}. Check PowerShell."
            elif "code" in params:
                auth_code_holder["code"] = params["code"][0]
                msg = "YouTube Connected & Syncing to GCP VM + GitHub Secrets! You can close this tab."
            else:
                msg = "Missing authorization code."
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                f"<html><body style='font-family:sans-serif;padding:40px;background:#0f172a;color:#e2e8f0'><h2>{msg}</h2></body></html>".encode("utf-8")
            )

        def log_message(self, format, *args):  # noqa: A002
            return

    server = None
    try:
        server = HTTPServer(("127.0.0.1", 8000), CallbackHandler)
    except OSError:
        server = None

    print("\nOpening Google Sign-In in your browser (using http://localhost:8000/oauth/youtube/callback)...")
    print(f"If your browser doesn't open, click/copy this link:\n{auth_url}\n")
    webbrowser.open(auth_url)

    if server is not None:
        while "code" not in auth_code_holder and "error" not in auth_code_holder:
            server.handle_request()
        server.server_close()
        if "error" in auth_code_holder:
            print(f"\nFailed: {auth_code_holder['error']}")
            sys.exit(1)
        code = auth_code_holder["code"]
    else:
        print("Note: Local port 8000 is busy — copy the FULL http://localhost:8000/oauth/youtube/callback?code=... URL from your browser:")
        pasted = input("Paste redirected URL here: ")
        code = _extract_code(pasted)
        if not code:
            print("Error: Could not find authorization code in the pasted URL.")
            sys.exit(1)

    flow.fetch_token(code=code)
    creds = flow.credentials

    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
    resp = youtube.channels().list(part="snippet", mine=True).execute()
    items = resp.get("items", [])
    ch_title = items[0]["snippet"]["title"] if items else "Connected Channel"
    ch_id = items[0]["id"] if items else ""

    token_json = creds.to_json()
    out_file = ROOT_DIR / "data" / "youtube_token_secret.txt"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(token_json, encoding="utf-8")

    env_ok = _update_local_env_token(token_json)
    gh_sync = sync_github_actions_secret(secret_name="YOUTUBE_TOKEN_JSON", secret_value=token_json)

    vm_sync_msg = "Skipped (no PUBLIC_BASE_URL)"
    if env.PUBLIC_BASE_URL and env.PUBLIC_BASE_URL.startswith("https://"):
        try:
            r = httpx.post(
                f"{env.PUBLIC_BASE_URL.rstrip('/')}/api/webhooks/sync-youtube-token",
                headers={"X-Webhook-Secret": env.DASHBOARD_WEBHOOK_SECRET},
                json={"channel_id": ch_id, "channel_title": ch_title, "token_json": token_json},
                timeout=30.0,
            )
            vm_sync_msg = f"OK ({r.status_code})" if r.status_code == 200 else f"HTTP {r.status_code}: {r.text[:140]}"
        except Exception as exc:
            vm_sync_msg = f"Failed ({exc})"

    if os.name == "nt":
        try:
            subprocess.run(["clip"], input=token_json, text=True, check=True)
        except Exception:
            pass

    print("\n============================================================")
    print(f" CONNECTED CHANNEL : {ch_title} ({ch_id})")
    print(f" Local .env updated: {env_ok}")
    print(f" GitHub Secret Sync: {gh_sync}")
    print(f" GCP VM Sync       : {vm_sync_msg}")
    print("============================================================")


if __name__ == "__main__":
    main()
