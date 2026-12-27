"""TarelGo AIA 1.1.0 — federation transport interfaces (TGF v2.5 §1, §6 preview).

R1 ships DATA and INTERFACES only — every class here is network-free:

- ``HubTransport`` — the seam the 2.0 Hub plugs into. ``direct`` and
  ``relay`` are constructible stubs whose send/health refuse loudly (the
  network turns on in 2.0); ``mesh`` is refused at FACTORY level with
  ``MeshUnavailableError``, which the panel maps to HTTP 501 (§1: mesh in
  1.1.0 -> NotImplementedError / HTTP 501).
- ``ExternalDoor`` — the inbound seam for external participants (2.0).
- ``FederationProvider`` — certificate issue/verify/revoke; the only
  implementation in R1 is ``LocalDraftProvider`` (self certificates of the
  local draft federation, signed with the node key — pure local data).
- ``Envelope`` — the 2.0 federation envelope as a dataclass preview
  (§6): canonical serialization, signing and verification, zero I/O.
"""
import base64
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import crypto  # noqa: F401  (kept for the 2.0 implementer's convenience)
from . import identity

HTTP_STATUS = {"TransportError": 503, "MeshUnavailableError": 501}


class TransportError(RuntimeError):
    """A transport operation that cannot be served by this kernel (→ 503)."""


class MeshUnavailableError(TransportError):
    """``TARELGO_HUB_TRANSPORT=mesh`` — the mesh topology is an AIA 2.0
    deliverable; the panel maps this error to HTTP 501."""


class HubTransport(ABC):
    """One federation transport. 2.0.0 implements direct/relay/mesh; 1.1.0
    refuses everything — the interfaces exist so the 2.0 code drops in
    without touching the kernel."""

    name = "abstract"

    @abstractmethod
    def open(self) -> None: ...

    @abstractmethod
    def send(self, envelope: "Envelope") -> dict:
        """Deliver one envelope; returns the peer answer dict."""

    @abstractmethod
    def close(self) -> None: ...

    @abstractmethod
    def health(self) -> dict:
        """Liveness for the 2.0 panels."""


class _StubTransport(HubTransport):
    """Constructible, inspectable, strictly non-functional (R1)."""

    def __init__(self, hub_url: str = "", drain_sec: int = 30):
        self.hub_url = hub_url
        self.drain_sec = drain_sec
        self._open = False

    def open(self) -> None:
        raise TransportError(
            f"transport '{self.name}' cannot open: the Hub network is part of "
            "the AIA 2.0 Federation Core — available in 2.0 (R1 is data-only)")

    def send(self, envelope: "Envelope") -> dict:
        raise TransportError(
            f"transport '{self.name}' cannot send: the Hub network is part of "
            "the AIA 2.0 Federation Core — available in 2.0 (R1 is data-only)")

    def close(self) -> None:
        self._open = False

    def health(self) -> dict:
        return {"transport": self.name, "ok": False, "mode": "stub",
                "reason": "available in 2.0", "hub_url": self.hub_url}


class DirectTransport(_StubTransport):
    name = "direct"


class RelayTransport(_StubTransport):
    name = "relay"


def transport_for(kind: str, hub_url: str = "", drain_sec: int | None = None) -> HubTransport:
    """Factory for TARELGO_HUB_TRANSPORT. ``mesh`` never constructs — it
    raises MeshUnavailableError, which routes map to HTTP 501 (§1)."""
    drain = drain_sec if drain_sec is not None else config_hub_drain()
    kind = (kind or "").strip().lower()
    if kind == "mesh":
        raise MeshUnavailableError(
            "TARELGO_HUB_TRANSPORT=mesh is the AIA 2.0 mesh topology — "
            "available in 2.0 (HTTP 501)")
    if kind == "direct":
        return DirectTransport(hub_url=hub_url, drain_sec=drain)
    if kind == "relay":
        return RelayTransport(hub_url=hub_url, drain_sec=drain)
    raise ValueError("TARELGO_HUB_TRANSPORT must be direct|relay|mesh, got "
                     f"{kind!r}")


def config_hub_drain() -> int:
    from . import config
    return config.TARELGO_HUB_DRAIN_SEC


class ExternalDoor(ABC):
    """The inbound seam for external participants (Ways ``tgw_``, 2.0):
    hello -> challenge -> proof -> terms -> accept. Interface only in R1."""

    @abstractmethod
    def challenge(self, hello: dict) -> dict:
        """Issue a nonce challenge for a hello(tga, instance_id, pubkey)."""

    @abstractmethod
    def verify_proof(self, proof: dict) -> bool:
        """Verify the signed proof against the issued challenge."""

    @abstractmethod
    def accept(self, terms_hash: str) -> dict:
        """Accept the charter terms hash and return the certificate payload."""


class FederationProvider(ABC):
    """Certificate lifecycle seam. R1 implements the LOCAL half only."""

    @abstractmethod
    def issue_self_certificate(self, role: str = "core",
                               caps: dict | None = None,
                               quotas: dict | None = None) -> dict:
        """Issue this node's own certificate (draft federation)."""

    @abstractmethod
    def verify_certificate(self, certificate: dict) -> dict:
        """Verify signature + hash; returns {ok, detail}."""

    @abstractmethod
    def revoke_certificate(self, cert_id: str, reason: str) -> dict:
        """Revoke (local data operation; the CRL endpoint is 2.0)."""


def _cert_sign_input(certificate: dict) -> bytes:
    """The signature input: canonical JSON of the certificate without the
    signature itself and without the self-referential certificate_hash."""
    body = {k: v for k, v in certificate.items()
            if k not in ("signature_of_federation", "certificate_hash")}
    return identity.canonical_json(body)


class LocalDraftProvider(FederationProvider):
    """Local draft certificates signed with the node key (Ed25519).
    Signature input: canonical JSON of the certificate WITHOUT
    ``signature``/``certificate_hash``. ``certificate_hash`` is
    base64url(SHA-256(canonical_json(full cert incl. signature))) (§2)."""

    def __init__(self, federation_id: str):
        self.federation_id = federation_id

    def issue_self_certificate(self, role: str = "core",
                               caps: dict | None = None,
                               quotas: dict | None = None) -> dict:
        ident = identity.load_or_create()
        certificate = {
            "federation_id": self.federation_id,
            "tga": ident["tga"],
            "instance_id_hash": identity.instance_id_hash(ident["instance_id"]),
            "pubkey": ident["pubkey"],
            "role": role,
            "caps": caps or {},
            "quotas": quotas or {},
            "issued_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "expires_at": None,
            "signature_of_federation": "",
            "priority": 0,
            "is_default": 1,
        }
        certificate["signature_of_federation"] = identity.sign_with_node_key(
            _cert_sign_input(certificate).decode("utf-8"))
        certificate["certificate_hash"] = identity.obj_hash(certificate)
        return certificate

    def verify_certificate(self, certificate: dict) -> dict:
        pub = certificate.get("pubkey") or identity.load_or_create()["pubkey"]
        sig = certificate.get("signature_of_federation") or ""
        message = _cert_sign_input(certificate).decode("utf-8")
        ok = identity.verify_b64(pub, message, sig)
        detail = "signature ok" if ok else "signature invalid"
        return {"ok": bool(ok), "detail": detail}

    def revoke_certificate(self, cert_id: str, reason: str) -> dict:
        from . import db
        n = db.ex("UPDATE certificates SET status='revoked' WHERE id=? AND status='active'",
                  [int(cert_id)])
        if not n:
            return {"ok": False, "detail": "no active certificate with that id"}
        return {"ok": True, "detail": f"revoked #{cert_id}: {reason}"}


@dataclass
class Envelope:
    """The 2.0 federation envelope (§6) as DATA. Signing/verifying works in
    R1 (it is local cryptography); SENDING is a 2.0 transport operation."""
    from_tga: str = ""
    to_tga: str = ""
    action: str = ""
    params: dict = field(default_factory=dict)
    federation_id: str = ""
    trace_id: str = ""
    request_hash: str = ""
    idempotency_key: str = ""
    ttl: int = 300
    via: str = "direct"
    version: str = "1.0"
    signature: str = ""

    def canonical(self) -> bytes:
        body = {k: v for k, v in self.__dict__.items() if k != "signature"}
        return identity.canonical_json(body)

    def sign(self) -> str:
        self.signature = identity.sign_with_node_key(self.canonical().decode("utf-8"))
        return self.signature

    def verify(self, pubkey_pem: str) -> bool:
        body = identity.canonical_json(
            {k: v for k, v in self.__dict__.items() if k != "signature"}).decode("utf-8")
        return identity.verify_b64(pubkey_pem, body, self.signature)
