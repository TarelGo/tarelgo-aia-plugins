"""TarelGo AIA — compliance-evidence-chain v1.0 (Plugin API 2.0, S4).

The part2 spec (2.1): security-audit answers "what happened"; the
regulator asks "PROVE nothing was edited afterwards". This plugin keeps
the tamper-evident twin journal:

    {"ts", "seq", "kind", "data", "prev_hash", "hash"}

    hash = SHA-256(prev_hash + sha256(canonical body))

Every tool call (started + finished/failed verdict) and every LLM call
rides the four decision hooks (the plugin observes and always allows —
fail-open: evidence must never delay or block real traffic; the hooks
run on the shared plugin pool with the standard timeout, and the journal
append is a single JSONL write). The chain continues across rotations
(prev_hash carried over), the journal is size-rotated and bounded.

Offline verification: `evidence_verify` re-walks every line and either
pronounces the chain intact (reporting the head hash) or names the
exact seq where the chain breaks — a deleted or edited line is a red
flag with a line number. `evidence_bundle` exports the last N lines +
chain head as one JSON bundle an auditor can verify without this
kernel. Each entry can carry its coarse OWASP Agentic Top 10 slot.

This plugin records but never decides: it is fail-open by nature, and
its hooks always answer allow without touching the payload.
"""
import hashlib
import json
import time

CTX = None
_FILE = "evidence.jsonl"
_state = {"seq": 0, "prev": ""}

OWASP = {
    "tool.block": "LLM05", "tool.halt": "LLM05", "tool.flag": "LLM05",
    "tool.call": "LLM05", "tool.finish": "LLM05", "tool.fail": "LLM05",
    "llm.call": "LLM01", "llm.finish": "LLM02", "llm.block": "LLM07",
    "approval": "LLM06",
}


def _cfg(key: str, default: str) -> str:
    try:
        value = CTX.config(key) if CTX else ""
        return value.strip() or default
    except Exception:  # noqa: BLE001
        return default


def _max_mb() -> int:
    try:
        return max(1, min(50, int(_cfg("max_mb", "20"))))
    except (TypeError, ValueError):
        return 20


def _keep_rotations() -> int:
    try:
        return max(1, min(20, int(_cfg("keep_rotations", "5"))))
    except (TypeError, ValueError):
        return 5


def _owasp_on() -> bool:
    return _cfg("owasp_map", "1") != "0"


def _body_hash(body: dict) -> str:
    canonical = json.dumps(body, sort_keys=True, ensure_ascii=False,
                           default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _append(kind: str, data: dict) -> None:
    """One hash-chained line. Single-threaded by design: the hooks run
    on the shared plugin worker pool, so appends serialize there; the
    lock guards the rare admin-action appends."""
    try:
        body = {"ts": time.time(), "kind": kind, "data": data}
        if _owasp_on():
            body["owasp"] = next((v for k, v in OWASP.items()
                                  if kind.startswith(k)), "")
        line_no_lock = None
        with _seq_lock:
            _state["seq"] += 1
            body["seq"] = _state["seq"]
            body["prev_hash"] = _state["prev"]
            body["hash"] = hashlib.sha256(
                (_state["prev"] + _body_hash(body)).encode("utf-8")
            ).hexdigest()
            _state["prev"] = body["hash"]
            line_no_lock = json.dumps(body, ensure_ascii=False,
                                      default=str)
        path = CTX.data_path(_FILE)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line_no_lock + "\n")
        # size rotation (cheap stat check per append)
        import pathlib as _pl
        if path.stat().st_size > _max_mb() * 1_000_000:
            keep = _keep_rotations()
            head = path.parent / "evidence"
            for i in range(keep - 1, 0, -1):
                src = _pl.Path(f"{head}.{i}.jsonl")
                if src.exists():
                    src.rename(_pl.Path(f"{head}.{i + 1}.jsonl"))
            path.rename(_pl.Path(f"{head}.1.jsonl"))
    except Exception:  # noqa: BLE001 — evidence never breaks traffic
        pass


import threading  # noqa: E402
_seq_lock = threading.Lock()


def _restore_seq() -> None:
    """After a restart the chain continues: walk the journal tail and
    restore seq + prev_hash."""
    try:
        path = CTX.data_path(_FILE)
        if not path.exists():
            return
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - 200_000))
            tail = fh.read().decode("utf-8", "replace").splitlines()
        for line in reversed(tail):
            try:
                rec = json.loads(line)
                _state["seq"] = int(rec.get("seq", 0))
                _state["prev"] = str(rec.get("hash", ""))
                return
            except ValueError:
                continue
    except Exception:  # noqa: BLE001
        pass


# ----------------------------------------------------------------- hooks
def before_tool_call(payload: dict) -> dict:
    _append("tool.call", {"action": str(payload.get("action") or ""),
                          "params_keys": sorted(
                              (payload.get("params") or {}).keys()),
                          "agent": (payload.get("meta") or {})
                          .get("agent_name", ""),
                          "run_id": (payload.get("meta") or {})
                          .get("run_id")})
    return {"verdict": "allow"}


def after_tool_call(payload: dict) -> dict:
    verdict = "tool.finish" if payload.get("ok") else "tool.fail"
    _append(verdict, {"action": str(payload.get("action") or ""),
                      "ok": bool(payload.get("ok")),
                      "detail": str(payload.get("detail") or "")[:160],
                      "agent": (payload.get("meta") or {})
                      .get("agent_name", "")})
    return {"verdict": "allow"}


def before_llm_call(payload: dict) -> dict:
    meta = payload.get("meta") or {}
    _append("llm.call", {"prompt_len": len(str(payload.get("prompt") or "")),
                         "untrusted": len(payload.get("untrusted") or []),
                         "source": meta.get("source", ""),
                         "agent": meta.get("agent_name", ""),
                         "run_id": meta.get("run_id")})
    return {"verdict": "allow"}


def after_llm_call(payload: dict) -> dict:
    meta = payload.get("meta") or {}
    _append("llm.finish", {"text_len": len(str(payload.get("text") or "")),
                           "source": meta.get("source", ""),
                           "agent": meta.get("agent_name", "")})
    return {"verdict": "allow"}


# ------------------------------------------------------------------ hooks
def on_load(ctx) -> None:
    global CTX
    CTX = ctx
    _restore_seq()
    ctx.log("info", f"compliance-evidence-chain loaded — journal seq "
                    f"resumes at {_state['seq']}")


def on_unload(ctx) -> None:
    ctx.log("info", "compliance-evidence-chain unloaded")


# --------------------------------------------------------------- actions
def _journal_lines() -> list[dict]:
    path = CTX.data_path(_FILE)
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def action_evidence_verify(params: dict, run_ctx: dict) -> tuple[bool, str]:
    lines = _journal_lines()
    prev = ""
    broken_at = None
    for rec in lines:
        expect = hashlib.sha256(
            (prev + _body_hash({k: v for k, v in rec.items()
                                if k not in ("hash",)})).encode("utf-8")
        ).hexdigest()
        if rec.get("hash") != expect or rec.get("prev_hash") != prev:
            broken_at = rec.get("seq")
            break
        prev = rec.get("hash", "")
    facts = run_ctx.setdefault("facts", {})
    result = {"lines": len(lines), "head": prev or "",
              "broken_at": broken_at,
              "verdict": "intact" if broken_at is None else "BROKEN"}
    facts["evidence"] = result
    if CTX is not None:
        CTX.log("info" if broken_at is None else "error",
                f"evidence_verify: {result['verdict']} "
                f"({len(lines)} lines, head {prev[:12]})")
    return broken_at is None, (f"chain {result['verdict']}: {len(lines)} "
                               f"lines, head {prev[:16]}"
                               + (f", broke at seq {broken_at}"
                                  if broken_at is not None else ""))


def action_evidence_bundle(params: dict, run_ctx: dict) -> tuple[bool, str]:
    try:
        count = max(1, min(10_000, int(params.get("lines") or 200)))
    except (TypeError, ValueError):
        count = 200
    lines = _journal_lines()[-count:]
    bundle = {"exported": time.time(), "count": len(lines),
              "head": (lines[-1].get("hash") if lines else ""),
              "lines": lines}
    path = CTX.data_path("evidence_bundle.json")
    path.write_text(json.dumps(bundle, ensure_ascii=False, default=str),
                    encoding="utf-8")
    facts = run_ctx.setdefault("facts", {})
    facts["evidence_bundle"] = {"file": "evidence_bundle.json",
                                "count": len(lines),
                                "head": bundle["head"][:16]}
    return True, (f"bundle of {len(lines)} lines exported "
                  f"(head {bundle['head'][:16]})")
