"""One-time local YouTube OAuth helper for QuantumFacts (uses http://localhost:8000/oauth/youtube/callback)."""
from __future__ import annotations

import os
import subprocess
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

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


def main() -> None:
    print("=== QuantumFacts YouTube OAuth Token Generator ===\n")
    client_id = input("Paste YOUTUBE_CLIENT_ID     : ").strip()
    client_secret = input("Paste YOUTUBE_CLIENT_SECRET : ").strip()
    if not client_id or not client_secret:
        print("Error: Both Client ID and Client Secret are required.")
        sys.exit(1)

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
                msg = "YouTube Connected Successfully! You can close this tab and return to PowerShell."
            else:
                msg = "Missing authorization code."
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(f"<html><body style='font-family:sans-serif;padding:40px'><h2>{msg}</h2></body></html>".encode("utf-8"))

        def log_message(self, format, *args):  # noqa: A002
            return

    server = None
    try:
        server = HTTPServer(("127.0.0.1", 8000), CallbackHandler)
    except OSError:
        server = None

    print("\nOpening Google Sign-In in your browser...")
    print(f"If the browser does not open automatically, copy this link:\n{auth_url}\n")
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
        print("Note: Local port 8000 is reserved on Windows — using easy copy-URL mode!")
        print("1. Finish clicking Allow in Google Sign-In.")
        print("2. Browser will redirect to http://localhost:8000/oauth/youtube/callback?code=... (site can't be reached is NORMAL!).")
        print("3. Copy the FULL URL from your browser's address bar and paste it below:\n")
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
    out_file = Path(__file__).resolve().parent.parent / "data" / "youtube_token_secret.txt"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(token_json, encoding="utf-8")

    copied = False
    if os.name == "nt":
        try:
            subprocess.run(["clip"], input=token_json, text=True, check=True)
            copied = True
        except Exception:
            pass

    print("\n============================================================")
    print(f" CONNECTED CHANNEL: {ch_title} ({ch_id})")
    print(f" Saved safely to  : {out_file}")
    if copied:
        print(" COPIED TO CLIPBOARD! Paste directly into Notepad / GitHub Secrets.")
    print("============================================================")


if __name__ == "__main__":
    main()
