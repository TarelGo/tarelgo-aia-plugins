"""Shared test harness for the standalone plugin tests.

FakeCtx mimics the kernel PluginContext contract exactly enough to run
plugins without the kernel:

  - config(key)      only keys declared in the plugin's plugin.yaml;
  - secret(key)      only keys declared in the manifest `secrets` list;
  - data_path(rel)   a per-plugin private dir under a temp data root,
                     traversal rejected;
  - event_emit(...)  only custom.* names declared in the manifest
                     `events` list (kernel API 2.0 rule);
  - on_event(...)    subscribes only to declared events;
  - approvals / tasks / logs / events are recorded for assertions.
"""
import importlib.util
import json
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parent.parent
PLUGINS = ROOT / "plugins"


class PermissionDenied(Exception):
    pass


def load_module(plugin_name: str, module_id: str):
    """Load a plugin's plugin.py the way the kernel does (no package
    import, plain spec loader)."""
    path = PLUGINS / plugin_name / "plugin.py"
    spec = importlib.util.spec_from_file_location(module_id, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_entry(plugin_name: str, module_id: str):
    """Load a plugin's ENTRY MODULE (from the manifest `entry:` field) the
    way the kernel does — supports main.py as well as plugin.py."""
    spec_data = manifest(plugin_name)
    entry = str(spec_data.get("entry") or "plugin.py")
    path = PLUGINS / plugin_name / entry
    spec = importlib.util.spec_from_file_location(module_id, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def manifest(plugin_name: str) -> dict:
    import yaml
    return yaml.safe_load(
        (PLUGINS / plugin_name / "plugin.yaml").read_text(encoding="utf-8"))


def stub_aia_crypto():
    """Install a stand-in for the kernel's Fernet crypto so plugins that
    `from aia import crypto` run kernel-free (identity passthrough)."""
    aia = types.ModuleType("aia")
    crypto = types.ModuleType("aia.crypto")

    crypto.encrypt = lambda text: text          # identity at rest
    crypto.decrypt = lambda token: token or ""
    aia.crypto = crypto
    sys.modules.setdefault("aia", aia)
    sys.modules.setdefault("aia.crypto", crypto)
    return crypto


class FakeCtx:
    def __init__(self, plugin_name: str, data_root: pathlib.Path,
                 config: dict | None = None, secrets: dict | None = None):
        spec = manifest(plugin_name)
        self.plugin_name = plugin_name
        self.declared_events = list(spec.get("events") or [])
        self.declared_config = {c["key"] for c in
                                (spec.get("permissions") or {})
                                .get("config", []) or []}
        self.declared_secrets = set(
            (spec.get("permissions") or {}).get("secrets") or [])
        self.configs = dict(config or {})
        self.secrets = dict(secrets or {})
        self.base = data_root / "plugins" / plugin_name
        self.base.mkdir(parents=True, exist_ok=True)
        self.approvals = []          # rows for approvals_pending()
        self.resolved = []           # (id, approved, by)
        self.events = []             # (event, data) from event_emit
        self.subscribed = []         # event names via on_event
        self.tasks = []              # (agent_id, name, tree)
        self.task_results = []       # queued (ok, detail) answers for tasks_submit
        self.task_run_results = {}   # task_id -> list of run rows for tasks_status
        self.task_status_calls = []  # (task_id, limit) polls recorded
        self.pride_rows = []         # roster rows for pride_list()
        self.logs = []               # (level, message)
        self.http_calls = []         # recorded ctx.http() calls
        self.http_responses = []     # queued {"ok","status","text","error"}
        self.requests = []           # approval_request(prompt, ttl_hours)
        self.approval_results = {}   # approval_id -> pending/approved/rejected

    # ------------------------------------------------------------ fs jail
    def data_path(self, rel: str = ""):
        if not rel:
            return self.base
        candidate = (self.base / str(rel)).resolve()
        if self.base not in candidate.parents and candidate != self.base:
            raise PermissionDenied(f"path {rel!r} escapes the plugin data dir")
        candidate.parent.mkdir(parents=True, exist_ok=True)
        return candidate

    # -------------------------------------------------------- config/secret
    def config(self, key: str) -> str:
        if key not in self.declared_config:
            raise PermissionDenied(
                f"config key '{key}' is not declared in plugin.yaml")
        return self.configs.get(key, "")

    def secret(self, key: str) -> str:
        if key not in self.declared_secrets:
            raise PermissionDenied(
                f"secret '{key}' is not declared in plugin.yaml")
        return self.secrets.get(key, "")

    # ------------------------------------------------------------- audit
    def log(self, level: str, message: str) -> None:
        self.logs.append((level, str(message)[:400]))

    def event_emit(self, event: str, data: dict | None = None) -> int:
        if not str(event).startswith("custom.") \
                or event not in self.declared_events:
            raise PermissionDenied(
                f"plugin '{self.plugin_name}' may only emit declared "
                f"custom.* events (tried: '{event}', declared: "
                f"{self.declared_events})")
        self.events.append((event, data or {}))
        return 1

    def on_event(self, event: str, fn) -> bool:
        if event not in self.declared_events:
            raise PermissionDenied(
                f"event '{event}' is not declared in the manifest of "
                f"plugin '{self.plugin_name}'")
        self.subscribed.append(event)
        return True

    # ------------------------------------------------------ approvals/tasks
    def approvals_pending(self) -> list[dict]:
        return list(self.approvals)

    def approval_resolve(self, approval_id: int, approved: bool,
                         by: str = "") -> tuple[bool, str]:
        self.resolved.append((approval_id, approved, by))
        for row in self.approvals:
            if row["id"] == approval_id:
                row["status"] = "resolved"
        return True, (f"approval #{approval_id} "
                      f"{'APPROVED' if approved else 'REJECTED'} by {by}")

    def tasks_submit(self, agent_id, name: str, tree: dict,
                     priority: int = 0) -> tuple[bool, str]:
        self.tasks.append((agent_id, name, tree))
        if self.task_results:
            return self.task_results.pop(0)
        task_id = len(self.tasks)
        return True, (f"task #{task_id} '{name}' accepted for agent "
                      f"#{agent_id} — run started")

    def tasks_status(self, task_id, limit: int = 5):
        """Kernel dict shape: {ok, task, runs} — runs come from the
        task_run_results map (default: no runs yet, still in flight)."""
        self.task_status_calls.append((task_id, limit))
        try:
            task_id = int(task_id)
        except (TypeError, ValueError):
            return {"ok": False, "error": "bad task id"}
        runs = list(self.task_run_results.get(task_id, []))
        if limit and len(runs) > int(limit):
            runs = runs[: int(limit)]
        return {"ok": True,
                "task": {"id": task_id, "name": "", "agent_id": 0,
                         "status": "active"},
                "runs": runs}

    def pride_list(self) -> list[dict]:
        """Read-only roster (kernel shape: id, name, breed, status, tags)."""
        return [dict(r) for r in self.pride_rows]


    # ------------------------------------------------------------- http
    def http(self, method: str, url: str, headers=None, body=None,
             timeout=None) -> dict:
        """Recorded fake transport: queued answers, default 200 ok."""
        self.http_calls.append({"method": method, "url": url,
                                "headers": headers, "body": body,
                                "timeout": timeout})
        if self.http_responses:
            return self.http_responses.pop(0)
        return {"ok": True, "status": 200, "text": "{}", "error": ""}

    # --------------------------------------------------- approvals/tasks API 2.0
    def approval_request(self, prompt, ttl_hours=24) -> int:
        """next id continues after the highest pending row."""
        next_id = 1 + max([int(r.get("id") or 0) for r in self.approvals]
                          + list(self.approval_results.keys()) or [0])
        self.requests.append({"id": next_id, "prompt": prompt,
                              "ttl_hours": ttl_hours})
        self.approvals.append({"id": next_id, "prompt": prompt,
                               "status": "pending", "agent_name": "",
                               "run_id": None, "expires_at": ""})
        self.approval_results.setdefault(next_id, "pending")
        return next_id

    def approval_result(self, approval_id) -> str:
        return self.approval_results.get(int(approval_id), "missing")


# -------------------------------------------------------------- utilities
def check(name: str, cond, detail: str = "", state: list | None = None):
    ok = bool(cond)
    if state is not None:
        state.append((name, ok, detail))
    print(f"  [{'ok ' if ok else 'FAIL'}] {name}"
          + (f" — {detail}" if detail and not ok else ""))
    return ok


def finish(state: list, label: str) -> int:
    failed = [s for s in state if not s[1]]
    print(f"== {label}: {len(state) - len(failed)}/{len(state)} checks passed")
    if failed:
        print(f"== {label} FAILED")
        return 1
    print(f"== {label} ALL GREEN")
    return 0


def read_jsonl(path: pathlib.Path) -> list[dict]:
    out = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except FileNotFoundError:
        pass
    return out
