# email-link — the email HITL transport + inbox watcher

The transport trio is complete: Telegram (telegram-link), Discord
(discord-approval) and **email** — the channel every business already has.
Two jobs, nothing more: pending verdicts announced by mail and resolved by
reply, plus a watcher that turns incoming mail into REAL reaction tasks.

## Actions

| Action | Params | Result |
|---|---|---|
| `email_approvals` | — | pending HITL verdicts -> `{email.approvals}` + `{email.text}` |
| `email_tail` | `n?` | recent watched-mail journal rows -> `{email.events}` + `{email.text}` |

Tree actions are read-only by design: the *sending* half belongs to the
transport (approval digests + verdict confirmations). Arbitrary mail from
trees is Pro `smtp-mailer` (`email_send`, HTML, cc/bcc, attachments); queued
notifications are notify-hub's `smtp` channel.

## How the HITL loop works

1. A tree pauses in `wait_approval`.
2. The poller mails a digest of pending approvals to `announce_to`
   (one mail per batch, never per approval):
   `#12 | My-Aiki | run #34 ... reply with: approve 12 or reject 12`.
3. You answer **from an allowed sender**: `approve 12` / `reject 12`
   (`ok 12`, `no 12`, `yes 12` work too — the subject line counts as well).
4. The verdict is applied through `ctx.approval_resolve()` attributed
   `email:<sender>` and a confirmation mail is sent back.
5. Silence never approves — unanswered approvals expire as REJECT, exactly
   like every other transport.

Only senders in `allowed_senders` are honored; everyone else is logged with
their address and ignored.

## Inbox watcher (`watch_json` secret, Fernet-encrypted)

```json
{"rules": [
  {"name": "invoices", "from_contains": "billing@",
   "trigger": {"agent_id": 3, "task_name": "Invoice arrived",
               "tree": {"act": "log_event",
                        "params": {"message": "invoice: {{mail_subject}}"}}}},
  {"name": "vip-alert", "from_contains": "ceo@example.com",
   "subject_contains": "urgent", "trigger": {"agent_id": 2}}
]}
```

- first matching rule wins; rules without `trigger` only journal + log;
- placeholders in the tree: `{{mail_from}}`, `{{mail_subject}}`,
  `{{mail_snippet}}` (plain text, 4 KB cap), `{{mail_date}}`;
- triggers submit REAL kernel tasks (`permissions.tasks`) — the same guards
  as the API 1.3 hook: tree validator, active agent, per-plugin daily cap;
- every processed message lands in the fs-jailed journal `inbox.jsonl`.

## Config keys

`smtp_host` / `smtp_port` (587) / `smtp_mode` (starttls, ssl, plain — plain
warns every send) / `smtp_user` / `from_email` / `announce_to` /
`announce_enabled` (1) — the announce half;
`imap_host` / `imap_port` (993) / `imap_mode` (ssl, starttls, plain) /
`imap_user` / `imap_folder` (INBOX) — the reply half;
`allowed_senders`, `poll_interval_s` (120, floor 60).

Secrets: `smtp_password` (reused for IMAP unless `imap_password` is set),
`watch_json`.

## Guarantees

- **One fresh connection per cycle**: the poller opens IMAP, reads unseen
  mail, logs out — no stale sockets, no keepalive threads (weak-VPS
  friendly). Up to 30 unseen messages per cycle; the rest wait a cycle.
- **Read once**: every fetched message is flagged `\Seen` before acting —
  a crash can never make the same mail re-trigger a verdict loop.
- **No new dependencies**: `smtplib` / `imaplib` from the stdlib; multipart
  MIME, RFC2047 subjects and HTML bodies are handled without extras.
- **Passwords are scrubbed** from every error string; they live in the
  Fernet-encrypted secrets namespace.

## Permissions (as declared in plugin.yaml)

| Permission | Why |
|---|---|
| `approvals: true` | HITL transport: announce + resolve verdicts |
| `tasks: true` | watch-rule triggers submit real tasks |
| `fs: true` | `inbox.jsonl` journal in the fs-jailed data dir |
| `secrets: [smtp_password, imap_password, watch_json]` | credentials + rules, Fernet at rest |
| network: none declared | raw SMTP/IMAP sockets to the admin-configured hosts only (the net-doctor trust model — read the manifest before enabling) |

## Worked examples

Approval digest with a custom tree (compose, don't call the plugin):

```json
{"op": "THEN", "items": [
  {"act": "email_approvals", "params": {}},
  {"act": "notify_send", "params": {"channel": "main",
          "title": "Approvals", "text": "{email.text}"}}
]}
```

Nightly inbox report to Telegram:

```json
{"op": "THEN", "items": [
  {"act": "email_tail", "params": {"n": 20}},
  {"act": "notify_send", "params": {"title": "Inbox",
          "text": "{email.text}", "tag": "mail"}}
]}
```

## Gmail / provider notes

- Gmail: an **App Password** (2FA required) goes into `smtp_password`;
  hosts `smtp.gmail.com:587` starttls, IMAP `imap.gmail.com:993`.
- Yandex / Mail.ru: enable the app password in mailbox security; hosts
  `smtp.yandex.ru` / `smtp.mail.ru`, IMAP mirrors apply.
- Self-hosted relay on the same VPS: `smtp_host=localhost`, mode `plain`,
  empty password — the plugin warns on every send, which is intended.

## Relationship to the Pro pack

`smtp-mailer` (Pro) stays the rich per-tree mail action (HTML, cc/bcc,
attachments, `email_inbox_check` facts for IF-ELSE trees). email-link is
the *transport*: HITL verdicts by reply + inbox watching with reaction
tasks. The hub's smtp channel is the queued notification path. Three email
tools, three different jobs.

**Powered by TarelGo** — [tarelgo.com](https://tarelgo.com)
