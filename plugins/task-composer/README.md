# task-composer v3 — turn a task in words into a Trail (TarelGo AIA)

Official TarelGo Development plugin for [TarelGo AIA](https://github.com/TarelGo/tarelgo-aia).

The PROMPT-PLUGIN: a fuzzy goal goes in, a validated Trail (the kernel's
JSON action tree) comes out, and a real kernel task runs it — with a human
approval before every side effect. v3 adds the **planning board**: every
composed plan is a draggable card, and every plan step is a small rectangle
you can drag around **before** the task runs — the best traditions of
Trello / Asana / Linear, applied to agent plans.

```
compose_skills → compose_guide (skill=watch-page-changes)
→ generate_text ({composer_prompt}) → compose_validate
→ [the board: drag step rectangles until the plan reads right]
→ wait_approval → compose_submit (gate for side effects)
→ compose_status
```

**LLM proposes; plugin disposes.** The prompt is data (versioned, tested,
ships inside the plugin); the code half never trusts the draft.

## What is inside

| Action | What it does |
| --- | --- |
| `compose_guide` | The versioned composer prompt → `composer_prompt`. With `params.skill` it injects that SKILL.md body as the plan template. |
| `compose_skills` | The bundled SKILL catalog (47 skills + admin-added) → `composer_skills`. |
| `compose_validate` | Parse + validate the draft against the frozen kernel tree contract → `composer_tree`; a Draft card lands on the board. |
| `compose_submit` | Validated plan → a REAL kernel task (`ctx.tasks_submit`): resolves the agent from the pride roster, journals `plans.jsonl`, moves the board card to Queued. **Execute-on-approve gate** for dangerous plans. |
| `compose_status` | Poll the runs of a composed task via `ctx.tasks_status`. |
| `compose_board` | The planning board: read it (`op=get`) or apply one delta op — the same ops the drag & drop UI speaks. |

## The two halves, and the board

**The PROMPT half** (`compose_guide`) emits a strict output contract: ONE
JSON action tree, kernel operators (THEN/AND/OR/XOR + IF/NOT/NOR/NAND
guards over the eight frozen conditions), `wait_approval` before every
`_post`/`_send`/`_grant`..., no secrets in the tree. The SKILL catalog
(47 kebab-case skills: top-10 must-have, content, forums, monitoring,
leadgen, reports, devops, Solana, meta) wires the prompt to real actions of
this install. Admin skills: drop `<name>/SKILL.md` into
`data/plugins/task-composer/skills/` — data wins over bundled.

**The CODE half** (`compose_validate`, `compose_submit`, `compose_status`)
mirrors the kernel's own validator (depth/step caps, guard purity, action
name grammar) and adds the house rule in code: side effects without
`wait_approval` are refused (`require_hitl=true` — the default;
`warn` accepts and flags; announcement channels to the owner —
`notify_send`, `notify_admin`, `tl_send` — are never side effects).

**The GATE** (execute-on-approve, v2): when the plan has side effects and
no in-tree `wait_approval` (`submit_gate=auto`), or always
(`submit_gate=true`), the submission defers to a kernel approval card
stamped `tarelgo:composer:v3`. The `tarelgo-composer-hitl` thread submits
the stored plan the moment a human says approve — **silence before the TTL
is a REJECT**.

**The BOARD** (v3) mirrors the flow onto four lanes:

```
Draft ──(compose_validate)──> [Draft]
Queued ─(compose_submit)───> [Queued]  (gated: approval #N · direct: task #N)
Running ─(gate verdict: approved)──> [Running]
Done ───(you drag it, or the Trail does)──> [Done]
```

- Drag a **card** across lanes to queue, retire or resurrect a plan.
- Drag the **step rectangles** inside a card to reorder the plan's
  top-level THEN sequence before the task runs — `steps.set` rewrites the
  tree; nested branches travel with their parent item (only THEN-roots are
  reorderable; anything else is view-only).
- A ⚠ on a step means a side effect: it needs `wait_approval` or the gate.
- A rejected gate drops the card back to Draft with a `rejected` badge —
  edit, reorder, resubmit.

Everything the UI can do, `compose_board` can do from a Trail:

```json
{"act": "compose_board", "params": {"op": "steps.set", "card": "c-ab12cd",
                                    "steps": ["s3", "s1", "s2"]}}
```

Ops: `card.add` · `card.move` · `card.rename` · `card.delete` ·
`steps.set` · `board.clear_done` · `board.reset` (plus read-only
`get`). See `examples/trail.board.json` for the whole wiring.

## The drag & drop UI — board.py

```bash
python3 board.py serve --data-dir /path/to/data/plugins/task-composer
# → http://127.0.0.1:8747/
```

A stdlib-only sidecar (no pip install, nothing to build) that serves
`ui/board.html` — one self-contained file, zero dependencies, no CDN — and
a tiny JSON API over the same board document the plugin writes. The op
contract is **imported from the plugin module**, so the two writers cannot
drift apart.

| Endpoint | Behavior |
| --- | --- |
| `GET /` | The board page; static, `ETag` + `Cache-Control`, 304 aware. |
| `GET /api/state` | The board document; `If-None-Match` → 304 (no body); `?rev=<n>&wait=<s>` long-poll (bounded at 25 s). |
| `POST /api/op` | One delta op `{"op": ..., "rev": <n>, ...}`; a stale `rev` → `409` with the current document (optimistic-concurrency CAS). |
| `GET /api/health` | `{"ok": true, ...}` for monitors. |

Security: binds `127.0.0.1` by default; `--token` (or `TARELGO_BOARD_TOKEN`)
requires `Authorization: Bearer <token>` / `X-Board-Token: <token>` on
`/api/*` — the page asks for the token once and keeps it in localStorage.
Nothing outside the data dir is ever written.

## Resource profile (the point of v3)

The board was designed to spend **almost nothing** on the server side,
without starving the browser:

- **Zero dependencies, zero build** — stdlib `http.server`, one small JSON
  document (`board.json`), no database, no templates, no timers, no extra
  threads. The plugin's own mirror rides the existing gate-poll loop.
- **Delta ops, not document saves** — a drag costs one POST of ~100-300
  bytes (the op), never the whole board; writes are atomic (`os.replace`)
  so a reader never sees half a file.
- **Disk is touched only on change** — the document is cached in memory
  keyed by `mtime`; unchanged polls never read the file.
- **304 replies** — the browser polls with `If-None-Match`; unchanged
  boards answer with 0 bytes.
- **One held long-poll per visible tab** — `GET /api/state?rev=<n>&wait=25`
  sleeps on the server at ~zero CPU (a stat every 250 ms) and returns the
  instant anything changes; a hidden tab falls back to one 45-second check.
- **All rendering is client-side** — the page (28 KB, cached for a day)
  renders, reorders and reconciles locally; nothing hits the network
  during a drag, only one op at drop time.

Idle cost per open tab: about one request per 25 s, mostly 304s. Idle cost
with no tabs open: exactly zero.

## The execute-on-approve gate in practice

`compose_submit` for a plan with side effects (`_post`, `_send`, ...):

- **`require_hitl=true` (default)** — a plan without `wait_approval` before
  a side effect is refused at validate; with `warn` it is accepted and
  flagged.
- **`submit_gate=auto` (default)** — side effects + no in-tree HITL → the
  plan is stored in `gates.json`, an approval card goes out
  (`ctx.approval_request`), and the `tarelgo-composer-hitl` thread submits
  it on approve. Silence before `gate_ttl_hours` (24 h default) = REJECT;
  the board card goes back to Draft with the `rejected` badge.
- **`submit_gate=true`** — every plan waits for a human verdict;
  **`false`** — submit immediately (journaled loudly; not recommended).

The gate card is stamped `tarelgo:composer:v3` — greppable across the
panel, the journals and the chat.

## Configuration

| Key | Default | Meaning |
| --- | --- | --- |
| `default_agent` | *(empty)* | Agent NAME that receives composed tasks; empty = first ACTIVE agent (aia → aiki → neuro). |
| `max_steps` | `12` | Executor-action cap per plan (1..30). |
| `max_depth` | `3` | Composer nesting cap (1..5; must not exceed the kernel's `AIA_TREE_MAX_DEPTH`). |
| `require_hitl` | `true` | `true`/`warn`/`off` — the HITL house rule. |
| `submit_gate` | `auto` | `auto`/`true`/`false` — the execute-on-approve gate. |
| `gate_ttl_hours` | `24` | How long a gated plan waits; silence = REJECT. |
| `gate_poll_interval` | `20` | Gate-thread poll interval, seconds (min 5). |
| `skills_enabled` | `true` | Use the bundled SKILL catalog. |
| `skills_max` | `40` | Catalog lines fed into the prompt (10..60). |
| `skills_body_max` | `4000` | Max chars of an injected skill body. |
| `board_enabled` | `true` | Mirror composed plans onto the board; `false` freezes the board and refuses `compose_board`. |
| `board_auto_draft` | `true` | `compose_validate` upserts a Draft card (dedup by title). |

Secrets: none. Network: none (`permissions.network: []`). The plugin is
stdlib-only and needs no bridge; the board sidecar is stdlib-only too.

## Journals, events, privacy

- `plans.jsonl` — every submitted plan (signature, name, agent, steps,
  depth, acts, via). Never the parameters — a composed task is auditable
  without leaking its payload.
- `audit.jsonl` — gate pending/executed/rejected, board card additions.
- Event bus (`custom.tarelgo.composer.*`): `plan_validated`,
  `plan_refused`, `gate_pending`, `gate_executed`, `gate_rejected`,
  `task_submitted`, `task_refused`. Board drag ops deliberately stay OFF
  the bus — UI noise does not belong in the kernel event stream.
- The board document holds plan TREES (never secrets — the composer prompt
  forbids them) and card metadata; nothing else is persisted.

## Installation

1. The plugin rides the main repo's `plugins/` folder (or copy the folder
   into `AIA_PLUGINS_DIR`). Plugins page → **Rescan**.
2. **Enable** task-composer (it ships disabled — `default_on: false`).
3. Set `default_agent` (or rely on the pride-roster fallback) and tune the
   caps if you want.
4. For the drag & drop UI: `python3 board.py serve --data-dir
   <the plugin data dir>` — the same directory the plugin already uses
   (`data/plugins/task-composer`).
5. Try the Trails in `examples/`: `compose.trail.json` (the classic loop)
   and `trail.board.json` (driving the board from a Trail).

Keep `goal` in both `compose_validate` and `compose_submit` params so the
Draft card follows the plan through Queued (cards are matched by title,
approval id or plan fingerprint).

## Files

```
task-composer/
├── plugin.yaml        manifest (v3.0.0, 6 actions)
├── plugin.py          the plugin: prompt, validator, gate, board store
├── board.py           optional stdlib sidecar: the drag & drop board HTTP
├── ui/board.html       the single-file board page (no deps, no CDN)
├── skills/            47 bundled SKILL.md + catalog README
├── examples/          compose.trail.json · trail.board.json
└── tests/             59 offline tests (fake kernel ctx; the HTTP surface
                       is tested against the REAL sidecar on an ephemeral port)
```

## Tests

`python -m pytest tests/ -q` — fully offline, no network, no kernel. 59
tests: the prompt contract, the SKILL catalog, the frozen-tree mirror
validation, the HITL house rule, the gate (pending/executed/rejected/
expired/missing), the journal privacy rule, the event bus, agent
resolution, the board delta-op contract (permutations, nested refusals,
full-board guard), the auto-mirror lifecycle (validate → Draft → Queued →
Running → rejected-Draft), and the sidecar HTTP surface (page caching,
ETag/304, CAS 409, token guard, long-poll wake-up).

## Status

- task-composer **v3.0.0** on Plugin API 2.x. Signature: `tarelgo:composer:v3`.
- The board contract is single-sourced in `plugin.py`; `board.py` imports
  it — the action surface and the HTTP surface are the same code path.
- Live-kernel checks (rescan, real approvals, board sync against a running
  pride) are the next step after enabling the plugin on a test kernel.
