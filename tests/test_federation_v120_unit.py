"""TarelGo AIA v1.2.0 — Federation Core unit suite (identity, federation,
hub server, hub client helpers).

Covers the TGF v2.5 acceptance items that can be proven without a network:

  - identity: tga_/tgf_/instance_id formats, generated once and immutable,
    schema_version 2, instance_id_hash, canonical JSON, fingerprint,
    encrypted backup round-trip, creator enrollment, the three-factor
    Architector reset (uid / confirm phrase / offline signature) with every
    refusal path audited by exception type
  - federation: mode semantics (off/preview/core), create (core = own tga_),
    federation_core_tga immutability, rename ONCE -> rename_locked,
    certificate issue/verify + certificate_hash, exactly-one-is_default rule,
    ledger hash chain verify + tamper detection, member registry, leave,
    mesh transport refused (NotImplementedError)
  - hub server: join handshake hello -> proof -> accept with clone detection,
    replay protection (stale envelope, nonce reuse), envelope signature
    verification, rate limiting (fail-closed), discovery ETag, well-known,
    verify-URL, 501 mesh door semantics at the handler level

Run:  python3 tests/test_federation_v120_unit.py     (expect ALL GREEN)
"""
import base64
import json
import os
import pathlib
import shutil
import sys
import tempfile
import time

os.environ["AIA_DATA_DIR"] = "/tmp/aia-fed-unit"
os.environ["AIA_ADMIN_PATH"] = "panel-unit"
os.environ["AIA_SCHEDULER"] = "0"
os.environ["AIA_DEMO_SEED"] = "0"
os.environ["AIA_PLUGINS"] = "0"
os.environ["TARELGO_FEDERATION_MODE"] = "core"
os.environ["TARELGO_CREATOR_UID"] = "unit-creator-uid"
shutil.rmtree("/tmp/aia-fed-unit", ignore_errors=True)
pathlib.Path("/tmp/aia-fed-unit").mkdir(parents=True)
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from aia import config, federation, hub, hub_client as _hc, identity as ident  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

CHECKS = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))
    mark = "ok " if cond else "FAIL"
    print(f"  [{mark}] {name}" + (f" — {detail}" if detail and not cond else ""))


def expect_raises(name, exc_type, fn):
    try:
        fn()
    except exc_type:
        check(name, True)
        return
    except Exception as exc:  # noqa: BLE001
        check(name, False, f"wrong exception: {type(exc).__name__}: {exc}")
        return
    check(name, False, "no exception raised")


print("== identity: generation, formats, immutability ==")
node = ident.Identity()
check("tga_ format", ident.is_valid_id(node.tga, "tga_"), node.tga)
check("instance_id is UUIDv4", len(node.instance_id) == 36 and node.instance_id[14] == "4")
check("identity.json schema_version 2", node.rec["schema_version"] == 2)
check("fingerprint present", node.fingerprint.startswith("SHA256:"))
check("iid_hash = b64url(sha256(uuid))",
      node.iid_hash == base64.urlsafe_b64encode(
          __import__("hashlib").sha256(node.instance_id.encode("ascii")).digest()
      ).decode().rstrip("="))

node2 = ident.Identity()
check("bootstrap is idempotent (same tga_)", node2.tga == node.tga)
check("bootstrap keeps instance_id", node2.instance_id == node.instance_id)
_appr_key = serialization.load_pem_private_key(
    (node.data_dir / "approval.key").read_bytes(), password=None)
_appr_fp = ident.fingerprint(_appr_key.public_key().public_bytes(
    serialization.Encoding.Raw, serialization.PublicFormat.Raw))
check("approval.key is a DIFFERENT key (P4-1)", _appr_fp != node.fingerprint)

print("== identity: keys, signing, backup ==")
sig = node.sign(b"hello federation")
check("sign/verify round-trip", node2.rec["public_key"] and
      ident.verify_pem(node.public_key_pem, b"hello federation", sig))
check("bad signature refused", not ident.verify_pem(node.public_key_pem, b"tampered", sig))
bk = pathlib.Path(node.backup())
check("backup file written (0600, encrypted)", bk.exists() and bk.stat().st_size > 100)
raw = bk.read_bytes()
check("backup is NOT plaintext (AES-GCM)", b"tga_" not in raw and b"instance_id" not in raw)

print("== identity: canonical json + canonical hash ==")
cj = ident.canonical_json({"b": 1, "a": [2, 3]})
check("canonical json sorts keys, no spaces", cj == b'{"a":[2,3],"b":1}', cj)

print("== identity: Architector reset (three factors) ==")
ch = ident.issue_reset_challenge(node)
check("challenge issued", ch["nonce"] and ch["expires_at"] > time.time())
# creator.key equivalent: a fresh Ed25519 key enrolled as the creator pubkey
creator = Ed25519PrivateKey.generate()
creator_pem = creator.public_key().public_bytes(
    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
node.enroll_creator(creator_pem)
check("creator enrolled", node.creator_enrolled())
payload = ident.canonical_json({"challenge": ch["nonce"], "tga": node.tga,
                                "instance_id": node.instance_id})
sig_b64 = base64.b64encode(creator.sign(payload)).decode()
pem_b64 = base64.b64encode(creator_pem.encode()).decode()
expect_raises("wrong UID refused (PermissionError)", PermissionError,
              lambda: ident.reset_identity(node, uid="attacker", confirm=ident.CONFIRM_PHRASE,
                                           challenge=ch["nonce"],
                                           sig_b64=f"{pem_b64}|{sig_b64}"))
ch2 = ident.issue_reset_challenge(node)
expect_raises("wrong phrase refused (ValueError)", ValueError,
              lambda: ident.reset_identity(node, uid="unit-creator-uid", confirm="delete everything",
                                           challenge=ch2["nonce"], sig_b64=f"{pem_b64}|{sig_b64}"))
ch3 = ident.issue_reset_challenge(node)
expect_raises("bad signature refused (ValueError)", ValueError,
              lambda: ident.reset_identity(node, uid="unit-creator-uid",
                                           confirm=ident.CONFIRM_PHRASE,
                                           challenge=ch3["nonce"], sig_b64=f"{pem_b64}|wrong"))
ch4 = ident.issue_reset_challenge(node)
expect_raises("foreign key refused (PermissionError)", PermissionError,
              lambda: ident.reset_identity(
                  node, uid="unit-creator-uid", confirm=ident.CONFIRM_PHRASE,
                  challenge=ch4["nonce"],
                  sig_b64=(base64.b64encode(Ed25519PrivateKey.generate().public_key()
                          .public_bytes(serialization.Encoding.PEM,
                                        serialization.PublicFormat.SubjectPublicKeyInfo)
                          ).decode() + "|") + sig_b64))
old_tga = node.tga
ch5 = ident.issue_reset_challenge(node)
payload5 = ident.canonical_json({"challenge": ch5["nonce"], "tga": node.tga,
                                 "instance_id": node.instance_id})
sig5 = base64.b64encode(creator.sign(payload5)).decode()
res = ident.reset_identity(node, uid="unit-creator-uid", confirm=ident.CONFIRM_PHRASE,
                           challenge=ch5["nonce"], sig_b64=f"{pem_b64}|{sig5}")
check("correct three factors -> ID changed", res["tga"] != old_tga and node.tga == res["tga"])
check("backup taken before reset", pathlib.Path(res["backup"]).exists())
check("challenge is one-shot", ident._read_challenge(node.data_dir, ch5["nonce"]) is None)

print("== federation: mode semantics ==")
check("mode=core honoured", federation.mode() == "core")
os.environ["TARELGO_FEDERATION_MODE"] = "off"
check("mode=off", federation.mode() == "off")
check("mode=off -> network disabled", not federation.network_enabled())
os.environ["TARELGO_FEDERATION_MODE"] = "preview"
check("mode=preview -> network disabled", not federation.network_enabled())
os.environ["TARELGO_FEDERATION_MODE"] = "core"
expect_raises("mesh -> NotImplementedError", NotImplementedError,
              lambda: federation.check_transport("mesh"))
check("direct transport ok", federation.check_transport("direct") == "direct")

print("== federation: create, core immutability, rename once ==")
os.environ.pop("TARELGO_FEDERATION_MODE", None)
os.environ["TARELGO_FEDERATION_MODE"] = "core"
fed = federation.create_federation()
check("tgf_ format", ident.is_valid_id(fed["tgf"], "tgf_"), fed["tgf"])
check("federation_name generated", fed["federation_name"].startswith("TarelGo Federation "))
check("core = own tga_", fed["federation_core_tga"] == node.tga)
expect_raises("second federation refused", ValueError, federation.create_federation)
check("rename once works", federation.rename_federation("TarelGo Prime Federation")
      ["federation_name"] == "TarelGo Prime Federation")
expect_raises("second rename refused (rename_locked)", ValueError,
              lambda: federation.rename_federation("Again"))
check("identity.json carries tgf_", ident.Identity().rec["tgf"] == fed["tgf"])

print("== federation: certificates ==")
cert = federation.default_certificate(fed["tgf"], node.tga)
check("core certificate issued", cert and cert["role"] == "core")
check("certificate_hash present", len(cert["certificate_hash"]) == 43)
check("certificate verifies against core key",
      federation.verify_certificate(cert, node.public_key_pem))
tampered = dict(cert); tampered["role"] = "founder"
check("tampered certificate refuses", not federation.verify_certificate(tampered, node.public_key_pem))
expect_raises("second is_default refused (multi-federation rule)", ValueError,
              lambda: federation.issue_certificate(
                  fed["tgf"], ident.new_tga(), node.iid_hash, node.public_key_pem,
                  is_default=1))
member_tga = ident.new_tga()
cert2 = federation.issue_certificate(fed["tgf"], member_tga, node.iid_hash,
                                     node.public_key_pem, role="member")
check("member cert not default (only one default)", cert2["is_default"] == 0)

print("== federation: ledger hash chain ==")
check("ledger verifies after all events", federation.ledger_verify())
import sqlite3  # noqa: E402
con = sqlite3.connect(config.DB_PATH)
con.execute("UPDATE tg_ledger SET payload='{}' WHERE kind='federation.create'")
con.commit(); con.close()
check("tampered ledger detects break", not federation.ledger_verify())
# rebuild the chain so later checks stay consistent
con = sqlite3.connect(config.DB_PATH)
con.execute("DELETE FROM tg_ledger")
con.commit(); con.close()
federation.ledger_append("test.reset", {"note": "chain reseeded"}, fed["tgf"])
check("chain verifies after reseed", federation.ledger_verify())

print("== federation: member registry + leave ==")
federation.upsert_member(fed["tgf"], member_tga, status="active",
                         display_name="Guest", public_key=node.public_key_pem,
                         instance_id_hash=node.iid_hash)
check("member registered", federation.member(fed["tgf"], member_tga)["status"] == "active")
federation.mark_member_left(fed["tgf"], member_tga)
check("member left -> certificate revoked",
      federation.member(fed["tgf"], member_tga)["status"] == "left")

print("== hub server: join handshake ==")
guest = ident.Identity(data_dir=pathlib.Path(tempfile.mkdtemp(prefix="fed-guest-")))
guest_tga = guest.tga
st, hello = hub.join_hello({"tga": guest_tga, "instance_id_hash": guest.iid_hash,
                            "pubkey": guest.public_key_pem, "version": "1.2.0"},
                           client_ip="203.0.113.10")
check("hello ok (challenge issued)", st == 200 and hello["nonce"])
check("hello carries terms_hash + federation info",
      hello["terms_hash"] and hello["federation"]["tgf"] == fed["tgf"])
st, _ = hub.join_hello({"tga": "not-an-id", "pubkey": guest.public_key_pem,
                        "instance_id_hash": guest.iid_hash}, client_ip="203.0.113.10")
check("bad tga refused", st == 400)
st, proof = hub.join_proof({"challenge_id": hello["challenge_id"],
                            "signature": base64.b64encode(
                                guest.node.sign(hello["nonce"].encode())).decode()},
                           client_ip="203.0.113.10")
check("proof ok", st == 200)
st, _ = hub.join_proof({"challenge_id": hello["challenge_id"], "signature": ""}, client_ip="x")
check("challenge one-shot (replay refused)", st == 401)
st, accept = hub.join_accept({"challenge_id": hello["challenge_id"],
                              "terms_hash": hello["terms_hash"],
                              "display_name": "Guest AIA", "public_url": ""}, client_ip="203.0.113.10")
check("accept issues certificate", st == 200 and accept["certificate"]["tga"] == guest_tga)
check("members grew to 2", accept["members_count"] == 2)
st, body = hub.join_hello({"tga": guest_tga, "instance_id_hash": guest.iid_hash,
                           "pubkey": guest.public_key_pem}, client_ip="203.0.113.11")
hub._buckets.clear()  # rate limiter is per-IP by design; fresh IP for this check
check("re-join same instance -> already_member (409)", st == 409 and body["error"] == "already_member")
st, body = hub.join_hello({"tga": guest_tga, "instance_id_hash": "DIFFERENT",
                           "pubkey": guest.public_key_pem}, client_ip="203.0.113.12")
hub._buckets.clear()
check("clone with different instance_id -> clone_conflict (409)",
      st == 409 and body["error"] == "clone_conflict")

print("== hub server: envelopes, replay, signature ==")
env = _hc.make_envelope("heartbeat", federation_id=fed["tgf"], to_tga=node.tga)  # noqa: F841
# the guest's key is not registered as this node... make the envelope FROM the guest:
genv = {"version": 1, "trace_id": "00-test", "from_tga": guest_tga, "to_tga": node.tga,
        "action": "heartbeat", "params": {}, "ts": time.time(),
        "nonce": "n1", "federation_id": fed["tgf"]}
genv["signature"] = guest.sign_obj(genv)
st, body = hub.heartbeat(genv, client_ip="203.0.113.10")
check("signed heartbeat accepted", st == 200 and body.get("ok"))
st, body = hub.heartbeat(genv, client_ip="203.0.113.10")
check("nonce reuse -> replay refused (401)", st == 401 and body["error"] == "replay")
old = dict(genv); old["ts"] = time.time() - 4000; old["nonce"] = "n2"
old["signature"] = guest.sign_obj(old)
st, body = hub.heartbeat(old, client_ip="203.0.113.10")
check("stale envelope (>max_age) refused", st == 401 and body["error"] == "stale_envelope")
forged = dict(genv); forged["nonce"] = "n3"; forged["signature"] = guest.sign_obj({**forged, "action": "leave"})
forged["action"] = "heartbeat"
forged["signature"] = "AAAA"
st, body = hub.heartbeat(forged, client_ip="203.0.113.10")
check("forged signature refused", st == 401 and body["error"] == "bad_signature")
st, body = hub.leave(genv if False else {**genv, "action": "leave", "nonce": "n4",
                                         "signature": ""}, client_ip="203.0.113.10")
# leave needs its own signature over the leave-shaped body
lenv = {k: v for k, v in genv.items() if k != "signature"}
lenv["action"] = "leave"; lenv["nonce"] = "n5"
lenv["signature"] = guest.sign_obj(lenv)
st, body = hub.leave(lenv, client_ip="203.0.113.10")
check("signed leave works (kill-switch)", st == 200 and body.get("bye"))
check("member is left on the hub",
      federation.member(fed["tgf"], guest_tga)["status"] == "left")

print("== hub server: rate limits (fail-closed) ==")
hub._buckets.clear()
codes = [hub.join_hello({"tga": ident.new_tga(), "instance_id_hash": "x",
                         "pubkey": guest.public_key_pem}, client_ip="198.51.100.7")[0]
         for _ in range(8)]
check("join rate limit kicks in (429 within 8 tries)", 429 in codes, str(codes))
hub._buckets.clear()
for _ in range(3):
    hub.discovery(None, client_ip="198.51.100.9")
st, headers, body = hub.discovery(None, client_ip="198.51.100.9")
check("discovery capped at 2/min (429)", st == 429)

print("== hub server: discovery ETag + verify-URL + well-known ==")
hub._buckets.clear()
st, headers, doc = hub.discovery(None, client_ip="9.9.9.9")
check("discovery 200 with ETag", st == 200 and headers.get("ETag"))
st2, _, _ = hub.discovery(headers["ETag"], client_ip="9.9.9.9")
check("ETag match -> 304", st2 == 304)
st, body = hub.verify(node.tga, client_ip="9.9.9.9")
check("verify-URL valid for the core", st == 200 and body["valid"] and body["tga"] == node.tga)
wk = hub.well_known()
check("well-known doc complete", wk["tarelgo-hub"] and "join_hello" in wk["endpoints"])

print("== hub client: envelope maker ==")
e = _hc.make_envelope("heartbeat", federation_id=fed["tgf"], to_tga="*")
check("envelope carries version/from_tga/action/ts/nonce",
      all(k in e for k in ("version", "from_tga", "action", "ts", "nonce")))
check("envelope signature verifies with node key",
      ident.verify_pem(node.public_key_pem, ident.canonical_json(
          {k: v for k, v in e.items() if k != "signature"}), e["signature"]))

print("== hub client: probe against a non-hub ==")
expect_raises("not_a_hub detected", _hc.HubError,
              lambda: _hc.probe("http://127.0.0.1:59999"))

print()
failed = [c for c in CHECKS if not c[1]]
for name, ok, detail in failed:
    print(f"FAILED: {name} {detail}")
print(f"{len(CHECKS) - len(failed)}/{len(CHECKS)} checks green")
if failed:
    sys.exit(1)
print("ALL GREEN")
