#!/usr/bin/env bash
# TarelGo AIA — the Architect's one-line deploy (v2, merge discipline).
#
# Install once (see README -> "Deploy on a VPS"), then every update is
# ONE command from anywhere:
#
#   sudo bash deploy-my.sh --yes
#   sudo bash deploy-my.sh --dir /opt/tarelgo-aia --service tarelgo-aia --yes
#
# Parameters on the fly (flags win over env vars, env wins over defaults):
#
#   --dir PATH          install directory
#                       (default: auto-detect — script's own dir, $AIA_DIR,
#                        /opt/tarelgo-aia; the first dir containing
#                        aia/web/app.py + requirements.txt wins)
#   --service NAME      systemd unit to restart (default $AIA_SERVICE,
#                       else tarelgo-aia); --no-service skips the restart
#   --branch NAME       branch to pull (default $AIA_BRANCH, else main)
#   --health-url URL    liveness probe (default: http://127.0.0.1:<port>/health,
#                       port read from the unit's ExecStart, else 8000)
#   --health-timeout N  seconds to wait for /health after restart (default 60)
#   --pip               run pip even if requirements.txt did not change
#   --skip-pip          never run pip
#   --no-backup         skip the pre-deploy backup
#   --no-rollback       disable the automatic rollback when /health stays down
#   --force             deploy even with a dirty git tree (the dirt is stashed)
#   --no-restart        fetch + pip + perms, but do not restart the service
#   --dry-run           print the plan, touch nothing
#   -y, --yes           non-interactive (no confirmation prompt; safe for cron)
#   -h, --help          this help
#
# What it does, in order:
#   1. finds the install and takes a single-instance lock (two deploys
#      can never interleave);
#   2. pre-flight: git repo, branch, remote, free disk, systemd unit;
#   3. backs up the code + the SQLite DB into <dir>/backups/ (keeps 5);
#   4. git fetch + git pull --no-rebase — MERGE discipline, a rebase can
#      never happen even if the local git config asks for one;
#   5. refreshes the venv ONLY when requirements.txt actually changed
#      (--pip forces, --skip-pip skips); on a root run pip executes as the
#      service user, so the venv never becomes root-owned;
#   6. fixes runtime permissions (.env 600, data/ 700, master.key 600);
#   7. restarts the service and watches /health until it answers with the
#      version of the freshly deployed tree;
#   8. if /health never comes up: automatic rollback — git reset --hard to
#      the previous commit (local operation, the published history is not
#      rewritten), pip if needed, one more restart, one more health watch
#      (--no-rollback to disable; the backup from step 3 stays either way).
#
# Exit codes: 0 ok · 1 refusal/pre-flight · 2 git failure · 3 deploy failed
# (service unhealthy; with rollback: rolled back and running the old code).
#
# Powered by TarelGo — https://tarelgo.com

set -euo pipefail

# ------------------------------------------------------------------ output
say()  { printf '[deploy] %s\n' "$*"; }
ok()   { printf '[deploy] \033[32m%s\033[0m\n' "$*"; }
warn() { printf '[deploy] \033[33m%s\033[0m\n' "$*"; }
die()  { printf '[deploy] \033[31mERROR: %s\033[0m\n' "$*" >&2; exit "${2:-1}"; }

USAGE=$(sed -n '2,54p' "$0" 2>/dev/null || true)

# ------------------------------------------------------------------ args
AIA_DIR="${AIA_DIR:-}"
SERVICE="${AIA_SERVICE:-tarelgo-aia}"
BRANCH="${AIA_BRANCH:-main}"
HEALTH_URL="${AIA_HEALTH_URL:-}"
HEALTH_TIMEOUT=60
DO_PIP="auto"          # auto | force | skip
DO_BACKUP=1
DO_ROLLBACK=1
DO_RESTART=1
FORCE_DIRTY=0
ASSUME_YES=0
DRY_RUN=0
BACKUP_KEEP=5
MIN_FREE_KB=204800     # 200 MB

while [ $# -gt 0 ]; do
  case "$1" in
    --dir)            [ $# -ge 2 ] || die "--dir needs a path"; AIA_DIR="$2"; shift ;;
    --service)        [ $# -ge 2 ] || die "--service needs a name"; SERVICE="$2"; shift ;;
    --no-service)     DO_RESTART=0 ;;
    --branch)         [ $# -ge 2 ] || die "--branch needs a name"; BRANCH="$2"; shift ;;
    --health-url)     [ $# -ge 2 ] || die "--health-url needs a URL"; HEALTH_URL="$2"; shift ;;
    --health-timeout) [ $# -ge 2 ] || die "--health-timeout needs seconds"; HEALTH_TIMEOUT="$2"; shift ;;
    --pip)            DO_PIP="force" ;;
    --skip-pip)       DO_PIP="skip" ;;
    --no-backup)      DO_BACKUP=0 ;;
    --no-rollback)    DO_ROLLBACK=0 ;;
    --force)          FORCE_DIRTY=1 ;;
    --no-restart)     DO_RESTART=0 ;;
    --dry-run)        DRY_RUN=1 ;;
    -y|--yes)         ASSUME_YES=1 ;;
    -h|--help)        printf '%s\n' "$USAGE"; exit 0 ;;
    *)                die "unknown argument: $1 (see --help)" ;;
  esac
  shift
done

# ------------------------------------------------------------------ locate
if [ -z "$AIA_DIR" ]; then
  SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
  for cand in "$SCRIPT_DIR" "${AIA_DIR:-}" /opt/tarelgo-aia; do
    [ -n "$cand" ] || continue
    if [ -f "$cand/aia/web/app.py" ] && [ -f "$cand/requirements.txt" ]; then
      AIA_DIR="$cand"; break
    fi
  done
fi
[ -n "$AIA_DIR" ] || die "install dir not found — pass --dir /path/to/tarelgo-aia"
[ -f "$AIA_DIR/aia/web/app.py" ] || die "not an AIA install (aia/web/app.py missing in $AIA_DIR)"
[ -f "$AIA_DIR/requirements.txt" ] || die "requirements.txt missing in $AIA_DIR"
AIA_DIR="$(cd "$AIA_DIR" && pwd)"

# ------------------------------------------------------------------ lock
mkdir -p /tmp 2>/dev/null || true
exec 9>/tmp/tarelgo-aia-deploy.lock
if command -v flock >/dev/null 2>&1; then
  flock -n 9 || die "another deploy is already running (lock: /tmp/tarelgo-aia-deploy.lock)"
fi

run() {  # mutation wrapper for --dry-run
  if [ "$DRY_RUN" -eq 1 ]; then say "[dry-run] would run: $*"; else "$@"; fi
}

# ------------------------------------------------------------------ pre-flight
echo "🚀 Deploying TarelGo AIA from $AIA_DIR"
say "pre-flight checks..."

command -v git >/dev/null 2>&1 || die "git not found on PATH"
git -C "$AIA_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1 \
  || die "$AIA_DIR is not a git checkout (use the release zip flow: update_vps_*.sh)"
GIT_TOP="$(git -C "$AIA_DIR" rev-parse --show-toplevel 2>/dev/null || true)"
[ "$GIT_TOP" = "$AIA_DIR" ] \
  || die "the git checkout root is '$GIT_TOP', not $AIA_DIR — deploy the directory git manages (avoids half-updates)"

CURRENT_BRANCH="$(git -C "$AIA_DIR" rev-parse --abbrev-ref HEAD 2>/dev/null || echo "?")"
[ "$CURRENT_BRANCH" = "$BRANCH" ] || die "checkout is on '$CURRENT_BRANCH', deploy expects '$BRANCH' (pass --branch $CURRENT_BRANCH)"

if git -C "$AIA_DIR" remote get-url origin >/dev/null 2>&1; then
  say "remote: $(git -C "$AIA_DIR" remote get-url origin)"
else
  warn "no 'origin' remote — git pull will be skipped, only pip/perms/restart run"
fi

FREE_KB="$(df -Pk "$AIA_DIR" | awk 'NR==2{print $4}')"
[ "${FREE_KB:-0}" -ge "$MIN_FREE_KB" ] || die "less than 200 MB free on $(df -Pk "$AIA_DIR" | awk 'NR==2{print $6}') — clean up before deploying (have ${FREE_KB} KB)"

HAVE_SYSTEMD=0
if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files "$SERVICE.service" >/dev/null 2>&1 \
   && [ -n "$(systemctl list-unit-files "$SERVICE.service" --no-legend 2>/dev/null || true)" ]; then
  HAVE_SYSTEMD=1
  UNIT_USER="$(systemctl show -p User --value "$SERVICE" 2>/dev/null || true)"
  UNIT_PORT="$(systemctl cat "$SERVICE" 2>/dev/null | sed -n 's/.*--port \([0-9][0-9]*\).*/\1/p' | head -n1)"
else
  warn "systemd unit '$SERVICE' not found — restart will be skipped (use --service or --no-service to silence)"
fi
[ -n "${UNIT_PORT:-}" ] || UNIT_PORT="8000"
[ -n "$HEALTH_URL" ] || HEALTH_URL="http://127.0.0.1:${UNIT_PORT}/health"

if [ "$DO_RESTART" -eq 1 ] && [ "$HAVE_SYSTEMD" -eq 0 ]; then
  warn "no systemd unit — continuing without a restart (--no-service implied)"
  DO_RESTART=0
fi

# service user: the unit's User wins, else the owner of the install dir
SVC_USER="${UNIT_USER:-$(stat -c '%U' "$AIA_DIR" 2>/dev/null || echo root)}"
SVC_GROUP="$(id -gn "$SVC_USER" 2>/dev/null || echo "$SVC_USER")"
say "install: $AIA_DIR · branch: $BRANCH · service: ${SERVICE}${DO_RESTART:+ (restart)} · pip user: $SVC_USER"

# dirty tree?
DIRTY="$(git -C "$AIA_DIR" status --porcelain -- . ':(exclude)backups' ':(exclude)data' 2>/dev/null || true)"
if [ -n "$DIRTY" ]; then
  if [ "$FORCE_DIRTY" -eq 1 ]; then
    warn "dirty tree — stashing local changes (deploy-my auto-stash)"
    # Same pathspec as the dirty check above: backups/ and data/ are RUNTIME
    # directories (deploy tarballs, the live SQLite DB). They are untracked
    # by design — a bare `stash push -u` would swallow them into the stash
    # and the node would boot with an empty data dir after --force.
    run git -C "$AIA_DIR" stash push -u -m "deploy-my auto-stash $(date +%Y%m%d-%H%M%S)" \
        -- . ':(exclude)backups' ':(exclude)data'
  else
    printf '%s\n' "$DIRTY" | head -n 5 | sed 's/^/[deploy]   dirty: /'
    die "the git tree has local changes — commit them, or re-run with --force (the dirt gets stashed)"
  fi
fi

# ------------------------------------------------------------------ plan/confirm
if [ "$DRY_RUN" -eq 1 ]; then
  say "DRY-RUN: backup$( [ "$DO_BACKUP" -eq 1 ] && echo '' || echo ' SKIPPED') → pull origin/$BRANCH (merge) → pip ($DO_PIP) → perms → restart$( [ "$DO_RESTART" -eq 1 ] && echo '' || echo ' SKIPPED') → $HEALTH_URL"
elif [ "$ASSUME_YES" -ne 1 ] && [ -t 0 ]; then
  printf '[deploy] proceed? [Enter=yes, Ctrl-C=no] '
  read -r _
fi

# ------------------------------------------------------------------ backup
STAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP_DIR="$AIA_DIR/backups"
mkdir -p "$BACKUP_DIR"
if [ "$DO_BACKUP" -eq 1 ]; then
  echo "📦 Backing up code + DB..."
  TARBALL="$BACKUP_DIR/deploy-pre-$STAMP.tar.gz"
  run tar -czf "$TARBALL" -C "$AIA_DIR" \
      --exclude='.venv' --exclude='backups' --exclude='data' . 2>/dev/null || true
  for dbf in aia.db aia.db-wal aia.db-shm; do
    [ -f "$AIA_DIR/data/$dbf" ] && run cp "$AIA_DIR/data/$dbf" "$BACKUP_DIR/deploy-pre-$STAMP.$dbf"
  done
  run chown -R "$SVC_USER":"$SVC_GROUP" "$BACKUP_DIR" 2>/dev/null || true
  # keep the newest BACKUP_KEEP deploy backups, delete the rest
  if [ "$DRY_RUN" -ne 1 ]; then
    ls -1t "$BACKUP_DIR"/deploy-pre-*.tar.gz 2>/dev/null | tail -n +$((BACKUP_KEEP + 1)) | while IFS= read -r old; do
      base="${old%.tar.gz}"; rm -f "$old" "$base".aia.db "$base".aia.db-wal "$base".aia.db-shm
    done
  fi
  ok "backup: $TARBALL"
else
  warn "backup skipped (--no-backup)"
fi

# ------------------------------------------------------------------ git (merge!)
OLD_HEAD="$(git -C "$AIA_DIR" rev-parse HEAD 2>/dev/null || true)"
PULLED=0
if git -C "$AIA_DIR" remote get-url origin >/dev/null 2>&1; then
  echo "⬇️  git pull (merge discipline, no rebase)..."
  run git -C "$AIA_DIR" fetch origin "$BRANCH"
  if ! run git -C "$AIA_DIR" pull --no-rebase origin "$BRANCH"; then
    die "git pull failed (merge conflict or network). Fix manually or restore the backup. Nothing was restarted." 2
  fi
  NEW_HEAD="$(git -C "$AIA_DIR" rev-parse HEAD 2>/dev/null || echo "$OLD_HEAD")"
  if [ "$NEW_HEAD" != "$OLD_HEAD" ]; then
    PULLED=1
    ok "code updated: $(git -C "$AIA_DIR" log --oneline -1)"
  else
    ok "already up to date ($NEW_HEAD)"
  fi
else
  NEW_HEAD="$OLD_HEAD"
fi

# ------------------------------------------------------------------ pip (smart)
PIP_RAN=0
if [ "$DO_PIP" != "skip" ]; then
  REQ_CHANGED=1
  if [ "$PULLED" -eq 0 ] && [ "$DO_PIP" = "auto" ]; then
    REQ_CHANGED=0   # nothing new arrived, nothing to install
  elif [ -n "$OLD_HEAD" ] && git -C "$AIA_DIR" cat-file -e "$OLD_HEAD:requirements.txt" 2>/dev/null \
    && git -C "$AIA_DIR" cat-file -e "$NEW_HEAD:requirements.txt" 2>/dev/null \
    && [ "$(git -C "$AIA_DIR" show "$OLD_HEAD:requirements.txt")" = "$(git -C "$AIA_DIR" show "$NEW_HEAD:requirements.txt")" ]; then
    REQ_CHANGED=0
  fi
  if [ "$REQ_CHANGED" -eq 1 ] || [ "$DO_PIP" = "force" ]; then
    echo "📦 Refreshing the venv..."
    VENV_PIP="$AIA_DIR/.venv/bin/pip"
    [ -x "$VENV_PIP" ] || die "venv not found at $AIA_DIR/.venv — create it once: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
    if [ "$(id -u)" -eq 0 ] && [ "$SVC_USER" != "root" ] && id "$SVC_USER" >/dev/null 2>&1; then
      if command -v runuser >/dev/null 2>&1; then
        run runuser -u "$SVC_USER" -- "$VENV_PIP" install --no-input --disable-pip-version-check -q -r "$AIA_DIR/requirements.txt" || PIP_FALLBACK=1
      else
        run sudo -u "$SVC_USER" -H "$VENV_PIP" install --no-input --disable-pip-version-check -q -r "$AIA_DIR/requirements.txt" || PIP_FALLBACK=1
      fi
      if [ "${PIP_FALLBACK:-0}" -eq 1 ]; then
        warn "pip as $SVC_USER failed — retrying as the current user (the venv may be root-owned; consider: chown -R $SVC_USER $AIA_DIR/.venv)"
        run "$VENV_PIP" install --no-input --disable-pip-version-check -q -r "$AIA_DIR/requirements.txt"
      fi
    else
      run "$VENV_PIP" install --no-input --disable-pip-version-check -q -r "$AIA_DIR/requirements.txt"
    fi
    PIP_RAN=1
    ok "dependencies refreshed"
  else
    say "requirements.txt unchanged since the previous commit — pip skipped (--pip to force)"
  fi
else
  say "pip skipped (--skip-pip)"
fi

# ------------------------------------------------------------------ perms
if [ "$(id -u)" -eq 0 ] && [ "$DRY_RUN" -eq 0 ]; then
  say "runtime permissions (.env 600, data/ 700, master.key 600)..."
  [ -f "$AIA_DIR/.env" ] && chmod 600 "$AIA_DIR/.env"
  if [ -d "$AIA_DIR/data" ]; then
    chown -R "$SVC_USER":"$SVC_GROUP" "$AIA_DIR/data" 2>/dev/null || true
    chmod 700 "$AIA_DIR/data" 2>/dev/null || true
    [ -f "$AIA_DIR/data/master.key" ] && chmod 600 "$AIA_DIR/data/master.key"
  fi
  chown -R "$SVC_USER":"$SVC_GROUP" "$BACKUP_DIR" 2>/dev/null || true
fi

# ------------------------------------------------------------------ helpers
code_version() {
  sed -n 's/^VERSION = "\(.*\)"/\1/p' "$AIA_DIR/aia/config.py" 2>/dev/null | head -n1
}

health_version() {
  python3 - "$HEALTH_URL" <<'PY' 2>/dev/null || true
import json, sys, urllib.request
try:
    with urllib.request.urlopen(sys.argv[1], timeout=5) as r:
        print(json.load(r).get("version", ""))
except Exception:
    pass
PY
}

wait_health() {  # $1 = expected version ("" = any), $2 = seconds
  local want="$1" deadline=$(( $(date +%s) + $2 )) got=""
  while [ "$(date +%s)" -lt "$deadline" ]; do
    got="$(health_version)"
    if [ -n "$got" ] && { [ -z "$want" ] || [ "$got" = "$want" ]; }; then
      printf '%s' "$got"; return 0
    fi
    sleep 2
  done
  printf '%s' "$got"; return 1
}

restart_service() {
  if [ "$(id -u)" -eq 0 ]; then
    run systemctl restart "$SERVICE"
  elif command -v sudo >/dev/null 2>&1; then
    run sudo -n systemctl restart "$SERVICE" || die "sudo could not restart $SERVICE — run the deploy as root, or allow it: $SERVICE ALL=(root) NOPASSWD: /usr/bin/systemctl restart $SERVICE"
  else
    die "cannot restart $SERVICE: not root and no sudo" 3
  fi
}

# ------------------------------------------------------------------ restart + health
WANT_VER="$(code_version)"
if [ "$DO_RESTART" -eq 1 ]; then
  echo "🔄 Restarting $SERVICE..."
  restart_service
  if GOT_VER="$(wait_health "$WANT_VER" "$HEALTH_TIMEOUT")"; then
    ok "health: version $GOT_VER — deployed"
  elif [ "$DO_ROLLBACK" -eq 1 ] && [ "$PULLED" -eq 1 ]; then
    warn "health did not report $WANT_VER in ${HEALTH_TIMEOUT}s — rolling back to $OLD_HEAD"
    run git -C "$AIA_DIR" reset --hard "$OLD_HEAD"
    if [ "$PIP_RAN" -eq 1 ]; then
      run "$AIA_DIR/.venv/bin/pip" install --no-input --disable-pip-version-check -q -r "$AIA_DIR/requirements.txt" 2>/dev/null || true
    fi
    restart_service
    WANT_VER="$(code_version)"
    if GOT_VER="$(wait_health "$WANT_VER" "$HEALTH_TIMEOUT")"; then
      warn "rolled back to $OLD_HEAD — the new commit failed its health check; inspect: journalctl -u $SERVICE -n 50"
      warn "the new code is still fetched; re-deploy after fixing (exit 3)"
      exit 3
    else
      die "rollback restart also unhealthy — restore the backup manually: tar -xzf $BACKUP_DIR/deploy-pre-$STAMP.tar.gz -C $AIA_DIR (keep .env, data/, .venv, backups/); then: systemctl restart $SERVICE" 3
    fi
  else
    die "health did not come up at $HEALTH_URL — inspect: journalctl -u $SERVICE -n 50 (backup: $BACKUP_DIR/deploy-pre-$STAMP.tar.gz)" 3
  fi
else
  GOT_VER="$(health_version)"
  if [ -n "$GOT_VER" ]; then
    say "no restart (--no-restart): running instance reports version $GOT_VER, tree has $WANT_VER"
  else
    warn "no restart; $HEALTH_URL did not answer (is the service running?)"
  fi
fi

echo "✅ Done! Powered by TarelGo"
