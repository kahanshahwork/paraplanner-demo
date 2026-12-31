"""Everything ParaIQ keeps in its data folder is locked with a passphrase.

ONE PLACE, NOT A HUNDRED CALL SITES. The app reads and writes files by path in many places, and
so do the libraries it uses (zip, PDF, spreadsheet, image). Rather than change each, `install()`
puts a layer under Python's own `open`, copy, move and replace: anything written inside the data
folder is encrypted, and anything read from it is decrypted in memory. A file written by code added
later is covered without that code knowing.

  * `<data>/lock.json` exists  -> the lock is on. Without the passphrase nothing reads or writes.
  * no lock.json               -> nothing changes (before the first passphrase is set).
  * `<data>/_tmp`              -> the one place kept readable: Word and Excel can only open a
                                  normal file. It is emptied on start, unlock and lock.
  * a copy or move OUT of the data folder is readable (that is an export, or a file handed to
    Word); a copy or move INTO it is locked.

The accounts database (SQLite opens files itself) is held in memory and saved locked after each
change: see storage/db.py. Programs that are not this process (the sharing program) get the key
and lock their own files in the same layout.
"""
from __future__ import annotations

import atexit
import builtins
import gc
import io
import json
import logging
import mimetypes
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from app.core.settings import DATA_ROOT
from app.storage import lockfile
from app.storage.lockfile import MAGIC, LockError, seal, unseal

log = logging.getLogger("paraplanner.vault")

IDLE_SECONDS = 30 * 60
LOCK_FILE = DATA_ROOT / "lock.json"
TMP_DIR = DATA_ROOT / "_tmp"
OLD_COPY = DATA_ROOT.with_name(DATA_ROOT.name + "-unlocked-copy-from-before")

_key: bytes | None = None
_seen = time.monotonic()
_mutex = threading.RLock()
_on_unlock: list[Callable[[], None]] = []
_on_change: list[Callable[[], None]] = []          # after every unlock and every lock
_installed = False
_converting = False

_open = io.open
_replace, _rename = os.replace, os.rename
_copyfile, _copy, _copy2, _copytree, _move = shutil.copyfile, shutil.copy, shutil.copy2, shutil.copytree, shutil.move


class Locked(OSError):
    """Not a PermissionError: callers retry those, and no amount of retrying unlocks."""


def lock_file() -> lockfile.Lock:
    return lockfile.Lock(LOCK_FILE)


def enabled() -> bool:
    return os.path.exists(LOCK_FILE)


def key() -> bytes | None:
    return _key


def locked() -> bool:
    return enabled() and (_key is None or _converting)


# --- which files ------------------------------------------------------------------------------

def _norm(path) -> str:
    s = os.fsdecode(path)
    if s.startswith("\\\\?\\"):                    # Windows long-path prefix
        s = s[4:]
    return os.path.normcase(os.path.realpath(s))


_ROOT = _norm(DATA_ROOT)


def covered(path) -> bool:
    """Is this a file the lock looks after?"""
    if isinstance(path, int) or not enabled():
        return False
    p = _norm(path)
    if not (p == _ROOT or p.startswith(_ROOT + os.sep)):
        return False
    rel = p[len(_ROOT) + 1:]
    first, name = rel.split(os.sep)[0], os.path.basename(rel)
    if first == os.path.normcase("_tmp"):
        return False
    if name.startswith(os.path.normcase("lock.json")) and first == name:
        return False                               # holds nothing usable without a passphrase
    return not name.endswith(".e8p")               # already locked by the sharing program


def _need_key() -> bytes:
    if _key is None:
        raise Locked("ParaIQ is locked. Type the passphrase to open it.")
    return _key


def read_raw(path) -> bytes:
    with _open(path, "rb") as f:
        return f.read()


def write_sealed(path, data: bytes) -> None:
    """Locked, whole or not at all."""
    path = Path(os.fsdecode(path))
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.writing")
    try:
        with _open(tmp, "wb") as f:
            f.write(seal(_need_key(), data))
            f.flush()
            os.fsync(f.fileno())
        for wait in (0.02, 0.1, 0.4, 1.6, None):   # Windows: somebody may be reading it
            try:
                _replace(tmp, path)
                break
            except PermissionError:
                if wait is None:
                    raise
                time.sleep(wait)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def read_plain(path) -> bytes:
    data = read_raw(path)
    return unseal(_need_key(), data) if data.startswith(MAGIC) else data


# --- the layer under open() -------------------------------------------------------------------

class _Writing(io.BytesIO):
    """A file being written inside the data folder: held in memory, locked on the way out."""

    def __init__(self, path, initial: bytes, at_end: bool):
        super().__init__()
        self.write(initial)
        self.seek(0, io.SEEK_END if at_end else io.SEEK_SET)
        self.name = os.fsdecode(path)
        self._append = at_end

    def write(self, data):
        if getattr(self, "_append", False):
            self.seek(0, io.SEEK_END)
        return super().write(data)

    def close(self):
        if not self.closed:
            try:
                write_sealed(self.name, self.getvalue())
            finally:
                super().close()


def _guarded_open(file, mode="r", buffering=-1, encoding=None, errors=None, newline=None,
                  closefd=True, opener=None):
    if not covered(file):
        return _open(file, mode, buffering, encoding, errors, newline, closefd, opener)
    writing = any(c in mode for c in "wax+")
    if not writing:
        data = read_raw(file)                      # raises the usual "not found"
        if not data.startswith(MAGIC):             # not converted yet
            return _open(file, mode, buffering, encoding, errors, newline, closefd, opener)
        raw = io.BytesIO(unseal(_need_key(), data))
        raw.name = os.fsdecode(file)
    else:
        _need_key()
        there = os.path.exists(file)
        if "x" in mode and there:
            raise FileExistsError(17, "File exists", os.fsdecode(file))
        if "r" in mode and not there:
            raise FileNotFoundError(2, "No such file", os.fsdecode(file))
        if not os.path.isdir(os.path.dirname(os.fsdecode(file)) or "."):
            raise FileNotFoundError(2, "No such folder", os.fsdecode(file))
        keep = read_plain(file) if there and ("a" in mode or "r" in mode) else b""
        raw = _Writing(file, keep, "a" in mode)
    if "b" in mode:
        return raw
    return io.TextIOWrapper(raw, encoding=io.text_encoding(encoding), errors=errors, newline=newline)


def _transfer(src, dst) -> None:
    """Copy one file across the boundary, converting it."""
    data = read_plain(src) if covered(src) else read_raw(src)
    if covered(dst):
        write_sealed(dst, data)
    else:
        with _open(dst, "wb") as f:
            f.write(data)


def _crossing(src, dst) -> bool:
    return enabled() and covered(src) != covered(dst)


def _copyfile_(src, dst, *, follow_symlinks=True):
    if _crossing(src, dst):
        _transfer(src, dst)
        return dst
    return _copyfile(src, dst, follow_symlinks=follow_symlinks)


def _copier(plain):
    def copy(src, dst, *, follow_symlinks=True):
        target = os.path.join(dst, os.path.basename(src)) if os.path.isdir(dst) else dst
        if _crossing(src, target):
            _transfer(src, target)
            return target
        return plain(src, dst, follow_symlinks=follow_symlinks)
    return copy


_copy_, _copy2_ = _copier(_copy), _copier(_copy2)


def _copytree_(src, dst, symlinks=False, ignore=None, copy_function=None,
               ignore_dangling_symlinks=False, dirs_exist_ok=False):
    return _copytree(src, dst, symlinks, ignore, copy_function or _copy2_,
                     ignore_dangling_symlinks, dirs_exist_ok)


def _moving(plain):
    def move(src, dst, *args, **kwargs):
        if args or kwargs or not _crossing(src, dst):
            return plain(src, dst, *args, **kwargs)
        if os.path.isdir(src):
            _copytree_(src, dst)
            shutil.rmtree(src)
        else:
            _transfer(src, dst)
            os.remove(src)
    return move


def _move_(src, dst, copy_function=None):
    if _crossing(src, dst):
        target = os.path.join(dst, os.path.basename(str(src).rstrip("/\\"))) if os.path.isdir(dst) else dst
        _moving(_replace)(src, target)
        return target
    return _move(src, dst, copy_function or _copy2_)


def install() -> None:
    global _installed
    if _installed:
        return
    builtins.open = io.open = _guarded_open
    os.replace, os.rename = _moving(_replace), _moving(_rename)
    shutil.copyfile, shutil.copy, shutil.copy2 = _copyfile_, _copy_, _copy2_
    shutil.copytree, shutil.move = _copytree_, _move_
    _installed = True
    atexit.register(lambda: empty_tmp() if enabled() else None)
    if enabled():
        _use_private_tmp()


def _use_private_tmp() -> None:
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    tempfile.tempdir = str(TMP_DIR)
    empty_tmp()


def empty_tmp() -> None:
    for entry in TMP_DIR.glob("*"):
        if entry.is_dir():
            shutil.rmtree(entry, ignore_errors=True)
        else:
            try:
                entry.unlink()
            except OSError:
                pass


# --- opening and closing ----------------------------------------------------------------------

def when_unlocked(fn: Callable[[], None]) -> None:
    """Run now if nothing is locked, otherwise once, at the first unlock."""
    if locked():
        _on_unlock.append(fn)
    else:
        fn()


def on_change(fn: Callable[[], None]) -> None:
    _on_change.append(fn)


def _changed() -> None:
    for fn in _on_change:
        try:
            fn()
        except Exception:                          # noqa: BLE001
            log.exception("after a lock change")


def seen() -> None:
    global _seen
    _seen = time.monotonic()


def idle_for() -> float:
    return time.monotonic() - _seen


def boot_values() -> dict:
    """The few settings needed before unlocking. Never a key or a password."""
    try:
        return json.loads(read_raw(LOCK_FILE)).get("boot", {})
    except (OSError, ValueError):
        return {}


def lock() -> None:
    global _key
    with _mutex:
        if not enabled():
            return
        _key = None
        empty_tmp()
        _changed()


def _opened(new_key: bytes) -> None:
    global _key, _converting
    with _mutex:
        _converting = True
        try:
            _key = new_key
            seen()
            _use_private_tmp()
            if lock_file().read().get("converting"):
                _changed()                 # close anything opened before the lock
                _convert()
        except BaseException:
            _key = None
            raise
        finally:
            _converting = False
        _changed()
        while _on_unlock:
            fn = _on_unlock.pop(0)
            try:
                fn()
            except Exception:                      # noqa: BLE001
                log.exception("starting after unlock")


def unlock(passphrase: str) -> None:
    _opened(lock_file().open(passphrase))


def recover(recovery: str, passphrase: str) -> None:
    _opened(lock_file().recover(recovery, passphrase))


def setup(passphrase: str, boot: dict) -> str:
    """The first passphrase: keep a copy of the data as it was, then lock everything.
    Returns the recovery key, to be shown once."""
    if enabled():
        raise LockError("A passphrase is already set.")
    lockfile._check_new(passphrase)
    if any(p.name != "_tmp" for p in DATA_ROOT.iterdir()):
        lockfile.keep_copy(DATA_ROOT, OLD_COPY, skip=("_tmp",))
    new_key, recovery = lock_file().create(passphrase, converting=True, boot=boot)
    _opened(new_key)
    return recovery


def _convert() -> None:
    """Lock the files that are already there. Safe to run again after an interruption."""
    for handler in logging.getLogger().handlers:
        getattr(handler, "let_go", lambda: None)()
    for fn in _converters:
        fn(_need_key())
    for f in sorted(DATA_ROOT.rglob("*")):
        if not f.is_file() or not covered(f) or f.name.startswith("control.db") \
                or f.name == "state.bin":      # the sharing program converts its own
            continue
        data = read_raw(f)
        if data.startswith(MAGIC):
            continue
        write_sealed(f, data)
        if read_plain(f) != data:
            raise LockError(f"A file didn't lock correctly: {f.name}. The copy from before is untouched.")
    meta = lock_file().read()
    meta["converting"] = False
    lock_file().write(meta)


_converters: list[Callable[[bytes], None]] = []


def converter(fn: Callable[[bytes], None]) -> None:
    """For data that needs more than encrypting the file (the database)."""
    _converters.append(fn)


def unlink_quietly(path: Path) -> None:
    for wait in (0.05, 0.2, 0.8, 1.6, None):
        try:
            os.remove(path)
            return
        except FileNotFoundError:
            return
        except PermissionError:                    # Windows: something still has it open
            if wait is None:
                raise
            gc.collect()                           # a finished query can keep the database open
            time.sleep(wait)


def file_response(path, filename: str, media_type: str | None = None, headers: dict | None = None):
    """Send a stored file to the screen. FileResponse alone would take its size from the locked
    file on disk."""
    from fastapi.responses import FileResponse, Response
    if not covered(path):
        return FileResponse(path, filename=filename, media_type=media_type, headers=headers)
    return Response(read_plain(path), media_type=media_type or mimetypes.guess_type(filename)[0] or "application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}", **(headers or {})})


def delete_old_copy() -> None:
    shutil.rmtree(OLD_COPY, ignore_errors=True)
