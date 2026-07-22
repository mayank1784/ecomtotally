# ecomSetu licensing (offline, signed, perpetual)

ecomSetu is protected by **offline, device-bound license keys**. There is no
server and no internet check. Licenses are **perpetual** (one-time). Two editions:

| Edition       | Seats | Binds to                                   |
|---------------|-------|--------------------------------------------|
| **machine**   | 1     | exactly one device fingerprint             |
| **floating**  | N     | up to N device fingerprints you choose     |

How it works: the app embeds a **public** key and can only *verify* a license.
You (MVNK Group) hold the **private** key and are the only one who can *issue*
licenses. A license is a signed allowlist of device **Machine IDs**; it validates
only on a machine whose ID is on the list — so a copied `.lic` won't work on an
extra, unlisted device. That's what makes the seat count enforceable without a
server.

> ⚠️ The private key (`secrets/ecomsetu_license_private.key`) is the crown jewels.
> Back it up somewhere safe and **never** ship it or commit it (it's gitignored).
> If it's lost you can generate a new pair, but every already-issued license
> stops validating.

## One-time setup (already done)

```bash
python scripts/make_keypair.py
```

Writes the private key to `secrets/` and prints the public key, which is already
pasted into `core/license/verify.py` (`PUBLIC_KEY_HEX`). Only re-run this to
rotate keys (invalidates all existing licenses).

## Selling to a customer

1. **Customer opens ecomSetu** → the activation screen shows their **Machine ID**
   (e.g. `F342-9FA2-4718`). For a floating license they collect the Machine ID
   from each computer. They send the ID(s) to you (after payment).

2. **You issue the license.** On your machine, in the repo:

   Machine-bound (one device):
   ```bash
   python scripts/make_license.py \
       --customer "Jain Enterprises" \
       --edition machine \
       --machines F342-9FA2-4718 \
       --out jain.lic
   ```

   Floating (up to N devices — bind the IDs you have, re-issue later to add more,
   never exceeding N):
   ```bash
   python scripts/make_license.py \
       --customer "MVNK Group" \
       --edition floating --max-machines 5 \
       --machines F342-9FA2-4718 99AA-BB00-1122 \
       --out mvnk.lic
   ```

3. **Send the `.lic` file** to the customer. They upload it on the activation
   screen (**2 · Install your license**) and the app unlocks. The sidebar then
   shows `🔐 Licensed to … · edition · seat X/Y`.

## Adding a seat later (floating)

Collect the new machine's ID, then re-run `make_license.py` with **all** the IDs
(old + new), still within `--max-machines`, and send the updated `.lic`. The
customer re-uploads it.

## Notes

- **Perpetual by default.** Omit `--valid-until`. (You *can* pass
  `--valid-until YYYY-MM-DD` for a time-limited key; the app enforces expiry.)
- **Where the license lives:** `data/ecomsetu.lic` in a source checkout, or
  `%LOCALAPPDATA%\ecomSetu\ecomsetu.lic` on a packaged Windows install.
- **Machine ID stability:** derived from the OS machine GUID (Windows), IOKit
  UUID (macOS) or `/etc/machine-id` (Linux). Re-imaging the OS or changing the
  motherboard changes the ID → re-issue the license.
- **Developer bypass:** set `ECOMSETU_SKIP_LICENSE=1` to skip the gate while
  developing. Never set this in a distributed build.
- **Security:** signatures are Ed25519 (RFC 8032), verified by a vendored
  pure-Python implementation (no binary dependency), validated against the
  official RFC test vectors in `tests/test_license.py`.
