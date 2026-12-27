"""TarelGo AIA — TarelGo identity: tga_/tgf_/instance_id, Ed25519 keys.

v1.2.0 (TGF R1 + Hub network pull-forward). Implements the ID model of the
TarelGo Federation Infrastructure spec (v2.5):

- ``tga_``     — the node ID: "tga_" + 8 base32 chars, generated locally on
  first boot, once, forever. Globally unique regardless of federation.
- ``tgf_``     — federation ID: "tgf_" + 8 base32 chars (issued by
  aia.federation when a federation is created; reserved here).
- ``tgw_``     — Ways external ID: "tgw_" + 8 base32 chars (NOT generated in
  1.2.0 — Ways Hub ships in 2.0.0; the prefix is reserved).
- ``instance_id`` — UUID v4, generated locally on first boot, once, forever.

Immutable by design: there is no routine "change ID" command. The only
privileged path is the Architector procedure (Architector = the Creator of
this AIA, the program owner): creator.key (Ed25519, offline) +
TARELGO_CREATOR_UID + the literal confirm phrase
"I understand: this changes node identity." — three factors, audited, with
a mandatory encrypted backup taken before the change. Recovery does not
exist: losing creator.key means losing the ability to change the ID; the
node keeps working.

Files (all under data/):
- identity.json  — the public identity record (schema_version: 2)
- node.key       — Ed25519 private key, PEM, 0600 (signs every hub envelope)
- approval.key   — a SEPARATE Ed25519 key for HITL signing (2.0.0 forward
  compat); never used for ID operations
- backup.key     — AES-256-GCM key (0600) that encrypts identity backups
- backups/identity-backup-*.json.enc — encrypted, useless without backup.key

creator.key lives OFFLINE with the Creator. The server only ever stores the
public key fingerprint (enrolled once via the loopback-only CLI/API).
"""
import base64
import hashlib
import json
import os
import secrets
import time
import uuid
from datetime import datetime, timezone

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import config

IDENTITY_SCHEMA_VERSION = 2
CONFIRM_PHRASE = "I understand: this changes node identity."
BASE32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"  # RFC 4648

IDENTITY_FILE = "identity.json"
NODE_KEY_FILE = "node.key"
APPROVAL_KEY_FILE = "approval.key"
BACKUP_KEY_FILE = "backup.key"


# ---------------------------------------------------------------- id helpers
def _b32(n: int = 8) -> str:
    return "".join(BASE32[b % 32] for b in os.urandom(n))


def new_tga() -> str:
    return "tga_" + _b32(8)


def new_tgf() -> str:
    return "tgf_" + _b32(8)


def new_tgw() -> str:
    return "tgw_" + _b32(8)


def is_valid_id(value: str, prefix: str) -> bool:
    """tga_/tgf_/tgw_ + exactly 8 base32 chars."""
    if not isinstance(value, str) or not value.startswith(prefix):
        return False
    tail = value[len(prefix):]
    return len(tail) == 8 and all(c in BASE32 for c in tail)


def is_uuid(value: str) -> bool:
    """True when the value parses as a UUID (any RFC-4122 form). The v1.1.0
    R1 acceptance suite pins the instance_id shape with it."""
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, AttributeError, TypeError):
        return False


def instance_id_hash(instance_id: str) -> str:
    """base64url(SHA-256(ASCII(UUID))) — the hub compares these, never raw UUIDs."""
    d = hashlib.sha256(instance_id.encode("ascii")).digest()
    return base64.urlsafe_b64encode(d).decode("ascii").rstrip("=")


def canonical_json(obj) -> bytes:
    """Canonical JSON per the TGF spec: sorted keys, no whitespace, UTF-8.
    Total and deterministic: ``surrogatepass`` keeps even unpaired surrogates
    stable instead of raising mid-encode (bytes are identical for every
    well-formed string — only the pathological ones stop crashing)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8", "surrogatepass")


def obj_hash(obj) -> str:
    """base64url(SHA-256(canonical_json(obj))) — the certificate_hash shape."""
    return base64.urlsafe_b64encode(
        hashlib.sha256(canonical_json(obj)).digest()).decode("ascii").rstrip("=")


def fingerprint(pubkey_der: bytes) -> str:
    """SHA256:XX:YY:... over the raw 32-byte Ed25519 public key."""
    d = hashlib.sha256(pubkey_der).hexdigest().upper()
    return "SHA256:" + ":".join(d[i:i + 2] for i in range(0, len(d), 2))


# ---------------------------------------------------------------- key loading
def _data_path(name: str, data_dir=None):
    base = (data_dir or config.DATA_DIR)
    return base / name


def _load_or_create_key(path, data_dir=None) -> Ed25519PrivateKey:
    if path.exists():
        key = serialization.load_pem_private_key(path.read_bytes(), password=None)
        if not isinstance(key, Ed25519PrivateKey):
            raise TypeError(f"{path.name} is not an Ed25519 key")
        return key
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pem)
    path.chmod(0o600)
    return key


def _load_or_create_backup_key(path) -> bytes:
    if path.exists():
        return path.read_bytes()
    raw = AESGCM.generate_key(bit_length=256)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    path.chmod(0o600)
    return raw


def _pub_der(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def _pub_raw(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    )


# ---------------------------------------------------------------- signing API
def sign(priv: Ed25519PrivateKey, data: bytes) -> str:
    return base64.b64encode(priv.sign(data)).decode("ascii")


def verify(pub_der: bytes, data: bytes, sig_b64: str) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(
            serialization.load_der_public_key(pub_der).public_bytes(
                serialization.Encoding.Raw, serialization.PublicFormat.Raw)
            if len(pub_der) > 64 else pub_der
        ).verify(base64.b64decode(sig_b64), data)
        return True
    except (InvalidSignature, ValueError):
        return False


def verify_pem(pub_pem: str, data: bytes, sig_b64: str) -> bool:
    """Verify a signature against a PEM/DER public key string (hub members)."""
    try:
        pub = serialization.load_pem_public_key(pub_pem.encode())
        raw = pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        Ed25519PublicKey.from_public_bytes(raw).verify(base64.b64decode(sig_b64), data)
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


# ---------------------------------------------------------------- bootstrap
def bootstrap(data_dir=None) -> dict:
    """Load identity.json, creating keys + IDs on first boot. Idempotent.

    Never regenerates existing IDs. Migrates schema_version 1 -> 2 in place
    (adds missing fields; IDs, keys and timestamps are preserved as-is).
    """
    path = _data_path(IDENTITY_FILE, data_dir)
    if path.exists():
        rec = json.loads(path.read_bytes())
        ver = rec.get("schema_version", 1)
        if ver > IDENTITY_SCHEMA_VERSION:
            raise IdentityVersionError(
                f"identity.json schema_version {ver} is newer than this build "
                f"({IDENTITY_SCHEMA_VERSION}) — refusing to start (see TGF spec)"
            )
        changed = False
        if ver < IDENTITY_SCHEMA_VERSION:
            rec["schema_version"] = IDENTITY_SCHEMA_VERSION
            changed = True
        # v1.2.0: make sure every schema-2 field exists (migration is additive).
        defaults = {
            "tgw": None,                      # reserved for Ways Hub (2.0.0)
            "approval_key_ref": f"file:{APPROVAL_KEY_FILE}",
            "creator_key_ref": "offline:creator.key",
            "creator_pubkey_fingerprint": "",  # enrolled by the Architector
            "tgf": None,                       # set when a federation is created
        }
        for k, v in defaults.items():
            if k not in rec:
                rec[k] = v
                changed = True
        node = _load_or_create_key(_data_path(NODE_KEY_FILE, data_dir), data_dir)
        _load_or_create_key(_data_path(APPROVAL_KEY_FILE, data_dir), data_dir)
        _load_or_create_backup_key(_data_path(BACKUP_KEY_FILE, data_dir))
        fp = fingerprint(_pub_raw(node))
        if rec.get("fingerprint") != fp:
            rec["fingerprint"] = fp  # key re-created (e.g. restored w/o keys)
            changed = True
        if rec.get("public_key") != base64.b64encode(_pub_der(node)).decode():
            rec["public_key"] = base64.b64encode(_pub_der(node)).decode()
            changed = True
        if changed:
            _save(rec, path)
        return rec

    # First boot: generate everything silently, once, forever (TGF §2).
    node = _load_or_create_key(_data_path(NODE_KEY_FILE, data_dir), data_dir)
    _load_or_create_key(_data_path(APPROVAL_KEY_FILE, data_dir), data_dir)
    _load_or_create_backup_key(_data_path(BACKUP_KEY_FILE, data_dir))
    rec = {
        "schema_version": IDENTITY_SCHEMA_VERSION,
        "tga": new_tga(),
        "tgf": None,
        "tgw": None,
        "instance_id": str(uuid.uuid4()),
        "public_key": base64.b64encode(_pub_der(node)).decode("ascii"),
        "fingerprint": fingerprint(_pub_raw(node)),
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "approval_key_ref": f"file:{APPROVAL_KEY_FILE}",
        "creator_key_ref": "offline:creator.key",
        "creator_pubkey_fingerprint": "",
    }
    _save(rec, path)
    return rec


def _save(rec: dict, path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(path)
    path.chmod(0o600)


# ---------------------------------------------------------------- accessors
class Identity:
    """In-process view over identity.json + the node Ed25519 key."""

    def __init__(self, data_dir=None):
        self.data_dir = data_dir or config.DATA_DIR
        self.rec = bootstrap(self.data_dir)
        self.node = _load_or_create_key(_data_path(NODE_KEY_FILE, self.data_dir))
        self.backup_raw = _load_or_create_backup_key(_data_path(BACKUP_KEY_FILE, self.data_dir))

    # -- fields
    @property
    def tga(self) -> str:
        return self.rec["tga"]

    @property
    def tgf(self):
        return self.rec.get("tgf")

    @property
    def instance_id(self) -> str:
        return self.rec["instance_id"]

    @property
    def iid_hash(self) -> str:
        return instance_id_hash(self.rec["instance_id"])

    @property
    def fingerprint(self) -> str:
        return self.rec["fingerprint"]

    @property
    def public_key_b64(self) -> str:
        return self.rec["public_key"]

    @property
    def public_key_pem(self) -> str:
        der = base64.b64decode(self.rec["public_key"])
        pub = serialization.load_der_public_key(der)
        return pub.public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        ).decode("ascii")

    # -- signing
    def sign(self, data: bytes) -> str:
        return sign(self.node, data)

    def sign_obj(self, obj: dict) -> str:
        """Sign canonical_json(obj) — the envelope/certificate convention."""
        return sign(self.node, canonical_json(obj))

    # -- backup (encrypted with backup.key; offline copy is the Creator's job)
    def backup(self) -> str:
        nonce = os.urandom(12)
        bundle = {
            "identity": self.rec,
            "node_public_key": self.public_key_b64,
            "exported_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "schema_version": IDENTITY_SCHEMA_VERSION,
            "note": "encrypted with backup.key (AES-256-GCM); node/approval keys "
                    "are NOT in the bundle — copy data/*.key offline instead",
        }
        ct = AESGCM(self.backup_raw).encrypt(nonce, canonical_json(bundle), None)
        bdir = self.data_dir / "backups"
        bdir.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d-%H%M%S")
        out = bdir / f"identity-backup-{ts}.json.enc"
        out.write_bytes(nonce + ct)
        out.chmod(0o600)
        return str(out)

    # -- Architector enrollment (creator.key public part, once, loopback only)
    def enroll_creator(self, pubkey_pem: str) -> str:
        pub = serialization.load_pem_public_key(pubkey_pem.encode())
        raw = pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        fp = fingerprint(raw)
        self.rec["creator_pubkey_fingerprint"] = fp
        _save(self.rec, _data_path(IDENTITY_FILE, self.data_dir))
        return fp

    def creator_enrolled(self) -> bool:
        return bool(self.rec.get("creator_pubkey_fingerprint"))


# ---------------------------------------------------------------- reset flow
def _reset_check(identity: Identity, uid: str, confirm: str, challenge: str,
                 sig_b64: str) -> dict:
    """Three-factor Architector gate. Raises PermissionError / ValueError.

    1. TARELGO_CREATOR_UID must match the caller-supplied uid.
    2. The literal confirm phrase must be typed verbatim.
    3. The challenge issued seconds before must be signed by the enrolled
       creator.key (offline; the signature travels, the key never does).
    """
    expected_uid = config.env("TARELGO_CREATOR_UID")
    if not identity.creator_enrolled():
        raise PermissionError("no creator public key enrolled — run the "
                              "enroll-creator step first (loopback only)")
    if not expected_uid or uid != expected_uid:
        raise PermissionError("TARELGO_CREATOR_UID mismatch — Architector only")
    if confirm != CONFIRM_PHRASE:
        raise ValueError("confirm phrase mismatch")
    ch = _read_challenge(identity.data_dir, challenge)
    if not ch:
        raise ValueError("unknown or expired challenge")
    # The signature covers the canonical challenge object.
    payload = canonical_json({"challenge": ch["nonce"], "tga": identity.tga,
                              "instance_id": identity.instance_id})
    # The enrolled fingerprint is of the RAW pubkey; we verify against the
    # PEM the Creator pasted alongside the signature? No — the server keeps
    # only the fingerprint. The full creator public key must therefore be
    # presented at reset time and its fingerprint re-checked.
    if not sig_b64 or "|" not in sig_b64:
        raise ValueError("signature must be '<creator_pubkey_pem_b64>|<sig_b64>'")
    pem_b64, _, sig = sig_b64.partition("|")
    pem = base64.b64decode(pem_b64).decode("ascii")
    if fingerprint(serialization.load_pem_public_key(pem.encode()).public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    ) != identity.rec["creator_pubkey_fingerprint"]:
        raise PermissionError("creator public key does not match the enrolled "
                              "fingerprint")
    if not verify_pem(pem, payload, sig):
        raise ValueError("creator signature invalid")
    return ch


def issue_reset_challenge(identity: Identity) -> dict:
    """Loopback-only: a one-shot challenge the Creator signs offline."""
    ch = {"nonce": secrets.token_urlsafe(24), "issued_at": time.time(),
          "expires_at": time.time() + 300, "tga": identity.tga}
    cdir = identity.data_dir / "creator-challenges"
    cdir.mkdir(parents=True, exist_ok=True)
    p = cdir / f"{ch['nonce'][:8]}.json"
    p.write_text(json.dumps(ch))
    p.chmod(0o600)
    return ch


def _read_challenge(data_dir, nonce: str):
    if not nonce:
        return None
    p = data_dir / "creator-challenges" / f"{str(nonce)[:8]}.json"
    try:
        ch = json.loads(p.read_text())
        p.unlink(missing_ok=True)  # one-shot
        if ch.get("nonce") != nonce or ch["expires_at"] < time.time():
            return None
        return ch
    except (OSError, ValueError, KeyError):
        return None


def reset_identity(identity: Identity, uid: str, confirm: str, challenge: str,
                   sig_b64: str, new_tgf_needed: bool = True) -> dict:
    """The full Architector procedure: backup -> auto-leave federation ->
    new tga_/instance_id (tgf_ follows unless the federation itself survives
    on another core). Audited by the caller."""
    _reset_check(identity, uid, confirm, challenge, sig_b64)
    backup_path = identity.backup()
    old_tga = identity.rec["tga"]
    old_instance = identity.rec["instance_id"]
    # New node key => new tga_ + new fingerprint; instance_id re-rolled.
    node = Ed25519PrivateKey.generate()
    pem = node.private_bytes(serialization.Encoding.PEM,
                             serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())
    kpath = _data_path(NODE_KEY_FILE, identity.data_dir)
    kpath.write_bytes(pem)
    kpath.chmod(0o600)
    identity.node = node
    identity.rec.update({
        "tga": new_tga(),
        "instance_id": str(uuid.uuid4()),
        "public_key": base64.b64encode(_pub_der(node)).decode("ascii"),
        "fingerprint": fingerprint(_pub_raw(node)),
        "tgf": None,
        "creator_pubkey_fingerprint": identity.rec.get("creator_pubkey_fingerprint", ""),
    })
    _save(identity.rec, _data_path(IDENTITY_FILE, identity.data_dir))
    return {"backup": backup_path, "old_tga": old_tga, "tga": identity.rec["tga"],
            "old_instance_id": old_instance, "instance_id": identity.rec["instance_id"]}

# ------------------------------------------------- 1.1.0 compatibility layer
# The kernel (aia/web/app.py startup + every panel render) calls the 1.1.0
# module-level entry points. They stay; the behavior underneath is the
# schema-2 core. Core mode is SUPPORTED since 1.2.0, so nothing refuses it.
class IdentityError(RuntimeError):
    pass


class IdentityVersionError(IdentityError):
    """identity.json schema_version is newer than this build — refuse start."""


class FederationModeError(IdentityError):
    """The configured TARELGO_FEDERATION_MODE is not usable on this node."""


class PermissionDenied(PermissionError):
    pass


_CONF_MODES = ("off", "preview", "core")
_identity_cache = None


def _cached():
    global _identity_cache
    if _identity_cache is None:
        _identity_cache = Identity()
    return _identity_cache


def relocalize(data_dir=None):
    """Tests / multi-instance: point the cached identity at another data dir."""
    global _identity_cache
    _identity_cache = Identity(data_dir)
    return _identity_cache


def load_or_create() -> dict:
    """The cached identity record as a plain dict (1.1.0 contract)."""
    return _cached().rec


def ensure() -> dict:
    """Boot entry point (app startup + tests): generate/load the identity.
    1.2.0: core mode is fully supported (the Hub network), so the only
    refusal left is a newer identity schema (IdentityVersionError, §4)."""
    rec = bootstrap()
    m = str(config.env("TARELGO_FEDERATION_MODE", "preview")).strip().lower()
    if m not in _CONF_MODES:
        raise FederationModeError(
            "TARELGO_FEDERATION_MODE=" + repr(m) + " is not one of "
            + "|".join(_CONF_MODES))
    return rec


def masked_instance(instance_uuid: str) -> str:
    s = str(instance_uuid or "")
    return (s[:8] + "-****-" + s[-4:]) if len(s) > 12 else s


def fpr_short(fp: str, n: int = 16) -> str:
    return str(fp or "")[:n]


def backups(limit: int = 5) -> list:
    bdir = _data_path("backups")
    if not bdir.exists():
        return []
    return [p.name for p in
            sorted(bdir.glob("identity-backup-*.json.enc"), reverse=True)[:limit]]


def backup_identity() -> str:
    """Encrypted identity backup; returns the file path (1.1.0 contract)."""
    return _cached().backup()


def view() -> dict:
    """The Settings Identity block payload (§11.1). Never raises — a broken
    identity renders degraded and the panel keeps working."""
    try:
        me = _cached()
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "error": str(exc)[:200],
                "mode": config.env("TARELGO_FEDERATION_MODE", "preview")}
    rec = dict(me.rec)
    rec.update({
        "available": True,
        "instance_masked": masked_instance(me.instance_id),
        "fingerprint_short": fpr_short(me.fingerprint),
        "mode": config.env("TARELGO_FEDERATION_MODE", "preview"),
        "mode_core_error": False,  # core is supported since 1.2.0
        "creator_pinned": me.creator_enrolled(),
        "identity_backups": backups(),
        "approval_status": "ok" if _data_path(APPROVAL_KEY_FILE).exists() else "degraded",
    })
    return rec


def identity_reset(uid: str, confirm: str, signature: str, challenge: str = "") -> dict:
    """The Architector procedure (offline tooling door, 1.1.0 contract):
    `signature` is '<creator_pubkey_pem_b64>|<sig_b64>' over the canonical
    challenge object; `challenge` is the nonce from issue_reset_challenge()."""
    res = reset_identity(_cached(), uid=uid, confirm=confirm,
                         challenge=challenge, sig_b64=signature)
    return res
