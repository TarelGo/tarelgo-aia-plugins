# Pushing this pack to github.com/TarelGo/tarelgo-aia-plugins

Step-by-step for the CURRENT wave: the FULL integrations release
(`v1.7.0`) — fifteen `*-connect` plugins (waves 1.6.0 + 1.7.0 in one
drop), repo docs, tests, the audit engine and regenerated SHA256SUMS.
This zip is the FULL overwritable upgrade: unpack it and copy the tree
over your clone — no patches, no git am.

---

## 0. What you are pushing

| Group | Plugins | Version |
|---|---|---|
| Wave 1 (integrations) | `crm-connect`, `calendar-connect`, `chat-connect`, `storage-connect`, `meetings-connect`, `collab-connect` | 1.0.0 |
| Wave 2 | `analytics-connect`, `backup-connect`, `auth-connect` | 1.0.0 |
| Wave 3 | `payments-connect`, `servicedesk-connect`, `projects-connect`, `documents-connect`, `erp-connect`, `cn-work-connect` | 1.0.0 |

Plus repo-level files: `CHANGELOG.md` (the `[1.7.0]` section), `README.md`,
`PLUGINS.md` (the catalog header, now 88), `SHA256SUMS.txt` (regenerated),
`tests/test_integration_suite.py` (fifteen *-connect),
`tests/run_all.sh` (the full battery, rebuilt), `tools/audit_plugins.py` (WAVES + 6).

## 1. Get the tree (full overwritable upgrade)

```bash
git clone git@github.com:TarelGo/tarelgo-aia-plugins.git
cd tarelgo-aia-plugins
unzip /path/to/tarelgo-aia-plugins-1.7.0-integrations-full.zip -d /tmp/pack
cp -r /tmp/pack/tarelgo-aia-plugins/* .
cp -r /tmp/pack/tarelgo-aia-plugins/.gitignore . 2>/dev/null || true
git add -A
```

Every file in the zip overwrites the repo copy; nothing needs merging.

## 2. Verify before pushing (never skip)

```bash
make test        # or: bash tests/run_all.sh
                 # 57 standalone suites + 15 *-connect pytest dirs;
python3 tools/audit_plugins.py --ci    # 88/88 at 14/14 — exit 0 required
```

If anything is red — stop. Do not push a red wave.

Sanity checklist (2 minutes):

- [ ] `plugins/*/plugin.yaml` parse:
      `python3 -c "import yaml,glob; [yaml.safe_load(open(p)) for p in glob.glob('plugins/*/plugin.yaml')]"`
- [ ] the six new plugin dirs exist under `plugins/` with manifest+entry+tests
- [ ] `tools/audit_plugins.py --ci` exits 0 (88/88 at 14/14)
- [ ] the kernel is untouched: this wave touches ONLY `plugins/` + docs + tests

## 3. Commit and push

```bash
git status                       # review: plugin folders + docs + tests
git commit -m "integrations waves v1.7.0: 15 *-connect bridges (payments, service desks, projects, documents, ERP, China-work) + analytics/backup/auth"

git diff --stat HEAD~1 | tail -5 # smoke the diff once more

git push origin main
```

Tags (recommended — see the versioning note in COMMIT-RU.txt):

```bash
git tag v1.7.0 && git push origin v1.7.0
```

---

## 4. Version policy for this repo

The pack has its OWN semver, independent of the kernel version. Tag the
pack release `v1.7.0` even though the kernel is `1.4.1` — the manifest
`api:` floor (`>=2.1`) is the only compatibility contract, and it holds.
