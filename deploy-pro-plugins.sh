#!/usr/bin/env bash
# TarelGo AIA Pro Plugins deployer
# Clones tarelgo-aia-plugins-pro and links its plugins into an existing AIA install.
#
# Usage:
#   curl -sSL https://raw.githubusercontent.com/TarelGo/tarelgo-aia/main/deploy-pro-plugins.sh | bash
#
# Env overrides:
#   AIA_INSTALL_DIR   — AIA installation (auto-detected if not set)
#   PRO_INSTALL_DIR   — Where to clone pro repo (default: ~/tarelgo-aia-plugins-pro)
#   AIA_SERVICE_NAME  — systemd service (default: tarelgo-aia)
#   AIA_SILENT=1      — no prompts
#   GH_TOKEN          — GitHub PAT (skips prompt)

set -euo pipefail

# ─── Config ───────────────────────────────────────────────────
PRO_REPO_SSH="git@github.com:TarelGo/tarelgo-aia-plugins-pro.git"
PRO_REPO_HTTPS="https://github.com/TarelGo/tarelgo-aia-plugins-pro.git"
PRO_INSTALL_DIR="${PRO_INSTALL_DIR:-$HOME/tarelgo-aia-plugins-pro}"
AIA_INSTALL_DIR="${AIA_INSTALL_DIR:-}"
SERVICE_NAME="${AIA_SERVICE_NAME:-tarelgo-aia}"
SILENT="${AIA_SILENT:-0}"
TOKEN_FILE="$HOME/.config/tarelgo-aia/pro-token"

# ─── Colors (real escapes, work with plain echo) ─────────────
G=$'\033[0;32m'; Y=$'\033[1;33m'; R=$'\033[0;31m'; C=$'\033[0;36m'; N=$'\033[0m'
log()  { echo -e "${G}▶${N} $*"; }
warn() { echo -e "${Y}⚠${N} $*"; }
err()  { echo -e "${R}✖${N} $*" >&2; }
hint() { echo -e "${C}→${N} $*"; }
ok()   { echo -e "${G}✓${N} $*"; }

# ─── Prompts (work with curl | bash) ────────────────────────
ask() {
  local prompt="$1" default="${2:-}" answer=""
  if [[ "$SILENT" == "1" ]]; then echo "$default"; return; fi
  local prefix
  [[ -n "$default" ]] && prefix="$prompt [$default]: " || prefix="$prompt: "
  if [[ -t 0 ]]; then
    read -rp "$prefix" answer || answer=""
  elif [[ -e /dev/tty ]]; then
    read -rp "$prefix" answer </dev/tty || answer=""
  else
    echo "$default"; return
  fi
  echo "${answer:-$default}"
}

ask_secret() {
  local prompt="$1" answer=""
  if [[ "$SILENT" == "1" ]]; then return; fi
  if [[ -t 0 ]]; then
    read -rsp "$prompt: " answer || answer=""
  elif [[ -e /dev/tty ]]; then
    read -rsp "$prompt: " answer </dev/tty || answer=""
  else return; fi
  echo >&2
  echo "$answer"
}

# ─── Path helpers ───────────────────────────────────────────
normalize_path() {
  local p="${1/#\~/$HOME}"
  [[ "$p" != /* ]] && p="$PWD/$p"
  if command -v realpath >/dev/null 2>&1; then
    realpath -m "$p" 2>/dev/null || echo "${p%/}"
  else
    echo "${p%/}"
  fi
}

# ─── Detect AIA install ─────────────────────────────────────
find_aia_install() {
  local found=()
  if command -v systemctl >/dev/null 2>&1; then
    local wd
    wd=$(systemctl show "$SERVICE_NAME" -p WorkingDirectory --value 2>/dev/null || true)
    [[ -n "$wd" && -d "$wd/.git" ]] && found+=("$wd")
  fi
  for p in "$HOME/tarelgo-aia" "/opt/tarelgo-aia" "/var/www/tarelgo-aia" "/srv/tarelgo-aia"; do
    [[ -d "$p/.git" && -f "$p/aia/config.py" ]] && found+=("$p")
  done
  while IFS= read -r d; do
    [[ -d "$d/.git" && -f "$d/aia/config.py" ]] && found+=("$d")
  done < <(find "$HOME" -maxdepth 4 -type d -name "tarelgo-aia" 2>/dev/null || true)
  printf '%s\n' "${found[@]}" | awk '!seen[$0]++'
}

choose_aia_dir() {
  if [[ -n "$AIA_INSTALL_DIR" ]]; then
    AIA_INSTALL_DIR=$(normalize_path "$AIA_INSTALL_DIR")
    log "Using AIA_INSTALL_DIR from env: $AIA_INSTALL_DIR"
    return
  fi

  log "Searching for TarelGo AIA installation..."
  local existing; existing=$(find_aia_install)

  if [[ -z "$existing" ]]; then
    err "No TarelGo AIA installation found."
    err "Install AIA first:"
    err "  curl -sSL https://raw.githubusercontent.com/TarelGo/tarelgo-aia/main/deploy.sh | bash"
    exit 1
  fi

  echo
  log "Found AIA installation(s):"
  local -a arr=()
  local i=1
  while IFS= read -r dir; do
    [[ -z "$dir" ]] && continue
    echo "  ${C}[$i]${N} $dir"
    arr+=("$dir"); ((i++))
  done <<< "$existing"
  echo

  local answer
  if [[ "${#arr[@]}" -eq 1 ]]; then
    hint "Press Enter to use it, or type a different path / a number"
  else
    hint "Enter a number to pick, a path, or press Enter for #1"
  fi
  answer=$(ask "AIA installation directory" "${arr[0]}")

  if [[ "$answer" =~ ^[0-9]+$ ]]; then
    local idx=$((answer - 1))
    [[ "$idx" -ge 0 && "$idx" -lt "${#arr[@]}" ]] || { err "Invalid number"; exit 1; }
    AIA_INSTALL_DIR="${arr[$idx]}"
  else
    AIA_INSTALL_DIR=$(normalize_path "$answer")
  fi

  if [[ ! -f "$AIA_INSTALL_DIR/aia/config.py" ]]; then
    err "Not a valid AIA installation: $AIA_INSTALL_DIR"
    exit 1
  fi
  ok "AIA install: $AIA_INSTALL_DIR"
}

# ─── GitHub auth ────────────────────────────────────────────
test_ssh_auth() {
  local out
  out=$(ssh -T -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 git@github.com 2>&1 || true)
  [[ "$out" == *"successfully authenticated"* ]]
}

load_token() {
  if [[ -n "${GH_TOKEN:-}" ]]; then echo "$GH_TOKEN"; return; fi
  if [[ -f "$TOKEN_FILE" ]]; then cat "$TOKEN_FILE"; return; fi
  echo ""
}

save_token() {
  mkdir -p "$(dirname "$TOKEN_FILE")"
  chmod 700 "$(dirname "$TOKEN_FILE")"
  printf '%s' "$1" > "$TOKEN_FILE"
  chmod 600 "$TOKEN_FILE"
}

prompt_token() {
  echo >&2
  echo "Private repo needs a GitHub Personal Access Token (PAT)." >&2
  echo "Create: https://github.com/settings/tokens" >&2
  echo "  → Fine-grained, repo: tarelgo-aia-plugins-pro, Contents = Read-only" >&2
  echo >&2
  local t; t=$(ask_secret "Paste PAT (input hidden)")
  [[ -z "$t" ]] && { err "No token provided"; exit 1; }
  echo "$t"
}

# ─── Clone / pull pro repo ──────────────────────────────────
sync_pro_repo() {
  local token; token=$(load_token)

  # Case 1: exists — pull
  if [[ -d "$PRO_INSTALL_DIR/.git" ]]; then
    log "Pro repo exists — pulling"
    cd "$PRO_INSTALL_DIR"
    local remote; remote=$(git remote get-url origin)

    if [[ "$remote" == git@github.com:* ]]; then
      git pull --ff-only origin main || { err "SSH pull failed"; exit 1; }
    else
      # HTTPS: need token
      [[ -z "$token" ]] && { token=$(prompt_token); save_token "$token"; }
      local hdr="AUTHORIZATION: basic $(printf 'x:%s' "$token" | base64 | tr -d '\n')"
      GIT_TERMINAL_PROMPT=0 git -c "http.extraheader=$hdr" pull --ff-only origin main \
        || { err "HTTPS pull failed (token expired?)"; exit 1; }
    fi
    ok "Pro repo up to date"
    return
  fi

  # Case 2: fresh clone
  if [[ -d "$PRO_INSTALL_DIR" && -n "$(ls -A "$PRO_INSTALL_DIR" 2>/dev/null)" ]]; then
    err "Directory exists and is not a git repo: $PRO_INSTALL_DIR"
    exit 1
  fi

  mkdir -p "$(dirname "$PRO_INSTALL_DIR")"

  if test_ssh_auth; then
    log "SSH to GitHub OK — cloning via SSH"
    GIT_TERMINAL_PROMPT=0 git clone "$PRO_REPO_SSH" "$PRO_INSTALL_DIR" >/dev/null 2>&1 \
      || { err "SSH clone failed. Check repo access."; exit 1; }
  else
    warn "SSH to GitHub not configured"
    [[ -z "$token" ]] && { token=$(prompt_token); save_token "$token"; }
    log "Cloning via HTTPS + token"
    local hdr="AUTHORIZATION: basic $(printf 'x:%s' "$token" | base64 | tr -d '\n')"
    GIT_TERMINAL_PROMPT=0 git -c "http.extraheader=$hdr" clone "$PRO_REPO_HTTPS" "$PRO_INSTALL_DIR" >/dev/null 2>&1 \
      || { err "Clone failed (token invalid or no access?)"; exit 1; }
  fi

  ok "Pro repo cloned → $PRO_INSTALL_DIR"
}

# ─── Symlink plugins into AIA ───────────────────────────────
link_plugins() {
  local pro_plugins="$PRO_INSTALL_DIR/plugins"
  local aia_plugins="$AIA_INSTALL_DIR/plugins"

  [[ -d "$pro_plugins" ]] || { err "No plugins/ in pro repo"; exit 1; }
  mkdir -p "$aia_plugins"

  local count=0 conflicts=0
  for src in "$pro_plugins"/*/; do
    [[ -d "$src" ]] || continue
    [[ -f "$src/plugin.yaml" ]] || continue
    local name; name=$(basename "$src")
    local dst="$aia_plugins/$name"

    if [[ -e "$dst" && ! -L "$dst" ]]; then
      warn "Skip $name — exists as real dir at $dst"
      ((conflicts++)); continue
    fi

    if ln -sfn "$src" "$dst" 2>/dev/null; then
      ok "linked  $name"
    else
      warn "symlink failed for $name — copying instead"
      rm -rf "$dst"; cp -r "$src" "$dst"
      ok "copied  $name"
    fi
    ((count++))
  done

  echo
  if [[ "$count" -gt 0 ]]; then
    ok "$count plugin(s) linked into $aia_plugins"
  else
    warn "No plugins linked."
    [[ "$conflicts" -gt 0 ]] && err "$conflicts conflict(s) — remove old dirs manually if overriding."
    return 1
  fi
}

# ─── Restart AIA ────────────────────────────────────────────
restart_aia() {
  if ! command -v systemctl >/dev/null 2>&1; then
    warn "No systemd — restart AIA manually"; return
  fi
  if systemctl list-unit-files "$SERVICE_NAME.service" >/dev/null 2>&1; then
    log "Restarting $SERVICE_NAME"
    sudo systemctl restart "$SERVICE_NAME" || warn "Restart failed"
    sleep 2
    systemctl is-active --quiet "$SERVICE_NAME" && ok "$SERVICE_NAME is running" \
      || err "$SERVICE_NAME failed to start — check: journalctl -u $SERVICE_NAME -n 50"
  else
    warn "No systemd unit $SERVICE_NAME — restart manually"
  fi
}

# ─── Summary ────────────────────────────────────────────────
print_summary() {
  echo
  echo -e "${G}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${N}"
  echo -e "${G}  Pro plugins installed${N}"
  echo -e "${G}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${N}"
  echo
  echo "  Pro repo:  $PRO_INSTALL_DIR"
  echo "  AIA dir:   $AIA_INSTALL_DIR"
  echo "  Plugins:   $AIA_INSTALL_DIR/plugins/"
  echo
  echo "  Next:"
  echo "    1. Open AIA admin panel"
  echo "    2. Settings → Plugins"
  echo "    3. Enable the Pro plugins you need"
  echo "    4. Fill in required config (API keys, etc.)"
  echo
  echo "  Update later (same command):"
  echo "    curl -sSL https://raw.githubusercontent.com/TarelGo/tarelgo-aia/main/deploy-pro-plugins.sh | bash"
  echo
}

# ─── Main ───────────────────────────────────────────────────
main() {
  log "TarelGo AIA Pro Plugins deployer"
  echo
  command -v git >/dev/null || { err "git required"; exit 1; }
  choose_aia_dir
  echo
  sync_pro_repo
  echo
  link_plugins
  echo
  restart_aia || true
  print_summary
}

main "$@"