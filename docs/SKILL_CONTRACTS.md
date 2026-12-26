# TarelGo Skill Contracts v1

One idea, zero kernel changes: every outreach plugin is a **thin adapter**
under a shared *skill contract*, never a monolith. A contract is a
documented convention — a stable action-naming scheme plus a stable
parameter set — so a tree written against one platform can be re-pointed
at another platform by swapping a single action name, and a brand-new
service (Threads, Mastodon, a new forum) is one small folder instead of a
rewrite of the pride's logic.

The kernel does not know about contracts and never will: a contract lives
in docs, manifests and parameter names. That is exactly what makes it
safe to evolve.

---

## 1. The five contracts

| Contract | Action naming | Parameters (base) | Realized today by |
|---|---|---|---|
| `content.publish` | `<platform>_post` | `title`, `body`, `status`, `tags`, `canonical_url`, `slug`, `excerpt`, `image` | v0.9.0 Wave O pack: `wordpress_post`, `ghost_post`, `medium_post`, `devto_post`, `hashnode_post`, `vk_post`, `mastodon_post`, `bluesky_post`, `tg_post`, `discord_post`; v0.9.1 Wave O2: `x_post`, `reddit_post`, `linkedin_post` |
| `social.comment` | `<platform>_comment` | `target_id`, `text`, `in_reply_to` | v0.9.1 Wave O2 pack: `x_comment`, `reddit_comment` (`thing_id` targeting), `tg_comment` (discussion group), `discord_comment` (bot `message_reference`) |
| `message.send` | `notify_send` (one hub) | `channel`, `title`, `text`, `tag` | **notify-hub** (bundled since v0.5.0) — operations & alerts, four channels, retries |
| `lead.capture` | `lead_capture` | `source`, `contact`, `intent`, `payload`, `utm` | v0.9.1 Wave O2: `discourse-lead-tracker` (`discourse_leads` journals rows in exactly this shape; `leads_tail` replays the ledger). Wave O3 (planned): `comment-lead-extractor`, `form-submission-handler`, `lead-router` |
| `mention.listen` | ingest door / polling | — | **webhook-hub** + **discourse-bridge** (bundled), `page-watch`, `rss-reader`; v0.9.1 Wave O2 adds keyword ears: `brand-mention-listener` (`mentions_check`, feeds + keywords), `hashtag-tracker` (`hashtag_check`, Mastodon timelines + Bluesky public search); Wave O2+ adds remote-API listeners |

Contracts and the existing surfaces overlap on purpose:

- `message.send` is **ops** traffic — alerts, digests, patrol chatter,
  personal messages. It goes through the queued dispatcher with retries
  and dedupe, because an ops message that silently dies is an incident.
- `content.publish` is **content** traffic — posts, articles, broadcasts.
  Publishing is a side effect you want to SEE before the world sees it:
  every publisher below supports `status: "draft"` where the platform
  has drafts, and the universal HITL pattern is a `wait_approval` node
  right before the publish node.

> **Tip (HITL everywhere):** any tree that publishes to the outside world
> can be made human-in-the-loop with zero plugin code —
> `{"act": "wait_approval", "params": {"prompt": "Publish?", "via": "telegram"}}`
> before `{"act": "wordpress_post", ...}`. Silence never approves: the
> kernel rejects the proposal when the TTL passes.

## 2. Base parameter set (`content.publish`)

Every publisher accepts the base set; a platform ignores what it does
not have and SAYS SO in the result detail (honesty over silence).

| Param | Meaning | Notes |
|---|---|---|
| `title` | Headline | Platforms without titles (Mastodon, Bluesky, Telegram, Discord, VK) prepend it as the first line |
| `body` | The content | Markdown where the platform is markdown-native (Medium, dev.to, Hashnode), HTML where it is not (WordPress, Ghost); `{text}` is replaced by the run's draft (`llm_output`) the same way kernel publish actions do it |
| `status` | `draft` / `publish` | Default `draft` where the platform has drafts — draft-first is the house rule |
| `tags` | Comma-separated | Adapter caps at the platform limit and reports the cut |
| `canonical_url` | Where the original lives | Passed through for SEO where supported |
| `slug` | URL slug | Only where the platform honors slugs |
| `excerpt` | Short summary | Only where the platform has excerpts |

Every publisher also takes its own extras (`visibility` on Mastodon,
`owner_id` on VK, `in_reply_to_id`...), always documented in the plugin
README. Every publisher returns `(ok, detail)` where a successful detail
contains the **public URL** of the created object whenever the platform
gives one — trees can capture it with the kernel `store` action.

## 3. Hosts and secrets — the security posture

- Fixed-API platforms (dev.to, Medium, Hashnode, VK, Telegram's default
  host, Discord webhooks) hard-code their host: the adapter refuses any
  other URL, so a prompt-injected tree cannot aim them at an attacker.
- Admin-configured platforms (WordPress site, Mastodon instance, Ghost
  admin, a self-hosted Bot API) are guarded by an `allowed_hosts` config
  (comma-separated, `*.example.com` wildcards) — the plugin refuses to
  call anything the admin did not allow, and plain HTTP is refused
  everywhere except loopback.
- Tokens live in `permissions.secrets` (Fernet-encrypted at rest,
  decrypted only at call time, edited on the Plugins page) — never in
  trees, never in the event bell: every adapter scrubs its credentials
  from error details.
- Config keys carry `tip:` hover tooltips (Plugin API 1.2+) — the whole
  pack is documented right on the Plugins page, no wiki required.

## 4. Adding a new platform = one folder

```
plugins/my-platform-publisher/
  plugin.yaml   # manifest: name, secrets, config (with tips), actions
  plugin.py     # entry module: the contract v1 base params + extras
  README.md     # permissions table + params table + setup walkthrough
```

Rules of the pack: implement the base set, add only the extras the
platform genuinely has, refuse loudly what you cannot honor, never
raise, never leak secrets, ship disabled (`default_on` off), and keep
the module self-contained — no imports from other plugins, no kernel
imports beyond the Plugin API. If the platform has no official API,
the adapter does not exist: scraping is somebody else's repo.

## 5. Roadmap (the Architect's full list, in batches)

| Wave | Contents |
|---|---|
| **O (v0.9.0)** | the ten publishers + `utm-link-builder`; skipped as already covered: `email-sender` (Pro `smtp-mailer`), `webhook-publisher` (Pro `webhook-out`), `rss-content-curator` (Pro `rss-monitor-pro` + free `rss-reader`), `discourse-writer`/`discourse-monitor` (kernel `discourse_post_topic`/`discourse_post_reply`/`discourse_read_topic` since v0.8.0) |
| **O2 (v0.9.1, this release)** — comments & listeners | `x-publisher`/`x-commenter` (OAuth2 user context, rotating refresh token in the fs jail), `reddit-publisher`/`reddit-commenter` (script-app OAuth), `telegram-comments` (Bot API discussion-group replies), `discord-comments` (bot identity), `linkedin-publisher` (versioned Posts API), `brand-mention-listener` (keyword ears over feeds, news-search RSS included), `hashtag-tracker` (Mastodon timelines + Bluesky public search), `discourse-lead-tracker` (the forum swarm's participants as contract-shaped leads) |
| O3 — leads & funnels | `comment-lead-extractor`, `lead-router`, `form-submission-handler`, `landing-feedback-collector`, `dm-auto-responder`, `email-sequence-runner` (on top of Pro `smtp-mailer`) |
| O4 — analytics & ads | `analytics-reporter`, `google-ads-stats`, `yandex-direct-stats`, `budget-watchdog`, `utm`-aware cross-posting |
| O5 — media | `image-generator-adapter`, `social-resizer`, `watermarker`, `thumbnail-maker` |

Paid-API platforms (X write access) are always implemented against the
cheapest honest tier and refuse clearly when a token lacks it.
