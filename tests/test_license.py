"""Offline signed licensing — crypto correctness, binding, and seat enforcement."""

from __future__ import annotations

import base64
import datetime as dt
import json
import os

import pytest

from core.license import ed25519
from core.license.fingerprint import machine_fingerprint, normalize_fingerprint
from core.license.model import License, canonical_bytes, pack_license, unpack_envelope
from core.license import verify as V


# ---- Ed25519 primitive: validate against the official RFC 8032 vector 1 ------
def test_ed25519_matches_rfc8032_vector1():
    seed = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc4"
                         "4449c5697b326919703bac031cae7f60")
    pk = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a"
                       "0ee172f3daa62325af021a68f707511a")
    sig = bytes.fromhex(
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
        "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
    assert ed25519.publickey_from_seed(seed) == pk
    assert ed25519.sign(b"", seed) == sig
    assert ed25519.verify(sig, b"", pk)
    assert not ed25519.verify(sig, b"x", pk)          # wrong message
    assert not ed25519.verify(bytes(32) + bytes(32), b"", pk)  # junk signature


# ---- a self-contained vendor keypair for the model/verify tests --------------
@pytest.fixture
def vendor(monkeypatch):
    seed = os.urandom(32)
    pub = ed25519.publickey_from_seed(seed)
    monkeypatch.setattr(V, "PUBLIC_KEY_HEX", pub.hex())

    def issue(machines, edition="machine", max_machines=None,
              perpetual=True, valid_until=None, product="ecomSetu", customer="Acme"):
        mm = max_machines or (1 if edition == "machine" else len(machines))
        lic = License(license_id="ECS-TEST", customer=customer, edition=edition,
                      max_machines=mm, machines=tuple(machines),
                      issued=dt.date.today().isoformat(), perpetual=perpetual,
                      valid_until=valid_until, product=product)
        sig = ed25519.sign(canonical_bytes(lic.to_payload()), seed)
        return pack_license(lic, sig)

    return issue


FP = "A1B2-C3D4-E5F6"


def test_valid_machine_bound_license(vendor):
    raw = vendor([FP])
    st = V.verify_license_bytes(raw, fingerprint=FP)
    assert st.ok and st.seats_used == 1 and st.seats_total == 1


def test_other_machine_rejected(vendor):
    raw = vendor([FP])
    st = V.verify_license_bytes(raw, fingerprint="9999-9999-9999")
    assert not st.ok and "isn't on" in st.reason


def test_floating_binds_up_to_cap(vendor):
    m = ["A1B2-C3D4-E5F6", "1111-2222-3333", "4444-5555-6666"]
    raw = vendor(m, edition="floating", max_machines=5)
    for fp in m:
        assert V.verify_license_bytes(raw, fingerprint=fp).ok
    st = V.verify_license_bytes(raw, fingerprint="7777-8888-9999")
    assert not st.ok and st.seats_total == 5 and st.seats_used == 3


def test_payload_tamper_rejected(vendor):
    env = json.loads(vendor([FP]))
    p = bytearray(base64.b64decode(env["payload"])); p[9] ^= 1
    env["payload"] = base64.b64encode(bytes(p)).decode()
    assert not V.verify_license_bytes(json.dumps(env), fingerprint=FP).ok


def test_signature_tamper_rejected(vendor):
    env = json.loads(vendor([FP]))
    s = bytearray(base64.b64decode(env["sig"])); s[0] ^= 1
    env["sig"] = base64.b64encode(bytes(s)).decode()
    assert not V.verify_license_bytes(json.dumps(env), fingerprint=FP).ok


def test_foreign_key_forgery_rejected(vendor, monkeypatch):
    # vendor() set PUBLIC_KEY_HEX to keypair A; sign with a DIFFERENT key B.
    other = os.urandom(32)
    lic = License("X", "Bad", "floating", 99, (FP,), dt.date.today().isoformat())
    forged = pack_license(lic, ed25519.sign(canonical_bytes(lic.to_payload()), other))
    assert not V.verify_license_bytes(forged, fingerprint=FP).ok


def test_wrong_product_rejected(vendor):
    raw = vendor([FP], product="SomethingElse")
    st = V.verify_license_bytes(raw, fingerprint=FP)
    assert not st.ok and "not ecomSetu" in st.reason


def test_expiry_enforced_when_not_perpetual(vendor):
    raw = vendor([FP], perpetual=False, valid_until="2020-01-01")
    st = V.verify_license_bytes(raw, fingerprint=FP, today=dt.date(2026, 1, 1))
    assert not st.ok and "expired" in st.reason
    # still valid before expiry
    ok = V.verify_license_bytes(raw, fingerprint=FP, today=dt.date(2019, 1, 1))
    assert ok.ok


def test_install_and_load_roundtrip(vendor, tmp_path, monkeypatch):
    monkeypatch.setenv("ECOMSETU_LICENSE_DIR", str(tmp_path))
    monkeypatch.setattr(V, "machine_fingerprint", lambda: FP)
    raw = vendor([FP])
    assert V.install_license(raw).ok
    assert V.license_path().exists()
    assert V.load_installed_license().ok
    # a garbage file never gets written
    monkeypatch.setenv("ECOMSETU_LICENSE_DIR", str(tmp_path / "empty"))
    assert not V.install_license("not a license").ok


def test_fingerprint_is_stable_and_normalized():
    a, b = machine_fingerprint(), machine_fingerprint()
    assert a == b and len(a) == 14 and a.count("-") == 2
    assert normalize_fingerprint("a1b2c3d4e5f6") == "A1B2-C3D4-E5F6"
    assert normalize_fingerprint(" a1b2-c3d4-e5f6 ") == "A1B2-C3D4-E5F6"


def test_unpack_rejects_non_ed25519():
    with pytest.raises(ValueError):
        unpack_envelope(json.dumps({"alg": "rsa", "payload": "x", "sig": "y"}))
