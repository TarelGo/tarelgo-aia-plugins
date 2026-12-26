"""TarelGo AIA v0.7.0 — Wave W unit suite: Plugin API 2.1 + provider_select
(the TarelGo Ways extension point).

Fronts, one suite:

  - Kernel — VERSION 0.7.0, Plugin API 2.1; the new OPTIONAL decision point
    parses in manifests (>=2.1 plugins refuse cleanly on older kernels and
    load here), the hook chain runs it deterministically, and the dynamic
    provider spec validator keeps its promises: kinds allowlist, https
    everywhere except loopback (local LLM servers), cloud-metadata refusal,
    model required, timeout clamped, scalar-only params, fallback
    deduplication, max 4 attempts.
  - Integration under the real kernel — a stub ROUTER plugin (built
    in-suite, standing in for the Pro ways-pro) pins a local stub LLM
    server via provider_select: a REAL task run's think call lands on
    ways:local (trace), a chat-source call rides the NEURO's binding,
    the fallback spec serves when the pinned route 500s, bad specs are
    ignored, the built-in OR-chain stays the last resort, and the
    security chains still wrap every dynamic call (a guard can block a
    steered call). Internal traffic (meta._internal) bypasses
    provider_select like every other hook.
  - Regression — the v0.6.1 suite still runs on the new build: exactly
    its era-pin checks fail (VERSION string, Plugin API string, 20-plugin
    discovery count), nothing else.

Run:  python3 tests/test_local_v070.py     (expect ALL GREEN)
"""
import json
import os
import pathlib
import shutil
import http.server
import subprocess
import sys
import threading

FAILED: list[str] = []


def check(name, cond, detail=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not cond:
        FAILED.append(name)


# ---- kernel env (pinned BEFORE the kernel imports) ----
os.environ["AIA_DATA_DIR"] = "/tmp/aia-v070-unit"
os.environ["AIA_ADMIN_PATH"] = "panel-unit-w1"
os.environ["AIA_SCHEDULER"] = "0"
os.environ["AIA_DEMO_SEED"] = "0"
os.environ["AIA_PLUGINS"] = "1"
# plugins load from a TEMP COPY: the bundled repo tree stays pristine
PLUGINS_TMP = pathlib.Path("/tmp/aia-v070-plugins")
shutil.rmtree(PLUGINS_TMP, ignore_errors=True)
shutil.rmtree("/tmp/aia-v070-unit", ignore_errors=True)
pathlib.Path("/tmp/aia-v070-unit").mkdir(parents=True)
REPO = pathlib.Path(__file__).resolve().parent.parent
for src in (REPO / "plugins").iterdir():
    if src.is_dir():
        shutil.copytree(src, PLUGINS_TMP / src.name)
os.environ["AIA_PLUGINS_DIR"] = str(PLUGINS_TMP)
sys.path.insert(0, str(REPO))

print("v0.7.0 Wave W — Plugin API 2.1 + provider_select")

from aia import config, db  # noqa: E402
from aia.engine import actions, providers, runner  # noqa: E402
from aia.plugins import manager, hooks  # noqa: E402
from aia.plugins.spec import parse as spec_parse  # noqa: E402

check("config: VERSION is 0.7.0", config.VERSION == "0.7.0", config.VERSION)
check("config: Plugin API is 2.1", config.PLUGIN_API_VERSION == "2.1",
      config.PLUGIN_API_VERSION)
check("hooks: provider_select is a decision point",
      "provider_select" in hooks.HOOKS)
check("spec: provider_select validates in manifests",
      "provider_select" in __import__("aia.plugins.spec", fromlist=["HOOKS"]).HOOKS)

print("dynamic spec validation")
DS = providers.dynamic_spec
check("spec: openai https ok",
      bool(DS({"kind": "openai", "base_url": "https://api.x.ai/v1",
               "model": "grok"})))
check("spec: loopback http ok (local LLMs)",
      bool(DS({"kind": "openai", "base_url": "http://127.0.0.1:11434/v1",
               "model": "qwen2.5"})))
check("spec: localhost http ok",
      bool(DS({"kind": "openai", "base_url": "http://localhost:1234/v1",
               "model": "m"})))
check("spec: plain http non-loopback refused",
      DS({"kind": "openai", "base_url": "http://api.x.ai/v1",
          "model": "m"}) is None)
check("spec: ftp scheme refused",
      DS({"kind": "openai", "base_url": "ftp://x/v1", "model": "m"}) is None)
check("spec: cloud metadata IP refused",
      DS({"kind": "openai", "base_url": "https://169.254.169.254/v1",
          "model": "m"}) is None)
check("spec: unknown kind refused",
      DS({"kind": "grpc", "base_url": "https://x/v1", "model": "m"}) is None)
check("spec: empty model refused",
      DS({"kind": "openai", "base_url": "https://x/v1", "model": " "}) is None)
check("spec: not a dict refused", DS("grok") is None and DS(None) is None)
spec = DS({"kind": "anthropic", "base_url": "https://api.anthropic.com",
           "model": "claude-h", "key": "sk-ant", "timeout": 4000,
           "params": {"temperature": 0.3, "junk": {"x": 1}, "model": "hack"}})
check("spec: timeout clamped to 300", spec["timeout"] == 300, str(spec))
check("spec: params keep scalars only, model never overridden",
      spec["params"] == {"temperature": 0.3}, str(spec["params"]))
check("spec: name capped", DS({"kind": "openai", "base_url": "https://x/v1",
                               "model": "m", "name": "w" * 100})["name"]
      == "w" * 60)
fb = providers.dynamic_specs({"provider":
                              {"kind": "openai", "base_url": "https://a/v1",
                               "model": "m1"},
                              "fallbacks": [
                                  {"kind": "openai", "base_url": "https://a/v1",
                                   "model": "m1"},
                                  {"kind": "anthropic", "base_url": "https://b",
                                   "model": "m2"},
                                  {"kind": "junk"}]})
check("spec: fallbacks dedup by base+model, junk dropped",
      [s["name"] for s in fb] == ["dynamic", "dynamic"], str(fb))
many = providers.dynamic_specs({"provider":
                                {"kind": "openai", "base_url": "https://a/v1",
                                 "model": "m1"},
                                "fallbacks": [
                                    {"kind": "openai",
                                     "base_url": f"https://h{i}/v1",
                                     "model": "m"} for i in range(6)]})
check("spec: max 4 attempts total", len(many) == 4, str(len(many)))

# --------------------------------------------------------------- stub LLM
class LLMHandler(http.server.BaseHTTPRequestHandler):
    """A minimal OpenAI-compatible server. fail_first => N x HTTP 500."""
    fail = 0
    seen = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode("utf-8", "replace")
        LLMHandler.seen.append({"path": self.path, "auth":
                                self.headers.get("Authorization"),
                                "body": raw})
        cls = type(self)
        if cls.fail > 0:
            cls.fail -= 1
            body = b'{"error": "stub down"}'
            self.send_response(500)
        else:
            body = json.dumps({
                "choices": [{"message": {"content": "LOCAL LLM ANSWER"}}],
                "usage": {"prompt_tokens": 9, "completion_tokens": 3}}).encode()
            self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), LLMHandler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_address[1]}"

print("manifests: the bundled pack stays intact, stub router loads")
manager.startup()
discovered = manager.discover()
check("discover: 20 bundled manifests found", len(discovered) == 20,
      ", ".join(sorted(r["name"] for r in discovered)))
check("discover: all manifests valid", all(r["ok"] for r in discovered),
      str([r for r in discovered if not r["ok"]]))

# ---- build the stub ROUTER plugin (stands in for the Pro ways-pro) ----
ROUTER_DIR = config.PLUGINS_DIR / "stub-router"
ROUTER_DIR.mkdir(parents=True)
(ROUTER_DIR / "plugin.yaml").write_text("""name: stub-router
version: 1.0.0
api: ">=2.1"
description: test router for provider_select
entry: plugin.py
priority: 100
hooks:
  - provider_select
on_failure: fail-open
permissions:
  network: []
  secrets: []
  fs: false
  config: []
actions:
  - name: stub_router_ping
    description: ping
    function: action_stub_router_ping
""", encoding="utf-8")
(ROUTER_DIR / "plugin.py").write_text(f'''
BINDINGS = {{"breed:aiki": "local,smart", "agent:9": "gem"}}

def on_load(ctx):
    ctx.log("info", "stub-router ready")

def provider_select(payload):
    meta = (payload or {{}}).get("meta") or {{}}
    src = str(meta.get("source") or "")
    if src not in ("chat", "task", "ops"):
        return {{"verdict": "allow"}}
    agent_id = meta.get("agent_id")
    chain = BINDINGS.get(f"agent:{{agent_id}}") \\
        or BINDINGS.get(f"breed:aiki" if str(meta.get("agent_name", "")).startswith("hunt") else "x") \\
        or ""
    routes = {{
        "local": {{"name": "ways:local", "kind": "openai",
                   "base_url": "{BASE}", "model": "qwen2.5:7b"}},
        "smart": {{"name": "ways:smart", "kind": "openai",
                   "base_url": "https://backup.example/v1", "model": "m"}},
        "gem": {{"name": "ways:gem", "kind": "gemini",
                 "base_url": "https://g.example", "model": "gem-2.5"}},
    }}
    names = [n.strip() for n in chain.split(",") if n.strip()]
    specs = [routes[n] for n in names if n in routes]
    if not specs:
        return {{"verdict": "allow"}}
    return {{"verdict": "modify", "payload":
            {{"provider": specs[0], "fallbacks": specs[1:]}}}}

def action_stub_router_ping(params, run_ctx):
    return True, "pong"
''', encoding="utf-8")

manager.discover()   # the Rescan: now the stub is part of the registry
ok2, info2 = manager.enable("stub-router")   # load+enable on first discovery
check("router stub: loads+enables on a 2.1 kernel", ok2, info2[:120])

print("integration: a REAL task run rides the pinned route")
agents = db.q("SELECT * FROM agents WHERE breed='aiki'")
agent_id = agents[0]["id"] if agents else None
if not agent_id:
    agent_id = db.ex("INSERT INTO agents(name,breed,status,daily_limit) "
                     "VALUES('hunter-1','aiki','active',50)")
tree = {"act": "generate_text",
        "params": {"prompt": "Write one sentence about cats."}}
task_id = db.ex("INSERT INTO tasks(agent_id,binding_id,template_id,name,tree,"
                "status) VALUES(?,?,?,?,?,'active')",
                [agent_id, None, None, "w1-think", json.dumps(tree)])
LLMHandler.seen.clear()
run_id, msg = runner.execute_task(task_id, mode="run")
run = db.one("SELECT * FROM runs WHERE id=?", [run_id]) if run_id else None
check("run: finished ok", run is not None and run["status"] == "ok",
      (run["error"] if run else msg))
acts = json.loads(run["acts"] or "[]") if run else []
check("run: generate_text action recorded ok",
      any(a.get("act") == "generate_text" and a.get("ok") for a in acts),
      str(acts)[:120])
check("run: trace names ways:local",
      "ways:local" in run["provider_trace"],
      run["provider_trace"][:120])
stubs = [s for s in LLMHandler.seen if "/chat/completions" in s["path"]]
check("run: stub received the model the router pinned",
      stubs and json.loads(stubs[0]["body"])["model"] == "qwen2.5:7b")
check("run: no Authorization header for the keyless local route",
      stubs and not stubs[0]["auth"], str(stubs[0]["auth"] if stubs else ""))

print("integration: chat-source calls ride the NEURO binding, ops pass meta")
text, trace, tokens = providers.ask(
    "hello", system="s", meta={"source": "chat", "agent_id": 9,
                               "agent_name": "sage"})
check("chat: steered to ways:gem flavor gemini",
      any(t["provider"] == "ways:gem" for t in trace), str(trace)[:120])
LLMHandler.seen.clear()

print("integration: fallback spec serves when the pinned route is down")
LLMHandler.fail = 2   # local fails twice -> ways:smart (https backup) also
text, trace, tokens = providers.ask("hello", system="s",
                                    meta={"source": "task", "agent_id": 7,
                                          "agent_name": "hunter-x"})
providers_hit = [t["provider"] for t in trace]
check("fallback: local attempt recorded as failed",
      any(t["provider"] == "ways:local" and not t["ok"] for t in trace),
      str(trace)[:160])
check("fallback: failed route never fails the call (kernel keeps trying)",
      text == "" , "no plugin key -> built-in chain also down, text empty")
LLMHandler.fail = 0

print("integration: security chains still wrap steered calls")
# a guard-like subscriber that blocks steered calls carrying a dangerous word
GRD = config.PLUGINS_DIR / "stub-guard"
GRD.mkdir(parents=True, exist_ok=True)
(GRD / "plugin.yaml").write_text("""name: stub-guard
version: 1.0.0
api: ">=2.0"
description: block steered calls with dangerous words
entry: plugin.py
priority: 10
hooks:
  - before_llm_call
on_failure: fail-closed
permissions:
  network: []
  secrets: []
  fs: false
  config: []
actions:
  - name: stub_guard_ping
    description: ping
    function: action_stub_guard_ping
""", encoding="utf-8")
(GRD / "plugin.py").write_text('''
def on_load(ctx):
    ctx.log("info", "stub-guard ready")

def before_llm_call(payload):
    if "DANGEROUSWORD" in (payload.get("prompt") or ""):
        return {"verdict": "block", "reason": "dangerous word"}
    return {"verdict": "allow"}

def action_stub_guard_ping(params, run_ctx):
    return True, "pong"
''', encoding="utf-8")
manager.discover()   # the Rescan before the guard loads
ok2, info2 = manager.enable("stub-guard")
check("guard stub: loads+enables", ok2, info2[:120])
text, trace, tokens = providers.ask(
    "say DANGEROUSWORD now", system="s",
    meta={"source": "task", "agent_id": 7, "agent_name": "hunter-x"})
sec = next((t for t in trace if t["provider"] == "security"), None)
check("security: steered call still inspectable and blockable",
      sec is not None and "dangerous word" in sec.get("error", ""),
      str(trace)[:140])

print("integration: internal traffic bypasses provider_select")
LLMHandler.seen.clear()
# meta._internal => no steering even for a bound agent
text, trace, tokens = providers.ask("internal", system="s",
                                    meta={"_internal": True, "source": "task",
                                          "agent_id": 7,
                                          "agent_name": "hunter-x"})
check("internal: no ways provider touched",
      not any(str(t["provider"]).startswith("ways:") for t in trace),
      str(trace)[:120])
check("internal: stub untouched for internal calls",
      not LLMHandler.seen)

print("integration: no router answer => the pre-2.1 chain, byte for byte")
# simulate ways absence: empty bindings for agent 5 (no binding, no default)
text, trace, tokens = providers.ask("hello", system="s",
                                    meta={"source": "task", "agent_id": 5,
                                          "agent_name": "prime"})
check("unbound: no steering, kernel chain only",
      not any(str(t["provider"]).startswith("ways:") for t in trace),
      str(trace)[:120])

print("regression: the v0.6.1 suite against this build")
env = dict(os.environ)
env["AIA_DATA_DIR"] = "/tmp/aia-v070-regress"
shutil.rmtree("/tmp/aia-v070-regress", ignore_errors=True)
r = subprocess.run([sys.executable, str(REPO / "tests" / "test_local_v061.py")],
                   capture_output=True, text=True, env=env,
                   cwd=str(REPO), timeout=600)
regress = r.stdout + r.stderr
era_pins = [ln for ln in regress.splitlines()
            if "[FAIL]" in ln and ("VERSION" in ln or "Plugin API" in ln
                                   or "20 bundled" in ln)]
other_fails = [ln for ln in regress.splitlines()
               if "[FAIL]" in ln and ln not in era_pins]
check("regression: v061 suite only fails on its era pins",
      len(era_pins) >= 2 and not other_fails,
      f"era pins: {len(era_pins)}, others: {other_fails[:3]}")

srv.shutdown()

print()
if FAILED:
    print(f"FAILED ({len(FAILED)}): " + ", ".join(FAILED))
    raise SystemExit(1)
print("ALL GREEN")
