# TarelGo Nest 1.0 — the control plane of the Nest

One dashboard, up to **5 independent TarelGo AIA instances** (hard limit),
one unified NULL1 registry (Temple Issuer), invites with QR, SSO via
self-contained JWT, systemd+venv provisioning, per-instance RAM/CPU
limits, audit everywhere. **The AIA core stays untouched** — Nest lives
next to it, not inside it.

```
Internet → Caddy (443, wildcard TLS *.nest.domain)
   ├── nest.domain            → Nest        (127.0.0.1:9000, this service)
   ├── <slug>.nest.domain     → instance    (127.0.0.1:8001..)  /sso* → Nest
   └── issuer.nest.domain     → Temple Issuer (127.0.0.1:9100, INTERNAL)

Nest ──HTTP──→ Temple Issuer            (owner NULL1 per login)
Instance ──HTTP──→ Temple Issuer        (agent NULL1, temple issuer_mode=remote)
```

- 1 login = 1 instance (enforced); the 6th instance is refused loudly.
- Each instance = its own TGA node of the federation (`tga_xxxxxxxx`).
- Nest is NOT a federation node — it is the nest.

## Data model (nest.db)

`logins` (argon2id, NULL1 owner) · `instances` (slug/port/tga/status) ·
`invites` (one-time token, TTL) · `magic_links` (15 min, one-time) ·
`sessions` (opaque token + CSRF, sliding TTL) · `settings` (limits) ·
`audit` (every action, capped) · `jtis` (SSO replay ledger) ·
`auth_throttle` (rate limit, durable).

## API (cookie session + `X-Nest-CSRF` on mutations)

| Method | Path | Who | What |
|---|---|---|---|
| POST | `/setup` | first boot | create the first admin (once) |
| POST | `/auth/login` | public | argon2id login; 5/min per IP, 10 fails → 15 min lock |
| POST | `/auth/logout` | session | end session |
| POST | `/auth/magic` | admin | mint a magic link (15 min, one-time) |
| POST/GET | `/auth/magic/verify` | public | token → session |
| POST | `/auth/change-password` | session | self-service (forced when `must_change`) |
| POST | `/invites` | admin | `{slug, class, ttl_hours}` → link + QR |
| GET | `/invites/:token` | public | the invite page |
| POST | `/invites/:token/accept` | public | `{password, panel_path}` → login + NULL1 + instance + TGA |
| GET | `/instances` | session | owner: own; admin: all + `n/5` |
| POST | `/instances/:slug/start·stop·restart` | owner/admin | systemctl |
| GET | `/instances/:slug/status` | owner/admin | status, version, disk |
| POST | `/instances/:slug/open` | owner/admin | one-time SSO JWT → redirect |
| DELETE | `/instances/:slug` | admin | stop → archive → remove unit |
| PUT | `/settings/limits` | admin | RAM/CPU/disk limits (rewrites units NOW) |
| PUT | `/settings/instance` | admin | per-instance sso-gate ingest URL |
| POST | `/admin/reset-password` | admin | `mode: temp` (once) or `magic` |
| POST | `/admin/backup` | admin | backup pass now |
| GET | `/audit` | admin | the journal |
| GET | `/sso` | public | the SSO landing (JWT verify + jti burn) |
| GET | `/sso/check` | proxy | variant B forward_auth (204/401) |
| GET | `/health` | public | liveness |

## SSO — how it actually works (kernel untouched)

The AIA kernel has no plugin route extension and no session API (checked
against PLUGIN_API 2.x), so the ТЗ's variant A lands like this:

1. **Open** → Nest mints `JWT` (HS256, `sub/slug/null1/exp=60s/jti`) and
   redirects to `https://<slug>.nest.domain/sso?token=…`.
2. Caddy routes `/sso*` of the instance subdomain to **Nest**, which
   verifies its own signature, checks expiry + slug binding, **burns the
   jti** (a replayed token never lands twice) and serves the landing.
3. If the admin configured the instance's **sso-gate ingest URL**, the
   landing auto-POSTs the token to the instance, where the `sso-gate`
   plugin re-verifies it independently (its own jti ledger) and records
   the grant — the instance-side audit trail.
4. The AIA panel keeps its own kernel login (the core is frozen); the
   owner chose their hidden panel path on the invite, Nest writes it into
   the instance `.env` once and never stores it.
5. **Variant B** (optional, zero plugins): set `cookie_domain:
   ".nest.domain"` in nest.yaml and use the `forward_auth /sso/check`
   snippet from `deploy/Caddyfile.example` — the proxy gates every
   instance request on the Nest session.
6. The JWT is self-contained: with Nest DOWN, already-issued tokens keep
   verifying (sso-gate needs no Nest); only NEW "Open" clicks need Nest.

## Provisioning (per instance)

`/srv/nest/instances/<slug>/` + OS user `ws_<slug>` + `.env` (600:
`TARELGO_OWNER_NULL1, TARELGO_TGA, NEST_INSTANCE_SLUG, NEST_SSO_KEY,
TEMPLE_ISSUER_URL, TEMPLE_ISSUER_KEY, PORT, AIA_ADMIN_PATH`) + systemd
unit `nest-<slug>.service` (User=ws_<slug>, `MemoryMax`, `CPUQuota`,
`Restart=on-failure`, NoNewPrivileges, ProtectSystem=strict, ProtectHome,
PrivateTmp) + Caddy fragment + port from 8001..8099.

Slug policy: `^[a-z0-9-]{3,32}$`, no lead/trail/double dash, reserved
list refused (`admin, api, www, auth, nest, issuer, sso, …`) — the single
gate against traversal and unit injection.

## Limits (admin dashboard → applied to units immediately)

`memory_max_mb` 250 · `cpu_quota_percent` 50 · `disk_soft_gb` 10 (warn) ·
`max_instances` 5 (hard). `PUT /settings/limits` rewrites every existing
unit + `daemon-reload`.

## Backups

`python3 -m nest.backup` (the shipped timer runs it 03:00): tar.gz of
every instance data dir + nest.db + issuer.db into
`/srv/nest/backups/<date>/`, retention `keep_days`. Restore on a clean
host: `python3 -m nest.restore <slug> <archive.tar.gz>`. Delete archives
a data_dir first (`backups/deleted/`).

## Config

`nest.yaml` (see `nest.yaml.example`) + env secrets only:
`NEST_SSO_KEY`, `NEST_ISSUER_KEY` (`/etc/nest/nest.env`, created by
`deploy/install.sh`). Nothing secret ever lives in yaml or the repo.

## Logs — grep recipes (flat, single-line, rotated 5 MB x 3)

```
tail -f /srv/nest/data/nest.log
grep 'instance_start'   nest.log            # every systemd op
grep 'invite_used'      nest.log            # new tenants
grep 'sso_accepted'     nest.log            # who landed where
grep 'sso_rejected'     nest.log            # replays/forged/expired
grep 'login_fail'       nest.log
grep 'limits_changed'   nest.log
grep 'actor=root'       nest.log            # everything by one login
grep 'target=acme'      nest.log            # everything about one instance
grep 'ERROR'            nest.log
```

Keys that look secret-ish are masked automatically (`abcd…wz`); every
line carries `actor/ip/target` so one grep answers "who did what to
whom, from where".

## Run

```bash
pip install -r requirements.txt
NEST_SSO_KEY=$(openssl rand -hex 32) NEST_ISSUER_KEY=… python3 run.py
```

Tests: `python3 tests/test_nest_service.py` (51 checks, dry-run mode —
no systemd needed; the real issuer app runs in-process).
