#!/usr/bin/env bash
# ==============================================================================
# One-Command Setup for GCP Always Free e2-micro VM (Debian/Ubuntu)
# - Creates 2 GB swap file (safety buffer for 1 GB RAM e2-micro)
# - Installs Python venv + lightweight dashboard requirements
# - Registers systemd service + passwordless restart for GitHub Pull button
# ==============================================================================
set -euo pipefail

SCRIPT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="${APP_DIR:-$SCRIPT_ROOT}"
SERVICE_NAME="tamil-news-dashboard"
CURRENT_USER="$(whoami)"

echo "==> [1/6] Updating packages & installing system tools..."
sudo apt-get update -qq
sudo apt-get install -y -qq python3 python3-venv python3-pip git curl ffmpeg fonts-noto-core

echo "==> [2/6] Configuring 2 GB swap file (protects 1 GB RAM e2-micro)..."
if ! swapon --show | grep -q "/swapfile"; then
  sudo fallocate -l 2G /swapfile || sudo dd if=/dev/zero of=/swapfile bs=1M count=2048
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
  echo "    Swap enabled."
else
  echo "    Swap already active."
fi

echo "==> [3/6] Setting up Python virtual environment in $APP_DIR/.venv..."
cd "$APP_DIR"
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip -q
pip install -r requirements-dashboard.txt -q

echo "==> [4/6] Ensuring .env exists..."
if [ ! -f "$APP_DIR/.env" ]; then
  cp "$APP_DIR/.env.example" "$APP_DIR/.env"
  echo "    Created $APP_DIR/.env from .env.example — EDIT THIS FILE WITH YOUR KEYS!"
fi

echo "==> [5/6] Installing systemd service ($SERVICE_NAME)..."
sudo tee "/etc/systemd/system/${SERVICE_NAME}.service" >/dev/null <<EOF
[Unit]
Description=Tamil AI News Studio Control Dashboard
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${CURRENT_USER}
WorkingDirectory=${APP_DIR}
Environment="PYTHONUNBUFFERED=1"
ExecStart=${APP_DIR}/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

# Allow dashboard's "Pull Latest from GitHub & Restart" button to restart ONLY this service
echo "${CURRENT_USER} ALL=(ALL) NOPASSWD: /bin/systemctl restart ${SERVICE_NAME}" | \
  sudo tee "/etc/sudoers.d/${SERVICE_NAME}-restart" >/dev/null
sudo chmod 440 "/etc/sudoers.d/${SERVICE_NAME}-restart"

echo "==> [6/6] Starting service..."
sudo systemctl daemon-reload
sudo systemctl enable "${SERVICE_NAME}"
sudo systemctl restart "${SERVICE_NAME}"
sudo systemctl status "${SERVICE_NAME}" --no-pager || true

echo ""
echo "======================================================================"
echo " Setup complete!"
echo " 1) Edit secrets:   nano $APP_DIR/.env"
echo " 2) Restart app:    sudo systemctl restart ${SERVICE_NAME}"
echo " 3) Open firewall:  Allow TCP port 8000 (or 80/443 with Caddy) in GCP VPC"
echo " 4) Visit Dashboard: http://<YOUR_GCP_EXTERNAL_IP>:8000"
echo "======================================================================"
