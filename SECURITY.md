# Security Policy — TarelGo AIA Plugins (free pack)

These plugins run on a small VPS next to your other services and carry
HITL verdicts, webhooks and audit journals — the trust position is the
design constraint: fail-closed defaults, allowlisted identities, and an
audit journal for every refusal.

## Reporting a vulnerability

**Please do NOT open a public issue for a security problem.**

- Email: `security@tarelgo.com` (or open a private security advisory on
  GitHub if you have an account).
- Include: what you found, how to reproduce it, what you believe the
  impact is. A proof of concept is welcome; no need to exploit for real.
- We acknowledge within 72 hours, ship a fix release, and credit you
  (unless you prefer to stay anonymous).

## Security audits

**Independent security audits: none yet. Reports welcome.** No third
party has audited this code. If you run it in production and want your
audit listed here, open a discussion or write to `security@tarelgo.com`.

## Honest self-assessment

- The security posture is **aligned with the OWASP Agentic Top 10
  (self-assessed)** — the labels in the manifests, READMEs and the
  evidence chain are our own navigation aids, not a certification.
- We do not claim regulator-grade compliance. The
  compliance-evidence-chain journal is tamper-EVIDENT (hash-chained,
  offline-verifiable), not tamper-PROOF: an attacker with root on the
  VPS can rewrite files; the chain then reports BROKEN, which is exactly
  the point.
- The plugins run **in-process** with the kernel: hooks execute on
  worker pools with hard timeouts and a crash degrades the plugin —
  never the kernel — but they are not OS-level sandboxed. **Sandbox
  isolation is on the roadmap** ([ROADMAP.md](ROADMAP.md)).
- Where a claim and the code could drift apart, the README states the
  behavior the tests actually pin (see `tests/`).

## The fail-closed contract (what the pack promises)

| Surface | Contract |
|---|---|
| email-link verdicts | bound to a one-time code mailed with the approval; no code, no verdict; every refusal audited; MTA `Authentication-Results` honored (`spf`/`dmarc`/`arc = fail` blocks); attachments/links never executed |
| webhook-hub deliveries | HMAC-SHA256 required by default; hook without a secret refused; bad signature refused; optional mode is an explicit, loudly-audited decision |
| telegram/discord verdicts | allowlisted user ids only; bot token mandatory; every refusal audited |
| audit journals | rotated by size, ARCHIVED, never deleted by default (`TARELGO_AUDIT_MAX_MB`, default 100 MB); evidence chain continuous across rotations; disk ceiling guarded by net-doctor `disk_check` |
| TLS | verified everywhere by default; the only opt-out is net-doctor's probe (`allow_insecure`, default 0), warned on every use |

## Supported versions

| Version | Supported |
|---|---|
| latest tagged release of this repo | yes |
| anything older | update first, then report |

## Scope

This policy covers the plugin pack. The kernel (panel auth, secrets
encryption, event bus, decision hooks) has its own security policy in
[TarelGo/tarelgo-aia](https://github.com/TarelGo/tarelgo-aia).
