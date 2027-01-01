"""Everything ParaIQ keeps in its data folder is locked with a passphrase, names included.

ONE PLACE, NOT A HUNDRED CALL SITES. The app reads and writes files by path in many places, and
so do the libraries it uses (zip, PDF, spreadsheet, image). Rather than change each, `install()`
puts a layer under Python's own file functions. The app goes on using the same paths, but under
the data folder they are no longer real: each file is kept as `objects/<random>.enc`, and which
is which is only in the encrypted list (storage/vindex.py). A file written by code added later
is covered without that code knowing.

  * `<data>/lock.json` exists  -> the lock is on. Without the passphrase nothing reads or writes.
  * no lock.json               -> nothing changes (before the first passphrase is set).

What is really in the data folder then: lock.json, index.enc, index.bak, objects/, log.enc,
sharing/ (the sharing program's own locked files, random names) and _tmp. `_tmp` is the one place
kept readable: Word and Excel can only open a normal file. It is emptied on start, unlock and
lock. A copy or move OUT of the data folder is readable (that is an export, or a file handed to
Word); a copy or move INTO it is locked.

The accounts database (SQLite opens files itself) is held in memory and saved into the same
store after each change: see storage/db.py.
"""
from __future__ import annotations

import atexit
import builtins
import gc
import glob as _glob
import io
import json
import logging
import mimetypes
import os
import secrets
import shutil
import stat as _stat
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from app.core.settings import DATA_ROOT
from app.storage import lockfile, vindex
from app.storage.lockfile import MAGIC, LockError, seal, unseal

log = logging.getLogger("paraplanner.vault")

IDLE_SECONDS = 30 * 60
LAYOUT = 2                     # 1: each file locked where it was. 2: random names, one folder.
LOCK_FILE = DATA_ROOT / "lock.json"
TMP_DIR = DATA_ROOT / "_tmp"
SHARING_DIR = DATA_ROOT / "sharing"
LOG_FILE = DATA_ROOT / "log.enc"
OLD_COPY = DATA_ROOT.with_name(DATA_ROOT.name + "-unlocked-copy-from-before")
KEPT = DATA_ROOT.with_name(DATA_ROOT.name + "-files-with-names-from-before")
# The real files and folders directly in the data folder. Everything else under it is a name in the list.
REAL = {os.path.normcase(n) for n in ("lock.json", "index.enc", "index.bak", "objects", "log.enc", "sharing", "_tmp")}

_key: bytes | None = None
_index: vindex.Index | None = None
_layout = 0
_seen = time.monotonic()
_mutex = threading.RLock()          # opening and closing
_files = threading.RLock()          # the list of files
_on_unlock: list[Callable[[], None]] = []
_on_change: list[Callable[[], None]] = []          # after every unlock and every lock
_converters: list[Callable[[bytes], None]] = []
_installed = False
_converting = False

_open = io.open
_os = {n: getattr(os, n) for n in ("stat", "lstat", "scandir", "listdir", "mkdir", "rmdir", "remove",
                                   "unlink", "rename", "replace", "utime", "chmod", "access", "open")}
_path = {n: getattr(os.path, n) for n in ("exists", "lexists", "isdir", "isfile", "islink")}
_sh = {n: getattr(shutil, n) for n in ("copyfile", "copy", "copy2", "copytree", "move", "rmtree", "copystat")}


class Locked(FileNotFoundError):
    """While locked the files are simply not there. Not a PermissionError: callers retry those."""


def lock_file() -> lockfile.Lock:
    return lockfile.Lock(LOCK_FILE)


def enabled() -> bool:
    return _path["exists"](LOCK_FILE)


def key() -> bytes | None:
    return _key


def locked() -> bool:
    return enabled() and (_key is None or _converting)


def _meta() -> dict:
    try:
        with _open(LOCK_FILE, "rb") as f:
            return json.loads(f.read())
    except (OSError, ValueError):
        return {}


def boot_values() -> dict:
    """The few settings needed before unlocking. Never a key or a password."""
    return _meta().get("boot", {})


def _need_key() -> bytes:
    if _key is None:
        raise Locked(2, "ParaIQ is locked. Type the passphrase to open it.")
    return _key


def _store() -> vindex.Index:
    _need_key()
    if _index is None:
        raise Locked(2, "ParaIQ is locked.")
    return _index


# --- which paths ------------------------------------------------------------------------------

_ROOTS = tuple({os.path.normcase(os.path.abspath(DATA_ROOT)), os.path.normcase(os.path.realpath(DATA_ROOT))})


def _split(path) -> list[str] | None:
    """The names below the data folder, or None if the path isn't under it."""
    if isinstance(path, int):
        return None
    s = os.fsdecode(path)
    if s.startswith("\\\\?\\"):                    # Windows long-path prefix
        s = s[4:]
    full = os.path.abspath(s)
    folded = os.path.normcase(full)
    for root in _ROOTS:
        if folded == root:
            return []
        if folded.startswith(root + os.sep):
            return full[len(root) + 1:].split(os.sep)
    return None


def virtual(path) -> list[str] | None:
    """If this path is only a name in the locked list: its parts. Otherwise None."""
    if _layout < 2:
        return None
    parts = _split(path)
    if not parts or os.path.normcase(parts[0]) in REAL or parts[0].endswith(".writing"):
        return None
    return parts


def _is_root(path) -> bool:
    return _layout >= 2 and _split(path) == []


def _sealed_in_place(path) -> bool:
    """A real file under the data folder whose contents are locked: the sharing program's and
    the log (and, before the names are hidden, every file)."""
    if not enabled():
        return False
    parts = _split(path)
    if not parts:
        return False
    first, name = os.path.normcase(parts[0]), os.path.normcase(parts[-1])
    if first == os.path.normcase("_tmp") or name.endswith((".e8p", ".writing")):
        return False
    return not (len(parts) == 1 and first in REAL - {os.path.normcase("log.enc")})


def covered(path) -> bool:
    """Is this a file the lock looks after?"""
    return virtual(path) is not None or _sealed_in_place(path)


# --- reading and writing ----------------------------------------------------------------------

def read_raw(path) -> bytes:
    with _open(path, "rb") as f:
        return f.read()


@contextmanager
def real_file(path):
    """A real (locked) file for another program to read, for as long as it needs it."""
    if virtual(path) is None:
        yield path
        return
    spare = TMP_DIR / secrets.token_hex(12)
    try:
        spare.write_bytes(seal(_need_key(), read_plain(path)))
        yield spare
    finally:
        unlink_quietly(spare)


def read_plain(path) -> bytes:
    parts = virtual(path)
    if parts is not None:
        with _files:
            return _store().read(parts)
    data = read_raw(path)
    return unseal(_need_key(), data) if data.startswith(MAGIC) else data


def write_sealed(path, data: bytes) -> None:
    """Locked, whole or not at all."""
    parts = virtual(path)
    if parts is not None:
        with _files:
            _store().write(parts, data)
        return
    path = Path(os.fsdecode(path))
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.writing")
    try:
        with _open(tmp, "wb") as f:
            f.write(seal(_need_key(), data))
            f.flush()
            os.fsync(f.fileno())
        for wait in (0.02, 0.1, 0.4, 1.6, None):   # Windows: somebody may be reading it
            try:
                _os["replace"](tmp, path)
                break
            except PermissionError:
                if wait is None:
                    raise
                time.sleep(wait)
    finally:
        if _path["exists"](tmp):
            _os["remove"](tmp)


# --- os and open, for names in the list --------------------------------------------------------

def _stat_of(parts: list[str]):
    with _files:
        node = _store().find(parts)
    if node is None:
        raise FileNotFoundError(2, "No such file or directory", os.sep.join(parts))
    folder = "d" in node
    mode = (_stat.S_IFDIR | 0o700) if folder else (_stat.S_IFREG | 0o600)
    changed = float(node.get("m", 0))
    ino = abs(hash(node.get("o") or "/".join(parts))) or 1
    return os.stat_result((mode, ino, 0, 1, 0, 0, 0 if folder else node["s"], int(changed), int(changed), int(changed)),
                          {"st_atime": changed, "st_mtime": changed, "st_ctime": changed,
                           "st_atime_ns": int(changed * 1e9), "st_mtime_ns": int(changed * 1e9),
                           "st_ctime_ns": int(changed * 1e9)})


def _v_stat(name):
    real = _os[name]

    def stat(path, *args, **kwargs):
        parts = None if kwargs.get("dir_fd") is not None else virtual(path)
        return real(path, *args, **kwargs) if parts is None else _stat_of(parts)
    return stat


def _mode_of(path) -> int | None:
    try:
        return _stat_of(virtual(path)).st_mode
    except (OSError, ValueError):
        return None


def _v_test(name, want):
    real = _path[name]

    def test(path):
        if not isinstance(path, int) and virtual(path) is not None:
            mode = _mode_of(path)
            return mode is not None and want(mode)
        return real(path)
    return test


class _Entry:
    """What os.scandir hands out, for a name in the list."""

    def __init__(self, folder: str, parts: list[str], node: dict):
        self.name = node["n"]
        self.path = os.path.join(folder, self.name)
        self._parts = [*parts, self.name]
        self._folder = "d" in node

    def __fspath__(self):
        return self.path

    def is_dir(self, *, follow_symlinks=True):
        return self._folder

    def is_file(self, *, follow_symlinks=True):
        return not self._folder

    def is_symlink(self):
        return False

    def is_junction(self):
        return False

    def inode(self):
        return self.stat().st_ino

    def stat(self, *, follow_symlinks=True):
        return _stat_of(self._parts)


class _Scan(list):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __next__(self):                      # os.scandir is an iterator
        if not hasattr(self, "_it"):
            self._it = iter(self)
        return next(self._it)

    def close(self):
        pass


def _children(path) -> tuple[list[str], list[dict]] | None:
    """(parts, nodes) of a folder in the list, the data folder itself included."""
    parts = virtual(path)
    if parts is None:
        if not _is_root(path):
            return None
        parts = []
    with _files:
        return parts, _store().listing(parts)


def _v_scandir(path="."):
    found = None if isinstance(path, int) else _children(path)
    if found is None:
        return _os["scandir"](path)
    parts, nodes = found
    folder = os.fsdecode(path)
    return _Scan(_Entry(folder, parts, n) for n in nodes)


def _v_listdir(path="."):
    found = None if isinstance(path, int) else _children(path)
    if found is None:
        return _os["listdir"](path)
    return [n["n"] for n in found[1]]


def _v_mkdir(path, mode=0o777, *args, **kwargs):
    parts = virtual(path)
    if parts is None:
        return _os["mkdir"](path, mode, *args, **kwargs)
    with _files:
        _store().mkdir(parts)


def _v_one(name, method):
    real = _os[name]

    def act(path, *args, **kwargs):
        parts = virtual(path)
        if parts is None:
            return real(path, *args, **kwargs)
        with _files:
            getattr(_store(), method)(parts)
    return act


def _v_utime(path, times=None, *args, **kwargs):
    parts = virtual(path)
    if parts is None:
        return _os["utime"](path, times, *args, **kwargs)
    ns = kwargs.get("ns")
    with _files:
        _store().touch(parts, ns[1] / 1e9 if ns else times[1] if times else time.time())


def _v_chmod(path, *args, **kwargs):
    if virtual(path) is None:
        return _os["chmod"](path, *args, **kwargs)


def _v_access(path, mode, *args, **kwargs):
    if virtual(path) is None:
        return _os["access"](path, mode, *args, **kwargs)
    return _mode_of(path) is not None


def _v_os_open(path, flags, *args, **kwargs):
    if virtual(path) is None:
        return _os["open"](path, flags, *args, **kwargs)
    raise Locked(2, "This file can only be opened through the app (os.open).", os.fsdecode(path))


def _across(src, dst) -> None:
    """One file from one side of the lock to the other."""
    data = read_plain(src) if covered(src) else read_raw(src)
    if covered(dst):
        write_sealed(dst, data)
    else:
        with _open(dst, "wb") as f:
            f.write(data)


def _v_move(name, replacing):
    real = _os[name]

    def move(src, dst, *args, **kwargs):
        a, b = virtual(src), virtual(dst)
        if a is None and b is None:
            if not args and not kwargs and enabled() and covered(src) != covered(dst) and _path["isfile"](src):
                _across(src, dst)
                _os["remove"](src)
                return None
            return real(src, dst, *args, **kwargs)
        if a is not None and b is not None:
            with _files:
                _store().move(a, b, replacing or os.name != "nt")
            return None
        if os.path.isdir(src):
            _copytree(src, dst)
            _rmtree(src)
        else:
            if not replacing and os.name == "nt" and os.path.exists(dst):
                raise FileExistsError(17, "File exists", os.fsdecode(dst))
            _across(src, dst)
            os.remove(src)
    return move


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
    def plain():
        return _open(file, mode, buffering, encoding, errors, newline, closefd, opener)

    if isinstance(file, int) or not covered(file):
        return plain()
    writing = any(c in mode for c in "wax+")
    there = os.path.isfile(file)
    if not writing:
        if virtual(file) is None:
            data = read_raw(file)                  # raises the usual "not found"
            if not data.startswith(MAGIC):         # not converted yet
                return plain()
            raw = io.BytesIO(unseal(_need_key(), data))
        else:
            raw = io.BytesIO(read_plain(file))
        raw.name = os.fsdecode(file)
    else:
        _need_key()
        if "x" in mode and there:
            raise FileExistsError(17, "File exists", os.fsdecode(file))
        if "r" in mode and not there:
            raise FileNotFoundError(2, "No such file", os.fsdecode(file))
        if not os.path.isdir(os.path.dirname(os.fsdecode(file)) or "."):
            raise FileNotFoundError(2, "No such folder", os.fsdecode(file))
        keep = read_plain(file) if there and ("a" in mode or "r" in mode) else b""
        raw = _Writing(file, keep, "a" in mode)
        if not there:                              # it exists from now, as an opened file does
            write_sealed(file, b"")
    if "b" in mode:
        return raw
    return io.TextIOWrapper(raw, encoding=io.text_encoding(encoding), errors=errors, newline=newline)


# --- shutil ------------------------------------------------------------------------------------

def _either(src, dst) -> bool:
    return virtual(src) is not None or virtual(dst) is not None or (enabled() and covered(src) != covered(dst))


def _copyfile(src, dst, *, follow_symlinks=True):
    if _either(src, dst):
        _across(src, dst)
        return dst
    return _sh["copyfile"](src, dst, follow_symlinks=follow_symlinks)


def _copier(name):
    def copy(src, dst, *, follow_symlinks=True):
        target = os.path.join(dst, os.path.basename(src)) if os.path.isdir(dst) else dst
        if _either(src, target):
            _across(src, target)
            return target
        return _sh[name](src, dst, follow_symlinks=follow_symlinks)
    return copy


_copy, _copy2 = _copier("copy"), _copier("copy2")


def _copytree(src, dst, symlinks=False, ignore=None, copy_function=None,
              ignore_dangling_symlinks=False, dirs_exist_ok=False):
    return _sh["copytree"](src, dst, symlinks, ignore, copy_function or _copy2,
                           ignore_dangling_symlinks, dirs_exist_ok)


def _copystat(src, dst, *, follow_symlinks=True):
    if virtual(src) is None and virtual(dst) is None:
        return _sh["copystat"](src, dst, follow_symlinks=follow_symlinks)


def _rmtree(path, ignore_errors=False, onerror=None, **kwargs):
    parts = virtual(path)
    if parts is None and not _is_root(path):
        return _sh["rmtree"](path, ignore_errors, onerror, **kwargs)
    try:
        with _files:
            _store().rmtree(parts or [])
    except OSError as exc:
        handler = kwargs.get("onexc")
        if ignore_errors:
            return
        if handler:
            handler(os.rmdir, path, exc)
        elif onerror:
            onerror(os.rmdir, path, (type(exc), exc, exc.__traceback__))
        else:
            raise


def _move(src, dst, copy_function=None):
    if _either(src, dst):
        target = os.path.join(dst, os.path.basename(str(src).rstrip("/\\"))) if os.path.isdir(dst) else dst
        os.replace(src, target)
        return target
    return _sh["move"](src, dst, copy_function or _copy2)


def install() -> None:
    global _installed, _layout
    if _installed:
        return
    builtins.open = io.open = _guarded_open
    os.stat, os.lstat = _v_stat("stat"), _v_stat("lstat")
    os.scandir, os.listdir, os.mkdir = _v_scandir, _v_listdir, _v_mkdir
    os.rmdir, os.remove, os.unlink = _v_one("rmdir", "rmdir"), _v_one("remove", "remove"), _v_one("unlink", "remove")
    os.rename, os.replace = _v_move("rename", False), _v_move("replace", True)
    os.utime, os.chmod, os.access, os.open = _v_utime, _v_chmod, _v_access, _v_os_open
    os.path.exists, os.path.lexists = _v_test("exists", lambda m: True), _v_test("lexists", lambda m: True)
    os.path.isdir, os.path.isfile = _v_test("isdir", _stat.S_ISDIR), _v_test("isfile", _stat.S_ISREG)
    os.path.islink = _v_test("islink", _stat.S_ISLNK)
    shutil.copyfile, shutil.copy, shutil.copy2, shutil.copystat = _copyfile, _copy, _copy2, _copystat
    shutil.copytree, shutil.move, shutil.rmtree = _copytree, _move, _rmtree
    for name in ("_Globber", "_StringGlobber", "_GlobberBase"):     # newer Pythons keep their own copy
        cls = getattr(_glob, name, None)
        if cls is not None and "scandir" in vars(cls):
            cls.scandir = staticmethod(_v_scandir)
        if cls is not None and "lstat" in vars(cls):
            cls.lstat = staticmethod(os.lstat)
    _installed = True
    atexit.register(lambda: empty_tmp() if enabled() else None)
    if enabled():
        _layout = _meta().get("layout", 1)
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


def converter(fn: Callable[[bytes], None]) -> None:
    """For data that needs more than encrypting the file (the database, the sharing keys)."""
    _converters.append(fn)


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


def lock() -> None:
    global _key, _index
    with _mutex:
        if not enabled():
            return
        _key, _index = None, None
        empty_tmp()
        _changed()


def _set_meta(**changes) -> None:
    meta = lock_file().read()
    meta.update(changes)
    lock_file().write(meta)


def _let_go_of_log() -> None:
    for handler in logging.getLogger().handlers:
        getattr(handler, "let_go", lambda: None)()


def _opened(new_key: bytes) -> None:
    global _key, _index, _layout, _converting
    with _mutex:
        _converting = True
        try:
            _key = new_key
            seen()
            _use_private_tmp()
            meta = lock_file().read()
            _layout = meta.get("layout", 1)
            if meta.get("converting") or _layout < LAYOUT:
                _changed()                 # close anything opened before this
                _let_go_of_log()
                if meta.get("converting"):
                    _convert()
                if _layout < LAYOUT:
                    _hide_names()
            if _index is None:
                index = vindex.Index(DATA_ROOT, new_key, _open, _os["replace"])
                index.load()
                _index = index
                if index.restored:
                    log.warning("The list of files was damaged; the one from just before was used.")
            _move_out_the_named_files()
        except BaseException:
            _key, _index = None, None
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
    """First passphrase: lock what needs its own step. Safe to run again after an interruption."""
    for fn in _converters:
        fn(_need_key())
    _set_meta(converting=False)


def _named_entries() -> list[Path]:
    """What is still in the data folder under its own name."""
    return [DATA_ROOT / n for n in _os["listdir"](DATA_ROOT)
            if os.path.normcase(n) not in REAL and not n.endswith(".writing")]


def _node_dirs(top: Path):
    return top.glob("*/teams/*/adviser_share/node")


def _hide_names() -> None:
    """Take every file into the locked list under a random name, and read each one back. The
    files as they were are only moved aside (never deleted here): the owner deletes them."""
    global _layout, _index
    _need_key()
    # A half-made attempt is thrown away: until the layout is recorded, nothing depends on it.
    _sh["rmtree"](DATA_ROOT / "objects", ignore_errors=True)
    for name in ("index.enc", "index.bak"):
        unlink_quietly(DATA_ROOT / name)
    index = vindex.Index(DATA_ROOT, _need_key(), _open, _os["replace"])
    index.hold = True
    entries = _named_entries()
    nodes = [n for n in _node_dirs(DATA_ROOT)]
    for node in nodes:                             # the sharing program needs real files
        target = SHARING_DIR / node.parent.parent.name / "node"
        _sh["rmtree"](target, ignore_errors=True)
        _sh["copytree"](node, target)
    skip = {os.path.normcase(str(n)) for n in nodes}
    written: list[tuple[list[str], bytes]] = []
    stack = list(entries)
    while stack:
        item = stack.pop()
        if os.path.normcase(str(item)) in skip:
            continue
        parts = _split(item)
        if item.is_dir():
            index.mkdir(parts) if index.find(parts) is None else None
            stack.extend(sorted(item.iterdir(), reverse=True))
            continue
        if item.name.endswith((".writing", ".e8p")):
            continue
        for depth in range(1, len(parts)):
            if index.find(parts[:depth]) is None:
                index.mkdir(parts[:depth])
        raw = read_raw(item)
        data = unseal(_need_key(), raw) if raw.startswith(MAGIC) else raw
        index.write(parts, data, modified=item.stat().st_mtime)
        if index.read(parts) != data:
            raise LockError(f"A file didn't lock correctly: {item.name}. The files as they were are untouched.")
    index.hold = False
    index.save()
    index.save()                                   # so that the backup exists from the start
    check = vindex.Index(DATA_ROOT, _need_key(), _open, _os["replace"])
    check.load()
    if check.tree != index.tree or check.restored:
        raise LockError("The list of files didn't save correctly. The files as they were are untouched.")
    _set_meta(layout=LAYOUT)
    _layout, _index = LAYOUT, index


def _move_out_the_named_files() -> None:
    """Once the names are in the list, the files still carrying them go beside the data folder.
    Tried again at each unlock: Windows won't move a folder that a window is showing."""
    for item in _named_entries():
        KEPT.mkdir(exist_ok=True)
        target = KEPT / item.name
        number = 1
        while _path["exists"](target):
            number += 1
            target = KEPT / f"{item.name}.{number}"
        try:
            _os["rename"](item, target)
        except OSError as exc:
            log.warning("A file with its old name couldn't be moved aside yet (%s).", type(exc).__name__)


def sharing_dir(team: str) -> Path | None:
    """Where the sharing program keeps its files for a team once names are hidden."""
    return SHARING_DIR / team / "node" if _layout >= 2 else None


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
    """Send a stored file to the screen. FileResponse alone would open the file itself."""
    from fastapi.responses import FileResponse, Response
    if not covered(path):
        return FileResponse(path, filename=filename, media_type=media_type, headers=headers)
    return Response(read_plain(path), media_type=media_type or mimetypes.guess_type(filename)[0] or "application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}", **(headers or {})})


def old_copies() -> list[Path]:
    return [p for p in (OLD_COPY, KEPT) if p.is_dir()]


def delete_old_copy() -> None:
    for p in old_copies():
        shutil.rmtree(p, ignore_errors=True)
