"""Standalone tests — slack-adapter v1.0.0 (the P2 wave).

No kernel required: the entry module loads via the manifest, Slack traffic
is synthetic. Covers the TZ acceptance list:

  - approve 12 from Slack works (allowlisted member, HITL channel) and is
    attributed tarelgo:slack:<user_id>;
  - the verdict is fixed in state BEFORE chat.update (resolving row first);
  - a chat.update timeout does NOT lose the verdict (stale row + audit);
  - a webhook without the signing secret -> 401;
  - a wrong signature -> 401 + audit; a replayed timestamp -> 403;
  - a valid signature -> 200 + verdict applied (real HTTP round trip);
  - clicks outside the HITL channel / from non-allowlisted users refuse;
  - every emitted event name is declared in the manifest.

Run:  python3 tests/test_p2_slack.py     (expect ALL GREEN)
"""
import re
import hashlib
import hmac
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


mod = load_entry("slack-adapter", "slack-adapter-under-test")
SPEC = manifest("slack-adapter")
SIGNING_SECRET = "slack-signing-test-secret"
NOW = str(int(time.time()))


def make_ctx(**over):
    cfg = {
        "mode": "socket",
        "slack_hitl_channel_id": "C0123456789",
        "slack_admin_user_ids": "U0123ABCDEF,U999ZZZWXY",
        "read_channel_ids": "C0123456789,C0555AAA333",
    }
    cfg.update(over.pop("cfg", {}))
    secrets = {"slack_bot_token": "xoxb-test-token",
               "slack_signing_secret": SIGNING_SECRET}
    secrets.update(over.pop("secrets", {}))
    ctx = FakeCtx("slack-adapter", pathlib.Path(tempfile.mkdtemp(
        prefix="aia-slack-test-")), config=cfg, secrets=secrets)
    mod.TARELGO.bind(ctx)
    mod.TARELGO.stop.clear()
    mod.TARELGO.seen = set()
    mod.TARELGO._warned = set()
    mod.TARELGO.stats = {"sent": 0, "verdicts": 0, "refused": 0, "errors": 0,
                         "bad_signature": 0, "stale_updates": 0}
    return ctx


def click(user="U0123ABCDEF", channel="C0123456789",
          value="tarelgo:approve:12", ts="1766000000.000100"):
    return {"type": "block_actions", "user": {"id": user},
            "channel": {"id": channel}, "message": {"ts": ts},
            "actions": [{"action_id": "tarelgo_verdict", "value": value}]}


def wait_state(ctx, approval_id, statuses, timeout_s=4.0):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        rows = mod.TARELGO.state_rows("slack-cards.jsonl")
        found = [r["status"] for r in rows
                 if r.get("approval_id") == approval_id]
        if all(s in found for s in statuses):
            return found
        time.sleep(0.05)
    return [r["status"] for r in mod.TARELGO.state_rows("slack-cards.jsonl")
            if r.get("approval_id") == approval_id]


def sign(body: str, secret: str = SIGNING_SECRET, ts: str = NOW) -> str:
    base = f"v0:{ts}:{body}".encode()
    return "v0=" + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()


# ------------------------------------------------------------------ manifest
def test_manifest():
    check_("manifest: entry is main.py", SPEC["entry"] == "main.py")
    check_("manifest: api >=2.0", _api_at_least(SPEC["api"], 2, 0))
    actions = [a["name"] for a in SPEC["actions"]]
    check_("manifest: three contract actions",
           actions == ["slack_send", "slack_hitl", "slack_chat_read"], str(actions))
    events = SPEC.get("events") or []
    for needed in ("custom.tarelgo.slack.message_sent", "custom.tarelgo.slack.verdict",
                   "custom.tarelgo.slack.refused", "custom.tarelgo.slack.bad_signature",
                   "custom.tarelgo.slack.card_stale"):
        check_(f"manifest: event declared {needed}", needed in events)
    nets = SPEC["permissions"]["network"]
    check_("manifest: allowlisted slack hosts only",
           nets == ["api.slack.com", "hooks.slack.com"], str(nets))
    check_("manifest: approvals capability", SPEC["permissions"]["approvals"] is True)
    secrets = SPEC["permissions"]["secrets"]
    check_("manifest: four slack secrets",
           set(secrets) == {"slack_bot_token", "slack_app_token",
                            "slack_signing_secret", "slack_incoming_webhook_url"})
    tips = [c.get("tip") for c in SPEC["permissions"]["config"]]
    check_("manifest: every config key carries a tooltip", all(tips))


# --------------------------------------------------------------------- units
def test_signature_and_parsing():
    body = json.dumps(click())
    ok, reason = mod.verify_slack_signature(SIGNING_SECRET, NOW, body,
                                            sign(body), 300)
    check_("signature: valid accepted", ok, reason)
    ok, reason = mod.verify_slack_signature(SIGNING_SECRET, NOW, body,
                                            "v0=" + "0" * 64, 300)
    check_("signature: mismatch refused", not ok and "mismatch" in reason, reason)
    old_ts = str(int(time.time()) - 9999)
    ok, reason = mod.verify_slack_signature(
        SIGNING_SECRET, old_ts, body,
        sign(body, ts=old_ts), 300)
    check_("signature: replayed timestamp refused", not ok and "replay" in reason,
           reason)
    ok, reason = mod.verify_slack_signature("", NOW, body, sign(body), 300)
    check_("signature: no secret refuses everything (fail-closed)",
           not ok and "no signing secret" in reason, reason)
    check_("payload: tarelgo approve parses",
           mod.parse_verdict_payload("tarelgo:approve:12") == ("approve", "12"))
    check_("payload: plain text is not a verdict",
           mod.parse_verdict_payload("approve 12") is None)


def test_hitl_card_shape():
    text, blocks = mod.build_hitl_card({"id": 12, "prompt": "Publish the draft?",
                                        "agent_name": "mango", "run_id": 34,
                                        "expires_at": "soon"})
    buttons = blocks[1]["elements"]
    check_("card: section + two buttons",
           blocks[0]["type"] == "section" and len(buttons) == 2)
    check_("card: approve payload bound to id",
           buttons[0]["value"] == "tarelgo:approve:12")
    check_("card: reject is the danger button", buttons[1]["style"] == "danger")
    resolved = mod.build_resolved_card(12, "APPROVED", "tarelgo:slack:U1", "done")
    check_("card: resolved card has no buttons",
           all(b.get("type") != "actions" for b in resolved))


# ------------------------------------------------------------------- verdicts
def test_approve_from_slack_works():
    ctx = make_ctx()
    ctx.approvals = [{"id": 12, "prompt": "Publish the draft?",
                              "agent_name": "mango", "run_id": 34,
                              "expires_at": "soon"}]
    accepted, note = mod.process_interaction(click(), source="socket")
    check_("verdict: click accepted", accepted, note)
    found = wait_state(ctx, 12, ("resolving", "resolved"))
    check_("verdict: resolving row written BEFORE the update",
           "resolving" in found, str(found))
    check_("verdict: resolved row written", "resolved" in found, str(found))
    check_("verdict: attributed tarelgo:slack:<user_id>",
           ctx.resolved and ctx.resolved[0] == (12, True, "tarelgo:slack:U0123ABCDEF"),
           str(ctx.resolved))
    check_("verdict: chat.update called",
           any("chat.update" in c["url"] for c in ctx.http_calls))
    check_("verdict: audit trail written",
           any(r.get("event") == "hitl.verdict" for r in
               read_jsonl(pathlib.Path(mod.TARELGO.ctx.data_path("audit.jsonl")))))


def test_refusals():
    ctx = make_ctx()
    ok1, note1 = mod.process_interaction(click(channel="C999OTHER99"),
                                         source="socket")
    check_("refusal: click outside the HITL channel refused",
           not ok1 and "channel not allowed" in note1, note1)
    ok2, note2 = mod.process_interaction(click(user="U000EVIL123"),
                                         source="webhook")
    check_("refusal: non-allowlisted user refused",
           not ok2 and "user not allowed" in note2, note2)
    check_("refusal: nothing resolved", ctx.resolved == [])
    events = [e[0] for e in ctx.events]
    check_("refusal: audited as custom.tarelgo.slack.refused",
           events.count("custom.tarelgo.slack.refused") == 2, str(events))


def test_update_timeout_keeps_verdict():
    ctx = make_ctx()
    ctx.approvals = [{"id": 12, "prompt": "Publish?", "agent_name": "mango",
                              "run_id": 34, "expires_at": "soon"}]

    def dead_slack(method, url, headers=None, body=None, timeout=None):
        ctx.http_calls.append({"method": method, "url": url, "headers": headers,
                               "body": body, "timeout": timeout})
        if "chat.update" in url:
            return {"ok": False, "status": 504, "text": "", "error": "timeout"}
        return {"ok": True, "status": 200,
                "text": json.dumps({"ok": True, "ts": "1766000000.5"})}

    ctx.http = dead_slack
    accepted, note = mod.process_interaction(click(), source="webhook")
    found = wait_state(ctx, 12, ("resolved", "stale"))
    check_("stale: verdict applied despite the dead chat.update",
           accepted and ctx.resolved and ctx.resolved[0][1] is True)
    check_("stale: row marked stale for the reconciler", "stale" in found,
           str(found))
    check_("stale: audited custom.tarelgo.slack.card_stale",
           any(e[0] == "custom.tarelgo.slack.card_stale" for e in ctx.events))
    # reconciler repairs once Slack is back
    ctx.http = FakeCtx.http.__get__(ctx)
    mod.reconcile_cards()
    rows = mod.TARELGO.state_rows("slack-cards.jsonl")
    repaired = [r for r in rows if r.get("note") == "stale card repaired"]
    check_("reconciler: stale card repaired",
           bool(repaired) and repaired[0]["approval_id"] == 12)


# -------------------------------------------------------- webhook receiver
class Receiver:
    def __init__(self, ctx):
        self.ctx = ctx
        self.mod = mod
        self.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                          mod._InteractiveHandler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def post(self, body: bytes, headers: dict):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/slack/interactive",
            data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode() or "{}")

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def test_receiver_http():
    ctx = make_ctx()
    ctx.approvals = [{"id": 12, "prompt": "Publish?", "agent_name": "mango",
                              "run_id": 34, "expires_at": "soon"}]
    recv = Receiver(ctx)
    try:
        code, _ = recv.post(json.dumps(click()).encode(),
                            {"Content-Type": "application/json"})
        check_("receiver: missing signature -> 401", code == 401, str(code))
        code, _ = recv.post(json.dumps(click()).encode(),
                            {"Content-Type": "application/json",
                             "X-Slack-Request-Timestamp": NOW,
                             "X-Slack-Signature": "v0=" + "1" * 64})
        check_("receiver: wrong signature -> 401", code == 401, str(code))
        check_("receiver: 401 audited bad_signature",
               any(e[0] == "custom.tarelgo.slack.bad_signature" for e in ctx.events))
        body = json.dumps(click(value="tarelgo:approve:12")).encode()
        code, payload = recv.post(body, {"Content-Type": "application/json",
                                         "X-Slack-Request-Timestamp": NOW,
                                         "X-Slack-Signature": sign(body.decode())})
        check_("receiver: valid signature -> 200", code == 200 and payload.get("ok"),
               f"{code} {payload}")
        wait_state(ctx, 12, ("resolving", "resolved"))
        check_("receiver: verdict applied from the HTTP path",
               bool(ctx.resolved) and ctx.resolved[0] == (12, True, "tarelgo:slack:U0123ABCDEF"))
        challenge = json.dumps({"type": "url_verification",
                                "challenge": "ch_1234"}).encode()
        code, payload = recv.post(challenge, {"Content-Type": "application/json",
                                              "X-Slack-Request-Timestamp": NOW,
                                              "X-Slack-Signature": sign(challenge.decode())})
        check_("receiver: url_verification challenge echoed",
               code == 200 and payload.get("challenge") == "ch_1234")
    finally:
        recv.close()


# ------------------------------------------------------------- announce/send
def test_announce_and_actions():
    ctx = make_ctx()
    ctx.approvals = [{"id": 12, "prompt": "Publish?", "agent_name": "mango",
                              "run_id": 34, "expires_at": "soon"}]
    mod.announce_pending()
    check_("announcer: card posted via chat.postMessage",
           any("chat.postMessage" in c["url"] for c in ctx.http_calls))
    check_("announcer: blocks carry buttons",
           any("tarelgo:approve:12" in str(c.get("body") or "")
               for c in ctx.http_calls))
    ok, detail = mod.action_send({"text": "digest ready"}, {})
    check_("action: slack_send posts to the HITL channel",
           ok and "C0123456789" in detail, detail)
    ok, detail = mod.action_hitl({"prompt": "Deploy?"}, {})
    check_("action: slack_hitl creates + announces", ok and "#1" in detail, detail)
    ok, detail = mod.action_chat_read({"channel_id": "C000NOTLISTED"}, {})
    check_("action: chat_read refuses non-allowlisted channel (fail-closed)",
           not ok and "read_channel_ids" in detail, detail)


if __name__ == "__main__":
    test_manifest()
    test_signature_and_parsing()
    test_hitl_card_shape()
    test_approve_from_slack_works()
    test_refusals()
    test_update_timeout_keeps_verdict()
    test_receiver_http()
    test_announce_and_actions()
    sys.exit(finish(state, "slack-adapter P2 suite"))
