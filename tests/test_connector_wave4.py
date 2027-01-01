"""Standalone tests — the connector wave 4 (youtube / threads / x /
pinterest / linkedin connectors + media-asset-hub + account-warming, and
the connector-guard / connector-scheduler 1.1.0 central bumps).

Loads the plugins directly (no kernel, no network) through the shared
FakeCtx and asserts the contract of the wave:

  manifest contract rig (ALL 7 wave-4 plugins)
    - name == folder, name/action name shapes, api gate (">=1.4" for the
      five connectors, ">=2.0" for the two infra plugins);
    - every config key has a tooltip <= 300 chars (API 1.2 cap);
    - declared events are all custom.* or kernel catalogue;
    - every declared action has its action_ function in plugin.py;
    - no hardcoded token shapes (heuristic scan);
    - English-only rule: no Cyrillic anywhere in plugin.py / plugin.yaml /
      README.md;
    - the five connectors embed the token_expires_at= marker logic and
      write the pool card into ns vars (grep contract);
    - pinterest-connector declares NO ingest permission and ships no
      on_ingest;
    - wave-4 action names do not collide with ANY other pack plugin's
      actions (all 87 manifests loaded); x-connector does not redeclare
      x_post / x_comment.

  youtube-connector
    - on_load; yt_accounts with a 2-account pool (one direct, one dolphin
      WITHOUT profile_id -> honest MISSING flag, bridge probe via
      ctx.http, token_expires_at= markers in the card);
    - direct-mode yt_publish_video refuses VIDEO_UPLOAD_REQUIRES_BRIDGE;
    - quota ledger: yt_daily_units=1 -> the first cheap read settles 1
      unit, the second refuses QUOTA_BUDGET_EXCEEDED before any HTTP;
    - on_ingest refuses a delivery WITHOUT the x-yt-bridge header
      (custom.youtube.webhook.rejected + raise) and accepts one WITH it
      (unknown payload journalled as type unknown, never crashes).

  threads-connector
    - on_load; th_accounts pool card with the token_expires_at marker;
    - th_publish strict container flow over queued responses (create ->
      poll FINISHED -> publish) succeeds, emits custom.threads.post and
      returns {th.post};
    - a stuck container ends in CONTAINER_TIMEOUT (custom.threads.refused);
    - on_ingest without app_secret -> rejected_no_secret; a bad
      X-Hub-Signature-256 -> rejected_bad_hmac; both raise fail-closed.

  x-connector
    - on_load; x_accounts card; x_publish text-only succeeds via queued
      responses (vars x.post, custom.x.post, status URL);
    - budget guard x_post_per_24h=1 -> the second post refuses
      RATE_BUDGET_EXCEEDED before any HTTP (a refused write never
      consumes the budget guess twice);
    - x_like on an account whose connection_mode is neither api nor
      dolphin is refused at connect() with the honest BAD_CONFIG engine
      message (the ACTION_REQUIRES_DOLPHIN guard inside _op_social covers
      non-standard transports only — the real code path is asserted);
    - x_like on an api account without like.write refuses
      ACTION_SCOPE_MISSING pre-flight, zero HTTP calls;
    - on_ingest with a bad X-Twitter-Webhooks-Signature refuses.

  pinterest-connector
    - on_load; pin_accounts card; pin_create via a queued 200 with an id
      succeeds and emits custom.pinterest.post;
    - budget guard pin_per_hour=1 -> the second create refuses
      RATE_BUDGET_EXCEEDED;
    - the manifest declares NO ingest and the module ships no on_ingest.

  linkedin-connector
    - on_load; li_accounts card; li_post text-only via a queued response
      carrying the x-linkedin-id header value -> custom.linkedin.post;
    - li_post with image_path in direct mode refuses
      IMAGE_UPLOAD_REQUIRES_BRIDGE;
    - li_post_per_day=1 -> the second post refuses RATE_BUDGET_EXCEEDED;
    - on_ingest without app_secret -> rejected_no_secret; a bad
      X-LinkedIn-Signature -> rejected_bad_hmac.

  media-asset-hub
    - register a base64 asset: content-addressed id == sha256 of the
      bytes, blob lands in the jail store;
    - registering the same bytes again dedupes: same id, use_count
      bumped to 2;
    - mh_sign refuses without the mh_serve_secret (fail-closed) and with
      it returns a URL of the frozen shape {base}/{asset_id}/{token}/
      {exp}/{filename} whose token equals the plugin's own HMAC signer;
    - mh_forget removes record + blob; mh_gc runs and reports;
    - serve.py imports clean (stdlib only) and its token formula rejects
      a tampered token while accepting the genuine one (same formula as
      the plugin — one contract).

  account-warming
    - on_load subscribes to the two cross-plugin events;
    - warm_plans with an unschedulable action reports
      WARM_ACTION_UNSCHEDULABLE (validation refusal, never a silent
      skip) and warm_apply refuses that plan;
    - warm_apply of a valid plan starts the enrollment
      (custom.warm.started); a second apply for the same platform+
      account refuses WARM_ALREADY_ACTIVE;
    - warm_tick dry-run (the default) plans today's steps and submits
      NO kernel tasks;
    - warm_dry_run=0 (a journaled flip) makes the tick submit REAL
      sched_enqueue kernel tasks for the plan's steps;
    - warm_pause keeps the reason (visible in warm_status), warm_resume
      reactivates, warm_stop ends the enrollment.

  cross-plugin (the central 1.1.0 bumps)
    - connector-scheduler 1.1.0 DEFAULT_ALLOWED carries the five new
      platform keys with EXACTLY the spec's frozen action lists;
    - connector-guard 1.1.0 FLEET_PROBES maps all five new connectors to
      their pool actions and ALERT_KINDS contains token_expiry;
    - a token-horizon unit check: a sweep run row whose result embeds
      token_expires_at=<iso in 3 days> finalizes through the module's
      _finalize_sweeps path and fires ONE token_expiry alert; the
      cooldown suppresses the immediate second check.

Run:  python3 tests/test_connector_wave4.py     (expect ALL GREEN)

Known plugin-side findings this suite documents (manifest contract, not
behavior): three config tooltips exceed the 300-char API 1.2 cap —
youtube-connector yt_daily_units (341), linkedin-connector
li_post_per_day (313), account-warming warm_plans_json (322). The rigs
keep the frozen <= 300 assertion; trimming those three tips in their
plugin.yaml files turns the suite ALL GREEN without touching this file.
"""
import atexit
import base64
import hashlib
import hmac
import importlib.util
import json
import pathlib
import re
import shutil
import sys
import tempfile
import time
import urllib.parse

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fake_ctx import FakeCtx, check, finish, load_module, read_jsonl  # noqa: E402

state: list = []


def check_(name, cond, detail=""):
    return check(name, cond, detail, state=state)


import yaml  # noqa: E402

def _api_at_least(v, major=2, minor=0):
    m = re.match(r"^>=\s*(\d+)\.(\d+)", str(v))
    return bool(m) and (int(m.group(1)), int(m.group(2))) >= (major, minor)

ROOT = HERE.parent
PLUGINS = ROOT / "plugins"
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
ACTION_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
KERNEL_EVENTS = {"plugin.failed", "plugin.loaded", "plugin.unloaded"}
CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
TOKEN_SHAPE_RE = re.compile(r"(EAAB|sk-[A-Za-z0-9]{16}|xoxb-)")

W4_CONNECTORS = ("youtube-connector", "threads-connector", "x-connector",
                 "pinterest-connector", "linkedin-connector")
W4_INFRA = ("media-asset-hub", "account-warming")
W4_ALL = W4_CONNECTORS + W4_INFRA
NS_OF = {"youtube-connector": "yt", "threads-connector": "th",
         "x-connector": "x", "pinterest-connector": "pin",
         "linkedin-connector": "li", "media-asset-hub": "mh",
         "account-warming": "warm"}

# Data roots stay under /tmp (the suite never writes outside it).
TMP = pathlib.Path(tempfile.mkdtemp(prefix="tarelgo-wave4-tests-"))
atexit.register(lambda: shutil.rmtree(TMP, ignore_errors=True))


def mkctx(plugin, config=None, secrets=None):
    return FakeCtx(plugin, TMP / f"{plugin}-{time.time_ns()}",
                   config or {}, secrets or {})


def R(text="{}", status=200, ok=True, error="", **extra):
    """One queued http response."""
    out = {"ok": ok, "status": status, "text": text, "error": error}
    out.update(extra)
    return out


def raises(fn):
    """True when fn() raises ValueError (the fail-closed ingest door)."""
    try:
        fn()
        return False
    except ValueError:
        return True


def emitted(ctx, event, code=None):
    rows = [d for name, d in ctx.events if name == event]
    if code is None:
        return rows
    return [d for d in rows if d.get("code") == code]


def last_http(ctx, n=1):
    return ctx.http_calls[-n:] if len(ctx.http_calls) >= n else []


mods = {}

# =============================================== manifest contract rig (A)
for name in W4_ALL:
    print(f"== {name}: manifest contract")
    spec = yaml.safe_load((PLUGINS / name / "plugin.yaml").read_text(
        encoding="utf-8"))
    check_(f"{name}: manifest name matches folder", spec["name"] == name)
    check_(f"{name}: name shape ok", bool(NAME_RE.match(spec["name"])))
    gate = (1, 4) if name in W4_CONNECTORS else (2, 0)
    check_(f"{name}: api gate >= {gate[0]}.{gate[1]}",
           _api_at_least(str(spec.get("api")), *gate))
    tips = [(c.get("key"), c.get("tip", "")) for c in
            (spec.get("permissions") or {}).get("config") or []]
    check_(f"{name}: every config key has a tooltip",
           bool(tips) and all(t for _, t in tips))
    over = [f"{k}={len(t)}" for k, t in tips if len(t) > 300]
    check_(f"{name}: tooltips <= 300 chars (API 1.2 cap)",
           not over, ", ".join(over))
    events = spec.get("events") or []
    check_(f"{name}: events are custom.* or kernel catalogue", all(
        e.startswith("custom.") or e in KERNEL_EVENTS for e in events))
    perms = spec.get("permissions") or {}
    ns = NS_OF[name]
    check_(f"{name}: pool actions write {ns} vars and embed the "
           f"token_expires_at marker",
           ns == "warm" or ns == "mh"
           or ("token_expires_at=" in (PLUGINS / name / "plugin.py")
               .read_text(encoding="utf-8")
               and "setdefault(\"vars\"" in (PLUGINS / name / "plugin.py")
               .read_text(encoding="utf-8")))
    mod = load_module(name, f"w4_{name.replace('-', '_')}")
    mods[name] = mod
    for act in spec.get("actions") or []:
        check_(f"{name}: action {act['name']} shape ok",
               bool(ACTION_RE.match(act["name"])))
        check_(f"{name}: action_{act['name']} exists in plugin.py",
               callable(getattr(mod, f"action_{act['name']}", None)))
    src = (PLUGINS / name / "plugin.py").read_text(encoding="utf-8")
    check_(f"{name}: no hardcoded tokens (heuristic scan)",
           not TOKEN_SHAPE_RE.search(src))
    docs = [PLUGINS / name / fn for fn in
            ("plugin.py", "plugin.yaml", "README.md")]
    check_(f"{name}: English-only (no Cyrillic in plugin.py/yaml/README)",
           all(f.exists() and not CYRILLIC_RE.search(
               f.read_text(encoding="utf-8")) for f in docs))
    print()

# action-name collisions across the WHOLE pack (all 87 manifests)
owners = {}
for folder in sorted(PLUGINS.iterdir()):
    f = folder / "plugin.yaml"
    if not f.exists():
        continue
    try:
        otherspec = yaml.safe_load(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — a broken foreign manifest is not ours
        continue
    for act in otherspec.get("actions") or []:
        owners.setdefault(act["name"], set()).add(folder.name)
for name in W4_ALL:
    collisions = {a: sorted(ps - {name}) for a, ps in owners.items()
                  if name in ps and len(ps) > 1}
    check_(f"{name}: action names collide with no other pack plugin",
           not collisions, str(collisions)[:200])
check_("x-connector: does not redeclare x_post / x_comment",
       "x-connector" not in owners.get("x_post", set())
       and "x-connector" not in owners.get("x_comment", set()))
check_("pinterest-connector: NO ingest permission in the manifest",
       not ((yaml.safe_load((PLUGINS / "pinterest-connector" / "plugin.yaml")
            .read_text(encoding="utf-8")).get("permissions") or {})
            .get("ingest"))
       and not callable(getattr(mods["pinterest-connector"], "on_ingest",
                                None)))
print()

# ======================================================= youtube-connector
mod = mods["youtube-connector"]
YT_POOL = {"main": {"connection_mode": "direct", "access_token": "yt-tok-1",
                    "refresh_token": "", "client_id": "", "client_secret": "",
                    "channel_id": "UC_main"},
           "pool": {"connection_mode": "dolphin", "access_token": "yt-tok-2",
                    "profile_id": ""}}

print("== youtube-connector: on_load + pool card")
ctx = mkctx("youtube-connector",
            secrets={"yt_accounts_json": json.dumps(YT_POOL)})
mod.on_load(ctx)
check_("yt: on_load logged the account count",
       any("youtube-connector loaded" in m for _, m in ctx.logs)
       and "2 account(s)" in " ".join(m for _, m in ctx.logs))
run_vars = {}
ok, card = mod.action_yt_accounts({}, run_vars)
rows = (run_vars.get("vars") or {}).get("yt", {}).get("accounts") or []
check_("yt: yt_accounts answers with the pool card", ok and len(rows) == 2,
       card[:120])
check_("yt: dolphin row without profile_id flagged MISSING",
       any(r["mode"] == "dolphin" and not r["profile_id"] for r in rows)
       and "MISSING" in card)
check_("yt: card embeds the token_expires_at= marker lines",
       card.count("token_expires_at=") == 2
       and all(r.get("token_expires_at") for r in rows))
check_("yt: bridge health probed over ctx.http loopback",
       any(c["url"].startswith("http://127.0.0.1:") for c in ctx.http_calls))
check_("yt: no token value leaks into the card",
       "yt-tok-1" not in card and "yt-tok-2" not in card)
print()

print("== youtube-connector: direct-mode publish refusal")
ok, d = mod.action_yt_publish_video(
    {"video_url": "https://cdn.example.com/clip.mp4", "title": "Hello"},
    {})
check_("yt: direct publish refuses VIDEO_UPLOAD_REQUIRES_BRIDGE",
       not ok and "VIDEO_UPLOAD_REQUIRES_BRIDGE" in d, d[:120])
check_("yt: refusal emitted on custom.youtube.refused",
       bool(emitted(ctx, "custom.youtube.refused",
                    "VIDEO_UPLOAD_REQUIRES_BRIDGE")))
print()

print("== youtube-connector: quota budget")
qctx = mkctx("youtube-connector", config={"yt_daily_units": "1"},
             secrets={"yt_accounts_json": json.dumps(YT_POOL)})
mod.on_load(qctx)
channel_resp = R(json.dumps({"items": [
    {"id": "UC_main", "snippet": {"title": "T"},
     "statistics": {"subscriberCount": 1}}]}))
qctx.http_responses.append(channel_resp)
ok, d = mod.action_yt_read_channel({}, {})
check_("yt: cheap read passes the empty ledger", ok, d[:120])
check_("yt: read recorded 1 unit against the budget=1 ledger",
       "1/1 units" in mod.action_yt_accounts({}, {})[1])
n_http = len(qctx.http_calls)
qctx.http_responses.append(channel_resp)
ok, d = mod.action_yt_read_channel({}, {})
check_("yt: second read refuses QUOTA_BUDGET_EXCEEDED",
       not ok and "QUOTA_BUDGET_EXCEEDED" in d, d[:140])
check_("yt: the refused call never reached the transport",
       len(qctx.http_calls) == n_http, f"{len(qctx.http_calls)} http calls")
check_("yt: quota refusal emitted",
       bool(emitted(qctx, "custom.youtube.refused",
                    "QUOTA_BUDGET_EXCEEDED")))
print()

print("== youtube-connector: PubSubHubbub ingest door")
ictx = mkctx("youtube-connector")
mod.on_load(ictx)
refused = raises(lambda: mod.on_ingest(ictx, {
    "raw_text": "<feed/>", "headers": {}, "ip": "10.0.0.9"}))
check_("yt: delivery WITHOUT x-yt-bridge raises fail-closed", refused)
check_("yt: unsigned delivery emitted custom.youtube.webhook.rejected",
       bool(emitted(ictx, "custom.youtube.webhook.rejected")))
ictx2 = mkctx("youtube-connector")
mod.on_load(ictx2)
body = "<feed><entry><title>garbage that is not a video entry</title></entry></feed>"
try:
    mod.on_ingest(ictx2, {"raw_text": body,
                          "headers": {"x-yt-bridge": "1"}, "ip": "127.0.0.1"})
    accepted = True
except ValueError:
    accepted = False
journal = read_jsonl(ictx2.data_path("events.jsonl"))
check_("yt: delivery WITH x-yt-bridge accepted without crashing", accepted)
check_("yt: unknown payload journalled as type unknown",
       any(r.get("note") == "event" and r.get("type") == "unknown"
           for r in journal))
check_("yt: accepted delivery announced on custom.youtube.event",
       any(d.get("types") == ["unknown"] for n, d in ictx2.events
           if n == "custom.youtube.event"))
print()

# ======================================================= threads-connector
mod = mods["threads-connector"]
TH_POOL = {"main": {"connection_mode": "direct", "access_token": "th-tok-1",
                    "app_secret": "", "threads_user_id": "42",
                    "profile_id": ""}}

print("== threads-connector: on_load + pool card")
ctx = mkctx("threads-connector",
            secrets={"th_accounts_json": json.dumps(TH_POOL)})
mod.on_load(ctx)
run_vars = {}
ok, card = mod.action_th_accounts({}, run_vars)
rows = (run_vars.get("vars") or {}).get("th", {}).get("accounts") or []
check_("th: on_load logged", any("threads-connector loaded" in m
                                 for _, m in ctx.logs))
check_("th: th_accounts answers with the pool card",
       ok and len(rows) == 1 and rows[0]["account"] == "main", card[:120])
check_("th: card embeds the token_expires_at= marker",
       "token_expires_at=" in card and "token_expires_at" in rows[0])
check_("th: no token value leaks into the card", "th-tok-1" not in card)
print()

print("== threads-connector: the strict container flow")
ctx.http_responses = [
    R(json.dumps({"id": "ct_1"})),                 # POST me/threads
    R(json.dumps({"status_code": "FINISHED"})),    # GET /ct_1 poll
    R(json.dumps({"id": "th_post_1"})),            # POST me/threads_publish
]
run_vars = {}
ok, d = mod.action_th_publish({"text": "hello threads"}, run_vars)
post = ((run_vars.get("vars") or {}).get("th") or {}).get("post") or {}
check_("th: th_publish completes create -> poll -> publish", ok, d[:140])
check_("th: publish returns the post id in {th.post}",
       post.get("post_id") == "th_post_1", str(post)[:120])
check_("th: custom.threads.post emitted",
       bool([e for e in ctx.events if e[0] == "custom.threads.post"]))
check_("th: flow rode graph.threads.net with the frozen sequence",
       len(ctx.http_calls) >= 3
       and ctx.http_calls[0]["url"].startswith("https://graph.threads.net")
       and urllib.parse.urlparse(ctx.http_calls[0]["url"]).path.endswith(
           "/me/threads")
       and urllib.parse.urlparse(ctx.http_calls[2]["url"]).path.endswith(
           "/me/threads_publish"))
print()

print("== threads-connector: container timeout")
tctx = mkctx("threads-connector",
             config={"th_container_timeout_seconds": "10",
                     "th_container_poll_seconds": "2"},
             secrets={"th_accounts_json": json.dumps(TH_POOL)})
mod.on_load(tctx)
tctx.http_responses = [R(json.dumps({"id": "ct_2"})),
                       R(json.dumps({"status_code": "IN_PROGRESS"}))]
ok, d = mod.action_th_publish({"text": "stuck"}, {})
check_("th: stuck container refuses CONTAINER_TIMEOUT",
       not ok and "CONTAINER_TIMEOUT" in d, d[:140])
check_("th: timeout refusal emitted on custom.threads.refused",
       bool(emitted(tctx, "custom.threads.refused", "CONTAINER_TIMEOUT")))
print()

print("== threads-connector: webhook signature door")
no_secret = raises(lambda: mod.on_ingest(
    mkctx("threads-connector"), {
        "raw_text": "hello", "headers": {}, "ip": "10.0.0.5"}))
nctx = mkctx("threads-connector")
mod.on_load(nctx)
no_secret2 = raises(lambda: mod.on_ingest(nctx, {
    "raw_text": "hello", "headers": {}, "ip": "10.0.0.5"}))
check_("th: ingest without app_secret raises fail-closed",
       no_secret and no_secret2)
check_("th: missing secret emitted rejected_no_secret",
       bool(emitted(nctx, "custom.threads.webhook.rejected_no_secret")))
hctx = mkctx("threads-connector", secrets={"th_accounts_json": json.dumps(
    {"main": {"connection_mode": "direct", "access_token": "th-tok-1",
              "app_secret": "s3cret"}})})
mod.on_load(hctx)
bad_hmac = raises(lambda: mod.on_ingest(hctx, {
    "raw_text": "hello",
    "headers": {"x-hub-signature-256": "sha256=" + "0" * 64},
    "ip": "10.0.0.6"}))
check_("th: bad X-Hub-Signature-256 refuses (rejected_bad_hmac)",
       bad_hmac and bool(emitted(hctx,
                                 "custom.threads.webhook.rejected_bad_hmac")))
print()

# ============================================================= x-connector
mod = mods["x-connector"]
X_POOL = {"main": {"connection_mode": "direct", "access_token": "x-tok-1",
                   "refresh_token": "", "client_id": "", "client_secret": "",
                   "user_id": "991", "username": "main", "app_secret": "",
                   "scopes": ""}}

print("== x-connector: on_load + pool card")
ctx = mkctx("x-connector", secrets={"x_accounts_json": json.dumps(X_POOL)})
mod.on_load(ctx)
run_vars = {}
ok, card = mod.action_x_accounts({}, run_vars)
rows = (run_vars.get("vars") or {}).get("x", {}).get("accounts") or []
check_("x: on_load logged", any("x-connector loaded" in m
                                for _, m in ctx.logs))
check_("x: x_accounts answers with the pool card",
       ok and len(rows) == 1 and rows[0]["mode"] == "api", card[:120])
check_("x: card embeds the token_expires_at= marker",
       "token_expires_at=" in card and "token_expires_at" in rows[0])
print()

print("== x-connector: text-only publish + budget guard")
ctx.http_responses = [R(json.dumps({"data": {"id": "t1"}}))]
ok, d = mod.action_x_publish({"text": "hello x"}, run_vars)
post = ((run_vars.get("vars") or {}).get("x") or {}).get("post") or {}
check_("x: x_publish text-only succeeds",
       ok and post.get("tweet_id") == "t1", d[:140])
check_("x: status URL returned", "https://x.com/i/web/status/t1" in d)
check_("x: custom.x.post emitted",
       bool([e for e in ctx.events if e[0] == "custom.x.post"]))
bctx = mkctx("x-connector", config={"x_post_per_24h": "1"},
             secrets={"x_accounts_json": json.dumps(X_POOL)})
mod.on_load(bctx)
bctx.http_responses = [R(json.dumps({"data": {"id": "t2"}}))]
ok, d = mod.action_x_publish({"text": "first"}, {})
check_("x: first post under the cap-1 budget succeeds", ok, d[:120])
ok, d = mod.action_x_publish({"text": "second"}, {})
check_("x: second post refuses RATE_BUDGET_EXCEEDED",
       not ok and "RATE_BUDGET_EXCEEDED" in d, d[:140])
check_("x: the refused write never consumed a second HTTP call",
       len(bctx.http_calls) == 1, f"{len(bctx.http_calls)} http calls")
print()

print("== x-connector: engine matrix on x_like")
mctx = mkctx("x-connector", secrets={"x_accounts_json": json.dumps(
    {"bad": {"connection_mode": "neither", "access_token": "x-tok-2"}})})
mod.on_load(mctx)
ok, d = mod.action_x_like({"tweet_id": "t9"}, {})
check_("x: mode neither is refused honestly at connect()",
       not ok and "BAD_CONFIG" in d and "connection_mode" in d, d[:140])
check_("x: mode-neither refusal made zero HTTP calls",
       mctx.http_calls == [])
sctx = mkctx("x-connector", secrets={"x_accounts_json": json.dumps(
    {"main": {"connection_mode": "direct", "access_token": "x-tok-3",
              "scopes": "tweet.read users.read"}})})
mod.on_load(sctx)
ok, d = mod.action_x_like({"tweet_id": "t9"}, {})
check_("x: like without like.write refuses ACTION_SCOPE_MISSING",
       not ok and "ACTION_SCOPE_MISSING" in d, d[:160])
check_("x: scope refusal emitted pre-flight with zero HTTP calls",
       bool(emitted(sctx, "custom.x.refused", "ACTION_SCOPE_MISSING"))
       and sctx.http_calls == [])
print()

print("== x-connector: webhook signature door")
wctx = mkctx("x-connector", secrets={"x_accounts_json": json.dumps(
    {"main": dict(X_POOL["main"], app_secret="s3cret")})})
mod.on_load(wctx)
bad_hmac = raises(lambda: mod.on_ingest(wctx, {
    "raw_text": "hello",
    "headers": {"x-twitter-webhooks-signature": "not-a-valid-signature"},
    "ip": "10.0.0.7"}))
check_("x: bad X-Twitter-Webhooks-Signature refuses (rejected_bad_hmac)",
       bad_hmac and bool(emitted(wctx,
                                 "custom.x.webhook.rejected_bad_hmac")))
print()

# ===================================================== pinterest-connector
mod = mods["pinterest-connector"]
PIN_POOL = {"main": {"connection_mode": "direct", "access_token": "pin-tok-1",
                     "refresh_token": "", "client_id": "cli_1",
                     "client_secret": "", "user_id": "", "profile_id": ""}}

print("== pinterest-connector: pool card + pin_create")
ctx = mkctx("pinterest-connector",
            secrets={"pin_accounts_json": json.dumps(PIN_POOL)})
mod.on_load(ctx)
run_vars = {}
ok, card = mod.action_pin_accounts({}, run_vars)
rows = (run_vars.get("vars") or {}).get("pin", {}).get("accounts") or []
check_("pin: on_load logged", any("pinterest-connector loaded" in m
                                  for _, m in ctx.logs))
check_("pin: pin_accounts answers with the pool card",
       ok and len(rows) == 1 and rows[0]["client_id"] == "cli_1",
       card[:120])
check_("pin: card embeds the token_expires_at= marker",
       "token_expires_at=" in card and "token_expires_at" in rows[0])
ctx.http_responses = [R(json.dumps({"id": "pin_1"}))]
run_vars = {}
ok, d = mod.action_pin_create({"board_id": "board_1",
                               "image_url": "https://cdn.example.com/a.jpg"},
                              run_vars)
pin = ((run_vars.get("vars") or {}).get("pin") or {}).get("post") or {}
check_("pin: pin_create via image_url PULL succeeds",
       ok and pin.get("pin_id") == "pin_1", d[:140])
check_("pin: custom.pinterest.post emitted",
       bool([e for e in ctx.events if e[0] == "custom.pinterest.post"]))
print()

print("== pinterest-connector: hourly budget guard")
bctx = mkctx("pinterest-connector", config={"pin_per_hour": "1"},
             secrets={"pin_accounts_json": json.dumps(PIN_POOL)})
mod.on_load(bctx)
bctx.http_responses = [R(json.dumps({"id": "pin_2"}))]
ok, d = mod.action_pin_create({"board_id": "board_1",
                               "image_url": "https://cdn.example.com/b.jpg"},
                              {})
check_("pin: first create under cap-1 succeeds", ok, d[:120])
ok, d = mod.action_pin_create({"board_id": "board_1",
                               "image_url": "https://cdn.example.com/c.jpg"},
                              {})
check_("pin: second create refuses RATE_BUDGET_EXCEEDED",
       not ok and "RATE_BUDGET_EXCEEDED" in d, d[:140])
check_("pin: refused create made no second HTTP call",
       len(bctx.http_calls) == 1, f"{len(bctx.http_calls)} http calls")
print()

# ====================================================== linkedin-connector
mod = mods["linkedin-connector"]
LI_POOL = {"main": {"connection_mode": "direct", "access_token": "li-tok-1",
                    "refresh_token": "", "client_id": "", "client_secret": "",
                    "member_urn": "urn:li:person:abc", "profile_id": "",
                    "app_secret": ""}}

print("== linkedin-connector: pool card + text post")
ctx = mkctx("linkedin-connector",
            secrets={"li_accounts_json": json.dumps(LI_POOL)})
mod.on_load(ctx)
run_vars = {}
ok, card = mod.action_li_accounts({}, run_vars)
rows = (run_vars.get("vars") or {}).get("li", {}).get("accounts") or []
check_("li: on_load logged", any("linkedin-connector loaded" in m
                                 for _, m in ctx.logs))
check_("li: li_accounts answers with the pool card",
       ok and len(rows) == 1 and rows[0]["member_urn"] == "urn:li:person:abc",
       card[:120])
check_("li: card embeds the token_expires_at= marker",
       "token_expires_at=" in card and "token_expires_at" in rows[0])
ctx.http_responses = [R("{}", status=201,
                        linkedin_id="urn:li:share:7")]
run_vars = {}
ok, d = mod.action_li_post({"commentary": "hello linkedin"}, run_vars)
post = ((run_vars.get("vars") or {}).get("li") or {}).get("post") or {}
check_("li: li_post text-only succeeds with the x-linkedin-id URN",
       ok and post.get("post_urn") == "urn:li:share:7", d[:160])
check_("li: custom.linkedin.post emitted",
       bool([e for e in ctx.events if e[0] == "custom.linkedin.post"]))
print()

print("== linkedin-connector: image bridge refusal + daily budget")
ictx = mkctx("linkedin-connector",
             secrets={"li_accounts_json": json.dumps(LI_POOL)})
mod.on_load(ictx)
ictx.data_path("pic.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 64)
ok, d = mod.action_li_post({"commentary": "with image",
                            "image_path": "pic.png"}, {})
check_("li: direct-mode image_path refuses IMAGE_UPLOAD_REQUIRES_BRIDGE",
       not ok and "IMAGE_UPLOAD_REQUIRES_BRIDGE" in d, d[:160])
check_("li: image refusal emitted on custom.linkedin.refused",
       bool(emitted(ictx, "custom.linkedin.refused",
                    "IMAGE_UPLOAD_REQUIRES_BRIDGE")))
bctx = mkctx("linkedin-connector", config={"li_post_per_day": "1"},
             secrets={"li_accounts_json": json.dumps(LI_POOL)})
mod.on_load(bctx)
bctx.http_responses = [R("{}", status=201, linkedin_id="urn:li:share:8")]
ok, d = mod.action_li_post({"commentary": "first"}, {})
check_("li: first post under cap-1 succeeds", ok, d[:120])
ok, d = mod.action_li_post({"commentary": "second"}, {})
check_("li: second post refuses RATE_BUDGET_EXCEEDED",
       not ok and "RATE_BUDGET_EXCEEDED" in d, d[:140])
check_("li: refused post made no second HTTP call",
       len(bctx.http_calls) == 1, f"{len(bctx.http_calls)} http calls")
print()

print("== linkedin-connector: webhook signature door")
nctx = mkctx("linkedin-connector")
mod.on_load(nctx)
no_secret = raises(lambda: mod.on_ingest(nctx, {
    "raw_text": "hello", "headers": {}, "ip": "10.0.0.8"}))
check_("li: ingest without app_secret raises (rejected_no_secret)",
       no_secret and bool(emitted(
           nctx, "custom.linkedin.webhook.rejected_no_secret")))
hctx = mkctx("linkedin-connector", secrets={"li_accounts_json": json.dumps(
    {"main": dict(LI_POOL["main"], app_secret="s3cret")})})
mod.on_load(hctx)
bad_hmac = raises(lambda: mod.on_ingest(hctx, {
    "raw_text": "hello",
    "headers": {"x-linkedin-signature": "zzzz-not-a-signature"},
    "ip": "10.0.0.9"}))
check_("li: bad X-LinkedIn-Signature refuses (rejected_bad_hmac)",
       bad_hmac and bool(emitted(hctx,
                                 "custom.linkedin.webhook.rejected_bad_hmac")))
print()

# ========================================================= media-asset-hub
mod = mods["media-asset-hub"]
MH_SECRET = "serve-secret-0123456789abcdef"
MH_BASE = "https://cdn.example.com/media"
PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(32)) * 4

print("== media-asset-hub: content-addressed register + dedupe")
ctx = mkctx("media-asset-hub", config={"mh_public_base": MH_BASE},
            secrets={"mh_serve_secret": MH_SECRET})
mod.on_load(ctx)
run_vars = {}
ok, d = mod.action_mh_register(
    {"name": "hero.png", "kind": "image", "source": "base64",
     "b64": base64.b64encode(PNG).decode()}, run_vars)
asset = (run_vars.get("vars") or {}).get("mh") or {}
want_id = hashlib.sha256(PNG).hexdigest()
check_("mh: register returns the sha256 content address",
       ok and asset.get("asset_id") == want_id, d[:140])
blob = ctx.data_path(f"blobs/{want_id}.png")
check_("mh: blob landed in the jail store named by the hash",
       blob.exists() and blob.read_bytes() == PNG)
run_vars = {}
ok, d = mod.action_mh_register(
    {"name": "hero-copy.png", "kind": "image", "source": "base64",
     "b64": base64.b64encode(PNG).decode()}, run_vars)
asset2 = (run_vars.get("vars") or {}).get("mh") or {}
check_("mh: re-registering the same bytes dedupes onto one record",
       ok and asset2.get("asset_id") == want_id
       and asset2.get("use_count") == 2, d[:140])
check_("mh: dedupe message says so honestly", "deduped" in d)
print()

print("== media-asset-hub: signing")
no_secret_ctx = mkctx("media-asset-hub",
                      config={"mh_public_base": MH_BASE})
mod.on_load(no_secret_ctx)
mod.action_mh_register({"name": "hero.png", "kind": "image",
                        "source": "base64",
                        "b64": base64.b64encode(PNG).decode()}, {})
ok, d = mod.action_mh_sign({"name": "hero.png"}, {})
check_("mh: mh_sign without mh_serve_secret refuses (fail-closed)",
       not ok and "MH_SIGN_NO_SECRET" in d, d[:140])
mod.on_load(ctx)  # re-bind the hub to the secret-carrying context
run_vars = {}
ok, d = mod.action_mh_sign({"name": "hero.png"}, run_vars)
signed = (run_vars.get("vars") or {}).get("mh") or {}
url = str(signed.get("url") or "")
tail = url[len(MH_BASE) + 1:].split("/") if url.startswith(MH_BASE) else []
check_("mh: signed URL has the frozen 4-segment shape",
       ok and len(tail) == 4, d[:160])
if len(tail) == 4:
    uid, token, exp, filename = tail
    check_("mh: URL carries the asset id, exp and serve filename",
           uid == want_id and exp.isdigit()
           and filename.endswith(".png"), url[:160])
    check_("mh: token == the plugin's HMAC signer output",
           token == mod._sign_token(MH_SECRET, want_id, int(exp)))
    check_("mh: exp lies inside the requested TTL",
           0 < int(exp) - time.time() <= 61 * 60, f"exp={exp}")
print()

print("== media-asset-hub: forget + gc")
run_vars = {}
ok, d = mod.action_mh_forget({"asset_id": want_id}, run_vars)
check_("mh: mh_forget removes record + blob",
       ok and not blob.exists(), d[:140])
run_vars = {}
ok, d = mod.action_mh_gc({}, run_vars)
gc = ((run_vars.get("vars") or {}).get("mh") or {}).get("gc") or {}
check_("mh: mh_gc runs and reports its sweeps",
       ok and isinstance(gc, dict), d[:140])
print()

print("== media-asset-hub: serve.py sidecar contract")
spec = importlib.util.spec_from_file_location(
    "mh_serve_sidecar", PLUGINS / "media-asset-hub" / "serve.py")
serve = importlib.util.module_from_spec(spec)
spec.loader.exec_module(serve)
check_("mh: serve.py imports clean (stdlib only)",
       hasattr(serve, "_token") and hasattr(serve, "SETTINGS"))
exp = str(int(time.time()) + 600)
good = serve._token(MH_SECRET, want_id, exp)
check_("mh: serve token formula == the plugin's signer (one contract)",
       good == mod._sign_token(MH_SECRET, want_id, int(exp))
       and bool(serve.TOKEN_RE.match(good)), good[:20])
tampered = ("A" if good[0] != "A" else "B") + good[1:]
check_("mh: serve verification rejects a tampered token",
       not hmac.compare_digest(tampered, serve._token(
           MH_SECRET, want_id, exp)))
check_("mh: serve verification accepts the genuine token",
       hmac.compare_digest(good, serve._token(MH_SECRET, want_id, exp)))
check_("mh: serve refuses foreign-secret tokens",
       not hmac.compare_digest(good, serve._token("other-secret",
                                                  want_id, exp)))
print()

# ========================================================= account-warming
mod = mods["account-warming"]
WARM_PLANS = {
    "fresh-tiktok": {"platform": "tiktok", "days": 2, "ladder": [
        {"day": 1, "steps": [
            {"action": "tt_like", "count": 2, "params": {}},
            {"action": "tt_comment", "count": 1}]},
        {"day": 2, "steps": [{"action": "tt_like", "count": 1}]}]},
    "broken": {"platform": "tiktok", "days": 1, "ladder": [
        {"day": 1, "steps": [{"action": "tt_blast_followers", "count": 1}]}]},
}

print("== account-warming: plans validation")
ctx = mkctx("account-warming",
            config={"warm_plans_json": json.dumps(WARM_PLANS),
                    "warm_default_agent_id": "5"})
mod.on_load(ctx)
check_("warm: on_load subscribed to the cross-plugin events",
       sorted(ctx.subscribed) == ["custom.connector.guard.storm",
                                  "custom.connector.sched.failed"],
       str(ctx.subscribed))
ok, d = mod.action_warm_plans({}, run_vars)
check_("warm: warm_plans answers with the validation report", ok, d[:120])
check_("warm: unschedulable action reported WARM_ACTION_UNSCHEDULABLE",
       "WARM_ACTION_UNSCHEDULABLE" in d, d[:160])
plans = ((run_vars.get("vars") or {}).get("warm") or {}).get("plans") or {}
check_("warm: report marks broken invalid and fresh-tiktok valid",
       plans.get("broken", {}).get("ok") is False
       and plans.get("fresh-tiktok", {}).get("ok") is True, str(plans)[:160])
ok, d = mod.action_warm_apply({"plan": "broken", "account": "main"}, {})
check_("warm: warm_apply refuses the invalid plan",
       not ok and "WARM_PLAN_INVALID" in d, d[:140])
print()

print("== account-warming: enrollment lifecycle + dry-run first")
ok, d = mod.action_warm_apply({"plan": "fresh-tiktok", "account": "main"},
                              {})
check_("warm: valid apply starts the enrollment", ok, d[:140])
check_("warm: custom.warm.started emitted",
       bool([e for e in ctx.events if e[0] == "custom.warm.started"]))
ok, d = mod.action_warm_apply({"plan": "fresh-tiktok", "account": "main"},
                              {})
check_("warm: second apply refuses WARM_ALREADY_ACTIVE",
       not ok and "WARM_ALREADY_ACTIVE" in d, d[:140])
ok, d = mod.action_warm_tick({}, run_vars)
tick = ((run_vars.get("vars") or {}).get("warm") or {}).get("tick") or {}
check_("warm: dry-run tick (default) plans the day without tasks",
       ok and tick.get("dry_run") is True
       and tick.get("steps_planned") == 3
       and ctx.tasks == [], f"{len(ctx.tasks)} tasks, {str(tick)[:120]}")
ctx.configs["warm_dry_run"] = "0"
ok, d = mod.action_warm_tick({}, run_vars)
tick = ((run_vars.get("vars") or {}).get("warm") or {}).get("tick") or {}
check_("warm: real tick (dry_run=0) submits the day's steps",
       ok and tick.get("dry_run") is False
       and tick.get("steps_submitted") == 3, str(tick)[:140])
check_("warm: submissions are REAL sched_enqueue kernel tasks",
       len(ctx.tasks) == 3
       and all(t[2].get("act") == "sched_enqueue" for t in ctx.tasks))
check_("warm: tasks run as the configured agent with plan params",
       all(t[0] == 5 for t in ctx.tasks)
       and all(t[2]["params"].get("platform") == "tiktok"
               and t[2]["params"].get("account") == "main"
               and t[2]["params"].get("dedupe_key") for t in ctx.tasks))
check_("warm: step submissions announced on custom.warm.step",
       len([e for e in ctx.events if e[0] == "custom.warm.step"]) == 3)
print()

print("== account-warming: pause / resume / stop")
ok, d = mod.action_warm_pause({"account": "main",
                               "reason": "manual pause test"}, {})
check_("warm: pause accepted with the reason kept", ok, d[:120])
run_vars = {}
ok, d = mod.action_warm_status({}, run_vars)
rows = ((run_vars.get("vars") or {}).get("warm") or {}).get("status") or []
check_("warm: warm_status shows the pause reason",
       any(r.get("status") == "paused"
           and r.get("paused_reason") == "manual pause test" for r in rows),
       str(rows)[:160])
ok, d = mod.action_warm_resume({"account": "main"}, {})
check_("warm: resume reactivates where it paused",
       ok and "resumed 1" in d, d[:120])
run_vars = {}
mod.action_warm_status({}, run_vars)
rows = ((run_vars.get("vars") or {}).get("warm") or {}).get("status") or []
check_("warm: resumed enrollment is active again",
       any(r.get("status") == "active" for r in rows))
ok, d = mod.action_warm_stop({"account": "main"}, {})
check_("warm: stop ends the enrollment (history kept)",
       ok and "stopped 1" in d, d[:120])
run_vars = {}
mod.action_warm_status({}, run_vars)
rows = ((run_vars.get("vars") or {}).get("warm") or {}).get("status") or []
check_("warm: stopped enrollment recorded",
       any(r.get("status") == "stopped" for r in rows))
print()

# ================================================== cross-plugin 1.1.0 bumps
GUARD = "connector-guard"
SCHED = "connector-scheduler"
gmod = load_module(GUARD, "w4_connector_guard")
smod = load_module(SCHED, "w4_connector_scheduler")

SPEC_WORKING_SET = {
    "youtube": ["yt_publish_video", "yt_reply_comment", "yt_post_comment",
                "yt_set_moderation"],
    "threads": ["th_publish", "th_reply", "th_hide"],
    "x": ["x_publish", "x_reply", "x_like", "x_unlike", "x_retweet",
          "x_unretweet", "x_follow", "x_unfollow", "x_delete_post"],
    "pinterest": ["pin_create", "pin_delete"],
    "linkedin": ["li_post", "li_post_org", "li_comment", "li_post_delete"],
}
SPEC_PROBES = {"youtube-connector": "yt_accounts",
               "threads-connector": "th_accounts",
               "x-connector": "x_accounts",
               "pinterest-connector": "pin_accounts",
               "linkedin-connector": "li_accounts"}

print("== connector-scheduler 1.1.0: default working set")
check_("sched: DEFAULT_ALLOWED carries all five new platforms",
       all(p in smod.DEFAULT_ALLOWED for p in SPEC_WORKING_SET))
for platform, actions in SPEC_WORKING_SET.items():
    check_(f"sched: {platform} working set matches the frozen spec list",
           sorted(smod.DEFAULT_ALLOWED.get(platform) or []) == sorted(actions),
           str(smod.DEFAULT_ALLOWED.get(platform)))
print()

print("== connector-guard 1.1.0: probes + token horizon")
check_("guard: FLEET_PROBES maps all five new connectors",
       all(gmod.FLEET_PROBES.get(k) == v for k, v in SPEC_PROBES.items()),
       str({k: gmod.FLEET_PROBES.get(k) for k in SPEC_PROBES}))
check_("guard: the old fleet probes survived the bump",
       gmod.FLEET_PROBES.get("facebook-connector") == "fb_accounts"
       and gmod.FLEET_PROBES.get("dolphin-connector") == "dolphin_status")
check_("guard: ALERT_KINDS contains token_expiry",
       "token_expiry" in gmod.ALERT_KINDS)
check_("guard: the token_expires_at horizon parser exists",
       bool(gmod.TOKEN_HORIZON_RE.search(
           "card token_expires_at=2027-01-02T03:04:05Z")))


def fresh_guard(config=None):
    ctx = FakeCtx(GUARD, TMP / f"{GUARD}-{time.time_ns()}", config or {}, {})
    gmod.TARELGO.bind(ctx)
    gmod.TARELGO.windows.clear()
    gmod.TARELGO.last_event.clear()
    for k in list(gmod.TARELGO.stats):
        gmod.TARELGO.stats[k] = 0
    return ctx


hctx = fresh_guard({"guard_expiry_warn_days": "7"})
gmod.on_load(hctx)
iso3 = time.strftime("%Y-%m-%dT%H:%M:%SZ",
                     time.gmtime(time.time() + 3 * 86400))
state_h = {"sweeps": {"youtube-connector": {"state": "in_flight",
                                            "task_id": 42}}}
hctx.task_run_results[42] = [{
    "id": 1, "status": "ok", "finished_at": "now",
    "result": f"1 account(s); direct 1/1; token_expires_at={iso3}"}]
gmod._finalize_sweeps(state_h)
alerts = [e for e in hctx.events
          if e[0] == "custom.connector.guard.alert"
          and e[1].get("kind") == "token_expiry"]
check_("guard: ok run row with a 3-day horizon fires token_expiry once",
       len(alerts) == 1
       and state_h["sweeps"]["youtube-connector"]["state"] == "ok",
       f"alerts={len(alerts)}")
check_("guard: the horizon marker is recorded on the sweep entry",
       state_h["sweeps"]["youtube-connector"].get("token_expires_at") == iso3)
gmod._check_token_horizon(state_h, "youtube-connector",
                          f"card token_expires_at={iso3}")
check_("guard: the cooldown suppresses the immediate second alert",
       len([e for e in hctx.events
            if e[0] == "custom.connector.guard.alert"
            and e[1].get("kind") == "token_expiry"]) == 1
       and gmod.TARELGO.stats["suppressed"] >= 1)
iso_far = time.strftime("%Y-%m-%dT%H:%M:%SZ",
                        time.gmtime(time.time() + 40 * 86400))
far_ctx = fresh_guard({"guard_expiry_warn_days": "7"})
gmod.on_load(far_ctx)
gmod._check_token_horizon({"sweeps": {}}, "x-connector",
                          f"token_expires_at={iso_far}")
check_("guard: a token outside the horizon stays quiet",
       not [e for e in far_ctx.events
            if e[0] == "custom.connector.guard.alert"])
print()

failed = finish(state, "connector wave 4")
sys.exit(1 if failed else 0)
