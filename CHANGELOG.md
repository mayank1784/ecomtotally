# Changelog

All notable changes to ecomSetu are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]
- _Nothing yet._

## [1.0.0] — 2026-07-22

First distributable release.

### Added
- **Report parsing** for Amazon MTR B2C, Meesho TCS (Sales/Returns) and Flipkart
  (Sales + Cash Back) into a normalized line model, with column-based file
  detection and seller-GSTIN extraction.
- **Item master** (effective-dated) with new/changed HSN & rate detection.
- **Per-invoice voucher builder** and **aggregated state-wise** builder (HSN
  netting, per-state credit notes, B2C-Large split), with GST mode split and
  per-slab tax recomputation matching Tally.
- **Idempotent** voucher numbering with return back-mapping; deterministic
  REMOTEID and export log.
- **Tally integration:** streaming XML export, master creation, one-click HTTP
  import with already-booked skipping, and LAN discovery.
- **Reconciliation** of aggregated totals against marketplace GSTR-1 reports,
  plus voucher invariant + date-window health checks.
- **HSN data-quality** tools (4/6-digit filing choice, one-rate-per-HSN,
  session-only corrections) with a hard gate on wrong length.
- **Step-wizard UI** (nav bar + Next buttons), reconciliation folded into the
  Aggregate step, inline "where to download reports" guidance.
- **Offline licensing:** signed, perpetual, device-bound keys (machine & floating
  editions) using a vendored pure-Python Ed25519; activation gate + sidebar badge;
  vendor key/license generator tools.
- **Packaging:** app icons (`.ico`/`.icns`/favicons); native app-window launcher;
  Windows launcher + PyInstaller `.exe` + Inno Setup installer; macOS `.command`
  launcher + PyInstaller `.app`.
- **Documentation set** (architecture, developer, build, security, workflow,
  requirements, user guide, licensing) and rotating, auto-pruned logs.

### Notes
- 106 automated tests; core reconciled against a golden Tally export.
