"""TarelGo AIA — task-composer plugin v3.0.0 (Plugin API 2.x, official pack).

The PROMPT-PLUGIN, rewritten: "turn a fuzzy goal into a Trail" — complex
tasks from a fuzzy goal, in two halves that need each other.

  The PROMPT half (`compose_guide`) emits the versioned house prompt —
  the composer contract. The LLM (AIA in a chat, an AIKI worker, a
  NEURO advisor) reads it together with the goal and drafts the plan as
  ONE JSON action tree. The prompt is data, not vibes: it ships inside
  the plugin, it is versioned, it is tested, and it can only be changed
  by a plugin release — exactly like a skill contract.

  v2.0 adds the SKILL CATALOG. The plugin ships with a kebab-case
  SKILL.md library (top-10 must-have + content / forums / monitoring /
  leadgen / reports / devops / solana / meta, 47 skills, see skills/).
  `compose_skills` lists the catalog into {composer_skills};
  `compose_guide` with params.skill=<name> injects that skill body into
  the prompt as the PLAN TEMPLATE — the meta-skill
  plan-task-with-template-composer is now a parameter, not a hope. The
  admin can add own skills: drop <name>/SKILL.md into
  data/plugins/task-composer/skills/ (fs jail) — data wins over bundled.

  The CODE half (`compose_validate`, `compose_submit`, `compose_status`)
  never trusts the draft. Validation mirrors the frozen kernel contract
  (see aia/engine/tree.py): executor ops THEN/AND/OR/XOR, guard ops
  IF/NOT/NOR/NAND (guards take conditions and guards only, never
  executors), the eight kernel conditions, act/params shapes, the
  composer's depth and step caps. On top sits the house rule in code:
  a plan whose side-effect actions (_post, _send, _grant, ...) have no
  wait_approval node is refused (require_hitl=true, the default) —
  silence never approves, and neither does an unprompted plan. (v2
  refinement: announcement channels TO THE OWNER — notify_send,
  notify_admin, tl_send — are not side effects; publishing to the world
  still is. v1 demanded HITL just to report to the owner.)

  v2.0 adds the EXECUTE-ON-APPROVE GATE. `compose_submit` may defer the
  whole submission to a kernel approval (the API 2.0 primitive):
  submit_gate=auto defers when the plan has side effects and no
  in-tree wait_approval (either the tree pauses itself, or the gate
  pauses the submission); submit_gate=true defers EVERY plan; the
  approval card carries the tarelgo composer signature, and the
  tarelgo-composer-hitl background thread submits the stored plan the
  moment a human says approve — silence before the TTL is a REJECT, the
  kernel fail-safe echoed in the plugin. The v1 chat loop needed the
  calling Trail to carry its own wait_approval around compose_submit;
  v2 can gate itself.

  `compose_status` closes the loop: poll the runs of the submitted task
  (ctx.tasks_status) — what happened after the submit, without opening
  the panel.

  v3.0 adds the PLANNING BOARD. Every validated, gated and submitted plan
  is mirrored onto a small board document (board.json) as a draggable
  card: lanes Draft -> Queued -> Running -> Done, and inside every card
  the plan steps render as little rectangles a human can drag around
  BEFORE the task runs (the best traditions of Trello / Asana / Linear).
  The browser renders everything; the plugin and the optional board.py
  sidecar only apply tiny delta ops to one JSON file — near-zero server
  resources, no extra threads, no event-bus spam. `compose_board` is the
  action surface (op=card.add/card.move/card.rename/card.delete/
  steps.set/board.clear_done/board.reset); run `python3 board.py serve`
  for the drag & drop UI at http://127.0.0.1:8747/.

  Every hop lands on the kernel event bus as custom.tarelgo.composer.*
  (plan_validated / plan_refused / gate_pending / gate_executed /
  gate_rejected / task_submitted / task_refused) and in the JSONL
  journals: plans.jsonl records who composed what (never the
  parameters — the v1 rule kept), audit.jsonl carries the gate
  verdicts.

The branding, in the pack tradition — a couple of tarelgo_* variables:
  TARELGO                     the brand hub (log tag, event namespace,
                              background thread name, audit origin)
  TARELGO_COMPOSER_SIGNATURE  "tarelgo:composer:v3" — the greppable stamp
                              on every journaled plan, approval card and
                              board card

The intended chat loop (NEURO or AIA, see README):

    compose_skills            (catalog -> {composer_skills})
    generate_text            (prompt = {composer_prompt} + the goal)
    -> compose_validate       (draft = {text})
    -> wait_approval          (the plan, human-readable)
    -> compose_submit         (approved plan -> a real task)
    -> compose_status         (poll the runs)

The plugin is stdlib-only, ships disabled (default_on: false — it rides
with the main repo's plugins/ folder), and refuses loudly instead of
misbehaving when the kernel lacks a capability it needs.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid

PLUGIN_NAME = "task-composer"
PLUGIN_VERSION = "3.0.0"
BRAND = "tarelgo"

# The frozen kernel contract (aia/engine/tree.py, v0.2.0 — copied here so
# validation works BEFORE submission; the kernel stays the authority).
EXECUTORS = {"THEN", "AND", "OR", "XOR"}
GUARDS = {"IF", "NOT", "NOR", "NAND"}
CONDITIONS = {
    "always_true", "posted_today", "commented_today", "liked_today",
    "has_new_replies", "is_banned", "ran_already_today", "endpoint_ok",
}
ACT_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")

# Actions that touch the outside world (substring match on the act name).
SIDE_EFFECT_RE = re.compile(
    r"_post|_comment|_send|_publish|publish|_grant|_revoke|_issue|_create"
    r"|_delete|_wipe|_mint|_submit|_resolve|_restore|_import|_pay|_payout")

# v2 refinement: announcement channels TO THE OWNER are not side effects —
# telling the human "what happened" never needs the human's permission.
# Publishing to the outside world does. (v1 caught notify_send via _send and
# demanded HITL just to report to the owner — the skills' output step.)
ANNOUNCE_SAFE = {"notify_send", "notify_admin", "tl_send"}

DEPTH_MIN, DEPTH_MAX = 1, 5
STEPS_MIN, STEPS_MAX = 1, 30
ERR_CAP = 5
PROMPT_CAP = 9000                                  # composer prompt length
CARD_MAX = 1500                                    # gate approval prompt
SKILL_LINE_MAX = 160                               # one catalog line
SKILLS_LIST_MIN, SKILLS_LIST_MAX = 10, 60
SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}$")
GATE_POLL_MIN_S = 5
GATE_TTL_MIN_H, GATE_TTL_MAX_H = 1, 168
GATE_GRACE_S = 2 * 3600     # kernel nightly maintenance resolves an expired
                            # approval as REJECT; past TTL + grace we echo it


def _clip(value, limit: int) -> str:
    value = str(value or "")
    return value if len(value) <= limit else value[:limit]


def _clip_obj(data, limit: int) -> dict:
    try:
        return data if len(json.dumps(data, ensure_ascii=False)) <= limit else {"clipped": True}
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# The brand hub — the single most important plugin variable (pack tradition)
# ---------------------------------------------------------------------------
class TarelgoHub:
    """TarelGo brand hub: kernel context, brand constants, observability.

    task-composer's flavour: no network, no inbound cache — the hub carries
    the event namespace, the log tag, the gate-thread lifecycle and the
    JSONL audit trail.
    """

    def __init__(self, plugin: str, platform: str) -> None:
        self.ctx = None
        self.brand = BRAND
        self.plugin = plugin
        self.platform = platform
        self.event_ns = f"custom.{BRAND}.{platform}"    # custom.tarelgo.composer.*
        self.log_tag = f"[{BRAND}:{plugin}]"            # [tarelgo:task-composer]
        self.thread_name = f"{BRAND}-{platform}-hitl"   # tarelgo-composer-hitl
        self.stop = threading.Event()
        self.thread = None
        self.stats = {"validated": 0, "refused": 0, "submitted": 0,
                      "gated": 0, "errors": 0}

    # -- lifecycle ----------------------------------------------------------
    def bind(self, ctx) -> None:
        self.ctx = ctx

    # -- kernel accessors -----------------------------------------------------
    def cfg(self, key: str, default: str = "") -> str:
        try:
            value = self.ctx.config(key)
        except Exception:  # noqa: BLE001 — config must never crash an action
            value = None
        if value is None or str(value).strip() == "":
            return default
        return str(value).strip()

    # -- observability ---------------------------------------------------------
    def log(self, level: str, msg: str) -> None:
        try:
            self.ctx.log(level, f"{self.log_tag} {msg}")
        except Exception:  # noqa: BLE001
            pass

    def audit(self, event: str, **fields) -> dict:
        record = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                  "origin": self.brand, "plugin": self.plugin, "event": event}
        record.update(fields)
        try:
            with open(self.ctx.data_path("audit.jsonl"), "a",
                      encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception:  # noqa: BLE001 — audit degrades to the event bell
            pass
        return record

    def emit(self, name: str, data: dict) -> None:
        try:
            if self.ctx is not None and hasattr(self.ctx, "event_emit"):
                self.ctx.event_emit(f"{self.event_ns}.{name}",
                                    _clip_obj(data, 6000))
        except Exception:  # noqa: BLE001 — the bus is sugar, never the path
            pass


TARELGO = TarelgoHub(PLUGIN_NAME, "composer")

# The second brand stamp, in the pack tradition: every journaled plan and
# every approval card starts with it, so a composed task is findable in
# one grep across the panel, the journals and the chat.
TARELGO_COMPOSER_SIGNATURE = f"{BRAND}:composer:v3"


# ---------------------------------------------------------------------------
# The composer prompt (versioned — data, not vibes)
# ---------------------------------------------------------------------------
COMPOSER_PROMPT_VERSION = "2026-12.2"
COMPOSER_PROMPT = """You are a task composer for TarelGo AIA, an orchestrator that runs
JSON "action trees" (Trails). Your job: turn the GOAL below into ONE
action tree that a machine will execute and a human will review.

OUTPUT CONTRACT (strict):
- Answer with ONE JSON object and NOTHING else (no prose before/after,
  no markdown except an optional ```json fence around the object).
- Shape: {"op": "THEN", "items": [...]} where every item is one of:
    {"act": "<action_name>", "params": {...}}   executor — does something
    {"cond": "<condition>"}                     fact probe (true/false)
    {"op": "...", "items": [...]}               operator over children
- Operators: THEN (sequence; stops at the first failure), AND (all must
  succeed), OR (fallback chain — until the first success), XOR (one
  branch chosen at random), IF(condition, then, else?) branch, and the
  pure guards NOT/NOR/NAND over conditions only (never executors).
- Conditions available: always_true, posted_today, commented_today,
  liked_today, has_new_replies, is_banned, ran_already_today,
  endpoint_ok.
- Params are template-rendered before execution: {text} is the upstream
  draft (the LLM output of the previous step), {facts.name} a fact.

HOUSE RULES:
1. At most {max_steps} executor actions, operator nesting at most
   {max_depth} levels deep. Split ambitions into several tasks.
2. HUMAN APPROVAL BEFORE EVERY SIDE EFFECT: put
   {"act": "wait_approval", "params": {"prompt": "<what & why>",
    "timeout_hours": 24, "via": "telegram"}}
   immediately before any action that publishes, sends, grants, issues
   or deletes (names with _post/_comment/_send/_grant/...). Silence
   never approves an action — the run REJECTS when the TTL passes.
3. Draft first: where a platform supports drafts (status: "draft"),
   publish drafts; the human promotes them.
4. NO SECRETS in the tree — no keys, tokens, passwords. Reference
   admin-configured config/secrets; a tree is stored in plaintext.
5. Use OR for fallback chains ("local LLM first, cloud backup"),
   THEN for sequences, IF for day-gates (ran_already_today).
6. Use only actions that exist in this install (kernel actions and
   ENABLED plugin actions). The SKILL CATALOG below names the proven
   wiring — when the goal matches a skill, reuse the actions it lists.
   When unsure of a platform action, compose notify_send +
   wait_approval and let the human decide the channel.
7. Failure path: a side-effect step gets an OR fallback or at least a
   wait_approval so a failure is seen, never silent.
8. The plan must be readable by a busy human: clear task name, small
   steps, honest params.

{skill_catalog}{plan_template}GOAL:
{goal}
"""


def _cfg_int(key: str, default: int, lo: int, hi: int) -> int:
    try:
        return min(max(int(float(TARELGO.cfg(key) or default)), lo), hi)
    except (TypeError, ValueError):
        return default


def _p(params: dict, key: str) -> str:
    v = params.get(key, "")
    return str(v).strip() if v is not None else ""


def _as_bool(value, default: bool = False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


# ---------------------------------------------------------------------------
# The SKILL catalog — bundled kebab-case SKILL.md files + admin overrides
# ---------------------------------------------------------------------------
def _bundled_skills_dir() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "skills")


def _data_skills_dir():
    """Admin-added skills live in the fs jail; None when unbound."""
    try:
        return TARELGO.ctx.data_path("skills")
    except Exception:  # noqa: BLE001 — fs disabled or ctx unbound
        return None


def _parse_skill_md(text: str, fallback: str) -> dict:
    """Frontmatter (name/description/category) + body, stdlib-only."""
    name, description, category = "", "", ""
    body = (text or "").strip()
    lines = body.splitlines()
    if lines and lines[0].strip() == "---":
        try:
            fm_end = next(i for i in range(1, len(lines))
                          if lines[i].strip() == "---")
        except StopIteration:
            fm_end = 0
        if fm_end:
            for ln in lines[1:fm_end]:
                if ":" in ln:
                    key, _, value = ln.partition(":")
                    key = key.strip().lower()
                    if key == "name":
                        name = value.strip()
                    elif key == "description":
                        description = value.strip()
                    elif key == "category":
                        category = value.strip()
            body = "\n".join(lines[fm_end + 1:]).strip()
    if not name:
        name = fallback
    return {"name": name,
            "description": _clip(description or "(no description)",
                                 SKILL_LINE_MAX - 40),
            "category": category or "misc", "body": body}


def _load_skills() -> dict:
    """bundled + admin skills, data wins on collision, sorted by name."""
    skills: dict = {}
    for source, root in (("bundled", _bundled_skills_dir()),
                         ("data", _data_skills_dir())):
        if not root or not os.path.isdir(root):
            continue
        try:
            entries = sorted(os.listdir(root))
        except OSError:
            continue
        for entry in entries:
            path = os.path.join(root, entry, "SKILL.md")
            if not os.path.isfile(path):
                continue
            try:
                with open(path, encoding="utf-8") as fh:
                    meta = _parse_skill_md(fh.read(), entry)
            except (OSError, UnicodeDecodeError):
                continue
            if not SKILL_NAME_RE.match(meta["name"]):
                continue  # the kebab-case contract is non-negotiable
            meta["source"] = source
            skills[meta["name"]] = meta
    return dict(sorted(skills.items()))


def _skills_catalog_lines(skills: dict, cap: int) -> list:
    lines = [f"- {name} — {meta['description']}"
             for name, meta in skills.items()]
    return lines[:cap]


# ---------------------------------------------------------------- rendering
def _render_prompt(goal: str, skill_name: str) -> str:
    max_steps = _cfg_int("max_steps", 12, STEPS_MIN, STEPS_MAX)
    max_depth = _cfg_int("max_depth", 3, DEPTH_MIN, DEPTH_MAX)
    catalog = ""
    template = ""
    if _as_bool(TARELGO.cfg("skills_enabled", "true"), True):
        skills = _load_skills()
        if skill_name:
            meta = skills.get(skill_name)
            if meta is None:
                return ""  # the action reports the miss, not the prompt
            cap = _cfg_int("skills_body_max", 4000, 500, 16000)
            body = meta["body"]
            if len(body) > cap:
                body = body[:cap] + "\n[TRUNCATED]"
            template = (f"PLAN TEMPLATE (skill: {skill_name}) — follow this "
                        f"contract exactly; the GOAL fills in the variable "
                        f"parts:\n\n{body}\n\n")
        elif skills:
            cap = _cfg_int("skills_max", 40, SKILLS_LIST_MIN, SKILLS_LIST_MAX)
            lines = _skills_catalog_lines(skills, cap)
            catalog = ("SKILL CATALOG (kebab-case prompt contracts shipped "
                       "with this install; each skill body lists the exact "
                       "action wiring):\n" + "\n".join(lines) + "\n\n")
    prompt = (COMPOSER_PROMPT
              .replace("{max_steps}", str(max_steps))
              .replace("{max_depth}", str(max_depth))
              .replace("{skill_catalog}", catalog)
              .replace("{plan_template}", template)
              .replace("{goal}", _clip(goal, 1500) or
                       "(the caller will paste the goal)"))
    return prompt[:PROMPT_CAP]


# ---------------------------------------------------------- json handling
def _strip_fences(text: str) -> str:
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.S)
    return m.group(1).strip() if m else text


def _extract_json(text: str):
    """Parse the FIRST balanced JSON object in `text` (string-aware)."""
    if not text:
        return None, "empty draft"
    body = _strip_fences(text)
    try:
        return json.loads(body), ""
    except ValueError:
        pass
    start = body.find("{")
    if start < 0:
        return None, "no JSON object found in the draft"
    depth, in_str, esc = 0, False, False
    for i in range(start, len(body)):
        ch = body[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(body[start:i + 1]), ""
                except ValueError as exc:
                    return None, f"the draft holds a broken JSON object: {exc}"
    return None, "the JSON object in the draft is never closed"


# ------------------------------------------------------------- validation
def _walk(node, depth: int, max_depth: int, errs: list, stats: dict):
    """Mirror of the kernel's _validate (plus step counting)."""
    if len(errs) >= ERR_CAP:
        return
    if not isinstance(node, dict):
        errs.append("every node must be a JSON object")
        return
    if "act" in node:
        stats["steps"] += 1
        if not isinstance(node["act"], str) or not ACT_RE.match(node["act"]):
            errs.append(f"bad action name: {str(node['act'])[:60]!r}")
        else:
            stats["acts"].append(node["act"])
            if (node["act"] not in ANNOUNCE_SAFE
                    and SIDE_EFFECT_RE.search(node["act"])):
                stats["side_effects"] += 1
        if not isinstance(node.get("params", {}), dict):
            errs.append(f"params of '{str(node.get('act'))[:40]}' must be an object")
        return
    if "cond" in node:
        if node["cond"] not in CONDITIONS:
            errs.append(f"unknown condition: {str(node['cond'])[:60]!r} "
                        "(kernel list is frozen — see the composer prompt)")
        return
    op = node.get("op")
    if op not in EXECUTORS and op not in GUARDS:
        errs.append(f"unknown operator: {str(op)[:60]!r}")
        return
    depth += 1
    if depth > max_depth:
        errs.append(f"operator nesting exceeds {max_depth} levels "
                    "(raise the max_depth config, but keep it <= the kernel's "
                    "AIA_TREE_MAX_DEPTH)")
        return
    items = node.get("items")
    if not isinstance(items, list) or not items:
        errs.append(f"operator {op} requires a non-empty items list")
        return
    if op == "IF" and len(items) not in (2, 3):
        errs.append("IF requires [condition, then, else?]")
        return
    if op == "NOT" and len(items) != 1:
        errs.append("NOT requires exactly one item")
        return
    stats["depth"] = max(stats["depth"], depth)
    kinds = set()
    for item in items:
        if isinstance(item, dict):
            if "act" in item:
                kinds.add("act")
            elif "cond" in item:
                kinds.add("cond")
            else:
                kinds.add("op")
        _walk(item, depth, max_depth, errs, stats)
    if op in ("NOT", "NOR", "NAND") and "act" in kinds:
        errs.append(f"guard operator {op} accepts conditions only, not executors")
    if (op == "IF" and items and isinstance(items[0], dict)
            and "act" in items[0]):
        errs.append("IF condition must be a condition, not an executor")


def _has_wait_approval(node) -> bool:
    if isinstance(node, dict):
        if node.get("act") == "wait_approval":
            return True
        return any(_has_wait_approval(i) for i in node.get("items", []))
    return False


def _validate_plan(tree, max_steps: int, max_depth: int) -> tuple:
    errs: list = []
    stats = {"steps": 0, "depth": 0, "acts": [], "side_effects": 0}
    if not isinstance(tree, dict):
        errs.append("the plan must be ONE JSON object")
        return errs, stats
    _walk(tree, 0, max_depth, errs, stats)
    if stats["steps"] > max_steps:
        errs.append(f"too many executor actions ({stats['steps']} > {max_steps}) — "
                    "split the goal into several tasks")
    if stats["steps"] == 0 and not errs:
        errs.append("the plan has no executor actions at all")
    return errs, stats


def _plan_source(params: dict, run_ctx: dict) -> tuple:
    """Where the plan comes from: params.plan > composer_tree > llm_output."""
    raw = _p(params, "plan")
    if raw:
        return raw, "params.plan"
    tree = run_ctx.get("composer_tree")
    if isinstance(tree, dict):
        return json.dumps(tree, ensure_ascii=False), "composer_tree (validated)"
    draft = run_ctx.get("llm_output")
    if draft:
        return str(draft), "llm_output"
    return "", ""


def _hitl_mode() -> str:
    mode = (TARELGO.cfg("require_hitl", "true")).lower()
    return mode if mode in ("true", "warn", "off") else "true"


# ------------------------------------------------------------- gate store
_GATES_LOCK = threading.Lock()
GATES_FILE = "gates.json"


def _gates_path():
    try:
        return TARELGO.ctx.data_path(GATES_FILE)
    except Exception:  # noqa: BLE001 — fs disabled: the gate degrades loudly
        return None


def _gates_load() -> list:
    path = _gates_path()
    if not path or not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data.get("gates", []) if isinstance(data, dict) else []
    except (OSError, ValueError):
        return []


def _gates_save(gates: list) -> None:
    path = _gates_path()
    if not path:
        return
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"gates": gates}, fh, ensure_ascii=False)
    except OSError:
        pass  # best effort — the journal + event bell already saw it


def _gate_put(gate: dict) -> None:
    with _GATES_LOCK:
        gates = _gates_load()
        gates.append(gate)
        _gates_save(gates)


def _gate_prompt(name: str, agent_name: str, stats: dict, hitl_ok: bool,
                 ttl_hours: int) -> str:
    lines = [
        f"{TARELGO_COMPOSER_SIGNATURE} — submit this plan as a REAL task?",
        f"task: {name}",
        f"agent: {agent_name}",
        f"steps: {stats['steps']} (depth {stats['depth']}), side effects: "
        f"{stats['side_effects']}, in-tree HITL: "
        f"{'yes' if hitl_ok else 'NO'}",
        f"acts: {', '.join(stats['acts'][:12])}",
        f"approve -> the plan becomes a kernel task; "
        f"silence before {ttl_hours}h = REJECT.",
    ]
    return "\n".join(lines)[:CARD_MAX]


def _journal(entry: dict) -> None:
    try:
        path = TARELGO.ctx.data_path("plans.jsonl")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 — paperwork must never fail a submit
        pass


def _submit_now(agent_id: int, agent_name: str, name: str, tree: dict,
                stats: dict, hitl_ok: bool, via: str) -> tuple:
    """The one doorway to ctx.tasks_submit — journal + events included."""
    try:
        ok, detail = TARELGO.ctx.tasks_submit(agent_id, name, tree)
    except Exception as exc:  # noqa: BLE001 — a hostile kernel, not a crash
        return False, f"kernel raised {type(exc).__name__}: {exc}"
    if not ok:
        TARELGO.stats["errors"] += 1
        TARELGO.emit("task_refused", {"name": name, "agent": agent_name,
                                      "reason": _clip(detail, 200), "via": via})
        TARELGO.log("error", f"kernel refused the task: {_clip(detail, 180)}")
        return False, f"kernel refused the task: {detail}"
    TARELGO.stats["submitted"] += 1
    _journal({
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "sig": TARELGO_COMPOSER_SIGNATURE, "name": name,
        "agent_id": agent_id, "agent": agent_name,
        "steps": stats["steps"], "depth": stats["depth"],
        "hitl": hitl_ok, "acts": stats["acts"][:30], "via": via,
    })
    TARELGO.emit("task_submitted", {"name": name, "agent": agent_name,
                                     "steps": stats["steps"], "via": via})
    TARELGO.log("info", f"submit[{via}]: '{_clip(name, 80)}' -> "
                        f"{agent_name} ({stats['steps']} steps)")
    return True, detail


def _gate_cycle() -> None:
    """One poll pass of the tarelgo-composer-hitl thread."""
    with _GATES_LOCK:
        gates = _gates_load()
    if not gates:
        return
    now = time.time()
    remaining, changed = [], False
    for gate in gates:
        verdict = "pending"
        try:
            verdict = TARELGO.ctx.approval_result(gate["approval_id"])
        except Exception:  # noqa: BLE001
            verdict = "pending"
        if verdict == "approved":
            ok, detail = _submit_now(
                gate["agent_id"], gate["agent_name"], gate["name"],
                gate["tree"], gate["stats"], gate["hitl"], via="gate")
            event = "gate_executed" if ok else "gate_failed"
            TARELGO.audit(event, approval_id=gate["approval_id"],
                          name=gate["name"], agent=gate["agent_name"],
                          steps=gate["stats"]["steps"])
            TARELGO.emit("gate_executed" if ok else "gate_rejected",
                         {"approval_id": gate["approval_id"],
                          "name": gate["name"], "agent": gate["agent_name"],
                          "reason": "" if ok else _clip(detail, 200)})
            _board_mirror_lane(gate["approval_id"],
                               "running" if ok else "draft",
                               None if ok else {"gated": False,
                                                "rejected": True})
            changed = True
            continue
        if verdict == "rejected" or verdict == "missing" or \
                now > gate["expires_at"] + GATE_GRACE_S:
            reason = ("human reject" if verdict == "rejected" else
                      "approval expired (silence = REJECT)" if verdict == "missing"
                      else "TTL + grace passed (silence = REJECT)")
            TARELGO.audit("gate.rejected", approval_id=gate["approval_id"],
                          name=gate["name"], reason=reason)
            TARELGO.emit("gate_rejected", {"approval_id": gate["approval_id"],
                                           "name": gate["name"],
                                           "reason": reason})
            _board_mirror_lane(gate["approval_id"], "draft",
                               {"gated": False, "rejected": True})
            changed = True
            continue
        remaining.append(gate)
    if changed:
        with _GATES_LOCK:
            _gates_save(remaining)


def _gate_poll_seconds() -> int:
    return max(GATE_POLL_MIN_S, _cfg_int("gate_poll_interval", 20,
                                         GATE_POLL_MIN_S, 3600))


def _gate_thread_loop() -> None:
    while not TARELGO.stop.wait(_gate_poll_seconds()):
        if TARELGO.ctx is None:
            continue
        try:
            _gate_cycle()
        except Exception as exc:  # noqa: BLE001 — the thread must survive
            TARELGO.stats["errors"] += 1
            TARELGO.log("error",
                        f"gate cycle failed: {type(exc).__name__}: {exc}")


def _start_gate_thread() -> None:
    if TARELGO.thread and TARELGO.thread.is_alive():
        return
    TARELGO.stop.clear()
    TARELGO.thread = threading.Thread(target=_gate_thread_loop,
                                      name=TARELGO.thread_name, daemon=True)
    TARELGO.thread.start()


def _stop_gate_thread() -> None:
    TARELGO.stop.set()
    thread = TARELGO.thread
    if thread and thread.is_alive():
        thread.join(timeout=3)
    TARELGO.thread = None


# ---------------------------------------------------------------- board store
# The v3 PLANNING BOARD — one small JSON document (board.json) mirroring
# composed plans as draggable cards. The browser (ui/board.html, served by
# the optional board.py sidecar) renders everything and reorders locally;
# the plugin and the sidecar apply TINY DELTA OPS to the document through
# the SAME functions below, so the board contract cannot drift between the
# two writers.
#
# Resource profile (the numbers live in README "Resource profile"):
#   - one JSON file, atomic os.replace writes, in-memory cache keyed on
#     mtime — the disk is touched only when the file actually changed;
#   - delta ops (~100-300 bytes) instead of whole-state saves;
#   - the browser polls with If-None-Match -> 304 (no body) and backs off
#     when the tab is hidden;
#   - no extra threads, no timers, no event-bus traffic for board ops.

BOARD_LANES = ("draft", "queued", "running", "done")
BOARD_FILE = "board.json"
BOARD_TITLE_MAX = 120
BOARD_GOAL_MAX = 1500
BOARD_AGENT_MAX = 60
BOARD_PLAN_MAX = 12000
BOARD_CARDS_MAX = 60
BOARD_STEP_ID_RE = re.compile(r"^s[1-9][0-9]*$")

_BOARD_LOCK = threading.RLock()
_BOARD_CACHE: dict = {"key": None, "mtime": None, "state": None}


class _BoardRefused(Exception):
    """A board op that must not be applied (bad params, full board, ...)."""


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _board_path():
    """The board document path: the sidecar pins the data dir via env, the
    plugin uses the fs jail. None = board storage unavailable (fail-soft)."""
    env_dir = os.environ.get("TARELGO_BOARD_DATA_DIR")
    if env_dir:
        return os.path.join(env_dir, BOARD_FILE)
    try:
        return TARELGO.ctx.data_path(BOARD_FILE)
    except Exception:  # noqa: BLE001 — fs off: the board degrades gracefully
        return None


def _board_new() -> dict:
    return {"rev": 0, "updated": _now_iso(),
            "lanes": list(BOARD_LANES), "cards": []}


def _board_load():
    """Read the document (cached on mtime); returns (state, err_or_None)."""
    path = _board_path()
    if not path:
        return dict(_board_new()), "board storage unavailable (fs off)"
    try:
        mtime = os.stat(path).st_mtime
        if (_BOARD_CACHE["key"] == path
                and _BOARD_CACHE["mtime"] == mtime
                and _BOARD_CACHE["state"] is not None):
            return _BOARD_CACHE["state"], None
    except OSError:
        mtime = None
    state = _board_new()
    if mtime is not None:
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and isinstance(data.get("cards"), list):
                state = data
        except (OSError, ValueError):
            pass  # a broken file resets to an empty board — fail-soft
    _BOARD_CACHE.update({"key": path, "mtime": mtime, "state": state})
    return state, None


def _board_save(state: dict) -> None:
    path = _board_path()
    if not path:
        return
    state["updated"] = _now_iso()
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)  # atomic — readers never see half a file
        try:
            mtime = os.stat(path).st_mtime
        except OSError:
            mtime = None
        _BOARD_CACHE.update({"key": path, "mtime": mtime, "state": state})
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _board_mutate(fn):
    """fn(state) applies changes under the lock; raise _BoardRefused to
    refuse. Returns (ok, state_or_None, detail)."""
    with _BOARD_LOCK:
        state, err = _board_load()
        if state is None:
            return False, None, err or "board storage unavailable"
        try:
            detail = fn(state)
        except _BoardRefused as exc:
            return False, state, str(exc)
        state["rev"] = int(state.get("rev", 0)) + 1
        _board_save(state)
        return True, state, detail


def board_apply(op, params) -> tuple:
    """One delta op from ANY writer (the plugin action or the sidecar).
    Returns (ok, detail, state_or_None)."""
    if not isinstance(op, str) or not isinstance(params, dict):
        return False, "op must be a string and params an object", None
    ok, state, detail = _board_mutate(
        lambda s: _board_apply_op(s, op, params))
    return ok, detail, state


def _board_lane_cards(state: dict, lane: str) -> list:
    return [c for c in state.get("cards", []) if c.get("lane") == lane]


def _board_normalize(state: dict) -> None:
    """Re-pack per-lane order fields (0..n) after every mutation."""
    for lane in state.get("lanes", BOARD_LANES):
        for i, card in enumerate(_board_lane_cards(state, lane)):
            card["order"] = i


def _board_find(state: dict, card_id: str) -> dict:
    for card in state.get("cards", []):
        if card.get("id") == card_id:
            return card
    raise _BoardRefused(f"no card '{_clip(card_id, 40)}' on the board")


def _card_derive(title: str, goal: str, plan_tree, agent: str, lane: str,
                 gated: bool = False, approval_id: int = 0, task_id: int = 0,
                 rejected: bool = False) -> dict:
    card = {
        "id": f"c-{uuid.uuid4().hex[:6]}",
        "lane": lane if lane in BOARD_LANES else "draft",
        "order": 0,
        "title": _clip(title, BOARD_TITLE_MAX) or "untitled plan",
        "goal": _clip(goal, BOARD_GOAL_MAX),
        "agent": _clip(agent, BOARD_AGENT_MAX),
        "gated": bool(gated),
        "approval_id": int(approval_id or 0),
        "task_id": int(task_id or 0),
        "rejected": bool(rejected),
        "steps": _plan_steps(plan_tree),
        "plan": plan_tree if isinstance(plan_tree, dict) else None,
        "created": _now_iso(),
    }
    if card["plan"] is not None and len(json.dumps(
            card["plan"], ensure_ascii=False)) > BOARD_PLAN_MAX:
        card["plan"] = None  # keep the steps, drop the heavy body
    return card


def _plan_steps(tree) -> list:
    """Flatten the plan's TOP-LEVEL sequence into step rectangles. Only a
    THEN root (or a single-act plan) is reorderable; nested branches move
    with their parent item."""
    if not isinstance(tree, dict):
        return []
    items = tree.get("items") if "op" in tree else [tree]
    if not isinstance(items, list):
        return []
    steps = []
    for i, item in enumerate(items[:STEPS_MAX], 1):
        if not isinstance(item, dict):
            continue
        if "act" in item:
            act = str(item["act"])[:60]
            risk = (act not in ANNOUNCE_SAFE
                    and bool(SIDE_EFFECT_RE.search(act)))
            steps.append({"id": f"s{i}", "act": act, "kind": "act",
                          "risk": risk})
        elif "cond" in item:
            steps.append({"id": f"s{i}", "act": str(item["cond"])[:60],
                          "kind": "cond", "risk": False})
        else:
            steps.append({"id": f"s{i}", "act": str(item.get("op", "?"))[:60],
                          "kind": "op", "risk": False})
    return steps


def _steps_reorderable(tree) -> bool:
    return isinstance(tree, dict) and tree.get("op") == "THEN"


def _board_apply_op(state: dict, op: str, p: dict) -> str:
    """The board contract — the ONLY place a card is touched. Raises
    _BoardRefused for anything that must not land."""
    if op == "card.add":
        title = _clip(_p(p, "title"), BOARD_TITLE_MAX)
        if not title:
            raise _BoardRefused("card.add needs params.title")
        if len(state.get("cards", [])) >= BOARD_CARDS_MAX:
            raise _BoardRefused(
                f"the board is full ({BOARD_CARDS_MAX} cards) — clear done or reset")
        lane = _p(p, "lane").lower() or "draft"
        if lane not in ("draft", "queued"):
            raise _BoardRefused("card.add lane must be draft or queued")
        plan_tree = None
        raw_plan = p.get("plan")
        if raw_plan:
            body = raw_plan if isinstance(raw_plan, str) else \
                json.dumps(raw_plan, ensure_ascii=False)
            tree, err = _extract_json(body)
            if tree is None:
                raise _BoardRefused(f"card.add plan is not readable JSON: {err}")
            errs, _stats = _validate_plan(tree, STEPS_MAX, DEPTH_MAX)
            if errs:
                raise _BoardRefused("card.add plan refused: "
                                    + "; ".join(errs[:3]))
            plan_tree = tree
        card = _card_derive(title, _clip(_p(p, "goal"), BOARD_GOAL_MAX),
                            plan_tree, _clip(_p(p, "agent"), BOARD_AGENT_MAX),
                            lane)
        state["cards"].append(card)
        _board_normalize(state)
        return (f"card {card['id']} added to {card['lane']} "
                f"({len(card['steps'])} step(s))")

    if op == "card.move":
        card = _board_find(state, _p(p, "card"))
        lane = _p(p, "lane").lower()
        if lane not in BOARD_LANES:
            raise _BoardRefused(f"lane must be one of: {', '.join(BOARD_LANES)}")
        try:
            index = int(p.get("index",
                              len(_board_lane_cards(state, lane))))
        except (TypeError, ValueError):
            raise _BoardRefused("index must be an integer")
        state["cards"].remove(card)
        card["lane"] = lane
        card["rejected"] = False
        lane_cards = _board_lane_cards(state, lane)
        index = max(0, min(index, len(lane_cards)))
        if index < len(lane_cards):
            anchor = lane_cards[index]
            state["cards"].insert(state["cards"].index(anchor), card)
        else:
            state["cards"].append(card)
        _board_normalize(state)
        return f"card {card['id']} -> {lane}"

    if op == "card.rename":
        card = _board_find(state, _p(p, "card"))
        title = _clip(_p(p, "title"), BOARD_TITLE_MAX)
        if not title:
            raise _BoardRefused("card.rename needs params.title")
        card["title"] = title
        return f"card {card['id']} renamed"

    if op == "card.delete":
        card = _board_find(state, _p(p, "card"))
        state["cards"].remove(card)
        _board_normalize(state)
        return f"card {card['id']} deleted"

    if op == "steps.set":
        card = _board_find(state, _p(p, "card"))
        if not isinstance(card.get("plan"), dict):
            raise _BoardRefused("this card carries no editable plan")
        if not _steps_reorderable(card["plan"]):
            raise _BoardRefused("only THEN-sequences are reorderable — "
                                "this plan nests differently")
        ids = p.get("steps")
        if not isinstance(ids, list) or \
                not all(isinstance(s, str) and BOARD_STEP_ID_RE.match(s)
                        for s in ids):
            raise _BoardRefused("steps must be a list of step ids (s1, s2, ...)")
        items = card["plan"].get("items", [])
        if len(ids) != len(items):
            raise _BoardRefused(
                f"the card has {len(items)} top-level plan entries but "
                f"{len(ids)} ids arrived")
        perm = [int(s[1:]) - 1 for s in ids]
        if sorted(perm) != list(range(len(items))):
            raise _BoardRefused("steps must be a permutation of the "
                                "card's step ids")
        card["plan"]["items"] = [
            json.loads(json.dumps(items[i])) for i in perm]
        card["steps"] = _plan_steps(card["plan"])
        return f"card {card['id']}: steps reordered"

    if op == "board.clear_done":
        done = [c for c in state.get("cards", []) if c.get("lane") == "done"]
        state["cards"] = [c for c in state.get("cards", [])
                          if c.get("lane") != "done"]
        _board_normalize(state)
        return f"{len(done)} done card(s) cleared"

    if op == "board.reset":
        state["cards"] = []
        return "board reset (cards wiped; the journals keep the history)"

    raise _BoardRefused(
        f"unknown op '{_clip(op, 40)}' — see README: card.add, card.move, "
        "card.rename, card.delete, steps.set, board.clear_done, board.reset")


def _board_summary(state, err=None) -> str:
    counts = {lane: 0 for lane in BOARD_LANES}
    for card in state.get("cards", []):
        lane = card.get("lane")
        if lane in counts:
            counts[lane] += 1
    head = (f"board rev {state.get('rev', 0)}: "
            + ", ".join(f"{lane} {n}" for lane, n in counts.items()))
    return head + (f" (note: {err})" if err else "")


# -- auto-mirror: composition events land on the board, never the reverse ----
def _board_enabled() -> bool:
    return _as_bool(TARELGO.cfg("board_enabled", "true"), True)


def _board_mirror(fn) -> None:
    """Best-effort board sync — composition NEVER fails because of it."""
    if not _board_enabled() or TARELGO.ctx is None:
        return
    try:
        _board_mutate(fn)
    except Exception:  # noqa: BLE001 — the board is sugar, never the path
        pass


def _board_mirror_draft(name: str, goal: str, tree, agent: str) -> None:
    """compose_validate: upsert the draft card (dedup by title)."""
    def fn(state):
        for card in state.get("cards", []):
            if card.get("lane") == "draft" and card.get("title") == name:
                card.update({"goal": goal, "agent": agent, "rejected": False,
                             "plan": tree if isinstance(tree, dict) else None,
                             "steps": _plan_steps(tree)})
                return f"draft card {card['id']} refreshed"
        if len(state.get("cards", [])) >= BOARD_CARDS_MAX:
            return ""  # the board is full — silently skip
        card = _card_derive(name, goal, tree, agent, "draft")
        state["cards"].append(card)
        _board_normalize(state)
        return f"draft card {card['id']} created"
    _board_mirror(fn)


def _board_mirror_queued(name: str, goal: str, tree, agent: str,
                         gated: bool, approval_id: int, task_id: int) -> None:
    """compose_submit: draft card -> Queued (matched by approval id, title
    or plan fingerprint — whichever recognizes the plan first)."""
    def fn(state):
        card = None
        if approval_id:
            card = next((c for c in state.get("cards", [])
                         if c.get("approval_id") == int(approval_id)), None)
        card = card or next((c for c in state.get("cards", [])
                             if c.get("title") == name), None)
        if card is None and isinstance(tree, dict):
            fingerprint = json.dumps(tree, sort_keys=True, ensure_ascii=False)
            card = next((c for c in state.get("cards", [])
                         if isinstance(c.get("plan"), dict)
                         and json.dumps(c["plan"], sort_keys=True,
                                        ensure_ascii=False) == fingerprint),
                        None)
        if card is None:
            if len(state.get("cards", [])) >= BOARD_CARDS_MAX:
                return ""
            card = _card_derive(name, goal, tree, agent, "queued")
            state["cards"].append(card)
        updates = {"lane": "queued", "gated": bool(gated),
                   "approval_id": int(approval_id or 0),
                   "task_id": int(task_id or 0), "rejected": False,
                   "agent": agent}
        if goal:
            updates["goal"] = goal
        card.update(updates)
        if isinstance(tree, dict):
            card["plan"] = tree
            card["steps"] = _plan_steps(tree)
        _board_normalize(state)
        return f"card {card['id']} -> queued"
    _board_mirror(fn)


def _board_mirror_lane(approval_id: int, lane: str, extra=None) -> None:
    """gate cycle: approval verdict -> the card moves lanes."""
    def fn(state):
        card = next((c for c in state.get("cards", [])
                     if c.get("approval_id") == int(approval_id or 0)), None)
        if card is None:
            return ""
        card["lane"] = lane
        if extra:
            card.update(extra)
        _board_normalize(state)
        return f"card {card['id']} -> {lane}"
    _board_mirror(fn)


# ------------------------------------------------------------------ hooks
def on_load(ctx):
    """Bind the kernel context and start the execute-on-approve thread."""
    TARELGO.bind(ctx)
    TARELGO.stats = {"validated": 0, "refused": 0, "submitted": 0,
                     "gated": 0, "errors": 0}
    _start_gate_thread()
    TARELGO.log("info", f"v{PLUGIN_VERSION} loaded — prompt "
                         f"{COMPOSER_PROMPT_VERSION}, {len(_load_skills())} "
                         f"bundled skill(s)")


def on_unload(ctx):
    _stop_gate_thread()


def on_error(ctx, info):
    TARELGO.stats["errors"] += 1
    try:
        TARELGO.log("error", f"action crashed: {_clip(info, 200)}")
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- actions
def action_compose_guide(params: dict, run_ctx: dict) -> tuple:
    """`compose_guide`: the versioned composer prompt -> composer_prompt.

    params.goal  — the fuzzy goal (also lands in the prompt's GOAL slot)
    params.skill — optional kebab-case skill name; its SKILL.md body is
                   injected as the PLAN TEMPLATE for the LLM
    """
    if TARELGO.ctx is None:
        return False, "plugin context is not initialized"
    skill_name = _p(params, "skill")
    prompt = _render_prompt(_p(params, "goal"), skill_name)
    if not prompt:  # _render_prompt refuses unknown skills loudly
        skills = _load_skills()
        hint = ", ".join(list(skills)[:10]) or "the catalog is empty"
        return False, (f"unknown skill '{_clip(skill_name, 60)}' — available: "
                       f"{hint}{'...' if len(skills) > 10 else ''}")
    run_ctx["composer_prompt"] = prompt
    run_ctx["composer_prompt_version"] = COMPOSER_PROMPT_VERSION
    facts = run_ctx.setdefault("facts", {})
    facts["composer_prompt_version"] = COMPOSER_PROMPT_VERSION
    facts["composer_skill_template"] = skill_name or ""
    facts["composer_max_steps"] = _cfg_int("max_steps", 12, STEPS_MIN, STEPS_MAX)
    facts["composer_max_depth"] = _cfg_int("max_depth", 3, DEPTH_MIN, DEPTH_MAX)
    note = f" (template: {skill_name})" if skill_name else ""
    return True, (f"composer prompt v{COMPOSER_PROMPT_VERSION}{note} -> "
                  "{{composer_prompt}}; feed it to generate_text with the "
                  "goal and validate the draft with compose_validate")


def action_compose_skills(params: dict, run_ctx: dict) -> tuple:
    """`compose_skills`: the SKILL catalog -> composer_skills.

    params.filter   — substring filter on the name/description
    params.category — exact category filter (top10/content/forums/...)
    """
    if TARELGO.ctx is None:
        return False, "plugin context is not initialized"
    if not _as_bool(TARELGO.cfg("skills_enabled", "true"), True):
        return False, ("the SKILL catalog is disabled (skills_enabled=false) — "
                       "compose_guide still works, v1-style")
    skills = _load_skills()
    needle = _p(params, "filter").lower()
    category = _p(params, "category").lower()
    if needle:
        skills = {n: m for n, m in skills.items()
                  if needle in n.lower() or needle in m["description"].lower()}
    if category:
        skills = {n: m for n, m in skills.items()
                  if m["category"].lower() == category}
    if not skills:
        return True, "no skills match the filter — compose blind or widen it"
    lines = _skills_catalog_lines(skills, SKILLS_LIST_MAX)
    run_ctx["composer_skills"] = "\n".join(lines)[:6000]
    facts = run_ctx.setdefault("facts", {})
    facts["composer_skills_count"] = len(skills)
    return True, (f"{len(skills)} skill(s) -> {{composer_skills}}: "
                  + _clip(", ".join(list(skills)[:12]), 300)
                  + ("..." if len(skills) > 12 else ""))


def action_compose_validate(params: dict, run_ctx: dict) -> tuple:
    """`compose_validate`: parse + contract-check the drafted plan."""
    if TARELGO.ctx is None:
        return False, "plugin context is not initialized"
    raw, source = _plan_source(params, run_ctx)
    if not raw:
        return False, ("no plan found — pass params.plan, run a composer draft "
                       "first, or put the goal into llm_output")
    tree, err = _extract_json(raw)
    if tree is None:
        TARELGO.stats["refused"] += 1
        return False, f"cannot read the draft ({source}): {err}"
    max_steps = _cfg_int("max_steps", 12, STEPS_MIN, STEPS_MAX)
    max_depth = _cfg_int("max_depth", 3, DEPTH_MIN, DEPTH_MAX)
    errs, stats = _validate_plan(tree, max_steps, max_depth)
    if errs:
        head = "; ".join(errs[:ERR_CAP])
        TARELGO.stats["refused"] += 1
        TARELGO.emit("plan_refused", {"reason": _clip(head, 300), "source": source})
        return False, f"plan refused ({source}): {head}"
    hitl_ok = _has_wait_approval(tree)
    warned = bool(stats["side_effects"]) and not hitl_ok
    mode = _hitl_mode()
    if warned and mode == "true":
        TARELGO.stats["refused"] += 1
        head = (f"{stats['side_effects']} side-effect action(s) "
                f"({', '.join(a for a in stats['acts'] if SIDE_EFFECT_RE.search(a))[:120]}"
                ") but NO wait_approval node — add one before every side "
                "effect (or set require_hitl=warn)")
        TARELGO.emit("plan_refused", {"reason": _clip(head, 300), "source": source})
        return False, f"plan refused: {head}"
    run_ctx["composer_tree"] = tree
    run_ctx["composer_tree_json"] = json.dumps(tree, ensure_ascii=False)[:8000]
    facts = run_ctx.setdefault("facts", {})
    facts["composer_steps"] = stats["steps"]
    facts["composer_depth"] = stats["depth"]
    facts["composer_hitl"] = hitl_ok
    facts["composer_side_effects"] = stats["side_effects"]
    facts["composer_acts"] = ", ".join(stats["acts"])[:1500]
    TARELGO.stats["validated"] += 1
    TARELGO.emit("plan_validated", {
        "steps": stats["steps"], "depth": stats["depth"], "hitl": hitl_ok,
        "side_effects": stats["side_effects"], "acts": stats["acts"][:20],
        "source": source})
    if _as_bool(TARELGO.cfg("board_auto_draft", "true"), True):
        hint = _p(params, "goal") or (stats["acts"][0]
                                       if stats["acts"] else "plan")
        _board_mirror_draft((f"{BRAND}: " + hint)[:112],
                            _clip(_p(params, "goal"), BOARD_GOAL_MAX),
                            tree, "")
    note = " — WARN: side effects without wait_approval" if warned else ""
    hitl_note = "ok" if hitl_ok else "absent (read-only plan)"
    detail = (f"plan ok ({source}): {stats['steps']} step(s), depth "
              f"{stats['depth']}, HITL {hitl_note}{note}")
    TARELGO.log("info", f"compose_validate: {_clip(detail, 180)}")
    return True, detail


def _resolve_agent(explicit: str) -> tuple:
    """(agent_id, name, error). explicit: id digits or a name."""
    try:
        roster = TARELGO.ctx.pride_list()
    except Exception as exc:  # noqa: BLE001 — an old kernel must refuse cleanly
        return 0, "", f"pride roster unavailable: {type(exc).__name__}"
    active = [a for a in roster if a.get("status") == "active"]
    if explicit:
        if explicit.isdigit():
            for a in roster:
                if int(a.get("id", -1)) == int(explicit):
                    if a.get("status") == "active":
                        return int(a["id"]), a.get("name", ""), ""
                    return 0, "", f"agent '{a.get('name')}' is {a.get('status')} — not running"
            return 0, "", f"agent #{explicit} not found in the pride roster"
        for a in roster:
            if str(a.get("name", "")).lower() == explicit.lower():
                if a.get("status") == "active":
                    return int(a["id"]), a.get("name", ""), ""
                return 0, "", (f"agent '{a.get('name')}' is {a.get('status')} "
                               "— not running")
        return 0, "", f"no agent named '{explicit[:60]}' in the pride roster"
    wanted = TARELGO.cfg("default_agent")
    if wanted:
        for a in roster:
            if str(a.get("name", "")).lower() == wanted.lower():
                if a.get("status") == "active":
                    return int(a["id"]), a.get("name", ""), ""
                return 0, "", (f"configured default_agent '{a.get('name')}' is "
                               f"{a.get('status')} — activate it or clear the config")
    for breed in ("aia", "aiki", "neuro"):
        for a in active:
            if str(a.get("breed", "")).lower() == breed:
                return int(a["id"]), a.get("name", ""), ""
    if active:
        a = active[0]
        return int(a["id"]), a.get("name", ""), ""
    return 0, "", "no ACTIVE agent in the pride roster — activate one first"


def _gate_mode(params: dict) -> str:
    """params.gate wins over the submit_gate config; auto/true/false."""
    explicit = _p(params, "gate").lower()
    if explicit in ("true", "false"):
        return explicit
    mode = TARELGO.cfg("submit_gate", "auto").lower()
    return mode if mode in ("true", "false", "auto") else "auto"


def action_compose_submit(params: dict, run_ctx: dict) -> tuple:
    """`compose_submit`: validated plan -> a REAL kernel task.

    The v2 execute-on-approve gate: when the plan has side effects and no
    in-tree wait_approval (submit_gate=auto), or when forced (submit_gate
    =true / params.gate=true), the submission defers to a kernel approval
    and the tarelgo-composer-hitl thread submits the stored plan on
    "approve" — silence before the TTL is a REJECT.
    """
    if TARELGO.ctx is None:
        return False, "plugin context is not initialized"
    raw, source = _plan_source(params, run_ctx)
    if not raw:
        return False, ("no plan found — run compose_validate first (or pass "
                       "params.plan)")
    tree, err = _extract_json(raw)
    if tree is None:
        TARELGO.stats["refused"] += 1
        return False, f"cannot read the plan ({source}): {err}"
    max_steps = _cfg_int("max_steps", 12, STEPS_MIN, STEPS_MAX)
    max_depth = _cfg_int("max_depth", 3, DEPTH_MIN, DEPTH_MAX)
    errs, stats = _validate_plan(tree, max_steps, max_depth)
    if errs:
        TARELGO.stats["refused"] += 1
        head = "; ".join(errs[:ERR_CAP])
        TARELGO.emit("plan_refused", {"reason": _clip(head, 300), "source": source})
        return False, "plan refused: " + head
    mode = _hitl_mode()
    hitl_ok = _has_wait_approval(tree)
    if stats["side_effects"] and not hitl_ok and mode == "true":
        TARELGO.stats["refused"] += 1
        TARELGO.emit("plan_refused", {
            "reason": "side effects without wait_approval", "source": source})
        return False, ("plan refused: side effects without wait_approval — "
                       "submit through an approval or set require_hitl=warn")
    agent_id, agent_name, agent_err = _resolve_agent(_p(params, "agent"))
    if agent_err:
        return False, agent_err
    name = _p(params, "name")[:120]
    if not name:
        hint = _p(params, "goal") or (stats["acts"][0] if stats["acts"] else "plan")
        # the greppable brand stamp: every composed task is a tarelgo: task
        name = (f"{BRAND}: " + hint)[:112]
    gate_mode = _gate_mode(params)
    need_gate = (gate_mode == "true"
                 or (gate_mode == "auto" and stats["side_effects"]
                     and not hitl_ok))
    if need_gate:
        ttl = _cfg_int("gate_ttl_hours", 24, GATE_TTL_MIN_H, GATE_TTL_MAX_H)
        try:
            approval_id = TARELGO.ctx.approval_request(
                _gate_prompt(name, agent_name, stats, hitl_ok, ttl),
                ttl_hours=ttl)
        except Exception as exc:  # noqa: BLE001 — old kernel: refuse cleanly
            return False, (f"submit gate needs the API 2.0 approval primitive "
                           f"(approval_request): {type(exc).__name__}: {exc}")
        gate = {
            "approval_id": int(approval_id), "name": name,
            "agent_id": agent_id, "agent_name": agent_name,
            "tree": tree, "stats": stats, "hitl": hitl_ok,
            "created": time.time(),
            "expires_at": time.time() + ttl * 3600,
        }
        _gate_put(gate)
        TARELGO.stats["gated"] += 1
        _board_mirror_queued(name, _clip(_p(params, "goal"), BOARD_GOAL_MAX),
                             tree, agent_name, gated=True,
                             approval_id=int(approval_id), task_id=0)
        TARELGO.audit("gate.pending", approval_id=approval_id, name=name,
                      agent=agent_name, steps=stats["steps"],
                      side_effects=stats["side_effects"])
        TARELGO.emit("gate_pending", {
            "approval_id": approval_id, "name": name, "agent": agent_name,
            "steps": stats["steps"],
            "side_effects": stats["side_effects"], "in_tree_hitl": hitl_ok})
        return True, (f"plan gated — approval #{approval_id}: the "
                      f"{TARELGO.thread_name} thread submits it on approve "
                      f"(silence before {ttl}h = REJECT); poll with "
                      f"compose_status after the card is approved")
    ok, detail = _submit_now(agent_id, agent_name, name, tree, stats,
                             hitl_ok, via="direct")
    if not ok:
        return False, detail
    task_match = re.search(r"task #(\d+)", str(detail))
    _board_mirror_queued(name, _clip(_p(params, "goal"), BOARD_GOAL_MAX),
                         tree, agent_name, gated=False, approval_id=0,
                         task_id=int(task_match.group(1)) if task_match else 0)
    return True, f"{detail} — {TARELGO_COMPOSER_SIGNATURE} plan journaled"


def action_compose_status(params: dict, run_ctx: dict) -> tuple:
    """`compose_status`: poll the runs of a composed task (ctx.tasks_status)."""
    if TARELGO.ctx is None:
        return False, "plugin context is not initialized"
    raw = _p(params, "task")
    if not raw.isdigit():
        return False, ("pass params.task = the kernel task id "
                       "(compose_submit / the gate journal report it)")
    limit = _cfg_int("status_limit", 5, 1, 10)
    try:
        try:
            runs = TARELGO.ctx.tasks_status(int(raw), limit)
        except TypeError:  # older kernels: no limit kwarg
            runs = TARELGO.ctx.tasks_status(int(raw))
    except Exception as exc:  # noqa: BLE001
        return False, f"tasks_status failed: {type(exc).__name__}: {exc}"
    if not runs:
        return True, (f"task #{raw}: no runs yet — the scheduler picks it up "
                      "on the agent's next patrol window")
    lines = [f"task #{raw}, last {len(runs)} run(s):"]
    for r in runs[:10]:
        row = f"  run #{r.get('id')} {r.get('mode', '')} {r.get('status', '')}"
        if r.get("error"):
            row += f" — {_clip(r.get('error'), 120)}"
        lines.append(row)
    run_ctx["composer_task_runs"] = "\n".join(lines)[:2000]
    return True, _clip("\n".join(lines), 500)


def action_compose_board(params: dict, run_ctx: dict) -> tuple:
    """`compose_board`: the planning board — read it, or apply one delta op.

    params.op = get (default) | card.add | card.move | card.rename |
                card.delete | steps.set | board.clear_done | board.reset
    card.add      params.title (required), params.goal, params.agent,
                  params.plan (a JSON string — validated before it lands),
                  params.lane (draft|queued, default draft)
    card.move     params.card, params.lane, params.index
    card.rename   params.card, params.title
    card.delete   params.card
    steps.set     params.card, params.steps = step ids in the NEW order —
                  reorders the step rectangles of a THEN-rooted plan

    The same ops are served over HTTP by the optional board.py sidecar
    (drag & drop UI at http://127.0.0.1:8747/). Both writers share THIS
    code path, so the board contract cannot drift.
    """
    if TARELGO.ctx is None:
        return False, "plugin context is not initialized"
    if not _board_enabled():
        return False, "the board is disabled (board_enabled=false)"
    op = _p(params, "op") or "get"
    if op == "get":
        state, err = _board_load()
        run_ctx["composer_board"] = _clip(
            json.dumps(state, ensure_ascii=False), 6000)
        facts = run_ctx.setdefault("facts", {})
        facts["composer_board_rev"] = int(state.get("rev", 0))
        return True, _board_summary(state, err)
    ok, detail, state = board_apply(op, params)
    if state is not None:
        run_ctx["composer_board"] = _clip(
            json.dumps(state, ensure_ascii=False), 6000)
        facts = run_ctx.setdefault("facts", {})
        facts["composer_board_rev"] = int(state.get("rev", 0))
    if ok:
        if op == "card.add":
            TARELGO.audit("board.card_add", detail=_clip(detail, 120))
        TARELGO.log("info", f"compose_board {op}: {_clip(detail, 120)}")
        return True, f"board {op}: {detail}"
    return False, f"board {op} refused: {detail}"
