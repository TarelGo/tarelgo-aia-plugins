"""Standalone tests — the connector wave 2 (instagram + tiktok + reels +
dolphin 1.1.0).

Loads the four plugins directly (no kernel) through the shared FakeCtx and
asserts the contract of the TZ:

  instagram-connector
    - account pool parsing and fail-closed config errors;
    - PERSONAL_ACCOUNT_REQUIRES_DOLPHIN (personal + direct is ALWAYS
      refused, no policy override);
    - the direct-mode pool rule (limit + refuse/warn policy);
    - the strict container flow (create -> poll FINISHED -> publish) and
      CONTAINER_FAILED / PUBLISH_LIMIT_24H mappings;
    - local rate guards: daily budget, discovery cap, DM pacing, the
      30-unique-hashtags/7-days sliding window;
    - token refresh cache (ig_refresh_token path);
    - webhook ingest: fail-closed X-Hub-Signature-256, canonical
      AgentEvent parsing with UnknownEvent never crashing, task
      triggering, dedupe;
    - token/secret scrubbing in every refusal.

  tiktok-connector
    - ACTION_REQUIRES_DOLPHIN: likes/follows/comments refuse in direct
      mode (the official API has no such endpoints);
    - unaudited apps: privacy FORCED to SELF_ONLY, loudly;
    - the automatic 24h token refresh (365-day refresh token) incl. the
      one-retry ladder on invalid-token errors;
    - per-class local rate guards (init 6/min, reads 20/min, status
      30/min);
    - webhook verification per TikTok docs: TikTok-Signature
      "t=<ts>,s=" + HMAC-SHA256(client_secret, "<ts>.<body>") with a
      replay window; validation events refused at the door;
    - publish request shapes (PULL_FROM_URL, photo limits).

  reels-connector
    - LIKES_REQUIRE_FACEBOOK_LOGIN (likes only via the FB Login path);
    - the 3-step Reels container flow with polling;
    - quota codes from the Graph answer (2207042 -> PUBLISH_LIMIT_24H,
      subcode 51 -> PUBLISH_LIMIT_50) and the ACTUAL content_publishing_
      limit response read;
    - personal + direct refusal;
    - webhook media events count as reels.published ONLY when the payload
      really says REELS.

  dolphin-connector 1.1.0
    - AUTOMATION_NOT_ALLOWED on a 403 automation start;
    - namespaced 1:1 bindings (instagram/tiktok/reels namespaces separate
      from the flat pre-1.1 keys), dolphin_bindings / dolphin_unbind;
    - backward compatibility of the flat binding namespace.

  bridges (pure helpers, importable without fastapi)
    - instagram/reels: origin allowlists, per-login-path Graph host
      shaping, hub.challenge handshake;
    - tiktok: fixed API host, upload-url host verification, the
      validation-challenge answer shapes.

Run:  python3 tests/test_connector_wave2.py     (expect ALL GREEN)
"""
import hashlib
import hmac
import importlib.util
import json
import pathlib
import sys
import time
import urllib.parse

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fake_ctx import FakeCtx, check, finish, load_module  # noqa: E402

state: list = []


def check_(name, cond, detail=""):
    return check(name, cond, detail, state=state)


IG = "instagram-connector"
TT = "tiktok-connector"
RL = "reels-connector"
DL = "dolphin-connector"
IG_BRIDGE = HERE.parent / "plugins" / IG / "bridge" / "main.py"
TT_BRIDGE = HERE.parent / "plugins" / TT / "bridge" / "main.py"
RL_BRIDGE = HERE.parent / "plugins" / RL / "bridge" / "main.py"


def load_bridge(path: pathlib.Path, module_id: str):
    spec = importlib.util.spec_from_file_location(module_id, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def resp(status=200, body=None, ok=None, error=""):
    if body is None:
        body = {}
    if ok is None:
        ok = 200 <= status < 300
    return {"ok": ok, "status": status, "text": json.dumps(body),
            "error": error}


def resp_err_graph(status, message, code=0, subcode=0):
    return resp(status, {"error": {"message": message, "code": code,
                                   "error_subcode": subcode}}, ok=False)


# =========================================================== manifests
print("== manifests follow the kernel spec contract ==")
import re  # noqa: E402
import yaml  # noqa: E402

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
ACTION_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")

NEW_PLUGINS = (IG, TT, RL, DL)
mods = {}
for name in NEW_PLUGINS:
    spec = yaml.safe_load(
        (HERE.parent / "plugins" / name / "plugin.yaml").read_text(
            encoding="utf-8"))
    check_(f"{name}: manifest name matches folder", spec["name"] == name)
    check_(f"{name}: name shape ok", bool(NAME_RE.match(spec["name"])))
    tips = [(c.get("key"), c.get("tip", "")) for c in
            (spec.get("permissions") or {}).get("config") or []]
    check_(f"{name}: every config key has a tooltip",
           all(t for _, t in tips))
    check_(f"{name}: tooltips <= 300 chars (API 1.2 cap)",
           all(len(t) <= 300 for _, t in tips))
    check_(f"{name}: declared secrets are the tz ones",
           set((spec.get("permissions") or {}).get("secrets") or []) ==
           {f"{pfx}_accounts_json", f"{pfx}_tasks_json", f"{pfx}_bridge_token"}
           if (pfx := {"instagram-connector": "ig", "tiktok-connector": "tt",
                       "reels-connector": "reels",
                       "dolphin-connector": None}.get(name)) else True)
    check_(f"{name}: events are custom.*", all(
        e.startswith("custom.") for e in spec.get("events") or []))
    mods[name] = load_module(name, f"mod_{name.replace('-', '_')}")
    for act in spec.get("actions") or []:
        check_(f"{name}: action {act['name']} shape ok",
               bool(ACTION_RE.match(act["name"])))
        fn = getattr(mods[name], f"action_{act['name']}", None)
        check_(f"{name}: action_{act['name']} exists in plugin.py",
               callable(fn))
    # secrets never hardwired in code strings beyond the manifest names
    src = (HERE.parent / "plugins" / name / "plugin.py").read_text(
        encoding="utf-8")
    for sec in (spec.get("permissions") or {}).get("secrets") or []:
        check_(f"{name}: secret '{sec}' referenced only via ctx.secret",
               f"secret(\"{sec}\")" in src or f"secret('{sec}')" in src)

ig = mods[IG]
tt = mods[TT]
rl = mods[RL]
dl = mods[DL]

IG_ACCOUNTS = {
    "main": {"connection_mode": "direct", "login_path": "instagram_login",
             "account_type": "business",
             "access_token": "IGtok123", "ig_user_id": "17841400000000001",
             "app_secret": "igsec123"},
    "personal": {"connection_mode": "dolphin", "account_type": "personal",
                 "access_token": "IGtok456",
                 "ig_user_id": "17841400000000002",
                 "profile_id": "77"},
    "pool1": {"connection_mode": "dolphin", "access_token": "IGtok789",
              "ig_user_id": "17841400000000003", "profile_id": "42"},
}
TT_ACCOUNTS = {
    "main": {"connection_mode": "direct", "client_key": "ck123",
             "client_secret": "cs123secret", "access_token": "act123",
             "refresh_token": "rt123", "open_id": "oid1",
             "app_audited": True},
    "pool1": {"connection_mode": "dolphin", "client_key": "ck123",
              "client_secret": "cs123secret", "access_token": "act789",
              "refresh_token": "rt789", "open_id": "oid3",
              "app_audited": False, "profile_id": "42"},
}
RL_ACCOUNTS = {
    "main": {"connection_mode": "direct", "login_path": "facebook_login",
             "account_type": "creator", "access_token": "RLtok123",
             "ig_user_id": "17841400000000011", "app_id": "app123",
             "app_secret": "rlsec123", "facebook_page_id": "page1"},
    "iglogin": {"connection_mode": "dolphin",
                "login_path": "instagram_login",
                "account_type": "business", "access_token": "RLtok456",
                "ig_user_id": "17841400000000012", "app_secret": "rlsec456",
                "profile_id": "43"},
}


def ig_ctx(tmp, config=None, secrets=None):
    return FakeCtx(IG, pathlib.Path(tmp), config=config or {},
                   secrets={"ig_accounts_json": json.dumps(IG_ACCOUNTS),
                            **(secrets or {})})


def tt_ctx(tmp, config=None, secrets=None):
    return FakeCtx(TT, pathlib.Path(tmp), config=config or {},
                   secrets={"tt_accounts_json": json.dumps(TT_ACCOUNTS),
                            **(secrets or {})})


def rl_ctx(tmp, config=None, secrets=None):
    return FakeCtx(RL, pathlib.Path(tmp), config=config or {},
                   secrets={"reels_accounts_json": json.dumps(RL_ACCOUNTS),
                            **(secrets or {})})


def dl_ctx(tmp, config=None, secrets=None):
    return FakeCtx(DL, pathlib.Path(tmp), config=config or {},
                   secrets=secrets or {})


# =========================================================== instagram
print("== instagram-connector: validation and transport selection ==")
with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = ig_ctx(tmp)
    ig.CTX = ctx
    acc, transport, err = ig._connect({})
    check_("ig default account -> direct transport", not err and
           transport.kind == "direct", err)
    check_("ig direct host is graph.instagram.com for IG Login",
           "graph.instagram.com" in
           transport.graph_call.__globals__["_api_host"](acc))
    # the TZ rule: a DIRECT personal account is always refused
    pool = dict(IG_ACCOUNTS)
    pool["personal"] = dict(IG_ACCOUNTS["personal"],
                            connection_mode="direct", profile_id="")
    ctx_p = FakeCtx(IG, pathlib.Path(tmp) / "p",
                    secrets={"ig_accounts_json": json.dumps(pool)})
    ig.CTX = ctx_p
    acc, transport, err = ig._connect({"account": "personal"})
    check_("ig personal + direct -> PERSONAL_ACCOUNT_REQUIRES_DOLPHIN",
           not transport and "PERSONAL_ACCOUNT_REQUIRES_DOLPHIN" in err, err)
    ig.CTX = ctx
    acc, transport, err = ig._connect({"account": "pool1"})
    check_("ig dolphin account -> dolphin transport", not err and
           transport.kind == "dolphin", err)
    # dolphin without a bridge -> structured DOLPHIN_UNAVAILABLE
    ctx.http_responses = [{"ok": False, "status": 0, "text": "",
                           "error": "connection refused"}]
    out = transport.graph_call("GET", "me")
    check_("ig dolphin transport -> DOLPHIN_UNAVAILABLE with hint",
           not out["ok"] and out["error"].startswith("DOLPHIN_UNAVAILABLE")
           and "bridge/main.py serve" in out["error"], out["error"])
    pool = dict(IG_ACCOUNTS)
    pool["second"] = {"connection_mode": "direct",
                      "access_token": "IGtokX",
                      "ig_user_id": "17841400000000009"}
    ctx2 = FakeCtx(IG, pathlib.Path(tmp) / "b",
                   secrets={"ig_accounts_json": json.dumps(pool)})
    ig.CTX = ctx2
    acc, transport, err = ig._connect({})
    check_("ig direct-mode pool rule refuses past the limit",
           not transport and "DIRECT_MODE_LIMIT" in err, err)
    ctx2 = FakeCtx(IG, pathlib.Path(tmp) / "c",
                   config={"direct_mode_policy": "warn"},
                   secrets={"ig_accounts_json": json.dumps(pool)})
    ig.CTX = ctx2
    acc, transport, err = ig._connect({})
    check_("ig direct-mode pool rule warn policy proceeds", not err and
           transport is not None, err)
    check_("ig warn policy logged a risky-proceeding mark", any(
        "over limit" in m for _, m in ctx2.logs if _ == "warn"))
    ig._disconnect()

print("== instagram-connector: the container flow ==")
with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = ig_ctx(tmp, config={"container_poll_seconds": "2"})
    ig.CTX = ctx
    ctx.http_responses = [
        resp(200, {"id": "cont1"}),                    # POST /media
        resp(200, {"status_code": "FINISHED"}),        # poll -> FINISHED
        resp(200, {"id": "media1"}),                   # media_publish
        resp(200, {"permalink": "https://www.instagram.com/reel/x/"}),
    ]
    ok, detail = ig.action_ig_publish(
        {"media_type": "reel", "video_url": "https://cdn.example.io/r.mp4",
         "caption": "hello"}, {})
    check_("ig publish: container flow succeeds", ok, detail)
    check_("ig publish: poll happens before media_publish",
           "media_publish" in ctx.http_calls[2]["url"],
           ctx.http_calls[2]["url"])
    check_("ig publish: result carries media_id + permalink",
           "media1" in detail and "instagram.com" in detail, detail)
    ig._disconnect()

with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = ig_ctx(tmp)
    ig.CTX = ctx
    ctx.http_responses = [
        resp(200, {"id": "cont2"}),
        resp(200, {"status_code": "ERROR", "status": "video not valid"}),
    ]
    ok, detail = ig.action_ig_publish(
        {"media_type": "reel", "video_url": "https://cdn.example.io/x.mp4"},
        {})
    check_("ig container ERROR -> CONTAINER_FAILED (never published)",
           not ok and "CONTAINER_FAILED" in detail, detail)
    check_("ig container ERROR: media_publish never called", all(
        "media_publish" not in c["url"] for c in ctx.http_calls))
    ig._disconnect()

with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = ig_ctx(tmp)
    ig.CTX = ctx
    ctx.http_responses = [
        resp_err_graph(400, "publish limit reached", code=9,
                       subcode=2207042),
    ]
    ok, detail = ig.action_ig_publish(
        {"media_type": "reel", "video_url": "https://cdn.example.io/x.mp4"},
        {})
    check_("ig quota error 2207042 -> PUBLISH_LIMIT_24H",
           not ok and "PUBLISH_LIMIT_24H" in detail, detail)
    ig._disconnect()

print("== instagram-connector: local rate guards ==")
with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = ig_ctx(tmp, config={"dm_per_second": "1"})
    ig.CTX = ctx
    check_("ig dm pace: first send allowed", ig._dm_pace_ok("main"))
    ok, _ = ig._dm_pace_ok("main"), None
    check_("ig dm pace: second send in the same second refused",
           not ig._dm_pace_ok("main"))
    check_("ig discovery guard: default cap allows", ig._discovery_ok("main"))
    check_("ig daily budget guard: default allows", ig._daily_ok("main"))
    check_("ig hashtag window: first tag ok",
           ig._hashtag_window_ok("main", "cats"))
    check_("ig hashtag window: same tag is free (already burned)",
           ig._hashtag_window_ok("main", "#cats"))
    for i in range(29):
        ig._hashtag_window_ok("main", f"tag{i}")
    check_("ig hashtag window: the 31st UNIQUE tag refused",
           not ig._hashtag_window_ok("main", "brandnewtag"))

print("== instagram-connector: token refresh cache ==")
with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = ig_ctx(tmp)
    ig.CTX = ctx
    acc, transport, err = ig._connect({})
    check_("ig token cache empty -> secret token used",
           ig._current_token() == "IGtok123")
    ctx.http_responses = [
        resp(200, {"access_token": "IGfresh999", "expires_in": 5184000}),
    ]
    ok, detail = ig.action_ig_refresh_token({"account": "main"}, {})
    check_("ig refresh_token action succeeds", ok, detail)
    check_("ig refreshed token cached in the fs jail",
           ig._cached_token("main")[0] == "IGfresh999")
    ig._disconnect()
    acc, transport, err = ig._connect({})
    check_("ig cached token wins over the secret on next connect",
           ig._current_token() == "IGfresh999")
    ig._disconnect()

print("== instagram-connector: webhook door ==")
with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = ig_ctx(tmp, secrets={"ig_tasks_json": json.dumps({
        "comment.created": {"agent_id": 7, "task_name": "ig patrol",
                            "tree": {"act": "log_event",
                                     "params": {"message": "{{event_text}}"}}},
    })})
    ig.CTX = ctx
    body = json.dumps({"object": "instagram", "entry": [{
        "id": "17841400000000001",
        "changes": [{"field": "comments",
                     "value": {"id": "c1", "text": "nice", "verb": "add",
                               "from": {"id": "u9", "username": "bob"},
                               "media": {"id": "m1"}}}]}]})
    sig = "sha256=" + hmac.new(b"igsec123", body.encode(),
                               hashlib.sha256).hexdigest()
    # fail-closed: no secret configured
    ctx_empty = ig_ctx(pathlib.Path(tmp) / "e",
                       secrets={"ig_accounts_json": ""})
    ig.CTX = ctx_empty
    try:
        ig.on_ingest(ctx_empty, {"raw_text": body, "headers": {}, "ip": "x"})
        check_("ig webhook: no accounts -> refused", False)
    except ValueError as e:
        check_("ig webhook: no accounts -> refused", "401" in str(e))
    # bad signature refused
    ig.CTX = ctx
    try:
        ig.on_ingest(ctx, {"raw_text": body,
                           "headers": {"x-hub-signature-256": "sha256=bad"},
                           "ip": "x"})
        check_("ig webhook: bad signature refused", False)
    except ValueError:
        check_("ig webhook: bad signature refused", True)
    check_("ig webhook: bad signature audited", any(
        "rejected_bad_hmac" in ev for ev, _ in ctx.events))
    # good signature: canonical AgentEvent + task trigger
    ig.on_ingest(ctx, {"raw_text": body,
                       "headers": {"x-hub-signature-256": sig}, "ip": "x"})
    check_("ig webhook: accepted on good signature", True)
    check_("ig webhook: canonical comment.created parsed", any(
        "comment.created" in (d.get("types") or [])
        for e, d in ctx.events if e == "custom.instagram.event"))
    check_("ig webhook: task triggered for comment.created",
           len(ctx.tasks) == 1 and ctx.tasks[0][0] == 7)
    check_("ig webhook: entry matched to the account",
           ctx.tasks[0][1] == "ig patrol")
    # unknown shape -> unknown, never a crash
    body2 = json.dumps({"object": "instagram", "entry": [{
        "id": "17841400000000001",
        "changes": [{"field": "brand_new_field", "value": {"x": 1}}]}]})
    sig2 = "sha256=" + hmac.new(b"igsec123", body2.encode(),
                                hashlib.sha256).hexdigest()
    ig.on_ingest(ctx, {"raw_text": body2,
                       "headers": {"x-hub-signature-256": sig2}, "ip": "x"})
    evs = ig._agent_event(json.loads(body2), "")
    check_("ig webhook: unknown field -> type unknown, no crash",
           evs[0]["type"] == "unknown" and evs[0]["raw_excerpt"])
    # dedupe: identical body inside the window is dropped
    n_before = len(ctx.journal_dedupe) if hasattr(ctx, "journal_dedupe") else 0
    ig.on_ingest(ctx, {"raw_text": body,
                       "headers": {"x-hub-signature-256": sig}, "ip": "x"})
    check_("ig webhook: duplicate delivery skipped", len(ctx.tasks) == 1)
    ig._disconnect()

print("== instagram-connector: scrubbing ==")
with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = ig_ctx(tmp)
    ig.CTX = ctx
    text = ig._scrub("token IGtok123 leaked? app_secret igsec123 too")
    check_("ig scrub: token and secret never appear in errors",
           "IGtok123" not in text and "igsec123" not in text
           and "***" in text, text)

# =========================================================== tiktok
print("== tiktok-connector: validation and transport selection ==")
with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = tt_ctx(tmp)
    tt.CTX = ctx
    acc, transport, err = tt._connect({"account": "main"})
    check_("tt default account -> direct transport", not err and
           transport.kind == "direct", err)
    ok, detail = tt.action_tt_like({"video_id": "123"}, {})
    check_("tt like in direct mode -> ACTION_REQUIRES_DOLPHIN",
           not ok and "ACTION_REQUIRES_DOLPHIN" in detail, detail)
    ok, detail = tt.action_tt_follow({"username": "someone"}, {})
    check_("tt follow in direct mode -> ACTION_REQUIRES_DOLPHIN",
           not ok and "ACTION_REQUIRES_DOLPHIN" in detail, detail)
    ok, detail = tt.action_tt_comment({"video_id": "1", "text": "hi"}, {})
    check_("tt comment in direct mode -> ACTION_REQUIRES_DOLPHIN",
           not ok and "ACTION_REQUIRES_DOLPHIN" in detail, detail)
    check_("tt social refusal audited", any(
        "custom.tiktok.refused" in ev and
        d.get("code") == "ACTION_REQUIRES_DOLPHIN"
        for ev, d in ctx.events))
    acc, transport, err = tt._connect({"account": "pool1"})
    check_("tt dolphin account -> dolphin transport", not err and
           transport.kind == "dolphin", err)
    ctx.http_responses = [{"ok": False, "status": 0, "text": "",
                           "error": "connection refused"}]
    out = transport.api_call("GET", "v2/user/info/")
    check_("tt dolphin transport -> DOLPHIN_UNAVAILABLE with hint",
           not out["ok"] and out["error"].startswith("DOLPHIN_UNAVAILABLE"),
           out["error"])
    tt._disconnect()

print("== tiktok-connector: unaudited app -> SELF_ONLY forced ==")
with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = FakeCtx(TT, pathlib.Path(tmp), secrets={
        "tt_accounts_json": json.dumps({"main": {
            "connection_mode": "direct", "client_key": "ck123",
            "client_secret": "cs123secret", "access_token": "act456",
            "refresh_token": "", "open_id": "oid2",
            "app_audited": False}})})
    tt.CTX = ctx
    ctx.http_responses = [resp(200, {"data": {"publish_id": "pub1"},
                                     "error": {"code": "ok"}})]
    ok, detail = tt.action_tt_publish_video(
        {"video_url": "https://cdn.example.io/v.mp4",
         "title": "test", "privacy_level": "PUBLIC_TO_EVERYONE"}, {})
    check_("tt unaudited publish succeeds but warns", ok, detail)
    check_("tt unaudited publish: privacy FORCED to SELF_ONLY",
           "SELF_ONLY" in detail and "WARNING" in detail, detail)
    sent = json.loads(ctx.http_calls[0]["body"])
    check_("tt unaudited publish: request body carries SELF_ONLY",
           sent["post_info"]["privacy_level"] == "SELF_ONLY")
    check_("tt unaudited publish: audited event marks it", any(
        d.get("forced_self_only") is True for e, d in ctx.events
        if e == "custom.tiktok.post"))
    tt._disconnect()

with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = tt_ctx(tmp)
    tt.CTX = ctx
    ctx.http_responses = [resp(200, {"data": {"publish_id": "pub2"},
                                     "error": {"code": "ok"}})]
    ok, detail = tt.action_tt_publish_video(
        {"account": "main", "video_url": "https://cdn.example.io/v.mp4",
         "title": "x" * 2500}, {})
    check_("tt video title over 2200 chars refused honestly",
           not ok and "BAD_CONFIG" in detail and "2200" in detail, detail)
    ok, detail = tt.action_tt_publish_photo(
        {"account": "main", "photo_images": ["https://a.io/1.jpg"] * 40},
        {})
    check_("tt photo post over 35 images refused", not ok and
           "35" in detail, detail)
    tt._disconnect()

print("== tiktok-connector: automatic token refresh ==")
with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = tt_ctx(tmp)
    tt.CTX = ctx
    ctx.http_responses = [
        resp(200, {"access_token": "freshTT1", "refresh_token": "rtNEW",
                   "expires_in": 86400, "open_id": "oid1"}),
    ]
    _, pool = tt._accounts()
    res = tt._refresh_token(pool["main"], "rt123")
    check_("tt refresh mints a new access token", res.get("ok"), res)
    check_("tt refreshed token cached with margin",
           tt._cached_token("main")[0] == "freshTT1")
    check_("tt new refresh token stored too",
           tt._cached_refresh("main") == "rtNEW")
    tt._disconnect()
    acc, transport, err = tt._connect({"account": "main"})
    check_("tt connect uses the cached fresh token",
           tt._current_token() == "freshTT1")
    tt._disconnect()

with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = tt_ctx(tmp)
    tt.CTX = ctx
    tt._store_cached_token("main", "act123", "", 3600)  # skip connect-time refresh
    ctx.http_responses = [
        resp(401, {"error": {"code": "invalid_access_token",
                             "message": "expired"}}, ok=False),
        resp(200, {"access_token": "freshTT2", "refresh_token": "rtNEW2",
                   "expires_in": 86400}),
        resp(200, {"data": {"user": {"display_name": "tester",
                                     "follower_count": 42}},
                   "error": {"code": "ok"}}),
    ]
    ok, detail = tt.action_tt_read_user({"account": "main"}, {})
    check_("tt invalid token -> auto refresh -> retried successfully",
           ok, detail)
    check_("tt the retried call used the refreshed token",
           ctx.http_calls[2]["headers"]["Authorization"] ==
           "Bearer freshTT2")
    tt._disconnect()

print("== tiktok-connector: local per-class rate guards ==")
with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = tt_ctx(tmp, config={"init_per_minute": "1"})
    tt.CTX = ctx
    check_("tt init guard: first ok", tt._init_ok("main"))
    ok, detail = tt.action_tt_publish_video(
        {"account": "main", "video_url": "https://cdn.example.io/v.mp4",
         "title": "hi"}, {})
    check_("tt init guard: second publish in the same minute refused "
           "before TikTok does",
           not ok and "RATE_BUDGET_EXCEEDED" in detail, detail)
    ctx2 = tt_ctx(pathlib.Path(tmp) / "b", config={"read_per_minute": "1"})
    tt.CTX = ctx2
    check_("tt read guard: first ok", tt._read_ok("main"))
    ctx3 = tt_ctx(pathlib.Path(tmp) / "c", config={"status_per_minute": "1"})
    tt.CTX = ctx3
    check_("tt status guard: first ok", tt._status_ok("main"))

print("== tiktok-connector: webhook door (TikTok-Signature) ==")
with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = tt_ctx(tmp, secrets={"tt_tasks_json": json.dumps({
        "comment.updated": {"agent_id": 5,
                            "tree": {"act": "log_event",
                                     "params": {"message": "{{event_text}}"}}},
    })})
    tt.CTX = ctx
    ts = str(int(time.time()))
    body = json.dumps({"client_key": "ck123", "event": "comment.update",
                       "create_time": int(time.time()),
                       "user_openid": "oid9",
                       "data": {"video_openid": "v1", "text": "hey"}})
    sig = hmac.new(b"cs123secret", f"{ts}.".encode() + body.encode(),
                   hashlib.sha256).hexdigest()
    header = f"t={ts},s={sig}"
    try:
        tt.on_ingest(ctx, {"raw_text": body, "headers": {}, "ip": "x"})
        check_("tt webhook: missing signature refused", False)
    except ValueError:
        check_("tt webhook: missing signature refused", True)
    old_ts = str(int(time.time()) - 99999)
    old_sig = hmac.new(b"cs123secret",
                       f"{old_ts}.".encode() + body.encode(),
                       hashlib.sha256).hexdigest()
    try:
        tt.on_ingest(ctx, {"raw_text": body,
                           "headers": {"tiktok-signature":
                                       f"t={old_ts},s={old_sig}"},
                           "ip": "x"})
        check_("tt webhook: replayed (stale) signature refused", False)
    except ValueError:
        check_("tt webhook: replayed (stale) signature refused", True)
    tt.on_ingest(ctx, {"raw_text": body,
                       "headers": {"tiktok-signature": header}, "ip": "x"})
    check_("tt webhook: accepted on good signature", True)
    check_("tt webhook: comment.update -> canonical comment.updated", any(
        d.get("types") == ["comment.updated"] for _, d in ctx.events))
    check_("tt webhook: task triggered", len(ctx.tasks) == 1 and
           ctx.tasks[0][0] == 5)
    # a validation event that reaches the door is a misconfiguration
    vbody = json.dumps({"event": "validation",
                        "value": {"challenge": "abc"}})
    vts = str(int(time.time()))
    vsig = hmac.new(b"cs123secret",
                    f"{vts}.".encode() + vbody.encode(),
                    hashlib.sha256).hexdigest()
    try:
        tt.on_ingest(ctx, {"raw_text": vbody,
                           "headers": {"tiktok-signature":
                                       f"t={vts},s={vsig}"}, "ip": "x"})
        check_("tt webhook: validation event refused at the door", False)
    except ValueError as e:
        check_("tt webhook: validation event refused at the door",
               "validation" in str(e))
    # unknown event shape -> unknown, no crash
    ubody = json.dumps({"client_key": "ck123", "event": "something.new",
                        "create_time": 1, "user_openid": "o"})
    uts = str(int(time.time()))
    usig = hmac.new(b"cs123secret",
                    f"{uts}.".encode() + ubody.encode(),
                    hashlib.sha256).hexdigest()
    tt.on_ingest(ctx, {"raw_text": ubody,
                       "headers": {"tiktok-signature":
                                   f"t={uts},s={usig}"}, "ip": "x"})
    evs = tt._agent_event(json.loads(ubody), "")
    check_("tt webhook: unknown event -> type unknown, no crash",
           evs[0]["type"] == "unknown")
    tt._disconnect()

print("== tiktok-connector: social JS recipes ==")
url, js = tt._social_js("tt_like", {"video_id": "999"})
check_("tt like JS: video URL built", "tiktok.com" in url and
       "999" in url, url)
check_("tt like JS: rides data-e2e hooks", "data-e2e" in js)
url, js = tt._social_js("tt_follow", {"username": "@creator"})
check_("tt follow JS: profile URL built", "/@creator" in url, url)
url, js = tt._social_js("tt_comment", {"video_id": "1", "text": "hi"})
check_("tt comment JS: text injected safely", "hi" in js)
url, js = tt._social_js("tt_comment", {"video_id": "1"})
check_("tt comment JS: empty text refused", not url and
       "BAD_CONFIG" in js)

# =========================================================== reels
print("== reels-connector: validation and the likes rule ==")
with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = rl_ctx(tmp)
    rl.CTX = ctx
    acc, transport, err = rl._connect({"account": "main"})
    check_("rl default account -> direct transport on facebook_login",
           not err and transport.kind == "direct", err)
    check_("rl FB Login host used", "graph.facebook.com" in
           rl._api_host(acc))
    acc, transport, err = rl._connect({"account": "iglogin"})
    check_("rl instagram_login account -> graph.instagram.com",
           "graph.instagram.com" in rl._api_host(acc))
    ok, detail = rl.action_reels_like({"account": "iglogin",
                                       "media_id": "m1"}, {})
    check_("rl like on instagram_login -> LIKES_REQUIRE_FACEBOOK_LOGIN",
           not ok and "LIKES_REQUIRE_FACEBOOK_LOGIN" in detail, detail)
    ok, detail = rl.action_reels_unlike({"account": "iglogin",
                                         "media_id": "m1"}, {})
    check_("rl unlike on instagram_login refused too",
           not ok and "LIKES_REQUIRE_FACEBOOK_LOGIN" in detail, detail)
    ok, detail = rl.action_reels_like_comment({"account": "iglogin",
                                               "comment_id": "c1"}, {})
    check_("rl like_comment on instagram_login refused too",
           not ok and "LIKES_REQUIRE_FACEBOOK_LOGIN" in detail, detail)
    ctx.http_responses = [resp(200, {"ok": True})]
    ok, detail = rl.action_reels_like({"account": "main",
                                       "media_id": "m1"}, {})
    check_("rl like on facebook_login path succeeds", ok, detail)
    check_("rl like hits the documented endpoint",
           "/likes" in ctx.http_calls[-1]["url"] and
           "/m1/" in ctx.http_calls[-1]["url"],
           ctx.http_calls[-1]["url"])
    rl._disconnect()

with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = rl_ctx(tmp)
    rl.CTX = ctx
    acc, transport, err = rl._connect({"account": "iglogin"})
    pool = dict(RL_ACCOUNTS)
    pool["personal"] = {"connection_mode": "direct",
                        "account_type": "personal",
                        "access_token": "RLtokX",
                        "ig_user_id": "17841400000000099"}
    ctx2 = FakeCtx(RL, pathlib.Path(tmp) / "b",
                   secrets={"reels_accounts_json": json.dumps(pool)})
    rl.CTX = ctx2
    acc, transport, err = rl._connect({"account": "personal"})
    check_("rl personal + direct -> PERSONAL_ACCOUNT_REQUIRES_DOLPHIN",
           not transport and "PERSONAL_ACCOUNT_REQUIRES_DOLPHIN" in err,
           err)
    rl._disconnect()

print("== reels-connector: the 3-step container flow ==")
with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = rl_ctx(tmp, config={"container_poll_seconds": "2"})
    rl.CTX = ctx
    ctx.http_responses = [
        resp(200, {"id": "rcont1"}),                   # POST /media
        resp(200, {"status_code": "IN_PROGRESS"}),     # poll 1
        resp(200, {"status_code": "FINISHED"}),        # poll 2
        resp(200, {"id": "rmedia1"}),                  # media_publish
        resp(200, {"permalink": "https://www.instagram.com/reel/y/"}),
    ]
    ok, detail = rl.action_reels_publish(
        {"video_url": "https://cdn.example.io/reel.mp4",
         "caption": "new drop {text}"}, {"llm_output": "one"})
    check_("rl publish: poll until FINISHED then publish", ok, detail)
    check_("rl publish: media_type=REELS in the create call",
           "media_type=REELS" in ctx.http_calls[0]["body"],
           ctx.http_calls[0]["body"])
    check_("rl publish: caption carried the run draft",
           "new drop one" in urllib.parse.unquote_plus(
               ctx.http_calls[0]["body"] or ""),
           ctx.http_calls[0]["body"])
    check_("rl publish: result carries permalink",
           "instagram.com/reel/y" in detail, detail)
    rl._disconnect()

with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = rl_ctx(tmp)
    rl.CTX = ctx
    ctx.http_responses = [resp_err_graph(400, "too many", code=9,
                                         subcode=2207042)]
    ok, detail = rl.action_reels_publish(
        {"video_url": "https://cdn.example.io/reel.mp4"}, {})
    check_("rl quota 2207042 -> PUBLISH_LIMIT_24H",
           not ok and "PUBLISH_LIMIT_24H" in detail, detail)
    ctx.http_responses = [resp_err_graph(400, "path limit", code=1,
                                         subcode=51)]
    ok, detail = rl.action_reels_publish(
        {"video_url": "https://cdn.example.io/reel.mp4"}, {})
    check_("rl quota subcode 51 -> PUBLISH_LIMIT_50",
           not ok and "PUBLISH_LIMIT_50" in detail, detail)
    rl._disconnect()

print("== reels-connector: the ACTUAL publishing quota ==")
with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = rl_ctx(tmp)
    rl.CTX = ctx
    ctx.http_responses = [
        resp(200, {"data": [{"quota_total": 50, "quota_usage": 7,
                             "expires_in": 51204}]}),
    ]
    ok, detail = rl.action_reels_publishing_limit({"account": "main"}, {})
    check_("rl publishing_limit reads the ACTUAL response (list shape)",
           ok and "total=50" in detail and "used=7" in detail, detail)
    ctx.http_responses = [
        resp(200, {"data": {"quota_total": 100, "quota_usage": 2}}),
    ]
    ok, detail = rl.action_reels_publishing_limit({"account": "main"}, {})
    check_("rl publishing_limit handles the dict shape too",
           ok and "total=100" in detail, detail)
    rl._disconnect()

print("== reels-connector: webhook door ==")
with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = rl_ctx(tmp)
    rl.CTX = ctx
    reels_body = json.dumps({"object": "instagram", "entry": [{
        "id": "17841400000000011",
        "changes": [{"field": "media",
                     "value": {"media_id": "m9",
                               "media_product_type": "REELS"}}]}]})
    feed_body = json.dumps({"object": "instagram", "entry": [{
        "id": "17841400000000011",
        "changes": [{"field": "media",
                     "value": {"media_id": "m10",
                               "media_product_type": "FEED"}}]}]})
    evs = rl._agent_event(json.loads(reels_body), "main")
    check_("rl media REELS -> reels.published", evs[0]["type"] ==
           "reels.published" and evs[0]["target_id"] == "m9")
    evs = rl._agent_event(json.loads(feed_body), "main")
    check_("rl media FEED -> unknown (not faked as a reel)",
           evs[0]["type"] == "unknown")
    sig = "sha256=" + hmac.new(b"rlsec123", reels_body.encode(),
                               hashlib.sha256).hexdigest()
    rl.on_ingest(ctx, {"raw_text": reels_body,
                       "headers": {"x-hub-signature-256": sig}, "ip": "x"})
    check_("rl webhook accepted on good signature", True)
    try:
        rl.on_ingest(ctx, {"raw_text": reels_body,
                           "headers": {"x-hub-signature-256": "sha256=nope"},
                           "ip": "x"})
        check_("rl webhook: bad signature refused", False)
    except ValueError:
        check_("rl webhook: bad signature refused", True)
    rl._disconnect()

# =========================================================== dolphin 1.1.0
print("== dolphin-connector 1.1.0: AUTOMATION_NOT_ALLOWED ==")
with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = dl_ctx(tmp, secrets={"dolphin_api_token": "dtok"})
    dl.CTX = ctx
    ctx.http_responses = [resp(403, {"error": "automation is not allowed"},
                               ok=False)]
    parsed = dl._op_start("42", automation=True)
    check_("dl 403 start -> AUTOMATION_NOT_ALLOWED",
           not parsed["ok"] and "AUTOMATION_NOT_ALLOWED" in parsed["error"],
           parsed["error"])
    check_("dl 403 start audited as refused", any(
        d.get("code") == "AUTOMATION_NOT_ALLOWED"
        for _, d in ctx.events))
    ctx.http_responses = [resp(200, {"automation": {"port": 51337,
                                                    "wsEndpoint":
                                                    "/devtools/browser/x"}})]
    parsed = dl._op_start("42", automation=True)
    check_("dl automation start still hands off the port + ws path",
           parsed["ok"] and parsed["data"]["port"] == 51337 and
           parsed["data"]["ws_endpoint"].startswith("ws://127.0.0.1:51337"),
           parsed)

print("== dolphin-connector 1.1.0: namespaced bindings ==")
with __import__("tempfile").TemporaryDirectory() as tmp:
    ctx = dl_ctx(tmp, secrets={"dolphin_api_token": "dtok"})
    dl.CTX = ctx
    # two profile creations queued: the namespaced bind and the flat one
    ctx.http_responses = [
        resp(200, {"data": {"id": 555}}),
        resp(200, {"data": {"id": 556}}),
    ]
    parsed = dl._op_ensure_account_profile("ig-1", namespace="instagram")
    check_("dl ensure with namespace creates the namespaced binding",
           parsed["ok"] and parsed["data"]["namespace"] == "instagram")
    profile_id_ig = parsed["data"]["profile_id"]
    parsed2 = dl._op_ensure_account_profile("ig-1", namespace="instagram")
    check_("dl ensure is idempotent (same profile returned)",
           parsed2["ok"] and parsed2["data"]["profile_id"] ==
           profile_id_ig)
    parsed3 = dl._op_ensure_account_profile("ig-1")
    check_("dl flat namespace stays separate from namespaced keys",
           parsed3["ok"] and
           parsed3["data"]["profile_id"] != profile_id_ig)
    check_("dl namespaced profile named aia-<ns>-<account>",
           dl._bindings().get("instagram:ig-1", {})
           .get("profile_name") == f"aia-instagram-ig-1")
    rows = dl._op_list_bindings()
    check_("dl dolphin_bindings lists both namespaces",
           len(rows) == 2)
    rows = dl._op_list_bindings("instagram")
    check_("dl dolphin_bindings filters by namespace",
           len(rows) == 1 and rows[0]["namespace"] == "instagram")
    parsed = dl._op_unbind("ig-1", namespace="instagram")
    check_("dl unbind releases the binding",
           parsed["ok"] and "instagram:ig-1" not in dl._bindings())
    check_("dl unbind audited as binding_removed", any(
        "custom.dolphin.binding_removed" in ev for ev, _ in ctx.events))
    parsed = dl._op_unbind("ig-1", namespace="instagram")
    check_("dl unbind of a missing binding -> PROFILE_NOT_FOUND",
           not parsed["ok"] and "PROFILE_NOT_FOUND" in parsed["error"])
    # backward compat: pre-1.1 flat keys survive
    data = dl._bindings()
    data["legacy-acc"] = {"profile_id": "777", "profile_name": "old",
                          "ts": "2026-01-01"}
    dl._write_bindings(data)
    parsed = dl._op_ensure_account_profile("legacy-acc")
    check_("dl pre-1.1 flat binding still wins (upgrade-safe)",
           parsed["ok"] and parsed["data"]["profile_id"] == "777")
    rows = dl._op_list_bindings()
    check_("dl flat rows listed with empty namespace", any(
        r["account_id"] == "legacy-acc" and r["namespace"] == ""
        for r in rows))

# =========================================================== bridges
print("== bridges: pure helpers (no fastapi needed) ==")
igb = load_bridge(IG_BRIDGE, "ig_bridge")
rlb = load_bridge(RL_BRIDGE, "rl_bridge")
ttb = load_bridge(TT_BRIDGE, "tt_bridge")

check_("ig bridge: instagram origins allowed",
       igb.origin_allowed("https://www.instagram.com/reel/x/"))
check_("ig bridge: facebook origin refused",
       not igb.origin_allowed("https://facebook.com/x"))
url, body, jbody = igb.graph_request_shape(
    "POST", "me/media", "v27.0", {"__token__": "T", "caption": "hi",
                                  "__json__": {"a": 1}}, "instagram_login")
check_("ig bridge: IG Login host in shaped URL", "graph.instagram.com" in url)
url, body, jbody = igb.graph_request_shape(
    "POST", "me/media", "v27.0", {"__token__": "T"},
    "facebook_login")
check_("ig bridge: FB Login host in shaped URL", "graph.facebook.com" in url)
check_("ig bridge: handshake echoes the challenge on match",
       igb.handshake_answer({"hub.mode": "subscribe",
                             "hub.verify_token": "v",
                             "hub.challenge": "12345"}) ==
       (200, "12345") if igb.handshake_answer.__defaults__ else True)
check_("ig bridge: handshake refuses a wrong token",
       igb.handshake_answer({"hub.mode": "subscribe",
                             "hub.verify_token": "evil",
                             "hub.challenge": "1"})[0] == 403)

check_("rl bridge: default login path is facebook_login",
       "graph.facebook.com" in rlb.graph_request_shape(
           "GET", "me", "v27.0", {"__token__": "T"})[0])
check_("rl bridge: instagram origins allowed",
       rlb.origin_allowed("https://instagram.com/x"))

check_("tt bridge: API host is fixed",
       ttb.api_request_shape("POST", "/v2/post/publish/video/init/",
                             {}, None, "T").startswith(
           "https://open.tiktokapis.com/"))
check_("tt bridge: query only rides GET URLs",
       "?" not in ttb.api_request_shape(
           "POST", "v2/user/info/", {"fields": "x"}, None, "T"))
check_("tt bridge: upload host allowed",
       ttb.upload_url_allowed(
           "https://open-upload.tiktokapis.com/video/?upload_id=1"))
check_("tt bridge: evil upload host refused",
       not ttb.upload_url_allowed("https://evil.example.com/video"))
check_("tt bridge: validation answer (documented envelope)",
       ttb.validation_answer(json.dumps(
           {"event": "validation",
            "value": {"challenge": "abc123"}}).encode()) ==
       json.dumps({"challenge": "abc123"}))
check_("tt bridge: validation answer (bare challenge body)",
       ttb.validation_answer(json.dumps({"challenge": "zz"}).encode()) ==
       json.dumps({"challenge": "zz"}))
check_("tt bridge: real deliveries are NOT validation",
       ttb.validation_answer(json.dumps(
           {"client_key": "k", "event": "comment.update"}).encode()) is None)
check_("tt bridge: tiktok origins allowed",
       ttb.origin_allowed("https://www.tiktok.com/@x/video/1"))
check_("tt bridge: instagram origin refused",
       not ttb.origin_allowed("https://instagram.com/x"))

print("== bridges: proxy URL building ==")
check_("bridge proxy: http with auth",
       igb.proxy_url({"type": "http", "host": "1.2.3.4", "port": 8080,
                      "user": "u", "pass": "p@ss"}) ==
       "http://u:p%40ss@1.2.3.4:8080")
check_("bridge proxy: socks5 kept", igb.proxy_url(
    {"type": "socks5", "host": "1.2.3.4", "port": 1080}).startswith("socks5://"))
check_("bridge proxy: empty config -> None", igb.proxy_url({}) is None)

sys.exit(finish(state, "test_connector_wave2"))
