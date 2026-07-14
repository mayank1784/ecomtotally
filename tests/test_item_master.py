"""P1: item master + divergence detection against the June data."""

from __future__ import annotations

import os
import sqlite3

import pytest

from core.store.db import connect
from core.config import resolve_company
from core.master.item_master import ItemMaster, derive_item
from core.parsers.amazon_b2c import parse_amazon_b2c
from core.parsers.meesho import parse_meesho_sales, parse_meesho_returns
from core.parsers.flipkart_sales import parse_flipkart_sales
from tests.fixtures import (
    AMAZON_CSV, MEESHO_SALES, MEESHO_RETURNS, FLIPKART_XLSX, GSTIN_DELHI,
)

pytestmark = pytest.mark.skipif(
    not os.path.exists(AMAZON_CSV), reason="June 2026 fixtures not present"
)


def _all_inventory_lines():
    g = GSTIN_DELHI
    return (
        parse_amazon_b2c(AMAZON_CSV, g)
        + parse_meesho_sales(MEESHO_SALES, g)
        + parse_meesho_returns(MEESHO_RETURNS, g)
        + parse_flipkart_sales(FLIPKART_XLSX, g)
    )


def test_seed_then_clean():
    conn = connect(":memory:")
    company = resolve_company(GSTIN_DELHI)
    assert company is not None and company.tally_name == "Jain Enterprises"
    im = ItemMaster(conn, company)
    lines = _all_inventory_lines()

    # first pass: everything is a new item
    div = im.detect(lines)
    assert all(d.kind == "new_item" for d in div)
    assert len(div) > 0

    seeded = im.auto_seed_new_items(lines)
    assert seeded == len(div)

    # second pass: fully resolved, nothing queued
    assert im.detect(lines) == []


def test_meesho_one_hsn_per_stock_item():
    """The core §4 fix: each Meesho stock item must hold exactly one HSN."""
    conn = connect(":memory:")
    company = resolve_company(GSTIN_DELHI)
    im = ItemMaster(conn, company)
    lines = parse_meesho_sales(MEESHO_SALES, GSTIN_DELHI)
    im.auto_seed_new_items(lines)

    rows = conn.execute(
        "SELECT item_key, GROUP_CONCAT(DISTINCT hsn) hsns FROM item_attribute "
        "GROUP BY item_key"
    ).fetchall()
    meesho_items = [r for r in rows if r["item_key"].startswith("MEESHO-")]
    assert meesho_items, "expected Meesho stock items"
    for r in meesho_items:
        assert "," not in r["hsns"], f"{r['item_key']} mixes HSNs: {r['hsns']}"


def test_rate_change_surfaces_as_new_item():
    # Items are keyed by (channel, HSN, rate), so a rate change is a *new* key
    # and surfaces as new_item (for confirmation); the one-rate-per-HSN conflict
    # is caught separately by validate_hsn.
    from decimal import Decimal
    conn = connect(":memory:")
    company = resolve_company(GSTIN_DELHI)
    im = ItemMaster(conn, company)
    lines = parse_meesho_sales(MEESHO_SALES, GSTIN_DELHI)
    im.auto_seed_new_items(lines)
    assert im.detect(lines) == []                       # all seeded -> quiet

    victim = next(l for l in lines if l.channel == "meesho")
    key_before, _, _ = derive_item(victim, company)
    victim.gst_rate = victim.gst_rate + Decimal("1")    # new rate -> new key
    key_after, _, _ = derive_item(victim, company)
    assert key_after != key_before
    div = im.detect([victim])
    assert any(d.kind == "new_item" and d.item_key == key_after for d in div)
