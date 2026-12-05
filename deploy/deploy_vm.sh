#!/usr/bin/env bash
set -euo pipefail

echo "=== Project Sentinel Single-VM Cloud Deployment (Ubuntu) ==="

if ! command -v docker >/dev/null 2>&1; then
  echo "[1/4] Installing Docker Engine and Docker Compose plugin..."
  sudo apt-get update -y
  sudo apt-get install -y ca-certificates curl gnupg
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "$USER" || true
else
  echo "[1/4] Docker already installed: $(docker --version)"
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$REPO_ROOT"

if [ ! -f ".env" ]; then
  echo "[2/4] Creating .env from .env.example..."
  cp .env.example .env
  echo "NOTE: Set GEMINI_API_KEY in $REPO_ROOT/.env to enable live Gemini RCA."
else
  echo "[2/4] Using existing .env file."
fi

echo "[3/4] Starting target-stack, control-plane, and dashboard..."
docker compose -f deploy/docker-compose.cloud.yml up -d --build

PUBLIC_IP=$(curl -s --max-time 3 http://169.254.169.254/latest/meta-data/public-ipv4 || hostname -I | awk '{print $1}')
echo "[4/4] Deployment complete!"
echo "  Dashboard UI  : http://${PUBLIC_IP}:5173"
echo "  Control Plane : http://${PUBLIC_IP}:8080/api/status"
echo "  Target Web API: http://${PUBLIC_IP}:8001/health"
