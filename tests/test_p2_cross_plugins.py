"""Cross-plugin interaction contracts — the P2 wave vs the existing pack.

Every new plugin in the P2 wave TALKS to other plugins of this repository
(through kernel actions, the hook chain or documented composition rules).
The kernel validates actions at submit time, but a typo would only surface
at RUNTIME on the user's VPS. This suite locks the contracts at TEST time:

  broadcast            -> publisher actions must exist in their manifests
                          (tg_post, discord_post, mastodon_post, ...);
  broadcast            -> text-guard stays the documented pre-flight guard;
  broadcast            -> fail-closed HITL: require_approval defaults ON;
  oauth-token-manager  -> after_tool_call hook declared + payload contract
                          (action, ok, detail, meta) matches the kernel;
  oauth-token-manager  -> action namespace must not collide with publishers;
  feedback-loop        -> notify-hub (notify_send) exists for digest push;
  feedback-loop        -> network allowlist covers every stats host;
  eval-runner          -> API pin >=2.1 and fs-only jail (kernel v1.3.1+);
  eval-runner          -> injection gate reuses prompt-injection-guard;
  slack-adapter        -> HITL family consistency (discord-approval,
                          telegram-approval, email-link are its siblings);
  ALL                  -> every custom.* event emitted in code is declared
                          in the emitting plugin's manifest;
  ALL                  -> manifest name == folder name (kernel discover()
                          refuses otherwise) and action names are unique
                          across the whole pack (namespace hygiene).

Run:  python3 tests/test_p2_cross_plugins.py     (expect ALL GREEN)
"""
import pathlib
import re
import sys

import yaml

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
PLUGINS = ROOT / "plugins"
sys.path.insert(0, str(HERE))
from fake_ctx import check, finish  # noqa: E402

state: list = []


def ck(name, cond, detail=""):
    # wrapper that pins the shared state list so finish() tallies every check
    return check(name, cond, detail, state=state)


def manifest_of(name: str) -> dict:
    return yaml.safe_load((PLUGINS / name / "plugin.yaml").read_text(
        encoding="utf-8"))


def actions_of(name: str) -> set:
    return {a["name"] for a in manifest_of(name).get("actions", [])}


# ---------------------------------------------------------------- broadcast
print("== broadcast -> publishers of this repo ==")
bmod = yaml.safe_load((PLUGINS / "broadcast" / "plugin.yaml").read_text())
# Re-read the DEFAULT_PLATFORMS map straight from main.py (the manifest
# copy is a fallback; main.py is what actually ships).
bcast_src = (PLUGINS / "broadcast" / "main.py").read_text(encoding="utf-8")
m = re.search(r"DEFAULT_PLATFORMS\s*=\s*\{(.*?)\n\}", bcast_src, re.S)
ck("broadcast DEFAULT_PLATFORMS map found in main.py", m is not None)
platform_map_raw = "{" + (m.group(1) if m else "") + "}"

PLATFORM_EXPECT = {
    "telegram": ("telegram-publisher", "tg_post"),
    "discord": ("discord-publisher", "discord_post"),
    "mastodon": ("mastodon-publisher", "mastodon_post"),
    "bluesky": ("bluesky-publisher", "bluesky_post"),
    "x": ("x-publisher", "x_post"),
    "devto": ("devto-publisher", "devto_post"),
    "hashnode": ("hashnode-publisher", "hashnode_post"),
}
for plat, (folder, action) in PLATFORM_EXPECT.items():
    present = plat in platform_map_raw and f'"{action}"' in platform_map_raw
    ck(f"platform '{plat}' -> action {action} in the map", present)
    declared = action in actions_of(folder)
    ck(f"{action} exists in {folder}/plugin.yaml", declared)

ck("x platform ships disabled (paid API tier, honest default)",
      re.search(r'"x":\s*\{"action":\s*"x_post",\s*"enabled":\s*False',
                platform_map_raw) is not None)

print("== broadcast -> text-guard composition rule ==")
ck("text-guard plugin ships in this pack", (PLUGINS / "text-guard").is_dir())
ck("text-guard declares the text_guard action",
      "text_guard" in actions_of("text-guard"))
ck("broadcast README documents guards-run-first",
      "text_guard" in (PLUGINS / "broadcast" / "README.md").read_text(
          encoding="utf-8"))
ck("broadcast never imports text_guard internals (composition, not call)",
      "import text_guard" not in bcast_src and "text_guard(" not in bcast_src)

print("== broadcast -> fail-closed HITL ==")
cfg_keys = {c["key"]: c for c in bmod["permissions"]["config"]}
ck("require_approval defaults to 1 (one verdict covers the plan)",
      cfg_keys["require_approval"]["default"] == "1")
ck("broadcast holds the approvals permission (wait_approval path)",
      bmod["permissions"]["approvals"] is True)
ck("broadcast holds the tasks permission (per-platform publisher tasks)",
      bmod["permissions"]["tasks"] is True)

# ------------------------------------------------------- oauth-token-manager
print("== oauth-token-manager -> kernel hook chain ==")
omod = manifest_of("oauth-token-manager")
ck("after_tool_call declared in hooks", "after_tool_call" in omod["hooks"])
osrc = (PLUGINS / "oauth-token-manager" / "main.py").read_text(
    encoding="utf-8")
ck("hook handler named after_tool_call(payload) exists",
      "def after_tool_call(payload: dict) -> dict:" in osrc)
ck("hook reads the kernel payload contract (action/ok/detail)",
      all(k in osrc for k in ('"action"', '"ok"', '"detail"')))
ck("hook returns the kernel verdict dict (allow/modify literal form)",
      re.search(r'return\s+\{"verdict":\s*"(allow|modify|deny|block)"', osrc)
      is not None)

print("== oauth-token-manager -> namespace + transport ==")
pub_actions = set()
for folder in PLATFORM_EXPECT.values():
    pub_actions |= actions_of(folder[0] if isinstance(folder, tuple)
                              else folder)
pub_actions = set().union(*(actions_of(f) for f, _ in PLATFORM_EXPECT.values()))
own = actions_of("oauth-token-manager")
ck("oauth actions never shadow publisher actions", not (own & pub_actions))
ck("oauth keeps network permission empty in the manifest "
      "(stdlib transport with its own SSRF guard, documented)",
      omod["permissions"]["network"] == [])
ck("oauth main.py has the SSRF guard (https-only + private-refusal)",
      "https" in osrc and "is_private" in osrc and "refused" in osrc)

# -------------------------------------------------------------- feedback-loop
print("== feedback-loop -> notify-hub + stats hosts ==")
ck("notify-hub ships and declares notify_send",
      "notify_send" in actions_of("notify-hub"))
fmod = manifest_of("feedback-loop")
hosts = set(fmod["permissions"]["network"])
ck("stats hosts allowlisted: api.telegram.org", "api.telegram.org" in hosts)
ck("stats hosts allowlisted: dev.to", "dev.to" in hosts)
ck("stats hosts allowlisted: discord.com", "discord.com" in hosts)
ck("mastodon host is admin-configured base URL (not a fixed allowlist)",
      any(c["key"] == "mastodon_base_url"
          for c in fmod["permissions"]["config"]))
ck("feedback digest action returns into tree variables",
      "feedback_digest" in actions_of("feedback-loop"))

# ---------------------------------------------------------------- eval-runner
print("== eval-runner -> kernel API + guard reuse ==")
emod = manifest_of("eval-runner")
ck("api pin >=2.1 (needs the kernel that ships API 2.1)",
      emod["api"] == ">=2.1")
perms = emod["permissions"]
ck("eval-runner is fs-only (no network, no secrets, no tasks)",
      perms["fs"] is True and not perms["network"] and not perms["secrets"]
      and perms["tasks"] is False)
ck("eval-runner ships disabled (explicit opt-in)",
      emod["default_on"] is False)
esrc = (PLUGINS / "eval-runner" / "main.py").read_text(encoding="utf-8")
ck("injection gate prefers the loaded prompt-injection-guard module",
      "aia_plugin_prompt_injection_guard" in esrc)
ck("prompt-injection-guard ships in this pack",
      (PLUGINS / "prompt-injection-guard").is_dir())
ck("tarelgo-logs ships (correlation_id cost lookup partner)",
      (PLUGINS / "tarelgo-logs").is_dir() and
      "log_search" in actions_of("tarelgo-logs"))
ck("dry-run allowlist is fail-closed (generate_text/store/notify_admin)",
      "generate_text" in esrc and "notify_admin" in esrc)

# -------------------------------------------------------------- slack-adapter
print("== slack-adapter -> HITL transport family ==")
ck("discord-approval ships (family sibling)",
      (PLUGINS / "discord-approval").is_dir())
ck("telegram-approval ships (family sibling)",
      (PLUGINS / "telegram-approval").is_dir())
ck("email-link ships (family sibling)",
      (PLUGINS / "email-link").is_dir())
smod = manifest_of("slack-adapter")
ck("slack-adapter holds the approvals permission like its siblings",
      smod["permissions"]["approvals"] is True)
ssrc = (PLUGINS / "slack-adapter" / "main.py").read_text(encoding="utf-8")
ck("verdicts attributed tarelgo:slack:<user_id>",
      "tarelgo:slack:" in ssrc)
ck("empty admin allowlist is fail-closed (nobody by default)",
      "Empty = nobody" in
      next(c["tip"] for c in smod["permissions"]["config"]
           if c["key"] == "slack_admin_user_ids"))
ck("signing verification present (v0 = signed slack signature scheme)",
      "X-Slack-Request-Timestamp" in ssrc or "sig_basestring" in ssrc
      or "signing" in ssrc.lower())

# ----------------------------------------------------------- pack-wide closure
print("== pack-wide: events declared, names match, no action collisions ==")
emitted_re = re.compile(r"""emit\(\s*["']([a-z0-9_.\-]+)["']""")
event_bus_re = re.compile(r"""event_emit\(\s*["']([a-z0-9_.\-]+)["']""")
total_plugins = 0
bad_name = []
undeclared = []
action_owner: dict = {}
collisions = []
for child in sorted(PLUGINS.iterdir()):
    yml = child / "plugin.yaml"
    if not child.is_dir() or not yml.exists():
        continue
    total_plugins += 1
    man = yaml.safe_load(yml.read_text(encoding="utf-8"))
    if man.get("name") != child.name:
        bad_name.append(child.name)
    declared = set(man.get("events") or [])
    src_files = list(child.glob("*.py")) + list(child.glob("*.py.bak"))
    emitted = set()
    for py in child.glob("*.py"):
        text = py.read_text(encoding="utf-8", errors="ignore")
        emitted |= set(emitted_re.findall(text))
        emitted |= set(event_bus_re.findall(text))
    for ev in emitted:
        if ev.startswith("custom.") and ev not in declared:
            undeclared.append(f"{child.name}: {ev}")
    for a in man.get("actions", []):
        if a["name"] in action_owner and action_owner[a["name"]] != child.name:
            collisions.append(f"{a['name']}: {action_owner[a['name']]} vs "
                              f"{child.name}")
        action_owner[a["name"]] = child.name

ck(f"scanned the pack ({total_plugins} plugins)", total_plugins >= 70,
      str(total_plugins))
ck("every manifest name matches its folder", not bad_name, str(bad_name))
ck("every emitted custom.* event is declared", not undeclared,
      str(undeclared[:6]))
ck("no action-name collisions across the pack", not collisions,
      str(collisions[:6]))
for must in ("slack_send", "broadcast_send", "utm_make", "oauth_refresh",
             "eval_compare"):
    ck(f"new-wave action {must} registered once", action_owner.get(must)
          is not None)

print()
code = finish(state, "cross-plugin P2 contract suite")
sys.exit(code)
