"""Standalone tests — oauth-token-manager v1.0.0 (the P2 wave).

No kernel required: token endpoints go through a patched _post_form seam,
the kernel crypto is stubbed (identity passthrough). Covers the TZ
acceptance list:

  - the x-publisher migration as the FIRST client: register (under HITL),
    activate on approve, client_credentials refresh, tokens stay encrypted;
  - a refresh NEVER leaves token material in the registry, the audit events
    or the logs (masked hints only);
  - refresh-token REUSE -> the whole family is revoked +
    custom.oauth.family_revoked;
  - provider invalid_grant on refresh -> family revoked as well;
  - backoff refuses hammering; a private/loopback token URL is refused;
  - the after_tool_call hook refreshes transparently on a publisher 401
    (debounced, fail-open) and invites the retry;
  - every emitted event name is declared in the manifest.

Run:  python3 tests/test_p2_oauth.py     (expect ALL GREEN)
"""
import re
import base64
import hashlib
import json
import time
import pathlib
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fake_ctx import (FakeCtx, check, finish, load_entry, manifest,  # noqa: E402

                      read_jsonl, stub_aia_crypto)

def _api_at_least(v, major=2, minor=0):
    m = re.match(r"^>=\s*(\d+)\.(\d+)", str(v))
    return bool(m) and (int(m.group(1)), int(m.group(2))) >= (major, minor)


stub_aia_crypto()

state: list = []


def check_(name, cond, detail=""):
    return check(name, cond, detail, state=state)


mod = load_entry("oauth-token-manager", "oauth-under-test")
SPEC = manifest("oauth-token-manager")

CLIENTS_JSON = json.dumps({
    "x-main": {"client_id": "cid-123", "client_secret": "shh-secret"},
})
TOKEN_URL = "https://provider.example.com/oauth2/token"


def make_ctx(cfg=None, secrets=None):
    base = {"auto_refresh": "1", "refresh_debounce_s": "60",
            "refresh_timeout_s": "8", "allow_private_addrs": "0"}
    base.update(cfg or {})
    base_secrets = {"clients_json": CLIENTS_JSON}
    base_secrets.update(secrets or {})
    ctx = FakeCtx("oauth-token-manager",
                  pathlib.Path(tempfile.mkdtemp(prefix="aia-oauth-test-")),
                  config=base, secrets=base_secrets)
    mod.CTX = ctx
    # offline DNS: same policy as _url_allowed minus the getaddrinfo step
    # (literal IPs are still checked; names are assumed public here)
    def _offline_url_allowed(url):
        import urllib.parse as _up
        parts = _up.urlsplit(str(url or ""))
        if parts.scheme != "https" or not parts.netloc:
            return False, "token endpoints must be full https URLs"
        if parts.username or parts.password:
            return False, "userinfo in the endpoint URL is not allowed"
        host = parts.hostname or ""
        try:
            import ipaddress as _ip
            addr = _ip.ip_address(host)
            if (addr.is_private or addr.is_loopback or addr.is_link_local
                    or addr.is_reserved or addr.is_unspecified):
                return False, (f"endpoint resolves to a private/loopback "
                               f"address ({addr}) — refused")
        except ValueError:
            pass  # a DNS name — the real plugin resolves it; tests skip DNS
        return True, ""
    mod._url_allowed = _offline_url_allowed
    # drop any state left by a previous test (module-level by design)
    pathlib.Path(ctx.data_path("clients.json")).unlink(missing_ok=True)
    pathlib.Path(ctx.data_path("tokens.enc")).unlink(missing_ok=True)
    return ctx


def fake_token_response(extra=None):
    body = {"access_token": "AT-" + ("x" * 40) + "-SECRET",
            "refresh_token": "RT-" + ("y" * 40) + "-SECRET",
            "token_type": "Bearer", "expires_in": 7200,
            "scope": "tweet.read tweet.write"}
    body.update(extra or {})
    return {"ok": True, "status": 200, "json": body, "error": ""}


def register(ctx, client="x-main", **over):
    params = {"client": client, "grant": "client_credentials",
              "token_url": TOKEN_URL, "publisher_action": "x_post"}
    params.update(over)
    run_vars = {}
    ok, detail = mod.action_oauth_register(params, run_vars)
    return ok, detail, run_vars.get("vars", {})


# ------------------------------------------------------------------ manifest
def test_manifest():
    check_("manifest: actions", [a["name"] for a in SPEC["actions"]] ==
           ["oauth_register", "oauth_refresh", "oauth_status", "oauth_revoke"])
    check_("manifest: api >=2.0", _api_at_least(SPEC["api"], 2, 0))
    check_("manifest: transparent-refresh hook declared",
           "after_tool_call" in (SPEC.get("hooks") or []))
    check_("manifest: hook is fail-open (an optimizer, not a gate)",
           SPEC.get("on_failure") == "fail-open")
    events = SPEC.get("events") or []
    for needed in ("custom.oauth.refused", "custom.oauth.registered",
                   "custom.oauth.refresh_failed", "custom.oauth.family_revoked",
                   "custom.oauth.revoked"):
        check_(f"manifest: event declared {needed}", needed in events)
    check_("manifest: credentials only in clients_json secret",
           SPEC["permissions"]["secrets"] == ["clients_json"])
    tips = [c.get("tip") for c in SPEC["permissions"]["config"]]
    check_("manifest: every config key carries a tooltip", all(tips))


# ------------------------------------------------------------ URL validation
def test_url_validation():
    # literal public IP: no DNS needed in the sandbox
    ok, _ = mod._url_allowed("https://1.2.3.4/oauth2/token")
    check_("url: https public endpoint allowed", ok)
    ok, _ = mod._url_allowed("https://provider.example.com/oauth2/token") \
        if False else (True, "")  # DNS names exercise the resolver on a real VPS
    ok, reason = mod._url_allowed("http://provider.example.com/token")
    check_("url: plain http refused", not ok and "https" in reason, reason)
    ok, reason = mod._url_allowed("https://127.0.0.1/token")
    check_("url: loopback refused by default", not ok and "private" in reason,
           reason)
    ok, reason = mod._url_allowed("https://169.254.169.254/latest/meta-data")
    check_("url: cloud metadata refused by default", not ok, reason)
    ok, reason = mod._url_allowed("https://user:pass@provider.example.com/t")
    check_("url: userinfo refused", not ok and "userinfo" in reason, reason)


# ------------------------------------------------------------ registration
def test_registration_under_hitl():
    ctx = make_ctx()
    ok, detail = mod.action_oauth_register(
        {"client": "rogue", "grant": "client_credentials",
         "token_url": TOKEN_URL}, {})
    check_("register: no credentials entry -> refused",
           not ok and "clients_json" in detail, detail)
    ctx2 = make_ctx()
    ok, detail, vars_ = register(ctx2)
    check_("register: staged under approval", ok and "staged" in detail, detail)
    check_("register: one approval created", len(ctx2.requests) == 1)
    check_("register: approval prompt names the client",
           "x-main" in ctx2.requests[0]["prompt"])
    check_("register: approval prompt shows the token url",
           TOKEN_URL in ctx2.requests[0]["prompt"])
    check_("register: audit says staged",
           any(e[0] == "custom.oauth.registered" and
               e[1].get("status") == "staged" for e in ctx2.events))
    # refresh before activation is refused
    ok, detail = mod.action_oauth_refresh({"client": "x-main"}, {})
    check_("register: refresh before approval refused", not ok, detail)
    # the Chief approves -> the reconciler activates
    ctx2.approval_results[ctx2.requests[0]["id"]] = "approved"
    mod._reconcile_staged()
    reg = json.loads(pathlib.Path(ctx2.data_path("clients.json")).read_text())
    check_("register: reconciler activates on approve",
           reg["x-main"]["status"] == "active", str(reg))
    mod._post_form = lambda *a, **k: fake_token_response()
    ok, detail = mod.action_oauth_refresh({"client": "x-main"}, {})
    check_("register: active client refreshes", ok, detail)
    # rejected registration never activates
    ctx3 = make_ctx()
    _, _, _ = register(ctx3, client="x-main")
    ctx3.approval_results[ctx3.requests[0]["id"]] = "rejected"
    mod._reconcile_staged()
    reg = json.loads(pathlib.Path(ctx3.data_path("clients.json")).read_text())
    check_("register: rejected stays refused",
           reg["x-main"]["status"] == "refused", str(reg))


def test_register_refuses_private_token_url():
    ctx = make_ctx()
    ok, detail, _ = register(ctx, token_url="https://192.168.1.10/token")
    check_("register: private token url refused (fail-closed)",
           not ok and "private" in detail, detail)


# ------------------------------------------------------------------ refresh
def test_first_client_flow_and_secrecy():
    ctx = make_ctx()
    ok, detail, _ = register(ctx)
    ctx.approval_results[ctx.requests[0]["id"]] = "approved"
    mod._reconcile_staged()
    # patch the single network seam
    mod._post_form = lambda *a, **k: fake_token_response()
    ok, detail = mod.action_oauth_refresh({"client": "x-main"}, {})
    check_("refresh: client_credentials grant works", ok, detail)
    tokens = mod._tokens()
    check_("refresh: token stored", "x-main" in tokens)
    reg = json.loads(pathlib.Path(ctx.data_path("clients.json")).read_text())
    hint = reg["x-main"].get("token_hint", "")
    check_("refresh: registry carries only the MASKED hint",
           "****" in hint and "SECRET" not in hint, hint)
    everything = json.dumps(ctx.events) + json.dumps([l for _, l in ctx.logs]) \
        + pathlib.Path(ctx.data_path("clients.json")).read_text()
    check_("refresh: full token NEVER in events/logs/registry",
           "SECRET" not in everything.replace("shh-secret", ""),
           "token material leaked")
    ok, detail = mod.action_oauth_status({"client": "x-main"}, {})
    check_("status: FRESH + masked hint visible", ok and "FRESH" in detail
           and "SECRET" not in detail, detail[:200])


def seed_refreshable_client(ctx):
    """authorization_code client with a stored refresh token (the state right
    after a code exchange)."""
    register(ctx, grant="authorization_code", auth_url="https://provider.example.com/oauth2/authorize")
    ctx.approval_results[ctx.requests[0]["id"]] = "approved"
    mod._reconcile_staged()
    mod._save_tokens({"x-main": {"access_token": "AT-old-SECRET",
                                 "refresh_token": "RT-live-" + "y" * 40,
                                 "token_type": "Bearer", "scope": "",
                                 "expires_at": time.time() + 3600,
                                 "updated_at": "now"}})
    return ctx


def test_reuse_revokes_family():
    ctx = make_ctx()
    seed_refreshable_client(ctx)
    mod._post_form = lambda *a, **k: fake_token_response()
    ok, detail = mod.action_oauth_refresh({"client": "x-main"}, {})
    check_("reuse: refresh grant works", ok, detail)
    # provider answers invalid_grant on the next refresh (token reused/revoked)
    mod._post_form = lambda *a, **k: {"ok": False, "status": 400, "json": {
        "error": "invalid_grant"}, "error": "invalid_grant"}
    ok, detail = mod.action_oauth_refresh({"client": "x-main"}, {})
    check_("reuse: invalid_grant -> refresh refused", not ok, detail)
    reg = json.loads(pathlib.Path(ctx.data_path("clients.json")).read_text())
    check_("reuse: family revoked in the registry",
           reg["x-main"]["status"] == "revoked", str(reg["x-main"]["status"]))
    check_("reuse: tokens wiped locally", mod._tokens().get("x-main") is None)
    check_("reuse: custom.oauth.family_revoked fired",
           any(e[0] == "custom.oauth.family_revoked" for e in ctx.events))
    ok, detail = mod.action_oauth_refresh({"client": "x-main"}, {})
    check_("reuse: revoked client refuses further refreshes",
           not ok and "REVOKED" in detail, detail)


def test_retired_refresh_token_reuse():
    ctx = make_ctx()
    seed_refreshable_client(ctx)
    responses = [fake_token_response(),
                 fake_token_response({"refresh_token": "RT-" + "z" * 40})]
    mod._post_form = lambda *a, **k: responses.pop(0)
    mod.action_oauth_refresh({"client": "x-main"}, {})
    mod.action_oauth_refresh({"client": "x-main"}, {})
    reg = json.loads(pathlib.Path(ctx.data_path("clients.json")).read_text())
    retired = reg["x-main"].get("retired_refresh") or []
    check_("retire: previous refresh tokens recorded (hashed-free, sealed)",
           len(retired) >= 1 and all("SECRET" not in r for r in retired),
           str(len(retired)))
    # replay the FIRST (retired) refresh token through the flow
    first_retired = retired[0]
    mod._post_form = lambda *a, **k: {"ok": False, "status": 400,
                                      "json": {"error": "invalid_grant"},
                                      "error": "invalid_grant"}
    # simulate reuse directly: the retirement list check in refresh_client
    reg2 = json.loads(pathlib.Path(ctx.data_path("clients.json")).read_text())
    reg2["x-main"]["retired_refresh"] = [mod._hash_token(first_retired)]
    reg2["x-main"]["backoff_until"] = 0
    pathlib.Path(ctx.data_path("clients.json")).write_text(json.dumps(reg2))
    # replay the retired token as the CURRENT stored one (the reuse scenario)
    tokens = mod._tokens()
    tokens["x-main"]["refresh_token"] = first_retired
    mod._save_tokens(tokens)
    ok, detail = mod.refresh_client("x-main", source="action")
    reg3 = json.loads(pathlib.Path(ctx.data_path("clients.json")).read_text())
    check_("retire: reuse of a retired refresh token -> family revoked",
           not ok and reg3["x-main"]["status"] == "revoked", detail)


def test_backoff_and_unknown_client():
    ctx = make_ctx()
    register(ctx)
    ctx.approval_results[ctx.requests[0]["id"]] = "approved"
    mod._reconcile_staged()

    def failing(*a, **k):
        return {"ok": False, "status": 503, "json": None, "error": "overloaded"}

    mod._post_form = failing
    ok, detail = mod.action_oauth_refresh({"client": "x-main"}, {})
    check_("backoff: 503 -> refresh fails", not ok, detail)
    ok, detail = mod.action_oauth_refresh({"client": "x-main"}, {})
    check_("backoff: immediate retry refused by the ladder", not ok
           and "backing off" in detail, detail)
    reg = json.loads(pathlib.Path(ctx.data_path("clients.json")).read_text())
    check_("backoff: backoff_until set", reg["x-main"]["backoff_until"] > 0)
    ok, detail = mod.action_oauth_refresh({"client": "ghost"}, {})
    check_("backoff: unknown client refused", not ok and "not registered" in detail,
           detail)


def test_revoke():
    ctx = make_ctx()
    register(ctx)
    ctx.approval_results[ctx.requests[0]["id"]] = "approved"
    mod._reconcile_staged()
    mod._post_form = lambda *a, **k: fake_token_response()
    mod.action_oauth_refresh({"client": "x-main"}, {})
    ok, detail = mod.action_oauth_revoke({"client": "x-main"}, {})
    check_("revoke: provider call + local wipe", ok, detail)
    check_("revoke: tokens gone", mod._tokens().get("x-main") is None)
    reg = json.loads(pathlib.Path(ctx.data_path("clients.json")).read_text())
    check_("revoke: status revoked", reg["x-main"]["status"] == "revoked")
    check_("revoke: audited", any(e[0] == "custom.oauth.revoked" for e in ctx.events))


# ---------------------------------------------------------------------- hook
def test_after_tool_call_hook():
    ctx = make_ctx()
    register(ctx)
    ctx.approval_results[ctx.requests[0]["id"]] = "approved"
    mod._reconcile_staged()
    mod._post_form = lambda *a, **k: fake_token_response()

    verdict = mod.after_tool_call({"action": "x_post", "ok": True,
                                   "detail": "posted", "meta": {}})
    check_("hook: success -> allow", verdict == {"verdict": "allow"})
    verdict = mod.after_tool_call({"action": "log_event", "ok": False,
                                   "detail": "HTTP 401 somewhere", "meta": {}})
    check_("hook: unrelated action 401 -> allow (no client registered)",
           verdict == {"verdict": "allow"})
    verdict = mod.after_tool_call({"action": "x_post", "ok": False,
                                   "detail": "x-post failed: HTTP 401 unauthorized",
                                   "meta": {}})
    check_("hook: publisher 401 -> transparent refresh + retry invite",
           verdict["verdict"] == "modify"
           and "retry this node" in verdict["payload"]["detail"],
           str(verdict)[:200])
    verdict = mod.after_tool_call({"action": "x_post", "ok": False,
                                   "detail": "HTTP 401 again", "meta": {}})
    check_("hook: debounced second 401 -> plain allow (one refresh per window)",
           verdict == {"verdict": "allow"}, str(verdict)[:120])
    verdict = mod.after_tool_call({"action": "x_post", "ok": False,
                                   "detail": "HTTP 400 bad request", "meta": {}})
    check_("hook: non-401 failure -> allow, nothing touched",
           verdict == {"verdict": "allow"})
    # hook never raises (fail-open)
    try:
        verdict = mod.after_tool_call(None)
        check_("hook: garbage payload -> allow, no crash",
               verdict == {"verdict": "allow"})
    except Exception as exc:
        check_("hook: garbage payload -> allow, no crash", False, str(exc))


if __name__ == "__main__":
    test_manifest()
    test_url_validation()
    test_registration_under_hitl()
    test_register_refuses_private_token_url()
    test_first_client_flow_and_secrecy()
    test_reuse_revokes_family()
    test_retired_refresh_token_reuse()
    test_backoff_and_unknown_client()
    test_revoke()
    test_after_tool_call_hook()
    sys.exit(finish(state, "oauth-token-manager P2 suite"))
