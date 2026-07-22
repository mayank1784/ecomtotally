"""Offline, signed, perpetual licensing for ecomSetu.

Public surface used by the app:
    from core.license import (machine_fingerprint, is_licensed,
                              load_installed_license, install_license, LicenseStatus)
"""

from .fingerprint import machine_fingerprint, normalize_fingerprint
from .model import License
from .verify import (
    LicenseStatus, is_licensed, install_license, load_installed_license,
    verify_license_bytes, license_path, PUBLIC_KEY_HEX,
)

__all__ = [
    "machine_fingerprint", "normalize_fingerprint", "License", "LicenseStatus",
    "is_licensed", "install_license", "load_installed_license",
    "verify_license_bytes", "license_path", "PUBLIC_KEY_HEX",
]
