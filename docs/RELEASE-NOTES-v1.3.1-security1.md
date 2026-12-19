# Release notes — v1.3.1-security1 (TarelGo AIA plugin pack, free)

**Theme: security without the kernel — the fail-closed wave.**
Plugins and configs only; the kernel code is untouched.

## Security fixes

### 1. email-link v1.1.0 — the HITL verdict is bound to a one-time code (critical)

The v1.0 verdict was accepted from any allowlisted `From:` header — and
`From:` is trivially forged, so a spoofed mail saying `approve 12` could
approve a side effect. Now:

- every pending approval gets a cryptographically random 8-glyph code
  (`secrets`, no ambiguous I/L/O/0/1), stored fs-jailed with a TTL
  (`code_ttl_hours`, default 48 h);
- the approval request mail carries the code in the subject AND the body:
  `[TarelGo] Approve 12 - code: A7K2QX7M`;
- the reply resolves the approval only with the code — matched
  constant-time, inside the TTL, never used before;
- `approve 12` without a code = silent refusal +
  `email_verdict_rejected_no_code` in the security-audit journal; wrong /
  expired / replayed codes refuse with `email_verdict_rejected_bad_code`;
- the code is one-time: burned after success, replaying the mail refuses;
- codes never appear in logs: journals and audit events carry masked
  hints (`A7******`) only;
- MTA `Authentication-Results` are read (never self-checked):
  `spf=fail` / `dmarc=fail` / `arc=fail` blocks the message completely —
  no verdict, no watch trigger — and lands in the audit journal; an
  absent header does not block but marks the row
  (`email_auth_headers_absent`);
- attachments and links are never fetched, opened or executed — plain
  text + headers only.

**Upgrade note (behavior change):** replies must now quote the code from
the request mail. `approve 12` alone refuses.

### 2. webhook-hub v1.1.0 — HMAC required by default (breaking change)

- `verify_hmac` defaults to **required** (plugin.yaml config; env
  `TARELGO_WEBHOOK_HMAC_REQUIRED=true`).
- mode `task` or `log` hook without a secret → refused +
  `webhook_rejected_no_secret` in the audit journal; nothing executes.
- Wrong or missing signature → refused + `webhook_rejected_bad_hmac`.
- Valid signature → accepted.
- `verify_hmac: optional` on ONE hook is an explicit admin decision:
  loudly re-reported at EVERY startup (`custom.webhook.hmac_optional`)
  and every accepted unsigned delivery is marked in the journal.
- Note on HTTP statuses: refusals happen at the plugin's auth layer; the
  kernel door answers its standard non-2xx with an opaque ref for any
  plugin refusal (kernel untouched by design) — the precise reason is in
  security-audit, not in the HTTP body.

**Migration:** generate a secret (`openssl rand -hex 32`), put it into
the hook's `secret`, sign the raw body on the sender side and send
`sha256=<hex>` in `x-hub-signature-256`. curl recipe in the plugin
README.

### 3. Audit rotation — by size, archived, never deleted by default

- `TARELGO_AUDIT_MAX_MB` (default 100 MB) drives the threshold.
- compliance-evidence-chain v1.1.0: the outgrown journal moves to the
  fs-jailed `archive/evidence-<date>-NNN.jsonl`; a fresh file starts with
  an explicit `audit.rotation` marker whose `prev_hash` is the archived
  chain head — the hash chain is continuous across rotations and
  `evidence_verify` proves it (archives walked first). New `evidence_size`
  action feeds the weekly audit patrol (recipe in the plugin README).
- security-audit v1.1.0 / tarelgo-logs v1.2.1: displaced rotations are
  archived, not deleted; `keep_rotations` / `archive_keep` > 0 is a
  deliberate cap.
- The kernel's own `audit_log` is rotated at the OS level — no kernel
  code: `deploy/audit-archive.sh` + systemd timer +
  `deploy/logrotate-tarelgo-aia.conf` (main repo).

### 4. Disk ceiling guard — net-doctor v1.0.1

New `disk_check` action (and a disk line in `net_report`): warns below
10% free or below 500 MB free (configurable), emits `custom.disk.low`
(once per hour) for security-audit — the journals are archived forever,
so the disk is their only ceiling.

### 5. Transports audited — telegram-link v1.1.1 / discord-approval v1.1.1

Every command from a non-allowlisted user is now also emitted to the
event bus (`custom.telegram.refused` / `custom.discord.refused`) and
recorded by security-audit. Verdicts were and remain allowlisted-identity
only; the bot token stays mandatory.

### 6. Documentation honesty

- SECURITY.md (pack and kernel): "independent security audits: none yet;
  reports welcome"; OWASP mappings labeled self-assessed — "aligned with
  OWASP Agentic top-10 (self-assessed)"; no regulator-grade claims.
- READMEs of the changed plugins rewritten around the new contracts.

## Tests

Four standalone suites (no kernel required) ship in `tests/`:

```bash
make test    # → RESULT: ALL SUITES GREEN
```

- `test_email_link_code.py` — forgery without code refuses; correct mail
  with code resolves; expired / reused / wrong codes refuse; dmarc=fail
  blocks; absent A-R marked; codes masked everywhere.
- `test_webhook_hub_hmac.py` — no secret → refused + audit; bad
  signature → refused + audit; valid → accepted; optional → accepted +
  loud warning; env opt-out honored; config wins over env.
- `test_audit_rotation.py` — env-driven threshold; archive + marker;
  chain intact across rotations; tamper named by seq; never-delete
  default; security-audit and tarelgo-logs archives.
- `test_fail_closed_scan.py` — the grep contract (no `verify=False`, no
  `allow_unsigned`, defaults required, allowlist gates in place).

## Checksums

See `SHA256SUMS.txt` attached to the release.
