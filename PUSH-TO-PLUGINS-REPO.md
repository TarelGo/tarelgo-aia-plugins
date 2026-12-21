# Pushing this pack to github.com/TarelGo/tarelgo-aia-plugins

Step-by-step for the **composition-wave merge (`v1.3.9`)**: take the
delivered full-tree ZIP, verify it, push it to the plugin pack repo.
No patches involved — the ZIP carries the COMPLETE updated repository
tree, so a plain overwrite + `git add -A` is enough. Everything below
assumes a machine with `git`, `python3` (3.10+) and `unzip`. Comments
and docs are English; commit messages are English by the same house
rule.

---

## 0. What you are pushing

Three things in one push — the **[1.3.1-p2]/[1.3.1-p3] delivery line
lands on main** (six new plugins + pack hygiene), the **Nest argv gate**
(closes the one Critical CodeQL finding on the repo), and the **full
24-suite test battery**:

| Item | Version | Change |
|---|---|---|
| `slack-adapter` (new) | **1.0.0** | Slack joins the HITL family: `slack_send`, `slack_hitl` (Block Kit cards resolved in place), `slack_chat_read`; socket or localhost-only webhook; signing verified fail-closed (401/403 + audit); verdicts attributed `tarelgo:slack:<user_id>`, allowlist-only |
| `broadcast` (new) | **1.0.0** | One draft + ONE HITL verdict → every publisher; per-platform idempotency ledger — a mid-send crash never double-posts |
| `feedback-loop` (new) | **1.0.0** | Self-hosted UTM short links + read-only platform stats + `feedback_digest`; a dead source is marked DOWN, never fatal |
| `oauth-token-manager` (new) | **1.0.0** | Publisher token lifecycle: transparent 401 auto-refresh via `after_tool_call`, PKCE / client-credentials / password grants, reuse → family revocation, tokens never in logs |
| `eval-runner` (new) | **1.0.0** | Trial: golden-case evals through the REAL kernel trail runner; 5 judges; honest compare (`config_changed` is not a regression); injection-gated; separate eval budget |
| `mobile-bridge` (new) | **1.0.0** | The schema-driven UI bridge for TarelGo Mobile: `catalog.json` (5 groups, 22 actions with forms), `mobile_catalog` / `mobile_hitl_queue` / `mobile_summary`, the two-factor `/ingest/mobile-bridge` command door |
| `tarelgo-github` | 1.0.0 → **1.0.1** | `gh_search` → `gh_code_search` (github-bridge owns `gh_search` — the kernel refused the second registration, the two plugins could never be enabled together) |
| `tarelgo-desk` | 1.0.0 → **1.0.1** | the three `custom.tarelgo.desk.*` events are now DECLARED (API 2.0 refuses undeclared emissions at runtime) |
| `courier` | 1.0.1 → **1.0.2** | secrets namespaced: `gmail_token`/`graph_token` → `courier_gmail_token`/`courier_graph_token` |
| `github-bridge` | 1.0.1 → **1.0.2** | `github_token` → `github_bridge_token` |
| `pride-call` | 1.0.1 → **1.0.2** | `openai_key` → `pridecall_openai_key` |
| `scribe` | 1.0.1 → **1.0.2** | `google_docs_token`/`graph_token` → `scribe_google_docs_token`/`scribe_graph_token` |
| `web-eye` | 1.0.1 → **1.0.2** | `google_vision_key`, `yandex_vision_api_key`, `baidu_ocr_*` → `webeye_*` |
| `atlas` (test only) | — | the suite set UPPERCASE secret names while the manifest reads lowercase; fixed and ADDED to the battery |
| `nest/nest/instances.py` | **fix** | the Critical CodeQL finding (`py/command-line-injection`, CWE-78/88): every argv now passes a hard verb whitelist + strict `re.fullmatch` gates (`_gate_unit()`); `assert`s replaced by hard gates |
| `tests/` | extended | +7 suites (slack 47, broadcast 46, feedback 45, oauth 54, cross-plugin 59, mobile 51, eval-runner 77) → **24 suites, ~850+ checks** |
| repo files | updated | `README.md`, `PLUGINS.md` (new sections + rows), `CHANGELOG.md` ([1.3.9]), `Makefile`, `SHA256SUMS.txt` |

Kernel untouched — plugin-only release. Pack version moves to **1.3.9**
in the changelog line the plugins repo actually uses (1.3.6/1.3.7/1.3.8).

---

## 1. Get the working tree

```bash
git clone git@github.com:TarelGo/tarelgo-aia-plugins.git
cd tarelgo-aia-plugins
git checkout -b v139-composition-merge
```

Unpack the delivered ZIP over the tree (it contains the FULL updated
repository: all plugins, tests, nest, docs — overwrite is safe, the
wave adds and modifies files only, nothing is deleted):

```bash
unzip -o /path/to/tarelgo-aia-plugins-v1.3.9-full.zip -d .
```

---

## 2. Verify before pushing

```bash
bash tests/run_all.sh     # 24 suites; must print: RESULT: ALL SUITES GREEN
```

The one kernel-integration suite (`test_eval_runner.py`) auto-finds a
sibling `tarelgo-aia` checkout (or `$AIA_KERNEL_ROOT`) and runs the
real kernel path; without a kernel nearby it SKIPS cleanly.

Optional CodeQL double-check on your side (the delivery already ran
CodeQL — zero alerts):

```bash
codeql database create nest-db --language=python --source-root=nest
codeql database analyze nest-db codeql/python-queries --format=sarif \
    --output=nest.sarif --download
```

---

## 3. Push

```bash
git add -A
git status   # eyeball: new plugin dirs, updated docs, nest fix, tests
git commit -m "composition wave merge v1.3.9: slack-adapter/broadcast/feedback-loop/oauth-token-manager/eval-runner/mobile-bridge land on main, gh_search->gh_code_search, tarelgo-desk events declared, bridge plugins 1.0.2 namespaced secrets, atlas test fixed; nest argv gates close the Critical CodeQL command-line-injection finding; +7 test suites (24 total, all green)"
git push origin v139-composition-merge
# then open the PR / merge to main as usual
```

---

## 4. After the merge — the main repo

`github.com/TarelGo/tarelgo-aia` carries the SAME wave (see
`PUSH-TO-MAIN-REPO.md` in the delivery ZIP root): refresh the bundled
`plugins/`, apply the identical `nest/nest/instances.py` fix, and let
the doc drift-guard (README + PLUGINS.md == manifests on disk) pass.
