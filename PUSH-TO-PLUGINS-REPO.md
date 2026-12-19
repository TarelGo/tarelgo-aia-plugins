# Pushing this pack to github.com/TarelGo/tarelgo-aia-plugins

Step-by-step: take the prepared security-wave changes, verify them, and
push them to the plugin pack repo. Everything below assumes a machine
with `git`, `python3` (3.10+) and `make`. Comments and docs are English;
commit messages are English by the same house rule.

---

## 0. What you are pushing

The fail-closed wave (`v1.3.1-security1`):

| Plugin | Version | Change |
|---|---|---|
| `email-link` | 1.0.0 → **1.1.0** | HITL verdicts bound to a one-time code; no-code forgery refused + audited; MTA `Authentication-Results` honored |
| `webhook-hub` | 1.0.0 → **1.1.0** | **breaking:** HMAC required by default; hooks without a secret refused + audited |
| `compliance-evidence-chain` | 1.0.0 → **1.1.0** | rotation by size into `archive/`, chain continuous across rotations, `evidence_size`, `TARELGO_AUDIT_MAX_MB` |
| `security-audit` | 1.0.0 → **1.1.0** | archive-based rotation, never-delete default, subscribes to the wave's audit events |
| `tarelgo-logs` | 1.2.0 → **1.2.1** | displaced rotations archived, not deleted |
| `net-doctor` | 1.0.0 → **1.0.1** | new `disk_check` (warn < 10% free / < 500 MB), `custom.disk.low` |
| `telegram-link` | 1.1.0 → **1.1.1** | refusals audited (`custom.telegram.refused`) |
| `discord-approval` | 1.1.0 → **1.1.1** | refusals audited (`custom.discord.refused`) |

Plus repo-level files: `CHANGELOG.md`, `SECURITY.md`, `README.md`,
`PLUGINS.md`, `Makefile`, `tests/` (four standalone suites +
`run_all.sh`).

---

## 1. Get the prepared working tree

Either clone the pack and apply the delivered patch, or unpack the zip:

### Option A — apply the patch series (recommended: keeps history)

```bash
git clone git@github.com:TarelGo/tarelgo-aia-plugins.git
cd tarelgo-aia-plugins
git checkout -b security/fail-closed-wave
git am /path/to/deliverables/tarelgo-aia-plugins/*.patch   # prepared commits
```

### Option B — unpack the changed-tree zip

```bash
git clone git@github.com:TarelGo/tarelgo-aia-plugins.git
cd tarelgo-aia-plugins
git checkout -b security/fail-closed-wave
unzip /path/to/deliverables/tarelgo-aia-plugins-changed-files.zip -d /tmp/wave
cp -r /tmp/wave/tarelgo-aia-plugins-changed-files/* .
git add -A
```

---

## 2. Verify before pushing (never skip)

```bash
make test        # four suites; must print: RESULT: ALL SUITES GREEN
make scan        # fail-closed source scan (subset of the suites)
```

If any suite is not green — stop. Do not push a red security wave.

Sanity checklist (2 minutes):

- [ ] `plugins/*/plugin.yaml` parse (`python3 -c "import yaml,glob; [yaml.safe_load(open(p)) for p in glob.glob('plugins/*/plugin.yaml')]"`)
- [ ] `email-link/plugin.yaml` has `verify_hmac`-free config but declares `code_ttl_hours` and the three `custom.email.*` events
- [ ] `webhook-hub/plugin.yaml` has `verify_hmac` default `required` and the three `custom.webhook.*` events
- [ ] `security-audit/plugin.yaml` `keep_rotations` default is `"0"`

---

## 3. Commit and push

```bash
git add -A
git status                       # review: only plugin folders + docs + tests
git commit -m "security wave v1.3.1-security1: one-time-code email verdicts, HMAC-required webhook hub, archive-based audit rotation"

# smoke the diff once more:
git diff --stat HEAD~1

git push -u origin security/fail-closed-wave
```

Open a PR from `security/fail-closed-wave` → `main` on
<https://github.com/TarelGo/tarelgo-aia-plugins>, review the diff (it is
plugins + docs + tests only — no kernel files), merge.

## 4. Tag and checksums

After the merge, from the updated `main`:

```bash
git checkout main && git pull
git tag -a v1.3.1-security1 -m "Fail-closed wave: one-time-code email verdicts, HMAC-required webhook hub, archive-based audit rotation"
git push origin v1.3.1-security1

# SHA256SUMS.txt for the release attachment:
find plugins -name plugin.py -o -name plugin.yaml | sort | xargs sha256sum > SHA256SUMS.txt
sha256sum CHANGELOG.md SECURITY.md README.md PLUGINS.md >> SHA256SUMS.txt
git add SHA256SUMS.txt && git commit -m "release: SHA256SUMS for v1.3.1-security1" && git push
```

Then on GitHub: **Releases → Draft new release → choose tag
`v1.3.1-security1`**, paste the release notes from
`docs/RELEASE-NOTES-v1.3.1-security1.md` (in the deliverables bundle),
attach `SHA256SUMS.txt`.

> Already prepared for you: the tag `v1.3.1-security1` and the commit
> series exist in the delivered git bundle
> (`tarelgo-aia-plugins.bundle`). Push it directly:
>
> ```bash
> git clone git@github.com:TarelGo/tarelgo-aia-plugins.git
> cd tarelgo-aia-plugins
> git fetch /path/to/deliverables/tarelgo-aia-plugins.bundle \
>     'refs/heads/*:refs/remotes/bundle/*' 'refs/tags/*:refs/tags/bundle-*'
> git push origin bundle/main:main --follow-tags   # or merge the branch first
> ```

---

## 5. Mirror the plugin code into the main kernel repo

`TarelGo/tarelgo-aia` vendors copies of these plugin folders under
`plugins/`. Keep them byte-identical (the kernel discovers them from
disk):

```bash
cd /path/to/tarelgo-aia
git checkout -b security/plugins-fail-closed-wave
rsync -a --delete /path/to/tarelgo-aia-plugins/plugins/email-link/   plugins/email-link/
rsync -a --delete /path/to/tarelgo-aia-plugins/plugins/webhook-hub/  plugins/webhook-hub/
rsync -a --delete /path/to/tarelgo-aia-plugins/plugins/compliance-evidence-chain/ plugins/compliance-evidence-chain/
rsync -a --delete /path/to/tarelgo-aia-plugins/plugins/security-audit/ plugins/security-audit/
rsync -a --delete /path/to/tarelgo-aia-plugins/plugins/tarelgo-logs/ plugins/tarelgo-logs/
rsync -a --delete /path/to/tarelgo-aia-plugins/plugins/net-doctor/   plugins/net-doctor/
rsync -a --delete /path/to/tarelgo-aia-plugins/plugins/telegram-link/ plugins/telegram-link/
rsync -a --delete /path/to/tarelgo-aia-plugins/plugins/discord-approval/ plugins/discord-approval/
```

The delivered bundle `tarelgo-aia-main-repo.patch` already contains the
main-repo side of the wave (plugin mirror + docs + env + deploy configs)
— apply it instead of rsync if you prefer:

```bash
cd /path/to/tarelgo-aia
git am /path/to/deliverables/tarelgo-aia-main-repo/*.patch
python3 tests/test_plugins.py    # kernel-side plugin sanity (if available)
git push -u origin security/plugins-fail-closed-wave
```

Main-repo release (kernel repo, after both PRs merge):

```bash
git tag -a v1.3.1 -m "v1.3.1 — security wave: plugins fail-closed (email one-time codes, webhook HMAC required, audit archives)"
git push origin v1.3.1
find plugins -name plugin.py -o -name plugin.yaml | sort | xargs sha256sum > SHA256SUMS.txt
git add SHA256SUMS.txt && git commit -m "release: SHA256SUMS for v1.3.1" && git push
```

---

## 6. After the push — what admins must do (breaking changes)

Announce in the release notes:

1. **webhook-hub hooks without a secret break.** Migration: generate
   `openssl rand -hex 32`, put it into the hook's `secret`, sign the raw
   body on the sender side (`sha256=<hex>` in
   `x-hub-signature-256`), or consciously set
   `"verify_hmac": "optional"` on that hook and accept the loud,
   permanent audit warning.
2. **email verdict replies now need the one-time code** from the request
   mail (`approve 12 A7K2QX7M`).
3. **`TARELGO_AUDIT_MAX_MB`** (default 100 MB) and
   **`TARELGO_WEBHOOK_HMAC_REQUIRED=true`** are documented in
   `.env.example` — no action needed unless the old 20 MB cap matters.
4. Kernel's `audit_log`: install the OS config
   (`deploy/logrotate-tarelgo-aia.conf` +
   `deploy/audit-archive.sh` + the systemd timer from the main repo).

---

## 7. House rules recap (for reviewers)

- Code comments: **English only**; READMEs: **English only**; tooltips:
  user-friendly English.
- Plugin folders are self-contained (manifest + one module + README).
- No new dependencies; stdlib only in the transports.
- Every refusal path emits a declared `custom.*` event (the scan test
  enforces the declaration).
- Every security claim in the READMEs is pinned by a test in `tests/`.
