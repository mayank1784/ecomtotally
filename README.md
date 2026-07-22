<div align="center">

<img src="assets/icons/icon_1024.png" width="104" alt="ecomSetu icon">

# ecomSetu — Marketplace → Tally Prime

**A MVNK Group product · _Works with Tally Prime_**

Turn monthly **Amazon / Meesho / Flipkart** reports into **Tally Prime GST
vouchers**, per GSTIN — download the import XML or push straight into a running
Tally in one click. Runs **locally and offline** on Windows & macOS.

Python 3.12 · Streamlit · pandas · SQLite  ·  106 tests  ·  Proprietary (MVNK Group)

</div>

---

## Table of contents
- [What it does](#what-it-does)
- [Documentation map](#documentation-map)
- [Quick start](#quick-start)
- [How it works](#how-it-works)
- [Project layout](#project-layout)
- [Key accounting rules](#key-accounting-rules)
- [Licensing](#licensing)
- [Build & distribute](#build--distribute)
- [Contributing & support](#contributing--support)

---

## What it does

ecomSetu is a self-hosted replacement for gsttool.in's "eCom to Tally". It:

- **Parses** Amazon MTR B2C, Meesho TCS (Sales/Returns) and Flipkart (Sales +
  Cash Back) reports — file type detected by columns, filtered per GSTIN.
- **Builds vouchers** two ways: per-invoice, or **aggregated state-wise** (one
  voucher per platform + state, HSN-netted) — the primary flow.
- **Gets the GST right**: local CGST+SGST vs interstate IGST by Place of Supply;
  tax recomputed per rate slab to match Tally exactly; one HSN per stock item.
- **Reconciles** aggregated totals against each marketplace's own GSTR-1 report.
- **Exports / imports**: streaming Tally XML, or direct HTTP import that creates
  only missing masters and skips already-booked vouchers (idempotent).
- **Protects distribution**: offline, signed, perpetual, **device-bound licenses**
  (machine or floating).

---

## Documentation map

Everything lives in **[`docs/`](docs/README.md)**. Start with your role:

| Document | For whom | What's inside |
|----------|----------|---------------|
| **[User Guide](docs/USER_GUIDE.md)** | End users | Install, activate, and use the app screen-by-screen |
| **[Workflow](docs/WORKFLOW.md)** | Accountants/operators | The monthly GST close, step by step |
| **[Architecture](docs/ARCHITECTURE.md)** | Developers, reviewers | Components, layers, data flow (diagrams) |
| **[Requirements (SRS)](docs/REQUIREMENTS.md)** | Analysts, reviewers | Functional + non-functional requirements (ISO 29148) |
| **[Developer Guide](docs/DEVELOPER.md)** | Engineers | Setup, conventions, testing, how to extend |
| **[Build & Packaging](docs/BUILD.md)** | Release engineers | Windows/macOS builds, signing, release checklist |
| **[Security & Privacy](docs/SECURITY.md)** | Reviewers, vendor | Data handling, licensing crypto, threat model |
| **[Licensing](docs/LICENSING.md)** | Vendor (MVNK Group) | Issue & install license keys |
| **[Docs index](docs/README.md)** | Everyone | Full index + ISO standards alignment |

**Install guides:** [Windows](windows/README.md) · [macOS](macos/README.md)
**Project files:** [CHANGELOG](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) ·
[License](LICENSE.md)

---

## Quick start

### Run it (end user)
- **Windows** — run the installer `ecomSetu-Setup-*.exe`, or double-click
  `windows\ecomSetu.bat`. See [windows/README.md](windows/README.md).
- **macOS** — open `ecomSetu.app`, or double-click `macos/ecomSetu.command`.
  See [macos/README.md](macos/README.md).

On first launch, **activate** with the `.lic` file from MVNK Group (your Machine
ID is shown on screen). Then follow the [User Guide](docs/USER_GUIDE.md).

### Run from source (developer)
```bash
uv venv --python 3.12 && source .venv/bin/activate
uv pip install pandas openpyxl lxml streamlit pytest pillow

python -m pytest -q                       # run the 106-test suite
ECOMSETU_SKIP_LICENSE=1 python run_app.py  # launch (dev bypass for the license gate)
# or, hot-reload dev:  streamlit run app/streamlit_app.py
```
More in the [Developer Guide](docs/DEVELOPER.md).

---

## How it works

```mermaid
flowchart LR
  IN[Amazon / Meesho / Flipkart reports] --> P[Parse → NormalizedLine]
  P --> M[Item master]
  P --> B[Build vouchers\nper-invoice or aggregated]
  B --> V[Validate + reconcile\nvs GSTR-1]
  V --> X[Tally XML]
  X -->|download| F[(Import file)]
  X -->|HTTP :9000| T[(Tally Prime)]
```

Full component and data-flow diagrams are in the
[Architecture](docs/ARCHITECTURE.md) doc.

---

## Project layout
```
app/            streamlit_app.py — the step-wizard dashboard (UI)
core/           dependency-free library
  parsers/        report -> NormalizedLine[]  (amazon_b2c, meesho, flipkart_*)
  master/         effective-dated item master + divergence detection
  transform/      voucher_builder, aggregate, gst, numbering
  tally/          xml_writer, masters, connector, discover
  validate/       reconcile (invariants), hsn, consolidated (GSTR recon)
  store/          db (SQLite), companies, exported, reset
  license/        offline signed licensing (ed25519, fingerprint, verify)
  detect.py       file-type detection by columns · pipeline.py orchestration
scripts/        make_keypair / make_license / make_icons, reconcile_june, diff_golden
windows/        .bat launcher, PyInstaller spec, Inno Setup installer
macos/          .command launcher, PyInstaller .app spec, build script
docs/           architecture, developer, build, security, workflow, requirements, guides
assets/         brand SVGs, generated icons (assets/icons/), bundled fonts
tests/          106 pytest gates (skip gracefully if local report data absent)
```

---

## Key accounting rules
- **GST split** by Place of Supply vs company home state (local CGST+SGST /
  interstate IGST — never mixed).
- **Voucher types**: `eCom Sales` / `eCom Return` (inventory) and `eCom
  Debit/Credit Note` (Flipkart cashback, booked to a `Cashback @X%` ledger).
- **Tax** = `round(taxable × rate)` per rate slab at voucher level (matches
  Tally's recomputation — no "expected vs modified tax" mismatch).
- **Stock items** `<Platform>_Product_<HSN>_<rate>` — one HSN per item → correct
  HSN-wise GSTR-1.
- **Invoice numbers**: Amazon/Flipkart natural; Meesho `MI-YYMM-n` / `MC-YYMM-n`
  via a persistent order→invoice map; returns back-map to their original sale.
- **Dates**: Meesho sales use manifest date, returns use cancel/return date;
  back-dated vouchers clamp to day-1 of the filing month.
- **Idempotent** re-uploads; per-month delete to recompute.

See [Requirements](docs/REQUIREMENTS.md) for the full functional list.

---

## Licensing

ecomSetu is **proprietary** software of MVNK Group ([LICENSE.md](LICENSE.md)),
protected by **offline, signed, perpetual, device-bound** license keys:

- **Machine-bound** — one device · **Floating** — up to _N_ pre-bound devices.
- No server, no internet check; a copied `.lic` won't run on an unlisted device.

Vendor workflow (issuing/installing keys): [docs/LICENSING.md](docs/LICENSING.md).
Crypto & threat model: [docs/SECURITY.md](docs/SECURITY.md).

---

## Build & distribute

Icons, launchers, standalone bundles and installers for both platforms are in
[`windows/`](windows/README.md) and [`macos/`](macos/README.md); the full recipe
(PyInstaller, Inno Setup, code-signing, versioning, release checklist) is in
[docs/BUILD.md](docs/BUILD.md).

```bash
python scripts/make_icons.py     # (re)generate app icons from the brand mark
```

---

## Contributing & support
- Engineering norms and PR checklist: [CONTRIBUTING.md](CONTRIBUTING.md) →
  [Developer Guide](docs/DEVELOPER.md).
- Release history: [CHANGELOG.md](CHANGELOG.md).
- Support, extra seats, or licensing: contact **MVNK Group** with your Machine ID.

> Marketplace reports, the SQLite DB, generated XML, the private signing key
> (`secrets/`) and `*.lic` files are gitignored — nothing sensitive is committed.
