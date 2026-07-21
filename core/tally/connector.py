"""Direct connection to a running Tally Prime instance over its HTTP-XML gateway.

Tally Prime, when set to act as a server (Gateway of Tally → F1 Help → Settings →
Connectivity → *TallyPrime acts as Server*, port 9000), accepts XML over HTTP on
that port. We use it to:

  * ``ping`` / ``list_open_companies`` — check reachability and which company is
    loaded (so we never import into the wrong books),
  * ``existing_voucher_types`` — feed Feature 2's "create only missing" path,
  * ``import_xml`` — POST the generated import envelope and read back Tally's
    created / altered / error counts.

The network call (`_post`) is isolated so the request builders and response
parsers are unit-testable without a live Tally (see tests/test_connector.py).
Nothing here runs at import time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from lxml import etree

DEFAULT_HOST = "localhost"
DEFAULT_PORT = 9000


# --------------------------------------------------------------------------
# transport
# --------------------------------------------------------------------------

def _post(host: str, port: int, xml: str, timeout: float = 60.0) -> str:
    """POST an XML request to Tally and return the response text. Raises
    urllib.error.URLError / socket.timeout on connection problems."""
    import urllib.request

    data = xml.encode("utf-8")
    req = urllib.request.Request(
        f"http://{host}:{port}",
        data=data,
        headers={"Content-Type": "text/xml; charset=utf-8", "Content-Length": str(len(data))},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def _tree(text: str):
    return etree.fromstring(text.encode("utf-8", "replace"),
                            etree.XMLParser(recover=True, huge_tree=True))


def _int(tree, tag: str) -> int:
    el = tree.find(f".//{tag}")
    if el is None or el.text is None:
        return 0
    try:
        return int(el.text.strip() or 0)
    except ValueError:
        return 0


# --------------------------------------------------------------------------
# request builders
# --------------------------------------------------------------------------

def _esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
             .replace('"', "&quot;"))


def _collection_request(collection_type: str, company: Optional[str] = None) -> str:
    """A generic 'export this master collection as XML' request.

    Masters (voucher types, ledgers, stock items…) are **per company**, so when a
    company is given we scope the export with SVCURRENTCOMPANY — otherwise Tally
    answers for whatever company is active in its UI, which may not be the one we
    are about to import into (verified live: it silently read the wrong books)."""
    scope = f"<SVCURRENTCOMPANY>{_esc(company)}</SVCURRENTCOMPANY>" if company else ""
    return (
        "<ENVELOPE>"
        "<HEADER><VERSION>1</VERSION><TALLYREQUEST>Export</TALLYREQUEST>"
        f"<TYPE>Collection</TYPE><ID>{collection_type}List</ID></HEADER>"
        "<BODY><DESC><STATICVARIABLES>"
        "<SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>"
        f"{scope}"
        "</STATICVARIABLES><TDL><TDLMESSAGE>"
        f'<COLLECTION NAME="{collection_type}List" ISMODIFY="No">'
        f"<TYPE>{collection_type}</TYPE><NATIVEMETHOD>NAME</NATIVEMETHOD>"
        "</COLLECTION></TDLMESSAGE></TDL></DESC></BODY></ENVELOPE>"
    )


def vouchers_request(company: Optional[str], from_date: str, to_date: str) -> str:
    """Export the voucher register for a date range (YYYYMMDD), fetching just the
    number + type so we can tell which vouchers are already in Tally."""
    scope = f"<SVCURRENTCOMPANY>{_esc(company)}</SVCURRENTCOMPANY>" if company else ""
    return (
        "<ENVELOPE>"
        "<HEADER><VERSION>1</VERSION><TALLYREQUEST>Export</TALLYREQUEST>"
        "<TYPE>Collection</TYPE><ID>VchList</ID></HEADER>"
        "<BODY><DESC><STATICVARIABLES>"
        "<SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>"
        f"{scope}<SVFROMDATE>{from_date}</SVFROMDATE><SVTODATE>{to_date}</SVTODATE>"
        "</STATICVARIABLES><TDL><TDLMESSAGE>"
        '<COLLECTION NAME="VchList" ISMODIFY="No"><TYPE>Voucher</TYPE>'
        "<FETCH>VOUCHERNUMBER, VOUCHERTYPENAME, DATE</FETCH>"
        "</COLLECTION></TDLMESSAGE></TDL></DESC></BODY></ENVELOPE>"
    )


def parse_vouchers(text: str) -> set[tuple[str, str]]:
    """{(voucher-type, voucher-number)} present in a voucher-register export."""
    tree = _tree(text)
    out: set[tuple[str, str]] = set()
    for v in tree.iter("VOUCHER"):
        num = (v.findtext("VOUCHERNUMBER") or "").strip()
        vt = (v.findtext("VOUCHERTYPENAME") or v.get("VCHTYPE") or "").strip()
        if num and vt:
            out.add((vt, num))
    return out


def vouchers_detail_request(company: Optional[str], from_date: str, to_date: str) -> str:
    """Like vouchers_request but also fetches MASTERID — the key needed to delete."""
    scope = f"<SVCURRENTCOMPANY>{_esc(company)}</SVCURRENTCOMPANY>" if company else ""
    return (
        "<ENVELOPE>"
        "<HEADER><VERSION>1</VERSION><TALLYREQUEST>Export</TALLYREQUEST>"
        "<TYPE>Collection</TYPE><ID>VchDet</ID></HEADER>"
        "<BODY><DESC><STATICVARIABLES>"
        "<SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>"
        f"{scope}<SVFROMDATE>{from_date}</SVFROMDATE><SVTODATE>{to_date}</SVTODATE>"
        "</STATICVARIABLES><TDL><TDLMESSAGE>"
        '<COLLECTION NAME="VchDet" ISMODIFY="No"><TYPE>Voucher</TYPE>'
        "<FETCH>MASTERID, VOUCHERNUMBER, VOUCHERTYPENAME, DATE</FETCH>"
        "</COLLECTION></TDLMESSAGE></TDL></DESC></BODY></ENVELOPE>"
    )


def parse_vouchers_detail(text: str) -> list[dict]:
    """[{vtype, number, masterid, date}] from a detailed voucher export."""
    tree = _tree(text)
    out: list[dict] = []
    for v in tree.iter("VOUCHER"):
        num = (v.findtext("VOUCHERNUMBER") or "").strip()
        vt = (v.findtext("VOUCHERTYPENAME") or v.get("VCHTYPE") or "").strip()
        mid = (v.findtext("MASTERID") or "").strip()
        if num and vt and mid:
            out.append({"vtype": vt, "number": num, "masterid": mid,
                        "date": (v.findtext("DATE") or "").strip()})
    return out


def delete_vouchers_xml(company: str, items: list[dict]) -> str:
    """An import envelope that deletes vouchers by REMOTEID. Only vouchers we
    imported (which carry our deterministic REMOTEID) can be deleted this way —
    Tally cannot match a voucher created without an app REMOTEID."""
    msgs = []
    for it in items:
        msgs.append(
            f'   <TALLYMESSAGE xmlns:UDF="TallyUDF">'
            f'<VOUCHER REMOTEID="{_esc(str(it["remoteid"]))}" '
            f'VCHTYPE="{_esc(it["vtype"])}" ACTION="Delete">'
            f'<DATE>{_esc(str(it.get("date", "")))}</DATE>'
            f"</VOUCHER></TALLYMESSAGE>")
    return (
        "<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER>"
        "<BODY><IMPORTDATA><REQUESTDESC><REPORTNAME>Vouchers</REPORTNAME>"
        f"<STATICVARIABLES><SVCURRENTCOMPANY>{_esc(company)}</SVCURRENTCOMPANY></STATICVARIABLES>"
        "</REQUESTDESC><REQUESTDATA>\n" + "\n".join(msgs) +
        "\n  </REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>"
    )


def companies_request() -> str:
    return _collection_request("Company")   # global — not company-scoped


def voucher_types_request(company: Optional[str] = None) -> str:
    return _collection_request("VoucherType", company)


# --------------------------------------------------------------------------
# response parsers
# --------------------------------------------------------------------------

def _names(text: str, tag: str) -> list[str]:
    """Collect master names from a collection response: each <TAG> carries either
    a NAME child or a NAME attribute."""
    tree = _tree(text)
    out: list[str] = []
    for el in tree.iter(tag):
        name = el.findtext("NAME")
        if not name:
            name = el.get("NAME")
        if name and name.strip():
            out.append(name.strip())
    # de-dup, keep order
    seen: set = set()
    return [n for n in out if not (n in seen or seen.add(n))]


def parse_companies(text: str) -> list[str]:
    return _names(text, "COMPANY")


def parse_voucher_types(text: str) -> list[str]:
    return _names(text, "VOUCHERTYPE")


@dataclass
class ImportResult:
    ok: bool
    created: int = 0
    altered: int = 0
    deleted: int = 0
    ignored: int = 0
    errors: int = 0
    exceptions: int = 0
    messages: list[str] = field(default_factory=list)   # LINEERROR / descriptions
    raw: str = ""

    @property
    def summary(self) -> str:
        s = f"created {self.created}, altered {self.altered}"
        if self.deleted:
            s += f", deleted {self.deleted}"
        if self.ignored:
            s += f", ignored {self.ignored}"
        if self.errors or self.exceptions:
            s += f", errors {self.errors}, exceptions {self.exceptions}"
        return s


def parse_import_response(text: str) -> ImportResult:
    """Parse Tally's import response. Counts live in <CREATED>/<ALTERED>/…;
    per-line problems arrive as <LINEERROR> (and sometimes <DESC>/<EXCEPTIONS>)."""
    tree = _tree(text)
    created = _int(tree, "CREATED")
    altered = _int(tree, "ALTERED")
    deleted = _int(tree, "DELETED")
    ignored = _int(tree, "IGNORED")
    errors = _int(tree, "ERRORS")
    exceptions = _int(tree, "EXCEPTIONS")
    messages: list[str] = []
    for tag in ("LINEERROR", "DESC"):
        for el in tree.iter(tag):
            if el.text and el.text.strip():
                messages.append(el.text.strip())
    ok = (errors == 0 and exceptions == 0) and (created + altered + deleted > 0 or not messages)
    return ImportResult(ok=ok, created=created, altered=altered, deleted=deleted,
                        ignored=ignored, errors=errors, exceptions=exceptions,
                        messages=messages, raw=text)


# --------------------------------------------------------------------------
# high-level operations (touch the network)
# --------------------------------------------------------------------------

@dataclass
class PingResult:
    reachable: bool
    companies: list[str] = field(default_factory=list)
    error: Optional[str] = None


def ping(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, timeout: float = 5.0) -> PingResult:
    """Is a Tally server answering here? Returns the open companies it reports."""
    try:
        text = _post(host, port, companies_request(), timeout=timeout)
    except Exception as e:  # noqa: BLE001 — surface as a friendly result, don't raise
        return PingResult(reachable=False, error=str(e))
    return PingResult(reachable=True, companies=parse_companies(text))


def list_open_companies(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                        timeout: float = 10.0) -> list[str]:
    return parse_companies(_post(host, port, companies_request(), timeout=timeout))


def existing_voucher_types(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                           company: Optional[str] = None, timeout: float = 10.0) -> set[str]:
    """Voucher-type names defined in ``company`` (scoped — pass the exact Tally
    company name so 'create only missing' compares against the right books)."""
    return set(parse_voucher_types(
        _post(host, port, voucher_types_request(company), timeout=timeout)))


def existing_ledgers(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                     company: Optional[str] = None, timeout: float = 30.0) -> set[str]:
    return set(_names(_post(host, port, _collection_request("Ledger", company), timeout), "LEDGER"))


def existing_stock_items(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                         company: Optional[str] = None, timeout: float = 30.0) -> set[str]:
    return set(_names(_post(host, port, _collection_request("StockItem", company), timeout), "STOCKITEM"))


def existing_units(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                   company: Optional[str] = None, timeout: float = 15.0) -> set[str]:
    return set(_names(_post(host, port, _collection_request("Unit", company), timeout), "UNIT"))


@dataclass
class ExistingMasters:
    voucher_types: set = field(default_factory=set)
    ledgers: set = field(default_factory=set)
    stock_items: set = field(default_factory=set)
    units: set = field(default_factory=set)


def fetch_existing_masters(host: str, port: int, company: str,
                           timeout: float = 30.0) -> ExistingMasters:
    """All the master name-sets we use to create only what's missing, scoped to
    ``company`` (the exact Tally name)."""
    return ExistingMasters(
        voucher_types=existing_voucher_types(host, port, company, timeout),
        ledgers=existing_ledgers(host, port, company, timeout),
        stock_items=existing_stock_items(host, port, company, timeout),
        units=existing_units(host, port, company, timeout),
    )


def existing_vouchers(host: str, port: int, company: str, from_date: str, to_date: str,
                      timeout: float = 90.0) -> set[tuple[str, str]]:
    """{(voucher-type, voucher-number)} already booked in ``company`` between
    from_date and to_date (YYYYMMDD). Used to skip re-importing vouchers that are
    already in Tally (idempotency against Tally itself, not just our export log)."""
    return parse_vouchers(_post(host, port, vouchers_request(company, from_date, to_date),
                                timeout=timeout))


def month_vouchers(host: str, port: int, company: str, from_date: str, to_date: str,
                   vch_types: Optional[set] = None, timeout: float = 120.0) -> list[dict]:
    """[{vtype, number, masterid, date}] booked in the range, optionally filtered
    to ``vch_types`` (our eCom types) — the candidates for a 'clear month'."""
    items = parse_vouchers_detail(_post(host, port,
                                        vouchers_detail_request(company, from_date, to_date),
                                        timeout=timeout))
    if vch_types is not None:
        items = [it for it in items if it["vtype"] in vch_types]
    return items


def delete_vouchers(host: str, port: int, company: str, items: list[dict],
                    timeout: float = 120.0) -> ImportResult:
    """Delete the given vouchers (by MASTERID) from ``company``."""
    if not items:
        return ImportResult(ok=True)
    return parse_import_response(
        _post(host, port, delete_vouchers_xml(company, items), timeout=timeout))


def import_xml(xml: str, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
               timeout: float = 120.0) -> ImportResult:
    """POST an import envelope and parse Tally's response."""
    return parse_import_response(_post(host, port, xml, timeout=timeout))
