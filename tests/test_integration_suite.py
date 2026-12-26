"""Standalone pack-level suite for the six *-connect plugins (the
user-ordered cross-system integrations wave).

Runs with plain python3 (battery contract: prints ALL GREEN, non-zero
exit on failure) AND stays pytest-compatible. Checks the kernel-load
invariants for the six plugins plus the pack invariants:

  - manifests follow the strict kernel schema (no unknown keys), api
    >=2.1, default_on false, custom.* events declared;
  - every declared action function exists in the entry module;
  - action names are GLOBALLY unique across the whole pack (a collision
    aborts the kernel load; github-bridge/tarelgo-github carry the
    pre-existing `gh_search` and are exempted);
  - secret keys and network hosts match the kernel regexes;
  - each plugin ships README metadata, CHANGELOG, LICENSE and an offline
    pytest suite, and is registered in the audit engine WAVES;
  - PLUGINS.md lists all six and the catalog count matches disk;
  - SHA256SUMS.txt covers every plugin .py/.yaml file and verifies.
"""
import hashlib
import importlib.util
import pathlib
import re
import sys

import yaml

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
PLUGINS = ROOT / "plugins"

CONNECT = ["crm-connect", "calendar-connect", "chat-connect",
           "storage-connect", "meetings-connect", "collab-connect"]

ALLOWED_TOP = {"name", "version", "api", "description", "entry",
               "permissions", "actions", "priority", "hooks", "events",
               "on_failure", "default_on", "provides_ui_config", "sandbox"}
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
SECRET_RE = re.compile(r"^[a-z0-9_]{1,32}$")
HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$")

sys.path.insert(0, str(HERE))
from fake_ctx import check, finish  # noqa: E402

state: list = []


def check_(name, cond, detail=""):
    return check(name, cond, detail, state=state)


def load_entry(pid: str):
    manifest = yaml.safe_load((PLUGINS / pid / "plugin.yaml")
                              .read_text(encoding="utf-8"))
    spec = importlib.util.spec_from_file_location(
        f"tarelgo_pack_check_{pid.replace('-', '_')}",
        PLUGINS / pid / manifest["entry"])
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return manifest, mod


print("== the six *-connect manifests follow the strict kernel schema ==")
manifests = {}
for pid in CONNECT:
    m = yaml.safe_load((PLUGINS / pid / "plugin.yaml").read_text(encoding="utf-8"))
    manifests[pid] = m
    unknown = set(m) - ALLOWED_TOP
    ok = (m["name"] == pid and m.get("default_on") is False
          and re.match(r"^>=\s*2\.1", str(m.get("api", "")))
          and not unknown
          and any(str(e).startswith("custom.") for e in m.get("events") or []))
    check_(f"{pid}: name/api>=2.1/default_on/schema/events", ok,
          f"unknown={sorted(unknown)}")
    perms = m.get("permissions") or {}
    secrets_ok = all(SECRET_RE.match(s) for s in perms.get("secrets") or [])
    hosts_ok = all(HOST_RE.match(h) for h in perms.get("network") or [])
    check_(f"{pid}: secret keys + network hosts regexes", secrets_ok and hosts_ok)

print("== every declared action function exists; names pack-unique ==")
all_actions = {}
for y in PLUGINS.glob("*/plugin.yaml"):
    m = yaml.safe_load(y.read_text(encoding="utf-8"))
    if not m or m.get("name") != y.parent.name:
        continue
    for act in m.get("actions") or []:
        all_actions.setdefault(act["name"], set()).add(m["name"])
bad = {a: sorted(p) for a, p in all_actions.items()
       if len(p) > 1 and a != "gh_search"}   # gh_search is pre-existing
check_("action names globally unique across the pack (gh_search exempt)",
      not bad, str(bad)[:200])
for pid in CONNECT:
    m, mod = load_entry(pid)
    ok = True
    for act in m["actions"]:
        fn = getattr(mod, act["function"], None)
        if not callable(fn) or act["function"] != f"action_{act['name']}" \
                or not str(act.get("description", "")).strip():
            ok = False
    check_(f"{pid}: {len(m['actions'])} actions defined + described", ok)

print("== no undeclared custom.* emissions ==")
for pid in CONNECT:
    m, mod = load_entry(pid)
    src = (PLUGINS / pid / m["entry"]).read_text(encoding="utf-8")
    emitted = set(re.findall(r'event_emit\(\s*"([\w.]+)"', src))
    declared = set(m.get("events") or [])
    check_(f"{pid}: emitted {sorted(emitted)} <= declared", emitted <= declared,
          str(emitted - declared))

print("== per-plugin conventions (README meta, CHANGELOG, LICENSE, tests) ==")
for pid in CONNECT:
    d = PLUGINS / pid
    readme = (d / "README.md").read_text(encoding="utf-8")
    version = manifests[pid]["version"]
    ok = ("**License:** MIT" in readme[:400]
          and "**Author:** TarelGo" in readme[:400]
          and version in readme
          and version in (d / "CHANGELOG.md").read_text(encoding="utf-8")
          and (d / "LICENSE").exists()
          and list((d / "tests").glob("test_*.py")))
    check_(f"{pid}: README meta + version + CHANGELOG + LICENSE + suite", ok)

check_("audit engine WAVES registers all six",
      all(f'"{pid}"' in (ROOT / "tools" / "audit_plugins.py")
          .read_text(encoding="utf-8") for pid in CONNECT))

print("== catalog + checksums ==")
text = (ROOT / "PLUGINS.md").read_text(encoding="utf-8")
disk = len([y for y in PLUGINS.glob("*/plugin.yaml")
            if yaml.safe_load(y.read_text(encoding="utf-8"))])
m_count = re.search(r"full catalog \((\d+)\)", text)
check_(f"PLUGINS.md header count == valid manifests on disk ({disk})",
      bool(m_count) and int(m_count.group(1)) == disk)
check_("PLUGINS.md lists all six",
      all(f"`{pid}`" in text for pid in CONNECT))

sums = (ROOT / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
listed = {line.split("  ", 1)[1]: line.split("  ", 1)[0]
          for line in sums if "  " in line}
mismatch = []
count = 0
for f in PLUGINS.rglob("*"):
    if f.is_file() and f.suffix in (".py", ".yaml") \
            and "__pycache__" not in f.parts:
        rel = str(f.relative_to(ROOT))
        count += 1
        if listed.get(rel) != hashlib.sha256(f.read_bytes()).hexdigest():
            mismatch.append(rel)
check_(f"SHA256SUMS verifies ({count} files)", not mismatch,
      str(mismatch[:3]))

sys.exit(finish(state, "test_integration_suite"))
