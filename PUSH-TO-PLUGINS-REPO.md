# Pushing this pack to github.com/TarelGo/tarelgo-aia-plugins

Step-by-step for the CURRENT wave: the log-deck release (`v1.3.4`) —
tarelgo-logs 1.3.0, the NEW null1-core 1.0.0, security-audit 1.2.1, repo
docs and tests. Everything below assumes a machine with `git`,
`python3` (3.10+) and `make`.

---

## 0. What you are pushing

| Plugin | Version | Change |
|---|---|---|
| `null1-core` | **NEW 1.0.0** | The NULL1 flight deck: the entity-centric viewer + retention manager over the logs (passive bus observer, per-class TTL CORE/PLUGIN/OTHER, per-entity MB quotas, never-delete kinds archived into .gz, `custom.logs.pruned` on every applied pass, per-source health). Ships disabled. |
| `tarelgo-logs` | 1.2.1 → **1.3.0** | FTS5 search accelerator (`log_search` over the FULL corpus, `log_reindex` healing), `sigil` + `kind` on every record, `log_group_by` / `log_summary` / `log_context` / `log_follow`, and `log_gc` (TTL per level, compaction to `archive/<name>.jsonl.gz`, `max_total_mb` quota, never-delete kinds honored, audit trail). |
| `security-audit` | 1.2.0 → **1.2.1** | Subscribes to `custom.logs.pruned` — every applied log cleanup lands in the security journal. |

Plus repo-level files: `CHANGELOG.md` (the `[1.3.4]` section),
`README.md`, `PLUGINS.md`, `SHA256SUMS.txt` (regenerated),
`tests/run_all.sh` (nine suites), `tests/test_tarelgo_logs_v13.py`,
`tests/test_null1_core.py`, and the refreshed `tests/test_audit_rotation.py`
/ `tests/test_null1_security_wave.py` assertions (they follow the new
`_rotate_if_needed` tuple contract and the 1.2.x version family).

---

## 1. Get the prepared working tree

Unpack the delivered zip over a fresh clone (or use the zip as the tree
itself):

```bash
git clone git@github.com:TarelGo/tarelgo-aia-plugins.git
cd tarelgo-aia-plugins
unzip /path/to/tarelgo-aia-plugins-1.3.4-log-deck.zip -d /tmp/deck
cp -r /tmp/deck/tarelgo-aia-plugins/* .
git add -A
```

---

## 2. Verify before pushing (never skip)

```bash
make test        # or: bash tests/run_all.sh
                 # NINE suites; must print: RESULT: ALL SUITES GREEN
```

If any suite is not green — stop. Do not push a red wave.

Sanity checklist (2 minutes):

- [ ] `plugins/*/plugin.yaml` parse:
      `python3 -c "import yaml,glob; [yaml.safe_load(open(p)) for p in glob.glob('plugins/*/plugin.yaml')]"`
- [ ] `null1-core/plugin.yaml`: `default_on: false`, `on_failure: fail-open`,
      six `null1_*` actions, `custom.temple.sigil` + `custom.logs.pruned` declared
- [ ] `tarelgo-logs/plugin.yaml`: version `1.3.0`, fifteen actions,
      `custom.temple.sigil` + `custom.logs.pruned` declared
- [ ] `security-audit/plugin.yaml`: version `1.2.1`, `custom.logs.pruned` in `events:`
- [ ] the kernel is untouched: this wave touches ONLY `plugins/` + docs + tests

---

## 3. Commit and push

```bash
git add -A
git status                       # review: only plugin folders + docs + tests
git commit -m "log-deck wave v1.3.4: tarelgo-logs 1.3 (FTS5 search, sigil/kind records, TTL gc), new null1-core 1.0 (NULL1 flight deck), security-audit 1.2.1"

git diff --stat HEAD~1           # smoke the diff once more

git push origin main
```

Tags (optional but recommended):

```bash
git tag v1.3.4 && git push origin v1.3.4
```

After the push: enable `null1-core` on the Plugins page of the admin
panel (it ships disabled), leave `tarelgo-logs` `capture=all` while
testing, and point the daily Patrol tree at `log_gc` + `null1_gc`
(both plan by default — flip `apply=true` + `dry_run=false` only when
the plan looks right).
