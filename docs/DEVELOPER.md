# ecomSetu — Developer Guide

> Audience: engineers building, testing, or extending ecomSetu.
> Aligned with **ISO/IEC/IEEE 26515** (developer documentation) and the
> **ISO/IEC/IEEE 12207** software life-cycle process model.

## 1. Prerequisites
- **Python 3.12**
- [`uv`](https://github.com/astral-sh/uv) (recommended) or `pip` + `venv`
- Git
- macOS/Linux/Windows for development; macOS or Windows to build the respective
  installers.

## 2. Set up

```bash
git clone <repo> && cd CLAUDE
uv venv --python 3.12
source .venv/bin/activate            # Windows: .venv\Scripts\activate
uv pip install pandas openpyxl lxml streamlit pytest pillow

# Run the app
python run_app.py                    # native app-window launcher
# or, for hot-reload dev:
streamlit run app/streamlit_app.py
```

Environment flags:

| Variable | Effect |
|----------|--------|
| `ECOMSETU_SKIP_LICENSE=1` | Bypass the activation gate during development. |
| `ECOMSETU_PORT=8600` | Change the local port (default 8501). |
| `ECOMSETU_NO_APP_WINDOW=1` | Open a plain browser tab instead of the app window. |
| `ECOMSETU_DB=/path/app.db` | Override the SQLite location. |
| `ECOMSETU_LICENSE_DIR=/path` | Override where the license is stored/read. |

## 3. Repository layout

```
app/            Streamlit UI (streamlit_app.py) — the step wizard
core/           dependency-free library (see ARCHITECTURE.md §3)
scripts/        make_keypair, make_license, make_icons, reconcile/diff harnesses
tests/          pytest suite (106 tests)
windows/        .bat launcher, PyInstaller spec, Inno Setup installer
macos/          .command launcher, PyInstaller .app spec, build script
docs/           this documentation set
assets/         brand SVGs, generated icons, bundled fonts
samples/        aggregate-report CSV templates served by the app
```

## 4. Coding conventions
- **Style:** PEP 8; 4-space indent; type hints on public functions; module and
  function docstrings that explain *why*, not just *what* (match the density of
  the surrounding code).
- **Purity:** `core/` must not import Streamlit or perform I/O beyond its stated
  job. UI concerns stay in `app/`.
- **Money:** use `decimal.Decimal`; round tax as `round(taxable × rate)` per rate
  slab. Never use floats for currency in builders.
- **No new heavy dependencies** without discussion — the lean dep set (pandas,
  openpyxl, lxml, streamlit) is deliberate for clean offline packaging. The
  licensing crypto is intentionally a vendored pure-Python Ed25519, not a binary
  dependency.
- **Determinism:** parsers and builders must be deterministic given the same
  inputs (golden-file testing relies on it).

## 5. Testing (verification)

```bash
python -m pytest -q                  # full suite (~4-5 min; parsing-heavy)
python -m pytest tests/test_license.py -q     # one module
```

- Tests that need local marketplace data skip gracefully when it's absent.
- Add a **fixture-backed reconcile test** for every new parser.
- The licensing module is validated against the **RFC 8032** test vector plus
  tamper/forgery/expiry/seat-cap cases.

Validation harnesses (not unit tests):
- `scripts/reconcile_june.py` — parser totals vs known monthly figures.
- `scripts/diff_golden.py` — normalized financial diff vs a golden Tally export.

## 6. How to… (common extensions)

### Add a marketplace parser
1. `core/parsers/<name>.py` → a function returning `list[NormalizedLine]`.
2. Register a column-signature in `core/detect.py`.
3. Add `PLATFORMS`/upload slot in `app/streamlit_app.py` if it's a primary input.
4. Add fixtures under `tests/fixtures/` and a `test_parsers_reconcile.py` case.
5. Run the suite; confirm the aggregate + XML paths still balance.

### Add a company-level policy
1. Add the field to `core/config.py:Company` (+ default).
2. Load/save it in `core/store/companies.py`.
3. Surface it in the **Customize Master** step.
4. Consume it in the relevant transform/validate module.

### Rotate the license signing key
See [LICENSING.md](LICENSING.md) — regenerate with `scripts/make_keypair.py`,
paste the new `PUBLIC_KEY_HEX` into `core/license/verify.py`, and re-issue
licenses (old ones stop validating).

## 7. Release process (summary)
1. Update `CHANGELOG.md` and the version in `pyproject.toml`, the specs, and
   `installer.iss`.
2. `python -m pytest -q` — all green.
3. Build installers — see [BUILD.md](BUILD.md).
4. Tag the release (`vX.Y.Z`) and archive the built artifacts.

## 8. Branching
- `main` — primary line.
- Packaging/platform work may live on feature branches (e.g.
  `aggregated-state-vouchers`) and merge when green.
- Never commit `secrets/` (the private signing key) or `*.lic` — both are
  gitignored.
