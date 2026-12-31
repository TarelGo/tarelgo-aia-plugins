# TarelGo AIA Plugins — Free Pack

**Free, MIT-licensed plugins for the TarelGo AIA orchestrator.**

Thin kernel, thick plugins: every extension here is a self-contained folder with a `plugin.yaml` manifest and a single `plugin.py`, dropped into your `plugins/` directory and switched on from the admin panel.

Part of the **TarelGo** ecosystem — [tarelgo.com](https://tarelgo.com).  
Main repo: [TarelGo/tarelgo-aia](https://github.com/TarelGo/tarelgo-aia).

> **AIA thinks. NEURO reasons. AIKI acts. Plugins extend.**

---

## The pack

### Transports & approvals

| Plugin | Adds | Transport |
|---|---|---|
| `telegram-approval` | HITL approvals in Telegram + `telegram_send` tree action | long polling, **no webhook** |
| `discord-approval` | HITL approvals in Discord + `discord_send` tree action | REST polling, **no gateway** |
| `telegram-link` | Full assistant bot: `/status`, `/task`, `/ask`, `/remind`, `/approvals`, `approve` / `reject` | long polling, no open ports |
| `email-link` | Email HITL transport + inbox watcher — verdicts bound to a one-time code mailed with the approval; spoofed `From:` without the code is refused and audited | stdlib sockets (smtplib/imaplib) |
| `slack-adapter` | The HITL trio for Slack: `slack_send`, `slack_hitl` (Block Kit cards), `slack_chat_read`; verdicts from the allowlist only, signing verified fail-closed | Socket Mode or localhost webhook |
| `notify-hub` | One queued dispatcher for Telegram, Discord, email, Discourse PM; `notify_send` / `notify_status` | worker thread, SQLite queue |
| `webhook-hub` | Universal inbound receiver, HMAC required by default (hook without a secret refused + audited), allowlists, caps; `hub_tail` | token-gated `/ingest` door |

### Publishers

| Plugin | Action | Platform |
|---|---|---|
| `wordpress-publisher` | `wordpress_post` | REST + Application Passwords, draft-first |
| `ghost-publisher` | `ghost_post` | Admin API, stdlib JWT |
| `medium-publisher` | `medium_post` | Medium API |
| `devto-publisher` | `devto_post` | Forem API |
| `hashnode-publisher` | `hashnode_post` | GraphQL `publishPost` |
| `telegram-publisher` | `tg_post` | Bot API channel posts |
| `discord-publisher` | `discord_post` | Incoming webhook |
| `mastodon-publisher` | `mastodon_post` | Statuses with visibility/CW |
| `bluesky-publisher` | `bluesky_post` | ATProto with app password |
| `vk-publisher` | `vk_post` | Wall posts, attachments |
| `x-publisher` | `x_post` | X API v2, OAuth 2.0 |
| `reddit-publisher` | `reddit_post` | Script-app OAuth |
| `linkedin-publisher` | `linkedin_post` | Versioned Posts API |
| `utm-link-builder` | `utm_build` | Deterministic UTM tagging, no network |

### Cross-publishing & feedback (opt-in composers)

| Plugin | Actions | What it does |
|---|---|---|
| `broadcast` | `broadcast_plan`, `broadcast_send`, `broadcast_status` | One draft, all publishers: a per-platform plan approved by ONE HITL verdict, per-platform format fit, idempotent retries (no double posts) |
| `feedback-loop` | `utm_make`, `click_stats`, `platform_stats`, `feedback_digest` | Close the loop: short links through your own nginx, click + platform stats, one digest into `{feedback.text}`; a dead source is marked, not fatal |

### Credentials & quality (opt-in)

| Plugin | Actions | What it does |
|---|---|---|
| `oauth-token-manager` | `oauth_register`, `oauth_refresh`, `oauth_status`, `oauth_revoke` | Token lifecycle for the publishers: transparent 401 auto-refresh via the `after_tool_call` hook, PKCE/client-credentials/password grants, reuse detection revokes the token family, tokens never leave the encrypted store |
| `eval-runner` | `eval_create`, `eval_add_case`, `eval_list`, `eval_run`, `eval_status`, `eval_compare`, `eval_report`, `eval_set_baseline`, `eval_cancel` | **Trial** — golden-case evals through the REAL kernel trail runner; 5 judges, config snapshots, honest flip table (`config_changed` is not a regression), injection-gated, dry-run allowlist, separate eval budget |

### Facebook & browser automation (connector wave)

| Plugin | Actions | What it does |
|---|---|---|
| `facebook-connector` | `fb_post`, `fb_read_feed`, `fb_read_comments`, `fb_reply`, `fb_send_message`, `fb_metrics`, `fb_accounts`, `fb_events_tail` | Facebook via **Graph API v27.0** with a PER-ACCOUNT transport switch: `direct` (plain HTTPS, one trusted account) or `dolphin` (the same calls proxied through the account's Dolphin Anty profile by a local bridge sidecar — IP/fingerprint consistency for pools). Built-in direct-mode pool rule (limit + refuse/warn), fail-closed webhook verification (`X-Hub-Signature-256`), canonical AgentEvent parsing (unknown never crashes), per-event task triggering, rate-limit backoff on reads and loud first-hit refusals on writes |
| `dolphin-connector` | `dolphin_status`, `dolphin_profiles`, `dolphin_profile_create`, `dolphin_start`, `dolphin_stop`, `dolphin_attach`, `dolphin_ensure_account_profile`, `dolphin_delete` | Dolphin Anty browser profiles over the Local API (`127.0.0.1:3001`): create/start-with-automation/stop/delete, `attach_browser` hand-off (`port` + `wsEndpoint` for Playwright/Patchright/Selenium/Puppeteer), idempotent 1:1 account-to-profile bindings, the documented auth ladder (Bearer token → login-with-token JWT), structured error codes (`DOLPHIN_UNAVAILABLE`, `PROFILE_NOT_FOUND`, `PROFILE_ALREADY_RUNNING`, `ATTACH_FAILED`), proxy credentials whitelisted out of every output |

### Commenters

| Plugin | Action | What it does |
|---|---|---|
| `x-commenter` | `x_comment` | Replies via `in_reply_to_tweet_id` |
| `reddit-commenter` | `reddit_comment` | `/api/comment` with `thing_id` targeting |
| `telegram-comments` | `tg_comment` | Replies in linked discussion group |
| `discord-comments` | `discord_comment` | Bot-token replies with `message_reference` |

### Listeners & research

| Plugin | Action | What it does |
|---|---|---|
| `brand-mention-listener` | `mentions_check` | Keyword ears over configured feeds, digest into `{mentions.text}` |
| `hashtag-tracker` | `hashtag_check` | Mastodon hashtag timelines + Bluesky `searchPosts` |
| `discourse-lead-tracker` | `discourse_leads` | Topic authors counted, new participants journaled as lead rows |
| `rss-reader` | `rss_poll`, `rss_tail` | RSS/Atom parsed with stdlib, per-feed hourly caps |
| `page-watch` | `page_check`, `page_tail` | SHA-256 over normalized text, triggers task on change |
| `searxng-search` | `searxng_search` | Web research through your self-hosted SearXNG (no API keys) |
| `net-doctor` | `net_probe`, `net_dns_check`, `llm_ping`, `disk_check`, `net_report` | DNS/TCP/TLS probes, LLM API liveness, disk-space sensor for the audit wave |
| `files-io` | `files_read`, `files_write`, `files_list` | UTF-8 files inside kernel-jailed sandbox |

### Forum bridge

| Plugin | What it does |
|---|---|
| `discourse-bridge` | Verified webhooks IN (HMAC, dedupe, watch filters, reaction tasks) and reads OUT (`discourse_latest`, `discourse_search`, `discourse_topic`, `discourse_digest`) |

### Security (default ON, fail-closed)

| Plugin | What it does |
|---|---|
| `prompt-injection-guard` | Spotlights untrusted chunks, canary tokens, pattern detectors, optional LLM judge |
| `security-audit` | Append-only JSONL decision journal — rotated by size (TARELGO_AUDIT_MAX_MB, default 100 MB), archived, never deleted by default |
| `dlp-redaction` | Secret/PII detectors across input, output, tool params, tool results |
| `resource-limiter` | OWASP LLM10 governor: per-run budgets, global daily token cap, HITL overflow |
| `tool-call-policy-enforcer` | Deterministic pre-execution rules, baseline metadata/traversal blocks, param cleaning |
| `behavioral-anomaly-detector` | Per-agent behavioral fingerprint drift sensor |
| `security-regression-runner` | Replays known attacks against live chains via `sec_regress` |
| `memory-guard` | Screens `store` writes for poisoned memory, provenance + `mem_restore` |
| `plugin-supply-chain-guard` | SHA-256 pinning of manifests/entries, risky permission combos |
| `multimodal-preprocessor` | Extracts/screens hidden text in media & docs |
| `compliance-evidence-chain` | Hash-chained JSONL with self-assessed OWASP Agentic labels, `evidence_verify` (archives included), `evidence_bundle`, `evidence_size`; rotation archives the journal, the chain continues across rotations |
| `session-isolation-guard` | Cross-session leak detection: `observe` / `isolate` |
| `text-guard` | Local zero-network filter (banned words/domains/regexes, links, CAPS, length) |

### Onboarding & composition

| Plugin | What it does |
|---|---|
| `service-onboarder` | Registration checklists for GitHub, Telegram, Discord, Notion, Google Cloud, SMTP, Mastodon, Bluesky, OpenAI, Anthropic, Discourse; `onboard_verify` against official whoami endpoints |
| `task-composer` | `compose_guide` → LLM drafts plan → `compose_validate` against frozen kernel contract → `compose_submit` turns approved plan into real task |

### Observability

| Plugin | What it does |
|---|---|
| `tarelgo-logs` | Flight recorder: one rotated JSONL stream with kernel event bus capture (`log_event`, `log_mark`, `log_tail`, `log_search`, `log_stats`, `log_digest`, `log_export`, `log_health`, `log_wipe`); displaced rotations archived, never deleted by default |

### Protocol

| Plugin | What it does |
|---|---|
| `mcp-bridge` | **MCP native**: connect any Model Context Protocol server over Streamable HTTP or local stdio (`mcp_ping`, `mcp_tools`, `mcp_call`) |

### Reference

| Plugin | What it does |
|---|---|
| `example-hello` | Minimal reference skeleton: `hello_ping` action, config + tooltip pattern, load/unload greetings |

---

Each plugin folder carries its own `README.md` with setup steps, security notes and expected load.  
Nothing here phones home: every plugin declares a hard network allowlist (most ship with an **empty** one) and keeps secrets in AIA's Fernet-encrypted namespace.

---

## Install

### Manual install (from the shell)

```bash
git clone https://github.com/TarelGo/tarelgo-aia-plugins.git
cd tarelgo-aia-plugins
make install                 # copies every plugin folder into ~/tarelgo-aia/plugins
                             # (set PLUGINS_DIR=/path/to/aia/plugins to override)
```

Then restart the AIA service (or reload the plugins from the panel). Prefer a single plugin? Copy just its folder — each is self-contained.

### From the admin panel

1. Copy the plugin folder into your AIA installation's `plugins/` directory (same place where `example-hello` lives out of the box).
2. AIA admin panel → **Settings → Plugins** → enable the plugin.
3. Fill the fields the manifest renders (bot token, chat / channel id, allowed user ids) and hit save — secrets are encrypted at rest.
4. Enable the approvals capability by adding the plugin's transport action to your trees, or wire `wait_approval` verdicts through chat.

**Compatibility:** TarelGo AIA >= v0.3.5, Plugin API >= 1.2  
*(v1.1.0 of the pack adds `tip:` hover tooltips on every config field of the Plugins page; older cores reject the manifests with a clear message — upgrade the kernel first).*

A plugin never brings its own dependencies — transports use Python stdlib only.

---

## Write your own

The full contract — capability scopes, hook lifecycle, action registration, timeouts, the *degraded* flag — is specified in [PLUGIN_API.md](PLUGIN_API.md).

The smallest complete example is [`example-hello`](plugins/example-hello); the approval plugins show the full free tier in action: network allowlist, encrypted secrets, config forms, HITL transports.

House rules for a plugin PR:

- manifest-driven only,
- stdlib-only dependencies (a bridge sidecar may carry its own requirements file, clearly separated),
- empty-or-minimal network allowlist,
- every user-visible string attributed in the journal,
- README in international English.

## Tests

The pack ships standalone suites (no kernel needed) plus one kernel-integration suite:

```bash
make test          # or: bash tests/run_all.sh
```

Eleven suites must print ALL GREEN (500+ checks):

- the email-link one-time-code verdict suite,
- the webhook-hub fail-closed HMAC gate,
- the audit rotation wave (chain continuity across archives, never-delete default),
- the fail-closed source scan (no `verify=False`, no `allow_unsigned`, defaults required),
- the P2 wave suites: slack-adapter (signing/replay/attribution), broadcast (one verdict or zero, idempotent retries), feedback-loop (slug caps, HMAC links, digest windows), oauth-token-manager (PKCE, reuse→family revocation, hook contract),
- the cross-plugin contract suite (every publisher action broadcast calls EXISTS in its manifest; every emitted `custom.*` event is declared; no action-name collisions across the whole pack),
- the facebook + dolphin connector suite: account-pool parsing, the direct-mode pool rule (refuse/warn), transport selection (fixed Graph host vs loopback bridge with `DOLPHIN_UNAVAILABLE`), rate-limit backoff on reads vs loud write refusals, fail-closed webhook HMAC (missing secret and bad signature refused + audited), AgentEvent canonicalization with UnknownEvent, per-event task triggering, the Dolphin auth ladder (Bearer → login-with-token JWT), structured Anty error codes, idempotent 1:1 bindings, bridge pure helpers (proxy URL, handshake, facebook-only origins, fixed Graph host),
- eval-runner — the kernel-integration suite: finds a sibling `tarelgo-aia` checkout (or `$AIA_KERNEL_ROOT`) and drives the REAL trail runner; without a kernel nearby it skips cleanly so the battery stays green standalone.

---

## Changelog

- **1.3.3-fbdolphin** — the connector wave: `facebook-connector` (Graph API v27.0 with a per-account direct/dolphin transport switch, fail-closed webhook HMAC verification, canonical AgentEvent, local bridge sidecar for proxy-aware Graph calls and CDP page jobs) and `dolphin-connector` (Dolphin Anty Local API: profiles, automation starts, `attach_browser` hand-off, 1:1 account bindings, structured error codes). See [CHANGELOG.md](CHANGELOG.md).
- **1.3.1-p2** — the composition wave, five new opt-in plugins: `slack-adapter` (Slack joins the HITL family: Block Kit cards, signing verified fail-closed, verdicts attributed `tarelgo:slack:<user_id>`), `broadcast` (one draft + one HITL verdict → every publisher, idempotent retries), `feedback-loop` (UTM short links behind your nginx, platform stats, leader digests), `oauth-token-manager` (publisher token lifecycle with transparent 401 refresh and family revocation), `eval-runner` (Trial: golden-case evals against the real trail runner with honest compare). Pack hygiene: `tarelgo-github` `gh_search` renamed to `gh_code_search` (duplicate action name made github-bridge and tarelgo-github mutually exclusive), `tarelgo-desk` declares its `custom.tarelgo.desk.*` events. See [CHANGELOG.md](CHANGELOG.md).
- **1.3.2-temple2** — Temple v2.0.0 (the driver wave: sqlite/remote carriers, primary memory & rebirth) — see the temple entry in [CHANGELOG.md](CHANGELOG.md).
- **1.3.1-security1** — the fail-closed wave: email-link verdicts bound to one-time codes (spoofed `From:` without the code refuses + audits), webhook-hub HMAC required by default (breaking change for hooks without a secret), audit journals rotated to an archive and never deleted by default (`TARELGO_AUDIT_MAX_MB`), net-doctor `disk_check`, refusal audit events in the transports. See [CHANGELOG.md](CHANGELOG.md) and [SECURITY.md](SECURITY.md).
- **1.1.0** — Plugin API 1.2: every config key in `plugin.yaml` now carries a `tip:` shown as a hover tooltip next to its field on the Plugins page (61 fields across both packs); `example-hello` demonstrates the config + tip pattern; requires TarelGo AIA >= v0.3.5.
- **1.0.0** — initial free pack: reference plugin + Telegram/Discord approval transports (Plugin API 1.1).

---

## Roadmap

- **Free pack** (this repo) — grows by community PRs and Architect needs.
- **Pro pack** — closed-source paid plugins (longer transports, premium integrations), distributed separately. Watch the main repo and [tarelgo.com](https://tarelgo.com) for the announcement.

---

## License

MIT — (c) 2026 TarelGo ecosystem. See [LICENSE](LICENSE).

**Powered by TarelGo** — [tarelgo.com](https://tarelgo.com)
