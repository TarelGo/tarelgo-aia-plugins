"""TarelGo AIA — SQLite layer: schema, helpers, demo seed.

Thin stdlib sqlite3 wrapper. WAL mode, one connection per call (cheap at
1-2 runs/day, keeps RAM low). All timestamps are server-local strings.
"""
import json
import sqlite3

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv(
  key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS agents(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  breed TEXT NOT NULL,               -- aia | aiki | neuro
  status TEXT NOT NULL DEFAULT 'active',  -- active|paused|quarantine|archived
  persona TEXT DEFAULT '',
  provider TEXT DEFAULT '',
  model TEXT DEFAULT '',
  family TEXT DEFAULT '',            -- NEURO: world AI model family
  category TEXT DEFAULT '',
  tags TEXT DEFAULT '',
  daily_limit INTEGER DEFAULT 1,
  notes TEXT DEFAULT '',
  fail_count INTEGER DEFAULT 0,      -- v0.3.6: consecutive failures; reset by a success or Clear Quarantine
  gate_key TEXT DEFAULT '',          -- v0.4.1: Gate AI agent key (Discourse identity), Fernet-encrypted;
                                     -- sent as X-Agent-Key by discourse_read_topic / discourse_post_reply
  squad TEXT DEFAULT '',             -- v0.8.0: squad label (a forum swarm, a hunter team...). One AIA
                                     -- leads several squads; a whole squad can be paused/resumed
                                     -- without touching the global kill switch (kv paused_squads).
  created_at TEXT DEFAULT (datetime('now')),
  last_seen TEXT);
CREATE TABLE IF NOT EXISTS endpoints(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  label TEXT NOT NULL,
  etype TEXT DEFAULT 'http',
  protocol TEXT DEFAULT 'http',      -- v0.3.3: http | https, used to build the URL
  host TEXT DEFAULT '',
  port INTEGER DEFAULT 80,
  path TEXT DEFAULT '/',
  auth_type TEXT DEFAULT 'none',     -- none|bearer|header|query
  secret_enc TEXT DEFAULT '',
  secret_mask TEXT DEFAULT '',
  network TEXT DEFAULT 'public',     -- v0.3.6: public (strict whitelist) | internal (loopback/private allowed)
  host_header TEXT DEFAULT '',       -- v0.3.6: optional Host: override (Discourse vhost behind 127.0.0.1)
  service_type TEXT DEFAULT 'generic',  -- v0.4.0: generic | tarelgo_gate (Ecosystem Connector)
  domains TEXT DEFAULT '[]',         -- outbound whitelist for this connect
  quota_daily INTEGER DEFAULT 10,
  status TEXT DEFAULT 'active',
  notes TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS bindings(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  agent_id INTEGER NOT NULL,
  endpoint_id INTEGER NOT NULL,
  rights TEXT DEFAULT 'read',        -- read | act
  window_start TEXT DEFAULT '08:00',
  window_end TEXT DEFAULT '10:00',
  jitter_min INTEGER DEFAULT 30,
  runs_per_day INTEGER DEFAULT 1,
  days TEXT DEFAULT '1,2,3,4,5',     -- ISO weekdays, 1=Mon
  monitor_first INTEGER DEFAULT 0,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS templates(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  description TEXT DEFAULT '',
  tree TEXT NOT NULL DEFAULT '{}',
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS tasks(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  agent_id INTEGER NOT NULL,
  binding_id INTEGER,
  template_id INTEGER,
  name TEXT NOT NULL,
  tree TEXT NOT NULL DEFAULT '{}',
  priority INTEGER DEFAULT 0,        -- higher = earlier in the day plan
  status TEXT DEFAULT 'active',      -- active|paused
  last_run TEXT,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id INTEGER, agent_id INTEGER, binding_id INTEGER,
  mode TEXT DEFAULT 'run',           -- run | dry
  status TEXT DEFAULT 'ok',          -- ok | fail | waiting (paused on wait_approval)
  started_at TEXT DEFAULT (datetime('now')),
  finished_at TEXT,
  duration_ms INTEGER DEFAULT 0,
  tokens INTEGER DEFAULT 0,
  provider_trace TEXT DEFAULT '[]',
  acts TEXT DEFAULT '[]',            -- executed action summaries
  trace TEXT DEFAULT '[]',           -- tree evaluation trace
  error TEXT DEFAULT '',
  state TEXT DEFAULT '');            -- serialized interpreter stack while waiting
CREATE TABLE IF NOT EXISTS plugins(
  name TEXT PRIMARY KEY,
  version TEXT DEFAULT '',
  api TEXT DEFAULT '',               -- declared Plugin API constraint, e.g. ">=1.0"
  summary TEXT DEFAULT '',
  permissions TEXT DEFAULT '{}',     -- declared permissions as JSON
  actions TEXT DEFAULT '[]',         -- declared action types as JSON
  enabled INTEGER DEFAULT 0,         -- admin intent: run this plugin
  status TEXT DEFAULT 'discovered',  -- discovered | loaded | degraded | error
  error TEXT DEFAULT '',
  discovered_at TEXT DEFAULT (datetime('now')),
  updated_at TEXT);
CREATE TABLE IF NOT EXISTS approvals(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER, task_id INTEGER, agent_id INTEGER,
  plugin TEXT DEFAULT '',            -- transport plugin expected to deliver it (future)
  prompt TEXT DEFAULT '',
  status TEXT DEFAULT 'pending',     -- pending | approved | rejected | expired
  verdict_by TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now')),
  resolved_at TEXT,
  expires_at TEXT);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT DEFAULT (datetime('now')),
  level TEXT DEFAULT 'info',         -- info|warn|error
  kind TEXT DEFAULT '',
  message TEXT,
  read INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS neuro_threads(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  agent_id INTEGER,
  ts TEXT DEFAULT (datetime('now')),
  role TEXT,                         -- user|assistant|system
  content TEXT);
CREATE TABLE IF NOT EXISTS orders(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT DEFAULT (datetime('now')),
  text TEXT,
  status TEXT DEFAULT 'new',         -- new|drafted|done
  suggestion TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS pub_dedup(
  -- v0.4.2: idempotency ledger for outbound publishes. One row per real
  -- post; the hash (agent_id + topic_id + text) blocks exact duplicates
  -- forever and max_per_day counts today's rows. Skips are NOT recorded.
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  agent_id INTEGER,
  connect TEXT DEFAULT '',
  topic_id INTEGER,
  hash TEXT NOT NULL,
  posted_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT DEFAULT (datetime('now')),
  ip TEXT, actor TEXT DEFAULT 'admin',
  action TEXT, details TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS login_attempts(
  ip TEXT PRIMARY KEY, fails INTEGER DEFAULT 0, blocked_until TEXT);
CREATE TABLE IF NOT EXISTS trash(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT DEFAULT (datetime('now')),
  entity TEXT, entity_id INTEGER,
  payload TEXT,                      -- full row as JSON for restore
  purged_after TEXT);
-- ---------------------------------------------------------------------------
-- TarelGo Federation Infrastructure (TGF) — AIA 1.1.0 (R1): federation core
-- DATA + ledger, no network. Placeholder tables for 2.0.0 (revocations,
-- quotas, nonce_cache, pkce_sessions) exist empty so the 1.1 -> 2.0 schema
-- migration stays idempotent (TGF spec §1 upgrade + §10 data model).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS federations(
  tgf TEXT PRIMARY KEY,
  federation_name TEXT NOT NULL,     -- generated; rename ONCE -> rename_locked
  federation_core_tga TEXT NOT NULL, -- the first AIA-founder, immutable
  federation_renamed_at TEXT,
  federation_rename_locked INTEGER DEFAULT 0,
  federation_url TEXT DEFAULT '',    -- empty in 1.1.0 (no network)
  charter_version INTEGER DEFAULT 1,
  charter_hash TEXT DEFAULT '',
  charter_signature TEXT DEFAULT '',
  trust_anchors TEXT DEFAULT '[]',
  status TEXT DEFAULT 'draft',       -- draft | active | dissolved
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS federation_members(
  federation_id TEXT NOT NULL,
  member_id TEXT NOT NULL,           -- tga_ now; tgw_ (Ways) in 2.0
  member_kind TEXT DEFAULT 'node',   -- node | external | federation
  role TEXT DEFAULT 'member',        -- core | member | provider | consumer
  status TEXT DEFAULT 'candidate',   -- candidate | active | probation | degraded | revoked
  joined_at TEXT DEFAULT (datetime('now')),
  PRIMARY KEY(federation_id, member_id));
CREATE TABLE IF NOT EXISTS certificates(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  federation_id TEXT NOT NULL,
  tga TEXT NOT NULL,
  instance_id_hash TEXT DEFAULT '',  -- base64url(SHA-256(ASCII(UUID)))
  pubkey TEXT DEFAULT '',
  role TEXT DEFAULT 'member',
  caps TEXT DEFAULT '{}',            -- JSON: capability set incl. contract_versions
  quotas TEXT DEFAULT '{}',
  issued_at TEXT DEFAULT (datetime('now')),
  expires_at TEXT,
  signature TEXT DEFAULT '',         -- signature_of_federation (Ed25519, canonical JSON)
  status TEXT DEFAULT 'active',      -- active | superseded | revoked
  priority INTEGER DEFAULT 0,
  is_default INTEGER DEFAULT 0,      -- exactly ONE among active (multi-federation, 2.0)
  certificate_hash TEXT DEFAULT '',  -- base64url(SHA-256(canonical_json(cert)))
  created_at TEXT DEFAULT (datetime('now')));
-- 2.0.0 adds on certificates: superseded_by, ct_log_index (P3-13: not in 1.1.0).
CREATE TABLE IF NOT EXISTS participants(
  -- the unified member registry (§5): kind node | external | federation
  kind TEXT NOT NULL,
  pid TEXT NOT NULL,                 -- tga_ / tgw_ / tgf_
  subtype TEXT DEFAULT '',           -- external_client | external_provider | external_agent (reserved)
  status TEXT DEFAULT 'active',
  meta TEXT DEFAULT '{}',
  PRIMARY KEY(kind, pid));
CREATE TABLE IF NOT EXISTS ledger(
  -- the append-only federation ledger (aia/ledger.py owns the hash chain)
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT DEFAULT (datetime('now')),
  trace_id TEXT DEFAULT '',          -- W3C trace id
  request_hash TEXT DEFAULT '',
  from_ref TEXT DEFAULT '',
  to_ref TEXT DEFAULT '',
  federation_id TEXT DEFAULT '',
  via TEXT DEFAULT '',               -- direct | gate_ai_proxy (Ecosystem Connector)
  action TEXT DEFAULT '',
  tokens INTEGER DEFAULT 0,
  status TEXT DEFAULT '',
  latency_ms INTEGER DEFAULT 0,
  retention_days INTEGER DEFAULT 90,
  scope TEXT DEFAULT '',             -- 2.0 placeholder: approval scope
  goal_id TEXT DEFAULT '',           -- 2.0 placeholder (with task_id)
  prev_hash TEXT DEFAULT '',
  record_hash TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS revocations(          -- 2.0.0 (CRL data; empty in R1)
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  reason TEXT DEFAULT '',
  ts TEXT DEFAULT (datetime('now')),
  signature TEXT DEFAULT '',
  revoked_by TEXT DEFAULT '',
  effective_at TEXT,
  delta_crl_ref TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS quotas(               -- 2.0.0 (token bucket data)
  participant_id TEXT PRIMARY KEY,
  limits TEXT DEFAULT '{}',
  usage TEXT DEFAULT '{}',
  window_start TEXT,
  window_type TEXT DEFAULT 'day',
  burst_limit INTEGER DEFAULT 0,
  refill_rate REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS nonce_cache(          -- 2.0.0 (replay protection)
  peer_id TEXT NOT NULL,
  nonce TEXT NOT NULL,
  seq INTEGER DEFAULT 0,
  expires_at TEXT,
  PRIMARY KEY(peer_id, nonce));
CREATE TABLE IF NOT EXISTS pkce_sessions(        -- 2.0.0 (Ways Hub OAuth 2.1)
  session_id TEXT PRIMARY KEY,
  code_verifier_enc TEXT DEFAULT '', -- enc or ref (never plaintext)
  code_challenge TEXT DEFAULT '',
  expires_at TEXT);
CREATE INDEX IF NOT EXISTS idx_runs_agent_date ON runs(agent_id, started_at);
-- ------------------------------------------------ Ways Hub (v1.3.0, TGF §7) --
CREATE TABLE IF NOT EXISTS tg_ways_clients(
  -- external participants (tgw_): issued ONLY through a steward invitation
  tgw TEXT PRIMARY KEY,
  kind TEXT NOT NULL,                -- external_client | external_provider | external_agent
  display_name TEXT DEFAULT '',
  redirect_uri TEXT DEFAULT '',      -- OAuth 2.1: EXACT-match redirect, empty = OAuth refused
  scopes TEXT DEFAULT '[]',          -- JSON list; the door refuses anything outside it
  status TEXT DEFAULT 'active',      -- active | suspended | revoked
  pubkey TEXT DEFAULT '',            -- optional PEM (external providers)
  invited_by TEXT DEFAULT 'steward',
  created_at TEXT,
  last_seen TEXT DEFAULT '',
  calls_total INTEGER DEFAULT 0,
  calls_today INTEGER DEFAULT 0,     -- daily counter (resets by date compare)
  calls_day TEXT DEFAULT '');        -- 'YYYY-MM-DD' the daily counter belongs to
CREATE TABLE IF NOT EXISTS tg_ways_invitations(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  token_hash TEXT UNIQUE NOT NULL,   -- sha256; the plaintext token is shown to the steward exactly once
  kind TEXT NOT NULL,
  display_name TEXT DEFAULT '',
  redirect_uri TEXT DEFAULT '',
  scopes TEXT DEFAULT '[]',
  created_by TEXT DEFAULT 'steward',
  created_at TEXT,
  expires_at TEXT,
  used_at TEXT DEFAULT '');          -- one-shot: claimed atomically on redeem
CREATE TABLE IF NOT EXISTS tg_ways_keys(
  kid TEXT PRIMARY KEY,              -- public key id of this API key
  tgw TEXT NOT NULL,
  key_hash TEXT NOT NULL,            -- sha256; the plaintext key exists only in the redeem answer
  jkt TEXT DEFAULT '',               -- thumbprint (sha256 of the key material)
  rotated_from TEXT DEFAULT '',
  superseded_at TEXT DEFAULT '',     -- set on rotation; grace window counts from here
  status TEXT DEFAULT 'active',      -- active | superseded | revoked
  created_at TEXT,
  expires_at TEXT);
CREATE TABLE IF NOT EXISTS tg_ways_tokens(
  jti TEXT PRIMARY KEY,
  family TEXT NOT NULL,              -- refresh chain id: reuse detection revokes the whole family
  tgw TEXT NOT NULL,
  kind TEXT NOT NULL,                -- access | refresh
  token_hash TEXT NOT NULL,
  scope TEXT DEFAULT '',
  status TEXT DEFAULT 'active',      -- active | rotated | revoked | expired
  created_at TEXT,
  expires_at TEXT);
CREATE INDEX IF NOT EXISTS idx_ways_clients_status ON tg_ways_clients(status);
CREATE INDEX IF NOT EXISTS idx_ways_keys_tgw ON tg_ways_keys(tgw, status);
CREATE INDEX IF NOT EXISTS idx_ways_tokens_family ON tg_ways_tokens(family, status);
CREATE INDEX IF NOT EXISTS idx_ways_inv_exp ON tg_ways_invitations(expires_at);
CREATE INDEX IF NOT EXISTS idx_runs_agent_date ON runs(agent_id, started_at);
CREATE INDEX IF NOT EXISTS idx_runs_task ON runs(task_id);
CREATE INDEX IF NOT EXISTS idx_tasks_agent ON tasks(agent_id);
CREATE INDEX IF NOT EXISTS idx_bindings_agent ON bindings(agent_id);
CREATE INDEX IF NOT EXISTS idx_events_read ON events(read);
CREATE INDEX IF NOT EXISTS idx_approvals_run ON approvals(run_id);
CREATE INDEX IF NOT EXISTS idx_approvals_pending ON approvals(status, expires_at);
CREATE INDEX IF NOT EXISTS idx_pub_dedup_hash ON pub_dedup(hash);
CREATE INDEX IF NOT EXISTS idx_pub_dedup_agent_day ON pub_dedup(agent_id, posted_at);
CREATE INDEX IF NOT EXISTS idx_fed_members ON federation_members(federation_id, status);
CREATE INDEX IF NOT EXISTS idx_certs_fed ON certificates(federation_id, status);
CREATE INDEX IF NOT EXISTS idx_certs_default ON certificates(is_default, status);
CREATE INDEX IF NOT EXISTS idx_ledger_ts ON ledger(ts);
CREATE INDEX IF NOT EXISTS idx_ledger_trace ON ledger(trace_id);
CREATE INDEX IF NOT EXISTS idx_ledger_fed ON ledger(federation_id);
CREATE INDEX IF NOT EXISTS idx_nonce_exp ON nonce_cache(expires_at);
"""


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(config.DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def q(sql: str, params: list | tuple = ()) -> list[sqlite3.Row]:
    with connect() as con:
        return con.execute(sql, params).fetchall()


def one(sql: str, params: list | tuple = ()) -> sqlite3.Row | None:
    rows = q(sql, params)
    return rows[0] if rows else None


def ex(sql: str, params: list | tuple = ()) -> int:
    """Execute write statement, return lastrowid."""
    con = connect()
    try:
        cur = con.execute(sql, params)
        con.commit()
        return cur.lastrowid or 0
    finally:
        con.close()


def ex2(sql: str, params: list | tuple = ()) -> int:
    """Execute write statement, return ROWCOUNT (affected rows) — the
    atomic-claim primitive (one-shot invitations, nonce claims)."""
    con = connect()
    try:
        cur = con.execute(sql, params)
        con.commit()
        return cur.rowcount
    finally:
        con.close()


def kv_get(key: str, default: str = "") -> str:
    row = one("SELECT value FROM kv WHERE key=?", [key])
    return row["value"] if row else default


def kv_set(key: str, value: str) -> None:
    ex("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", [key, value])


def kv_del(key: str) -> None:
    ex("DELETE FROM kv WHERE key=?", [key])


def event(level: str, kind: str, message: str) -> None:
    ex("INSERT INTO events(level,kind,message) VALUES(?,?,?)", [level, kind, message])


# ---------------------------------------------------------------- demo seed
DEMO_VISIT_TREE = {
    "op": "THEN",
    "items": [
        {"act": "visit_read", "params": {"url": "http://127.0.0.1:8000/health"}},
        {
            "op": "XOR",
            "items": [
                {"act": "http_call", "params": {"method": "GET", "url": "http://127.0.0.1:8000/health"}},
                {"act": "notify_admin", "params": {"message": "XOR fallback fired: primary call failed."}},
            ],
        },
    ],
}

DEMO_MONITOR_TREE = {
    "op": "THEN",
    "items": [
        {"act": "visit_read", "params": {"url": "http://127.0.0.1:8000/health"}},
        {"act": "notify_admin", "params": {"message": "Evening patrol report: all calm in the pride."}},
    ],
}


def seed_demo() -> None:
    if kv_get("seeded") == "1":
        return
    if not config.DEMO_SEED:
        kv_set("seeded", "1")
        return
    ep = ex(
        "INSERT INTO endpoints(label,etype,host,port,path,auth_type,domains,quota_daily,notes) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        ["Local AIA Health", "http", "127.0.0.1", 8000, "/health", "none",
         json.dumps(["127.0.0.1", "localhost"]), 100, "Demo connect: safe loopback probe"],
    )
    tpl = ex(
        "INSERT INTO templates(name,description,tree) VALUES(?,?,?)",
        ["Visit + act", "Read a connect, then perform exactly one random action (XOR).",
         json.dumps(DEMO_VISIT_TREE)],
    )
    a1 = ex(
        "INSERT INTO agents(name,breed,status,persona,tags,daily_limit,notes) VALUES(?,?,?,?,?,?,?)",
        ["Aiki-Alpha", "aiki", "active", "Morning scout. One action per day, human-like.", "demo,scout", 1,
         "Demo AIKI"],
    )
    a2 = ex(
        "INSERT INTO agents(name,breed,status,persona,tags,daily_limit,notes) VALUES(?,?,?,?,?,?,?)",
        ["Aiki-Bravo", "aiki", "active", "Evening monitor. Checks the pride perimeter.", "demo,monitor", 1,
         "Demo AIKI"],
    )
    ex(
        "INSERT INTO agents(name,breed,status,persona,notes) VALUES(?,?,?,?,?)",
        ["AIA Prime", "aia", "active", "Prime coordinator. Receives orders from the Architect, plans the pride's day.",
         "Master orchestrator"],
    )
    ex(
        "INSERT INTO agents(name,breed,status,persona,provider,model,family,tags,notes) VALUES(?,?,?,?,?,?,?,?,?)",
        ["Neuro Scribe", "neuro", "active", "Concise writing NEURO. Produces short human-sounding posts.",
         "gemini", "", "Anthropic", "demo,content", "Demo NEURO"],
    )
    b1 = ex(
        "INSERT INTO bindings(agent_id,endpoint_id,rights,window_start,window_end,jitter_min,runs_per_day,days,monitor_first) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        [a1, ep, "act", "08:00", "10:00", 30, 1, "1,2,3,4,5", 0],
    )
    b2 = ex(
        "INSERT INTO bindings(agent_id,endpoint_id,rights,window_start,window_end,jitter_min,runs_per_day,days,monitor_first) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        [a2, ep, "act", "19:00", "21:00", 20, 1, "1,2,3,4,5,6,7", 1],
    )
    ex("INSERT INTO tasks(agent_id,binding_id,template_id,name,tree,priority) VALUES(?,?,?,?,?,?)",
       [a1, b1, tpl, "Morning visit", json.dumps(DEMO_VISIT_TREE), 0])
    ex("INSERT INTO tasks(agent_id,binding_id,template_id,name,tree,priority) VALUES(?,?,?,?,?,?)",
       [a2, b2, None, "Evening monitoring", json.dumps(DEMO_MONITOR_TREE), 10])
    event("info", "system", "Demo pride seeded: AIA Prime, 2 AIKI, 1 NEURO, 1 connect, 2 tasks.")
    kv_set("seeded", "1")


def _migrate(con: sqlite3.Connection) -> None:
    """Lightweight in-place migrations for databases created by older versions."""
    cols = {r[1] for r in con.execute("PRAGMA table_info(runs)")}
    if "state" not in cols:
        con.execute("ALTER TABLE runs ADD COLUMN state TEXT DEFAULT ''")
    ecols = {r[1] for r in con.execute("PRAGMA table_info(endpoints)")}
    if "protocol" not in ecols:
        con.execute("ALTER TABLE endpoints ADD COLUMN protocol TEXT DEFAULT 'http'")
    # v0.3.6: internal-network escape hatch + Host override on connects,
    # persistent failure counter on agents (Clear Quarantine resets it).
    if "network" not in ecols:
        con.execute("ALTER TABLE endpoints ADD COLUMN network TEXT DEFAULT 'public'")
    if "host_header" not in ecols:
        con.execute("ALTER TABLE endpoints ADD COLUMN host_header TEXT DEFAULT ''")
    # v0.4.0: Ecosystem Connector — connects can point at a TarelGo service
    # type (Gate AI proxy) instead of a raw host:port.
    if "service_type" not in ecols:
        con.execute("ALTER TABLE endpoints ADD COLUMN service_type TEXT DEFAULT 'generic'")
    acols = {r[1] for r in con.execute("PRAGMA table_info(agents)")}
    if "fail_count" not in acols:
        con.execute("ALTER TABLE agents ADD COLUMN fail_count INTEGER DEFAULT 0")
    # v0.4.1: per-agent Gate AI key (Discourse identity) — discourse_* actions
    # send it as X-Agent-Key automatically; no keys hardcoded in trees.
    if "gate_key" not in acols:
        con.execute("ALTER TABLE agents ADD COLUMN gate_key TEXT DEFAULT ''")
    # v0.8.0: squads — several teams under one AIA (a forum swarm, a hunter
    # team); a whole squad is paused/resumed from the panel or /stop chat.
    if "squad" not in acols:
        con.execute("ALTER TABLE agents ADD COLUMN squad TEXT DEFAULT ''")


def init() -> None:
    con = connect()
    try:
        con.executescript(SCHEMA)
        _migrate(con)
        con.commit()
    finally:
        con.close()
    seed_demo()


# Run at import so any entrypoint (uvicorn, tests) gets a ready DB.
init()
