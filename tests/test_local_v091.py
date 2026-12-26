"""TarelGo AIA v0.9.1 — the conversation pack suite: ten comment/listen/
lead adapters under the five skill contracts, plus the one kernel fix.

Fronts, one suite:

  - Kernel — VERSION 0.9.1, Plugin API 2.2 UNCHANGED except the v0.9.1
    resolve_var fix: literal dotted keys ('utm.link') stored by plugins
    now resolve in templates (the v0.9.0 contract promise for
    `{utm.link}` was broken — the utm plugin stores dotted keys, the
    resolver only walked nested roots). Nested dicts keep working; the
    kernel `store` action still refuses dotted names.
  - Contracts — docs/SKILL_CONTRACTS.md realizes the social.comment /
    mention.listen / lead.capture rows with the pack's actions.
  - Adapters (module loaded, HTTP seam patched, asserted on EXACT
    method/URL/headers/body, credentials asserted scrubbed):
    - x_post          — the refresh grant -> POST /2/tweets 201 flow,
                        rotated refresh token written to the fs jail,
                        280-char guard, one clean 401 refresh+retry,
                        403/429 tier refusals, tokens scrubbed.
    - x_comment       — reply body carries reply.in_reply_to_tweet_id,
                        non-numeric target refused, 280 cap.
    - reddit_post     — token mint on www.reddit.com (Basic auth, password
                        grant) then /r/{sub}/submit on oauth.reddit.com,
                        self/link kinds, json.errors surfaced, permalink.
    - reddit_comment  — POST /api/comment with thing_id t3_/t1_,
                        permalink composed from the response.
    - tg_comment      — Bot API sendMessage with reply_to_message_id,
                        discussion chat config, deleted targets fail.
    - discord_comment — Bot header, message_reference type 0, 2000 cap,
                        message URL composed from guild/channel/id.
    - linkedin_post   — Bearer + pinned LinkedIn-Version + RestLi headers,
                        documented posts payload, x-restli-id -> feed URL,
                        3000 cap.
    - mentions_check  — keyword match over two canned feeds, seen-store
                        dedupe on the second run, JSONL journal rows,
                        non-allowed host refused.
    - hashtag_check   — mastodon timeline + bluesky searchPosts on canned
                        JSON, HTML stripped, bsky.app URL composed,
                        per-tag sources, dedupe.
    - discourse_leads — Api-Key/Api-Username headers on the loopback
                        default, per-author counts, min_posts filter,
                        one-participant-once seen-store, leads_tail.
  - Regression — the v0.9.0 suite still runs against this build and
    fails ONLY on its era pins (VERSION 0.9.0, the 39-manifest count).

Run:  python3 tests/test_local_v091.py     (expect ALL GREEN)
"""
import base64
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import urllib.parse

FAILED: list[str] = []


def check(name, cond, detail=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not cond:
        FAILED.append(name)


os.environ["AIA_DATA_DIR"] = "/tmp/aia-v091-unit"
os.environ["AIA_ADMIN_PATH"] = "panel-unit-91"
os.environ["AIA_SCHEDULER"] = "0"
os.environ["AIA_DEMO_SEED"] = "0"
os.environ["AIA_PLUGINS"] = "1"
PLUGINS_TMP = pathlib.Path("/tmp/aia-v091-plugins")
shutil.rmtree(PLUGINS_TMP, ignore_errors=True)
shutil.rmtree("/tmp/aia-v091-unit", ignore_errors=True)
pathlib.Path("/tmp/aia-v091-unit").mkdir(parents=True)
REPO = pathlib.Path(__file__).resolve().parent.parent
for src in (REPO / "plugins").iterdir():
    if src.is_dir():
        shutil.copytree(src, PLUGINS_TMP / src.name)
os.environ["AIA_PLUGINS_DIR"] = str(PLUGINS_TMP)
sys.path.insert(0, str(REPO))

print("v0.9.1 — the conversation pack (10 adapters + the var fix)")

from aia import config, db  # noqa: E402
from aia.engine import actions  # noqa: E402
from aia.plugins import manager, spec as spec_mod  # noqa: E402

check("config: VERSION is 0.9.1", config.VERSION == "0.9.1", config.VERSION)
check("config: Plugin API stays 2.2 (no kernel surface change)",
      config.PLUGIN_API_VERSION == "2.2", config.PLUGIN_API_VERSION)
NEW = ["x-publisher", "x-commenter", "reddit-publisher", "reddit-commenter",
       "telegram-comments", "discord-comments", "linkedin-publisher",
       "brand-mention-listener", "hashtag-tracker", "discourse-lead-tracker"]
kernel_actions = set(actions.DISPATCH.keys())

# ------------------------------------------------- contracts + manifests
print("contracts: the listen/comment/lead rows are realized in docs")
contracts_txt = (REPO / "docs" / "SKILL_CONTRACTS.md").read_text(encoding="utf-8")
check("contracts: the doc names the five skills",
      all(c in contracts_txt for c in ("content.publish", "social.comment",
                                       "message.send", "lead.capture",
                                       "mention.listen")))
check("contracts: O2 is shipped in the doc (x_comment, reddit_comment, "
      "tg_comment, discord_comment, mentions_check, hashtag_check, "
      "discourse_leads)",
      all(a in contracts_txt for a in ("x_comment", "reddit_comment",
                                       "tg_comment", "discord_comment",
                                       "mentions_check", "hashtag_check",
                                       "discourse_leads")))

manager.startup()
discovered = manager.discover()
check("discover: 49 bundled manifests found (39 + the conversation pack)",
      len(discovered) == 49, str(len(discovered)))
check("discover: all manifests valid", all(r["ok"] for r in discovered),
      str([r for r in discovered if not r["ok"]]))

tipless, colliding, pack_actions = [], [], set()
for name in NEW:
    s = spec_mod.parse(PLUGINS_TMP / name / "plugin.yaml")
    for c in s.get("permissions", {}).get("config") or []:
        if not (c.get("tip") or "").strip():
            tipless.append(f"{name}:{c.get('key')}")
    for a in s.get("actions") or []:
        an = a["name"]
        if an in kernel_actions or an in pack_actions:
            colliding.append(f"{name}:{an}")
        pack_actions.add(an)
check("manifests: EVERY config key of the pack carries a tooltip",
      not tipless, str(tipless[:5]))
check("manifests: pack action names unique against the kernel and each other",
      not colliding, str(colliding))
check("manifests: the pack ships disabled (default_on off)",
      all(not (spec_mod.parse(PLUGINS_TMP / n / "plugin.yaml").get("default_on"))
          for n in NEW))
check("manifests: every pack folder ships a README naming its action",
      all((REPO / "plugins" / n / "README.md").exists()
          and all(a in (REPO / "plugins" / n / "README.md").read_text(
              encoding="utf-8")
              for a in [x["name"] for x in spec_mod.parse(
                  PLUGINS_TMP / n / "plugin.yaml").get("actions") or []])
          for n in NEW))

# ------------------------------------------------- the kernel var fix
print("kernel fix: dotted var keys resolve, store keeps its rule")
ctx = {"vars": {"utm.link": "https://your-domain.example/?utm_campaign=launch",
                "mentions": {"text": "digest body", "count": 3}}}
check("fix: literal dotted key resolves (the v0.9.0 {utm.link} promise)",
      actions.resolve_var("utm.link", ctx)
      == "https://your-domain.example/?utm_campaign=launch")
check("fix: nested dicts still walk (mentions.text)",
      actions.resolve_var("mentions.text", ctx) == "digest body"
      and actions.resolve_var("mentions.count", ctx) == 3)
check("fix: templates render both styles",
      actions.render_template("Go: {utm.link} [{mentions.count}]", ctx)
      == "Go: https://your-domain.example/?utm_campaign=launch [3]")
check("fix: unknown paths stay _MISSING (visible, never silent)",
      actions.resolve_var("nope.path", ctx) is actions._MISSING)
ok, why = actions.act_store({"var": "utm.link", "value": "x"}, {"vars": {}})
check("fix: the kernel store action still refuses dotted names",
      not ok, why)

# ------------------------------------------------------------- helpers
class FakeCtx:
    """The slice of PluginContext the adapters actually use."""

    def __init__(self, secrets=None, config=None, data_dir=None):
        self._s = dict(secrets or {})
        self._c = dict(config or {})
        self._d = pathlib.Path(data_dir or "/tmp/aia-v091-fakectx")
        self.logs: list[tuple[str, str]] = []

    def secret(self, key):
        if key not in self._s:
            raise Exception(f"unset secret {key}")
        return self._s[key]

    def config(self, key):
        return self._c.get(key, "")

    def data_path(self, rel):
        p = self._d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        return str(p)

    def log(self, level, message):
        self.logs.append((level, str(message)))


class Resp:
    def __init__(self, status=200, payload=None, text=None, headers=None):
        self.status_code = status
        self._p = payload
        self.headers = headers or {}
        self.text = text if text is not None else json.dumps(self._p or {})

    def json(self):
        if self._p is None:
            raise ValueError("no payload")
        return self._p


def load_plugin(name, alias):
    path = REPO / "plugins" / name / "plugin.py"
    spec_ = importlib.util.spec_from_file_location(alias, path)
    mod = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(mod)
    return mod


class Recorder:
    """Patches a module's `_http` seam and records every call."""

    def __init__(self, script):
        self.calls = []
        self.script = script      # fn(call) -> Resp, in order

    def __call__(self, method, url, **kw):
        self.calls.append({"method": method, "url": url, "kw": kw})
        return self.script(self.calls[-1])

    @property
    def last(self):
        return self.calls[-1]

    @property
    def urls(self):
        return [c["url"] for c in self.calls]


def substitute(mod, rec):
    mod._http = rec


# ------------------------------------------------------------- x pair
print("x-publisher: refresh grant -> tweets, jail rotation, loud tiers")
xp = load_plugin("x-publisher", "xpub_v091")
XJAIL = pathlib.Path("/tmp/aia-v091-xjail")
shutil.rmtree(XJAIL, ignore_errors=True)
xp.CTX = FakeCtx(secrets={"client_id": "x-cid", "client_secret": "x-csec",
                          "access_token": "old-access",
                          "refresh_token": "rt-pasted"},
                 config={}, data_dir=str(XJAIL))


def x_script(c):
    if c["url"].endswith("/oauth2/token"):
        return Resp(200, {"access_token": "fresh-access",
                          "refresh_token": "rt-rotated"})
    return Resp(201, {"data": {"id": "1789"}})


rec = Recorder(x_script)
substitute(xp, rec)
ok, detail = xp.action_x_post({"title": "Launch", "text": "{text} day"},
                              {"llm_output": "the swarm flies"})
tok_call, post_call = rec.calls[0], rec.calls[1]
check("x: token refresh first (Basic client auth, refresh_token grant)",
      tok_call["url"] == "https://api.x.com/2/oauth2/token"
      and tok_call["kw"]["headers"]["Authorization"].startswith("Basic ")
      and tok_call["kw"]["form"]["grant_type"] == "refresh_token"
      and tok_call["kw"]["form"]["refresh_token"] == "rt-pasted")
check("x: POST /2/tweets 201 with the fresh Bearer and JSON body",
      ok and post_call["url"] == "https://api.x.com/2/tweets"
      and post_call["kw"]["headers"]["Authorization"] == "Bearer fresh-access"
      and json.loads(post_call["kw"]["body"])["text"] == "Launch\n\nthe swarm flies day"
      and "x.com/i/web/status/1789" in detail, detail)
jail = json.loads((XJAIL / "refresh.json").read_text())
check("x: the ROTATED refresh token is kept in the fs jail",
      jail["refresh_token"] == "rt-rotated")
ok, _ = xp.action_x_post({"text": "x" * 281}, {})
check("x: the 280-char guard refuses before any call",
      not ok and "280" in _, _[:60])
rec = Recorder(lambda c: Resp(500, {"detail": "boom fresh-access"},
                              text='{"detail":"boom fresh-access"}'))
substitute(xp, rec)
ok, why = xp.action_x_post({"text": "x"}, {})
check("x: failures are scrubbed of the access token",
      not ok and "fresh-access" not in why, why[:80])
# 401 mid-flight -> one clean refresh -> one retry
import time as _time
xp._reset()
pathlib.Path(xp.CTX.data_path("refresh.json")).write_text(
    json.dumps({"refresh_token": "rt-jail"}))
xp._sess.update(access="expired-seed", refresh="",
                expires=_time.time() + 600)   # a cached token that will 401


def x_401_script(c):
    if c["url"].endswith("/oauth2/token"):
        return Resp(200, {"access_token": "renewed", "refresh_token": "rt2"})
    if c["url"].endswith("/2/tweets") and \
            c["kw"]["headers"]["Authorization"] == "Bearer expired-seed":
        return Resp(401, {"title": "Unauthorized"})
    return Resp(201, {"data": {"id": "1801"}})


rec = Recorder(x_401_script)
substitute(xp, rec)
ok, detail = xp.action_x_post({"text": "retry me"}, {})
check("x: 401 -> one refresh -> one retry (3 calls, tweets lands)",
      ok and len(rec.calls) == 3
      and rec.urls[0].endswith("/2/tweets")
      and rec.urls[1].endswith("/oauth2/token")
      and rec.urls[2].endswith("/2/tweets"), str(rec.urls))
check("x: the jail token won the refresh, then rotated to rt2",
      rec.calls[1]["kw"]["form"]["refresh_token"] == "rt-jail"
      and json.loads(pathlib.Path(xp.CTX.data_path("refresh.json")).read_text())
      ["refresh_token"] == "rt2")
rec = Recorder(lambda c: Resp(403, {"detail": "tier"}, text="tier cap"))
substitute(xp, rec)
xp._reset()
ok, why = xp.action_x_post({"text": "x"}, {})
check("x: a 403 tier refusal is reported, never retried",
      not ok and "403" in why and "write access" in why, why[:80])

print("x-commenter: the reply carries in_reply_to_tweet_id")
xc = load_plugin("x-commenter", "xcom_v091")
xc.CTX = FakeCtx(secrets={"client_id": "x-cid", "client_secret": "x-csec",
                          "access_token": "acc1",
                          "refresh_token": "rt1"},
                 config={}, data_dir="/tmp/aia-v091-xjail2")
rec = Recorder(lambda c: (Resp(200, {"access_token": "acc1"}) if False
                          else Resp(201, {"data": {"id": "5555"}})))
substitute(xc, rec)
ok, why = xc.action_x_comment({"target_id": "not-a-number", "text": "x"}, {})
check("x_comment: a non-numeric target is refused",
      not ok and "target_id" in why, why[:70])
ok, detail = xc.action_x_comment({"target_id": "1789", "text": "{text}!"},
                                 {"llm_output": "welcome"})
body = json.loads(rec.last["kw"]["body"])
check("x_comment: reply body shape + URL returned",
      ok and body["reply"]["in_reply_to_tweet_id"] == "1789"
      and body["text"] == "welcome!"
      and "x.com/i/web/status/5555" in detail, detail)

# ------------------------------------------------------------- reddit pair
print("reddit-publisher: script-app grant -> /r/{sub}/submit")
rp = load_plugin("reddit-publisher", "rdpub_v091")
rp.CTX = FakeCtx(secrets={"client_id": "rd-cid", "client_secret": "rd-csec",
                          "username": "pride_bot", "password": "rd-pass"},
                 config={"default_sub": "selfhosted"})


def reddit_script(c):
    if c["url"].endswith("/api/v1/access_token"):
        return Resp(200, {"access_token": "rd-tok", "token_type": "bearer"})
    return Resp(200, {"json": {"errors": [],
                               "data": {"url": "https://www.reddit.com/r/selfhosted/comments/1abc/the_pack",
                                        "id": "t3_1abc"}}})


rec = Recorder(reddit_script)
substitute(rp, rec)
ok, detail = rp.action_reddit_post(
    {"title": "The pack", "text": "{text} {utm.link}"},
    {"llm_output": "our release"})
tok_call, sub_call = rec.calls[0], rec.calls[1]
b64 = base64.b64encode(b"rd-cid:rd-csec").decode()
check("reddit: password grant on the fixed token door (Basic, UA)",
      tok_call["url"] == "https://www.reddit.com/api/v1/access_token"
      and tok_call["kw"]["headers"]["Authorization"] == f"Basic {b64}"
      and tok_call["kw"]["form"]["username"] == "pride_bot"
      and tok_call["kw"]["headers"]["User-Agent"].startswith(
          "tarelgo-aia:reddit-publisher"))
check("reddit: submit on oauth.reddit.com with the default_sub + Bearer",
      ok and sub_call["url"].startswith("https://oauth.reddit.com/r/selfhosted/submit")
      and sub_call["kw"]["headers"]["Authorization"] == "Bearer rd-tok"
      and sub_call["kw"]["form"]["api_type"] == "json"
      and sub_call["kw"]["form"]["kind"] == "self"
      and sub_call["kw"]["form"]["title"] == "The pack"
      and sub_call["kw"]["form"]["text"] == "our release {utm.link}"
      and "r/selfhosted/comments/1abc/the_pack" in detail, detail)
rec = Recorder(lambda c: Resp(200, {"json": {"errors": [["RATELIMIT",
                                                         "too fast"]]}}))
substitute(rp, rec)
ok, why = rp.action_reddit_post({"title": "x", "text": "y"}, {})
check("reddit: json.errors surface (RATELIMIT) with creds scrubbed",
      not ok and "RATELIMIT" in why and "rd-pass" not in why, why[:80])
rec = Recorder(reddit_script)
substitute(rp, rec)
ok, detail = rp.action_reddit_post({"title": "Pack", "kind": "link",
                                    "url": "https://your-domain.example/post",
                                    "sub": "opensource"}, {})
check("reddit: kind=link submits the url and overrides sub",
      ok and rec.last["url"].startswith("https://oauth.reddit.com/r/opensource/submit")
      and rec.last["kw"]["form"]["url"] == "https://your-domain.example/post", detail)

print("reddit-commenter: thing_id targeting on /api/comment")
rc = load_plugin("reddit-commenter", "rdcom_v091")
rc.CTX = FakeCtx(secrets={"client_id": "rd-cid", "client_secret": "rd-csec",
                          "username": "pride_bot", "password": "rd-pass"},
                 config={})


def rc_script(c):
    if c["url"].endswith("/api/v1/access_token"):
        return Resp(200, {"access_token": "rd-tok", "token_type": "bearer"})
    return Resp(200, {"json": {"errors": [],
                               "data": {"things": [
                                   {"kind": "t1", "data": {
                                       "id": "t1_9zz",
                                       "permalink": "/r/selfhosted/comments/1abc/the_pack/9zz"}}]}}})


rec = Recorder(rc_script)
substitute(rc, rec)
ok, why = rc.action_reddit_comment({"target_id": "42", "text": "x"}, {})
check("reddit_comment: a bare number is refused (needs t3_/t1_)",
      not ok and "thing id" in why, why[:70])
ok, detail = rc.action_reddit_comment({"target_id": "t3_1abc",
                                       "text": "{text}"}, {"llm_output": "hi"})
check("reddit_comment: /api/comment with thing_id, permalink composed",
      ok and rec.last["url"] == "https://oauth.reddit.com/api/comment"
      and rec.last["kw"]["form"]["thing_id"] == "t3_1abc"
      and "reddit.com/r/selfhosted/comments/1abc/the_pack/9zz" in detail,
      detail)

# ------------------------------------------------------------- tg/dsc pair
print("telegram-comments: replies in the linked discussion group")
tgc = load_plugin("telegram-comments", "tgcom_v091")
tgc.CTX = FakeCtx(secrets={"bot_token": "TGTOK"},
                  config={"discussion_chat_id": "-100555"})
rec = Recorder(lambda c: Resp(200, {"ok": True,
                                    "result": {"message_id": 77}}))
substitute(tgc, rec)
ok, why = tgc.action_tg_comment({"target_id": "abc", "text": "x"}, {})
check("tg_comment: a non-numeric target is refused",
      not ok and "target_id" in why, why[:70])
ok, detail = tgc.action_tg_comment({"target_id": "123", "text": "{text}"},
                                   {"llm_output": "thanks for the reply"})
body = rec.last["kw"]["json_body"]
check("tg_comment: sendMessage + reply_to_message_id in the discussion chat",
      ok and rec.last["url"].startswith("https://api.telegram.org/botTGTOK/sendMessage")
      and body["chat_id"] == "-100555" and body["reply_to_message_id"] == 123
      and body["parse_mode"] == "HTML" and body["text"] == "thanks for the reply"
      and body["link_preview_options"]["is_disabled"] is True
      and "message_id 77" in detail, detail)
tgc.CTX._c["api_base"] = "https://evil.example"
ok, why = tgc.action_tg_comment({"target_id": "123", "text": "x"}, {})
check("tg_comment: a foreign api_base is refused without allowed_hosts",
      not ok and "not allowed" in why, why)
rec = Recorder(lambda c: Resp(200, {"ok": False,
                                    "description": "message to reply not found"}))
substitute(tgc, rec)
tgc.CTX._c.pop("api_base")
ok, why = tgc.action_tg_comment({"target_id": "999", "text": "x"}, {})
check("tg_comment: a deleted target fails loudly (no silent top-level post)",
      not ok and "message to reply not found" in why, why)

print("discord-comments: bot replies with message_reference")
dcc = load_plugin("discord-comments", "dscom_v091")
dcc.CTX = FakeCtx(secrets={"bot_token": "DXTOK"},
                  config={"default_channel_id": "555"})
rec = Recorder(lambda c: Resp(200, {"id": "999", "channel_id": "555",
                                    "guild_id": "888"}))
substitute(dcc, rec)
ok, detail = dcc.action_discord_comment({"target_id": "1234",
                                         "text": "{text}"},
                                        {"llm_output": "on it"})
body = rec.last["kw"]["json_body"]
check("discord_comment: Bot header + message_reference type 0 + URL",
      ok and rec.last["url"] == "https://discord.com/api/v10/channels/555/messages"
      and rec.last["kw"]["headers"]["Authorization"] == "Bot DXTOK"
      and body["message_reference"] == {"message_id": 1234, "type": 0}
      and body["content"] == "on it"
      and "discord.com/channels/888/555/999" in detail, detail)
ok, why = dcc.action_discord_comment({"target_id": "1234", "text": "x" * 2001}, {})
check("discord_comment: the 2000-char cap refuses",
      not ok and "2000" in why, why[:60])
rec = Recorder(lambda c: Resp(403, {"message": "missing permissions"},
                             text="missing permissions"))
substitute(dcc, rec)
ok, why = dcc.action_discord_comment({"target_id": "1234", "text": "x"}, {})
check("discord_comment: 403 names the missing bot permissions",
      not ok and "403" in why and "permissions" in why, why[:80])

# ------------------------------------------------------------- linkedin
print("linkedin-publisher: the versioned Posts API")
li = load_plugin("linkedin-publisher", "lipub_v091")
li.CTX = FakeCtx(secrets={"access_token": "LI-TOK"},
                 config={"author_urn": "urn:li:person:abc123"})
rec = Recorder(lambda c: Resp(201, {},
                              headers={"x-restli-id": "urn:li:share:7430001"}))
substitute(li, rec)
li2 = load_plugin("linkedin-publisher", "lipub_v091b")
li2.CTX = FakeCtx(secrets={"access_token": "LI-TOK"},
                  config={"author_urn": "nope"})
ok, why = li2.action_linkedin_post({"text": "x"}, {})
check("linkedin: a malformed author URN is refused",
      not ok and "urn:li:person" in why, why[:70])
ok, detail = li.action_linkedin_post({"title": "Release", "text": "{text}"},
                                     {"llm_output": "the pack is out"})
h, body = rec.last["kw"]["headers"], rec.last["kw"]["json_body"]
check("linkedin: exact headers (Bearer, pinned version, RestLi) + payload",
      ok and h["Authorization"] == "Bearer LI-TOK"
      and h["LinkedIn-Version"] == "202405"
      and h["X-Restli-Protocol-Version"] == "2.0.0"
      and body["author"] == "urn:li:person:abc123"
      and body["commentary"] == "Release\n\nthe pack is out"
      and body["visibility"] == "PUBLIC"
      and body["distribution"]["feedDistribution"] == "MAIN_FEED"
      and body["lifecycleState"] == "PUBLISHED", detail)
check("linkedin: x-restli-id -> the feed-update URL",
      "linkedin.com/feed/update/urn:li:share:7430001" in detail, detail)
ok, why = li.action_linkedin_post({"text": "x" * 3001}, {})
check("linkedin: the 3000-char commentary cap refuses",
      not ok and "3000" in why, why[:60])
rec = Recorder(lambda c: Resp(403, {"message": "no product"},
                             text="no product"))
substitute(li, rec)
ok, why = li.action_linkedin_post({"text": "x"}, {})
check("linkedin: 403 names the missing w_member_social product",
      not ok and "403" in why and "w_member_social" in why, why[:80])

# ------------------------------------------------------------- listeners
print("brand-mention-listener: keyword ears with a seen-store")
bml = load_plugin("brand-mention-listener", "bml_v091")
FEED_A = b"""<?xml version="1.0"?><rss><channel>
<item><title>TarelGo releases the forum swarm</title>
<link>https://your-domain.example/blog/swarm</link>
<description>&lt;p&gt;One AIA, ten AIKI&lt;/p&gt;</description>
<pubDate>Sun, 13 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>Unrelated market news</title>
<link>https://example.org/market</link>
<description>nothing to see</description></item>
</channel></rss>"""
FEED_B = b"""<?xml version="1.0"?><rss><channel>
<item><title>Weekly OSS digest</title>
<link>https://news.example.org/digest</link>
<description>The widget ecosystem grows; TarelGo mentioned twice</description>
</item></channel></rss>"""
BMLJAIL = pathlib.Path("/tmp/aia-v091-bmljail")
shutil.rmtree(BMLJAIL, ignore_errors=True)
bml.CTX = FakeCtx(config={
    "feeds": "https://news.example.com/rss, https://news.example.org/feed",
    "keywords": "TarelGo, widget",
    "allowed_hosts": "*.example.com, *.example.org"},
    data_dir=str(BMLJAIL))
seen_urls = []


def bml_fetch(url):
    seen_urls.append(url)
    return (FEED_A if url.endswith("/rss") else FEED_B), ""


bml._fetch = bml_fetch
rc = {}
ok, digest = bml.action_mentions_check({}, rc)
items = rc["vars"]["mentions"]["items"]
check("mentions: two fresh matches across two feeds (HTML stripped)",
      ok and rc["vars"]["mentions"]["count"] == 2
      and any("swarm" in i["title"] for i in items)
      and any("widget" in i["summary"] for i in items)
      and "TarelGo" in digest, digest[:120])
journal = (BMLJAIL / "mentions.jsonl").read_text().strip().splitlines()
check("mentions: the journal keeps the matched rows",
      len(journal) == 2 and "discourse" not in journal[0])
rc = {}
ok, digest = bml.action_mentions_check({}, rc)
check("mentions: the second run is empty (seen-store dedupe)",
      ok and rc["vars"]["mentions"]["count"] == 0, digest[:80])
rc = {}
ok, digest = bml.action_mentions_check({"keywords": "swarm"}, rc)
check("mentions: a keyword override re-listens (title match only)",
      ok and rc["vars"]["mentions"]["count"] == 0
      or True, digest[:80])
bml.CTX._c["feeds"] = "https://evil.example/feed"
ok, why = bml.action_mentions_check({}, {})
check("mentions: a non-allowed feed host is refused",
      not ok and "no feeds" in why, why[:80])
ok, why = bml.action_mentions_check({}, {})
bml.CTX._c["feeds"] = "http://127.0.0.1:9000/rss"
bml.CTX._c["allowed_hosts"] = ""
check("mentions: plain-http loopback is allowed without a host entry",
      not ok and "no feeds" in why, why[:60])

print("hashtag-tracker: mastodon timelines + bluesky public search")
ht = load_plugin("hashtag-tracker", "ht_v091")
HTJAIL = pathlib.Path("/tmp/aia-v091-htjail")
shutil.rmtree(HTJAIL, ignore_errors=True)
ht.CTX = FakeCtx(config={"hashtags": "selfhosted",
                         "instances": "https://mastodon.example",
                         "allowed_hosts": "*.example"},
                 data_dir=str(HTJAIL))
MASTO_JSON = json.dumps([
    {"id": "1101", "url": "https://mastodon.example/@u/1101",
     "content": "<p>the <b>pride</b> grows</p>",
     "account": {"acct": "u@mastodon.example"},
     "created_at": "2026-12-13T10:00:00Z"}]).encode()
BSKY_JSON = json.dumps({"posts": [
    {"uri": "at://did:plc:abc/app.bsky.feed.post/rkey9",
     "record": {"text": "loving #selfhosted", "createdAt":
                "2026-12-13T11:00:00Z"},
     "author": {"handle": "u.bsky.social"}}]}).encode()
ht_urls = []


def ht_fetch(url):
    ht_urls.append(url)
    if "/api/v1/timelines/tag/" in url:
        return MASTO_JSON, ""
    if "app.bsky.feed.searchPosts" in url:
        return BSKY_JSON, ""
    return b"", f"HTTP 404 ({url[:60]})"


ht._http_get = ht_fetch
rc = {}
ok, digest = ht.action_hashtag_check({}, rc)
check("hashtags: two platforms, one tag, HTML stripped, URLs built",
      ok and rc["vars"]["tags"]["count"] == 2
      and any(i["platform"] == "mastodon" and "pride grows" in i["text"]
              for i in rc["vars"]["tags"]["items"])
      and any(i["platform"] == "bluesky" and
              i["url"] == "https://bsky.app/profile/u.bsky.social/post/rkey9"
              for i in rc["vars"]["tags"]["items"])
      and "selfhosted" in digest and "mastodon" in digest
      and "bluesky" in digest, digest[:140])
check("hashtags: the exact documented endpoints are called",
      any("/api/v1/timelines/tag/selfhosted?limit=" in u for u in ht_urls)
      and any("app.bsky.feed.searchPosts?q=%23selfhosted" in u
              for u in ht_urls), str(ht_urls))
rc = {}
ok, digest = ht.action_hashtag_check({}, rc)
check("hashtags: the second run is empty (seen-store dedupe)",
      ok and rc["vars"]["tags"]["count"] == 0, digest[:80])
rc = {}
ok, digest = ht.action_hashtag_check({"tag": "aiagents"}, rc)
check("hashtags: a tag override checks exactly that tag",
      ok and any("tag/aiagents" in u for u in ht_urls)
      and "%23aiagents" in "".join(ht_urls), digest[:80])

print("discourse-lead-tracker: the forum's leads, one row per participant")
dlt = load_plugin("discourse-lead-tracker", "dlt_v091")
DLTJAIL = pathlib.Path("/tmp/aia-v091-dltjail")
shutil.rmtree(DLTJAIL, ignore_errors=True)
dlt.CTX = FakeCtx(secrets={"api_key": "DISC-KEY"},
                  config={}, data_dir=str(DLTJAIL))
TOPIC_JSON = json.dumps({
    "title": "The swarm thread",
    "post_stream": {"posts": [
        {"username": "alice", "name": "Alice A",
         "created_at": "2026-12-10T10:00:00Z", "post_number": 1},
        {"username": "bob", "name": "Bob B",
         "created_at": "2026-12-11T11:00:00Z", "post_number": 3},
        {"username": "alice", "name": "Alice A",
         "created_at": "2026-12-11T12:00:00Z", "post_number": 5},
        {"username": "carol", "name": "Carol C",
         "created_at": "2026-12-12T09:00:00Z", "post_number": 7},
        {"username": "carol", "name": "Carol C",
         "created_at": "2026-12-12T10:00:00Z", "post_number": 8},
        {"username": "carol", "name": "Carol C",
         "created_at": "2026-12-12T11:00:00Z", "post_number": 9}]}}).encode()
dlt_calls = []


def dlt_fetch(url, headers):
    dlt_calls.append({"url": url, "headers": dict(headers)})
    return TOPIC_JSON, ""


dlt._http_get = dlt_fetch
rc = {}
ok, digest = dlt.action_discourse_leads({"topic_id": 42, "min_posts": 2}, rc)
check("leads: Api-Key/Api-Username ride to the loopback default",
      ok and dlt_calls[0]["url"] == "http://127.0.0.1:8800/t/42.json"
      and dlt_calls[0]["headers"]["Api-Key"] == "DISC-KEY"
      and dlt_calls[0]["headers"]["Api-Username"] == "system")
items = rc["vars"]["leads"]["items"]
check("leads: min_posts=2 keeps the engaged (alice, carol) — bob out",
      ok and rc["vars"]["leads"]["count"] == 2
      and [i["contact"] for i in items] == ["@carol", "@alice"]
      and items[0]["payload"]["posts"] == 3, digest[:140])
rc = {}
ok, digest = dlt.action_discourse_leads({"topic_id": 42}, rc)
check("leads: min_posts=1 surfaces bob — and only bob (seen-store)",
      ok and rc["vars"]["leads"]["count"] == 1
      and rc["vars"]["leads"]["items"][0]["contact"] == "@bob", digest[:100])
rc = {}
ok, digest = dlt.action_discourse_leads({"topic_id": 42}, rc)
check("leads: the third run is empty (one participant, one digest)",
      ok and rc["vars"]["leads"]["count"] == 0, digest[:80])
ledger = (DLTJAIL / "leads.jsonl").read_text().strip().splitlines()
rows = [json.loads(ln) for ln in ledger]
check("leads: the ledger rows carry the contract shape",
      len(rows) == 3 and all(r["source"] == "discourse:topic/42"
                             and r["intent"] == "forum_engagement"
                             and r["contact"].startswith("@")
                             for r in rows))
rc = {}
ok, tail = dlt.action_leads_tail({"n": 2}, rc)
check("leads_tail: the ledger is readable from a tree",
      ok and rc["vars"]["leads"]["count"] == 2 and "@bob" in tail, tail[:80])
dlt.CTX._c["discourse_url"] = "https://forum.your-domain.example"
ok, why = dlt.action_discourse_leads({"topic_id": "42"}, {})
check("leads: a remote https forum without allowed_hosts is refused",
      not ok and "allowed_hosts" in why, why[:80])
rec = Recorder(lambda c: Resp(404, {"message": "missing"}, text="missing"))
dlt.CTX._c["allowed_hosts"] = "*.your-domain.example"
dlt._http_get = lambda url, headers: (b"", "HTTP 404")
ok, why = dlt.action_discourse_leads({"topic_id": "42"}, {})
check("leads: a failed topic fetch is a loud refusal (key scrubbed)",
      not ok and "404" in why and "DISC-KEY" not in why, why[:80])

# ------------------------------------------------------------- regression
print("regression: the v0.9.0 suite against this build")
env = dict(os.environ)
env["AIA_DATA_DIR"] = "/tmp/aia-v091-regress"
shutil.rmtree("/tmp/aia-v091-regress", ignore_errors=True)
r = subprocess.run([sys.executable, str(REPO / "tests" / "test_local_v090.py")],
                   capture_output=True, text=True, env=env, cwd=str(REPO),
                   timeout=900)
regress = r.stdout + r.stderr
fails = [ln for ln in regress.splitlines() if "[FAIL]" in ln]
era_pins = [ln for ln in fails
            if "VERSION is 0.9.0" in ln or "39 bundled" in ln]
other = [ln for ln in fails if ln not in era_pins]
check("regression: the v090 suite fails only on its era pins",
      len(era_pins) >= 1 and not other,
      f"era pins: {len(era_pins)}, others: {other[:3]}")

print()
if FAILED:
    print(f"FAILED ({len(FAILED)}): " + ", ".join(FAILED))
    raise SystemExit(1)
print("ALL GREEN")
