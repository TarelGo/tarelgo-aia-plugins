# 📦 Spec: max-adapter (P1)

**Goal:** let AIKI agents send messages and request HITL confirmation in the MAX messenger via the official Bot API (`platform-api2.max.ru`).

**Stack and dependencies:** Python, `httpx` + own pydantic models (the official MAX SDKs are TS and Go only, hence our own thin client); inbound — through the kernel's ingest door (`on_ingest`, Plugin API ≥1.4), long polling — a plugin background thread; no FastAPI router of its own is needed. Buttons and callback answers — per the `InlineKeyboardAttachment` / `CallbackAnswer` schemas from dev.max.ru.

**Authorization:** `MAX_BOT_TOKEN` (the bot's access_token, permanent) — only in the secrets store; passed as the `Authorization: <token>` header (passing the token in query parameters is no longer supported). Base domain — `platform-api2.max.ru` (not `platform-api.max.ru`); on the server, add the Ministry of Digital Development (Mintsifry) certificate to the trusted ones.

**Inbound events** (both modes, config `transport: webhook | long_polling`):

- **Webhook (production).** `POST /subscriptions` with the body `{url, secret, update_types}`. The URL is a public HTTPS:443 with a CA certificate, pointing at the kernel's ingest door: `https://<host>/ingest/max-adapter?key=...`. The `secret` (5–256 characters, `A–Z a–z 0–9 -`) arrives in every update in the `X-Max-Bot-Api-Secret` header — compare constant-time, reject the delivery on a mismatch (raise in `on_ingest`). Subscribe only to the needed types: `message_created`, `message_callback`, `bot_started`. A MAX requirement: answer 200 within 30 s (the ingest door with a hook timeout of 15 s fits); if there were no deliveries for 8 hours the subscription lapses, hence a background health-check (`GET /subscriptions`) and automatic re-subscription. One endpoint serves one bot; the webhook and long polling must not be enabled at the same time.
- **Long polling (dev/fallback, no open ports).** `GET /updates?marker=&timeout=30&types=...` in a single background thread; the `marker` cursor is kept in the plugin's kv, after a restart it continues from the last marker. Officially the mode is for development/testing only.

**Sending messages:**

- Text: `POST /messages?chat_id=…` (or `user_id=…` for dialogs), body: `text` ≤ 4000 characters, `format: html | markdown`, `notify`, `disable_link_preview`, `link` (reply/forward).
- Attachments (up to 12): `image / video / audio / file` via the two-step upload `POST /uploads?type=…` → URL → token into the message; files up to 4 GB; processing is asynchronous — catch `attachment.not.ready` and retry the send.
- Buttons: the `inline_keyboard` attachment; ≤ 30 rows, ≤ 7 buttons per row (rows with `link/open_app/request_*` — ≤ 3), button text 1–128 characters, `payload` ≤ 1024; for HITL — only `callback` buttons, with an intent color (positive/negative).
- Proactivity: a dialog is initiated by the user (`bot_started` / `message_created`); there is no 24-hour window or templates like in WhatsApp in MAX — notifications outside a dialog are sent to group chats/channels where the bot is an administrator. Do not collect the bot's chat list via `GET /chats` — the method was closed in June 2026; `chat_id` is fixed in the plugin config when the bot is connected.

**Handling replies:** the `message_callback` update carries `callback {callback_id, payload}`; the payload → verdict mapping to the kernel: `approve` / `reject` / `custom:<id>`. The reply to the presser — `POST /answers` (`CallbackAnswer`): one call delivers both the toast and the card update (the "accepted" status). The verdict is attributed as `by="max:<user_id>"`.

**HITL integration:** the kernel's `hitl.request` action forms the request, the adapter polls `ctx.approvals_pending()` from a background thread, sends a card with "Approve / Reject" buttons (+ custom buttons from the request) to the `hitl_chat_id` config chat, waits for `message_callback`, resolves `ctx.approval_resolve(id, approved, by="max:<user_id>")` and resumes the Trail. Standalone approvals (`ctx.approval_request`) are announced to the same channel.

**HITL flow diagram:**

```mermaid
sequenceDiagram
    autonumber
    participant Core as AIA kernel (Trail)
    participant Plugin as max-adapter
    participant MAX as MAX Bot API
    participant Human as Supervisor (MAX)

    Core->>Core: wait_approval: Trail paused, pending approval (TTL)
    Plugin->>Plugin: background polling of ctx.approvals_pending()
    Plugin->>MAX: POST /messages — card + Approve/Reject buttons
    MAX->>Human: message with buttons
    Human->>MAX: button press (payload: approve | reject | custom:42)
    MAX->>Plugin: update message_callback (webhook → on_ingest / long polling)
    Plugin->>MAX: POST /answers — toast + card status update
    Plugin->>Core: ctx.approval_resolve(id, approved, by="max:12345")
    Core->>Core: verdict applied, the Trail resumes (approved → THEN, reject → fallback)
    Note over Core,Human: silence until the TTL expires = REJECT (the kernel's nightly maintenance)
```

**Limits and security:**

- Rate: 30 requests/s per bot, 2 messages/s per chat; 429 — exponential backoff with jitter, respect `Retry-After` when present.
- Editing/deleting your own messages — within 24 hours only: update the status on the HITL card right after the press, delayed edits are impossible.
- Inbound — fail-closed: the `X-Max-Bot-Api-Secret` check, the `admin_user_ids` allowlist in config for the verdict right; the ingest-door daily cap `AIA_PLUGIN_INGESTS_PER_DAY` (500 by default) should be raised to ≥ 5000 — every chat message consumes it.
- Secrets (`MAX_BOT_TOKEN`, `MAX_WEBHOOK_SECRET`) — only in the secrets store, never in logs; audit — in the security-audit.
- Observability: log `mid` (message_id), `callback_id`, `status`, `latency`, `error_code`; own events — `custom.max.*` via the event bus (Plugin API ≥2.0).

**Testing:** a bot is created on the dev.max.ru platform ("Chat bots" → token) without verification — that is enough for tests in a personal dialog; for events from group chats the bot must be an administrator. The test loop — long polling without public HTTPS, then the webhook via the ingest door. Publishing and production — a verified Russian legal entity/sole proprietor (up to 5 bots per organization; the self-employed and non-residents cannot be verified); the token may be revoked for violating the platform rules.

**Deliverables:** plugin.yaml, main.py (transport: webhook | long_polling + sending + buttons), tests for `X-Max-Bot-Api-Secret`, the callback → verdict mapping, the 429 backoff and `attachment.not.ready`, a Trail example `hitl.max`.

---

# 💎 Shared across all three adapters

- Kernel contract: `message.send`, `hitl.request`, `chat.read` — the adapters implement them, the kernel is unchanged. Action node names in the tree are dot-free: `max_send` / `max_hitl` / `max_chat_read` (the AIA validator allows only `[a-z][a-z0-9_]{1,39}`).
- `chat.read` for MAX is implemented natively via `GET /messages` (chat history with filters by `chat_id` and time) — a capability the WhatsApp and WeChat Bot APIs lack.
- Security: fail-closed, audit in the security-audit, secrets — only in secrets.
- Observability: log `message_id`, `status`, `latency`, `error_code`.
- Queue: WhatsApp first (P0: tested faster, a wider market), MAX second (P1: testing without verification, a RU audience), WeChat third (harder verification, covers Asia).
