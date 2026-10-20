#!/usr/bin/env python3
"""The signatures that decide who may update or remove a client's program.

    python updater_crypto_test.py

WHAT THIS GUARDS. If verification accepts something it should not, anyone who can
reach the Worker can install code on every client PC. If it rejects something it
should accept, updates silently stop. Both are caught here:

  1. the algorithm against the published RFC 8032 test vectors, and against the
     `cryptography` package when it is installed;
  2. verify() NEVER raises, whatever it is fed;
  3. a release signature cannot be used as an order, or the other way round;
  4. orders: wrong PC, wrong channel, expired, future-dated, tampered, a removal
     addressed to "all", an over-long life - each refused, with the reason.

TO PROVE IT CATCHES THE BUG: change a byte of RELEASE_LABEL, delete the
`install_id` comparison in check_order, or let verify() skip the s >= q test.
"""
import base64
import json
import os
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "updater"))
import ed25519 as ed          # noqa: E402
import releasefmt as rf       # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  — {detail}" if detail and not cond else ""))


print("\n-- the algorithm: RFC 8032 section 7.1 vectors -------------------")
V = [
    ("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
     "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
     "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
     "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
    ("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
     "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
     "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
     "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
]
for seed_h, pub_h, msg_h, sig_h in V[:2]:
    seed, msg = bytes.fromhex(seed_h), bytes.fromhex(msg_h)
    check(f"public key from seed ({msg_h or 'empty'})", ed.public_from_seed(seed).hex() == pub_h)
    check(f"signature matches the RFC ({msg_h or 'empty'})", ed.sign(seed, msg).hex() == sig_h)
    check(f"and verifies ({msg_h or 'empty'})", ed.verify(bytes.fromhex(pub_h), msg, bytes.fromhex(sig_h)))

print("\n-- cross-check against the cryptography package ---------------------")
try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
    from cryptography.hazmat.primitives import serialization
    have = True
except Exception:                                              # noqa: BLE001
    have = False
    print("  (cryptography is not installed here; the RFC vectors above stand alone)")
if have:
    for i in range(6):
        seed, pub = ed.generate()
        msg = os.urandom(i * 37)
        k = Ed25519PrivateKey.from_private_bytes(seed)
        theirs_pub = k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        check(f"same public key #{i}", theirs_pub == pub)
        check(f"our signature equals theirs #{i}", ed.sign(seed, msg) == k.sign(msg))
        try:
            Ed25519PublicKey.from_public_bytes(pub).verify(ed.sign(seed, msg), msg)
            theirs_ok = True
        except Exception:                                      # noqa: BLE001
            theirs_ok = False
        check(f"their library accepts ours #{i}", theirs_ok)
        check(f"we accept theirs #{i}", ed.verify(pub, msg, k.sign(msg)))

print("\n-- verify() refuses, and never raises ---------------------------------")
seed, pub = ed.generate()
msg = b"hello"
sig = ed.sign(seed, msg)
check("a good signature", ed.verify(pub, msg, sig))
check("another message", not ed.verify(pub, b"hellp", sig))
check("one flipped bit in the signature", not ed.verify(pub, msg, sig[:-1] + bytes([sig[-1] ^ 1])))
check("another key", not ed.verify(ed.generate()[1], msg, sig))
bad = [(b"", msg, sig), (pub, msg, b""), (pub[:31], msg, sig), (pub, msg, sig + b"x"),
       (b"\xff" * 32, msg, sig), (pub, msg, b"\xff" * 64), (pub, None, sig), (None, msg, sig),
       (pub, msg, sig[:32] + b"\xff" * 32), (b"\x00" * 32, msg, b"\x00" * 64)]
errors = 0
for p, m, s in bad:
    try:
        r = ed.verify(p, m, s)
        if r:
            errors += 1
    except Exception:                                          # noqa: BLE001
        errors += 1
check("garbage in every position is False and raises nothing", errors == 0, str(errors))

print("\n-- releases ---------------------------------------------------------------")
doc = {"format": 1, "channel": "demo", "version": "0.7.15", "build_seq": 2610191200,
       "files": {"backend/app/main.py": "a" * 64}, "zip_sha256": "b" * 64}
raw = json.dumps(doc).encode()
sg = rf.sign_release(seed, raw)
check("a signed release verifies", rf.verify_release(pub, raw, sg) == doc)
check("a changed release does not", rf.verify_release(pub, raw.replace(b"0.7.15", b"0.7.16"), sg) is None)
check("another key's release does not", rf.verify_release(ed.generate()[1], raw, sg) is None)
check("a malformed signature is None, not an exception", rf.verify_release(pub, raw, "zz") is None)
for k, v in [("version", "latest"), ("build_seq", "1"), ("channel", "Demo"), ("files", {}), ("zip_sha256", "x")]:
    d2 = dict(doc); d2[k] = v
    r2 = json.dumps(d2).encode()
    check(f"a signed but malformed release ({k}) is refused", rf.verify_release(pub, r2, rf.sign_release(seed, r2)) is None)
check("a release signature is not an order signature",
      not ed.verify(pub, rf.ORDER_LABEL + raw, bytes.fromhex(sg)))

print("\n-- orders -----------------------------------------------------------------")
NOW = 1_800_000_000
o = rf.make_order(seed, action="update", install_id="ins_abc123", channel="demo", version="0.7.15", now=NOW)
d = rf.check_order(pub, o["order_b64"], o["sig"], install_id="ins_abc123", channel="demo", now=NOW + 60)
check("a good order is accepted", d["action"] == "update" and d["version"] == "0.7.15")


def refused(order, why, **kw):
    args = dict(install_id="ins_abc123", channel="demo", now=NOW + 60)
    args.update(kw)
    try:
        rf.check_order(pub, order["order_b64"], order["sig"], **args)
    except rf.OrderRefused as e:
        return why in str(e)
    return False


check("for another PC", refused(o, "another PC", install_id="ins_other99"))
check("for another channel", refused(o, "another channel", channel="live"))
check("expired", refused(o, "expired", now=NOW + 8 * 86400))
fut = rf.make_order(seed, action="update", install_id="ins_abc123", channel="demo", version="0.7.15", now=NOW + 7200)
check("dated in the future", refused(fut, "future"))
tam = dict(o); raw_o = base64.b64decode(o["order_b64"]).replace(b"ins_abc123", b"ins_xyz789")
tam["order_b64"] = base64.b64encode(raw_o).decode()
check("tampered after signing", refused(tam, "signature", install_id="ins_xyz789"))
check("signed by another key", rf.OrderRefused is not None and refused(
    rf.make_order(ed.generate()[0], action="update", install_id="ins_abc123", channel="demo", version="0.7.15", now=NOW), "signature"))
check("garbage", refused({"order_b64": "!!", "sig": "zz"}, "decod"))
alln = rf.make_order(seed, action="update", install_id="*", channel="demo", version="0.7.15", now=NOW)
check("an update to every PC applies to this one",
      rf.check_order(pub, alln["order_b64"], alln["sig"], install_id="ins_abc123", channel="demo", now=NOW + 1)["install_id"] == "*")
try:
    rf.make_order(seed, action="remove", install_id="*", channel="demo", now=NOW)
    check("a removal for every PC cannot even be made", False)
except ValueError:
    check("a removal for every PC cannot even be made", True)
# ...and a hand-forged one signed with the REAL key is still refused by the client
forged_doc = {"v": 1, "action": "remove", "install_id": "*", "channel": "demo", "version": "",
              "issued_at": NOW, "expires_at": NOW + 86400, "not_before": 0,
              "nonce": "0123456789abcdef0123", "allow_downgrade": False, "note": ""}
fr = json.dumps(forged_doc, sort_keys=True, separators=(",", ":")).encode()
forged = {"order_b64": base64.b64encode(fr).decode(), "sig": ed.sign(seed, rf.ORDER_LABEL + fr).hex()}
check("…and one forged by hand with the real key is refused by the client", refused(forged, "removal is valid only"))
long_ = rf.make_order(seed, action="update", install_id="ins_abc123", channel="demo", version="0.7.15", days=30, now=NOW)
check("a 30 day order is the longest allowed", rf.check_order(pub, long_["order_b64"], long_["sig"], install_id="ins_abc123", channel="demo", now=NOW + 5)["action"] == "update")
for bad_kw, label in [({"days": 31}, "31 days"), ({"days": 0}, "0 days"), ({"version": "x"}, "a bad version")]:
    kw = dict(action="update", install_id="ins_abc123", channel="demo", version="0.7.15", now=NOW)
    kw.update(bad_kw)
    try:
        rf.make_order(seed, **kw)
        check(f"cannot make an order with {label}", False)
    except ValueError:
        check(f"cannot make an order with {label}", True)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
for f in FAIL:
    print("  -", f)
sys.exit(1 if FAIL else 0)
