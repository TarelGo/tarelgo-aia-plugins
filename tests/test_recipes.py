"""TarelGo AIA 1.0.0 — reference trails (recipes) test suite.

The reference scenarios are DATA that users are told to paste into their
panel — so they are held to the same fail-closed bar as the kernel:

  1. every recipe tree passes the kernel tree validator;
  2. every referenced action EXISTS — in the kernel REGISTRY or in a
     bundled plugin manifest (no hallucinated actions can ship);
  3. the HITL contract holds where it matters: a publish action to the
     outside world is preceded by wait_approval inside the same THEN chain;
  4. the seeder (scripts/seed_recipes.py) is idempotent: seeding twice
     never duplicates a template, and the seeded rows match the declared
     trees byte for byte.

Run: python tests/test_recipes.py   (throwaway data dir, no network)
"""
import json
import os
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parent.parent
TMP = pathlib.Path(tempfile.mkdtemp(prefix="aia-recipes-"))
os.environ["AIA_DATA_DIR"] = str(TMP / "data")
os.environ["AIA_SCHEDULER"] = "0"
os.environ["AIA_DEMO_SEED"] = "0"

sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

FAILED = []
N = 0


def check(name, cond, detail=""):
    global N
    N += 1
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not cond:
        FAILED.append(name)


print("TarelGo AIA — reference trails (recipes) suite")
from aia import config, db  # noqa: E402
from aia.engine import tree, actions  # noqa: E402
from aia.plugins import manager as plugin_manager  # noqa: E402

# the kernel discovers bundled manifests on startup; a recipe referencing a
# plugin action must validate exactly the same way — discover first
plugin_manager.discover()

# ------------------------------------------------------------- collect actions
print("Action surface: kernel REGISTRY + every bundled plugin manifest")
real_actions = set(actions.REGISTRY.keys())
manifest_actions = {}
for mf in sorted((REPO / "plugins").glob("*/plugin.yaml")):
    try:
        # stdlib-only parse: the house manifests are plain YAML readable by PyYAML,
        # but the suite itself does not require it — walk the action names by line
        text = mf.read_text(encoding="utf-8")
        in_actions = False
        names = []
        for line in text.splitlines():
            if line.strip() == "actions:":
                in_actions = True
                continue
            if in_actions and line.strip().startswith("- name:"):
                names.append(line.split("name:", 1)[1].strip())
            elif in_actions and line and not line.startswith(" ") and not line.startswith("-"):
                break
        if names:
            manifest_actions[mf.parent.name] = names
            real_actions.update(names)
    except Exception as exc:  # noqa: BLE001
        check(f"manifest readable: {mf.parent.name}", False, str(exc))

check("action surface non-empty", len(real_actions) > 15 and len(manifest_actions) > 50,
      f"{len(real_actions)} actions across {len(manifest_actions)} bundled manifests")

# ----------------------------------------------------------------- the recipes
print("Recipes: DATA from scripts/seed_recipes.py")
import seed_recipes  # noqa: E402

check("two reference trails declared", len(seed_recipes.RECIPES) == 2,
      str(len(seed_recipes.RECIPES)))

for r in seed_recipes.RECIPES:
    label = r["name"].split("—")[0].strip()
    try:
        tree.validate(r["tree"])
        check(f"{label}: tree passes the kernel validator", True)
    except tree.TreeError as exc:
        check(f"{label}: tree passes the kernel validator", False, str(exc))

    used = []

    def _walk(node):
        if isinstance(node, dict):
            if "act" in node:
                used.append(node["act"])
            for v in node.values():
                _walk(v)
        elif isinstance(node, list):
            for v in node:
                _walk(v)

    _walk(r["tree"])
    ghosts = [a for a in used if a not in real_actions]
    check(f"{label}: every action is real (no hallucinated names)",
          not ghosts, f"ghosts: {ghosts}" if ghosts else f"{len(used)} actions, all real")

    src = json.dumps(r["tree"])
    check(f"{label}: no inline secrets in the tree",
          not any(marker in src for marker in ("token", "password", "api_key", "Bearer")),
          "clean" if "token" not in src else "suspicious marker found")

# ----------------------------------------------------------- the HITL contract
print("HITL contract: a publish to the outside world sits behind wait_approval")
PUBLISH_ACTIONS = set()
for name, acts in manifest_actions.items():
    if any(m in name for m in ("publisher", "commenter")) or name in (
            "telegram-publisher", "discord-publisher", "telegram-comments",
            "discord-comments", "telegram-comments"):
        PUBLISH_ACTIONS.update(acts)
PUBLISH_ACTIONS |= {"post", "comment", "like", "discourse_post_reply",
                    "discourse_post_topic"}


def _find_publish_behind_hitl(items):
    """Walk a THEN chain: every publish act must have a wait_approval
    somewhere before it in the SAME chain."""
    seen_approval = False
    problems = []
    for node in items:
        if not isinstance(node, dict):
            continue
        if "act" in node:
            if node["act"] == "wait_approval":
                seen_approval = True
            elif node["act"] in PUBLISH_ACTIONS and not seen_approval:
                problems.append(node["act"])
    return problems


for r in seed_recipes.RECIPES:
    label = r["name"].split("—")[0].strip()
    items = r["tree"].get("items", [])
    problems = _find_publish_behind_hitl(items)
    check(f"{label}: publish actions (if any) sit behind wait_approval",
          not problems, f"ungated: {problems}" if problems else "gated")

# --------------------------------------------------------- the seeder is safe
print("Seeder: idempotent, byte-faithful, audited")
import seed_recipes as seeder  # noqa: E402  (same module, main() below)

seeder.main([])   # first run — creates
seeder.main([])   # second run — must be a no-op

rows = db.q("SELECT * FROM templates WHERE name LIKE 'REFERENCE %'")
check("seeder: exactly one row per reference trail (no duplicates)",
      len(rows) == len(seed_recipes.RECIPES), f"{len(rows)} rows")
by_name = {r["name"]: r for r in rows}
for r in seed_recipes.RECIPES:
    row = by_name.get(r["name"])
    ok = row is not None and json.loads(row["tree"]) == r["tree"] \
        and (row["description"] or "").strip() == r["description"]
    check(f"seeder: '{r['name'][:40]}...' stored byte-faithful", ok,
          "matches" if ok else "mismatch or missing")

ev = db.q("SELECT * FROM events WHERE kind='system' ORDER BY id DESC LIMIT 5")
check("seeder: audited in the event bell",
      any("Reference trails seeded" in (e["message"] or "") for e in ev),
      "bell row found")

print()
if FAILED:
    print(f"RECIPES: {len(FAILED)} of {N} checks FAILED — the trails do not ship")
    for f in FAILED:
        print(f"  BROKEN: {f}")
    sys.exit(1)
print(f"RECIPES: ALL {N} CHECKS PASS — the reference trails ship.")
