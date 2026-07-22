"""Stable per-machine fingerprint used to bind a license to a device.

We derive a short, human-typable ID (e.g. ``A1B2-C3D4-E5F6``) from a hardware
identifier that survives reboots and app reinstalls but differs between
machines:

* Windows — ``MachineGuid`` (HKLM\\SOFTWARE\\Microsoft\\Cryptography).
* macOS   — ``IOPlatformUUID`` from ioreg.
* Linux   — ``/etc/machine-id`` (or the dbus machine-id).
* Fallback — MAC address + hostname.

The raw identifier is salted and SHA-256 hashed, so the ID we display/store
never reveals the underlying hardware id. Determinism (same machine → same ID)
is what matters; a machine that changes its motherboard/OS install will simply
need a re-issued license, which is acceptable for a perpetual node-locked model.
"""

from __future__ import annotations

import hashlib
import platform
import subprocess
import uuid
from pathlib import Path

_SALT = b"ecomSetu::machine::v1"


def _windows_id() -> str | None:
    try:
        import winreg  # noqa: PLC0415 — Windows-only import
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                             r"SOFTWARE\Microsoft\Cryptography")
        val, _ = winreg.QueryValueEx(key, "MachineGuid")
        return str(val).strip() or None
    except Exception:  # noqa: BLE001
        return None


def _macos_id() -> str | None:
    try:
        out = subprocess.check_output(
            ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
            text=True, stderr=subprocess.DEVNULL, timeout=5)
        for line in out.splitlines():
            if "IOPlatformUUID" in line:
                return line.split('"')[-2].strip() or None
    except Exception:  # noqa: BLE001
        return None
    return None


def _linux_id() -> str | None:
    for p in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            v = Path(p).read_text(encoding="utf-8").strip()
            if v:
                return v
        except Exception:  # noqa: BLE001
            continue
    return None


def raw_machine_id() -> str:
    """The OS-specific stable id (before hashing), with a MAC/host fallback."""
    fn = {"Windows": _windows_id, "Darwin": _macos_id, "Linux": _linux_id}
    got = fn.get(platform.system(), lambda: None)()
    if got:
        return got
    # Fallback: 48-bit MAC (getnode) + hostname — stable enough on most boxes.
    return f"{uuid.getnode():012x}:{platform.node()}"


def _group(s: str, size: int = 4) -> str:
    return "-".join(s[i:i + size] for i in range(0, len(s), size))


def machine_fingerprint() -> str:
    """Short, stable, display-friendly device ID, e.g. ``A1B2-C3D4-E5F6``."""
    digest = hashlib.sha256(_SALT + raw_machine_id().encode("utf-8")).hexdigest()
    return _group(digest[:12].upper())


def normalize_fingerprint(s: str) -> str:
    """Canonicalize a user-typed/pasted fingerprint for comparison."""
    cleaned = "".join(ch for ch in (s or "").upper() if ch.isalnum())
    return _group(cleaned[:12]) if cleaned else ""
