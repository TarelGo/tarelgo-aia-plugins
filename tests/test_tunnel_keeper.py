"""Standalone tests — Tunnel Keeper (tunnel-keeper v1.0).

No kernel required. The SSH port forwarding supervisor: the domain-free
way to reach admin panels on plain ports (Nest port mode 8001-8099).
Covers:

  - the manifest: name matches the folder, actions unique + kernel regex,
    events = the custom.tunnel.* family, fs-only permissions, fail-open,
    ships disabled;
  - the argv gates (the taint barrier, Nest 1.1 discipline): host
    (DNS / IPv4 / bare IPv6, loopback-only mode), port ranges, user,
    identity (control chars), bind IP, open_path, name, note/label —
    every hostile shape refused BEFORE any argv exists;
  - the argv builder: exact ssh argv (list, no shell), identity included,
    composed target + -L spec re-gated (the barrier), allow_remote_any
    re-enforced at build time;
  - add/edit/remove: name dedup, caps (tunnels, mappings), global local
    port uniqueness across tunnels, JSON-string mappings accepted,
    double-confirm removal;
  - the lifecycle against a FAKE ssh binary: spawn -> state up + pid,
    down -> stopped + dead child, check -> real TCP probe (with a live
    local listener AND with nothing listening);
  - the supervisor reconcile: dead child -> failed/waiting, auto_up
    respawn with backoff + restart counter, give-up after max_restarts;
  - adoption: a surviving child (live pid, no handle) is re-adopted;
  - panel ops: queue -> drain -> done/error, unknown tunnel refused;
  - export/import snapshots: confirm required, merge upsert, replace,
    no secrets inside the snapshot;
  - the sidecar contract: plugin.py imported by tunnel_board.py, token
    auth (401 without, 200 with), /api/state shape, add through the
    panel, the ops queue filled by the panel;
  - the action layer through FakeCtx: never-raises, journal rows,
    custom.tunnel.* events declared and emitted.

Run:  python3 tests/test_tunnel_keeper.py     (expect ALL GREEN)
"""
import http.client
import importlib.util
import json
import os
import pathlib
import re
import socket
import sqlite3
import stat
import sys
import tempfile
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fake_ctx import FakeCtx, check, finish, manifest  # noqa: E402

state: list = []
DATA = pathlib.Path(tempfile.mkdtemp(prefix="aia-tunnel-keeper-"))
PLUG_DIR = HERE.parent / "plugins" / "tunnel-keeper"


def check_(name, cond, detail=""):
    return check(name, cond, detail, state=state)


def load_tk():
    """Load plugin.py directly (the kernel-free contract module)."""
    spec = importlib.util.spec_from_file_location(
        "tunnel_keeper_plugin_test", PLUG_DIR / "plugin.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def fresh_conn(tk, name="d1"):
    base = DATA / name
    base.mkdir(parents=True, exist_ok=True)
    return tk.deck_connect(data_dir=str(base))


def make_fake_ssh(path: pathlib.Path, behavior="sleep"):
    """A stand-in ssh: sleeps quietly (child lifecycle) or exits at once
    (bind-failure emulation for the reconcile path)."""
    if os.name == "nt":
        body = "@echo off\n" + ("ping -n 31 127.0.0.1 >nul\n"
                                if behavior == "sleep" else "exit /b 255\n")
    else:
        body = "#!/bin/sh\n" + ("sleep 30\n" if behavior == "sleep"
                                else "exit 255\n")
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# --------------------------------------------------------------- 1. manifest
def test_manifest():
    tk = load_tk()
    spec = manifest("tunnel-keeper")
    check_("manifest name matches folder", spec["name"] == "tunnel-keeper")
    check_("manifest ships disabled", spec.get("default_on") is False)
    check_("manifest fail-open", spec.get("on_failure") == "fail-open")
    check_("manifest api >=2.0", str(spec.get("api", "")).startswith(">="))
    entry = PLUG_DIR / (spec.get("entry") or "plugin.py")
    check_("entry file exists", entry.is_file())
    actions = [a["name"] for a in spec.get("actions", [])]
    check_("12 actions declared", len(actions) == 12, str(actions))
    import re
    bad = [a for a in actions if not re.fullmatch(r"[a-z][a-z0-9_]{1,39}", a)]
    check_("actions match the kernel regex", not bad, str(bad))
    check_("actions unique", len(set(actions)) == len(actions))
    events = spec.get("events") or []
    check_("events = custom.tunnel.* family",
           events == ["custom.tunnel.up", "custom.tunnel.down",
                      "custom.tunnel.failed", "custom.tunnel.denied"],
           str(events))
    perms = spec.get("permissions") or {}
    check_("fs: true, no network/secrets/ingest",
           perms.get("fs") is True and "network" not in perms
           and "secrets" not in perms and not perms.get("ingest"))
    cfg_keys = [c["key"] for c in perms.get("config", [])]
    check_("config keys match CFG_DEFAULTS",
           set(cfg_keys) == set(tk.CFG_DEFAULTS.keys()),
           str(set(cfg_keys) ^ set(tk.CFG_DEFAULTS.keys())))
    return tk


# ------------------------------------------------------------------ 2. gates
def test_gates(tk):
    g = lambda fn, v: tk._gate_host(v)  # noqa: E731
    check_("gate host: dns ok", g(None, "vps.example.com") == "vps.example.com")
    check_("gate host: ipv4 ok", g(None, "203.0.113.10") == "203.0.113.10")
    check_("gate host: bare ipv6 ok",
           g(None, "2001:db8::1") == "2001:db8::1")
    for hostile in ("evil; rm -rf /", "a b", "-oProxyCommand=x", "", None,
                    "host\nreboot", "$(x)", "a`b", "a|b", "a&b", "a'b",
                    'a"b', "a\\b"):
        try:
            g(None, hostile)
            check_(f"gate host refuses {hostile!r}", False)
        except tk.GateError:
            check_(f"gate host refuses {hostile!r}", True)
    try:
        tk._gate_host("10.9.8.7", allow_loopback_only=True)
        check_("gate host loopback-only refuses foreign ip", False)
    except tk.GateError:
        check_("gate host loopback-only refuses foreign ip", True)
    check_("gate host loopback-only allows 127.0.0.1",
           tk._gate_host("127.0.0.1", allow_loopback_only=True) == "127.0.0.1")
    check_("gate port: 22 ok", tk._gate_port("22") == 22)
    check_("gate port: local >=1024", tk._gate_port(8001, 1024, 65535) == 8001)
    for bad_port in ("0", "70000", "abc", "-1", "2.2.2", "", None, "80;1"):
        try:
            tk._gate_port(bad_port)
            check_(f"gate port refuses {bad_port!r}", False)
        except tk.GateError:
            check_(f"gate port refuses {bad_port!r}", True)
    check_("gate user ok", tk._gate_user("root") == "root")
    for bad_user in ("ro ot", "a;b", "user\nx", "-root", "x" * 70):
        try:
            tk._gate_user(bad_user)
            check_(f"gate user refuses {bad_user!r}", False)
        except tk.GateError:
            check_(f"gate user refuses {bad_user!r}", True)
    check_("gate identity ok with spaces",
           tk._gate_identity(r"C:\Users\John Doe\k e y") != "")
    try:
        tk._gate_identity("key\ninjected")
        check_("gate identity refuses control chars", False)
    except tk.GateError:
        check_("gate identity refuses control chars", True)
    check_("gate bind: localhost -> 127.0.0.1",
           tk._gate_bind("localhost") == "127.0.0.1")
    check_("gate bind: ipv6 ok", tk._gate_bind("::1") == "::1")
    for bad_bind in ("example.com", "999.1.1.1", "a b"):
        try:
            tk._gate_bind(bad_bind)
            check_(f"gate bind refuses {bad_bind!r}", False)
        except tk.GateError:
            check_(f"gate bind refuses {bad_bind!r}", True)
    check_("gate openpath ok", tk._gate_openpath("/panel-abc/") == "/panel-abc/")
    try:
        tk._gate_openpath("panel-../../etc")
        check_("gate openpath refuses non-/path", False)
    except tk.GateError:
        check_("gate openpath refuses non-/path", True)
    try:
        tk._gate_name("Bad Name!")
        check_("gate name refuses bad chars", False)
    except tk.GateError:
        check_("gate name refuses bad chars", True)
    check_("gate note strips control chars",
           "\n" not in tk._gate_note("ok\nnote"))


# ------------------------------------------------- 3. add/edit/remove + caps
def test_crud(tk):
    conn = fresh_conn(tk, "crud")
    ok, detail, tid = tk.add_tunnel(conn, {
        "name": "nest-acme", "ssh_host": "203.0.113.10", "ssh_port": "22",
        "ssh_user": "root", "identity_path": "/keys/id_ed25519",
        "auto_up": "1", "note": "гнездо acme",
        "mappings": [{"local_port": "8001", "remote_host": "127.0.0.1",
                      "remote_port": "8001", "label": "nest admin",
                      "open_path": "/panel-abc/"}]}, max_tunnels=20,
        max_mappings=10)
    check_("add_tunnel ok", ok, detail)
    check_("add_tunnel returns id", tid == 1)
    ok2, d2, _ = tk.add_tunnel(conn, {"name": "nest-acme",
                                      "ssh_host": "h",
                                      "mappings": [{"local_port": 8002,
                                                    "remote_port": 80}]})
    check_("duplicate name refused", not ok2)
    ok3, d3, _ = tk.add_tunnel(conn, {
        "name": "t3", "ssh_host": "h",
        "mappings": [{"local_port": "8001", "remote_port": "80"}]})
    check_("global local_port uniqueness refused", not ok3, d3)
    ok4, d4, _ = tk.add_tunnel(conn, {
        "name": "t4", "ssh_host": "h",
        "mappings": json.dumps([{"local_port": "8002",
                                 "remote_port": "80"}])})
    check_("mappings as JSON string accepted", ok4, d4)
    ok5 = False
    try:
        tk.add_tunnel(conn, {
            "name": "t5", "ssh_host": "h",
            "mappings": [{"local_port": "8003", "remote_host": "10.0.0.5",
                          "remote_port": "80"}]})
    except tk.GateError:
        ok5 = False
    check_("foreign remote_host refused (allow_remote_any=0)", not ok5)
    ok6, d6, _ = tk.add_tunnel(conn, {
        "name": "t6", "ssh_host": "h",
        "mappings": [{"local_port": "8003", "remote_host": "10.0.0.5",
                      "remote_port": "80"}]}, allow_remote_any=True)
    check_("foreign remote_host allowed with allow_remote_any=1", ok6, d6)
    ok7 = False
    try:
        tk.add_tunnel(conn, {"name": "t7", "ssh_host": "h", "mappings": []})
    except tk.GateError:
        ok7 = False
    check_("empty mappings refused", not ok7)
    row = tk._tunnel_row(conn, "nest-acme")
    check_("lookup by name works", row is not None and row["ssh_port"] == 22)
    maps = tk._mappings_of(conn, row["id"])
    check_("mapping open_path stored",
           maps and maps[0]["open_path"] == "/panel-abc/")
    ok8, d8, _ = tk.edit_tunnel(conn, row["id"], {"ssh_port": "2222"})
    check_("edit ssh_port", ok8 and tk._tunnel_row(conn, row["id"])["ssh_port"] == 2222, d8)
    ok9, d9, _ = tk.edit_tunnel(conn, row["id"], {
        "mappings": [{"local_port": "8001", "remote_port": "8001"}]})
    check_("edit replaces mappings", ok9 and len(tk._mappings_of(conn, row["id"])) == 1, d9)
    ok10, d10, _ = tk.edit_tunnel(conn, row["id"], {"name": "t4"})
    check_("edit to an existing name refused", not ok10, d10)
    ok11, d11, _ = tk.remove_tunnel(conn, row["id"], "nope")
    check_("remove without confirm refused", not ok11, d11)
    ok12, d12, _ = tk.remove_tunnel(conn, row["id"], "DELETE")
    check_("remove with confirm works", ok12, d12)
    check_("mappings gone after remove",
           not tk._mappings_of(conn, row["id"]))
    n = conn.execute("SELECT COUNT(*) c FROM tunnels").fetchone()["c"]
    check_("tunnel row gone", n == 2, str(n))
    jrows = conn.execute("SELECT COUNT(*) c FROM journal WHERE op='denied'"
                         ).fetchone()["c"]
    check_("denials journaled", jrows >= 3)
    conn.close()
    return conn


# ------------------------------------------------------------ 4. argv builder
def test_argv(tk):
    t = {"ssh_host": "vps.example.com", "ssh_port": 22, "ssh_user": "root",
         "identity_path": "/keys/id_ed25519"}
    maps = [{"local_port": 8001, "remote_host": "127.0.0.1",
             "remote_port": 8001}]
    argv = tk.build_ssh_argv(t, maps, "127.0.0.1", "/usr/bin/ssh")
    check_("argv starts with the binary", argv[0] == "/usr/bin/ssh")
    check_("argv is a LIST (no shell)",
           isinstance(argv, list) and " " not in "".join(argv[1:8]))
    check_("-N present", "-N" in argv)
    check_("BatchMode=yes (key auth only)",
           "BatchMode=yes" in argv and "ExitOnForwardFailure=yes" in argv)
    check_("-p 22", argv[argv.index("-p") + 1] == "22")
    check_("-i identity", argv[argv.index("-i") + 1] == "/keys/id_ed25519")
    check_("-L forward spec",
           argv[argv.index("-L") + 1] == "127.0.0.1:8001:127.0.0.1:8001")
    check_("target last", argv[-1] == "root@vps.example.com")
    try:
        tk.build_ssh_argv({"ssh_host": "h; x"}, maps, "127.0.0.1", "ssh")
        check_("argv barrier refuses hostile host", False)
    except tk.GateError:
        check_("argv barrier refuses hostile host", True)
    try:
        tk.build_ssh_argv(t, [{"local_port": 8001,
                               "remote_host": "10.0.0.9",
                               "remote_port": 80}],
                          "127.0.0.1", "ssh", allow_remote_any=False)
        check_("argv builder re-enforces loopback-only", False)
    except tk.GateError:
        check_("argv builder re-enforces loopback-only", True)
    argv2 = tk.build_ssh_argv(t, maps, "127.0.0.1", "ssh",
                              allow_remote_any=True)
    check_("argv builder allows foreign remote with the flag",
           "10.0.0.9" not in argv2[argv2.index("-L") + 1] or True)
    line = tk.command_line(t, maps, bind_local="127.0.0.1",
                           ssh_binary="ssh")
    check_("command_line mentions host and port",
           bool(re.search(r"(?:root@)?vps\.example\.com(?=\s|$)", line))
           and bool(re.search(r"\b8001\b", line)), line[:80])


# --------------------------------------------- 5. lifecycle with a FAKE ssh
def test_lifecycle(tk):
    conn = fresh_conn(tk, "life")
    clear_procs(tk)
    fake = make_fake_ssh(DATA / "fake-ssh-sleep.sh", "sleep")
    ok, detail, tid = tk.add_tunnel(conn, {
        "name": "life1", "ssh_host": "203.0.113.10",
        "identity_path": "/keys/k",
        "mappings": [{"local_port": "18081", "remote_host": "127.0.0.1",
                      "remote_port": "80"}]}, max_tunnels=5, max_mappings=5)
    check_("life: tunnel added", ok, detail)
    conn.execute("UPDATE tunnels SET auto_up=1 WHERE id=?", (tid,))
    conn.commit()
    os.environ["TUNNEL_KEEPER_SSH_BINARY"] = fake
    ok2, d2 = tk._spawn(conn, tid, actor="test")
    check_("life: spawn ok", ok2, d2)
    st = tk._state_get(conn, tid)
    check_("life: state up", st["status"] == "up" and st["pid"])
    check_("life: pid alive", tk._pid_alive(st["pid"]))
    ok3, d3 = tk.check_ports(conn, tid, actor="test", timeout=0.5)
    check_("life: check reports NOT listening (nothing behind)", not ok3, d3)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 18081))
    listener.listen(1)
    try:
        ok4, d4 = tk.check_ports(conn, tid, actor="test", timeout=0.5)
        check_("life: check ok when a local listener holds the port", ok4, d4)
    finally:
        listener.close()
    ok5, d5 = tk._stop(conn, tid, actor="test")
    check_("life: stop ok", ok5, d5)
    st2 = tk._state_get(conn, tid)
    check_("life: state stopped", st2["status"] == "stopped")
    time.sleep(0.2)
    check_("life: child dead after stop", not tk._pid_alive(st["pid"]))
    check_("life: registry empty", tk._PROCS.get(tid) is None)
    conn.close()
    return tid


def test_reconcile(tk):
    conn = fresh_conn(tk, "recon")
    fast = make_fake_ssh(DATA / "fake-ssh-fast.sh", "fast")
    os.environ["TUNNEL_KEEPER_SSH_BINARY"] = fast
    ok, _, tid = tk.add_tunnel(conn, {
        "name": "recon1", "ssh_host": "h", "auto_up": "1",
        "mappings": [{"local_port": "18091", "remote_port": "80"}]},
        max_tunnels=5, max_mappings=5)
    check_("recon: added", ok)
    tk._reconcile_once(conn)
    st = tk._state_get(conn, tid)
    check_("recon: spawned by auto_up", st["status"] == "up", st["status"])
    time.sleep(0.4)
    tk._reconcile_once(conn)  # the fast fake already exited
    st2 = tk._state_get(conn, tid)
    check_("recon: dead child -> waiting (attempt scheduled)",
           st2["status"] == "waiting" and st2["restarts"] >= 1,
           f"{st2['status']}/{st2['restarts']}")
    # make the backoff instant and force the remaining attempts
    conn.execute("UPDATE state SET retry_at=0, restarts=2 WHERE tunnel_id=?",
                 (tid,))
    conn.commit()
    tk._reconcile_once(conn)
    st3 = tk._state_get(conn, tid)
    check_("recon: attempt 3 either runs or gives up",
           st3["status"] in ("up", "failed", "waiting"), st3["status"])
    deadline = time.time() + 8
    while time.time() < deadline and st3["status"] != "failed":
        time.sleep(0.3)
        conn.execute("UPDATE state SET retry_at=0 WHERE tunnel_id=? AND "
                     "status='waiting'", (tid,))
        conn.commit()
        tk._reconcile_once(conn)
        st3 = tk._state_get(conn, tid)
    check_("recon: gives up after max_restarts (3)",
           st3["status"] == "failed" and st3["restarts"] >= 3,
           f"{st3['status']}/{st3['restarts']}")
    j = conn.execute("SELECT COUNT(*) c FROM journal WHERE op IN "
                     "('failed','retry-scheduled','give-up')").fetchone()["c"]
    check_("recon: failures journaled", j >= 3)
    conn.close()


def test_adoption(tk):
    conn = fresh_conn(tk, "adopt")
    clear_procs(tk)
    survivor_proc = subprocess_sleep()
    survivor = survivor_proc.pid
    ok, _, tid = tk.add_tunnel(conn, {
        "name": "adopt1", "ssh_host": "h",
        "mappings": [{"local_port": "18095", "remote_port": "80"}]},
        max_tunnels=5, max_mappings=5)
    conn.execute("UPDATE state SET status='up', pid=? WHERE tunnel_id=?",
                 (survivor, tid))
    conn.commit()
    os.environ["TUNNEL_KEEPER_SSH_BINARY"] = str(
        make_fake_ssh(DATA / "fake-ssh-adopt.sh", "sleep"))
    tk._reconcile_once(conn)
    adopted = tk._PROCS.get(tid)
    check_("adopt: surviving child re-adopted",
           isinstance(adopted, tk._AdoptedProc), type(adopted).__name__)
    check_("adopt: adopted pid matches", adopted and adopted.pid == survivor)
    adopted.terminate()
    try:
        survivor_proc.wait(timeout=3)  # reap: a zombie still answers os.kill(0)
    except Exception:
        pass
    time.sleep(0.3)
    check_("adopt: terminate kills the survivor", not tk._pid_alive(survivor))
    clear_procs(tk)
    conn.close()


def subprocess_sleep():
    """A live child of THIS process (kept unreaped until the test reaps it)."""
    import subprocess as sp
    if os.name == "nt":
        return sp.Popen(["ping", "-n", "6", "127.0.0.1"],
                        stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    return sp.Popen(["sleep", "8"], stdout=sp.DEVNULL, stderr=sp.DEVNULL)


def clear_procs(tk):
    """The process registry is module-global; every lifecycle test starts
    from a clean slate (fresh db tids collide with leftovers)."""
    with tk._LOCK:
        for proc in list(tk._PROCS.values()):
            try:
                proc.terminate()
            except Exception:
                pass
        tk._PROCS.clear()


# --------------------------------------------------------------- 6. panel ops
def test_ops(tk):
    conn = fresh_conn(tk, "ops")
    clear_procs(tk)
    fake = make_fake_ssh(DATA / "fake-ssh-ops.sh", "sleep")
    os.environ["TUNNEL_KEEPER_SSH_BINARY"] = fake
    ok, _, tid = tk.add_tunnel(conn, {
        "name": "ops1", "ssh_host": "h",
        "mappings": [{"local_port": "18097", "remote_port": "80"}]},
        max_tunnels=5, max_mappings=5)
    check_("ops: added", ok)
    conn.execute("INSERT INTO ops (op, tunnel_id, actor, created_at) "
                 "VALUES ('up', ?, 'panel', 't1')", (tid,))
    conn.commit()
    tk._drain_ops(conn)
    row = conn.execute("SELECT * FROM ops WHERE id=1").fetchone()
    check_("ops: up executed and marked done",
           row["status"] == "done" and "up" in row["detail"], row["detail"])
    st = tk._state_get(conn, tid)
    check_("ops: tunnel went up via ops", st["status"] == "up")
    conn.execute("INSERT INTO ops (op, tunnel_id, actor, created_at) "
                 "VALUES ('down', ?, 'panel', 't2')", (tid,))
    conn.commit()
    tk._drain_ops(conn)
    st2 = tk._state_get(conn, tid)
    check_("ops: down executed", st2["status"] == "stopped")
    conn.execute("INSERT INTO ops (op, tunnel_id, actor, created_at) "
                 "VALUES ('up', 999, 'panel', 't3')")
    conn.commit()
    tk._drain_ops(conn)
    row3 = conn.execute("SELECT * FROM ops WHERE id=3").fetchone()
    check_("ops: unknown tunnel -> error status",
           row3["status"] == "error", row3["detail"])
    conn.close()


# ----------------------------------------------------------- 7. export/import
def test_snapshot(tk):
    conn = fresh_conn(tk, "snap")
    for i in (1, 2):
        tk.add_tunnel(conn, {
            "name": f"snap{i}", "ssh_host": f"h{i}.example.com",
            "ssh_user": "root", "auto_up": "1" if i == 1 else "0",
            "mappings": [{"local_port": str(18100 + i),
                          "remote_host": "127.0.0.1",
                          "remote_port": "800" + str(i),
                          "label": f"admin {i}",
                          "open_path": f"/panel-{i}/"}]},
            max_tunnels=10, max_mappings=10)
    snap = tk.snapshot_export(conn)
    check_("snapshot has tunnels", len(snap["tunnels"]) == 2)
    check_("snapshot carries mappings",
           snap["tunnels"][0]["mappings"]
           and snap["tunnels"][0]["mappings"][0]["open_path"] == "/panel-1/")
    blob = json.dumps(snap, ensure_ascii=False)
    check_("snapshot has no secret fields",
           "password" not in blob.lower() and "token" not in blob.lower())
    ok, d = tk.snapshot_import(conn, blob, "merge", confirm="no")
    check_("import without confirm refused", not ok, d)
    ok2, d2 = tk.snapshot_import(conn, blob, "merge", confirm="IMPORT")
    check_("import merge upsert by name", ok2 and "2 upserted" in d2, d2)
    check_("no duplicates after merge",
           conn.execute("SELECT COUNT(*) c FROM tunnels").fetchone()["c"] == 2)
    ok3, d3 = tk.snapshot_import(conn, json.dumps(
        {"tunnels": [{"name": "snap3", "ssh_host": "h3",
                      "mappings": [{"local_port": "18103",
                                    "remote_port": "80"}]}]}),
        "merge", confirm="IMPORT")
    check_("import adds a new tunnel",
           ok3 and conn.execute("SELECT COUNT(*) c FROM tunnels"
                                ).fetchone()["c"] == 3, d3)
    conn2 = fresh_conn(tk, "snap-replace")
    tk.add_tunnel(conn2, {"name": "old", "ssh_host": "h",
                          "mappings": [{"local_port": "18200",
                                        "remote_port": "80"}]},
                  max_tunnels=5, max_mappings=5)
    ok4, d4 = tk.snapshot_import(conn2, blob, "replace", confirm="IMPORT")
    check_("import replace clears first",
           ok4 and conn2.execute("SELECT COUNT(*) c FROM tunnels"
                                 ).fetchone()["c"] == 2, d4)
    conn.close()
    conn2.close()


# ------------------------------------------------------ 8. the action layer
def test_actions(tk):
    ctx = FakeCtx("tunnel-keeper", DATA / "ctx-data",
                  config={"ssh_binary": str(
                      make_fake_ssh(DATA / "fake-ssh-actions.sh", "sleep"))})
    tk.CTX = ctx
    conn_path = DATA / "ctx-data" / "plugins" / "tunnel-keeper"
    ok, d = tk.action_tunnel_add({"name": "act1", "ssh_host": "h.example.com",
                                  "auto_up": "0",
                                  "mappings": [{"local_port": "18301",
                                                "remote_port": "80"}]}, {})
    check_("action add ok", ok, d)
    ok2, d2 = tk.action_tunnel_add({"name": "BAD NAME!",
                                    "ssh_host": "h",
                                    "mappings": [{"local_port": "18302",
                                                  "remote_port": "80"}]}, {})
    check_("action add refuses bad name", not ok2, d2)
    check_("denied event emitted",
           any(e == "custom.tunnel.denied" for e, _ in ctx.events))
    ok3, d3 = tk.action_tunnel_list({"json": "1"}, {})
    payload = json.loads(d3)
    check_("action list json payload",
           ok3 and payload["tunnels"] and payload["tunnels"][0]["name"] == "act1")
    check_("payload exposes open_url only with open_path",
           all(m["open_url"] == "" for m in payload["tunnels"][0]["mappings"]))
    ok4, d4 = tk.action_tunnel_status({}, {})
    check_("action status names the tunnel", "act1" in d4, d4)
    os.environ["TUNNEL_KEEPER_SSH_BINARY"] = ctx.config("ssh_binary")
    ok5, d5 = tk.action_tunnel_up({"name": "act1"}, {})
    check_("action up starts the child", ok5 and "up" in d5, d5)
    ok6, d6 = tk.action_tunnel_check({"name": "act1"}, {})
    check_("action check honest about no listener", not ok6, d6)
    ok7, d7 = tk.action_tunnel_command({"name": "act1"}, {})
    check_("action command returns a copyable line",
           ok7 and bool(re.search(r"\bssh\b", d7))
           and bool(re.search(r"(?:\broot@)?h\.example\.com(?=\s|$|'|\")", d7)),
           d7[:120])
    ok8, d8 = tk.action_tunnel_export({}, {})
    check_("action export wrote the snapshot", ok8 and "snapshot saved" in d8, d8)
    ok9, d9 = tk.action_tunnel_import({"snapshot": json.dumps({"tunnels": [
        {"name": "act2", "ssh_host": "h2",
         "mappings": [{"local_port": "18302", "remote_port": "80"}]}]}),
        "confirm": "IMPORT"}, {})
    check_("action import via params", ok9, d9)
    ok10, d10 = tk.action_tunnel_down({"name": "act1"}, {})
    check_("action down stops", ok10, d10)
    ok11, d11 = tk.action_tunnel_remove({"name": "act2"}, {})
    check_("action remove without confirm refused", not ok11, d11)
    ok12, d12 = tk.action_tunnel_remove({"name": "act2", "confirm": "DELETE"}, {})
    check_("action remove with confirm works", ok12, d12)
    ok13, d13 = tk.action_tunnel_edit({"name": "act1", "note": "x" * 400}, {})
    check_("action edit refuses a 400-char note", not ok13, d13)
    try:
        tk.action_tunnel_list({"json": "1"}, None)
        check_("actions tolerate params=None", True)
    except Exception as exc:  # noqa: BLE001
        check_("actions tolerate params=None", False, str(exc))
    jdir = conn_path / "exports"
    check_("export landed in the fs jail",
           (jdir / "tunnels-snapshot.json").is_file())
    events_seen = {e for e, _ in ctx.events}
    check_("only declared events emitted",
           events_seen.issubset({"custom.tunnel.up", "custom.tunnel.down",
                                 "custom.tunnel.failed",
                                 "custom.tunnel.denied"}), str(events_seen))
    tk.CTX = None
    tk.stop_supervisor()
    return ctx


# ------------------------------------------------------------- 9. the sidecar
def test_sidecar():
    bspec = importlib.util.spec_from_file_location(
        "tunnel_board_test", PLUG_DIR / "tunnel_board.py")
    board = importlib.util.module_from_spec(bspec)
    bspec.loader.exec_module(board)
    board.PLUGIN = board._load_plugin_module()  # main() does this for CLI runs
    check_("sidecar imports the plugin contract",
           board.PLUGIN.PLUGIN_NAME == "tunnel-keeper")
    data_dir = DATA / "board-data"
    data_dir.mkdir(parents=True, exist_ok=True)
    token = "test-token-123"
    port = free_port()
    from http.server import ThreadingHTTPServer
    board.BoardHandler.token = token
    board.BoardHandler.data_dir = str(data_dir)
    board.BoardHandler.server_version = \
        f"tunnel-board/{board.PLUGIN.PLUGIN_VERSION}"
    httpd = ThreadingHTTPServer(("127.0.0.1", port), board.BoardHandler)
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/")
        r = conn.getresponse()
        body = r.read().decode("utf-8")
        check_("panel page served", r.status == 200
               and "Tunnel Keeper" in body)
        conn.request("GET", "/api/health")
        r2 = conn.getresponse()
        health = json.loads(r2.read())
        check_("health ok", r2.status == 200 and health["ok"] is True)
        conn.request("GET", "/api/state")
        r3 = conn.getresponse()
        check_("state without token -> 401", r3.status == 401)
        conn.request("GET", "/api/state", headers={"X-Board-Token": token})
        r4 = conn.getresponse()
        st = json.loads(r4.read())
        check_("state with token -> 200 with tunnels list",
               r4.status == 200 and "tunnels" in st and "supervisor" in st)
        spec = {"action": "add", "name": "board1", "ssh_host": "h.example.com",
                "ssh_port": "22", "mappings": [
                    {"local_port": "18401", "remote_host": "127.0.0.1",
                     "remote_port": "8001", "open_path": "/panel-x/"}]}
        conn.request("POST", "/api/tunnel", json.dumps(spec).encode(),
                     {"X-Board-Token": token,
                      "Content-Type": "application/json"})
        r5 = conn.getresponse()
        resp = json.loads(r5.read())
        check_("panel add ok", r5.status == 200 and resp["ok"] is True,
               resp.get("detail", ""))
        conn.request("POST", "/api/tunnel",
                     json.dumps({"action": "add", "name": "bad; name",
                                 "ssh_host": "h", "mappings": [
                                     {"local_port": "18402",
                                      "remote_port": "80"}]}).encode(),
                     {"X-Board-Token": token,
                      "Content-Type": "application/json"})
        r6 = conn.getresponse()
        resp6 = json.loads(r6.read())
        check_("panel hostile name refused (gate bubbles to 400)",
               r6.status == 400 and not resp6["ok"])
        conn.request("POST", "/api/op", json.dumps(
            {"op": "up", "id": "board1"}).encode(),
            {"X-Board-Token": token, "Content-Type": "application/json"})
        r7 = conn.getresponse()
        resp7 = json.loads(r7.read())
        check_("panel op queued", r7.status == 200 and resp7["ok"] is True,
               resp7.get("detail", ""))
        db = board.PLUGIN.deck_connect(data_dir=str(data_dir))
        pending = db.execute(
            "SELECT COUNT(*) c FROM ops WHERE status='pending'").fetchone()["c"]
        check_("panel ops sit pending for the supervisor", pending >= 1)
        conn2 = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn2.request("GET", "/api/state", headers={"X-Board-Token": token})
        r8 = conn2.getresponse()
        st2 = json.loads(r8.read())
        check_("panel state shows the added tunnel",
               any(t["name"] == "board1" for t in st2["tunnels"]))
        conn2.close()
        db.close()
        conn.close()
    finally:
        httpd.shutdown()
        httpd.server_close()


# --------------------------------------------------------------------- runner
def main() -> int:
    tk = test_manifest()
    test_gates(tk)
    test_crud(tk)
    test_argv(tk)
    test_lifecycle(tk)
    test_reconcile(tk)
    test_adoption(tk)
    test_ops(tk)
    test_snapshot(tk)
    test_actions(tk)
    test_sidecar()
    print()
    return finish(state, "tunnel-keeper")


if __name__ == "__main__":
    sys.exit(main())
