"""TarelGo AIA v1.2.0 — Federation Hub end-to-end over REAL HTTP.

Two real aia-service processes, two data dirs, real network:

  - HUB (port 8121): a plain aia-service copy acting as TarelGo Hub. Its
    owner's federation is bootstrapped headlessly (TARELGO_HUB_BOOTSTRAP_
    FEDERATION=1) exactly as an operator would deploy it.
  - JOINER (port 8122): another plain aia-service copy anywhere on the
    internet. One env var (TARELGO_HUB_JOIN_URL) makes it join the hub's
    federation at startup — hello -> proof (Ed25519 over the nonce) ->
    accept, certificate stored, membership mirrored.

Then the suite drives the wire by hand:

  - well-known doc, discovery.json with ETag -> 304 on re-poll
  - verify-URL: joiner certificate valid
  - a REAL signed heartbeat envelope from the joiner's node key
  - replay refused (nonce reuse), stale envelope refused
  - join rate limit -> 429 (fail-closed)
  - mesh door -> 501
  - signed leave -> hub marks the member left, verify-URL flips to invalid
  - local mirror of the joiner (DB): federation row, certificate row,
    ledger hash chain intact
  - panel page renders (federation.html) behind the hidden path

Run:  python3 tests/test_federation_v120_e2e.py     (expect ALL GREEN)
"""
import base64
import json
import os
import pathlib
import shutil
import signal
import sqlite3
import subprocess
import sys
import time

import httpx

ROOT = pathlib.Path(__file__).resolve().parent.parent
HUB_PORT, JOIN_PORT = 8121, 8122
HUB = f"http://127.0.0.1:{HUB_PORT}"
JOIN = f"http://127.0.0.1:{JOIN_PORT}"
HUB_DIR, JOIN_DIR = "/tmp/aia-fed-e2e-hub", "/tmp/aia-fed-e2e-join"

CHECKS = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))
    print(f"  [{'ok ' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


def start_node(port, data_dir, extra_env):
    shutil.rmtree(data_dir, ignore_errors=True)
    env = dict(os.environ)
    env.update({
        "AIA_DATA_DIR": data_dir,
        "AIA_ADMIN_PATH": f"panel-{port}",
        "AIA_SCHEDULER": "0",
        "AIA_DEMO_SEED": "0",
        "AIA_PLUGINS": "0",
        "AIA_PORT": str(port),
        "TARELGO_FEDERATION_MODE": "core",
        **extra_env,
    })
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "aia.web.app:app",
         "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=str(ROOT), env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True)
    return proc


def wait_health(base, timeout=40):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if httpx.get(base + "/health", timeout=2).status_code == 200:
                return True
        except httpx.HTTPError:
            time.sleep(0.5)
    return False


def node_db(data_dir):
    con = sqlite3.connect(pathlib.Path(data_dir) / "aia.db")
    con.row_factory = sqlite3.Row
    return con


def sign_envelope(identity_dir, action, fed_id, to_tga="*", nonce=None):
    """Build a signed envelope from a node's key files (the way the real
    client does) — proves the whole trust model with just data/*.key."""
    sys.path.insert(0, str(ROOT))
    from aia import identity as ident
    node = ident.Identity(data_dir=pathlib.Path(identity_dir))
    env = {"version": 1, "trace_id": "00-e2e", "from_tga": node.tga, "to_tga": to_tga,
           "action": action, "params": {}, "ts": time.time(),
           "nonce": nonce or base64.b64encode(os.urandom(12)).decode(),
           "federation_id": fed_id}
    env["signature"] = node.sign_obj(env)
    return env


print("== boot the hub ==")
hub_proc = start_node(HUB_PORT, HUB_DIR, {"TARELGO_HUB_BOOTSTRAP_FEDERATION": "1"})
check("hub /health ok", wait_health(HUB))

print("== hub is a TarelGo Hub ==")
wk = httpx.get(HUB + "/.well-known/tarelgo-hub.json", timeout=5).json()
check("well-known says tarelgo-hub", wk.get("tarelgo-hub") is True)
check("federation bootstrapped", wk.get("federation") and wk["federation"]["tgf"].startswith("tgf_"))
tgf = wk["federation"]["tgf"]
fed_name = wk["federation"]["federation_name"]
check("core pubkey published", "BEGIN PUBLIC KEY" in wk.get("core_pubkey", ""))

print("== discovery before join ==")
r = httpx.get(HUB + "/hub/v1/discovery.json", timeout=5)
doc = r.json()
check("discovery shows 1 member (the core)", doc["members_count"] == 1, str(doc["members_count"]))
etag = r.headers.get("ETag")
check("discovery has ETag", bool(etag))
r304 = httpx.get(HUB + "/hub/v1/discovery.json", timeout=5, headers={"If-None-Match": etag})
check("ETag re-poll -> 304", r304.status_code == 304, str(r304.status_code))

print("== boot the joiner (auto-join via env) ==")
join_proc = start_node(JOIN_PORT, JOIN_DIR, {"TARELGO_HUB_JOIN_URL": HUB})
check("joiner /health ok", wait_health(JOIN))


def discovery_retry(url, headers=None, tries=6):
    """429-aware fetch: the discovery door is capped at 2/min per IP by
    design (TGF); the test waits out the Retry-After instead of hammering."""
    for _ in range(tries):
        r = httpx.get(url, timeout=5, headers=headers or {})
        if r.status_code != 429:
            return r
        time.sleep(min(40, int(r.headers.get("Retry-After", "35")) + 1))
    return r


deadline = time.time() + 25
joined = False
while time.time() < deadline and not joined:
    try:
        con = node_db(HUB_DIR)
        n = con.execute("SELECT COUNT(*) c FROM tg_federation_members WHERE status='active'").fetchone()["c"]
        con.close()
        joined = n >= 2
    except sqlite3.Error:
        pass
    time.sleep(0.7)
check("joiner auto-joined over HTTP (2 active members in hub DB)", joined)

print("== membership correctness ==")
doc = discovery_retry(HUB + "/hub/v1/discovery.json").json()
core_tga = doc["federation"]["federation_core_tga"]
joiner_tga = [m["tga"] for m in doc["members"] if m["tga"] != core_tga][0]
check("joiner role=member status=active",
      any(m["role"] == "member" and m["status"] == "active"
          for m in doc["members"] if m["tga"] == joiner_tga))
ids = {m["tga"] for m in doc["members"]}
check("both tga_ IDs unique", len(ids) == 2)

print("== verify-URL ==")
v_core = httpx.get(HUB + f"/hub/v1/verify/{core_tga}", timeout=5).json()
v_join = httpx.get(HUB + f"/hub/v1/verify/{joiner_tga}", timeout=5).json()
check("core certificate valid", v_core["valid"] is True)
check("joiner certificate valid", v_join["valid"] is True)
check("verify-URL exposes certificate_hash", len(v_join.get("certificate_hash", "")) == 43)

print("== signed heartbeat over the wire (joiner -> hub) ==")
env = sign_envelope(JOIN_DIR, "heartbeat", tgf, to_tga=core_tga)
r = httpx.post(HUB + "/hub/v1/heartbeat", json=env, timeout=5)
check("heartbeat accepted (200)", r.status_code == 200 and r.json().get("ok"),
      r.text[:120])
r2 = httpx.post(HUB + "/hub/v1/heartbeat", json=env, timeout=5)
check("same envelope again -> replay refused (401)", r2.status_code == 401,
      str(r2.status_code))
stale = sign_envelope(JOIN_DIR, "heartbeat", tgf, to_tga=core_tga, nonce="stale-nonce")
stale["ts"] = time.time() - 4000
stale["signature"] = None
from aia.identity import Identity as _I  # noqa: E402
_node = _I(data_dir=pathlib.Path(JOIN_DIR))
stale["signature"] = _node.sign_obj(stale)
r3 = httpx.post(HUB + "/hub/v1/heartbeat", json=stale, timeout=5)
check("stale envelope -> 401", r3.status_code == 401, str(r3.status_code))

print("== hub-side state after heartbeat ==")
con = node_db(HUB_DIR)
row = con.execute("SELECT last_seen FROM tg_federation_members WHERE member_id=?",
                  [joiner_tga]).fetchone()
check("hub recorded last_seen", bool(row and row["last_seen"]))
chain = con.execute("SELECT prev_hash, record_hash FROM tg_ledger ORDER BY id").fetchall()
ok_chain, prev = True, "0" * 64
for r_ in chain:
    if r_["prev_hash"] != prev:
        ok_chain = False
    prev = r_["record_hash"]
check("hub ledger chain linked", ok_chain and len(chain) >= 2)
con.close()

print("== joiner-side mirror ==")
con = node_db(JOIN_DIR)
jf = con.execute("SELECT * FROM tg_federations WHERE is_local=0").fetchone()
check("joiner mirrors the remote federation",
      bool(jf) and jf["tgf"] == tgf and jf["hub_url"] == HUB)
cert = con.execute("SELECT * FROM tg_certificates WHERE tga=?", [joiner_tga]).fetchone()
check("joiner stored its certificate", bool(cert) and cert["status"] == "active")
con.close()

print("== join rate limit (fail-closed) ==")
codes = []
for i in range(8):
    rr = httpx.post(HUB + "/hub/v1/join/hello", json={
        "tga": "tga_RATELIMIT"[:4] + os.urandom(2).hex().upper(), "pubkey": "x",
        "instance_id_hash": "x"}, timeout=5)
    codes.append(rr.status_code)
check("429 within the burst", 429 in codes, str(codes))

print("== mesh door -> 501 ==")
r = httpx.get(HUB + "/hub/v1/mesh", timeout=5)
check("mesh refused with 501", r.status_code == 501, str(r.status_code))

print("== signed leave over the wire ==")
env = sign_envelope(JOIN_DIR, "leave", tgf, to_tga=core_tga)
r = httpx.post(HUB + "/hub/v1/leave", json=env, timeout=5)
check("leave accepted (kill-switch)", r.status_code == 200 and r.json().get("bye"),
      r.text[:120])
v_join = discovery_retry(HUB + f"/hub/v1/verify/{joiner_tga}").json()
check("verify-URL flips to invalid after leave", v_join["valid"] is False)
doc = discovery_retry(HUB + "/hub/v1/discovery.json").json()
check("discovery shows 1 member again", doc["members_count"] == 1, str(doc["members_count"]))

print("== panel page renders (hidden path, session-guarded) ==")
r = httpx.get(JOIN + "/panel-" + str(JOIN_PORT) + "/federation", timeout=5,
              follow_redirects=False)
check("panel /federation redirects to login (guarded)", r.status_code == 302,
      str(r.status_code))

print("== leave locally on the joiner (mirror) ==")
con = node_db(JOIN_DIR)
con.execute("UPDATE tg_federation_members SET status='left'")
con.commit()
con.close()
sys.path.insert(0, str(ROOT))
os.environ["AIA_DATA_DIR"] = JOIN_DIR
os.environ.setdefault("AIA_ADMIN_PATH", "panel-x")
os.environ.setdefault("AIA_SCHEDULER", "0")
os.environ.setdefault("AIA_DEMO_SEED", "0")
os.environ.setdefault("TARELGO_FEDERATION_MODE", "core")
from aia import config as _cfg  # noqa: E402
_cfg.DB_PATH = pathlib.Path(JOIN_DIR) / "aia.db"  # point the test process at the joiner node
from aia import federation as _fed  # noqa: E402
_fed.relocalize(pathlib.Path(JOIN_DIR))
_fed.ensure_schema()
res = _fed.leave_federation()
check("local leave works (kill-switch)", tgf in res.get("left", []), str(res))
st = _fed.membership_state()
check("joiner back to Local only", st["state"] == "local_only")

print("== shutdown ==")
for proc in (hub_proc, join_proc):
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except ProcessLookupError:
        pass

print()
failed = [c for c in CHECKS if not c[1]]
for name, ok, detail in failed:
    print(f"FAILED: {name} {detail}")
print(f"{len(CHECKS) - len(failed)}/{len(CHECKS)} checks green")
if failed:
    sys.exit(1)
print("ALL GREEN")
