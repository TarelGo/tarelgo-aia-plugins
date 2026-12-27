"""TarelGo AIA 1.1.0 — ledger base (TGF v2.5 §10, R1): the append-only
federation ledger with a hash chain.

R1 ships the interface and the SQLite backend ONLY (WAL, single-writer
queue, hash chain, retention). Postgres + dual-write is an AIA 2.0.0
deliverable (backend() refuses anything else).

Chain rule (the whole security story, in one line):

    record_hash = SHA-256(prev_hash + "|" + canonical_json(record_without_hash))

Genesis ``prev_hash`` is 64 zeros. Writes are serialized through one writer
thread (queue) so the chain can never fork under concurrency. Every record
carries ``retention_days`` and ``via`` (direct | gate_ai_proxy — the
Ecosystem Connector field, data-only in 1.1.0) plus the 2.0 placeholders
``scope`` / ``goal_id`` (§10 "заложить под 2.0").
"""
import hashlib
import json
import queue
import threading
from abc import ABC, abstractmethod
from datetime import datetime, timezone

from . import config, db

GENESIS_HASH = "0" * 64

# Columns of the ledger table (db.py owns the schema; this is the canonical
# field list used to build a record).
FIELDS = ("ts", "trace_id", "request_hash", "from_ref", "to_ref", "federation_id",
          "via", "action", "tokens", "status", "latency_ms", "retention_days",
          "scope", "goal_id", "prev_hash", "record_hash")


class LedgerError(RuntimeError):
    pass


def new_trace_id() -> str:
    """A fresh W3C trace id (32 hex, the ``traceparent`` trace-id part)."""
    return hashlib.sha256(_rand()).hexdigest()[:32]


def _rand() -> bytes:
    import secrets
    return secrets.token_bytes(16)


def request_hash(payload: dict) -> str:
    """SHA-256 over the canonical JSON of a request (§6 envelope preview)."""
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(body).hexdigest()


def _utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _chain_input(prev_hash: str, record: dict) -> bytes:
    return (prev_hash + "|" + json.dumps(
        record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    ).encode("utf-8")


def record_hash_of(prev_hash: str, record: dict) -> str:
    return hashlib.sha256(_chain_input(prev_hash, record)).hexdigest()


class LedgerBackend(ABC):
    """The storage seam (TGF §1: ``LedgerBackend`` interface + ``sqlite``)."""

    name = "abstract"

    @abstractmethod
    def append(self, record: dict) -> dict:
        """Persist one record; returns it with id/ts/prev_hash/record_hash."""

    @abstractmethod
    def last_hash(self) -> str:
        """The current head of the chain (GENESIS_HASH when empty)."""

    @abstractmethod
    def verify_chain(self, start_id: int = 0, end_id: int | None = None) -> dict:
        """Recompute the whole range; returns {ok, checked, broken_at, detail}."""

    @abstractmethod
    def sweep(self, retention_days: int | None = None) -> int:
        """Delete records past their retention; returns the removed count."""

    @abstractmethod
    def query(self, limit: int = 100, trace_id: str = "", federation_id: str = "") -> list[dict]:
        """Recent records (admin/panel reads)."""


class SQLiteLedger(LedgerBackend):
    """SQLite backend. One writer thread owns ALL inserts so the hash chain
    is strictly ordered even when several runs/plugins append at once."""

    name = "sqlite"

    def __init__(self, retention_days: int | None = None, worker: bool = True):
        self.retention_days = retention_days or config.TARELGO_LEDGER_RETENTION_DAYS
        self._q: "queue.Queue[tuple[dict, list]]" = queue.Queue(maxsize=10000)
        self._worker_on = worker
        self._done: threading.Event | None = None
        if worker:
            self._thread = threading.Thread(target=self._writer_loop,
                                            name="aia-ledger-writer", daemon=True)
            self._thread.start()

    # ------------------------------------------------------------ writer
    def _writer_loop(self) -> None:
        while True:
            record, acks = self._q.get()
            try:
                stored = self._write(record)
                for ev in acks:
                    ev.stored = stored
            finally:
                for ev in acks:
                    ev.set()

    class _Ack(threading.Event):
        stored: dict | None = None

    def append(self, record: dict) -> dict:
        """Queue one record and WAIT for the writer — append() returns the
        persisted record (id + hashes included). The prev_hash/record_hash
        pair is computed INSIDE the writer, so two concurrent appends can
        never read the same head and fork the chain."""
        clean = {k: record.get(k) for k in FIELDS}
        clean.setdefault("ts", _utcnow())
        clean.setdefault("retention_days", self.retention_days)
        clean["prev_hash"] = ""
        clean["record_hash"] = ""
        if not self._worker_on:
            return self._write(clean)
        ack = self._Ack()
        self._q.put((clean, [ack]))
        ack.wait(timeout=30)
        if not ack.is_set():
            raise LedgerError("ledger writer did not answer within 30s")
        return ack.stored  # type: ignore[return-value]

    def flush(self, timeout: float = 10.0) -> None:
        """Block until everything queued is written (tests, shutdown).
        append() already waits for its own ack, so this only needs to let
        the writer finish whatever it has popped from the queue."""
        if not self._worker_on:
            return
        import time as _t
        start = _t.time()
        while not self._q.empty() and _t.time() - start < timeout:
            _t.sleep(0.02)
        _t.sleep(0.02)  # one tick: let the writer commit the item it popped

    # ------------------------------------------------------------ storage
    def _write(self, rec: dict) -> dict:
        # The ONLY place the chain is stitched: read the head, sign, insert.
        # Single writer => strictly linear chain even under concurrency.
        prev = self.last_hash()
        rec = dict(rec)
        rec["prev_hash"] = prev
        body = {k: v for k, v in rec.items() if k != "record_hash"}
        rec["record_hash"] = record_hash_of(prev, body)
        cols = ", ".join(FIELDS)
        marks = ", ".join("?" for _ in FIELDS)
        cur = db.ex(f"INSERT INTO ledger({cols}) VALUES({marks})",
                    [rec.get(k) if rec.get(k) is not None else "" for k in FIELDS])
        out = dict(rec)
        out["id"] = cur
        return out

    def last_hash(self) -> str:
        row = db.one("SELECT record_hash FROM ledger ORDER BY id DESC LIMIT 1")
        return row["record_hash"] if row and row["record_hash"] else GENESIS_HASH

    def _rows(self, start_id: int = 0, end_id: int | None = None) -> list:
        sql = "SELECT * FROM ledger" + (" WHERE id>?" if start_id else "") + \
              (" AND id<=?" if end_id else "") + " ORDER BY id"
        args: list = []
        if start_id:
            args.append(start_id)
        if end_id:
            args.append(end_id)
        return db.q(sql, args)

    def verify_chain(self, start_id: int = 0, end_id: int | None = None) -> dict:
        rows = self._rows(start_id, end_id)
        prev = GENESIS_HASH
        if start_id:
            head = db.one("SELECT record_hash FROM ledger WHERE id<=? "
                          "ORDER BY id DESC LIMIT 1", [start_id])
            if head and head["record_hash"]:
                prev = head["record_hash"]
        checked = 0
        for r in rows:
            body = {k: r[k] for k in FIELDS if k != "record_hash"}
            expect = record_hash_of(prev, body)
            if r["record_hash"] != expect or (checked and r["prev_hash"] != prev):
                return {"ok": False, "checked": checked, "broken_at": r["id"],
                        "detail": f"record {r['id']} breaks the chain "
                                  f"(stored {r['record_hash'][:16]}…, expected {expect[:16]}…)"}
            prev = r["record_hash"]
            checked += 1
        return {"ok": True, "checked": checked, "broken_at": None, "detail": "chain ok"}

    def sweep(self, retention_days: int | None = None) -> int:
        days = int(retention_days or self.retention_days)
        con = db.connect()
        try:
            cur = con.execute(
                "DELETE FROM ledger WHERE CAST(retention_days AS INTEGER)>0 AND "
                "ts < datetime('now', ? || ' days')", [f"-{days}"])
            con.commit()
            return cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        finally:
            con.close()

    def query(self, limit: int = 100, trace_id: str = "", federation_id: str = "") -> list[dict]:
        sql = "SELECT * FROM ledger WHERE 1=1"
        args: list = []
        if trace_id:
            sql += " AND trace_id=?"
            args.append(trace_id)
        if federation_id:
            sql += " AND federation_id=?"
            args.append(federation_id)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(max(1, min(1000, int(limit))))
        return [dict(r) for r in db.q(sql, args)]


_DEFAULT: SQLiteLedger | None = None
_DEFAULT_LOCK = threading.Lock()


def backend(name: str | None = None) -> SQLiteLedger:
    """The configured backend (TARELGO_LEDGER_BACKEND). Only ``sqlite``
    exists in 1.1.0 — anything else refuses loudly (postgres is R4)."""
    global _DEFAULT
    chosen = (name or config.TARELGO_LEDGER_BACKEND or "sqlite").lower()
    if chosen not in ("sqlite",):
        raise LedgerError(
            f"ledger backend {chosen!r} is available in 2.0 (R4: postgres + dual-write); "
            "this kernel provides TARELGO_LEDGER_BACKEND=sqlite")
    with _DEFAULT_LOCK:
        if _DEFAULT is None or (name and _DEFAULT.name != chosen):
            _DEFAULT = SQLiteLedger()
        return _DEFAULT


def reset_backend() -> None:
    """Tests: drop the cached singleton (the data dir changes between tests)."""
    global _DEFAULT
    with _DEFAULT_LOCK:
        _DEFAULT = None


def append(record: dict) -> dict:
    return backend().append(record)


def record(trace_id: str = "", action: str = "", from_ref: str = "", to_ref: str = "",
           federation_id: str = "", via: str = "direct", tokens: int = 0,
           status: str = "ok", latency_ms: int = 0, request: dict | None = None,
           scope: str = "", goal_id: str = "") -> dict:
    """Build a well-formed record (defaults filled, request_hash computed)."""
    return {
        "ts": _utcnow(),
        "trace_id": trace_id or new_trace_id(),
        "request_hash": request_hash(request or {"action": action}),
        "from_ref": from_ref,
        "to_ref": to_ref,
        "federation_id": federation_id,
        "via": via,
        "action": action,
        "tokens": tokens,
        "status": status,
        "latency_ms": latency_ms,
        "retention_days": config.TARELGO_LEDGER_RETENTION_DAYS,
        "scope": scope,
        "goal_id": goal_id,
    }
