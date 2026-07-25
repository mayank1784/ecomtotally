"""ecomSetu — Marketplace → Tally Prime dashboard (§10).

Step-wizard flow (a nav bar + a "Next →" button on each step), focused on the
aggregated state-wise vouchers:
  Company -> Import Data -> Manage Data -> Aggregate + Reconcile
  -> Customize Master -> Tally Connect -> History.
Reconciliation is folded into the Aggregate step; the per-invoice "Generate XML"
flow is retired for now.

Thin UI over `core/`. Run:  .venv/bin/streamlit run app/streamlit_app.py
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
import dataclasses as dc
from datetime import date
from decimal import Decimal

import pandas as pd
import streamlit as st

# Force pandas' numpy-backed string storage. Streamlit's st.dataframe builds a
# DataFrame from our list-of-dicts, and the pyarrow string backend
# (ArrowStringArray) segfaults on rerun on this platform — a hard crash that
# manifested as "the app stops" when any widget (e.g. Period) triggered a rerun.
pd.set_option("mode.string_storage", "python")
try:
    pd.set_option("future.infer_string", False)
except Exception:  # option not present on all pandas versions
    pass

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.store.db import connect, default_db_path
from core.store.companies import (
    seed_defaults, list_companies, get_company, save_company, delete_company, touch_company,
)
from core.config import Company
from core.detect import detect_file
from core.pipeline import process, process_aggregated
from core.validate.consolidated import VALUE_TOL
from core.master.item_master import ItemMaster
from core.validate.hsn import (save_remap, save_hsn_rate, load_remaps,
                               hsn_length_stats, truncate_remaps, save_rate_fix)
from core.transform.voucher_builder import build_vouchers
from core.tally.xml_writer import write_envelope
from core.tally.masters import collect_masters
from core.store.exported import record_exported, export_log, exported_periods, delete_month

from pathlib import Path
ASSETS = Path(__file__).resolve().parent.parent / "assets"

st.set_page_config(page_title="ecomSetu — Marketplace → Tally Prime",
                   page_icon=str(ASSETS / "ecomsetu_mark.svg"), layout="wide")

# ecomSetu brand layer: Roboto (offline-safe fallback), ledger-mono figures, and
# quiet chrome. Colours come from the theme in .streamlit/config.toml so the
# light/dark toggle keeps working — CSS here only sets fonts/shape, not palette.
st.logo(str(ASSETS / "ecomsetu_logo.svg"), icon_image=str(ASSETS / "ecomsetu_mark.svg"))
# Roboto is bundled as data-URI @font-face (assets/fonts.css) so it renders
# identically with no internet; fall back to a system sans if the file is absent.
_fonts = ASSETS / "fonts.css"
if _fonts.exists():
    st.markdown(f"<style>{_fonts.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)
st.markdown("""
<style>
html, body, [data-testid="stAppViewContainer"], .stMarkdown, .stButton>button,
input, select, textarea { font-family:'Roboto','Segoe UI',system-ui,-apple-system,Arial,sans-serif; }
h1,h2,h3,h4 { font-weight:500 !important; letter-spacing:-.01em; }
[data-testid="stMetricValue"], code, pre, .jtable td { font-family:'Roboto Mono',ui-monospace,'SF Mono',Menlo,monospace; }
#MainMenu, footer, [data-testid="stDecoration"] { visibility:hidden; height:0; }
.stButton>button { border-radius:9px; font-weight:500; }
.mvnk-foot { color:#7A8894; font-size:12px; border-top:1px solid rgba(122,136,148,.25);
  margin-top:26px; padding-top:12px; }
.mvnk-foot b { color:inherit; }
</style>
""", unsafe_allow_html=True)

PLATFORMS = [
    ("amazon_b2c", "Amazon MTR B2C", "csv"),
    ("meesho_sales", "Meesho TCS — Sales", "xlsx"),
    ("meesho_returns", "Meesho TCS — Returns", "xlsx"),
    ("flipkart", "Flipkart (Sales + Cash Back)", "xlsx"),
]
PERIOD_DEFAULT = "2026-06"

# Sample aggregate-report templates (state, rate) users can download as a guide.
from pathlib import Path
SAMPLES_DIR = Path(__file__).resolve().parent.parent / "samples" / "aggregate"
AGG_SAMPLES = [
    ("flipkart", "Flipkart", SAMPLES_DIR / "flipkart_aggregate_sample.csv"),
    ("amazon", "Amazon", SAMPLES_DIR / "amazon_aggregate_sample.csv"),
    ("meesho", "Meesho", SAMPLES_DIR / "meesho_aggregate_sample.csv"),
]


def get_conn():
    # A fresh connection per script run — NOT @st.cache_resource. Streamlit reruns
    # across worker threads, and sharing one sqlite3 connection across threads
    # (even with check_same_thread=False) segfaults the interpreter. SQLite is a
    # local file, so opening per run is cheap and thread-safe.
    conn = connect(default_db_path())
    seed_defaults(conn)
    return conn


def build_envelope_str(active, vouchers, masters_xml) -> str:
    import io
    buf = io.StringIO()
    write_envelope(buf, active, vouchers, masters_xml)
    return buf.getvalue()


def _period_range(period: str) -> tuple[str, str]:
    """'YYYY-MM' -> (YYYYMMDD start, YYYYMMDD end) for the month."""
    from calendar import monthrange
    yr, mo = (int(x) for x in period.split("-"))
    return f"{yr:04d}{mo:02d}01", f"{yr:04d}{mo:02d}{monthrange(yr, mo)[1]:02d}"


def import_to_tally(active, vouchers, period, key, include_masters=True):
    """One-click direct import into a running Tally: guard the open company, skip
    vouchers already in Tally, create only missing masters, then import the new
    vouchers in batches with a progress bar. Every step is logged."""
    from core.tally.connector import (ping, import_xml, fetch_existing_masters,
                                      existing_vouchers)
    from core.tally.masters import collect_masters, collect_voucher_types
    from core.log import log, log_exception

    host, port = state["tally_host"], int(state["tally_port"])
    if not st.button(f"📤 Import directly into Tally ({host}:{port})", key=key,
                     disabled=not vouchers):
        return

    BATCH = 250
    try:
        with st.status(f"Importing into Tally at {host}:{port}…", expanded=True) as status:
            log("import.start", company=active.tally_name, host=host, port=port,
                vouchers=len(vouchers), period=period)
            pr = ping(host, port, timeout=5)
            if not pr.reachable:
                log("import.unreachable", level="error", host=host, port=port, error=pr.error)
                status.update(label="Cannot reach Tally", state="error")
                st.error(f"Tally not reachable at {host}:{port}. ({pr.error})")
                return
            if active.tally_name not in pr.companies:
                log("import.company_not_open", level="error", company=active.tally_name,
                    open=";".join(pr.companies))
                status.update(label="Target company not open in Tally", state="error")
                st.error(f"**{active.tally_name}** is not open in Tally (open there: "
                         f"{', '.join(pr.companies) or 'none'}). Open it and retry.")
                return

            # idempotency: ask Tally which vouchers already exist for this month.
            status.write("Checking Tally for already-imported vouchers…")
            frm, to = _period_range(period)
            present = existing_vouchers(host, port, active.tally_name, frm, to)
            new = [v for v in vouchers if (v.vch_type, v.vch_number) not in present]
            skipped = len(vouchers) - len(new)
            log("import.idempotency", in_tally_month=len(present), skipped=skipped, new=len(new))
            status.write(f"{skipped} already in Tally (skipped) · {len(new)} new to import")
            if not new:
                status.update(label="Nothing new — all already in Tally ✓",
                              state="complete", expanded=False)
                st.info(f"All {len(vouchers)} vouchers already exist in Tally for {period}. "
                        "Nothing imported.")
                record_exported(conn, active.company_id, vouchers, period)
                return

            if include_masters:
                status.write("Creating missing masters…")
                em = fetch_existing_masters(host, port, active.tally_name)
                vt = collect_voucher_types(active, existing=em.voucher_types)
                mk = collect_masters(new, active, existing_ledgers=em.ledgers,
                                     existing_stock=em.stock_items, existing_units=em.units)
                masters = (vt + "\n" + mk) if vt else mk
                if masters.strip():
                    mres = import_xml(build_envelope_str(active, [], masters), host, port)
                    log("import.masters", ok=mres.ok, summary=mres.summary.replace(" ", ""))

            # batched voucher import with a progress bar
            bar = st.progress(0.0, text=f"Importing 0/{len(new)} vouchers…")
            created = errors = 0
            msgs: list[str] = []
            done_vouchers: list = []
            for i in range(0, len(new), BATCH):
                chunk = new[i:i + BATCH]
                res = import_xml(build_envelope_str(active, chunk, ""), host, port)
                created += res.created
                errors += res.errors + res.exceptions
                msgs += res.messages
                if res.errors + res.exceptions == 0:
                    done_vouchers += chunk
                done = min(i + BATCH, len(new))
                bar.progress(done / len(new), text=f"Importing {done}/{len(new)} vouchers…")
                log("import.batch", n=i // BATCH + 1, size=len(chunk),
                    created=res.created, errors=res.errors + res.exceptions)
            status.update(label="Import finished ✓" if errors == 0 else "Finished with errors",
                          state="complete" if errors == 0 else "error", expanded=False)

        if done_vouchers:
            record_exported(conn, active.company_id, done_vouchers, period)
        if errors == 0:
            st.success(f"✓ Imported **{created}** vouchers into Tally "
                       f"({skipped} already present, skipped).")
        else:
            st.error(f"Imported with **{errors}** error(s): created {created}, "
                     f"skipped {skipped}. See messages + Logs.")
        if msgs:
            with st.expander(f"Tally messages ({len(msgs)})"):
                for m in msgs[:300]:
                    st.write("• " + m)
        log("import.done", created=created, errors=errors, skipped=skipped)
    except Exception as e:  # noqa: BLE001
        log_exception("import.failed", e, company=active.tally_name)
        st.error(f"Import failed: {e} (logged).")


def get_cached_masters(active, force=False):
    """Existing Tally masters for the active company, cached in session so the
    Customize-Master panel doesn't refetch 500+ ledgers on every rerun."""
    from core.tally.connector import fetch_existing_masters
    key = f"{state['tally_host']}:{int(state['tally_port'])}:{active.tally_name}"
    c = state.get("_masters_cache") or {}
    if force or c.get("key") != key:
        em = fetch_existing_masters(state["tally_host"], int(state["tally_port"]),
                                    active.tally_name)
        state["_masters_cache"] = {"key": key, "em": em}
    return state["_masters_cache"]["em"]


def create_master_in_tally(active, xml_block, label):
    """Import one master TALLYMESSAGE block into Tally and refresh the cache."""
    from core.tally.connector import import_xml
    from core.log import log
    res = import_xml(build_envelope_str(active, [], xml_block),
                     state["tally_host"], int(state["tally_port"]))
    log("master.create", label=label, ok=res.ok, summary=res.summary.replace(" ", ""))
    if res.ok:
        st.success(f"Created **{label}** in Tally.")
        get_cached_masters(active, force=True)
    else:
        st.error(f"Could not create {label}: {res.summary}")


def masters_status_panel(active):
    """Connected only: show each configured ledger / voucher type / unit against
    Tally's actual masters, with a one-click Create for any that are missing."""
    from core.tally.masters import ledger_xml, unit_xml, vouchertype_xml, _voucher_type_parents
    with st.container(border=True):
        h = st.columns([3, 1])
        h[0].markdown("**Masters in Tally** — defaults shown; ✅ exists, ⚠️ missing")
        em = (state.get("_masters_cache") or {}).get("em")
        if h[1].button("🔄 Sync from Tally", key="sync_masters"):
            get_cached_masters(active, force=True)
            st.rerun()
        if not em:
            st.caption("Click **Sync from Tally** to check which masters already exist.")
            return
        led = {x.lower() for x in em.ledgers}
        vts = {x.lower() for x in em.voucher_types}
        units = {x.lower() for x in em.units}

        def row(name, exists, make, kind):
            c = st.columns([4, 1])
            c[0].markdown(f"{'✅' if exists else '⚠️'} `{name}`")
            if not exists and c[1].button("Create", key=f"mk_{kind}_{name}"):
                make()

        st.markdown("*Ledgers*")
        ledgers = [
            (active.party.amazon, "Sundry Debtors", {}),
            (active.party.meesho, "Sundry Debtors", {}),
            (active.party.flipkart, "Sundry Debtors", {}),
            (active.sales_ledgers.local, "Sales Accounts", dict(gst_applicable=True, affects_stock=True)),
            (active.sales_ledgers.interstate, "Sales Accounts", dict(gst_applicable=True, affects_stock=True)),
            (active.tax_ledgers.cgst, "Duties & Taxes", {}),
            (active.tax_ledgers.sgst, "Duties & Taxes", {}),
            (active.tax_ledgers.igst, "Duties & Taxes", {}),
            (active.roundoff_ledger, "Indirect Expenses", {}),
        ]
        for name, parent, kw in ledgers:
            block = ('   <TALLYMESSAGE xmlns:UDF="TallyUDF">\n'
                     + ledger_xml(name, parent, **kw) + "\n   </TALLYMESSAGE>")
            row(name, name.lower() in led,
                (lambda n=name, b=block: create_master_in_tally(active, b, f"ledger {n}")),
                "led")

        st.markdown("*Voucher types*")
        for name, parent in _voucher_type_parents(active):
            block = ('   <TALLYMESSAGE xmlns:UDF="TallyUDF">\n'
                     + vouchertype_xml(name, parent) + "\n   </TALLYMESSAGE>")
            row(name, name.lower() in vts,
                (lambda n=name, b=block: create_master_in_tally(active, b, f"voucher type {n}")),
                "vt")

        st.markdown("*Unit*")
        ublock = ('   <TALLYMESSAGE xmlns:UDF="TallyUDF">\n'
                  + unit_xml(active) + "\n   </TALLYMESSAGE>")
        row(active.unit_name, active.unit_name.lower() in units,
            (lambda b=ublock: create_master_in_tally(active, b, f"unit {active.unit_name}")),
            "unit")


def voucher_type_setup(active, key):
    """Create the configured voucher types in Tally — by download (import once)
    or, when connected, directly (creating only the missing ones)."""
    from core.tally.masters import collect_voucher_types
    with st.container(border=True):
        st.markdown("**First-time setup — voucher types**")
        st.caption("Creates the voucher types "
                   f"(`{active.voucher_types.sales}`, `{active.voucher_types.ret}`, "
                   f"`{active.voucher_types.credit_note}`, `{active.voucher_types.debit_note}`) "
                   "in Tally with Manual numbering. Do this **once per company** before "
                   "importing vouchers.")
        c1, c2 = st.columns(2)
        with c1:
            xml = collect_voucher_types(active)
            st.download_button("⬇ Download setup XML",
                               build_envelope_str(active, [], xml).encode(),
                               file_name=f"{active.tally_name.replace(' ', '_')}_voucher_types.xml",
                               mime="application/xml", key=key)
        with c2:
            host, port = state["tally_host"], int(state["tally_port"])
            if state["mode"] == "connected" and st.button("⚡ Create missing types in Tally",
                                                          key=key + "_direct"):
                from core.tally.connector import ping, existing_voucher_types, import_xml
                pr = ping(host, port, timeout=5)
                if not pr.reachable:
                    st.error(f"Tally not reachable at {host}:{port} — see 🔌 Tally Connect.")
                elif active.tally_name not in pr.companies:
                    st.error(f"Open **{active.tally_name}** in Tally first.")
                else:
                    existing = existing_voucher_types(host, port, company=active.tally_name)
                    missing = collect_voucher_types(active, existing=existing)
                    if not missing:
                        st.success("All voucher types already exist in Tally. ✓")
                    else:
                        res = import_xml(build_envelope_str(active, [], missing), host, port)
                        st.success(f"✓ Created missing voucher types — {res.summary}.") if res.ok \
                            else st.error(f"Tally reported problems — {res.summary}.")


def valid_gstin(g: str) -> bool:
    """Blank (all-GSTINs) or a 15-char alphanumeric GSTIN starting with a 2-digit
    state code."""
    g = (g or "").strip()
    return g == "" or (len(g) == 15 and g.isalnum() and g[:2].isdigit())


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")
    return s or "company"


def get_or_link_company(conn, tally_name):
    """Map an exact Tally company name to an app Company config — reusing an
    existing record (exact, else case-insensitive → adopt the exact name) or
    creating a minimal one so its GSTIN/ledger settings persist across runs."""
    comps = list_companies(conn)
    for c in comps:
        if c.tally_name == tally_name:
            return c
    for c in comps:
        if c.tally_name.lower() == tally_name.lower():
            nc = dc.replace(c, tally_name=tally_name)
            save_company(conn, nc)
            return nc
    nc = Company(company_id=_slug(tally_name), tally_name=tally_name, gstin="")
    save_company(conn, nc)
    return nc


def render_welcome():
    """Connection-first entry screen: connect to Tally, or work offline."""
    st.markdown("""
    <div style="display:flex;align-items:center;gap:14px;margin:6px 0 2px">
      <svg width="42" height="42" viewBox="0 0 64 64" fill="none" aria-hidden="true">
        <rect x="9" y="9" width="24" height="24" rx="5" fill="#006EA6"/>
        <rect x="31" y="31" width="24" height="24" rx="5" fill="#F2A900"/>
        <path d="M27 27 L37 37" stroke="#3591C4" stroke-width="5" stroke-linecap="round"/>
      </svg>
      <div style="font-size:40px;font-weight:500;letter-spacing:-.02em;line-height:1">
        <span style="color:#7A8894;font-weight:400">ecom</span><span style="color:#006EA6">Setu</span>
      </div>
    </div>
    """, unsafe_allow_html=True)
    st.caption("**Marketplace sales into Tally Prime — automatically.**  ·  by MVNK Group · "
               "Works with Tally Prime")
    st.write("Turn Amazon / Meesho / Flipkart reports into Tally vouchers. Start "
             "by connecting to a running Tally, or work offline and download the XML.")
    a, b = st.columns(2)
    with a:
        with st.container(border=True):
            st.markdown("#### 🔌 Connect to Tally")
            st.caption("Fetches your companies & masters from Tally and imports vouchers "
                       "in one click. In Tally: **Gateway → F1 Help → Settings → "
                       "Connectivity → acts as Server, port 9000**.")
            hc = st.columns([3, 1])
            state["tally_host"] = hc[0].text_input("Tally host / IP", state["tally_host"], key="w_host")
            state["tally_port"] = int(hc[1].number_input("Port", value=int(state["tally_port"]),
                                                         step=1, min_value=1, max_value=65535, key="w_port"))
            if st.button("🔌 Connect", type="primary", key="w_connect"):
                from core.tally.connector import ping
                pr = ping(state["tally_host"], int(state["tally_port"]), timeout=5)
                if pr.reachable:
                    state["mode"] = "connected"
                    state["tally_companies"] = pr.companies
                    st.rerun()
                else:
                    st.error(f"Not reachable: {pr.error}")
            if st.button("📡 Scan Wi-Fi for Tally", key="w_scan"):
                from core.tally.discover import scan
                with st.spinner("Scanning the local network…"):
                    state["tally_scan"] = scan(port=int(state["tally_port"]))
            res = state["tally_scan"]
            if res:
                st.caption(f"Found {len(res.hosts)} Tally host(s) on {res.base_ip}/24:")
                for h in res.hosts:
                    if st.button(f"Use {h.ip} — {', '.join(h.companies[:2]) or 'no companies'}",
                                 key=f"w_use_{h.ip}"):
                        state["tally_host"], state["tally_port"] = h.ip, h.port
                        state["mode"] = "connected"
                        state["tally_companies"] = h.companies
                        st.rerun()
    with b:
        with st.container(border=True):
            st.markdown("#### 📥 Work offline")
            st.caption("Enter company details yourself and download the Tally import XML "
                       "(the classic flow). You can switch to a live connection anytime.")
            if st.button("📥 Continue offline", key="w_offline"):
                state["mode"] = "offline"
                st.rerun()


def render_license_gate():
    """Activation screen shown until a valid license is installed on this machine.

    Fully offline: the user copies their Machine ID, sends it to MVNK Group, and
    drops the ``.lic`` file back in. No account, no internet, perpetual."""
    from core.license import (machine_fingerprint, install_license,
                              load_installed_license)
    st.markdown("""
    <div style="display:flex;align-items:center;gap:14px;margin:6px 0 2px">
      <svg width="42" height="42" viewBox="0 0 64 64" fill="none" aria-hidden="true">
        <rect x="9" y="9" width="24" height="24" rx="5" fill="#006EA6"/>
        <rect x="31" y="31" width="24" height="24" rx="5" fill="#F2A900"/>
        <path d="M27 27 L37 37" stroke="#3591C4" stroke-width="5" stroke-linecap="round"/>
      </svg>
      <div style="font-size:40px;font-weight:500;letter-spacing:-.02em;line-height:1">
        <span style="color:#7A8894;font-weight:400">ecom</span><span style="color:#006EA6">Setu</span>
      </div>
    </div>
    """, unsafe_allow_html=True)
    st.caption("**Activate your copy**  ·  by MVNK Group · Works with Tally Prime")

    fp = machine_fingerprint()
    existing = load_installed_license(fingerprint=fp)
    if existing.license is not None and not existing.ok:
        # A license is installed but doesn't cover this machine (e.g. moved device).
        st.warning(existing.reason)

    a, b = st.columns(2)
    with a:
        with st.container(border=True):
            st.markdown("#### 1 · Your Machine ID")
            st.caption("Send this to **MVNK Group** to get your license. It's a one-time, "
                       "perpetual key tied to your device(s).")
            st.code(fp, language=None)
            st.caption("Buying a **floating** license? Collect this ID from each computer "
                       "and send them together — up to the number of seats you purchased.")
    with b:
        with st.container(border=True):
            st.markdown("#### 2 · Install your license")
            st.caption("Received an `ecomsetu.lic` file? Upload it here to activate.")
            up = st.file_uploader("License file (.lic)", type=["lic"], key="lic_up")
            if up is not None:
                status = install_license(up.getvalue())
                if status.ok:
                    lic = status.license
                    st.success(f"✅ Activated — {lic.customer} · "
                               f"{lic.edition} · seat {status.seats_used}/{status.seats_total}. "
                               "Loading…")
                    st.rerun()
                else:
                    st.error(status.reason)
    st.caption("Need help or an additional seat? Contact MVNK Group with your Machine ID above.")


def show_table(rows, **_kw):
    """Render tabular data WITHOUT pyarrow.

    st.dataframe/st.table serialize through pyarrow, which segfaults on rerun in
    this pandas 3 / pyarrow 25 / numpy 2.5 environment. pandas' to_html is pure
    Python, so it sidesteps the crash entirely. Extra kwargs (hide_index,
    use_container_width, height) are accepted and ignored.
    """
    rows = list(rows)
    if not rows:
        st.caption("—")
        return
    df = pd.DataFrame(rows)
    html = df.to_html(index=False, escape=True, border=0)
    st.markdown(
        f'<div class="jtable" style="overflow-x:auto;max-height:420px;overflow-y:auto">{html}</div>',
        unsafe_allow_html=True,
    )


def money(x) -> str:
    return f"₹{Decimal(x):,.2f}"


def amt(x) -> str:
    """Human-readable rupee amount with thousands separators (never scientific)."""
    if x is None:
        return "—"
    return f"{float(x):,.2f}"


def delta(x) -> str:
    """UI-friendly signed difference: near-zero collapses to 0.00, else ±N,NNN.NN."""
    if x is None:
        return "—"
    v = float(x)
    if abs(v) < 0.005:
        return "0.00"
    return f"{v:+,.2f}"


def ss():
    s = st.session_state
    s.setdefault("active_company", None)
    s.setdefault("uploads", {})          # report_type -> {path, name, gstins, detected}
    s.setdefault("result", None)
    s.setdefault("agg_result", None)      # aggregated (state-wise) run
    s.setdefault("aggregate_uploads", {}) # channel -> {path, name, file_id} of the aggregate report
    s.setdefault("period", PERIOD_DEFAULT)
    s.setdefault("mode", None)                # None until chosen; "connected" | "offline"
    s.setdefault("tally_host", "localhost")   # Feature 3: direct Tally connection
    s.setdefault("tally_port", 9000)
    s.setdefault("tally_scan", None)          # last LAN scan result
    s.setdefault("tally_companies", [])       # companies reported by connected Tally
    s.setdefault("_masters_cache", None)      # {key, em} cached existing masters
    s.setdefault("hsn_corrections", None)     # session HSN fixes (not persisted; may differ monthly)
    s.setdefault("hsn_accepted_multirate", set())   # multi-rate HSNs the user chose to keep
    s.setdefault("step", "company")                 # current wizard step (see STEPS)
    return s


conn = get_conn()
state = ss()

# ---- license gate: must be activated on this machine (offline, perpetual) ------
from core.license import is_licensed
if not is_licensed():
    render_license_gate()
    st.stop()

# ---- entry gate: connect to Tally, or work offline ----------------------------
if state["mode"] is None:
    render_welcome()
    st.stop()

CONNECTED = state["mode"] == "connected"
companies = list_companies(conn)

# ---- sidebar: mode + active company -------------------------------------------
with st.sidebar:
    # st.logo() renders the ecomSetu wordmark at the top of the sidebar.
    st.caption("Marketplace → Tally Prime")
    if CONNECTED:
        st.success(f"🔌 Connected · {state['tally_host']}:{int(state['tally_port'])}")
    else:
        st.info("📥 Offline mode (download XML)")
    if st.button("⟲ Change connection / mode"):
        state["mode"] = None
        st.rerun()

    if CONNECTED:
        # Company list comes from Tally (exact names); link to an app config record.
        tcos = state.get("tally_companies") or []
        if tcos:
            sel = st.selectbox("Company (from Tally)", tcos, key="conn_co_sel")
            linked = get_or_link_company(conn, sel)
            state["active_company"] = linked.company_id
            if not linked.gstin:
                g = st.text_input("This company's GSTIN (needed to filter report rows)",
                                  key="conn_gstin", placeholder="07AZYPK0127D1ZE")
                if g and valid_gstin(g):
                    save_company(conn, dc.replace(linked, gstin=g.strip()))
                    st.rerun()
                elif g:
                    st.warning("GSTIN must be 15 characters.")
        else:
            st.warning("Tally reported no open companies. Open one in Tally, then "
                       "⟲ reconnect.")
    elif companies:
        names = {c.company_id: f"{c.tally_name} · {c.gstin or 'all GSTINs'}" for c in companies}
        ids = list(names)
        idx = ids.index(state["active_company"]) if state["active_company"] in ids else 0
        state["active_company"] = st.selectbox("Active company", ids, index=idx,
                                               format_func=lambda i: names[i], key="active_company_sel")
    else:
        st.warning("Add a company in the **Tally Company** tab.")

    # Switching company clears uploads/results so one GSTIN's data can't leak into
    # another's; stamp last_used once per change (never crash on a transient lock).
    if state.get("_prev_company") not in (None, state.get("active_company")):
        state["uploads"] = {}
        state["aggregate_uploads"] = {}
        state["result"] = None
        state["agg_result"] = None
        state["hsn_corrections"] = None
        state["hsn_accepted_multirate"] = set()
    state["_prev_company"] = state.get("active_company")
    if state.get("active_company") and state.get("_touched") != state["active_company"]:
        try:
            touch_company(conn, state["active_company"])
            state["_touched"] = state["active_company"]
        except Exception:  # noqa: BLE001
            pass

    # Period picker (year + month) — no free-typing, so the YYYY-MM is always valid.
    import datetime as _dt
    _m = re.match(r"(\d{4})-(\d{1,2})", state.get("period") or "")
    cur_y = int(_m.group(1)) if _m else _dt.date.today().year
    cur_m = int(_m.group(2)) if _m else _dt.date.today().month
    years = list(range(2023, _dt.date.today().year + 2))
    _MONTHS = ["01 Jan", "02 Feb", "03 Mar", "04 Apr", "05 May", "06 Jun",
               "07 Jul", "08 Aug", "09 Sep", "10 Oct", "11 Nov", "12 Dec"]
    st.markdown("**Period**")
    pc = st.columns(2)
    yy = pc[0].selectbox("Year", years, index=years.index(cur_y) if cur_y in years else len(years) - 2,
                         key="period_year")
    mm = pc[1].selectbox("Month", _MONTHS, index=cur_m - 1, key="period_month")
    state["period"] = f"{yy}-{mm[:2]}"
    st.divider()
    st.caption(f"DB: `{default_db_path()}`")
    from core.license import load_installed_license as _lic_status
    _ls = _lic_status()
    if _ls.ok and _ls.license:
        _seat = ("floating" if _ls.license.edition == "floating" else "machine")
        st.caption(f"🔐 Licensed to **{_ls.license.customer}** · {_seat} · "
                   f"seat {_ls.seats_used}/{_ls.seats_total}")
    st.markdown('<div class="mvnk-foot"><b>ecomSetu</b> · a MVNK Group product<br>'
                'Works with Tally Prime · v1.0</div>', unsafe_allow_html=True)


active: Company | None = get_company(conn, state["active_company"]) if state["active_company"] else None


def run_process(seed=False):
    if not active:
        st.error("Select a company first.")
        return
    files = {rt: u["path"] for rt, u in state["uploads"].items()}
    if not files:
        st.warning("Upload at least one report in **Import Data**.")
        return
    try:
        with st.status("Processing uploaded files…", expanded=True) as status:
            state["result"] = process(
                active, files, conn, seed_new_items=seed, period=state["period"],
                progress=lambda m: status.write(m), hsn_overrides=state.get("hsn_corrections"),
            )
            status.update(label="Processing complete ✓", state="complete", expanded=False)
        _flag_parse_errors(state["result"])
    except Exception as e:  # noqa: BLE001 — surface, don't kill the session
        state["result"] = None
        from core.log import log_exception
        log_exception("process.failed", e, company=active.tally_name)
        st.error(f"Processing failed: {e} (logged — see 🕘 History → Logs).")


def run_aggregate(seed=False):
    if not active:
        st.error("Select a company first.")
        return
    files = {rt: u["path"] for rt, u in state["uploads"].items()}
    if not files:
        st.warning("Upload at least one report in **Import Data**.")
        return
    agg_files = {ch: u["path"] for ch, u in state["aggregate_uploads"].items()}
    try:
        with st.status("Building aggregated vouchers…", expanded=True) as status:
            state["agg_result"] = process_aggregated(
                active, files, conn, period=state["period"], seed_new_items=seed,
                aggregate_files=agg_files or None,
                progress=lambda m: status.write(m), hsn_overrides=state.get("hsn_corrections"),
            )
            status.update(label="Aggregation complete ✓", state="complete", expanded=False)
        _flag_parse_errors(state["agg_result"])
    except Exception as e:  # noqa: BLE001
        state["agg_result"] = None
        from core.log import log_exception
        log_exception("aggregate.failed", e, company=active.tally_name)
        st.error(f"Aggregation failed: {e} (logged — see 🕘 History → Logs).")


def _flag_parse_errors(result):
    """Loud, non-fatal warning when a report couldn't be parsed (wrong file etc.)."""
    errs = getattr(result, "parse_errors", None) or []
    for rt, msg in errs:
        st.error(f"⚠ **{rt}** report could not be parsed and was skipped — check you "
                 f"uploaded the right file. ({msg})")


# ---- Wizard navigation ---------------------------------------------------------
# The old tab strip is replaced by a step flow: a nav bar plus a "Next →" button at
# the top of each step, so users move forward without hunting for the right tab.
# We're focusing on the aggregated (state-wise) flow, so Reconciliation is folded
# into the Aggregate step and the per-invoice "Generate XML" tab is retired.
STEPS = [
    ("company",   "🏢 Company"),
    ("import",    "📥 Import Data"),
    ("manage",    "🛠 Manage Data"),
    ("aggregate", "🧮 Aggregate + Reconcile"),
    ("customize", "⚙️ Customize Master"),
    ("connect",   "🔌 Tally Connect"),
    ("history",   "🕘 History"),
]
_STEP_LABEL = dict(STEPS)
_STEP_IDS = [s for s, _ in STEPS]


def _set_step(step_id):
    state["step"] = step_id


def nav_bar():
    cols = st.columns(len(STEPS))
    for (sid, label), col in zip(STEPS, cols):
        col.button(label, key=f"nav_{sid}", use_container_width=True,
                   type="primary" if state["step"] == sid else "secondary",
                   on_click=_set_step, args=(sid,))


def next_step_button():
    """A 'Next →' button at the top of a step that advances to the following one."""
    i = _STEP_IDS.index(state["step"])
    if i + 1 < len(_STEP_IDS):
        nxt = _STEP_IDS[i + 1]
        st.button(f"Next  →  {_STEP_LABEL[nxt]}", key=f"nextbtn_{state['step']}",
                  type="primary", on_click=_set_step, args=(nxt,))


# Where each marketplace's report lives — shown inline so users don't have to
# remember the menu paths. "import" = the raw per-order reports; "aggregate" =
# the GSTR-ready summary reports used to reconcile.
REPORT_HELP = {
    "import": [
        ("Amazon — MTR B2C (CSV)",
         "Menu → Reports → **Manage Taxes** → **GST Monthly Reports** → set "
         "*Include Transactions* = **B2C** → pick the month & year → **Download** "
         "the ZIP → unzip → upload the **CSV**."),
        ("Meesho — TCS Sales & Returns (XLSX)",
         "Menu → **Payments** → **Download** tab (top) → **GST Report** → pick the "
         "month & year → **Download** → unzip → upload **tcs_sales** and "
         "**tcs_sales_return**."),
        ("Flipkart — Sales report (XLSX)",
         "Menu → **Reports** → **Request New Report** → **Tax Reports** → **Sales "
         "Report** → pick the month & year → **Download**."),
    ],
    "aggregate": [
        ("Amazon — GST Ready-to-File (XLSX)",
         "Menu → Reports → **Manage Taxes** → **GST Ready-to-File Reports** → pick "
         "the month & year → **Download** the ZIP → unzip → upload the **XLSX**."),
        ("Flipkart — GSTR return report (XLSX)",
         "Menu → **Reports** → **Request New Report** → **Tax Reports** → **GSTR "
         "Return Report** → pick the month & year → **Download**."),
        ("Meesho — nothing to upload",
         "No file needed — the Meesho aggregate is built automatically from the "
         "TCS Sales/Returns files you uploaded in **Import Data**."),
    ],
}


def report_download_help(mode: str):
    """Collapsible 'where to download each report' guide (import vs aggregate)."""
    with st.expander("📖 Where do I download these reports?", expanded=False):
        for title, body in REPORT_HELP[mode]:
            st.markdown(f"**{title}**  \n{body}")


nav_bar()
st.divider()
step = state["step"]

# ============================ TALLY COMPANY ===================================
if step == "company":
    next_step_button()
    st.subheader("Companies")
    if CONNECTED:
        # Connected: show ONLY the companies open in Tally (not seeded/app defaults).
        st.caption("Companies open in the connected Tally. Pick the active one in "
                   "the sidebar; set its GSTIN there if prompted. Edit ledgers / "
                   "voucher types / policies in **Customize Master**.")
        by_name = {c.tally_name.lower(): c for c in companies}
        for name in (state.get("tally_companies") or []):
            match = by_name.get(name.lower())
            with st.container(border=True):
                gst = (match.gstin if match and match.gstin else "— not linked (select it in the sidebar)")
                home = (match.home_state if match else "") or "—"
                st.markdown(f"**{name}**  \nGSTIN `{gst}` · home state **{home}**")
    else:
        st.caption("Switch the active company in the sidebar. Edit a company's "
                   "ledgers, voucher types & policies in **Customize Master**.")
        for c in companies:
            with st.container(border=True):
                a, b, d = st.columns([5, 1, 1])
                a.markdown(f"**{c.tally_name}**  \nGSTIN `{c.gstin or '(blank = all)'}` · "
                           f"home state **{c.home_state or '—'}** · stock name = "
                           f"`{c.stock_name_strategy}` · voucher types: "
                           f"`{c.voucher_types.sales}`, `{c.voucher_types.credit_note}`…")
                if b.button("Duplicate", key=f"dup_{c.company_id}"):
                    state["_dup_from"] = c.company_id
                    st.rerun()
                confirm = d.checkbox("confirm", key=f"delc_{c.company_id}")
                if d.button("Delete", key=f"del_{c.company_id}", disabled=not confirm):
                    delete_company(conn, c.company_id)
                    st.rerun()

        # ---- duplicate an existing company's full config to a new GSTIN ----
        if state.get("_dup_from"):
            src = get_company(conn, state["_dup_from"])
            if src:
                st.markdown(f"##### Duplicate **{src.tally_name}** → new company")
                with st.form("dup_company"):
                    col = st.columns(2)
                    ncid = col[0].text_input("New company id (slug)")
                    ngstin = col[1].text_input("New GSTIN")
                    ntname = st.text_input("New Tally company name", src.tally_name)
                    cc = st.columns(2)
                    do = cc[0].form_submit_button("Create duplicate", type="primary")
                    cancel = cc[1].form_submit_button("Cancel")
                    if cancel:
                        state["_dup_from"] = None
                        st.rerun()
                    if do:
                        if not ncid.strip() or get_company(conn, ncid.strip()):
                            st.error("Enter a unique company id (slug).")
                        elif not valid_gstin(ngstin):
                            st.error("GSTIN must be 15 characters (or blank).")
                        else:
                            nc = dc.replace(src, company_id=ncid.strip(),
                                            gstin=ngstin.strip(), tally_name=ntname.strip())
                            save_company(conn, nc)
                            state["_dup_from"] = None
                            st.success(f"Created {ntname} (copied all settings).")
                            st.rerun()

        st.markdown("##### Add a new company")
        with st.form("add_company"):
            col = st.columns(3)
            cid = col[0].text_input("Company id (slug)", placeholder="jain_delhi")
            tname = col[1].text_input("Tally company name", placeholder="Jain Enterprises")
            gstin = col[2].text_input("GSTIN (blank = all)", placeholder="07AZYPK0127D1ZE")
            st.caption("Ledger names, voucher types & policies start from sensible "
                       "defaults — tune them per company in **Customize Master** after adding.")
            if st.form_submit_button("Add company", type="primary"):
                if not cid.strip() or not tname.strip():
                    st.error("Company id and Tally name are required.")
                elif get_company(conn, cid.strip()):
                    st.error(f"Company id '{cid.strip()}' already exists — pick another slug, "
                             "or edit it via the sidebar + Customize Master.")
                elif not valid_gstin(gstin):
                    st.error("GSTIN must be 15 characters (or blank for all GSTINs).")
                else:
                    save_company(conn, Company(company_id=cid.strip(), tally_name=tname.strip(),
                                               gstin=gstin.strip()))
                    st.success(f"Added {tname}.")
                    st.rerun()

# ============================ IMPORT DATA =====================================
if step == "import":
    next_step_button()
    st.subheader("Import per-platform reports")
    if not active:
        st.info("Select a company in the sidebar.")
    else:
        st.caption(f"Rows are filtered to **{active.gstin or 'all GSTINs'}** for "
                   f"*{active.tally_name}*. File type is detected by columns, not name.")
        report_download_help("import")
        # A 2-column grid — the four uploaders sit side by side instead of stacking
        # into one long scroll.
        cells = st.columns(2)
        for i, (rt, label, kind) in enumerate(PLATFORMS):
            with cells[i % 2].container(border=True):
                up = st.file_uploader(label, type=[kind], key=f"up_{rt}")
                # Only save + detect when a NEW file arrives — file_uploader returns
                # the same object on every rerun, so re-parsing here would re-read
                # all reports on any unrelated widget change (e.g. editing Period),
                # which is slow enough to drop the Streamlit connection.
                if up is not None:
                    prev = state["uploads"].get(rt)
                    if not prev or prev.get("file_id") != up.file_id:
                        tmp = os.path.join(tempfile.gettempdir(), f"ecomsetu_{rt}_{up.name}")
                        with open(tmp, "wb") as f:
                            f.write(up.getbuffer())
                        det = detect_file(tmp)
                        state["uploads"][rt] = dict(path=tmp, name=up.name, file_id=up.file_id,
                                                    gstins=det.gstins, detected=det.report_type)
                        state["result"] = None   # inputs changed — force re-process
                        state["hsn_corrections"] = None   # new data → re-decide HSN fixes
                        state["hsn_accepted_multirate"] = set()
                u = state["uploads"].get(rt)
                if u:
                    ok = (u["detected"] == rt)
                    st.caption(("✅ SUCCESS" if ok else "⚠ TYPE MISMATCH")
                               + f" · `{u['name']}` · detected **{u['detected']}**")
                    gl = ", ".join(u["gstins"]) or "—"
                    st.caption(f"Seller GSTINs in file: {gl}")
                    if active.gstin and active.gstin not in u["gstins"]:
                        st.warning("Selected GSTIN not present in this file.")
                    if st.button("Remove", key=f"rm_{rt}"):
                        state["uploads"].pop(rt, None)
                        st.rerun()
        st.divider()
        if st.button("▶ Process uploaded files", type="primary"):
            run_process()
        # Inline outcome so success is visible right here — no need to hop tabs.
        r = state["result"]
        if r:
            c = r.summary.get("count", 0)
            st.success(f"✓ Processed **{c:,}** vouchers. "
                       f"{len(r.divergences)} new item(s), {len(r.hsn_issues)} HSN issue(s). "
                       "Review in **Manage Data**, then build in **Aggregate + Reconcile**.")

# ============================ MANAGE DATA =====================================
if step == "manage":
    next_step_button()
    st.subheader("Manage Data — review & fix before generating")
    r = state["result"]
    if not r:
        st.info("Process files in **Import Data** first.")
    else:
        # Manage Invoices grid
        st.markdown("##### Manage Invoices")
        show_table([{
            "Type": row["Type"], "Invoice": row["Invoice"],
            "Sales": float(row["Sales"]), "Return": float(row["Return"]),
            "Debit Note": float(row["DebitNote"]), "Credit Note": float(row["CreditNote"]),
        } for row in r.manage_invoices_table()], use_container_width=True, hide_index=True)

        accepted = state.get("hsn_accepted_multirate") or set()
        fmt_issues = [i for i in r.hsn_issues if i.kind == "hsn_format"]
        mr_all = [i for i in r.hsn_issues if i.kind == "multi_rate"]
        mr_open = [i for i in mr_all if i.hsn not in accepted]   # still needing a decision

        c1, c2, c3 = st.columns(3)
        c1.metric("New items", len(r.divergences))
        c2.metric("HSN to review", len(fmt_issues) + len(mr_open))
        c3.metric("Already exported (dupes)", r.dup_exported)

        # ---- HSN check — ONE compact form; only shows what still needs a decision ----
        _hdigits = int(active.hsn_digits or "6")
        stats = hsn_length_stats(r.lines)
        need_review = fmt_issues or mr_open or len(stats) > 1
        if need_review:
            st.markdown("##### HSN check")
            st.caption("Lengths: " + " · ".join(f"{n}×{L}-digit" for L, n in sorted(stats.items()))
                       + f"  —  **{len(fmt_issues)}** wrong-length, **{len(mr_open)}** multi-rate to "
                       "review. Applies to **this month only**; one click re-processes.")
            with st.form("hsn_fix"):
                pick = st.radio("File HSN at", [6, 4], index=0 if _hdigits == 6 else 1,
                                horizontal=True, format_func=lambda d: f"{d}-digit")
                st.caption("4-digit truncates longer codes automatically; 6-digit needs short "
                           "codes mapped up below.")
                if fmt_issues:
                    st.markdown("**Wrong-length HSN → correct code** (skip if choosing 4-digit)")
                    for iss in fmt_issues:
                        c = st.columns([1, 1, 2])
                        c[0].markdown(f"`{iss.hsn}`")
                        c[1].caption(f"{[float(x) for x in iss.rates]}%")
                        c[2].text_input("correct", key=f"hf_{iss.hsn}", max_chars=6,
                                        label_visibility="collapsed", placeholder="6-digit code")
                if mr_open:
                    st.markdown("**One HSN, many rates** — re-map a mis-mapped rate's HSN, or "
                                "**leave both to keep** (accepted; stops showing)")
                    for iss in mr_open:
                        rates = sorted(iss.rates)
                        c = st.columns([1] + [2] * len(rates))
                        c[0].markdown(f"`{iss.hsn}`")
                        for k, rt in enumerate(rates):
                            c[1 + k].text_input(f"{rt}% →", value=iss.hsn,
                                                key=f"mr_{iss.hsn}_{rt}", max_chars=6)
                applied = st.form_submit_button("✔ Apply corrections & continue", type="primary")
            if applied:
                # Accumulate across rounds — fixing wrong lengths creates new 6-digit
                # codes that may themselves be multi-rate, so this form is answered over
                # a few clicks. Rebuilding `corr` fresh each time would drop the earlier
                # length fixes and loop forever, so we MERGE onto the existing overrides.
                corr = state.get("hsn_corrections") or {}
                corr.setdefault("remaps", {})
                corr.setdefault("rate_fixes", {})
                for iss in fmt_issues:
                    v = (st.session_state.get(f"hf_{iss.hsn}") or "").strip()
                    if v:
                        corr["remaps"][iss.hsn] = v
                for iss in mr_open:
                    changed = False
                    for rt in sorted(iss.rates):
                        v = (st.session_state.get(f"mr_{iss.hsn}_{rt}") or "").strip()
                        if v and v != iss.hsn:
                            corr["rate_fixes"][(iss.hsn, str(rt.normalize()))] = v
                            changed = True
                    if not changed:                        # left as-is → accept, stop nagging
                        accepted.add(iss.hsn)
                if pick != _hdigits:                       # digit length is a stable policy
                    save_company(conn, dc.replace(active, hsn_digits=str(pick)))
                state["hsn_accepted_multirate"] = accepted
                state["hsn_corrections"] = corr
                run_process()                              # ONE re-parse, applies via overrides
                st.rerun()
        elif mr_all:
            st.caption(f"✅ HSN OK — {len(mr_all)} HSN(s) legitimately carry two rates (kept).")

        # ---- New / changed items — confirm to remember (after the HSN check) ----
        if r.divergences:
            st.markdown("##### New / changed items — confirm to remember")
            show_table([{
                "kind": d.kind, "item": d.stock_name, "HSN": d.report_hsn,
                "rate": float(d.report_rate),
                "was": f"{d.master_hsn or ''} @{d.master_rate or ''}",
            } for d in r.divergences], use_container_width=True, hide_index=True)
            if st.button("✔ Confirm all new items (remember for future months)"):
                run_process(seed=True)
                st.success("Items seeded into the master.")
                st.rerun()

        # Item master editors
        with st.expander("Update Stock Name / HSN (item master)"):
            im = ItemMaster(conn, active)
            rows = conn.execute(
                "SELECT im.item_key, im.tally_stock_name, ia.hsn, ia.gst_rate "
                "FROM item_master im LEFT JOIN item_attribute ia "
                "ON im.company_id=ia.company_id AND im.item_key=ia.item_key "
                "WHERE im.company_id=? ORDER BY im.tally_stock_name", (active.company_id,),
            ).fetchall()
            show_table([dict(item_key=x["item_key"], name=x["tally_stock_name"],
                               hsn=x["hsn"], rate=x["gst_rate"]) for x in rows],
                         use_container_width=True, hide_index=True, height=240)

        if r.blocked:
            st.warning("⚠️ Unresolved item/HSN issues remain — resolve above, or override "
                       "in **Aggregate + Reconcile**.")
        else:
            st.success("✅ All items resolved — ready to build in **Aggregate + Reconcile**.")

# ============================ CUSTOMIZE MASTER ================================
if step == "customize":
    next_step_button()
    st.subheader("Customize Master — names, toggles & policies (per company)")
    if not active:
        st.info("Select a company.")
    else:
        # Connected: show each configured master against Tally, with Create buttons
        # (must sit OUTSIDE the form below — forms only allow their submit button).
        if CONNECTED:
            masters_status_panel(active)
        with st.form("customize"):
            st.markdown("**Party ledgers**")
            p = st.columns(3)
            amazon = p[0].text_input("Amazon", active.party.amazon)
            meesho = p[1].text_input("Meesho", active.party.meesho)
            flipkart = p[2].text_input("Flipkart", active.party.flipkart)
            st.markdown("**Sales & tax ledgers**")
            s = st.columns(3)
            local = s[0].text_input("Sales GST Local", active.sales_ledgers.local)
            inter = s[1].text_input("Sales GST Interstate", active.sales_ledgers.interstate)
            roundoff = s[2].text_input("Roundoff ledger", active.roundoff_ledger)
            t = st.columns(3)
            cgst = t[0].text_input("CGST", active.tax_ledgers.cgst)
            sgst = t[1].text_input("SGST", active.tax_ledgers.sgst)
            igst = t[2].text_input("IGST", active.tax_ledgers.igst)
            st.markdown("**Voucher types** — must match the names in Tally "
                        "(create them from the Generate tab if missing)")
            v = st.columns(4)
            vt_sales = v[0].text_input("Sales", active.voucher_types.sales)
            vt_ret = v[1].text_input("Return", active.voucher_types.ret)
            vt_cn = v[2].text_input("Credit Note", active.voucher_types.credit_note)
            vt_dn = v[3].text_input("Debit Note", active.voucher_types.debit_note)
            st.markdown("**Unit & cashback**")
            u = st.columns(3)
            unit_name = u[0].text_input("Unit name", active.unit_name)
            unit_uqc = u[1].text_input("Unit UQC", active.unit_uqc)
            cb_prefix = u[2].text_input("Cashback ledger prefix", active.cashback_ledger_prefix)
            st.markdown("**Strategy & policies**")
            q = st.columns(3)
            strat = q[0].selectbox("Stock name strategy", ["sku", "hsn", "product"],
                                   index=["sku", "hsn", "product"].index(active.stock_name_strategy))
            vdate = q[1].selectbox("Voucher date", ["order_date", "report_month"],
                                   index=0 if active.voucher_date_policy == "order_date" else 1)
            rdate = q[2].selectbox("Return date", ["cancel_return_date", "order_date"],
                                   index=0 if active.return_date_policy == "cancel_return_date" else 1)
            b2cl = st.text_input(
                "B2C-Large split threshold (₹) — aggregated mode",
                value=str(active.b2cl_threshold),
                help="Inter-state aggregated vouchers above this invoice value are split "
                     "so Tally files them as B2C Small (Table 7), not B2C Large. GST limit "
                     "is ₹1,00,000. Set 0 to disable splitting.")
            if st.form_submit_button("Save configuration"):
                import dataclasses as dc
                b2cl_clean = "".join(ch for ch in (b2cl or "") if ch.isdigit()) or "0"
                nc = dc.replace(
                    active,
                    party=dc.replace(active.party, amazon=amazon, meesho=meesho, flipkart=flipkart),
                    sales_ledgers=dc.replace(active.sales_ledgers, local=local, interstate=inter),
                    tax_ledgers=dc.replace(active.tax_ledgers, cgst=cgst, sgst=sgst, igst=igst),
                    voucher_types=dc.replace(active.voucher_types, sales=vt_sales, ret=vt_ret,
                                             credit_note=vt_cn, debit_note=vt_dn),
                    roundoff_ledger=roundoff, stock_name_strategy=strat,
                    unit_name=unit_name, unit_uqc=unit_uqc, cashback_ledger_prefix=cb_prefix,
                    voucher_date_policy=vdate, return_date_policy=rdate, b2cl_threshold=b2cl_clean,
                )
                save_company(conn, nc)
                st.success("Saved. Re-process to apply.")

# ==================== AGGREGATE + RECONCILE (STATE-WISE) ======================
if step == "aggregate":
    next_step_button()
    st.subheader("Aggregate + Reconcile — state-wise vouchers")
    st.caption("One consolidated voucher per **(platform, state)** for the month: "
               "every HSN's sales, returns and Flipkart cashback are netted (plus/minus) "
               "into a single stock line, tax recomputed as round(net × rate). "
               "Net-negative HSNs go to a per-state **eCom Credit Note**.")
    if not active:
        st.info("Select a company in the sidebar.")
    else:
        # ---- per-platform aggregate reports for reconciliation ----
        with st.container(border=True):
            st.markdown("##### Aggregate reports (optional) — reconcile vs marketplace GSTR")
            st.caption("Drop each marketplace's **raw GSTR-1 report** — Amazon GSTR-1 "
                       "workbook (`B2C Small`/`Large`), Flipkart GSTR (`Section 7(A)(2)` "
                       "+ `7(B)(2)`) — and we build the **(state, rate)** reference "
                       "automatically (B2C only, filtered to this GSTIN). A hand-built "
                       "(state, rate) CSV also works. **Meesho needs no file — it's "
                       "auto-built from the TCS files you already uploaded.**")
            report_download_help("aggregate")

            # Sample templates for the manual-CSV alternative.
            st.caption("📄 Manual-CSV templates (if you prefer to build them yourself):")
            scols = st.columns(len(AGG_SAMPLES))
            for (ch, label, path), col in zip(AGG_SAMPLES, scols):
                if path.exists():
                    col.download_button(f"⬇ {label} sample", path.read_bytes(),
                                        file_name=path.name, mime="text/csv",
                                        key=f"agg_sample_{ch}")

            AGG_PLATFORMS = [("flipkart", "Flipkart GSTR / CSV"),
                             ("amazon", "Amazon GSTR-1 / CSV"),
                             ("meesho", "Meesho CSV (optional — auto by default)")]
            acols = st.columns(3)
            for (ch, label), col in zip(AGG_PLATFORMS, acols):
                au = col.file_uploader(label, type=["csv", "xlsx", "xls"], key=f"agg_up_{ch}")
                if au is not None:
                    prev = state["aggregate_uploads"].get(ch)
                    if not prev or prev.get("file_id") != au.file_id:
                        tmp = os.path.join(tempfile.gettempdir(), f"ecomsetu_agg_{ch}_{au.name}")
                        with open(tmp, "wb") as f:
                            f.write(au.getbuffer())
                        state["aggregate_uploads"][ch] = dict(path=tmp, name=au.name, file_id=au.file_id)
                        state["agg_result"] = None
                u = state["aggregate_uploads"].get(ch)
                if u:
                    col.caption(f"`{u['name']}`")
                    if col.button("Remove", key=f"agg_rm_{ch}"):
                        state["aggregate_uploads"].pop(ch, None)
                        state["agg_result"] = None
                        st.rerun()

        # Single action — always auto-seeds any new items so the build never
        # blocks on unseen (item, HSN) pairs.
        if st.button("🧮 Build aggregated vouchers", type="primary"):
            run_aggregate(seed=True)

        ar = state["agg_result"]
        if ar:
            from collections import Counter as _C
            by_type = _C(v.vch_type for v in ar.vouchers)
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Vouchers", len(ar.vouchers))
            m2.metric("Sales", by_type.get("eCom Sales", 0))
            m3.metric("Credit Notes", by_type.get("eCom Credit Note", 0))
            m4.metric("HSN rows", len(ar.rows))

            _split = [v for v in ar.vouchers if v.vch_number.rstrip("/C")[-2:-1] == "-"]
            _thr = str(active.b2cl_threshold)
            if _split and _thr not in ("0", ""):
                st.caption(f"🧾 {len(_split)} sub-voucher(s) created by the B2C-Large split "
                           f"(inter-state vouchers kept under ₹{int(_thr):,} → filed as B2C "
                           "Small, Table 7). Tune the threshold in **Customize Master**.")

            if ar.divergences or ar.hsn_issues:
                st.warning(f"{len(ar.divergences)} new item(s), {len(ar.hsn_issues)} HSN issue(s) — "
                           "resolve in **Manage Data** (or use *Build + auto-seed*).")

            # ---- health checks (folded-in reconciliation) — safe when all green ----
            _ii = ar.invariant_issues
            checks = [
                ("Duplicate voucher numbers (per type)",
                 not any(i.kind == "duplicate_number" for i in _ii)),
                ("GST mode correctness (no local+IGST / interstate+CGST)",
                 not any(i.kind in ("local_with_igst", "interstate_with_cgst_sgst") for i in _ii)),
                ("Every voucher balances", not any(i.kind == "imbalance" for i in _ii)),
                ("Tax present where taxable", not any(i.kind == "taxable_no_tax" for i in _ii)),
                ("Item / HSN queue clear", not ar.blocked),
            ]
            st.markdown("##### Health checks — safe to generate when all green")
            st.markdown("  \n".join(f"{'✅' if ok else '❌'} {label}" for label, ok in checks))

            # Date-window check (§8): vouchers dated outside the filing month post to a
            # different GST period.
            try:
                yr, mo = (int(x) for x in state["period"].split("-"))
                from datetime import date as _d
                _start = _d(yr, mo, 1)
                _end = _d(yr + (mo == 12), (mo % 12) + 1, 1)
                outside = [v for v in ar.vouchers if not (_start <= v.date < _end)]
            except Exception:
                outside = []
            if outside:
                st.warning(
                    f"🗓️ {len(outside)} voucher(s) fall **outside {state['period']}** "
                    "(dates from another month). Set **Voucher date = report_month** in "
                    "**Customize Master** to pull them in, or confirm with your CA."
                )
            else:
                st.caption(f"✅ All vouchers dated within {state['period']}.")

            # ---- reconciliation vs aggregate reports ----
            if state["aggregate_uploads"]:
                st.markdown("##### Reconciliation vs aggregate reports")
                # Per-platform month totals first — the "is the whole month close?" view.
                sums = ar.platform_summaries
                show_table([{
                    "Platform": s.channel,
                    "Status": "✅ ok" if s.status == "ok" else "⚠️ off",
                    "Ours (month total ₹)": amt(s.ours_total),
                    "Aggregate total ₹": amt(s.ref_total),
                    "Δ total ₹": delta(s.total_diff),
                    "Rows": s.n_rows, "Row mismatches": s.n_mismatch,
                } for s in sums], hide_index=True, use_container_width=True)

                mism = ar.recon_mismatches
                if not mism:
                    st.success(f"✅ All {len(ar.recon)} (platform, state, rate) rows match "
                               f"within ₹{float(VALUE_TOL):.0f}.")
                else:
                    st.error(f"⚠️ {len(mism)} (platform, state, rate) row discrepancy(ies) "
                             "— shown first:")

                _STAT = {"ok": "✅ ok", "mismatch": "⚠️ mismatch",
                         "missing_in_ref": "◑ only in ours", "missing_in_ours": "◐ only in report"}
                show_table([{
                    "Platform": r.channel, "State": r.state, "Rate %": f"{float(r.rate):g}",
                    "Status": _STAT.get(r.status, r.status),
                    "Ours (taxable ₹)": amt(r.ours_value),
                    "Aggregate ₹": amt(r.ref_value),
                    "Δ ₹": delta(r.value_diff),
                } for r in ar.recon[:2000]], hide_index=True, use_container_width=True)

                # Full table for manual reconciliation in Excel (raw 2-dp numbers).
                import csv as _csv, io as _io
                _buf = _io.StringIO(); _w = _csv.writer(_buf)
                _w.writerow(["Platform", "State", "Rate%", "Status",
                             "Ours_taxable", "Aggregate", "Delta"])
                for r in ar.recon:
                    _w.writerow([r.channel, r.state, f"{float(r.rate):g}", r.status,
                                 f"{float(r.ours_value):.2f}",
                                 "" if r.ref_value is None else f"{float(r.ref_value):.2f}",
                                 "" if r.value_diff is None else f"{float(r.value_diff):.2f}"])
                st.download_button("⬇ Download reconciliation (CSV)", _buf.getvalue().encode(),
                                   file_name=f"reconciliation_{state['period']}.csv",
                                   mime="text/csv", key="recon_dl")
            else:
                st.info("Upload one or more aggregate reports above to check for discrepancies.")

            # ---- aggregated rows ----
            with st.expander(f"Aggregated rows ({len(ar.rows)}) — per (platform, state, HSN)"):
                show_table([{
                    "Platform": r.channel, "State": r.state, "HSN": r.hsn,
                    "Rate %": f"{float(r.rate):g}", "Net qty": f"{float(r.qty):,.0f}",
                    "Net value ₹": amt(r.taxable), "Tax ₹": amt(r.tax),
                    "Cashback?": "Y" if r.has_cashback else "",
                } for r in ar.rows[:2000]], hide_index=True, use_container_width=True)

            if ar.invariant_issues:
                with st.expander(f"{len(ar.invariant_issues)} invariant issue(s)"):
                    show_table([dict(number=i.vch_number, type=i.vch_type, kind=i.kind, detail=i.detail)
                                  for i in ar.invariant_issues[:500]], hide_index=True, use_container_width=True)

            # ---- download ----
            st.divider()
            voucher_type_setup(active, key="vt_setup_agg")
            _hsn_block = any(i.kind == "hsn_format" for i in ar.hsn_issues)
            block_recon = bool(state["aggregate_uploads"]) and bool(ar.recon_mismatches)
            override = st.checkbox("Override — generate despite discrepancies / item issues",
                                   value=not (ar.blocked or block_recon), key="agg_override",
                                   disabled=_hsn_block)
            can = (not _hsn_block) and ((not ar.blocked and not block_recon) or override)
            if _hsn_block:
                st.error("⛔ Fix the flagged **wrong-length HSN** codes in **Manage Data → HSN "
                         "check** before generating.")
            elif not can:
                st.error("Blocked by discrepancies or unresolved item issues. Tick override to force.")
            if st.button("📤 Generate aggregated XML", type="primary",
                         disabled=not can or not ar.vouchers):
                masters = collect_masters(ar.vouchers, active)
                fname = (f"{active.tally_name.replace(' ', '_')}_{active.gstin}_"
                         f"{state['period']}_aggregated.xml")
                out_path = os.path.join(tempfile.gettempdir(), fname)
                with open(out_path, "w", encoding="utf-8") as f:
                    write_envelope(f, active, ar.vouchers, masters)
                record_exported(conn, active.company_id, ar.vouchers, state["period"])
                with open(out_path, "rb") as f:
                    st.download_button("⬇ Download " + fname, f, file_name=fname,
                                       mime="application/xml")
                st.success(f"Generated {len(ar.vouchers)} aggregated vouchers → recorded in export log.")
            # Connected? push straight into Tally (creates only the missing masters).
            if CONNECTED and can:
                import_to_tally(active, ar.vouchers, state["period"], key="imp_agg")

# ============================ TALLY CONNECT ===================================
if step == "connect":
    next_step_button()
    st.subheader("Tally Connect — import straight into a running Tally")
    st.caption("Enable Tally's HTTP server once: **Gateway of Tally → F1 Help → "
               "Settings → Connectivity → 'TallyPrime acts as Server', port 9000**. "
               "Then set the address below — `localhost` if Tally is on this PC, or "
               "the Tally machine's IP if it's another device on your Wi-Fi.")
    from core.tally.discover import local_ip
    st.info(f"This machine (base system) IP: **{local_ip()}**  ·  "
            f"current target: **{state['tally_host']}:{int(state['tally_port'])}**")

    cc = st.columns([3, 1, 2])
    state["tally_host"] = cc[0].text_input("Tally host / IP", state["tally_host"])
    state["tally_port"] = int(cc[1].number_input("Port", value=int(state["tally_port"]),
                                                 step=1, min_value=1, max_value=65535))
    if cc[2].button("🔌 Test connection", type="primary"):
        from core.tally.connector import ping
        pr = ping(state["tally_host"], int(state["tally_port"]), timeout=5)
        if pr.reachable:
            st.success(f"Connected to Tally at {state['tally_host']}:{int(state['tally_port'])}.")
            st.write("Open companies: " + (", ".join(pr.companies) or "—"))
            if active and active.tally_name not in pr.companies:
                st.warning(f"Active company **{active.tally_name}** is not open in Tally — "
                           "open it there before importing.")
        else:
            st.error(f"Not reachable: {pr.error}")

    st.divider()
    st.markdown("##### Find Tally on the network")
    st.caption("Scan this Wi-Fi/LAN for a device running Tally's HTTP server — handy "
               "when Tally is on another PC. Scans your `/24` subnet on the port above.")
    if st.button("📡 Scan network for Tally"):
        from core.tally.discover import scan
        with st.spinner("Scanning the local subnet (a few seconds)…"):
            state["tally_scan"] = scan(port=int(state["tally_port"]))
    res = state["tally_scan"]
    if res:
        st.caption(f"Scanned {res.scanned} hosts on {res.base_ip}/24 — found "
                   f"**{len(res.hosts)}** Tally server(s).")
        for h in res.hosts:
            hc = st.columns([4, 1])
            hc[0].markdown(f"**{h.ip}:{h.port}** — companies: {', '.join(h.companies) or '—'}")
            if hc[1].button("Use this", key=f"use_{h.ip}"):
                state["tally_host"] = h.ip
                state["tally_port"] = h.port
                st.rerun()

# ============================ HISTORY =========================================
if step == "history":
    st.subheader("Export history & audit")

    # ---- Application logs (this session; dated folders, auto-pruned) ----
    from core.log import tail as _log_tail, log_path as _log_path, recent_sessions
    with st.expander("🧾 Logs — every step (this session)", expanded=False):
        lines = _log_tail(400)
        st.caption(f"Session log: `{_log_path()}`  ·  older sessions auto-pruned "
                   "(7 days / 20 MB).")
        if lines:
            errs = [ln for ln in lines if "| ERROR" in ln]
            if errs:
                st.error(f"{len(errs)} error line(s) this session:")
                st.code("\n".join(errs[-20:]), language="log")
            st.code("\n".join(lines[-200:]), language="log")
            st.download_button("⬇ Download this session's log", "\n".join(lines).encode(),
                               file_name=_log_path().name, mime="text/plain")
        else:
            st.caption("No logs yet.")
        sessions = recent_sessions(15)
        if len(sessions) > 1:
            st.caption("Recent sessions:")
            for f in sessions:
                sc = st.columns([4, 1])
                sc[0].markdown(f"`{f.parent.name}/{f.name}` · {f.stat().st_size:,} B")
                sc[1].download_button("⬇", f.read_bytes(), file_name=f.name,
                                      mime="text/plain", key=f"log_{f}")

    # ---- Clear cached data (item master, HSN mappings, export log, memory) ----
    with st.expander("🧹 Clear cached data / memory"):
        st.caption("The item master (stock items + their HSN & rate), remembered "
                   "HSN conversions and the export log persist in the database between "
                   "months. Clear them here for a clean slate.")
        # in-memory session cache
        if st.button("Clear in-memory cache (uploads, results, fetched masters)"):
            for k in ("uploads", "aggregate_uploads", "result", "agg_result",
                      "_masters_cache", "hsn_corrections", "tally_scan"):
                state[k] = {} if k in ("uploads", "aggregate_uploads") else None
            st.success("Session cache cleared.")
            st.rerun()
        if active:
            from core.store.reset import data_summary, clear_company_data, reset_all
            summ = data_summary(conn, active.company_id)
            st.markdown(f"**{active.tally_name}** stored rows: "
                        + " · ".join(f"{t.split('_')[0]} {n}" for t, n in summ.items() if n))
            cc = st.columns(2)
            lrn = cc[0].checkbox("Item master + HSN mappings", value=True, key="clr_learned")
            exp = cc[1].checkbox("Export log + voucher numbers", value=False, key="clr_export")
            cf = st.checkbox(f"Yes, delete the ticked data for {active.tally_name}", key="clr_cf")
            if st.button("🗑 Clear this company's data", disabled=not (cf and (lrn or exp))):
                from core.log import log as _log
                n = clear_company_data(conn, active.company_id, learned=lrn, exports=exp)
                _log("data.clear_company", company=active.company_id, rows=n, learned=lrn, exports=exp)
                state["result"] = None
                state["agg_result"] = None
                st.success(f"Cleared {n:,} rows for {active.tally_name}.")
                st.rerun()
        st.divider()
        cfa = st.checkbox("Yes, reset ALL learned + export data (every company)", key="clr_all_cf")
        if st.button("🗑 Reset ALL data (keep company configs)", disabled=not cfa):
            from core.store.reset import reset_all
            from core.log import log as _log
            n = reset_all(conn, keep_companies=True)
            _log("data.reset_all", rows=n)
            for k in ("result", "agg_result", "_masters_cache", "hsn_corrections"):
                state[k] = None
            st.success(f"Reset complete — {n:,} rows removed. Company configs kept.")
            st.rerun()

    # ---- Clear a month's eCom vouchers IN TALLY (connected; for tool-switch) ----
    if CONNECTED and active:
        with st.expander("🧹 Clear a month in Tally (delete this app's voucher types)"):
            st.caption("Deletes **eCom Sales / Return / Credit Note / Debit Note** "
                       "vouchers for the selected month from Tally — use before "
                       "re-importing if a month was booked by another tool. Other "
                       "voucher types are never touched. This is irreversible; keep a "
                       "Tally backup.")
            st.markdown(f"Target: **{active.tally_name}** · month **{state['period']}** · "
                        f"Tally `{state['tally_host']}:{int(state['tally_port'])}`")
            vtset = {active.voucher_types.sales, active.voucher_types.ret,
                     active.voucher_types.credit_note, active.voucher_types.debit_note}
            cA, cB = st.columns(2)
            if cA.button("🔍 Count in Tally", key="clr_count"):
                from core.tally.connector import month_vouchers
                from core.log import log
                frm, to = _period_range(state["period"])
                items = month_vouchers(state["tally_host"], int(state["tally_port"]),
                                       active.tally_name, frm, to, vch_types=vtset)
                state["_clear_items"] = items
                log("clear.count", company=active.tally_name, period=state["period"], found=len(items))
            items = state.get("_clear_items")
            if items is not None:
                from collections import Counter as _Ctr
                st.write(f"Found **{len(items)}** eCom vouchers in {state['period']}: "
                         + ", ".join(f"{t}={n}" for t, n in _Ctr(i['vtype'] for i in items).items()) or "—")
                confirm = st.checkbox(f"Yes, permanently delete these {len(items)} vouchers from Tally",
                                      key="clr_confirm")
                if cB.button("🗑 Delete from Tally", type="primary",
                             disabled=not (items and confirm), key="clr_do"):
                    from core.tally.connector import delete_vouchers
                    from core.tally.xml_writer import tally_remote_id
                    from core.log import log, log_exception
                    try:
                        # delete by our deterministic REMOTEID (only our imports match)
                        for it in items:
                            it["remoteid"] = tally_remote_id(active.gstin, it["vtype"], it["number"])
                        bar = st.progress(0.0, text="Deleting…")
                        BATCH, deleted, errs = 200, 0, 0
                        for i in range(0, len(items), BATCH):
                            chunk = items[i:i + BATCH]
                            res = delete_vouchers(state["tally_host"], int(state["tally_port"]),
                                                  active.tally_name, chunk)
                            deleted += res.deleted or res.altered
                            errs += res.errors + res.exceptions
                            bar.progress(min(i + BATCH, len(items)) / len(items),
                                         text=f"Deleting {min(i+BATCH,len(items))}/{len(items)}…")
                            log("clear.batch", n=i // BATCH + 1, deleted=res.deleted, errors=res.errors)
                        state["_clear_items"] = None
                        log("clear.done", deleted=deleted, errors=errs)
                        (st.success(f"✓ Deleted {deleted} vouchers from Tally.") if errs == 0
                         else st.error(f"Deleted {deleted} with {errs} error(s) — see Logs."))
                    except Exception as e:  # noqa: BLE001
                        log_exception("clear.failed", e, company=active.tally_name)
                        st.error(f"Delete failed: {e} (logged).")

    if active:
        log = export_log(conn, active.company_id)
        if log:
            show_table([dict(period=x["period"], type=x["vch_type"], count=x["n"], first_at=x["at"])
                          for x in log], hide_index=True, use_container_width=True)
        else:
            st.caption("No exports recorded yet.")

        # ---- Delete a month's data (to re-compute from scratch) ----
        st.markdown("##### Delete a month's data (to re-compute)")
        st.caption("Clears that month's export log + Meesho invoice numbers so a "
                   "re-upload generates fresh. The item master and other months are kept.")
        periods = exported_periods(conn, active.company_id)
        if not periods:
            st.caption("Nothing recorded to delete.")
        for period, cnt in periods:
            cc = st.columns([3, 2, 2])
            cc[0].markdown(f"**{period}** — {cnt:,} vouchers recorded")
            confirm = cc[1].checkbox("confirm", key=f"cf_{period}")
            if cc[2].button("🗑 Delete month", key=f"delmon_{period}", disabled=not confirm):
                res = delete_month(conn, active.company_id, period)
                if state.get("period") == period:
                    state["result"] = None
                st.success(f"Deleted {period}: {res['exported_removed']:,} export "
                           f"rows + {res['numbers_removed']:,} Meesho numbers. "
                           f"Re-upload to recompute.")
                st.rerun()
        audit = conn.execute("SELECT ts, item_key, action, detail FROM audit_log "
                             "WHERE company_id=? ORDER BY ts DESC LIMIT 200",
                             (active.company_id,)).fetchall()
        if audit:
            with st.expander("Item-master change log"):
                show_table([dict(ts=a["ts"], item=a["item_key"], action=a["action"], detail=a["detail"])
                              for a in audit], hide_index=True, use_container_width=True)
