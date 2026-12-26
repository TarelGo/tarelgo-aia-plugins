## What & why

<!-- One or two sentences: what changed and which problem it solves. -->

- **Component:** `core` / `plugin/<name>` / `security` / `deploy` / `docs`
- **Related issue:** Closes #<!-- issue number -->

> **AIA thinks. NEURO reasons. AIKI acts. You decide.**

---

## Type of change

- [ ] Bug fix (non-breaking)
- [ ] New feature / Action Tree operator or variable
- [ ] New plugin / Connect adapter / Skill contract implementation
- [ ] Security guard, audit, DLP, limiter, or regression scenario
- [ ] Installer / systemd / `deploy-my.sh` / nginx example
- [ ] Documentation, recipe, or playbook
- [ ] Breaking change (describe migration below)

---

## Architecture & paradigm checks

- [ ] **Thin kernel, thick plugins** — platform-specific logic lives in `plugins/`, not core.
- [ ] **Small-VPS footprint respected** — no Docker, no mandatory heavy runtime, stays within ~150–200 MB RAM.
- [ ] **Free core stays free** — MIT tier is not gated; no proprietary/fair-code dependency added to the free path.
- [ ] **Merge discipline** — no history rewrite; `main` stays compatible with `deploy-my.sh --no-rebase`.

---

## Security & HITL

- [ ] **Untrusted input stays untrusted** — external content is still screened by `prompt-injection-guard` (fail-closed).
- [ ] **Secrets stay encrypted & scrubbed** — Fernet at rest; no tokens/keys in logs, errors, facts, event bell, or YAML exports.
- [ ] **Irreversible actions require HITL** — `*_post` / `*_send` / `*_grant` / payments support or require `wait_approval` / propose-mode.
- [ ] **Quotas & idempotency respected** — `max_per_day`, `max_per_topic`, `pride_cooldown_min`, `pub_dedup`.
- [ ] **Capabilities declared** — `plugin.yaml` declares every `network` / `secrets` / `fs` / `config` permission explicitly.
- [ ] **If guards/policy changed:** `sec_regress` was run and the JSONL result is attached below.
- [ ] Not applicable (docs-only PR).

---

## Verification

- [ ] `/health` returns green after restart (`0` exit on `deploy-my.sh` / local uvicorn).
- [ ] Action Trees validate; dry-run shows no unexpected actions or side effects.
- [ ] Manual or automated check on a demo/sandbox Connect (no real external writes without approval).
- [ ] Logs/Journal checked via `log_search` / `log_health`; errors are actionable.
- [ ] Installer flags (`--dry-run`, `--yes`) and `deploy-my.sh --dry-run` still behave as documented (if deploy touched).

**How was this tested?** <!-- commands, run ids, screenshots, journal snippets (scrubbed of secrets) -->

```text
# paste relevant commands / run ids / health output here (scrubbed)
```

---

## Documentation updates

- [ ] [README.md](README.md) / [QUICKSTART.md](QUICKSTART.md) updated if install or behavior changed.
- [ ] [PLUGINS.md](PLUGINS.md) updated for added/changed plugins.
- [ ] [PLAYBOOKS.md](PLAYBOOKS.md) / [RECIPES.md](RECIPES.md) updated for new scenarios.
- [ ] [OPEN_CORE.md](OPEN_CORE.md) updated if free/Pro/Enterprise boundary or roadmap changed.
- [ ] [docs/PLUGIN_API.md](docs/PLUGIN_API.md) / [docs/SKILL_CONTRACTS.md](docs/SKILL_CONTRACTS.md) updated if contract changed.
- [ ] Not applicable.

---

## Migration / breaking changes

<!-- If anything breaks existing Connects, bindings, Action Trees, plugins, or .env keys, describe:
1) who is affected,
2) the exact migration step,
3) whether deploy-my.sh auto-handles it. Otherwise write "None". -->

---

## Checklist before requesting review

- [ ] I read [CONTRIBUTING.md](CONTRIBUTING.md) and followed the ground rules.
- [ ] I removed all secrets, tokens, keys, and private URLs from code, logs, and this description.
- [ ] This PR is focused (one feature/fix); unrelated refactors are split out.
- [ ] I am not reporting a private vulnerability here — those follow [SECURITY.md](SECURITY.md).

---

<sub>Part of the **TarelGo** ecosystem — [tarelgo.com](https://tarelgo.com) · neighbors: Gate, Gate AI, Captcha AI, Pay</sub>