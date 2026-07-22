# ecomSetu — Architecture

> Status: v1.0 · Audience: developers, integrators, technical reviewers
> Structured in alignment with **ISO/IEC/IEEE 42010** (architecture description)
> and the **ISO/IEC 25010** product-quality model.

## 1. Purpose & context

ecomSetu converts monthly Indian marketplace reports (Amazon MTR B2C, Meesho TCS
Sales/Returns, Flipkart Sales + Cash Back) into **Tally Prime vouchers**, per
GSTIN, and either downloads the Tally import XML or pushes it straight into a
running Tally over its HTTP gateway. It also builds **aggregated, state-wise**
GSTR-1-friendly vouchers and reconciles them against each marketplace's own
GSTR-1 report.

It is a **single-user, local, offline-first desktop application**. No customer
data leaves the machine; there is no cloud backend.

```mermaid
flowchart LR
  subgraph Inputs
    A[Amazon MTR B2C csv]
    M[Meesho TCS xlsx]
    F[Flipkart Sales+Cashback xlsx]
    G[Marketplace GSTR-1 reports]
  end
  subgraph ecomSetu["ecomSetu (local app)"]
    P[Parsers] --> N[NormalizedLine]
    N --> IM[Item master]
    N --> VB[Voucher builder]
    VB --> VAL[Validate + reconcile]
    VAL --> XML[Tally XML]
    G --> REC[Aggregate reconcile]
  end
  XML -->|download| U[(Tally import file)]
  XML -->|HTTP 9000| T[(Tally Prime)]
  REC --> VAL
```

## 2. Quality attributes (ISO/IEC 25010) & how they're met

| Attribute | Design response |
|-----------|-----------------|
| **Functional correctness** | Golden-file reconciliation (22,798-voucher June set matched exactly); 106 automated tests. |
| **Reliability** | Per-report parse isolation (a wrong file is flagged & skipped, never crashes the run); idempotent exports; rotating logs. |
| **Security** | Offline signed licensing (Ed25519); no network egress of user data; private key never ships. See [SECURITY.md](SECURITY.md). |
| **Portability** | Pure-Python core; 4 runtime deps; packaged for Windows & macOS. |
| **Maintainability** | Layered modules, single-responsibility parsers, a normalized intermediate model, high test coverage. |
| **Usability** | Step-wizard UI, inline report-download guidance, hard gates on GST-critical errors. |
| **Performance efficiency** | Streaming XML writer; parse-once processing; SQLite indices. |

## 3. Layered structure

The system is a thin Streamlit UI over a dependency-free `core/` library.

```mermaid
flowchart TD
  UI["app/streamlit_app.py — UI (wizard)"] --> PIPE["core/pipeline.py — orchestration"]
  PIPE --> PARSE["core/parsers/* — ingest"]
  PIPE --> MASTER["core/master + core/store — persistence"]
  PIPE --> XFORM["core/transform/* — build vouchers"]
  PIPE --> VALID["core/validate/* — checks & reconcile"]
  PIPE --> TALLY["core/tally/* — XML + HTTP"]
  UI --> LIC["core/license/* — activation gate"]
  UI --> LOG["core/log.py — audit trail"]
```

### Module reference

| Package | Responsibility |
|---------|----------------|
| `core/parsers/` | Each marketplace report → `NormalizedLine[]`. `common.py` shares date/number parsing; `aggregate_reports.py` parses marketplace GSTR-1 files. |
| `core/model.py` | `NormalizedLine` — the channel-agnostic intermediate representation. |
| `core/detect.py` | Identifies a file's type by **columns**, not filename; extracts seller GSTINs. |
| `core/geo.py` | State-name canonicalization + GST state codes (incl. UT merges, aliases). |
| `core/master/` | Effective-dated **item master**; divergence detection (new/changed HSN/rate). |
| `core/store/` | SQLite: `db`, `companies`, `exported` (idempotency + per-month reset), `reset` (clear caches/learned data). |
| `core/transform/` | `voucher_builder` (per-invoice), `aggregate` (state-wise netting), `gst` (CGST/SGST vs IGST split), `numbering` (invoice numbers + return back-map). |
| `core/validate/` | `reconcile` (voucher invariants), `hsn` (length + one-rate-per-HSN), `consolidated` (aggregate vs GSTR reconciliation). |
| `core/tally/` | `xml_writer` (streaming Tally XML), `masters` (ledgers/units/stock items), `connector` (HTTP import/query/delete), `discover` (LAN scan). |
| `core/license/` | `ed25519` (vendored RFC 8032), `fingerprint`, `model`, `verify` — offline activation. |
| `core/pipeline.py` | Ties parse → master → build → validate together for both per-invoice and aggregated flows. |
| `core/log.py` | Dated, per-session, auto-pruned logs. |

## 4. Data model — the pivot point

Every parser emits a list of `NormalizedLine`. Downstream code never sees
marketplace-specific shapes; this is what keeps the parsers independent and the
builders simple.

```mermaid
flowchart LR
  raw[Marketplace row] --> nl[NormalizedLine\nchannel, order_id, hsn, gst_rate,\ntaxable, qty, pos_state, direction, dates]
  nl --> bucket{direction}
  bucket -->|sale| S[eCom Sales]
  bucket -->|return| R[eCom Return]
  bucket -->|cashback ±| C[eCom Debit/Credit Note]
```

## 5. Processing pipelines

### 5.1 Per-invoice
`Import → detect → parse → apply item master → build vouchers → number →
validate → (download XML | HTTP import)`.

### 5.2 Aggregated (state-wise) — the primary flow
One voucher per **(platform, state)** for the month: each HSN's sales, returns
and Flipkart cashback are **netted**; tax is recomputed as `round(net × rate)`
per rate slab; net-negative HSNs go to a per-state credit note; inter-state
vouchers under the B2C-Large threshold are split so Tally files them as B2C
Small (Table 7). Reconciliation compares our `(platform, state, rate)` totals to
the marketplace GSTR-1 report.

```mermaid
sequenceDiagram
  participant U as User
  participant UI as Wizard
  participant PL as pipeline
  participant TB as Tally
  U->>UI: Upload reports (Import)
  U->>UI: Resolve HSN / confirm items (Manage)
  U->>UI: Build aggregated + upload GSTR reports (Aggregate)
  UI->>PL: process_aggregated(...)
  PL-->>UI: vouchers + reconciliation + health checks
  alt Connected
    UI->>TB: create missing masters + import (HTTP 9000)
  else Offline
    UI-->>U: download Tally XML
  end
```

## 6. Key domain rules (correctness-critical)

- **GST mode** by Place of Supply vs company home state → local CGST+SGST or
  interstate IGST (never mixed).
- **Tax** = `round(taxable × rate)` per rate slab at the voucher level — matches
  Tally's own recomputation (avoids the "expected vs modified tax" error).
- **Stock items** are `<Platform>_Product_<HSN>_<rate>` — one HSN per item, so
  HSN-wise GSTR-1 is correct.
- **HSN** is filed at a chosen length (4 or 6 digits), one rate per HSN; wrong
  length is a hard gate before generating.
- **Idempotency** via a deterministic `REMOTEID` (`ecomSetu|{gstin}|{type}|{no}`)
  and a local export log — re-imports never duplicate.

## 7. Persistence & locations

| Data | Location |
|------|----------|
| Item master, companies, invoice-number map, export log | SQLite `ecomsetu.db` (`%LOCALAPPDATA%\ecomSetu` on Windows, `~/.ecomsetu/` or repo `data/` otherwise) |
| Installed license | `ecomsetu.lic` in the same app-data folder |
| Logs | `logs/<date>/session_*.log` (auto-pruned: 7 days / 20 MB) |
| Uploaded reports & generated XML | temp dir / user Downloads (never persisted by the app) |

## 8. Deployment view

```mermaid
flowchart LR
  subgraph PC["User PC (Windows / macOS)"]
    APP[ecomSetu app\nStreamlit @ localhost:8501]
    DB[(SQLite)]
    APP --- DB
  end
  APP -->|optional, same LAN| TALLY[(Tally Prime\nHTTP :9000)]
```

The app binds to `localhost` only. Tally import is an **optional** outbound
connection to a user-specified host on the local network. There are no other
network dependencies at runtime.

## 9. Extensibility

- **New marketplace:** add `core/parsers/<name>.py` emitting `NormalizedLine`,
  register detection in `core/detect.py`, add fixtures + a reconcile test. No
  downstream change needed.
- **New validation:** add to `core/validate/` and surface in the Manage/Aggregate
  step.
- See [DEVELOPER.md](DEVELOPER.md) for the step-by-step.

## 10. Related documents
[Requirements](REQUIREMENTS.md) · [Developer guide](DEVELOPER.md) ·
[Build & release](BUILD.md) · [Security](SECURITY.md) ·
[Operational workflow](WORKFLOW.md) · [Licensing](LICENSING.md) ·
[User guide](USER_GUIDE.md)
