"""TarelGo AIA v1.3.0 — Ways Hub e2e (real HTTP, ONE live node).

The "external party" is a plain HTTP client: it never touches the kernel,
only the public doors. Covers:

  - doors closed (503 ways_closed) in preview mode, then opened via core+flag
  - discovery document
  - steward invitation (kernel-side, as the panel does) -> redeem over HTTP
  - API-key door calls with via=direct and via=gate_ai_proxy
  - full OAuth 2.1: authorize (JSON) -> token (S256 verifier) -> door ->
    refresh rotation -> REUSE -> family dead
  - browser-flow authorize (302 redirect with ?code=)
  - quotas -> 429 (tight cap)
  - steward revocation -> 401 everywhere + verify-URL flips
  - external membership visible in the federation member list
  - panel Federation page still renders (session-guarded)

Run:  python3 tests/test_ways_v130_e2e.py     (expect ALL GREEN)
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

os.environ["AIA_DATA_DIR"] = "/tmp/aia-ways-e2e"
os.environ["AIA_ADMIN_PATH"] = "panel-e2e"
os.environ["AIA_SCHEDULER"] = "0"
os.environ["AIA_DEMO_SEED"] = "0"
os.environ["AIA_PLUGINS"] = "0"
os.environ["TARELGO_FEDERATION_MODE"] = "preview"   # start CLOSED on purpose
os.environ["TARELGO_WAYS_HUB_ENABLED"] = "0"
os.environ["TARELGO_WAYS_KEY_GRACE_SEC"] = "1"
os.environ["TARELGO_WAYS_MAX_CALLS_DAY"] = "7"
shutil.rmtree("/tmp/aia-ways-e2e", ignore_errors=True)
pathlib.Path("/tmp/aia-ways-e2e").mkdir(parents=True)
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CHECKS = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))
    print(f"  [{'ok ' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


import uvicorn  # noqa: E402
from aia import config, db, federation, ways  # noqa: E402
from aia.web import app as webapp  # noqa: E402

db.init()
federation.ensure()
srv = uvicorn.Server(uvicorn.Config(webapp.app, host="127.0.0.1", port=0, log_level="error"))
threading.Thread(target=srv.run, daemon=True).start()
for _ in range(60):
    if srv.started:
        break
    time.sleep(0.2)
BASE = f"http://127.0.0.1:{srv.servers[0].sockets[0].getsockname()[1]}"
PANEL = BASE + "/" + config.ADMIN_PATH


def req(method, path, body=None, headers=None):
    r = urllib.request.Request(BASE + path, method=method,
                               data=json.dumps(body).encode() if body is not None else None,
                               headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(r, timeout=15) as resp:
            raw = resp.read().decode()
            try:
                return resp.status, json.loads(raw or "{}")
            except ValueError:
                return resp.status, {"raw": raw[:200]}   # HTML pages (panel)
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw or "{}")
        except ValueError:
            return e.code, {"raw": raw[:200]}


fed = federation.create_federation("Ways E2E Fed")
TGf = fed["tgf"]

print("== doors closed while preview/flag-off ==")
st, b = req("GET", "/.well-known/tarelgo-ways.json")
check("discovery closed (503 ways_closed)", st == 503 and b.get("error") == "ways_closed",
      f"{st} {b.get('error')}")
st, b = req("POST", "/ways/v1/invite/redeem", {"invitation": "x"})
check("redeem closed", st == 503, str(st))
st, b = req("POST", "/ways/v1/door", {"action": "status"})
check("door closed", st == 503, str(st))

print("== open the doors (core + flag) ==")
os.environ["TARELGO_FEDERATION_MODE"] = "core"
os.environ["TARELGO_WAYS_HUB_ENABLED"] = "1"
import importlib  # noqa: E402
importlib.reload(config)
ways_module_patch = req  # noqa: F841
# the app reads config lazily through federation.mode()/ways.enabled(); the
# reload above is enough for the doors to open (no server restart needed).
st, b = req("GET", "/.well-known/tarelgo-ways.json")
check("discovery open (200)", st == 200 and b.get("tarelgo-ways") is True, f"{st}")
check("discovery names the door endpoint", b.get("endpoints", {}).get("door") == "/ways/v1/door")
check("discovery advertises S256", b.get("oauth", {}).get("code_challenge_method") == "S256")

print("== steward issues an invitation; the external party redeems ==")
inv = ways.create_invitation("external_agent", redirect_uri="http://localhost:9/cb",
                             display_name="E2E Agent")
st, out = req("POST", "/ways/v1/invite/redeem",
              {"invitation": inv["invitation"], "display_name": "E2E Agent"})
check("redeem 200", st == 200 and out.get("ok") is True, f"{st} {str(out)[:80]}")
TGW, KEY, KID = out["tgw"], out["api_key"], out["kid"]
check("tgw_ + api_key + kid returned once", TGW.startswith("tgw_") and KEY.startswith("tgwkey_"))
check("membership created (external/consumer)",
      federation.member(TGf, TGW)["role"] == "consumer")
st, v = req("GET", f"/ways/v1/verify/{TGW}")
check("verify-URL valid over HTTP", st == 200 and v.get("valid") is True
      and v.get("membership", {}).get("tgf") == TGf)

print("== the door over HTTP (api key) ==")
st, r = req("POST", "/ways/v1/door", {"action": "status"},
            {"Authorization": "Bearer " + KEY, "X-TarelGo-Via": "direct"})
check("door status 200", st == 200 and r["result"]["ok"] is True, f"{st} {str(r)[:90]}")
check("via=direct stamped", r["result"].get("_via") == "direct")
st, r = req("POST", "/ways/v1/door", {"action": "federation.info"},
            {"Authorization": "Bearer " + KEY, "X-TarelGo-Via": "gate_ai_proxy"})
check("door federation.info via gate_ai_proxy", st == 200
      and r["result"]["federation"]["tgf"] == TGf, f"{st} {str(r)[:90]}")
st, r = req("POST", "/ways/v1/door", {"action": "status"}, {"Authorization": "Bearer nope"})
check("bad key -> 401", st == 401, str(st))
st, r = req("POST", "/ways/v1/door", {"action": "tasks.submit"},
            {"Authorization": "Bearer " + KEY})
check("non-allowlisted action -> 400", st == 400, str(st))

print("== full OAuth 2.1 over HTTP ==")
inv2 = ways.create_invitation("external_client", redirect_uri="http://localhost:9/cb2",
                              scopes=["status:read"])
st, cl = req("POST", "/ways/v1/invite/redeem", {"invitation": inv2["invitation"]})
ver = base64.urlsafe_b64encode(os.urandom(48)).rstrip(b"=").decode()[:64]
chal = base64.urlsafe_b64encode(hashlib.sha256(ver.encode()).digest()).rstrip(b"=").decode()
st, a = req("POST", "/ways/v1/oauth/authorize",
            {"client_id": cl["tgw"], "code_challenge": chal,
             "code_challenge_method": "S256", "redirect_uri": "http://localhost:9/cb2",
             "scope": "status:read"})
check("authorize (JSON) 200", st == 200 and a.get("code", "").startswith("tgwcode_"), f"{st}")
st, t = req("POST", "/ways/v1/oauth/token",
            {"client_id": cl["tgw"], "code": a["code"], "code_verifier": ver,
             "redirect_uri": "http://localhost:9/cb2"})
check("token exchange 200", st == 200 and t.get("access_token", "").startswith("tgwat_"),
      f"{st} {str(t)[:80]}")
st, r = req("POST", "/ways/v1/door", {"action": "status"},
            {"Authorization": "Bearer " + t["access_token"]})
check("door with bearer token", st == 200 and r["result"]["ok"] is True)

print("== browser flow (302) ==")
ver2 = base64.urlsafe_b64encode(os.urandom(48)).rstrip(b"=").decode()[:64]
chal2 = base64.urlsafe_b64encode(hashlib.sha256(ver2.encode()).digest()).rstrip(b"=").decode()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


opener = urllib.request.build_opener(NoRedirect)
r2 = urllib.request.Request(
    BASE + "/ways/v1/oauth/authorize?client_id=" + cl["tgw"] + "&code_challenge=" + chal2
    + "&code_challenge_method=S256&redirect_uri=http%3A%2F%2Flocalhost%3A9%2Fcb2"
      "&scope=status%3Aread")
loc, code_st = None, None
try:
    resp = opener.open(r2, timeout=15)
    code_st, loc = resp.status, resp.headers.get("Location")
except urllib.error.HTTPError as e:
    code_st, loc = e.code, e.headers.get("Location")
check("authorize redirects 302", code_st == 302 and "code=" in (loc or ""),
      f"{code_st} {loc[:60]}")
code3 = (loc or "").split("code=")[1].split("&")[0]
st, t3 = req("POST", "/ways/v1/oauth/token",
             {"client_id": cl["tgw"], "code": code3, "code_verifier": ver2,
              "redirect_uri": "http://localhost:9/cb2"})
check("browser-flow code exchanges", st == 200 and t3.get("refresh_token"))

print("== refresh rotation + reuse over HTTP ==")
st, t4 = req("POST", "/ways/v1/oauth/token",
             {"grant_type": "refresh_token", "client_id": cl["tgw"],
              "refresh_token": t["refresh_token"]})
check("refresh 200", st == 200 and t4.get("refresh_token") != t["refresh_token"], f"{st}")
st, e4 = req("POST", "/ways/v1/oauth/token",
             {"grant_type": "refresh_token", "client_id": cl["tgw"],
              "refresh_token": t["refresh_token"]})
check("refresh REUSE -> 400", st == 400, f"{st} {str(e4)[:70]}")
st, r = req("POST", "/ways/v1/door", {"action": "status"},
            {"Authorization": "Bearer " + t4["access_token"]})
check("whole family dead after reuse", st == 401, str(st))

print("== quotas over HTTP (cap 7) ==")
seen429 = False
last = None
for i in range(9):
    st, r = req("POST", "/ways/v1/door", {"action": "status"},
                {"Authorization": "Bearer " + KEY})
    last = st
    if st == 429:
        seen429 = True
        break
    time.sleep(0.05)
check("daily quota trips 429 over HTTP", seen429, f"last={last}")
st, r = req("POST", "/ways/v1/door", {"action": "status"}, {"Authorization": "Bearer " + KEY})
check("fail-closed stays 429", st == 429, str(st))

print("== revocation over HTTP ==")
st, r = req("POST", "/ways/v1/door", {"action": "status"},
            {"Authorization": "Bearer " + cl["api_key"]})
check("other client unaffected by quota", st == 200, str(st))
ways.revoke_grant(cl["tgw"], by="steward", reason="e2e revocation")
st, r = req("POST", "/ways/v1/door", {"action": "status"},
            {"Authorization": "Bearer " + cl["api_key"]})
check("revoked grant -> 401", st == 401, str(st))
st, v = req("GET", f"/ways/v1/verify/{cl['tgw']}")
check("verify-URL flips to invalid", st == 200 and v.get("valid") is False)

print("== panel still guarded ==")
r2 = urllib.request.Request(BASE + "/" + config.ADMIN_PATH + "/federation")
try:
    resp = opener.open(r2, timeout=15)
    guard_st = resp.status
except urllib.error.HTTPError as e:
    guard_st = e.code
check("panel federation redirects to login (guarded)", guard_st in (302, 303, 401, 403),
      str(guard_st))

print()
green = sum(1 for _, okc, _ in CHECKS if okc)
print(f"{green}/{len(CHECKS)} checks green")
print("ALL GREEN" if green == len(CHECKS) else "FAILED")
sys.exit(0 if green == len(CHECKS) else 1)
