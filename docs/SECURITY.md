# ecomSetu — Security & Privacy

> Aligned with the risk-based principles of **ISO/IEC 27001 / 27002** and the
> security characteristics of **ISO/IEC 25010**. This is a local, single-user
> desktop app; the threat model reflects that.

## 1. Data handling & privacy

- **Local only.** All processing happens on the user's machine. The app binds to
  `localhost:8501`. Marketplace reports, the SQLite database, and generated XML
  never leave the device.
- **No telemetry.** Streamlit usage stats are disabled
  (`gatherUsageStats = false`).
- **Only optional egress:** an *outbound* connection to a **user-specified** Tally
  host (default `localhost:9000`) for one-click import, and an optional LAN scan
  the user initiates to find Tally. Nothing else contacts the network.
- **Data at rest:** item master, companies, invoice-number map and export log in
  `ecomsetu.db`; the license in `ecomsetu.lic`; logs under `logs/`. All in a
  per-user app-data folder. Uploaded reports live in a temp dir and are not
  retained by the app.

## 2. Licensing cryptography

- **Scheme:** Ed25519 (RFC 8032) digital signatures over a canonical JSON
  payload. Standard algorithm — not a home-grown scheme.
- **Asymmetric trust:** the app embeds only the **public** key and can *verify*
  licenses; it can never mint them. The **private** signing key
  (`secrets/ecomsetu_license_private.key`) stays with the vendor, is gitignored,
  and is never packaged or shipped.
- **Device binding:** a license is a signed allowlist of machine fingerprints. It
  validates only on a listed device, which is what enforces the seat count fully
  offline — a copied `.lic` fails on any unlisted machine.
- **Integrity:** any tampering with the payload or signature, or signing with a
  different key, is rejected. This is covered by tests
  (`tests/test_license.py`): RFC vector, payload/signature tamper, foreign-key
  forgery, wrong-product, expiry, and seat-cap enforcement.
- **Fingerprint privacy:** the Machine ID is a salted SHA-256 hash of an OS
  hardware id — the raw hardware id is never displayed or stored.

### Limitations (honest disclosure)
- Offline licensing binds to *pre-registered* device IDs; there is no runtime
  server to revoke a key or detect concurrent use beyond the bound list.
- The app source is Python; it deters casual copying, not a determined reverse
  engineer. This is an accepted trade-off for an offline, node-locked model.

## 3. Data integrity in the accounting pipeline
- **Idempotency:** a deterministic `REMOTEID` plus a local export log prevent
  duplicate imports.
- **Hard gates:** GST-critical errors (wrong HSN length) block generation; other
  issues are surfaced and require explicit override.
- **Auditability:** every parse/build/import step is logged with timestamps;
  logs are viewable and downloadable in-app.

## 4. Operational guidance for the vendor
- **Back up** `secrets/ecomsetu_license_private.key` securely (e.g. an encrypted
  vault). Losing it means every issued license stops validating and all must be
  re-issued from a new key.
- **Never** commit or email the private key. Issue licenses by sending only the
  `.lic` file.
- Advise customers to **keep a Tally backup** before using the "clear a month in
  Tally" action (irreversible).

## 5. Reporting a vulnerability
Contact **MVNK Group** with a description and reproduction steps. Because the app
is offline and single-user, most issues are data-correctness rather than remote
security; correctness reports are equally welcome.
