# ecomSetu — Monthly Operational Workflow

> Audience: the accountant/operator running the monthly GST close.
> This is the business process; for click-level help see [USER_GUIDE.md](USER_GUIDE.md).

## The monthly cycle

```mermaid
flowchart TD
  S([Start of filing month]) --> D[1 · Download reports\nfrom each marketplace]
  D --> I[2 · Import into ecomSetu]
  I --> M[3 · Manage: fix HSN, confirm new items]
  M --> A[4 · Aggregate + Reconcile\nvs marketplace GSTR-1]
  A --> Q{Reconciles &\nhealth checks green?}
  Q -- No --> M
  Q -- Yes --> G[5 · Generate XML / Import to Tally]
  G --> V[6 · Verify in Tally, file GSTR-1]
  V --> E([Done])
```

## Step-by-step

1. **Download the source reports** (the app shows the exact menu paths under
   *"Where do I download these reports?"* on the Import and Aggregate steps):
   - Amazon **MTR B2C** (CSV) for import; **GST Ready-to-File** (XLSX) for reconcile.
   - Meesho **GST Report** → `tcs_sales` + `tcs_sales_return` (XLSX).
   - Flipkart **Sales Report** (import) and **GSTR Return Report** (reconcile).

2. **Import Data** — pick the company (sidebar) and month, upload each report.
   File type is auto-detected by columns; the seller GSTIN is checked against the
   company. Click **Process**.

3. **Manage Data** — resolve any **HSN** issues first (wrong length is a hard
   gate; multi-rate HSNs you accept once), then **confirm new/changed items** so
   they're remembered for future months.

4. **Aggregate + Reconcile** — build the state-wise vouchers, upload each
   marketplace's GSTR-1 report, and review:
   - **Health checks** (balances, GST mode, dates within the period) — all green.
   - **Reconciliation** — our `(platform, state, rate)` totals vs the report,
     within tolerance. Investigate any discrepancy before proceeding.

5. **Generate / Import:**
   - **Offline:** download the Tally import XML and load it in Tally.
   - **Connected:** the app creates only the missing masters and imports directly,
     skipping anything already booked for that month (idempotent).

6. **Verify & file** — confirm the vouchers in Tally, then file GSTR-1. Keep a
   Tally backup before any destructive "clear a month" action.

## Roles & controls
- **Preparer** runs steps 1–5; **reviewer** (CA/accountant) confirms
  reconciliation and health checks before filing.
- The **export log** and **session logs** provide the audit trail (who generated
  what, when, and the parse/build/import details).

## Recovery
- **Re-run a month:** re-uploading is safe (idempotent). To recompute from
  scratch, use *History → delete a month*.
- **Wrong file uploaded:** it's flagged and skipped, not crashed — remove and
  re-upload the correct one.
