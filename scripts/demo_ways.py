#!/usr/bin/env python3
"""Live demo: the TarelGo Ways Hub (v1.3.0) — external participants (tgw_).

One live node + a plain HTTP "external party". The steward invites, the
party redeems, the door answers, OAuth 2.1 rotates, the steward revokes.

Run:  python3 scripts/demo_ways.py
"""
import base64
import hashlib
import json
import os
import pathlib
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
os.chdir(pathlib.Path(__file__).resolve().parent.parent)

tmp = tempfile.mkdtemp(prefix="aia-ways-demo-")
os.environ["AIA_DATA_DIR"] = tmp
os.environ["AIA_ADMIN_PATH"] = "panel-demo"
os.environ["AIA_SCHEDULER"] = "0"
os.environ["AIA_DEMO_SEED"] = "0"
os.environ["TARELGO_FEDERATION_MODE"] = "core"
os.environ["TARELGO_WAYS_HUB_ENABLED"] = "1"

import uvicorn  # noqa: E402
from aia import db, federation, ways  # noqa: E402
from aia.web import app as webapp  # noqa: E402

db.init()
federation.ensure()
fed = federation.create_federation("Ways Demo Federation")

srv = uvicorn.Server(uvicorn.Config(webapp.app, host="127.0.0.1", port=0, log_level="error"))
threading.Thread(target=srv.run, daemon=True).start()
for _ in range(60):
    if srv.started:
        break
    time.sleep(0.2)
BASE = f"http://127.0.0.1:{srv.servers[0].sockets[0].getsockname()[1]}"


def req(method, path, body=None, headers=None):
    r = urllib.request.Request(BASE + path, method=method,
                               data=json.dumps(body).encode() if body is not None else None,
                               headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(r, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except ValueError:
            return e.code, {}


print("=== TarelGo Ways Hub — live demo ===")
print(f"  node            : {BASE}")
print(f"  federation      : {fed['federation_name']} ({fed['tgf']})")
print(f"  discovery       : {BASE}/.well-known/tarelgo-ways.json")

print("\n=== 1. the steward invites an external AGENT (HITL = this call) ===")
inv = ways.create_invitation("external_agent",
                             redirect_uri="http://localhost:9/agent-cb",
                             display_name="Demo Agent")
print(f"  invitation      : {inv['invitation'][:24]}…  (expires in {inv['expires_in_hours']}h)")
print(f"  scopes          : {', '.join(inv['scopes'])}")

print("\n=== 2. the external party redeems it (once) ===")
st, out = req("POST", "/ways/v1/invite/redeem", {"invitation": inv["invitation"],
                                                 "display_name": "Demo Agent"})
tgw, key = out["tgw"], out["api_key"]
print(f"  HTTP {st} -> tgw_: {tgw}  kid: {out['kid']}")
print(f"  api_key         : {key[:18]}… (shown once)")
print(f"  membership      : {out.get('membership', {}).get('role')} of {out.get('membership', {}).get('tgf')}")

print("\n=== 3. the agent calls the sandbox door ===")
st, r = req("POST", "/ways/v1/door", {"action": "status"},
            {"Authorization": "Bearer " + key, "X-TarelGo-Via": "direct"})
print(f"  status          : HTTP {st} -> {r['result']['membership']}, version {r['result']['version']}, via={r['result']['_via']}")
st, r = req("POST", "/ways/v1/door", {"action": "federation.members"},
            {"Authorization": "Bearer " + key, "X-TarelGo-Via": "gate_ai_proxy"})
print(f"  members         : HTTP {st} -> {len(r['result']['members'])} member(s), via={r['result']['_via']}")
for m in r["result"]["members"]:
    print(f"     - {m['member_id']} [{m['member_kind']}/{m['role']}/{m['status']}]")

print("\n=== 4. OAuth 2.1 + PKCE (S256) ===")
ver = base64.urlsafe_b64encode(os.urandom(48)).rstrip(b"=").decode()[:64]
chal = base64.urlsafe_b64encode(hashlib.sha256(ver.encode()).digest()).rstrip(b"=").decode()
st, a = req("POST", "/ways/v1/oauth/authorize",
            {"client_id": tgw, "code_challenge": chal, "code_challenge_method": "S256",
             "redirect_uri": "http://localhost:9/agent-cb", "scope": "federation:read status:read"})
st, t = req("POST", "/ways/v1/oauth/token",
            {"client_id": tgw, "code": a["code"], "code_verifier": ver,
             "redirect_uri": "http://localhost:9/agent-cb"})
print(f"  authorize/token : HTTP {st}, access_token lives {t['expires_in']}s")
st, r = req("POST", "/ways/v1/door", {"action": "federation.info"},
            {"Authorization": "Bearer " + t["access_token"]})
print(f"  door via oauth  : HTTP {st} -> {r['result']['federation']['federation_name']}")

print("\n=== 5. rotation + revocation ===")
fresh = ways.rotate_api_key(tgw, out["kid"])
print(f"  rotated kid     : {out['kid']} -> {fresh['kid']} (grace 300s)")
ways.revoke_grant(tgw, by="steward", reason="demo: the work is done")
st, r = req("POST", "/ways/v1/door", {"action": "status"},
            {"Authorization": "Bearer " + key})
print(f"  after revoke    : HTTP {st} (401 = the kill-switch worked)")
st, v = req("GET", f"/ways/v1/verify/{tgw}")
print(f"  verify-URL      : valid={v['valid']}")

print("\n=== done — Ways Hub is live in 1.3.0 ===")
print(f"  panel           : {BASE}/{os.environ['AIA_ADMIN_PATH']}/federation")
print("  (the node still runs — Ctrl+C stops the demo)")

try:
    while True:
        time.sleep(3600)
except KeyboardInterrupt:
    pass
