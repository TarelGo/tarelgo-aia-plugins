# Accessibility

**AIA thinks. NEURO reasons. AIKI acts. You decide.**

TarelGo AIA is a self-hosted control panel and orchestrator for autonomous AI agents. We want the admin panel, documentation, and workflows to be usable by as many people as possible, including keyboard-only users, people using screen readers, and people relying on high-contrast displays.

Part of the **TarelGo** ecosystem — [tarelgo.com](https://tarelgo.com)

---

## Our commitment

- **Keyboard-friendly panel** — core navigation, forms, task/connects creation, HITL approvals, and the kill switch are operable without a mouse.
- **Clear contrast & dark UI** — the panel uses a dark theme with high-contrast text and visible focus states; color is not the only indicator of state (statuses carry labels and icons/tooltips).
- **Text-first operations** — the entire system is controllable via the web panel, chat transports (Telegram / Discord / Email), and plain CLI/systemd logs; no proprietary desktop or mobile app is required.
- **No mandatory heavy frontend** — the panel is a lightweight HTML interface (no Electron, no mandatory SPA framework) and stays usable on low-bandwidth connections.
- **Plain-language docs** — README, QUICKSTART, PLAYBOOKS, and RECIPES are structured with headings, tables, and copy-paste examples; tooltips on panel fields explain expected input.
- **Predictable, explainable failures** — errors in the Journal/Events include the failing action and reason, and HITL prompts state exactly what will happen on approval.

---

## Supported environments

- **Browsers:** current evergreen desktop browsers (Chrome, Firefox, Edge, Safari) with JavaScript enabled for panel forms.
- **Viewport:** desktop/laptop screens are the primary target; on narrow windows the sidebar collapses to first-letter chips, but complex tables (Journal, Patrol) are best viewed on wider screens.
- **Server-side:** Ubuntu 22.04+ / Debian 12+, Python 3.10+, any terminal with standard SSH access.

---

## Known limitations

- **Terminal/SSH installer** (`install.sh`, `deploy-my.sh`) and systemd logs (`journalctl`) are text-based and require basic command-line familiarity; they are not a graphical installer.
- **Third-party services** (Discourse, Telegram, Discord, Notion, WordPress, etc.) have their own interfaces and accessibility guarantees outside our control.
- **Custom plugins** may introduce admin fields or outputs with their own accessibility quality.
- **No formal WCAG audit yet** — this is an honest statement of intent and current practices, not a certified conformance claim.
- **Screen-reader testing** is partial; if you hit unlabeled controls or broken focus order, please report it.

---

## Reporting accessibility barriers

We take reports seriously and want to fix real blockers:

1. **Non-security UI/doc barriers:** open a GitHub issue using the **Bug report** template, prefix the title with `[a11y]:`, and mention:
   - the page/action (e.g. Patrol page, Task form, Telegram approval),
   - your assistive tech/browser (e.g. NVDA + Firefox, VoiceOver + Safari, keyboard-only),
   - what happened vs. what you expected.
2. **Sensitive/private details:** if the report contains personal or security-sensitive info, contact the maintainers via [tarelgo.com](https://tarelgo.com) or follow [SECURITY.md](SECURITY.md).
3. **Urgent blockers:** mention `[a11y][blocker]` in the title so maintainers can triage it faster.

Please do not include real API keys, tokens, or private chat contents in screenshots or logs.

---

## Roadmap

- Periodic keyboard-only and screen-reader walkthroughs of the main flows (first-run wizard, Connect creation, Trail builder, HITL approval).
- Explicit `aria-*` labels on dynamic status badges and toast/event controls.
- Documented keyboard shortcuts for the most frequent panel actions.
- A11y notes in plugin author guidelines: every config field must have a `title` and `tip:`.

---

License: MIT — see [LICENSE](LICENSE).  
**Powered by TarelGo** — [tarelgo.com](https://tarelgo.com)
