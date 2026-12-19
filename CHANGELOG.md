# Changelog — TarelGo AIA Plugins (free pack)

All notable changes to the **free plugin pack** are documented here.
The main kernel changelog lives in
[TarelGo/tarelgo-aia](https://github.com/TarelGo/tarelgo-aia).
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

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
