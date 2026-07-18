"""Paths + expected golden figures for the June 2026 regression fixtures."""

from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "june2026"

AMAZON_CSV = str(DATA / "amazon_mtr_b2c.csv")
MEESHO_SALES = str(DATA / "meesho_tcs_sales.xlsx")
MEESHO_RETURNS = str(DATA / "meesho_tcs_sales_return.xlsx")
FLIPKART_XLSX = str(DATA / "flipkart.xlsx")

# Per-platform aggregate (state, rate) taxable-value reports for reconciliation.
AGG = DATA / "aggregate"
AMAZON_AGG = str(AGG / "amazon_aggregate.csv")
MEESHO_AGG = str(AGG / "meesho_aggregate.csv")
FLIPKART_AGG = str(AGG / "flipkart_aggregate.csv")

# The two registrations sharing PAN AZYPK0127D1Z.
GSTIN_DELHI = "07AZYPK0127D1ZE"
GSTIN_WB = "19AZYPK0127D1Z9"

# §1.6 "Manage Data" table — verified June figures for the Delhi company.
# (Type, invoice_count, sales_taxable, return_taxable, debit_note, credit_note)
EXPECTED = {
    "amazon": dict(sales=130938.73, returns=24568.08, dn=0.0, cn=0.0),
    "meesho": dict(sales=2386837.50, returns=481747.92, dn=0.0, cn=0.0),
    "flipkart": dict(sales=471628.71, returns=109284.23, dn=30297.83, cn=7489.68),
}
