"""TarelGo AIA — Ways Hub core (v1.3.0, TGF v2.5 §7-§8).

External participants (``tgw_``) of the Federation. The rules that never
move:

  - a ``tgw_`` is NOT a node ID: it is issued ONLY by invitation — the
    steward (the program owner, or the Architector acting as steward)
    creates a one-shot invitation inside the panel (that click IS the
    HITL consent, §7: "по приглашению/HITL"); the invitation is claimed
    exactly once and expires;
  - kinds: ``external_client`` (plain API consumer), ``external_provider``
    (becomes a federation member with role provider), ``external_agent``
    (federation member with role consumer);
  - credentials, both per spec: API keys (kid + jkt, TTL, rotation with a
    short grace window — and REUSE DETECTION: a superseded key used after
    its grace window is treated as theft and revokes the whole grant) and
    OAuth 2.1 + PKCE (S256 only, code_verifier 43-128, code TTL <= 10 min,
    one-time, redirect_uri EXACT match, refresh-token rotation whose reuse
    revokes the whole token family);
  - the door is a SANDBOX: a fixed, read-only allowlist of actions; no
    fs, no network, no task submission, nothing kernel-dangerous is ever
    reachable through a tgw_;
  - every door call is recorded in the federation ledger with
    ``via: direct | gate_ai_proxy`` (§8 Ecosystem Connector — anything
    else is refused), from_ref = the tgw_;
  - quotas per tgw_: daily cap (persistent counter) + in-memory token
    bucket, both fail-closed;
  - revocation (steward or Architector, P3-16) is a kill-switch: client +
    every key + every token family die at once, a revocations row and a
    ledger record are written;
  - secrets (invitation tokens, API keys, bearer tokens) are stored
    HASHED only; the plaintext is shown to the steward exactly once.

No new dependencies: hashing is stdlib SHA-256, tokens are
``secrets.token_urlsafe``; the pkce_sessions / quotas / revocations
placeholder tables from the R1 schema carry this feature.
"""
import base64
import hashlib
import json
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

from . import config, db, federation, hub, identity as ident
from . import ledger as ledger_mod

# ------------------------------------------------------------ scope catalogue
# One scope, one door action family, nothing else. The client can never
# use what it was not invited with; the door refuses anything outside the
# intersection of (client scopes) ∩ (allowlist) at call time.
SCOPES = {
    "federation:read": "read federation discovery, membership summary, own certificate",
    "status:read":     "read the node status card (version, uptime-ish facts, plugin count)",
    "events:read":     "read the last event-bell entries (audit bell, filtered)",
}

KINDS = ("external_client", "external_provider", "external_agent")
_VIA = ("direct", "gate_ai_proxy")

WAYS_VERSION = "1.3"
_WAYS_DOC = "tarelgo-ways"


class WaysError(ValueError):
    """Public-safe refusal: the message may reach the external caller."""


class PermissionDenied(PermissionError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _plus(**kw) -> str:
    return (datetime.now(timezone.utc) + timedelta(**kw)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- switches
def enabled() -> bool:
    """Opt-in publication (§7): TARELGO_WAYS_HUB_ENABLED=1."""
    return bool(getattr(config, "TARELGO_WAYS_HUB_ENABLED", False))


def network_open() -> bool:
    """Ways doors ride the federation network slice: core mode + the flag.
    preview promises 'no network doors' — Ways keeps that promise."""
    return enabled() and federation.network_enabled()


def closed_reason() -> str:
    if federation.mode() == "off":
        return "federation off (TARELGO_FEDERATION_MODE=off)"
    if federation.mode() != "core":
        return "TARELGO_FEDERATION_MODE != core"
    if not enabled():
        return "TARELGO_WAYS_HUB_ENABLED != 1"
    return ""


# ---------------------------------------------------------------- buckets
_LIMITS = {          # per spec §6 budgets + per-kgw door limits (fail-closed)
    "ways_redeem": (10, 5),
    "ways_token":  (30, 15),
    "ways_door":   (60, 20),
    "ways_verify": (60, 20),
}
_buckets: dict = {}
_bucket_lock = threading.Lock()


def rate_limit(bucket: str, key: str) -> tuple[bool, int]:
    """Token bucket per (bucket, key). Returns (allowed, retry_after_sec)."""
    rate, burst = _LIMITS.get(bucket, (30, 10))
    now = time.monotonic()
    with _bucket_lock:
        tokens, ts = _buckets.get((bucket, key), (float(burst), now))
        tokens = min(float(burst), tokens + (now - ts) * rate / 60.0)
        if tokens < 1.0:
            retry = int(max(1, (1.0 - tokens) * 60.0 / rate))
            _buckets[(bucket, key)] = (tokens, now)
            return False, retry
        _buckets[(bucket, key)] = (tokens - 1.0, now)
        return True, 0


# ---------------------------------------------------------------- invitations
def create_invitation(kind: str, redirect_uri: str = "", scopes: list | None = None,
                      ttl_hours: int | None = None, display_name: str = "",
                      created_by: str = "steward") -> dict:
    """Steward issues a one-shot invitation (HITL consent, §7). The token is
    returned ONCE here; only its sha256 is stored."""
    if kind not in KINDS:
        raise WaysError(f"kind must be one of {'|'.join(KINDS)}")
    bad = [s for s in (scopes or []) if s not in SCOPES]
    if bad:
        raise WaysError(f"unknown scopes: {'|'.join(bad)} — catalogue: {'|'.join(SCOPES)}")
    if kind == "external_client" and not scopes:
        scopes = ["status:read"]
    if kind in ("external_provider", "external_agent") and not scopes:
        scopes = ["federation:read", "status:read"]
    if not redirect_uri and kind != "external_provider":
        # OAuth 2.1 needs an exact redirect for clients; providers may
        # authenticate by API key only.
        raise WaysError("redirect_uri is required for this kind (OAuth 2.1 exact match)")
    ttl = ttl_hours or config.TARELGO_WAYS_INVITE_TTL_H
    token = "tgwinv_" + secrets.token_urlsafe(24)
    row = {
        "kind": kind,
        "display_name": display_name[:80],
        "redirect_uri": redirect_uri,
        "scopes": json.dumps(sorted(set(scopes or []))),
        "created_by": created_by[:80] or "steward",
        "created_at": _now(),
        "expires_at": _plus(hours=ttl),
    }
    db.ex("INSERT INTO tg_ways_invitations(token_hash,kind,display_name,redirect_uri,"
          "scopes,created_by,created_at,expires_at) VALUES(?,?,?,?,?,?,?,?)",
          [_sha(token), row["kind"], row["display_name"], row["redirect_uri"],
           row["scopes"], row["created_by"], row["created_at"], row["expires_at"]])
    db.event("info", "ways",
             f"ways invitation issued: kind={kind} ttl={ttl}h by {created_by}")
    out = dict(row)
    out["scopes"] = json.loads(row["scopes"])
    out["invitation"] = token          # plaintext: shown once, never stored
    out["expires_in_hours"] = ttl
    return out


def list_invitations(active_only: bool = True) -> list:
    rows = db.q("SELECT * FROM tg_ways_invitations ORDER BY id DESC LIMIT 100")
    out = []
    today = _now()
    for r in rows:
        d = dict(r)
        d["scopes"] = json.loads(d["scopes"] or "[]")
        d["used"] = bool(d["used_at"])
        d["expired"] = bool(d["expires_at"] and d["expires_at"] < today)
        if active_only and (d["used"] or d["expired"]):
            continue
        out.append(d)
    return out


def redeem_invitation(token: str, display_name: str = "", pubkey: str = "") -> dict:
    """Claim the invitation (one-shot, atomic), issue the tgw_ + the first
    API key. Membership: external_provider/external_agent join the LOCAL
    federation (member_kind=external) when one is hosted here."""
    token = (token or "").strip()
    if not token:
        raise WaysError("invitation token required")
    th = _sha(token)
    row = db.one("SELECT * FROM tg_ways_invitations WHERE token_hash=?", [th])
    if not row or row["used_at"]:
        # same answer for unknown and already-claimed: no oracle
        raise WaysError("invitation is not valid (unknown, used or revoked)")
    if row["expires_at"] < _now():
        raise WaysError("invitation expired — ask the steward for a new one")
    claimed = db.ex2("UPDATE tg_ways_invitations SET used_at=? "
                     "WHERE id=? AND (used_at IS NULL OR used_at='')",
                     [_now(), row["id"]])
    if not claimed:
        raise WaysError("invitation is not valid (unknown, used or revoked)")

    tgw = ident.new_tgw()
    scopes = json.loads(row["scopes"] or "[]")
    db.ex("INSERT INTO tg_ways_clients(tgw,kind,display_name,redirect_uri,scopes,"
          "status,pubkey,invited_by,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
          [tgw, row["kind"], (display_name or row["display_name"])[:80],
           row["redirect_uri"], row["scopes"], "active", pubkey[:4000],
           row["created_by"], _now()])
    key = issue_api_key(tgw)
    out = {
        "ok": True, "tgw": tgw, "kind": row["kind"],
        "display_name": (display_name or row["display_name"])[:80],
        "api_key": key["api_key"], "kid": key["kid"],
        "key_expires_at": key["expires_at"], "scopes": scopes,
        "note": "the api_key is shown exactly once — store it now",
    }
    # external_provider / external_agent become federation members (§5)
    if row["kind"] in ("external_provider", "external_agent"):
        fed = federation.local_federation()
        if fed:
            role = "provider" if row["kind"] == "external_provider" else "consumer"
            try:
                cert = federation.issue_certificate(
                    fed["tgf"], tgw, instance_id_hash="external:" + tgw,
                    pubkey_pem=pubkey or "", role=role,
                    caps=["ways.door", "federation.read"], ttl_days=365)
                federation.upsert_member(fed["tgf"], tgw, member_kind="external",
                                         role=role, status="active",
                                         display_name=out["display_name"])
                out["membership"] = {"tgf": fed["tgf"], "role": role,
                                     "certificate_id": cert["certificate_hash"][:16]}
                db.event("info", "ways",
                         f"external member joined: {tgw} as {role} of {fed['tgf']}")
            except Exception as exc:  # noqa: BLE001 — membership is best-effort
                out["membership_error"] = str(exc)[:160]
    db.event("info", "ways", f"ways invitation redeemed: {tgw} ({row['kind']})")
    return out


# ---------------------------------------------------------------- API keys
def issue_api_key(tgw: str, rotated_from: str = "") -> dict:
    """One API key: kid (public), plaintext shown once, sha256 at rest."""
    cl = client(tgw)
    if not cl or cl["status"] != "active":
        raise WaysError("client is not active")
    kid = "wk_" + secrets.token_urlsafe(8)
    key = "tgwkey_" + secrets.token_urlsafe(32)
    db.ex("INSERT INTO tg_ways_keys(kid,tgw,key_hash,jkt,rotated_from,status,"
          "created_at,expires_at) VALUES(?,?,?,?,?,?,?,?)",
          [kid, tgw, _sha(key), _sha(key), rotated_from, "active",
           _now(), _plus(days=config.TARELGO_WAYS_APIKEY_TTL_DAYS)])
    return {"kid": kid, "api_key": key, "expires_at": _plus(days=config.TARELGO_WAYS_APIKEY_TTL_DAYS)}


def rotate_api_key(tgw: str, kid: str = "") -> dict:
    """Rotation with a short grace window: the old key stays usable for
    TARELGO_WAYS_KEY_GRACE_SEC, then dies — and if it is USED after the
    grace window, that is theft: the whole grant is revoked.
    kid="" rotates the single active key (refused if there are several —
    the panel passes the kid explicitly in that case)."""
    cl = client(tgw)
    if not cl or cl["status"] != "active":
        raise WaysError("client is not active")
    if not kid:
        act = db.q("SELECT kid FROM tg_ways_keys WHERE tgw=? AND status='active'",
                   [tgw])
        if len(act) != 1:
            raise WaysError("pass the kid explicitly (the client has %d active keys)"
                            % len(act))
        kid = act[0]["kid"]
    old = db.one("SELECT * FROM tg_ways_keys WHERE kid=? AND tgw=?", [kid, tgw])
    if not old or old["status"] != "active":
        raise WaysError("kid is not an active key of this client")
    db.ex("UPDATE tg_ways_keys SET status='superseded', superseded_at=? WHERE kid=?",
          [_now(), kid])
    fresh = issue_api_key(tgw, rotated_from=kid)
    db.event("info", "ways", f"api key rotated for {tgw}: {kid} -> {fresh['kid']} "
             f"(grace {config.TARELGO_WAYS_KEY_GRACE_SEC}s)")
    return fresh


def _touch(tgw: str) -> None:
    """Last-seen + call counters (the daily one resets by date compare)."""
    today = _now()[:10]
    db.ex("UPDATE tg_ways_clients SET last_seen=?, calls_total=calls_total+1, "
          "calls_today=CASE WHEN calls_day=? THEN calls_today+1 ELSE 1 END, "
          "calls_day=? WHERE tgw=?", [_now(), today, today, tgw])


def authenticate_api_key(presented: str) -> dict | None:
    """API-key auth with reuse detection. Returns the principal (dict with
    tgw/kind/scopes/auth='api_key') or None (any failure -> 401 upstream).
    A SUPERSEDED key used after its grace window revokes the whole grant
    (stolen-key discipline, §7: reuse detection -> revoke the grant)."""
    presented = (presented or "").strip()
    if not presented:
        return None
    kh = _sha(presented)
    row = db.one("SELECT * FROM tg_ways_keys WHERE key_hash=?", [kh])
    if not row:
        return None
    cl = client(row["tgw"])
    if not cl or cl["status"] != "active":
        return None
    if row["status"] == "revoked":
        return None
    if row["expires_at"] and row["expires_at"] < _now():
        db.ex("UPDATE tg_ways_keys SET status='revoked' WHERE kid=?", [row["kid"]])
        return None
    if row["status"] == "superseded":
        grace_end = row["superseded_at"]  # ISO compare below
        grace = config.TARELGO_WAYS_KEY_GRACE_SEC
        if not grace_end:
            return None
        t = datetime.strptime(grace_end, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc) + timedelta(seconds=grace)
        if datetime.now(timezone.utc) > t:
            db.event("warn", "security",
                     f"WAYS REUSE DETECTION: superseded key {row['kid']} of "
                     f"{row['tgw']} used after the grace window — grant revoked")
            revoke_grant(row["tgw"], by="kernel.reuse-detection",
                         reason="superseded api key used after grace window")
            return None
        # within grace: transparent rotation — accept
    _touch(row["tgw"])
    return {"tgw": cl["tgw"], "kind": cl["kind"], "scopes": cl["scopes"],
            "kid": row["kid"], "auth": "api_key"}


def keys_of(tgw: str) -> list:
    rows = db.q("SELECT kid,rotated_from,superseded_at,status,created_at,expires_at "
                "FROM tg_ways_keys WHERE tgw=? ORDER BY created_at DESC", [tgw])
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- OAuth 2.1 + PKCE
def _s256(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())\
        .rstrip(b"=").decode()


def oauth_authorize(client_id: str, code_challenge: str, method: str,
                    redirect_uri: str, scope: str = "") -> dict:
    """Authorization-code start. S256 ONLY (plain is refused, OAuth 2.1);
    redirect_uri EXACT match; scope must be a subset of the client's
    invited scopes; the code is one-shot, stored hashed, TTL <= 10 min."""
    if method != "S256":
        raise WaysError("code_challenge_method must be S256 (plain is refused)")
    cl = client(client_id)
    if not cl or cl["status"] != "active":
        raise WaysError("unknown or inactive client_id")
    if not cl["redirect_uri"]:
        raise WaysError("this client has no registered redirect_uri — OAuth refused")
    if (redirect_uri or "") != cl["redirect_uri"]:
        raise WaysError("redirect_uri does not match the registered one (exact match)")
    want = [s for s in (scope or "").split() if s]
    have = cl["scopes"]
    if not want or any(s not in have for s in want):
        raise WaysError("scope refused: the client can only use its invited scopes")
    if not (43 <= len(code_challenge) <= 128):
        raise WaysError("code_challenge length must be 43-128")
    code = "tgwcode_" + secrets.token_urlsafe(24)
    ttl = config.TARELGO_WAYS_CODE_TTL_SEC
    db.ex("INSERT OR REPLACE INTO pkce_sessions(session_id,code_verifier_enc,"
          "code_challenge,expires_at) VALUES(?,?,?,?)",
          [_sha(code), "", code_challenge,
           (datetime.now(timezone.utc) + timedelta(seconds=ttl))
           .strftime("%Y-%m-%dT%H:%M:%SZ")])
    db.event("info", "ways", f"oauth authorize: {client_id} scope={' '.join(want)}")
    return {"code": code, "state": "", "expires_in": ttl,
            "scope": " ".join(want)}


def oauth_token(client_id: str, code: str, code_verifier: str,
                redirect_uri: str) -> dict:
    """Authorization-code exchange. One-time code, S256(verifier) must equal
    the stored challenge, verifier 43-128, redirect exact. Issues an access
    token (TTL 15 min) + a refresh token (rotates on every use)."""
    cl = client(client_id)
    if not cl or cl["status"] != "active":
        raise WaysError("unknown or inactive client_id")
    if not code or not code_verifier:
        raise WaysError("code and code_verifier are required")
    if not (43 <= len(code_verifier) <= 128):
        raise WaysError("code_verifier length must be 43-128")
    if (redirect_uri or "") != cl["redirect_uri"]:
        raise WaysError("redirect_uri does not match the registered one (exact match)")
    code_hash = _sha(code)
    sess = db.one("SELECT * FROM pkce_sessions WHERE session_id=?", [code_hash])
    claimed = db.ex2("DELETE FROM pkce_sessions WHERE session_id=?", [code_hash])
    if not claimed or not sess:
        raise WaysError("invalid or already-used code")
    if sess["expires_at"] < _now():
        raise WaysError("code expired — start a new authorization")
    if _s256(code_verifier) != sess["code_challenge"]:
        db.event("warn", "security",
                 f"WAYS pkce mismatch for {client_id} — grant refused")
        raise WaysError("pkce verification failed")
    return _issue_tokens(client_id, cl, scope="")


def _issue_tokens(tgw: str, cl: dict, scope: str = "",
                  family: str | None = None) -> dict:
    # One family = one grant chain: refresh keeps the family, so reuse
    # detection revokes every token the chain ever produced (§7).
    family = family or ("tgwfam_" + secrets.token_urlsafe(12))
    access = "tgwat_" + secrets.token_urlsafe(32)
    refresh = "tgwrt_" + secrets.token_urlsafe(32)
    acc_ttl = config.TARELGO_WAYS_ACCESS_TTL_MIN
    ref_ttl = config.TARELGO_WAYS_REFRESH_TTL_DAYS
    scope = scope or " ".join(cl["scopes"])
    db.ex("INSERT INTO tg_ways_tokens(jti,family,tgw,kind,token_hash,scope,status,"
          "created_at,expires_at) VALUES(?,?,?,?,?,?,?,?,?)",
          [secrets.token_urlsafe(8), family, tgw, "access", _sha(access), scope,
           "active", _now(), _plus(minutes=acc_ttl)])
    db.ex("INSERT INTO tg_ways_tokens(jti,family,tgw,kind,token_hash,scope,status,"
          "created_at,expires_at) VALUES(?,?,?,?,?,?,?,?,?)",
          [secrets.token_urlsafe(8), family, tgw, "refresh", _sha(refresh), scope,
           "active", _now(), _plus(days=ref_ttl)])
    return {"access_token": access, "token_type": "Bearer",
            "expires_in": acc_ttl * 60, "refresh_token": refresh,
            "scope": scope}


def authenticate_token(presented: str) -> dict | None:
    """Bearer access-token auth (OAuth path)."""
    presented = (presented or "").strip()
    if not presented:
        return None
    row = db.one("SELECT * FROM tg_ways_tokens WHERE token_hash=? AND kind='access'",
                 [_sha(presented)])
    if not row or row["status"] != "active":
        return None
    if row["expires_at"] < _now():
        db.ex("UPDATE tg_ways_tokens SET status='expired' WHERE jti=?",
              [row["jti"]])
        return None
    cl = client(row["tgw"])
    if not cl or cl["status"] != "active":
        return None
    _touch(row["tgw"])
    return {"tgw": cl["tgw"], "kind": cl["kind"], "scopes": row["scope"].split(),
            "family": row["family"], "auth": "oauth"}


def oauth_refresh(client_id: str, refresh_token: str) -> dict:
    """Refresh-token rotation with REUSE DETECTION: presenting a rotated
    (or revoked) refresh token revokes the WHOLE family (§7)."""
    cl = client(client_id)
    if not cl or cl["status"] != "active":
        raise WaysError("unknown or inactive client_id")
    th = _sha((refresh_token or "").strip())
    row = db.one("SELECT * FROM tg_ways_tokens WHERE token_hash=? AND kind='refresh'",
                 [th])
    if row and row["status"] in ("rotated", "revoked", "expired"):
        db.event("warn", "security",
                 f"WAYS refresh-token REUSE DETECTION for {client_id}: "
                 f"family {row['family']} revoked")
        _revoke_family(row["family"], "refresh token reuse")
        raise WaysError("refresh token reuse detected — the token family is revoked")
    if not row or row["status"] != "active":
        raise WaysError("invalid refresh token")
    if row["expires_at"] < _now():
        raise WaysError("refresh token expired — re-authorize")
    if row["tgw"] != client_id:
        raise WaysError("invalid refresh token")
    db.ex("UPDATE tg_ways_tokens SET status='rotated' WHERE jti=?", [row["jti"]])
    return _issue_tokens(client_id, cl, scope=row["scope"], family=row["family"])


def _revoke_family(family: str, reason: str) -> None:
    db.ex("UPDATE tg_ways_tokens SET status='revoked' WHERE family=?", [family])
    db.ex("INSERT INTO revocations(reason,ts,revoked_by) VALUES(?,?,?)",
          [f"ways-token-family {family}: {reason}"[:200], _now(),
           "kernel.reuse-detection"])


def oauth_revoke(token: str) -> bool:
    """RFC 7009-style revoke (public door; answers ok regardless)."""
    th = _sha((token or "").strip())
    n = db.ex2("UPDATE tg_ways_tokens SET status='revoked' "
               "WHERE token_hash=? AND status='active'", [th])
    return bool(n)


# ---------------------------------------------------------------- quotas
def _quota_ok(tgw: str) -> tuple[bool, int]:
    """Persistent daily cap (quotas table), fail-closed."""
    today = _now()[:10]
    row = db.one("SELECT usage FROM quotas WHERE participant_id=?", ["ways:" + tgw])
    usage = json.loads(row["usage"]) if row else {}
    calls = usage.get("calls", 0) if usage.get("date") == today else 0
    if calls >= config.TARELGO_WAYS_MAX_CALLS_DAY:
        return False, 3600
    usage = {"date": today, "calls": calls + 1}
    db.ex("INSERT INTO quotas(participant_id,limits,usage,window_start,window_type,"
          "burst_limit,refill_rate) VALUES(?,?,?,?,?,?,?) "
          "ON CONFLICT(participant_id) DO UPDATE SET usage=excluded.usage",
          ["ways:" + tgw, json.dumps({"max_calls_day": config.TARELGO_WAYS_MAX_CALLS_DAY}),
           json.dumps(usage), today, "day", 0, 0.0])
    return True, 0


# ---------------------------------------------------------------- the door
# The sandbox allowlist (§7: read-only API). NOTHING outside this list is
# reachable by a tgw_, whatever the request asks for.
DOOR_ACTIONS = {
    "status":            "node status card (version, ways state, federation state)",
    "federation.info":   "the federation this node hosts/joined (name, tgf_, core)",
    "federation.members":"masked member list of the hosted federation",
    "discovery.read":    "the public discovery document of the hosted federation",
}


def door_call(principal: dict, action: str, params: dict | None = None,
              via: str = "direct") -> tuple[bool, dict | str]:
    """Execute ONE allowlisted read-only action for an external principal.
    Records the call in the ledger with via=direct|gate_ai_proxy (§8);
    anything else via -> refused."""
    if via not in _VIA:
        raise WaysError(f"via must be one of {'|'.join(_VIA)} (Ecosystem Connector)")
    allowed = [s for s in principal.get("scopes", []) if s in SCOPES]
    scope_of = {
        "status": "status:read",
        "federation.info": "federation:read",
        "federation.members": "federation:read",
        "discovery.read": "federation:read",
    }
    if action not in DOOR_ACTIONS:
        raise WaysError(f"unknown door action '{action}' — allowlist: "
                        f"{'|'.join(sorted(DOOR_ACTIONS))}")
    if scope_of[action] not in allowed:
        raise PermissionDenied(f"scope {scope_of[action]} not granted to this tgw_")
    ok_q, retry = _quota_ok(principal["tgw"])
    if not ok_q:
        return False, {"error": "quota_exceeded",
                       "message": f"daily cap reached ({config.TARELGO_WAYS_MAX_CALLS_DAY})",
                       "retry_after": retry}
    ok_b, retry_b = rate_limit("ways_door", principal["tgw"])
    if not ok_b:
        return False, {"error": "rate_limited", "retry_after": retry_b}

    t0 = time.monotonic()
    try:
        result = _door_execute(action, params or {})
        status = "ok"
    except Exception as exc:  # noqa: BLE001 — never leak internals
        result, status = {"error": str(exc)[:160]}, "error"
    latency_ms = int((time.monotonic() - t0) * 1000)
    try:
        ledger_mod.append(ledger_mod.record(
            action="ways.door:" + action, from_ref=principal["tgw"],
            federation_id=(federation.local_federation() or {}).get("tgf", ""),
            via=via, tokens=0, status=status, latency_ms=latency_ms,
            request={"action": action, "via": via}))
    except Exception:  # noqa: BLE001 — ledger must never break the door
        pass
    if isinstance(result, dict):
        result["_via"] = via
        result["_tgw"] = principal["tgw"]
    return True, result


def _door_execute(action: str, params: dict) -> dict:
    if action == "status":
        return {"ok": True, "version": config.VERSION,
                "ways_version": WAYS_VERSION,
                "federation_mode": federation.mode(),
                "membership": federation.membership_state().get("state", "local_only"),
                "plugins": "see the panel (sandbox: no plugin exec via tgw_)"}
    if action == "federation.info":
        fed = federation.local_federation() or federation.joined_federation()
        if not fed:
            return {"ok": True, "federation": None}
        return {"ok": True, "federation": {
            "tgf": fed["tgf"], "federation_name": fed["federation_name"],
            "federation_core_tga": fed["federation_core_tga"],
            "members_count": len(federation.members(fed["tgf"]))}}
    if action == "federation.members":
        fed = federation.local_federation()
        if not fed:
            return {"ok": True, "members": []}
        out = []
        for m in federation.members(fed["tgf"]):
            out.append({
                "member_id": (m["member_id"][:8] + "…" + m["member_id"][-4:])
                if len(m["member_id"]) > 12 else m["member_id"],
                "member_kind": m["member_kind"], "role": m["role"],
                "status": m["status"], "joined_at": m["joined_at"]})
        return {"ok": True, "members": out}
    if action == "discovery.read":
        return {"ok": True, "discovery": hub._discovery_doc()}
    raise WaysError("unreachable")


# ---------------------------------------------------------------- revocation
def revoke_grant(tgw: str, by: str = "steward", reason: str = "") -> dict:
    """Kill-switch (P3-16: steward or Architector): client + all keys + all
    token families + the federation membership die at once."""
    cl = client(tgw)
    if not cl:
        raise WaysError("unknown tgw_")
    if cl["status"] == "revoked":
        return {"ok": True, "tgw": tgw, "already_revoked": True}
    db.ex("UPDATE tg_ways_clients SET status='revoked' WHERE tgw=?", [tgw])
    db.ex("UPDATE tg_ways_keys SET status='revoked' WHERE tgw=? AND status!='revoked'",
          [tgw])
    fams = [r["family"] for r in db.q(
        "SELECT DISTINCT family FROM tg_ways_tokens WHERE tgw=? AND status!='revoked'",
        [tgw])]
    for f in fams:
        db.ex("UPDATE tg_ways_tokens SET status='revoked' WHERE family=?", [f])
    fed = federation.local_federation()
    if fed:
        federation.upsert_member(fed["tgf"], tgw, member_kind="external",
                                 role=cl["kind"].replace("external_", ""),
                                 status="revoked")
    db.ex("INSERT INTO revocations(reason,ts,revoked_by) VALUES(?,?,?)",
          [f"ways grant {tgw}: {reason or 'no reason given'}"[:200], _now(), by[:80]])
    try:
        ledger_mod.append(ledger_mod.record(
            action="ways.revoke", from_ref=by, to_ref=tgw,
            federation_id=(fed or {}).get("tgf", ""), via="direct", status="ok",
            request={"tgw": tgw, "reason": reason[:160]}))
    except Exception:  # noqa: BLE001
        pass
    db.event("warn", "security", f"ways grant revoked: {tgw} by {by} ({reason})")
    return {"ok": True, "tgw": tgw, "keys_revoked": True, "families_revoked": fams}


# ---------------------------------------------------------------- views
def client(tgw: str) -> dict | None:
    row = db.one("SELECT * FROM tg_ways_clients WHERE tgw=?", [tgw])
    if not row:
        return None
    d = dict(row)
    d["scopes"] = json.loads(d["scopes"] or "[]")
    return d


def clients(status: str | None = None) -> list:
    if status:
        rows = db.q("SELECT * FROM tg_ways_clients WHERE status=? ORDER BY created_at",
                    [status])
    else:
        rows = db.q("SELECT * FROM tg_ways_clients ORDER BY created_at")
    out = []
    for r in rows:
        d = dict(r)
        d["scopes"] = json.loads(d["scopes"] or "[]")
        d["masked"] = d["tgw"][:8] + "-…" + d["tgw"][-4:]
        d["keys_active"] = db.one(
            "SELECT COUNT(*) AS n FROM tg_ways_keys WHERE tgw=? AND status='active'",
            [d["tgw"]])["n"]
        out.append(d)
    return out


def usage_of(tgw: str) -> dict:
    row = db.one("SELECT usage FROM quotas WHERE participant_id=?", ["ways:" + tgw])
    usage = json.loads(row["usage"]) if row else {}
    today = _now()[:10]
    calls = usage.get("calls", 0) if usage.get("date") == today else 0
    return {"calls_today": calls, "max_calls_day": config.TARELGO_WAYS_MAX_CALLS_DAY}


def verify_public(tgw: str) -> tuple[int, dict]:
    """The public verify-URL for an external grant (same discipline as the
    hub verify-URL): valid while the client is active."""
    cl = client(tgw)
    if not cl:
        return 404, {"ok": True, "valid": False, "reason": "unknown tgw_",
                     "checked_at": _now()}
    valid = cl["status"] == "active"
    body = {"ok": True, "valid": valid, "tgw": tgw, "kind": cl["kind"],
            "status": cl["status"], "checked_at": _now()}
    if valid:
        fed = federation.local_federation()
        if fed:
            m = federation.member(fed["tgf"], tgw)
            if m:
                body["membership"] = {"tgf": fed["tgf"], "role": m["role"],
                                      "status": m["status"]}
    return 200, body


def well_known() -> dict:
    """Discovery (§7): /.well-known/tarelgo-ways.json. Published ONLY while
    the doors are open (opt-in flag + core mode)."""
    fed = federation.local_federation()
    return {
        "tarelgo-ways": True,
        "ways_version": WAYS_VERSION,
        "version": config.VERSION,
        "service": "tarelgo-aia",
        "scopes": SCOPES,
        "kinds": list(KINDS),
        "oauth": {
            "grant_types": ["authorization_code", "refresh_token"],
            "code_challenge_method": "S256",
            "code_verifier_length": "43-128",
            "code_ttl_sec": config.TARELGO_WAYS_CODE_TTL_SEC,
            "redirect_uri": "exact match",
        },
        "endpoints": {
            "invite_redeem": "/ways/v1/invite/redeem",
            "authorize": "/ways/v1/oauth/authorize",
            "token": "/ways/v1/oauth/token",
            "revoke": "/ways/v1/oauth/revoke",
            "door": "/ways/v1/door",
            "verify": "/ways/v1/verify/{tgw}",
        },
        "via": list(_VIA),
        "federation": ({"tgf": fed["tgf"], "federation_name": fed["federation_name"]}
                       if fed else None),
        "updated_at": _now(),
    }


def status() -> dict:
    """The panel Ways card payload. Never raises."""
    try:
        return {
            "available": True,
            "enabled": enabled(),
            "network_open": network_open(),
            "reason": closed_reason(),
            "clients_count": len(clients()),
            "active_count": len(clients("active")),
            "invitations_pending": len(list_invitations(active_only=True)),
            "max_calls_day": config.TARELGO_WAYS_MAX_CALLS_DAY,
        }
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "error": str(exc)[:160]}


def ensure() -> None:
    """Boot hook: the schema rides the db init; kept for symmetry."""
    return None
