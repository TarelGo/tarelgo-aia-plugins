#!/usr/bin/env python3
# Copyright (c) 2026 TarelGo. License: MIT.
# Audit engine for the bundled plugin pack: runs the 14-point
# "beauty & contract" checklist over every plugin in plugins/ and prints
# a per-plugin report (wave, status, score, missing items).
#
# Usage:
#   python3 tools/audit_plugins.py                 # human report
#   python3 tools/audit_plugins.py --json out.json # machine report
#   python3 tools/audit_plugins.py --md AUDIT.md   # markdown report
#   python3 tools/audit_plugins.py --ci            # CI gate: exit 1 on hard fails
#
# Hard CI gates (a plugin without these does not merge):
#   version, copyright, help (action descriptions + config tips), tests.
# Every other finding is advisory (scored, not blocking).

import argparse
import json
import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

ROOT = Path(__file__).resolve().parent.parent
PLUGINS = ROOT / "plugins"

SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
COPYRIGHT_RE = re.compile(r"Copyright \(c\) \d{4} TarelGo", re.I)
LICENSE_HEADER_RE = re.compile(r"License[:\s]*MIT", re.I)

SECRET_PATTERNS = [
    r"sk-[A-Za-z0-9]{20,}",           # OpenAI-style key
    r"ghp_[A-Za-z0-9]{30,}",          # GitHub PAT
    r"github_pat_[A-Za-z0-9_]{20,}",  # GitHub fine-grained PAT
    r"xox[baprs]-[A-Za-z0-9-]{10,}",  # Slack token
    r"AKIA[0-9A-Z]{16}",              # AWS access key id
    r"AIza[0-9A-Za-z\-_]{35}",        # Google API key
    r"eyJhbGciOi[A-Za-z0-9._-]{30,}", # bare JWT literal
]

# Static wave map (audit order from the beauty checklist):
#   0 = system (identity, security, logs) — fixed first
#   1 = channels & HITL
#   2 = actions / connections / tools
#   3 = observers & reference
WAVES = {
    0: [
        "temple", "null1-core", "null1-nexus", "sigil-directory",
        "sigil-reputation", "security-audit", "tarelgo-logs",
        "resource-limiter", "session-isolation-guard",
        "tool-call-policy-enforcer", "prompt-injection-guard",
        "dlp-redaction", "sso-gate", "plugin-supply-chain-guard",
        "security-regression-runner", "text-guard", "memory-guard",
        "compliance-evidence-chain", "tarelgo-hub", "webhook-hub",
        "multimodal-preprocessor", "behavioral-anomaly-detector",
    ],
    1: [
        "notify-hub", "courier", "scribe", "pride-call", "email-link",
        "telegram-approval", "telegram-comments", "telegram-link",
        "telegram-publisher", "discord-approval", "discord-comments",
        "discord-publisher", "x-publisher", "x-commenter",
        "reddit-commenter", "reddit-publisher", "mastodon-publisher",
        "bluesky-publisher", "ghost-publisher", "medium-publisher",
        "hashnode-publisher", "devto-publisher", "wordpress-publisher",
        "linkedin-publisher", "vk-publisher", "wechat-adapter",
        "whatsapp-adapter", "max-adapter", "channel-relay", "slack-adapter",
        "mobile-bridge", "mcp-bridge", "github-bridge", "discourse-bridge",
        "broadcast", "feedback-loop", "oauth-token-manager",
        "tarelgo-desk",
    ],
    2: [
        "atlas", "net-doctor", "searxng-search", "rss-reader", "web-eye",
        "page-watch", "files-io", "hashtag-tracker",
        "brand-mention-listener", "discourse-lead-tracker",
        "utm-link-builder", "task-composer", "tarelgo-github",
        "diagnostics-dashboard", "diagnostics-station",
        "service-onboarder", "plugin-forge", "ways-pro", "tunnel-keeper",
        "eval-runner", "mission-control", "aiki-hands",
        "crm-connect", "calendar-connect", "chat-connect",
        "storage-connect", "meetings-connect", "collab-connect",
        "analytics-connect", "backup-connect", "auth-connect",
        "payments-connect", "servicedesk-connect", "projects-connect",
        "documents-connect", "erp-connect", "cn-work-connect",
    ],
    3: ["example-hello"],
}

WAVE_OF = {name: w for w, names in WAVES.items() for name in names}


def yaml_load(path):
    if yaml is None:
        return None
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def wave_of(name):
    return WAVE_OF.get(name, 3)


_TEST_CACHE = None


def tests_exist(pid: str) -> bool:
    """A plugin counts as tested when a dedicated suite exists
    (tests/test_<id>.py or plugins/<id>/tests/) OR any suite in tests/
    references the plugin (load_module("..."), path mention)."""
    global _TEST_CACHE
    tname = pid.replace("-", "_")
    if (ROOT / "tests" / f"test_{tname}.py").exists():
        return True
    if (PLUGINS / pid / "tests").is_dir():
        return True
    if _TEST_CACHE is None:
        _TEST_CACHE = {}
        for suite in (ROOT / "tests").glob("*.py"):
            try:
                _TEST_CACHE[suite.name] = suite.read_text(encoding="utf-8",
                                                           errors="replace")
            except Exception:
                _TEST_CACHE[suite.name] = ""
    for name, text in _TEST_CACHE.items():
        if f'"{pid}"' in text or f"'{pid}'" in text or f"plugins/{pid}" in text:
            return True
    return False


def audit_plugin(pdir):
    """Return dict of findings for one plugin dir."""
    res = {
        "id": pdir.name,
        "wave": wave_of(pdir.name),
        "missing": [],
        "warn": [],
    }
    ypath = pdir / "plugin.yaml"
    y = yaml_load(ypath) or {}

    # -- 1. semver version -------------------------------------------------
    ver = str(y.get("version", "")).strip()
    res["version"] = ver
    if not SEMVER.match(ver):
        res["missing"].append("semver version in plugin.yaml")
        ver = ""

    # -- 2. api compatibility ---------------------------------------------
    api = str(y.get("api", "")).strip()
    res["api"] = api
    m = re.match(r"^>=\s*(\d+)\.(\d+)", api)
    if not m or (int(m.group(1)), int(m.group(2))) < (2, 1):
        res["missing"].append('api: ">=2.1" in plugin.yaml')

    # -- 3. manifest matches the kernel schema (no unknown keys) -----------
    unknown = set(y) - {"name", "version", "api", "description", "entry",
                        "permissions", "actions", "priority", "hooks",
                        "events", "on_failure", "default_on",
                        "provides_ui_config", "sandbox"}
    if unknown:
        res["missing"].append(
            f"manifest schema: unknown keys {sorted(unknown)} (kernel refuses)")

    # -- 4. author/license declared (README block; the kernel manifest
    #      schema rejects top-level author:/license: keys, so the pack
    #      declares them in the README metadata line + entry header) ------
    rd_probe = pdir / "README.md"
    ok_meta = False
    if rd_probe.exists():
        head = rd_probe.read_text(encoding="utf-8")[:400]
        ok_meta = (re.search(r"\*\*License:\*\* MIT", head)
                   and re.search(r"\*\*Author:\*\* TarelGo", head))
    if not ok_meta:
        res["missing"].append(
            "author/license declared (README Version/License/Author line)")

    # -- 5. entry + action wiring -------------------------------------------
    entry = str(y.get("entry", "")).strip()
    efile = pdir / entry if entry else None
    code = efile.read_text(encoding="utf-8") if efile and efile.exists() else ""
    if not code:
        res["missing"].append("entry file present")
        res["missing"].append("copyright header in entry")
    else:
        head = "\n".join(code.splitlines()[:40])
        if not COPYRIGHT_RE.search(head):
            res["missing"].append("copyright header in entry")
        if not LICENSE_HEADER_RE.search(head):
            res["missing"].append("License: MIT line in entry header")
        # every declared action function must exist in the entry file
        for act in y.get("actions") or []:
            fn = str(act.get("function", "")).strip()
            if not str(act.get("description", "")).strip():
                res["missing"].append(f"description for action {act.get('name')}")
            if fn and not re.search(rf"^\s*def\s+{re.escape(fn)}\s*\(", code, re.M):
                res["missing"].append(f"function {fn}() defined in entry")

    # -- 6. help: config tips -----------------------------------------------
    cfg = (y.get("permissions") or {}).get("config", []) or []
    for key in cfg:
        if not str(key.get("tip", "")).strip():
            res["missing"].append(f"tip: for config key {key.get('key')}")

    # -- 7. CHANGELOG.md mentions current version ---------------------------
    cl = pdir / "CHANGELOG.md"
    if not cl.exists():
        res["missing"].append("CHANGELOG.md with the current version")
    elif ver and ver not in cl.read_text(encoding="utf-8"):
        res["missing"].append("CHANGELOG.md mentions the current version")

    # -- 8. README: exists, version matches, license, example ---------------
    rd = pdir / "README.md"
    if not rd.exists():
        res["missing"].append("README.md (what/why/example)")
    else:
        text = rd.read_text(encoding="utf-8")
        if ver and ver not in text:
            res["missing"].append("README states the same version as plugin.yaml")
        if not re.search(r"\bMIT\b", text):
            res["missing"].append("README states the MIT license")
        if not re.search(r"(^#{1,3}\s*(Example|Usage|Quick|Contract))|```", text, re.M | re.I):
            res["missing"].append("README example/usage block")

    # -- 9. tests ------------------------------------------------------------
    if not tests_exist(pdir.name):
        res["missing"].append("tests (tests/test_<id>.py)")

    # -- 10. secrets hygiene (advisory) ---------------------------------------
    for pyf in list(pdir.glob("*.py")) + list(pdir.glob("*/*.py")):
        try:
            src = pyf.read_text(encoding="utf-8")
        except Exception:
            continue
        for pat in SECRET_PATTERNS:
            if re.search(pat, src):
                res["warn"].append(f"possible hardcoded secret in {pyf.name}")

    # -- 11. network calls carry timeouts (advisory) --------------------------
    net_calls = len(re.findall(r"requests\.(get|post|put|patch|delete|head)\(", code))
    tls = len(re.findall(r"timeout\s*=", code))
    if net_calls and tls == 0:
        res["warn"].append("network calls without visible timeout=")

    # -- 12. state bounds (advisory) -------------------------------------------
    if (y.get("permissions") or {}).get("fs"):
        cfg_keys = {str(k.get("key", "")) for k in cfg}
        bounded = any(k.startswith(("max_", "ttl", "retention")) for k in cfg_keys)
        if not bounded and not re.search(r"export|import|retention|TTL|rotate", code):
            res["warn"].append("fs state without visible cap/retention/export")

    res["score"] = 14 - len(res["missing"])
    res["status"] = "ok" if not res["missing"] else "gap"
    if res["missing"] and res["score"] >= 12:
        res["status"] = "near"
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description="Audit the plugin pack (14-point checklist)")
    ap.add_argument("--json", metavar="FILE", help="also write a JSON report")
    ap.add_argument("--md", metavar="FILE", help="also write a Markdown report")
    ap.add_argument("--ci", action="store_true",
                    help="exit 1 when a hard gate fails (version/copyright/help/tests)")
    ap.add_argument("--plugin", metavar="ID", help="audit a single plugin")
    args = ap.parse_args(argv)

    if not PLUGINS.exists():
        print(f"no plugins/ dir at {PLUGINS}", file=sys.stderr)
        return 2
    dirs = sorted(d for d in PLUGINS.iterdir()
                  if d.is_dir() and (d / "plugin.yaml").exists())
    if args.plugin:
        dirs = [d for d in dirs if d.name == args.plugin]

    results = [audit_plugin(d) for d in dirs]

    gates = ("semver version in plugin.yaml", "copyright header in entry",
             "tip: for config key", "tests (tests/test_<id>.py)",
             "description for action")
    hard = [r for r in results if any(
        m.startswith(gates) for m in r["missing"])]
    total_gap = sum(len(r["missing"]) for r in results)
    full = [r for r in results if not r["missing"]]

    # ---- human report -----------------------------------------------------
    by_wave = {}
    for r in results:
        by_wave.setdefault(r["wave"], []).append(r)
    print(f"TarelGo AIA plugin pack audit — {len(results)} plugins")
    for w in sorted(by_wave):
        wave_res = sorted(by_wave[w], key=lambda r: r["id"])
        ok = sum(1 for r in wave_res if not r["missing"])
        print(f"\n- Wave {w}: {len(wave_res)} plugins, {ok} at 14/14 -")
        for r in wave_res:
            mark = "OK  " if not r["missing"] else (
                "NEAR" if r["status"] == "near" else "GAP ")
            print(f"  [{mark}] {r['id']} v{r.get('version','?')} "
                  f"{r['score']}/14"
                  + (f"  missing: {', '.join(r['missing'][:4])}"
                     + (" ..." if len(r['missing']) > 4 else "")
                     if r["missing"] else ""))
            for wmsg in r["warn"][:3]:
                print(f"        warn: {wmsg}")
    print(f"\nTotals: {len(full)}/{len(results)} at 14/14, "
          f"{total_gap} missing items, {len(hard)} plugins failing a CI gate")

    if args.json:
        Path(args.json).write_text(
            json.dumps({"plugins": results}, indent=2),
            encoding="utf-8")
    if args.md:
        lines = ["# Plugin pack audit — 14-point checklist", "",
                 f"Plugins audited: **{len(results)}** · "
                 f"at 14/14: **{len(full)}** · hard-gate fails: **{len(hard)}**", ""]
        for w in sorted(by_wave):
            lines.append(f"## Wave {w}")
            lines.append("")
            lines.append("| Plugin | Version | Score | Status | Missing |")
            lines.append("|---|---|---|---|---|")
            for r in sorted(by_wave[w], key=lambda x: x["id"]):
                miss = ", ".join(r["missing"]) if r["missing"] else "—"
                mark = {"ok": "OK", "near": "near", "gap": "gap"}[r["status"]]
                lines.append(f"| `{r['id']}` | v{r.get('version','?')} | "
                             f"{r['score']}/14 | {mark} | {miss} |")
            lines.append("")
        Path(args.md).write_text("\n".join(lines), encoding="utf-8")

    if args.ci and hard:
        for r in hard:
            print(f"CI GATE FAIL {r['id']}: {', '.join(r['missing'])}",
                  file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
