"""TarelGo AIA — Skills admin surface (v0.9.99).

The skills lifecycle lives here, behind the hidden panel (session + CSRF):
  GET  /skills                     — registry + review queue + trust store
  POST /skills/import              — import a bundle directory from the server
                                     fs (default: data/skills_inbox/<name>,
                                     the drop zone for `scp`-ed packs)
  POST /skills/{name}/export       — write the signed distribution artifact
                                     (.tskill, tarelgo-artifact/1.0) into
                                     data/skills_outbox/
  POST /skills/import-artifact     — import a .tskill artifact from the
                                     data/skills_inbox drop zone (tampered
                                     artifacts are refused outright)
  POST /skills/{name}/review       — accept-after-review (the HITL gate for
                                     unsigned / unknown-publisher skills)
  POST /skills/{name}/disable      — soft off (agents get nothing)
  POST /skills/{name}/enable
  POST /skills/{name}/remove       — gone from disk and registry
  POST /skills/trust               — pin a publisher public key (ed25519)
  POST /skills/{name}/verify       — re-verify a quarantined skill after
                                     pinning its publisher

Agents never call any of these. The agent-facing read path is the kernel
action `skill_use` and the OAuth door /api/v1/skills — both strictly
read-only; the artifact exchange doors for external agents live in
routes_api.py and never grant trust on their own.
"""
import pathlib

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from .. import config, db, skills
from .app import PANEL, audit, check_csrf, form_of, render

router = APIRouter()


def _redirect(msg: str = "", err: str = "") -> RedirectResponse:
    import urllib.parse
    if err:
        return RedirectResponse(PANEL + "/skills?err=" + urllib.parse.quote(err),
                                status_code=302)
    return RedirectResponse(PANEL + "/skills?msg=" + urllib.parse.quote(msg),
                            status_code=302)


@router.get("/skills")
def skills_page(request: Request):
    inbox = skills.inbox_dir()
    candidates = []
    if inbox.exists():
        for child in sorted(inbox.iterdir()):
            if child.is_dir() and (child / "SKILL.md").is_file():
                candidates.append(child.name)
    artifact_candidates = [p.name for p in sorted(inbox.glob("*" + skills.ARTIFACT_SUFFIX))
                           if p.is_file()]
    return render(request, "skills.html", {
        "nav": "skills",
        "records": skills.list_skills(),
        "usage": skills.usage_today(),
        "candidates": candidates,
        "artifact_candidates": artifact_candidates,
        "publishers": skills.trusted_publishers(),
        "publisher_pub": skills.publisher_public_key_b64(),
        "inbox_dir": str(inbox),
        "outbox_dir": str(skills.outbox_dir()),
    })


@router.post("/skills/import")
async def skills_import(request: Request):
    form = await form_of(request)
    if not check_csrf(request, form):
        return _redirect(err="CSRF token mismatch")
    name = (form.get("name") or "").strip()
    inbox = config.DATA_DIR / "skills_inbox"
    src = (inbox / name).resolve() if name else pathlib.Path(
        (form.get("path") or "").strip())
    # Import is allowed ONLY from the inbox drop zone (and the shipped
    # skills/ folder), never from arbitrary server paths.
    allowed_roots = [inbox.resolve(), config.ROOT / "skills"]
    if not any(src == r or r in src.parents for r in allowed_roots):
        return _redirect(err="import is only allowed from the skills inbox "
                             f"({inbox}) or the shipped skills/ folder")
    try:
        rec = skills.install_from_dir(src, actor="panel")
        audit(request, "skills.import", f"{rec['name']} v{rec['version']} -> {rec['status']}")
        return _redirect(f"skill '{rec['name']}' imported — status {rec['status']}")
    except skills.SkillError as exc:
        return _redirect(err=str(exc))


@router.post("/skills/{name}/export")
async def skills_export(request: Request, name: str):
    form = await form_of(request)
    if not check_csrf(request, form):
        return _redirect(err="CSRF token mismatch")
    try:
        path = skills.export_skill(name, actor="panel")
        audit(request, "skills.export", f"{name} -> {path.name}")
        return _redirect(f"skill '{name}' exported as {path.name} — grab it "
                         f"from {skills.outbox_dir()}")
    except skills.SkillError as exc:
        return _redirect(err=str(exc))


@router.post("/skills/import-artifact")
async def skills_import_artifact(request: Request):
    form = await form_of(request)
    if not check_csrf(request, form):
        return _redirect(err="CSRF token mismatch")
    fname = pathlib.Path(form.get("file") or "").name
    inbox = skills.inbox_dir()
    if not fname.endswith(skills.ARTIFACT_SUFFIX):
        return _redirect(err=f"only {skills.ARTIFACT_SUFFIX} artifacts are accepted")
    src = (inbox / fname).resolve()
    if src.parent != inbox.resolve():
        return _redirect(err="artifact import is only allowed from the skills inbox")
    try:
        rec = skills.import_skill_artifact(src, actor="panel")
        audit(request, "skills.import_artifact",
              f"{rec['name']} v{rec['version']} -> {rec['status']}")
        return _redirect(f"artifact imported: skill '{rec['name']}' — status {rec['status']}")
    except skills.SkillError as exc:
        return _redirect(err=str(exc))


@router.post("/skills/{name}/review")
async def skills_review(request: Request, name: str):
    form = await form_of(request)
    if not check_csrf(request, form):
        return _redirect(err="CSRF token mismatch")
    try:
        skills.review_accept(name, actor="panel")
        audit(request, "skills.review", name)
        return _redirect(f"skill '{name}' accepted after review — agents may use it")
    except skills.SkillError as exc:
        return _redirect(err=str(exc))


@router.post("/skills/{name}/disable")
async def skills_disable(request: Request, name: str):
    form = await form_of(request)
    if not check_csrf(request, form):
        return _redirect(err="CSRF token mismatch")
    try:
        skills.set_disabled(name, True, actor="panel")
        audit(request, "skills.disable", name)
        return _redirect(f"skill '{name}' disabled")
    except skills.SkillError as exc:
        return _redirect(err=str(exc))


@router.post("/skills/{name}/enable")
async def skills_enable(request: Request, name: str):
    form = await form_of(request)
    if not check_csrf(request, form):
        return _redirect(err="CSRF token mismatch")
    try:
        skills.check_integrity(name)  # re-hash before re-enabling
        rec = skills.get_record(name)
        if rec and rec["status"] in (skills.S_VERIFIED, skills.S_REVIEWED):
            skills.set_disabled(name, False, actor="panel")
            audit(request, "skills.enable", name)
            return _redirect(f"skill '{name}' re-enabled")
        return _redirect(err=f"skill '{name}' is {rec['status'] if rec else 'missing'} "
                             f"— review or verify it first")
    except skills.SkillError as exc:
        return _redirect(err=str(exc))


@router.post("/skills/{name}/remove")
async def skills_remove(request: Request, name: str):
    form = await form_of(request)
    if not check_csrf(request, form):
        return _redirect(err="CSRF token mismatch")
    try:
        skills.remove(name, actor="panel")
        audit(request, "skills.remove", name)
        return _redirect(f"skill '{name}' removed")
    except skills.SkillError as exc:
        return _redirect(err=str(exc))


@router.post("/skills/trust")
async def skills_trust(request: Request):
    form = await form_of(request)
    if not check_csrf(request, form):
        return _redirect(err="CSRF token mismatch")
    try:
        skills.trust_publisher(form.get("publisher", ""),
                               form.get("public_key", ""),
                               note=form.get("note", ""))
        audit(request, "skills.trust", form.get("publisher", ""))
        return _redirect(f"publisher '{form.get('publisher', '').strip()}' pinned")
    except skills.SkillError as exc:
        return _redirect(err=str(exc))


@router.post("/skills/{name}/verify")
async def skills_verify(request: Request, name: str):
    form = await form_of(request)
    if not check_csrf(request, form):
        return _redirect(err="CSRF token mismatch")
    try:
        rec = skills.trust_and_verify(name, actor="panel")
        audit(request, "skills.verify", f"{name} by publisher {rec['publisher']}")
        return _redirect(f"skill '{name}' signature verified — status {rec['status']}")
    except skills.SkillError as exc:
        return _redirect(err=str(exc))
