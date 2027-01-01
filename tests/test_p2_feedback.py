"""Standalone tests — feedback-loop v1.0.0 (the P2 wave).

No kernel required: platform APIs are synthetic (queued ctx.http answers +
a patched urllib seam), the redirector is a REAL localhost HTTP server on an
ephemeral port. Covers the TZ acceptance list:

  - the chain "publication -> clicks -> digest" from three actions;
  - utm_make registers /r/<slug>, the redirector 302s and journals the
    click (masked ip);
  - unknown slug -> 404 + audited; bad link HMAC -> 403 + audited;
    hourly cap -> 429;
  - a DEAD metric source is marked error + audited, the run stays green
    (Patrol never falls); a not-configured source is skipped by name;
  - feedback_digest glues clicks + stats + health into {feedback.text};
  - every emitted event name is declared in the manifest.

Run:  python3 tests/test_p2_feedback.py     (expect ALL GREEN)
"""
import re
import json
import pathlib
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fake_ctx import (FakeCtx, check, finish, load_entry, manifest,  # noqa: E402

                      read_jsonl)

def _api_at_least(v, major=2, minor=0):
    m = re.match(r"^>=\s*(\d+)\.(\d+)", str(v))
    return bool(m) and (int(m.group(1)), int(m.group(2))) >= (major, minor)


state: list = []


def check_(name, cond, detail=""):
    return check(name, cond, detail, state=state)


mod = load_entry("feedback-loop", "feedback-loop-under-test")
SPEC = manifest("feedback-loop")


def make_ctx(cfg=None, secrets=None, http_responses=None):
    base_cfg = {"public_base_url": "https://blog.example.com",
                "redirect_port": "8792", "redirect_path": "r",
                "per_slug_hour_cap": "600",
                "mastodon_base_url": "https://mastodon.example",
                "digest_hours": "24"}
    base_cfg.update(cfg or {})
    base_secrets = {"telegram_bot_token": "tg-test-token"}
    base_secrets.update(secrets or {})
    ctx = FakeCtx("feedback-loop",
                  pathlib.Path(tempfile.mkdtemp(prefix="aia-feedback-test-")),
                  config=base_cfg, secrets=base_secrets)
    if http_responses:
        ctx.http_responses = list(http_responses)
    mod.CTX = ctx  # on_load equivalent (the redirector starts per test)
    return ctx


# ------------------------------------------------------------------ manifest
def test_manifest():
    check_("manifest: actions", [a["name"] for a in SPEC["actions"]] ==
           ["utm_make", "click_stats", "platform_stats", "feedback_digest"])
    check_("manifest: api >=2.0", _api_at_least(SPEC["api"], 2, 0))
    events = SPEC.get("events") or []
    for needed in ("custom.feedback.bad_link_hmac",
                   "custom.feedback.slug_refused",
                   "custom.feedback.source_failed"):
        check_(f"manifest: event declared {needed}", needed in events)
    check_("manifest: fixed metric hosts allowlisted",
           SPEC["permissions"]["network"] == ["api.telegram.org", "dev.to",
                                              "discord.com"])
    secrets = set(SPEC["permissions"]["secrets"])
    check_("manifest: per-source tokens + link hmac secret",
           {"mastodon_token", "devto_api_key", "discord_bot_token",
            "telegram_bot_token", "link_hmac_secret"} <= secrets)
    tips = [c.get("tip") for c in SPEC["permissions"]["config"]]
    check_("manifest: every config key carries a tooltip", all(tips))


# --------------------------------------------------------------- link units
def test_link_units():
    tagged, err = mod.tag_url("https://blog.example/post?utm_source=old",
                              {"utm_source": "aia", "utm_campaign": "launch"})
    check_("tag: re-tagging drops the old utm", "utm_source=old" not in tagged
           and "utm_source=aia" in tagged, tagged)
    tagged, err = mod.tag_url("javascript:alert(1)", {"utm_source": "x"})
    check_("tag: non-http scheme refused", not tagged and err)
    check_("hmac: deterministic per slug",
           mod.link_hmac("s3cret", "r1234abcd") ==
           mod.link_hmac("s3cret", "r1234abcd"))
    check_("hmac: wrong hmac refused",
           not mod.check_link_hmac("s3cret", "r1234abcd", "deadbeef"))
    check_("hmac: feature off accepts everything",
           mod.check_link_hmac("", "r1234abcd", ""))
    check_("privacy: ipv4 masked to two octets",
           mod._mask_ip("203.0.113.77") == "203.0.x.x")
    check_("privacy: ipv6 masked to three hextets",
           mod._mask_ip("2001:db8:1:2:3:4:5:6").startswith("2001:db8:1"))


# ------------------------------------------------- utm_make + the redirector
class Redirector:
    """A fresh redirector on an ephemeral port with the CURRENT config."""

    def __init__(self, port=0):
        server = ThreadingHTTPServer(("127.0.0.1", port), mod._RedirectHandler)
        self.server = server
        self.port = server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def get(self, path):
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}")
            opener = urllib.request.build_opener(_NoRedirect())
            with opener.open(req, timeout=5) as resp:
                return resp.status, resp.headers.get("Location") or ""
        except urllib.error.HTTPError as err:
            return err.code, err.headers.get("Location") or "" ""

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def test_utm_make_and_redirector():
    ctx = make_cfg()
    run_vars = {}
    ok, detail = mod.action_utm_make(
        {"url": "https://blog.example.com/post?utm_source=old",
         "campaign": "launch-2026-03", "slug": "launch-post"}, run_vars)
    check_("utm_make: registered", ok, detail)
    vars_ = run_vars.get("vars", {})
    check_("utm_make: link points at the public base + /r/<slug>",
           vars_.get("feedback.link") ==
           "https://blog.example.com/r/launch-post", vars_.get("feedback.link"))
    check_("utm_make: old utm cleaned",
           "utm_source=old" not in (vars_.get("feedback.target") or ""))
    dup_ok, dup_detail = mod.action_utm_make(
        {"url": "https://blog.example.com/other",
         "campaign": "c2", "slug": "launch-post"}, {})
    check_("utm_make: duplicate slug refused",
           not dup_ok and "already exists" in dup_detail, dup_detail)
    red = Redirector()
    try:
        code, loc = red.get("/r/launch-post")
        check_("redirector: 302 to the tagged target", code == 302 and
               loc.startswith("https://blog.example.com/post?utm_source=aia"),
               f"{code} {loc}")
        rows = read_jsonl(pathlib.Path(ctx.data_path("clicks.jsonl")))
        check_("redirector: click journaled with masked ip",
               len(rows) == 1 and rows[0]["slug"] == "launch-post"
               and rows[0]["ip"] == "127.0.x.x", str(rows))
        code, _ = red.get("/r/unknown-slug")
        check_("redirector: unknown slug -> 404 + audited", code == 404 and
               any(e[0] == "custom.feedback.slug_refused" for e in ctx.events))
        code, _ = red.get("/%2f/etc/passwd")
        check_("redirector: traversal-ish path -> 404", code == 404)
    finally:
        red.close()


def test_hmac_links_and_quota():
    # plugin clamps the cap into 10..100000 (manifest tip); use the floor
    ctx = make_cfg(secrets={"telegram_bot_token": "tg-test-token",
                            "link_hmac_secret": "link-s3cret"},
                   cfg={"per_slug_hour_cap": "10"})
    run_vars = {}
    ok, detail = mod.action_utm_make({"url": "https://blog.example.com/2",
                                      "campaign": "hmac-test",
                                      "slug": "hmac-post"}, run_vars)
    check_("hmac: utm_make adds ?h=", ok and "?h=" in detail, detail)
    link = run_vars.get("vars", {}).get("feedback.link") or ""
    suffix = link.split("?h=")[1]
    red = Redirector()
    try:
        code, _ = red.get("/r/hmac-post")
        check_("hmac: missing hmac -> 403 + audited", code == 403 and
               any(e[0] == "custom.feedback.bad_link_hmac" for e in ctx.events))
        # burn clicks 1..9 (the missing-hmac click never counted)
        for _ in range(9):
            red.get(f"/r/hmac-post?h={suffix}")
        code, _ = red.get(f"/r/hmac-post?h={suffix}")   # click 10: last allowed
        check_("quota: the last allowed click still 302", code == 302)
        code, _ = red.get(f"/r/hmac-post?h={suffix}")   # click 11: over the cap
        check_("quota: over the hourly cap -> 429", code == 429)
        rows = read_jsonl(pathlib.Path(ctx.data_path("clicks.jsonl")))
        check_("quota: excess clicks not counted", len(rows) == 10, str(len(rows)))
    finally:
        red.close()


def make_cfg(**kw):
    return make_ctx(cfg=kw.get("cfg"),
                    secrets=kw.get("secrets"),
                    http_responses=kw.get("http_responses"))


# ------------------------------------------------------------ platform stats
def test_platform_stats_dead_source_survives():
    # telegram getChat fails (HTTP 500) while being the only configured source
    ctx = make_cfg(cfg={"sources_json": json.dumps(
                        {"telegram": {"channel": "@mychannel"}})},
                   http_responses=[{"ok": False, "status": 500, "text": "",
                                    "error": "boom"}])
    run_vars = {}
    ok, detail = mod.action_platform_stats({}, run_vars)
    check_("stats: run stays GREEN with a dead source", ok, detail)
    vars_ = run_vars.get("vars", {})
    rows = vars_.get("feedback.stats") or []
    check_("stats: dead source marked error",
           rows and rows[0]["status"] == "error", str(rows))
    check_("stats: dead source audited",
           any(e[0] == "custom.feedback.source_failed" for e in ctx.events))
    check_("stats: digest line carries the error", "ERROR" in detail)
    # a not-configured source is skipped silently by name
    ctx2 = make_cfg(cfg={"sources_json": json.dumps(
        {"telegram": {"channel": "@c"}, "mastodon": {}})},
        http_responses=[{"ok": True, "status": 200,
                         "text": json.dumps({"ok": True, "result": {
                             "member_count": 4210, "title": "Ch"}})}])
    ok, detail = mod.action_platform_stats({}, {})
    check_("stats: empty mastodon source skipped", ok and "mastodon" not in detail,
           detail)
    check_("stats: telegram members collected", "4210" in detail, detail)


def test_stats_from_real_apis():
    ctx = make_cfg(cfg={"sources_json": json.dumps(
        {"devto": {"articles": ["my-post"]}})},
        secrets={"devto_api_key": "devto-key"})
    ctx.http_responses = [{
        "ok": True, "status": 200,
        "text": json.dumps({"page_views_count": 1832,
                            "positive_reactions_count": 45,
                            "comments_count": 6})}]
    ok, detail = mod.action_platform_stats({}, {})
    check_("stats: dev.to metrics pulled", ok and "page_views=1832" in detail,
           detail)
    check_("stats: rows persisted", len(read_jsonl(
        pathlib.Path(ctx.data_path("stats.jsonl")))) == 1)


# --------------------------------------------------------------- the digest
def test_full_chain_three_actions():
    ctx = make_cfg()
    # 1) publication: register a tracked link (stands in for broadcast refs)
    run_vars = {}
    ok, _ = mod.action_utm_make({"url": "https://blog.example.com/launch",
                                 "campaign": "launch-2026-03",
                                 "slug": "chain-post"}, run_vars)
    check_("chain: step 1 utm_make", ok)
    vars_ = run_vars.get("vars", {})
    red = Redirector()
    try:
        red.get("/r/chain-post")
        red.get("/r/chain-post")
    finally:
        red.close()
    # 2) measurement
    ok, detail = mod.action_click_stats({"hours": 24}, run_vars)
    check_("chain: step 2 click_stats sees the clicks",
           ok and "clicks in the last 24h: 2" in detail, detail)
    # 3) digest
    ok, digest = mod.action_feedback_digest(
        {"refs": "broadcast:bcast-test telegram: task 12"}, {})
    check_("chain: step 3 digest built", ok, digest[:120])
    digest_vars = {}
    mod.action_feedback_digest({"refs": "broadcast:bcast-test"}, digest_vars)
    dv = digest_vars.get("vars", {})
    check_("chain: digest stored in {feedback.text}",
           (dv.get("feedback.text") or "").startswith("## Feedback digest"))
    check_("chain: clicks visible in the digest", "/r/chain-post: 2" in dv.get("feedback.text"),
           dv.get("feedback.text"))
    check_("chain: publication ref section present",
           "broadcast:bcast-test" in dv.get("feedback.text"))
    check_("chain: source health section present",
           "### Source health" in dv.get("feedback.text"))
    digests = read_jsonl(pathlib.Path(ctx.data_path("digests.jsonl")))
    check_("chain: digest journaled", len(digests) == 2 and
           digests[-1]["clicks"] == 2, str(digests))
    last = pathlib.Path(ctx.data_path("last_digest.txt"))
    check_("chain: digest window pinned", last.exists() and
           float(last.read_text().strip()) > time.time() - 60)


if __name__ == "__main__":
    test_manifest()
    test_link_units()
    test_utm_make_and_redirector()
    test_hmac_links_and_quota()
    test_platform_stats_dead_source_survives()
    test_stats_from_real_apis()
    test_full_chain_three_actions()
    sys.exit(finish(state, "feedback-loop P2 suite"))
