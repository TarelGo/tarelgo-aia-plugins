"""TarelGo AIA — Plugin API 2.0/2.1: kernel hook chain (the security spine).

Five decision points, called by the kernel around its two kinds of traffic:

  before_llm_call    — before every LLM request   (prompt, system, untrusted)
  after_llm_call     — after every LLM response   (text, prompt, meta)
  before_tool_call   — before every action run    (action, params, meta)
  after_tool_call    — after every action run     (action, ok, detail, meta)
  provider_select    — before the provider OR-chain (meta only); a plugin may
                       MODIFY the payload with a complete dynamic provider
                       spec ({provider: {...}, fallbacks: [...]}) and the
                       kernel serves the call through it first (v0.7.0, the
                       TarelGo Ways extension point). No answer = the
                       built-in OR-chain exactly as before.

A plugin takes part only if its manifest DECLARES the hook in `hooks:`.
The chain order is deterministic: manifest `priority` (0..1000, lower runs
first, default 500), ties broken by plugin name.

Hook contract — the hook returns one of:

  {"verdict": "allow"}                        — continue
  {"verdict": "modify", "payload": {...}}     — continue with a changed payload
  {"verdict": "block", "reason": "..."}       — stop; the kernel refuses the call
  {"verdict": "halt",  "reason": "..."}       — stop; kernel asks a human
                                                (before_tool_call only: raises
                                                ApprovalNeeded(rerun=True) and
                                                the run pauses on HITL)

A plain dict is accepted; helpers allow()/modify()/block()/halt() build them.
Anything else (None, a bare string, garbage) is treated as allow — a plugin
that only wants to observe needs no ceremony.

Failure policy (manifest `on_failure:`, chosen by the admin-facing plugin
author, honored by the kernel):
  fail-closed — a crashing/timing-out hook BLOCKS the call (secure default
                for security plugins: a fallen guard is a closed gate)
  fail-open   — the crash is logged, the chain continues (legacy default,
                keeps pre-2.0 behavior for plugins that never asked for
                security duties)

A plugin whose hook crashed is marked degraded by the kernel (the same rule
as every other hook) and is skipped by later chains until the admin reloads
it — a half-alive security plugin must not silently keep deciding.
"""
import threading

from .. import config, db
from . import events

ALLOW, MODIFY, BLOCK, HALT = "allow", "modify", "block", "halt"

HOOKS = ("before_llm_call", "after_llm_call", "before_tool_call",
         "after_tool_call", "provider_select")

_lock = threading.RLock()
_degraded: set[str] = set()   # plugins whose security hook crashed this load


# ------------------------------------------------------------ hook verdicts
def allow() -> dict:
    return {"verdict": ALLOW}


def modify(payload: dict) -> dict:
    return {"verdict": MODIFY, "payload": payload}


def block(reason: str = "") -> dict:
    return {"verdict": BLOCK, "reason": str(reason or "")[:300]}


def halt(reason: str = "") -> dict:
    return {"verdict": HALT, "reason": str(reason or "")[:300]}


def _normalize(result, plugin: str) -> dict:
    """Coerce whatever the hook returned into a verdict dict. Garbage is
    allow (observe-only plugins stay zero-ceremony), a wrong verdict string
    is allow + a loud warning."""
    if not isinstance(result, dict):
        return allow()
    verdict = result.get("verdict", ALLOW)
    if verdict not in (ALLOW, MODIFY, BLOCK, HALT):
        db.event("warn", "security",
                 f"hook of '{plugin}' returned unknown verdict {verdict!r} — treated as allow")
        return allow()
    out = {"verdict": verdict}
    if verdict == MODIFY:
        payload = result.get("payload")
        out["payload"] = payload if isinstance(payload, dict) else None
    if "reason" in result:
        out["reason"] = str(result.get("reason", ""))[:300]
    return out


def _mark_degraded(plugin: str, reason: str) -> None:
    with _lock:
        _degraded.add(plugin)
    db.ex("UPDATE plugins SET status='degraded', error=?, updated_at=datetime('now') "
          "WHERE name=?", [reason[:400], plugin])
    db.event("warn", "security", f"security plugin '{plugin}' DEGRADED: {reason}")


def forget_degraded(plugin: str) -> None:
    """Kernel-side: a freshly (re)loaded plugin gets a clean slate."""
    with _lock:
        _degraded.discard(plugin)


# ------------------------------------------------------------- the chain
def _candidates(hook_name: str) -> list[tuple[str, object, bool]]:
    """(plugin, hook_fn, fail_closed) in deterministic order, for loaded,
    enabled-in-memory, non-degraded plugins that declare this hook.
    Degraded/error status (set by ANY hook path, kernel- or chain-side) is
    honored: a half-alive plugin must not keep deciding."""
    from .manager import manager as _plugin_manager  # late import: cycle guard
    plugins = []
    for plugin in _plugin_manager.loaded_sorted():
        spec = plugin.spec
        if plugin.name in _degraded:
            continue
        if hook_name not in (spec.get("hooks") or []):
            continue
        fn = getattr(plugin.module, hook_name, None)
        if not callable(fn):
            continue
        row = db.one("SELECT status FROM plugins WHERE name=?", [plugin.name])
        if row and row["status"] in ("degraded", "error"):
            continue
        plugins.append((plugin.name, fn,
                        spec.get("on_failure") == "fail-closed"))
    return plugins


def _call_one(hook_name: str, fn, payload: dict, plugin: str,
              fail_closed: bool) -> tuple[dict, dict]:
    """Run one hook on the shared plugin worker pool, bounded in time.
    Returns (verdict_dict, payload). On crash/timeout the plugin's failure
    policy decides: fail-closed blocks, fail-open lets the chain continue."""
    from .manager import EXEC, FuturesTimeoutError
    try:
        fut = EXEC.submit(fn, payload)
        raw = fut.result(timeout=config.SECURITY_HOOK_TIMEOUT_S)
        verdict = _normalize(raw, plugin)
    except FuturesTimeoutError:
        reason = f"hook {hook_name} timed out after {config.SECURITY_HOOK_TIMEOUT_S}s"
        _mark_degraded(plugin, reason)
        verdict = block(f"{plugin} failed ({reason})") if fail_closed else allow()
    except Exception as exc:  # noqa: BLE001 — a plugin bug must not spread
        reason = f"hook {hook_name} crashed: {type(exc).__name__}: {str(exc)[:200]}"
        _mark_degraded(plugin, reason)
        verdict = block(f"{plugin} failed ({reason})") if fail_closed else allow()
    if verdict["verdict"] == MODIFY:
        if not isinstance(verdict.get("payload"), dict):
            verdict = allow()   # a modify without a payload is noise
        else:
            payload = verdict["payload"]
    return verdict, payload


def run_chain(hook_name: str, payload: dict, *, internal: bool = False) -> dict:
    """Run one hook chain over a payload. Returns the outcome dict:

      {"verdict": "allow",  "payload": <final payload>}
      {"verdict": "block",  "payload": ..., "blocker": <plugin>, "reason": ...}
      {"verdict": "halt",   "payload": ..., "blocker": <plugin>, "reason": ...}

    `internal=True` skips the chain entirely (the kernel's own security
    traffic — e.g. the LLM judge of prompt-injection-guard — must never
    recurse into the guards). An empty chain is exactly the pre-2.0 kernel:
    allow, payload untouched, zero overhead beyond the lookup.
    """
    if internal:
        return {"verdict": ALLOW, "payload": payload}
    for plugin, fn, fail_closed in _candidates(hook_name):
        verdict, payload = _call_one(hook_name, fn, payload, plugin, fail_closed)
        v = verdict["verdict"]
        if v == BLOCK:
            events.emit("tool.call.blocked" if hook_name.endswith("tool_call")
                        else "llm.call.blocked",
                        {"by": plugin, "hook": hook_name,
                         "action": (payload or {}).get("action")
                         if isinstance(payload, dict) else None,
                         "reason": verdict.get("reason", "")})
            return {"verdict": BLOCK, "payload": payload, "blocker": plugin,
                    "reason": verdict.get("reason", "")}
        if v == HALT:
            return {"verdict": HALT, "payload": payload, "blocker": plugin,
                    "reason": verdict.get("reason", "")}
    return {"verdict": ALLOW, "payload": payload}


def chain_stats() -> dict:
    """Read-only view for the Plugins page."""
    with _lock:
        return {"degraded": sorted(_degraded)}
