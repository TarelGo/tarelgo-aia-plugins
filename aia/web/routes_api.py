"""TarelGo AIA — the /api/v1 doors for EXTERNAL agents (v0.9.99, OAuth 2.1).

One bearer-token surface outside the hidden panel. Every route:

  - authenticates with an OAuth access token (scope-gated, 15-min TTL);
  - applies the IP allowlist (same knob as the panel);
  - counts against the client's daily call cap (Unbounded Consumption);
  - audits every call (actor "oauth:<client_id>");
  - answers with OPAQUE errors — the CodeQL #5 discipline applies here
    from day one: no exception text, no internals, ever.

Task submission rides the exact kernel guards plugins use (agent active,
tree validator, per-caller daily cap) by going through a PluginContext with
only the "tasks" permission. Approval verdicts are attributed
"oauth:<client_id>" so the audit trail always shows which outside actor
moved a human decision.

Skill-sharing standard doors: GET /api/v1/skills/{name}/artifact downloads
the signed .tskill distribution file; POST /api/v1/skills/import accepts a
.tskill upload (scope skills:install) — both ride the kernel trust
pipeline, so an external agent can distribute skills but never grant them
trust.

The plugin catalog door (GET /api/v1/plugins, scope plugins:read) serves
the bundled manifests with the count DERIVED at call time — one number for
the docs, the panel and the drift-guard tests to agree on.
"""
import json

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from .. import config, db, oauth, skills
from ..plugins import manager
from ..plugins.context import PluginContext

router = APIRouter()

MAX_EVENTS = 50


def _deny(status: int, code: str) -> JSONResponse:
    resp = JSONResponse({"ok": False, "error": code}, status_code=status)
    if status == 401:
        # RFC 6750 + the brand: every external agent sees WHOSE API refused it.
        resp.headers["WWW-Authenticate"] = 'Bearer realm="TarelGo-AIA"'
    return resp


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "-"


def _guard(request: Request, scope: str):
    """Bearer auth + IP allowlist + daily cap. Returns (client, None) or
    (None, JSONResponse) — the route short-circuits on the second."""
    if not config.OAUTH_ON:
        return None, _deny(404, "not found")
    ip = _client_ip(request)
    if config.IP_ALLOWLIST and ip not in config.IP_ALLOWLIST:
        return None, _deny(403, "forbidden")
    rec, scopes, err = oauth.authenticate_bearer(request.headers.get("authorization", ""))
    if err:
        return None, _deny(401, err)
    if scope not in scopes:
        return None, _deny(403, "scope required: " + scope)
    if not oauth.check_api_cap(rec["client_id"]):
        return None, _deny(429, "daily api cap reached")
    return rec, None


@router.post("/api/v1/me")
async def api_me(request: Request):
    """Handshake: who am I, what may I call. POST (not GET) so a naive
    crawler that never reads a token still gets nothing worth reading."""
    rec, err = _guard(request, "events:read")
    if err:
        return err
    return JSONResponse({"ok": True, "client": rec["name"],
                         "client_id": rec["client_id"],
                         "scopes": rec["scopes"],
                         "api": "tarelgo-aia " + config.VERSION,
                         "skill_pack": skills.SKILLS_API_VERSION,
                         "skills_format": skills.FORMAT_TAG,
                         "artifact_format": skills.ARTIFACT_FORMAT,
                         "plugins": len(manager.catalog())})


@router.post("/api/v1/tasks")
async def api_task_submit(request: Request):
    rec, err = _guard(request, "tasks:submit")
    if err:
        return err
    try:
        body = json.loads((await request.body()).decode("utf-8") or "{}")
        if not isinstance(body, dict):
            raise ValueError
    except ValueError:
        return _deny(400, "invalid_payload")
    agent_id = body.get("agent_id")
    name = str(body.get("name") or "").strip()
    tree = body.get("tree")
    if not isinstance(agent_id, int) or not name or not isinstance(tree, dict):
        return _deny(400, "invalid_payload")
    # The SAME door plugins use: agent-active check, tree validator, kernel
    # guards and the per-caller daily cap — nothing is re-implemented here.
    ctx = PluginContext(f"oauth:{rec['client_id']}", {"tasks": True})
    ok, detail = ctx.tasks_submit(agent_id, name, tree)
    if not ok:
        # detail is a kernel-guard message (safe by construction), still
        # clipped and generic-typed like the ingest door would.
        return JSONResponse({"ok": False, "error": str(detail)[:120]}, status_code=422)
    db.event("info", "oauth",
             f"task submitted via API by '{rec['name']}' ({rec['client_id']}): {str(detail)[:120]}")
    return JSONResponse({"ok": True, "task": str(detail)[:120]})


@router.get("/api/v1/tasks/{task_id}/runs")
async def api_task_runs(request: Request, task_id: int):
    rec, err = _guard(request, "tasks:read")
    if err:
        return err
    row = db.one("SELECT id, name, agent_id FROM tasks WHERE id=?", [task_id])
    if not row:
        return _deny(404, "no such task")
    runs = db.q("SELECT id, status, started_at, finished_at, duration_ms, error "
                "FROM runs WHERE task_id=? ORDER BY id DESC LIMIT 20", [task_id])
    return JSONResponse({"ok": True, "task": dict(row),
                         "runs": [dict(r) for r in runs]})


@router.get("/api/v1/approvals")
async def api_approvals(request: Request):
    rec, err = _guard(request, "approvals:read")
    if err:
        return err
    rows = db.q(
        "SELECT a.id, a.prompt, a.created_at, a.expires_at, a.agent_id, "
        "ag.name AS agent_name FROM approvals a "
        "LEFT JOIN agents ag ON ag.id=a.agent_id "
        "WHERE a.status='pending' ORDER BY a.id")
    return JSONResponse({"ok": True, "approvals": [dict(r) for r in rows]})


@router.post("/api/v1/approvals/{approval_id}/verdict")
async def api_approval_verdict(request: Request, approval_id: int):
    rec, err = _guard(request, "approvals:resolve")
    if err:
        return err
    try:
        body = json.loads((await request.body()).decode("utf-8") or "{}")
        approved = body.get("approved")
        if approved not in (True, False, "true", "false", 1, 0):
            raise ValueError
    except ValueError:
        return _deny(400, "invalid_payload")
    ap = db.one("SELECT id, run_id FROM approvals WHERE id=?", [approval_id])
    if not ap:
        return _deny(404, "no such approval")
    from ..engine import runner
    ok, detail = runner.resume_run(ap["run_id"], bool(approved),
                                   verdict_by=f"oauth:{rec['client_id']}",
                                   approval_id=approval_id)
    return JSONResponse({"ok": bool(ok), "detail": str(detail)[:120]})


@router.get("/api/v1/skills")
async def api_skills(request: Request):
    rec, err = _guard(request, "skills:read")
    if err:
        return err
    out = []
    for rec_skill in skills.list_skills():
        usable = rec_skill["status"] in (skills.S_VERIFIED, skills.S_REVIEWED) \
            and not rec_skill.get("disabled")
        item = {k: rec_skill[k] for k in ("name", "version", "publisher",
                                          "description", "caps", "limits",
                                          "status", "installed_at")}
        item["usable"] = usable
        if usable:
            body = skills.read_body(rec_skill["name"])
            item["body"] = (body or "")[:skills.BODY_LIMIT]
        out.append(item)
    return JSONResponse({"ok": True, "format": skills.FORMAT_TAG,
                         "skill_pack": skills.SKILLS_API_VERSION,
                         "artifact_format": skills.ARTIFACT_FORMAT,
                         "skills": out})


@router.get("/api/v1/skills/{name}/artifact")
async def api_skill_artifact(request: Request, name: str):
    """Download the signed distribution artifact (.tskill) of one skill —
    the EXPORT door of the skill-sharing standard. Same visibility rule as
    the list door: verified/reviewed, not disabled — a quarantined skill's
    bytes never leave the instance through an agent door."""
    rec, err = _guard(request, "skills:read")
    if err:
        return err
    r = skills.get_record(name)
    if not r:
        return _deny(404, "no such skill")
    if r.get("disabled") or r["status"] not in (skills.S_VERIFIED, skills.S_REVIEWED):
        return _deny(403, "skill is not usable")
    try:
        path = skills.export_skill(name, actor=f"oauth:{rec['client_id']}")
        data = path.read_bytes()
    except skills.SkillError:
        return _deny(422, "export refused")
    filename = f"{name}-v{r['version']}{skills.ARTIFACT_SUFFIX}"
    return Response(content=data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/api/v1/skills/import")
async def api_skill_import(request: Request):
    """Import a signed tarelgo-artifact/1.0 file uploaded as raw bytes —
    the IMPORT door of the skill-sharing standard. The kernel trust
    pipeline applies unchanged: tampered artifacts are refused outright,
    unknown publishers land quarantined for the admin review. Errors stay
    opaque (the exception text may quote file names or hashes)."""
    rec, err = _guard(request, "skills:install")
    if err:
        return err
    body = await request.body()
    if not body or len(body) > skills.ARTIFACT_MAX_BYTES:
        return _deny(413, "artifact too large")
    try:
        imported = skills.import_skill_bytes(body, actor=f"oauth:{rec['client_id']}")
    except skills.SkillError:
        return _deny(400, "invalid artifact")
    return JSONResponse({"ok": True, "skill": imported["name"],
                         "version": imported["version"],
                         "status": imported["status"]}, status_code=201)


@router.get("/api/v1/plugins")
async def api_plugins(request: Request):
    """Bundled plugin catalog — read-only, DB-free. The count is DERIVED
    from manifest discovery at call time; it is the same number the panel,
    README and the drift-guard tests read, so a doc that falls behind the
    code fails a test instead of drifting quietly."""
    rec, err = _guard(request, "plugins:read")
    if err:
        return err
    cat = manager.catalog()
    return JSONResponse({"ok": True, "count": len(cat), "plugins": cat})


@router.get("/api/v1/events")
async def api_events(request: Request):
    rec, err = _guard(request, "events:read")
    if err:
        return err
    try:
        n = max(1, min(MAX_EVENTS, int(request.query_params.get("n") or 20)))
    except ValueError:
        n = 20
    rows = db.q("SELECT ts, level, kind, message FROM events ORDER BY id DESC LIMIT ?",
                [n])
    return JSONResponse({"ok": True, "events": [dict(r) for r in rows]})
