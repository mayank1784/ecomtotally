"""Ed25519 signature primitives — pure Python, zero dependencies.

Vendored from the reference implementation in RFC 8032 (§6, "Python
illustration"), itself derived from D. J. Bernstein's public-domain ed25519.py.
We keep it in-tree so the shipped app has NO binary crypto dependency (important
for the offline Windows package) and can *verify* licenses without OpenSSL.

Only `verify()` runs inside the distributed app; `sign()`/`publickey_from_seed()`
run in the vendor's license-generator (`scripts/make_license.py`) — the private
seed never ships. Validated against the RFC 8032 test vectors in
`tests/test_license.py`.

Security note: this is a *standard* algorithm (Ed25519), not a home-grown scheme.
Verification processes only public data (public key + signature), so the usual
"constant-time" concern for secret-dependent branches does not apply here.
"""

from __future__ import annotations

import hashlib

# Curve constants (Ed25519).
_b = 256
_p = 2 ** 255 - 19                                   # field prime
_L = 2 ** 252 + 27742317777372353535851937790883648493  # group order
_d = (-121665 * pow(121666, _p - 2, _p)) % _p
_I = pow(2, (_p - 1) // 4, _p)


def _sha512(m: bytes) -> bytes:
    return hashlib.sha512(m).digest()


def _inv(x: int) -> int:
    return pow(x, _p - 2, _p)


def _xrecover(y: int) -> int:
    xx = (y * y - 1) * _inv(_d * y * y + 1)
    x = pow(xx, (_p + 3) // 8, _p)
    if (x * x - xx) % _p != 0:
        x = (x * _I) % _p
    if x % 2 != 0:
        x = _p - x
    return x


_By = (4 * _inv(5)) % _p
_Bx = _xrecover(_By) % _p
_B = (_Bx, _By)                                      # base point


def _edwards_add(P, Q):
    x1, y1 = P
    x2, y2 = Q
    denom = _d * x1 * x2 * y1 * y2
    x3 = (x1 * y2 + x2 * y1) * _inv(1 + denom)
    y3 = (y1 * y2 + x1 * x2) * _inv(1 - denom)
    return (x3 % _p, y3 % _p)


def _scalarmult(P, e: int):
    """Iterative double-and-add; neutral element is (0, 1)."""
    Q = (0, 1)
    while e > 0:
        if e & 1:
            Q = _edwards_add(Q, P)
        P = _edwards_add(P, P)
        e >>= 1
    return Q


def _bit(h: bytes, i: int) -> int:
    return (h[i // 8] >> (i % 8)) & 1


def _encodeint(y: int) -> bytes:
    return y.to_bytes(32, "little")


def _encodepoint(P) -> bytes:
    x, y = P
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def _hint(m: bytes) -> int:
    return int.from_bytes(_sha512(m), "little")


def _secret_scalar(seed: bytes) -> int:
    h = _sha512(seed)
    a = 2 ** 254 + sum(2 ** i * _bit(h, i) for i in range(3, 254))
    return a, h


def publickey_from_seed(seed: bytes) -> bytes:
    """32-byte public key for a 32-byte private seed."""
    if len(seed) != 32:
        raise ValueError("seed must be 32 bytes")
    a, _h = _secret_scalar(seed)
    return _encodepoint(_scalarmult(_B, a))


def sign(message: bytes, seed: bytes, public_key: bytes | None = None) -> bytes:
    """64-byte Ed25519 signature over `message` (vendor side only)."""
    if len(seed) != 32:
        raise ValueError("seed must be 32 bytes")
    a, h = _secret_scalar(seed)
    pk = public_key if public_key is not None else _encodepoint(_scalarmult(_B, a))
    r = _hint(h[32:64] + message)
    R = _scalarmult(_B, r)
    S = (r + _hint(_encodepoint(R) + pk + message) * a) % _L
    return _encodepoint(R) + _encodeint(S)


def _isoncurve(P) -> bool:
    x, y = P
    return (-x * x + y * y - 1 - _d * x * x * y * y) % _p == 0


def _decodepoint(s: bytes):
    y = int.from_bytes(s, "little") & ((1 << 255) - 1)
    x = _xrecover(y)
    if (x & 1) != _bit(s, 255):
        x = _p - x
    P = (x, y)
    if not _isoncurve(P):
        raise ValueError("point is not on curve")
    return P


def verify(signature: bytes, message: bytes, public_key: bytes) -> bool:
    """True iff `signature` is a valid Ed25519 signature of `message` under
    `public_key`. Never raises for malformed input — returns False instead."""
    try:
        if len(signature) != 64 or len(public_key) != 32:
            return False
        R = _decodepoint(signature[:32])
        A = _decodepoint(public_key)
        S = int.from_bytes(signature[32:64], "little")
        if S >= _L:
            return False
        h = _hint(signature[:32] + public_key + message)
        return _scalarmult(_B, S) == _edwards_add(R, _scalarmult(A, h))
    except (ValueError, IndexError):
        return False
