"""Standalone suite for the mobile-bridge plugin (no kernel needed).

Covers: catalogue validation (structure, uniqueness, group refs, field
types, run.act == action), the three read-only actions, and the command
door contract (token as the second factor, verdict attribution, the
double allowlist on run_action, fail-closed refusals + audit).
Cross-plugin sanity: every catalogued action id must exist in some
manifest in this pack (the catalogue never invents actions).
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from fake_ctx import FakeCtx, load_entry, manifest, PLUGINS  # noqa: E402

PLUGIN = "mobile-bridge"
PASS = 0


def ok(cond, label):
    global PASS
    if not cond:
        print(f"  [FAIL] {label}")
        raise AssertionError(label)
    PASS += 1
    print(f"  [ok ] {label}")


def has_log(ctx, fragment):
    """FakeCtx logs are (level, message) tuples."""
    return any(fragment in msg for _lvl, msg in ctx.logs)


def fresh(tmp, config=None, secrets=None):
    ctx = FakeCtx(PLUGIN, tmp, config=config, secrets=secrets)
    mod = load_entry(PLUGIN, f"test_mobile_bridge_{abs(hash(str(tmp)))}")
    mod.on_load(ctx)
    return mod, ctx


def main():
    import tempfile

    print("== catalogue: load & structure ==")
    with tempfile.TemporaryDirectory() as tmp:
        mod, ctx = fresh(pathlib.Path(tmp))
        catalog = mod._CATALOG
        ok(catalog["catalog_version"] == "2026.12.1", "catalogue version pinned")
        gids = [g["id"] for g in catalog["groups"]]
        ok(len(gids) == 5 and gids[0] == "approvals", "five groups, approvals first")
        ok(len(catalog["actions"]) == 22, "22 catalogued actions")
        ok(all(a["group"] in gids for a in catalog["actions"]),
           "every action points at a real group")
        ok(all((a.get("run") or {}).get("act") == a["action"]
               for a in catalog["actions"]),
           "run.act matches the action id everywhere")
        ok(all(isinstance(a.get("mobile_visible"), bool)
               for a in catalog["actions"]), "mobile_visible is a bool flag")

    print("== catalogue: cross-pack reality check ==")
    with tempfile.TemporaryDirectory() as tmp:
        mod, _ctx = fresh(pathlib.Path(tmp))
        real_actions = set()
        for pdir in PLUGINS.iterdir():
            f = pdir / "plugin.yaml"
            if not f.exists():
                continue
            try:
                m = manifest(pdir.name)
            except Exception:  # noqa: BLE001 — a broken stranger is not ours
                continue
            for a in m.get("actions") or []:
                real_actions.add(a["name"])
        missing = [a["action"] for a in mod._CATALOG["actions"]
                   if a["action"] not in real_actions]
        ok(not missing, f"every catalogued action exists in the pack ({missing})")
        self_declared = {a["name"] for a in manifest(PLUGIN)["actions"]}
        ok({"mobile_catalog", "mobile_hitl_queue", "mobile_summary"}
           <= self_declared, "manifest declares the three mobile actions")

    print("== mobile_catalog ==")
    with tempfile.TemporaryDirectory() as tmp:
        mod, ctx = fresh(pathlib.Path(tmp))
        okres, detail = mod.action_mobile_catalog({})
        ok(okres and isinstance(detail, str), "returns a JSON string")
        data = json.loads(detail)
        ok(data["counts"] == {"groups": 5, "actions": 22, "mobile_visible": 22},
           "counts match the catalogue")
        ok(any(e[0] == "custom.tarelgo.mobile.summary" for e in ctx.events),
           "summary event emitted on the declared bus name")

    print("== mobile_hitl_queue ==")
    with tempfile.TemporaryDirectory() as tmp:
        mod, ctx = fresh(pathlib.Path(tmp), config={"mobile_prompt_clip": "60"})
        ctx.approvals = [
            {"id": 7, "agent_name": "AIA", "prompt": "x" * 200,
             "created_at": "2026-12-21T10:00:00",
             "expires_at": "2026-12-22T10:00:00"},
        ]
        okres, detail = mod.action_mobile_hitl_queue({})
        data = json.loads(detail)
        ok(okres and data["pending"] == 1, "one pending card")
        card = data["cards"][0]
        ok(card["id"] == 7 and card["agent_name"] == "AIA", "card fields carried")
        ok(len(card["prompt"]) <= 61 and card["prompt"].endswith("…"),
           "prompt clipped with an honest ellipsis")
        ok(card["age_min"] >= 0, "age computed, not negative")
        ctx.approvals = [{"id": 8, "agent_name": "AIKI", "prompt": "ok",
                          "created_at": "not-a-stamp", "expires_at": ""}]
        _ok2, detail2 = mod.action_mobile_hitl_queue({})
        ok(json.loads(detail2)["cards"][0]["age_min"] == -1,
           "unparseable stamp -> honest -1, no crash")

    print("== mobile_summary ==")
    with tempfile.TemporaryDirectory() as tmp:
        mod, ctx = fresh(pathlib.Path(tmp))
        ctx.pride = [{"id": 1, "name": "AIA", "breed": "leader",
                      "status": "active", "active_tasks": 2}]
        ctx.approvals = [{"id": 9, "agent_name": "AIKI",
                          "prompt": "Publish?", "expires_at": "tomorrow"}]
        okres, detail = mod.action_mobile_summary({})
        data = json.loads(detail)
        ok(okres and data["approvals_pending"] == 1, "pending count carried")
        ok(data["agents"][0]["name"] == "AIA", "pride roster passed through")
        ok(data["approval_cards"][0]["prompt"] == "Publish?", "card prompt intact")

    print("== command door: token discipline ==")
    with tempfile.TemporaryDirectory() as tmp:
        mod, ctx = fresh(pathlib.Path(tmp),
                         secrets={"mobile_device_token": "tok-1"})
        raised = None
        try:
            mod.on_ingest(ctx, {"headers": {}, "json": {"op": "ping"},
                                "ip": "10.0.0.9"})
        except ValueError as exc:
            raised = str(exc)
        ok(raised == "missing device token", "no token header -> refused")
        raised = None
        try:
            mod.on_ingest(ctx, {"headers": {"x-mobile-token": "nope"},
                                "json": {"op": "ping"}, "ip": "10.0.0.9"})
        except ValueError as exc:
            raised = str(exc)
        ok(raised == "bad device token", "wrong token -> refused")
        ok(has_log(ctx, "bad device token"), "refusal audited")

        mod.on_ingest(ctx, {"headers": {"x-mobile-token": "tok-1"},
                            "json": {"op": "ping"}, "ip": "10.0.0.9"})
        ok(has_log(ctx, "ping"), "correct token -> ping accepted")

    print("== command door: inert without config ==")
    with tempfile.TemporaryDirectory() as tmp:
        mod, ctx = fresh(pathlib.Path(tmp))  # token secret NOT set
        raised = None
        try:
            mod.on_ingest(ctx, {"headers": {"x-mobile-token": "tok-1"},
                                "json": {"op": "ping"}, "ip": "10.0.0.9"})
        except ValueError as exc:
            raised = str(exc)
        ok(raised == "door not configured", "unset secret keeps the door inert")
        ok(has_log(ctx, "inert"), "inert state audited")
        mod2, ctx2 = fresh(pathlib.Path(tmp),
                           config={"mobile_require_token": "false"})
        mod2.on_ingest(ctx2, {"headers": {}, "json": {"op": "ping"},
                              "ip": "10.0.0.9"})
        ok(has_log(ctx2, "ping"), "explicit opt-out opens ping")

    print("== command door: hitl_resolve ==")
    with tempfile.TemporaryDirectory() as tmp:
        mod, ctx = fresh(pathlib.Path(tmp),
                         secrets={"mobile_device_token": "tok-1"})
        hdr = {"x-mobile-token": "tok-1"}
        raised = None
        try:
            mod.on_ingest(ctx, {"headers": hdr, "ip": "-",
                                "json": {"op": "hitl_resolve",
                                         "approval_id": "abc",
                                         "approved": True}})
        except ValueError as exc:
            raised = str(exc)
        ok(raised == "approval_id must be an integer", "bad id refused")
        raised = None
        try:
            mod.on_ingest(ctx, {"headers": hdr, "ip": "-",
                                "json": {"op": "hitl_resolve",
                                         "approval_id": 5,
                                         "approved": "yes"}})
        except ValueError as exc:
            raised = str(exc)
        ok(raised == "approved must be true or false", "string verdict refused")

        mod.on_ingest(ctx, {"headers": hdr, "ip": "-",
                            "json": {"op": "hitl_resolve", "approval_id": 5,
                                     "approved": True, "by": "pixel-8"}})
        ok(ctx.resolved and ctx.resolved[0] == (5, True, "mobile:pixel-8"),
           "verdict applied with forced mobile: attribution")
        ok(any(e[0] == "custom.tarelgo.mobile.verdict" for e in ctx.events),
           "verdict event on the declared bus name")

        ctx.resolved.clear()
        ctx.approval_resolve_ok = False
        raised = None
        try:
            mod.on_ingest(ctx, {"headers": hdr, "ip": "-",
                                "json": {"op": "hitl_resolve", "approval_id": 6,
                                         "approved": False}})
        except ValueError as exc:
            raised = str(exc)
        ok(raised is not None and "kernel says no" in raised,
           "kernel refusal surfaces as a clean door error")

    print("== command door: run_action double allowlist ==")
    with tempfile.TemporaryDirectory() as tmp:
        mod, ctx = fresh(
            pathlib.Path(tmp), secrets={"mobile_device_token": "tok-1"},
            config={"mobile_default_agent_id": "3",
                    "mobile_allow_agents": "4, 5"})
        hdr = {"x-mobile-token": "tok-1"}

        raised = None
        try:
            mod.on_ingest(ctx, {"headers": hdr, "ip": "-",
                                "json": {"op": "run_action",
                                         "action": "temple_reincarnate"}})
        except ValueError as exc:
            raised = str(exc)
        ok(raised == "action is not allowlisted for mobile",
           "non-catalogue action refused (destructive ritual)")
        ok(has_log(ctx, "not in the mobile catalogue"),
           "allowlist refusal audited")
        raised = None
        try:
            mod.on_ingest(ctx, {"headers": hdr, "ip": "-",
                                "json": {"op": "run_action",
                                         "action": "dash_health",
                                         "agent_id": 9}})
        except ValueError as exc:
            raised = str(exc)
        ok(raised == "agent is not allowlisted for mobile",
           "unknown agent refused")

        mod.on_ingest(ctx, {"headers": hdr, "ip": "-",
                            "json": {"op": "run_action",
                                     "action": "dash_health",
                                     "params": {}}})
        ok(ctx.tasks and ctx.tasks[0][0] == 3,
           "unpinned run lands on the default agent")
        ok(ctx.tasks[0][2] == {"act": "dash_health", "params": {}},
           "tree built from the catalogue template")

        mod.on_ingest(ctx, {"headers": hdr, "ip": "-",
                            "json": {"op": "run_action", "action": "log_search",
                                     "params": {"q": "error"}, "agent_id": 5}})
        ok(ctx.tasks[-1][0] == 5, "pinned agent from the allowlist works")
        ok(any(e[0] == "custom.tarelgo.mobile.run" for e in ctx.events),
           "run event on the declared bus name")

        ctx.task_results = [(False, "daily task cap reached")]
        raised = None
        try:
            mod.on_ingest(ctx, {"headers": hdr, "ip": "-",
                                "json": {"op": "run_action",
                                         "action": "dash_health"}})
        except ValueError as exc:
            raised = str(exc)
        ok(raised is not None and "daily task cap" in raised,
           "kernel task refusal surfaces as a clean door error")

        mod3, ctx3 = fresh(pathlib.Path(tmp), secrets={"mobile_device_token": "t"})
        raised = None
        try:
            mod3.on_ingest(ctx3, {"headers": {"x-mobile-token": "t"}, "ip": "-",
                                  "json": {"op": "run_action",
                                           "action": "dash_health"}})
        except ValueError as exc:
            raised = str(exc)
        ok(raised is not None and "no agent pinned" in raised,
           "no default agent configured -> unpinned run refused")

    print("== command door: unknown op & bad bodies ==")
    with tempfile.TemporaryDirectory() as tmp:
        mod, ctx = fresh(pathlib.Path(tmp), secrets={"mobile_device_token": "t"})
        hdr = {"x-mobile-token": "t"}
        raised = None
        try:
            mod.on_ingest(ctx, {"headers": hdr, "ip": "-",
                                "json": {"op": "self_destruct"}})
        except ValueError as exc:
            raised = str(exc)
        ok(raised is not None and "unknown op" in raised, "unknown op refused")
        raised = None
        try:
            mod.on_ingest(ctx, {"headers": hdr, "ip": "-", "json": [1, 2]})
        except ValueError as exc:
            raised = str(exc)
        ok(raised == "send a JSON object: {\"op\": ...}",
           "non-object body refused")
        raised = None
        try:
            mod.on_ingest(ctx, {"headers": hdr, "ip": "-", "json": None})
        except ValueError as exc:
            raised = str(exc)
        ok(raised == "send a JSON object: {\"op\": ...}",
           "no JSON body refused")

    print("== validation: malformed catalogues fail at load ==")
    real_catalog = (PLUGINS / PLUGIN / "catalog.json").read_text("utf-8")
    cases = {
        "duplicate action": lambda c: c["actions"].append(dict(c["actions"][0])),
        "unknown group": lambda c: c["actions"][0].update(group="ghosts"),
        "run.act mismatch": lambda c: c["actions"][0]["run"].update(act="other"),
        "bad field type": lambda c: c["actions"][9]["form"][0].update(type="magic"),
        "no version": lambda c: c.pop("catalog_version"),
        "empty groups": lambda c: c.update(groups=[]),
        "bad action name": lambda c: c["actions"][0].update(action="BadName"),
        "bad form key": lambda c: c["actions"][9]["form"][0].update(key="9bad"),
    }
    mod, _ctx = fresh(pathlib.Path(tempfile.mkdtemp()))
    for label, mutate in cases.items():
        catalog = json.loads(real_catalog)
        mutate(catalog)
        raised = None
        try:
            mod._validate_catalog(catalog)
        except ValueError:
            raised = "rejected"
        ok(raised == "rejected", f"rejected: {label}")

    print(f"\nALL GREEN: {PASS}/{PASS} checks passed")


if __name__ == "__main__":
    main()
