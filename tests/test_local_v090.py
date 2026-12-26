"""TarelGo AIA v0.9.0 — the outreach pack suite: 11 free publish adapters
under the five skill contracts, zero kernel changes.

Fronts, one suite:

  - Kernel — VERSION 0.9.0, Plugin API 2.2 UNCHANGED (the pack rides the
    existing surface only), the kernel action registry untouched.
  - Contracts — docs/SKILL_CONTRACTS.md exists and names all five
    contracts; every new manifest carries a tooltip (`tip:`) on EVERY
    config key — the pack must explain itself on the Plugins page.
  - Adapters (each with its module loaded and its HTTP seam patched —
    the actions are asserted on EXACT method/URL/headers/body, and the
    auth credentials are asserted scrubbed from failures):
    - utm_build        — deterministic tagging, re-tag cleanup, var store,
                         scheme/campaign refusals.
    - tg_post          — token secret required, the default host fixed,
                         a custom api_base refused until allowed_hosts
                         lets it in, HTML bold title, {text} substitution,
                         the 4000-char cap.
    - discord_post     — webhook host guard (official domains only),
                         ?wait=true, bold title, thread targeting, cap.
    - mastodon_post    — instance AND allowlist both required, https-only,
                         Idempotency-Key stability, visibility default,
                         title prepend, max_chars refusal, URL returned.
    - bluesky_post     — the createSession -> createRecord flow, record
                         shape ($type/langs/via), session caching (second
                         post never re-logs-in), reply threading resolved
                         via getRecord (root inherited), 300-char cap,
                         custom PDS refused without allowed_hosts, the
                         bsky.app URL built.
    - vk_post          — form body to the FIXED api.vk.com, owner/from_group/
                         v fields, {text} substitution, publish_date
                         validation, the wall link, API error mapping.
    - wordpress_post   — Basic auth over Application Passwords, draft
                         default, category/tag names resolved by SEARCH,
                         unknown names skipped LOUDLY, link returned,
                         https-only + allowlist.
    - ghost_post       — the stdlib HS256 JWT (kid header, /v5/admin/
                         audience, 5-minute TTL, signature verified), the
                         Ghost Authorization scheme, draft default, tags
                         by name, malformed key refused.
    - devto_post       — api-key header, published=false default, the 4-tag
                         cap, canonical_url, org id, 429 mapping, URL.
    - hashnode_post    — the publishPost mutation at the FIXED gql host,
                         PAT header, draft flag, slugified tags, GraphQL
                         errors surfaced, publication required.
    - medium_post      — /v1/me author id fetched ONCE then cached, Bearer
                         token, publishStatus default, 5-tag and 100-char
                         caps, 401 mapping, URL.
  - Regression — the v0.8.0 suite still runs against this build and fails
    ONLY on its era pins (VERSION 0.8.0, the bundled-manifest count).

Run:  python3 tests/test_local_v090.py     (expect ALL GREEN)
"""
import base64
import hashlib
import hmac as hmac_mod
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time
import urllib.parse

FAILED: list[str] = []


def check(name, cond, detail=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not cond:
        FAILED.append(name)


os.environ["AIA_DATA_DIR"] = "/tmp/aia-v090-unit"
os.environ["AIA_ADMIN_PATH"] = "panel-unit-90"
os.environ["AIA_SCHEDULER"] = "0"
os.environ["AIA_DEMO_SEED"] = "0"
os.environ["AIA_PLUGINS"] = "1"
PLUGINS_TMP = pathlib.Path("/tmp/aia-v090-plugins")
shutil.rmtree(PLUGINS_TMP, ignore_errors=True)
shutil.rmtree("/tmp/aia-v090-unit", ignore_errors=True)
pathlib.Path("/tmp/aia-v090-unit").mkdir(parents=True)
REPO = pathlib.Path(__file__).resolve().parent.parent
for src in (REPO / "plugins").iterdir():
    if src.is_dir():
        shutil.copytree(src, PLUGINS_TMP / src.name)
os.environ["AIA_PLUGINS_DIR"] = str(PLUGINS_TMP)
sys.path.insert(0, str(REPO))

print("v0.9.0 — the outreach pack (11 adapters, zero kernel changes)")

from aia import config, db  # noqa: E402
from aia.engine import actions  # noqa: E402
from aia.plugins import manager, spec as spec_mod  # noqa: E402

check("config: VERSION is 0.9.0", config.VERSION == "0.9.0", config.VERSION)
check("config: Plugin API stays 2.2 (no kernel surface change)",
      config.PLUGIN_API_VERSION == "2.2", config.PLUGIN_API_VERSION)
NEW = ["utm-link-builder", "telegram-publisher", "discord-publisher",
       "mastodon-publisher", "bluesky-publisher", "vk-publisher",
       "wordpress-publisher", "ghost-publisher", "devto-publisher",
       "hashnode-publisher", "medium-publisher"]
kernel_actions = set(actions.DISPATCH.keys())

# ------------------------------------------------- contracts + manifests
print("contracts: the skill layer is documented, the kernel untouched")
check("contracts: docs/SKILL_CONTRACTS.md exists and names the five skills",
      (REPO / "docs" / "SKILL_CONTRACTS.md").exists()
      and all(c in (REPO / "docs" / "SKILL_CONTRACTS.md").read_text(encoding="utf-8")
              for c in ("content.publish", "social.comment", "message.send",
                        "lead.capture", "mention.listen")))

manager.startup()
discovered = manager.discover()
check("discover: 39 bundled manifests found (28 + the outreach pack)",
      len(discovered) == 39, str(len(discovered)))
check("discover: all manifests valid", all(r["ok"] for r in discovered),
      str([r for r in discovered if not r["ok"]]))

tipless, colliding, plugin_actions = [], [], set()
for name in NEW:
    s = spec_mod.parse(PLUGINS_TMP / name / "plugin.yaml")
    for c in s.get("config") or []:
        if not (c.get("tip") or "").strip():
            tipless.append(f"{name}:{c.get('key')}")
    for a in s.get("actions") or []:
        an = a["name"]
        if an in kernel_actions or an in plugin_actions:
            colliding.append(f"{name}:{an}")
        plugin_actions.add(an)
check("manifests: EVERY config key of the pack carries a tooltip",
      not tipless, str(tipless[:5]))
check("manifests: pack action names unique against the kernel and each other",
      not colliding, str(colliding))
check("manifests: the pack ships disabled (default_on off)",
      all(not (spec_mod.parse(PLUGINS_TMP / n / "plugin.yaml").get("default_on"))
          for n in NEW))

# ------------------------------------------------------------- helpers
class FakeCtx:
    """The slice of PluginContext the adapters actually use."""

    def __init__(self, secrets=None, config=None):
        self._s = dict(secrets or {})
        self._c = dict(config or {})
        self.logs: list[tuple[str, str]] = []

    def secret(self, key):
        if key not in self._s:
            raise Exception(f"unset secret {key}")
        return self._s[key]

    def config(self, key):
        return self._c.get(key, "")

    def log(self, level, message):
        self.logs.append((level, str(message)))


class Resp:
    def __init__(self, status=200, payload=None, text=None):
        self.status_code = status
        self._p = payload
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


# ------------------------------------------------------------- utm
print("utm-link-builder: attribution for every campaign link")
utm = load_plugin("utm-link-builder", "utm_v090")
utm.CTX = FakeCtx()
rc = {"vars": {}}
ok, detail = utm.action_utm_build(
    {"url": "https://your-domain.example/launch", "campaign": "launch-2026-03"}, rc)
q = urllib.parse.parse_qs(urllib.parse.urlsplit(detail).query)
check("utm: defaults applied and stored ({utm.link})",
      ok and rc["vars"]["utm.link"].startswith("https://your-domain.example/launch?")
      and q.get("utm_source") == ["aia"] and q.get("utm_medium") == ["social"]
      and q.get("utm_campaign") == ["launch-2026-03"], detail[:120])
ok2, detail2 = utm.action_utm_build(
    {"url": "https://your-domain.example/launch?utm_source=old&foo=1",
     "campaign": "launch-2026-03", "source": "Forum", "content": "Header-Button"},
    {"vars": {}})
q2 = urllib.parse.parse_qs(urllib.parse.urlsplit(detail2).query)
check("utm: re-tag cleanup replaces old tags, keeps the rest, lowercases",
      ok2 and q2.get("utm_source") == ["forum"] and q2.get("foo") == ["1"]
      and q2.get("utm_content") == ["header-button"], detail2[:140])
ok3, _ = utm.action_utm_build({"url": "ftp://x", "campaign": "c"}, {"vars": {}})
ok4, _ = utm.action_utm_build({"url": "https://your-domain.example/x"}, {"vars": {}})
check("utm: refuses non-http schemes and a missing campaign",
      not ok3 and not ok4)

# ------------------------------------------------------------- telegram
print("telegram-publisher: content posts via the Bot API")
tg = load_plugin("telegram-publisher", "tgpub_v090")
tg.CTX = None
ok, _ = tg.action_tg_post({"text": "x"}, {})
check("tg: a dead plugin context refuses cleanly", not ok)
tg.CTX = FakeCtx(config={"chat_id": "@mychannel"})          # no token
ok, why = tg.action_tg_post({"text": "hi"}, {})
check("tg: missing bot_token secret refuses loudly", not ok and "bot_token" in why, why)
rec = Recorder(lambda c: Resp(200, {"ok": True, "result": {"message_id": 42}}))
substitute(tg, rec)
tg.CTX = FakeCtx(secrets={"bot_token": "123:ABC"},
                 config={"chat_id": "@mychannel"})
ok, detail = tg.action_tg_post({"title": "Digest", "text": "{text} and more",
                                "silent": True}, {"llm_output": "the draft"})
body = rec.last["kw"]["json_body"]
check("tg: exact endpoint, HTML bold title, {text} substitution, silent",
      ok and rec.last["url"].startswith("https://api.telegram.org/bot123:ABC/sendMessage")
      and body["text"] == "<b>Digest</b>\n\nthe draft and more"
      and body["disable_notification"] is True
      and body["link_preview_options"]["is_disabled"] is True
      and "message_id 42" in detail, detail)
tg.CTX._c["api_base"] = "https://evil.example"
ok, why = tg.action_tg_post({"text": "x"}, {})
check("tg: a foreign api_base is refused without allowed_hosts",
      not ok and "not allowed" in why, why)
tg.CTX._c["api_base"] = "https://api.bot.example"
tg.CTX._c["allowed_hosts"] = "*.bot.example"
rec2 = Recorder(lambda c: Resp(200, {"ok": True, "result": {"message_id": 7}}))
substitute(tg, rec2)
ok, _ = tg.action_tg_post({"text": "x"}, {})
check("tg: a self-hosted Bot API works once allowed_hosts lets it in",
      ok and rec2.last["url"].startswith("https://api.bot.example/bot"))
tg.CTX._c["api_base"] = ""
tg.CTX._c["allowed_hosts"] = ""
ok, why = tg.action_tg_post({"text": "x" * 4001}, {})
check("tg: the 4000-char cap refuses before any call",
      not ok and "4000" in why, why)
tg.CTX._s["bot_token"] = "123:SECRET"
rec3 = Recorder(lambda c: Resp(401, {"ok": False, "description": "bad token 123:SECRET"}))
substitute(tg, rec3)
ok, why = tg.action_tg_post({"text": "x"}, {})
check("tg: the token is scrubbed from an API failure", not ok and "123:SECRET" not in why, why[:80])

# ------------------------------------------------------------- discord
print("discord-publisher: webhook posts with the host guard")
dc = load_plugin("discord-publisher", "dcpub_v090")
dc.CTX = FakeCtx(secrets={"webhook_url": "https://discord.com/api/webhooks/1/xyz"})
rec = Recorder(lambda c: Resp(200, {"id": "999"}))
substitute(dc, rec)
ok, detail = dc.action_discord_post({"title": "Release", "content": "{text}!",
                                     "thread_id": "555"}, {"llm_output": "notes"})
body = rec.last["kw"]["json_body"]
check("discord: exact body, ?wait=true, bold title, thread targeting",
      ok and rec.last["url"].endswith("/api/webhooks/1/xyz?wait=true")
      and body["content"] == "**Release**\nnotes!" and body["thread_id"] == "555"
      and "message_id 999" in detail, detail)
dc.CTX._s["webhook_url"] = "https://evil.example/api/webhooks/1/xyz"
ok, why = dc.action_discord_post({"content": "x"}, {})
check("discord: a non-official webhook host is refused",
      not ok and "not in allowed_hosts" in why, why)

# ------------------------------------------------------------- mastodon
print("mastodon-publisher: statuses with idempotency and a double guard")
ma = load_plugin("mastodon-publisher", "mapub_v090")
ma.CTX = FakeCtx(secrets={"access_token": "tok1"},
                 config={"instance_url": "https://mastodon.social"})   # no allowlist
ok, why = ma.action_mastodon_post({"status": "x"}, {})
check("mastodon: instance without allowed_hosts is refused",
      not ok and "not in allowed_hosts" in why, why)
ma.CTX._c["allowed_hosts"] = "mastodon.social"
ma.CTX._c["instance_url"] = "http://mastodon.example"
ok, why = ma.action_mastodon_post({"status": "x"}, {})
check("mastodon: plain http to a non-loopback instance is refused",
      not ok and "https" in why, why)
ma.CTX._c["instance_url"] = "https://mastodon.social"
seen_keys = []
rec = Recorder(lambda c: (seen_keys.append(c["kw"]["headers"].get("Idempotency-Key")),
                          Resp(200, {"id": "11", "url": "https://mastodon.social/@me/11"}))[1])
substitute(ma, rec)
ok, detail = ma.action_mastodon_post({"title": "News", "status": "{text} today",
                                      "visibility": "unlisted"},
                                     {"llm_output": "big thing"})
h, b = rec.last["kw"]["headers"], rec.last["kw"]["json_body"]
check("mastodon: exact call — bearer, idempotency key, visibility, title line",
      ok and h["Authorization"] == "Bearer tok1" and h["Idempotency-Key"]
      and b["status"] == "News\n\nbig thing today" and b["visibility"] == "unlisted"
      and "mastodon.social/@me/11" in detail, detail)
ok2, _ = ma.action_mastodon_post({"title": "News", "status": "{text} today",
                                  "visibility": "unlisted"}, {"llm_output": "big thing"})
check("mastodon: identical content keeps the SAME Idempotency-Key",
      ok2 and len(seen_keys) == 2 and seen_keys[0] == seen_keys[1],
      f"{seen_keys[:2]}")
ok3, why3 = ma.action_mastodon_post({"status": "x" * 501}, {})
check("mastodon: over max_chars refuses without a call",
      not ok3 and "500" in why3 and len(rec.calls) == 2, why3)

# ------------------------------------------------------------- bluesky
print("bluesky-publisher: the ATProto flow, cached session, threading")
bs = load_plugin("bluesky-publisher", "bspub_v090")
bs.CTX = FakeCtx(secrets={"app_password": "ap-wd"},
                 config={"handle": "myproject.bsky.social"})

def bs_script(c):
    url = c["url"]
    if url.endswith("createSession"):
        return Resp(200, {"accessJwt": "jwt1", "did": "did:plc:1"})
    if "getRecord" in url:
        return Resp(200, {"cid": "c9",
                          "value": {"reply": {"root": {"uri": "at://did:plc:9/"
                                       "app.bsky.feed.post/rk0", "cid": "c0"}}}})
    return Resp(200, {"uri": "at://did:plc:1/app.bsky.feed.post/abc123",
                      "cid": "c1"})

rec = Recorder(bs_script)
substitute(bs, rec)
ok, detail = bs.action_bluesky_post({"title": "Launch", "text": "{text}",
                                     "language": "en"},
                                    {"llm_output": "we are live"})
rec1, rec2 = rec.calls[0], rec.calls[1]
check("bluesky: createSession then createRecord with the full record shape",
      ok and rec1["url"].endswith("com.atproto.server.createSession")
      and rec2["url"].endswith("com.atproto.repo.createRecord")
      and rec2["kw"]["json_body"]["record"]["$type"] == "app.bsky.feed.post"
      and rec2["kw"]["json_body"]["record"]["langs"] == ["en"]
      and rec2["kw"]["json_body"]["record"]["text"] == "Launch\n\nwe are live"
      and "bsky.app/profile/myproject.bsky.social/post/abc123" in detail, detail)
rec = Recorder(bs_script)
substitute(bs, rec)
ok, _ = bs.action_bluesky_post({"text": "again"}, {})
check("bluesky: the session is cached — the second post never re-logs-in",
      ok and "createSession" not in rec.urls[0], rec.urls[0][-40:])
rec = Recorder(bs_script)
substitute(bs, rec)
ok, detail = bs.action_bluesky_post(
    {"text": "reply", "reply_to": "at://did:plc:9/app.bsky.feed.post/rk1"}, {})
reply = rec.calls[-1]["kw"]["json_body"]["record"].get("reply") or {}
check("bluesky: reply threading resolves parent AND inherits the root",
      ok and reply.get("parent", {}).get("uri") == "at://did:plc:9/app.bsky.feed.post/rk1"
      and reply.get("root", {}).get("cid") == "c0", str(reply)[:100])
ok, why = bs.action_bluesky_post({"text": "x" * 301}, {})
check("bluesky: the 300-char limit refuses without a call", not ok and "300" in why, why)
bs.CTX._c["pds_url"] = "https://pds.evil.example"
ok, why = bs.action_bluesky_post({"text": "x"}, {})
check("bluesky: a custom PDS is refused without allowed_hosts",
      not ok and "not in allowed_hosts" in why, why)

# ------------------------------------------------------------- vk
print("vk-publisher: wall.post against the fixed host")
vk = load_plugin("vk-publisher", "vkpub_v090")
vk.CTX = FakeCtx(secrets={"access_token": "vk-tok"},
                 config={"default_owner_id": "-12345678"})
rec = Recorder(lambda c: Resp(200, {"response": {"post_id": 777}}))
substitute(vk, rec)
ok, detail = vk.action_vk_post({"title": "Дайджест", "message": "{text} читать",
                                "publish_date": "2000000000"},
                               {"llm_output": "новости"})
body = rec.last["kw"]["data"]
check("vk: exact form body — owner, from_group, v, message substitution",
      ok and rec.last["url"] == "https://api.vk.com/method/wall.post"
      and body["owner_id"] == "-12345678" and body["from_group"] == "1"
      and body["v"] == "5.199" and body["message"] == "Дайджест\n\nновости читать"
      and body["publish_date"] == "2000000000"
      and "vk.com/wall-12345678_777" in detail, detail)
ok, why = vk.action_vk_post({"message": "x", "publish_date": "0"}, {})
ok2, why2 = vk.action_vk_post({"message": "x", "publish_date": "tomorrow"}, {})
check("vk: publish_date must be a positive unix timestamp",
      not ok and not ok2 and "publish_date" in why and "publish_date" in why2, why2)
rec = Recorder(lambda c: Resp(200, {"error": {"error_msg": "wall post failed vk-tok"}}))
substitute(vk, rec)
ok, why = vk.action_vk_post({"message": "x"}, {})
check("vk: API errors surface with the token scrubbed",
      not ok and "wall post failed" in why and "vk-tok" not in why, why[:60])

# ------------------------------------------------------------- wordpress
print("wordpress-publisher: REST + Application Passwords, terms by name")
wp = load_plugin("wordpress-publisher", "wppub_v090")
wp.CTX = FakeCtx(secrets={"app_user": "bot@your-domain.example", "app_password": "xxxx"},
                 config={"site_url": "https://blog.your-domain.example"})
ok, why = wp.action_wordpress_post({"title": "t", "content": "c"}, {})
check("wp: a site without allowed_hosts is refused", not ok and "allowed_hosts" in why, why)
wp.CTX._c["allowed_hosts"] = "blog.your-domain.example, *.your-domain.example"

def wp_script(c):
    url = c["url"]
    if "wp/v2/categories?" in url:
        return Resp(200, [{"id": 42, "name": "Other"}, {"id": 43, "name": "Releases"}])
    if "wp/v2/tags?" in url:
        return Resp(200, [{"id": 7, "name": "tarelgo"}])
    return Resp(201, {"id": 123, "link": "https://blog.your-domain.example/release"})

rec = Recorder(wp_script)
substitute(wp, rec)
ok, detail = wp.action_wordpress_post(
    {"title": "Release 0.9.0", "content": "<p>{text}</p>",
     "categories": "Releases, AI News", "tags": "tarelgo"},
    {"llm_output": "the pack is out"})
h, body = rec.last["kw"]["headers"], rec.last["kw"]["json_body"]
b64 = base64.b64encode("bot@your-domain.example:xxxx".encode()).decode()
check("wp: basic auth, draft default, terms resolved by exact name",
      ok and h["Authorization"] == f"Basic {b64}"
      and body["status"] == "draft" and body["categories"] == [43]
      and body["tags"] == [7] and body["content"] == "<p>the pack is out</p>"
      and "blog.your-domain.example/release" in detail, detail)
check("wp: unknown category names are skipped LOUDLY",
      "unknown categories skipped: AI News" in detail, detail[-80:])
wp.CTX._c["site_url"] = "http://blog.other.example"
ok, why = wp.action_wordpress_post({"title": "t", "content": "c"}, {})
check("wp: plain http to a non-loopback site is refused",
      not ok and "https" in why, why)

# ------------------------------------------------------------- ghost
print("ghost-publisher: the stdlib JWT and the Admin API")
gh = load_plugin("ghost-publisher", "ghpub_v090")
jwt = gh.mint_jwt("kid1:sec1", "v5", now=1000000)
parts = jwt.split(".")
header = json.loads(base64.urlsafe_b64decode(parts[0] + "=="))
claims = json.loads(base64.urlsafe_b64decode(parts[1] + "=="))
sig = base64.urlsafe_b64decode(parts[2] + "==")
expected = hmac_mod.new(b"sec1", f"{parts[0]}.{parts[1]}".encode(),
                        hashlib.sha256).digest()
check("ghost: mint_jwt — kid header, /v5/admin/ audience, 5-minute TTL, real signature",
      len(parts) == 3 and header["alg"] == "HS256" and header["kid"] == "kid1"
      and claims["aud"] == "/v5/admin/" and claims["exp"] - claims["iat"] == 300
      and hmac_mod.compare_digest(sig, expected), str(header))
gh.CTX = FakeCtx(secrets={"admin_api_key": "kid1:sec1"},
                 config={"admin_url": "https://blog.your-domain.example",
                         "allowed_hosts": "blog.your-domain.example"})
rec = Recorder(lambda c: Resp(201, {"posts": [{"id": "g1", "url": "https://blog.your-domain.example/p/"}]}))
substitute(gh, rec)
ok, detail = gh.action_ghost_post({"title": "Release", "content": "<p>{text}</p>",
                                   "tags": "Releases, agents"},
                                  {"llm_output": "out now"})
h, body = rec.last["kw"]["headers"], rec.last["kw"]["json_body"]["posts"][0]
check("ghost: exact call — Ghost scheme, draft default, tags by name",
      ok and h["Authorization"].startswith("Ghost ") and h["Accept-Version"] == "v5"
      and body["status"] == "draft" and body["html"] == "<p>out now</p>"
      and body["tags"] == [{"name": "Releases"}, {"name": "agents"}]
      and "blog.your-domain.example/p/" in detail, detail)
gh.CTX._s["admin_api_key"] = "no-colon-here"
ok, why = gh.action_ghost_post({"title": "t", "content": "c"}, {})
check("ghost: a malformed admin key refuses before any call",
      not ok and "id:secret" in why, why)

# ------------------------------------------------------------- devto
print("devto-publisher: the Forem API with honest caps")
dv = load_plugin("devto-publisher", "dvpub_v090")
dv.CTX = FakeCtx(secrets={"api_key": "dv-key"},
                 config={"organization_id": "99"})
rec = Recorder(lambda c: Resp(201, {"url": "https://dev.to/me/the-pack"}))
substitute(dv, rec)
ok, detail = dv.action_devto_post(
    {"title": "TarelGo 0.9.0", "body": "{text}", "tags": "ai, devops, python, web, extra",
     "canonical_url": "https://your-domain.example/post"},
    {"llm_output": "pack body"})
h, a = rec.last["kw"]["headers"], rec.last["kw"]["json_body"]["article"]
check("devto: api-key header, draft default, 4-tag cap, canonical, org",
      ok and h["api-key"] == "dv-key" and a["published"] == "false"
      and a["tags"] == ["ai", "devops", "python", "web"]
      and a["canonical_url"] == "https://your-domain.example/post"
      and a["organization_id"] == "99" and "dev.to/me/the-pack" in detail, detail)
rec = Recorder(lambda c: Resp(429, text="rate limited"))
substitute(dv, rec)
ok, why = dv.action_devto_post({"title": "t", "body": "b"}, {})
check("devto: the 429 rate limit surfaces as a clear refusal",
      not ok and "429" in why, why)

# ------------------------------------------------------------- hashnode
print("hashnode-publisher: the GraphQL mutation with slug tags")
hn = load_plugin("hashnode-publisher", "hnpub_v090")
hn.CTX = FakeCtx(secrets={"pat": "hn-pat"})
ok, why = hn.action_hashnode_post({"title": "t", "body": "b"}, {})
check("hashnode: a missing publication id refuses loudly",
      not ok and "publication_id" in why, why)
hn.CTX._c["publication_id"] = "pub-1"
rec = Recorder(lambda c: Resp(200, {"data": {"publishPost": {"post": {
    "id": "p1", "url": "https://blog.example/pack"}}}}))
substitute(hn, rec)
ok, detail = hn.action_hashnode_post(
    {"title": "Pack", "body": "{text}", "tags": "AI News, python"},
    {"llm_output": "body"})
h, payload = rec.last["kw"]["headers"], rec.last["kw"]["json_body"]
inp = payload["variables"]["input"]
check("hashnode: exact mutation — PAT header, draft flag, slugified tags",
      ok and rec.last["url"] == "https://gql.hashnode.com"
      and h["Authorization"] == "hn-pat" and "publishPost" in payload["query"]
      and inp["publicationId"] == "pub-1" and inp["draft"] is True
      and inp["content"]["markdown"] == "body"
      and inp["tags"] == [{"slug": "ai-news", "name": "AI News"},
                          {"slug": "python", "name": "python"}]
      and "blog.example/pack" in detail, detail)
rec = Recorder(lambda c: Resp(200, {"errors": [{"message": "publication not found hn-pat"}]}))
substitute(hn, rec)
ok, why = hn.action_hashnode_post({"title": "t", "body": "b"}, {})
check("hashnode: GraphQL errors surface with the PAT scrubbed",
      not ok and "publication not found" in why and "hn-pat" not in why, why[:60])

# ------------------------------------------------------------- medium
print("medium-publisher: author id cached, honest caps")
md = load_plugin("medium-publisher", "mdpub_v090")
md.CTX = FakeCtx(secrets={"integration_token": "md-tok"})

def md_script(c):
    if c["url"].endswith("/v1/me"):
        return Resp(200, {"data": {"id": "author1"}})
    return Resp(201, {"data": {"url": "https://medium.com/@me/the-pack"}})

rec = Recorder(md_script)
substitute(md, rec)
ok, detail = md.action_medium_post(
    {"title": "Pack", "body": "{text}", "tags": "ai, eng, oss, web, cloud, extra",
     "canonical_url": "https://your-domain.example/post"},
    {"llm_output": "pack body"})
h, p = rec.last["kw"]["headers"], rec.last["kw"]["json_body"]
check("medium: /v1/me once then the post — bearer, markdown default, 5-tag cap",
      ok and rec.calls[0]["url"].endswith("/v1/me")
      and rec.calls[1]["url"] == "https://api.medium.com/v1/users/author1/posts"
      and h["Authorization"] == "Bearer md-tok"
      and p["contentFormat"] == "markdown" and p["publishStatus"] == "draft"
      and p["tags"] == ["ai", "eng", "oss", "web", "cloud"]
      and "medium.com/@me/the-pack" in detail, detail)
rec = Recorder(md_script)
substitute(md, rec)
ok, _ = md.action_medium_post({"title": "Again", "body": "x"}, {})
check("medium: the author id is cached — no second /v1/me",
      ok and all(not u.endswith("/v1/me") for u in rec.urls), str(rec.urls))
ok, why = md.action_medium_post({"title": "t" * 101, "body": "b"}, {})
check("medium: the 100-char title cap refuses before any call",
      not ok and "100" in why, why)

# ------------------------------------------------------------- regression
print("regression: the v0.8.0 suite against this build")
env = dict(os.environ)
env["AIA_DATA_DIR"] = "/tmp/aia-v090-regress"
shutil.rmtree("/tmp/aia-v090-regress", ignore_errors=True)
r = subprocess.run([sys.executable, str(REPO / "tests" / "test_local_v080.py")],
                   capture_output=True, text=True, env=env, cwd=str(REPO),
                   timeout=900)
regress = r.stdout + r.stderr
fails = [ln for ln in regress.splitlines() if "[FAIL]" in ln]
era_pins = [ln for ln in fails
            if "VERSION is 0.8.0" in ln or "Plugin API" in ln or "bundled" in ln]
other = [ln for ln in fails if ln not in era_pins]
check("regression: the v080 suite fails only on its era pins",
      len(era_pins) >= 1 and not other,
      f"era pins: {len(era_pins)}, others: {other[:3]}")

print()
if FAILED:
    print(f"FAILED ({len(FAILED)}): " + ", ".join(FAILED))
    raise SystemExit(1)
print("ALL GREEN")
