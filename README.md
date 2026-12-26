# TarelGo AIA Plugins — Free Pack

![The pet Trail in 30 seconds: RSS -> NEURO -> guard -> HITL -> publish](docs/pet-trail.gif)

**Free, MIT-licensed plugins for the TarelGo AIA orchestrator.** The pet Trail — one command from clone to a working scenario (see [templates/content-repurposer](templates/content-repurposer)):

```bash
python3 scripts/template-install.py content-repurposer \
    --url http://127.0.0.1:8000/<your-hidden-admin-path> --passphrase '...'
```

Thin kernel, thick plugins: every extension here is a self-contained folder with a `plugin.yaml` manifest and a single `plugin.py`, dropped into your `plugins/` directory and switched on from the admin panel.

Every plugin passes the **14-point beauty & contract checklist** (semver, kernel-schema manifest, entry copyright, README version/license/author, CHANGELOG, tooltips on every config key, wired action functions, tests, secrets hygiene, timeouts, bounded state) — enforced in CI by [tools/audit_plugins.py](tools/audit_plugins.py) since the audit wave ([report](docs/AUDIT-REPORT-1.4.0.md)). The battery: [tests/run_all.sh](tests/run_all.sh) — 58 standalone suites + the fifteen *-connect pytest dirs. The newest wave: **aiki-hands 1.0.0** — the desktop hands of the pride (template-driven mouse/keyboard automation on the operator's own desktop via a token-gated pyautogui sidecar, with a built-in recorder, serial runner, HITL gate, dark deck and forum reporting); **mission-control 2.0.1** hotfixes the ISO-weekday mapping (a Monday mission fired on Sunday).

**The seven words** (the whole vocabulary you need):

| Word | Meaning |
|---|---|
| **Pride** | your crew of agents — AIA Prime, AIKI hunters, NEURO advisors |
| **Trail** | one automation scenario — a JSON action tree a task executes |
| **Patrol** | the scheduler that fires Trails on windows and schedules |
| **NULL1** | the ONE identity sigil of every entity (`NULL1-XXXXX-…-C`) |
| **Temple** | the memory & reincarnation carrier of the pride |
| **Nest** | the control plane: up to 5 instances, invites+QR, SSO, limits — [README-NEST.md](README-NEST.md) |
| **Issuer** | Temple Issuer — the unified NULL1 registry service (`temple-issuer/`) |

Part of the **TarelGo** ecosystem — [tarelgo.com](https://tarelgo.com).  
Main repo: [TarelGo/tarelgo-aia](https://github.com/TarelGo/tarelgo-aia).

> **AIA thinks. NEURO reasons. AIKI acts. Plugins extend.**

**NEW — the composition wave (v1.3.9):** six new opt-in plugins —
**slack-adapter** (Slack joins the HITL transport family), **broadcast**
(one draft → every publisher, ONE HITL verdict, idempotent retries),
**feedback-loop** (self-hosted short links + platform stats →
`feedback_digest`), **oauth-token-manager** (the publishers' token
housekeeper with transparent refresh), **eval-runner** (**Trial** —
golden cases through the REAL trail runner) and **mobile-bridge** (the
schema-driven UI bridge for TarelGo Mobile). Pack hygiene: `gh_search`
renamed to `gh_code_search` in tarelgo-github (github-bridge owns
`gh_search`), tarelgo-desk events declared, and the five bridge
plugins now use plugin-namespaced secret keys (`courier_gmail_token`,
`github_bridge_token`, `pridecall_openai_key`, `scribe_*`, `webeye_*`)
— rename each secret once after pulling. Nest closes its Critical
CodeQL finding (`py/command-line-injection`) with strict argv gates.
The core stays untouched.

**NEW — the Nest wave (v1.3.6):** [README-NEST.md](README-NEST.md) — the
**TarelGo Nest 1.1** control plane (up to 5 instances, invites+QR, SSO JWT,
limits, audit, **and access WITHOUT any domains: every admin panel on its
own port of one local IP — perfect for SSH port forwarding**), the
**Temple Issuer** unified NULL1 registry, the **sso-gate** plugin, and
temple 3.2 with `issuer_mode=remote`. The core stays untouched.

---

## The pack

### Transports & approvals

| Plugin | Adds | Transport |
|---|---|---|
| `telegram-approval` | HITL approvals in Telegram + `telegram_send` tree action | long polling, **no webhook** |
| `discord-approval` | HITL approvals in Discord + `discord_send` tree action | REST polling, **no gateway** |
| `telegram-link` | Full assistant bot: `/status`, `/task`, `/ask`, `/remind`, `/approvals`, `approve` / `reject` | long polling, no open ports |
| `email-link` | Email HITL transport + inbox watcher — verdicts bound to a one-time code mailed with the approval; spoofed `From:` without the code is refused and audited | stdlib sockets (smtplib/imaplib) |
| `notify-hub` | One queued dispatcher for Telegram, Discord, email, Discourse PM; `notify_send` / `notify_status` | worker thread, SQLite queue |
| `webhook-hub` | Universal inbound receiver, HMAC required by default (hook without a secret refused + audited), allowlists, caps; `hub_tail` | token-gated `/ingest` door |
| `slack-adapter` | Slack HITL approvals: `slack_send` / `slack_hitl` (Block Kit cards resolved in place) / `slack_chat_read`; verdicts only from the admin member allowlist | Socket Mode or localhost-only webhook; signing verified fail-closed |
| `mobile-bridge` | TarelGo Mobile UI bridge: `mobile_catalog` / `mobile_hitl_queue` / `mobile_summary` + a two-factor command door (`hitl_resolve`, `run_action`) | renders `catalog.json` on the phone; kernel ingest door + device token |

### Cross-publishing & feedback

| Plugin | Action | What it does |
|---|---|---|
| `broadcast` | `broadcast_plan`, `broadcast_send`, `broadcast_status` | One draft → every publisher, ONE HITL verdict; per-platform idempotency ledger — a retry never double-posts |
| `feedback-loop` | `utm_make`, `click_stats`, `platform_stats`, `feedback_digest` | Self-hosted short links + read-only platform stats; a dead source is marked DOWN, never crashes the patrol |

### Publishers

| Plugin | Action | Platform | Access |
|---|---|---|---|
| `wordpress-publisher` | `wordpress_post` | REST + Application Passwords, draft-first | free |
| `ghost-publisher` | `ghost_post` | Admin API, stdlib JWT | free |
| `medium-publisher` | `medium_post` | Medium API | **frozen** — Medium paused new API integrations |
| `devto-publisher` | `devto_post` | Forem API | free |
| `hashnode-publisher` | `hashnode_post` | GraphQL `publishPost` | free |
| `telegram-publisher` | `tg_post` | Bot API channel posts | free |
| `discord-publisher` | `discord_post` | Incoming webhook | free |
| `mastodon-publisher` | `mastodon_post` | Statuses with visibility/CW | free |
| `bluesky-publisher` | `bluesky_post` | ATProto with app password | free |
| `vk-publisher` | `vk_post` | Wall posts, attachments | free |
| `x-publisher` | `x_post` | X API v2, OAuth 2.0 | **paid tier** — X API v2 posting needs a paid tier; the plugin refuses loudly (403/429) |
| `reddit-publisher` | `reddit_post` | Script-app OAuth | **password grant** — script apps only, no OAuth app review |
| `linkedin-publisher` | `linkedin_post` | Versioned Posts API | **limited** — approval-bound partner access |
| `utm-link-builder` | `utm_build` | Deterministic UTM tagging, no network | free |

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
| `net-doctor` | `net_probe`, `net_dns_check`, `llm_ping`, `disk_check`, `net_report` | DNS/TCP/TLS probes, LLM API liveness (local first — Ollama via LOCAL_LLM_BASE_URL), disk-space sensor for the audit wave |
| `files-io` | `files_read`, `files_write`, `files_list` | UTF-8 files inside kernel-jailed sandbox |

### Forum bridge

| Plugin | What it does |
|---|---|
| `discourse-bridge` | Verified webhooks IN (HMAC, dedupe, watch filters, reaction tasks) and reads OUT (`discourse_latest`, `discourse_search`, `discourse_topic`, `discourse_digest`) |

### Memory & identity (the NULL1 sigil ecosystem)

| Plugin | What it does |
|---|---|
| `temple` | Memory AND reincarnation: Discourse as the durable Temple (strictly over the API), local SQLite+FTS5 hot cache, write-behind sync queue, PRIMARY-memory snapshots, `temple_reincarnate` (one AIKI or the whole pride), the Vow/Pyre/Warden rituals — and ONE NULL1 identifier per entity (v3.1 anti-spoofing: a foreign declaration is refused) |
| `sigil-directory` | NULL1 Directory — the white pages: the entity catalog (sigil ↔ agent ↔ class, store/denial counters) built PASSIVELY from temple bus events; zero polling, zero network |
| `sigil-reputation` | NULL1 Reputation — the trust ledger: good (stores/exports) vs bad (quarantines/leaks/denied) → clean/watch/flagged/trusted verdicts + decay for patrol trees; observes, never decides |
| `null1-nexus` | NULL1 Nexus — the REGISTRY OF PRIMARY NULL1 RECORDS (the "starting zero"): every entity's starting prompt is stored and reachable again via `nexus_reincarnate` (system failure, data destruction, conscious reboot); invite intake via NXS claim codes, QR-encoded access codes (vendored segno, zero network), `$NULL1` tier ladder, 18 `nexus_*` actions. Ships disabled |

### Security (default ON, fail-closed)

| Plugin | What it does |
|---|---|
| `prompt-injection-guard` | Spotlights untrusted chunks, canary tokens, pattern detectors, optional LLM judge |
| `security-audit` | Append-only JSONL decision journal — rotated by size (TARELGO_AUDIT_MAX_MB, default 100 MB), archived, never deleted by default; v1.2 lifts the writer's NULL1 onto a top-level `sigil` column on every line |
| `dlp-redaction` | Secret/PII detectors across input, output, tool params, tool results; v1.1 keys PER-NULL1 policies on the writer's declaration in temple_store/temple_put (`sigil_policies`) |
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
| `oauth-token-manager` | `oauth_register` / `oauth_refresh` / `oauth_status` / `oauth_revoke` — PKCE, reuse detection, transparent 401-refresh hook; token values never leave the encrypted store |
| `eval-runner` | **Trial**: golden cases through the REAL kernel trail runner, five judges, honest `eval_compare`, separate daily eval budget, fail-closed injection screening |

### Observability

| Plugin | What it does |
|---|---|
| `tarelgo-logs` | Flight recorder with a search engine and a cleaning crew: one rotated JSONL stream with kernel event bus capture + a local FTS5 accelerator (`log_search` over the full corpus incl. .gz archives, `log_reindex`), the writer's NULL1 + event kind on every record, `log_gc` retention (TTL per level, compaction, `max_total_mb` quota, security_audit/compliance_evidence never deleted — only archived) and the reading deck (`log_group_by`, `log_summary`, `log_context`, `log_follow`) |
| `null1-core` | NULL1 flight deck — the entity-centric viewer + retention manager over the logs: per-entity capsules with late-arrival identity backfill, the «entity → day → events» tree (`null1_logs`), summary/tail/export, `null1_gc` with retention PER CLASS (CORE/PLUGIN/OTHER) + per-entity MB quotas; never-delete kinds archived, cleanup audited via `custom.logs.pruned`; recorder down ⇒ DEGRADED, the deck keeps serving. Ships disabled |

### Network access (SSH tunnels)

| Plugin | Adds | Transport |
|---|---|---|
| `tunnel-keeper` | SSH port forwarding supervisor — the domain-free way to reach admin panels on plain ports (Nest port mode 8001-8099, Temple Issuer 9100, any server): tunnels configured once, kept up by a supervisor thread (auto_up, backoff, max_restarts), every forward TCP-verified (`tunnel_check`), surviving ssh children adopted by pid, `tunnel_command` prints the copy-paste line, snapshot export/import; `custom.tunnel.*` | local `ssh -N -L` children of the kernel — argv gates (the Nest 1.1 barrier), key auth only (BatchMode), no shell; a dark sidecar panel (`tunnel_board.py`, token on 127.0.0.1) with one-click open links like `http://127.0.0.1:8001/<panel-path>/` |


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
- stdlib-only dependencies,
- empty-or-minimal network allowlist,
- every user-visible string attributed in the journal,
- README in international English.

## Tests

The security-wave plugins ship standalone suites (no kernel needed):

```bash
make test          # or: bash tests/run_all.sh
```

Twenty-five suites must print ALL GREEN: the email-link one-time-code verdict, the webhook-hub fail-closed HMAC gate, the audit rotation wave, the fail-closed source scan, the NULL1 wave (sigil-directory, sigil-reputation, the security-audit `sigil` column, dlp per-NULL1 policies, null1-core), the log-deck wave (tarelgo-logs v1.3), the Nest wave — issuer service, Nest service (51 checks), sso-gate, temple remote mode, Nest logging — the Nest **port mode** (17 checks: domain-free access, SSH-tunnel redirects, deep panel links, proxy fragments skipped), and the **tunnel-keeper** wave (146 checks: the argv gates, the exact argv list, CRUD + caps, the fake-ssh lifecycle, reconcile give-up, adoption, panel ops, snapshots, the action layer and the sidecar over real HTTP). The temple suites run with pytest against a fake kernel + fake Discourse (see `plugins/temple/README.md`).

---

## Changelog

- **1.3.10** — the windows bundle wave: **tunnel-keeper 1.0.0** (SSH port forwarding supervisor — the domain-free way to reach admin panels on plain ports; one supervisor owning every ssh child, argv gates, key auth only, auto_up with backoff, TCP verification, a dark sidecar panel with one-click open links) + the **Windows 10 offline bundle** recipe (embedded Python, all 86 plugins, START-AIA.bat). See [CHANGELOG.md](CHANGELOG.md).
- **1.3.6** — the "final polish" wave: **Nest 1.1 port mode** (access WITHOUT domains — every admin panel on its own port of one local IP, built for SSH port forwarding; `access_mode: subdomain | port | both`), the **template library** (6 one-command Trails incl. the pet case, `scripts/template-install.py`), **Ollama offline mode** (net-doctor pings the local LLM first), honest publisher **Access column**, the pet-case GIF, glossary, ROADMAP (feature freeze), CODEOWNERS. See [CHANGELOG.md](CHANGELOG.md).
- **1.3.5** — the Nest wave: **TarelGo Nest 1.0** control plane (logins/invites+QR/instances/systemd provisioning/SSO JWT/limits/audit/backups, dark RU/EN dashboard), **Temple Issuer 1.0** (the unified NULL1 registry, idempotent issue), **sso-gate 1.0** (instance-side SSO receiver), **temple 3.2** (issuer_mode remote, local sigils = disposable cache), flat grep-first logging everywhere, deploy units + installer, +114 test checks. See [CHANGELOG.md](CHANGELOG.md).
- **1.3.4** — The log-deck wave: logs you can actually read. tarelgo-logs 1.3 gains a SQLite FTS5 search accelerator (full-corpus search incl. the .gz archives, `log_reindex` healing), the writer's NULL1 + event kind on every record and a real cleaning crew (`log_gc`: TTL per level, compaction, `max_total_mb` quota, never-delete kinds archived, every pass audited via `custom.logs.pruned`). NEW plugin `null1-core` — the entity-centric flight deck: per-NULL1 viewer (records + the «entity → day → events» tree, summary, export) with retention PER CLASS (CORE/PLUGIN/OTHER) and per-entity MB quotas. security-audit 1.2.1 journals the cleanup notices. See [CHANGELOG.md](CHANGELOG.md).
- **1.3.3** — Temple 3.1 (the sigil ecosystem): the pack catches up with the Temple — NULL1 naming convention everywhere (field `sigil`, value `NULL1-…`, humans read NULL1), anti-spoofing on temple writes with the new `custom.temple.denied` event, per-NULL1 DLP policies (dlp-redaction 1.1), the `sigil` column on every audit line (security-audit 1.2) and TWO new passive plugins: `sigil-directory` + `sigil-reputation`. Temple 3.0 itself is the Discourse synthesis: write-behind sync queue, recall parity, reincarnation on a fresh instance, PII redaction + leak-guard. See [CHANGELOG.md](CHANGELOG.md).
- **1.3.1-security1** — the fail-closed wave: email-link verdicts bound to one-time codes (spoofed `From:` without the code refuses + audits), webhook-hub HMAC required by default (breaking change for hooks without a secret), audit journals rotated to an archive and never deleted by default (`TARELGO_AUDIT_MAX_MB`), net-doctor `disk_check`, refusal audit events in the transports. See [CHANGELOG.md](CHANGELOG.md) and [SECURITY.md](SECURITY.md).
- **1.1.0** — Plugin API 1.2: every config key in `plugin.yaml` now carries a `tip:` shown as a hover tooltip next to its field on the Plugins page (61 fields across both packs); `example-hello` demonstrates the config + tip pattern; requires TarelGo AIA >= v0.3.5.
- **1.0.0** — initial free pack: reference plugin + Telegram/Discord approval transports (Plugin API 1.1).

---

## Roadmap

**Feature freeze: no new plugins until 20 live users.** The next work is templates, Ollama/offline and feedback — see [ROADMAP.md](ROADMAP.md).

- **Free pack** (this repo) — grows by community PRs and Architect needs.
- **Pro pack** — closed-source paid plugins (longer transports, premium integrations), distributed separately. Watch the main repo and [tarelgo.com](https://tarelgo.com) for the announcement.

---

## License

MIT — (c) 2026 TarelGo ecosystem. See [LICENSE](LICENSE).

**Powered by TarelGo** — [tarelgo.com](https://tarelgo.com)
