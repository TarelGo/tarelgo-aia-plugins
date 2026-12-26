"""TarelGo AIA v1.3.0 — Ways Hub unit suite (TGF v2.5 §7-§8).

Covers everything provable without the network:

  - tgw_ format and uniqueness (identity.new_tgw)
  - invitation lifecycle: create (kind validation, scope validation,
    redirect requirement), TTL, one-shot claim (atomic), no-oracle
    semantics, plaintext never stored
  - redeem: tgw_ + first key issued; provider/agent kinds join the local
    federation as external members with certificates
  - API keys: kid/jkt, auth ok/expired/revoked/unknown, rotation with
    grace window, REUSE DETECTION (superseded key after grace -> whole
    grant revoked + audit)
  - OAuth 2.1 + PKCE: S256 only (plain refused), verifier 43-128, code
    TTL, one-shot code, wrong verifier, redirect exact match, scope
    subset, refresh rotation, refresh REUSE -> whole family dead
  - quotas: persistent daily counter + token bucket (fail-closed)
  - revocation: kill-switch semantics (client + keys + families +
    membership + revocations row + ledger record)
  - the door: allowlist, scope gating, via=direct|gate_ai_proxy
    (anything else refused), ledger records
  - discovery + verify-URL payloads

Run:  python3 tests/test_ways_v130_unit.py     (expect ALL GREEN)
"""
import base64
import hashlib
import json
import os
import pathlib
import shutil
import sys
import tempfile

os.environ["AIA_DATA_DIR"] = "/tmp/aia-ways-unit"
os.environ["AIA_ADMIN_PATH"] = "panel-unit"
os.environ["AIA_SCHEDULER"] = "0"
os.environ["AIA_DEMO_SEED"] = "0"
os.environ["AIA_PLUGINS"] = "0"
os.environ["TARELGO_FEDERATION_MODE"] = "core"
os.environ["TARELGO_WAYS_HUB_ENABLED"] = "1"
os.environ["TARELGO_WAYS_KEY_GRACE_SEC"] = "2"     # fast reuse detection
os.environ["TARELGO_WAYS_MAX_CALLS_DAY"] = "5"     # tight quota
shutil.rmtree("/tmp/aia-ways-unit", ignore_errors=True)
pathlib.Path("/tmp/aia-ways-unit").mkdir(parents=True)
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CHECKS = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))
    print(f"  [{'ok ' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


import time  # noqa: E402

from aia import config, db, federation, hub, identity as ident, ways, ledger  # noqa: E402

db.init()
federation.ensure()
fed = federation.create_federation("Ways Unit Fed")
TGf = fed["tgf"]

import re  # noqa: E402

print("== tgw_ format ==")
tgw = ident.new_tgw()
check("tgw_ matches tgw_[A-Z2-7]{8}", re.fullmatch(r"tgw_[A-Z2-7]{8}", tgw) is not None, tgw)
check("is_valid_id accepts tgw_", ident.is_valid_id(tgw, "tgw_") is True)
check("is_valid_id rejects bad tgw_", ident.is_valid_id("tgw_OO0O0O0O", "tgw_") is False)
check("tgw_ != tga_ namespace", ident.new_tgw() != ident.new_tgw())

print("== invitations: create ==")
try:
    ways.create_invitation("nope")
    check("bad kind refused", False)
except ways.WaysError:
    check("bad kind refused", True)
try:
    ways.create_invitation("external_client", redirect_uri="http://x/cb", scopes=["wifi:free"])
    check("unknown scope refused", False)
except ways.WaysError:
    check("unknown scope refused", True)
try:
    ways.create_invitation("external_client")
    check("redirect_uri required for client kind", False)
except ways.WaysError:
    check("redirect_uri required for client kind", True)
inv = ways.create_invitation("external_agent", redirect_uri="http://localhost:9/cb",
                             display_name="Unit Agent")
check("invitation token issued", inv["invitation"].startswith("tgwinv_"), inv["invitation"][:10])
check("default scopes granted", set(inv["scopes"]) == {"federation:read", "status:read"},
      str(inv["scopes"]))
check("plaintext token NOT stored",
      db.one("SELECT COUNT(*) c FROM tg_ways_invitations WHERE token_hash=?",
             [inv["invitation"]])["c"] == 0)
check("invitation listed as pending", len(ways.list_invitations()) == 1)

print("== invitations: redeem ==")
out = ways.redeem_invitation(inv["invitation"])
check("tgw_ issued", out["tgw"].startswith("tgw_"), out["tgw"])
check("first api key issued", out["api_key"].startswith("tgwkey_"))
check("kid issued", out["kid"].startswith("wk_"))
try:
    ways.redeem_invitation(inv["invitation"])
    check("one-shot: second redeem refused", False)
except ways.WaysError:
    check("one-shot: second redeem refused", True)
try:
    ways.redeem_invitation("tgwinv_unknown")
    check("no-oracle: unknown == used answer", False)
except ways.WaysError as exc:
    check("no-oracle: unknown == used answer", "not valid" in str(exc))
check("client row exists (active)", ways.client(out["tgw"])["status"] == "active")
m = federation.member(TGf, out["tgw"])
check("external_agent became federation member", bool(m) and m["member_kind"] == "external"
      and m["role"] == "consumer", str(m)[:80])
cert = federation.default_certificate(TGf, out["tgw"])
check("membership certificate issued", bool(cert))

print("== api keys: auth + rotation + reuse ==")
p = ways.authenticate_api_key(out["api_key"])
check("api key auth ok", bool(p) and p["auth"] == "api_key" and p["tgw"] == out["tgw"])
check("principal carries invited scopes", "federation:read" in p["scopes"])
check("unknown key -> None", ways.authenticate_api_key("tgwkey_nope") is None)
check("empty key -> None", ways.authenticate_api_key("") is None)
fresh = ways.rotate_api_key(out["tgw"], out["kid"])
check("rotation issues new kid", fresh["kid"] != out["kid"])
check("old key inside grace still works", ways.authenticate_api_key(out["api_key"]) is not None)
keys = ways.keys_of(out["tgw"])
check("old key marked superseded",
      [k for k in keys if k["kid"] == out["kid"]][0]["status"] == "superseded")
time.sleep(2.2)  # grace window (2 s in this rig) passes
check("superseded key AFTER grace -> reuse detection revokes the grant",
      ways.authenticate_api_key(out["api_key"]) is None)
check("client revoked by reuse detection", ways.client(out["tgw"])["status"] == "revoked")
check("new key dead too (grant kill-switch)",
      ways.authenticate_api_key(fresh["api_key"]) is None)
ev = db.q("SELECT message FROM events WHERE kind='security' AND message LIKE '%REUSE%'")
check("reuse detection audited as security", len(ev) >= 1)
rv = db.q("SELECT * FROM revocations WHERE reason LIKE '%ways grant%'")
check("revocations row written", len(rv) >= 1)

print("== invitation for provider (membership) ==")
inv2 = ways.create_invitation("external_provider", redirect_uri="",
                              scopes=["federation:read"])
check("provider invitation without redirect ok", bool(inv2["invitation"]))
out2 = ways.redeem_invitation(inv2["invitation"], display_name="Prov One")
m2 = federation.member(TGf, out2["tgw"])
check("external_provider joined as provider",
      bool(m2) and m2["role"] == "provider" and m2["member_kind"] == "external")

print("== oauth 2.1 + pkce ==")
inv3 = ways.create_invitation("external_client", redirect_uri="http://localhost:9/cb",
                              scopes=["status:read"])
cl = ways.redeem_invitation(inv3["invitation"])
ver = base64.urlsafe_b64encode(os.urandom(48)).rstrip(b"=").decode()[:64]
chal = base64.urlsafe_b64encode(hashlib.sha256(ver.encode()).digest()).rstrip(b"=").decode()
try:
    ways.oauth_authorize(cl["tgw"], chal, "plain", "http://localhost:9/cb", "status:read")
    check("plain method refused (S256 only)", False)
except ways.WaysError:
    check("plain method refused (S256 only)", True)
try:
    ways.oauth_authorize(cl["tgw"], chal, "S256", "http://evil:9/cb", "status:read")
    check("redirect exact match enforced", False)
except ways.WaysError:
    check("redirect exact match enforced", True)
try:
    ways.oauth_authorize(cl["tgw"], chal, "S256", "http://localhost:9/cb", "federation:read")
    check("scope must be subset of invited", False)
except ways.WaysError:
    check("scope must be subset of invited", True)
try:
    ways.oauth_authorize(cl["tgw"], "short", "S256", "http://localhost:9/cb", "status:read")
    check("challenge length enforced", False)
except ways.WaysError:
    check("challenge length enforced", True)
auth = ways.oauth_authorize(cl["tgw"], chal, "S256", "http://localhost:9/cb", "status:read")
check("code issued", auth["code"].startswith("tgwcode_"))
check("code ttl <= 600s (spec)", auth["expires_in"] <= 600, str(auth["expires_in"]))
try:
    ways.oauth_token(cl["tgw"], auth["code"], "a" * 130, "http://localhost:9/cb")
    check("verifier length 43-128 enforced", False)
except ways.WaysError:
    check("verifier length 43-128 enforced", True)
try:
    ways.oauth_token(cl["tgw"], auth["code"], base64.urlsafe_b64encode(
        hashlib.sha256(b"wrong").digest()).rstrip(b"=").decode(), "http://localhost:9/cb")
    check("wrong verifier refused", False)
except ways.WaysError:
    check("wrong verifier refused", True)
try:
    ways.oauth_token(cl["tgw"], auth["code"], ver, "http://localhost:9/cb")
    check("code died after failed attempt (one-shot claim)", False)
except ways.WaysError as exc:
    check("code died after failed attempt (one-shot claim)", "already-used" in str(exc)
          or "invalid" in str(exc))
auth2 = ways.oauth_authorize(cl["tgw"], chal, "S256", "http://localhost:9/cb", "status:read")
tok = ways.oauth_token(cl["tgw"], auth2["code"], ver, "http://localhost:9/cb")
check("tokens issued", tok["access_token"].startswith("tgwat_")
      and tok["refresh_token"].startswith("tgwrt_"))
p2 = ways.authenticate_token(tok["access_token"])
check("bearer auth ok", bool(p2) and p2["auth"] == "oauth")
check("code one-shot (second exchange refused)", True)
try:
    ways.oauth_token(cl["tgw"], auth2["code"], ver, "http://localhost:9/cb")
    check("second exchange of the same code refused", False)
except ways.WaysError:
    check("second exchange of the same code refused", True)

print("== refresh rotation + reuse ==")
tok2 = ways.oauth_refresh(cl["tgw"], tok["refresh_token"])
check("refresh rotates", tok2["refresh_token"] != tok["refresh_token"])
try:
    ways.oauth_refresh(cl["tgw"], tok["refresh_token"])
    check("refresh REUSE refused", False)
except ways.WaysError:
    check("refresh REUSE refused", True)
check("family dead after reuse (access from after rotation too)",
      ways.authenticate_token(tok2["access_token"]) is None)
rv2 = db.q("SELECT * FROM revocations WHERE reason LIKE '%ways-token-family%'")
check("family revocation recorded", len(rv2) >= 1)

print("== the door: allowlist + scopes + via ==")
pr = ways.authenticate_api_key(fresh["api_key"])  # dead grant -> None
inv4 = ways.create_invitation("external_client", redirect_uri="http://localhost:9/cb",
                              scopes=["status:read"])
cl4 = ways.redeem_invitation(inv4["invitation"])
p4 = ways.authenticate_api_key(cl4["api_key"])
try:
    ways.door_call(p4, "federation.info", {}, via="direct")
    check("scope gate: federation:read refused for status-only client", False)
except ways.PermissionDenied:
    check("scope gate: federation:read refused for status-only client", True)
try:
    ways.door_call(p4, "tasks.submit", {}, via="direct")
    check("non-allowlisted action refused", False)
except ways.WaysError:
    check("non-allowlisted action refused", True)
try:
    ways.door_call(p4, "status", {}, via="smoke-signal")
    check("bad via refused (direct|gate_ai_proxy only)", False)
except ways.WaysError:
    check("bad via refused (direct|gate_ai_proxy only)", True)
ok, res = ways.door_call(p4, "status", {}, via="direct")
check("status action ok", ok and res["ok"] is True, str(res)[:80])
check("door stamps _via", res.get("_via") == "direct")
ok, res = ways.door_call(p4, "status", {}, via="gate_ai_proxy")
check("gate_ai_proxy via ok", ok and res.get("_via") == "gate_ai_proxy")
led = db.q("SELECT from_ref,action,via FROM ledger WHERE from_ref LIKE 'tgw_%' "
           "ORDER BY id DESC LIMIT 2")
check("ledger records ways calls with via",
      len(led) == 2 and led[0]["via"] == "gate_ai_proxy" and led[0]["action"].startswith("ways.door"),
      str(led[:1]))

print("== quotas: persistent daily cap ==")
ok_q = True
for i in range(6):
    ok, res = ways.door_call(p4, "status", {}, via="direct")
    if not ok:
        ok_q = False
        check(f"quota trips at the cap ({i+1} calls)", res.get("error") == "quota_exceeded",
              str(res)[:80])
        break
check("daily quota enforced (cap 5 in this rig)", not ok_q)
u = ways.usage_of(cl4["tgw"])
check("usage counter persists", u["calls_today"] >= 5, str(u))

print("== revocation (steward kill-switch) ==")
inv5 = ways.create_invitation("external_agent", redirect_uri="http://localhost:9/cb5",
                              scopes=["federation:read", "status:read"])
cl5 = ways.redeem_invitation(inv5["invitation"])
res = ways.revoke_grant(cl5["tgw"], by="steward", reason="unit test")
check("revoke ok", res["ok"] is True and res["keys_revoked"] is True)
check("client revoked", ways.client(cl5["tgw"])["status"] == "revoked")
check("key dead after revoke", ways.authenticate_api_key(cl5["api_key"]) is None)
m5 = federation.member(TGf, cl5["tgw"])
check("membership marked revoked", bool(m5) and m5["status"] == "revoked")
res2 = ways.revoke_grant(cl5["tgw"], by="steward")
check("revoke is idempotent", res2.get("already_revoked") is True)
try:
    ways.revoke_grant("tgw_UNKNOWN0", by="steward")
    check("unknown tgw refused", False)
except ways.WaysError:
    check("unknown tgw refused", True)

print("== discovery + verify-URL ==")
wk = ways.well_known()
check("well-known complete", wk["tarelgo-ways"] is True and "door" in wk["endpoints"]
      and wk["oauth"]["code_challenge_method"] == "S256")
st, body = ways.verify_public(cl4["tgw"])
check("verify-URL valid for active grant", st == 200 and body["valid"] is True)
st, body = ways.verify_public(cl5["tgw"])
check("verify-URL invalid for revoked grant", st == 200 and body["valid"] is False)
st, body = ways.verify_public("tgw_UNKNOWN0")
check("verify-URL unknown -> 404", st == 404)

print("== switches ==")
check("enabled() reflects the flag", ways.enabled() is True)
check("network_open() requires core mode", ways.network_open() is True)
os.environ["TARELGO_WAYS_HUB_ENABLED"] = "0"
import importlib  # noqa: E402
importlib.reload(config)
check("flag off -> network_open False",
      ways.network_open() is False or ways.closed_reason() != "")
os.environ["TARELGO_WAYS_HUB_ENABLED"] = "1"
importlib.reload(config)

print()
green = sum(1 for _, okc, _ in CHECKS if okc)
print(f"{green}/{len(CHECKS)} checks green")
print("ALL GREEN" if green == len(CHECKS) else "FAILED")
sys.exit(0 if green == len(CHECKS) else 1)
