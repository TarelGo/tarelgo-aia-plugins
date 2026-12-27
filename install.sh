#!/usr/bin/env bash
# TarelGo AIA — the one-line installer for ANY server owner.
#
#   curl -fsSL https://raw.githubusercontent.com/TarelGo/tarelgo-aia/main/install.sh | bash
#
# Copy the line, paste it into your fresh Ubuntu VPS, press Enter. The
# installer asks a handful of questions (Enter accepts the default every
# time), then clones the repo, builds the venv, writes a hardened .env,
# installs the systemd service and waits until /health answers.
#
# You will be asked about (defaults in brackets):
#   1. install path          [/opt/tarelgo-aia as root, ~/tarelgo-aia otherwise]
#   2. port                  [8000]
#   3. listen address        [127.0.0.1 — private; open via SSH tunnel or nginx]
#   4. timezone              [server timezone]
#   5. demo data on start    [yes]
#   6. systemd service       [yes]
#   7. an LLM API key now    [skip — add later in Settings -> LLM providers]
# NOT asked: the hidden panel path (generated, printed at the end) and the
# admin passphrase + TOTP (created in the BROWSER on the first visit — the
# secret never touches the shell, the history or the disk in plaintext).
#
# Flags (for scripts and the impatient; flags win over env, env over asks):
#   --path DIR              install directory
#   --port N                port to listen on          (env AIA_PORT)
#   --bind IP               listen address            (env AIA_BIND)
#   --timezone TZ           e.g. Europe/Berlin        (env AIA_TIMEZONE)
#   --no-demo               do not seed demo data     (env AIA_DEMO_SEED=0)
#   --no-service            do not install the systemd unit
#   --service-name NAME     unit name                 [tarelgo-aia]
#   --run-as USER           service user              [aia as root, you otherwise]
#   --repo URL              git repo                  (env AIA_REPO)
#   --ref NAME              branch or tag             [main]
#   --gemini-key K          store a Gemini key into .env
#   --groq-key K            store a Groq key into .env
#   --openrouter-key K      store an OpenRouter key into .env
#   --public-url URL        AIA_PUBLIC_URL (set when a reverse proxy serves TLS)
#   --no-apt                never call the package manager (die if deps missing)
#   --yes                   accept every default, ask nothing (cron/CI-safe)
#   --dry-run               resolve everything, print the plan, touch nothing
#   -h, --help              this help
#
# Exit codes: 0 installed (or updated) · 1 refused (pre-flight / choice)
# · 2 clone or network failure · 3 service failed to become healthy.
#
# Requirements: Ubuntu/Debian (apt) preferred; any Linux with git +
# Python 3.10+ works. No Docker, no new open ports by default (the panel
# listens on 127.0.0.1; reach it with an SSH tunnel or a reverse proxy).
#
# Powered by TarelGo — https://tarelgo.com

set -euo pipefail

INSTALLER_VERSION="1.0.0"

# ------------------------------------------------------------------ output
if [ -t 1 ]; then
  C_BOLD=$'\033[1m'; C_OK=$'\033[32m'; C_WARN=$'\033[33m'; C_ERR=$'\033[31m'; C_END=$'\033[0m'
else
  C_BOLD=""; C_OK=""; C_WARN=""; C_ERR=""; C_END=""
fi
say()  { printf '[install] %s\n' "$*"; }
ok()   { printf '[install] %s%s%s\n' "$C_OK" "$*" "$C_END"; }
warn() { printf '[install] %s%s%s\n' "$C_WARN" "$*" "$C_END"; }
die()  { printf '[install] %sERROR: %s%s\n' "$C_ERR" "$*" "$C_END" >&2; exit "${2:-1}"; }

USAGE=$(awk 'NR==2 && /^#/ {p=1} p { if ($0 ~ /^#/) { sub(/^# ?/, ""); print } else exit }' "$0" 2>/dev/null || true)

# ------------------------------------------------------------------ defaults
AIA_PATH="${AIA_PATH:-}"
AIA_PORT="${AIA_PORT:-8000}"
AIA_BIND="${AIA_BIND:-127.0.0.1}"
AIA_TZ="${AIA_TIMEZONE:-}"
AIA_DEMO="${AIA_DEMO_SEED:-1}"
INSTALL_SERVICE=1
SERVICE_NAME="${AIA_SERVICE_NAME:-tarelgo-aia}"
RUN_AS="${AIA_RUN_AS:-}"
REPO_URL="${AIA_REPO:-https://github.com/TarelGo/tarelgo-aia.git}"
GIT_REF="${AIA_REF:-main}"
KEY_GEMINI="${GEMINI_API_KEY:-}"
KEY_GROQ="${GROQ_API_KEY:-}"
KEY_OPENROUTER="${OPENROUTER_API_KEY:-}"
PUBLIC_URL="${AIA_PUBLIC_URL:-}"
NO_APT=0
ASSUME_YES=0
DRY_RUN=0

if [ "$(id -u)" -eq 0 ]; then
  DEFAULT_PATH="/opt/tarelgo-aia"; DEFAULT_USER="aia"
else
  DEFAULT_PATH="${HOME}/tarelgo-aia"; DEFAULT_USER="$(id -un)"
fi

# ------------------------------------------------------------------ args
while [ $# -gt 0 ]; do
  case "$1" in
    --path)          [ $# -ge 2 ] || die "--path needs a directory"; AIA_PATH="$2"; shift ;;
    --port)          [ $# -ge 2 ] || die "--port needs a number"; AIA_PORT="$2"; shift ;;
    --bind)          [ $# -ge 2 ] || die "--bind needs an address"; AIA_BIND="$2"; shift ;;
    --timezone)      [ $# -ge 2 ] || die "--timezone needs a zone name"; AIA_TZ="$2"; shift ;;
    --no-demo)       AIA_DEMO=0 ;;
    --demo)          AIA_DEMO=1 ;;
    --no-service)    INSTALL_SERVICE=0 ;;
    --service-name)  [ $# -ge 2 ] || die "--service-name needs a name"; SERVICE_NAME="$2"; shift ;;
    --run-as)        [ $# -ge 2 ] || die "--run-as needs a user"; RUN_AS="$2"; shift ;;
    --repo)          [ $# -ge 2 ] || die "--repo needs a URL"; REPO_URL="$2"; shift ;;
    --ref)           [ $# -ge 2 ] || die "--ref needs a branch or tag"; GIT_REF="$2"; shift ;;
    --gemini-key)    [ $# -ge 2 ] || die "--gemini-key needs a key"; KEY_GEMINI="$2"; shift ;;
    --groq-key)      [ $# -ge 2 ] || die "--groq-key needs a key"; KEY_GROQ="$2"; shift ;;
    --openrouter-key)[ $# -ge 2 ] || die "--openrouter-key needs a key"; KEY_OPENROUTER="$2"; shift ;;
    --public-url)    [ $# -ge 2 ] || die "--public-url needs a URL"; PUBLIC_URL="$2"; shift ;;
    --no-apt)        NO_APT=1 ;;
    -y|--yes)        ASSUME_YES=1 ;;
    --dry-run)       DRY_RUN=1 ;;
    --version)       say "install.sh $INSTALLER_VERSION"; exit 0 ;;
    -h|--help)       printf '%s\n' "$USAGE"; exit 0 ;;
    *)               die "unknown argument: $1 (see --help)" ;;
  esac
  shift
done

# ------------------------------------------------------------------ tty
# curl | bash means stdin is the SCRIPT — interactive answers must be read
# from the terminal itself. No terminal (CI/cron): defaults apply silently.
INTERACTIVE=0
if [ "$ASSUME_YES" -ne 1 ]; then
  if exec 3</dev/tty 2>/dev/null; then INTERACTIVE=1; fi
fi
[ "$INTERACTIVE" -eq 1 ] || say "no interactive terminal detected — defaults will be used (--yes implied)"

ask() {   # ask VARNAME "Question" "default"
  local __in=""
  if [ "$INTERACTIVE" -eq 1 ]; then
    printf '%s%s [%s]%s ' "$C_BOLD" "$2" "$3" "$C_END" >&3
    IFS= read -r __in <&3 || __in=""
  fi
  [ -n "$__in" ] || __in="$3"
  printf '%s' "$__in"
}

ask_secret() {  # ask_secret VARNAME "Question" (hidden input, may stay empty)
  local __in=""
  if [ "$INTERACTIVE" -eq 1 ]; then
    printf '%s%s%s ' "$C_BOLD" "$2" "$C_END" >&3
    IFS= read -rs __in <&3 || __in=""
    printf '\n' >&3
  fi
  printf '%s' "$__in"
}

confirm() {  # confirm "Question" default_y|default_n -> 0 yes / 1 no
  local __in __def="$2"
  if [ "$INTERACTIVE" -ne 1 ]; then [ "$__def" = "default_y" ] && return 0 || return 1; fi
  if [ "$__def" = "default_y" ]; then
    printf '%s%s [Y/n]%s ' "$C_BOLD" "$1" "$C_END" >&3
  else
    printf '%s%s [y/N]%s ' "$C_BOLD" "$1" "$C_END" >&3
  fi
  IFS= read -r __in <&3 || __in=""
  case "$__in" in
    ""|y|Y|yes|YES|Yes) [ "$__def" = "default_y" ] && return 0 || return 1 ;;
    *)                  [ "$__def" = "default_y" ] && return 1 || return 0 ;;
  esac
}

trap 'exec 3<&- 2>/dev/null || true' EXIT

echo "🦁 TarelGo AIA — Autonomous Intelligence Agents, the pride installer"
say "no Docker · no new open ports by default · ~200 MB RAM at rest"
say "installer v${INSTALLER_VERSION} · installing ref '${GIT_REF}' from ${REPO_URL}"

# ------------------------------------------------------------------ pre-flight
say "pre-flight checks..."

[ "$(uname -s)" = "Linux" ] || die "this installer targets Linux servers (your OS: $(uname -s))"

APT=""
if command -v apt-get >/dev/null 2>&1; then
  APT="apt-get"
fi

MISSING=""
command -v git >/dev/null 2>&1 || MISSING="$MISSING git"
if ! command -v python3 >/dev/null 2>&1; then
  MISSING="$MISSING python3"
else
  if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    die "python3 $(python3 -V 2>&1 | cut -d' ' -f2) is too old — AIA needs 3.10+. Install a newer python3 first."
  fi
  python3 -c 'import venv' 2>/dev/null || MISSING="$MISSING python3-venv"
fi
if [ -n "$MISSING" ]; then
  if [ "$NO_APT" -eq 1 ]; then
    die "missing:$MISSING — install them manually (--no-apt forbids the package manager)"
  fi
  if [ -z "$APT" ]; then
    die "missing:$MISSING — install git + python3 (3.10+) + python3-venv with your package manager, then re-run"
  fi
  SUDO=""
  if [ "$(id -u)" -ne 0 ]; then
    command -v sudo >/dev/null 2>&1 || die "missing:$MISSING and no sudo — install them as root, then re-run"
    SUDO="sudo"
  fi
  say "installing system packages:$MISSING (one-time, via $APT)"
  if [ "$DRY_RUN" -eq 1 ]; then
    say "[dry-run] would run: $SUDO apt-get update && $SUDO apt-get install -y$MISSING"
  else
    $SUDO env DEBIAN_FRONTEND=noninteractive apt-get update -y >/dev/null \
      || warn "apt-get update failed — trying to install anyway"
    $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y$MISSING >/dev/null \
      || die "could not install:$MISSING — install manually and re-run"
  fi
  ok "system packages ready"
fi

# free disk on the target filesystem (venv + repo + data: ~400 MB to be safe)
CHECK_DIR="$(dirname -- "${AIA_PATH:-$DEFAULT_PATH}")"
[ -d "$CHECK_DIR" ] || CHECK_DIR="."
FREE_KB="$(df -Pk "$CHECK_DIR" | awk 'NR==2{print $4}')"
[ "${FREE_KB:-0}" -ge 512000 ] || die "less than 500 MB free on $(df -Pk "$CHECK_DIR" | awk 'NR==2{print $6}') — free some space first (have $((FREE_KB/1024)) MB)"

# RAM advice (a 2 GB VPS is plenty; warn only on tiny boxes without swap)
MEM_KB="$(awk '/MemTotal/{print $2}' /proc/meminfo 2>/dev/null || echo 0)"
SWAP_KB="$(awk '/SwapTotal/{print $2}' /proc/meminfo 2>/dev/null || echo 0)"
if [ "$MEM_KB" -lt 1200000 ] && [ "$SWAP_KB" -eq 0 ]; then
  warn "less than 1.2 GB RAM and no swap — consider a 1 GB swapfile: sudo fallocate -l 1G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile"
fi

# ------------------------------------------------------------------ questions
if [ -z "$AIA_PATH" ]; then
  AIA_PATH="$(ask AIA_PATH "Where to install AIA?" "$DEFAULT_PATH")"
fi
case "$AIA_PATH" in
  /*) ;;  # absolute — fine
  *) die "the install path must be absolute (got: $AIA_PATH)" ;;
esac
case "$AIA_PATH" in
  "/"|"/etc"|"/usr"|"/usr/*"|"/bin"|"/boot"|"/dev"|"/proc"|"/sys"|"/var"|"/lib")
    die "refusing to install into a system directory — pick something like $DEFAULT_PATH" ;;
esac

if ! [ "$AIA_PORT" -ge 1 ] 2>/dev/null || ! [ "$AIA_PORT" -le 65535 ] 2>/dev/null; then
  AIA_PORT="$(ask AIA_PORT "Port for the panel (1-65535)?" "8000")"
  { [ "$AIA_PORT" -ge 1 ] && [ "$AIA_PORT" -le 65535 ]; } 2>/dev/null || die "invalid port: $AIA_PORT"
fi

if [ -z "$AIA_TZ" ]; then
  TZ_NOW="$(timedatectl show -p Timezone --value 2>/dev/null || head -n1 /etc/timezone 2>/dev/null || echo "UTC")"
  [ -n "$TZ_NOW" ] || TZ_NOW="UTC"
  AIA_TZ="$(ask AIA_TZ "Timezone (scheduler windows follow it)?" "$TZ_NOW")"
fi

if [ "$INTERACTIVE" -eq 1 ]; then
  BIND_HINT="127.0.0.1 (private — SSH tunnel / reverse proxy)"
  if confirm "Listen on $BIND_HINT? (no = all interfaces 0.0.0.0)" default_y; then
    AIA_BIND="127.0.0.1"
  else
    AIA_BIND="0.0.0.0"
    warn "0.0.0.0 exposes the panel to the network — put TLS + auth in front (nginx example ships in deploy/)"
  fi
  if confirm "Seed demo data on first start (a safe loopback connect, 2 AIKI, 1 NEURO)?" default_y; then
    AIA_DEMO=1
  else
    AIA_DEMO=0
  fi
  if systemctl --version >/dev/null 2>&1 && [ -d /run/systemd/system ]; then
    if confirm "Install the systemd service '$SERVICE_NAME' (auto-start on boot)?" default_y; then
      INSTALL_SERVICE=1
    else
      INSTALL_SERVICE=0
    fi
  else
    INSTALL_SERVICE=0
    warn "no systemd detected — I will print the manual start command instead"
  fi
  LLM_CHOICE="$(ask LLM_CHOICE "Add an LLM API key now? gemini / groq / openrouter / Enter=skip" "")"
  case "$LLM_CHOICE" in
    g|G|gemini)   KEY_GEMINI="$(ask_secret "Paste the Gemini API key (input hidden): ")" ;;
    r|R|groq)     KEY_GROQ="$(ask_secret "Paste the Groq API key (input hidden): ")" ;;
    o|O|openrouter) KEY_OPENROUTER="$(ask_secret "Paste the OpenRouter API key (input hidden): ")" ;;
    *)            : ;;
  esac
fi

if [ -z "$RUN_AS" ]; then
  RUN_AS="$DEFAULT_USER"
fi
if [ "$(id -u)" -ne 0 ]; then
  [ "$RUN_AS" = "$(id -un)" ] || warn "not root: the service will run as $(id -un), --run-as is ignored"
  RUN_AS="$(id -un)"
fi
if [ "$(id -u)" -eq 0 ] && [ "$AIA_PORT" -lt 1024 ]; then
  warn "port $AIA_PORT is privileged — the unprivileged service user '$RUN_AS' cannot bind it (use 1024+)"
fi

# port free?
if [ "$DRY_RUN" -eq 0 ]; then
  python3 - "$AIA_BIND" "$AIA_PORT" <<'PY' || die "port $AIA_PORT on $AIA_BIND is already in use — free it or pass --port N"
import socket, sys
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
# mirror uvicorn (SO_REUSEADDR): only a REALLY bound port counts as busy
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
try:
    s.bind((sys.argv[1], int(sys.argv[2])))
except OSError:
    sys.exit(1)
finally:
    s.close()
PY
fi

# ------------------------------------------------------------------ existing install?
if [ -f "$AIA_PATH/aia/web/app.py" ]; then
  say "an AIA install already exists at $AIA_PATH"
  [ -f "$AIA_PATH/deploy-my.sh" ] || die "an AIA-looking install exists but has no deploy-my.sh — update it manually"
  if [ "$DRY_RUN" -eq 1 ]; then
    say "[dry-run] would offer the update: bash $AIA_PATH/deploy-my.sh --yes"
    exit 0
  fi
  if confirm "Update it now with deploy-my.sh (backup -> merge-pull -> pip -> restart -> health)?" default_y; then
    exec bash "$AIA_PATH/deploy-my.sh" --yes
  fi
  die "then choose a different --path (the existing install was left untouched)"
fi
if [ "$DRY_RUN" -eq 1 ]; then
  # resolve the path WITHOUT creating anything
  AIA_PATH="$(cd "$(dirname "$AIA_PATH")" && pwd)/$(basename "$AIA_PATH")"
else
  [ -e "$AIA_PATH" ] || mkdir -p "$AIA_PATH" || die "cannot create $AIA_PATH"
  [ -d "$AIA_PATH" ] || die "$AIA_PATH exists but is not a directory"
  if [ -n "$(ls -A "$AIA_PATH" 2>/dev/null)" ]; then
    die "$AIA_PATH is not empty — the installer needs a fresh directory (move your data, or pick another path)"
  fi
  AIA_PATH="$(cd "$AIA_PATH" && pwd)"
fi

# ------------------------------------------------------------------ service user (root runs)
if [ "$(id -u)" -eq 0 ] && [ "$RUN_AS" != "root" ]; then
  if ! id "$RUN_AS" >/dev/null 2>&1; then
    if [ "$DRY_RUN" -eq 0 ]; then
      groupadd --system "$RUN_AS" 2>/dev/null || true
      useradd --system --gid "$RUN_AS" --home-dir "$AIA_PATH" --no-create-home \
              --shell /usr/sbin/nologin "$RUN_AS" 2>/dev/null \
        || die "could not create the system user '$RUN_AS' (exists as a group? pass --run-as root)"
      ok "created the unprivileged service user '$RUN_AS' (no login shell)"
    else
      say "[dry-run] would create the system user '$RUN_AS'"
    fi
  fi
fi
RUN_AS_GROUP="$(id -gn "$RUN_AS" 2>/dev/null || echo "$RUN_AS")"

# ------------------------------------------------------------------ clone
echo "⬇️  Cloning $REPO_URL (ref: $GIT_REF)..."
if [ "$DRY_RUN" -eq 1 ]; then
  say "[dry-run] would run: git clone --branch $GIT_REF $REPO_URL $AIA_PATH"
else
  if command -v git >/dev/null 2>&1; then
    git clone --branch "$GIT_REF" --single-branch "$REPO_URL" "$AIA_PATH" \
      || die "git clone failed — check the URL/ref/network (forks: pass --repo https://github.com/YOU/tarelgo-aia.git)" 2
  else
    die "git disappeared mid-flight?!" 2
  fi
fi

# ------------------------------------------------------------------ venv + pip
echo "📦 Building the virtual environment (this can take a minute)..."
VENV_PIP="$AIA_PATH/.venv/bin/pip"
as_user() {  # run a command as the service user (root runs never root-own the venv)
  if [ "$(id -u)" -eq 0 ] && [ "$RUN_AS" != "root" ]; then
    if command -v runuser >/dev/null 2>&1; then runuser -u "$RUN_AS" -- "$@"; else sudo -u "$RUN_AS" -H -- "$@"; fi
  else
    "$@"
  fi
}
if [ "$DRY_RUN" -eq 1 ]; then
  say "[dry-run] would run: python3 -m venv $AIA_PATH/.venv && $VENV_PIP install -r requirements.txt"
else
  as_user python3 -m venv "$AIA_PATH/.venv" || die "python3 -m venv failed — is python3-venv installed?" 2
  if ! as_user "$VENV_PIP" install --no-input --disable-pip-version-check -q -r "$AIA_PATH/requirements.txt"; then
    warn "quiet pip failed — retrying with full output"
    as_user "$VENV_PIP" install --no-input --disable-pip-version-check -r "$AIA_PATH/requirements.txt" \
      || die "pip install failed — check the output above (network? old distro?)" 2
  fi
fi

# ------------------------------------------------------------------ .env
PANEL_PATH="$(python3 -c 'import secrets; print("panel-" + secrets.token_urlsafe(12))')"
if [ "$DRY_RUN" -eq 1 ]; then
  say "[dry-run] would write $AIA_PATH/.env (0600): host=$AIA_BIND port=$AIA_PORT tz=$AIA_TZ demo=$AIA_DEMO admin-path=$PANEL_PATH keys=$( [ -n "$KEY_GEMINI$KEY_GROQ$KEY_OPENROUTER" ] && echo yes || echo none)"
else
  AIA_DEMO="$AIA_DEMO" AIA_BIND="$AIA_BIND" AIA_PORT="$AIA_PORT" AIA_TZ="$AIA_TZ" \
  PANEL_PATH="$PANEL_PATH" PUBLIC_URL="$PUBLIC_URL" \
  KEY_GEMINI="$KEY_GEMINI" KEY_GROQ="$KEY_GROQ" KEY_OPENROUTER="$KEY_OPENROUTER" \
  python3 - "$AIA_PATH/.env.example" "$AIA_PATH/.env" <<'PY'
import os, sys

src, dst = sys.argv[1], sys.argv[2]
managed = {
    "AIA_HOST": os.environ["AIA_BIND"],
    "AIA_PORT": os.environ["AIA_PORT"],
    "AIA_TIMEZONE": os.environ["AIA_TZ"],
    "AIA_ADMIN_PATH": os.environ["PANEL_PATH"],
    "AIA_DEMO_SEED": os.environ["AIA_DEMO"],
    "AIA_PUBLIC_URL": os.environ["PUBLIC_URL"],
    "GEMINI_API_KEY": os.environ["KEY_GEMINI"],
    "GROQ_API_KEY": os.environ["KEY_GROQ"],
    "OPENROUTER_API_KEY": os.environ["KEY_OPENROUTER"],
}
seen, out = set(), []
with open(src, encoding="utf-8") as fh:
    for line in fh:
        key = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else None
        if key in managed:
            out.append(f"{key}={managed[key]}\n")
            seen.add(key)
        else:
            out.append(line)
for key, val in managed.items():
    if key not in seen:
        out.append(f"{key}={val}\n")
with open(dst, "w", encoding="utf-8") as fh:
    fh.writelines(out)
PY
  chmod 600 "$AIA_PATH/.env"
fi

if [ "$DRY_RUN" -eq 1 ]; then
  ok "dry-run complete — nothing was touched. Re-run without --dry-run to install."
  exit 0
fi

# ownership + runtime perms
if [ "$DRY_RUN" -eq 0 ]; then
  mkdir -p "$AIA_PATH/data"
  chmod 700 "$AIA_PATH/data"
  if [ "$(id -u)" -eq 0 ]; then
    chown -R "$RUN_AS":"$RUN_AS_GROUP" "$AIA_PATH"
    chmod 600 "$AIA_PATH/.env"
  fi
fi

# ------------------------------------------------------------------ systemd unit
UNIT_FILE="/etc/systemd/system/${SERVICE_NAME%.service}.service"
if [ "$INSTALL_SERVICE" -eq 1 ]; then
  if [ ! -f "$AIA_PATH/deploy/tarelgo-aia.service" ]; then
    warn "deploy/tarelgo-aia.service not found in the clone — skipping the service"
    INSTALL_SERVICE=0
  fi
fi
if [ "$INSTALL_SERVICE" -eq 1 ]; then
  CAN_SYSTEMD=0
  if [ -d /run/systemd/system ] && systemctl --version >/dev/null 2>&1; then
    if [ "$(id -u)" -eq 0 ]; then CAN_SYSTEMD=1
    elif command -v sudo >/dev/null 2>&1; then CAN_SYSTEMD=1
    fi
  fi
  if [ "$CAN_SYSTEMD" -eq 0 ]; then
    warn "systemd is not running on this machine — skipping the service (manual start below)"
    INSTALL_SERVICE=0
  fi
fi
if [ "$INSTALL_SERVICE" -eq 1 ]; then
  echo "🔧 Installing the systemd service '$SERVICE_NAME'..."
  if [ "$DRY_RUN" -eq 1 ]; then
    say "[dry-run] would render $UNIT_FILE from deploy/tarelgo-aia.service (User=$RUN_AS, dir=$AIA_PATH, bind=$AIA_BIND:$AIA_PORT) and enable it"
  else
    UNIT_USER="$RUN_AS"; [ "$UNIT_USER" = "root" ] && UNIT_USER="root"
    sed -e "s|/opt/tarelgo-aia|$AIA_PATH|g" \
        -e "s|^User=.*|User=$RUN_AS|" \
        -e "s|^Group=.*|Group=$RUN_AS_GROUP|" \
        -e "s|^ExecStart=.*|ExecStart=$AIA_PATH/.venv/bin/uvicorn aia.web.app:app --host $AIA_BIND --port $AIA_PORT --workers 1 --proxy-headers --forwarded-allow-ips=127.0.0.1|" \
        "$AIA_PATH/deploy/tarelgo-aia.service" > "$UNIT_FILE.tmp"
    case "$AIA_PATH" in
      /home/*|/root/*)
        # ProtectHome=true would lock the service out of a home-directory install
        sed -i "s|^ProtectHome=.*|ProtectHome=read-only|" "$UNIT_FILE.tmp" ;;
    esac
    if [ "$(id -u)" -eq 0 ]; then
      mv "$UNIT_FILE.tmp" "$UNIT_FILE"
    else
      sudo mv "$UNIT_FILE.tmp" "$UNIT_FILE" || die "could not move the unit into /etc/systemd/system" 3
    fi
    if [ "$(id -u)" -eq 0 ]; then
      systemctl daemon-reload && systemctl enable --now "${SERVICE_NAME%.service}" \
        || die "systemctl failed — inspect: journalctl -u ${SERVICE_NAME%.service} -n 30" 3
    else
      sudo systemctl daemon-reload && sudo systemctl enable --now "${SERVICE_NAME%.service}" \
        || die "systemctl failed — inspect: journalctl -u ${SERVICE_NAME%.service} -n 30" 3
    fi
    ok "service enabled and started"
  fi
fi

# ------------------------------------------------------------------ health
APP_VERSION="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$AIA_PATH/aia/config.py" 2>/dev/null | head -n1)"
HEALTH_URL="http://127.0.0.1:${AIA_PORT}/health"
if [ "$INSTALL_SERVICE" -eq 1 ] && [ "$DRY_RUN" -eq 0 ]; then
  say "waiting for /health (up to 90 s)..."
  GOT="$(python3 - "$HEALTH_URL" <<'PY' 2>/dev/null || true
import json, sys, time, urllib.request
deadline = time.time() + 90
while time.time() < deadline:
    try:
        with urllib.request.urlopen(sys.argv[1], timeout=3) as r:
            print(json.load(r).get("version", ""))
            sys.exit(0)
    except Exception:
        time.sleep(2)
PY
)"
  if [ -n "$GOT" ]; then
    ok "health: version $GOT is live"
  else
    die "the service did not become healthy — inspect: journalctl -u ${SERVICE_NAME%.service} -n 50 (the install itself is intact; fix and: sudo systemctl restart ${SERVICE_NAME%.service})" 3
  fi
fi

# ------------------------------------------------------------------ summary
PANEL_URL="http://127.0.0.1:${AIA_PORT}/${PANEL_PATH}"
SVC_NAME="${SERVICE_NAME%.service}"
echo ""
echo "──────────────────────────────────────────────────────────────"
[ -n "$APP_VERSION" ] && echo " 🦁 TarelGo AIA v${APP_VERSION} — installed"
echo ""
echo "   Hidden panel : $PANEL_URL"
if [ "$AIA_BIND" = "127.0.0.1" ]; then
  echo "   From your laptop (SSH tunnel, no open ports):"
  echo "     ssh -L 8080:127.0.0.1:${AIA_PORT} <user>@<your-server>"
  echo "     then open http://localhost:8080/${PANEL_PATH}"
else
  echo "   Exposed on 0.0.0.0:${AIA_PORT} — front it with TLS (deploy/nginx.conf.example)"
  echo "   and remember the firewall: sudo ufw allow ${AIA_PORT}/tcp"
fi
echo ""
echo "   FIRST VISIT: the browser wizard creates your admin passphrase"
echo "   (16+ chars) and TOTP 2FA — scan the QR with any authenticator."
if [ "$INSTALL_SERVICE" -eq 1 ]; then
  echo ""
  echo "   Service      : systemctl status $SVC_NAME"
  echo "   Logs         : journalctl -u $SVC_NAME -f"
  echo "   Update later : sudo bash $AIA_PATH/deploy-my.sh --yes"
else
  echo ""
  echo "   Start manually:"
  echo "     cd $AIA_PATH && .venv/bin/uvicorn aia.web.app:app --host $AIA_BIND --port $AIA_PORT"
fi
echo ""
echo "   Config       : $AIA_PATH/.env (0600)  ·  Data: $AIA_PATH/data/"
echo "   LLM keys     : Settings → LLM providers in the panel (any subset)"
echo "   Docs         : $AIA_PATH/README.md"
echo "──────────────────────────────────────────────────────────────"
echo "✅ Done. Powered by TarelGo — https://tarelgo.com"
exit 0
