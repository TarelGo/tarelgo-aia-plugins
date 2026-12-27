"""TarelGo AIA — Skills (v0.9.99, TarelGo Skill Pack 1.0).

Bundle format: **tarelgo-skill/1.0** — every bundle self-identifies with the
`format:` tag in its front-matter, so any person or tool that opens a skill
immediately sees whose standard it speaks. That tag is the anchor of the
future skill-sharing format: bundles carry the brand, the kernel enforces it.
A SKILL is a bundle of INSTRUCTIONS + REFERENCE DATA, never executable
code. Where a plugin is Python running inside the kernel process, a skill
is text an agent READS and then acts on through the normal, guarded action
surface (every action still passes the kernel hook chain, the tree
validator and the security plugins). That is the whole security posture:

    skills are data -> the kernel never executes a skill -> a hostile
    skill can only try to talk an agent into something, and every
    dangerous move still hits HITL / tool-call-policy-enforcer / quotas.

Bundle contract (SKILL.md, YAML front-matter + markdown body):

    ---
    format: tarelgo-skill/1.0 # REQUIRED — the standard this bundle speaks
    api: ">=1.0"              # Skills API constraint (only >= supported)
    name: release-notes       # [a-z][a-z0-9-]{1,31}, unique per instance
    version: 1.0.0
    publisher: tarelgo.dev    # free label; TRUST comes from the KEY, not the label
    description: ...
    caps:                     # what the skill will ASK agents to do (display
      network: [api.tarelgo.com]   # only in v1.0 — the admin review surface)
      actions: [http_call, notify_admin]
    limits:
      runs_per_day: 50        # kernel-enforced at skill_use
    ---
    (markdown body — the procedure the agent follows)

Trust pipeline (all kernel-enforced, all audited):

  install  — every file hashed (SHA-256); file allowlist (.md .txt .json
             .yaml .csv ONLY — no executables, ever); size/count caps;
             bundle copied into data/skills/<name>/
  sign     — the instance publishes with its own ed25519 key (auto-generated,
             private half Fernet-encrypted at rest); the signature covers the
             canonical manifest (front-matter + every file hash)
  verify   — a signature from a publisher key pinned in the trust store
             (admin-managed) -> status "verified"; anything else -> status
             "quarantined": present in the panel, NEVER usable by agents
  review   — the admin reads the body in the panel and accepts it
             (accept-after-review, the supply_repin pattern) -> "reviewed";
             this is the HITL gate for unsigned/unknown-publisher skills
  use      — act_skill_use re-hashes the body on EVERY call: drift (someone
             swapped SKILL.md on disk or in the DB) -> instant
             auto-quarantine + error bell + refusal
  caps     — runs_per_day enforced via the daily kv counter

No skill can ever change its own status or permissions: every mutation goes
through the admin panel routes (argon2 session + CSRF), and the agent-facing
surface (act_skill_use, /api/v1/skills) is strictly read-only.

The DISTRIBUTION standard rides on top of the bundle format: an exported
skill travels as a **TarelGo skill artifact** — a single `.tskill` file
(ZIP envelope, `tarelgo-artifact/1.0`) that carries the bundle, the
canonical signed manifest and the DETACHED ed25519 signature plus the
publisher key, so any other instance can verify it offline and import it.
Tampered artifacts are refused outright; trust on import follows the same
pipeline as a folder install (pinned publisher key -> verified, anything
else -> quarantined for the admin review), and the original signature is
kept in the record so the custody chain stays intact.
"""
import base64
import datetime
import hashlib
import io
import json
import re
import shutil
import time
import zipfile
from pathlib import Path

import yaml

from . import config, crypto, db

SKILLS_API_VERSION = "1.0"
# The bundle format tag (v0.9.99 brand policy): REQUIRED in every SKILL.md
# front-matter and baked into every signed manifest, so TarelGo skill bundles
# are recognizable by people, tools and future skill-sharing infrastructure.
FORMAT_TAG = "tarelgo-skill/1.0"
# The distribution format tag: what a `.tskill` file declares in its
# artifact.json envelope. One bundle format, one envelope format — both
# self-identifying, both kernel-enforced.
ARTIFACT_FORMAT = "tarelgo-artifact/1.0"
ARTIFACT_SUFFIX = ".tskill"
_ARTIFACT_EXTRA = {"manifest.json", "manifest.sig", "artifact.json"}

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
API_RE = re.compile(r"^>=(\d+)\.(\d+)$")
ALLOWED_SUFFIXES = {".md", ".txt", ".json", ".yaml", ".csv"}

BODY_LIMIT = 64 * 1024       # SKILL.md cap
FILE_LIMIT = 256 * 1024      # any single resource file cap
TOTAL_LIMIT = 1024 * 1024    # whole bundle cap
FILES_LIMIT = 32             # max files in a bundle (SKILL.md included)
ARTIFACT_MAX_BYTES = 2 * TOTAL_LIMIT   # .tskill envelope cap (bundle 1 MB + manifest/signature overhead)

# Skill statuses: quarantined -> reviewed | verified; disabled is a flag.
S_QUARANTINED = "quarantined"
S_VERIFIED = "verified"
S_REVIEWED = "reviewed"

_REGISTRY_KEY = "skills_registry"


class SkillError(ValueError):
    pass


def _today() -> str:
    return datetime.date.today().isoformat()


def _registry() -> dict:
    try:
        data = json.loads(db.kv_get(_REGISTRY_KEY, "{}"))
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def _save_registry(reg: dict) -> None:
    db.kv_set(_REGISTRY_KEY, json.dumps(reg, ensure_ascii=False))


def skills_dir() -> Path:
    path = config.DATA_DIR / "skills"
    path.mkdir(parents=True, exist_ok=True)
    return path


def bundle_dir(name: str) -> Path:
    return skills_dir() / name


def inbox_dir() -> Path:
    """Drop zone for incoming bundles and .tskill artifacts."""
    path = config.DATA_DIR / "skills_inbox"
    path.mkdir(parents=True, exist_ok=True)
    return path


def outbox_dir() -> Path:
    """Where exported .tskill artifacts land (admin grabs them from here)."""
    path = config.DATA_DIR / "skills_outbox"
    path.mkdir(parents=True, exist_ok=True)
    return path


# ------------------------------------------------------------- publisher key
def publisher_public_key_b64() -> str:
    """The instance's own ed25519 publisher public key (b64 raw), created
    on first use. The private half lives Fernet-encrypted in kv — exactly
    like every other secret on this instance."""
    pub = db.kv_get("skill_publisher_pub")
    if pub:
        return pub
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption())
    db.kv_set("skill_publisher_key_enc", crypto.encrypt(pem.decode()))
    pub = base64.b64encode(key.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw)).decode()
    db.kv_set("skill_publisher_pub", pub)
    db.event("info", "skills",
             "ed25519 skill publisher key generated (private half Fernet-encrypted)")
    return pub


def _sign(manifest_bytes: bytes) -> str:
    from cryptography.hazmat.primitives import serialization
    publisher_public_key_b64()  # ensure the keypair exists (generated on first use)
    pem = crypto.decrypt(db.kv_get("skill_publisher_key_enc"))
    key = serialization.load_pem_private_key(pem.encode(), password=None)
    return base64.b64encode(key.sign(manifest_bytes)).decode()


def verify_signature(manifest_bytes: bytes, signature_b64: str, key_b64: str) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        pub = Ed25519PublicKey.from_public_bytes(base64.b64decode(key_b64))
        pub.verify(base64.b64decode(signature_b64), manifest_bytes)
        return True
    except (InvalidSignature, ValueError):
        return False


# ---------------------------------------------------------------- trust store
def trusted_publishers() -> list[dict]:
    try:
        data = json.loads(db.kv_get("skill_trusted_publishers", "[]"))
    except ValueError:
        return []
    return data if isinstance(data, list) else []


def trust_publisher(publisher: str, key_b64: str, note: str = "") -> None:
    """Pin one publisher public key. Only the admin panel calls this."""
    publisher = publisher.strip().lower()
    if not publisher or len(publisher) > 64:
        raise SkillError("publisher label must be 1-64 chars")
    store = trusted_publishers()
    store = [p for p in store if p.get("publisher") != publisher]
    store.append({"publisher": publisher, "key_b64": key_b64.strip(),
                  "added": _today(), "note": note[:200]})
    db.kv_set("skill_trusted_publishers", json.dumps(store, ensure_ascii=False))
    db.event("info", "skills", f"publisher '{publisher}' pinned in the trust store")


def untrust_publisher(publisher: str) -> None:
    store = [p for p in trusted_publishers()
             if p.get("publisher") != publisher.strip().lower()]
    db.kv_set("skill_trusted_publishers", json.dumps(store, ensure_ascii=False))


def _trusted_key_for(publisher: str) -> str | None:
    for p in trusted_publishers():
        if p.get("publisher") == publisher.strip().lower():
            return p.get("key_b64")
    return None


# ------------------------------------------------------------------- parsing
def parse_skill_md(text: str) -> tuple[dict, str]:
    """SKILL.md -> (front-matter dict, body). Strict: unknown keys and bad
    values are REJECTED, not ignored — a skill must say exactly what it is."""
    m = re.match(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", text, re.DOTALL)
    if not m:
        raise SkillError("SKILL.md must start with a YAML front-matter block (--- ... ---)")
    try:
        meta = yaml.safe_load(m.group(1))
    except yaml.YAMLError as exc:
        raise SkillError(f"invalid front-matter YAML: {str(exc)[:200]}") from exc
    if not isinstance(meta, dict):
        raise SkillError("front-matter must be a YAML mapping")

    allowed = {"api", "format", "name", "version", "publisher", "description", "caps", "limits"}
    unknown = set(meta) - allowed
    if unknown:
        raise SkillError(f"unknown front-matter keys: {sorted(unknown)}")

    fmt = str(meta.get("format") or "")
    if fmt != FORMAT_TAG:
        raise SkillError(f'front-matter must declare "format: {FORMAT_TAG}" '
                         f'(got {fmt!r}) — the format tag is what makes a '
                         f'TarelGo skill bundle recognizable')

    name = str(meta.get("name") or "")
    if not NAME_RE.match(name):
        raise SkillError(f"bad skill name {name!r}: lowercase letters, digits, hyphens, 2-32 chars")
    version = str(meta.get("version") or "")
    if not VERSION_RE.match(version):
        raise SkillError(f"bad version {version!r}: use semver like 1.0.0")
    api = str(meta.get("api") or "")
    if not API_RE.match(api):
        raise SkillError('api must look like ">=1.0"')
    major, minor = int(API_RE.match(api).group(1)), int(API_RE.match(api).group(2))
    k_major, k_minor = (int(x) for x in SKILLS_API_VERSION.split("."))
    if (major, minor) > (k_major, k_minor):
        raise SkillError(f"skill demands api {api}, kernel provides {SKILLS_API_VERSION}")
    publisher = str(meta.get("publisher") or "").strip().lower()
    if not publisher or len(publisher) > 64:
        raise SkillError("publisher is required (1-64 chars)")
    description = str(meta.get("description") or "").strip()[:300]

    caps = meta.get("caps") or {}
    if not isinstance(caps, dict):
        raise SkillError("caps must be a mapping")
    if set(caps) - {"network", "actions"}:
        raise SkillError("caps may only contain network/actions lists")
    limits = meta.get("limits") or {}
    if not isinstance(limits, dict) or set(limits) - {"runs_per_day"}:
        raise SkillError("limits may only contain runs_per_day")
    try:
        runs_per_day = max(0, min(10000, int(limits.get("runs_per_day") or 0)))
    except (TypeError, ValueError):
        raise SkillError("limits.runs_per_day must be an integer")
    meta = {"api": api, "name": name, "version": version, "publisher": publisher,
            "description": description, "caps": caps, "limits": {"runs_per_day": runs_per_day}}
    return meta, (m.group(2) or "")


def _hash_file(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _manifest_bytes(meta: dict, files: dict[str, str]) -> bytes:
    """Canonical manifest that the signature covers: front-matter + hashes.
    Canonical JSON (sorted keys, no spaces) so verification is byte-stable."""
    payload = {"format": FORMAT_TAG, "api": SKILLS_API_VERSION,
               "skill": meta, "files": files}
    return json.dumps(payload, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":")).encode("utf-8")


# ------------------------------------------------------------------- install
def install_from_dir(src: Path, actor: str = "admin") -> dict:
    """Import a bundle directory (SKILL.md + optional resources/). Validates,
    copies into data/skills/<name>/, hashes everything, signs with the
    instance publisher key and verifies against the trust store. Returns the
    registry record."""
    if not config.SKILLS_ON:
        raise SkillError("the skills subsystem is disabled (TARELGO_SKILLS=0)")
    src = Path(src).resolve()
    skill_md = src / "SKILL.md"
    if not skill_md.is_file():
        raise SkillError(f"{src} does not contain SKILL.md")
    meta, body = parse_skill_md(skill_md.read_text(encoding="utf-8"))
    if len(body.encode("utf-8")) > BODY_LIMIT:
        raise SkillError(f"SKILL.md body exceeds {BODY_LIMIT} bytes")
    if not body.strip():
        raise SkillError("SKILL.md body is empty — a skill must instruct something")

    name = meta["name"]
    files: dict[str, str] = {"SKILL.md": _hash_file(skill_md.read_bytes())}
    total = skill_md.stat().st_size
    candidates = sorted(p for p in src.rglob("*") if p.is_file() and p != skill_md)
    for path in candidates:
        rel = path.relative_to(src).as_posix()
        if path.suffix.lower() not in ALLOWED_SUFFIXES:
            raise SkillError(f"file '{rel}' is not allowed — bundles carry data "
                             f"({', '.join(sorted(ALLOWED_SUFFIXES))}), never executables")
        if len(files) >= FILES_LIMIT:
            raise SkillError(f"more than {FILES_LIMIT} files in the bundle")
        data = path.read_bytes()
        if len(data) > FILE_LIMIT:
            raise SkillError(f"file '{rel}' exceeds {FILE_LIMIT} bytes")
        total += len(data)
        if total > TOTAL_LIMIT:
            raise SkillError(f"bundle exceeds {TOTAL_LIMIT} bytes total")
        files[rel] = _hash_file(data)

    if name in _registry():
        raise SkillError(f"skill '{name}' is already installed — remove it first to replace it")

    manifest = _manifest_bytes(meta, files)
    signature = _sign(manifest)
    key_b64 = publisher_public_key_b64()
    trusted = _trusted_key_for(meta["publisher"])
    status = S_VERIFIED if (trusted and verify_signature(manifest, signature, trusted)) \
        else S_QUARANTINED

    dest = bundle_dir(name)
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest)

    record = {
        "name": name, "version": meta["version"], "api": meta["api"],
        "publisher": meta["publisher"], "description": meta["description"],
        "caps": meta["caps"], "limits": meta["limits"],
        "files": files, "files_n": len(files), "size": total,
        "body_sha256": files["SKILL.md"],
        "manifest_sha256": _hash_file(manifest),
        "signature_b64": signature, "publisher_key_b64": key_b64,
        "status": status, "disabled": False,
        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "installed_by": actor[:80], "reviewed_at": "", "reviewed_by": "",
    }
    reg = _registry()
    reg[name] = record
    _save_registry(reg)
    db.event("info" if status == S_VERIFIED else "warn", "skills",
             f"skill '{name}' v{meta['version']} installed by {actor} — "
             f"{len(files)} files, {total} bytes, status {status}"
             + ("" if status == S_VERIFIED else " (HITL review required before use)"))
    return record


def remove(name: str, actor: str = "admin") -> None:
    reg = _registry()
    if name not in reg:
        raise SkillError(f"skill '{name}' is not installed")
    reg.pop(name)
    _save_registry(reg)
    dest = bundle_dir(name)
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    db.event("info", "skills", f"skill '{name}' removed by {actor}")


def set_disabled(name: str, disabled: bool, actor: str = "admin") -> None:
    reg = _registry()
    rec = reg.get(name)
    if not rec:
        raise SkillError(f"skill '{name}' is not installed")
    rec["disabled"] = bool(disabled)
    _save_registry(reg)
    db.event("info", "skills", f"skill '{name}' {'disabled' if disabled else 're-enabled'} by {actor}")


def review_accept(name: str, actor: str = "admin") -> dict:
    """The HITL gate for unsigned / unknown-publisher skills: the admin has
    read the body in the panel and accepts it. Accept-after-review, logged."""
    reg = _registry()
    rec = reg.get(name)
    if not rec:
        raise SkillError(f"skill '{name}' is not installed")
    if rec["status"] != S_QUARANTINED:
        raise SkillError(f"skill '{name}' is {rec['status']} — review applies to quarantined skills")
    rec["status"] = S_REVIEWED
    rec["reviewed_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    rec["reviewed_by"] = actor[:80]
    _save_registry(reg)
    db.event("warn", "skills",
             f"skill '{name}' accepted after ADMIN REVIEW (unsigned/unknown publisher) "
             f"by {actor} — it is now usable by agents")
    return rec


def _record_meta(rec: dict) -> dict:
    """The exact meta dict a record's manifest was built from (records and
    manifests must stay byte-consistent for the signature to verify)."""
    return {k: rec[k] for k in ("api", "name", "version", "publisher",
                                "description", "caps", "limits")}


def trust_and_verify(name: str, actor: str = "admin") -> dict:
    """After pinning the publisher key, re-run verification on a quarantined
    skill (cryptographic trust replaces the manual review)."""
    reg = _registry()
    rec = reg.get(name)
    if not rec:
        raise SkillError(f"skill '{name}' is not installed")
    trusted = _trusted_key_for(rec["publisher"])
    manifest = None
    if trusted:
        # Rebuild the manifest from the pinned file hashes on disk.
        dest = bundle_dir(name)
        if not (dest / "SKILL.md").is_file():
            raise SkillError(f"bundle of '{name}' is missing from disk")
        meta = _record_meta(rec)
        files = dict(rec["files"])
        manifest = _manifest_bytes(meta, files)
        if verify_signature(manifest, rec["signature_b64"], trusted):
            rec["status"] = S_VERIFIED
            _save_registry(reg)
            db.event("info", "skills",
                     f"skill '{name}' signature verified against the pinned "
                     f"publisher '{rec['publisher']}' (by {actor})")
            return rec
    raise SkillError(f"signature of '{name}' does not match any pinned key "
                     f"for publisher '{rec['publisher']}'")


# ----------------------------------------------------------------- integrity
def check_integrity(name: str) -> bool:
    """Re-hash the bundle on disk against the pinned manifest. Any drift
    (swapped SKILL.md, planted file, removed file) auto-quarantines the
    skill and fires an error bell — a tampered instruction set must never
    reach an agent silently."""
    reg = _registry()
    rec = reg.get(name)
    if not rec:
        return False
    dest = bundle_dir(name)
    problems = []
    for rel, sha in rec["files"].items():
        path = dest / rel
        if not path.is_file():
            problems.append(f"missing: {rel}")
            continue
        if _hash_file(path.read_bytes()) != sha:
            problems.append(f"drift: {rel}")
    for path in (sorted(dest.rglob("*")) if dest.exists() else []):
        if path.is_file():
            rel = path.relative_to(dest).as_posix()
            if rel not in rec["files"]:
                problems.append(f"planted: {rel}")
    if not problems:
        return True
    rec["status"] = S_QUARANTINED
    rec["disabled"] = True
    _save_registry(reg)
    db.event("error", "skills",
             f"skill '{name}' AUTO-QUARANTINED: bundle drift detected "
             f"({'; '.join(problems[:6])}) — review before use")
    return False


# --------------------------------------------------------------------- use
def usable(name: str) -> bool:
    reg = _registry()
    rec = reg.get(name)
    if not rec or rec.get("disabled"):
        return False
    return rec["status"] in (S_VERIFIED, S_REVIEWED)


def _runs_today(name: str) -> int:
    return int(db.kv_get(f"skill_runs:{name}:{_today()}", "0"))


def use(name: str, actor: str) -> str:
    """The act_skill_use backend: gate (status, integrity, cap) then return
    the verified body for the agent. Raises SkillError with an opaque-safe
    reason — callers surface it through the normal action error path."""
    if not config.SKILLS_ON:
        raise SkillError("the skills subsystem is disabled (TARELGO_SKILLS=0)")
    reg = _registry()
    rec = reg.get(name)
    if not rec:
        raise SkillError("skill is not installed")
    if rec.get("disabled") or rec["status"] not in (S_VERIFIED, S_REVIEWED):
        raise SkillError(f"skill '{name}' is {rec['status']}"
                         + (" / disabled" if rec.get("disabled") else "")
                         + " — it is not usable until the admin clears it")
    if not check_integrity(name):
        raise SkillError(f"skill '{name}' failed the integrity check — quarantined")
    cap = int(rec["limits"].get("runs_per_day") or 0)
    if cap and _runs_today(name) >= cap:
        db.event("warn", "skills",
                 f"skill '{name}' daily cap reached ({cap}) — use refused")
        raise SkillError(f"skill '{name}' daily runs cap reached ({cap})")
    body = parse_skill_md(
        (bundle_dir(name) / "SKILL.md").read_text(encoding="utf-8"))[1].strip()
    cap_key = f"skill_runs:{name}:{_today()}"
    db.kv_set(cap_key, str(_runs_today(name) + 1))
    db.event("info", "skills", f"skill '{name}' used by {actor} "
                               f"({_runs_today(name)}/{cap or 'unlimited'} today)")
    return body


def list_skills() -> list[dict]:
    return [dict(rec, name=name) for name, rec in sorted(_registry().items())]


def get_record(name: str) -> dict | None:
    return _registry().get(name)


def read_body(name: str) -> str | None:
    """Body for the panel review / API export (no gating — the ADMIN reads
    quarantined skills; agents only ever get `use()` output)."""
    rec = get_record(name)
    if not rec:
        return None
    path = bundle_dir(name) / "SKILL.md"
    return path.read_text(encoding="utf-8") if path.is_file() else None


def usage_today() -> dict:
    """Per-skill counters for the panel page."""
    out = {}
    for rec in list_skills():
        out[rec["name"]] = {"runs": _runs_today(rec["name"]),
                            "cap": rec["limits"].get("runs_per_day") or 0}
    return out


# ------------------------------------------------- artifact exchange (1.0)
# The distribution standard on top of tarelgo-skill/1.0: a skill travels as
# a single signed .tskill file so instances can share skills the way they
# share code — with a verifiable custody chain.
def _zf_entry(zf: zipfile.ZipFile, name: str, data: bytes) -> None:
    """Write one ZIP entry deterministically (fixed timestamp, 0644) — the
    same content always produces the same artifact bytes."""
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    zf.writestr(info, data)


def _artifact_envelope(rec: dict, manifest: bytes) -> bytes:
    """artifact.json — the unsigned, informational envelope of a .tskill
    file: what produced it, which key signed the manifest, the manifest
    fingerprint (cross-checked on import, defense in depth)."""
    return json.dumps({
        "artifact_format": ARTIFACT_FORMAT,
        "skill_format": FORMAT_TAG,
        "skill_pack": SKILLS_API_VERSION,
        "exported_by": "tarelgo-aia/" + config.VERSION,
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "publisher": rec["publisher"],
        "publisher_key_b64": rec["publisher_key_b64"],
        "manifest_sha256": _hash_file(manifest),
    }, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")


def export_skill(name: str, out_path: str | Path | None = None,
                 actor: str = "admin") -> Path:
    """Export one installed skill as a signed TarelGo skill artifact
    (.tskill, tarelgo-artifact/1.0). Only a CLEAN bundle travels: every
    pinned file is re-hashed and anything unlisted is a planted file — a
    drifted skill refuses to export (loudly, and without touching its
    record). The manifest is rebuilt from the record and must match the
    pinned manifest fingerprint, so the artifact carries exactly the
    signature that was verified at install/import time."""
    if not config.SKILLS_ON:
        raise SkillError("the skills subsystem is disabled (TARELGO_SKILLS=0)")
    rec = get_record(name)
    if not rec:
        raise SkillError(f"skill '{name}' is not installed")
    dest = bundle_dir(name)
    if not (dest / "SKILL.md").is_file():
        raise SkillError(f"bundle of '{name}' is missing from disk")
    for rel, sha in rec["files"].items():
        path = dest / rel
        if not path.is_file() or _hash_file(path.read_bytes()) != sha:
            raise SkillError(f"skill '{name}' has drifted on disk ({rel}) — "
                             f"re-import or review it before export")
    for path in sorted(dest.rglob("*")):
        if path.is_file():
            rel = path.relative_to(dest).as_posix()
            if rel not in rec["files"]:
                raise SkillError(f"skill '{name}' has a planted file ({rel}) — export refused")
    manifest = _manifest_bytes(_record_meta(rec), dict(rec["files"]))
    if _hash_file(manifest) != rec["manifest_sha256"]:
        raise SkillError(f"registry manifest of '{name}' does not match its "
                         f"bundle — export refused (run a check first)")
    out = Path(out_path) if out_path \
        else outbox_dir() / f"{name}-v{rec['version']}{ARTIFACT_SUFFIX}"
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in ["SKILL.md"] + sorted(r for r in rec["files"] if r != "SKILL.md"):
            _zf_entry(zf, rel, (dest / rel).read_bytes())
        _zf_entry(zf, "manifest.json", manifest)
        _zf_entry(zf, "manifest.sig", rec["signature_b64"].encode("utf-8"))
        _zf_entry(zf, "artifact.json", _artifact_envelope(rec, manifest))
    db.event("info", "skills",
             f"skill '{name}' exported as {ARTIFACT_FORMAT} artifact "
             f"({out.name}, publisher '{rec['publisher']}') by {actor}")
    return out


def _artifact_open(data: bytes) -> tuple[bytes, dict, str, dict, dict[str, bytes]]:
    """Structural validation of a .tskill artifact. Returns (manifest_bytes,
    manifest, signature_b64, envelope, {rel -> bytes}) once EVERY entry is
    present, every file hash matches the signed manifest and the envelope
    is self-consistent — the single validation path both inspect and import
    share."""
    if len(data) > ARTIFACT_MAX_BYTES:
        raise SkillError(f"artifact exceeds {ARTIFACT_MAX_BYTES} bytes")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise SkillError("not a ZIP artifact") from exc
    with zf:
        names = set(zf.namelist())
        missing = _ARTIFACT_EXTRA - names
        if missing:
            raise SkillError(f"missing artifact entries {sorted(missing)} — "
                             f"this is not a {ARTIFACT_FORMAT} file")
        manifest_bytes = zf.read("manifest.json")
        try:
            manifest = json.loads(manifest_bytes.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise SkillError("manifest.json is not valid JSON") from exc
        if not isinstance(manifest, dict) or manifest.get("format") != FORMAT_TAG:
            raise SkillError(f'the manifest does not speak {FORMAT_TAG} — '
                             f'not a TarelGo skill artifact')
        try:
            sig_b64 = zf.read("manifest.sig").decode("utf-8").strip()
        except UnicodeDecodeError as exc:
            raise SkillError("manifest.sig is not valid UTF-8") from exc
        try:
            envelope = json.loads(zf.read("artifact.json").decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise SkillError("artifact.json is not valid JSON") from exc
        if not isinstance(envelope, dict) or envelope.get("artifact_format") != ARTIFACT_FORMAT:
            raise SkillError(f'the envelope must declare '
                             f'"artifact_format: {ARTIFACT_FORMAT}"')
        meta = manifest.get("skill")
        files_in = manifest.get("files")
        if not isinstance(meta, dict) or not isinstance(files_in, dict):
            raise SkillError("manifest must carry 'skill' and 'files' mappings")
        for key in ("name", "version", "publisher"):
            if not str(meta.get(key) or ""):
                raise SkillError(f"manifest skill entry is missing '{key}'")
        bundle_names = names - _ARTIFACT_EXTRA
        if bundle_names != set(files_in):
            raise SkillError("manifest file list does not match the artifact contents")
        payload: dict[str, bytes] = {}
        total = 0
        for rel in sorted(files_in):
            if Path(rel).suffix.lower() not in ALLOWED_SUFFIXES:
                raise SkillError(f"file '{rel}' is not allowed in a TarelGo "
                                 f"skill artifact — data only, never executables")
            raw = zf.read(rel)
            total += len(raw)
            if len(raw) > FILE_LIMIT:
                raise SkillError(f"file '{rel}' exceeds {FILE_LIMIT} bytes")
            if total > TOTAL_LIMIT:
                raise SkillError(f"artifact bundle exceeds {TOTAL_LIMIT} bytes")
            if _hash_file(raw) != files_in[rel]:
                raise SkillError(f"file '{rel}' does not match the signed "
                                 f"manifest — the artifact is tampered")
            payload[rel] = raw
        want = str(envelope.get("manifest_sha256") or "")
        if want and want != _hash_file(manifest_bytes):
            raise SkillError("envelope manifest_sha256 does not match manifest.json")
        env_publisher = str(envelope.get("publisher") or "")
        if env_publisher and env_publisher != str(meta.get("publisher") or ""):
            raise SkillError("envelope publisher does not match the manifest")
        return manifest_bytes, manifest, sig_b64, envelope, payload


def inspect_skill_artifact(data: bytes) -> dict:
    """Read-only preview of a .tskill artifact (no disk writes, no state).
    Raises SkillError when the envelope itself is broken; a structurally
    sound artifact with a BAD signature is reported via 'signed': False."""
    manifest_bytes, manifest, sig_b64, envelope, payload = _artifact_open(data)
    meta = manifest["skill"]
    key_b64 = str(envelope.get("publisher_key_b64") or "")
    return {
        "name": meta["name"], "version": meta["version"],
        "publisher": meta["publisher"],
        "description": str(meta.get("description") or ""),
        "files_n": len(payload), "format": manifest.get("format"),
        "exported_by": str(envelope.get("exported_by") or ""),
        "exported_at": str(envelope.get("exported_at") or ""),
        "signed": bool(key_b64) and verify_signature(manifest_bytes, sig_b64, key_b64),
        "pinned": bool(_trusted_key_for(meta["publisher"])),
    }


def import_skill_bytes(data: bytes, actor: str = "admin") -> dict:
    """Import a signed TarelGo skill artifact (.tskill). The detached
    signature over the manifest is verified against the publisher key
    INSIDE the envelope — a tampered artifact is refused outright, before
    anything touches the disk. Trust follows the same pipeline as a folder
    install: a key pinned for that publisher -> 'verified', anything else
    -> 'quarantined' (the admin review gate). The ORIGINAL signature and
    key stay in the record, so the custody chain from the exporter is
    preserved."""
    if not config.SKILLS_ON:
        raise SkillError("the skills subsystem is disabled (TARELGO_SKILLS=0)")
    manifest_bytes, manifest, sig_b64, envelope, payload = _artifact_open(data)
    meta = manifest["skill"]
    name = str(meta["name"])
    key_b64 = str(envelope.get("publisher_key_b64") or "")
    if not key_b64 or not verify_signature(manifest_bytes, sig_b64, key_b64):
        raise SkillError("artifact signature does not match its publisher key — "
                         "refusing the import")
    if name in _registry():
        raise SkillError(f"skill '{name}' is already installed — remove it first to replace it")
    parsed_meta, body = parse_skill_md(payload["SKILL.md"].decode("utf-8"))
    if json.dumps(parsed_meta, sort_keys=True) != json.dumps(meta, sort_keys=True):
        raise SkillError("SKILL.md front-matter does not match the signed manifest")
    if not body.strip():
        raise SkillError("SKILL.md body is empty — a skill must instruct something")
    trusted = _trusted_key_for(meta["publisher"])
    status = S_VERIFIED if (trusted and verify_signature(manifest_bytes, sig_b64, trusted)) \
        else S_QUARANTINED
    dest = bundle_dir(name)
    if dest.exists():
        shutil.rmtree(dest)
    for rel, raw in payload.items():
        path = dest / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    total = sum(len(raw) for raw in payload.values())
    record = {
        "name": name, "version": meta["version"], "api": meta["api"],
        "publisher": meta["publisher"], "description": meta["description"],
        "caps": meta["caps"], "limits": meta["limits"],
        "files": dict(manifest["files"]), "files_n": len(payload), "size": total,
        "body_sha256": manifest["files"]["SKILL.md"],
        "manifest_sha256": _hash_file(manifest_bytes),
        "signature_b64": sig_b64, "publisher_key_b64": key_b64,
        "status": status, "disabled": False,
        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "installed_by": actor[:80], "reviewed_at": "", "reviewed_by": "",
        "artifact": {"artifact_format": ARTIFACT_FORMAT,
                     "exported_by": str(envelope.get("exported_by") or ""),
                     "exported_at": str(envelope.get("exported_at") or "")},
    }
    reg = _registry()
    reg[name] = record
    _save_registry(reg)
    db.event("info" if status == S_VERIFIED else "warn", "skills",
             f"skill '{name}' v{meta['version']} imported from a {ARTIFACT_FORMAT} "
             f"artifact by {actor} — status {status}"
             + ("" if status == S_VERIFIED else " (HITL review required before use)"))
    return record


def import_skill_artifact(src: str | Path, actor: str = "admin") -> dict:
    """Path convenience wrapper around import_skill_bytes (panel inbox, CLI)."""
    path = Path(src)
    if not path.is_file():
        raise SkillError(f"artifact not found: {path.name}")
    return import_skill_bytes(path.read_bytes(), actor=actor)
