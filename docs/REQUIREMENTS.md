# ecomSetu — Software Requirements Specification (SRS)

> Structured per **ISO/IEC/IEEE 29148:2018**. v1.0.

## 1. Introduction
### 1.1 Purpose
Specify the functional and non-functional requirements of ecomSetu, a local
desktop application that converts Indian marketplace reports into Tally Prime
GST vouchers.

### 1.2 Scope
In scope: parsing Amazon/Meesho/Flipkart reports; item-master management;
per-invoice and aggregated state-wise voucher generation; GST computation; Tally
XML export and one-click HTTP import; reconciliation against marketplace GSTR-1;
offline licensing. Out of scope: cloud sync, multi-user concurrency, direct GSTN
portal filing, marketplaces beyond the three named.

### 1.3 Definitions
GSTIN, HSN, POS (Place of Supply), B2C Small/Large, TCS, MTR, voucher, master,
REMOTEID — as used by Indian GST and Tally Prime.

## 2. Overall description
- **Product perspective:** standalone, offline-first, single-user desktop app
  (Streamlit UI + Python core), optionally integrating with a local Tally Prime.
- **Users:** SME accountants/operators and their reviewing CA.
- **Constraints:** Windows/macOS; Python 3.12 runtime (or bundled); Tally Prime
  with HTTP server for direct import; GST rules of the filing period.
- **Assumptions:** reports are the official marketplace exports; one Tally company
  per GSTIN.

## 3. Functional requirements

| ID | Requirement |
|----|-------------|
| FR-1 | Detect report type by columns and extract seller GSTINs; flag mismatches. |
| FR-2 | Parse each supported report into a normalized line model. |
| FR-3 | Maintain an effective-dated item master; detect new/changed HSN & rate. |
| FR-4 | Validate HSN length (4 or 6) and one-rate-per-HSN; hard-gate wrong length. |
| FR-5 | Build per-invoice vouchers (Sales/Return/Debit/Credit Note) with correct GST mode. |
| FR-6 | Build aggregated **(platform, state)** vouchers with HSN netting and B2C-Large split. |
| FR-7 | Compute tax as `round(taxable × rate)` per rate slab at the voucher level. |
| FR-8 | Assign idempotent voucher numbers; back-map returns to their original sale. |
| FR-9 | Export streaming Tally XML; create required masters. |
| FR-10 | Import directly into a running Tally over HTTP; skip already-booked vouchers. |
| FR-11 | Reconcile aggregated totals against marketplace GSTR-1 within tolerance. |
| FR-12 | Provide voucher invariant + date-window health checks. |
| FR-13 | Persist companies, item master, invoice-number map and export log. |
| FR-14 | Log every step; auto-prune logs; allow viewing/downloading. |
| FR-15 | Gate the app behind an offline, device-bound, perpetual license. |
| FR-16 | Support machine-bound (1 seat) and floating (N pre-bound seats) editions. |

## 4. Non-functional requirements (ISO/IEC 25010)

| ID | Attribute | Requirement |
|----|-----------|-------------|
| NFR-1 | Correctness | Reconcile to a golden reference; 100% of automated gates pass. |
| NFR-2 | Reliability | A malformed/unexpected file is skipped with a clear message, never crashing the run. |
| NFR-3 | Idempotency | Re-processing/re-importing a month produces no duplicates. |
| NFR-4 | Security/Privacy | No user data leaves the machine; signed offline licensing; private key never ships. |
| NFR-5 | Portability | Runs on Windows and macOS; ≤4 runtime dependencies in the core. |
| NFR-6 | Usability | Guided step wizard; inline report-download help; GST-critical hard gates. |
| NFR-7 | Performance | Handle a full month (tens of thousands of lines) via streaming output without exhausting memory. |
| NFR-8 | Maintainability | Layered modules; normalized model; ≥100 automated tests. |
| NFR-9 | Auditability | Timestamped logs and an export log for every generation/import. |

## 5. External interfaces
- **Inputs:** marketplace report files (CSV/XLSX); marketplace GSTR-1 reports.
- **Outputs:** Tally import XML; reconciliation CSV; logs.
- **Integrations:** Tally Prime HTTP gateway (port 9000).
- **Licensing:** `.lic` file issued by the vendor tool.

## 6. Verification
Each FR/NFR is traceable to tests in `tests/` and the validation harnesses in
`scripts/` (see [DEVELOPER.md](DEVELOPER.md) §5). Correctness is additionally
verified against a golden Tally export.
