"""TarelGo AIA v1.3.0 — ways-pro plugin suite.

  - manifest sanity (name matches folder, actions declared, disabled ships)
  - DISABLED by default: discovery -> enabled=0, actions refused
  - enable() -> loads, ways_status / ways_clients / ways_ledger / ways_test
    answer real data over the aia.ways core
  - ways_invite issues a real one-shot invitation; the token redeems
  - ways_revoke kills a grant for real
  - disable() -> refused again

Run:  python3 tests/test_plugins_v130.py     (expect ALL GREEN)
"""
import importlib.util
import json
import os
import pathlib
import shutil
import sys
import tempfile

os.environ["AIA_DATA_DIR"] = "/tmp/aia-plugins-v130"
os.environ["AIA_ADMIN_PATH"] = "panel-unit"
os.environ["AIA_SCHEDULER"] = "0"
os.environ["AIA_DEMO_SEED"] = "0"
os.environ["AIA_PLUGINS"] = "1"
os.environ["TARELGO_FEDERATION_MODE"] = "core"
os.environ["TARELGO_WAYS_HUB_ENABLED"] = "1"
os.environ["TARELGO_WAYS_MAX_CALLS_DAY"] = "10"
shutil.rmtree("/tmp/aia-plugins-v130", ignore_errors=True)
pathlib.Path("/tmp/aia-plugins-v130").mkdir(parents=True)
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CHECKS = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))
    print(f"  [{'ok ' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


import yaml  # noqa: E402
from aia import db, federation, ways  # noqa: E402
from aia.engine import actions as actions_mod  # noqa: E402
from aia.plugins import manager  # noqa: E402

db.init()
federation.ensure()
federation.create_federation("Ways Plug Fed")

print("== manifest sanity ==")
path = ROOT / "plugins" / "ways-pro"
manifest = yaml.safe_load((path / "plugin.yaml").read_text())
check("manifest name matches folder", manifest["name"] == "ways-pro")
check("ships disabled (default_on false)", manifest["default_on"] is False)
anames = {a["name"] for a in manifest["actions"]}
check("actions declared",
      {"ways_status", "ways_invite", "ways_clients", "ways_revoke",
       "ways_ledger", "ways_test"} <= anames, str(sorted(anames)))
spec = importlib.util.spec_from_file_location("ways_pro", path / "plugin.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
check("plugin module imports (no 1.x refusal anymore)", hasattr(mod, "action_ways_status"))
check("provider_select hook dormant (returns None)", mod.hook_provider_select({}) is None)

print("== disabled by default ==")
manager.discover()
row = db.one("SELECT enabled FROM plugins WHERE name='ways-pro'")
check("discovery leaves it disabled (enabled=0)", row["enabled"] == 0)
res = actions_mod.run_action("ways_status", {}, {})
check("ways_status refused while disabled", res is False or "disabled" in str(res),
      str(res)[:100])

print("== enable -> actions answer ==")
done, msg = manager.enable("ways-pro")
check("enable() ok", done, msg[:120])
ok, card = actions_mod.run_action("ways_status", {}, {})
check("ways_status answers live data", ok and card.get("ways_version") == "1.3"
      and card.get("doors") == "open", str(card)[:120])
ok, lst = actions_mod.run_action("ways_clients", {}, {})
check("ways_clients answers (empty at first)", ok and lst["count"] == 0, str(lst)[:80])

ok, inv = actions_mod.run_action("ways_invite", {"kind": "external_agent",
                                                 "redirect_uri": "http://localhost:9/cb"}, {})
check("ways_invite issues a real invitation", ok and inv["invitation"].startswith("tgwinv_"),
      str(inv)[:100])
out = ways.redeem_invitation(inv["invitation"])
check("invitation redeems over the core", out["tgw"].startswith("tgw_"))
ok, lst = actions_mod.run_action("ways_clients", {}, {})
check("ways_clients shows the new client", ok and lst["count"] == 1
      and lst["clients"][0]["tgw"] == out["tgw"], str(lst)[:100])

ok, led = actions_mod.run_action("ways_ledger", {"limit": 10}, {})
check("ways_ledger answers", ok and "entries" in led, str(led)[:80])
ok, t = actions_mod.run_action("ways_test", {}, {})
check("ways_test: no routes configured -> honest dormant note",
      ok and t.get("routes") == 0, str(t)[:100])

print("== revoke via action ==")
ok, rv = actions_mod.run_action("ways_revoke", {"tgw": out["tgw"], "reason": "plugin test"}, {})
check("ways_revoke kills the grant", ok and rv["ok"] is True, str(rv)[:100])
check("client really revoked", ways.client(out["tgw"])["status"] == "revoked")

print("== disable -> refused again ==")
manager.disable("ways-pro")
res = actions_mod.run_action("ways_status", {}, {})
check("ways_status refused again after disable", res is False or "disabled" in str(res),
      str(res)[:100])

print()
green = sum(1 for _, okc, _ in CHECKS if okc)
print(f"{green}/{len(CHECKS)} checks green")
print("ALL GREEN" if green == len(CHECKS) else "FAILED")
sys.exit(0 if green == len(CHECKS) else 1)
