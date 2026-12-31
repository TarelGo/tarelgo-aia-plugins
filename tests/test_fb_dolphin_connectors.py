"""Standalone tests — the facebook-connector + dolphin-connector wave.

Loads both plugins directly (no kernel) through the shared FakeCtx and
asserts the contract of the ТЗ:

  facebook-connector
    - account pool parsing and fail-closed config errors;
    - the direct-mode pool rule (limit + refuse/warn policy);
    - transport selection: direct = fixed graph.facebook.com host,
      dolphin = loopback bridge, DOLPHIN_UNAVAILABLE with a hint;
    - Graph rate-limit backoff on reads, loud first-hit refusal on writes;
    - token scrubbing in every refusal;
    - webhook ingest: fail-closed X-Hub-Signature-256 (missing secret and
      bad signature refused + audited), canonical AgentEvent parsing with
      UnknownEvent never crashing, per-event task triggering.

  dolphin-connector
    - auth ladder: raw Bearer token -> login-with-token JWT exchange ->
      cached JWT reuse;
    - profile list/create/start-automation/stop/delete with structured
      error codes (DOLPHIN_UNAVAILABLE, PROFILE_NOT_FOUND,
      PROFILE_ALREADY_RUNNING, ATTACH_FAILED, BAD_CONFIG);
    - the 1:1 account-to-profile binding is idempotent;
    - proxy credentials never leave the plugin.

  bridge (pure helpers, importable without fastapi)
    - proxy URL building, handshake answer, facebook-only origin
      allowlist, fixed Graph host request shaping.

Run:  python3 tests/test_fb_dolphin_connectors.py     (expect ALL GREEN)
"""
import hashlib
import hmac
import importlib.util
import json
import pathlib
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fake_ctx import FakeCtx, check, finish, load_module  # noqa: E402

state: list = []


def check_(name, cond, detail=""):
    return check(name, cond, detail, state=state)


FB = "facebook-connector"
DL = "dolphin-connector"
BRIDGE_PATH = HERE.parent / "plugins" / FB / "bridge" / "main.py"

ACCOUNTS = {
    "main": {"connection_mode": "direct", "access_token": "EAAtok123",
             "page_id": "100", "app_secret": "sec123"},
    "pool1": {"connection_mode": "dolphin", "access_token": "EAAtok456",
              "page_id": "200", "app_secret": "", "profile_id": "42"},
}


def fb_ctx(tmp, config=None, secrets=None):
    return FakeCtx(FB, pathlib.Path(tmp), config=config or {},
                   secrets=secrets or {})


def dl_ctx(tmp, config=None, secrets=None):
    return FakeCtx(DL, pathlib.Path(tmp), config=config or {},
                   secrets=secrets or {})


# =========================================================== manifests
print("== manifests follow the kernel spec contract ==")
import re  # noqa: E402
import yaml  # noqa: E402

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
KEY_RE = re.compile(r"^[a-z0-9_]{1,32}$")
ACTION_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
for pname in (FB, DL):
    ytext = (HERE.parent / "plugins" / pname / "plugin.yaml").read_text(
        encoding="utf-8")
    spec = yaml.safe_load(ytext)
    check_(f"{pname}: name matches the kernel regex",
           bool(NAME_RE.match(spec["name"])) and spec["name"] == pname)
    check_(f"{pname}: api constraint well-formed",
           bool(re.match(r"^>=(\d+)\.(\d+)$", spec["api"])))
    check_(f"{pname}: description <= 300 chars",
           len(spec.get("description") or "") <= 300)
    check_(f"{pname}: secret keys match the kernel regex",
           all(KEY_RE.match(s) for s in
               (spec.get("permissions") or {}).get("secrets") or []))
    tips_ok = all(len(str(c.get("tip") or "")) <= 300
                  and KEY_RE.match(c["key"])
                  and len(str(c.get("title") or "")) <= 100
                  and len(str(c.get("default") or "")) <= 200
                  for c in (spec.get("permissions") or {})
                  .get("config") or [])
    check_(f"{pname}: every config key has a user-friendly tip <= 300 chars",
           tips_ok and len((spec.get("permissions") or {}).get("config") or [])
           > 0)
    check_(f"{pname}: action names match the kernel regex",
           all(ACTION_RE.match(a["name"])
               for a in spec.get("actions") or []))
    declared = set(spec.get("events") or [])
    ptext = (HERE.parent / "plugins" / pname / "plugin.py").read_text(
        encoding="utf-8")
    emitted = set(re.findall(r'event_emit\(\s*"([\w.]+)"', ptext))
    check_(f"{pname}: every emitted custom.* event is declared",
           emitted <= declared, f"missing {sorted(emitted - declared)}")


# =========================================================== dolphin-connector
print("== dolphin-connector: auth ladder ==")
tmp = tempfile.mkdtemp(prefix="dl-auth-")
ctx = dl_ctx(tmp, config={}, secrets={"dolphin_api_token": "dltok"})
mod = load_module(DL, "dl_test_mod")
mod.CTX = ctx
mod._jwt.update(token="", ts=0.0)
ctx.http_responses = [
    {"ok": False, "status": 401, "text": '{"error":"unauthorized"}',
     "error": ""},
    {"ok": True, "status": 200, "text": json.dumps({"token": "jwt1"}),
     "error": ""},
    {"ok": True, "status": 200, "text": '{"data": {"data": []}}', "error": ""},
]
ok, detail = mod.action_dolphin_status({}, {})
check_("401 -> login-with-token -> retry succeeds", ok, detail)
check_("first call used the raw API token as Bearer",
       ctx.http_calls[0]["headers"].get("Authorization") == "Bearer dltok")
login_call = ctx.http_calls[1]
check_("login-with-token hits the documented endpoint",
       login_call["url"].endswith("/v1.0/auth/login-with-token"),
       login_call["url"])
check_("login-with-token posts the API token",
       json.loads(login_call["body"])["token"] == "dltok")
check_("retry used the exchanged JWT",
       ctx.http_calls[2]["headers"].get("Authorization") == "Bearer jwt1")
ctx.http_responses = [{"ok": True, "status": 200,
                       "text": '{"data": {"data": []}}', "error": ""}]
mod.action_dolphin_status({}, {})
check_("the next call reuses the cached JWT (no second login)",
       ctx.http_calls[3]["headers"].get("Authorization") == "Bearer jwt1"
       and len(ctx.http_calls) == 4)

print("== dolphin-connector: unavailable + bad config ==")
tmp = tempfile.mkdtemp(prefix="dl-unavail-")
ctx = dl_ctx(tmp, config={}, secrets={"dolphin_api_token": ""})
mod.CTX = ctx
mod._jwt.update(token="", ts=0.0)
ok, detail = mod.action_dolphin_status({}, {})
check_("no token -> BAD_CONFIG, not a silent failure",
       not ok and detail.startswith("BAD_CONFIG"), detail)
tmp = tempfile.mkdtemp(prefix="dl-down-")
ctx = dl_ctx(tmp, config={}, secrets={"dolphin_api_token": "dltok"})
mod.CTX = ctx
mod._jwt.update(token="", ts=0.0)
ctx.http_responses = [{"ok": False, "status": 0, "text": "",
                       "error": "Connection refused"}]
ok, detail = mod.action_dolphin_status({}, {})
check_("app down -> DOLPHIN_UNAVAILABLE with a hint",
       not ok and "DOLPHIN_UNAVAILABLE" in detail
       and "authorize the Dolphin Anty desktop app" in detail, detail)

print("== dolphin-connector: profiles ==")
tmp = tempfile.mkdtemp(prefix="dl-list-")
ctx = dl_ctx(tmp, config={}, secrets={"dolphin_api_token": "dltok"})
mod.CTX = ctx
mod._jwt.update(token="", ts=0.0)
rows = [{"id": 7, "name": "acc-a", "status": "IDLE", "platform": "windows",
         "proxy": {"type": "http", "host": "1.2.3.4", "port": 8080,
                   "user": "u", "pass": "pw-secret"}}]
ctx.http_responses = [{"ok": True, "status": 200,
                       "text": json.dumps({"data": rows}), "error": ""}]
ok, detail = mod.action_dolphin_profiles({"limit": 10}, {})
check_("profile list parses the {data: [...]} shape",
       ok and "#7 acc-a" in detail, detail)
# proxy credentials must never surface in the returned variables
check_("proxy pass never leaves the plugin (whitelisted fields)",
       "pw-secret" not in json.dumps(detail)
       and mod._clean_profile(rows[0]).get("proxy") is None)

tmp = tempfile.mkdtemp(prefix="dl-start-")
ctx = dl_ctx(tmp, config={}, secrets={"dolphin_api_token": "dltok"})
mod.CTX = ctx
mod._jwt.update(token="", ts=0.0)
ctx.http_responses = [{"ok": True, "status": 200,
                       "text": json.dumps(
                           {"success": True,
                            "automation": {"port": 50568,
                                           "wsEndpoint":
                                               "/devtools/browser/abc"}}),
                       "error": ""}]
run_ctx_holder = {}
ok, detail = mod.action_dolphin_start({"profile_id": 7}, run_ctx_holder)
ws_composed = ((run_ctx_holder.get("vars", {}).get("dolphin", {})
                .get("start", {})).get("ws_endpoint") or "")
check_("automation start composes the CDP hand-off",
       ok and "50568" in detail
       and ws_composed == "ws://127.0.0.1:50568/devtools/browser/abc",
       ws_composed)
start_url = ctx.http_calls[0]["url"]
check_("start uses automation=1 on the documented endpoint",
       "/v1.0/browser_profiles/7/start?automation=1" in start_url
       and "headless=1" not in start_url, start_url)
ctx.http_responses = [{"ok": False, "status": 404, "text": "not found",
                       "error": ""}]
ok, detail = mod.action_dolphin_start({"profile_id": 99}, {})
check_("404 -> PROFILE_NOT_FOUND", not ok
       and detail.startswith("PROFILE_NOT_FOUND"), detail)
ctx.http_responses = [{"ok": False, "status": 409, "text": "conflict",
                       "error": ""}]
ok, detail = mod.action_dolphin_start({"profile_id": 7}, {})
check_("409 -> PROFILE_ALREADY_RUNNING with the stop-first hint",
       not ok and "PROFILE_ALREADY_RUNNING" in detail
       and "dolphin_stop" in detail, detail)
ctx.http_responses = [{"ok": True, "status": 200,
                       "text": json.dumps({"success": True}), "error": ""}]
ok, detail = mod.action_dolphin_attach({"profile_id": 7}, {})
check_("automation answer without a port -> ATTACH_FAILED",
       not ok and "ATTACH_FAILED" in detail, detail)

tmp = tempfile.mkdtemp(prefix="dl-stop-")
ctx = dl_ctx(tmp, config={}, secrets={"dolphin_api_token": "dltok"})
mod.CTX = ctx
mod._jwt.update(token="", ts=0.0)
ctx.http_responses = [{"ok": False, "status": 405, "text": "method",
                       "error": ""},
                      {"ok": True, "status": 200, "text": "{}", "error": ""}]
ok, detail = mod.action_dolphin_stop({"profile_id": 7}, {})
check_("stop follows the documented GET and retries POST on 405",
       ok and ctx.http_calls[0]["url"].endswith("/stop")
       and ctx.http_calls[0].get("method", "GET") == "GET"
       and ctx.http_calls[1]["url"].endswith("/stop"), detail)

print("== dolphin-connector: 1:1 bindings ==")
tmp = tempfile.mkdtemp(prefix="dl-bind-")
ctx = dl_ctx(tmp, config={"default_timezone": "Europe/Moscow"},
             secrets={"dolphin_api_token": "dltok"})
mod.CTX = ctx
mod._jwt.update(token="", ts=0.0)
ctx.http_responses = [{"ok": True, "status": 200,
                       "text": json.dumps({"data": {"id": 55}}), "error": ""}]
ok, detail = mod.action_dolphin_ensure_account_profile(
    {"account_id": "fb-acc-1"}, {})
check_("missing binding -> profile created + bound",
       ok and "#55" in detail, detail)
check_("binding persisted in the fs jail",
       mod._bindings().get("fb-acc-1", {}).get("profile_id") == "55")
created_body = json.loads(ctx.http_calls[0]["body"])
check_("create body respects the default timezone config",
       created_body.get("timezone", {}).get("value") == "Europe/Moscow")
calls_before = len(ctx.http_calls)
ok, detail = mod.action_dolphin_ensure_account_profile(
    {"account_id": "fb-acc-1"}, {})
check_("second call is idempotent (no second profile created)",
       ok and len(ctx.http_calls) == calls_before
       and mod._bindings()["fb-acc-1"]["profile_id"] == "55", detail)
ok, detail = mod.action_dolphin_ensure_account_profile(
    {"account_id": "other", "create_missing": False}, {})
check_("create_missing=false -> PROFILE_NOT_FOUND, not a crash",
       not ok and "PROFILE_NOT_FOUND" in detail, detail)
# delete unbinds
ctx.http_responses = [{"ok": True, "status": 200, "text": "{}",
                       "error": ""}]
mod.action_dolphin_delete({"profile_id": "55"}, {})
check_("delete drops the account binding",
       "fb-acc-1" not in mod._bindings())


# =========================================================== facebook-connector
print("== facebook-connector: account pool ==")
tmp = tempfile.mkdtemp(prefix="fb-pool-")
ctx = fb_ctx(tmp, config={}, secrets={})
mod = load_module(FB, "fb_test_mod")
mod.CTX = ctx
err, pool = mod._accounts()
check_("empty secret -> explicit BAD_CONFIG",
       err.startswith("BAD_CONFIG") and not pool)
ctx = fb_ctx(tmp, config={}, secrets={"fb_accounts_json": "{bad json"})
mod.CTX = ctx
err, pool = mod._accounts()
check_("invalid JSON -> BAD_CONFIG", err.startswith("BAD_CONFIG"))
ctx = fb_ctx(tmp, config={}, secrets={"fb_accounts_json":
                                      json.dumps(ACCOUNTS)})
mod.CTX = ctx
err, pool = mod._accounts()
check_("valid pool parses with defaults applied",
       not err and len(pool) == 2
       and pool["pool1"]["connection_mode"] == "dolphin")
fb_state = mod._direct_limit_state(pool)
check_("direct-limit state counts direct accounts only",
       fb_state["count"] == 1 and fb_state["limit"] == 1
       and not fb_state["over_limit"] and fb_state["policy"] == "refuse")

print("== facebook-connector: direct-mode pool rule ==")
accounts_over = dict(ACCOUNTS)
accounts_over["extra"] = {"connection_mode": "direct",
                          "access_token": "EAAtok789", "page_id": "300"}
tmp = tempfile.mkdtemp(prefix="fb-limit-")
ctx = fb_ctx(tmp, config={"direct_mode_policy": "refuse"},
             secrets={"fb_accounts_json": json.dumps(accounts_over)})
mod.CTX = ctx
ok, detail = mod.action_fb_post({"account": "main", "text": "hi"}, {})
check_("2 direct accounts + limit 1 + refuse -> DIRECT_MODE_LIMIT",
       not ok and detail.startswith("DIRECT_MODE_LIMIT"), detail)
check_("refusal suggests the dolphin switch", "dolphin" in detail)
ctx.configs["direct_mode_policy"] = "warn"
ctx.http_responses = [{"ok": True, "status": 200,
                       "text": json.dumps({"id": "100_777"}), "error": ""},
                      {"ok": True, "status": 200,
                       "text": json.dumps({"permalink_url":
                                           "https://www.facebook.com/100_777"}),
                       "error": ""}]
ok, detail = mod.action_fb_post({"account": "main", "text": "hi"}, {})
check_("policy=warn proceeds and logs the over-limit warning",
       ok and any("over limit" in msg for lvl, msg in ctx.logs), detail[:60])

print("== facebook-connector: direct transport ==")
tmp = tempfile.mkdtemp(prefix="fb-direct-")
ctx = fb_ctx(tmp, config={}, secrets={"fb_accounts_json":
                                      json.dumps(ACCOUNTS)})
mod.CTX = ctx
ctx.http_responses = [{"ok": True, "status": 200,
                       "text": json.dumps({"id": "100_999"}), "error": ""},
                      {"ok": True, "status": 200,
                       "text": json.dumps({"permalink_url":
                                           "https://www.facebook.com/100_999"}),
                       "error": ""}]
ok, detail = mod.action_fb_post(
    {"account": "main", "text": "Hello {text}", "link": "https://x.io"},
    {"llm_output": "world"})
check_("direct post succeeds and returns id + permalink",
       ok and "100_999" in detail
       and "facebook.com/100_999" in detail, detail)
call = ctx.http_calls[0]
check_("fixed Graph host + pinned version in the URL",
       call["url"].startswith("https://graph.facebook.com/v27.0/100/feed"),
       call["url"])
check_("link rides the form body",
       "link=https%3A%2F%2Fx.io" in call["body"], call["body"][:120])
check_("access token never leaks into the detail",
       "EAAtok123" not in detail)
ctx.http_responses = [{"ok": True, "status": 200,
                       "text": json.dumps({"id": "100_998"}), "error": ""}]
ok, detail = mod.action_fb_post({"account": "main",
                                 "image_url": "https://cdn.io/p.jpg",
                                 "text": "pic"}, {})
check_("image_url goes to the photos endpoint with the caption",
       ok and "/photos" in ctx.http_calls[-1]["url"]
       and "url=https%3A%2F%2Fcdn.io%2Fp.jpg" in ctx.http_calls[-1]["body"])

print("== facebook-connector: rate limits ==")
mod.BACKOFF_S = (0.0, 0.0, 0.0, 0.0)  # fast backoff for tests
tmp = tempfile.mkdtemp(prefix="fb-rate-")
ctx = fb_ctx(tmp, config={}, secrets={"fb_accounts_json":
                                      json.dumps(ACCOUNTS)})
mod.CTX = ctx
rate_error = json.dumps({"error": {"message": "too many calls", "code": 4,
                                   "error_subcode": 2446071}})
ctx.http_responses = [
    {"ok": False, "status": 400, "text": rate_error, "error": ""},
    {"ok": True, "status": 200,
     "text": json.dumps({"data": [{"id": "100_1", "message": "hey"}]}),
     "error": ""},
]
ok, detail = mod.action_fb_read_feed({"account": "main", "limit": 5}, {})
check_("rate-limited GET backs off and retries to success",
       ok and len(ctx.http_calls) == 2 and "1 post(s)" in detail, detail)
ctx.http_responses = [{"ok": False, "status": 400, "text": rate_error,
                       "error": ""}]
calls_before = len(ctx.http_calls)
ok, detail = mod.action_fb_post({"account": "main", "text": "x"}, {})
check_("rate-limited POST refuses loudly on the first hit (no double-post "
       "retry)", not ok and "rate limit" in detail
       and len(ctx.http_calls) == calls_before + 1, detail)

print("== facebook-connector: dolphin transport ==")
tmp = tempfile.mkdtemp(prefix="fb-dolphin-")
ctx = fb_ctx(tmp, config={"bridge_url": "http://127.0.0.1:8078"},
             secrets={"fb_accounts_json": json.dumps(ACCOUNTS)})
mod.CTX = ctx
ctx.http_responses = [{"ok": False, "status": 0, "text": "",
                       "error": "Connection refused"}]
ok, detail = mod.action_fb_post({"account": "pool1", "text": "hi"}, {})
check_("bridge down -> DOLPHIN_UNAVAILABLE with the serve hint, never "
       "silent", not ok and "DOLPHIN_UNAVAILABLE" in detail
       and "bridge/main.py serve" in detail, detail)
bridge_call = json.loads(ctx.http_calls[0]["body"])
check_("bridge payload carries method/path/version/profile_id",
       bridge_call["method"] == "POST"
       and bridge_call["path"] == "200/feed"
       and bridge_call["version"] == "v27.0"
       and bridge_call["profile_id"] == "42")
check_("fb_bridge_token rides the X-Bridge-Token header only when set",
       "x-bridge-token" not in
       {k.lower() for k in ctx.http_calls[0]["headers"]})

print("== facebook-connector: webhook ingest ==")
tmp = tempfile.mkdtemp(prefix="fb-hook-")
ctx = fb_ctx(tmp, config={}, secrets={"fb_accounts_json":
                                      json.dumps(ACCOUNTS)})
mod.CTX = ctx
body = json.dumps({"object": "page", "entry": [
    {"id": "100", "time": 1767200000,
     "changes": [{"field": "feed", "value": {
         "item": "comment", "verb": "add", "from": {"id": "u9",
                                                    "name": "User Nine"},
                     "message": "nice post", "post_id": "100_999",
                     "id": "c_1"}}]}]})
sig = "sha256=" + hmac.new(b"sec123", body.encode(),
                           hashlib.sha256).hexdigest()
event = {"raw_text": body, "headers": {"x-hub-signature-256": sig},
         "ip": "31.13.1.1", "json": json.loads(body), "query": {}}
mod.on_ingest(ctx, event)
check_("valid signature accepted", True)
check_("canonical AgentEvent journaled (comment.created)",
       any(r.get("type") == "comment.created"
           for r in [json.loads(l) for l in
                     pathlib.Path(mod.CTX.data_path("events.jsonl"))
                     .read_text().splitlines() if l.strip()]))
check_("event emitted on the bus",
       any(e[0] == "custom.facebook.event" for e in ctx.events))
bad = {"raw_text": body, "headers": {"x-hub-signature-256": "sha256=deadbeef"},
       "ip": "1.1.1.1", "json": json.loads(body), "query": {}}
try:
    mod.on_ingest(ctx, bad)
    refused = False
except ValueError:
    refused = True
check_("bad signature refused (fail-closed)", refused)
check_("bad signature audited",
       any(e[0] == "custom.facebook.webhook.rejected_bad_hmac"
           for e in ctx.events))
ctx2 = fb_ctx(tmp, config={},
              secrets={"fb_accounts_json": json.dumps({
                  "main": {"connection_mode": "direct",
                           "access_token": "EAAtok123", "page_id": "100"}})})
mod.CTX = ctx2
try:
    mod.on_ingest(ctx2, {"raw_text": body, "headers": {}, "ip": "1.1.1.1",
                         "json": json.loads(body), "query": {}})
    refused = False
except ValueError:
    refused = True
check_("no app_secret configured -> refused + audited (no unsigned "
       "acceptance)", refused
       and any(e[0] == "custom.facebook.webhook.rejected_no_secret"
               for e in ctx2.events))

print("== facebook-connector: AgentEvent canonicalization ==")
tmp = tempfile.mkdtemp(prefix="fb-canon-")
ctx = fb_ctx(tmp, config={}, secrets={"fb_accounts_json":
                                      json.dumps(ACCOUNTS)})
mod.CTX = ctx
payload = {"object": "page", "entry": [
    {"id": "100", "changes": [{"field": "feed", "value": {
        "item": "comment", "verb": "add", "from": {"id": "u9", "name": "N"},
        "message": "hello", "post_id": "100_1", "id": "c1"}}],
     "messaging": [{"sender": {"id": "u9"}, "recipient": {"id": "100"},
                    "message": {"mid": "m.1", "text": "dm text"}}]}]}
events = mod._agent_event(payload, "main")
types = [e["type"] for e in events]
check_("comment -> comment.created with actor/text/target",
       "comment.created" in types
       and events[0]["actor_id"] == "u9"
       and events[0]["text"] == "hello"
       and events[0]["target_id"] == "100_1")
msg_ev = next(e for e in events if e["type"] == "message.received")
check_("messaging -> message.received with the message id",
       msg_ev["message_id"] == "m.1" and msg_ev["text"] == "dm text")
unknown = mod._agent_event({"object": "page", "entry": [
    {"id": "100", "changes": [{"field": "brand_new_field",
                               "value": {"weird": 1}}]}]}, "main")
check_("unknown field -> type unknown, never crashes",
       unknown[0]["type"] == "unknown"
       and unknown[0]["field"] == "brand_new_field")

print("== facebook-connector: webhook -> task triggering ==")
tmp = tempfile.mkdtemp(prefix="fb-task-")
tasks_json = json.dumps({"comment.created": {
    "agent_id": 7, "task_name": "FB reply patrol",
    "tree": {"act": "log_event", "params": {
        "message": "reply to {{event_actor}}: {{event_text}}"}}}})
ctx = fb_ctx(tmp, config={"webhook_agent_id": ""},
             secrets={"fb_accounts_json": json.dumps(ACCOUNTS),
                      "fb_tasks_json": tasks_json})
mod.CTX = ctx
body = json.dumps({"object": "page", "entry": [
    {"id": "100", "changes": [{"field": "feed", "value": {
        "item": "comment", "verb": "add", "from": {"id": "u42"},
        "message": "price?", "post_id": "100_1", "id": "c2"}}]}]})
sig = "sha256=" + hmac.new(b"sec123", body.encode(),
                           hashlib.sha256).hexdigest()
mod.on_ingest(ctx, {"raw_text": body,
                    "headers": {"x-hub-signature-256": sig},
                    "ip": "1.2.3.4", "json": json.loads(body), "query": {}})
check_("matching event type triggers a REAL kernel task",
       len(ctx.tasks) == 1 and ctx.tasks[0][0] == 7
       and ctx.tasks[0][1] == "FB reply patrol")
tree = ctx.tasks[0][2]
check_("placeholders replaced inside the tree",
       tree["params"]["message"] == "reply to u42: price?", tree["params"])
check_("non-matching event types trigger nothing (message row journaled "
       "only)", all(t[1] != "FB reply patrol" for t in ctx.tasks[1:]))

print("== facebook-connector: fb_accounts + tail ==")
tmp = tempfile.mkdtemp(prefix="fb-acc-")
ctx = fb_ctx(tmp, config={}, secrets={"fb_accounts_json":
                                      json.dumps(ACCOUNTS)})
mod.CTX = ctx
ctx.http_responses = [{"ok": True, "status": 200,
                       "text": json.dumps({"ok": True}), "error": ""}]
ok, detail = mod.action_fb_accounts({}, {})
check_("pool status lists both accounts with bridge health",
       ok and "mode=direct" in detail and "mode=dolphin" in detail
       and "bridge=up" in detail, detail)
check_("tokens never appear in the status",
       "EAAtok123" not in detail and "EAAtok456" not in detail)
ok, detail = mod.action_fb_events_tail({}, {})
check_("events tail reads the journal", ok, detail)


# =========================================================== bridge helpers
print("== bridge: pure helpers (fastapi not required) ==")
spec = importlib.util.spec_from_file_location("fb_bridge_mod", BRIDGE_PATH)
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)
check_("bridge module imports WITHOUT fastapi installed",
       callable(bridge.handshake_answer))
check_("proxy_url builds the plain http form",
       bridge.proxy_url({"type": "http", "host": "1.2.3.4", "port": 8080})
       == "http://1.2.3.4:8080")
check_("proxy_url carries credentials and socks5 scheme",
       bridge.proxy_url({"type": "socks5", "host": "p.io", "port": 1080,
                         "user": "u", "pass": "s e/c"})
       == "socks5://u:s%20e%2Fc@p.io:1080")
check_("proxy_url returns None without host/port",
       bridge.proxy_url({"type": "http"}) is None)
import os  # noqa: E402
os.environ["TARELGO_BRIDGE_VERIFY_TOKEN"] = "vt1"
status, text = bridge.handshake_answer({"hub.mode": "subscribe",
                                        "hub.verify_token": "vt1",
                                        "hub.challenge": "CH123"})
check_("Meta handshake echoes the challenge on a valid token",
       status == 200 and text == "CH123")
status, _ = bridge.handshake_answer({"hub.mode": "subscribe",
                                     "hub.verify_token": "WRONG",
                                     "hub.challenge": "CH"})
check_("wrong verify token -> 403", status == 403)
del os.environ["TARELGO_BRIDGE_VERIFY_TOKEN"]
check_("facebook origins only (page jobs)",
       bridge.origin_allowed("https://www.facebook.com/page")
       and bridge.origin_allowed("https://m.facebook.com/x")
       and not bridge.origin_allowed("https://evil.com")
       and not bridge.origin_allowed(
           "https://facebook.com.evil.example"))
url, body, json_body = bridge.graph_request_shape(
    "GET", "100/feed", "v27.0", {"limit": 5, "__token__": "t"})
check_("GET -> fixed host, query only, dunder keys stripped",
       url.startswith("https://graph.facebook.com/v27.0/100/feed?")
       and "limit=5" in url and "__token__" not in url
       and body is None and json_body is None)
url, body, json_body = bridge.graph_request_shape(
    "POST", "100/feed", "v27.0", {"message": "hi", "__token__": "t"})
check_("POST -> form body, token rides the query string",
       "message=hi" in body and "access_token=t" in url
       and json_body is None)
url, body, json_body = bridge.graph_request_shape(
    "POST", "me/messages", "v27.0",
    {"recipient": "x", "__json__": {"recipient": {"id": "1"}},
     "__token__": "t"})
check_("JSON body -> json payload with query token",
       json_body == {"recipient": {"id": "1"}} and "access_token=t" in url
       and body is None)

sys.exit(finish(state, "test_fb_dolphin_connectors"))
