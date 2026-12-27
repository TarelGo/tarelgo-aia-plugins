# BENCHMARKS — measured, not promised

The README says TarelGo AIA runs comfortably on a cheap VPS at **150–200 MB
RAM**. Claims are cheap; this page holds the actual numbers and the exact
methodology, so you can reproduce every figure with one command:

```bash
python scripts/bench.py
```

The script boots the REAL kernel in a throwaway data dir, loads all bundled
plugins, serves real HTTP over loopback (uvicorn in-process) and reads
memory from `/proc` — nothing is estimated.

## The box

| Item | Value |
|---|---|
| CPU | Intel Xeon (shared VM), 2 vCPU |
| RAM (machine) | 4 GB |
| Python | 3.12.16 |
| OS | Linux (sandbox VM) |
| Build | TarelGo AIA 1.0.0, scheduler ON-capable but idle during probes, demo seed off |

A dedicated 1–2 vCPU VPS (the documented deployment target) is the same
class of hardware; expect the same order of numbers.

## Memory — the 150–200 MB claim, audited

| Phase | RSS |
|---|---|
| Kernel imported, DB ready, zero plugins enabled | **43.2 MB** |
| All 58 bundled plugins discovered + loaded (worst case) | **57.0 MB** |
| After sustained probe bursts (panel pages rendered, API door hammered) | **107.9 MB** |
| Peak RSS over the whole run (`VmHWM`) | **154.4 MB** |

Reading: a real deployment that enables only the plugins it needs sits
around 45–60 MB; even the absurd worst case — every plugin loaded AND the
admin panel pages under repeated load — peaks at ~154 MB, inside the
promised envelope with headroom to spare. Memory is flat under sustained
load (no per-request growth; the bump after the first panel renders is
one-time Jinja template compilation, warmed up before the measured bursts).

## Boot & plugins

| Operation | Time |
|---|---|
| Kernel import (`import aia.*` modules) | 392 ms |
| DB init (SQLite schema + migrations) | 1 ms |
| Plugin discovery (58 manifests parsed) | 204 ms |
| Loading ALL 58 plugins | 728 ms |
| **Full cold boot to serving** | **≈ 1.3 s** |

58/58 plugins loaded, 0 failures. Boot is dominated by Python imports, not
by the kernel.

## HTTP latency & throughput (real loopback HTTP, measured after warm-up)

| Probe | p50 | p95 | Throughput | CPU cost |
|---|---|---|---|---|
| `GET /health` (no auth) | 1.6 ms | 2.3 ms | 569 rps | 1.8 ms / 1000 req |
| `GET /api/v1/plugins` (OAuth Bearer, full 58-plugin catalog) | **4.2 ms** | 5.2 ms | 217 rps | 4.7 ms / 1000 req |
| `GET <panel>/plugins` (session auth, full admin page render) | 238 ms | 273 ms | 4.1 rps | 243 ms / 1000 req |

Notes:

- The catalog door is served from the **manifest-fingerprint cache**
  (v1.0.0): parsing 58 YAML manifests per request cost ~155 ms; the cache
  answers in ~4 ms and invalidates the moment any `plugin.yaml` changes on
  disk (enforced by the fail-closed release gate, checks FC-56…FC-58).
- The admin panel page is a full server-side render of a 58-row catalog —
  an admin page, not a hot path; the number is here for honesty, not
  optimization.

## Engine (tree validation / execution)

| Operation | Cost |
|---|---|
| Validate a max-size trail (30 acts, THEN) | 23 µs |
| Execute a max-size trail (30 kernel actions, stubbed) | 4.2 ms |

Validation is effectively free; execution cost is dominated by the actions
themselves (each stubbed `notify_admin` writes a real audited event row).

## Security gates cost nothing measurable

The fail-closed release gate (`tests/test_fail_closed.py`, 60 guarantees)
runs the full auth/CSRF/OAuth-PKCE/skills-quarantine/jail pipeline in a
few seconds on the same box — the security posture is enforced at
validation and request-boundary time, not by per-request heavyweight work.

## Reproduce

```bash
python scripts/bench.py --json bench-results.json   # this box, your build
python tests/test_fail_closed.py                    # the 60 guarantees
```

Numbers above were produced by `scripts/bench.py` on the box listed in
"The box". On different hardware the absolute values move; the *ratios*
(hot doors in single-digit milliseconds, flat memory, ~1.3 s cold boot)
are the design contract.
