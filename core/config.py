"""Company / Customize-Master configuration (§1.1, §1.6).

A company is a **config record, never a hardcoded constant** — one per GSTIN.
Home state is derived from the GSTIN, not stored. All master names are
configurable knobs (the reference tool's "Customize Master" tab) with the
verified defaults baked in.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Optional

from core.geo import home_state_from_gstin


@dataclass(frozen=True, slots=True)
class PartyLedgers:
    amazon: str = "Online Sale To Amazon"
    meesho: str = "Online Sale To Meesho"
    flipkart: str = "Online Sale To Flipkart"


@dataclass(frozen=True, slots=True)
class VoucherTypes:
    sales: str = "eCom Sales"
    ret: str = "eCom Return"
    credit_note: str = "eCom Credit Note"
    debit_note: str = "eCom Debit Note"


@dataclass(frozen=True, slots=True)
class SalesLedgers:
    local: str = "Sales GST Local"
    interstate: str = "Sales GST Interstate"
    state_wise: bool = False  # off = single ledger pair (Mayank's current setting)


@dataclass(frozen=True, slots=True)
class TaxLedgers:
    cgst: str = "CGST"
    sgst: str = "SGST"
    igst: str = "IGST"
    cess: str = "CESS"
    add_gst_rate: bool = False  # on = rate-suffixed ledgers e.g. "IGST 18%"


# Stock-name strategy (§1.6 radio). Mayank's current choice = SKU Code.
StockNameStrategy = str  # "product" | "sku" | "hsn" | "custom"


@dataclass(frozen=True, slots=True)
class Company:
    """One Tally company == one GSTIN (blank GSTIN = accept all GSTINs)."""

    company_id: str            # stable internal key (slug)
    tally_name: str            # MUST match SVCURRENTCOMPANY byte-for-byte
    gstin: str                 # "" = blank = all GSTINs
    party: PartyLedgers = field(default_factory=PartyLedgers)
    voucher_types: VoucherTypes = field(default_factory=VoucherTypes)
    sales_ledgers: SalesLedgers = field(default_factory=SalesLedgers)
    tax_ledgers: TaxLedgers = field(default_factory=TaxLedgers)
    stock_name_strategy: StockNameStrategy = "hsn"   # <Platform>_Product_<HSN>_<rate>
    merge_other_with_taxable: bool = True   # shipping folded into taxable
    roundoff_ledger: str = "roundoff"
    cashback_ledger_prefix: str = "Cashback"  # -> "Cashback @5%" / "Cashback @18%"
    unit_name: str = "Nos"
    unit_uqc: str = "NOS-NUMBERS"
    # date policy (§6.4). Default: manifest/supply date for sales,
    # cancel_return_date for returns, and pull any back-dated (previous-month)
    # voucher onto day-1 of the filing month (report_month) so it lands in this
    # month's GST return.
    voucher_date_policy: str = "report_month"        # or "order_date"
    return_date_policy: str = "cancel_return_date"   # or "order_date"
    # Aggregated mode only: an inter-state aggregated voucher whose invoice value
    # exceeds this is split into sub-vouchers below it, so Tally files them under
    # B2C Small (Table 7), not B2C Large (Table 5). The B2CL limit is Rs 1,00,000
    # (reduced from Rs 2,50,000). "0" disables the cap. Intra-state is never B2CL.
    b2cl_threshold: str = "100000"
    # HSN reporting length the business files at: "6" (turnover >= Rs 5cr) or "4"
    # (< Rs 5cr). Reports that mix lengths are normalised to this — 6-digit codes
    # truncated to 4 when "4"; 4-digit codes mapped up to 6 (by the user) when "6".
    hsn_digits: str = "6"

    @property
    def home_state(self) -> str:
        if not self.gstin:
            # blank-GSTIN company has no single home state; POS split resolved
            # per-row from the row's own Seller GSTIN at build time.
            return ""
        return home_state_from_gstin(self.gstin)

    def cashback_ledger(self, rate_pct, hsn: str = "") -> str:
        # One ledger per (HSN, rate) so the master fully defines rate + HSN and
        # the voucher can use "As per Masters/Company" (no transaction override,
        # which Tally flags as "GST Rate/HSN Details overridden"). A single rate
        # can span multiple HSNs (e.g. Flipkart 5% -> 570310 & 630419), so HSN
        # must be part of the ledger identity.
        r = int(rate_pct) if float(rate_pct) == int(rate_pct) else rate_pct
        base = f"{self.cashback_ledger_prefix} @{r}%"
        return f"{base} {hsn}" if hsn else base


# ---- Default registry (seeded; editable via the Tally Company tab) -----------

DEFAULT_COMPANIES: dict[str, Company] = {
    "jain_delhi": Company(
        company_id="jain_delhi",
        tally_name="Jain Enterprises",
        gstin="07AZYPK0127D1ZE",
    ),
    "jain_wb": Company(
        company_id="jain_wb",
        tally_name="Jain Enterprises (WB)",   # §11 #8 — confirm exact name
        gstin="19AZYPK0127D1Z9",
    ),
}


def resolve_company(gstin: str, registry: Optional[dict[str, Company]] = None) -> Optional[Company]:
    """Find the company whose GSTIN matches (or a blank-GSTIN catch-all)."""
    reg = registry or DEFAULT_COMPANIES
    for c in reg.values():
        if c.gstin == gstin:
            return c
    for c in reg.values():
        if c.gstin == "":
            return c
    return None
