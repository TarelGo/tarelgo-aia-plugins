"""TarelGo AIA — TarelGo Hub (server side): join handshake, discovery,
signed envelopes, replay protection, rate limits.

v1.2.0 turns the TGF v2.5 §6 network scope on. Any aia-service copy on the
internet can act as a Hub: set TARELGO_HUB_ROLE=server (or leave 'auto' with
no TARELGO_HUB_URL) and the public doors below open. Other owners point
their TARELGO_HUB_URL at it and JOIN its federation — the hub owner alone
created that federation (federation_core_tga is fixed forever).

Join handshake (TGF §6, simplified but signed end-to-end):
  1. POST /hub/v1/join/hello   {tga, instance_id_hash, pubkey, version}
        -> {challenge_id, nonce, expires_at, terms_hash}   (10/min, burst 5)
  2. POST /hub/v1/join/proof   {challenge_id, signature}
        -> {ok, terms_hash}                                 (nonce signed)
  3. POST /hub/v1/join/accept  {challenge_id, terms_hash, display_name,
                                public_url}
        -> {certificate, federation{tgf, name, core}}       (member registered)

Signed envelopes (heartbeat / leave / any federated call):
  envelope = {version, trace_id, from_tga, to_tga, action, params, ts, nonce,
              federation_id, signature}
  signature = Ed25519 over canonical_json(envelope minus signature) with the
  node key registered at join. Replay guards: |now - ts| <=
  TARELGO_REPLAY_MAX_AGE (300 s), clock skew TARELGO_REPLAY_MAX_SKEW (60 s),
  and a persistent per-peer nonce cache (tg_nonce_cache).

Clone detection (1.2.0 local arbiter): a join for a tga_ that is already an
ACTIVE member with a DIFFERENT instance_id_hash is refused with
clone_conflict — one node identity cannot be two places.
"""
import json
import secrets
import threading
import time
from datetime import datetime, timezone

from . import config, db, federation, identity as ident

HUB_VERSION = "1.2.0"

# Rate limits (TGF §6): (rate_per_min, burst)
LIMITS = {
    "join": (10, 5),
    "heartbeat": (60, 20),
    "discovery": (2, 2),
    "verify": (60, 20),
    "leave": (10, 5),
}

_buckets: dict = {}
_lock = threading.Lock()


# ------------------------------------------------------------ rate limiting
def rate_limit(bucket: str, key: str) -> tuple[bool, int]:
    """Token bucket, fail-closed. Returns (allowed, retry_after_sec)."""
    rate, burst = LIMITS.get(bucket, (30, 10))
    now = time.monotonic()
    with _lock:
        tokens, ts = _buckets.get((bucket, key), (float(burst), now))
        tokens = min(float(burst), tokens + (now - ts) * rate / 60.0)
        if tokens < 1.0:
            retry = int(max(1, (1.0 - tokens) * 60.0 / rate))
            _buckets[(bucket, key)] = (tokens, now)
            return False, retry
        _buckets[(bucket, key)] = (tokens - 1.0, now)
        return True, 0


# ------------------------------------------------------------ envelopes
def envelope_error(code: str, message: str, status: int = 400) -> tuple[int, dict]:
    return status, {"ok": False, "error": code, "message": message}


def check_envelope(env: dict, expect_action: str | None = None) -> tuple[int, dict]:
    """Validate a signed envelope: shape, age, skew, nonce, signature.
    Returns (status, body); status 200 means the envelope is sound and
    env['from_tga'] has a registered ACTIVE membership."""
    me = federation._local_identity()
    fed = federation.local_federation()
    if not fed:
        return envelope_error("no_federation", "this node hosts no federation", 409)
    if federation.mode() != "core":
        return envelope_error("mode_off", "federation network disabled "
                              "(TARELGO_FEDERATION_MODE != core)", 403)
    for f in ("version", "from_tga", "to_tga", "action", "ts", "nonce", "signature"):
        if f not in env:
            return envelope_error("bad_envelope", f"missing field {f}")
    if env.get("action") != expect_action and expect_action:
        return envelope_error("bad_action", f"expected action {expect_action}")
    from_tga = env.get("from_tga", "")
    if not ident.is_valid_id(from_tga, "tga_"):
        return envelope_error("bad_tga", "from_tga is not a tga_ ID")
    m = federation.member(fed["tgf"], from_tga)
    if not m or m["status"] not in ("active", "probation", "provider", "consumer"):
        return envelope_error("unknown_member", f"{from_tga} is not an active member", 403)
    if env.get("to_tga") not in (me.tga, fed["tgf"], "*"):
        return envelope_error("bad_to", "envelope is not addressed to this node", 403)
    # Replay: age / skew / nonce (TGF §6).
    max_age = max(30, int(config.env("TARELGO_REPLAY_MAX_AGE", "300")))
    skew = max(5, int(config.env("TARELGO_REPLAY_MAX_SKEW", "60")))
    try:
        ts = float(env["ts"])
    except (TypeError, ValueError):
        return envelope_error("bad_ts", "ts must be unix seconds")
    now = time.time()
    if ts > now + skew:
        return envelope_error("future_ts", "envelope ts is too far in the future")
    if now - ts > max_age:
        return envelope_error("stale_envelope", "envelope older than max_age", 401)
    nonce = str(env["nonce"])
    row = db.one("SELECT 1 FROM tg_nonce_cache WHERE peer_id=? AND nonce=?",
                 [from_tga, nonce])
    if row:
        return envelope_error("replay", "nonce already seen", 401)
    body = {k: v for k, v in env.items() if k != "signature"}
    if not ident.verify_pem(m["public_key"], ident.canonical_json(body),
                            env["signature"]):
        return envelope_error("bad_signature", "envelope signature invalid", 401)
    # Signature is sound -> burn the nonce (persistent cache, TGF §6).
    ttl = max_age * 2
    db.ex("INSERT INTO tg_nonce_cache(peer_id,nonce,seq,expires_at) VALUES(?,?,0,?) "
          "ON CONFLICT(peer_id,nonce) DO NOTHING", [from_tga, nonce, int(now + ttl)])
    db.ex("DELETE FROM tg_nonce_cache WHERE expires_at < ?", [int(now)])
    env["_member"] = m
    env["_fed"] = dict(fed)
    return 200, {"ok": True}


# ------------------------------------------------------------ join handshake
def _terms_hash(fed: dict) -> str:
    """The charter hash — the joiner accepts these terms verbatim."""
    return fed["charter_hash"]


def join_hello(payload: dict, client_ip: str = "-") -> tuple[int, dict]:
    ok, retry = rate_limit("join", client_ip)
    if not ok:
        return 429, {"ok": False, "error": "rate_limited", "retry_after": retry,
                     "message": "join rate limit (10/min, burst 5)"}
    if federation.mode() != "core":
        return envelope_error("mode_off", "federation network disabled "
                              "(TARELGO_FEDERATION_MODE != core)", 403)
    fed = federation.local_federation()
    if not fed:
        return envelope_error("no_federation", "this node hosts no federation yet", 409)
    tga = payload.get("tga", "")
    if not ident.is_valid_id(tga, "tga_"):
        return envelope_error("bad_tga", "tga_ ID required")
    pubkey = payload.get("pubkey", "")
    if not pubkey or "BEGIN PUBLIC KEY" not in pubkey:
        return envelope_error("bad_pubkey", "PEM public key required")
    iid_hash = payload.get("instance_id_hash", "")
    if not iid_hash:
        return envelope_error("bad_instance", "instance_id_hash required")
    # Clone detection (TGF §4): same tga_, different instance -> refuse.
    existing = federation.member(fed["tgf"], tga)
    if existing and existing["status"] in ("active", "probation"):
        if existing["instance_id_hash"] and existing["instance_id_hash"] != iid_hash:
            db.event("warn", "hub", f"clone_conflict: {tga} rejoined with a "
                     "different instance_id — refused")
            federation.ledger_append("hub.clone_conflict",
                                     {"tga": tga, "ip": client_ip}, fed["tgf"])
            return envelope_error("clone_conflict",
                                  "this tga_ is already an active member with a "
                                  "different instance_id — clone refused", 409)
        return envelope_error("already_member", "already an active member", 409)
    ch_id = "chg_" + secrets.token_urlsafe(12)
    nonce = secrets.token_urlsafe(24)
    now = time.time()
    ttl = max(30, int(config.env("TARELGO_REPLAY_MAX_AGE", "300")))
    db.ex("INSERT INTO tg_hub_challenges(challenge_id,tga,instance_id_hash,pubkey,nonce,"
          "created_at,expires_at,status) VALUES(?,?,?,?,?,?,?,?)",
          [ch_id, tga, iid_hash, pubkey, nonce, now, now + ttl, "open"])
    terms = _terms_hash(fed)
    return 200, {
        "ok": True,
        "challenge_id": ch_id,
        "nonce": nonce,
        "expires_at": int(now + ttl),
        "terms_hash": terms,
        "federation": {"tgf": fed["tgf"], "federation_name": fed["federation_name"],
                       "federation_core_tga": fed["federation_core_tga"]},
        "hub_version": HUB_VERSION,
    }


def join_proof(payload: dict, client_ip: str = "-") -> tuple[int, dict]:
    ok, retry = rate_limit("join", client_ip)
    if not ok:
        return 429, {"ok": False, "error": "rate_limited", "retry_after": retry}
    ch = db.one("SELECT * FROM tg_hub_challenges WHERE challenge_id=?",
                [payload.get("challenge_id", "")])
    if not ch or ch["status"] != "open":
        return envelope_error("bad_challenge", "unknown or already-used challenge", 401)
    if ch["expires_at"] < time.time():
        db.ex("UPDATE tg_hub_challenges SET status='expired' WHERE challenge_id=?",
              [ch["challenge_id"]])
        return envelope_error("challenge_expired", "challenge expired, restart hello", 401)
    sig = payload.get("signature", "")
    if not sig:
        return envelope_error("bad_signature", "signature required")
    if not ident.verify_pem(ch["pubkey"], ch["nonce"].encode("utf-8"), sig):
        return envelope_error("bad_signature",
                              "signature does not verify against hello pubkey", 401)
    db.ex("UPDATE tg_hub_challenges SET status='proven' WHERE challenge_id=?",
          [ch["challenge_id"]])
    fed = federation.local_federation() or {}
    return 200, {"ok": True, "terms_hash": _terms_hash(fed)}


def join_accept(payload: dict, client_ip: str = "-") -> tuple[int, dict]:
    ok, retry = rate_limit("join", client_ip)
    if not ok:
        return 429, {"ok": False, "error": "rate_limited", "retry_after": retry}
    ch = db.one("SELECT * FROM tg_hub_challenges WHERE challenge_id=?",
                [payload.get("challenge_id", "")])
    if not ch or ch["status"] != "proven":
        return envelope_error("bad_challenge", "challenge not proven (call /join/proof)", 401)
    fed = federation.local_federation()
    if not fed:
        return envelope_error("no_federation", "federation vanished", 409)
    if payload.get("terms_hash") != _terms_hash(fed):
        return envelope_error("terms_mismatch",
                              "terms_hash mismatch — federation charter changed", 409)
    db.ex("UPDATE tg_hub_challenges SET status='accepted' WHERE challenge_id=?",
          [ch["challenge_id"]])
    role = payload.get("role") or "member"
    if role not in ("member", "provider", "consumer"):
        role = "member"
    display_name = (payload.get("display_name") or f"Node {ch['tga'][-8:]}").strip()[:80]
    public_url = (payload.get("public_url") or "").strip()[:200]
    federation.upsert_member(
        fed["tgf"], ch["tga"], member_kind="node", role=role, status="active",
        display_name=display_name, public_url=public_url,
        instance_id_hash=ch["instance_id_hash"], public_key=ch["pubkey"],
        last_seen=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    cert = federation.issue_certificate(
        fed["tgf"], ch["tga"], ch["instance_id_hash"], ch["pubkey"], role=role)
    federation.ledger_append("member.join", {"tga": ch["tga"], "role": role,
                                             "display_name": display_name}, fed["tgf"])
    db.event("info", "hub", f"New federation member: {ch['tga']} ({display_name})")
    me = federation._local_identity()
    return 200, {
        "ok": True,
        "certificate": cert,
        "federation": {"tgf": fed["tgf"], "federation_name": fed["federation_name"],
                       "federation_core_tga": fed["federation_core_tga"],
                       "core_pubkey": me.public_key_pem},
        "members_count": len(federation.members(fed["tgf"])),
        "hub_version": HUB_VERSION,
    }


# ------------------------------------------------------------ envelopes in
def heartbeat(env: dict, client_ip: str = "-") -> tuple[int, dict]:
    ok, retry = rate_limit("heartbeat", client_ip)
    if not ok:
        return 429, {"ok": False, "error": "rate_limited", "retry_after": retry}
    status, body = check_envelope(env, expect_action="heartbeat")
    if status != 200:
        return status, body
    fed, m = env["_fed"], env["_member"]
    now_s = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    db.ex("UPDATE tg_federation_members SET last_seen=? WHERE tgf=? AND member_id=?",
          [now_s, fed["tgf"], m["member_id"]])
    return 200, {"ok": True, "federation_name": fed["federation_name"],
                 "members_count": len(federation.members(fed["tgf"])),
                 "server_time": now_s}


def leave(env: dict, client_ip: str = "-") -> tuple[int, dict]:
    ok, retry = rate_limit("leave", client_ip)
    if not ok:
        return 429, {"ok": False, "error": "rate_limited", "retry_after": retry}
    status, body = check_envelope(env, expect_action="leave")
    if status != 200:
        return status, body
    fed, m = env["_fed"], env["_member"]
    federation.mark_member_left(fed["tgf"], m["member_id"])
    db.event("warn", "hub", f"Member left: {m['member_id']}")
    return 200, {"ok": True, "bye": True}


# ------------------------------------------------------------ discovery
def _discovery_doc() -> dict:
    fed = federation.local_federation()
    me = federation._local_identity()
    if not fed:
        return {"version": 1, "hub": True, "hub_version": HUB_VERSION,
                "federation": None, "updated_at": _now_s()}
    ms = []
    for m in federation.members(fed["tgf"], statuses=("active", "probation")):
        ms.append({"tga": m["member_id"], "kind": m["member_kind"],
                   "role": m["role"], "status": m["status"],
                   "name": m["display_name"], "url": m["public_url"],
                   "joined_at": m["joined_at"]})
    return {
        "version": 1,
        "hub": True,
        "hub_version": HUB_VERSION,
        "federation": {
            "tgf": fed["tgf"],
            "federation_name": fed["federation_name"],
            "federation_core_tga": fed["federation_core_tga"],
            "core_pubkey": me.public_key_pem,
            "rename_locked": bool(fed["rename_locked"]),
            "charter_hash": fed["charter_hash"],
        },
        "members": ms,
        "members_count": len(ms),
        "updated_at": _now_s(),
    }


def _now_s() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def discovery(etag: str | None, client_ip: str = "-") -> tuple[int, dict, dict]:
    """Versioned discovery JSON with ETag; polling is capped at 1 per 30 s
    (TGF §6: TARELGO_DISCOVERY_MIN_INTERVAL=30s), fail-closed on excess.
    Returns (status, headers, body)."""
    ok, retry = rate_limit("discovery", client_ip)
    if not ok:
        return 429, {"Retry-After": str(retry)}, {
            "ok": False, "error": "rate_limited",
            "message": "discovery polling is capped at 2/min — cache the doc "
                       "and poll at most every 30 s"}
    doc = _discovery_doc()
    body = json.dumps(doc, ensure_ascii=False, sort_keys=True).encode("utf-8")
    weak = '"' + ident.instance_id_hash(body.decode())[:24] + '"'
    headers = {"ETag": weak, "Cache-Control": "max-age=30"}
    if etag and etag == weak:
        return 304, headers, {}
    return 200, headers, doc


def member_doc(tga: str, client_ip: str = "-") -> tuple[int, dict]:
    ok, retry = rate_limit("verify", client_ip)
    if not ok:
        return 429, {"ok": False, "error": "rate_limited", "retry_after": retry}
    fed = federation.local_federation()
    if not fed:
        return envelope_error("no_federation", "no federation hosted", 409)
    m = federation.member(fed["tgf"], tga)
    if not m:
        return envelope_error("unknown_member", "not a member of this federation", 404)
    cert = db.one("SELECT * FROM tg_certificates WHERE tgf=? AND tga=? "
                  "AND status='active' ORDER BY is_default DESC LIMIT 1",
                  [fed["tgf"], tga])
    return 200, {"ok": True, "member": m, "certificate": dict(cert) if cert else None}


def verify(tga: str, client_ip: str = "-") -> tuple[int, dict]:
    """verify-URL: a public, cacheable 'is this certificate valid?' answer."""
    ok, retry = rate_limit("verify", client_ip)
    if not ok:
        return 429, {"ok": False, "error": "rate_limited", "retry_after": retry}
    fed = federation.local_federation()
    if not fed:
        return envelope_error("no_federation", "no federation hosted", 409)
    m = federation.member(fed["tgf"], tga)
    cert = db.one("SELECT * FROM tg_certificates WHERE tgf=? AND tga=? "
                  "AND status='active' ORDER BY is_default DESC LIMIT 1",
                  [fed["tgf"], tga])
    if not m or not cert:
        return 200, {"ok": True, "valid": False,
                     "reason": "no active membership/certificate", "checked_at": _now_s()}
    return 200, {
        "ok": True, "valid": True,
        "tgf": fed["tgf"], "federation_name": fed["federation_name"],
        "tga": tga, "role": m["role"], "status": m["status"],
        "certificate_hash": cert["certificate_hash"],
        "expires_at": cert["expires_at"], "checked_at": _now_s(),
    }


def well_known() -> dict:
    fed = federation.local_federation()
    me = federation._local_identity()
    return {
        "tarelgo-hub": True,
        "hub_version": HUB_VERSION,
        "version": config.VERSION,
        "service": "tarelgo-aia",
        "endpoints": {
            "join_hello": "/hub/v1/join/hello",
            "join_proof": "/hub/v1/join/proof",
            "join_accept": "/hub/v1/join/accept",
            "heartbeat": "/hub/v1/heartbeat",
            "leave": "/hub/v1/leave",
            "discovery": "/hub/v1/discovery.json",
            "member": "/hub/v1/members/{tga}.json",
            "verify": "/hub/v1/verify/{tga}",
        },
        "federation": ({"tgf": fed["tgf"], "federation_name": fed["federation_name"],
                        "federation_core_tga": fed["federation_core_tga"]} if fed else None),
        "core_pubkey": me.public_key_pem,
        "updated_at": _now_s(),
    }


# ------------------------------------------------------------ maintenance
def sweep_expired_challenges() -> None:
    db.ex("UPDATE tg_hub_challenges SET status='expired' "
          "WHERE status='open' AND expires_at < ?", [time.time()])
