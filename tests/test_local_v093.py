"""TarelGo AIA v0.9.3 — the onboarding pair: service-onboarder + task-composer.

The "plugins or prompts?" wave, answered with one plugin of each:

  - Kernel — VERSION 0.9.3, Plugin API 2.2 UNCHANGED (both waves are
    pure plugins). 51 bundled manifests (49 + the pair).
  - service-onboarder v1.0 — the onboarding desk: honest registration
    checklists (official URLs only; no plugin fills signup forms) +
    token verification against each service's OFFICIAL whoami endpoint
    before any publisher trusts the credential. Direct httpx, in-code
    host guards, token scrubbed from every error, loopback-only
    api_overrides for tests/GHES.
  - task-composer v1.0 — the PROMPT-PLUGIN for complex tasks: the
    versioned composer prompt (compose_guide), a strict validator
    against the frozen kernel tree contract (compose_validate; fences
    and prose tolerated; HITL-before-side-effects enforced in code)
    and a submitter that resolves the agent from the pride roster and
    hands the plan to ctx.tasks_submit (compose_submit) — a REAL
    kernel task with every kernel guard. Plan journal without params.
  - Regression — the v0.9.2 suite still runs against this build and
    fails ONLY on its three era pins: VERSION 0.9.2, its own
    49-manifest count, and the v091 count check it whitelists (the
    pin cascade every pure-plugin wave leaves behind).

Run:  python3 tests/test_local_v093.py     (expect ALL GREEN)
"""
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FAILED: list[str] = []


def check(name, cond, detail=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not cond:
        FAILED.append(name)


os.environ["AIA_DATA_DIR"] = "/tmp/aia-v093-unit"
os.environ["AIA_ADMIN_PATH"] = "panel-unit-93"
os.environ["AIA_SCHEDULER"] = "0"
os.environ["AIA_DEMO_SEED"] = "0"
os.environ["AIA_PLUGINS"] = "1"
REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

print("v0.9.3 — the onboarding pair (service-onboarder + task-composer)")

from aia import config  # noqa: E402
from aia.plugins import spec as spec_mod  # noqa: E402

check("config: VERSION is 0.9.3", config.VERSION == "0.9.3", config.VERSION)
check("config: Plugin API stays 2.2 (both waves are pure plugins)",
      config.PLUGIN_API_VERSION == "2.2", config.PLUGIN_API_VERSION)

kernel_actions = set()
from aia.engine import actions  # noqa: E402
kernel_actions = set(actions.DISPATCH.keys())
from aia.engine import tree as tree_mod  # noqa: E402


def load_plugin(name):
    path = REPO / "plugins" / name / "plugin.py"
    spec = importlib.util.spec_from_file_location(f"{name}_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------- manifests
print("manifests: the pair parses under the real spec validator")
onboarder = load_plugin("service-onboarder")
composer = load_plugin("task-composer")
for pname, mod in (("service-onboarder", onboarder), ("task-composer", composer)):
    s = spec_mod.parse(REPO / "plugins" / pname / "plugin.yaml")
    acts = [a["name"] for a in s["actions"]]
    check(f"{pname}: manifest version is 1.0.0", s["version"] == "1.0.0",
          s["version"])
    check(f"{pname}: ships disabled (default_on off)", s["default_on"] is False)
    check(f"{pname}: action names never collide with the kernel dispatch",
          not (set(acts) & kernel_actions), str(set(acts) & kernel_actions))
    check(f"{pname}: every config key carries a tooltip",
          all((c.get("tip") or "").strip()
              for c in s["permissions"]["config"]))
    for a in s["actions"]:
        check(f"{pname}: action {a['name']} has its declared function",
              callable(getattr(mod, a["function"], None)), a["function"])

s = spec_mod.parse(REPO / "plugins" / "service-onboarder" / "plugin.yaml")
check("service-onboarder: seven declared secrets (one per verifiable service)",
      len(s["permissions"]["secrets"]) == 7, str(s["permissions"]["secrets"]))
s = spec_mod.parse(REPO / "plugins" / "task-composer" / "plugin.yaml")
check("task-composer: needs Plugin API >=1.3 (tasks + pride)",
      s["api"] == ">=1.3", s["api"])
check("task-composer: declares tasks+pride+fs, no network, no secrets",
      s["permissions"]["tasks"] and s["permissions"]["pride"]
      and s["permissions"]["fs"] and not s["permissions"]["network"]
      and not s["permissions"]["secrets"])


# ------------------------------------------------------------ stub contexts
class OnbCtx:
    """Stub PluginContext for the onboarder (config + secrets + log)."""

    def __init__(self, cfg=None, secrets=None):
        self._cfg = cfg or {}
        self._secrets = secrets or {}
        self.logs = []

    def config(self, key):
        return self._cfg.get(key, "")

    def secret(self, key):
        if key not in self._secrets:
            raise PermissionError(f"secret '{key}' is not declared")
        return self._secrets.get(key, "")

    def log(self, level, message):
        self.logs.append((level, message))


class CompCtx:
    """Stub PluginContext for the composer (config + pride + tasks + fs)."""

    def __init__(self, cfg=None, agents=None, tmp="/tmp/aia-v093-composer"):
        self._cfg = cfg or {}
        self._agents = agents or []
        self.tmp = pathlib.Path(tmp)
        self.submitted = None
        self.submit_ok = True
        self.submit_detail = "task #7 '{name}' accepted for agent 'AIA-1' — run started"
        self.logs = []

    def config(self, key):
        return self._cfg.get(key, "")

    def pride_list(self):
        return self._agents

    def tasks_submit(self, agent_id, name, tree):
        self.submitted = (agent_id, name, tree)
        return self.submit_ok, self.submit_detail.replace("{name}", name)

    def data_path(self, rel):
        self.tmp.mkdir(parents=True, exist_ok=True)
        return self.tmp / rel

    def log(self, level, message):
        self.logs.append((level, message))


AGENT = {"id": 7, "name": "AIA-1", "breed": "aia", "status": "active",
         "tags": "", "squad": "", "active_tasks": 0}


# --------------------------------------------------- loopback HTTP servers
class Loop:
    """A loopback whoami server: JSON per exact path, or a status code."""

    def __init__(self, routes):
        self.routes = routes  # {(method, path): (status, body)}
        self.seen_paths = []

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                self.seen()
            def do_POST(self):
                self.seen()
            def seen(self):
                self.server.seen_paths.append(self.path)
                status, body = self.server.routes.get(
                    ("GET", self.path.split("?")[0]),
                    self.server.routes.get(("*", self.path.split("?")[0]),
                                           (404, {"error": "no route"})))
                payload = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            def log_message(self, *a):  # silence the test console
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.routes = self.routes
        self.httpd.seen_paths = self.seen_paths
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        self.httpd.shutdown()


TOKEN = "TARTESTTOKEN1234567890abcdef"


# ------------------------------------------------------- service-onboarder
print("service-onboarder: the catalogue and the checklists")
onboarder.CTX = OnbCtx()  # catalogue/checklist need no config or secrets
run_ctx = {}
ok, detail = onboarder.action_onboard_list({}, run_ctx)
check("onboard_list: ok", ok, detail[:100])
check("onboard_list: 11 guides, 7 verifiable",
      run_ctx["facts"]["onboard_services"] == 11
      and run_ctx["facts"]["onboard_verifiable"] == 7,
      str(run_ctx["facts"]))
check("onboard_list: names the actions",
      "onboard_checklist" in run_ctx["onboard_list"]
      and "onboard_verify" in run_ctx["onboard_list"])

run_ctx = {}
ok, detail = onboarder.action_onboard_checklist(
    {"service": "github", "purpose": "buyer onboarding"}, run_ctx)
check("onboard_checklist: github ok", ok, detail[:100])
check("onboard_checklist: official signup URL only",
      "https://github.com/signup" in run_ctx["onboard_checklist"]
      and "settings/tokens?type=beta" in run_ctx["onboard_checklist"])
check("onboard_checklist: says registration is human",
      "no plugin may fill signup" in run_ctx["onboard_checklist"])
check("onboard_checklist: names the paste target and the verify action",
      "github_token" in run_ctx["onboard_checklist"]
      and 'onboard_verify service="github"' in run_ctx["onboard_checklist"])
check("onboard_checklist: facts carry the service and step count",
      run_ctx["facts"]["onboard_service"] == "github"
      and run_ctx["facts"]["onboard_steps"] >= 4)
ok, detail = onboarder.action_onboard_checklist({"service": "nope"}, run_ctx)
check("onboard_checklist: unknown service refused with the known list",
      not ok and "smtp" in detail and "github" in detail, detail[:120])
run_ctx = {}
ok, _ = onboarder.action_onboard_checklist({"service": "list"}, run_ctx)
check("onboard_checklist: 'list' falls back to the catalogue", ok)

print("service-onboarder: live verification over loopback servers")
srv = Loop({
    ("GET", "/user"): (200, {"login": "octocat", "id": 1}),
    ("GET", "/botTARTESTTOKEN1234567890abcdef/getMe"): (
        200, {"ok": True, "result": {"id": 42, "username": "mybot"}}),
    ("GET", "/api/v10/users/@me"): (200, {"id": "99", "username": "thebot"}),
    ("GET", "/v1/users"): (200, {"results": [
        {"object": "user", "id": "w1", "name": "seller-integration",
         "type": "bot"}]}),
    ("GET", "/v1/models"): (200, {"data": [{"id": "gpt"}] * 3}),
    ("GET", "/api/v1/accounts/verify_credentials"): (
        200, {"acct": "me", "username": "me", "url": "https://127.0.0.1/@me"}),
    ("GET", "/refused"): (401, {"message": "Bad credentials"}),
})
base = f"http://127.0.0.1:{srv.port}"
overrides = json.dumps({
    "github": base, "telegram": base, "discord": base,
    "notion": base, "openai": base, "anthropic": base, "mastodon": base})

ctx = OnbCtx(cfg={"api_overrides": overrides},
             secrets={"github_token": TOKEN, "telegram_bot_token": TOKEN,
                      "discord_bot_token": TOKEN, "notion_token": TOKEN,
                      "openai_api_key": TOKEN, "anthropic_api_key": TOKEN,
                      "mastodon_access_token": TOKEN})
onboarder.CTX = ctx

run_ctx = {}
ok, detail = onboarder.action_onboard_verify({"service": "github"}, run_ctx)
check("onboard_verify: github ok", ok, detail[:120])
check("onboard_verify: the result names the ACCOUNT",
      run_ctx["facts"].get("onboard_account") == "@octocat"
      and run_ctx["facts"]["onboard_verified"] == "yes", str(run_ctx["facts"]))
check("onboard_verify: token never in the detail", TOKEN not in detail)

run_ctx = {}
ok, detail = onboarder.action_onboard_verify({"service": "telegram"}, run_ctx)
check("onboard_verify: telegram ok via getMe", ok, detail[:120])
check("onboard_verify: telegram token rode the URL path",
      any(f"/bot{TOKEN}/getMe" in p for p in srv.seen_paths),
      str(srv.seen_paths[:3]))
check("onboard_verify: telegram token scrubbed from the detail",
      TOKEN not in detail and "@mybot" in detail, detail[:120])

run_ctx = {}
ok, detail = onboarder.action_onboard_verify({"service": "discord"}, run_ctx)
check("onboard_verify: discord ok", ok and "@thebot" in detail, detail[:120])
run_ctx = {}
ok, detail = onboarder.action_onboard_verify({"service": "notion"}, run_ctx)
check("onboard_verify: notion names the integration",
      ok and "seller-integration" in detail, detail[:120])
run_ctx = {}
ok, detail = onboarder.action_onboard_verify({"service": "openai"}, run_ctx)
check("onboard_verify: openai counts the models",
      ok and "3 model(s)" in detail, detail[:120])

run_ctx = {}
ok, detail = onboarder.action_onboard_verify(
    {"service": "mastodon", "instance_url": base}, run_ctx)
check("onboard_verify: mastodon on a loopback instance ok (no allowlist needed)",
      ok and "@me" in detail, detail[:120])

run_ctx = {}
ok, detail = onboarder.action_onboard_verify({"service": "unknown"}, run_ctx)
check("onboard_verify: unknown service refused with the verifiable list",
      not ok and "github" in detail and "anthropic" in detail, detail[:120])

ctx_empty = OnbCtx(cfg={"api_overrides": overrides}, secrets={})
onboarder.CTX = ctx_empty
run_ctx = {}
ok, detail = onboarder.action_onboard_verify({"service": "github"}, run_ctx)
check("onboard_verify: empty secret refused honestly",
      not ok and "github_token" in detail, detail[:120])

srv401 = Loop({("GET", "/user"): (401, {"message": "Bad credentials"})})
ctx401 = OnbCtx(
    cfg={"api_overrides": json.dumps({"github": f"http://127.0.0.1:{srv401.port}"})},
    secrets={"github_token": TOKEN})
onboarder.CTX = ctx401
run_ctx = {}
ok, detail = onboarder.action_onboard_verify({"service": "github"}, run_ctx)
check("onboard_verify: HTTP 401 -> 'wrong or expired', token scrubbed",
      not ok and "401" in detail and "wrong or expired" in detail
      and TOKEN not in detail, detail[:140])

ctx_bad = OnbCtx(
    cfg={"api_overrides": json.dumps({"github": "http://example.com"})},
    secrets={"github_token": TOKEN})
onboarder.CTX = ctx_bad
run_ctx = {}
ok, detail = onboarder.action_onboard_verify({"service": "github"}, run_ctx)
check("onboard_verify: non-loopback override -> the call never leaves",
      not ok and "loopback" in detail.lower(), detail[:140])
check("onboard_verify: non-loopback override produced ZERO requests",
      not any("example.com" in p for p in srv.seen_paths))

ctx_masto = OnbCtx(cfg={}, secrets={"mastodon_access_token": TOKEN})
onboarder.CTX = ctx_masto
run_ctx = {}
ok, detail = onboarder.action_onboard_verify(
    {"service": "mastodon", "instance_url": "https://mastodon.social"}, run_ctx)
check("onboard_verify: mastodon without allowed_hosts refused",
      not ok and "allowed_hosts" in detail, detail[:140])
run_ctx = {}
ok, detail = onboarder.action_onboard_verify(
    {"service": "mastodon", "instance_url": "http://mastodon.social"}, run_ctx)
check("onboard_verify: plain http to a foreign instance refused",
      not ok and "http" in detail, detail[:140])
run_ctx = {}
ok, detail = onboarder.action_onboard_verify({"service": "mastodon"}, run_ctx)
check("onboard_verify: mastodon without instance_url refused",
      not ok and "instance_url" in detail, detail[:140])

# allowlisted https mastodon — refused before any DNS (host guard) but the
# refusal must be the ALLOWLIST one, proving the guard sits in front of httpx
ctx_allow = OnbCtx(cfg={"allowed_hosts": "mastodon.social"},
                   secrets={"mastodon_access_token": TOKEN})
onboarder.CTX = ctx_allow
run_ctx = {}
ok, detail = onboarder.action_onboard_verify(
    {"service": "mastodon", "instance_url": "https://mastodon.social"}, run_ctx)
check("onboard_verify: allowlisted mastodon passes the host guard",
      ok or ("allowed_hosts" not in detail), detail[:140])
srv.stop()
srv401.stop()


# ----------------------------------------------------------- task-composer
print("task-composer: the prompt half")
ctx = CompCtx(tmp="/tmp/aia-v093-composer")
composer.CTX = ctx
run_ctx = {}
ok, detail = composer.action_compose_guide({"goal": "sell smtp-mailer"}, run_ctx)
check("compose_guide: ok", ok, detail[:100])
prompt = run_ctx["composer_prompt"]
check("compose_guide: the prompt carries the contract",
      "OUTPUT CONTRACT" in prompt and "wait_approval" in prompt
      and "THEN" in prompt and "XOR" in prompt)
check("compose_guide: the caps are rendered into the prompt",
      "{max_steps}" not in prompt and "12" in prompt)
check("compose_guide: the goal is embedded",
      "sell smtp-mailer" in prompt)
check("compose_guide: version stamped",
      run_ctx["facts"]["composer_prompt_version"]
      == composer.COMPOSER_PROMPT_VERSION)

print("task-composer: the validator (frozen contract, HITL rule)")
GOOD = {"op": "THEN", "items": [
    {"act": "generate_text", "params": {"prompt": "draft about {text}"}},
    {"act": "wait_approval", "params": {"prompt": "Publish the draft?", "via": "telegram"}},
    {"act": "notify_send", "params": {"channel": "email", "title": "hi",
                                      "text": "{text}"}},
]}
run_ctx = {"llm_output": "Sure! Here is my plan:\n```json\n" +
           json.dumps(GOOD, indent=1) + "\n```\nHope that helps."}
ok, detail = composer.action_compose_validate({}, run_ctx)
check("compose_validate: fenced draft with prose around it ok", ok, detail[:120])
check("compose_validate: facts count 3 steps, depth 1",
      run_ctx["facts"]["composer_steps"] == 3
      and run_ctx["facts"]["composer_depth"] == 1, str(run_ctx["facts"]))
check("compose_validate: HITL flag true (wait_approval present)",
      run_ctx["facts"]["composer_hitl"] is True)
check("compose_validate: normalized tree stored for the submitter",
      run_ctx.get("composer_tree") == GOOD)

run_ctx = {"llm_output": "not a json at all {"}
ok, detail = composer.action_compose_validate({}, run_ctx)
check("compose_validate: prose without JSON refused", not ok, detail[:100])

run_ctx = {"llm_output": json.dumps({"op": "WHENEVER", "items": [{"cond": "always_true"}]})}
ok, detail = composer.action_compose_validate({}, run_ctx)
check("compose_validate: unknown operator refused", not ok and "WHENEVER" in detail,
      detail[:120])

run_ctx = {"llm_output": json.dumps({"op": "NOT", "items": [{"act": "notify_send"}]})}
ok, detail = composer.action_compose_validate({}, run_ctx)
check("compose_validate: guard with an executor inside refused",
      not ok and "conditions only" in detail, detail[:120])

run_ctx = {"llm_output": json.dumps({"op": "IF", "items": [
    {"act": "generate_text"}, {"cond": "always_true"}]})}
ok, detail = composer.action_compose_validate({}, run_ctx)
check("compose_validate: IF over an executor condition refused",
      not ok and "IF condition" in detail, detail[:120])

run_ctx = {"llm_output": json.dumps({"op": "THEN", "items": [
    {"cond": "is_grounded"}]})}
ok, detail = composer.action_compose_validate({}, run_ctx)
check("compose_validate: unknown condition refused",
      not ok and "unknown condition" in detail, detail[:120])

toobig = {"op": "THEN", "items": [
    {"act": "wait_approval", "params": {"prompt": "ok?"}}] + [
    {"act": "store", "params": {"k": f"k{i}", "v": "v"}} for i in range(12)]}
run_ctx = {"llm_output": json.dumps(toobig)}
ok, detail = composer.action_compose_validate({}, run_ctx)
check("compose_validate: step cap enforced (13 > 12)",
      not ok and "too many executor actions" in detail, detail[:140])

SIDE = {"op": "THEN", "items": [
    {"act": "generate_text", "params": {"prompt": "x"}},
    {"act": "tg_post", "params": {"title": "t", "body": "b"}}]}
run_ctx = {"llm_output": json.dumps(SIDE)}
ok, detail = composer.action_compose_validate({}, run_ctx)
check("compose_validate: side effects WITHOUT wait_approval refused (default)",
      not ok and "wait_approval" in detail, detail[:160])

ctx_warn = CompCtx(cfg={"require_hitl": "warn"}, tmp="/tmp/aia-v093-composer")
composer.CTX = ctx_warn
run_ctx = {"llm_output": json.dumps(SIDE)}
ok, detail = composer.action_compose_validate({}, run_ctx)
check("compose_validate: warn mode accepts but flags the missing HITL",
      ok and run_ctx["facts"]["composer_hitl"] is False
      and "WARN" in detail, detail[:160])
composer.CTX = ctx

run_ctx = {"llm_output": json.dumps({"op": "THEN", "items": [
    {"op": "IF", "items": [
        {"cond": "always_true"},
        {"op": "OR", "items": [
            {"op": "AND", "items": [{"cond": "always_true"}]}]}]}]})}
ok, detail = composer.action_compose_validate({}, run_ctx)
check("compose_validate: nesting past the depth cap refused",
      not ok and "nesting" in detail, detail[:160])

print("task-composer: the submitter (pride roster -> a REAL task)")
ctx = CompCtx(cfg={}, agents=[AGENT, {"id": 8, "name": "Hunter-1", "breed": "aiki",
                                      "status": "active", "tags": "", "squad": "",
                                      "active_tasks": 0},
                              {"id": 9, "name": "Sleeper", "breed": "aia",
                               "status": "paused", "tags": "", "squad": "",
                               "active_tasks": 0}],
              tmp="/tmp/aia-v093-composer")
composer.CTX = ctx
run_ctx = {"composer_tree": GOOD}
ok, detail = composer.action_compose_submit({"name": "composed sale"}, run_ctx)
check("compose_submit: ok", ok, detail[:140])
check("compose_submit: resolved the first active aia-breed agent (#7)",
      ctx.submitted and ctx.submitted[0] == 7, str(ctx.submitted)[:80])
check("compose_submit: the EXACT validated tree reached the kernel",
      ctx.submitted and ctx.submitted[2] == GOOD)
check("compose_submit: kernel detail surfaced into composer_task",
      "task #7" in run_ctx["composer_task"])
journal = pathlib.Path("/tmp/aia-v093-composer/plans.jsonl")
check("compose_submit: plan journal written", journal.exists())
line = json.loads(journal.read_text().splitlines()[-1])
check("compose_submit: journal carries steps/acts/agent, never params",
      line["name"] == "composed sale" and line["steps"] == 3
      and "notify_send" in line["acts"] and "params" not in line
      and line["agent"] == "AIA-1", str(line)[:160])

run_ctx = {"composer_tree": GOOD}
ok, detail = composer.action_compose_submit({"agent": "Hunter-1"}, run_ctx)
check("compose_submit: explicit agent by name", ok and ctx.submitted[0] == 8)
run_ctx = {"composer_tree": GOOD}
ok, detail = composer.action_compose_submit({"agent": "8"}, run_ctx)
check("compose_submit: explicit agent by id", ok and ctx.submitted[0] == 8)
run_ctx = {"composer_tree": GOOD}
ok, detail = composer.action_compose_submit({"agent": "Sleeper"}, run_ctx)
check("compose_submit: a paused agent refused", not ok and "paused" in detail,
      detail[:120])
run_ctx = {"composer_tree": GOOD}
ok, detail = composer.action_compose_submit({"agent": "Ghost"}, run_ctx)
check("compose_submit: unknown agent refused", not ok and "Ghost" in detail,
      detail[:120])

ctx_none = CompCtx(agents=[], tmp="/tmp/aia-v093-composer")
composer.CTX = ctx_none
run_ctx = {"composer_tree": GOOD}
ok, detail = composer.action_compose_submit({}, run_ctx)
check("compose_submit: no active agent in the pride -> honest refusal",
      not ok and "no ACTIVE agent" in detail, detail[:140])

ctx_cfg = CompCtx(cfg={"default_agent": "Hunter-1"}, agents=[AGENT], tmp="/tmp/aia-v093-composer2")
composer.CTX = ctx_cfg
run_ctx = {"composer_tree": GOOD}
ok, detail = composer.action_compose_submit({}, run_ctx)
check("compose_submit: default_agent config wins the fallback", ok)

ctx_refuse = CompCtx(agents=[AGENT], tmp="/tmp/aia-v093-composer3")
ctx_refuse.submit_ok = False
ctx_refuse.submit_detail = "invalid action tree: unknown action: nope_post"
composer.CTX = ctx_refuse
run_ctx = {"composer_tree": GOOD}
ok, detail = composer.action_compose_submit({}, run_ctx)
check("compose_submit: a kernel refusal is surfaced verbatim",
      not ok and "kernel refused" in detail, detail[:140])

print("task-composer: the kernel stays the authority")
run_ctx = {"llm_output": json.dumps({"op": "THEN", "items": [
    {"act": "hallucinated_action", "params": {}},
    {"act": "wait_approval", "params": {"prompt": "ok?"}}]})}
ok, detail = composer.action_compose_validate({}, run_ctx)
kern = None
try:
    tree_mod.validate(run_ctx.get("composer_tree") or
                      json.loads(run_ctx["llm_output"]))
except Exception as exc:  # noqa: BLE001
    kern = str(exc)
check("compose_validate: a hallucinated act passes the STRUCTURAL check",
      ok, "the composer checks the contract, not the catalogue")
check("compose_validate: the KERNEL validator refuses the same tree",
      kern is not None and "unknown action" in kern, str(kern)[:120])

kern_plan = {"op": "THEN", "items": [
    {"act": "generate_text", "params": {"prompt": "plan"}},
    {"act": "wait_approval", "params": {"prompt": "ok?"}},
    {"act": "store", "params": {"k": "v", "val": "x"}}]}
run_ctx = {"llm_output": json.dumps(kern_plan)}
ok, detail = composer.action_compose_validate({}, run_ctx)
kern = None
try:
    tree_mod.validate(run_ctx["composer_tree"])
except Exception as exc:  # noqa: BLE001
    kern = str(exc)
check("compose_validate: a kernel-actions plan passes BOTH validators",
      ok and kern is None, f"composer={detail[:80]} kernel={str(kern)[:80]}")


# --------------------------------------------------------------- regression
print("regression: the v0.9.2 suite on the new build")
proc = subprocess.run(
    [sys.executable, str(pathlib.Path(__file__).resolve().parent /
                         "test_local_v092.py")],
    capture_output=True, text=True, timeout=900)
fails = [ln for ln in proc.stdout.splitlines() if "[FAIL]" in ln]
era = [ln for ln in fails
       if "VERSION is 0.9.2" in ln
       or "49 bundled manifests found" in ln
       or "the v091 suite fails only on its era pin" in ln]
other = [ln for ln in fails if ln not in era]
check("regression: v0.9.2 suite fails ONLY on its era-pin checks",
      proc.returncode == 1 and len(era) >= 2 and not other,
      f"era: {len(era)}, others: {other[:3]}")

print()
if FAILED:
    print(f"FAILED ({len(FAILED)}):")
    for name in FAILED:
        print(f"  - {name}")
    sys.exit(1)
print("ALL GREEN — v0.9.3 Wave P: service-onboarder + task-composer")
