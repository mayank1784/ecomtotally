"""License data model + canonical (de)serialization.

A license file (``ecomsetu.lic``) is a small JSON envelope::

    { "payload": "<base64 canonical-json>", "sig": "<base64 ed25519 sig>",
      "alg": "ed25519", "v": 1 }

The *payload* is the canonical JSON of a `License` (sorted keys, no spaces) so
the exact bytes are reproducible on both sides — the vendor signs those bytes,
the app hashes/verifies the very same bytes.
"""

from __future__ import annotations

import base64
import dataclasses as dc
import json
from typing import Any


@dc.dataclass(frozen=True)
class License:
    license_id: str
    customer: str
    edition: str                    # "machine" (node-locked, 1 seat) | "floating"
    max_machines: int               # seat cap (1 for machine edition)
    machines: tuple[str, ...]       # bound device fingerprints (allowlist, ≤ max)
    issued: str                     # ISO date the license was generated
    perpetual: bool = True          # one-time perpetual; no expiry
    valid_until: str | None = None  # reserved: ISO date if ever non-perpetual
    product: str = "ecomSetu"
    notes: str = ""

    def to_payload(self) -> dict[str, Any]:
        return {
            "license_id": self.license_id,
            "customer": self.customer,
            "edition": self.edition,
            "max_machines": self.max_machines,
            "machines": list(self.machines),
            "issued": self.issued,
            "perpetual": self.perpetual,
            "valid_until": self.valid_until,
            "product": self.product,
            "notes": self.notes,
        }

    @staticmethod
    def from_payload(d: dict[str, Any]) -> "License":
        return License(
            license_id=str(d["license_id"]),
            customer=str(d.get("customer", "")),
            edition=str(d.get("edition", "machine")),
            max_machines=int(d.get("max_machines", 1)),
            machines=tuple(str(m) for m in d.get("machines", [])),
            issued=str(d.get("issued", "")),
            perpetual=bool(d.get("perpetual", True)),
            valid_until=(None if d.get("valid_until") in (None, "") else str(d["valid_until"])),
            product=str(d.get("product", "ecomSetu")),
            notes=str(d.get("notes", "")),
        )


def canonical_bytes(payload: dict[str, Any]) -> bytes:
    """Deterministic byte encoding of a payload dict (what actually gets signed)."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def pack_license(license_: License, signature: bytes) -> str:
    """Serialize a signed license to the on-disk ``.lic`` text (JSON envelope)."""
    payload = canonical_bytes(license_.to_payload())
    envelope = {
        "v": 1,
        "alg": "ed25519",
        "payload": base64.b64encode(payload).decode("ascii"),
        "sig": base64.b64encode(signature).decode("ascii"),
    }
    return json.dumps(envelope, indent=2)


def unpack_envelope(raw: bytes | str) -> tuple[bytes, bytes]:
    """Return (canonical_payload_bytes, signature_bytes) from a ``.lic`` file.

    Raises ValueError on anything malformed."""
    text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
    env = json.loads(text)
    if env.get("alg") != "ed25519":
        raise ValueError("unsupported license algorithm")
    payload = base64.b64decode(env["payload"])
    sig = base64.b64decode(env["sig"])
    return payload, sig
