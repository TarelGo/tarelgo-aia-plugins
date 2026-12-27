"""TarelGo AIA — OAuth 2.1 for external agents (v0.9.99).

The inbound door for OTHER AI agents that want to drive this instance
(submit tasks, answer HITL approvals, read skills/events) without holding
an admin session. Authorization Code + PKCE (S256 only — plain is refused,
per OAuth 2.1), opaque bearer tokens stored SHA-256-hashed in kv, refresh
token rotation with reuse detection, per-client daily caps.

Threat-fit for the "the kernel is sacred" release:

  - the admin consents INSIDE the hidden panel (argon2 + TOTP session):
    an external agent can never self-authorize — every grant starts with
    a human click;
  - scopes are a fixed catalogue, each mapped to exactly one /api/v1 door;
    no scope -> no door; the client cannot request what it was not
    registered with;
  - access tokens live 15 minutes, refresh tokens rotate on every use and
    a REUSED (already-rotated) refresh token revokes the whole token
    family — the stolen-token detection OAuth 2.1 recommends;
  - revocation endpoint (RFC 7009) + client disable kill the family too;
  - every /api/v1 call is audited (actor "oauth:<client_id>") and capped
    per client per day (Unbounded Consumption).

No new dependencies: codes/tokens are kv rows (single-use JSON, lazily
pruned), hashing is stdlib, the panel renders the consent form.
"""
import base64
import hashlib
import json
import secrets
import time

from . import config, db

# Scope catalogue — one scope, one door, nothing else. Keep in sync with
# aia/web/routes_api.py (require_scope).
SCOPES = {
    "tasks:submit":       "POST /api/v1/tasks — create a real kernel task (same guards as plugins)",
    "tasks:read":         "GET /api/v1/tasks/{id}/runs — read runs of one task",
    "approvals:read":     "GET /api/v1/approvals — list pending HITL approvals",
    "approvals:resolve":  "POST /api/v1/approvals/{id}/verdict — apply a human verdict (HITL transport)",
    "skills:read":        "GET /api/v1/skills — list installed skills and read reviewed bodies",
    "skills:install":     "POST /api/v1/skills/import — import a signed .tskill artifact (quarantined unless the publisher key is pinned)",
    "plugins:read":       "GET /api/v1/plugins — bundled plugin catalog (names, versions, actions, count)",
    "events:read":        "GET /api/v1/events — last event-bell entries",
}

CODE_TTL_SEC = 120
ACCESS_TTL_MIN = max(1, int(getattr(config, "OAUTH_ACCESS_TTL_MIN", 15)))
REFRESH_TTL_DAYS = max(1, int(getattr(config, "OAUTH_REFRESH_TTL_DAYS", 14)))
MAX_TOKENS_PER_CLIENT_DAY = max(1, int(getattr(config, "OAUTH_MAX_TOKENS_PER_CLIENT_DAY", 20)))
MAX_API_CALLS_DAY = max(1, int(getattr(config, "OAUTH_MAX_API_CALLS_DAY", 300)))

_CLIENTS_KEY = "oauth_clients"


class OAuthError(ValueError):
    """Public-safe error: the message may reach the external caller, so it
    must never quote internals (same discipline as the ingest door)."""


# ------------------------------------------------------------------- clients
def clients() -> dict:
    try:
        data = json.loads(db.kv_get(_CLIENTS_KEY, "{}"))
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def register_client(name: str, redirect_uris: list[str], scopes: list[str]) -> dict:
    """Public clients only (PKCE, no client_secret) — external AI agents
    cannot keep a secret better than a human can. The admin registers the
    exact redirect URIs; anything else is refused at authorize time."""
    name = name.strip()[:80]
    if not name:
        raise OAuthError("client name is required")
    uris = [u.strip() for u in (redirect_uris or []) if u.strip()]
    if not uris or len(uris) > 8:
        raise OAuthError("1-8 redirect URIs are required")
    for u in uris:
        if not u.startswith(("https://", "http://127.0.0.1", "http://localhost",
                             "urn:ietf:wg:oauth:2.0:oob")):
            raise OAuthError(f"redirect URI must be https or loopback: {u[:60]}")
    wanted = [s for s in (scopes or []) if s]
    if not wanted or any(s not in SCOPES for s in wanted):
        raise OAuthError("scopes must be a subset of the catalogue")
    client_id = "cli_" + secrets.token_hex(8)
    rec = {"client_id": client_id, "name": name, "redirect_uris": uris,
           "scopes": sorted(set(wanted)), "created": _now(),
           "disabled": False, "tokens_today": {"day": "", "n": 0}}
    store = clients()
    store[client_id] = rec
    db.kv_set(_CLIENTS_KEY, json.dumps(store, ensure_ascii=False))
    db.event("info", "oauth", f"oauth client '{name}' registered ({client_id}), scopes: {', '.join(rec['scopes'])}")
    return rec


def delete_client(client_id: str) -> None:
    store = clients()
    if client_id in store:
        name = store.pop(client_id)["name"]
        db.kv_set(_CLIENTS_KEY, json.dumps(store, ensure_ascii=False))
        db.event("warn", "oauth", f"oauth client '{name}' ({client_id}) deleted — its tokens stop working")
        _revoke_family_of_client(client_id)


def set_client_disabled(client_id: str, disabled: bool) -> None:
    store = clients()
    rec = store.get(client_id)
    if not rec:
        raise OAuthError("no such client")
    rec["disabled"] = bool(disabled)
    db.kv_set(_CLIENTS_KEY, json.dumps(store, ensure_ascii=False))
    db.event("warn", "oauth", f"oauth client '{rec['name']}' {'disabled' if disabled else 'enabled'}")
    if disabled:
        _revoke_family_of_client(client_id)


# --------------------------------------------------------------- primitives
def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _today() -> str:
    return time.strftime("%Y-%m-%d")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _kv_get_json(key: str):
    try:
        return json.loads(db.kv_get(key, ""))
    except ValueError:
        return None


def _pkce_s256(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


# ---------------------------------------------------------------- authorize
def validate_authorize_request(client_id: str, redirect_uri: str, scope: str,
                               code_challenge: str, method: str) -> tuple[dict, list[str]]:
    """All authorize-time checks BEFORE the admin sees the consent form."""
    rec = clients().get(client_id)
    if not rec or rec.get("disabled"):
        raise OAuthError("unknown client")
    if redirect_uri not in rec["redirect_uris"]:
        raise OAuthError("redirect_uri is not registered for this client")
    if method != "S256":
        raise OAuthError("code_challenge_method must be S256 (OAuth 2.1)")
    if not code_challenge or len(code_challenge) > 128:
        raise OAuthError("code_challenge is required")
    wanted = [s for s in scope.replace(" ", "").split(",") if s] \
        if "," in scope else [s for s in scope.split() if s]
    if not wanted or any(s not in rec["scopes"] for s in wanted):
        raise OAuthError("requested scope exceeds the client registration")
    return rec, wanted


def issue_code(rec: dict, redirect_uri: str, scopes: list[str],
               code_challenge: str) -> str:
    """Called by the consent POST (admin session + CSRF already verified)."""
    client = clients().get(rec["client_id"])
    if not client or client.get("disabled"):
        raise OAuthError("client was disabled before consent")
    n_key = f"oauth_tokcount:{rec['client_id']}:{_today()}"
    used = int(db.kv_get(n_key, "0"))
    if used >= MAX_TOKENS_PER_CLIENT_DAY:
        db.event("warn", "oauth", f"client '{rec['name']}' hit the daily token cap ({MAX_TOKENS_PER_CLIENT_DAY})")
        raise OAuthError("daily token cap reached for this client")
    code = "oac_" + secrets.token_urlsafe(32)
    db.kv_set(f"oauth_code:{_sha(code)}", json.dumps({
        "client_id": rec["client_id"], "redirect_uri": redirect_uri,
        "scopes": scopes, "challenge": code_challenge,
        "exp": time.time() + CODE_TTL_SEC, "used": False}))
    db.kv_set(n_key, str(used + 1))
    db.event("info", "oauth",
             f"authorization code issued to '{rec['name']}' ({rec['client_id']}) "
             f"for scopes: {', '.join(scopes)}")
    return code


def exchange_code(code: str, client_id: str, redirect_uri: str,
                  verifier: str) -> dict:
    """PKCE exchange: code must be alive, unused, matching client+URI, and
    the verifier must hash to the stored challenge. Single use."""
    key = f"oauth_code:{_sha(code or '')}"
    row = _kv_get_json(key)
    if not row:
        raise OAuthError("invalid authorization code")
    if row["used"] or time.time() > float(row["exp"]):
        db.kv_del(key)
        raise OAuthError("authorization code expired or already used")
    if row["client_id"] != client_id or row["redirect_uri"] != redirect_uri:
        raise OAuthError("authorization code does not match this client")
    if _pkce_s256(verifier or "") != row["challenge"]:
        raise OAuthError("PKCE verification failed")
    db.kv_del(key)  # single use, delete-on-read
    return _issue_token_family(row["client_id"], row["scopes"])


def _issue_token_family(client_id: str, scopes: list[str]) -> dict:
    fam = secrets.token_hex(8)
    return _mint(client_id, scopes, fam)


def _mint(client_id: str, scopes: list[str], fam: str) -> dict:
    access = "tia_" + secrets.token_urlsafe(32)
    refresh = "tir_" + secrets.token_urlsafe(32)
    now = time.time()
    db.kv_set(f"oauth_tok:{_sha(access)}", json.dumps({
        "client_id": client_id, "scopes": scopes, "fam": fam,
        "exp": now + ACCESS_TTL_MIN * 60}))
    db.kv_set(f"oauth_ref:{_sha(refresh)}", json.dumps({
        "client_id": client_id, "scopes": scopes, "fam": fam,
        "exp": now + REFRESH_TTL_DAYS * 86400}))
    return {"access_token": access, "token_type": "Bearer",
            "expires_in": ACCESS_TTL_MIN * 60,
            "refresh_token": refresh, "scope": " ".join(scopes)}


# ------------------------------------------------------------------ refresh
def refresh(refresh_token: str, client_id: str) -> dict:
    """Rotation: the presented refresh token is consumed, a new pair is
    minted in the same family. If an ALREADY-CONSUMED token is presented
    again (reuse), the whole family is revoked — assume theft."""
    key = f"oauth_ref:{_sha(refresh_token or '')}"
    row = _kv_get_json(key)
    if not row:
        # Not found: either garbage or a previously rotated token (reuse).
        _revoke_unknown(client_id)
        raise OAuthError("invalid refresh token")
    if row["client_id"] != client_id:
        raise OAuthError("refresh token does not match this client")
    if time.time() > float(row["exp"]):
        db.kv_del(key)
        raise OAuthError("refresh token expired")
    db.kv_del(key)  # rotate: this exact token is now dead
    return _mint(row["client_id"], row["scopes"], row["fam"])


def _revoke_unknown(client_id: str) -> None:
    """Reuse detection without knowing the family: everything this client
    holds dies. Conservative by design — a live client never presents
    rotated tokens."""
    db.event("warn", "oauth",
             f"refresh token reuse detected for client {client_id} — "
             f"all token families of this client are revoked")
    _revoke_family_of_client(client_id)


def _revoke_family_of_client(client_id: str) -> None:
    """Delete EVERY live access/refresh row of this client (all families).
    Used by reuse detection, client delete and client disable."""
    for table in ("oauth_tok", "oauth_ref"):
        for row in db.q(f"SELECT key, value FROM kv WHERE key LIKE '{table}:%'"):
            try:
                data = json.loads(row["value"])
            except ValueError:
                data = {}
            if data.get("client_id") == client_id:
                db.kv_del(row["key"])


def revoke_token(token: str) -> bool:
    """RFC 7009 best-effort revocation; True if the token existed."""
    for prefix, table in (("tia_", "oauth_tok"), ("tir_", "oauth_ref")):
        if token and token.startswith(prefix):
            key = f"{table}:{_sha(token)}"
            if db.kv_get(key):
                db.kv_del(key)
                return True
    return False


# ----------------------------------------------------------------- verify
def authenticate_bearer(header_value: str) -> tuple[dict | None, list[str], str]:
    """Authorization header -> (client_rec, scopes, "") or (None, [], reason).
    The reason is public-safe (it is sent to external callers)."""
    if not header_value or not header_value.lower().startswith("bearer "):
        return None, [], "bearer token required"
    token = header_value[7:].strip()
    row = _kv_get_json(f"oauth_tok:{_sha(token)}") if token.startswith("tia_") else None
    if not row:
        return None, [], "invalid or expired token"
    if time.time() > float(row["exp"]):
        db.kv_del(f"oauth_tok:{_sha(token)}")
        return None, [], "invalid or expired token"
    rec = clients().get(row["client_id"])
    if not rec or rec.get("disabled"):
        return None, [], "client is disabled"
    return rec, list(row["scopes"]), ""


def check_api_cap(client_id: str) -> bool:
    key = f"oauth_apicount:{client_id}:{_today()}"
    used = int(db.kv_get(key, "0"))
    if used >= MAX_API_CALLS_DAY:
        return False
    db.kv_set(key, str(used + 1))
    return True


def active_tokens_summary() -> dict:
    """Tiny snapshot for the admin page (counts only, never token values)."""
    rows = db.q("SELECT key, value FROM kv WHERE key LIKE 'oauth_tok:%' OR key LIKE 'oauth_ref:%'")
    now = time.time()
    access = refresh = 0
    for r in rows:
        try:
            data = json.loads(r["value"])
            if time.time() > float(data.get("exp", 0)):
                db.kv_del(r["key"])
                continue
        except ValueError:
            db.kv_del(r["key"])
            continue
        access += 1 if r["key"].startswith("oauth_tok:") else 0
        refresh += 1 if r["key"].startswith("oauth_ref:") else 0
    return {"access": access, "refresh": refresh,
            "access_ttl_min": ACCESS_TTL_MIN, "refresh_ttl_days": REFRESH_TTL_DAYS}
