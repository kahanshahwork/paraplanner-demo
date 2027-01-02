"""The same passphrase lock as ParaIQ Advisor. One random data key encrypts everything the app keeps; the data key is
itself stored only wrapped, once by the passphrase (Argon2id, the EnCapsul8 vault's settings) and
once by a recovery key that is shown a single time. Neither the passphrase nor the recovery key is
ever written down by the app. Losing both loses the data: there is no third way in."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import shutil
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

MAGIC = b"PQE1"  # the sharing program reads and writes the same layout
MIN_PASSPHRASE = 10
_WRAP = b"paraiq-data-key-v1"


class LockError(Exception):
    pass


def seal(key: bytes, data: bytes) -> bytes:
    nonce = os.urandom(12)
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, data, MAGIC)


def unseal(key: bytes, blob: bytes) -> bytes:
    """A file that was never locked is returned as it is."""
    if not blob.startswith(MAGIC):
        return blob
    try:
        return AESGCM(key).decrypt(blob[4:16], blob[16:], MAGIC)
    except (InvalidTag, ValueError):
        raise LockError("A locked file is damaged, or belongs to another lock.")


def write_whole(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".writing")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def _kek(passphrase: str, meta: dict) -> bytes:
    return Argon2id(salt=base64.b64decode(meta["salt"]), length=32, iterations=meta["t"],
                    lanes=meta["p"], memory_cost=meta["m"]).derive(passphrase.encode())


def _wrap(wrapping: bytes, key: bytes) -> str:
    nonce = os.urandom(12)
    return _b64(nonce + AESGCM(wrapping).encrypt(nonce, key, _WRAP))


def _unwrap(wrapping: bytes, text: str, wrong: str) -> bytes:
    raw = base64.b64decode(text)
    try:
        return AESGCM(wrapping).decrypt(raw[:12], raw[12:], _WRAP)
    except InvalidTag:
        raise LockError(wrong)


def _recovery_text(raw: bytes) -> str:
    s = base64.b32encode(raw).decode().rstrip("=")
    return "-".join(s[i:i + 4] for i in range(0, len(s), 4))


def _recovery_bytes(text: str) -> bytes:
    s = "".join(c for c in text.upper() if c.isalnum())
    try:
        raw = base64.b32decode(s + "=" * (-len(s) % 8))
    except ValueError:
        raw = b""
    if len(raw) != 20:
        raise LockError("That isn't a recovery key. It is 32 letters and numbers.")
    return hashlib.sha256(b"paraiq-recovery-v1" + raw).digest()


def _check_new(passphrase: str) -> None:
    if len(passphrase) < MIN_PASSPHRASE:
        raise LockError(f"Use at least {MIN_PASSPHRASE} characters. A few unrelated words work well.")


class Lock:
    """The lock file: `lock.json`. It holds no secret that works without one of the two keys."""

    def __init__(self, path: Path):
        self.path = path

    def exists(self) -> bool:
        return self.path.is_file()

    def read(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def write(self, meta: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_whole(self.path, json.dumps(meta, indent=1).encode())

    def create(self, passphrase: str, **extra) -> tuple[bytes, str]:
        """(data key, recovery key to show once)."""
        if self.exists():
            raise LockError("A passphrase is already set.")
        _check_new(passphrase)
        key = secrets.token_bytes(32)
        meta = {"v": 1, "salt": _b64(os.urandom(16)), "m": 64 * 1024, "t": 3, "p": 1, **extra}
        meta["by_passphrase"] = _wrap(_kek(passphrase, meta), key)
        recovery = _recovery_text(secrets.token_bytes(20))
        meta["by_recovery"] = _wrap(_recovery_bytes(recovery), key)
        self.write(meta)
        return key, recovery

    def open(self, passphrase: str) -> bytes:
        meta = self.read()
        return _unwrap(_kek(passphrase, meta), meta["by_passphrase"], "That passphrase isn't right.")

    def set_passphrase(self, key: bytes, passphrase: str) -> None:
        _check_new(passphrase)
        meta = self.read()
        meta["salt"] = _b64(os.urandom(16))
        meta["by_passphrase"] = _wrap(_kek(passphrase, meta), key)
        self.write(meta)

    def recover(self, recovery: str, new_passphrase: str) -> bytes:
        _check_new(new_passphrase)
        key = _unwrap(_recovery_bytes(recovery), self.read()["by_recovery"], "That recovery key isn't the one for this app.")
        self.set_passphrase(key, new_passphrase)
        return key

    def new_recovery(self, key: bytes) -> str:
        meta = self.read()
        recovery = _recovery_text(secrets.token_bytes(20))
        meta["by_recovery"] = _wrap(_recovery_bytes(recovery), key)
        self.write(meta)
        return recovery


def keep_copy(source: Path, dest: Path, skip: tuple[str, ...] = ()) -> None:
    """A verified copy of the data as it was, made once, before the first locking. It stays until
    the owner deletes it. A half-made copy (interrupted) is thrown away and made again."""
    if dest.exists() or not source.is_dir():
        return
    part = dest.with_name(dest.name + ".part")
    shutil.rmtree(part, ignore_errors=True)
    shutil.copytree(source, part, ignore=shutil.ignore_patterns(*skip) if skip else None)
    for f in source.rglob("*"):
        if f.is_file() and not set(f.relative_to(source).parts) & set(skip):
            if (part / f.relative_to(source)).read_bytes() != f.read_bytes():
                raise LockError("The safety copy didn't match, so nothing was changed. Close other "
                                "programs that use the data and try again.")
    os.replace(part, dest)
