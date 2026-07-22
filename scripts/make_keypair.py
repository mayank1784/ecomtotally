"""One-time: generate the vendor Ed25519 keypair for signing ecomSetu licenses.

Run ONCE, keep the private key secret and OFF the customer's machine.

    python scripts/make_keypair.py

Writes the 32-byte private seed (hex) to ``secrets/ecomsetu_license_private.key``
(gitignored) and prints the PUBLIC key hex to paste into
``core/license/verify.py`` (PUBLIC_KEY_HEX). The public key is the ONLY key that
ships inside the app; it can verify but never forge licenses.

If the private key is ever lost, you can generate a new pair, but every existing
license would then fail to verify — so back the private key up securely.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.license import ed25519  # noqa: E402

SECRETS = Path(__file__).resolve().parent.parent / "secrets"
PRIV = SECRETS / "ecomsetu_license_private.key"


def main() -> None:
    if PRIV.exists():
        print(f"Refusing to overwrite existing private key at {PRIV}.\n"
              "Delete it deliberately if you really mean to rotate keys "
              "(this invalidates every issued license).")
        raise SystemExit(1)
    seed = os.urandom(32)
    pub = ed25519.publickey_from_seed(seed)
    SECRETS.mkdir(parents=True, exist_ok=True)
    PRIV.write_text(seed.hex(), encoding="utf-8")
    try:
        os.chmod(PRIV, 0o600)
    except OSError:
        pass
    print(f"Private seed written to: {PRIV}  (keep this secret, back it up)")
    print("\nPaste this into core/license/verify.py as PUBLIC_KEY_HEX:\n")
    print(f'    PUBLIC_KEY_HEX = "{pub.hex()}"\n')


if __name__ == "__main__":
    main()
