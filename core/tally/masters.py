"""Master emission (§1.4, §5.2) — ledgers, unit, and effective-dated stock items.

Stock items are deduped by tally_stock_name (Amazon & Flipkart may produce the
same name; the reference keeps one STOCKITEM per name). Each validity window
from the item master becomes one GSTDETAILS.LIST + HSNDETAILS.LIST with its own
APPLICABLEFROM, so Tally applies the correct rate by transaction date.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from datetime import date
from typing import Iterable, Optional

from core.config import Company
from core.tally.xml_writer import esc, amt, NA, ANY, APPLICABLE
from core.transform.voucher_builder import Voucher

BASE_APPLICABLE = "20230401"   # default window start when master has no history


@dataclass(frozen=True)
class Window:
    hsn: str
    rate: Decimal
    applicable_from: str        # YYYYMMDD


# ---- ledgers ----------------------------------------------------------------

def ledger_xml(name: str, parent: str, gst_applicable: bool = False, affects_stock: bool = False) -> str:
    lines = [f'    <LEDGER NAME="{esc(name)}" RESERVEDNAME="">',
             f"     <PARENT>{esc(parent)}</PARENT>"]
    if gst_applicable:
        lines.append(f"     <GSTAPPLICABLE>{APPLICABLE}</GSTAPPLICABLE>")
        lines.append("     <GSTTYPEOFSUPPLY>Goods</GSTTYPEOFSUPPLY>")
    if affects_stock:
        lines.append("     <AFFECTSSTOCK>Yes</AFFECTSSTOCK>")
    lines.append("     <LANGUAGENAME.LIST><NAME.LIST TYPE=\"String\">"
                 f"<NAME>{esc(name)}</NAME></NAME.LIST><LANGUAGEID> 1033</LANGUAGEID></LANGUAGENAME.LIST>")
    lines.append("    </LEDGER>")
    return "\n".join(lines)


def cashback_ledger_xml(name: str, rate: Decimal, hsn: str) -> str:
    """A `Cashback @X%` ledger with its GST rate + HSN defined in the master, so
    Tally can verify the tax (otherwise: "Tax amount does not match the value
    calculated as per the set tax rate") and doesn't show HSN as Not Applicable."""
    w = Window(hsn or "", rate, BASE_APPLICABLE)
    parts = [
        f'    <LEDGER NAME="{esc(name)}" RESERVEDNAME="">',
        "     <PARENT>Indirect Expenses</PARENT>",
        f"     <GSTAPPLICABLE>{APPLICABLE}</GSTAPPLICABLE>",
        "     <GSTTYPEOFSUPPLY>Goods</GSTTYPEOFSUPPLY>",
        _gstdetails(w),
    ]
    if hsn:
        parts.append(_hsndetails(w))
    parts.append('     <LANGUAGENAME.LIST><NAME.LIST TYPE="String">'
                 f"<NAME>{esc(name)}</NAME></NAME.LIST><LANGUAGEID> 1033</LANGUAGEID></LANGUAGENAME.LIST>")
    parts.append("    </LEDGER>")
    return "\n".join(parts)


def unit_xml(company: Company) -> str:
    return f"""    <UNIT NAME="{esc(company.unit_name)}" RESERVEDNAME="">
     <NAME>{esc(company.unit_name)}</NAME>
     <GSTREPUOM>{esc(company.unit_uqc)}</GSTREPUOM>
     <ISSIMPLEUNIT>Yes</ISSIMPLEUNIT>
     <REPORTINGUQCDETAILS.LIST>
      <APPLICABLEFROM>{BASE_APPLICABLE}</APPLICABLEFROM>
      <REPORTINGUQCNAME>{esc(company.unit_uqc)}</REPORTINGUQCNAME>
     </REPORTINGUQCDETAILS.LIST>
    </UNIT>"""


# ---- stock item -------------------------------------------------------------

def _gstdetails(w: Window) -> str:
    half = amt(w.rate / 2)
    full = amt(w.rate)
    return f"""     <GSTDETAILS.LIST>
      <APPLICABLEFROM>{w.applicable_from}</APPLICABLEFROM>
      <TAXABILITY>Taxable</TAXABILITY>
      <SRCOFGSTDETAILS>Specify Details Here</SRCOFGSTDETAILS>
      <STATEWISEDETAILS.LIST>
       <STATENAME>{ANY}</STATENAME>
       <RATEDETAILS.LIST><GSTRATEDUTYHEAD>CGST</GSTRATEDUTYHEAD><GSTRATEVALUATIONTYPE>Based on Value</GSTRATEVALUATIONTYPE><GSTRATE> {half}</GSTRATE></RATEDETAILS.LIST>
       <RATEDETAILS.LIST><GSTRATEDUTYHEAD>SGST/UTGST</GSTRATEDUTYHEAD><GSTRATEVALUATIONTYPE>Based on Value</GSTRATEVALUATIONTYPE><GSTRATE> {half}</GSTRATE></RATEDETAILS.LIST>
       <RATEDETAILS.LIST><GSTRATEDUTYHEAD>IGST</GSTRATEDUTYHEAD><GSTRATEVALUATIONTYPE>Based on Value</GSTRATEVALUATIONTYPE><GSTRATE> {full}</GSTRATE></RATEDETAILS.LIST>
       <RATEDETAILS.LIST><GSTRATEDUTYHEAD>Cess</GSTRATEDUTYHEAD><GSTRATEVALUATIONTYPE>{NA}</GSTRATEVALUATIONTYPE></RATEDETAILS.LIST>
      </STATEWISEDETAILS.LIST>
     </GSTDETAILS.LIST>"""


def _hsndetails(w: Window) -> str:
    return f"""     <HSNDETAILS.LIST>
      <APPLICABLEFROM>{w.applicable_from}</APPLICABLEFROM>
      <HSNCODE>{esc(w.hsn)}</HSNCODE>
      <SRCOFHSNDETAILS>Specify Details Here</SRCOFHSNDETAILS>
     </HSNDETAILS.LIST>"""


def stockitem_xml(name: str, windows: list[Window], company: Company) -> str:
    gst = "\n".join(_gstdetails(w) for w in windows)
    hsn = "\n".join(_hsndetails(w) for w in windows)
    return f"""    <STOCKITEM NAME="{esc(name)}" RESERVEDNAME="">
     <PARENT/>
     <GSTAPPLICABLE>{APPLICABLE}</GSTAPPLICABLE>
     <GSTTYPEOFSUPPLY>Goods</GSTTYPEOFSUPPLY>
     <BASEUNITS>{esc(company.unit_name)}</BASEUNITS>
     <COSTINGMETHOD>Avg. Cost</COSTINGMETHOD>
     <VALUATIONMETHOD>Avg. Price</VALUATIONMETHOD>
{gst}
{hsn}
     <LANGUAGENAME.LIST><NAME.LIST TYPE="String"><NAME>{esc(name)}</NAME></NAME.LIST><LANGUAGEID> 1033</LANGUAGEID></LANGUAGENAME.LIST>
    </STOCKITEM>"""


# ---- collection from a voucher batch ---------------------------------------

# ---- voucher types ----------------------------------------------------------

def _voucher_type_parents(company: Company) -> list[tuple[str, str]]:
    """Each configured voucher-type name -> the built-in Tally class it derives
    from. A sales return and a cashback credit are both Credit Note class; the
    cashback debit is Debit Note class."""
    vt = company.voucher_types
    return [
        (vt.sales, "Sales"),
        (vt.ret, "Credit Note"),
        (vt.credit_note, "Credit Note"),
        (vt.debit_note, "Debit Note"),
    ]


def vouchertype_xml(name: str, parent: str, numbering: str = "Manual") -> str:
    """A VOUCHERTYPE master. Numbering is Manual so Tally honours the
    VOUCHERNUMBER we assign (Automatic would renumber and could collide)."""
    return "\n".join([
        f'    <VOUCHERTYPE NAME="{esc(name)}" ACTION="Create">',
        f"     <PARENT>{esc(parent)}</PARENT>",
        f"     <NUMBERINGMETHOD>{esc(numbering)}</NUMBERINGMETHOD>",
        "     <ISACTIVE>Yes</ISACTIVE>",
        '     <LANGUAGENAME.LIST><NAME.LIST TYPE="String">'
        f"<NAME>{esc(name)}</NAME></NAME.LIST><LANGUAGEID> 1033</LANGUAGEID></LANGUAGENAME.LIST>",
        "    </VOUCHERTYPE>",
    ])


def collect_voucher_types(company: Company, existing: Optional[set] = None) -> str:
    """TALLYMESSAGE-wrapped VOUCHERTYPE masters for the company's types. Names in
    ``existing`` (already present in Tally, e.g. from the connector) are skipped —
    the 'create only missing' path. Returns '' when there is nothing to create."""
    existing = existing or set()
    seen: set = set()
    blocks: list[str] = []
    for name, parent in _voucher_type_parents(company):
        if name in seen or name in existing:
            continue
        seen.add(name)
        blocks.append(vouchertype_xml(name, parent))
    if not blocks:
        return ""
    return "\n".join(['   <TALLYMESSAGE xmlns:UDF="TallyUDF">', *blocks,
                      "   </TALLYMESSAGE>"])


def collect_masters(
    vouchers: Iterable[Voucher],
    company: Company,
    windows_by_name: Optional[dict[str, list[Window]]] = None,
    existing_ledgers: Optional[set] = None,
    existing_stock: Optional[set] = None,
    existing_units: Optional[set] = None,
) -> str:
    """Build the masters block for the batch.

    ``windows_by_name`` supplies effective-dated windows from the item master;
    when absent, a single window per stock name is synthesised from the vouchers
    (HSN+rate of first occurrence, effective from BASE_APPLICABLE).

    ``existing_*`` (case-insensitive name sets, e.g. fetched from a connected
    Tally) suppress masters that already exist, so a direct import creates only
    what's missing.
    """
    ex_led = {n.lower() for n in (existing_ledgers or set())}
    ex_stk = {n.lower() for n in (existing_stock or set())}
    ex_unit = {n.lower() for n in (existing_units or set())}
    vouchers = list(vouchers)
    ledgers: dict[str, str] = {}       # name -> xml (dedup)
    stock_names: dict[str, Window] = {}   # first-seen window per name
    cashback_ledgers: dict[str, tuple] = {}   # name -> (rate, hsn)
    uses_flipkart = False

    def add_ledger(name, parent, **kw):
        if name not in ledgers:
            ledgers[name] = ledger_xml(name, parent, **kw)

    for v in vouchers:
        add_ledger(v.party_ledger, "Sundry Debtors")
        if v.channel == "flipkart":
            uses_flipkart = True
        for ln in v.inventory_lines:
            add_ledger(ln.sales_ledger, "Sales Accounts", gst_applicable=True, affects_stock=True)
            if ln.stock_name not in stock_names:
                stock_names[ln.stock_name] = Window(ln.hsn, ln.rate, BASE_APPLICABLE)
        for cl in v.cashback_lines:
            # prefer an entry that carries a resolved HSN
            if cl.ledger not in cashback_ledgers or (cl.hsn and not cashback_ledgers[cl.ledger][1]):
                cashback_ledgers[cl.ledger] = (cl.rate, cl.hsn)

    # tax ledgers
    add_ledger(company.tax_ledgers.cgst, "Duties & Taxes")
    add_ledger(company.tax_ledgers.sgst, "Duties & Taxes")
    add_ledger(company.tax_ledgers.igst, "Duties & Taxes")
    for cb in sorted(cashback_ledgers):
        rate, hsn = cashback_ledgers[cb]
        if cb not in ledgers:
            ledgers[cb] = cashback_ledger_xml(cb, rate, hsn)
    if uses_flipkart:
        add_ledger(company.roundoff_ledger, "Indirect Expenses")

    parts: list[str] = ["   <TALLYMESSAGE xmlns:UDF=\"TallyUDF\">"]
    parts.extend(xml for name, xml in ledgers.items() if name.lower() not in ex_led)
    if company.unit_name.lower() not in ex_unit:
        parts.append(unit_xml(company))
    for name in sorted(stock_names):
        if name.lower() in ex_stk:
            continue
        wins = (windows_by_name or {}).get(name) or [stock_names[name]]
        parts.append(stockitem_xml(name, wins, company))
    parts.append("   </TALLYMESSAGE>")
    return "\n".join(parts)
