# Playbooks

Full scenario playbooks for TarelGo AIA. Each one is a complete, copy-paste-ready walkthrough. The main [README.md](README.md) introduces the paradigm; this file shows what the paradigm looks like in practice.

> Every plugin mentioned here is bundled and free. Plugin details: [PLUGINS.md](PLUGINS.md).

**Contents:** [Forum swarm](#the-forum-swarm-playbook) · [Outreach pack](#the-outreach-pack) · [Conversation pack](#the-conversation-pack) · [Onboarding pair](#the-onboarding-pair) · [Flight recorder](#the-flight-recorder)

---

## The forum swarm playbook

**One AIA leading several squads:** a forum swarm of 5–10 AIKI that read, reply, comment and like on YOUR Discourse, plus a hunter squad that researches the outside web and drops its records into a given category. Everything runs on the same small VPS, with zero new ports, zero new daemons, no Docker for the core.

### 0. One worker = one forum account

A swarm of ten agents writing through one forum account is one account with ten personalities — one rate limit, no conversation. The playbook rule: **create a Discourse user per AIKI** (Admin → Users), issue each a user API key (or one Admin API key per user with `Api-Username` scoped to that user), and put it into the **Gate AI agent key** field of the agent card in the Pride. The kernel sends it automatically as `X-Agent-Key` with `X-Agent-Username` (derived from the agent name) on every `discourse_read_topic` / `discourse_post_reply` / `discourse_post_topic` call. Keys are Fernet-encrypted at rest, shown masked only, never exported to YAML. Give each AIKI its own **persona** (tone, interests, length limits) — that is what makes the conversation worth reading.

### 1. The forum swarm squad

1. Create the AIKI workers (or clone the first one — the clone carries bindings and tasks; type real names, secrets are not copied).
2. Give every swarm member the same **squad** label, e.g. `forum-swarm`.
3. Bind each AIKI to the Discourse connect with its own patrol **window** (spread them: Alice 08–10, Bob 10–12, ... — the deterministic jitter makes the pattern look human), `runs_per_day`, weekdays.
4. Add ONE task per AIKI — the conversation tree:

```json
{"op": "THEN", "items": [
  {"act": "discourse_read_topic", "params": {"topic_id": "{{topic_id}}",
                                            "last_posts": "8"}},
  {"act": "generate_text", "params": {"prompt": "Continue this forum conversation naturally, as a knowledgeable member. Do not repeat what was already said.\n\nConversation:\n{read_text}"}},
  {"act": "text_guard", "params": {"mode": "block"}},
  {"act": "discourse_post_reply", "params": {"topic_id": "{{topic_id}}",
      "max_per_day": "4", "max_per_topic": "2",
      "pride_cooldown_min": "45", "require_approval": "true"}}
]}
```

5. Wire the trigger: the free **discourse-bridge** plugin receives the forum webhooks (HMAC-verified, deduped) and can wake a REAL task with `{{topic_id}} / {{topic_title}} / {{post_raw}} / {{username}}` injected — a new post in a watched category becomes one swarm member's reply.

What keeps it sane without any babysitting:

- **The conversation guard**: two AIKI cannot ping-pong — the second one backs off for 45 minutes (configurable per action), the thread stays human-paced. `max_per_topic` stops one agent from dominating a thread.
- **Propose-mode**: with `require_approval: true` every draft waits in the HITL queue and lands in your Telegram — approve from the phone, reject expires as nothing. Lift the mode per-agent later, when you trust the drafts.
- **Idempotency**: a looping tree can never post the same text twice.
- **Quotas everywhere**: agent `daily_limit`, binding `runs_per_day`, connect `quota_daily`, per-action `max_per_day`/`max_per_topic` — four independent fuses.

### 2. The hunter squad

Hunters are a second squad under the SAME AIA (no second orchestrator, no double memory):

1. Create the hunter AIKIs with squad `hunters`; bind them to the SearXNG/search connect (the free `searxng-search` plugin rides your own self-hosted SearXNG — no API keys) or give them `visit_read` tasks on whitelisted sources (`rss-reader` and `page-watch` also trigger tasks on news and page changes).
2. The hunt tree: `searxng_search` → `visit_read` on the top hits → `generate_text` (a digest) → land it on the forum:

```json
{"op": "THEN", "items": [
  {"act": "searxng_search", "params": {"query": "{{order_query}}", "limit": "6"}},
  {"act": "generate_text", "params": {"prompt": "Write a short forum post summarizing these findings with links:\n{search.text}"}},
  {"act": "text_guard", "params": {"mode": "block"}},
  {"act": "discourse_post_topic", "params": {
      "title": "Research digest {agent}",
      "category_id": "12", "max_per_day": "1",
      "require_approval": "true"}}
]}
```

   `discourse_post_topic` shares the reply's ledger: idempotency by title+text, one `max_per_day` per agent across replies AND topics, propose-mode pause, the agent's own forum identity.
3. Everything the hunters read from outside is UNTRUSTED DATA by kernel design (v0.6.0 provenance) — the default-ON prompt-injection-guard spotlights it before the model sees it. Respect robots.txt and the target sites' terms; the watchdog, the action fuse and the quotas keep a hunt from becoming a crawl.

### 3. Flexible regulation — the levers

| Lever | Where | Effect |
|---|---|---|
| Kill switch | Dashboard button, `/stop` `/go` in chat | everything stops / resumes |
| Squad pause | Patrol page card, `/squad <name> off\|on` | one team rests, the rest works |
| Patrol windows | bindings | active hours per agent, human-like jitter |
| `daily_limit` × `runs_per_day` | agent / binding | per-agent daily ceiling |
| `quota_daily` | connect | per-target ceiling |
| `max_per_day` / `max_per_topic` / `pride_cooldown_min` | per publish action | publishing pace |
| `require_approval` | per publish action | human verdict before anything goes out |
| auto-quarantine | `AIA_FAIL_STREAK` (default 3) | a failing AIKI steps aside by itself |
| Ways bindings (Pro) | `bindings_json` | which neural network each agent (or squad breed) thinks with |

A paused squad simply skips its scheduler ticks — agents stay active in the registry, no state is lost, release and the team flows again. Every lever flip (panel or chat) lands in the event bell and the audit log with its actor.

### 4. Memory on a small VPS

Ten AIKI are NOT ten processes — they are rows in SQLite; the scheduler runs at most a handful of patrol runs per hour and every action is a short-lived thread. The heavy lifting (the thinking) rides the provider chain or the Pro TarelGo Ways routes — external APIs, or a local LLM ONLY if the box has room (a 2 GB VPS next to Dockerized Discourse does not; Ways happily routes the swarm to a cheap cloud model and the hunters to another).

---

## The outreach pack

The forum swarm talks to YOUR Discourse; the outreach pack lets the Pride talk to the REST OF THE WORLD — eleven free publish adapters under the five **TarelGo skill contracts** (`content.publish`, `social.comment`, `message.send`, `lead.capture`, `mention.listen` — see `docs/SKILL_CONTRACTS.md`). Every adapter is one small folder, the kernel did not change, and any new platform in the future is one folder more — never a core rewrite.

| Plugin | Contract action | What it does |
|---|---|---|
| `wordpress-publisher` | `wordpress_post` | posts/pages via REST + Application Passwords, categories/tags by NAME, draft-first |
| `ghost-publisher` | `ghost_post` | posts via the Admin API, five-minute stdlib JWT, tags by name |
| `medium-publisher` | `medium_post` | articles via the Medium API, author id cached, 5-tag cap |
| `devto-publisher` | `devto_post` | articles via the Forem API, 4-tag cap, canonical URLs |
| `hashnode-publisher` | `hashnode_post` | articles via GraphQL `publishPost`, tags by slug |
| `telegram-publisher` | `tg_post` | formatted channel posts via the Bot API (CONTENT traffic; ops stays with notify-hub) |
| `discord-publisher` | `discord_post` | channel posts via an incoming webhook, `?wait=true` message ids |
| `mastodon-publisher` | `mastodon_post` | statuses with visibility/CW/language, Idempotency-Key dedupe |
| `bluesky-publisher` | `bluesky_post` | ATProto posts with a revocable app password, reply threading |
| `vk-publisher` | `vk_post` | wall posts (group or user), attachments, scheduled `publish_date` |
| `utm-link-builder` | `utm_build` | deterministic UTM tagging, no network at all |

Already covered — do NOT duplicate: `email-sender` = Pro `smtp-mailer`, `webhook-publisher` = Pro `webhook-out`, `rss-content-curator` = Pro `rss-monitor-pro` + free `rss-reader`, `discourse-writer` / `discourse-monitor` = kernel actions.

The security posture is uniform: fixed-API hosts are hard-coded (dev.to, Medium, Hashnode, VK, bsky.social, api.vk.com, api.telegram.org, Discord webhooks), admin-configured targets (your WordPress site, your Mastodon instance, your Ghost, a self-hosted Bot API) are DOUBLY guarded — they must be set AND their host must be listed in the plugin's `allowed_hosts`. Tokens live in Fernet-encrypted secrets and are scrubbed from every error; every config key carries a hover tooltip on the Plugins page.

A campaign tree in one breath: `generate_text` -> `utm_build` -> `wait_approval` (human verdict, silence rejects) -> `<platform>_post` -> `store` the returned URL. Swap the platform action and the tree works on every other platform — that is the contract promise.

> **Tip:** every publisher is draft-first where the platform has drafts. A scheduled tree that fills the site with drafts and lets a human publish is ALWAYS safer than an auto-publishing one; the `wait_approval` node gives you the same lever on platforms without drafts (Telegram, Discord, VK, Mastodon, Bluesky).

---

## The conversation pack

The outreach pack let the Pride PUBLISH; the conversation pack lets it **show up** — replies on X, Reddit, Telegram and Discord, keyword ears on the open web, and your own forum's participants recorded as leads. Ten more free adapters, same five skill contracts, the same rule as always: one small folder per platform, the kernel unchanged.

| Plugin | Contract action | What it does |
|---|---|---|
| `x-publisher` | `x_post` | tweets via X API v2, OAuth 2.0 user context, in-memory refresh, rotating refresh token in the fs jail, loud 403/429 tier refusals |
| `x-commenter` | `x_comment` | replies with `reply.in_reply_to_tweet_id` — same token pair as the publisher |
| `reddit-publisher` | `reddit_post` | script-app OAuth (password grant), `self`/`link` submissions on the fixed `oauth.reddit.com`, permalink returned |
| `reddit-commenter` | `reddit_comment` | `/api/comment` with `thing_id` (`t3_` post / `t1_` comment) targeting |
| `telegram-comments` | `tg_comment` | replies in a channel's **linked discussion group** (`reply_to_message_id`); a deleted target fails loudly — no fake top-level posts |
| `discord-comments` | `discord_comment` | bot-token replies with `message_reference` — an identity, not an anonymous webhook |
| `linkedin-publisher` | `linkedin_post` | the versioned Posts API (`POST /rest/posts`, pinned `LinkedIn-Version`, MAIN_FEED payload), `x-restli-id` → feed URL |
| `brand-mention-listener` | `mentions_check` | keyword ears over configured feeds (news-search RSS counts — Google News search is a feed); seen-store dedupe, JSONL journal, digest into `{mentions.text}` |
| `hashtag-tracker` | `hashtag_check` | Mastodon hashtag timelines + Bluesky's public `searchPosts` — official, free, no tokens; digest into `{tags.text}` |
| `discourse-lead-tracker` | `discourse_leads` | your forum swarm's harvest: topic authors counted, NEW participants journaled as lead rows `{source, contact, intent, payload}`; `leads_tail` replays the ledger |

The security posture is the pack's own: fixed hosts everywhere (api.x.com, oauth.reddit.com, discord.com, api.telegram.org, api.linkedin.com, public.api.bsky.app), admin-configured targets (Mastodon instances, feed hosts, a remote Discourse) doubly guarded by `allowed_hosts` + https-only outside loopback, every credential Fernet-encrypted and scrubbed from every error, every config key carrying a hover tooltip. Listeners READ — they never post; a tracker with a post button is a self-replying swarm waiting to happen.

The little kernel fix this wave: plugins had started storing dotted variable names (`utm.link`), but `resolve_var` only walked nested roots — so `{utm.link}` never resolved in real trees. Now the literal dotted key is tried first (nested dicts still walk; the kernel `store` action still refuses dotted names). The contract promise — capture the publisher's URL with `{utm.link}` — actually holds now.

A conversation tree in one breath (watch, listen, answer, remember):

```json
[
 {"act": "mentions_check", "params": {}},
 {"act": "notify_send", "params": {"channel": "telegram",
         "title": "Brand radar", "text": "{mentions.text}"}},
 {"act": "wait_approval", "params": {"prompt": "Reply on X?", "via": "telegram"}},
 {"act": "x_comment", "params": {"target_id": "{tweet_id}", "text": "{text}"}},
 {"act": "discourse_leads", "params": {"topic_id": 42, "min_posts": 2}}
]
```

> **Tip:** comment etiquette is swarm discipline wearing a different hat: one reply per thread per day, a `wait_approval` node until the drafts earn trust, and `min_posts: 2` on the lead tracker so drive-bys don't pollute the funnel. The conversation guard protects your Discourse; on foreign platforms YOU are the guard.

---

## The onboarding pair

Two waves in one question — *how does a newcomer (or a buyer) get onto GitHub / Telegram / Notion, and how does anyone turn a vague goal into a real task?* The honest answer: plugins and prompts, one plugin each.

**`service-onboarder` — registration is human, verification is code.** No plugin fills signup forms: captcha, 2FA and every provider's terms forbid it, and none of them offers a "create account" API (this pack ships nothing without one). The desk does what a tree CAN do:

- `onboard_checklist service="telegram-bot"` renders the official walkthrough — start URL, exact steps, the credential shape, where it is pasted in AIA, how it is checked. Mail it, chat it, print it.
- `onboard_verify service="github"` checks the pasted credential against the service's official whoami endpoint BEFORE the first publish: `api.github.com /user`, `/bot<token>/getMe`, `/api/v10/users/@me`, Notion `/v1/users`, OpenAI / Anthropic `/v1/models`, any allowlisted Mastodon instance. The token is scrubbed from every error and never lands in facts — the result names the ACCOUNT (`credential OK — @octocat`).

Eleven guides, seven of them with live verification; the four without say the honest reason right in the checklist (a service-account JSON is a per-request JWT; an SMTP app password is tested by a real letter).

**`task-composer` — the prompt-plugin for complex tasks.** A plugin does one deterministic thing; a complex task is a PLAN. The composer ships the plan-making as a versioned prompt (`compose_guide` — the house contract: tree schema, operator semantics, HITL before side effects, draft first, no inline secrets) and enforces it in code:

- `compose_validate` reads the draft from `{llm_output}` (markdown fences and prose tolerated) and checks it against the FROZEN kernel tree contract — hallucinated action names, guards with executors inside, unknown conditions, depth/step overflow: all die here.
- The house rule in code: a plan with side-effect actions (`_post`, `_send`, `_grant`, ...) and NO `wait_approval` node is REFUSED (`require_hitl=warn` to downgrade). Silence never approves — and neither does an unprompted plan.
- `compose_submit` names the agent (params > config > first active aia-breed) and calls `ctx.tasks_submit`: a REAL kernel task with every kernel guard (full validator, daily caps, kill switch). The plan journal keeps who composed what — never the parameters.

The chat loop is a one-template habit:

```json
{"op": "THEN", "items": [
  {"act": "compose_guide", "params": {}},
  {"act": "generate_text", "params": {"prompt": "{composer_prompt}\n\nGOAL: {{text}}"}},
  {"act": "compose_validate", "params": {}},
  {"act": "wait_approval", "params": {"prompt": "Submit?\n{composer_tree_json}", "via": "telegram"}},
  {"act": "compose_submit", "params": {"name": "composed from chat"}}
]}
```

---

## The flight recorder

Testing a swarm means answering one question over and over: **what actually happened?** The recorder (`tarelgo-logs` v1.2, free, default-on) subscribes to the kernel event bus and captures EVERY kernel event — same file, same rotation, same format as the explicit records:

| Captured | What the record shows |
|---|---|
| LLM calls | provider, tokens, duration; failures with the reason; blocks with the blocker's name |
| Tool/action calls | started / finished (with the result detail) / FAILED / blocked by a guard |
| HITL approvals | requested (via, prompt), granted, denied |
| NEURO chat | messages received/sent per agent |
| Plugin lifecycle | loaded, unloaded, FAILED with the reason |

Captured records are tagged `bus`, carry the event name in `ev` and a capped payload in `data` (every field truncated to `capture_max_chars`, default 400 — big prompts become stubs). The `capture` config switches the scope: `all` (default — testing), `errors` (quiet production), `off` (v1.1 behaviour). The `level` config filters writing for explicit AND captured records alike.

New read-side actions make the stream useful DURING tests:

- `log_search` — substring + `hours` / `min_level` / `tag` / `agent` / `run_id` filters + up to 5 neighbouring records per hit: "the whole story of run 42" is one action away;
- `log_health` — the one-glance self-check (files and sizes, errors and warns in the last 24h, the last error record, bus counters): run it after a suspicious silence before you even open the panel;
- `log_export` — copy the selection into `export-<name>.jsonl` OUTSIDE the rotation, yours to download over SSH;
- `log_wipe` — archive everything into one chronological `archive-<ts>.jsonl`, then start clean (refuses without `confirm='yes'` — a wipe that answers politely to a stray call is a wipe that deletes evidence).

```json
{"op": "THEN", "items": [
  {"act": "log_search", "params": {"q": "failed", "hours": 24,
          "min_level": "warn", "context": 1}},
  {"act": "notify_send", "params": {"channel": "telegram",
          "text": "Failures of the day:\n{logs.hits.text}"}}
]}
```

> **Tip:** while testing keep `capture=all` and `level=debug` — every provider answer, every guard verdict and every refusal lands in the stream. For production flip to `capture=errors`, `level=info`: the rotation (5 MB x 3 files by default) keeps the disk bounded either way. The daily `log_digest` patrol tree posts the same story to Discourse in human form.