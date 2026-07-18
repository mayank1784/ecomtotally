# Aggregate report templates (for reconciliation)

Each platform's aggregate report is a per-**(state, GST-rate)** taxable-value
summary, used to reconcile the app's aggregated vouchers. One file per platform;
the templates differ:

### Flipkart — `flipkart_aggregate_sample.csv`
Long format. Carries **both** GSTINs (rows are filtered to the active company).

| Column | Meaning |
|---|---|
| `GSTIN` | Seller GSTIN — used to filter to the active company |
| `Aggregate Taxable Value Rs.` | Net taxable value (sales − returns − cashback) |
| `IGST %` | GST rate as a whole number (5, 18) |
| `Delivered State (PoS)` | Place-of-supply state name |
| `Delivered State Code` | e.g. `IN-WB` (informational) |

### Amazon — `amazon_aggregate_sample.csv`
Long format. One company per file (no GSTIN column).

| Column | Meaning |
|---|---|
| `Place Of Supply` | `<code>-<state>`, e.g. `21-Odisha` |
| `Rate` | GST rate as a **fraction** (0.05, 0.18) |
| `Taxable Value` | Net taxable value |

### Meesho — `meesho_aggregate_sample.csv`
Wide format. One company per file. One taxable column per GST rate.

| Column | Meaning |
|---|---|
| `State` | State name (any casing) |
| `5`, `18`, … | Net taxable value at that GST rate (may be negative) |
| `Total` | Row total (ignored by the app) |

Values are matched to Re 1 per (state, rate); whole-month platform totals are
expected within 0.1%.
