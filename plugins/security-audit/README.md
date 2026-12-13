# security-audit

The free, **default-on** flight recorder of TarelGo AIA (Plugin API 2.0,
Wave S2). It decides nothing and blocks nothing — it records.

## What it does

Subscribes to the kernel event bus and appends one JSON line per event to
`data/plugins/security-audit/audit.jsonl`:

```json
{"ts": "2026-12-14T12:00:00", "seq": 42, "event": "tool.call.blocked",
 "data": {"by": "prompt-injection-guard", "hook": "before_tool_call",
          "action": "send_email", "reason": "score 4.1 [exfiltration]"}}
```

## Config (Plugins page)

| Key | Default | Meaning |
|---|---|---|
| `scope` | `security` | `security` — blocked/failed calls, approvals, plugin failures, `custom.*` security findings. `all` — additionally every started/finished call and agent message. Apply with a reload. |
| `max_mb` | `20` | rotate `audit.jsonl` to `audit-<timestamp>.jsonl` past this size |
| `keep_rotations` | `5` | oldest rotated files beyond this are deleted (`0` = keep all) |

## What lands in the `security` scope

- `llm.call.blocked` / `tool.call.blocked` — with the blocker plugin and reason
- `llm.call.failed` / `tool.call.failed`
- `approval.requested` / `approval.granted` / `approval.denied` — the full HITL trail
- `plugin.failed`
- `custom.security.injection` (prompt-injection-guard), `custom.dlp.finding`
  (dlp-redaction), `custom.limiter.exceeded` (resource-limiter)

## Honest limits

- Plain JSONL — tamper-evident hash-chained evidence is the future
  `compliance-evidence-chain` (Wave S4), not this plugin.
- `seq` restarts per process; timestamps and rotation names keep order.
- Records what the bus emits; silent internal verdicts are out of reach.

Zero network, zero new dependencies, zero ports, fail-closed by manifest
(though it holds no decision hooks — it is pure observation).
