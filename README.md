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

### Connectors (Facebook, Instagram, TikTok, Reels, YouTube, Threads, X, Pinterest, LinkedIn) & browser automation (connector wave)

| Plugin | Actions | What it does |
|---|---|---|
| `facebook-connector` | `fb_post`, `fb_read_feed`, `fb_read_comments`, `fb_reply`, `fb_send_message`, `fb_metrics`, `fb_accounts`, `fb_events_tail` | Facebook via **Graph API v27.0** with a PER-ACCOUNT transport switch: `direct` (plain HTTPS, one trusted account) or `dolphin` (the same calls proxied through the account's Dolphin Anty profile by a local bridge sidecar — IP/fingerprint consistency for pools). Built-in direct-mode pool rule (limit + refuse/warn), fail-closed webhook verification (`X-Hub-Signature-256`), canonical AgentEvent parsing (unknown never crashes), per-event task triggering, rate-limit backoff on reads and loud first-hit refusals on writes |
| `instagram-connector` | `ig_publish`, `ig_read_profile`, `ig_read_media`, `ig_read_comments`, `ig_reply_comment`, `ig_hide_comment`, `ig_delete_comment`, `ig_send_dm`, `ig_metrics`, `ig_hashtag_search`, `ig_refresh_token`, `ig_publishing_limit`, `ig_accounts`, `ig_events_tail` | Instagram via the **official APIs** (Instagram Login on `graph.instagram.com` or Facebook Login on `graph.facebook.com`) with the same PER-ACCOUNT transport switch. Personal accounts NEVER run direct (`PERSONAL_ACCOUNT_REQUIRES_DOLPHIN`); pools ride Dolphin Anty profiles through the bridge. The strict **container flow** (create → poll `FINISHED` → publish) makes error 9007 impossible; quota refusals map to `PUBLISH_LIMIT_24H` / `PUBLISH_LIMIT_50`. Local guards: daily call budget, discovery 200/h, DMs paced 2/s, the official **30-unique-hashtags/7-days** window. Fail-closed webhooks, canonical AgentEvent, per-event task triggering, `ig_refresh_token` (60-day long-lived cache) |
| `tiktok-connector` | `tt_publish_video`, `tt_publish_photo`, `tt_publish_status`, `tt_read_user`, `tt_read_videos`, `tt_like`, `tt_unlike`, `tt_follow`, `tt_unfollow`, `tt_comment`, `tt_refresh_token`, `tt_accounts`, `tt_events_tail` | TikTok via the **Content Posting API**. Unaudited apps are forced to privacy `SELF_ONLY` (loudly); likes/follows/comment replies have NO official endpoints and refuse in direct mode with `ACTION_REQUIRES_DOLPHIN` — dolphin mode runs them over CDP from the profile's own IP/fingerprint. The **24h access token refreshes automatically** from the 365-day refresh token. Local per-class guards (init 6/min, reads 20/min, status 30/min), fail-closed `TikTok-Signature` verification with a replay window, official fail_reason surfacing |
| `reels-connector` | `reels_publish`, `reels_publishing_limit`, `reels_read_reels`, `reels_read_comments`, `reels_reply_comment`, `reels_hide_comment`, `reels_delete_comment`, `reels_like`, `reels_unlike`, `reels_like_comment`, `reels_metrics`, `reels_refresh_token`, `reels_accounts`, `reels_events_tail` | Focused **Instagram Reels** connector: the strict 3-step container flow (create → poll → publish — no error 9007), quota codes from the Graph answer (2207042 → `PUBLISH_LIMIT_24H`, subcode 51 → `PUBLISH_LIMIT_50`) and the **ACTUAL** `content_publishing_limit` response (no hardcoded 100/50). Likes (`/{media-id}/likes` for Reels/feed/carousels) ride the **Facebook Login path only** — `LIKES_REQUIRE_FACEBOOK_LOGIN` otherwise. Reel insights (plays/likes/comments/saved/shares), fail-closed webhooks on `media`/`comments`/`mentions`, canonical AgentEvent |
| `dolphin-connector` | `dolphin_status`, `dolphin_profiles`, `dolphin_profile_create`, `dolphin_start`, `dolphin_stop`, `dolphin_attach`, `dolphin_ensure_account_profile`, `dolphin_bindings`, `dolphin_unbind`, `dolphin_delete` | Dolphin Anty browser profiles over the Local API (`127.0.0.1:3001`): create/start-with-automation/stop/delete, `attach_browser` hand-off (`port` + `wsEndpoint` for Playwright/Patchright/Selenium/Puppeteer — always read from the start response, every start mints a NEW RANDOM port), idempotent 1:1 account-to-profile bindings **in namespaces** (facebook/instagram/tiktok/reels pools stay separate; v1.1.0), the documented auth ladder (Bearer token → login-with-token JWT), structured error codes (`DOLPHIN_UNAVAILABLE`, `AUTH_FAILED`, `PROFILE_NOT_FOUND`, `PROFILE_ALREADY_RUNNING`, `AUTOMATION_NOT_ALLOWED`, `ATTACH_FAILED`), proxy credentials whitelisted out of every output |
| `youtube-connector` | `yt_publish_video`, `yt_set_thumbnail`, `yt_read_channel`, `yt_read_videos`, `yt_read_comments`, `yt_post_comment`, `yt_reply_comment`, `yt_set_moderation`, `yt_metrics`, `yt_refresh_token`, `yt_accounts`, `yt_events_tail` | YouTube via the **official Data API v3**. Video bytes ride the BRIDGE (resumable upload; direct mode refuses `VIDEO_UPLOAD_REQUIRES_BRIDGE` with the start command). **Local quota ledger** (default 9500 units/project-day, costs per Google's published table) refuses `QUOTA_BUDGET_EXCEEDED` before the real quota burns and settles on the ACTUAL response. Google's ~1 h access tokens auto-refresh from the refresh token (one forced refresh+retry on 401, `token_expires_at=` on every pool card). **Honest PubSubHubbub webhooks**: the feed is unsigned, so the trust anchor is the loopback bridge (hub.challenge handshake, verified topics only) + the kernel ingest key — unsigned deliveries refuse at the door; unknown payloads never crash |
| `threads-connector` | `th_publish`, `th_reply`, `th_read_profile`, `th_read_threads`, `th_read_replies`, `th_read_conversation`, `th_hide`, `th_quota`, `th_refresh_token`, `th_accounts`, `th_events_tail` | Meta **Threads API** (`graph.threads.net` pinned) with the same STRICT container flow as Instagram (create → poll `FINISHED` → publish — early publishes refuse `CONTAINER_NOT_FINISHED`). `th_quota` reads the **ACTUAL** `/me/threads_publishing_limit` response (no hardcoded quota claims; the local `th_daily_calls` guard is a knob). Short→long-lived token exchange + proactive refresh before expiry. Fail-closed Meta-style `X-Hub-Signature-256` webhooks, canonical AgentEvents, `th_tasks_json` per-event tasks |
| `x-connector` | `x_publish`, `x_media_upload`, `x_reply`, `x_delete_post`, `x_like`, `x_unlike`, `x_retweet`, `x_unretweet`, `x_follow`, `x_unfollow`, `x_read_user`, `x_read_mentions`, `x_metrics`, `x_refresh_token`, `x_accounts`, `x_events_tail` | X via **API v2 + OAuth 2.0 PKCE** (auto-refresh ladder, rotation persisted). **Two engines per social action, per account**: `api` (official endpoints) or `dolphin` (CDP over x.com/twitter.com, honest `SELECTOR_NOT_FOUND`) — `ACTION_SCOPE_MISSING` without the scope, `ACTION_REQUIRES_DOLPHIN` with neither engine. **Tier honesty**: the local budget guards (`x_post_per_24h`/`x_monthly_posts`/`x_read_per_15m`) are knobs pointing at your developer-portal numbers; a 429 on a write refuses loudly, never retried. Media rides the bridge's chunked APPEND seam. Account Activity webhooks kept honest (enterprise-only; `X-Twitter-Webhooks-Signature` fail-closed, CRC answered by the bridge) |
| `pinterest-connector` | `pin_create`, `pin_delete`, `pin_read`, `pin_board_create`, `pin_board_list`, `pin_board_pins`, `pin_analytics`, `pin_account_read`, `pin_refresh_token`, `pin_accounts` | Pinterest via **API v5** (`api.pinterest.com` pinned): pins, boards, analytics, account read; OAuth refresh_token grant (Basic client auth) with the auto-refresh ladder and `token_expires_at=` on every pool card. **NO ingest — honestly**: Pinterest has no general webhooks, so the manifest declares none. Jail images ride the bridge binary POST (direct refuses `IMAGE_SOURCE_REQUIRES_BRIDGE`); a denied analytics product surfaces `ACCESS_DENIED` verbatim |
| `linkedin-connector` | `li_post`, `li_post_org`, `li_post_delete`, `li_organizations`, `li_read_profile`, `li_read_posts`, `li_read_comments`, `li_comment`, `li_metrics`, `li_refresh_token`, `li_accounts`, `li_events_tail` | LinkedIn via the **versioned REST API** (`LinkedIn-Version` pinned): member AND **organization (B2B page)** posts, reads, comments, share statistics (a denied product surfaces `ACCESS_DENIED` — no fake zeros). 60-day member tokens + 365-day refresh tokens with the auto-refresh ladder and `token_expires_at=` on every pool card. Local guards `li_post_per_day`/`li_comment_per_hour` tunable to the app's approved product. Fail-closed `X-LinkedIn-Signature` webhooks, `li_tasks_json` per-event tasks; images ride the bridge's registerUpload + binary PUT seam |
| `media-asset-hub` | `mh_register`, `mh_sign`, `mh_list`, `mh_get`, `mh_tag`, `mh_forget`, `mh_gc`, `mh_stats` | The **asset registry for URL-based publishing**: content-addressed library (path in the fs jail / base64 ≤ 8 MB / url_ref pointer-only, honestly marked `verified=false`; sha256 dedupe with `use_count`) + **signed public URLs** (`mh_sign` → `{mh.url}` = `{mh_public_base}/{asset_id}/{token}/{exp}/{filename}`, token = urlsafe HMAC-SHA256 of `asset_id:exp` under `mh_serve_secret` — expired/tampered requests refuse 403 at BOTH ends). The stdlib-only `serve.py` sidecar (port 8087, no deps) serves the jail blobs behind your nginx (location block in the README): no listing, no traversal, CSP sandbox, access log with the token elided. `mh_gc` prunes unreferenced blobs while signed promises hold (liveness is arithmetic, not a registry). Ships disabled, no network permission, no tasks |
| `account-warming` | `warm_plans`, `warm_apply`, `warm_tick`, `warm_status`, `warm_pause`, `warm_resume`, `warm_stop` | The **human-shaped warm-up ladder**: `warm_plans_json` plans (a few likes, a follow, a comment, an occasional post per day) validated on sight — an unschedulable step REFUSES (`WARM_ACTION_UNSCHEDULABLE`), never a silent skip. **Dry-run is the DEFAULT**: `warm_tick` reports today's steps without submitting; flipping `warm_dry_run` to 0 is a loud, audited decision — then every step becomes a REAL `sched_enqueue` kernel task (the scheduler paces it, the connectors execute it, the guard watches it). One active enrollment per platform+account, daily step cap, guard storms and scheduler-failure bursts auto-pause (with the reason kept), posting steps default to HITL, plan snapshots cannot be reshaped mid-flight. Ships disabled, no network, no secrets |

The fleet infrastructure rides along: `connector-scheduler` **1.1.0** (the five new platforms join the default working set) and `connector-guard` **1.1.0** (five new pool probes `yt/th/x/pin/li_accounts`, the extended failure vocabulary, and **token-expiry horizons** — the connectors publish `token_expires_at=` in every pool card and the guard raises a `token_expiry` alert inside `guard_expiry_warn_days`, default 7).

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

Thirteen suites must print ALL GREEN (900+ checks):

- the email-link one-time-code verdict suite,
- the webhook-hub fail-closed HMAC gate,
- the audit rotation wave (chain continuity across archives, never-delete default),
- the fail-closed source scan (no `verify=False`, no `allow_unsigned`, defaults required),
- the P2 wave suites: slack-adapter (signing/replay/attribution), broadcast (one verdict or zero, idempotent retries), feedback-loop (slug caps, HMAC links, digest windows), oauth-token-manager (PKCE, reuse→family revocation, hook contract),
- the cross-plugin contract suite (every publisher action broadcast calls EXISTS in its manifest; every emitted `custom.*` event is declared; no action-name collisions across the whole pack),
- the facebook + dolphin connector suite: account-pool parsing, the direct-mode pool rule (refuse/warn), transport selection (fixed Graph host vs loopback bridge with `DOLPHIN_UNAVAILABLE`), rate-limit backoff on reads vs loud write refusals, fail-closed webhook HMAC (missing secret and bad signature refused + audited), AgentEvent canonicalization with UnknownEvent, per-event task triggering, the Dolphin auth ladder (Bearer → login-with-token JWT), structured Anty error codes, idempotent 1:1 bindings, bridge pure helpers (proxy URL, handshake, facebook-only origins, fixed Graph host),
- the connector wave 2 suite (instagram + tiktok + reels + dolphin 1.1.0): the personal-account and direct-mode pool rules, the strict container flows (create → poll FINISHED → publish, quota codes 2207042/51 → structured limits), `LIKES_REQUIRE_FACEBOOK_LOGIN`, `ACTION_REQUIRES_DOLPHIN`, the unaudited-app SELF_ONLY forcing, TikTok's automatic 24h token refresh ladder, the local rate guards (daily budget, discovery 200/h, DM 2/s, hashtag window, init/read/status caps), the 30-unique-hashtags/7-days window, TikTok-Signature verification with the replay guard, fail-closed webhooks and canonical AgentEvent for all three, dolphin namespaced bindings + `AUTOMATION_NOT_ALLOWED`, and every bridge's pure helpers (fixed hosts, origin allowlists, upload-host verification, the TikTok validation challenge),
- the connector wave 3 suite (connector-guard + connector-scheduler): storm detection over the fleet's failure vocabulary (refusals and webhook rejects counted separately, alert cooldown, per-connector mute), loopback-only bridge probing with the non-loopback refusal, budgeted pool sweeps as REAL kernel tasks (fb_accounts/ig_accounts/tt_accounts/reels_accounts/dolphin_status) finalized through tasks_status, the agent pick from pride_list with the config override, alert routing through notify-hub as a kernel task; scheduler enqueue validation (platform set, default working-set actions, params cap, run_at formats), the double-post dedupe (identical pending refuses, identical completed skips, cancelled frees the hash), the queue cap, the full pacing ladder at release time (per-account min gap, platform hourly cap, account daily cap deferring to tomorrow 00:05, overnight quiet hours, jitter), releases as REAL kernel tasks with kernel-refusal deferrals, retry/backoff/failed ladders, per-job HITL (approval requested when DUE; pending stays; approved releases; rejected/missing cancels — silence never approves), cancel by id and by group, stats/queue run vars, and the auto-tick worker start/stop,
- eval-runner — the kernel-integration suite: finds a sibling `tarelgo-aia` checkout (or `$AIA_KERNEL_ROOT`) and drives the REAL trail runner; without a kernel nearby it skips cleanly so the battery stays green standalone.

---

## Changelog

- **1.6.0-wave4** — the connector wave 4: `youtube-connector` (Data API v3, bridge-borne resumable uploads, local quota ledger under Google's 10k/project-day ceiling, honest PubSubHubbub webhooks), `threads-connector` (Threads API with the strict container flow, ACTUAL `threads_publishing_limit`, fail-closed Meta-style webhooks), `x-connector` (API v2 + PKCE with the auto-refresh ladder, two engines per social action — api or dolphin CDP — tier-honest local budgets, chunked media via the bridge), `pinterest-connector` (API v5, no ingest — honestly, Pinterest has no webhooks) and `linkedin-connector` (versioned REST API, B2B organization posts, 60-day tokens with 365-day refresh, `X-LinkedIn-Signature` fail-closed webhooks). Infrastructure: `media-asset-hub` (content-addressed assets + signed public URLs behind your nginx, stdlib `serve.py` sidecar on port 8087) and `account-warming` (human-shaped warm-up ladders, dry-run by default, released as REAL `sched_enqueue` kernel tasks, guard-storm and scheduler-failure auto-pause). `connector-scheduler` 1.1.0 (the wave-4 platforms join the working set) and `connector-guard` 1.1.0 (five new probes, extended failure vocabulary, token-expiry horizons from the connectors' pool cards). Kernel untouched, plugin-only wave (87 plugins now). See [CHANGELOG.md](CHANGELOG.md).
- **1.5.0-guardsched** — the connector wave 3: `connector-guard` (one fail-safe watchdog over the whole connector fleet — refusal-storm detection on the event bus, loopback bridge health probes, budgeted pool sweeps as REAL kernel tasks, alerts through the event bus + notify-hub with cooldown and per-connector mute, everything audited) and `connector-scheduler` (the anti-burst posting queue — per-account min gap, platform hourly cap, account daily cap, quiet hours and jitter before every release, optional per-job HITL approval, retries with backoff, double-post dedupe; every release is a REAL kernel task with a full Journal trace). Kernel untouched, plugin-only wave, both stdlib-only. See [CHANGELOG.md](CHANGELOG.md).
- **1.4.0-igtkreels** — the connector wave 2: `instagram-connector` (official Instagram APIs with per-account direct/dolphin transports, personal-account rule, strict container publishing with polling, hashtag/DM/daily rate guards, fail-closed webhooks), `tiktok-connector` (Content Posting API, unaudited → SELF_ONLY forced, social actions dolphin-only via CDP, automatic 24h token refresh, TikTok-Signature fail-closed verification), `reels-connector` (focused Reels work, 3-step container flow, ACTUAL content_publishing_limit, likes only via the Facebook Login path) and `dolphin-connector` 1.1.0 (namespaced 1:1 bindings, `dolphin_bindings`/`dolphin_unbind`, `AUTOMATION_NOT_ALLOWED`). Three new bridge sidecars (ports 8079/8080/8081). See [CHANGELOG.md](CHANGELOG.md).
- **1.3.3-fbdolphin** — the connector wave: `facebook-connector` (Graph API v27.0 with a per-account direct/dolphin transport switch, fail-closed webhook HMAC verification, canonical AgentEvent, local bridge sidecar for proxy-aware Graph calls and CDP page jobs) and `dolphin-connector` (Dolphin Anty Local API: profiles, automation starts, `attach_browser` hand-off, 1:1 account bindings, structured error codes). See [CHANGELOG.md](CHANGELOG.md).
- **1.3.1-p2** — the composition wave, five new opt-in plugins: `slack-adapter` (Slack joins the HITL family: Block Kit cards, signing verified fail-closed, verdicts attributed `tarelgo:slack:<user_id>`), `broadcast` (one draft + one HITL verdict → every publisher, idempotent retries), `feedback-loop` (UTM short links behind your nginx, platform stats, leader digests), `oauth-token-manager` (publisher token lifecycle with transparent 401 refresh and family revocation), `eval-runner` (Trial: golden-case evals against the real trail runner with honest compare). Pack hygiene: `tarelgo-github` `gh_search` renamed to `gh_code_search` (duplicate action name made github-bridge and tarelgo-github mutually exclusive), `tarelgo-desk` declares its `custom.tarelgo.desk.*` events. See [CHANGELOG.md](CHANGELOG.md).
- **1.3.2-temple2** — Temple v2.0.0 (the driver wave: sqlite/remote carriers, primary memory & rebirth) — see the temple entry in [CHANGELOG.md](CHANGELOG.md).
- **1.3.1-security1** — the fail-closed wave: email-link verdicts bound to one-time codes (spoofed `From:` without the code refuses + audits), webhook-hub HMAC required by default (breaking change for hooks without a secret), audit journals rotated to an archive and never deleted by default (`TARELGO_AUDIT_MAX_MB`), net-doctor `disk_check`, refusal audit events in the transports. See [CHANGELOG.md](CHANGELOG.md) and [SECURITY.md](SECURITY.md).
- **1.1.0** — Plugin API 1.2: every config key in `plugin.yaml` now carries a `tip:` shown as a hover tooltip next to its field on the Plugins page (61 fields across both packs); `example-hello` demonstrates the config + tip pattern; requires TarelGo AIA >= v0.3.5.
- **1.0.0** — initial free pack: reference plugin + Telegram/Discord approval transports (Plugin API 1.1).

---

## Roadmap

- **Connector wave 5 (same wave family, candidates):** `tiktok-comments`-style engagement deepening for the new connectors (youtube community posts, threads topic reads), `connector-token-vault` (shared encrypted token storage with lease semantics across the fleet), `content-calendar` (a weekly view over the scheduler queue + warming ladders), `connector-guard` 1.2 (per-action latency histograms from the journals). Wave 4 shipped the five platform connectors, the signed-URL asset hub and the warm-up engine: `youtube-connector`, `threads-connector`, `x-connector`, `pinterest-connector`, `linkedin-connector`, `media-asset-hub`, `account-warming` (1.6.0-wave4).
- **Free pack** (this repo) — grows by community PRs and Architect needs.
- **Pro pack** — closed-source paid plugins (longer transports, premium integrations), distributed separately. Watch the main repo and [tarelgo.com](https://tarelgo.com) for the announcement.

---

## License

MIT — (c) 2026 TarelGo ecosystem. See [LICENSE](LICENSE).

**Powered by TarelGo** — [tarelgo.com](https://tarelgo.com)
