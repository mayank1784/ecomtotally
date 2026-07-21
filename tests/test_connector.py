"""Feature 3: Tally HTTP-XML connector — request builders + response parsers,
tested against representative mock Tally payloads (no live Tally needed)."""

from __future__ import annotations

from core.tally import connector as tc
from core.tally import discover


# ---- request builders --------------------------------------------------------

def test_requests_are_wellformed_export_collections():
    for xml in (tc.companies_request(), tc.voucher_types_request()):
        assert xml.startswith("<ENVELOPE>") and xml.endswith("</ENVELOPE>")
        assert "<TALLYREQUEST>Export</TALLYREQUEST>" in xml
        assert "<TYPE>Collection</TYPE>" in xml
    assert "<TYPE>Company</TYPE>" in tc.companies_request()
    assert "<TYPE>VoucherType</TYPE>" in tc.voucher_types_request()


def test_voucher_types_request_is_company_scoped():
    # masters are per-company: unscoped reads the UI-active company (real bug found
    # live), so a company name must inject SVCURRENTCOMPANY.
    assert "SVCURRENTCOMPANY" not in tc.voucher_types_request()
    scoped = tc.voucher_types_request("Jain & Co (WB)")
    assert "<SVCURRENTCOMPANY>Jain &amp; Co (WB)</SVCURRENTCOMPANY>" in scoped
    assert "SVCURRENTCOMPANY" not in tc.companies_request()   # company list is global


# ---- collection response parsing --------------------------------------------

def test_parse_companies_child_and_attr_forms():
    child = ("<ENVELOPE><COMPANY><NAME>Jain Enterprises</NAME></COMPANY>"
             "<COMPANY><NAME>Jain Enterprises (WB)</NAME></COMPANY></ENVELOPE>")
    assert tc.parse_companies(child) == ["Jain Enterprises", "Jain Enterprises (WB)"]
    attr = '<ENVELOPE><COMPANY NAME="Acme Co"></COMPANY></ENVELOPE>'
    assert tc.parse_companies(attr) == ["Acme Co"]


def test_parse_voucher_types_dedup():
    xml = ("<ENVELOPE><VOUCHERTYPE><NAME>eCom Sales</NAME></VOUCHERTYPE>"
           "<VOUCHERTYPE><NAME>eCom Sales</NAME></VOUCHERTYPE>"
           "<VOUCHERTYPE NAME='eCom Debit Note'></VOUCHERTYPE></ENVELOPE>")
    assert tc.parse_voucher_types(xml) == ["eCom Sales", "eCom Debit Note"]


# ---- import response parsing -------------------------------------------------

def test_parse_vouchers_and_request_scoped():
    req = tc.vouchers_request("Jain & Co", "20260601", "20260630")
    assert "<SVCURRENTCOMPANY>Jain &amp; Co</SVCURRENTCOMPANY>" in req
    assert "<SVFROMDATE>20260601</SVFROMDATE>" in req and "<SVTODATE>20260630</SVTODATE>" in req
    assert "<TYPE>Voucher</TYPE>" in req
    xml = ("<ENVELOPE>"
           "<VOUCHER><VOUCHERNUMBER>FLP-19-2606</VOUCHERNUMBER>"
           "<VOUCHERTYPENAME>eCom Sales</VOUCHERTYPENAME></VOUCHER>"
           "<VOUCHER><VOUCHERNUMBER>MI-2606-1/C</VOUCHERNUMBER>"
           "<VOUCHERTYPENAME>eCom Return</VOUCHERTYPENAME></VOUCHER></ENVELOPE>")
    got = tc.parse_vouchers(xml)
    assert ("eCom Sales", "FLP-19-2606") in got and ("eCom Return", "MI-2606-1/C") in got


def test_parse_vouchers_detail_and_delete_xml():
    xml = ("<ENVELOPE>"
           "<VOUCHER><MASTERID>36509</MASTERID><VOUCHERNUMBER>AMZ-17-2606</VOUCHERNUMBER>"
           "<VOUCHERTYPENAME>eCom Sales</VOUCHERTYPENAME><DATE>20260630</DATE></VOUCHER>"
           "<VOUCHER><VOUCHERNUMBER>no-id</VOUCHERNUMBER>"
           "<VOUCHERTYPENAME>eCom Sales</VOUCHERTYPENAME></VOUCHER></ENVELOPE>")
    det = tc.parse_vouchers_detail(xml)
    assert len(det) == 1 and det[0]["masterid"] == "36509" and det[0]["number"] == "AMZ-17-2606"
    det[0]["remoteid"] = "ecomSetu|07X|eCom Sales|AMZ-17-2606"   # app stamps this
    dxml = tc.delete_vouchers_xml("Jain & Co", det)
    assert 'REMOTEID="ecomSetu|07X|eCom Sales|AMZ-17-2606"' in dxml
    assert 'ACTION="Delete"' in dxml and 'VCHTYPE="eCom Sales"' in dxml
    assert "<SVCURRENTCOMPANY>Jain &amp; Co</SVCURRENTCOMPANY>" in dxml
    assert "<TALLYREQUEST>Import Data</TALLYREQUEST>" in dxml


def test_parse_import_counts_deleted():
    xml = ("<ENVELOPE><BODY><DATA><IMPORTRESULT>"
           "<CREATED>0</CREATED><ALTERED>0</ALTERED><DELETED>3</DELETED>"
           "<ERRORS>0</ERRORS><EXCEPTIONS>0</EXCEPTIONS></IMPORTRESULT></DATA></BODY></ENVELOPE>")
    r = tc.parse_import_response(xml)
    assert r.ok and r.deleted == 3 and "deleted 3" in r.summary


def test_parse_import_success():
    xml = ("<ENVELOPE><HEADER><STATUS>1</STATUS></HEADER><BODY><DATA><IMPORTRESULT>"
           "<CREATED>105</CREATED><ALTERED>0</ALTERED><IGNORED>0</IGNORED>"
           "<ERRORS>0</ERRORS><EXCEPTIONS>0</EXCEPTIONS></IMPORTRESULT></DATA></BODY></ENVELOPE>")
    r = tc.parse_import_response(xml)
    assert r.ok and r.created == 105 and r.errors == 0
    assert "created 105" in r.summary


def test_parse_import_with_errors_and_lineerror():
    xml = ("<ENVELOPE><BODY><DATA><IMPORTRESULT>"
           "<CREATED>0</CREATED><ERRORS>1</ERRORS><EXCEPTIONS>0</EXCEPTIONS>"
           "</IMPORTRESULT>"
           "<LINEERROR>Company 'Jain Enterprises' does not exist or is not loaded.</LINEERROR>"
           "</DATA></BODY></ENVELOPE>")
    r = tc.parse_import_response(xml)
    assert not r.ok and r.errors == 1
    assert any("not loaded" in m for m in r.messages)


def test_ping_unreachable_is_friendly(monkeypatch):
    def boom(*a, **k):
        raise OSError("Connection refused")
    monkeypatch.setattr(tc, "_post", boom)
    pr = tc.ping("10.0.0.9", 9000, timeout=0.1)
    assert pr.reachable is False and pr.error


def test_ping_reachable_lists_companies(monkeypatch):
    monkeypatch.setattr(tc, "_post",
                        lambda *a, **k: "<ENVELOPE><COMPANY><NAME>Acme</NAME></COMPANY></ENVELOPE>")
    pr = tc.ping("localhost", 9000)
    assert pr.reachable and pr.companies == ["Acme"]


# ---- discovery ---------------------------------------------------------------

def test_subnet_hosts_and_local_ip():
    hosts = discover.subnet_hosts("192.168.1.50", 24)
    assert "192.168.1.1" in hosts and "192.168.1.254" in hosts
    assert "192.168.1.0" not in hosts and "192.168.1.255" not in hosts
    assert len(hosts) == 254
    assert isinstance(discover.local_ip(), str)


def test_scan_finds_only_confirmed_tally(monkeypatch):
    # one host has the port open; ping confirms Tally there.
    monkeypatch.setattr(discover, "local_ip", lambda: "192.168.0.5")
    monkeypatch.setattr(discover, "_port_open", lambda h, p, t: h == "192.168.0.7")
    monkeypatch.setattr(discover, "ping",
                        lambda h, p, timeout=2.0: tc.PingResult(reachable=True, companies=["Acme"]))
    res = discover.scan(port=9000, prefix=24)
    assert res.base_ip == "192.168.0.5" and res.scanned == 254
    assert len(res.hosts) == 1 and res.hosts[0].ip == "192.168.0.7"
    assert res.hosts[0].companies == ["Acme"]
