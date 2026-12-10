# TarelGo AIA Plugins — free pack

**Free, MIT-licensed plugins for the TarelGo AIA orchestrator.** Thin
kernel, thick plugins: every extension here is a self-contained folder with
a `plugin.yaml` manifest and a single `plugin.py`, dropped into your
`plugins/` directory and switched on from the admin panel.

Part of the **TarelGo** ecosystem — [tarelgo.com](https://tarelgo.com).
Main repo: [TarelGo/tarelgo-aia](https://github.com/TarelGo/tarelgo-aia).

> **AIA thinks. NEURO reason. AIKI act. Plugins extend.**

---

## The pack

| Plugin | Version | Plugin API | Adds | Transport |
|---|---|---|---|---|
| [`example-hello`](plugins/example-hello/) | 1.1.0 | >= 1.2 | `hello_ping` reference action, config + tooltip pattern, load/unload greetings | none — pure reference skeleton |
| [`telegram-approval`](plugins/telegram-approval/) | 1.1.0 | >= 1.2 | HITL approvals in Telegram + `telegram_send` tree action | long polling, **no webhook** |
| [`discord-approval`](plugins/discord-approval/) | 1.1.0 | >= 1.2 | HITL approvals in Discord + `discord_send` tree action | REST polling, **no gateway** |

Each plugin folder carries its own `README.md` with setup steps, security
notes and expected load. Nothing here phones home: every plugin declares a
hard network allowlist (most ship with an **empty** one) and keeps secrets
in AIA's Fernet-encrypted namespace.

## Install

1. Copy the plugin folder into your AIA installation's `plugins/`
   directory (same place where `example-hello` lives out of the box).
2. AIA admin panel → **Settings → Plugins** → enable the plugin.
3. Fill the fields the manifest renders (bot token, chat / channel id,
   allowed user ids) and hit save — secrets are encrypted at rest.
4. Enable the approvals capability by adding the plugin's transport action
   to your trees, or wire `wait_approval` verdicts through chat.

Compatibility: **TarelGo AIA >= v0.3.5**, Plugin API >= 1.2 (v1.1.0 of the
pack adds `tip:` hover tooltips on every config field of the Plugins page;
older cores reject the manifests with a clear message — upgrade the kernel
first). A plugin never brings its own dependencies — transports use Python
stdlib only.

## Write your own

The full contract — capability scopes, hook lifecycle, action registration,
timeouts, the *degraded* flag — is specified in
[PLUGIN_API.md](https://github.com/TarelGo/tarelgo-aia/blob/main/docs/PLUGIN_API.md).
The smallest complete example is
[`example-hello`](plugins/example-hello/); the approval plugins show the
full free tier in action: network allowlist, encrypted secrets, config
forms, HITL transports.

House rules for a plugin PR: manifest-driven only, stdlib-only
dependencies, empty-or-minimal network allowlist, every user-visible string
attributed in the journal, README in international English.

## Changelog

- **1.1.0** — Plugin API 1.2: every config key in `plugin.yaml` now carries
  a `tip:` shown as a hover tooltip next to its field on the Plugins page
  (61 fields across both packs); `example-hello` demonstrates the config +
  tip pattern; requires TarelGo AIA >= v0.3.5.
- **1.0.0** — initial free pack: reference plugin + Telegram/Discord
  approval transports (Plugin API 1.1).

## Roadmap

- **Free pack** (this repo) — grows by community PRs and Architect needs.
- **Pro pack** — closed-source paid plugins (longer transports, premium
  integrations), distributed separately. Watch the main repo and
  [tarelgo.com](https://tarelgo.com) for the announcement.

## License

MIT — (c) 2026 TarelGo ecosystem. See [LICENSE](LICENSE).

**Powered by TarelGo** — [tarelgo.com](https://tarelgo.com)
