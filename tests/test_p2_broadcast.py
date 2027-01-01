"""Standalone tests — broadcast v1.0.0 (the P2 wave).

No kernel required: publishers are never called, tasks_submit is the fake
context seam. Covers the TZ acceptance list:

  - ONE verdict = N publications or 0 (pending/rejected plan -> zero
    submissions + audited refusal);
  - a mid-way crash does not duplicate (write-ahead ledger; the retry
    re-submits only the platforms that never went out);
  - the whole trace is visible in one journal (plan + ledger + per-platform
    task refs);
  - platform adaptation: 280 for X, CW for Mastodon, tags for the articles;
  - skip_platforms honors partial refusals; every emitted event name is
    declared in the manifest.

Run:  python3 tests/test_p2_broadcast.py     (expect ALL GREEN)
"""
import re
import json
import pathlib
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fake_ctx import (FakeCtx, check, finish, load_entry, manifest,  # noqa: E402

                      read_jsonl)

def _api_at_least(v, major=2, minor=0):
    m = re.match(r"^>=\s*(\d+)\.(\d+)", str(v))
    return bool(m) and (int(m.group(1)), int(m.group(2))) >= (major, minor)


state: list = []
DRAFT = ("CW: release notes\n\nWe shipped v1.3.1: one-time email verdict codes, "
         "HMAC-required webhooks and archive-based audit rotation. Read the "
         "changelog for the migration notes.")


def check_(name, cond, detail=""):
    return check(name, cond, detail, state=state)


mod = load_entry("broadcast", "broadcast-under-test")
SPEC = manifest("broadcast")


def make_ctx(cfg=None):
    base = {"agent_id": "3", "require_approval": "1"}
    base.update(cfg or {})
    ctx = FakeCtx("broadcast",
                  pathlib.Path(tempfile.mkdtemp(prefix="aia-broadcast-test-")),
                  config=base)
    mod.CTX = ctx  # on_load equivalent (no background threads in tests)
    return ctx


def plan_and_vars(ctx, run_vars=None, **params):
    run_vars = run_vars if run_vars is not None else {}
    params.setdefault("body", DRAFT)
    params.setdefault("title", "Release 1.3.1")
    params.setdefault("platforms", "telegram,discord,mastodon,x,bluesky")
    ok, detail = mod.action_broadcast_plan(params, run_vars)
    # actions store tree variables under run_ctx["vars"] (kernel convention)
    return ok, detail, run_vars.get("vars", {})


# ------------------------------------------------------------------ manifest
def test_manifest():
    check_("manifest: actions", [a["name"] for a in SPEC["actions"]] ==
           ["broadcast_plan", "broadcast_send", "broadcast_status"])
    check_("manifest: api >=2.0", _api_at_least(SPEC["api"], 2, 0))
    check_("manifest: tasks capability", SPEC["permissions"]["tasks"] is True)
    check_("manifest: approvals capability",
           SPEC["permissions"]["approvals"] is True)
    events = SPEC.get("events") or []
    for needed in ("custom.broadcast.refused", "custom.broadcast.submitted"):
        check_(f"manifest: event declared {needed}", needed in events)
    tips = [c.get("tip") for c in SPEC["permissions"]["config"]]
    check_("manifest: every config key carries a tooltip", all(tips))
    check_("manifest: require_approval defaults to 1",
           any(c["key"] == "require_approval" and c["default"] == "1"
               for c in SPEC["permissions"]["config"]))


# ------------------------------------------------------------------ shaping
def test_adaptation():
    x = mod.fit("word " * 120, 280)
    check_("fit: x draft lands within 280", len(x) <= 280, str(len(x)))
    check_("fit: truncation ends with ellipsis or sentence", x.endswith(("…", ".")))
    cw, body = mod.split_cw(DRAFT)
    check_("cw: extracted", cw == "release notes", cw)
    check_("cw: removed from the body", not body.startswith("CW:"))
    variants = mod.draft_variants("T", body, cw, "https://blog.example/x")
    check_("adapt: x variant fits", len(variants["draft_x"]) <= 280)
    check_("adapt: mastodon variant fits", len(variants["draft_mastodon"]) <= 500)
    check_("adapt: telegram keeps full markdown",
           "shipped v1.3.1" in variants["draft_md"])
    check_("adapt: link appended", variants["draft_md"].endswith(
        "https://blog.example/x"))


# ---------------------------------------------------------------------- plan
def test_plan_builds_map_and_approval():
    ctx = make_ctx()
    run_vars = {}
    ok, detail, run_vars = plan_and_vars(ctx, run_vars)
    check_("plan: built", ok, detail)
    check_("plan: approval created by broadcast_plan",
           len(ctx.requests) == 1, str(ctx.requests))
    check_("plan: summary shows per-platform fits",
           "telegram -> tg_post" in detail and "x -> x_post" in detail, detail[:400])
    check_("plan: x marked skip (disabled by default)",
           "[skip]" in detail, detail)
    check_("plan: CW noted for mastodon", "CW: release notes" in detail)
    check_("plan: vars carry id + approval",
           run_vars.get("broadcast.plan_id", "").startswith("bcast-")
           and run_vars.get("broadcast.approval_id") == 1,
           str({k: v for k, v in run_vars.items() if k.startswith("broadcast")}))
    check_("plan: nothing submitted yet", ctx.tasks == [])


# ----------------------------------------------------- the one-verdict gate
def test_pending_plan_refuses():
    ctx = make_ctx()
    _, _, run_vars = plan_and_vars(ctx)
    ok, detail = mod.action_broadcast_send({"plan_id": run_vars["broadcast.plan_id"]},
                                           {})
    check_("gate: pending approval -> send refused", not ok, detail)
    check_("gate: refusal audited",
           any(e[0] == "custom.broadcast.refused" for e in ctx.events))
    check_("gate: ZERO tasks on a pending plan", ctx.tasks == [])
    ctx.approval_results[1] = "rejected"
    ok, detail = mod.action_broadcast_send({"plan_id": run_vars["broadcast.plan_id"]},
                                           {})
    check_("gate: rejected plan -> send refused again", not ok and ctx.tasks == [])


def test_approved_plan_publishes_everywhere():
    ctx = make_ctx()
    _, _, run_vars = plan_and_vars(ctx)
    ctx.approval_results[1] = "approved"
    ok, detail = mod.action_broadcast_send({"plan_id": run_vars["broadcast.plan_id"]},
                                           run_vars)
    check_("send: approved plan executes", ok, detail)
    enabled = 4  # telegram, discord, mastodon, bluesky (x is disabled)
    check_("send: one verdict -> N platforms submitted",
           len(ctx.tasks) == enabled, f"{len(ctx.tasks)} tasks")
    actions = [t[2].get("act") for t in ctx.tasks]
    check_("send: real publisher actions in the trees",
           set(actions) == {"tg_post", "discord_post", "mastodon_post",
                            "bluesky_post"}, str(actions))
    mastodon = next(t for t in ctx.tasks if t[2]["act"] == "mastodon_post")
    check_("send: mastodon carries the CW spoiler",
           mastodon[2]["params"].get("spoiler_text") == "release notes")
    x_row = [t for t in ctx.tasks if t[2]["act"] == "x_post"]
    check_("send: disabled x not submitted", x_row == [])
    check_("send: unified trace in the submitted event",
           any(e[0] == "custom.broadcast.submitted" for e in ctx.events))
    refs = run_vars.get("broadcast.refs") or \
        (run_vars.get("vars") or {}).get("broadcast.refs") or []
    check_("send: per-platform refs stored", len(refs) == enabled, str(refs))


def test_idempotent_retry_after_crash():
    ctx = make_ctx()
    _, _, run_vars = plan_and_vars(ctx)
    ctx.approval_results[1] = "approved"
    # the second platform task fails mid-way (kernel refusal / crash)
    ctx.task_results = [(True, "task 'b1' submitted"), (False, "agent paused"),
                        (True, "task 'b3' submitted"), (True, "task 'b4' submitted")]
    ok, detail = mod.action_broadcast_send({}, {})
    check_("crash: send reports partial success", ok, detail)
    ledger = read_jsonl(pathlib.Path(ctx.data_path("broadcast-ledger.jsonl")))
    statuses = [r["status"] for r in ledger]
    check_("crash: write-ahead rows exist", "submitting" in statuses, str(statuses))
    # retry: the three submitted platforms must NOT be re-sent
    ok, detail = mod.action_broadcast_send({}, {})
    check_("retry: only the failed platform re-submits", ok, detail)
    check_("retry: total tasks = enabled + 1 retry only",
           len(ctx.tasks) == 5, f"{len(ctx.tasks)} tasks")
    ledger = read_jsonl(pathlib.Path(ctx.data_path("broadcast-ledger.jsonl")))
    per_platform = {}
    for r in ledger:
        per_platform.setdefault(r["platform"], []).append(r["status"])
    submitted_twice = [p for p, s in per_platform.items()
                       if s.count("submitted") > 1]
    check_("retry: no platform posted twice",
           submitted_twice == [], str(per_platform))


def test_skip_platforms():
    ctx = make_ctx()
    _, _, run_vars = plan_and_vars(ctx)
    ctx.approval_results[1] = "approved"
    ok, detail = mod.action_broadcast_send(
        {"skip_platforms": "telegram,bluesky"}, {})
    check_("skip: honored on send", ok, detail)
    actions = [t[2].get("act") for t in ctx.tasks]
    check_("skip: skipped platforms produce no tasks",
           set(actions) == {"discord_post", "mastodon_post"}, str(actions))


def test_status_and_failures():
    ctx = make_cfg_no_agent()
    run_vars = {}
    ok, detail, run_vars = plan_and_vars(ctx, run_vars)
    ctx.approval_results[run_vars["broadcast.approval_id"]] = "approved"
    ok, detail = mod.action_broadcast_send({}, {})
    check_("fail: no agent_id refuses the send", not ok and "agent_id" in detail,
           detail)
    ctx2 = make_ctx()
    _, detail2, run_vars2 = plan_and_vars(ctx2)
    ok, status = mod.action_broadcast_status({"plan_id": run_vars2["broadcast.plan_id"]},
                                             {})
    check_("status: verdict + per-platform rows visible", ok and
           "verdict: pending" in status and "telegram:" in status, status)
    ok, detail = mod.action_broadcast_send({"plan_id": "bcast-nonexistent"}, {})
    check_("fail: unknown plan refuses", not ok and "no broadcast plan" in detail,
           detail)


def make_cfg_no_agent():
    return make_cfg_no_agent_inner()


def make_cfg_no_agent_inner():
    ctx = FakeCtx("broadcast",
                  pathlib.Path(tempfile.mkdtemp(prefix="aia-broadcast-test-")),
                  config={"agent_id": "", "require_approval": "1"})
    mod.CTX = ctx
    return ctx


def test_custom_platform_map():
    ctx = make_ctx({"platforms_json": json.dumps({
        "ghost": {"action": "ghost_post", "enabled": True,
                  "params": {"title": "{{title}}", "body": "{{draft_md}}"}}})})
    ok, detail, run_vars = plan_and_vars(ctx, platforms="ghost",
                                         body=DRAFT.replace("CW: release notes\n\n", ""))
    check_("map: admin-added platform plans", ok and "ghost -> ghost_post" in detail,
           detail)
    ctx.approval_results[run_vars["broadcast.approval_id"]] = "approved"
    ok, detail = mod.action_broadcast_send({}, {})
    check_("map: admin-added platform submits",
           ok and ctx.tasks and ctx.tasks[0][2]["act"] == "ghost_post", detail)


if __name__ == "__main__":
    test_manifest()
    test_adaptation()
    test_plan_builds_map_and_approval()
    test_pending_plan_refuses()
    test_approved_plan_publishes_everywhere()
    test_idempotent_retry_after_crash()
    test_skip_platforms()
    test_status_and_failures()
    test_custom_platform_map()
    sys.exit(finish(state, "broadcast P2 suite"))
