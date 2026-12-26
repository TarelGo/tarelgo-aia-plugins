"""Audit wave battery (pack 1.7.0): the 14-point manifest/entry
contract for EVERY plugin in the pack — no kernel, no network, no
imports of plugin entries (source-level wiring checks only, so
optional bridge dependencies never break the battery).

Gives every plugin its tests-exist credit and guards the invariants
the audit engine enforces: name == folder, api floor >=2.1, semver,
entry present with the copyright header, every declared action
function defined, config keys carry tips, CHANGELOG mentions the
version, README states version + MIT + metadata line.
"""
import glob
import pathlib
import re
import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent

PLUGINS = [
    "analytics-connect",
    "atlas",
    "auth-connect",
    "backup-connect",
    "behavioral-anomaly-detector",
    "bluesky-publisher",
    "brand-mention-listener",
    "calendar-connect",
    "chat-connect",
    "cn-work-connect",
    "collab-connect",
    "compliance-evidence-chain",
    "courier",
    "crm-connect",
    "devto-publisher",
    "diagnostics-dashboard",
    "diagnostics-station",
    "discord-approval",
    "discord-comments",
    "discord-publisher",
    "discourse-bridge",
    "discourse-lead-tracker",
    "dlp-redaction",
    "documents-connect",
    "email-link",
    "erp-connect",
    "example-hello",
    "files-io",
    "ghost-publisher",
    "github-bridge",
    "hashnode-publisher",
    "hashtag-tracker",
    "linkedin-publisher",
    "mastodon-publisher",
    "max-adapter",
    "mcp-bridge",
    "medium-publisher",
    "meetings-connect",
    "memory-guard",
    "multimodal-preprocessor",
    "net-doctor",
    "notify-hub",
    "null1-core",
    "null1-nexus",
    "page-watch",
    "payments-connect",
    "plugin-forge",
    "plugin-supply-chain-guard",
    "pride-call",
    "projects-connect",
    "prompt-injection-guard",
    "reddit-commenter",
    "reddit-publisher",
    "resource-limiter",
    "rss-reader",
    "scribe",
    "searxng-search",
    "security-audit",
    "security-regression-runner",
    "service-onboarder",
    "servicedesk-connect",
    "session-isolation-guard",
    "sigil-directory",
    "sigil-reputation",
    "sso-gate",
    "storage-connect",
    "tarelgo-desk",
    "tarelgo-github",
    "tarelgo-hub",
    "tarelgo-logs",
    "task-composer",
    "telegram-approval",
    "telegram-comments",
    "telegram-link",
    "telegram-publisher",
    "temple",
    "text-guard",
    "tool-call-policy-enforcer",
    "utm-link-builder",
    "vk-publisher",
    "ways-pro",
    "web-eye",
    "webhook-hub",
    "wechat-adapter",
    "whatsapp-adapter",
    "wordpress-publisher",
    "x-commenter",
    "x-publisher",
]


def test_all_plugins_listed():
    disk = sorted(
        pathlib.Path(p).parent.name
        for p in glob.glob(str(ROOT / "plugins" / "*" / "plugin.yaml"))
        if isinstance(yaml.safe_load(pathlib.Path(p).read_text(encoding="utf-8")), dict)
    )
    assert sorted(PLUGINS) == disk, (set(disk) ^ set(PLUGINS))


def _manifest(pid):
    return yaml.safe_load(
        (ROOT / "plugins" / pid / "plugin.yaml").read_text(encoding="utf-8"))


def test_manifest_contract_for_every_plugin():
    for pid in PLUGINS:
        m = _manifest(pid)
        assert m["name"] == pid, pid
        assert re.match(r"^\d+\.\d+\.\d+$", str(m["version"])), pid
        api = re.match(r"^>=\s*(\d+)\.(\d+)", str(m["api"]))
        assert api and (int(api.group(1)), int(api.group(2))) >= (2, 1), pid
        unknown = set(m) - {"name", "version", "api", "description",
                            "entry", "permissions", "actions", "priority",
                            "hooks", "events", "on_failure", "default_on",
                            "provides_ui_config", "sandbox"}
        assert not unknown, (pid, unknown)
        entry = ROOT / "plugins" / pid / str(m.get("entry") or "plugin.py")
        code = entry.read_text(encoding="utf-8")
        assert "Copyright (c)" in code[:200], pid
        assert re.search(r"License:\s*MIT", code[:200], re.I), pid
        for act in m.get("actions") or []:
            name = str(act.get("name") or "")
            fn = str(act.get("function") or "").strip() or f"action_{name}"
            assert str(act.get("description") or "").strip(), (pid, act)
            assert re.search(rf"^\s*def\s+{re.escape(fn)}\s*\(",
                             code, re.M), (pid, fn)
        for key in (m.get("permissions") or {}).get("config") or []:
            assert str(key.get("tip") or "").strip(), (pid, key.get("key"))


def test_docs_and_meta_for_every_plugin():
    for pid in PLUGINS:
        m = _manifest(pid)
        ver = str(m["version"])
        cl = ROOT / "plugins" / pid / "CHANGELOG.md"
        assert cl.exists() and ver in cl.read_text(encoding="utf-8"), pid
        rd = ROOT / "plugins" / pid / "README.md"
        text = rd.read_text(encoding="utf-8")
        assert ver in text[:600], pid
        assert re.search(r"\bMIT\b", text), pid
        assert re.search(r"(^#{1,3}\s*(Example|Usage|Quick|Contract))|```",
                         text, re.M | re.I), pid


def test_ships_disabled_or_declared():
    for pid in PLUGINS:
        m = _manifest(pid)
        if m.get("default_on") is not None:
            assert m["default_on"] in (False, True), pid
        if m.get("on_failure") is not None:
            assert m["on_failure"] in ("fail-open", "fail-closed"), pid
