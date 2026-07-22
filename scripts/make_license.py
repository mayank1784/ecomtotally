"""Vendor tool: issue a signed ecomSetu license (.lic). Runs on YOUR machine only.

Machine-bound (node-locked, one device)::

    python scripts/make_license.py \
        --customer "Jain Enterprises" \
        --edition machine \
        --machines A1B2-C3D4-E5F6 \
        --out jain.lic

Floating (up to N devices — bind the fingerprints you have now; re-issue later to
add more, still capped at N)::

    python scripts/make_license.py \
        --customer "MVNK Group" \
        --edition floating --max-machines 5 \
        --machines A1B2-C3D4-E5F6 99AA-BB00-1122 \
        --out mvnk.lic

The customer reads their **Machine ID** off the app's licensing screen and sends
it to you; you paste it into ``--machines``. All licenses are perpetual
(one-time) unless ``--valid-until YYYY-MM-DD`` is given.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.license import ed25519  # noqa: E402
from core.license.fingerprint import normalize_fingerprint  # noqa: E402
from core.license.model import License, canonical_bytes, pack_license  # noqa: E402

PRIV = Path(__file__).resolve().parent.parent / "secrets" / "ecomsetu_license_private.key"


def _load_seed(path: Path) -> bytes:
    if not path.exists():
        raise SystemExit(f"Private key not found at {path}. Run scripts/make_keypair.py "
                         "first (once), and keep the key safe.")
    return bytes.fromhex(path.read_text(encoding="utf-8").strip())


def main() -> None:
    ap = argparse.ArgumentParser(description="Issue a signed ecomSetu license.")
    ap.add_argument("--customer", required=True, help="Customer / company name")
    ap.add_argument("--edition", choices=["machine", "floating"], default="machine")
    ap.add_argument("--max-machines", type=int, default=None,
                    help="Seat cap for floating (defaults to number of --machines; "
                         "forced to 1 for the machine edition)")
    ap.add_argument("--machines", nargs="+", required=True,
                    help="Bound device Machine ID(s) as shown in the app")
    ap.add_argument("--out", required=True, help="Output .lic path")
    ap.add_argument("--valid-until", default=None,
                    help="Optional expiry YYYY-MM-DD (omit for perpetual)")
    ap.add_argument("--license-id", default=None, help="Override the generated id")
    ap.add_argument("--notes", default="")
    ap.add_argument("--private-key", default=str(PRIV))
    args = ap.parse_args()

    machines = tuple(normalize_fingerprint(m) for m in args.machines)
    if "" in machines:
        raise SystemExit("One of the --machines values is not a valid Machine ID.")
    if len(set(machines)) != len(machines):
        raise SystemExit("Duplicate Machine IDs in --machines.")

    if args.edition == "machine":
        if len(machines) != 1:
            raise SystemExit("machine edition binds exactly one device — give a single "
                             "--machines value (use --edition floating for more).")
        max_machines = 1
    else:
        max_machines = args.max_machines or len(machines)
        if max_machines < 1:
            raise SystemExit("--max-machines must be >= 1.")
        if len(machines) > max_machines:
            raise SystemExit(f"{len(machines)} device(s) given but the seat cap is "
                             f"{max_machines}. Raise --max-machines or bind fewer.")

    perpetual = args.valid_until is None
    if not perpetual:
        dt.date.fromisoformat(args.valid_until)  # validate format

    lic = License(
        license_id=args.license_id or f"ECS-{uuid.uuid4().hex[:12].upper()}",
        customer=args.customer,
        edition=args.edition,
        max_machines=max_machines,
        machines=machines,
        issued=dt.date.today().isoformat(),
        perpetual=perpetual,
        valid_until=args.valid_until,
        notes=args.notes,
    )

    seed = _load_seed(Path(args.private_key))
    sig = ed25519.sign(canonical_bytes(lic.to_payload()), seed)
    Path(args.out).write_text(pack_license(lic, sig), encoding="utf-8")

    print(f"Issued {lic.edition} license {lic.license_id} for {lic.customer!r}")
    print(f"  seats : {len(machines)}/{max_machines} bound")
    print(f"  devices: {', '.join(machines)}")
    print(f"  expiry: {'perpetual' if perpetual else args.valid_until}")
    print(f"  → {args.out}")


if __name__ == "__main__":
    main()
