# Audit report — plugin pack 1.4.0 (the audit wave)

Date: 2026-12-21 · Scope: **all 80 plugins** · Checklist: the 14-point
beauty & contract list (metadata, contract, security, observability,
UX, resources, quality) · Result: **80/80 at 14/14, 0 hard-gate fails,
59-suite battery ALL GREEN.**

Waves: 0 = system (identity, security, logs) · 1 = channels & HITL ·
2 = actions / connections / tools · 3 = observers & reference.

**Notable adjudications**

- `author:/license:` are deliberately NOT in plugin.yaml: the kernel
  manifest schema (aia/plugins/spec.py) rejects unknown top-level keys
  (`unknown manifest keys`), so the pack declares author/license in
  each README metadata line + the entry-file copyright header
  (checked as point 4 below). The audit caught this bug BEING
  introduced mid-wave and rolled it back before it could fail every
  plugin load — tests/test_manifest_spec.py now pins the schema.
- HITL/DLP/prompt-injection surfaces live in the KERNEL chains (every
  LLM input/output and tool call is screened once, before any plugin
  sees data); per-plugin duplicates would be waste — each README
  documents the surface its data touches.
- The sweep fixed: 77 manifests below the api >=2.1 floor, 0
  per-plugin CHANGELOGs, 80 entry files without copyright headers,
  57 plugins without tests, 15 READMEs without an example block,
  4 config keys without tooltips, version-asserting test suites, and
  the whole Russian text surface (plugins + nest + issuer + docs +
  test data) — English-only now, with the deliberate exceptions
  documented in docs/SECURITY-SCAN-1.4.0.md.

Security: see [SECURITY-SCAN-1.4.0.md](SECURITY-SCAN-1.4.0.md) —
0 open HIGH/MEDIUM findings.

---

# Plugin pack audit — 14-point checklist

Plugins audited: **80** · at 14/14: **80** · hard-gate fails: **0**

## Wave 0

| Plugin | Version | Score | Status | Missing |
|---|---|---|---|---|
| `behavioral-anomaly-detector` | v1.0.1 | 14/14 | OK | — |
| `compliance-evidence-chain` | v1.1.1 | 14/14 | OK | — |
| `dlp-redaction` | v1.1.1 | 14/14 | OK | — |
| `memory-guard` | v1.0.1 | 14/14 | OK | — |
| `multimodal-preprocessor` | v1.0.1 | 14/14 | OK | — |
| `null1-core` | v1.1.1 | 14/14 | OK | — |
| `null1-nexus` | v1.0.1 | 14/14 | OK | — |
| `plugin-supply-chain-guard` | v1.0.1 | 14/14 | OK | — |
| `prompt-injection-guard` | v1.0.1 | 14/14 | OK | — |
| `resource-limiter` | v1.1.1 | 14/14 | OK | — |
| `security-audit` | v1.3.2 | 14/14 | OK | — |
| `security-regression-runner` | v1.0.1 | 14/14 | OK | — |
| `session-isolation-guard` | v1.0.1 | 14/14 | OK | — |
| `sigil-directory` | v1.0.1 | 14/14 | OK | — |
| `sigil-reputation` | v1.0.1 | 14/14 | OK | — |
| `sso-gate` | v1.0.1 | 14/14 | OK | — |
| `tarelgo-hub` | v1.2.2 | 14/14 | OK | — |
| `tarelgo-logs` | v1.3.1 | 14/14 | OK | — |
| `temple` | v3.2.1 | 14/14 | OK | — |
| `text-guard` | v1.0.1 | 14/14 | OK | — |
| `tool-call-policy-enforcer` | v1.0.1 | 14/14 | OK | — |
| `webhook-hub` | v1.1.1 | 14/14 | OK | — |

## Wave 1

| Plugin | Version | Score | Status | Missing |
|---|---|---|---|---|
| `bluesky-publisher` | v1.0.1 | 14/14 | OK | — |
| `broadcast` | v1.0.1 | 14/14 | OK | — |
| `courier` | v1.0.3 | 14/14 | OK | — |
| `devto-publisher` | v1.0.1 | 14/14 | OK | — |
| `discord-approval` | v1.1.2 | 14/14 | OK | — |
| `discord-comments` | v1.0.1 | 14/14 | OK | — |
| `discord-publisher` | v1.0.1 | 14/14 | OK | — |
| `discourse-bridge` | v1.0.1 | 14/14 | OK | — |
| `email-link` | v1.1.1 | 14/14 | OK | — |
| `feedback-loop` | v1.0.1 | 14/14 | OK | — |
| `ghost-publisher` | v1.0.1 | 14/14 | OK | — |
| `github-bridge` | v1.0.3 | 14/14 | OK | — |
| `hashnode-publisher` | v1.0.1 | 14/14 | OK | — |
| `linkedin-publisher` | v1.0.1 | 14/14 | OK | — |
| `mastodon-publisher` | v1.0.1 | 14/14 | OK | — |
| `max-adapter` | v1.0.1 | 14/14 | OK | — |
| `mcp-bridge` | v1.1.1 | 14/14 | OK | — |
| `medium-publisher` | v1.0.1 | 14/14 | OK | — |
| `mobile-bridge` | v1.0.1 | 14/14 | OK | — |
| `notify-hub` | v1.0.1 | 14/14 | OK | — |
| `oauth-token-manager` | v1.0.1 | 14/14 | OK | — |
| `pride-call` | v1.0.3 | 14/14 | OK | — |
| `reddit-commenter` | v1.0.1 | 14/14 | OK | — |
| `reddit-publisher` | v1.0.1 | 14/14 | OK | — |
| `scribe` | v1.0.3 | 14/14 | OK | — |
| `slack-adapter` | v1.0.1 | 14/14 | OK | — |
| `tarelgo-desk` | v1.0.2 | 14/14 | OK | — |
| `telegram-approval` | v1.1.2 | 14/14 | OK | — |
| `telegram-comments` | v1.0.1 | 14/14 | OK | — |
| `telegram-link` | v1.1.2 | 14/14 | OK | — |
| `telegram-publisher` | v1.0.1 | 14/14 | OK | — |
| `vk-publisher` | v1.0.1 | 14/14 | OK | — |
| `wechat-adapter` | v1.0.1 | 14/14 | OK | — |
| `whatsapp-adapter` | v1.0.1 | 14/14 | OK | — |
| `wordpress-publisher` | v1.0.1 | 14/14 | OK | — |
| `x-commenter` | v1.0.1 | 14/14 | OK | — |
| `x-publisher` | v1.0.1 | 14/14 | OK | — |

## Wave 2

| Plugin | Version | Score | Status | Missing |
|---|---|---|---|---|
| `atlas` | v1.0.2 | 14/14 | OK | — |
| `brand-mention-listener` | v1.0.1 | 14/14 | OK | — |
| `diagnostics-dashboard` | v1.0.1 | 14/14 | OK | — |
| `diagnostics-station` | v1.0.1 | 14/14 | OK | — |
| `discourse-lead-tracker` | v1.0.1 | 14/14 | OK | — |
| `eval-runner` | v1.0.1 | 14/14 | OK | — |
| `files-io` | v1.0.1 | 14/14 | OK | — |
| `hashtag-tracker` | v1.0.1 | 14/14 | OK | — |
| `net-doctor` | v1.1.1 | 14/14 | OK | — |
| `page-watch` | v1.0.1 | 14/14 | OK | — |
| `plugin-forge` | v1.0.1 | 14/14 | OK | — |
| `rss-reader` | v1.0.1 | 14/14 | OK | — |
| `searxng-search` | v1.0.1 | 14/14 | OK | — |
| `service-onboarder` | v1.0.1 | 14/14 | OK | — |
| `tarelgo-github` | v1.0.2 | 14/14 | OK | — |
| `task-composer` | v1.0.1 | 14/14 | OK | — |
| `tunnel-keeper` | v1.0.1 | 14/14 | OK | — |
| `utm-link-builder` | v1.0.1 | 14/14 | OK | — |
| `ways-pro` | v1.3.1 | 14/14 | OK | — |
| `web-eye` | v1.0.3 | 14/14 | OK | — |

## Wave 3

| Plugin | Version | Score | Status | Missing |
|---|---|---|---|---|
| `example-hello` | v1.1.1 | 14/14 | OK | — |
