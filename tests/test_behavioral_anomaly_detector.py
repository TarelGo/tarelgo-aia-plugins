"""Standalone contract tests — behavioral-anomaly-detector v1.0.1 (the audit wave).

The pack-wide minimum battery:
  - manifest: semver version, api >=2.1, author/license fields,
    declared entry exists;
  - the entry imports cleanly and on_load() accepts a jailed fake ctx;
  - every declared action answers in the kernel contract shape
    ((ok, detail), ok: bool, detail: str) even when called with EMPTY
    params — refusals are data, never crashes;
  - the empty-param refusal is idempotent (same shape on the repeat);
  - on_unload() (when present) runs without a crash.

Run:  python3 tests/test_behavioral_anomaly_detector.py     (expect ALL GREEN)
"""
import pathlib
import sys
import tempfile
import types

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fake_ctx import (FakeCtx, check, finish, load_module,  # noqa: E402
                      manifest)

state: list = []
DATA = pathlib.Path(tempfile.mkdtemp(prefix="aia-behavioral_anomaly_detector-test-"))


def check_(name, cond, detail=""):
    return check(name, cond, detail, state=state)


def _stub_aia_kernel_modules():
    """Stand-ins for the kernel modules some plugins import (aia.crypto,
    aia.config, aia.db, aia.plugins.hooks) — same shapes as the kernel,
    jailed to a temp dir, no network."""
    aia = types.ModuleType("aia")
    crypto = types.ModuleType("aia.crypto")
    crypto.encrypt = lambda text: text
    crypto.decrypt = lambda token: token or ""
    aia.crypto = crypto

    config = types.ModuleType("aia.config")
    config.VERSION = "test"
    config.DATA_DIR = DATA          # jailed to the temp root
    config.PLUGINS_DIR = HERE.parent / "plugins"
    aia.config = config

    db = types.ModuleType("aia.db")
    db.kv_get = lambda key: None
    db.kv_set = lambda key, value: None
    aia.db = db

    plugins_pkg = types.ModuleType("aia.plugins")
    hooks = types.ModuleType("aia.plugins.hooks")

    def allow():
        return {"verdict": "allow"}

    def modify(payload=None):
        return {"verdict": "modify", "payload": payload or {}}

    def block(reason=""):
        return {"verdict": "block", "reason": str(reason or "")[:300]}

    def halt(reason=""):
        return {"verdict": "halt", "reason": str(reason or "")[:300]}

    hooks.allow, hooks.modify, hooks.block, hooks.halt = \
        allow, modify, block, halt
    hooks.ALLOW, hooks.MODIFY, hooks.BLOCK, hooks.HALT = \
        "allow", "modify", "block", "halt"
    plugins_pkg.hooks = hooks
    aia.plugins = plugins_pkg

    sys.modules.setdefault("aia", aia)
    sys.modules.setdefault("aia.crypto", crypto)
    sys.modules.setdefault("aia.config", config)
    sys.modules.setdefault("aia.db", db)
    sys.modules.setdefault("aia.plugins", plugins_pkg)
    sys.modules.setdefault("aia.plugins.hooks", hooks)


_stub_aia_kernel_modules()

PID = "behavioral-anomaly-detector"
MOD = load_module(PID, "behavioral_anomaly_detector_test_mod")
SPEC = manifest(PID)
CTX = FakeCtx(PID, DATA / PID)


# -- 1. manifest contract -----------------------------------------------
import re  # noqa: E402

check_("manifest: semver version", bool(re.match(r"^\d+\.\d+\.\d+$",
       str(SPEC.get("version", "")))))
api = str(SPEC.get("api", ""))
m = re.match(r"^>=\s*(\d+)\.(\d+)", api)
check_("manifest: api >=2.1", bool(m) and
       (int(m.group(1)), int(m.group(2))) >= (2, 1), api)
UNKNOWN_KEYS = {"name", "version", "api", "description", "entry",
                "permissions", "actions", "priority", "hooks", "events",
                "on_failure", "default_on", "provides_ui_config",
                "sandbox"}
uk = set(SPEC) - UNKNOWN_KEYS
check_("manifest: kernel schema (no unknown keys)", not uk, str(sorted(uk)))
rd = (pathlib.Path(HERE.parent / "plugins" / PID / "README.md"))
rd_head = rd.read_text(encoding="utf-8")[:400] if rd.exists() else ""
check_("author/license declared (README metadata line)",
       "**License:** MIT" in rd_head and "**Author:** TarelGo" in rd_head)
check_("manifest: entry exists",
       (pathlib.Path(HERE.parent / "plugins" / PID /
        str(SPEC.get("entry") or "plugin.py"))).exists())

# -- 2. on_load under a jailed fake ctx ---------------------------------
onload = getattr(MOD, "on_load", None)
if callable(onload):
    try:
        onload(CTX)
        check_("on_load accepts a jailed fake ctx", True)
    except Exception as e:  # a load crash is a bug, not a refusal
        check_("on_load accepts a jailed fake ctx", False,
               f"{type(e).__name__}: {e}")
else:
    check_("on_load (module keeps its own state)", True)

# -- 3+4. every declared action: contract shape + idempotent refusal ----
ACTIONS = SPEC.get("actions") or []
check_("manifest declares actions or kernel hooks",
       len(ACTIONS) >= 1 or callable(onload))

for act in ACTIONS:
    aname = str(act.get("name") or "")
    fname = str(act.get("function") or f"action_{aname}")
    fn = getattr(MOD, fname, None)
    check_(f"action {aname}: function {fname}() exists", callable(fn))
    if not callable(fn):
        continue
    r1 = r2 = None
    err1 = err2 = ""
    try:
        r1 = fn({}, {})
    except Exception as e:
        err1 = f"{type(e).__name__}: {e}"
    try:
        r2 = fn({}, {})
    except Exception as e:
        err2 = f"{type(e).__name__}: {e}"
    check_(f"action {aname}: empty params -> (ok, detail), not a crash",
           isinstance(r1, tuple) and len(r1) == 2
           and isinstance(r1[0], bool) and isinstance(r1[1], str),
           err1 or f"shape={type(r1).__name__}")
    check_(f"action {aname}: the refusal is idempotent",
           isinstance(r2, tuple) and len(r2) == 2
           and isinstance(r2[0], bool) and isinstance(r2[1], str),
           err2 or f"shape={type(r2).__name__}")

# -- 5. on_unload --------------------------------------------------------
onunload = getattr(MOD, "on_unload", None)
if callable(onunload):
    try:
        onunload(CTX)
        check_("on_unload runs cleanly", True)
    except Exception as e:
        check_("on_unload runs cleanly", False, f"{type(e).__name__}: {e}")
else:
    check_("on_unload (not declared)", True)

finish(state, PID + " contract battery")
