# TarelGo AIA — Plugin API 2.0

Thin kernel, thick plugins. A plugin adds **action types** to Action Trees,
**hooks** to the lifecycle, and gets **scoped capabilities** (network /
secrets / fs / config / approvals / tasks / pride / ingest) through one
context object. The kernel never depends on any plugin; a hung or crashing
plugin is flagged *degraded* and can never take the kernel down.

1.1 adds `permissions.config` (admin-editable settings) and the
`approvals` transport capability for HITL verdicts from chat.
1.2 adds the `tip:` field on config keys — a hover tooltip shown next to
the field on the Plugins page (used by both official packs since v1.1.0).
1.3 (v0.4.5) adds the task/pride pair: `permissions.tasks` unlocks
`ctx.tasks_submit()` (create REAL kernel tasks + read their runs) and
`ctx.tasks_status()`; `permissions.pride` unlocks `ctx.pride_list()` (the
read-only roster). This is what let the Pro MCP gateway grow past
approvals — see its `allow_task_submit` gate for the admin-side switch.
1.4 (v0.5.0) adds `permissions.ingest`: the plugin receives INBOUND
webhooks on the kernel's public `/ingest/<name>` door through the new
`on_ingest` hook — the receiving half of every integration (Discourse,
GitHub, generic hubs), while `ctx.http()` and connectors stay the sending
half.
2.0 (v0.6.0) adds the **security extension points**: kernel decision hooks
(`before_llm_call` / `after_llm_call` / `before_tool_call` /
`after_tool_call`), the event bus, data provenance (origin labels),
`wait_approval` as a general plugin primitive, a per-plugin failure policy
(`on_failure: fail-open / fail-closed`) and new manifest fields
(`priority`, `hooks`, `events`, `on_failure`, `default_on`,
`provides_ui_config`). Everything is optional — pre-2.0 manifests load
unchanged; see section 6-bis.
2.1 (v0.7.0) adds one more OPTIONAL decision point: `provider_select` —
a router plugin (TarelGo Ways) may pin a complete dynamic provider spec
for a single LLM call; see section 6-ter.
2.2 (v0.8.0) adds `ctx.pride_control()` — a pride-permitted plugin may
read or flip the pride's run state (kill switch, squad pauses); see
section 6-quater.

## 1. Layout

```
plugins/
  my-plugin/
    plugin.yaml     # manifest — the only file discovery looks at
    plugin.py       # entry module (any name, declared in the manifest)
```

Drop the folder into `AIA_PLUGINS_DIR` (default `plugins/` next to the
repo root), press **Rescan** on the Plugins page, then **Enable**.
`AIA_PLUGINS=0` hard-disables the whole subsystem.

## 2. Manifest (plugin.yaml)

```yaml
name: my-plugin            # [a-z][a-z0-9-]{1,31}, must match the folder name
version: 1.0.0
api: ">=1.2"               # Plugin API constraint (only >= is supported)
description: what it does
entry: plugin.py
permissions:               # declarative capabilities
  network:                 # hostnames ctx.http() may call
    - api.example.com
  secrets:                 # keys the plugin may read via ctx.secret()
    - token
  fs: false                # private data dir data/plugins/<name>/
  approvals: false         # HITL transport: list/resolve pending verdicts
  tasks: false             # API 1.3: create kernel tasks + read their runs
  pride: false             # API 1.3: read the pride roster (agents)
  ingest: false            # API 1.4: receive inbound webhooks (on_ingest)
  config:                  # admin-editable settings on the Plugins page
    - {key: chat_id, title: "Chat to serve", default: "", tip: "Numeric chat id; groups are negative (e.g. -100123...)"}
actions:
  - name: my_action        # new Action Tree node type, [a-z][a-z0-9_]{1,39}
    description: one line
    function: action_my_action   # callable in the entry module (default: action_<name>)

# --- API 2.0 (all optional; pre-2.0 manifests load unchanged) ---
priority: 500              # hook-chain order 0..1000, lower runs first (default 500)
hooks: []                  # decision points: before_llm_call / after_llm_call /
                           # before_tool_call / after_tool_call
events: []                 # bus subscriptions: kernel catalogue or 'custom.*'
on_failure: fail-open      # crash/timeout policy: fail-open | fail-closed
default_on: false          # enabled automatically on FIRST discovery
provides_ui_config: false  # parsed & displayed; full UI comes later
```

Unknown manifest keys are rejected — the validator is strict so typos fail
at discovery, not in production. `tip` (API 1.2+) is optional per config
key and capped at 300 characters. Actions must be globally unique; a
collision (kernel action or another plugin) aborts the load with a clear
error. API 2.0 fields are validated too: `hooks` must name real decision
points, `events` must be kernel-catalogue names or `custom.`-prefixed,
`on_failure` must be `fail-open` or `fail-closed`, `priority` must be
0..1000.

## 3. Hooks

Every hook is optional, receives the `PluginContext` as its only argument,
and must answer within `AIA_PLUGIN_HOOK_TIMEOUT` (default 15 s):

| Hook | When |
|---|---|
| `on_load(ctx)` | after import + action registration, before serving |
| `on_unload(ctx)` | on disable/shutdown; registration is already rolled back |
| `on_error(ctx, info)` | best-effort notification when an action crashes |
| `on_ingest(ctx, event)` | API 1.4: one inbound webhook delivery (needs `permissions.ingest`) |

Decision-point hooks (declared in the manifest `hooks:`) are listed in
section 6-bis / 6-ter.

A hook that times out or raises marks the plugin **degraded** (amber badge
on the Plugins page) — the kernel keeps running.

## 4. Actions

```python
CTX = None

def on_load(ctx):
    global CTX
    CTX = ctx

def action_my_action(params, run_ctx):
    # params — node params from the tree
    # run_ctx — the run context: run_ctx["facts"], ["llm_output"], ["endpoint"], ...
    CTX.log("info", "doing my thing")
    return True, "short human-readable result"
```

Signature and return contract are identical to kernel actions:
`(ok: bool, detail: str)` and **never raise**. Plugin actions run on a
shared worker pool with `AIA_PLUGIN_ACTION_TIMEOUT` (default 20 s); on
timeout/crash the run receives `(False, reason)` and the plugin degrades.

Action node in a tree:

```json
{"act": "my_action", "params": {"message": "hi {text}"}}
```

`{text}` placeholders are replaced by `run_ctx["llm_output"]` the same way
kernel publish actions do it — that part is your responsibility.

## 4-bis. The ingest door (API 1.4)

A plugin declaring `permissions.ingest: true` and defining
`on_ingest(ctx, event)` gets an inbound webhook address:

    POST /ingest/<plugin-name>            Authorization: Bearer <key>
    POST /ingest/<plugin-name>?key=<key>  (copy-paste variant)

The full URL with the per-plugin key is shown on the Plugins page the
moment a manifest declares ingest. The kernel door guarantees, in order:

- `404` — unknown plugin, disabled plugin, or no ingest permission
  (nothing leaks);
- `403` — bad bearer key (per-plugin key, generated on first display,
  Fernet-encrypted at rest);
- `413` — body above `AIA_PLUGIN_INGEST_BODY_CAP` (default 64 KB);
- `429` — the plugin's daily delivery cap `AIA_PLUGIN_INGESTS_PER_DAY`
  (default 500) is exhausted;
- `200 {ok: true}` — the hook accepted the event;
- `500 {ok: false, error}` — the hook raised or timed out. Callers like
  Discourse retry on non-2xx, so a transient plugin outage never eats a
  webhook silently.

The `event` dict carries: `plugin`, `ts`, `ip` (client), `headers`
(lowercased, values capped), `query`, `json` (parsed body when it is
valid JSON, else `None`) and `raw_text` (raw body). The hook runs on the
shared plugin worker pool with the standard hook timeout — raise to
reject a delivery (signature mismatch, unknown hook id, rate cap), return
to accept it. Integration-specific verification (Discourse
`X-Discourse-Event-Signature`, GitHub `X-Hub-Signature-256`, IP
allowlists, per-hook rate caps, dedupe) belongs IN the plugin — see the
bundled `webhook-hub` and `discourse-bridge` as reference implementations.

## 5. Capabilities (PluginContext)

| Call | Gate |
|---|---|
| `ctx.log(level, message)` | goes to the event bell, prefixed `[plugin:<name>]` |
| `ctx.http(method, url, headers=, body=, timeout=)` | host must be in `permissions.network`; returns `{ok, status, text, error}`, never raises; response body capped at 20 KB |
| `ctx.secret(key)` | key must be in `permissions.secrets`; Fernet-decrypted only at call time; admin sets values on the Plugins page |
| `ctx.config(key)` | key must be in `permissions.config`; plain (non-secret) value from the Plugins page, falls back to the manifest default |
| `ctx.data_path(rel)` | requires `fs: true`; jailed under `data/plugins/<name>/`, traversal rejected |
| `ctx.approvals_pending()` | requires `approvals: true`; returns every pending HITL approval (id, run_id, agent_name, prompt, expires_at, ...) |
| `ctx.approval_resolve(id, approved, by=)` | requires `approvals: true`; applies one human verdict through the kernel; targeted by approval id, so a stale verdict can never hit a newer pending one; `by` is recorded verbatim (e.g. `telegram:12345`) |
| `ctx.tasks_submit(agent_id, name, tree, priority=0)` | API 1.3, requires `tasks: true`; creates a REAL task row and starts its run in a kernel-owned thread; the kernel validates the tree (depth/action fuses), requires an active agent, caps the name (120 chars) and submissions per plugin per day (`AIA_PLUGIN_TASKS_PER_DAY`, default 50); quotas, kill switch and HITL pauses inside the tree all stay in force; returns `(ok, detail)` |
| `ctx.tasks_status(task_id, limit=5)` | API 1.3, requires `tasks: true`; the last runs of one task (id, mode, status, timing, error) so a remote caller can poll what happened |
| `ctx.pride_list()` | API 1.3, requires `pride: true`; read-only roster: every agent (id, name, breed, status, tags) with its active task count |

**Trust model.** Python does not sandbox in-process code. Permissions gate
the provided capabilities and make misuse loud and auditable; they are not
a defense against deliberately hostile code. Rule: install only plugins you
have read or trust, and read `plugin.yaml` before enabling — the Plugins
page shows the declared permissions of everything you enable. The ingest
door is part of the same posture: one token-gated endpoint, caps on body
and rate, and every rejection lands in the event bell.

## 6. HITL: `wait_approval` (core)

The kernel ships a special action `wait_approval`. When the interpreter
reaches it, the run **pauses**: status `waiting`, the interpreter stack is
serialized into `runs.state`, and a pending approval row is created.

```json
{"act": "wait_approval",
 "params": {"prompt": "Publish this post?", "timeout_hours": 24, "via": "telegram"}}
```

- Verdicts happen on the run page (Approve / Reject) — or through a
  transport plugin that calls `ctx.approval_resolve()`. The kernel never
  depends on any chat; verdicts from chats are attributed to their user id
  in the journal (`telegram:12345`, `discord:67890`, ...).
- **Fail-safe:** when the TTL passes, nightly maintenance resolves the
  approval as **REJECT** and the tree continues down its fallback branches.
  Silence never approves an action.
- A run may contain several `wait_approval` nodes; it simply pauses again
  at the next one after a verdict.
- Dry-runs predict `wait_approval` as ok with the note "will pause the run
  for a human verdict".
- Transport plugins announce pending approvals by polling
  `ctx.approvals_pending()` on a background thread (see the bundled
  `telegram-approval` / `discord-approval` plugins as reference). Verdict
  application is serialized in the kernel — two transports racing on the
  same approval cannot double-execute the tree.

## 6-bis. Security extension points (API 2.0, v0.6.0)

The kernel carries the extension infrastructure only — detectors, policies
and audit formats live in plugins (thin kernel, thick plugins, again).

### Decision hooks around LLM and tool traffic

A plugin that declares `hooks:` in its manifest takes part in the kernel's
four decision points. The chain order is deterministic: manifest `priority`
(lower runs first), plugin name as the tie-break.

| Hook | Payload | May return |
|---|---|---|
| `before_llm_call` | `{prompt, system, meta, untrusted[]}` | allow / modify(payload) / block(reason) |
| `after_llm_call` | `{text, prompt, system, meta}` | allow / modify(payload) / block(reason) |
| `before_tool_call` | `{action, params, meta}` | allow / modify / block / **halt** |
| `after_tool_call` | `{action, ok, detail, meta}` | allow / modify(detail) / block (fails the action retroactively) |

A hook returns one verdict dict — helpers `allow() / modify(payload) /
block(reason) / halt(reason)` live in `aia.plugins.hooks`. `block` stops
the call; `halt` (tool calls only) pauses the run exactly like
`wait_approval`: a human verdict resumes the node, and an APPROVE re-runs
it once — the rerun carries `meta["_approved"]` so the plugin can pass it.
An LLM call cannot pause, so a `halt` on an LLM hook degrades to a block.

The kernel marks untrusted material itself (see provenance below);
`before_llm_call` decides HOW it reaches the model — e.g. the bundled
prompt-injection-guard wraps every chunk into
`<UNTRUSTED_DATA_{nonce}>…</UNTRUSTED_DATA_{nonce}>` spotlighting.

Failure policy (`on_failure`, chosen in the manifest):

- `fail-closed` — a crashed/timed-out hook BLOCKS the call and the plugin
  degrades. The secure default for security plugins.
- `fail-open` — the crash is logged, the chain continues. The default for
  plugins that never asked for security duties (pre-2.0 behavior).

A degraded plugin is skipped by later chains until the admin reloads it.
Disabled plugins are never called. `meta["_internal"]=True` marks the
kernel's OWN security traffic (the guard's LLM judge) and bypasses the
chain — a guard must never recurse into itself.

### The event bus

The kernel emits; plugins subscribe via `ctx.on_event(name, fn)` — the
event must be declared in the manifest `events:`. Envelope:
`{"v": 1, "event": ..., "ts": ..., "data": {...}}` (data capped ~8 KB).
Handlers run inline with crash isolation; keep them fast and queue slow
work. Catalogue (v0.6.0):

```
llm.call.started / finished / failed / blocked
tool.call.started / finished / failed / blocked
approval.requested / granted / denied
plugin.loaded / unloaded / failed
agent.message.received / sent
memory.write / memory.read          (reserved — no emitters yet)
rag.index.write / rag.query         (reserved — no emitters yet)
```

Plugins may emit their own namespaced events via `ctx.event_emit` — only
`custom.`-prefixed names they declare.

### Data provenance (origin labels)

The trust rule, in code: any text the agent did not write itself and that
is not the system prompt is UNTRUSTED DATA. The kernel fills origin labels
automatically (`aia/plugins/provenance.py`): `system` / `user` / `tool` /
`external` / `agent`. Every LLM hook payload carries the external chunks
in `meta.untrusted` with their origin; a plugin may refine a label but is
never the first marker.

### wait_approval as a general primitive

Any plugin may create a REAL pending approval without a run:
`ctx.approval_request(prompt, ttl_hours)` → approval id, then
`ctx.approval_result(id)` → `pending / approved / rejected / missing`.
The row shows on the admin panel and every HITL transport (Telegram,
Discord, email) announces it; no answer before the TTL counts as REJECT.

### Provider routing — `provider_select` (API 2.1, v0.7.0)

One payload, one chance, zero prompt access. Before the kernel walks its
built-in provider OR-chain it runs the `provider_select` chain with:

    {"meta": {agent_id, agent_name, run_id, task_id, source}}

A plugin answers `modify({"provider": {spec}, "fallbacks": [spec, ...]})`
and the kernel serves the call through the pinned provider FIRST, then the
fallback specs (max 3, deduplicated), then the built-in chain as the last
resort — every attempt is one trace line, a failed route never fails the
call. The spec:

    {"name": "ways:local",              # trace label (capped 60)
     "kind": "openai",                  # openai | gemini | anthropic
     "base_url": "http://127.0.0.1:11434/v1",
     "model": "qwen2.5:7b",
     "key": "sk-...",                   # may be empty (local servers)
     "timeout": 45,                     # optional seconds, clamped 5..300
     "params": {"temperature": 0.2}}    # optional, scalar values only

`openai` covers every OpenAI-compatible endpoint (Ollama `/v1`, vLLM, LM
Studio, OpenRouter, Groq, xAI, DeepSeek...). The kernel validates every
spec defensively: unknown `kind`, non-http(s) `base_url`, plain http to
anything but loopback (local LLM servers), the cloud metadata IP, an
empty model — the spec is ignored and the built-in chain answers. The
hook receives NO prompt text (the prompt may already be spotlighted by a
guard and is none of the router's business); the security chains
(`before/after_llm_call`) keep running around every dynamic call exactly
as around built-in ones. `meta["_internal"]` traffic (the kernel's own
security judge) bypasses `provider_select` like every other hook —
security rides the built-in chain, always.

The bundled reference router is the Pro plugin **ways-pro** (TarelGo
Ways): named routes with Fernet-stored keys, per-agent bindings (AIA /
AIKI / NEURO or one agent), failover chains ("local first, cloud
backup"), connection tests and a usage ledger.

### Pride control — `ctx.pride_control` (API 2.2, v0.8.0)

The panel's Kill switch and the Patrol page's Squad control are levers a
transport plugin may pull from the admin's chat — the phone is where
"stop everything NOW" actually happens. A plugin with `permissions.pride`
calls:

    ctx.pride_control("state")                          # read only
    ctx.pride_control("stop_all", by="telegram:42")     # kill switch ON
    ctx.pride_control("resume_all", by="telegram:42")   # kill switch OFF
    ctx.pride_control("squad_pause", squad="forum-swarm", by="telegram:42")
    ctx.pride_control("squad_resume", squad="forum-swarm", by="telegram:42")

Every flip lands in the event bell with the actor ("telegram:42"); a
paused squad simply skips its scheduler ticks (the agents stay active in
the registry); the global kill switch stops everything and the runner
refuses to start anything while it is ON. Anything else than the five
actions above raises ValueError; the whole call is permission-gated —
without `pride` it raises PermissionDenied. The bundled user is the free
plugin **telegram-link** (`/stop`, `/go`, `/squads`,
`/squad <name> off|on`).

## 7. Compatibility rules

- Trees that reference a declared-but-disabled plugin action **validate**
  and journal a clear failure at run time ("belongs to plugin X which is
  disabled") — nothing crashes, nothing runs half-prepared.
- Uninstalling a plugin folder leaves old runs readable: their traces are
  stored data, not live trees.
- An ingest key survives disable/enable cycles; deleting the plugin's kv
  keys (Cleanup) rotates it on the next Plugins-page visit.
- `api` is a hard gate: a plugin demanding `>=2.0` refuses to load on a
  1.x kernel instead of misbehaving. The bundled transport plugins demand
  `>=1.2` since pack v1.1.0 (they declare config tooltips); a plugin built
  for `>=1.0` or `>=1.1` still loads on a 1.2 kernel — the gate only
  checks that the plugin asks for no more than the kernel provides.

## 8. Publishing

Name repos `tarelgo-plugin-<name>`, MIT license, ship `plugin.yaml` +
entry module + a README with the permissions table. The bundled plugins are
the reference set: `example-hello` (minimal skeleton), `telegram-approval`
and `discord-approval` (HITL transport plugins), `mcp-bridge`
(admin-configured dynamic network targets — Streamable HTTP AND stdio —
structured results into run variables), `text-guard`, `searxng-search` and
`files-io` (the v0.4.3 free pack: config forms, secrets and the fs jail in
action), `net-doctor` and `tarelgo-logs` (the v0.4.4 free pack: own-socket
probes against admin-configured targets, rotated JSONL records in the fs
jail; v1.1 adds the `log_digest` -> Discourse report), and the v0.5.0
Wave A pack: `notify-hub` (the queued notification dispatcher),
`webhook-hub` and `discourse-bridge` (the two ingest-door reference
implementations) and `telegram-link` (the assistant bot built on the
task/pride/approvals hooks).
