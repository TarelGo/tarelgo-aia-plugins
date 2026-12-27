#!/usr/bin/env python3
"""TarelGo AIA 1.2.0 — live two-node federation demo.

Boots TWO REAL aia-service processes on this machine (separate data dirs,
separate ports), hosts a federation on the first one (TarelGo Hub) and joins
it from the second one — then walks the whole protocol over real HTTP:

  hub boots        -> federation created (owner), hub doors open
  node2 boots      -> auto-join: hello -> challenge -> proof -> accept
  certificate      -> issued by the core, stored on BOTH sides
  heartbeat        -> signed envelope accepted, last_seen updated
  discovery.json   -> shows both members
  verify-URL       -> certificate valid
  leave            -> signed leave, hub marks the member left

Run from the repo root:   python3 scripts/demo_federation.py
"""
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
sys.path.insert(0, str(ROOT))

HUB_PORT = int(os.environ.get("DEMO_HUB_PORT", "8201"))
JOIN_PORT = int(os.environ.get("DEMO_JOIN_PORT", "8202"))
HUB = f"http://127.0.0.1:{HUB_PORT}"


def banner(text):
    print(f"\n=== {text} " + "=" * max(0, 60 - len(text)))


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
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "aia.web.app:app",
         "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, start_new_session=True)


def wait_health(base, timeout=40):
    for _ in range(int(timeout * 2)):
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


def main():
    hub_dir, join_dir = "/tmp/tg-demo-hub", "/tmp/tg-demo-join"
    procs = []
    try:
        banner(f"1. booting TarelGo Hub on :{HUB_PORT}")
        procs.append(start_node(HUB_PORT, hub_dir,
                                {"TARELGO_HUB_BOOTSTRAP_FEDERATION": "1"}))
        print(f"   waiting for {HUB}/health ...", end="", flush=True)
        ok = wait_health(HUB)
        print(" UP" if ok else " FAILED")
        wk = httpx.get(HUB + "/.well-known/tarelgo-hub.json", timeout=5).json()
        fed = wk["federation"]
        print(f"   federation : {fed['federation_name']}  ({fed['tgf']})")
        print(f"   core       : {fed['federation_core_tga']}")
        print(f"   well-known : {HUB}/.well-known/tarelgo-hub.json")

        banner(f"2. booting a second AIA on :{JOIN_PORT} and joining the hub")
        print(f"   (one env var: TARELGO_HUB_JOIN_URL={HUB})")
        procs.append(start_node(JOIN_PORT, join_dir,
                                {"TARELGO_HUB_JOIN_URL": HUB}))
        print(f"   waiting for both to talk ...", end="", flush=True)
        joined = False
        for _ in range(60):
            try:
                con = node_db(hub_dir)
                n = con.execute("SELECT COUNT(*) c FROM tg_federation_members "
                                "WHERE status='active'").fetchone()["c"]
                con.close()
                joined = n >= 2
                if joined:
                    break
            except sqlite3.Error:
                pass
            time.sleep(0.7)
        print(" JOINED" if joined else " FAILED")

        banner("3. the federation over real HTTP")
        doc = httpx.get(HUB + "/hub/v1/discovery.json", timeout=5).json()
        core_tga = doc["federation"]["federation_core_tga"]
        print(f"   discovery members ({doc['members_count']}):")
        for m in doc["members"]:
            who = "CORE" if m["tga"] == core_tga else "member"
            print(f"     [{who:>6}] {m['tga']}  {m['name']}")
        joiner_tga = [m["tga"] for m in doc["members"] if m["tga"] != core_tga][0]
        v = httpx.get(HUB + f"/hub/v1/verify/{joiner_tga}", timeout=5).json()
        print(f"   verify-URL : {joiner_tga} -> valid={v['valid']} "
              f"(cert {v['certificate_hash'][:18]}...)")

        banner("4. signed heartbeat (Ed25519 envelope) + replay guard")
        con = node_db(join_dir)
        tgf = con.execute("SELECT tgf FROM tg_federations WHERE is_local=0").fetchone()["tgf"]
        con.close()
        from aia.identity import Identity
        node = Identity(data_dir=pathlib.Path(join_dir))
        env = {"version": 1, "trace_id": "00-demo", "from_tga": node.tga,
               "to_tga": core_tga, "action": "heartbeat", "params": {},
               "ts": time.time(), "nonce": "demo-" + str(time.time()),
               "federation_id": tgf}
        env["signature"] = node.sign_obj(env)
        r = httpx.post(HUB + "/hub/v1/heartbeat", json=env, timeout=5)
        print(f"   heartbeat  : HTTP {r.status_code} -> {r.json()}")
        r2 = httpx.post(HUB + "/hub/v1/heartbeat", json=env, timeout=5)
        print(f"   same again : HTTP {r2.status_code} -> "
              f"{r2.json().get('error')} (replay protection)")

        banner("5. signed leave")
        env.pop("signature", None)  # never sign over an old signature
        env["action"] = "leave"
        env["nonce"] = "demo-leave-" + str(time.time())
        env["signature"] = node.sign_obj(env)
        r = httpx.post(HUB + "/hub/v1/leave", json=env, timeout=5)
        print(f"   leave      : HTTP {r.status_code} -> {r.json()}")
        doc = httpx.get(HUB + "/hub/v1/discovery.json", timeout=5).json()
        print(f"   discovery  : {doc['members_count']} member(s) left in the list")

        banner("done — this is exactly what the next push ships")
        print(f"   panel of the hub : http://127.0.0.1:{HUB_PORT}/panel-{HUB_PORT}/federation")
        print(f"   (both processes still run — Ctrl+C stops the demo)")
        try:
            signal.pause()
        except (AttributeError, KeyboardInterrupt):
            pass
    finally:
        for p in procs:
            try:
                os.killpg(os.getpgid(p.pid), signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass


if __name__ == "__main__":
    main()
