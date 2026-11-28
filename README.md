# Tamil AI News Studio (100% Free Cloud Pipeline)

An end-to-end, **₹0 / \$0/month** automated YouTube news-documentary & Shorts studio built for a **GCP Always Free `e2-micro` Dashboard VM + GitHub Actions Free Renderer + Hugging Face Free Spaces**.

## What It Does
1. **Finds latest amazing worldwide news** automatically via free RSS feeds (Google News, ScienceDaily, NASA, BBC, custom feeds) with SQLite deduplication so stories are never repeated.
2. **Writes engaging Tamil scripts & visual storyboards** using **Gemini API Free Tier** (with automatic **Groq Free Tier** fallback).
3. **Synthesizes natural Tamil female anchor narration** via **`edge-tts`** (`ta-IN-PallaviNeural`, 100% free, zero key) or **Google Cloud TTS Always Free** (1M chars/month).
4. **Generates an AI Tamil female anchor & matching topic graphics**:
   - **AI Anchor Talking-Head Clips:** Calls your configured **Hugging Face Free Space** (e.g. `TMElyralab/MuseTalk` / SadTalker / EchoMimic) with automatic resilient fallback to an animated studio anchor broadcast plate + live audio waveform if the public Space is busy.
   - **Short AI B-Roll Clips:** Calls a **Hugging Face Free Video Space** (e.g. `Lightricks/LTX-Video`) + free **Pexels / Pixabay HD stock video** + **Cloudflare Workers AI Flux** (10,000 free neurons/day) + **Wikimedia Commons** + programmatic **Pillow news infographic cards & high-CTR thumbnails**.
5. **Produces Both Formats (`both` / `long` / `short`)**:
   - **8–12 min Long-Form (16:9 `1920×1080`)** to unlock YouTube mid-roll ads for higher RPM.
   - **Auto-Cut Vertical YouTube Short (9:16 `1080×1920`, <= 58s)** split-screen (Top: topic graphic, Bottom: AI Tamil anchor) to drive subscriber growth.
6. **Uploads to YouTube & Deletes All Source Files Automatically**:
   - Uses **YouTube Data API v3** with `containsSyntheticMedia = true`.
   - Deletes all raw audio, images, temp clips, and final `.mp4` files immediately after upload (inside a guaranteed `finally` block + GitHub Actions `always()` cleanup) so disk usage stays near zero.
7. **24/7 Web Control Dashboard on Free GCP `e2-micro` VM**:
   - Configure YouTube channel OAuth, upload frequency (Daily / Every 2 Days / 3x Week / Weekly / Custom Cron), AI Tamil Anchor selection & portrait upload, RSS feeds, video mode, and Hugging Face Space IDs.
   - **Pull Latest Code from GitHub & Restart** right from the web UI (or via automatic GitHub push webhook).

---

## Architecture (Zero GCP Egress Bottleneck)

```text
[GCP Always Free e2-micro VM (1 GB RAM, 24/7)]
  ├── FastAPI Web Dashboard + Login + SQLite Settings/History
  ├── Periodic Scheduler (APScheduler)
  ├── YouTube OAuth2 Setup & GitHub Code Pull Updater
  └── Triggers GitHub Actions via workflow_dispatch (tiny JSON, ~0 MB egress!)
           │
           ▼
[GitHub Actions Free Ubuntu Runner (16 GB RAM, Fast FFmpeg, Free Upload Bandwidth)]
  ├── Fetch Worldwide RSS News + Wikimedia Photos
  ├── Gemini / Groq Free LLM -> Tamil Storyboard JSON
  ├── edge-tts (ta-IN-PallaviNeural) -> Tamil Audio + SRT
  ├── HF Free Spaces (Talking-Head + Short AI Video) + CF Flux + Pexels/Pixabay + Pillow Graphics
  ├── FFmpeg -> Long-Form 16:9 MP4 + Auto-Cut Short 9:16 MP4 + Thumbnail
  ├── Upload to YouTube (containsSyntheticMedia=true)
  ├── Delete ALL source & rendered files immediately
  └── POST job status + YouTube URLs + MB freed -> GCP VM Webhook
```

---

## Step-by-Step Free Setup Guide

### 1. Push This Project to GitHub
Create a **private** repository on GitHub (e.g., `tamil-ai-news-studio`) and push this folder:
```bash
git init
git add .
git commit -m "Initial Tamil AI News Studio"
git branch -M main
git remote add origin https://github.com/<YOUR_USERNAME>/tamil-ai-news-studio.git
git push -u origin main
```

### 2. Get Your Free API Keys (All ₹0 / No-Card Options)
- **Gemini API (Free):** https://aistudio.google.com/apikey → `GEMINI_API_KEY`
- **Groq API (Free fallback):** https://console.groq.com/keys → `GROQ_API_KEY`
- **Hugging Face (Free Spaces):** https://huggingface.co/settings/tokens (Read token) → `HF_TOKEN`
- **Cloudflare Workers AI (10,000 neurons/day free, no card):** Cloudflare Dashboard → AI → Workers AI → `CF_ACCOUNT_ID` & `CF_API_TOKEN`
- **Pexels / Pixabay (Optional free HD B-roll):** https://www.pexels.com/api/ & https://pixabay.com/api/docs/
- **GitHub Fine-Grained PAT:** GitHub Settings → Developer Settings → Personal Access Tokens → grant **Actions (Read & Write)** and **Contents (Read)** on this repo → `GITHUB_TOKEN`
- **YouTube Data API v3 (Free):**
  1. Go to Google Cloud Console → Enable **YouTube Data API v3**.
  2. Create **OAuth 2.0 Client ID** (Application type: **Web application**).
  3. Add Authorized Redirect URI: `http://<YOUR_GCP_VM_IP>:8000/oauth/youtube/callback` (or `https://yourdomain.com/oauth/youtube/callback` if using Caddy HTTPS).
  4. Save `YOUTUBE_CLIENT_ID` and `YOUTUBE_CLIENT_SECRET`.

### 3. Deploy Dashboard on GCP Always Free `e2-micro` VM
1. In Google Cloud Console → Compute Engine → Create Instance:
   - **Region:** `us-west1` (Oregon), `us-central1` (Iowa), or `us-east1` (South Carolina) *(required for Always Free)*
   - **Machine type:** `e2-micro`
   - **Boot disk:** `30 GB` **Standard persistent disk** (Debian 12 / Ubuntu 24.04)
2. Create a VPC Firewall rule allowing TCP port `8000` (or `80`/`443` with `deploy/Caddyfile.example`).
3. SSH into your GCP VM and run:
   ```bash
   git clone https://github.com/<YOUR_USERNAME>/tamil-ai-news-studio.git
   cd tamil-ai-news-studio
   chmod +x deploy/setup_gcp_vm.sh
   ./deploy/setup_gcp_vm.sh
   ```
4. Edit `.env` with your credentials and restart:
   ```bash
   nano ~/tamil-ai-news-studio/.env
   sudo systemctl restart tamil-news-dashboard
   ```

### 4. Connect YouTube & Add GitHub Actions Secrets
1. Open `http://<YOUR_GCP_VM_IP>:8000` and log in with your `ADMIN_USERNAME` / `ADMIN_PASSWORD`.
2. Go to **Tab 4: YouTube & Cleanup** → click **Connect YouTube OAuth** → authorize your YouTube channel.
3. Click **Copy `YOUTUBE_TOKEN_JSON` for GitHub Secrets**.
4. In your GitHub repo → **Settings → Secrets and variables → Actions**, add:
   - `YOUTUBE_TOKEN_JSON` *(pasted from Step 3)*
   - `GEMINI_API_KEY`
   - `GROQ_API_KEY`
   - `HF_TOKEN`
   - `CF_ACCOUNT_ID`
   - `CF_API_TOKEN`
   - `PEXELS_API_KEY` *(optional)*
   - `PIXABAY_API_KEY` *(optional)*
   - `DASHBOARD_WEBHOOK_URL` *(e.g. `http://<YOUR_GCP_VM_IP>:8000`)*
   - `DASHBOARD_WEBHOOK_SECRET` *(exact same value as in GCP VM `.env`)*

### 5. Test & Go Live!
1. In **Tab 1: Overview & Run**, check **Dry Run** and click **Generate & Upload Video** to verify GitHub Actions renders both Long-Form + Short cleanly and reports status back to your dashboard.
2. Uncheck **Dry Run** to upload your first video (defaults to `Private` until your GCP app passes YouTube's OAuth Compliance Audit; you can publish in 1 click from YouTube Studio).
3. In **Tab 3: Schedule, Format & News**, enable **Automatic Schedule** (e.g., Every 2 Days or 3x/Week).
4. Whenever you push updated code to GitHub, open **Tab 5: Free AI & GitHub Pull** and click **Pull Latest Code from GitHub & Restart**!

---

## Local Development & Testing
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate  |  Linux/Mac: source .venv/bin/activate
pip install -r requirements-dashboard.txt -r requirements-worker.txt
cp .env.example .env
uvicorn app.main:app --reload --port 8000
```
Run automated smoke tests:
```bash
python tests/test_smoke.py
```
