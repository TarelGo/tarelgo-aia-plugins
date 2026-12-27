#!/usr/bin/env python3
"""TarelGo AIA — the REAL hardware benchmark (measured, not promised).

Boots the actual kernel in this process and measures what a cheap VPS will
feel:

  boot       import + DB init (+ plugin discovery / full 58-plugin load)
  memory     RSS / peak RSS from /proc — the honest 150-200 MB claim
  latency    real HTTP over 127.0.0.1 (uvicorn in-process): p50/p95 for
             /health, the /api/v1/plugins door and a rendered panel page
  cpu        process CPU seconds per 1000 requests
  engine     tree validation + execution of a max-size (30-act) trail

No network leaves the machine. Scheduler off, demo seed off. Every plugin
is enabled for the worst case — a deployment that switched everything on.

Usage:
    python scripts/bench.py                 # human table + JSON on stdout
    python scripts/bench.py --json PATH     # also write the JSON to PATH
"""
import json
import os
import pathlib
import statistics
import sys
import tempfile
import time

REPO = pathlib.Path(__file__).resolve().parent.parent
TMP = pathlib.Path(tempfile.mkdtemp(prefix="aia-bench-"))
os.environ["AIA_DATA_DIR"] = str(TMP / "data")
os.environ["AIA_SCHEDULER"] = "0"
os.environ["AIA_DEMO_SEED"] = "0"
os.environ["AIA_ADMIN_PATH"] = "panel-bench"

sys.path.insert(0, str(REPO))

RESULTS = {"hardware_note": "sandbox VM (see BENCHMARKS.md for the exact box)"}


def rss_kb() -> int:
    """Current resident set size in KB, from /proc (the whole process)."""
    for line in pathlib.Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1])
    return 0


def peak_kb() -> int:
    for line in pathlib.Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1])
    return 0


def mb(kb: int) -> float:
    return round(kb / 1024.0, 1)


def pct(samples: list[float], p: float) -> float:
    s = sorted(samples)
    idx = min(len(s) - 1, max(0, round(p / 100.0 * (len(s) - 1))))
    return round(s[idx] * 1000.0, 2)  # ms


print("TarelGo AIA — REAL benchmark (this box, this build, no magic)\n")

# ------------------------------------------------------------- boot: import
t0 = time.perf_counter()
from aia import config, db, crypto  # noqa: E402
from aia.plugins import manager  # noqa: E402
from aia.engine import tree  # noqa: E402
import_ts = time.perf_counter() - t0
RESULTS["import_kernel_sec"] = round(import_ts, 3)

t0 = time.perf_counter()
db.init()
crypto.fernet()  # materialize data/master.key (sessions depend on it)
init_ts = time.perf_counter() - t0
RESULTS["db_init_sec"] = round(init_ts, 3)
RESULTS["rss_after_boot_mb"] = mb(rss_kb())
print(f"boot    import kernel {import_ts*1000:7.0f} ms | db init {init_ts*1000:6.0f} ms"
      f" | RSS {RESULTS['rss_after_boot_mb']} MB")

# --------------------------------------------------- plugins: 58, worst case
t0 = time.perf_counter()
specs = manager.discover()
disc_ts = time.perf_counter() - t0
RESULTS["plugin_discover_sec"] = round(disc_ts, 3)
RESULTS["plugins_discovered"] = len(specs)

t0 = time.perf_counter()
loaded, failed = 0, []
for row in db.q("SELECT name FROM plugins WHERE status!='error'"):
    ok, _ = manager.enable(row["name"])
    if ok:
        ok2, msg = manager.load(row["name"])
        if ok2:
            loaded += 1
        else:
            failed.append(f"{row['name']}: {msg}")
load_ts = time.perf_counter() - t0
RESULTS["plugin_load_all_sec"] = round(load_ts, 3)
RESULTS["plugins_loaded"] = loaded
RESULTS["plugins_failed"] = failed[:5]
RESULTS["rss_all_plugins_mb"] = mb(rss_kb())
print(f"plugins discover {disc_ts*1000:6.0f} ms ({len(specs)} manifests) | "
      f"load ALL {load_ts*1000:6.0f} ms ({loaded} loaded, {len(failed)} failed) | "
      f"RSS {RESULTS['rss_all_plugins_mb']} MB")

# ------------------------------------------------------- real HTTP over loop
import uvicorn  # noqa: E402
from aia.web.app import app, PANEL  # noqa: E402
from aia import security  # noqa: E402

PORT = 8987
server_cfg = uvicorn.Config(app, host="127.0.0.1", port=PORT,
                            log_level="warning", lifespan="off")
server = uvicorn.Server(server_cfg)
server.install_signal_handlers = lambda: None  # non-main thread
import threading  # noqa: E402
threading.Thread(target=server.run, daemon=True).start()

import httpx  # noqa: E402
base = f"http://127.0.0.1:{PORT}"
for _ in range(100):
    try:
        if httpx.get(base + "/health", timeout=1.0).status_code == 200:
            break
    except Exception:  # noqa: BLE001
        time.sleep(0.05)

security.set_admin("bench-passphrase")
sess_token = security.new_session()
sess = security.read_session(sess_token)
cli = httpx.Client(base_url=base, timeout=10.0,
                   cookies={security.SESSION_COOKIE: sess_token})

# oauth token for the /api/v1 door — public clients only, so: full PKCE flow
import base64 as _b64  # noqa: E402
import hashlib as _hashlib  # noqa: E402
import secrets as _secrets  # noqa: E402
from aia import oauth  # noqa: E402
client = oauth.register_client("bench", ["http://127.0.0.1/cb"], ["plugins:read"])
_verifier = _b64.urlsafe_b64encode(_secrets.token_bytes(48)).rstrip(b"=").decode()
_challenge = _b64.urlsafe_b64encode(
    _hashlib.sha256(_verifier.encode()).digest()).rstrip(b"=").decode()
_state = "bench-" + _secrets.token_hex(4)
r = cli.get(PANEL + "/oauth/authorize", params={
    "response_type": "code", "client_id": client["client_id"],
    "redirect_uri": "http://127.0.0.1/cb", "scope": "plugins:read",
    "state": _state, "code_challenge": _challenge, "code_challenge_method": "S256"})
# the consent form needs the CSRF token of the session — pull it from the page
import re as _re  # noqa: E402
m = _re.search(r'name="_csrf" value="([^"]+)"', r.text)
r = cli.post(PANEL + "/oauth/authorize/consent", data={
    "_csrf": m.group(1) if m else "", "client_id": client["client_id"],
    "redirect_uri": "http://127.0.0.1/cb", "state": _state,
    "code_challenge": _challenge, "scope_str": "plugins:read",
    "decision": "approve"})
_code = _re.search(r"code=([A-Za-z0-9_\-]+)", r.headers.get("location", "") or r.text)
r = cli.post("/api/oauth/token", data={
    "grant_type": "authorization_code", "client_id": client["client_id"],
    "redirect_uri": "http://127.0.0.1/cb", "code": _code.group(1) if _code else "",
    "code_verifier": _verifier})
api_headers = {}
if r.status_code == 200:
    api_headers = {"Authorization": "Bearer " + r.json()["access_token"]}
else:
    print(f"bench: oauth token exchange failed ({r.status_code} {r.text[:80]}) — "
          f"the /api probe will be skipped")


def burst(url: str, n: int, headers: dict | None = None, warmup: int = 10) -> dict:
    for _ in range(warmup):  # compile Jinja, fill caches — one-time costs
        r = cli.get(url, headers=headers or {})
        assert r.status_code == 200, f"{url} warmup -> {r.status_code}"
    lat = []
    cpu0 = time.process_time()
    t0 = time.perf_counter()
    for _ in range(n):
        t1 = time.perf_counter()
        r = cli.get(url, headers=headers or {})
        lat.append(time.perf_counter() - t1)
        assert r.status_code == 200, f"{url} -> {r.status_code}"
    wall = time.perf_counter() - t0
    cpu = time.process_time() - cpu0
    return {"url": url, "n": n,
            "p50_ms": pct(lat, 50), "p95_ms": pct(lat, 95),
            "rps": round(n / wall, 1),
            "cpu_ms_per_1000": round(cpu / n * 1000.0, 1)}


print()
for probe in (("/health", 300, None),
              ("/api/v1/plugins", 200, api_headers),
              (PANEL + "/plugins", 100, None)):
    url, n, hdr = probe
    try:
        res = burst(url, n, hdr)
        key = ("health" if "health" in url else
               "api_plugins" if "/api/" in url else "panel_plugins")
        RESULTS[f"lat_{key}"] = res
        print(f"http GET {url:<22} p50 {res['p50_ms']:7.2f} ms | p95 {res['p95_ms']:7.2f} ms"
              f" | {res['rps']:8.1f} rps | cpu {res['cpu_ms_per_1000']:7.1f} ms/1000")
    except AssertionError as exc:
        print(f"http GET {url:<22} SKIPPED ({exc})")

RESULTS["rss_after_load_mb"] = mb(rss_kb())
RESULTS["rss_peak_mb"] = mb(peak_kb())
print(f"\nmemory  RSS after all probes {RESULTS['rss_after_load_mb']} MB "
      f"(peak {RESULTS['rss_peak_mb']} MB) — flat under sustained load: "
      f"{RESULTS['rss_after_load_mb'] <= RESULTS['rss_all_plugins_mb'] + 60.0}")

# ------------------------------------------------------------ engine micro
big = {"op": "THEN", "items": [{"act": "notify_admin", "params": {"message": "x"}}] * 30}
t0 = time.perf_counter()
for _ in range(200):
    tree.validate(big)
val_us = (time.perf_counter() - t0) / 200 * 1e6

nops = [0]


def _stub(name, params, rctx):
    nops[0] += 1
    return True, "ok"


t0 = time.perf_counter()
for _ in range(200):
    tree.execute(big, {}, _stub)
exec_us = (time.perf_counter() - t0) / 200 * 1e6
RESULTS["tree_validate_30acts_us"] = round(val_us, 1)
RESULTS["tree_execute_30acts_us"] = round(exec_us, 1)
print(f"engine  validate 30-act trail {val_us:8.1f} us | execute (stub) {exec_us:8.1f} us"
      f" | actions executed: {nops[0]}")

server.should_exit = True
print(f"\nverdict: TarelGo AIA {config.VERSION} — measured on this box, "
      f"Python {sys.version.split()[0]}")

if "--json" in sys.argv:
    out = pathlib.Path(sys.argv[sys.argv.index("--json") + 1])
    out.write_text(json.dumps(RESULTS, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"json -> {out}")
