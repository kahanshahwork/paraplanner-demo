#!/usr/bin/env python3
"""
Make, and look after, the key that signs every update and every order.

    python release_keys.py new  <private-key-file>      make a key pair
    python release_keys.py show <private-key-file>      print the public half

THE PRIVATE KEY IS THE WHOLE SECURITY OF REMOTE UPDATE AND REMOVAL.
  * It lives in ONE file, on YOUR computer, outside every repo and every folder
    that is backed up to a shared drive or uploaded anywhere.
  * It is never pasted into a chat, an email, the Worker or the admin panel's
    settings. The admin panel and the build are told only its PATH.
  * Lose it and no client PC can be updated again from here (a full installer
    carrying a new public key is the way back). Keep an offline copy.
  * Anyone who has it can install code on, or remove the program from, every
    client PC. Treat it like the key to the office.

The PUBLIC half is printed and written to installer/updater/pubkey.txt, which IS
committed: every installed copy carries it.
"""
import os
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ed25519 as ed  # noqa: E402


def load_seed(path) -> bytes:
    text = pathlib.Path(path).read_text(encoding="ascii")
    lines = [l.strip() for l in text.splitlines() if l.strip() and not l.strip().startswith("#")]
    seed = bytes.fromhex("".join(lines))
    if len(seed) != 32:
        raise ValueError("a private key file holds 64 hex characters")
    return seed


def main(argv) -> int:
    if len(argv) != 3 or argv[1] not in ("new", "show"):
        print(__doc__)
        return 2
    path = pathlib.Path(argv[2])
    if argv[1] == "new":
        if path.exists():
            print(f"refusing to overwrite {path}. Move it away first if you really mean to.")
            return 1
        seed, pub = ed.generate()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# ParaIQ release signing key - PRIVATE. Never share, never commit.\n"
                        + seed.hex() + "\n", encoding="ascii")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        print(f"private key written to {path}  (keep an offline copy; tell nobody its contents)")
    else:
        seed = load_seed(path)
        pub = ed.public_from_seed(seed)
    out = HERE / "pubkey.txt"
    out.write_text("# ParaIQ release verification key - PUBLIC. Carried by every install.\n"
                   + pub.hex() + "\n", encoding="ascii")
    print(f"public key: {pub.hex()}")
    print(f"written to {out}  (commit this file)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
