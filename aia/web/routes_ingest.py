"""TarelGo AIA — the /ingest door (Plugin API 1.4, v0.5.0).

One public, token-gated endpoint for INBOUND webhooks:

    POST /ingest/<plugin-name>          Authorization: Bearer <key>
    POST /ingest/<plugin-name>?key=...  (query variant — Discourse webhooks
                                         and friends accept a full URL)

The endpoint belongs to the kernel, but it knows nothing about any specific
integration: it authenticates, caps, parses and hands the event to the
plugin's `on_ingest(ctx, event)` hook. Everything integration-specific
(Discourse HMAC verification, GitHub signatures, hub routing rules) lives in
the plugin, behind the usual capability fences.

Door guarantees (in order):
  404 — no such plugin / disabled / no ingest permission (no door leaks);
  403 — bad bearer key (per-plugin key, Fernet-encrypted at rest);
  413 — body larger than AIA_PLUGIN_INGEST_BODY_CAP (default 64 KB);
  429 — per-plugin daily delivery cap (AIA_PLUGIN_INGESTS_PER_DAY, 500);
  200 — hook accepted the event ({ok: true});
  500 — hook failed or timed out ({ok: false, error: "plugin hook failed
        (ref xxxxxxxx)"}) — callers like Discourse retry on non-2xx, so a
        transient plugin outage never silently eats a webhook. The hook
        error text never reaches the caller: it is logged server-side
        only, correlated by the ref (CWE-209 / CWE-497).

The handler is synchronous: the hook runs on the shared plugin worker pool
with the standard hook timeout (AIA_PLUGIN_HOOK_TIMEOUT_S), so the kernel is
bounded no matter what the plugin does.
"""
import datetime
import json
import time
import uuid

import hmac as hmac_mod
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .. import config, db
from ..plugins import manager

router = APIRouter()


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "-"


def _provided_key(request: Request) -> str:
    auth = (request.headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (request.query_params.get("key") or "").strip()


def _header_dict(request: Request) -> dict:
    out = {}
    for k, v in request.headers.items():
        out[k.lower()] = v[:300]
    return out


@router.post("/ingest/{name}")
async def ingest(name: str, request: Request):
    started = time.time()
    row = db.one("SELECT enabled, permissions FROM plugins WHERE name=?", [name])
    if not row or not row["enabled"]:
        return JSONResponse({"ok": False, "error": "unknown plugin"},
                            status_code=404)
    try:
        declares_ingest = bool(
            json.loads(row["permissions"] or "{}").get("ingest"))
    except ValueError:
        declares_ingest = False
    if not declares_ingest or not manager.is_loaded(name):
        return JSONResponse({"ok": False, "error": "unknown plugin"},
                            status_code=404)

    try:
        expected = manager.ingest_key(name)
    except ValueError:
        return JSONResponse({"ok": False, "error": "unknown plugin"},
                            status_code=404)
    if not hmac_mod.compare_digest(_provided_key(request), expected):
        db.event("warn", "ingest",
                 f"rejected webhook for '{name}' from {_client_ip(request)}: bad key")
        return JSONResponse({"ok": False, "error": "bad key"}, status_code=403)

    raw = await request.body()
    if len(raw) > config.PLUGIN_INGEST_BODY_CAP:
        return JSONResponse(
            {"ok": False,
             "error": f"body too large (cap {config.PLUGIN_INGEST_BODY_CAP} bytes)"},
            status_code=413)

    today = datetime.date.today().isoformat()
    cap_key = f"ingest_count:{name}:{today}"
    used = int(db.kv_get(cap_key) or 0)
    if used >= config.PLUGIN_INGESTS_PER_DAY:
        db.event("warn", "ingest",
                 f"daily ingest cap reached for '{name}' ({used}/"
                 f"{config.PLUGIN_INGESTS_PER_DAY}) — delivery refused")
        return JSONResponse(
            {"ok": False,
             "error": f"daily ingest cap reached ({config.PLUGIN_INGESTS_PER_DAY})"},
            status_code=429)
    db.kv_set(cap_key, str(used + 1))

    parsed = None
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        parsed = None
    try:
        raw_text = raw.decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001 — decode with replace never fails
        raw_text = ""

    event = {
        "plugin": name,
        "ts": datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "ip": _client_ip(request),
        "headers": _header_dict(request),
        "query": dict(request.query_params),
        "json": parsed,
        "raw_text": raw_text,
    }

    ok, detail = manager.ingest(name, event)
    took_ms = int((time.time() - started) * 1000)
    if ok:
        db.event("info", "ingest",
                 f"webhook for '{name}' accepted from {event['ip']} "
                 f"({len(raw)} bytes, {took_ms} ms)")
        return JSONResponse({"ok": True, "detail": detail})
    # The hook error stays in the server-side event log only (full text,
    # truncated to 200 chars); the caller gets an opaque reason plus a
    # correlation ref. Exception text can carry file paths, internal host
    # names or secret fragments — never echo it to the door (CWE-209/497).
    ref = uuid.uuid4().hex[:8]
    db.event("error", "ingest",
             f"webhook for '{name}' FAILED [ref {ref}]: {str(detail)[:200]}")
    return JSONResponse(
        {"ok": False, "error": f"plugin hook failed (ref {ref})"},
        status_code=500)


@router.get("/ingest/{name}")
def ingest_get(name: str):
    return JSONResponse(
        {"ok": False,
         "error": "POST JSON (or any body) with the plugin's bearer key"},
        status_code=405)
