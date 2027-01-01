# TarelGo AIA — Plugins

This is the **pack repository**
([TarelGo/tarelgo-aia-plugins](https://github.com/TarelGo/tarelgo-aia-plugins)):
the single source of truth for every bundled TarelGo AIA plugin. The core
lives in [TarelGo/tarelgo-aia](https://github.com/TarelGo/tarelgo-aia); its
`plugins/` folder is a managed mirror of this repo — plugin edits happen
HERE, the core repo syncs them automatically (a `sync-plugins` workflow
copies `plugins/` + the pack docs and commits `chore(plugins): sync ...`).

**Version:** 1.6.0-wave4 · **License:** MIT · **Author:** TarelGo

## Layout

| Path | What it is |
|---|---|
| `plugins/<id>/` | One folder per plugin: `plugin.yaml` manifest, entry file, `README.md`, `CHANGELOG.md`, optional `bridge/` and `tests/` |
| `tools/audit_plugins.py` | The 14-point audit gate (`--ci` = hard-gate mode for CI) |
| `tests/` | The standalone battery (`bash tests/run_all.sh`) + per-plugin suites; suites run against a sibling core checkout when needed (`AIA_KERNEL_ROOT`) |
| `docs/screenshots/plugins/` | The plugin-card screenshots referenced by the plugin READMEs |
| `PLUGINS.md` | The full catalog (112 plugins) — mirrored into the core repo |
| `PLUGIN_API.md` | The plugin contract the manifests declare (`api: ">=2.1"`) |

## Plugin count — one number

The pack currently ships **112 plugins**. The count is guarded by tests:
the core repo's doc drift-guard (`tests/test_plugins.py`) and the pack
audit both fail when README/PLUGINS.md numbers or catalog rows fall
behind the manifests on disk. New plugins must be added to `PLUGINS.md`
(a catalog row per plugin) and to `plugins/` with a manifest that passes
`python3 tools/audit_plugins.py --ci` at 14/14.

## CI

Two jobs, both must be green:

- **plugin audit gate** — `tools/audit_plugins.py --ci`: semver version,
  `api: ">=2.1"`, manifest schema, Version/License/Author metadata,
  copyright headers, config tips, CHANGELOG, README contract, tests.
  The advisory full report follows (non-blocking).
- **standalone battery** — `bash tests/run_all.sh`: every suite prints
  ALL GREEN. The battery is standalone by design; `test_eval_runner.py`
  uses a core checkout (`AIA_KERNEL_ROOT`, cloned in CI) and skips
  cleanly when there is none.

## Local workflow

```bash
make install   # copy every plugin folder into your AIA_PLUGINS_DIR
make test      # run the standalone battery
python3 tools/audit_plugins.py --plugin facebook-connector   # audit one plugin
python3 tools/audit_plugins.py                               # the full report
```

On push to `main` the pack notifies the core repo
(`repository_dispatch` → `sync-plugins`); the core repo also re-syncs
weekly and on manual dispatch as a safety net.
