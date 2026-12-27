"""TarelGo AIA — Forge panel routes (the thin kernel mount for plugin-forge).

Forge is the visual plugin constructor: the plugin owns the logic
(plugins/plugin-forge/forge_core.py) and its fs-jailed actions; THIS module
only mounts the admin UI under the hidden panel. Session + CSRF are enforced
by the Guard (everything below lives under PANEL); graph JSON travels as a
form field (``payload``) so the kernel's CSRF contract stays untouched —
no new auth model, no /api/* surface (that prefix belongs to OAuth).

  GET  {PANEL}/forge                — the canvas (vanilla JS + SVG)
  GET  {PANEL}/forge/static/*       — assets (mounted only when the plugin exists)
  GET  {PANEL}/forge/api/state      — templates, saved graphs, plugin facts
  POST {PANEL}/forge/api/save       — save a graph (data/forge/<name>.json)
  POST {PANEL}/forge/api/autosave   — silent save (no bell entry)
  POST {PANEL}/forge/api/load       — load a graph by name
  POST {PANEL}/forge/api/validate   — validate, return findings
  POST {PANEL}/forge/api/preview    — render files in memory (no disk)
  POST {PANEL}/forge/api/export     — zip of the generated package (download)
  POST {PANEL}/forge/api/install    — write the package: forge-out jail, or
                                      plugins/ when allow_install_into_plugins
                                      is on (admin-deliberate, audited, never
                                      overwrites without force)
  POST {PANEL}/forge/api/trail      — export the graph as tarelgo-trail/1.0

Every mutation is audited in the event bell (who, name, path, manifest hash).
"""
import importlib.util
import io
import json
import pathlib
import zipfile
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .. import config, db, security
from .app import PANEL, form_of, render, templates

router = APIRouter()

FORGE_PLUGIN = "plugin-forge"
FORGE_DIR = Path(config.PLUGINS_DIR) / FORGE_PLUGIN
FORGE_STATIC = FORGE_DIR / "static"
GRAPHS_DIR = config.DATA_DIR / "forge"
GRAPH_NAME_RE = __import__("re").compile(r"^[a-z][a-z0-9-]{1,31}$")

_core_cache: tuple[float, object] | None = None


def forge_available() -> bool:
    """The kernel flag AND the plugin present AND enabled by the admin."""
    if not config.FORGE_ON:
        return False
    if not (FORGE_DIR / "plugin.yaml").is_file():
        return False
    row = db.one("SELECT enabled FROM plugins WHERE name=?", [FORGE_PLUGIN])
    return bool(row and row["enabled"])


def _csrf_ok(request: Request, token: str) -> bool:
    sess = getattr(request.state, "sess", None)
    if not sess:
        return False
    return bool(token) and token == security.csrf_for_session(sess)


def _core():
    """Load the plugin's forge_core.py by path, cached with an mtime check."""
    global _core_cache  # noqa: PLW0603
    path = FORGE_DIR / "forge_core.py"
    mtime = path.stat().st_mtime if path.is_file() else 0.0
    if _core_cache and _core_cache[0] == mtime:
        return _core_cache[1]
    spec = importlib.util.spec_from_file_location("forge_core_kernel", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _core_cache = (mtime, module)
    return module


def _cfg(key: str, default: str) -> str:
    """One of the plugin's declared config keys: manifest default, then the
    admin's saved override (the same kv the Plugins page writes)."""
    try:
        import yaml
        manifest = yaml.safe_load((FORGE_DIR / "plugin.yaml").read_text(encoding="utf-8"))
        for c in (manifest.get("permissions", {}) or {}).get("config", []) or []:
            if c.get("key") == key:
                return db.kv_get(f"plugin_config:{FORGE_PLUGIN}:{key}",
                                 str(c.get("default", default)))
    except Exception:  # noqa: BLE001 — a broken manifest must not 500 the panel
        pass
    return default


def _graph_payload(form: dict):
    raw = form.get("payload") or ""
    try:
        graph = json.loads(raw)
    except ValueError:
        return None
    return graph if isinstance(graph, dict) else None


def _save_graph(name: str, graph: dict, actor: str, quiet: bool = False) -> str:
    GRAPHS_DIR.mkdir(parents=True, exist_ok=True)
    path = GRAPHS_DIR / f"{name}.json"
    path.write_text(json.dumps(graph, ensure_ascii=False, indent=1), encoding="utf-8")
    if not quiet:
        db.event("info", "forge", f"graph '{name}' saved by {actor} "
                                  f"({len(graph.get('nodes', []))} nodes)")
    return str(path)


def _err(status: int, code: str) -> JSONResponse:
    return JSONResponse({"ok": False, "error": code}, status_code=status)


def _deny_if_unavailable():
    return JSONResponse({"ok": False, "error": "forge unavailable"}, status_code=404)


# ------------------------------------------------------------------ the page
@router.get("/forge")
def forge_page(request: Request):
    if not forge_available():
        return HTMLResponse("Not found", status_code=404)
    sess = getattr(request.state, "sess", None)
    index = FORGE_STATIC / "index.html"
    tpl = templates.env.from_string(index.read_text(encoding="utf-8"))
    return HTMLResponse(tpl.render(
        panel=PANEL, version=config.VERSION,
        csrf=security.csrf_for_session(sess) if sess else "",
        max_nodes=_cfg("max_nodes", "200")))


def mount_static(app) -> None:
    """Called from app.py after the router include: serve the plugin's
    static assets under the hidden panel (session-guarded like every
    panel asset). No-op when the plugin folder is absent."""
    if FORGE_STATIC.is_dir():
        app.mount(f"{PANEL}/forge/static",
                  StaticFiles(directory=str(FORGE_STATIC)), name="forge-static")


# ----------------------------------------------------------------- JSON API
@router.get("/forge/api/state")
def forge_state(request: Request):
    if not forge_available():
        return _deny_if_unavailable()
    saved = []
    if GRAPHS_DIR.exists():
        for p in sorted(GRAPHS_DIR.glob("*.json")):
            saved.append(p.stem)
    core = _core()
    return JSONResponse({
        "ok": True, "version": config.VERSION, "forge": core.FORGE_VERSION,
        "templates": {t: core.template_graph(t) for t in core.TEMPLATES},
        "saved": saved,
        "node_types": list(core.NODE_TYPES),
        "allow_install": _cfg("allow_install_into_plugins", "false") == "true",
        "publisher_id": _cfg("publisher_id", "tarelgo"),
    })


@router.post("/forge/api/save")
async def forge_save(request: Request):
    if not forge_available():
        return _deny_if_unavailable()
    form = await form_of(request)
    if not _csrf_ok(request, form.get("_csrf", "")):
        return _err(403, "csrf_mismatch")
    name = str(form.get("name") or "").strip()
    if not GRAPH_NAME_RE.match(name):
        return _err(400, "bad_name")
    graph = _graph_payload(form)
    if graph is None:
        return _err(400, "invalid_payload")
    graph["name"] = name
    path = _save_graph(name, graph, "panel")
    return JSONResponse({"ok": True, "saved": path})


@router.post("/forge/api/autosave")
async def forge_autosave(request: Request):
    if not forge_available():
        return _deny_if_unavailable()
    form = await form_of(request)
    if not _csrf_ok(request, form.get("_csrf", "")):
        return _err(403, "csrf_mismatch")
    name = str(form.get("name") or "").strip()
    if not GRAPH_NAME_RE.match(name):
        return _err(400, "bad_name")
    graph = _graph_payload(form)
    if graph is None:
        return _err(400, "invalid_payload")
    graph["name"] = name
    _save_graph(name, graph, "autosave", quiet=True)
    return JSONResponse({"ok": True})


@router.post("/forge/api/load")
async def forge_load(request: Request):
    if not forge_available():
        return _deny_if_unavailable()
    form = await form_of(request)
    if not _csrf_ok(request, form.get("_csrf", "")):
        return _err(403, "csrf_mismatch")
    name = str(form.get("name") or "").strip()
    if not GRAPH_NAME_RE.match(name):
        return _err(400, "bad_name")
    path = GRAPHS_DIR / f"{name}.json"
    if not path.is_file():
        return _err(404, "no_such_graph")
    try:
        graph = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return _err(500, "graph_corrupt")
    return JSONResponse({"ok": True, "graph": graph})


@router.post("/forge/api/validate")
async def forge_validate(request: Request):
    if not forge_available():
        return _deny_if_unavailable()
    form = await form_of(request)
    if not _csrf_ok(request, form.get("_csrf", "")):
        return _err(403, "csrf_mismatch")
    graph = _graph_payload(form)
    if graph is None:
        return _err(400, "invalid_payload")
    core = _core()
    findings = core.validate_graph(graph, max_nodes=int(_cfg("max_nodes", "200") or 200))
    return JSONResponse({"ok": True, "findings": findings,
                         "forgeable": not any(f["level"] == "error" for f in findings)})


@router.post("/forge/api/preview")
async def forge_preview(request: Request):
    if not forge_available():
        return _deny_if_unavailable()
    form = await form_of(request)
    if not _csrf_ok(request, form.get("_csrf", "")):
        return _err(403, "csrf_mismatch")
    graph = _graph_payload(form)
    if graph is None:
        return _err(400, "invalid_payload")
    core = _core()
    try:
        files = core.render_files(graph, publisher_id=_cfg("publisher_id", "tarelgo"))
    except core.ForgeError as exc:
        return JSONResponse({"ok": False, "error": "invalid_graph",
                             "findings": exc.findings}, status_code=422)
    return JSONResponse({"ok": True,
                         "files": [{"path": k, "size": len(v), "content": v}
                                   for k, v in sorted(files.items())]})


@router.post("/forge/api/export")
async def forge_export(request: Request):
    if not forge_available():
        return _deny_if_unavailable()
    form = await form_of(request)
    if not _csrf_ok(request, form.get("_csrf", "")):
        return _err(403, "csrf_mismatch")
    graph = _graph_payload(form)
    if graph is None:
        return _err(400, "invalid_payload")
    core = _core()
    try:
        blob = core.zip_package(graph, publisher_id=_cfg("publisher_id", "tarelgo"))
    except core.ForgeError as exc:
        return JSONResponse({"ok": False, "error": "invalid_graph",
                             "findings": exc.findings}, status_code=422)
    name = str(graph.get("name") or "plugin")
    db.event("info", "forge", f"package '{name}' exported as zip by panel")
    return Response(blob, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{name}-forge.zip"'})


@router.post("/forge/api/trail")
async def forge_trail(request: Request):
    if not forge_available():
        return _deny_if_unavailable()
    form = await form_of(request)
    if not _csrf_ok(request, form.get("_csrf", "")):
        return _err(403, "csrf_mismatch")
    graph = _graph_payload(form)
    if graph is None:
        return _err(400, "invalid_payload")
    core = _core()
    try:
        trail = core.trail_export(graph)
    except core.ForgeError as exc:
        return JSONResponse({"ok": False, "error": "not_exportable",
                             "findings": exc.findings}, status_code=422)
    return JSONResponse({"ok": True, "trail": trail})


@router.post("/forge/api/install")
async def forge_install(request: Request):
    """Write the generated package. Default destination: the forge-out jail
    (data/plugins/plugin-forge/forge-out/<name>/). plugins/ requires the
    allow_install_into_plugins switch AND never overwrites an existing
    plugin without force. Audited either way."""
    if not forge_available():
        return _deny_if_unavailable()
    form = await form_of(request)
    if not _csrf_ok(request, form.get("_csrf", "")):
        return _err(403, "csrf_mismatch")
    graph = _graph_payload(form)
    if graph is None:
        return _err(400, "invalid_payload")
    core = _core()
    force = str(form.get("force") or "").lower() in ("1", "true", "yes")
    name = str(graph.get("name") or "")
    into_plugins = _cfg("allow_install_into_plugins", "false") == "true"
    if into_plugins:
        dest_root = Path(config.PLUGINS_DIR)
        if (dest_root / name).exists() and not force:
            return JSONResponse({"ok": False, "error": "exists",
                                 "detail": f"plugins/{name} already exists — use Force "
                                           "to overwrite (audited)"}, status_code=409)
    else:
        dest_root = config.DATA_DIR / "plugins" / FORGE_PLUGIN / "forge-out"
    dest_root.mkdir(parents=True, exist_ok=True)
    try:
        result = core.write_package(graph, dest_root, overwrite=force)
    except core.ForgeError as exc:
        code = "duplicate_name" if any(f["code"] == "duplicate_name" for f in exc.findings) \
            else "invalid_graph"
        return JSONResponse({"ok": False, "error": code,
                             "findings": exc.findings}, status_code=409)
    db.event("warn" if into_plugins else "info", "forge",
             f"package '{result['name']}' INSTALLED into {result['dir']} by panel "
             f"({len(result['files'])} files, manifest {result['manifest_sha256'][:12]})"
             + (" — Rescan the Plugins page to load it" if into_plugins else ""))
    return JSONResponse({"ok": True, "installed": result,
                         "into_plugins": into_plugins,
                         "rescan_needed": into_plugins})


@router.post("/forge/api/delete")
async def forge_delete(request: Request):
    if not forge_available():
        return _deny_if_unavailable()
    form = await form_of(request)
    if not _csrf_ok(request, form.get("_csrf", "")):
        return _err(403, "csrf_mismatch")
    name = str(form.get("name") or "").strip()
    if not GRAPH_NAME_RE.match(name):
        return _err(400, "bad_name")
    path = GRAPHS_DIR / f"{name}.json"
    if not path.is_file():
        return _err(404, "no_such_graph")
    path.unlink()
    db.event("info", "forge", f"graph '{name}' deleted by panel")
    return JSONResponse({"ok": True})
