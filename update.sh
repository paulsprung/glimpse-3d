#!/usr/bin/env bash
# Glimpse 3D – updater: pulls the latest code + images and restarts.
# Your printers (data/) and settings (.env) are kept.
set -euo pipefail
cd "$(dirname "$0")"
STEP_TOTAL=3
# shellcheck source=scripts/ui.sh
source scripts/ui.sh

banner "Glimpse 3D · Update" "Printers and settings are kept"

[[ -f .env ]] || fail "No .env found – run: bash install.sh"
# shellcheck disable=SC1091
set -a; source .env; set +a

# ------------------------------------------------------------------ 1
step "Getting the latest version"
if [[ -d .git ]]; then
  OLD=$(git rev-parse --short HEAD)
  run "Pulling from GitHub" git pull --ff-only
  NEW=$(git rev-parse --short HEAD)
  if [[ "$OLD" == "$NEW" ]]; then ok "Code already up to date (${NEW})"; else ok "Updated ${OLD} → ${NEW}"; fi
  chmod +x install.sh update.sh 2>/dev/null || true
else
  warn "Not a git checkout – skipping code update (only images are updated)"
fi

# ------------------------------------------------------------------ 2
step "Updating containers"
run "Downloading images" docker compose pull
run "Restarting containers" docker compose up -d --remove-orphans
run "Cleaning up old images" docker image prune -f

# ------------------------------------------------------------------ 3
step "Checking"
if wait_for_web "${WEB_PORT:-8080}"; then ok "Web UI is up"; else warn "Web UI did not answer yet – check: docker compose logs"; fi

IP=$(lan_ip)
summary_box "Update complete" "Open:  http://${IP:-<this-machine>}:${WEB_PORT:-8080}"
