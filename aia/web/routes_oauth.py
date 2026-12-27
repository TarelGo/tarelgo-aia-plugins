"""TarelGo AIA — OAuth admin surface + public token endpoints (v0.9.99).

Panel side (inside the hidden panel, session + CSRF — the Guard enforces
both before any of these handlers run):
  GET  /oauth                       — clients, tokens snapshot, publisher key
  POST /oauth/clients               — register a public PKCE client
  POST /oauth/clients/{id}/delete   — delete a client (its tokens die)
  GET  /oauth/authorize             — the consent page (admin-only by design:
        an external agent can NEVER self-authorize; a human clicks Approve)
  POST /oauth/authorize/consent     — approve/deny -> code -> redirect (or an
        out-of-band page when the client registered the oob URI)

Public side (no session; standard OAuth endpoints must be reachable by the
external agent directly):
  GET  /.well-known/tarelgo-door.json — TGS-5 discovery document
        (tarelgo-agent-door/1.0): which doors exist, whether the OAuth
        surface stands. The consent surface is NEVER advertised — in the
        admin-consent model the human approves inside the hidden panel.
  POST /api/oauth/token             — authorization_code + PKCE, refresh
  POST /api/oauth/revoke            — RFC 7009

All authorization decisions are audited (audit log + event bell).
"""
import json
import urllib.parse

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse

from .. import config, db, oauth, skills
from .app import PANEL, audit, check_csrf, form_of, render

router = APIRouter()          # panel-side, mounted under PANEL
public_router = APIRouter()   # public-side, mounted as-is (/api/oauth/*)


# ------------------------------------------------------------------ panel
@router.get("/oauth")
def oauth_page(request: Request):
    return render(request, "oauth.html", {
        "nav": "oauth",
        "clients": list(oauth.clients().values()),
        "tokens": oauth.active_tokens_summary(),
        "scopes": oauth.SCOPES,
        "on": config.OAUTH_ON,
        "caps": {"access_ttl_min": oauth.ACCESS_TTL_MIN,
                 "refresh_ttl_days": oauth.REFRESH_TTL_DAYS,
                 "max_tokens_day": oauth.MAX_TOKENS_PER_CLIENT_DAY,
                 "max_api_day": oauth.MAX_API_CALLS_DAY},
    })


@router.post("/oauth/clients")
async def oauth_client_register(request: Request):
    form = await form_of(request)
    if not check_csrf(request, form):
        return _redirect_err("CSRF token mismatch")
    uris = [u for u in (form.get("redirect_uris") or "").replace("\r", "").split("\n") if u.strip()]
    scopes = [k for k in oauth.SCOPES if form.get(f"scope_{k.replace(':', '_')}")]
    try:
        rec = oauth.register_client(form.get("name", ""), uris, scopes)
        audit(request, "oauth.client.register", f"{rec['client_id']} ({rec['name']})")
        return RedirectResponse(PANEL + f"/oauth?msg=client+{rec['client_id']}+registered",
                                status_code=302)
    except oauth.OAuthError as exc:
        return _redirect_err(str(exc))


@router.post("/oauth/clients/{client_id}/delete")
async def oauth_client_delete(request: Request, client_id: str):
    form = await form_of(request)
    if not check_csrf(request, form):
        return _redirect_err("CSRF token mismatch")
    oauth.delete_client(client_id)
    audit(request, "oauth.client.delete", client_id)
    return RedirectResponse(PANEL + "/oauth?msg=client+deleted", status_code=302)


@router.get("/oauth/authorize")
def oauth_authorize(request: Request):
    """The consent page. Requires the admin session (Guard). Any validation
    failure redirects back with a readable error — never auto-grants."""
    if not config.OAUTH_ON:
        return _redirect_err("OAuth is disabled (TARELGO_OAUTH=0)")
    p = request.query_params
    try:
        rec, scopes = oauth.validate_authorize_request(
            p.get("client_id", ""), p.get("redirect_uri", ""),
            p.get("scope", ""), p.get("code_challenge", ""),
            p.get("code_challenge_method", ""))
    except oauth.OAuthError as exc:
        return _redirect_err(f"OAuth authorize refused: {exc}")
    return render(request, "oauth_consent.html", {
        "nav": "oauth",
        "client": rec,
        "scopes": [{"key": s, "desc": oauth.SCOPES[s]} for s in scopes],
        "redirect_uri": p.get("redirect_uri", ""),
        "state": p.get("state", ""),
        "code_challenge": p.get("code_challenge", ""),
        "scope_str": " ".join(scopes),
    })


@router.post("/oauth/authorize/consent")
async def oauth_consent_submit(request: Request):
    form = await form_of(request)
    if not check_csrf(request, form):
        return _redirect_err("CSRF token mismatch")
    decision = form.get("decision", "")
    p = {k: form.get(k, "") for k in ("client_id", "redirect_uri", "state",
                                      "code_challenge", "scope_str")}
    rec = oauth.clients().get(p["client_id"])
    if not rec:
        return _redirect_err("unknown client")
    if decision != "approve":
        audit(request, "oauth.consent.deny", f"{rec['name']} ({rec['client_id']})")
        sep = "&" if "?" in p["redirect_uri"] else "?"
        return RedirectResponse(f"{p['redirect_uri']}{sep}error=access_denied"
                                f"&state={urllib.parse.quote(p['state'])}", status_code=302)
    try:
        code = oauth.issue_code(rec, p["redirect_uri"], p["scope_str"].split(),
                                p["code_challenge"])
    except oauth.OAuthError as exc:
        return _redirect_err(f"code not issued: {exc}")
    audit(request, "oauth.consent.approve",
          f"{rec['name']} ({rec['client_id']}) scopes: {p['scope_str']}")
    if p["redirect_uri"] == "urn:ietf:wg:oauth:2.0:oob":
        # Out-of-band: the admin copies the code to the external agent.
        return render(request, "oauth_consent.html", {
            "nav": "oauth", "client": rec, "scopes": [], "redirect_uri": "",
            "state": "", "code_challenge": "", "scope_str": "",
            "oob_code": code})
    sep = "&" if "?" in p["redirect_uri"] else "?"
    return RedirectResponse(f"{p['redirect_uri']}{sep}code={code}"
                            f"&state={urllib.parse.quote(p['state'])}", status_code=302)


def _redirect_err(text: str) -> RedirectResponse:
    return RedirectResponse(PANEL + "/oauth?err=" + urllib.parse.quote(text),
                            status_code=302)


# ------------------------------------------------------------------ public
def _oauth_error(err: str, status: int = 400, desc: str = "") -> JSONResponse:
    body = {"error": err}
    if desc:
        body["error_description"] = desc[:200]
    return JSONResponse(body, status_code=status)


@public_router.get("/.well-known/tarelgo-door.json")
def oauth_discovery(request: Request):
    """The TGS-5 discovery document (tarelgo-agent-door/1.0). One
    unauthenticated GET teaches an external agent which doors exist and
    whether the OAuth surface stands (TARELGO_OAUTH=0 -> oauth_enabled
    false and no endpoint URLs). It never advertises the consent surface:
    in the admin-consent model the human approves INSIDE the hidden panel,
    so the document carries only the public token/revocation endpoints and
    the out-of-band code URI."""
    base = (config.PUBLIC_URL or str(request.base_url)).rstrip("/")
    doc = {
        "format": "tarelgo-agent-door/1.0",
        "server": "tarelgo-aia",
        "version": config.VERSION,
        "oauth_enabled": bool(config.OAUTH_ON),
        "authorization": "admin-consent",
        "oob_code_uri": "urn:ietf:wg:oauth:2.0:oob",
        "skill_pack": skills.SKILLS_API_VERSION,
        "skills_format": skills.FORMAT_TAG,
        "artifact_format": skills.ARTIFACT_FORMAT,
    }
    if config.OAUTH_ON:
        doc.update({
            "api_base": base + "/api/v1",
            "token_endpoint": base + "/api/oauth/token",
            "revocation_endpoint": base + "/api/oauth/revoke",
            "scopes": dict(oauth.SCOPES),
            "caps": {"access_ttl_min": oauth.ACCESS_TTL_MIN,
                     "refresh_ttl_days": oauth.REFRESH_TTL_DAYS,
                     "max_tokens_day": oauth.MAX_TOKENS_PER_CLIENT_DAY,
                     "max_api_day": oauth.MAX_API_CALLS_DAY},
        })
    return JSONResponse(doc)


@public_router.post("/api/oauth/token")
async def oauth_token(request: Request):
    if not config.OAUTH_ON:
        return _oauth_error("access_denied", 404)
    ip = request.client.host if request.client else "-"
    if config.IP_ALLOWLIST and ip not in config.IP_ALLOWLIST:
        return _oauth_error("access_denied", 403)
    form = dict(await request.form())
    grant = form.get("grant_type", "")
    client_id = form.get("client_id", "")
    try:
        if grant == "authorization_code":
            out = oauth.exchange_code(form.get("code", ""), client_id,
                                      form.get("redirect_uri", ""),
                                      form.get("code_verifier", ""))
        elif grant == "refresh_token":
            out = oauth.refresh(form.get("refresh_token", ""), client_id)
        else:
            return _oauth_error("unsupported_grant_type")
    except oauth.OAuthError as exc:
        db.event("warn", "oauth", f"token request refused for client {client_id or '?'}: {exc}")
        return _oauth_error("invalid_grant", 400, str(exc))
    return JSONResponse(out)


@public_router.post("/api/oauth/revoke")
async def oauth_revoke(request: Request):
    form = dict(await request.form())
    existed = oauth.revoke_token(form.get("token", ""))
    ip = request.client.host if request.client else "-"
    audit_form_client = form.get("client_id", "?")
    db.event("info", "oauth", f"revoke requested by client {audit_form_client} "
                              f"({ip}) — token existed: {existed}")
    # RFC 7009: 200 even when the token was already invalid.
    return JSONResponse({"ok": True})
