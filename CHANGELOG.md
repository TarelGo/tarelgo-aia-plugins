# Changelog — TarelGo AIA Plugins (free pack)

All notable changes to the **free plugin pack** are documented here.
The main kernel changelog lives in
[TarelGo/tarelgo-aia](https://github.com/TarelGo/tarelgo-aia).
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [1.6.0-wave4] — 2026-12-31

The connector wave 4: five new opt-in platform connectors —
`youtube-connector`, `threads-connector`, `x-connector`,
`pinterest-connector`, `linkedin-connector` — plus two new
infrastructure plugins, `media-asset-hub` (signed public asset URLs
behind your nginx) and `account-warming` (human-shaped warm-up ladders
released through the scheduler). `connector-scheduler` 1.1.0 widens its
default working set to the five new platforms; `connector-guard` 1.1.0
adds the five pool probes, the extended failure vocabulary and
token-expiry horizons driven by the connectors' own pool cards. Kernel
untouched, plugin-only wave (87 plugins now).

### Added — youtube-connector 1.0.0

- **Official YouTube Data API v3** with the per-account direct/dolphin
  transport switch. Video bytes ride the BRIDGE (resumable upload init ->
  stream-fetch `video_url` -> single PUT to Location) — direct mode
  refuses with `VIDEO_UPLOAD_REQUIRES_BRIDGE` and the exact start
  command; thumbnails likewise (`THUMBNAIL_REQUIRES_BRIDGE`, official
  2 MB cap).
- **Local quota ledger** (project-day units, fs-jail): default 9500 under
  Google's 10000/project/day ceiling; costs follow Google's published
  table (videos.insert 1600, thumbnail 50, search 100, comment writes
  50, plain lists 1) — `QUOTA_BUDGET_EXCEEDED` refuses BEFORE the real
  quota burns; the ledger settles on the ACTUAL response.
- **Automatic token ladder**: Google access tokens live ~1 h — the
  fs-jail cache auto-refreshes from the refresh token and retries ONCE
  on `invalid_credentials`; `token_expires_at=` rides every pool card.
- 12 actions: `yt_publish_video` (with `is_shorts`), `yt_set_thumbnail`,
  `yt_read_channel`, `yt_read_videos` (uploads playlist; `query` runs
  `search.list` at its 100-unit cost), `yt_read_comments`,
  `yt_post_comment`, `yt_reply_comment`, `yt_set_moderation`,
  `yt_metrics`, `yt_refresh_token`, `yt_accounts`, `yt_events_tail`.
- **Honest PubSubHubbub webhooks**: PubSubHubbub delivers UNSIGNED ATOM
  feeds, so the trust anchor is the loopback bridge (it answers the GET
  `hub.challenge` handshake and forwards only verified topics with an
  `x-yt-bridge` header) + the kernel ingest key. Unsigned deliveries are
  refused at the door; accepted ones parse into canonical events
  (unknown never crashes), per-event tasks via `yt_tasks_json`, hourly
  cap + body-hash dedupe.
- **Bridge sidecar** (port 8082): proxy-aware googleapis calls, the
  resumable-upload seam, CDP page jobs with a youtube.com-only origin
  allowlist.

### Added — threads-connector 1.0.0

- **Meta Threads API** (graph.threads.net pinned — one host) with the
  same strict container flow as Instagram: create container -> poll
  `status_code` to `FINISHED` -> `threads_publish`; publishing early
  refuses locally (`CONTAINER_NOT_FINISHED`), stuck containers give
  `CONTAINER_TIMEOUT`.
- **th_quota reads the ACTUAL** `/me/threads_publishing_limit` response —
  no hardcoded quota claims; the local `th_daily_calls` guard (default
  2400) is a knob, and Meta's own throttles surface verbatim (writes
  refuse once — never a double-post retry).
- 11 actions: `th_publish` (text/image/video/carousel), `th_reply`,
  `th_read_profile`, `th_read_threads`, `th_read_replies`,
  `th_read_conversation`, `th_hide`, `th_quota`, `th_refresh_token`
  (short->long-lived exchange + proactive refresh before expiry),
  `th_accounts`, `th_events_tail`.
- **Fail-closed Meta-style webhooks**: `X-Hub-Signature-256` vs the
  account `app_secret` — no secret / bad signature refuses at the door
  and is audited; canonical AgentEvents; per-event tasks via
  `th_tasks_json`; hourly cap + dedupe.
- **Bridge sidecar** (port 8083): host-pinned proxy-aware calls,
  hub.challenge handshake, threads.net-only CDP jobs.

### Added — x-connector 1.0.0

- **X API v2 with OAuth 2.0 PKCE** user context: short-lived access
  tokens auto-refresh from the refresh token (fs-jail cache, one forced
  refresh+retry on 401, rotation persisted); `x_refresh_token` forces it.
- **Two engines for every social action, chosen per account**: `api`
  (official endpoints) or `dolphin` (CDP page jobs over x.com/twitter.com
  with honest `SELECTOR_NOT_FOUND` on a redesign). An API action without
  the right scope refuses `ACTION_SCOPE_MISSING`; a social action with
  neither engine refuses `ACTION_REQUIRES_DOLPHIN`. Media rides the
  bridge's chunked APPEND seam (`MEDIA_UPLOAD_REQUIRES_BRIDGE` in direct
  mode).
- **Tier honesty**: no invented official caps — `x_post_per_24h` /
  `x_monthly_posts` / `x_read_per_15m` are LOCAL knobs (defaults 50/450/
  60) with tips pointing at the developer portal; a 429 on a write
  refuses loudly with the rate-limit headers surfaced (`RATE_LIMITED_WRITE`,
  never retried).
- 16 actions, collision-free (`x_post` stays x-publisher's, `x_comment`
  stays x-commenter's): `x_publish`, `x_media_upload`, `x_reply`,
  `x_delete_post`, `x_like`, `x_unlike`, `x_retweet`, `x_unretweet`,
  `x_follow`, `x_unfollow`, `x_read_user`, `x_read_mentions`,
  `x_metrics`, `x_refresh_token`, `x_accounts`, `x_events_tail`.
- **Webhooks kept honest**: Account Activity API is enterprise-only — the
  ingest door verifies `X-Twitter-Webhooks-Signature` fail-closed and the
  bridge answers the CRC challenge; the README says plainly most users
  never enable it.
- **Bridge sidecar** (port 8084): host-locked API routes, https-only
  media fetches with SSRF refusal, chunked APPEND, CRC challenge,
  weighted 280-char pre-check (URLs 23, CJK 2).

### Added — pinterest-connector 1.0.0

- **Pinterest API v5** (api.pinterest.com pinned): pins, boards, pin
  analytics, account read; OAuth refresh_token grant with Basic client
  auth, auto-refresh ladder and `token_expires_at=` on every pool card.
- **NO ingest — honestly**: Pinterest has no general webhooks, so the
  manifest declares none.
- 10 actions: `pin_create` (image_url PULL both modes; jail images ride
  the bridge binary POST — direct refuses
  `IMAGE_SOURCE_REQUIRES_BRIDGE`), `pin_delete`, `pin_read`,
  `pin_board_create`, `pin_board_list`, `pin_board_pins`, `pin_analytics`
  (a denied analytics product surfaces `ACCESS_DENIED` verbatim),
  `pin_account_read`, `pin_refresh_token`, `pin_accounts`.
- Local guards `pin_per_hour` (30) / `pin_daily` (300) — configurable
  knobs, no invented official numbers.
- **Bridge sidecar** (port 8085): proxy-aware calls + binary image POST
  + pinterest.com-only CDP jobs.

### Added — linkedin-connector 1.0.0

- **LinkedIn versioned REST API** (`LinkedIn-Version` pinned via
  `li_version`): member AND **organization (B2B page)** posts, profile/
  posts/comments reads, comment, share statistics (a denied product
  surfaces `ACCESS_DENIED` — no fake zeros), post delete,
  `li_organizations` for administered pages.
- **Token lifecycle**: 60-day member tokens + 365-day refresh tokens;
  fs-jail cache auto-refreshes inside a 6 h margin, one forced
  refresh+retry on 401; `token_expires_at=` rides every pool card.
- Local guards `li_post_per_day` (25) / `li_comment_per_hour` (20) —
  tunable to the app's approved product; LinkedIn's own throttles surface
  verbatim, writes never auto-retry.
- 12 actions: `li_post`, `li_post_org`, `li_post_delete`,
  `li_organizations`, `li_read_profile`, `li_read_posts`,
  `li_read_comments`, `li_comment`, `li_metrics`, `li_refresh_token`,
  `li_accounts`, `li_events_tail`.
- **Fail-closed webhooks**: `X-LinkedIn-Signature` (HMAC-SHA256 of the
  raw body vs the account `app_secret`) — no secret / bad signature
  refuses; canonical AgentEvents; `li_tasks_json` per-event tasks; hourly
  cap + dedupe.
- **Bridge sidecar** (port 8086): proxy-aware calls +
  registerUpload/binary PUT image seam (direct refuses
  `IMAGE_UPLOAD_REQUIRES_BRIDGE`) + linkedin.com-only CDP jobs.

### Added — media-asset-hub 1.0.0

- **The asset registry for URL-based publishing**: every connector that
  pulls media from a URL gets one content-addressed library + SIGNED
  public URLs. `mh_register` (path inside the jail / base64 <= 8 MB /
  url_ref pointer-only — honestly marked `verified=false`), sha256
  dedupe with `use_count`, tags, kind/mime.
- **`mh_sign` mints `{mh.url}`**:
  `{mh_public_base}/{asset_id}/{token}/{exp}/{filename}` where token =
  urlsafe HMAC-SHA256 of `asset_id:exp` with the `mh_serve_secret` —
  expired/tampered/foreign-secret requests refuse 403 at BOTH ends.
- **`serve.py` sidecar** (stdlib http.server, no deps, port 8087): serves
  jail blobs behind your nginx (`location /media/` block in the README),
  no listing, no traversal, CSP sandbox on doc/svg/html, access log with
  the token elided. `mh_gc` prunes unreferenced blobs older than
  `mh_gc_days` under a `mh_max_store_mb` cap — signed promises are
  honored because liveness is arithmetic, not a registry.
- 8 actions: `mh_register`, `mh_sign`, `mh_list`, `mh_get`, `mh_tag`,
  `mh_forget`, `mh_gc`, `mh_stats`. Ships disabled, no network
  permission, stdlib-only.

### Added — account-warming 1.0.0

- **The slow, human-shaped ladder**: `warm_plans_json` plans
  (platform + days + per-day steps like `tt_like` 3, `tt_follow` 1, the
  occasional post) — validated on sight (platform known, action
  schedulable per the scheduler's working set, steps/day <= cap, params
  <= 8 KB); an unschedulable step is a REFUSAL
  (`WARM_ACTION_UNSCHEDULABLE`), never a silent skip.
- **dry-run is the DEFAULT**: `warm_tick` reports today's steps without
  submitting anything; flipping `warm_dry_run` to 0 is a LOUD, audited
  decision (`dry_run.disabled` audit line) — then every step becomes a
  REAL `sched_enqueue` kernel task, so the scheduler paces it, the
  connectors execute it, the guard watches it.
- **Safety rails**: one active enrollment per platform+account
  (`WARM_ALREADY_ACTIVE`), daily step cap (12), guard storms auto-pause
  the platform's enrollments (reason `guard_storm`), scheduler failure
  bursts pause them too (>= 3 failed releases/1 h, reason
  `sched_failures`), posting steps default to HITL — silence never
  approves; plan snapshots cannot be reshaped by later config edits;
  paused enrollments keep their reason.
- 7 actions: `warm_plans`, `warm_apply`, `warm_tick`, `warm_status`,
  `warm_pause`, `warm_resume`, `warm_stop`. Ships disabled, no network,
  no secrets, stdlib-only.

### Changed — connector-scheduler 1.1.0

- The default working set grows by the five wave-4 platforms:
  `youtube` (`yt_publish_video`, `yt_reply_comment`, `yt_post_comment`,
  `yt_set_moderation`), `threads` (`th_publish`, `th_reply`, `th_hide`),
  `x` (`x_publish`, `x_reply`, `x_like`, `x_unlike`, `x_retweet`,
  `x_unretweet`, `x_follow`, `x_unfollow`, `x_delete_post`),
  `pinterest` (`pin_create`, `pin_delete`), `linkedin` (`li_post`,
  `li_post_org`, `li_comment`, `li_post_delete`). `sched_allow_actions`
  still widens or narrows; the whole wave-4 fleet is schedulable out of
  the box.

### Changed — connector-guard 1.1.0

- **Five new probes**: `yt_accounts`, `th_accounts`, `x_accounts`,
  `pin_accounts`, `li_accounts` join the pool-sweep map; the failure
  vocabulary covers the new connectors' `refused` and webhook `rejected`
  events; the bridge example lists ports 8078-8086.
- **Token-expiry horizons**: the wave-4 connectors publish
  `token_expires_at=` in every pool card; the guard parses the marker on
  every sweep and fires a `token_expiry` alert (same cooldown + mute
  doors) once the token is inside `guard_expiry_warn_days` (default 7,
  0 = off) — already-expired markers surface as `EXPIRED`.

## [1.5.0-guardsched] — 2026-12-31

The connector wave 3: two new opt-in **infrastructure** plugins for the
connector family — `connector-guard` (the fleet watchdog) and
`connector-scheduler` (the anti-burst posting queue). Both are
stdlib-only, ship disabled, store no tokens, and ride the sanctioned
kernel primitives (`tasks_submit` / `tasks_status` / approvals / event
bus) instead of pretending a plugin-to-plugin action call exists. Kernel
untouched, plugin-only wave (80 plugins now).

### Added — connector-guard 1.0.0

- **Passive storm detection (always on, zero cost)**: subscribes to the
  whole fleet's failure vocabulary — `custom.{facebook,instagram,tiktok,
  reels}.refused`, every webhook `rejected_*` event and the kernel's
  `plugin.failed` — and counts them per connector in a bounded sliding
  window. `guard_refusal_storm` (default 10) inside
  `guard_storm_window_min` (default 60) raises a storm alert; refusals
  and webhook rejects count into separate alert keys.
- **Loopback bridge probes**: optional GET health checks of the local
  bridge sidecars via `guard_bridges_json` (ports 8078–8081 for
  fb/ig/tt/reels). Non-loopback URLs are refused at load, not probed —
  the watchdog cannot be aimed at an external host even by editing its
  config.
- **Budgeted pool sweeps as REAL kernel tasks**: one single-action tree
  per known connector (`fb_accounts`, `ig_accounts`, `tt_accounts`,
  `reels_accounts`, `dolphin_status`) submitted through
  `ctx.tasks_submit`, collected asynchronously through
  `ctx.tasks_status`. Daily submission budget
  (`guard_probe_daily_budget`, default 30) stays under the kernel's
  `AIA_PLUGIN_TASKS_PER_DAY` (default 50); one in-flight probe per
  connector; runs may also be kicked on demand (`guard_check` with
  `probe_pool: true`).
- **Alerts through three doors**: the event bus
  (`custom.connector.guard.alert` / `.storm`, always), notify-hub (a
  kernel task whose tree ends in `notify_send`, when
  `guard_alert_channel` names a channel — Telegram / Discord / SMTP /
  Discourse DM), and the append-only `audit.jsonl` (always).
- **Anti-noise machinery**: stable alert keys with a per-key cooldown
  (`guard_alert_cooldown_min`, default 60) and a per-connector MUTE
  (`guard_mute`, minutes 0 = unmute, `all` supported) for fixing
  windows — muted connectors keep counting events, alerts stay quiet.
- **The health card**: `guard_overview` / `guard_check` /
  `guard_watch` (the Patrol tick) return a per-connector matrix —
  health `ok` / `quiet` / `watch` / `storm` / `degraded` / `down`,
  event counters, sweep and bridge status, probe budget, warnings —
  into `{guard}`; `guard_history` tails the audit journal.
- The agent for kernel tasks is picked from the pride roster (first
  active AIKI) or pinned by `guard_agent_id`; the whole state survives
  reloads (`state.json` in the fs jail).

### Added — connector-scheduler 1.0.0

- **The anti-burst posting queue**: `sched_enqueue` stores a posting
  intent `{platform, action, params, account?, run_at?, priority?,
  group?, require_approval?, max_attempts?, dedupe_key?}`; a heartbeat
  `sched_tick` (Patrol trail, or the optional `sched_auto_tick` worker,
  OFF by default) releases due jobs through the pacing ladder.
- **The pacing ladder at RELEASE time** (the first rule that says wait
  defers loudly with the reason on `custom.connector.sched.deferred`):
  quiet hours (`sched_quiet_hours`, overnight windows work), platform
  hourly cap (`sched_hourly_cap`, default 6/h), per-account daily cap
  (`sched_daily_cap`, default 24/day, defers to tomorrow 00:05 local),
  per-account minimum gap (`sched_min_gap_sec`, default 900 s), plus
  random jitter (`sched_jitter_sec`, default 45) so releases never look
  machine-precise.
- **Every release is a REAL kernel task** (`{"act": "<connector
  action>", "params": {...}}` via `ctx.tasks_submit`): the kernel
  validates the tree, enforces the kill switch and quotas, and journals
  the full run. A kernel refusal (daily task cap, kill switch, inactive
  agent) defers the job loudly — nothing is lost, nothing double-posts.
- **Double-post dedupe**: the (platform | account | action | params |
  dedupe_key) fingerprint refuses an identical PENDING enqueue, skips
  quietly an identical COMPLETED one inside `sched_dedupe_hours`
  (default 24), and frees on cancel/failed; a different `dedupe_key`
  bypasses on purpose.
- **Optional per-job HITL** (`require_approval: true`): the approval is
  requested when the job becomes DUE (approvals have a TTL — asking at
  enqueue would burn it), approved verdicts release the job, rejected
  or expired (silence) cancel it — silence never approves. `sched_cancel`
  resolves a waiting approval as REJECTED (`by=connector-scheduler:cancel`).
- **Retries with backoff** (`sched_max_attempts`, default 3;
  `sched_retry_backoff_sec`, default 300, growing with the attempt +
  jitter) then an honest `failed`; queue cap (`sched_queue_max`,
  default 500) refuses loudly; finished rows prune after
  `sched_keep_days` (default 14).
- **The default working set is the connectors' WRITE actions** (fb_post,
  ig_publish, tt_publish_video/photo, reels_publish, dolphin_start/stop/
  profile_create, replies/DMs/comments/likes); `sched_allow_actions`
  widens or narrows it, `*` allows any action name (the kernel still
  validates every tree at release).
- Human-friendly `run_at`: empty (as soon as pacing allows), `+30m` /
  `+2h` / `+1d`, `18:45`, `2027-01-05 09:30`, or a raw epoch.
- `sched_queue` / `sched_stats` / `sched_cancel {id|group}` close the
  loop; the queue is SQLite (WAL) in the fs jail — the notify-hub
  pattern — and every state change lands in `audit.jsonl` stamped
  `tarelgo:connector-scheduler:v1`.

### Tests

- New `tests/test_connector_wave3.py` (133 standalone checks): storm
  detection + cooldown + mute, loopback-only bridge probing, budgeted
  pool sweeps with async finalize, notify routing, the scheduler's
  enqueue validation, dedupe semantics, the full pacing ladder, kernel
  task releases and refusals, retry ladders, per-job HITL, cancel by
  id/group, auto-tick start/stop.
- `tests/run_all.sh`: 13 suites in the battery (was 12);
  `tests/fake_ctx.py` gained kernel-shaped `tasks_status`, a run-results
  map and `pride_list` (additive; every existing suite stays green).

### Repository

- `README.md` (wave-3 section + battery description + changelog line +
  roadmap rotation), `PLUGINS.md` (catalog 78 → 80), `Makefile` (help
  text), `SHA256SUMS.txt` (regenerated),
  `PUSH-TO-PLUGINS-REPO-WAVE3.md` (the push walk for this wave).

## [1.4.0-igtkreels] — 2026-12-31

The connector wave 2: three new opt-in connectors — `instagram-connector`,
`tiktok-connector`, `reels-connector` — plus `dolphin-connector` 1.1.0
(namespaced bindings + `AUTOMATION_NOT_ALLOWED`), composed into one
ecosystem per the TZs: every connector has a per-account direct/dolphin
transport switch, a local bridge sidecar, fail-closed webhook
verification and the canonical AgentEvent schema. Kernel untouched,
plugin-only wave (78 plugins now).

### Added — instagram-connector 1.0.0

- **Official Instagram APIs** with a per-account `login_path`:
  Instagram Login (`graph.instagram.com` + `api.instagram.com`) or
  Facebook Login (`graph.facebook.com`). Hosts are FIXED per account —
  a prompt-injected tree cannot aim tokens anywhere else.
- **TZ validation rules**: a personal account NEVER runs direct
  (`PERSONAL_ACCOUNT_REQUIRES_DOLPHIN`, no policy override); the
  direct-mode pool rule (`direct_accounts_limit`, default 1, +
  `refuse`/`warn` policy); dolphin without a profile fails loud;
  a dead bridge returns `DOLPHIN_UNAVAILABLE` + the exact start command.
- **The strict container flow** for every publish (photo / video / reel /
  story / carousel): create container -> poll `status_code` until
  `FINISHED` -> `media_publish`. Polling makes the classic error 9007
  impossible; quota refusals map to `PUBLISH_LIMIT_24H` (subcode
  2207042) / `PUBLISH_LIMIT_50` (subcode 51); rejected containers give
  `CONTAINER_FAILED`, stuck ones `CONTAINER_TIMEOUT`.
- **Local rate guards** (fs-jail buckets): daily call budget per account
  (default 4800 — the official ceiling), discovery capped 200/h, DMs
  paced 2/s, and the official **30-unique-hashtags-per-rolling-7-days**
  window (`HASHTAG_WINDOW_LIMIT` refuses the 31st NEW tag; repeats are
  free). Graph throttle codes back off exponentially on READS; WRITES
  refuse loudly on the first hit (never a double-post retry).
- **Token lifecycle**: `ig_refresh_token` mints a long-lived token
  (60 days) and caches it in the fs jail; the cache wins over the secret
  until it expires.
- **Fail-closed webhooks** on the ingest door: `X-Hub-Signature-256`
  verified against the account `app_secret` (missing secret / bad
  signature -> refused + audited); canonical AgentEvent
  (`comment.created/updated/removed`, `mention.created`,
  `live_comment.created`, `story.insight`, `message.received/echo/
  reaction/postback/seen`, unknown never crashes); per-event task
  triggering via `ig_tasks_json`; hourly cap + body-hash dedupe.
- **Bridge sidecar** (`bridge/`, port 8079): proxy-aware Graph calls
  (host follows the login path), the `hub.challenge` GET handshake,
  CDP page jobs with an instagram.com-only origin allowlist.

### Added — tiktok-connector 1.0.0

- **Content Posting API** (open.tiktokapis.com, fixed host): video
  (`/v2/post/publish/video/init/`, PULL_FROM_URL) and photo
  (`/v2/post/publish/content/init/`, DIRECT_POST, <= 35 images),
  status fetch with the official fail_reason surfacing
  (`spam_risk_too_many_posts` = the ~15 posts/24h ceiling).
- **TZ rule enforced**: likes / follows / comment replies have NO
  official API endpoints — direct mode refuses them with
  `ACTION_REQUIRES_DOLPHIN`; dolphin mode runs them as CDP page jobs
  over tiktok.com from the account's own Dolphin Anty profile
  (data-e2e anchors; a redesign returns an honest `SELECTOR_NOT_FOUND`).
- **Unaudited apps are loud**: without `app_audited` every direct post
  is FORCED to privacy `SELF_ONLY` with a WARNING in the result, the
  journal and the event bell.
- **Automatic token lifecycle** (TZ requirement): the 24h access token
  refreshes automatically from the 365-day refresh token (fs-jail
  cache + one forced refresh+retry on invalid-token errors);
  `tt_refresh_token` forces it on demand.
- **Local per-class rate guards**: publish-init 6/min, reads 20/min,
  status polls 30/min per access token — refused locally with
  `RATE_BUDGET_EXCEEDED` before TikTok refuses for real.
- **Fail-closed webhooks**: `TikTok-Signature` verified per the docs
  (`t=<ts>,s=` + HMAC-SHA256(client_secret, "<ts>.<body>")) with a
  replay window (`webhook_max_age_s`); `validation` events refused at
  the door (the bridge answers the callback challenge); canonical
  AgentEvent (`post.published`, `post.failed`, `comment.*`,
  `reaction.*`, `follow.created`, unknown never crashes); at-least-once
  dedupe; per-event task triggering.
- **Bridge sidecar** (port 8080): proxy-aware API calls, binary
  FILE_UPLOAD chunk PUTs (host-verified `open-upload.tiktokapis.com`,
  one chunk <= 64 MB), tiktok.com-only CDP jobs, and the webhook door
  that answers the validation challenge in place.

### Added — reels-connector 1.0.0

- **Focused Reels work** per the TZ: `reels_publish` (the strict 3-step
  container flow — create -> poll -> publish; skipping the poll is the
  documented top cause of error 9007, so this connector ALWAYS polls),
  `reels_publishing_limit` reading the **ACTUAL** content_publishing_
  limit response (no hardcoded 100/50), quota codes 2207042 -> 
  `PUBLISH_LIMIT_24H` and subcode 51 -> `PUBLISH_LIMIT_50`.
- **Likes per the TZ**: `/{media-id}/likes` + `/{comment-id}/likes` for
  Reels, feed posts and carousels — ONLY via the Instagram API with
  Facebook Login; anything else returns
  `LIKES_REQUIRE_FACEBOOK_LOGIN`, never a fake result.
- Comments (read/reply/hide/delete), Reel insights (plays, likes,
  comments, saved, shares, total_interactions), client-side REELS
  filtering for `reels_read_reels`, long-lived token refresh (60 days).
- **Fail-closed webhooks** on `media`/`comments`/`mentions`: a media
  event counts as `reels.published` only when the payload really says
  REELS; everything else is journaled as unknown without crashing.
- **Bridge sidecar** (port 8081): same seam as instagram (host follows
  the login path, default facebook_login).

### Changed — dolphin-connector 1.1.0

- **NAMESPACED 1:1 bindings** (the TZ additions for Instagram and the
  other connectors): `dolphin_ensure_account_profile` takes a
  `namespace` (facebook / instagram / tiktok / reels / ...) so pools
  never collide on the same account id; the empty namespace keeps the
  pre-1.1 flat keys, so existing Facebook bindings survive the upgrade.
- **`dolphin_bindings`** (list, optionally per namespace) and
  **`dolphin_unbind`** (release a binding without touching the profile)
  + the `custom.dolphin.binding_removed` event.
- **`AUTOMATION_NOT_ALLOWED`** as a distinct structured code: a 403 on
  an automation start (Anty plan without API automation) is no longer
  a generic `ATTACH_FAILED` — trees can branch on the plan refusal.
- Port + wsEndpoint continue to come from the start response only —
  every automation start mints a NEW RANDOM port and nothing is
  hardcoded.

## [1.3.3-fbdolphin] — 2026-12-31

The connector wave: two new opt-in plugins, `facebook-connector` and
`dolphin-connector` — Facebook content operations and Dolphin Anty
browser-profile automation, composed per TZ into one ecosystem (the
facebook plugin switches transports per account; the dolphin plugin
manages profiles and hands CDP endpoints to any consumer). Kernel
untouched, plugin-only wave.

### Added — facebook-connector 1.0.0

- **Graph API v27.0** (current per Meta's changelog, Oct 2026; pinned by
  the `api_version` config, host FIXED to `graph.facebook.com` /
  `upload.facebook.com`).
- **Per-account transport switch** (`connection_mode` in the
  `fb_accounts_json` secret — never global): `direct` (plain HTTPS via
  ctx.http) and `dolphin` (the SAME operations proxied through the
  account's Dolphin Anty profile by the local bridge sidecar — IP
  consistency with the browsing profile; no proxy data is stored in the
  plugin, the bridge resolves it from Anty at call time).
- **The direct-mode pool rule** (TZ validation): `direct_accounts_limit`
  (default 1) + `direct_mode_policy` (`refuse` fail-closed default /
  `warn` loud journal marks) — mass work without browser isolation is
  structurally prevented, the refusal message suggests the dolphin
  switch.
- **Fail-closed webhooks** on the API 1.4 ingest door:
  `X-Hub-Signature-256` verified against the account's `app_secret`;
  missing secret or bad signature → refused + audited
  (`custom.facebook.webhook.rejected_no_secret` /
  `custom.facebook.webhook.rejected_bad_hmac`); Meta retries refused
  deliveries. The one-time GET `hub.challenge` handshake is answered by
  the bridge sidecar (the kernel door is POST-only) — the
  whatsapp-adapter bridge pattern, applied.
- **Canonical AgentEvent parsing**: comments, posts, reactions, shares,
  mentions, Messenger messages → one schema (`comment.created`,
  `message.received`, ...); unknown fields/payloads become
  `type: "unknown"` and NEVER crash the door. Journal (fs jail) + event
  bus + `fb_events_tail`.
- **Per-event task triggering** via the `fb_tasks_json` secret:
  event-type → `{agent_id, task_name, tree}` with `{{event_json}}` /
  `{{event_type}}` / `{{event_text}}` / `{{event_actor}}` /
  `{{event_target}}` / `{{account_id}}` placeholders, submitted as REAL
  kernel tasks (the API 1.3 guards apply); a `"*"` catch-all is allowed.
- **Rate limits**: Graph throttle codes (4 / 17 / 32 / 613) detected from
  the error body; READS back off exponentially (1→2→4→8 s); WRITES refuse
  loudly on the first hit — a blind publish retry would double-post, so
  it never retries.
- **Bridge sidecar** (`plugins/facebook-connector/bridge/`,
  `requirements-bridge.txt`): `GET /webhook/facebook` handshake + `POST`
  forward to the ingest door, `POST /graph` proxy-aware Graph calls
  (httpx, proxy resolved per profile from Anty), `POST /page` CDP page
  jobs over a running Dolphin profile (Playwright `connect_over_cdp`,
  facebook.com-only origin allowlist, no browser download needed),
  optional `X-Bridge-Token` shared secret.
- Actions: `fb_post` (text/link/photo-by-URL), `fb_read_feed`,
  `fb_read_comments`, `fb_reply`, `fb_send_message` (Messenger),
  `fb_metrics` (insights), `fb_accounts` (pool status, tokens never
  shown), `fb_events_tail`.
- Tokens scrubbed from every error/log/journal line; the whole pool is
  one Fernet-encrypted secret.

### Added — dolphin-connector 1.0.0

- **Dolphin Anty Local API** client over ctx.http, loopback-only
  allowlist (`127.0.0.1` / `localhost`): profile list (both documented
  response shapes), create (platform/proxy/timezone/locale/useragent +
  `extra_json` passthrough so any documented Anty field stays reachable),
  start WITH AUTOMATION (`automation=1`, optional `headless`), stop
  (documented GET + defensive POST retry on 405), delete.
- **`dolphin_attach` = `attach_browser(profile_id)`**: returns
  `{port, ws_endpoint, cdp_http, cdp_ws}` — Anty's `wsEndpoint` PATH
  composed into a full `ws://127.0.0.1:{port}{path}`; the hand-off point
  for Playwright/Patchright (`cdp_http`), Selenium (Anty's patched
  driver), Puppeteer (`cdp_ws`). No page driving inside the kernel —
  stdlib-only by design.
- **`dolphin_ensure_account_profile` = `ensure_profile_for_account`**:
  the idempotent 1:1 account→profile binding (fs jail `bindings.json`),
  creating a dedicated `aia-<account_id>` profile when missing; delete
  unbinds.
- **The documented auth ladder**: raw Bearer token → on 401 the
  documented `POST /v1.0/auth/login-with-token` exchange → JWT cached in
  memory + fs jail → second 401 is a loud `AUTH_FAILED`.
- **Structured error codes**: `BAD_CONFIG`, `DOLPHIN_UNAVAILABLE` (with
  the "start and authorize the Anty app" hint), `AUTH_FAILED`,
  `PROFILE_NOT_FOUND`, `PROFILE_ALREADY_RUNNING` (409 with the
  stop-first hint), `ATTACH_FAILED`, `CREATE_FAILED`, `DELETE_FAILED`,
  `API_ERROR`.
- Proxy credentials whitelisted OUT of every output (list output is a
  safe-field whitelist, not a redaction pass); journal + declared
  `custom.dolphin.*` events for created/started/stopped/refused.

### Tests

- New suite `tests/test_fb_dolphin_connectors.py` (78 checks, standalone):
  manifest contract, account pool, direct-mode rule, transport selection,
  rate-limit behavior, webhook HMAC fail-closed, AgentEvent canon, task
  triggering, the Dolphin auth ladder, structured errors, idempotent
  bindings, bridge pure helpers (importable WITHOUT fastapi installed).
- Battery runner updated: **11 suites**, 500+ checks, ALL GREEN.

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

## [1.3.1-p2] — 2026-12-20

The composition wave: five new opt-in plugins plus two pack-hygiene
fixes found by the new cross-plugin contract suite. Kernel untouched —
plugin-only release, version stays 1.3.1 (kernel-touching work will
carry the `*.*.*2+` mask, i.e. 1.3.12, per the release policy).

### Added

- **slack-adapter v1.0.0** — Slack joins the HITL transport family
  (discord-approval / telegram-approval / email-link siblings):
  `slack_send`, `slack_hitl` (Block Kit Approve/Reject cards resolved
  in place via `chat.update`) and `slack_chat_read`. Verdicts are
  attributed `tarelgo:slack:<user_id>` and honored ONLY from the HITL
  channel and ONLY from the admin member allowlist (empty = nobody,
  fail-closed). Two modes: **socket** (Socket Mode via slack_sdk,
  long-lived websocket, zero open ports) and **webhook** (localhost-only
  interactive receiver behind nginx). Slack request signing is verified
  fail-closed: missing signing secret → 401 + audit, wrong signature →
  401 + audit, replayed timestamp → 403. A `chat.update` timeout can
  never lose a verdict — the verdict row is fixed in state FIRST, the
  stale card is repaired by the poller. Secrets in the Fernet store,
  masked in every log.
- **broadcast v1.0.0** — one draft, every publisher, ONE HITL verdict:
  `broadcast_plan` builds the per-platform draft map (280-char X fit,
  tags for Dev.to/Hashnode, CW for Mastodon, markdown for
  Telegram/Discord) and shows it to the leader BEFORE anything ships;
  `broadcast_send` refuses without an approved plan (`require_approval`
  defaults to 1, fail-closed); partial refusals become `skip_platforms`.
  Per-platform idempotency ledger: a mid-send crash or retry never
  double-posts the next platform. The platform map is admin-overridable
  (`platforms_json`); guards compose BEFORE the plan — the composer
  never bypasses text-guard/DLP, they run as their own tree nodes.
- **feedback-loop v1.0.0** — closes the "published → what happened"
  loop: Level 1 — `utm_make` short links served by a localhost-only
  redirector behind the user's nginx (no new open ports), per-slug
  hourly click caps, optional HMAC link signing, `click_stats` back
  into tree variables; Level 2 — read-only `platform_stats` (Mastodon
  favourites/reblogs, Dev.to page views, Discord reactions, Telegram
  channel views) over a hard host allowlist
  (`api.telegram.org` / `dev.to` / `discord.com` / admin-configured
  Mastodon base). `feedback_digest` glues publication → clicks →
  replies into one `{feedback.text}` block; a dead metric source is
  marked DOWN in the digest instead of crashing the patrol.
- **oauth-token-manager v1.0.0** — the publishers' token housekeeper:
  `oauth_register` / `oauth_refresh` / `oauth_status` / `oauth_revoke`.
  The `after_tool_call` hook watches publisher failures — a 401
  triggers ONE debounced transparent refresh and the action detail
  tells the tree to retry. Grants: authorization_code (+PKCE),
  client_credentials, password (legacy only). Reuse detection:
  refreshing a revoked token revokes the whole token family
  (`custom.oauth.family_revoked`). Transport: stdlib urllib, https-only,
  redirects refused, private/loopback endpoints refused by default.
  Token values never leave the encrypted store and never land in logs.
- **eval-runner v1.0.0** — **Trial**, the eval harness (ships disabled,
  fs-only jail, API >=2.1): golden cases run through the REAL kernel
  trail runner — the same path as production. Five judges (exact /
  contains / regex / json_schema deterministic; `llm_judge` with pinned
  model and median-of-3 for borderline scores). Every run snapshots its
  config; `eval_compare` labels honestly — a changed prompt hash is
  `config_changed`, NOT a regression. Fail-closed: case inputs and
  rubrics pass the prompt-injection gate (poisoned input → ERROR,
  nothing executes), `side_effect` cases refuse live runs until dry-run
  is explicitly enabled, and dry-run itself enforces a strict action
  allowlist (generate_text/store/notify_admin). A separate daily eval
  budget (tokens + RUB) never touches the working agents' budgets;
  exhausted → cancelled, never hung. Case timeout → ERROR, run
  continues. Reports in MD + JSON; every run lands in the audit
  journal.
- **tests/test_p2_slack.py, test_p2_broadcast.py, test_p2_feedback.py,
  test_p2_oauth.py** — standalone P2 suites (192 checks total).
- **tests/test_p2_cross_plugins.py** — the cross-plugin contract suite
  (59 checks): every publisher action broadcast calls EXISTS in its
  manifest, the oauth hook matches the kernel payload contract,
  feedback-loop's hosts are allowlisted, eval-runner's dry-run
  allowlist is fail-closed, every emitted `custom.*` event is declared,
  manifest names match folders, and no two plugins in the pack share an
  action name.
- **tests/test_eval_runner.py** — the kernel-integration suite (77
  checks): auto-discovers a sibling tarelgo-aia checkout (or
  `$AIA_KERNEL_ROOT`), runs the real discovery → enable → trail-runner
  path; without a kernel nearby it SKIPS cleanly so the standalone
  battery stays green.

### Fixed — pack hygiene (found by the cross-plugin suite)

- **tarelgo-github v1.0.1**: `gh_search` renamed to `gh_code_search`.
  Both `github-bridge` and `tarelgo-github` declared `gh_search`; the
  kernel refuses the second registration
  (`action 'gh_search' is already registered by plugin ...`), so the
  two plugins could never be enabled together. Now they coexist; trees
  that called tarelgo-github's search rename the call once.
- **tarelgo-desk v1.0.1**: the three events the code emits
  (`custom.tarelgo.desk.book.changed`, `custom.tarelgo.desk.log.appended`,
  `custom.tarelgo.desk.handoff.saved`) are now DECLARED in the manifest.
  Under the API 2.0 event rule an undeclared `custom.*` emission is
  refused at runtime — the desk's events were silently dying.

### Tests

- `bash tests/run_all.sh` → 10 suites, 430+ checks, ALL GREEN
  (354 standalone + 77 kernel-integration).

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
