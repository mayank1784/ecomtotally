# ecomSetu — Marketplace → Tally Prime

**ecomSetu** (a MVNK Group product · *Works with Tally Prime*) converts monthly
marketplace reports (Amazon MTR B2C, Meesho TCS sales/returns, Flipkart Sales +
Cash Back) into **Tally Prime vouchers**, per GSTIN — generate & download the
import XML, or connect to a running Tally and import in one click. A self-hosted
replacement for gsttool.in's "eCom to Tally".

Proprietary software of MVNK Group — see [LICENSE.md](LICENSE.md). Runs locally,
offline, on Windows and macOS; licensed per device (perpetual).

## Documentation
Full docs are in **[docs/](docs/README.md)**:
[User Guide](docs/USER_GUIDE.md) · [Workflow](docs/WORKFLOW.md) ·
[Architecture](docs/ARCHITECTURE.md) · [Developer Guide](docs/DEVELOPER.md) ·
[Requirements](docs/REQUIREMENTS.md) · [Build & Packaging](docs/BUILD.md) ·
[Security](docs/SECURITY.md) · [Licensing](docs/LICENSING.md).
Install: [Windows](windows/README.md) · [macOS](macos/README.md).

## Stack
Python 3.12 · pandas/openpyxl · SQLite · Streamlit. Managed with [`uv`](https://github.com/astral-sh/uv).

## Layout
```
core/
  parsers/     report -> NormalizedLine[]   (amazon_b2c, meesho, flipkart_sales, flipkart_cashback)
  master/      effective-dated item master + divergence detection
  transform/   voucher_builder, gst, numbering   (merge, GST split, invoice numbering + back-map)
  tally/       xml_writer, masters              (streaming Tally XML)
  validate/    reconcile (invariants), hsn (6-digit + one-rate-per-HSN)
  store/       db (SQLite), companies, exported (idempotency + per-month reset)
  license/     offline signed licensing (ed25519, fingerprint, verify)
  detect.py    file-type detection by columns
  pipeline.py  orchestration
app/           streamlit_app.py  (step-wizard dashboard)
scripts/       make_keypair/make_license/make_icons, reconcile_june, diff_golden
windows/       .bat launcher, PyInstaller spec, Inno Setup installer
macos/         .command launcher, PyInstaller .app spec, build script
docs/          architecture, developer, build, security, workflow, requirements…
tests/         pytest gates (106 tests; skip if local report data absent)
```

## Run
```bash
uv venv --python 3.12 && uv pip install pandas openpyxl lxml streamlit pytest
.venv/bin/python -m pytest            # tests
.venv/bin/streamlit run app/streamlit_app.py
```

## Key accounting rules
- **GST split** by Place of Supply vs company home state (local CGST+SGST / interstate IGST).
- **Voucher types**: `eCom Sales` / `eCom Return` (inventory) and `eCom Debit/Credit Note`
  (Flipkart cashback, inverted mapping — booked to a `Cashback @X%` ledger).
- **Tax** = `round(taxable × rate)` per rate-slab at voucher level (matches Tally's own
  recomputation — no "expected vs modified tax" mismatch).
- **Stock items** named `<Platform>_Product_<HSN>_<rate>` (one HSN per item → correct HSN-wise GSTR-1).
- **Invoice numbers**: Amazon/Flipkart natural; Meesho `MI-YYMM-n` / `MC-YYMM-n` via a persistent
  order→invoice map; returns back-map to their original sale. Capped at Tally's 16-char limit.
- **Dates**: Meesho sales use manifest date, returns use cancel/return date; back-dated vouchers
  clamp to day-1 of the filing month (report_month policy).
- **Idempotent** re-uploads; per-month delete to recompute.

Marketplace reports, the SQLite DB, and generated XML are gitignored (kept local).
