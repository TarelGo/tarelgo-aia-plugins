"""TarelGo AIA — Ways Hub doors (v1.3.0, TGF v2.5 §7-§8).

Public, self-registering doors for EXTERNAL participants (tgw_). Same
pattern as routes_federation: one import in aia/web/app.py wires everything
— the panel router under the hidden prefix, the public doors outside it,
and the "/ways" entry in PUBLIC_PATHS.

Mode gate (§1 mode table + §7 opt-in): every door answers
``503 ways_closed`` while ``TARELGO_FEDERATION_MODE != core`` OR
``TARELGO_WAYS_HUB_ENABLED != 1`` — fail-closed, the door never even
admits the node runs a Ways Hub.

Doors:
  GET  /.well-known/tarelgo-ways.json   discovery (opt-in publication)
  POST /ways/v1/invite/redeem           one-shot invitation -> tgw_ + first API key
  GET  /ways/v1/oauth/authorize         OAuth 2.1 start (302 redirect, browser flow)
  POST /ways/v1/oauth/authorize         OAuth 2.1 start (JSON answer, agent flow)
  POST /ways/v1/oauth/token             code/code_verifier + refresh exchange
  POST /ways/v1/oauth/revoke            RFC 7009 revoke
  POST /ways/v1/door                    THE sandbox door (allowlisted, read-only,
                                        via=direct|gate_ai_proxy in the ledger)
  GET  /ways/v1/verify/{tgw}            public verify-URL for an external grant

Panel (owner session, argon2+TOTP guarded like every other panel route):
  POST /federation/ways/invite          steward creates a one-shot invitation
  GET  /federation/ways/invitation/{id} one-time secret view (then it is gone)
  POST /federation/ways/rotate          rotate an API key (grace window applies)
  POST /federation/ways/revoke          kill-switch (P3-16: steward or Architector)
"""
import json
import secrets as _secrets

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse

from .. import config, db, federation, hub, ways
from .app import PANEL, PUBLIC_PATHS, app, audit, form_of, render
from .routes_federation import _client_ip

router = APIRouter()          # panel (PANEL prefix)
public_router = APIRouter()   # public doors, mounted WITHOUT the prefix

# zero-edit integration: the ways doors bypass the hidden-panel Guard
PUBLIC_PATHS.add("/ways")


# ---------------------------------------------------------------- gate
def _closed():
    """503 while the Ways doors are not open (§7: publication is opt-in)."""
    if ways.network_open():
        return None
    return JSONResponse(
        {"ok": False, "error": "ways_closed",
         "detail": "Ways Hub doors are closed — " + (ways.closed_reason()
                   or "enable TARELGO_WAYS_HUB_ENABLED=1 with "
                      "TARELGO_FEDERATION_MODE=core"),
         "ways_version": ways.WAYS_VERSION},
        status_code=503, headers={"Retry-After": "300"})


async def _read_json(request: Request) -> dict:
    raw = await request.body()
    try:
        data = json.loads(raw or b"{}")
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _err(code: str, message: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"ok": False, "error": code, "message": message},
                        status_code=status)


# ---------------------------------------------------------------- discovery
@public_router.get("/.well-known/tarelgo-ways.json")
def ways_well_known():
    refuse = _closed()
    if refuse:
        return refuse
    return JSONResponse(ways.well_known())


# ---------------------------------------------------------------- redeem
@public_router.post("/ways/v1/invite/redeem")
async def ways_redeem(request: Request):
    refuse = _closed()
    if refuse:
        return refuse
    ok_r, retry = ways.rate_limit("ways_redeem", _client_ip(request))
    if not ok_r:
        return JSONResponse({"ok": False, "error": "rate_limited",
                             "retry_after": retry}, status_code=429)
    body = await _read_json(request)
    try:
        out = ways.redeem_invitation(str(body.get("invitation") or ""),
                                     display_name=str(body.get("display_name") or ""),
                                     pubkey=str(body.get("pubkey") or ""))
    except ways.WaysError as exc:
        audit(request, "ways.redeem.failed", str(exc))
        return _err("bad_invitation", str(exc), 400)
    audit(request, "ways.redeem", out["tgw"])
    db.event("info", "ways", f"redeem over the wire: {out['tgw']} ({out['kind']})")
    return JSONResponse(out)


# ---------------------------------------------------------------- oauth
@public_router.post("/ways/v1/oauth/authorize")
async def ways_authorize_json(request: Request):
    refuse = _closed()
    if refuse:
        return refuse
    body = await _read_json(request)
    try:
        out = ways.oauth_authorize(
            str(body.get("client_id") or ""), str(body.get("code_challenge") or ""),
            str(body.get("code_challenge_method") or ""),
            str(body.get("redirect_uri") or ""), str(body.get("scope") or ""))
    except ways.WaysError as exc:
        return _err("bad_authorize", str(exc), 400)
    return JSONResponse({"ok": True, **out})


@public_router.get("/ways/v1/oauth/authorize")
async def ways_authorize_redirect(request: Request):
    """Browser flow: exact-match redirect with ?code=&state=."""
    refuse = _closed()
    if refuse:
        return refuse
    q = request.query_params
    try:
        out = ways.oauth_authorize(
            q.get("client_id") or "", q.get("code_challenge") or "",
            q.get("code_challenge_method") or "",
            q.get("redirect_uri") or "", q.get("scope") or "")
    except ways.WaysError as exc:
        return _err("bad_authorize", str(exc), 400)
    sep = "&" if "?" in (q.get("redirect_uri") or "") else "?"
    return RedirectResponse(q.get("redirect_uri") + sep + "code=" + out["code"]
                            + "&state=" + (q.get("state") or ""),
                            status_code=302)


@public_router.post("/ways/v1/oauth/token")
async def ways_token(request: Request):
    refuse = _closed()
    if refuse:
        return refuse
    ok_r, retry = ways.rate_limit("ways_token", _client_ip(request))
    if not ok_r:
        return JSONResponse({"ok": False, "error": "rate_limited",
                             "retry_after": retry}, status_code=429)
    body = await _read_json(request)
    try:
        if (body.get("grant_type") or "") == "refresh_token":
            out = ways.oauth_refresh(str(body.get("client_id") or ""),
                                     str(body.get("refresh_token") or ""))
        else:
            out = ways.oauth_token(
                str(body.get("client_id") or ""), str(body.get("code") or ""),
                str(body.get("code_verifier") or ""),
                str(body.get("redirect_uri") or ""))
    except ways.WaysError as exc:
        return _err("bad_grant", str(exc), 400)
    return JSONResponse({"ok": True, **out})


@public_router.post("/ways/v1/oauth/revoke")
async def ways_revoke_token(request: Request):
    refuse = _closed()
    if refuse:
        return refuse
    body = await _read_json(request)
    ways.oauth_revoke(str(body.get("token") or ""))
    return JSONResponse({"ok": True})   # RFC 7009: answer ok regardless


# ---------------------------------------------------------------- the door
def _bearer(request: Request) -> str:
    h = request.headers.get("authorization") or ""
    if h.lower().startswith("bearer "):
        return h[7:].strip()
    return (request.headers.get("x-tarelgo-key") or "").strip()


@public_router.post("/ways/v1/door")
async def ways_door(request: Request):
    """The sandbox door. Auth: API key or OAuth bearer. The ledger records
    via=direct|gate_ai_proxy (X-TarelGo-Via header, §8)."""
    refuse = _closed()
    if refuse:
        return refuse
    presented = _bearer(request)
    principal = ways.authenticate_api_key(presented) \
        or ways.authenticate_token(presented)
    if not principal:
        return _err("unauthorized", "valid API key or bearer token required", 401)
    body = await _read_json(request)
    action = str(body.get("action") or "")
    params = body.get("params") if isinstance(body.get("params"), dict) else {}
    via = (request.headers.get("x-tarelgo-via") or "direct").strip().lower()
    try:
        ok, result = ways.door_call(principal, action, params, via=via)
    except ways.PermissionDenied as exc:
        audit(request, "ways.door.denied", f"{principal['tgw']} {action}")
        return _err("forbidden", str(exc), 403)
    except ways.WaysError as exc:
        return _err("bad_request", str(exc), 400)
    if not ok:
        return JSONResponse({"ok": False, **result}, status_code=429)
    return JSONResponse({"ok": True, "action": action, "result": result})


# ---------------------------------------------------------------- verify
@public_router.get("/ways/v1/verify/{tgw}")
def ways_verify(tgw: str, request: Request):
    refuse = _closed()
    if refuse:
        return refuse
    ok_r, retry = ways.rate_limit("ways_verify", _client_ip(request))
    if not ok_r:
        return JSONResponse({"ok": False, "error": "rate_limited",
                             "retry_after": retry}, status_code=429)
    status, body = ways.verify_public(tgw)
    return JSONResponse(body, status_code=status)


# ---------------------------------------------------------------- panel
@router.post("/federation/ways/invite")
async def panel_ways_invite(request: Request):
    form = await form_of(request)
    kind = (form.get("kind") or "").strip()
    scopes = [s for s in (form.get("scopes") or "").replace(",", " ").split() if s]
    try:
        inv = ways.create_invitation(
            kind, redirect_uri=(form.get("redirect_uri") or "").strip(),
            scopes=scopes, display_name=(form.get("display_name") or "").strip(),
            created_by="owner")
    except ways.WaysError as exc:
        return RedirectResponse(PANEL + f"/federation?err={str(exc).replace(' ', '+')}",
                                status_code=302)
    audit(request, "ways.invite", kind)
    view_id = _secrets.token_urlsafe(16)
    _NEW_INVITATIONS[view_id] = inv
    return RedirectResponse(PANEL + f"/federation?invitation={view_id}",
                            status_code=302)


@router.get("/federation/ways/invitation/{view_id}")
async def panel_ways_invitation(view_id: str, request: Request):
    """ONE-TIME secret view: render once, then drop from memory."""
    inv = _NEW_INVITATIONS.pop(view_id, None)
    if not inv:
        return RedirectResponse(PANEL + "/federation?err=invitation+already+viewed",
                                status_code=302)
    audit(request, "ways.invitation.view", "one-time secret shown")
    return render(request, "ways-invitation.html", {
        "nav": "fed", "inv": inv,
    })


@router.post("/federation/ways/rotate")
async def panel_ways_rotate(request: Request):
    form = await form_of(request)
    tgw, kid = (form.get("tgw") or "").strip(), (form.get("kid") or "").strip()
    try:
        fresh = ways.rotate_api_key(tgw, kid)
    except ways.WaysError as exc:
        return RedirectResponse(PANEL + f"/federation?err={str(exc).replace(' ', '+')}",
                                status_code=302)
    audit(request, "ways.rotate", f"{tgw} {kid}")
    view_id = _secrets.token_urlsafe(16)
    _NEW_INVITATIONS[view_id] = {
        "kind": "api-key rotation", "display_name": tgw,
        "invitation": fresh["api_key"], "kid": fresh["kid"],
        "expires_in_hours": "-", "expires_at": fresh["expires_at"],
        "scopes": []}
    return RedirectResponse(PANEL + f"/federation?invitation={view_id}",
                            status_code=302)


@router.post("/federation/ways/revoke")
async def panel_ways_revoke(request: Request):
    form = await form_of(request)
    tgw = (form.get("tgw") or "").strip()
    reason = (form.get("reason") or "").strip()
    try:
        ways.revoke_grant(tgw, by="owner", reason=reason)
    except ways.WaysError as exc:
        return RedirectResponse(PANEL + f"/federation?err={str(exc).replace(' ', '+')}",
                                status_code=302)
    audit(request, "ways.revoke", tgw)
    return RedirectResponse(
        PANEL + f"/federation?msg=Ways+grant+{tgw}+revoked", status_code=302)


# one-time secret views (memory only; a restart simply drops them)
_NEW_INVITATIONS: dict = {}

# --- zero-edit integration: self-registration (same pattern as
# routes_federation). One import in aia/web/app.py is the only kernel edit.
app.include_router(router, prefix=PANEL)
app.include_router(public_router)
