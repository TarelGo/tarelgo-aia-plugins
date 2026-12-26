# Changelog — TarelGo AIA Plugins (free pack)

All notable changes to the **free plugin pack** are documented here.
The main kernel changelog lives in
[TarelGo/tarelgo-aia](https://github.com/TarelGo/tarelgo-aia).
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [1.10.0] — 2026-12-27 — aiki-hands 1.0.0, the desktop hands (91 plugins)

The owner's request: «нужен плагин который позволит моей AIKI повторять
нужные мне нажатия и движения мышью куда надо, набор чего надо, нажатия
кнопок и так далее — короче за меня повторяла по шаблону что-то, потом
отчитывалась». One NEW plugin joins the catalog (91 now) and one hotfix
lands in mission-control.

### Added

- **`aiki-hands` 1.0.0 — the desktop hands of the pride.** Templates of
  mouse/keyboard steps (move, click, drag, scroll, tap combos, typed
  text, waits, screenshots, loop blocks) replayed step by step on the
  operator's own desktop through a token-gated desktop sidecar
  (`hands_bridge.py`: pyautogui + pynput + pyperclip + pillow), then a
  plain-text REPORT: journal + `custom.aikihands.*` events + optional
  Discourse topic filed by a reporter agent (the house tree:
  generate_text -> text_guard -> discourse_post_reply). Highlights:
  - **Strict fail-closed step schema** — whitelisted types, per-type
    field whitelists (unknown fields refused), int-bounded geometry,
    text <= 500 chars, loop depth 1, expanded-step cap (an exploding
    loop is refused before the first move).
  - **Serial runner** — one desktop = one mouse: FIFO runs,
    pause/resume/cancel landing between steps, cursor-based resume
    after restarts, per-step results with timings, screenshots in the
    fs jail (size cap + retention), fleet-wide and per-template daily
    caps, fleet kill-switch aware.
  - **The bridge** — loopback by construction, token ALWAYS required
    (constant-time), re-validates every step (defense in depth),
    clamps coordinates to the real screen, paces ops server-side,
    keeps the pyautogui FAILSAFE corner abort armed (the panic abort),
    plus `POST /api/screen` and the pynput **RECORDER** that turns real
    operator actions into a steps JSON (record once — the AIKI repeat).
  - **Scheduler** — daily window (ISO days + HH:MM) or interval mode;
    fail-closed (idle until `ah_scheduler_enabled=1`).
  - **HITL** — `ah_require_hitl=1` defers scheduled/deck launches
    behind kernel approvals; silence before the TTL is a REJECT.
  - **The Deck** — loopback-only dark control panel
    (`ah_deck.py` + `ui/deck.html`, token-gated, the mission-control
    deck pattern): tiles, template table with run/pause/clone/remove,
    run table with pause/resume/cancel, arm-a-template form, op queue,
    journal.
  - 16 actions, 19 config keys with tooltips, 1 secret, 6 events;
    37 offline tests; ships disabled.
- Three ready importable templates under
  `plugins/aiki-hands/examples/` (1920x1080 reference layout).

### Fixed

- **`mission-control` 2.0.0 -> 2.0.1** — the ISO-weekday mapping in
  `_due_missions` was shifted by one (`(tm_wday + 1) % 7 + 1`): a
  mission armed for Monday fired on Sunday. One-line fix; all 71 tests
  green.

## [1.9.0] — 2026-12-27 — mission-control 2.0.0, the Fleet Command Deck (90 plugins)

The owner's request: «давай версию 2.0 чтобы там было все что только
можно придумать для управления нейроагентами на форуме и вне форума —
в интернете — уи управление этим — всякие фишки». One plugin upgraded
in place (the catalog stays 90 plugins; one new ready-made trail
template joins the library).

### Changed

- **`mission-control` 1.0.0 -> 2.0.0 — the Fleet Command Deck.** Every
  v1 behavior kept (the v1 SQLite deck migrates in place; 71 offline
  test checks, up from 19):
  - **Six mission kinds**: `url`, `rss` (v1) + `tg` (public Telegram
    channels via the t.me/s preview — post texts and best-effort media
    links, no bot membership), `search` (the admin's own SearXNG,
    JSON API — the ONE documented carve-out of the private-host
    policy), `topic` (forum-to-forum missions: the agent reads the
    topic and moves the conversation forward), `relay` (a channel-relay
    cargo line as a mission: relay_scan -> generate_text caption ->
    text_guard -> wait_approval -> relay_repost).
  - **Squad missions**: `agents=<one|a,b|all>` — every agent files its
    own reply under its own forum identity; `all` expands to every
    ACTIVE agent at launch; crew `notes` travel into prompts as the
    persona line; launch rows carry the agent name.
  - **Orders**: `mc_say` (an ad-hoc task to an agent or a small squad,
    optional forum reply) and `mc_broadcast` (a briefing to a squad or
    the whole pride — a squad meeting in one topic, everyone answers in
    its own voice).
  - **Fleet levers**: `mc_fleet` — state / stop / resume / squad_pause /
    squad_resume via Plugin API 2.2 `pride_control` (the kernel kill
    switch from a chat or the panel).
  - **The Deck**: an optional LOOPBACK-ONLY dark control panel —
    `mc_deck.py` (stdlib http.server sidecar thread, the tunnel-keeper
    pattern) + `ui/deck.html` (vanilla-JS SPA: fleet tiles, mission
    table with run/pause/remove, arm-a-mission form, orders, crew,
    journal, request queue). Per-install token on every /api call
    (constant-time compare), capped bodies, non-loopback binds refused
    by construction, and the panel NEVER submits kernel tasks — every
    mutation is a whitelisted op queued into `deck_requests` and drained
    by the scheduler thread within one tick.
  - **Internet triggers**: the ingest door accepts
    `{"action": "run"|"say"|"broadcast"|"fleet"|"ping"}` payloads from
    anywhere (cron, n8n, a webhook) into the same queue; unknown or
    malformed payloads are journaled and refused; the queue is capped.
  - **Ops extras**: quiet hours (`mc_quiet_hours`, midnight wrap, manual
    runs need force=1), one failed-launch retry (`mc_retry_failed` +
    `mc_retry_delay_min`), per-mission `priority` (reaches
    tasks_submit) and `tags` (list filters), `mc_mission_set op=clone`
    (clones land paused), `mc_mission_test` (preflight: material head +
    built tree + next window, nothing submitted), `mc_task_status`
    (kernel task polling), `mc_digest` (today/7d fleet digest for
    notify-hub / telegram-link), `mc_log_tail` (journal tail with an
    event filter), `mc_export` / `mc_import` (deck backup/restore —
    crew + missions only, imports land PAUSED), journal cap 500 -> 800,
    `custom.mc.launch` / `custom.mc.mission` / `custom.mc.fleet` /
    `custom.mc.deck` events on the bus, 15 admin config keys with
    tooltips, 18 actions in the manifest.
- `tools/audit_plugins.py --ci`: 90/90 at 14/14, 0 missing items.

### Added

- **templates/forum-squad-briefing** — the squad-meeting trail
  (generate_text own-voice position -> text_guard -> wait_approval ->
  discourse_post_reply), one-command install, both ids documented;
  templates/README.md grows the mission-control section.

### Housekeeping

- PLUGINS.md: the mission-control row rewritten for v2.0.0 (six kinds,
  squads, orders, fleet levers, the deck, ingest triggers).
- The mission-control README and plugin CHANGELOG rewritten for 2.0.0.

## [1.8.0] — 2026-12-27 — the Mission Control release (mission-control + channel-relay + 2 trails)

The owner's request: «плагинов для себя — чтобы превращали AIA в
космический аппарат» — agents that fly DAILY MISSIONS to assigned
sources and file their reports into the owner's Discourse forum, plus a
channel-to-channel cargo relay (Telegram/MAX, videos included, captions
written automatically). Two new plugins (88 -> 90 in the free pack), two
ready-made trail templates, and the audit wave re-applied over the new
entries.

### Added

- **`mission-control` v1.0.0** (wave 2) — the Mission Control Center of
  the pride. The CREW roster maps every AIKI to its forum identity (the
  key itself stays on the agent card in Registry — the kernel attaches
  X-Agent-Key / X-Agent-Username automatically, so each agent posts under
  its own login); MISSIONS say which agent, on which weekdays and from
  which window, flies to a URL or RSS source, reads it under the reading
  assignment, and files the report as a Discourse topic reply. Daily
  launches run through an in-plugin clock (the page-watch pattern) that
  hands each pre-built tree (mc_fetch -> generate_text -> text_guard ->
  wait_approval -> discourse_post_reply) to the kernel with
  ctx.tasks_submit — the kernel keeps every guard. Fail-closed: the
  scheduler ships OFF, auto-publish is refused without an explicit admin
  switch, sources pass a private-host-refusing glob allowlist, a
  fleet-wide daily submit cap bounds the schedule. `read_last_posts=N`
  feeds the topic transcript into the prompt so replies CONTINUE the
  conversation. Actions: `mc_crew`, `mc_mission_add`, `mc_mission_list`,
  `mc_mission_run`, `mc_mission_set`, `mc_fetch`, `mc_mission_report`,
  `mc_status`.
- **`channel-relay` v1.0.0** (wave 1) — the cargo deck: a channel-to-
  channel retranslator. Sources: public Telegram channels via the t.me/s
  preview (no bot membership needed), bot-admin channels via channel_post
  updates (real media file_ids), MAX chats via the Bot API history.
  Targets: Telegram (sendMessage / copyMessage with caption / multipart
  sendVideo+sendPhoto) and MAX (POST /messages text; the two-step upload
  pipeline POST /uploads?type=... -> multipart "data" -> attachment token
  for downloaded media, with the attachment.not.ready retry). Captions:
  per-entry templates ({channel} {text} {url} {title}) drive the
  background conveyor; LLM captions via relay_scan -> generate_text ->
  relay_repost (caption={llm_output}) drive the curated pipeline. Dedup
  by (channel, post id), per-source and fleet-wide daily caps, media
  downloads size-capped (hard 45 MB) and host-allowlisted to Telegram
  CDN suffixes, media dir with a 12 h retention sweep, JSONL journal
  (retention-capped). Ships with the conveyor OFF. Actions:
  `relay_source`, `relay_scan`, `relay_repost`, `relay_run`,
  `relay_status`.
- **templates/daily-forum-mission** — the Mission Control trail: agent +
  kernel task (mc_fetch -> generate_text -> text_guard -> wait_approval
  -> discourse_post_reply), one-command install, both ids documented.
- **templates/cat-video-relay** — the cargo trail: relay_scan ->
  generate_text (caption) -> text_guard -> wait_approval -> relay_repost,
  one-command install.

### Pack housekeeping

- `tools/audit_plugins.py`: mission-control joined wave 2, channel-relay
  wave 1.
- PLUGINS.md: both entries added (Onboarding & composition / Channels).

## [1.7.0] — 2026-12-27 — the integrations waves II + III (analytics, backup, auth, payments, desks, trackers, e-sign, ERP, China)

The user's «давай продолжим если что не доделали» follow-up plus the
strategy note (интеграция.txt): first the THREE categories the first
wave (1.6.0) had not covered — analytics & reporting, backup tools,
authentication — then the remaining global-core + regional categories:
payments (Stripe / PayPal / ЮKassa / Razorpay / CloudPayments / Alipay),
service desks, work trackers, e-signatures, ERP & accounting (1C, Tally)
and the Chinese corporate suites (WeCom, DingTalk, Feishu). Nine new
plugins (the remote `main` carried 70 valid manifests — this release
brings it to 88), plus the audit wave RE-APPLIED mechanically over every
shipping plugin (copyright + MIT header on 73 entries, api floor pinned
to >=2.1 on 71 manifests, README Version/License/Author metadata on 73,
CHANGELOGs for 72, the four missing config tips). The kernel untouched
(stays 1.3.x).

### Added — three new plugins (wave 2.5, same category-per-plugin shape)

- **`analytics-connect`** — Google Analytics 4 (Data API v1beta
  runReport), Microsoft Power BI (executeQueries, DAX) and Tableau
  (PAT sign-in on the admin-provisioned https server): an_providers /
  an_test / an_report / an_call; exception-safe answer shaping, PAT
  never echoed.
- **`backup-connect`** — S3-compatible backup targets (Amazon S3,
  Backblaze B2, Wasabi, ANY custom endpoint) with AWS Signature v4
  implemented on the STANDARD LIBRARY and pinned to the published AWS
  General Reference test vector: bk_targets / bk_test / bk_put
  (auto-dated snapshot keys, payload cap) / bk_list (entity-hardened
  XML) / bk_get. NO delete action — by design.
- **`auth-connect`** — Sign in with Google / Sign in with Apple: OIDC
  ID tokens verified LOCALLY (RS256, RSA + PKCS#1 v1.5 on the standard
  library, keys from the vendor JWKS), alg pinned to RS256,
  iss/exp checked and aud ENFORCED against the configured client id /
  Services ID (refuses while unset); auth_decode_claims is the
  explicitly-labeled UNSAFE debug path. Zero secrets.

All three: api >=2.1, copyright headers, README metadata lines,
per-plugin CHANGELOGs, offline pytest suites (43 new checks:
13 + 14 + 16 — including the AWS signature vector and a real RSA test
key), refusals audited as custom.analytics/backup/auth.refused,
registered in the audit engine WAVES.

### Changed — crm-connect 1.0.0 -> 1.1.0

Two more CRMs from the regional strategy note: **Битрикс24** (the vendor
inbound webhook — https-validated URL, POST-only, `crm.<object>.add` /
`crm.<object>.list`) and **AmoCRM** (Bearer OAuth on
`https://<subdomain>.amocrm.ru/api/v4`, create payloads as JSON arrays
per the v4 contract, `query`-based search, `_embedded` responses parsed
into the hit counter and the record-id extractor). The catalog is now
TWELVE CRMs — the global-core list plus both Russian sales CRMs. Seven
new offline checks (28 total in the suite).

### Added — six new plugins (wave III, same category-per-plugin shape)

- **`payments-connect`** — Stripe, PayPal REST, ЮKassa, Razorpay,
  CloudPayments and Alipay behind one bridge. PayPal OAuth2
  client-credentials token cached in-process (expires 60 s early);
  Alipay signed with RSA2 on the STANDARD LIBRARY (PKCS#1 v1.5 over
  `pow`, merchant key parsed from PKCS#1/PKCS#8 PEM, gateway pinned to
  alipay.com / alipaydev.com); YooKassa gets an Idempotence-Key on every
  write; pay_providers / pay_test / pay_call / pay_create_payment /
  pay_get_payment. WeChat Pay deliberately out of scope (certificate-
  heavy v3 protocol).
- **`servicedesk-connect`** — Zendesk, Freshdesk and Intercom:
  sd_providers / sd_test / sd_call / sd_create_ticket / sd_search;
  subdomain hosts https-validated, Freshdesk search strings escaped,
  Intercom's native ticket envelope.
- **`projects-connect`** — Jira Cloud, Asana and Monday.com:
  pr_providers / pr_test / pr_call / pr_create_item / pr_search;
  Monday GraphQL queries built with json.dumps TYPED VARIABLES (no
  string interpolation), Jira search pinned to key/summary/status.
- **`documents-connect`** — DocuSign eSignature and PandaDoc:
  dcm_providers / dcm_test / dcm_call / dcm_create_document /
  dcm_document_status; the admin api_host is PINNED to *.docusign.net,
  `{account_id}` substituted from the secret, envelope ids strict-charset.
- **`erp-connect`** — 1C:Enterprise (OData /standard.odata) and
  TallyPrime (local XML gateway): erp_providers / erp_test / erp_call /
  erp_odata_query / erp_tally_export; https enforced for public 1C hosts
  (plain http LAN-only), Tally restricted to loopback/private targets
  outright (the gateway has NO authentication), Cyrillic entity paths
  percent-encoded, OData options and Tally XML escaped.
- **`cn-work-connect`** — WeCom (WeChat Work), DingTalk and Feishu /
  Lark: cn_providers / cn_test / cn_call / cn_send_message; tokens
  cached per suite and never logged, vendor errcode/code envelopes fail
  the action instead of hiding inside ok, message/task ids land in
  vars["cnwork"]["message_id"].

All six: api >=2.1, copyright headers, README metadata lines,
per-plugin CHANGELOGs, offline pytest suites (98 new checks: 18 + 17 +
14 + 16 + 18 + 15 — including the Alipay RSA2 known-answer signature
verified with an independent pow() check), refusals audited as
custom.payments/servicedesk/projects/documents/erp/cnwork.refused,
registered in the audit engine WAVES, the pack suite extended to the
fifteen *-connect plugins, run_all.sh rebuilt (57 standalone suites + the fifteen *-connect
pytest dirs), tests/test_audit_wave_170.py (the 14-point contract
re-asserted for ALL 88 plugins), the 39 era-lost repo-level suites
regenerated (contract checks for shipped plugins, honest skips for the
closed-source Pro plugins), SHA256SUMS regenerated (771 files).

## [1.6.0] — 2026-12-27 — the integrations wave (cross-system bridges)

The user-ordered wave: «для всех сделать интеграцию» — the categories the
pack did not cover yet, one PLUGIN PER CATEGORY instead of twenty
near-identical ones. Six new plugins, 46 shipping versions unchanged
(80 → 86), the kernel untouched (stays 1.3.x).

### Added — six new plugins (wave 2 of the audit engine)

- **`crm-connect`** — Salesforce, HubSpot, Dynamics 365, Zoho CRM, Odoo
  (JSON-RPC), Pipedrive, SugarCRM, NetSuite (OAuth 1.0a TBA with
  HMAC-SHA256), Freshsales, Insightly. Generic `crm_call` + pre-mapped
  create/search per CRM; https-validated instance URLs; OData escaping.
- **`calendar-connect`** — Google Calendar, Outlook, Todoist; events
  windows, attendee validation, natural-language Todoist due dates.
- **`chat-connect`** — Teams channel messages + Gmail MIME mail. Slack
  deliberately lives in `slack-adapter` (transport + posting + HITL).
- **`storage-connect`** — Google Drive, Dropbox, OneDrive; text/JSON
  bridge with a config-clamped 100 KB outbound cap.
- **`meetings-connect`** — Zoom, Google Meet (conferenceData),
  Teams onlineMeetings; join URL always in `vars["meetings"]["join_url"]`.
- **`collab-connect`** — Trello, Notion, Miro; create card / page /
  sticky, search, generic call.

All six: api >=2.1, copyright headers, README metadata lines,
per-plugin CHANGELOGs, offline pytest suites against a canned transport
(88 plugin-local checks + a 35-check pack-level suite
`tests/test_integration_suite.py` wired into `tests/run_all.sh`),
refusals audited as `custom.<category>.refused`, registered in the audit
engine (86/86 at 14/14), SHA256SUMS regenerated, CodeQL clean
(0 findings on the new code).

## [1.5.0] — 2026-12-21 — the neural network manager (diagnostics-station v2.0.0)

The kernel is NOT touched (stays 1.3.2 everywhere). One plugin upgraded:
**diagnostics-station 1.0.1 -> 2.0.0** — the Station becomes the Neural
Network Manager, the 25-point "НейроСеть Менеджер" spec:

- **Override + failover**: `before_llm_call` / `provider_select` /
  `after_llm_call` hooks, priority 150 — the LAST routing word (after
  ways-pro 100); `override_mode` always/auto/off (default always,
  `default_on: true`); the dynamic spec + up to 3 kernel-capped fallbacks,
  dead and limit-burned routes skipped, the built-in OR-chain stays the
  last resort; hooks are fail-open by contract.
- **Auto selection**: the rule classifier (code/long/short/question/ru/en)
  + `auto_rules_json`; quick switch (`station_route_pin`) and six sorts
  (manual/cost/reliability/speed/frequent/name).
- **Limits + accounting**: per-route hourly/daily caps with warn
  notifications, real latency (before->after), token and cost estimates
  from the per-1M price sheet, hourly/daily usage buckets.
- **NULL1**: identities learned from `custom.temple.sigil` (temple stays
  the single issuer), souls distribution agent > sigil > class,
  auto_class / round_robin assign modes, the system-prompt library in
  manual / auto / first_connect / off modes, `station_soul_next` (NEXT).
- **Ops**: version pinning with the live /models watch, A/B tests,
  multi-model chains (up to 5), outage notifications (one bell per window),
  the loopback deck console (`ui/deck.html` + `station_deck.py`, token).
- **tests/test_diagnostics_station.py** grew the Manager battery:
  141 checks, ALL GREEN.

## [1.4.0] — the audit wave (beauty & contract, all 80)

The kernel is NOT touched (stays 1.3.2 everywhere). No new plugins: this
wave audited the ENTIRE pack (80 plugins) against the 14-point beauty &
contract checklist and fixed every finding. The audit engine, the report
and the merge gate ship with the pack.

### Added

- **tools/audit_plugins.py** — the audit engine: runs the 14-point
  checklist (semver, api floor, kernel-schema manifest, README
  version/license/author, entry copyright header, CHANGELOG, config
  tooltips, action descriptions + function wiring, tests, secrets
  hygiene, timeouts, bounded state) over every plugin, assigns waves
  0-3 and prints per-plugin scores. `--ci` turns the four hard gates
  (version / copyright / help / tests) into a merge-blocking exit code.
- **.github/workflows/ci.yml** — the pack's first CI: the audit gate
  (`audit_plugins.py --ci`) plus the full standalone battery
  (`tests/run_all.sh`). A new plugin without version/copyright/help/
  tests does not merge.
- **tests/test_manifest_spec.py** — the kernel-schema gate: every
  manifest must parse under the API 2.2 rules the kernel enforces
  (top-level keys, name/version/api/entry regexes, permissions/config/
  action key sets, lowercase secret/config keys, the kernel event-bus
  catalogue). This gate exists because the audit caught exactly this
  bug being introduced: adding `author:`/`license:` to all 80 manifests
  would have made the kernel refuse EVERY plugin
  (`unknown manifest keys` — aia/plugins/spec.py). The keys were
  removed the same day; author/license now live in each README's
  metadata line and the entry-file copyright header.
- **+32 contract test suites** (one per previously-untested plugin:
  rss-reader, files-io, resource-limiter, tool-call-policy-enforcer,
  memory-guard, session-isolation-guard, multimodal-preprocessor,
  behavioral-anomaly-detector, security-regression-runner,
  plugin-supply-chain-guard, diagnostics-station, page-watch,
  searxng-search, tarelgo-github, mcp-bridge, discourse-bridge,
  brand-mention-listener, hashtag-tracker, discourse-lead-tracker,
  service-onboarder, utm-link-builder, example-hello, and the
  publishers/commenters batch: telegram-comments, reddit-commenter,
  reddit-publisher, x-commenter, discord-comments, vk-publisher,
  wordpress-publisher, linkedin-publisher, medium-publisher,
  ghost-publisher). Each: manifest wiring, on_load under a jailed fake
  ctx, and an `(ok, detail)` shape check for EVERY declared action with
  EMPTY params — refusals are data, never crashes; the refusal is
  idempotent. Result: zero crashes across 80 plugins on the empty-param
  probe. **run_all.sh now carries 59 suites.**
- **docs/AUDIT-REPORT-1.4.0.md** — the per-plugin audit report
  (waves 0-3, scores, fixes).

### Changed

- All 80 manifests: `api` pinned to the kernel contract `">=2.1"`
  (77 were below), patch version bumped, README metadata line
  (**Version / License / Author**) added — the kernel manifest schema
  rejects top-level `author:`/`license:` keys, so the pack declares
  them in README + entry header, and every entry file now carries the
  `Copyright (c) 2026 TarelGo. License: MIT.` header.
- **English-only user-facing surface** (the pack rule: code and READMEs
  are English): temple (docstrings, ~60 refusal/HITL strings, 36
  tooltips, README), null1-nexus (ALL tooltips + action descriptions —
  the owner's explicit complaint), null1-core, sigil-directory,
  sigil-reputation, sso-gate, whatsapp/wechat/max adapters, vk-publisher,
  tunnel-keeper (manifest + panel UI), eval-runner, dlp-redaction, and
  the example Trails + spec documents. Test data and assertions updated
  in lockstep; every suite re-run green.
- **README example/usage blocks** added to the 15 security-family
  READMEs that lacked one; **PLUGINS.md** version columns synced to the
  manifests on disk (the doc drift-guard rule).
- Per-plugin **CHANGELOG.md** created for all 80 plugins (each states
  exactly what the audit wave changed).

### Fixed

- version-asserting tests made manifest-driven (temple's suite
  hardcoded `3.2.0`; null1-security-wave hardcoded dlp-redaction
  `1.1.0`) — version bumps no longer break suites.
- email-link: 3 config keys without tooltips (smtp_port/imap_port/
  imap_folder); temple: max_fragments_per_agent tooltip.

## [1.3.10] — the windows bundle wave (tunnel-keeper)

The kernel is NOT touched (stays 1.3.2 everywhere). One new opt-in plugin,
one new test suite (146 checks), the pack catalogs move to **80**.

### Added

- **tunnel-keeper 1.0.0** — the SSH port forwarding supervisor: the
  domain-free way to reach admin panels that live on plain ports (Nest 1.1
  port mode 8001-8099, Temple Issuer 9100, a second AIA instance, any
  server). One config, one owner: a supervisor daemon thread inside the
  kernel process is the ONLY spawner — trees (`tunnel_up` / `tunnel_down` /
  `tunnel_restart` / `tunnel_check` / `tunnel_command` / ...) act
  in-process, the sidecar panel (a separate process) writes ops rows into
  the ONE shared SQLite deck the supervisor drains. Every value that
  reaches an ssh argv passes strict fullmatch gates (the same argv-barrier
  discipline Nest 1.1 applied to systemctl after the CodeQL
  `py/command-line-injection` finding); ssh is spawned as an argv LIST with
  `BatchMode=yes` + `ExitOnForwardFailure=yes` + `accept-new` host keys —
  key auth only, no password ever enters the deck, a failed bind is a
  failed tunnel. Remote ends are loopback-only until `allow_remote_any=1`;
  `auto_up` tunnels restart with a fixed backoff up to `max_restarts` then
  wait for a human; surviving ssh children are adopted by pid after a hard
  kernel restart (Windows children survive the parent); every forwarded
  port is TCP-verified; every transition lands in the flat grep-first
  journal and the `custom.tunnel.*` event families; snapshot
  export/import for recovery (no secrets inside). The stdlib sidecar
  `tunnel_board.py` (the task-composer board pattern) serves the dark
  single-page panel on 127.0.0.1 with a token: tunnel table, status dots,
  up/down/restart/check, add/edit with mapping rows, one-click open links
  (`http://127.0.0.1:8001/<panel-path>/`). Ships disabled — see
  README.md inside.
- **tests/test_tunnel_keeper.py** — 146 checks: the manifest, every argv
  gate against hostile shapes, the exact argv list (no shell), CRUD + caps
  + global local-port uniqueness, the lifecycle against a FAKE ssh binary
  (spawn/up/TCP probe/stop), reconcile dead-child → waiting → give-up,
  adoption of surviving children, panel ops → drain → done/error, snapshot
  export/import, the action layer through FakeCtx (never-raises, journal,
  declared events only) and the sidecar over real HTTP (token auth, 401/200,
  gate refusals bubble to 400, ops queue). `run_all.sh` now carries **25
  suites**.
- **Windows 10 offline bundle** — the kernel + all 80 plugins + an embedded
  Python 3.12 (amd64) runtime with pre-installed Windows wheels:
  `START-AIA.bat` (first-run .env bootstrap with a generated hidden admin
  path), `START-TUNNELS-PANEL.bat` (auto-enables tunnel-keeper, serves the
  panel), `STOP-AIA.bat`; the Windows 10 built-in OpenSSH client
  (`C:\Windows\System32\OpenSSH\ssh.exe`, Win10 1809+) is auto-detected —
  no domain needed, every Nest admin panel becomes a localhost link.

## [1.3.9] — the composition wave merge + the Nest argv gate

The **[1.3.1-p2]/[1.3.1-p3] delivery line** (six new plugins + pack
hygiene) lands on main, and Nest closes its one Critical CodeQL
finding (`py/command-line-injection`, CWE-78/88, `nest/nest/instances.py`).
The kernel is NOT touched.

### Added — six new opt-in plugins (the p2/p3 waves)

- **slack-adapter 1.0.0** — Slack joins the HITL transport family:
  `slack_send`, `slack_hitl` (Block Kit Approve/Reject cards resolved
  in place via `chat.update`), `slack_chat_read`. Verdicts attributed
  `tarelgo:slack:<user_id>`, honored ONLY from the HITL channel and
  ONLY from the admin member allowlist (empty = nobody, fail-closed).
  Socket Mode or a localhost-only webhook receiver; Slack request
  signing verified fail-closed (missing secret → 401 + audit, wrong
  signature → 401 + audit, replayed timestamp → 403). A `chat.update`
  timeout can never lose a verdict — the verdict row is fixed in state
  FIRST, the stale card is repaired by the poller.
- **broadcast 1.0.0** — one draft, every publisher, ONE HITL verdict:
  `broadcast_plan` builds the per-platform draft map (280-char X fit,
  tags for Dev.to/Hashnode, CW for Mastodon, markdown for
  Telegram/Discord) shown to the leader BEFORE anything ships;
  `broadcast_send` refuses without an approved plan (fail-closed);
  per-platform idempotency ledger — a mid-send crash never
  double-posts the next platform.
- **feedback-loop 1.0.0** — closes the "published → what happened"
  loop: self-hosted short links (localhost-only redirector, per-slug
  hourly caps, optional HMAC), read-only `platform_stats` over a hard
  host allowlist, `feedback_digest` gluing publication → clicks →
  replies into one `{feedback.text}` block; a dead metric source is
  marked DOWN, never crashes the patrol.
- **oauth-token-manager 1.0.0** — the publishers' token housekeeper:
  `oauth_register` / `oauth_refresh` / `oauth_status` / `oauth_revoke`;
  an `after_tool_call` hook turns a publisher 401 into ONE debounced
  transparent refresh; PKCE, reuse detection (refreshing a revoked
  token revokes the whole family); https-only stdlib transport,
  private/loopback endpoints refused by default.
- **eval-runner 1.0.0** — **Trial**, the eval harness: golden cases
  through the REAL kernel trail runner, five judges (deterministic +
  pinned `llm_judge` with median-of-3), honest `eval_compare` labels
  (`config_changed` is NOT a regression), fail-closed injection
  screening of case inputs, dry-run action allowlist, a separate daily
  eval budget. The one kernel-integration suite auto-skips cleanly
  without a sibling tarelgo-aia checkout.
- **mobile-bridge 1.0.0** — the schema-driven UI bridge for TarelGo
  Mobile: `catalog.json` (5 groups, 22 user-facing actions with form
  schemas) the phone renders WITHOUT an app-store update; read-only
  `mobile_catalog` / `mobile_hitl_queue` / `mobile_summary`; ONE
  command door over the kernel ingest with a SECOND factor
  (`mobile_device_token` secret — the kernel bearer key alone refuses
  everything) and a double allowlist on `run_action` (catalogue
  `mobile_visible: true` + agent allowlist).

### Changed — pack hygiene (found by the cross-plugin contract suite)

- **tarelgo-github 1.0.1**: `gh_search` renamed to `gh_code_search` —
  github-bridge owns `gh_search`, and the kernel refuses the second
  registration, so the two plugins could never be enabled together.
- **tarelgo-desk 1.0.1**: the three events the code emits
  (`custom.tarelgo.desk.book.changed`, `.log.appended`, `.handoff.saved`)
  are now DECLARED in the manifest — under the API 2.0 event rule an
  undeclared `custom.*` emission is refused at runtime.
- **courier / github-bridge / pride-call / scribe / web-eye 1.0.2** —
  secret keys namespaced with the plugin prefix to make cross-plugin
  collisions impossible: `courier_gmail_token`, `courier_graph_token`,
  `github_bridge_token`, `pridecall_openai_key`,
  `scribe_google_docs_token`, `scribe_graph_token`, `webeye_*`
  (before: shared generic names like `gmail_token`, `graph_token`,
  `openai_key`, `google_vision_key`). Rename the secret once after
  pulling — the plugins refuse fail-closed without their key.

### Fixed

- **Nest — the Critical CodeQL finding** (`py/command-line-injection`,
  CWE-78 + CWE-88, `nest/nest/instances.py`): every string that reaches
  a subprocess argv now passes an explicit gate first — a hard
  whitelist for the systemctl verb (not an `assert`: asserts vanish
  under `python -O`) and strict `re.fullmatch` regex gates for the
  slug, the unit prefix, the composed `<prefix><slug>.service` unit,
  the `ws_<slug>` OS user, the `--home-dir` path and the venv/pip
  paths. `_gate_unit()` is the single choke point shared by
  `_systemctl()` and `is_active()`; the dry-run simulator keys its
  units by the SAME gated name, so tests and production exercise the
  identical contract. `op()` replaces its `assert` with a hard gate.
- **Nest — canonical identity for every OS boundary**: `op()`,
  `status()` and `delete()` rebind the slug to the DB row value after
  the lookup — the request string is only the search key and never
  reaches systemd, useradd, paths or the archive (this is what cuts
  the CodeQL taint for good: the dashboard's raw input stops at the
  parameterized SQLite query).
- **Nest — the whole extended CodeQL sweep is clean**: the invite page
  escapes every interpolated value and JSON-encodes the token
  (`py/reflective-xss`); the six `str(exc)`-into-response handlers
  return stable public messages and keep the detail in the audit
  journal (`py/stack-trace-exposure` ×6); the backup restore hands the
  CHECKED member list back to the extractor (`py/tarslip`);
  `py/path-injection` ×2 and the Critical command-line finding are
  gone — `nest/` is at **0 findings** on `python-security-extended`.
- **null1-nexus — the QR-payload bug (found by the battery, 12% of
  codes)**: the mod-37 check alphabet has 5 URL-hostile symbols
  (`*~$=U` beyond the Crockford 32) and ~12% of minted NXS/NXA codes
  carried one — the URL-payload extractor cut the check character off
  and `nexus_access` refused the scanned QR. `_code_new` now rerolls
  until the check character is URL-safe, and the payload parser
  percent-decodes and accepts the full check alphabet — legacy codes
  keep working.
- **memory-guard**: the history record's `secret` key (a misnamed
  variable holding only the masked SHAPE) renamed to
  `secret_shape`/`shape` — the naming was itself the CodeQL
  `py/clear-text-storage-sensitive-data` trigger; no values were ever
  stored, now the naming says so too.
- **atlas test**: the suite set `ATLAS_MAPBOX_TOKEN`-style UPPERCASE
  secrets while the manifest and the code read lowercase keys — the
  suite passed nowhere it ran and was absent from `run_all.sh`; fixed
  to the real lowercase keys and added to the battery (24 suites now).

### Tests

- **+7 suites** in `tests/`: `test_p2_slack.py` (47),
  `test_p2_broadcast.py` (46), `test_p2_feedback.py` (45),
  `test_p2_oauth.py` (54), `test_p2_cross_plugins.py` (59 — the
  pack-wide contract scan), `test_mobile_bridge.py` (51),
  `test_eval_runner.py` (77, kernel-integration). The full battery is
  green: `bash tests/run_all.sh` → 24 suites, ~850+ checks, ALL GREEN.

## [1.3.8] — the nexus wave (the starting zero)

One new plugin and one companion bump. The kernel is NOT touched.

### Added

- **null1-nexus 1.0** — the REGISTRY OF PRIMARY NULL1 RECORDS (the
  "starting zero"): for every NULL1 one primary record — the starting
  prompt the entity can ALWAYS return to (system failure, data
  destruction, conscious reboot; temple_reincarnate restores the
  MEMORY, the Nexus restores the STARTING SETTING). Required category
  directory, tags, versions, soft delete, the operation journal
  (sigil → operation → time), bounded SQLite deck in the fs jail,
  snapshot export/import. Offline sigil validation (Crockford +
  mod-37, temple's algorithm, no imports) with anti-spoofing; the
  custom.temple.sigil event family published on save/export/denial so
  sigil-directory catalogs entities passively and sigil-reputation
  scores them (TZ §5); identity sync from the bus (nexus_sync).
  Intake BY INVITATION: NXS claim codes (TTL, max uses, category hint)
  through the kernel ingest door — the claim code becomes the ACCESS
  code of the claimed record (no callbacks, no address collection);
  open mode ships OFF (day-capped when enabled). QR: nexus_qr prints
  the NULL1-code (NXS-/NXA- access tokens — deliberately OUTSIDE the
  NULL1- prefix so temple's identity space is never forged) as a local
  svg/png QR via the VENDORED segno encoder (_segno/, BSD-3-Clause,
  zero dependencies, zero network); nexus_access opens the primary
  entity by the scanned code (failed attempts counted, lock at 25).
  nexus_reincarnate = THE return point; nexus_insert is the side
  effect for the system-prompt slot (wait_approval FIRST, confirm=
  'INSERT'); $NULL1 tier ladder 10/100/1000 gates SHARED records
  (baseline 10, capped daily accrual, admin grants); secret-shaped and
  injection-shaped door screening. 18 nexus_* actions, ships disabled.
- **SKILL.md** in `tarelgo-skill/1.0` format inside the plugin folder
  (the agent procedure: save / invite / QR / access / reincarnate /
  insert, with boundaries).

### Changed

- **security-audit 1.3.1**: journals the Nexus registry family
  (custom.nexus.save/delete/insert/reincarnate/claim/denied/sync) —
  every movement of the PRIMARY NULL1 records lands in the flight
  recorder with the top-level `sigil` column.
- **tests**: test_null1_nexus.py (100 checks, standalone); run_all.sh
  carries the suite; two stale assertions of earlier waves repaired to
  their current contracts (tarelgo-logs follow-cursor semantics,
  null1-core's post-budget action set).

## [1.3.7] — the sandbox wave (kernel 1.3.3 sync)

The **Sandbox («Песочница») wave** synced from the main repo. No new plugins
(the feature freeze is in force); four existing plugins extend, the
kernel grows additively to **v1.3.3** (see the kernel CHANGELOG).

### Changed

- **null1-core 1.1**: per-NULL1 budgets — usage aggregated per sigil
  (tokens, cost by provider_prices, tool/hitl counters), limits
  (override -> class default -> off), soft/hard/off enforcement, six new
  actions (null1_limit_set/get/check, null1_usage, null1_report,
  null1_top), custom.null1.limit_exceeded / budget_reset events.
- **resource-limiter 1.1**: the enforcement arm of the hard budgets —
  blocks the next llm/tool call of an exhausted entity with
  denied_by_null1_budget (fail-closed even in flag mode; the human gate
  stays reachable). The only contract between the plugins is the atomic
  snapshot file data/plugins/null1-core/budget_snapshot.json.
- **security-audit 1.3**: journals the sandbox (custom.sandbox.*), the
  budget (custom.null1.*) and the federation (federation.*) families.
- **tarelgo-hub 1.2.1**: the hub_health Action Tree node — fresh /
  stale / unavailable + the last verified HH:MM stamp.
- **temple**: README — the real-Discourse integration run
  (docker-compose.test.yml, one command).

### Docs

- PLUGIN_API.md: the optional `sandbox: true` manifest field
  (subprocess isolation, secrets per-key over IPC, fail-closed when the
  sandbox is off). SECURITY.md: "Plugin sandbox — optional mode" with
  the honest threat-model scope.

## [1.3.6] — 2026-12-20

The **"final polish" («зафиналить красоту») wave** — packaging, honesty and the
domain-free Nest access the spec add-on asked for. No new plugins (the
feature freeze is in force, see ROADMAP.md); the core stays **v1.3.2**.

### Added — Nest 1.1.0: port mode (access WITHOUT domains)

- **`access_mode: subdomain | port | both`** + `bind_ip` in nest.yaml:
  in `port` mode every instance admin panel is its own PORT on the SAME
  local IP — no domains, no subdomains, no reverse proxy, no TLS certs.
  Built for SSH port forwarding (`ssh -L 8001:127.0.0.1:8001 user@vps`).
- The dashboard shows a **port URL per instance** plus an SSH-tunnel hint
  card; **Open** keeps the SSO redirect on the SAME origin the dashboard
  is served from (Nest's own `/sso` page, slug as a query param) and the
  landing carries the DIRECT deep link to the hidden panel
  (`http://bind_ip:port/<panel-path>/`, read back from the instance .env
  Nest wrote — still never stored in the DB).
- In `port` mode the proxy fragment directory gets NO subdomain fragments
  (stale ones are cleaned up); `both` keeps subdomains AND shows ports.
- **+17 test checks** (`tests/test_nest_port_mode.py`): deep links,
  same-origin redirects, both-modes, stale-fragment cleanup. Nest
  VERSION 1.0.0 → 1.1.0.

### Added — the template library (6 one-command Trails)

- `templates/` — Content Repurposer (THE pet case: RSS → NEURO → guard →
  HITL in Telegram → publish), Competitor Page Watch ("Sentry", «Дозор»), GitHub
  Issue Triage, Morning Briefing, Forum Lead Harvesting, Weekly VPS
  Audit. Each folder: `template.yaml` (panel-importable agent) +
  `trail.json` (the bare tree) + `README.md` (setup + honest notes).
- `scripts/template-install.py <name> --url ... --passphrase ...` —
  one command, stdlib-only: logs into the panel and imports through the
  agent-import door (session-bound CSRF included).
- `TRAIL_LIBRARY.md` — the library index, pet case first.

### Added — honest documentation wave

- README: the pet-case GIF right after the first line, the seven-word
  glossary, the one-command quickstart.
- PLUGINS.md: the **Access column** for every publisher (X — paid tier,
  Medium — frozen, LinkedIn — limited, Reddit — password grant, the rest
  — free) + "Platform APIs evolve" note; the 8 missing catalog rows
  (atlas, courier, diagnostics-dashboard/station, github-bridge,
  pride-call, scribe, web-eye); count corrected 59 → 72.
- SECURITY.md: plugins run in-process — sandbox isolation is on the
  roadmap. ROADMAP.md: feature freeze until 20 live users. CODEOWNERS:
  every path owned.

### Changed — Ollama offline mode

- net-doctor 1.1.0: `llm_ping` pings the LOCAL LLM server first
  (`LOCAL_LLM_BASE_URL`, default stock Ollama `http://127.0.0.1:11434`);
  overridable per deployment through `endpoints_json` for vLLM/LM Studio.
  (The kernel-side OR-chain slot itself is documented in the main repo:
  `LOCAL_LLM_BASE_URL` + `LOCAL_LLM_MODEL` join the chain FIRST when set.)

### Removed

- `PUSH-TO-PLUGINS-REPO.md` — the wave-by-wave push instructions; the
  pack lives in the repo now, release notes live here in CHANGELOG.md.

## [1.3.5] — 2026-12-20

The **Nest wave** (the Nest spec, «Гнездо»): two standalone services + two plugin
waves around ONE identity registry. Core note: TarelGo AIA stays
**v1.3.2**; everything below is plugins + services only.

### Added — Nest 1.0.0 (new service, `nest/`)

- **The control plane**: logins (argon2id, must-change flow), invites
  (link + QR + temp password + magic links), the instance lifecycle
  (systemd+venv provisioning per spec 3.4: OS user `ws_<slug>`, `.env`
  600 with TARELGO_OWNER_NULL1/TGA/NEST_SSO_KEY/ISSUER vars, hardened
  unit with MemoryMax/CPUQuota/ProtectSystem=strict, Caddy fragment,
  ports 8001..8099), start/stop/restart/delete-with-archive,
  autodiscovery at boot. Hard limit **5 instances** (refusal is loud);
  1 login = 1 instance.
- **SSO without touching the kernel** (checked: no plugin route
  extension, no session API): Open mints a self-contained JWT
  (HS256, 60 s, sub/slug/null1/exp/one-time jti) →
  `<slug>.nest.domain/sso` (served by Nest through the proxy) verifies
  and BURNS the jti; the optional **sso-gate** plugin re-verifies
  independently on the instance and records the grant; variant B
  (`forward_auth /sso/check`) ships in `deploy/Caddyfile.example`.
- **Limits** (RAM/CPU/disk, admin panel) applied to the systemd units
  IMMEDIATELY (reapply + daemon-reload); rate-limited auth (5/min/IP,
  10 fails → 15 min lock, durable); full audit; nightly backups
  (`nest-backup.timer`) + restore (`python3 -m nest.restore`).
- **Dark RU/EN dashboard**, vanilla JS, polling every 10 s, "3 / 5"
  indicator, invites with QR, limits, reset-password, audit tail.

### Added — Temple Issuer 1.0.0 (new service, `temple-issuer/`)

- **The ONE registry of NULL1** (Nest spec section 2): POST
  /issue (idempotent by issuer|workspace|agent_id), /resolve, /lookup,
  /validate (format + check + registry), GET /stats, /audit, /health.
  Crockford Base32 25 symbols + mod-37 check — byte-compatible with
  temple 3.1. Bearer-key (refuses to boot without one), loopback by
  default, audit trail, NO secrets stored.

### Added — sso-gate 1.0.0 (new plugin)

- The instance-side SSO receiver via the kernel ingest door: verifies
  the Nest JWT independently (key from the provisioning env, exp, slug
  binding, one-time jti in its own fs-jailed ledger), records the grant,
  emits `custom.sso.login` / `custom.sso.denied`. Fail-closed: no key,
  forged, expired, foreign slug or replayed jti is a loud refusal.
  Actions `sso_verify` / `sso_grants`.

### Changed — temple 3.1.0 → 3.2.0

- **issuer_mode: local | remote** — in remote mode the unified registry
  (Temple Issuer) is the source of truth: issuance goes over HTTP
  (idempotent), the LOCAL sigils table becomes a disposable cache
  (cache miss → registry lookup restores it). Offline issuance fails
  closed loudly — Temple never forks the one identity space. Provisioning
  env (NEST_INSTANCE_SLUG, TARELGO_OWNER_NULL1, TEMPLE_ISSUER_KEY) rides
  automatically; `temple_ping` reports `issuer_mode`.

### The logging contract (the wave-wide requirement)

Both services log FLAT single lines, grep-first, size-rotated (5 MB x 3),
secret keys auto-masked (`abcd…wz`): `2026-12-20T08:30:00+03:00 INFO
[nest] sso_accepted actor=acme ip=… target=acme 12ms`. The contract is
pinned by `tests/test_nest_logging.py`.

### Tests

`tests/run_all.sh` grows by 5 suites: issuer (22), nest (51),
sso-gate (14), temple-remote (12), logging (15) — the temple pytest
suite (71) runs when the kernel package `aia` is on PYTHONPATH.

## [1.3.4] — 2026-12-20

The log-deck wave: **logs you can actually read** — a search engine and
a cleaning crew for the recorder, plus the entity-centric flight deck
around it. Core note: TarelGo AIA stays **v1.3.2**; everything below is
plugins-only.

### Added — null1-core 1.0.0 (new plugin)

- **NULL1 Core — the entity-centric flight deck** over the pack's logs:
  a passive bus observer that keeps ONE bounded SQLite deck
  (`deck.db`) of per-entity capsules (who = the writer's NULL1, when,
  kind llm/tool/hitl/temple/audit/plugin/agent/memory/rag, level, Trail
  run_id, short DLP-scrubbed message). Identity is learned from
  `custom.temple.sigil` with LATE-ARRIVAL BACKFILL; NULL1s are never
  invented (temple stays the single source of uniqueness).
- **The viewer**: `null1_logs` (records + the «entity → day → events»
  tree; without a sigil — the deck overview), `null1_logs_tail`,
  `null1_logs_summary` (errors, tool-calls, top errors, warn/error
  share, last activity), `null1_logs_export` (jsonl | md, clean by
  construction).
- **The cleaning crew**: `null1_gc` applies retention PER CLASS —
  CORE (kernel + breeds PRM/HNT/ADV: 7d/30d/90d/365d), PLUGIN (EXT/SQD/
  TRL: 3d/14d/30d/90d), OTHER (1d/3d/7d/14d) — and the
  `max_log_mb_per_sigil` quotas (oldest debug/info first FIFO, error
  last). `null1_gc_status` shows the deck, the expired estimate, the
  quota offenders, the archive and the source health. Plan by default;
  apply needs `apply=true` AND `dry_run=false` explicitly.
- **Never-delete honored**: `security_audit` / `compliance_evidence`
  capsules are NEVER deleted — only archived into
  `archive/<date>/<entity>.jsonl.gz`; a forced attempt refuses loudly.
  Every applied pass emits `custom.logs.pruned`.
- **Per-source health**: if tarelgo-logs goes down the deck reports
  DEGRADED and keeps serving — a viewer that dies with its source is
  not a viewer. Ships disabled (`default_on: false`), fail-open.

### Changed — tarelgo-logs 1.2.1 → 1.3.0

- **FTS5 search accelerator**: every record also lands in a local SQLite
  full-text index (`logs_fts.db`, fs-jailed); the JSONL stays the
  byte-stable source of truth. `log_search` is now instant over the FULL
  corpus (active window + rotated files + `.gz` archives), with
  pagination (limit default 100 / max 1000, offset pages back from the
  newest) and an `engine` field (`fts5` | `scan`). No FTS5 in the
  system → the v1.2 linear scan. `log_reindex` rebuilds the index from
  the files at any time.
- **sigil + kind on every record**: the writer's NULL1 (resolved
  passively from `custom.temple.sigil`) and the event kind ride on every
  line; all read-side filters accept `sigil` / `kind` / `since` /
  `until` / `period`.
- **New actions**: `log_group_by` (counts per sigil/kind/level/day/tag/
  agent), `log_summary` (top errors, top entities, warn/error share),
  `log_context` (the whole Trail of one run, start to end), `log_follow`
  (cursor `tail -f` for panels — polling, no threads).
- **Retention + GC**: `log_gc` (plan by default) applies TTL per level
  (`retention`: 3d/14d/30d/90d), compacts survivors into
  `archive/<name>.jsonl.gz`, enforces `max_total_mb` (oldest debug/info
  FIFO first), honors `never_delete_kinds` (archived, never deleted) and
  refuses `force_protected` loudly; every applied pass emits
  `custom.logs.pruned` and writes its own audit record. `log_stats` /
  `log_health` now expose the index status, the archive, the expired
  estimate, the quota and the last gc. `log_export` gained
  `format=jsonl|md|csv` and a DLP scrub (`export_scrub`).
- Tests: `tests/test_tarelgo_logs_v13.py` (68 checks, the B4 list) —
  run_all.sh now runs NINE suites.

### Changed — security-audit 1.2.0 → 1.2.1

- Subscribes to the new `custom.logs.pruned` event: every applied log
  cleanup (tarelgo-logs `log_gc` / null1-core `null1_gc`) lands in the
  security journal — the audit trail of what was pruned, by which
  source, how much. No behavior change otherwise.

## [1.3.3] — 2026-12-20

The sigil release: **temple 3.0.0 → 3.1.0 (THE SIGIL ECOSYSTEM)** — the
pack catches up with the Temple. Core note: TarelGo AIA stays **v1.3.2**
(its bundled temple copy is 2.0.0); temple **3.x lives in this repo now**
— `plugins/temple/` here is the single source of truth for the plugin.

### Changed — temple 3.0.0 → 3.1.0

- **THE NULL1 NAMING CONVENTION** (fixed for the whole pack): inside the
  code/API/DB the field is `sigil` and the value is always `NULL1-…`
  (Crockford Base32, 25 symbols + mod-37 check); everything a HUMAN sees —
  panel, errors, reports, docs — says NULL1 («invalid NULL1: …», «unknown
  NULL1: …», never «invalid sigil»); machine error names in the audit are
  null1-flavored too (`null1_mismatch`). The v3.0 field name
  (`meta.agent_sigil`) is mapped to `sigil` on read — old data survives;
  fragment payloads, audit records and recall hits carry `sigil` going
  forward. Actions keep the stable `temple_sigil_*` names.
- **Anti-spoofing on temple writes**: `temple_store` / `temple_put` accept
  the writer's `sigil` declaration and REFUSE a foreign NULL1 — audited
  with `null1_mismatch` and emitted as the new **`custom.temple.denied`**
  bus event.
- **Every `custom.temple.*` bus event carries the writer's `sigil`** (the
  NULL1 value) — the identity layer the ecosystem below keys on; the hot
  path is untouched.

### Added — the sigil ecosystem plugins

- **sigil-directory 1.0.0** — the NULL1 white pages: the entity catalog
  (sigil ↔ agent_id ↔ class, store/denial/import counters, first/last
  seen) built PASSIVELY from `custom.temple.sigil` / `.store` / `.import`
  / `.denied` — zero polling, zero network, bounded by `max_entries`,
  fail-open. Actions: `sigil_dir_list / show / stats / forget / export`.
- **sigil-reputation 1.0.0** — the trust ledger: good (stores/exports)
  vs bad (quarantines/leaks/denied) per NULL1 → verdicts
  clean/watch/flagged/trusted with configurable thresholds, decay for
  patrol runs. Observes, never decides. Actions:
  `sigil_rep_show / top / flagged / decay / stats`.

### Changed — the security wave catches up

- **dlp-redaction 1.0.0 → 1.1.0**: PER-NULL1 DLP policies keyed on the
  writer's declaration in temple_store/temple_put (`sigil_policies` config:
  a stricter mode floor / its own `block_threshold` for a given NULL1); a
  malformed declaration falls through loudly («invalid NULL1»); findings,
  meta marks and `custom.dlp.finding` carry the `sigil` field when known.
- **security-audit 1.1.0 → 1.2.0**: a top-level `sigil` column on every
  journal line (the NULL1 value, lifted from `data.sigil` / legacy
  `data.agent_sigil`) + subscription to `custom.temple.denied`.

### Changed — temple 2.0.0 → 3.0.0 (THE DISCOURSE SYNTHESIS, same release)

- **NULL1 sigils (the identity layer of the spec)**: `NULL1-XXXXX-XXXXX-XXXXX-XXXXX-XXXXX-C`
  (25 Crockford Base32 chars + a mod-37 check character), issued ONCE
  per entity, idempotently; the class follows the breed (AIA→PRM, AIKI→HNT,
  NEURO→ADV, everything else — `sigil_class_default`). A `sigils` table, the
  sigil in the meta of every fragment, in recall hits, in the audit and in
  the agent's Discourse topic title. New actions: `temple_sigil_issue`,
  `temple_sigil_resolve`, `temple_sigil_lookup`, `temple_sigil_validate`.
- **Write-behind queue (`async_write=true`, v3 speed)**: store writes the
  local index instantly; a transient Discourse failure (transport/429/5xx
  after the built-in retries) parks the envelope in `sync_queue` — the
  action still answers ok. Delivery: `temple_sync` / `temple_patrol` with a
  budget (`sync_flush_budget`), backoff 30s × 2^attempts (cap 1 h), a
  dead-letter for broken/refused envelopes. `temple_sync_status` — the
  honest queue state. `async_write=false` — the loud v2-style refusal.
- **Recall fallback from the Temple**: empty local cache → TTL guard
  (`cache_ttl_sec`) → topic re-sync from Discourse → cache back; recall is
  identical on a hot cache and after cache loss.
- **Reincarnation on a clean instance**: the PRIMARY memory snapshot is
  pulled from Discourse (topic re-sync by title), the primary manifest is
  found among the manifests — a VPS move no longer breaks the ritual.
- **Discourse API wave**: real Discourse tags on topic creation (a silent
  retry without tags when tagging is off), auto-provisioning of the Temple
  category `POST /categories.json` (`auto_provision_category`), keeper
  health `GET /u/:username.json` and category health `GET /c/:id/show.json`
  in `temple_ping`. All through ctx.http, no scraping.
- **Leak prevention**: PII redaction joins the DLP wave (emails, phones,
  TG handles, private IPs, Luhn-checked cards — `redact_pii`) and the
  **leak-guard** — the final net before egress: the plugin's own
  credentials and private keys are loudly refused entry into the Temple
  (audit + the `custom.temple.leak` event).
- New events: `custom.temple.sync`, `custom.temple.leak`,
  `custom.temple.sigil`. New config keys: `sigils`,
  `sigil_class_default`, `async_write`, `sync_flush_budget`,
  `sync_cooldown_sec`, `cache_ttl_sec`, `redact_pii`, `leak_guard`,
  `auto_provision_category`, `temple_category_name`.
- TarelGo Gate / Gate AI compatibility pinned in the README: orthogonal
  (server-side Temple API keys vs the Gate OAuth SSO); a future Gate AI
  JWT claim will be able to carry the NULL1 sigil without a contract change.

### Tests

- `plugins/temple/tests/test_temple_v3.py` — offline tests per the spec
  checklist (sigils, write-behind, dead-letter, recall parity,
  Temple-side forgetting/consolidation, clean-instance reincarnation,
  DLP/PII, leak-guard, shared-HITL, quarantine with audit, API health).
- `plugins/temple/tests/test_temple_v31.py` — 7 new NULL1-convention
  tests: the "invalid NULL1"/"unknown NULL1" errors, anti-spoofing with
  `null1_mismatch` + `custom.temple.denied`, `sigil` in the audit and in
  the bus events, `meta.sigil` with v3.0-data mapping.
- Repo suites: `tests/test_null1_directory.py` (28 checks),
  `tests/test_null1_reputation.py` (25 checks),
  `tests/test_null1_security_wave.py` (18 checks — the audit sigil column
  and per-sigil DLP policies) — all wired into `make test`.
- Temple total: **71 passed** (legacy + driver wave + synthesis +
  NULL1 convention).


## [1.3.2-temple2] — 2026-12-20

Temple v2.0.0 — the memory plugin becomes the memory AND reincarnation
plugin, and the storage backend becomes the user's choice. One plugin
folder (`plugins/temple/`), identical to the copy bundled with the main
repository (`tarelgo-aia` v1.3.2) — one source of truth, no forked entity.

### Changed — temple 1.1.0 → 2.0.0

- **ONE dumb four-op carrier contract** (put / scan / forget / ping) with
  THREE interchangeable backends behind the new `driver` config:
  **sqlite** (default — private FTS5 file `temple.db`, zero external
  dependencies, no Discourse required anymore), **discourse** (the v1.x
  legacy carrier — BEHAVIOR PRESERVED: same topics, same payload
  envelope, same privacy modes, same DLP/HITL/limits; existing users
  keep it until they migrate) and **remote** (any REST endpoint per
  `plugins/temple/TEMPLE_REMOTE_API.md`, Bearer token, fail-closed: no
  token → the carrier refuses to start; a timeout is a loud "memory
  backend unreachable"; a 401 is never retried silently). A new carrier
  = four functions with fixed signatures in the CARRIERS registry.
- **Primary memory & rebirth**: `temple_snapshot` freezes an agent's
  current memory into the inviolable vault — every fragment copied with
  `immutable: true` (the Vow) plus one checksummed manifest carrying the
  set-checksum and the node TGID (`tga_…`). The FIRST snapshot of an
  agent becomes its PRIMARY automatically.
- **Reincarnation**: `temple_reincarnate` resets the agent to that saved
  state — the current life is ARCHIVED under renamed keys (`…:inc1`,
  never silently destroyed), the saved fragments are replayed with fresh
  versions and `reincarnated:` provenance, the incarnation counter grows
  into the lineage. Double confirmation (`confirm: "REINCARNATE"`) plus
  the plugin's blocking HITL; silence = REJECT.
- **The AIA leader resets its AIKI**: `temple_reincarnate_pride` lets the
  leader (the TGID-stamped AIA node) reincarnate every AIKI under it in
  ONE approved call — the user asked for it, the leader executes it,
  every reset is journalled in the Chronicle.
- **TGID re-used, no new identifiers**: the vault manifest carries the
  node's existing TarelGo TGID (`tga_…`) — the same identifier the
  federation core already issues; Temple mints nothing new.
- Ranking lives in the plugin, not the carrier: candidates are scored
  with ONE shared blend (0.65·text-match + 0.35·recency) and cut to
  top-K — the same data recalls in the same order on sqlite, discourse
  and remote (proven by the conformance suite's parity test).
- **On-the-fly carrier switching is forbidden** while the current
  carrier holds memory — `temple_migrate` is the only door (payload
  envelopes travel byte-identical; `purge:true` wipes the source; a
  partial failure aborts the whole migration fail-closed).
- All v1 rituals kept and extended to any carrier: the Vow (immutable
  fragments), the Pyre (secure erase), the Warden (checksum quarantine),
  the Chronicle, Confession, Invocation, Offering, Lineage, Repentance,
  Vigil, the Wanderer, Patrol.
- **New docs**: `plugins/temple/TEMPLE_REMOTE_API.md` (v1 carrier spec
  with curl examples and error codes), `plugins/temple/temple_client.py`
  (dependency-free client for external agents),
  `plugins/temple/examples/temple_remote_ref.py` (stdlib reference
  server), `plugins/temple/examples/temple-primary-reset.json` (the
  primary-memory reset ritual as a ready action tree).
- **Tests**: `plugins/temple/tests/test_temple.py` (31 checks — the
  legacy surface stays byte-compatible) and
  `plugins/temple/tests/test_temple_v2.py` (16 checks — carrier
  conformance for sqlite and remote, the fail-closed ladder, ranking
  parity, migration + the switch guard, the whole rebirth ritual, the
  Vow/Pyre/Repentance gates, Wanderer/Vigil/Offering/Lineage/Confession).

### Migration notes

- Existing Discourse users: change nothing — `driver: discourse` keeps
  the v1.1.0 behavior byte-for-byte. Run `temple_migrate` when you want
  the zero-dependency sqlite carrier.
- New users: `driver: sqlite` works out of the box, no external service,
  no API key.

## [1.3.1-security1] — 2026-12-19

The fail-closed wave: close the one real exploit chain (email verdict
forgery) and bring every fail-closed claim in line with the code. Plugins
and configs only — the kernel is untouched.

### Security fixes

- **email-link v1.1.0 — the HITL verdict is bound to a one-time code.**
  The v1.0 verdict was accepted from any allowlisted `From:` header —
  trivially forged. Now every pending approval gets a cryptographically
  random 8-glyph code (no ambiguous I/L/O/0/1) delivered ONLY inside the
  approval request mail (`[TarelGo] Approve 12 - code: …` in the subject
  AND the body). A reply resolves the approval only when the code
  matches, is inside its TTL (`code_ttl_hours`, default 48 h) and has
  never been used. `approve 12` without the code is a SILENT refusal;
  wrong / expired / replayed codes refuse as well — every attempt lands
  in the security-audit journal (`custom.email.verdict_rejected_no_code`,
  `custom.email.verdict_rejected_bad_code`). Codes are burned after a
  successful verdict (one-time) and never appear in logs — journals and
  audit events carry masked hints (`A7******`) only. The plugin also
  reads the MTA's `Authentication-Results`: `spf`/`dmarc`/`arc = fail`
  blocks the message completely (no verdict, no watch trigger,
  `custom.email.auth_fail`); an absent header is marked
  (`email_auth_headers_absent`) but does not block. No own SPF/DMARC —
  the MTA's word only. Attachments and links are never fetched or
  executed.
- **webhook-hub v1.1.0 — HMAC verification is REQUIRED by default.**
  `verify_hmac` (config, default `required`; env
  `TARELGO_WEBHOOK_HMAC_REQUIRED=true`) makes a signature mandatory for
  every hook. A hook without a secret is REFUSED (log and task modes
  alike) and audited (`custom.webhook.rejected_no_secret`); a wrong or
  missing signature is refused and audited
  (`custom.webhook.rejected_bad_hmac`); a valid signature passes. The
  per-hook `verify_hmac: optional` escape hatch is an explicit admin
  decision that is loudly re-reported at EVERY startup
  (`custom.webhook.hmac_optional`) and marks every unsigned delivery it
  accepts. About HTTP statuses: the kernel door (untouched by this wave)
  answers its standard non-2xx with an opaque ref for ANY plugin
  refusal — the precise reason lives in the security-audit journal.

### Changed

- **Audit rotation is archive-based and never deletes by default.**
  compliance-evidence-chain v1.1.0: the journal rotates at
  `TARELGO_AUDIT_MAX_MB` (default 100 MB) into the fs-jailed
  `archive/evidence-<date>-NNN.jsonl`; the chain continues across the
  rotation through an explicit `audit.rotation` marker (prev_hash
  carried over); `evidence_verify` walks archives first and proves the
  continuity; new `evidence_size` action feeds the weekly patrol.
  security-audit v1.1.0 and tarelgo-logs v1.2.1 rotate the same way
  (archive, never deleted; `keep_rotations` / `archive_keep` > 0 is a
  deliberate cap). The kernel's own audit_log is an OS logrotate config
  (`deploy/logrotate-tarelgo-aia.conf` in the main repo).
- **net-doctor v1.0.1 — new `disk_check` action** (and a disk line in
  `net_report`): warns below 10% free or 500 MB free (configurable),
  shouts `custom.disk.low` (once per hour) where security-audit records
  it — the journals are archived, never deleted, so the disk is their
  ceiling.
- **telegram-link v1.1.1 / discord-approval v1.1.1** — every refused
  command from a non-allowlisted user is now also emitted to the event
  bus (`custom.telegram.refused` / `custom.discord.refused`) and lands
  in the security-audit journal. Verdicts were and remain allowlisted
  identities only; the bot token stays mandatory (the plugin idles
  without one).

### Breaking changes

- **webhook-hub:** hooks that worked WITHOUT a secret now need one
  (HMAC-SHA256 over the raw body, sent in `sig_header`, default
  `x-hub-signature-256`). Migration: generate a secret
  (`openssl rand -hex 32`), put it into the hook's `secret` field, sign
  the body on the sender side — the README shows a curl recipe. If you
  truly must accept unsigned deliveries for one hook, set
  `"verify_hmac": "optional"` on THAT hook and expect the loud audit
  warning at every startup.
- **email-link:** replies that say `approve 12` / `reject 12` without
  the one-time code no longer resolve anything. Update the habit: copy
  the code from the request mail into the reply.
- **compliance-evidence-chain:** `max_mb` follows `TARELGO_AUDIT_MAX_MB`
  (default 100 MB instead of 20) and `keep_rotations` defaults to 0
  (never delete). Set values explicitly if you relied on the old ones.

### Tests

- `tests/` in this repo: standalone suites that need no kernel —
  `test_email_link_code.py`, `test_webhook_hub_hmac.py`,
  `test_audit_rotation.py`, `test_fail_closed_scan.py`; run
  `make test` (or `bash tests/run_all.sh`), expect ALL SUITES GREEN.

## [1.0.0 — 1.2.x]

Historic plugin versions are documented in the main repo changelog and
in each plugin's README. This file starts tracking the pack as a whole
from 1.3.1-security1.
