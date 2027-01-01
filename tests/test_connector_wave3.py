"""Standalone tests — the connector wave 3 (connector-guard +
connector-scheduler).

Loads the two plugins directly (no kernel) through the shared FakeCtx and
asserts the contract of the wave:

  connector-guard
    - manifest contract (name shape, tooltips <= 300 chars, declared
      events = fleet failure vocabulary + catalogue plugin.failed +
      custom.connector.guard.* emissions, action_ functions exist);
    - passive storm detection: N refusal events inside the window raise
      custom.connector.guard.alert + .storm exactly once, then the
      cooldown suppresses; webhook rejects count into their own bucket;
    - mute: guard_mute silences alerts (events keep counting), 0 minutes
      unmutes;
    - bridge probes: loopback-only enforcement in code, fresh probe via
      ctx.http on guard_check, bridge_down alert on a dead bridge;
    - pool sweeps: one single-action kernel task per known connector
      (fb_accounts / ig_accounts / tt_accounts / reels_accounts /
      dolphin_status), the daily budget respected, in-flight probes
      finalized through tasks_status (ok -> sweep ok, fail -> sweep_fail
      alert), agent pick from pride_list with the config override;
    - alerts through notify-hub as a kernel task (notify_send tree) when
      guard_alert_channel is set — and no such task when it is not;
    - guard_overview / guard_history shapes and run vars.

  connector-scheduler
    - manifest contract (same rig);
    - enqueue validation: unknown platform, action outside the default
      working set, oversized params, unparsable run_at — all refuse with
      a human message; relative/absolute/time-of-day run_at parse;
    - dedupe: identical pending job refuses (double-post guard), identical
      completed job skips quietly, cancelled job frees the hash;
    - queue cap refuses loudly;
    - the pacing ladder at release time: per-account min gap, platform
      hourly cap, account daily cap (defers to tomorrow), quiet hours
      (overnight window), jitter off = exact deferral times;
    - releases are REAL kernel tasks: tree {act: action, params: params},
      task id parsed back, released event, in_flight state;
    - kernel refusals (kill switch / task cap) defer the job loudly and
      nothing is lost;
    - finalize: run ok -> done; run fail -> retry with backoff, then
      failed after max_attempts;
    - per-job HITL: approval requested when DUE (not at enqueue), pending
      stays, approved releases, rejected/missing (silence) cancels;
    - cancel by id and by group tag (approval resolved REJECTED too);
    - sched_stats / sched_queue shapes + run vars; auto-tick worker off
      by default, starts and stops cleanly when enabled.

Run:  python3 tests/test_connector_wave3.py     (expect ALL GREEN)
"""
import json
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fake_ctx import FakeCtx, check, finish, load_module  # noqa: E402

state: list = []


def check_(name, cond, detail=""):
    return check(name, cond, detail, state=state)


GUARD = "connector-guard"
SCHED = "connector-scheduler"
import re  # noqa: E402
import yaml  # noqa: E402

def _api_at_least(v, major=2, minor=0):
    m = re.match(r"^>=\s*(\d+)\.(\d+)", str(v))
    return bool(m) and (int(m.group(1)), int(m.group(2))) >= (major, minor)


NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
ACTION_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")

KERNEL_EVENTS = {"plugin.failed", "plugin.loaded", "plugin.unloaded"}

mods = {}
for name in (GUARD, SCHED):
    print(f"== {name}: manifest contract")
    spec = yaml.safe_load((HERE.parent / "plugins" / name / "plugin.yaml"
                           ).read_text(encoding="utf-8"))
    check_(f"{name}: manifest name matches folder", spec["name"] == name)
    check_(f"{name}: name shape ok", bool(NAME_RE.match(spec["name"])))
    check_(f"{name}: api gate >=2.0", _api_at_least(str(spec.get("api")), 2, 0))
    check_(f"{name}: on_failure valid",
           spec.get("on_failure") in ("fail-open", "fail-closed"))
    check_(f"{name}: priority in range",
           isinstance(spec.get("priority", 500), int)
           and 0 <= spec.get("priority", 500) <= 1000)
    tips = [(c.get("key"), c.get("tip", "")) for c in
            (spec.get("permissions") or {}).get("config") or []]
    check_(f"{name}: every config key has a tooltip",
           bool(tips) and all(t for _, t in tips))
    check_(f"{name}: tooltips <= 300 chars (API 1.2 cap)",
           all(len(t) <= 300 for _, t in tips))
    events = spec.get("events") or []
    check_(f"{name}: events are custom.* or kernel catalogue", all(
        e.startswith("custom.") or e in KERNEL_EVENTS for e in events))
    perms = spec.get("permissions") or {}
    check_(f"{name}: tasks+pride declared for kernel tasks",
           bool(perms.get("tasks")) and bool(perms.get("pride")))
    mod = load_module(name, f"mod_{name.replace('-', '_')}")
    mods[name] = mod
    for act in spec.get("actions") or []:
        check_(f"{name}: action {act['name']} shape ok",
               bool(ACTION_RE.match(act["name"])))
        check_(f"{name}: action_{act['name']} exists in plugin.py",
               callable(getattr(mod, f"action_{act['name']}", None)))
    src = (HERE.parent / "plugins" / name / "plugin.py").read_text(
        encoding="utf-8")
    check_(f"{name}: no hardcoded tokens (heuristic scan)",
           not re.search(r"(EAAB|sk-[A-Za-z0-9]{16}|xoxb-)", src))
    print()

# ================================================== connector-guard
mod = mods[GUARD]


def fresh_guard(config=None, secrets=None):
    ctx = FakeCtx(GUARD, TMP / f"guard-{time.time_ns()}", config or {},
                  secrets or {})
    mod.TARELGO.bind(ctx)
    mod.TARELGO.windows.clear()
    mod.TARELGO.last_event.clear()
    for k in list(mod.TARELGO.stats):
        mod.TARELGO.stats[k] = 0
    return ctx


TMP = HERE.parent / "tests" / ".tmp-wave3"
TMP.mkdir(exist_ok=True)

print("== connector-guard: passive storm detection")
ctx = fresh_guard()
mod.on_load(ctx)
check_("guard: subscribed to the fleet vocabulary",
       len(ctx.subscribed) == len(mod.SUBSCRIBED_EVENTS),
       f"subscribed {len(ctx.subscribed)}")
check_("guard: plugin.failed subscription declared",
       "plugin.failed" in ctx.subscribed)
for i in range(9):
    mod.handle_event({"event": "custom.facebook.refused", "data": {}})
check_("guard: storm below threshold is quiet",
       not [e for e in ctx.events if e[0].endswith(".alert")])
mod.handle_event({"event": "custom.facebook.refused", "data": {}})
alerts = [e for e in ctx.events if e[0] == "custom.connector.guard.alert"]
storms = [e for e in ctx.events if e[0] == "custom.connector.guard.storm"]
check_("guard: 10th refusal fires the storm alert", len(alerts) == 1
       and len(storms) == 1, f"alerts={len(alerts)} storms={len(storms)}")
check_("guard: storm alert names the connector",
       alerts and alerts[0][1].get("connector") == "facebook-connector")
mod.handle_event({"event": "custom.facebook.refused", "data": {}})
check_("guard: cooldown suppresses the repeat",
       len([e for e in ctx.events
            if e[0] == "custom.connector.guard.alert"]) == 1
       and mod.TARELGO.stats["suppressed"] >= 1)
webhooks_before = len([e for e in ctx.events
                       if e[0] == "custom.connector.guard.alert"])
for i in range(10):
    mod.handle_event({"event": "custom.facebook.webhook.rejected_bad_hmac",
                      "data": {"ip": "1.2.3.4"}})
check_("guard: webhook rejects alert under their own key",
       len([e for e in ctx.events
            if e[0] == "custom.connector.guard.alert"]) == webhooks_before + 1)
with open(ctx.data_path("audit.jsonl"), encoding="utf-8") as fh:
    audit = [json.loads(ln) for ln in fh if ln.strip()]
check_("guard: alerts land in the audit journal",
       any(r.get("event") == "alert" for r in audit))
check_("guard: audit lines carry the stamp",
       audit and audit[0].get("stamp") == "tarelgo:connector-guard:v1")
print()

print("== connector-guard: mute")
ctx2 = fresh_guard()
mod.handle_event({"event": "custom.instagram.refused", "data": {}})
ok, detail = mod.action_guard_mute(
    {"connector": "instagram-connector", "minutes": 30}, {})
check_("guard: mute accepted", ok and "muted for 30 min" in str(detail),
       str(detail)[:120])
n_before = mod.TARELGO.stats["alerts"]
mod.TARELGO.windows["instagram-connector"] = {
    "refusals": [time.time()] * 12}
mod._storm_check("instagram-connector")
check_("guard: muted connector stays quiet",
       mod.TARELGO.stats["alerts"] == n_before
       and mod.TARELGO.stats["suppressed"] >= 1)
ok, _ = mod.action_guard_mute({"connector": "instagram-connector",
                               "minutes": 0}, {})
st = mod.TARELGO.load_state()
st.setdefault("alerts", {}).pop("storm_refusals:instagram-connector", None)
mod.TARELGO.save_state(st)
mod._storm_check("instagram-connector")
check_("guard: unmute lets alerts flow again",
       mod.TARELGO.stats["alerts"] == n_before + 1)
print()

print("== connector-guard: bridges")
dead_url = "https://example.com/health"
check_("guard: non-loopback bridge URL refused in code",
       not mod._loopback_only(dead_url))
check_("guard: loopback accepted", mod._loopback_only(
    "http://127.0.0.1:8078/health"))
ctx3 = fresh_guard({"guard_bridges_json": json.dumps(
    [{"name": "facebook", "url": "http://127.0.0.1:8078/health"}]),
    "guard_bridge_interval_sec": "300"})
mod.on_load(ctx3)
ctx3.http_responses.append({"ok": True, "status": 200, "text": "{}",
                            "error": ""})
ok, card = mod.action_guard_check({}, {})
check_("guard: guard_check answers", ok and isinstance(card, dict))
state3 = mod.TARELGO.load_state()
check_("guard: bridge probe recorded ok",
       (state3.get("bridges") or {}).get("facebook", {}).get("ok") is True)
check_("guard: bridge probe used ctx.http loopback",
       ctx3.http_calls and ctx3.http_calls[0]["url"].startswith(
           "http://127.0.0.1:"))
ctx3.http_responses.append({"ok": False, "status": 500, "text": "boom",
                            "error": "boom"})
mod._probe_bridges(state3, force=True)
check_("guard: dead bridge flagged", (state3["bridges"]["facebook"]["ok"]
                                      is False))
check_("guard: card carries fleet rows with health",
       "fleet" in card and card["fleet"] and
       all("health" in r for r in card["fleet"].values()))
check_("guard: overall computed", card.get("overall") in
       ("ok", "quiet", "watch", "degraded", "storm", "down"))
print()

print("== connector-guard: pool sweeps")
ctx4 = fresh_guard({"guard_agent_id": "7",
                    "guard_probe_daily_budget": "30"})
mod.on_load(ctx4)
ok, detail = mod.action_guard_check({"probe_pool": True}, {})
check_("guard: probe_pool accepted", ok, str(detail)[:100])
check_("guard: one kernel task per known connector",
       len(ctx4.tasks) == 5, f"{len(ctx4.tasks)} tasks")
acts = sorted(t[2]["act"] for t in ctx4.tasks)
check_("guard: probe trees hit the pool-status actions",
       acts == ["dolphin_status", "fb_accounts", "ig_accounts",
                "reels_accounts", "tt_accounts"], str(acts))
check_("guard: probes run as the configured agent",
       all(t[0] == 7 for t in ctx4.tasks))
state4 = mod.TARELGO.load_state()
check_("guard: probe budget counted",
       (state4.get("probe_day") or {}).get("count") == 5)
task_id = state4["sweeps"]["facebook-connector"]["task_id"]
check_("guard: in-flight probes recorded",
       state4["sweeps"]["facebook-connector"]["state"] == "in_flight")
ctx4.task_run_results[task_id] = [{"id": 1, "status": "ok",
                                   "finished_at": "now"}]
mod._finalize_sweeps(state4)
check_("guard: ok run finalizes the sweep green",
       state4["sweeps"]["facebook-connector"]["state"] == "ok")
tt_id = state4["sweeps"]["tiktok-connector"]["task_id"]
ctx4.task_run_results[tt_id] = [{"id": 1, "status": "fail",
                                 "error": "agent quarantined"}]
mod._finalize_sweeps(state4)
check_("guard: failed run finalizes the sweep red",
       state4["sweeps"]["tiktok-connector"]["state"] == "failed")
check_("guard: failed sweep fires sweep_fail alert",
       any(e[1].get("kind") == "sweep_fail" and
           e[1].get("connector") == "tiktok-connector"
           for e in ctx4.events if e[0] == "custom.connector.guard.alert"))
ctx5 = fresh_guard({"guard_probe_daily_budget": "2", "guard_agent_id": "7"})
mod.on_load(ctx5)
mod.action_guard_check({"probe_pool": True}, {})
n_after_budget = len(ctx5.tasks)
check_("guard: daily budget respected (2)",
       n_after_budget == 2, f"{n_after_budget} tasks")
ctx6 = fresh_guard({})
mod.TARELGO.ctx = ctx6
ctx6.pride_rows = [
    {"id": 3, "name": "AIA Prime", "breed": "aia", "status": "active"},
    {"id": 9, "name": "AIKI-1", "breed": "aiki", "status": "active"}]
agent, err = mod._pick_agent()
check_("guard: agent picked from pride roster (AIKI first)",
       agent == 9 and not err, f"agent={agent} err={err}")
ctx6.pride_rows = [{"id": 3, "name": "AIA", "breed": "aia",
                    "status": "paused"}]
agent, err = mod._pick_agent()
check_("guard: no active agent -> honest refusal",
       agent is None and "no active agent" in err, str(err)[:80])
print()

print("== connector-guard: notify routing + history + overview")
ctx7 = fresh_guard({"guard_alert_channel": "main", "guard_agent_id": "7"})
mod.on_load(ctx7)
mod.fire_alert("storm_refusals", "facebook-connector", "test storm", {})
notify_tasks = [t for t in ctx7.tasks if t[2]["act"] == "notify_send"]
check_("guard: alert routed through notify-hub as a kernel task",
       len(notify_tasks) == 1
       and notify_tasks[0][2]["params"].get("channel") == "main")
ctx8 = fresh_guard({"guard_alert_channel": "", "guard_agent_id": "7"})
mod.on_load(ctx8)
mod.fire_alert("storm_refusals", "facebook-connector", "test storm", {})
check_("guard: no channel -> no notify task",
       not [t for t in ctx8.tasks if t[2]["act"] == "notify_send"])
ok, hist = mod.action_guard_history({"n": 5}, {})
check_("guard: history reads the audit journal",
       ok and "alert" in str(hist))
run_vars = {}
ok, card = mod.action_guard_overview({}, run_vars)
check_("guard: overview stores {guard} run vars",
       ok and "guard" in run_vars.get("vars", {})
       and run_vars["vars"]["guard"].get("stamp") ==
       "tarelgo:connector-guard:v1")
check_("guard: overview warns about unconfigured bridges",
       any("guard_bridges_json" in w for w in card.get("warnings", [])))
print()

# ================================================== connector-scheduler
smod = mods[SCHED]


def fresh_sched(config=None):
    ctx = FakeCtx(SCHED, TMP / f"sched-{time.time_ns()}", config or {}, {})
    smod.TARELGO.bind(ctx)
    for k in list(smod.TARELGO.stats):
        smod.TARELGO.stats[k] = 0
    return ctx


from contextlib import closing as _closing  # noqa: E402

def q(sql, args=None):
    """One closed read/write against the scheduler queue DB (never holds
    the WAL lock across statements; writes are committed)."""
    with _closing(smod._db()) as con:
        rows = con.execute(sql, args or []).fetchall()
        con.commit()
        return rows


BASE_CFG = {"sched_default_agent_id": "5", "sched_jitter_sec": "0",
            "sched_min_gap_sec": "0", "sched_hourly_cap": "100",
            "sched_daily_cap": "100"}

print("== connector-scheduler: enqueue validation")
ctx = fresh_sched(dict(BASE_CFG))
smod.on_load(ctx)
ok, d = smod.action_sched_enqueue({"platform": "vk", "action": "fb_post",
                                   "params": {}}, {})
check_("sched: unknown platform refused", not ok and "known:" in d, d[:80])
ok, d = smod.action_sched_enqueue({"platform": "facebook",
                                   "action": "fb_metrics", "params": {}}, {})
check_("sched: action outside the default set refused",
       not ok and "default working set" in d, d[:100])
ok, d = smod.action_sched_enqueue({"platform": "facebook",
                                   "action": "fb_post", "params": {}}, {})
check_("sched: valid enqueue accepted", ok, d[:100])
check_("sched: enqueued event emitted",
       any(e[0] == "custom.connector.sched.enqueued" for e in ctx.events))
ok, d = smod.action_sched_enqueue({"platform": "instagram",
                                   "action": "ig_publish",
                                   "params": {"pad": "x" * 9000}}, {})
check_("sched: oversized params refused", not ok and "too large" in d,
       d[:80])
ok, d = smod.action_sched_enqueue({"platform": "instagram",
                                   "action": "ig_publish", "params": {},
                                   "run_at": "next tuesday"}, {})
check_("sched: unparsable run_at refused with guidance",
       not ok and "cannot parse run_at" in d, d[:90])
for raw in ("", "+30m", "+2h", "18:45", "2027-01-05 09:30"):
    ok, _ = smod.action_sched_enqueue({"platform": "facebook",
                                       "action": "fb_post", "params": {},
                                       "run_at": raw,
                                       "dedupe_key": f"ra-{raw}"}, {})
    check_(f"sched: run_at '{raw or '(empty)'}' parses", ok)
print()

print("== connector-scheduler: dedupe + queue cap")
ctx = fresh_sched(dict(BASE_CFG, sched_queue_max="3"))
smod.on_load(ctx)
ok, _ = smod.action_sched_enqueue({"platform": "facebook",
                                   "action": "fb_post",
                                   "params": {"text": "hi"}}, {})
check_("sched: first enqueue ok", ok)
ok, d = smod.action_sched_enqueue({"platform": "facebook",
                                   "action": "fb_post",
                                   "params": {"text": "hi"}}, {})
check_("sched: identical pending job refuses (double-post guard)",
       not ok and "would double-post" in d, d[:110])
ok, _ = smod.action_sched_enqueue({"platform": "facebook",
                                   "action": "fb_post",
                                   "params": {"n": 2}}, {})
check_("sched: distinct job passes dedupe", ok)
ok, _ = smod.action_sched_enqueue({"platform": "facebook",
                                   "action": "fb_post",
                                   "params": {"n": 3}}, {})
check_("sched: third active job fills the cap-3 queue", ok)
ok, d = smod.action_sched_enqueue({"platform": "facebook",
                                   "action": "fb_post",
                                   "params": {"n": 4}}, {})
check_("sched: queue cap refuses loudly", not ok and "queue is full" in d,
       d[:90])
ok, d = smod.action_sched_cancel({"id": 1}, {})
check_("sched: cancel by id works", ok and "cancelled 1" in str(d), str(d)[:60])
ok, d = smod.action_sched_enqueue({"platform": "facebook",
                                   "action": "fb_post",
                                   "params": {"text": "hi"}}, {})
check_("sched: cancelled duplicate frees the hash (re-enqueue ok)", ok,
       d[:90])
print()

print("== connector-scheduler: releases are real kernel tasks")
ctx = fresh_sched(dict(BASE_CFG))
smod.on_load(ctx)
ok, d = smod.action_sched_enqueue({"platform": "instagram",
                                   "account": "main",
                                   "action": "ig_publish",
                                   "params": {"account": "main",
                                              "media_type": "photo",
                                              "image_url": "https://x/y.jpg"},
                                   "run_at": "+0m"}, {})
check_("sched: enqueue for release ok", ok, d[:90])
job_id = json.dumps(ctx.events[-1][1])
jid = json.loads(job_id)["id"]
summary = smod.tick_impl(5)
check_("sched: due job released", summary["released"] == 1, str(summary))
check_("sched: release submitted a kernel task",
       len(ctx.tasks) == 1 and ctx.tasks[0][0] == 5)
check_("sched: task tree carries the connector action",
       ctx.tasks[0][2] == {"act": "ig_publish",
                           "params": {"account": "main",
                                      "media_type": "photo",
                                      "image_url": "https://x/y.jpg"}})
check_("sched: released event emitted with task id",
       any(e[0] == "custom.connector.sched.released"
           and e[1].get("task_id") == 1 for e in ctx.events))
check_("sched: job task name is human-scannable",
       "ig_publish" in ctx.tasks[0][1] and "instagram/main" in ctx.tasks[0][1],
       ctx.tasks[0][1])
run_vars = {}
ok, d = smod.action_sched_queue({"limit": 5}, run_vars)
rows = run_vars["vars"]["sched"]["queue"]
check_("sched: queue shows the in_flight row",
       rows and rows[0]["status"] == "in_flight" and rows[0]["task_id"] == 1)
ctx = fresh_sched(dict(BASE_CFG))
smod.on_load(ctx)
ctx.task_results = [(False, "daily task cap reached for plugin "
                            "'connector-scheduler' (50/50)")]
smod.action_sched_enqueue({"platform": "facebook", "action": "fb_post",
                           "params": {"text": "hi"}, "run_at": "+0m"}, {})
smod.tick_impl(5)
row = q("SELECT status, last_error, not_before FROM jobs "
        "ORDER BY id DESC LIMIT 1")[0]
check_("sched: kernel-refused job stays pending with the reason",
       row["status"] == "pending" and "kernel refused" in row["last_error"],
       str(dict(row))[:120])
check_("sched: refused job retries in the future",
       row["not_before"] > time.time() + 30)
print()

print("== connector-scheduler: finalize ok / retry / failed")
ctx = fresh_sched(dict(BASE_CFG, sched_max_attempts="2",
                       sched_retry_backoff_sec="60"))
smod.on_load(ctx)
smod.action_sched_enqueue({"platform": "facebook", "action": "fb_post",
                           "params": {"text": "a"}, "run_at": "+0m"}, {})
smod.tick_impl(5)
ctx.task_run_results[1] = [{"id": 1, "status": "fail",
                            "error": "RATE_LIMITED"}]
s1 = smod.tick_impl(5)
check_("sched: failed run schedules a retry with backoff",
       s1["retried"] == 1, str(s1))
row = q("SELECT status, attempts, not_before, last_error "
        "FROM jobs ORDER BY id DESC LIMIT 1")[0]
check_("sched: retry row keeps the attempt counter and error",
       row["status"] == "pending" and row["attempts"] == 1
       and "RATE_LIMITED" in row["last_error"])
# backdate the retry moment so the next tick may release again
q("UPDATE jobs SET not_before=? WHERE attempts=1", [time.time() - 1])
smod.tick_impl(5)
check_("sched: retried job released as task #2", len(ctx.tasks) == 2)
ctx.task_run_results[2] = [{"id": 2, "status": "fail",
                            "error": "RATE_LIMITED again"}]
s2 = smod.tick_impl(5)
row = q("SELECT status, attempts FROM jobs "
        "ORDER BY id DESC LIMIT 1")[0]
check_("sched: exhausted retries park the job as failed",
       s2["finalized_failed"] == 1 and row["status"] == "failed"
       and row["attempts"] == 2, f"{s2} {dict(row)}")
check_("sched: failed event emitted",
       any(e[0] == "custom.connector.sched.failed" for e in ctx.events))
ctx = fresh_sched(dict(BASE_CFG))
smod.on_load(ctx)
smod.action_sched_enqueue({"platform": "facebook", "action": "fb_post",
                           "params": {"text": "ok"}, "run_at": "+0m"}, {})
smod.tick_impl(5)
ctx.task_run_results[1] = [{"id": 1, "status": "ok"}]
s3 = smod.tick_impl(5)
check_("sched: ok run finalizes done + event",
       s3["finalized_done"] == 1
       and any(e[0] == "custom.connector.sched.done" for e in ctx.events))
print()

print("== connector-scheduler: the pacing ladder")
ctx = fresh_sched(dict(BASE_CFG, sched_min_gap_sec="900"))
smod.on_load(ctx)
for i in range(2):
    smod.action_sched_enqueue({"platform": "facebook", "account": "main",
                               "action": "fb_post", "params": {"n": i},
                               "run_at": "+0m"}, {})
s = smod.tick_impl(5)
check_("sched: min gap defers the second job of the account",
       s["released"] == 1 and s["deferred_now"] == 1, str(s))
row = q("SELECT not_before, last_error FROM jobs "
        "WHERE status='pending'")[0]
check_("sched: gap deferral lands ~15 min out with the reason",
       row["not_before"] > time.time() + 800
       and "min gap" in row["last_error"], str(dict(row))[:110])

ctx = fresh_sched(dict(BASE_CFG, sched_hourly_cap="1"))
smod.on_load(ctx)
smod.action_sched_enqueue({"platform": "tiktok", "account": "a",
                           "action": "tt_publish_video",
                           "params": {"v": 1}, "run_at": "+0m"}, {})
smod.action_sched_enqueue({"platform": "tiktok", "account": "b",
                           "action": "tt_publish_video",
                           "params": {"v": 2}, "run_at": "+0m"}, {})
s = smod.tick_impl(5)
check_("sched: platform hourly cap defers the other account",
       s["released"] == 1 and s["deferred_now"] == 1 and "hourly cap" in
       q("SELECT last_error FROM jobs WHERE status='pending'")[0]["last_error"],
       str(s))

ctx = fresh_sched(dict(BASE_CFG, sched_daily_cap="1"))
smod.on_load(ctx)
smod.action_sched_enqueue({"platform": "reels", "account": "main",
                           "action": "reels_publish",
                           "params": {"v": 1}, "run_at": "+0m"}, {})
smod.action_sched_enqueue({"platform": "reels", "account": "main",
                           "action": "reels_publish",
                           "params": {"v": 2}, "run_at": "+0m"}, {})
smod.tick_impl(5)
smod.tick_impl(5)
row = q("SELECT not_before, last_error FROM jobs WHERE "
        "status='pending'")[0]
check_("sched: daily cap defers to tomorrow 00:05",
       row["not_before"] > time.time() + 3600
       and "daily cap" in row["last_error"], str(dict(row))[:110])

# quiet hours: a window that certainly contains "now"
lt = time.localtime()
start = time.strftime("%H:%M", time.localtime(time.time() - 120))
end = time.strftime("%H:%M", time.localtime(time.time() + 1800))
ctx = fresh_sched(dict(BASE_CFG, sched_quiet_hours=f"{start}-{end}"))
smod.on_load(ctx)
smod.action_sched_enqueue({"platform": "facebook", "action": "fb_post",
                           "params": {"q": 1}, "run_at": "+0m"}, {})
s = smod.tick_impl(5)
row = q("SELECT not_before, last_error FROM jobs "
        "WHERE status='pending'")[0]
check_("sched: quiet hours defer the due job",
       s["deferred_now"] == 1 and "quiet hours" in row["last_error"],
       f"{s} {dict(row)}")
check_("sched: quiet-hours deferral waits for the window end",
       row["not_before"] >= time.time() + 600)
print()

print("== connector-scheduler: per-job HITL")
ctx = fresh_sched(dict(BASE_CFG))
smod.on_load(ctx)
ok, d = smod.action_sched_enqueue({"platform": "facebook",
                                   "account": "main",
                                   "action": "fb_post",
                                   "params": {"text": "sign me"},
                                   "require_approval": True,
                                   "run_at": "+0m"}, {})
check_("sched: approval job enqueued", ok and
       "approval will be requested when due" in d, d[:100])
s = smod.tick_impl(5)
check_("sched: approval requested at RELEASE time, not enqueue",
       s["released"] == 0 and len(ctx.requests) == 1
       and s["approvals_settled"] == 0, f"{s} reqs={len(ctx.requests)}")
approval_id = ctx.requests[0]["id"]
row = q("SELECT status FROM jobs")[0]
check_("sched: job waits in awaiting_approval",
       row["status"] == "awaiting_approval")
check_("sched: approval_requested event emitted",
       any(e[0] == "custom.connector.sched.approval_requested"
           for e in ctx.events))
smod.tick_impl(5)
row = q("SELECT status FROM jobs")[0]
check_("sched: pending verdict keeps the job waiting",
       row["status"] == "awaiting_approval")
ctx.approval_results[approval_id] = "rejected"
smod.tick_impl(5)
row = q("SELECT status, last_error FROM jobs")[0]
check_("sched: REJECTED verdict cancels the job",
       row["status"] == "cancelled" and "rejected" in row["last_error"])
ctx = fresh_sched(dict(BASE_CFG))
smod.on_load(ctx)
smod.action_sched_enqueue({"platform": "facebook", "action": "fb_post",
                           "params": {"text": "sign me 2"},
                           "require_approval": True, "run_at": "+0m"}, {})
smod.tick_impl(5)
aid2 = ctx.requests[0]["id"]
ctx.approval_results[aid2] = "missing"
smod.tick_impl(5)
row = q("SELECT status FROM jobs")[0]
check_("sched: MISSING verdict (TTL silence) cancels — silence never "
       "approves", row["status"] == "cancelled", row["status"])
ctx = fresh_sched(dict(BASE_CFG))
smod.on_load(ctx)
smod.action_sched_enqueue({"platform": "facebook", "action": "fb_post",
                           "params": {"text": "sign me 3"},
                           "require_approval": True, "run_at": "+0m"}, {})
smod.tick_impl(5)
aid = ctx.requests[0]["id"]
ctx.approval_results[aid] = "approved"
s = smod.tick_impl(5)
check_("sched: APPROVED verdict releases the job the same tick",
       s["released"] == 1 and len(ctx.tasks) == 1, str(s))
print()

print("== connector-scheduler: cancel by group + stats + auto-tick")
ctx = fresh_sched(dict(BASE_CFG))
smod.on_load(ctx)
for i in range(2):
    smod.action_sched_enqueue({"platform": "facebook", "action": "fb_post",
                               "params": {"n": i}, "group": "morning-drop",
                               "run_at": "+1h"}, {})
ok, d = smod.action_sched_cancel({"group": "morning-drop"}, {})
check_("sched: cancel by group wipes the drop",
       ok and "cancelled 2" in str(d), str(d)[:60])
run_vars = {}
ok, d = smod.action_sched_stats({}, run_vars)
st = run_vars["vars"]["sched"]["stats"]
check_("sched: stats counters by status",
       st["by_status"]["cancelled"] == 2 and "caps" in st, str(st)[:120])
check_("sched: stats text is human-scannable", ok and "queue:" in str(d))
ctx = fresh_sched(dict(BASE_CFG))
smod.on_load(ctx)
check_("sched: auto-tick OFF by default", smod._thread is None)
ctx = fresh_sched({"sched_auto_tick": "1",
                   "sched_tick_interval_sec": "5",
                   "sched_default_agent_id": "5", "sched_jitter_sec": "0",
                   "sched_min_gap_sec": "0"})
smod.on_load(ctx)
check_("sched: auto-tick worker starts when enabled",
       smod._thread is not None and smod._thread.is_alive())
smod.on_unload(ctx)
time.sleep(0.1)
check_("sched: on_unload stops the worker",
       smod._thread is None or not smod._thread.is_alive())
print()

print("== wave 3 docs: push README + battery wiring")
root = HERE.parent
# The pack README IS the push doc since the pack repo became the
# plugins source of truth (the wave-3 PUSH file is long gone).
push = root / "README.md"
check_("pack README exists and mentions the repo",
       push.exists() and "tarelgo-aia-plugins" in push.read_text(
           encoding="utf-8")[:2000])
run_all = (root / "tests" / "run_all.sh").read_text(encoding="utf-8")
check_("run_all.sh carries the wave-3 suite",
       "test_connector_wave3.py" in run_all)
changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
check_("CHANGELOG has the 1.5.0-guardsched entry",
       "1.5.0-guardsched" in changelog)
check_("CHANGELOG heads with the newest wave (1.6.0-wave4 on top of 1.5.0)",
       changelog.lstrip().startswith("# Changelog")
       and changelog.find("1.6.0-wave4") < changelog.find("1.5.0-guardsched"))
print()

failed = finish(state, "connector wave 3")
sys.exit(1 if failed else 0)
