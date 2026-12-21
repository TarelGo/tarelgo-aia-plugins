# Security scan report — plugin pack 1.4.0 (the audit wave)

Date: 2026-12-21 · Scope: `plugins/` (80), `nest/`, `temple-issuer/`,
`tools/`, `tests/` · Method: bandit 1.8 full sweep + a targeted
CodeQL-rule-class sweep (command injection, unsafe deserialization,
eval/exec, shell=True, SQL taint, path traversal) + manual review of
every HIGH/MEDIUM finding.

The CodeQL CLI itself is not installable in this offline build sandbox
(no network to the release bundle); the rule classes CodeQL's
`python` pack flags at the default security level were swept manually
and with bandit instead. The two historical CodeQL findings this repo
already carried (the Nest `systemctl` command-line-injection — closed
by argv gates in fdd5fec — and the tunnel-keeper argv barrier) were
re-verified by their suites (`test_nest_service.py`,
`test_nest_port_mode.py`, `test_tunnel_keeper.py` — ALL GREEN in this
wave's battery).

## Result: 0 open HIGH/MEDIUM findings

### Fixed in this wave

| Where | Class | Fix |
|---|---|---|
| pride-call (Zadarma signature) | B324 weak MD5 | the double-MD5 is the provider's wire protocol — kept, marked `usedforsecurity=False` with a comment; the `voice` argument now passes a `[A-Za-z0-9._-]{1,64}` fullmatch gate before it reaches the piper argv |
| atlas / broadcast / feedback-loop / mastodon-publisher / notify-hub / task-composer / temple / utm-link-builder | B324 weak SHA1 | all eight are non-security fingerprints (cache keys, dedupe stamps, ETags, idempotency keys) — marked `usedforsecurity=False` |
| rss-reader, brand-mention-listener (RSS/Atom parsing) | B314 untrusted XML | a textual DTD/ENTITY gate refuses any payload that declares entities before it reaches the parser (entity expansion is impossible without a DOCTYPE; legit feeds never carry one) + a 2 MB parse cap |
| wechat-adapter (inbound callbacks) | B314 untrusted XML | the same DOCTYPE/ENTITY gate + a 1 MB cap, refusing with `{}` like any other garbage payload |
| nest issuer_client | B310 urlopen | `base_url` must be http(s) or the client refuses before opening |

### Reviewed and accepted (documented false positives)

| Finding | Where | Why accepted |
|---|---|---|
| B608 SQL from strings (30) | null1-core, tarelgo-logs, temple, diagnostics-station, tunnel-keeper, sigil-directory, eval-runner, temple-issuer | every site interpolates only **internally whitelisted identifiers** (fixed column dicts, hook names, filter keys) and passes all **values as SQL parameters**; user-controlled keys never reach the identifier position (station_edit builds its column set from the `_parse_record` whitelist only) |
| B202 tarfile.extractall | nest/backup.py | a realpath traversal gate re-resolves and verifies EVERY member before the checked members list is handed back to the extractor — nothing outside the instance dir is ever written |
| B104 bind all interfaces | tunnel-keeper | it is a DETECTION branch: a `bind_local` of `0.0.0.0`/`::` is journalled as `warn-bind` and surfaced — the supervisor itself binds loopback only |
| B106 hardcoded password (4) | slack-adapter tests | test signing-secret fixtures, not credentials |
| B108 /tmp literals (2) | plugin-forge tests | test fixtures |
| B310 urlopen (2) | nest instances health, tests | loopback `http://127.0.0.1:%d` with an int port; test-local servers |
| B101 assert (1364, LOW) | tests | asserts are the suite design |
| B110/B112 except-pass families (LOW) | plugins | fail-open observers per the kernel `on_failure` policy; each logs and journals the swallow |
| B603/B607 subprocess (LOW) | tunnel-keeper, mcp-bridge, nest | argv LISTS only, `shell=False`, tunnel values pass fullmatch gates before argv (the documented barrier); env built from an ENV_ALLOWLIST |

### Taint sweep (CodeQL rule classes, manual)

- `py/command-line-injection`: 0 findings — every `subprocess.*` call
  uses an argv LIST with `shell=False`; variable argv elements come
  from admin config (mcp-bridge, tunnel-keeper) and pass format gates
  (tunnel-keeper's fullmatch barriers; pride-call's new voice gate).
- `py/code-injection` (eval/exec): 0 — no `eval(`/`exec(` on data
  paths (the only matches are method names like `db.exec`).
- `py/unsafe-deserialization`: 0 — no pickle/marshal; YAML is
  `safe_load` everywhere (verified by grep).
- `py/sql-injection`: identifier whitelist + parameterized values
  everywhere (see B608 above).
- `py/path-injection`: the kernel fs-jail rejects traversal; nest
  restore has its own realpath gate; tunnel-keeper journal paths are
  built from validated ids.

## Remaining known debt (honesty note)

- `docs/pet-trail.gif` and `tarelgo-aia-plugins.png` are demo images
  with Cyrillic rendered in pixels — a visual asset regeneration task,
  out of scope for the text audit.
- `nest/nest/ui.py` ships a deliberate RU/EN dashboard language toggle;
  the Russian UI dictionary is a FEATURE (not a rule violation) and was
  left intact.

Everything above is re-runnable: `python3 -m bandit -r plugins/ nest/
temple-issuer/ tools/` and `bash tests/run_all.sh` (59 suites, ALL
GREEN at the time of this report).
