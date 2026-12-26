#!/usr/bin/env python3
# Copyright (c) 2026 TarelGo. License: MIT.
"""Standalone scan suite — every manifest must match the kernel schema.

The kernel's aia.plugins.spec.parse() rejects ANY unknown top-level
manifest key with PluginSpecError("unknown manifest keys: ..."), so a
harmless-looking addition (author:, license:, ...) would make every
plugin fail to load. This suite pins the whole pack to the API 2.2
manifest schema WITHOUT importing the kernel:

  - only documented top-level keys;
  - name / version / api / entry match the kernel regexes;
  - permissions keys, config keys, action keys, action names,
    secret keys all inside the documented sets (and secrets/config
    keys lowercase — the kernel parser refuses uppercase);
  - on_failure (when present) is fail-open | fail-closed;
  - hooks (when present) are documented decision points.

Run:  python3 tests/test_manifest_spec.py     (expect ALL GREEN)
"""
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fake_ctx import PLUGINS, check, finish  # noqa: E402
import yaml  # noqa: E402

state: list = []


def check_(name, cond, detail=""):
    return check(name, cond, detail, state=state)


# the API 2.2 manifest schema (mirrors aia/plugins/spec.py)
TOP_LEVEL = {"name", "version", "api", "description", "entry",
             "permissions", "actions", "priority", "hooks", "events",
             "on_failure", "default_on", "provides_ui_config", "sandbox"}
PERM_KEYS = {"network", "secrets", "fs", "approvals", "config",
             "tasks", "pride", "ingest"}
CONFIG_KEYS = {"key", "title", "default", "tip"}
ACTION_KEYS = {"name", "description", "function"}
HOOKS = {"before_llm_call", "after_llm_call", "before_tool_call",
         "after_tool_call", "provider_select"}
ON_FAILURE = {"fail-open", "fail-closed"}
# the kernel event bus catalogue (aia/plugins/events.py KERNEL_EVENTS) —
# a manifest may subscribe to these or to any custom.* name it emits
KERNEL_EVENTS = {
    "llm.call.started", "llm.call.finished", "llm.call.failed",
    "llm.call.blocked", "tool.call.started", "tool.call.finished",
    "tool.call.failed", "tool.call.blocked", "approval.requested",
    "approval.granted", "approval.denied", "plugin.loaded",
    "plugin.unloaded", "plugin.failed", "agent.message.received",
    "agent.message.sent", "memory.write", "memory.read",
    "rag.index.write", "rag.query", "federation.stale",
    "federation.unavailable", "federation.revoked",
}
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
VER_RE = re.compile(r"^\d+\.\d+\.\d+$")
API_RE = re.compile(r"^>=(\d+)\.(\d+)$")
ENTRY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\.py$")
ACTION_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
SECRET_KEY_RE = re.compile(r"^[a-z0-9_]{1,32}$")

manifests = sorted(PLUGINS.glob("*/plugin.yaml"))
check_(f"the pack still has {len(manifests)} manifests (count moves with each wave)", len(manifests) >= 80,
       str(len(manifests)))

bad = []
for m in manifests:
    pid = m.parent.name
    try:
        d = yaml.safe_load(m.read_text(encoding="utf-8"))
    except Exception as e:
        bad.append(f"{pid}: YAML does not parse ({type(e).__name__})")
        continue
    unknown = set(d) - TOP_LEVEL
    if unknown:
        bad.append(f"{pid}: unknown manifest keys {sorted(unknown)} "
                   "(the kernel would refuse to load this plugin)")
    if not NAME_RE.match(str(d.get("name", ""))):
        bad.append(f"{pid}: bad name {d.get('name')!r}")
    if not VER_RE.match(str(d.get("version", ""))):
        bad.append(f"{pid}: bad semver {d.get('version')!r}")
    api = str(d.get("api", ""))
    mm = API_RE.match(api)
    if not mm or (int(mm.group(1)), int(mm.group(2))) > (2, 2):
        bad.append(f"{pid}: api {api!r} does not parse or exceeds kernel 2.2")
    elif (int(mm.group(1)), int(mm.group(2))) < (2, 1):
        bad.append(f"{pid}: api {api!r} below the pack floor >=2.1")
    if not ENTRY_RE.match(str(d.get("entry", ""))):
        bad.append(f"{pid}: bad entry {d.get('entry')!r}")
    perms = d.get("permissions") or {}
    up = set(perms) - PERM_KEYS
    if up:
        bad.append(f"{pid}: unknown permission keys {sorted(up)}")
    for i, c in enumerate(perms.get("config") or []):
        uc = set(c) - CONFIG_KEYS
        if uc:
            bad.append(f"{pid}: permissions.config[{i}] unknown keys {sorted(uc)}")
        if not SECRET_KEY_RE.match(str(c.get("key", ""))):
            bad.append(f"{pid}: config key {c.get('key')!r} not lowercase-safe")
    for i, a in enumerate(d.get("actions") or []):
        ua = set(a) - ACTION_KEYS
        if ua:
            bad.append(f"{pid}: actions[{i}] unknown keys {sorted(ua)}")
        if not ACTION_NAME_RE.match(str(a.get("name", ""))):
            bad.append(f"{pid}: action name {a.get('name')!r} invalid")
    if d.get("on_failure") and d["on_failure"] not in ON_FAILURE:
        bad.append(f"{pid}: on_failure {d['on_failure']!r} invalid")
    uh = set(d.get("hooks") or []) - HOOKS
    if uh:
        bad.append(f"{pid}: unknown hooks {sorted(uh)}")
    for ev in d.get("events") or []:
        if str(ev) not in KERNEL_EVENTS and not str(ev).startswith("custom."):
            bad.append(f"{pid}: event {ev!r} outside the kernel bus "
                       "catalogue and custom.*")

check_("every manifest matches the kernel schema", not bad,
       "; ".join(bad[:6]))

finish(state, "manifest-schema gate")
