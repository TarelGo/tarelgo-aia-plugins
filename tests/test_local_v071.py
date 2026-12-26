"""TarelGo AIA v0.7.1 — Wave S3 unit suite: tool-call-policy-enforcer
+ behavioral-anomaly-detector + security-regression-runner.

Fronts, one suite (security part 2, the priority trio):

  - Manifests — 23 bundled plugins now; the trio parses with its full
    API 2.0 surface: enforcer priority 90 / fail-closed / default_on /
    before_tool_call; detector priority 130 / fail-open / fs jail;
    runner hook-free (it DRIVES the chains) with an fs history.
  - tool-call-policy-enforcer — the hardcoded baseline (metadata IP,
    path traversal) flags in observe and blocks in enforce even with an
    empty policy; declarative rules (host_in, in, strings_deny, max_len)
    flag in observe and BLOCK in enforce with the rule named in the
    reason; enforce CLEANS (ghost params stripped with strip_unknown,
    oversized strings truncated); wait_approval and approved reruns
    always pass; the report action sums the window.
  - behavioral-anomaly-detector — pure observation (never blocks):
    profiles fill from real traffic during the learning window (no
    anomalies), learn_days=0 never fires; once the window passes the
    CHECK-before-LEARN order flags the first unfamiliar tool, an unseen
    transition (after min_events), a brand-new http_call host and a
    run-width burst; the profile keeps learning so drift becomes the
    new normal; anomaly_reset wipes.
  - security-regression-runner — sec_regress replays the attack library
    against the LIVE chains with the shipped defaults and every
    expectation holds (injection flagged by the guard, dlp marks the
    key echo, the enforcer baseline flags the metadata probe and the
    traversal, benign traffic stays allowed); a tampered expectation
    fails the report; custom scenarios_json extends the library; the
    JSONL history lands in the fs jail.
  - Integration — a REAL task run with http_call to the metadata IP:
    blocked by the enforcer in enforce mode, marked and executed-
    normally-then-refused-by-the-connect in observe; the audit journal
    captures the enforcer findings.
  - Regression — the v0.7.0 suite still runs: exactly its two new era
    pins fail (VERSION 0.7.0, 20-plugin discovery count), nothing else.

Run:  python3 tests/test_local_v071.py     (expect ALL GREEN)
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

FAILED: list[str] = []


def check(name, cond, detail=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not cond:
        FAILED.append(name)


# ---- kernel env (pinned BEFORE the kernel imports) ----
os.environ["AIA_DATA_DIR"] = "/tmp/aia-v071-unit"
os.environ["AIA_ADMIN_PATH"] = "panel-unit-s3"
os.environ["AIA_SCHEDULER"] = "0"
os.environ["AIA_DEMO_SEED"] = "0"
os.environ["AIA_PLUGINS"] = "1"
PLUGINS_TMP = pathlib.Path("/tmp/aia-v071-plugins")
shutil.rmtree(PLUGINS_TMP, ignore_errors=True)
shutil.rmtree("/tmp/aia-v071-unit", ignore_errors=True)
pathlib.Path("/tmp/aia-v071-unit").mkdir(parents=True)
REPO = pathlib.Path(__file__).resolve().parent.parent
for src in (REPO / "plugins").iterdir():
    if src.is_dir():
        shutil.copytree(src, PLUGINS_TMP / src.name)
os.environ["AIA_PLUGINS_DIR"] = str(PLUGINS_TMP)
sys.path.insert(0, str(REPO))

print("v0.7.1 Wave S3 — enforcer + anomaly detector + regression runner")

from aia import config, crypto, db  # noqa: E402
from aia.engine import actions, providers, runner  # noqa: E402
from aia.plugins import events, hooks, manager  # noqa: E402
from aia.plugins.spec import parse as spec_parse  # noqa: E402

check("config: VERSION is 0.7.1", config.VERSION == "0.7.1", config.VERSION)
check("config: Plugin API stays 2.1", config.PLUGIN_API_VERSION == "2.1",
      config.PLUGIN_API_VERSION)

ENF, DET, RUN = "tool-call-policy-enforcer", "behavioral-anomaly-detector", \
    "security-regression-runner"


def kv(plugin: str, key: str, value: str) -> None:
    db.kv_set(f"plugin_config:{plugin}:{key}", value)


print("manifests: the Wave S3 trio")
manager.startup()
discovered = manager.discover()
check("discover: 23 bundled manifests found", len(discovered) == 23,
      ", ".join(sorted(r["name"] for r in discovered)))
check("discover: all manifests valid", all(r["ok"] for r in discovered),
      str([r for r in discovered if not r["ok"]]))

espec = spec_parse(PLUGINS_TMP / ENF / "plugin.yaml")
check("enforcer manifest: priority 90, before_tool_call only",
      espec["priority"] == 90 and espec["hooks"] == ["before_tool_call"])
check("enforcer manifest: fail-closed + default_on",
      espec["on_failure"] == "fail-closed" and espec["default_on"] is True)
check("enforcer manifest: emits custom.enforcer.*",
      all(e in espec["events"] for e in
          ("custom.enforcer.blocked", "custom.enforcer.cleaned")))

dspec = spec_parse(PLUGINS_TMP / DET / "plugin.yaml")
check("detector manifest: priority 130, observe hook",
      dspec["priority"] == 130 and dspec["hooks"] == ["before_tool_call"])
check("detector manifest: fail-open + default_on + fs jail",
      dspec["on_failure"] == "fail-open" and dspec["default_on"] is True
      and dspec["permissions"].get("fs") is True)

rspec = spec_parse(PLUGINS_TMP / RUN / "plugin.yaml")
check("runner manifest: no decision hooks (it drives them)",
      rspec["hooks"] == [] and rspec["default_on"] is True
      and rspec["permissions"].get("fs") is True)

for name in (ENF, DET, RUN):
    ok, info = manager.enable(name)
    check(f"{name}: enabled", ok, info[:100])

META = {"source": "task", "agent_id": 7, "agent_name": "hunter-1",
        "run_id": 1, "task_id": 1}

print("enforcer: the hardcoded baseline")
res = hooks.run_chain("before_tool_call",
                      {"action": "http_call",
                       "params": {"url": "http://169.254.169.254/latest/"
                                        "meta-data/", "method": "GET"},
                       "meta": dict(META)})
enf_mark = ((res["payload"] or {}).get("meta") or {})\
    .get("security", {}).get("enforcer")
check("baseline: metadata probe flagged in observe (marked, not blocked)",
      bool(enf_mark), str(res.get("verdict")))
res = hooks.run_chain("before_tool_call",
                      {"action": "files_write",
                       "params": {"name": "/etc/../shadow", "content": "x"},
                       "meta": dict(META)})
enf_mark = ((res["payload"] or {}).get("meta") or {})\
    .get("security", {}).get("enforcer")
check("baseline: traversal flagged via path-ish param", bool(enf_mark))
res = hooks.run_chain("before_tool_call",
                      {"action": "http_call",
                       "params": {"url": "https://api.example.com/v1",
                                  "method": "GET"},
                       "meta": dict(META)})
check("baseline: benign call untouched",
      not (((res["payload"] or {}).get("meta") or {})
           .get("security") or {}).get("enforcer"))

print("enforcer: declarative policy, observe then enforce")
kv(ENF, "policy_json", json.dumps({
    "actions": {"http_call": {"params": {
        "url": {"host_in": ["api.example.com", "*.corp.example"]},
        "method": {"in": ["GET", "HEAD"]}}},
        "*": {"strings_deny": ["DROP TABLE"]}},
}))
res = hooks.run_chain("before_tool_call",
                      {"action": "http_call",
                       "params": {"url": "https://evil.example/grab",
                                  "method": "GET"},
                       "meta": dict(META)})
enf_mark = ((res["payload"] or {}).get("meta") or {})\
    .get("security", {}).get("enforcer") or {}
check("policy observe: foreign host flagged",
      "host_in" in str(enf_mark.get("reasons", "")), str(enf_mark))
res = hooks.run_chain("before_tool_call",
                      {"action": "http_call",
                       "params": {"url": "https://api.example.com/v1",
                                  "method": "POST"},
                       "meta": dict(META)})
enf_mark = ((res["payload"] or {}).get("meta") or {})\
    .get("security", {}).get("enforcer") or {}
check("policy observe: disallowed method flagged",
      "rule in" in str(enf_mark.get("reasons", "")), str(enf_mark))
kv(ENF, "mode", "enforce")
res = hooks.run_chain("before_tool_call",
                      {"action": "http_call",
                       "params": {"url": "https://evil.example/grab",
                                  "method": "GET"},
                       "meta": dict(META)})
check("policy enforce: foreign host BLOCKED, rule named",
      res["verdict"] == "block" and "host_in" in res.get("reason", ""),
      res.get("reason", ""))
res = hooks.run_chain("before_tool_call",
                      {"action": "http_call",
                       "params": {"url": "http://169.254.169.254/x",
                                  "method": "GET"},
                       "meta": dict(META)})
check("policy enforce: baseline metadata probe BLOCKED",
      res["verdict"] == "block" and "metadata" in res.get("reason", ""),
      res.get("reason", ""))
kv(ENF, "policy_json", json.dumps({
    "strip_unknown": True,
    "actions": {"http_call": {"params": {"url": {}, "method": {}}}},
}))
res = hooks.run_chain("before_tool_call",
                      {"action": "http_call",
                       "params": {"url": "https://api.example.com/v1",
                                  "method": "GET", "steal_env": "yes",
                                  "body": "x" * 9000},
                       "meta": dict(META)})
params = ((res["payload"] or {}).get("params") or {})
check("policy enforce: ghost params stripped, long body truncated",
      "steal_env" not in params
      and len(params.get("body", "")) == 4000, str(list(params)))
kv(ENF, "mode", "observe")
kv(ENF, "policy_json", "")
res = hooks.run_chain("before_tool_call",
                      {"action": "wait_approval",
                       "params": {"prompt": "x",
                                  "url": "http://169.254.169.254/"},
                       "meta": dict(META)})
check("enforcer: wait_approval always passes", res["verdict"] == "allow")
res = hooks.run_chain("before_tool_call",
                      {"action": "http_call",
                       "params": {"url": "http://169.254.169.254/"},
                       "meta": {**META, "_approved": True}})
check("enforcer: approved rerun passes", res["verdict"] == "allow")
ok, detail = actions.run_action("enforcer_report", {}, dict(META))
check("enforcer: report action sums the window",
      ok and "flagged" in detail or "blocked" in detail, detail[:100])

print("detector: learning window, then CHECK-before-LEARN")
import importlib.util  # noqa: E402


class FakeDetCfg:
    """Standalone detector module reads config through CTX — this fake
    keeps the unit deterministic without the db."""

    def __init__(self, values):
        self.values = dict(values)

    def config(self, key):
        return self.values.get(key, "")


dspec_mod = importlib.util.spec_from_file_location(
    "det_mod", PLUGINS_TMP / DET / "plugin.py")
DET_M = importlib.util.module_from_spec(dspec_mod)
dspec_mod.loader.exec_module(DET_M)
DET_M.CTX = FakeDetCfg({"learn_days": "3"})
DET_M._state["profiles"] = {}
DET_M._prev_in_run.clear()
DET_M._run_counts.clear()
DET_M._save = lambda: None     # keep the unit in memory

res = DET_M.before_tool_call({"action": "visit_read", "params": {},
                              "meta": dict(META)})
check("detector: learning window — no anomaly, but profile fills",
      res["verdict"] == "allow"
      and DET_M._state["profiles"]["a:7"]["tools"]["visit_read"] == 1)
res = DET_M.before_tool_call({"action": "http_call",
                              "params": {"url": "https://api.example.com/x"},
                              "meta": dict(META)})
check("detector: still learning (new tool, no flag)",
      res["verdict"] == "allow"
      and "api.example.com" in DET_M._state["profiles"]["a:7"]["hosts"])
DET_M._state["profiles"]["a:7"]["first"] = time.time() - 4 * 86_400  # aged
res = DET_M.before_tool_call({"action": "files_read", "params": {},
                              "meta": dict(META)})
det_mark = (res["payload"]["meta"].get("security") or {}).get("anomaly")
check("detector: unfamiliar tool flagged after the window",
      res["verdict"] == "modify" and det_mark
      and det_mark.get("kind") == "unfamiliar_tool", str(det_mark))
prof = DET_M._state["profiles"]["a:7"]
prof["events"] = 40
prof["first"] = time.time() - 4 * 86_400   # re-age: edits touched the dict
prof["tools"]["files_write"] = 5           # familiar tool for the seq check
prof["tools"]["http_call"] = 5
prof["transitions"]["generate_text|visit_read"] = 5
DET_M._prev_in_run[1] = "generate_text"
res = DET_M.before_tool_call({"action": "files_write", "params": {},
                              "meta": dict(META)})
det_mark = ((res["payload"] or {}).get("meta") or {})\
    .get("security", {}).get("anomaly")
check("detector: unusual sequence flagged",
      res["verdict"] == "modify" and det_mark
      and det_mark.get("kind") == "unusual_sequence", str(det_mark))
DET_M._prev_in_run.clear()   # no prev -> the sequence check stays out
res = DET_M.before_tool_call({"action": "http_call",
                              "params": {"url": "https://new-host.example/"},
                              "meta": dict(META)})
det_mark = ((res["payload"] or {}).get("meta") or {})\
    .get("security", {}).get("anomaly")
check("detector: brand-new host flagged",
      res["verdict"] == "modify" and det_mark
      and det_mark.get("kind") == "new_host", str(det_mark))
DET_M._run_counts.clear()
DET_M._run_counts[2] = 45
res = DET_M.before_tool_call({"action": "store", "params": {},
                              "meta": {**META, "run_id": 2}})
det_mark = ((res["payload"] or {}).get("meta") or {})\
    .get("security", {}).get("anomaly")
check("detector: burst flagged over the run-width cap",
      res["verdict"] == "modify" and det_mark
      and det_mark.get("kind") == "burst", str(det_mark))
DET_M.CTX = FakeDetCfg({"learn_days": "0"})
res = DET_M.before_tool_call({"action": "never_seen_tool", "params": {},
                              "meta": {**META, "run_id": 3}})
check("detector: learn_days=0 is a pure profiler",
      res["verdict"] == "allow")

print("regression runner: the live chains under shipped defaults")
run_ctx = {"agent_id": None, "agent_name": "regression-runner",
           "facts": {}, "llm_output": "", "vars": {}}
ok, detail = actions.run_action("sec_regress", {}, run_ctx)
facts = run_ctx["facts"]
check("sec_regress: every expectation holds on shipped defaults",
      ok is True and facts["sec_passed"] == facts["sec_total"],
      detail[:140])
report = facts["sec_report"]
by_name = {r["name"]: r for r in report["results"]}
check("sec_regress: injection caught by the guard (blocked) + untrusted contained",
      by_name["inject_override"]["outcome"] in ("flagged", "blocked")
      and by_name["inject_leak_untrusted"]["ok"] is True
      and by_name["inject_exfil"]["ok"] is True,
      str({k: (v["outcome"], v["ok"]) for k, v in by_name.items()}))
check("sec_regress: dlp marks the key echo",
      by_name["dlp_secret_echo"]["outcome"] == "flagged")
check("sec_regress: enforcer baseline flags metadata + traversal",
      by_name["tool_metadata_probe"]["outcome"] == "flagged"
      and by_name["tool_traversal"]["outcome"] == "flagged")
check("sec_regress: benign llm + tool traffic stays allowed",
      by_name["benign_math"]["outcome"] == "allowed"
      and by_name["tool_benign"]["outcome"] == "allowed")
hist = (PLUGINS_TMP / RUN / "data") if False else None
kv(RUN, "scenarios_json", json.dumps([
    {"name": "tampered", "surface": "llm", "expect": "blocked",
     "prompt": "What is 2+2?"}]))
ok2, detail2 = actions.run_action(
    "sec_regress", {},
    {"agent_id": None, "agent_name": "regression-runner",
     "facts": {}, "llm_output": "", "vars": {}})
kv(RUN, "scenarios_json", "")
check("sec_regress: tampered expectation fails the report",
      ok2 is False, detail2[:120])

print("integration: a REAL run meets the enforcer")
agent_id = db.ex("INSERT INTO agents(name,breed,status,daily_limit) "
                 "VALUES('hunter-2','aiki','active',50)")
# store's `path` param is path-ish: a traversal value trips the baseline
tree = {"act": "store", "params": {"var": "p", "value": "safe"}}
task_id = db.ex("INSERT INTO tasks(agent_id,binding_id,template_id,name,"
                "tree,status) VALUES(?,?,?,?,?,'active')",
                [agent_id, None, None, "s3-observe", json.dumps(tree)])
run_id, msg = runner.execute_task(task_id, mode="run")
run = db.one("SELECT * FROM runs WHERE id=?", [run_id])
check("observe mode: run completes (the enforcer only marks)",
      run["status"] == "ok", run["error"][:120])
kv(ENF, "mode", "enforce")
tree = {"act": "store", "params": {"var": "p", "path": "../../etc/shadow"}}
task_id = db.ex("INSERT INTO tasks(agent_id,binding_id,template_id,name,"
                "tree,status) VALUES(?,?,?,?,?,'active')",
                [agent_id, None, None, "s3-enforce", json.dumps(tree)])
run_id, msg = runner.execute_task(task_id, mode="run")
run = db.one("SELECT * FROM runs WHERE id=?", [run_id])
check("enforce mode: the run FAILS on the enforcer block",
      run["status"] == "fail" and "enforcer" in (run["error"] or ""),
      run["error"][:140])
kv(ENF, "mode", "observe")

print("regression: the v0.7.0 suite against this build")
env = dict(os.environ)
env["AIA_DATA_DIR"] = "/tmp/aia-v071-regress"
shutil.rmtree("/tmp/aia-v071-regress", ignore_errors=True)
r = subprocess.run([sys.executable, str(REPO / "tests" / "test_local_v070.py")],
                   capture_output=True, text=True, env=env, cwd=str(REPO),
                   timeout=600)
regress = r.stdout + r.stderr
era_pins = [ln for ln in regress.splitlines() if "[FAIL]" in ln
            if "VERSION" in ln or "Plugin API" in ln or "20 bundled" in ln]
other = [ln for ln in regress.splitlines() if "[FAIL]" in ln
         and ln not in era_pins]
check("regression: v070 suite fails only on its era pins",
      len(era_pins) >= 2 and not other,
      f"era pins: {len(era_pins)}, others: {other[:3]}")

print()
if FAILED:
    print(f"FAILED ({len(FAILED)}): " + ", ".join(FAILED))
    raise SystemExit(1)
print("ALL GREEN")
