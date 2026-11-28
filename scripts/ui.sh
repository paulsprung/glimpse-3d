# shellcheck shell=bash
# Tiny terminal UI for install.sh / update.sh (colors, steps, spinner)

if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
  C_RESET=$'\e[0m'; C_BOLD=$'\e[1m'; C_DIM=$'\e[2m'
  C_BLUE=$'\e[38;5;39m'; C_GREEN=$'\e[38;5;42m'; C_RED=$'\e[38;5;203m'
  C_YELLOW=$'\e[38;5;221m'; C_GRAY=$'\e[38;5;245m'
else
  C_RESET=""; C_BOLD=""; C_DIM=""; C_BLUE=""; C_GREEN=""; C_RED=""; C_YELLOW=""; C_GRAY=""
fi

UI_LOG="${UI_LOG:-/tmp/glimpse-3d.log}"
: > "$UI_LOG"
STEP_NO=0
STEP_TOTAL=${STEP_TOTAL:-1}

banner() {
  local title="$1" sub="$2"
  echo
  echo "${C_BLUE}  ╭──────────────────────────────────────────────╮${C_RESET}"
  printf "${C_BLUE}  │${C_RESET}  ${C_BOLD}%-44s${C_RESET}${C_BLUE}│${C_RESET}\n" "$title"
  printf "${C_BLUE}  │${C_RESET}  ${C_GRAY}%-44s${C_RESET}${C_BLUE}│${C_RESET}\n" "$sub"
  echo "${C_BLUE}  ╰──────────────────────────────────────────────╯${C_RESET}"
  echo
}

step() {
  STEP_NO=$((STEP_NO + 1))
  echo
  echo "  ${C_BLUE}${C_BOLD}[${STEP_NO}/${STEP_TOTAL}]${C_RESET} ${C_BOLD}$1${C_RESET}"
}

ok()   { echo "      ${C_GREEN}✓${C_RESET} $1"; }
info() { echo "      ${C_GRAY}•${C_RESET} $1"; }
warn() { echo "      ${C_YELLOW}!${C_RESET} $1"; }
fail() {
  echo "      ${C_RED}✗ $1${C_RESET}"
  echo
  echo "  ${C_GRAY}Full log: ${UI_LOG}${C_RESET}"
  echo "  ${C_GRAY}Last lines:${C_RESET}"
  tail -n 8 "$UI_LOG" 2>/dev/null | sed 's/^/      /'
  echo
  exit 1
}

# run "description" cmd args…  – shows a spinner, output goes to the log
run() {
  local msg="$1"; shift
  if [[ ! -t 1 ]]; then
    "$@" >>"$UI_LOG" 2>&1 && { ok "$msg"; return 0; } || { fail "$msg failed"; }
  fi
  "$@" >>"$UI_LOG" 2>&1 &
  local pid=$! i=0
  local frames=(⠋ ⠙ ⠹ ⠸ ⠼ ⠴ ⠦ ⠧ ⠇ ⠏)
  tput civis 2>/dev/null || true
  while kill -0 "$pid" 2>/dev/null; do
    printf "\r      ${C_BLUE}%s${C_RESET} %s " "${frames[i++ % ${#frames[@]}]}" "$msg"
    sleep 0.1
  done
  tput cnorm 2>/dev/null || true
  printf "\r\e[K"
  if wait "$pid"; then ok "$msg"; else fail "$msg failed"; fi
}

# ask VAR "question" "default"
# Uses readline (-e) when interactive: it prints the newline after Enter itself,
# which some consoles (e.g. the Proxmox LXC console) otherwise swallow.
_read_line() {
  local __v="$1" __p="$2" __a=""
  if [[ -t 0 ]]; then IFS= read -erp "$__p" __a || true
  else printf "%s" "$__p"; IFS= read -r __a || true; fi
  printf -v "$__v" '%s' "$__a"
}

ask() {
  local __var="$1" prompt="$2" def="${3:-}" ans
  if [[ -n "$def" ]]; then _read_line ans "      ? ${prompt} [${def}]: "
  else _read_line ans "      ? ${prompt}: "; fi
  printf -v "$__var" '%s' "${ans:-$def}"
}

# ask_secret VAR "question"
ask_secret() {
  local __var="$1" prompt="$2" ans
  printf "      %s?%s %s: " "$C_BOLD" "$C_RESET" "$prompt"
  IFS= read -rs ans || true; echo
  printf -v "$__var" '%s' "$ans"
}

# confirm "question" [Y|N]  -> returns 0 for yes
confirm() {
  local prompt="$1" def="${2:-Y}" ans hint="[Y/n]"
  if [[ "$def" == "N" ]]; then hint="[y/N]"; fi
  _read_line ans "      ? ${prompt} ${hint} "
  ans="${ans:-$def}"
  [[ "$ans" =~ ^[Yy] ]]
}

summary_box() {
  # summary_box "title" "line 1" "line 2" …
  local title="$1"; shift
  echo
  echo "${C_GREEN}  ╭──────────────────────────────────────────────────────────╮${C_RESET}"
  printf "${C_GREEN}  │${C_RESET}  ${C_BOLD}%-56s${C_RESET}${C_GREEN}│${C_RESET}\n" "$title"
  echo "${C_GREEN}  ├──────────────────────────────────────────────────────────┤${C_RESET}"
  local line
  for line in "$@"; do
    printf "${C_GREEN}  │${C_RESET}  %-56s${C_GREEN}│${C_RESET}\n" "$line"
  done
  echo "${C_GREEN}  ╰──────────────────────────────────────────────────────────╯${C_RESET}"
  echo
}

lan_ip() { hostname -I 2>/dev/null | awk '{print $1}'; }

port_in_use() {
  if command -v ss >/dev/null 2>&1; then
    ss -ltnH 2>/dev/null | awk '{print $4}' | grep -qE "[:.]$1\$"
  else
    (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null
  fi
}

# Wait until the web UI answers (401 = login prompt = running)
wait_for_web() {
  local port="$1" i code
  for i in $(seq 1 30); do
    code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:${port}/ui/" 2>/dev/null || true)
    [[ "$code" == "401" || "$code" == "200" ]] && return 0
    sleep 1
  done
  return 1
}
