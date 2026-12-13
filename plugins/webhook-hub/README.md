# webhook-hub — universal inbound webhooks

ANY service that can POST JSON — GitHub, Grafana, uptime robots, home
automation, your own scripts — gets a token-gated door into the pride.
The kernel door (`/ingest/webhook-hub?key=...`, shown on the Plugins
page) already did the bearer auth, the 64 KB body cap and the daily cap;
this plugin adds the integration logic in one admin-edited secret.

## The hook definition (`hooks_json` secret)

```json
{
  "ci":     {"mode": "log", "secret": "whsec-123",
             "sig_header": "x-hub-signature-256", "max_per_hour": 60},
  "deploy": {"mode": "task", "agent_id": 3, "task_name": "Webhook deploy",
             "tree": {"act": "notify_admin",
                      "params": {"message": "payload {{hook_json}}"}},
             "allow_ips": "10.0.0.0/8,203.0.113.7"}
}
```

Per hook:

| Field | Meaning |
|---|---|
| `mode` | `log` — journal + event bell; `task` — submit a REAL kernel task via `ctx.tasks_submit` (tree validator, active agent, per-plugin daily cap all apply) |
| `secret` | optional HMAC-SHA256 secret; the request must carry a valid `sha256=<hex>` (or bare hex) signature in `sig_header` (default `x-hub-signature-256`) |
| `allow_ips` | optional comma list of IPs / CIDR networks allowed to call the hook |
| `max_per_hour` | per-hook hourly cap (default 60) |
| `dedupe` | default on: an identical body within 1 h is skipped (GitHub retries deliveries) |
| `tree`, `agent_id`, `task_name` | task mode: the Action Tree template, the target agent, the task name |

**Placeholders** (replaced in string values before submission):
`{{hook_json}}` (compact JSON of the payload), `{{hook_raw}}` (raw body),
`{{hook_ip}}`, `{{hook_id}}`.

**Hook selection**: append `?hook=<id>` to the URL (or send `X-Hub-Id`).
With exactly one hook defined the id can be omitted.

## Action

| Action | Params | Result |
|---|---|---|
| `hub_tail` | `hook_id?`, `n?` (≤100) | `{hub.events}` — the recent ingest journal (meta + payload excerpt), `{hub.text}` |

The journal lives in the fs jail: `data/plugins/webhook-hub/ingested.jsonl`
— greppable on the VPS with plain jq.

## Permissions

| Permission | Why |
|---|---|
| `ingest: true` | receives webhooks through the kernel door (API 1.4) |
| `tasks: true` | mode `task` submits real kernel tasks |
| `fs: true` | journal + dedupe ledger + hourly-cap state in the data dir |
| `secrets: [hooks_json]` | hook definitions incl. HMAC secrets, Fernet at rest |

## Pair it with the Notify Hub

A `task` tree can end in `notify_send` — the webhook event lands in your
Telegram/Discourse/email. Composition happens in trees, never in
plugin-to-plugin calls:

```json
{"op": "THEN", "items": [
  {"act": "notify_admin", "params": {"message": "CI: {{hook_json}}"}},
  {"act": "notify_send", "params": {"channel": "main",
          "title": "CI event", "text": "{{hook_json}}"}}
]}
```
