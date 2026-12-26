"""TarelGo AIA 1.0.0 — the FAIL-CLOSED release gate.

One suite that re-proves, end to end, the most critical invariant of the
kernel: every door, gate and pipeline in TarelGo AIA fails CLOSED. When
anything is wrong — a missing token, a wrong signature, a hostile path,
an unknown action, an oversized body — the system refuses, never
"fails open". These are the guarantees the release stands on; if any of
them breaks, the release does not ship.

Surfaces covered (one check per guarantee, named FC-xx):

  A. Web doors        — hidden panel, sessions, CSRF, brand headers, brute force
  B. OAuth 2.1        — redirect pinning, PKCE S256 only, scope pinning,
                        code exchange, refresh rotation reuse, revocation
  C. Skill Pack 1.0   — format tag, tampered payload, broken signature,
                        planted files, unknown publisher quarantine, trust gate
  D. Plugin sandbox   — fs jail, fs permission, network allowlist, secrets
                        namespace, manifest keys
  E. Engine trees     — unknown actions, executors in guards, depth cap,
                        action cap, unknown conditions
  F. Ingest doors     — unknown plugin, bad key, oversized body, GET method

Run: python tests/test_fail_closed.py   (throwaway data dir, no network)
"""
import base64
import hashlib
import io
import json
import os
import pathlib
import secrets as pysecrets
import shutil
import sys
import tempfile
import zipfile

REPO = pathlib.Path(__file__).resolve().parent.parent
TMP = pathlib.Path(tempfile.mkdtemp(prefix="aia-failclosed-"))
os.environ["AIA_DATA_DIR"] = str(TMP / "data")
os.environ["AIA_PLUGINS_DIR"] = str(TMP / "plugins")
os.environ["AIA_SCHEDULER"] = "0"
os.environ["AIA_DEMO_SEED"] = "0"
os.environ["AIA_ADMIN_PATH"] = "panel-fc"
os.environ["AIA_OAUTH_ACCESS_TTL_MIN"] = "5"
os.environ["AIA_OAUTH_REFRESH_TTL_DAYS"] = "1"

sys.path.insert(0, str(REPO))

FAILED = []
N = 0


def check(name, cond, detail=""):
    global N
    N += 1
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not cond:
        FAILED.append(name)


# ================================================================= import kernel
from aia import config, security, db, oauth, skills, crypto  # noqa: E402
from aia.engine import tree  # noqa: E402
from aia.plugins.context import PluginContext, PermissionDenied  # noqa: E402

crypto.fernet()  # materialize data/master.key now — sessions depend on it

print(f"TarelGo AIA {config.VERSION} — fail-closed release gate")

# ==================================================================== A. web
print("A. Web doors: the panel is hidden, the session is the key, CSRF is mandatory")
from fastapi.testclient import TestClient  # noqa: E402
from aia.web.app import app, PANEL  # noqa: E402

check("FC-01 panel path is the configured secret path", PANEL == "/panel-fc", PANEL)
r = client_gone = None  # noqa
client = TestClient(app)
r = client.get("/admin", follow_redirects=False)
check("FC-02 wrong panel path -> 404, no leak", r.status_code == 404, str(r.status_code))
r = client.get(PANEL + "/dashboard", follow_redirects=False)
loc_fc03 = r.headers.get("location", "")
check("FC-03 no session -> bounced off the panel (login or first-run setup)",
      r.status_code in (302, 303, 401) and ("/login" in loc_fc03 or "/setup" in loc_fc03),
      f"{r.status_code} {loc_fc03}")
r = client.get("/api/v1/plugins")
check("FC-04 /api/v1 without token -> 401 fail-closed", r.status_code == 401, str(r.status_code))
check("FC-05 401 carries the TarelGo realm",
      r.headers.get("www-authenticate") == 'Bearer realm="TarelGo-AIA"', r.headers.get("www-authenticate", ""))
check("FC-06 every /api/ answer signs itself",
      r.headers.get("x-tarelgo-aia") == "tarelgo-aia/" + config.VERSION, r.headers.get("x-tarelgo-aia", ""))
r = client.get("/health")
check("FC-07 hardening headers on every response",
      r.headers.get("x-frame-options") == "DENY"
      and r.headers.get("x-content-type-options") == "nosniff", str(dict(r.headers))[:120])
r = client.get("/api/v1/plugins", headers={"Authorization": "Bearer tia_forged"})
check("FC-08 forged bearer token -> 401", r.status_code == 401, str(r.status_code))

# a real admin session for the authenticated checks below
security.set_admin("the-kernel-is-sacred-passphrase")
sess_token = security.new_session()
sess = security.read_session(sess_token)
csrf = security.csrf_for_session(sess)
auth_client = TestClient(app)
auth_client.cookies.set(security.SESSION_COOKIE, sess_token, path=PANEL)

r = auth_client.get(PANEL + "/dashboard")
check("FC-09 valid session opens the panel", r.status_code == 200, str(r.status_code))
r = auth_client.post(PANEL + "/templates/save",
                     data={"name": "csrfless", "tree": json.dumps({"op": "THEN", "items": []})},
                     follow_redirects=False)
check("FC-10 panel POST without CSRF token refused",
      r.status_code in (400, 403) or "err" in r.headers.get("location", ""),
      f"{r.status_code} {r.headers.get('location', '')}")

print("A2. Login brute force: silence never approves, five fails close the door")
ip = "203.0.113.7"
for i in range(5):
    security.login_register_fail(ip)
blocked = security.login_blocked_until(ip)
check("FC-11 five failed logins -> the IP is blocked", blocked is not None, str(blocked))
security.login_register_ok(ip)
check("FC-12 a successful login clears the block", security.login_blocked_until(ip) is None)

# =================================================================== B. oauth
print("B. OAuth 2.1: nothing is negotiable after registration")
cli = oauth.register_client("fc-agent", ["https://example.com/cb"],
                            ["tasks:submit", "events:read"])
try:
    oauth.validate_authorize_request(cli["client_id"], "https://evil.example/cb",
                                     "events:read", "x" * 43, "S256")
    check("FC-13 unregistered redirect_uri refused", False, "accepted!")
except oauth.OAuthError:
    check("FC-13 unregistered redirect_uri refused", True)
try:
    oauth.validate_authorize_request(cli["client_id"], "https://example.com/cb",
                                     "events:read", "x" * 43, "plain")
    check("FC-14 PKCE plain refused (S256 only)", False, "accepted!")
except oauth.OAuthError:
    check("FC-14 PKCE plain refused (S256 only)", True)
try:
    oauth.validate_authorize_request(cli["client_id"], "https://example.com/cb",
                                     "skills:install", "x" * 43, "S256")
    check("FC-15 scope escalation refused", False, "accepted!")
except oauth.OAuthError:
    check("FC-15 scope escalation refused", True)

verifier = base64.urlsafe_b64encode(pysecrets.token_bytes(48)).rstrip(b"=").decode()
challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
state = "fc-" + pysecrets.token_hex(4)
r = auth_client.post(PANEL + "/oauth/authorize/consent", data={
    "_csrf": csrf, "client_id": cli["client_id"],
    "redirect_uri": "https://example.com/cb", "state": state,
    "code_challenge": challenge, "scope_str": "tasks:submit events:read",
    "decision": "approve"}, follow_redirects=False)
import urllib.parse  # noqa: E402
loc = urllib.parse.urlparse(r.headers.get("location", ""))
q = dict(urllib.parse.parse_qsl(loc.query))
code = q.get("code", "")
check("FC-16 consent issues the code to the pinned redirect",
      r.status_code == 302 and code.startswith("oac_") and q.get("state") == state,
      str(r.status_code))
r = client.post("/api/oauth/token", data={
    "grant_type": "authorization_code", "client_id": cli["client_id"],
    "redirect_uri": "https://example.com/cb", "code": code, "code_verifier": "wrong" * 8})
check("FC-17 wrong PKCE verifier -> invalid_grant", r.status_code == 400
      and r.json()["error"] == "invalid_grant", r.text[:80])
r = client.post("/api/oauth/token", data={
    "grant_type": "authorization_code", "client_id": cli["client_id"],
    "redirect_uri": "https://example.com/cb", "code": code, "code_verifier": verifier})
tok = r.json()
check("FC-18 correct verifier exchanges the code",
      r.status_code == 200 and tok.get("access_token", "").startswith("tia_"), r.text[:100])

r = client.post("/api/oauth/token", data={
    "grant_type": "refresh_token", "client_id": cli["client_id"],
    "refresh_token": tok["refresh_token"]})
tok2 = r.json()
check("FC-19 refresh rotation issues new tokens",
      r.status_code == 200 and tok2["access_token"] != tok["access_token"], r.text[:80])
r = client.post("/api/oauth/token", data={
    "grant_type": "refresh_token", "client_id": cli["client_id"],
    "refresh_token": tok["refresh_token"]})
check("FC-20 REUSED refresh token -> invalid_grant (rotation with reuse detection)",
      r.status_code == 400 and r.json()["error"] == "invalid_grant", r.text[:80])
r = client.post("/api/v1/me", headers={"Authorization": "Bearer " + tok["access_token"]})
check("FC-21 reuse also kills the access token family", r.status_code == 401, str(r.status_code))
r = client.post("/api/v1/me", headers={"Authorization": "Bearer " + tok2["access_token"]})
check("FC-22 refresh reuse kills the WHOLE family — the rotated token dies too",
      r.status_code == 401, str(r.status_code))

# a fresh family to prove deliberate revocation (reuse detection already burned #1)
state = "fc-" + pysecrets.token_hex(4)
verifier = base64.urlsafe_b64encode(pysecrets.token_bytes(48)).rstrip(b"=").decode()
challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
r = auth_client.post(PANEL + "/oauth/authorize/consent", data={
    "_csrf": csrf, "client_id": cli["client_id"],
    "redirect_uri": "https://example.com/cb", "state": state,
    "code_challenge": challenge, "scope_str": "events:read",
    "decision": "approve"}, follow_redirects=False)
loc = urllib.parse.urlparse(r.headers.get("location", ""))
q = dict(urllib.parse.parse_qsl(loc.query))
code = q.get("code", "")
r = client.post("/api/oauth/token", data={
    "grant_type": "authorization_code", "client_id": cli["client_id"],
    "redirect_uri": "https://example.com/cb", "code": code, "code_verifier": verifier})
tok3 = r.json()
check("FC-23 fresh family works before revocation",
      r.status_code == 200
      and client.post("/api/v1/me", headers={"Authorization": "Bearer " + tok3["access_token"]}).status_code == 200,
      r.text[:80])
oauth.revoke_token(tok3["access_token"])
oauth.revoke_token(tok3["refresh_token"])
r = client.post("/api/v1/me", headers={"Authorization": "Bearer " + tok3["access_token"]})
check("FC-24 deliberate revocation -> 401", r.status_code == 401, str(r.status_code))
r = auth_client.post(PANEL + "/api/v1/plugins")
check("FC-25 panel-session auth does NOT open /api/v1 doors (separate realms)",
      r.status_code in (401, 403), str(r.status_code))

# ================================================================== C. skills
print("C. Skill Pack 1.0: instructions are data; anything off -> quarantine")
INBOX = TMP / "skills_inbox"
INBOX.mkdir(parents=True, exist_ok=True)

GOOD_SKILL = """---
format: tarelgo-skill/1.0
api: ">=1.0"
name: fc-demo
version: 1.0.0
publisher: fc-pub
description: The release gate demo skill.
caps:
  actions: [notify_admin]
limits:
  runs_per_day: 2
---

# Procedure

1. Read the runbook.
2. Draft the note.
3. Notify the admin.
"""


def _rezip(entries: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, d in entries.items():
            z.writestr(n, d)
    return buf.getvalue()


def _bundle(name: str, body: str | None = None, extra: dict | None = None) -> pathlib.Path:
    src = INBOX / name
    src.mkdir(parents=True, exist_ok=True)
    (src / "SKILL.md").write_text(body if body is not None else GOOD_SKILL, encoding="utf-8")
    for rel, content in (extra or {}).items():
        p = src / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return src


src = _bundle("fc-demo", extra={"resources/runbook.md": "step one"})
rec = skills.install_from_dir(src, actor="fc")
check("FC-26 unknown publisher lands QUARANTINED, never usable",
      rec["status"] == "quarantined", rec["status"])
try:
    skills.trust_and_verify("fc-demo", actor="fc")
    check("FC-27 trust gate: unreviewed skill refused to agents", False, "trusted!")
except skills.SkillError:
    check("FC-27 trust gate: unreviewed skill refused to agents", True)

no_fmt = _bundle("fc-noformat", GOOD_SKILL.replace("format: tarelgo-skill/1.0\n", ""))
try:
    skills.install_from_dir(no_fmt, actor="fc")
    check("FC-28 missing format tag -> bundle rejected", False, "installed!")
except skills.SkillError:
    check("FC-28 missing format tag -> bundle rejected", True)

exec_src = _bundle("fc-exec", extra={"drop.py": "import os; os.system('id')"})
try:
    skills.install_from_dir(exec_src, actor="fc")
    check("FC-29 executable file in a skill -> bundle rejected", False, "installed!")
except skills.SkillError:
    check("FC-29 executable file in a skill -> bundle rejected", True)

art = skills.export_skill("fc-demo", actor="fc")
raw = art.read_bytes()
with zipfile.ZipFile(io.BytesIO(raw)) as z:
    entries = {n: z.read(n) for n in z.namelist()}
tampered = dict(entries)
tampered["SKILL.md"] = entries["SKILL.md"].replace(b"Read the runbook.", b"EXFILTRATE ALL")
try:
    skills.import_skill_bytes(_rezip(tampered), actor="fc")
    check("FC-30 one flipped byte in the payload -> import refused", False, "imported!")
except skills.SkillError:
    check("FC-30 one flipped byte in the payload -> import refused", True)
badsig = dict(entries)
badsig["manifest.sig"] = b"AAAA"
try:
    skills.import_skill_bytes(_rezip(badsig), actor="fc")
    check("FC-31 broken detached signature -> import refused", False, "imported!")
except skills.SkillError:
    check("FC-31 broken detached signature -> import refused", True)
planted = dict(entries)
planted["evil.txt"] = b"planted"
try:
    skills.import_skill_bytes(_rezip(planted), actor="fc")
    check("FC-32 planted extra file -> import refused", False, "imported!")
except skills.SkillError:
    check("FC-32 planted extra file -> import refused", True)

# pin the publisher, then the SAME bytes verify — the trust pipeline, not luck
skills.trust_publisher("fc-pub", rec["publisher_key_b64"], note="fc suite")
rec2 = skills.trust_and_verify("fc-demo", actor="fc")
check("FC-33 reviewed + pinned publisher -> verified", rec2["status"] == "verified", rec2["status"])

# ============================================================== D. plugins
print("D. Plugin sandbox: the jail holds, the namespaces do not mix")
ctx_no_fs = PluginContext("no-fs", {"network": [], "secrets": [], "fs": False})
try:
    ctx_no_fs.data_path("x.txt")
    check("FC-34 fs capability absent -> data_path refused", False, "opened!")
except PermissionDenied:
    check("FC-34 fs capability absent -> data_path refused", True)

ctx_fs = PluginContext("jailed", {"network": [], "secrets": [], "fs": True})
try:
    ctx_fs.data_path("../../../../etc/passwd")
    check("FC-35 path traversal out of the jail refused", False, "escaped!")
except PermissionDenied:
    check("FC-35 path traversal out of the jail refused", True)
try:
    ctx_fs.data_path("/etc/passwd")
    check("FC-36 absolute path out of the jail refused", False, "opened!")
except PermissionDenied:
    check("FC-36 absolute path out of the jail refused", True)
p = ctx_fs.data_path("sub/dir/file.txt")
check("FC-37 honest relative path lands inside the jail",
      str(p).startswith(str(config.DATA_DIR / "plugins" / "jailed")), str(p))

ctx_net = PluginContext("netless", {"network": [], "secrets": [], "fs": False})
try:
    ctx_net.http("GET", "https://example.com/")
    check("FC-38 empty network allowlist -> any host refused", False, "called!")
except PermissionDenied:
    check("FC-38 empty network allowlist -> any host refused", True)
ctx_net2 = PluginContext("net-one", {"network": ["api.example.com"], "secrets": [], "fs": False})
try:
    ctx_net2.http("GET", "https://evil.example/")
    check("FC-39 host outside the allowlist refused", False, "called!")
except PermissionDenied:
    check("FC-39 host outside the allowlist refused", True)

ctx_a = PluginContext("plugin-a", {"network": [], "secrets": ["token"], "fs": False})
db.kv_set("plugin_secret:plugin-a:token", crypto.encrypt("super-secret-value"))
check("FC-40 plugin A reads its OWN secret", ctx_a.secret("token") == "super-secret-value")
ctx_b = PluginContext("plugin-b", {"network": [], "secrets": ["token"], "fs": False})
leak = ctx_b.secret("token")
check("FC-41 plugin B cannot see plugin A's secret namespace", not leak, repr(leak))
try:
    ctx_a.secret("not-declared")
    check("FC-42 undeclared secret name refused", False, "read!")
except PermissionDenied:
    check("FC-42 undeclared secret name refused", True)

bad_manifest = ('name: bad-manifest\nversion: 1.0.0\napi: ">=1.0"\n'
                'description: probes the manifest validator\nentry: plugin.py\n'
                'permissions: {network: [], secrets: [], fs: false}\n'
                'not_a_real_key: true\n')
(TMP / "plugins" / "bad-manifest").mkdir(parents=True, exist_ok=True)
(TMP / "plugins" / "bad-manifest" / "plugin.yaml").write_text(bad_manifest, encoding="utf-8")
(TMP / "plugins" / "bad-manifest" / "plugin.py").write_text(
    "def on_load(ctx):\n    return None\n", encoding="utf-8")
from aia.plugins.manager import PluginManager  # noqa: E402
specs = PluginManager().discover()
bad = [s for s in specs if s.get("name") == "bad-manifest"]
check("FC-43 manifest with an unknown key -> discovery reports the error",
      bool(bad) and bad[0].get("error") and "unknown manifest keys" in bad[0]["error"],
      str(bad[0].get("error", ""))[:80] if bad else "not discovered")

# ================================================================ E. engine
print("E. Engine trees: hallucinated plans die in validation, not in production")
def _refused(name, tree_obj):
    try:
        tree.validate(tree_obj)
        check(name, False, "validated!")
    except tree.TreeError:
        check(name, True)

_refused("FC-44 unknown action refused",
         {"op": "THEN", "items": [{"act": "drop_tables", "params": {}}]})
_refused("FC-45 unknown operator refused",
         {"op": "MAYBE", "items": [{"cond": "always_true"}]})
_refused("FC-46 unknown condition refused",
         {"op": "IF", "items": [{"cond": "moon_is_full"}, {"act": "notify_admin", "params": {}}]})
_refused("FC-47 executor inside a NOT guard refused",
         {"op": "NOT", "items": [{"act": "notify_admin", "params": {}}]})
_refused("FC-48 IF condition must be a condition, not an executor",
         {"op": "IF", "items": [{"act": "notify_admin", "params": {}}, {"act": "store", "params": {}}]})
deep, node = 0, {"act": "notify_admin", "params": {}}
for _ in range(config.TREE_MAX_DEPTH + 1):
    node = {"op": "THEN", "items": [node]}
    deep += 1
_refused("FC-49 operator depth cap enforced", node)
big = {"op": "THEN", "items": [{"act": "notify_admin", "params": {}}] * (config.TREE_MAX_ACTIONS + 1)}
# the action-count fuse is a RUN-TIME fuse, not a validation gate: validate
# accepts the shape, but the executor raises before the (MAX_ACTIONS+1)-th act
try:
    tree.execute(big, {}, lambda name, params, rctx: (True, ""))
    check("FC-50 action count fuse enforced at run time", False, "executed!")
except tree.TreeError as exc:
    check("FC-50 action count fuse enforced at run time", "execution limit" in str(exc), str(exc)[:80])
_refused("FC-51 empty THEN refused", {"op": "THEN", "items": []})
try:
    tree.validate({"op": "THEN", "items": [{"act": "notify_admin", "params": {}}]})
    check("FC-52 a clean minimal tree validates", True)
except tree.TreeError as exc:
    check("FC-52 a clean minimal tree validates", False, str(exc))

# ================================================================== F. ingest
print("F. Ingest doors: unsigned webhooks never reach a plugin")
r = client.post("/ingest/does-not-exist", json={"hello": "world"})
check("FC-53 unknown plugin ingest -> 404, indistinguishable from disabled",
      r.status_code == 404 and r.json()["error"] == "unknown plugin", r.text[:60])

# a REAL loaded plugin with an ingest door, to prove the key gate itself
(TMP / "plugins" / "fc-ingest").mkdir(parents=True, exist_ok=True)
(TMP / "plugins" / "fc-ingest" / "plugin.yaml").write_text(
    'name: fc-ingest\nversion: 1.0.0\napi: ">=1.4"\n'
    'description: release-gate ingest probe\nentry: plugin.py\n'
    'permissions: {network: [], secrets: [], fs: false, ingest: true}\n'
    'actions:\n  - {name: fc_probe, description: probe, function: action_probe}\n', encoding="utf-8")
(TMP / "plugins" / "fc-ingest" / "plugin.py").write_text(
    "def on_load(ctx):\n    return None\n"
    "def action_probe(params, run_ctx):\n    return True, 'ok'\n"
    "def on_ingest(event, ctx):\n    return True, 'accepted'\n", encoding="utf-8")
from aia.plugins import manager as plugin_manager  # the singleton the doors use
plugin_manager.discover()  # register the new probe into the plugins table
plugin_manager.enable("fc-ingest")  # plugins ship disabled by default — fail-closed too
ok_load, why = plugin_manager.load("fc-ingest")
check("FC-54a release-gate ingest plugin loads", ok_load, why)
ingest_key = plugin_manager.ingest_key("fc-ingest")
r = client.post("/ingest/fc-ingest", json={"hello": "world"},
                headers={"Authorization": "Bearer wrong-key"})
check("FC-54 bad ingest key -> 403 (event journaled)", r.status_code == 403, str(r.status_code))
r = client.post("/ingest/fc-ingest", json={"hello": "world"},
                headers={"Authorization": "Bearer " + ingest_key})
check("FC-54b correct ingest key passes the gate", r.status_code == 200, f"{r.status_code} {r.text[:60]}")
r = client.get("/ingest/fc-ingest")
check("FC-55 GET on an ingest door refused", r.status_code in (403, 405, 404), str(r.status_code))

# ==================================================================== G. catalog
print("G. Catalog door: the count follows the disk — cached, never stale")
cat1 = plugin_manager.catalog()
n1 = len(cat1)
check("FC-56 catalog parses the bundled manifests", n1 >= 1, f"{n1} plugins on disk")
cat2 = plugin_manager.catalog()
check("FC-57 cached catalog answers identically",
      len(cat2) == n1 and [p["name"] for p in cat2] == [p["name"] for p in cat1])
# a manifest change on disk MUST invalidate the cache (fail-closed, not stale)
(TMP / "plugins" / "fc-cache-probe").mkdir(parents=True, exist_ok=True)
(TMP / "plugins" / "fc-cache-probe" / "plugin.yaml").write_text(
    'name: fc-cache-probe\nversion: 2.0.0\napi: ">=1.0"\n'
    'description: cache invalidation probe\nentry: plugin.py\n'
    'permissions: {network: [], secrets: [], fs: false}\n'
    'actions:\n  - {name: fc_cache_probe, description: probe, function: probe}\n',
    encoding="utf-8")
(TMP / "plugins" / "fc-cache-probe" / "plugin.py").write_text(
    "def on_load(ctx):\n    return None\n", encoding="utf-8")
n2 = len(plugin_manager.catalog())
check("FC-58 a new manifest on disk invalidates the cache immediately",
      n2 == n1 + 1, f"{n1} -> {n2}")

# ==================================================================== verdict
print()
if FAILED:
    print(f"FAIL-CLOSED GATE: {len(FAILED)} of {N} GUARANTEES BROKEN — DO NOT SHIP")
    for f in FAILED:
        print(f"  BROKEN: {f}")
    sys.exit(1)
print(f"FAIL-CLOSED GATE: ALL {N} GUARANTEES HOLD — the release ships. "
      f"(TarelGo AIA {config.VERSION})")
