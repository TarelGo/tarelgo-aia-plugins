# TarelGo Ways Hub (v1.3.0) — the wire protocol and the security model

External participants (`tgw_`) of the TarelGo Federation: external
orchestrators of LLM, external providers and agents (TGF v2.5 §7-§8).
Everything here is implemented and tested — see
`tests/test_ways_v130_unit.py`, `tests/test_ways_v130_e2e.py`.

## The rules that never move

1. **A `tgw_` is not a node ID.** It exists only by invitation: the steward
   (the program owner) creates a one-shot invitation inside the panel —
   that click is the HITL consent. Revocation: steward or Architector
   (P3-16). The node's own IDs (`tga_`/`tgf_`/`instance_id`) remain
   creator-only and immutable.
2. **Opt-in publication.** All ways doors answer `503 ways_closed` unless
   `TARELGO_FEDERATION_MODE=core` AND `TARELGO_WAYS_HUB_ENABLED=1`.
3. **Secrets are hashed at rest.** Invitation tokens, API keys and bearer
   tokens exist as SHA-256 rows; plaintext is shown/returned exactly once.
4. **The door is a sandbox.** A fixed, read-only allowlist. No fs, no
   network, no task submission, no plugin execution is reachable by a
   `tgw_`, whatever the request asks for.
5. **Everything is audited.** Door calls land in the append-only hash-chain
   ledger with `from_ref=tgw_` and `via=direct|gate_ai_proxy`; revocations
   land in `revocations` + the ledger + the event bell.

## Lifecycle

```
steward                     external party
   |                              |
   |-- create_invitation(kind, redirect_uri, scopes, ttl)
   |   -> tgwinv_ token (once)    |
   |  [secure channel]            |
   |                              |-- POST /ways/v1/invite/redeem {invitation}
   |                              |   <- {tgw_, kind, api_key (once), kid, scopes}
   |                              |
   |   providers/agents join the hosted federation automatically
   |   (member_kind=external, certificate issued, verify-URL live)
```

## Credentials

### API keys
- `kid` (public id) + key material; `jkt` = SHA-256 thumbprint.
- TTL 90 d (`TARELGO_WAYS_APIKEY_TTL_DAYS`).
- Rotation keeps the old key in a short grace window
  (`TARELGO_WAYS_KEY_GRACE_SEC`, default 300 s) for transparent hand-over.
- **Reuse detection**: a superseded key used AFTER its grace window is
  theft — the whole grant (client + every key + every token) is revoked,
  audited, ledger-recorded.

### OAuth 2.1 + PKCE
- Authorization-code only; `code_challenge_method=S256` (plain refused).
- `code_verifier` 43–128 chars; code TTL ≤ 10 min
  (`TARELGO_WAYS_CODE_TTL_SEC`); the code is one-shot (claimed atomically).
- `redirect_uri` EXACT match with the invited one; a client without a
  registered redirect cannot use OAuth at all.
- Access tokens 15 min; refresh tokens rotate on every use; presenting a
  rotated/revoked refresh token revokes the WHOLE family (the family id
  persists across the whole rotation chain, so everything it ever produced
  dies together).

## Doors (all mode-gated, 503 ways_closed otherwise)

| Door | What it does |
|---|---|
| `GET /.well-known/tarelgo-ways.json` | discovery: endpoints, scopes, kinds, OAuth parameters |
| `POST /ways/v1/invite/redeem` | one-shot invitation → `tgw_` + first API key |
| `GET/POST /ways/v1/oauth/authorize` | OAuth start (302 browser / JSON agent flow) |
| `POST /ways/v1/oauth/token` | code+verifier exchange / refresh rotation |
| `POST /ways/v1/oauth/revoke` | RFC 7009 revoke |
| `POST /ways/v1/door` | THE sandbox door (API key or bearer; `X-TarelGo-Via: direct\|gate_ai_proxy`) |
| `GET /ways/v1/verify/{tgw}` | public verify-URL: is this grant valid (+ membership) |

Rate limits (fail-closed): redeem 10/min burst 5; token 30/min burst 15;
door 60/min burst 20 per tgw_; verify 60/min burst 20.

## Quotas

Per-`tgw_`: `TARELGO_WAYS_MAX_CALLS_DAY` (default 300) as a persistent
daily counter in the `quotas` table + the in-memory token bucket above.
Exceeding either returns `429` with `retry_after`.

## Scopes and the allowlist

| Scope | Door actions it unlocks |
|---|---|
| `federation:read` | `federation.info`, `federation.members` (masked), `discovery.read` |
| `status:read` | `status` |
| `events:read` | reserved (not on the door yet) |

A scope outside the invited set is refused at authorize time; an action
outside the allowlist is refused at the door — even if the scope matched.

## Ledger & Ecosystem Connector (§8)

Every door call:
`ledger.record(action="ways.door:<action>", from_ref=tgw_, via=…,
status=…, latency_ms=…)`. The `via` header accepts exactly
`direct | gate_ai_proxy` — the Ecosystem Connector contract — anything
else is refused (`400`). `TARELGO_GATE_AI_PROXY_URL` names the proxy for
outbound operator use.

## Panel

Federation → **Ways Hub**: doors state, the invite form (kind, redirect
URI, scopes, display name), pending invitations, the client table (usage,
active keys, last seen) with Rotate and Revoke, and the ONE-TIME secret
view — the invitation/API-key plaintext renders once, then the server
drops it from memory (a reload shows "already viewed").
