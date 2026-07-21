"""Tally Prime 7 import-XML writer (§7).

Streaming, incremental writer (never builds the whole tree in memory — the June
file is ~432 MB). Reproduces the reference voucher boilerplate so Tally imports
ours identically. Emits control-character entities (``&#4;``) literally.

Sign convention (verified vs golden):
  ISDEEMEDPOSITIVE = "Yes" when the line AMOUNT < 0 (debit side), else "No".
  Sales:  party AMOUNT = -total (Yes); inventory/tax = + (No).
  Return: party AMOUNT = +total (No);  inventory/tax = - (Yes). qty stays positive.
"""

from __future__ import annotations

from decimal import Decimal
from datetime import date
from typing import Iterable, TextIO

from core.transform.voucher_builder import Voucher, InventoryLine, CashbackLine
from core.config import Company

NA = "&#4; Not Applicable"
ANY = "&#4; Any"
APPLICABLE = "&#4; Applicable"


def esc(s) -> str:
    if s is None:
        return ""
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def ymd(d: date) -> str:
    return d.strftime("%Y%m%d")


def amt(d: Decimal) -> str:
    """Match the golden number style: strip trailing zeros, no sci-notation."""
    d = Decimal(d)
    if d == 0:
        d = Decimal("0")  # avoid -0
    s = format(d.normalize(), "f")
    return s if s != "-0" else "0"


def qty_str(q: Decimal) -> str:
    q = abs(Decimal(q))
    n = int(q) if q == q.to_integral_value() else q
    return f" {n} Nos"


def dpos(amount: Decimal) -> str:
    return "Yes" if Decimal(amount) < 0 else "No"


# ---- tax rate helpers -------------------------------------------------------

def _rate_details(rate: Decimal) -> str:
    """RATEDETAILS.LIST block used inside inventory & cashback lines."""
    half = amt(Decimal(rate) / 2)
    full = amt(Decimal(rate))
    return f"""       <RATEDETAILS.LIST>
        <GSTRATEDUTYHEAD>CGST</GSTRATEDUTYHEAD>
        <GSTRATEVALUATIONTYPE>Based on Value</GSTRATEVALUATIONTYPE>
        <GSTRATE> {half}</GSTRATE>
       </RATEDETAILS.LIST>
       <RATEDETAILS.LIST>
        <GSTRATEDUTYHEAD>SGST/UTGST</GSTRATEDUTYHEAD>
        <GSTRATEVALUATIONTYPE>Based on Value</GSTRATEVALUATIONTYPE>
        <GSTRATE> {half}</GSTRATE>
       </RATEDETAILS.LIST>
       <RATEDETAILS.LIST>
        <GSTRATEDUTYHEAD>IGST</GSTRATEDUTYHEAD>
        <GSTRATEVALUATIONTYPE>Based on Value</GSTRATEVALUATIONTYPE>
        <GSTRATE> {full}</GSTRATE>
       </RATEDETAILS.LIST>
       <RATEDETAILS.LIST>
        <GSTRATEDUTYHEAD>Cess</GSTRATEDUTYHEAD>
        <GSTRATEVALUATIONTYPE>{NA}</GSTRATEVALUATIONTYPE>
       </RATEDETAILS.LIST>
       <RATEDETAILS.LIST>
        <GSTRATEDUTYHEAD>State Cess</GSTRATEDUTYHEAD>
        <GSTRATEVALUATIONTYPE>Based on Value</GSTRATEVALUATIONTYPE>
       </RATEDETAILS.LIST>"""


# ---- ledger blocks ----------------------------------------------------------

def _party_ledger_block(v: Voucher) -> str:
    a = amt(v.party_amount)
    return f"""      <LEDGERENTRIES.LIST>
       <LEDGERNAME>{esc(v.party_ledger)}</LEDGERNAME>
       <ISDEEMEDPOSITIVE>{dpos(v.party_amount)}</ISDEEMEDPOSITIVE>
       <ISPARTYLEDGER>Yes</ISPARTYLEDGER>
       <AMOUNT>{a}</AMOUNT>
       <BILLALLOCATIONS.LIST>
        <NAME>{esc(v.order_ref or v.vch_number)}</NAME>
        <BILLTYPE>New Ref</BILLTYPE>
        <TDSDEDUCTEEISSPECIALRATE>No</TDSDEDUCTEEISSPECIALRATE>
        <AMOUNT>{a}</AMOUNT>
       </BILLALLOCATIONS.LIST>
      </LEDGERENTRIES.LIST>"""


def _inventory_block(v: Voucher, ln: InventoryLine) -> str:
    a = amt(ln.taxable)
    q = qty_str(ln.qty)
    return f"""      <ALLINVENTORYENTRIES.LIST>
       <STOCKITEMNAME>{esc(ln.stock_name)}</STOCKITEMNAME>
       <GSTOVRDNTAXABILITY>Taxable</GSTOVRDNTAXABILITY>
       <GSTSOURCETYPE>Stock Item</GSTSOURCETYPE>
       <GSTITEMSOURCE>{esc(ln.stock_name)}</GSTITEMSOURCE>
       <HSNSOURCETYPE>Stock Item</HSNSOURCETYPE>
       <HSNITEMSOURCE>{esc(ln.stock_name)}</HSNITEMSOURCE>
       <GSTOVRDNTYPEOFSUPPLY>Goods</GSTOVRDNTYPEOFSUPPLY>
       <GSTRATEINFERAPPLICABILITY>As per Masters/Company</GSTRATEINFERAPPLICABILITY>
       <GSTHSNNAME>{esc(ln.hsn)}</GSTHSNNAME>
       <GSTHSNINFERAPPLICABILITY>As per Masters/Company</GSTHSNINFERAPPLICABILITY>
       <ISDEEMEDPOSITIVE>{dpos(ln.taxable)}</ISDEEMEDPOSITIVE>
       <RATE>{amt(ln.unit_rate)}/Nos</RATE>
       <AMOUNT>{a}</AMOUNT>
       <ACTUALQTY>{q}</ACTUALQTY>
       <BILLEDQTY>{q}</BILLEDQTY>
       <BATCHALLOCATIONS.LIST>
        <GODOWNNAME>Main Location</GODOWNNAME>
        <BATCHNAME>Primary Batch</BATCHNAME>
        <INDENTNO>{NA}</INDENTNO>
        <ORDERNO>{NA}</ORDERNO>
        <TRACKINGNUMBER>{NA}</TRACKINGNUMBER>
        <AMOUNT>{a}</AMOUNT>
        <ACTUALQTY>{q}</ACTUALQTY>
        <BILLEDQTY>{q}</BILLEDQTY>
       </BATCHALLOCATIONS.LIST>
       <ACCOUNTINGALLOCATIONS.LIST>
        <LEDGERNAME>{esc(ln.sales_ledger)}</LEDGERNAME>
        <ISDEEMEDPOSITIVE>{dpos(ln.taxable)}</ISDEEMEDPOSITIVE>
        <ISPARTYLEDGER>No</ISPARTYLEDGER>
        <AMOUNT>{a}</AMOUNT>
       </ACCOUNTINGALLOCATIONS.LIST>
{_rate_details(ln.rate)}
      </ALLINVENTORYENTRIES.LIST>"""


def _cashback_block(ln: CashbackLine) -> str:
    a = amt(ln.taxable)
    return f"""      <LEDGERENTRIES.LIST>
       <LEDGERNAME>{esc(ln.ledger)}</LEDGERNAME>
       <GSTOVRDNTAXABILITY>Taxable</GSTOVRDNTAXABILITY>
       <GSTSOURCETYPE>Ledger</GSTSOURCETYPE>
       <HSNSOURCETYPE>Ledger</HSNSOURCETYPE>
       <GSTOVRDNTYPEOFSUPPLY>Goods</GSTOVRDNTYPEOFSUPPLY>
       <GSTRATEINFERAPPLICABILITY>As per Masters/Company</GSTRATEINFERAPPLICABILITY>
       <GSTHSNNAME>{esc(ln.hsn)}</GSTHSNNAME>
       <GSTHSNINFERAPPLICABILITY>As per Masters/Company</GSTHSNINFERAPPLICABILITY>
       <ISDEEMEDPOSITIVE>{dpos(ln.taxable)}</ISDEEMEDPOSITIVE>
       <ISPARTYLEDGER>No</ISPARTYLEDGER>
       <AMOUNT>{a}</AMOUNT>
       <VATEXPAMOUNT>{a}</VATEXPAMOUNT>
{_rate_details(ln.rate)}
      </LEDGERENTRIES.LIST>"""


def _tax_ledger_block(name: str, amount: Decimal) -> str:
    a = amt(amount)
    return f"""      <LEDGERENTRIES.LIST>
       <APPROPRIATEFOR>{NA}</APPROPRIATEFOR>
       <LEDGERNAME>{esc(name)}</LEDGERNAME>
       <ISDEEMEDPOSITIVE>{dpos(amount)}</ISDEEMEDPOSITIVE>
       <ISPARTYLEDGER>No</ISPARTYLEDGER>
       <AMOUNT>{a}</AMOUNT>
       <VATEXPAMOUNT>{a}</VATEXPAMOUNT>
      </LEDGERENTRIES.LIST>"""


def _roundoff_block(company: Company, amount: Decimal) -> str:
    a = amt(amount)
    return f"""      <LEDGERENTRIES.LIST>
       <LEDGERNAME>{esc(company.roundoff_ledger)}</LEDGERNAME>
       <ISDEEMEDPOSITIVE>{dpos(amount)}</ISDEEMEDPOSITIVE>
       <ISPARTYLEDGER>No</ISPARTYLEDGER>
       <AMOUNT>{a}</AMOUNT>
      </LEDGERENTRIES.LIST>"""


# ---- voucher ----------------------------------------------------------------

def tally_remote_id(gstin: str, vch_type: str, vch_number: str) -> str:
    """Deterministic REMOTEID stamped on every voucher we import. Tally's XML
    gateway can only alter/delete a voucher matched by a REMOTEID it recorded at
    creation (a voucher's auto GUID is NOT matchable), so this is what makes
    re-import idempotent and 'clear a month' able to delete our own vouchers.
    Stable across runs: same (company, type, number) -> same id."""
    return f"ecomSetu|{gstin}|{vch_type}|{vch_number}"


def voucher_xml(v: Voucher, company: Company) -> str:
    is_note = v.vch_type in ("eCom Debit Note", "eCom Credit Note")
    entry_mode = "Accounting Invoice" if is_note else "Item Invoice"
    reg_state = company.cmp_state if False else v.cmp_state
    rid = esc(tally_remote_id(v.cmp_gstin, v.vch_type, v.vch_number))
    parts: list[str] = []
    parts.append(
        f'      <VOUCHER REMOTEID="{rid}" VCHKEY="" VCHTYPE="{esc(v.vch_type)}" ACTION="Create" OBJVIEW="Invoice Voucher View">'
    )
    parts.append(f"       <DATE>{ymd(v.date)}</DATE>")
    parts.append(f"       <VCHSTATUSDATE>{ymd(v.date)}</VCHSTATUSDATE>")
    parts.append(f"       <EFFECTIVEDATE>{ymd(v.date)}</EFFECTIVEDATE>")
    is_sale = (v.vch_type == company.voucher_types.sales)
    # A net-negative eCom Sales (Meesho net-adjustment order) reads as a credit in
    # GSTR-1, so Tally also demands the original-sale nature on it — otherwise it
    # lands in "Nature of Original Sales is not specified".
    negative_sale = is_sale and v.taxable < 0
    if not is_sale:
        # Every credit/debit note (returns + cashback) needs the original-sale
        # context or Tally rejects with "nature of original sale is not specified".
        parts.append(f"       <REFERENCEDATE>{ymd(v.date)}</REFERENCEDATE>")
        nature = "01-Sales Return" if v.vch_type == "eCom Return" else "04-Correction in Invoice"
        parts.append(f"       <GSTNATUREOFRETURN>{nature}</GSTNATUREOFRETURN>")
        parts.append("       <URDORIGINALSALEVALUE>B2C (Small)</URDORIGINALSALEVALUE>")
        if v.orig_ref:
            parts.append(f"       <REFERENCE>{esc(v.orig_ref)}</REFERENCE>")
    elif negative_sale:
        parts.append("       <URDORIGINALSALEVALUE>B2C (Small)</URDORIGINALSALEVALUE>")
    parts.append("       <GSTREGISTRATIONTYPE>Unregistered/Consumer</GSTREGISTRATIONTYPE>")
    parts.append(f"       <STATENAME>{esc(v.place_of_supply)}</STATENAME>")
    parts.append("       <COUNTRYOFRESIDENCE>India</COUNTRYOFRESIDENCE>")
    parts.append(f"       <PLACEOFSUPPLY>{esc(v.place_of_supply)}</PLACEOFSUPPLY>")
    parts.append(f"       <PARTYNAME>{esc(v.party_ledger)}</PARTYNAME>")
    parts.append(
        f'       <GSTREGISTRATION TAXTYPE="GST" TAXREGISTRATION="{esc(v.cmp_gstin)}">{esc(v.cmp_state)} Registration</GSTREGISTRATION>'
    )
    parts.append(f"       <CMPGSTIN>{esc(v.cmp_gstin)}</CMPGSTIN>")
    parts.append(f"       <CMPGSTSTATE>{esc(v.cmp_state)}</CMPGSTSTATE>")
    parts.append(f"       <VOUCHERTYPENAME>{esc(v.vch_type)}</VOUCHERTYPENAME>")
    parts.append(f"       <PARTYLEDGERNAME>{esc(v.party_ledger)}</PARTYLEDGERNAME>")
    parts.append(f"       <VOUCHERNUMBER>{esc(v.vch_number)}</VOUCHERNUMBER>")
    parts.append(f"       <BASICBUYERNAME>{esc(v.party_ledger)}</BASICBUYERNAME>")
    parts.append(f"       <PARTYMAILINGNAME>{esc(v.party_ledger)}</PARTYMAILINGNAME>")
    # Consignee (ship-to) — POS state + country. Without these Tally can't fully
    # classify the B2C party and flags GSTR-1 uncertainties (verified against a
    # manually-resolved voucher).
    parts.append(f"       <CONSIGNEEMAILINGNAME>{esc(v.party_ledger)}</CONSIGNEEMAILINGNAME>")
    parts.append(f"       <CONSIGNEESTATENAME>{esc(v.place_of_supply)}</CONSIGNEESTATENAME>")
    parts.append("       <CONSIGNEECOUNTRYNAME>India</CONSIGNEECOUNTRYNAME>")
    parts.append(f"       <BASICBASEPARTYNAME>{esc(v.party_ledger)}</BASICBASEPARTYNAME>")
    parts.append("       <CMPGSTREGISTRATIONTYPE>Regular</CMPGSTREGISTRATIONTYPE>")
    parts.append("       <PERSISTEDVIEW>Invoice Voucher View</PERSISTEDVIEW>")
    parts.append(f"       <VCHENTRYMODE>{entry_mode}</VCHENTRYMODE>")
    parts.append("       <ISINVOICE>Yes</ISINVOICE>")

    # body
    parts.append(_party_ledger_block(v))
    for ln in v.inventory_lines:
        parts.append(_inventory_block(v, ln))
    for cl in v.cashback_lines:
        parts.append(_cashback_block(cl))
    # tax ledgers: aggregate by head
    if abs(v.cgst) > 0:
        parts.append(_tax_ledger_block(company.tax_ledgers.cgst, v.cgst))
    if abs(v.sgst) > 0:
        parts.append(_tax_ledger_block(company.tax_ledgers.sgst, v.sgst))
    if abs(v.igst) > 0:
        parts.append(_tax_ledger_block(company.tax_ledgers.igst, v.igst))
    if abs(v.roundoff) > 0:
        parts.append(_roundoff_block(company, v.roundoff))
    parts.append("      <GST.LIST><PURPOSETYPE>GST</PURPOSETYPE></GST.LIST>")
    parts.append("      </VOUCHER>")
    return "\n".join(parts)


# ---- envelope / streaming write ---------------------------------------------

def write_envelope(
    f: TextIO,
    company: Company,
    vouchers: Iterable[Voucher],
    masters_xml: str = "",
):
    f.write("<ENVELOPE>\n")
    f.write(" <HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER>\n")
    f.write(" <BODY><IMPORTDATA>\n")
    f.write("  <REQUESTDESC>\n   <REPORTNAME>Vouchers</REPORTNAME>\n")
    f.write(f"   <STATICVARIABLES><SVCURRENTCOMPANY>{esc(company.tally_name)}</SVCURRENTCOMPANY></STATICVARIABLES>\n")
    f.write("  </REQUESTDESC>\n  <REQUESTDATA>\n")
    if masters_xml:
        f.write(masters_xml)
        f.write("\n")
    for v in vouchers:
        f.write("   <TALLYMESSAGE xmlns:UDF=\"TallyUDF\">\n")
        f.write(voucher_xml(v, company))
        f.write("\n   </TALLYMESSAGE>\n")
    f.write("  </REQUESTDATA>\n </IMPORTDATA></BODY>\n</ENVELOPE>\n")
