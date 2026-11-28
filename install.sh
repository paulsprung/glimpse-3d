#!/usr/bin/env bash
# Glimpse 3D – installer
# Usage:  bash install.sh      (run as root, or as a user in the docker group)
set -euo pipefail
cd "$(dirname "$0")"
STEP_TOTAL=4
# shellcheck source=scripts/ui.sh
source scripts/ui.sh

banner "Glimpse 3D · Installer" "All your 3D printer cameras in one place"

# ------------------------------------------------------------------ 1
step "Checking system"

if ! command -v curl >/dev/null 2>&1; then
  if command -v apt-get >/dev/null 2>&1 && [[ $EUID -eq 0 ]]; then
    run "Installing curl" bash -c "apt-get update -qq && apt-get install -y -qq curl"
  else
    fail "curl is missing – please install it first"
  fi
fi

if ! command -v docker >/dev/null 2>&1; then
  warn "Docker is not installed"
  if confirm "Install Docker now?" Y; then
    [[ $EUID -eq 0 ]] || fail "Run the installer as root to install Docker"
    run "Installing Docker (takes a minute)" bash -c "curl -fsSL https://get.docker.com | sh"
  else
    fail "Docker is required"
  fi
fi
ok "Docker $(docker version --format '{{.Server.Version}}' 2>/dev/null || echo found)"

docker info >/dev/null 2>&1 || fail "Cannot talk to Docker – run as root or add your user to the docker group"
docker compose version >/dev/null 2>&1 || fail "Docker Compose plugin missing (package: docker-compose-plugin)"
ok "Docker Compose $(docker compose version --short 2>/dev/null)"

# ------------------------------------------------------------------ 2
step "Configuration"

WEB_PORT=8080
ADMIN_USER=admin
ADMIN_PASSWORD=""
SHOW_PASSWORD=""
KEEP_ENV=0

if [[ -f .env ]]; then
  info "Existing configuration found (.env)"
  if confirm "Keep it?" Y; then
    KEEP_ENV=1
    # shellcheck disable=SC1091
    set -a; source .env; set +a
    ok "Keeping current settings"
  fi
fi

if [[ $KEEP_ENV -eq 0 ]]; then
  while true; do
    ask WEB_PORT "Web UI port" "8080"
    if ! [[ "$WEB_PORT" =~ ^[0-9]+$ ]] || (( WEB_PORT < 1 || WEB_PORT > 65535 )); then
      warn "Not a valid port"; continue
    fi
    if port_in_use "$WEB_PORT" && ! docker compose ps --status running 2>/dev/null | grep -q web; then
      warn "Port ${WEB_PORT} is already in use on this machine – pick another one"; continue
    fi
    break
  done

  ask ADMIN_USER "Admin user" "admin"
  [[ "$ADMIN_USER" =~ ^[A-Za-z0-9._-]+$ ]] || { warn "Invalid name, using 'admin'"; ADMIN_USER=admin; }

  while true; do
    ask_secret ADMIN_PASSWORD "Admin password (Enter = generate one)"
    if [[ -z "$ADMIN_PASSWORD" ]]; then
      ADMIN_PASSWORD=$(head -c 32 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | cut -c1-14)
      SHOW_PASSWORD="$ADMIN_PASSWORD"
      ok "Generated a password (shown at the end)"
      break
    fi
    if [[ "$ADMIN_PASSWORD" == *"'"* ]]; then
      warn "Please don't use single quotes (') in the password"; continue
    fi
    ask_secret PW2 "Repeat password"
    [[ "$ADMIN_PASSWORD" == "$PW2" ]] && break
    warn "Passwords don't match – try again"
  done

  umask 077
  cat > .env <<EOF
# Glimpse 3D settings – created by install.sh
WEB_PORT=${WEB_PORT}
APP_PORT=8081
ADMIN_USER=${ADMIN_USER}
ADMIN_PASSWORD='${ADMIN_PASSWORD}'
EOF
  umask 022
  ok "Saved settings to .env"
fi
mkdir -p data

# ------------------------------------------------------------------ 3
step "Starting Glimpse 3D"
run "Downloading images" docker compose pull
run "Starting containers" docker compose up -d --remove-orphans

if wait_for_web "${WEB_PORT}"; then
  ok "Web UI is up"
else
  warn "Web UI did not answer yet – check with: docker compose logs"
fi

# ------------------------------------------------------------------ 4
step "Done"
IP=$(lan_ip)
lines=("Open:      http://${IP:-<this-machine>}:${WEB_PORT}")
lines+=("User:      ${ADMIN_USER}")
if [[ -n "$SHOW_PASSWORD" ]]; then
  lines+=("Password:  ${SHOW_PASSWORD}   (write it down!)")
else
  lines+=("Password:  the one you set (stored in .env)")
fi
lines+=("" "Next: click 'Add printer' and enter its IP.")
lines+=("" "Update:    bash update.sh" "Logs:      docker compose logs -f" "Stop:      docker compose down")
summary_box "Glimpse 3D is running" "${lines[@]}"
