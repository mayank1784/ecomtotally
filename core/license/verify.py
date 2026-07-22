"""Verify + install an ecomSetu license, fully offline.

The vendor's PUBLIC key is embedded below. The app can only *verify* signatures
with it — never mint licenses. A license is valid on this machine when:

  1. the Ed25519 signature over the payload checks out (not forged/tampered),
  2. the product is "ecomSetu" and it isn't expired (perpetual = never), and
  3. this machine's fingerprint is in the license's bound `machines` allowlist.

Rule (3) is what makes the seat count enforceable offline: a license bound to N
device fingerprints simply won't validate on an (N+1)-th, unlisted machine.
"""

from __future__ import annotations

import dataclasses as dc
import datetime as _dt
import os
from pathlib import Path

from . import ed25519
from .fingerprint import machine_fingerprint, normalize_fingerprint
from .model import License, unpack_envelope
from .model import canonical_bytes  # noqa: F401  (re-exported for tests/tools)

# Vendor public key (hex). Generated once via scripts/make_keypair.py.
PUBLIC_KEY_HEX = "a7afc25d6d58627ebe6aece3df1812b1bb2f0a1a4680a0adcdf4dac0099fb11c"

PRODUCT = "ecomSetu"
LICENSE_FILENAME = "ecomsetu.lic"


@dc.dataclass(frozen=True)
class LicenseStatus:
    ok: bool
    reason: str
    fingerprint: str
    license: License | None = None

    @property
    def seats_used(self) -> int:
        return len(self.license.machines) if self.license else 0

    @property
    def seats_total(self) -> int:
        return self.license.max_machines if self.license else 0


def license_dir() -> Path:
    """User-writable folder for the installed license (mirrors the DB location)."""
    override = os.environ.get("ECOMSETU_LICENSE_DIR")
    if override:
        base = Path(override)
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "ecomSetu"
    else:
        repo_data = Path(__file__).resolve().parent.parent.parent / "data"
        base = repo_data if repo_data.exists() else Path.home() / ".ecomsetu"
    base.mkdir(parents=True, exist_ok=True)
    return base


def license_path() -> Path:
    return license_dir() / LICENSE_FILENAME


def verify_license_bytes(raw: bytes | str,
                         fingerprint: str | None = None,
                         today: _dt.date | None = None) -> LicenseStatus:
    """Validate raw ``.lic`` content against the embedded key + this machine."""
    fp = fingerprint or machine_fingerprint()
    try:
        payload, sig = unpack_envelope(raw)
    except Exception:  # noqa: BLE001
        return LicenseStatus(False, "Not a valid license file.", fp)

    pub = bytes.fromhex(PUBLIC_KEY_HEX)
    if not ed25519.verify(sig, payload, pub):
        return LicenseStatus(False, "License signature is invalid (tampered or "
                             "not issued by MVNK Group).", fp)

    try:
        import json
        lic = License.from_payload(json.loads(payload.decode("utf-8")))
    except Exception:  # noqa: BLE001
        return LicenseStatus(False, "License contents are unreadable.", fp)

    if lic.product != PRODUCT:
        return LicenseStatus(False, f"License is for '{lic.product}', not {PRODUCT}.",
                             fp, lic)

    if not lic.perpetual and lic.valid_until:
        try:
            exp = _dt.date.fromisoformat(lic.valid_until)
            if (today or _dt.date.today()) > exp:
                return LicenseStatus(False, f"License expired on {lic.valid_until}.",
                                     fp, lic)
        except ValueError:
            return LicenseStatus(False, "License has an invalid expiry date.", fp, lic)

    allow = {normalize_fingerprint(m) for m in lic.machines}
    if normalize_fingerprint(fp) not in allow:
        edition = "floating" if lic.edition == "floating" else "machine-bound"
        return LicenseStatus(
            False,
            f"This device isn't on the {edition} license "
            f"({len(lic.machines)}/{lic.max_machines} seats bound). Send Machine ID "
            f"{fp} to MVNK Group to add it.",
            fp, lic)

    return LicenseStatus(True, "Licensed.", fp, lic)


def load_installed_license(fingerprint: str | None = None) -> LicenseStatus:
    """Status of the license currently installed on this machine (if any)."""
    p = license_path()
    if not p.exists():
        return LicenseStatus(False, "No license installed.",
                             fingerprint or machine_fingerprint())
    return verify_license_bytes(p.read_bytes(), fingerprint=fingerprint)


def install_license(raw: bytes | str) -> LicenseStatus:
    """Verify then persist a license. Only writes the file if it's valid here."""
    status = verify_license_bytes(raw)
    if status.ok:
        data = raw if isinstance(raw, (bytes, bytearray)) else raw.encode("utf-8")
        license_path().write_bytes(bytes(data))
    return status


def is_licensed() -> bool:
    """True if a valid license is installed, or the dev bypass is set."""
    if os.environ.get("ECOMSETU_SKIP_LICENSE") == "1":
        return True
    return load_installed_license().ok
