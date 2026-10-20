"""
Ed25519 signatures, in plain Python, with nothing to install.

WHY THIS EXISTS
ParaIQ can update, repair and REMOVE itself on a client's PC, from the supplier's
side, with nobody there. That power has to belong to one person only. Every
update package and every order is signed with a private key that never leaves the
supplier's own computer, and every installed copy carries only the matching
PUBLIC key. So a hacked Worker, a hacked admin page, or a stolen licence key
cannot make a client's PC install or delete anything: without the private key
nothing verifies.

WHY NOT A LIBRARY
The updater runs as a background service from the bundled interpreter, which has
only what build.py put in it. A signature check that needs a package which fails
to install - or is quarantined by antivirus - would mean updates silently stop
working. This is the reference algorithm of RFC 8032 section 6, which fits on a
page. It is checked against the RFC's own test vectors and against the
`cryptography` package (tests only) by installer/updater/updater_test.py.

SPEED. About a tenth of a second per signature in pure Python. Verification runs
once per update or order, never per request.

THE PRIVATE HALF (generate/sign) IS ONLY EVER USED ON THE SUPPLIER'S PC, by the
build and by the admin panel. Clients only call verify().
"""
from __future__ import annotations

import hashlib
import os

_p = 2 ** 255 - 19
_q = 2 ** 252 + 27742317777372353535851937790883648493


def _sha512(s: bytes) -> bytes:
    return hashlib.sha512(s).digest()


def _sha512_modq(s: bytes) -> int:
    return int.from_bytes(_sha512(s), "little") % _q


def _inv(x: int) -> int:
    return pow(x, _p - 2, _p)


_d = -121665 * _inv(121666) % _p
_sqrt_m1 = pow(2, (_p - 1) // 4, _p)


def _add(P, Q):
    A, B = (P[1] - P[0]) * (Q[1] - Q[0]) % _p, (P[1] + P[0]) * (Q[1] + Q[0]) % _p
    C, D = 2 * P[3] * Q[3] * _d % _p, 2 * P[2] * Q[2] % _p
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F, G * H, F * G, E * H)


def _mul(s: int, P):
    Q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            Q = _add(Q, P)
        P = _add(P, P)
        s >>= 1
    return Q


def _equal(P, Q) -> bool:
    if (P[0] * Q[2] - Q[0] * P[2]) % _p != 0:
        return False
    if (P[1] * Q[2] - Q[1] * P[2]) % _p != 0:
        return False
    return True


def _recover_x(y: int, sign: int):
    if y >= _p:
        return None
    x2 = (y * y - 1) * _inv(_d * y * y + 1)
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_p + 3) // 8, _p)
    if (x * x - x2) % _p != 0:
        x = x * _sqrt_m1 % _p
    if (x * x - x2) % _p != 0:
        return None
    if (x & 1) != sign:
        x = _p - x
    return x


_gy = 4 * _inv(5) % _p
_gx = _recover_x(_gy, 0)
_G = (_gx, _gy, 1, _gx * _gy % _p)


def _compress(P) -> bytes:
    zinv = _inv(P[2])
    x = P[0] * zinv % _p
    y = P[1] * zinv % _p
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _decompress(s: bytes):
    if len(s) != 32:
        return None
    y = int.from_bytes(s, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, x * y % _p)


def _expand(seed: bytes):
    if len(seed) != 32:
        raise ValueError("a private key is 32 bytes")
    h = _sha512(seed)
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= (1 << 254)
    return a, h[32:]


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #

def public_from_seed(seed: bytes) -> bytes:
    a, _ = _expand(seed)
    return _compress(_mul(a, _G))


def generate() -> tuple[bytes, bytes]:
    """(seed, public). The seed is the private key; keep it off every server."""
    seed = os.urandom(32)
    return seed, public_from_seed(seed)


def sign(seed: bytes, msg: bytes) -> bytes:
    a, prefix = _expand(seed)
    A = _compress(_mul(a, _G))
    r = _sha512_modq(prefix + msg)
    Rs = _compress(_mul(r, _G))
    h = _sha512_modq(Rs + A + msg)
    s = (r + h * a) % _q
    return Rs + int.to_bytes(s, 32, "little")


def verify(public: bytes, msg: bytes, signature: bytes) -> bool:
    """True only for a signature made by the private half of `public`.

    NEVER RAISES. Anything malformed - wrong lengths, a point not on the curve,
    garbage - is simply False, because the caller's only question is "may I
    trust this?" and the answer to every odd input is no.
    """
    try:
        if len(public) != 32 or len(signature) != 64:
            return False
        A = _decompress(public)
        if A is None:
            return False
        Rs = signature[:32]
        R = _decompress(Rs)
        if R is None:
            return False
        s = int.from_bytes(signature[32:], "little")
        if s >= _q:
            return False
        h = _sha512_modq(Rs + public + msg)
        return _equal(_mul(s, _G), _add(R, _mul(h, A)))
    except Exception:                                          # noqa: BLE001
        return False
