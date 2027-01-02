"""The locked list of what is really in the data folder.

On disk there is only `objects/<random>.enc` and the list itself, so nothing shows which file is
whose, what it is called or what kind it is. The list maps the names and folders the app uses to
those random files, and is itself encrypted.

LOSING THE LIST WOULD LOSE THE NAMES, so there are always two: `index.enc` and `index.bak`, the
one before. A random file that a change replaces is not deleted until the change after it, so the
older list still points at files that exist and can be restored from as it stands.
"""
from __future__ import annotations

import json
import os
import secrets
import time
from pathlib import Path

from app.storage.lockfile import LockError, seal, unseal

# A folder is {"d": {key: node}}, a file {"o": random name, "s": size, "m": changed}.
# Every node also has "n", its name as the app wrote it. Keys ignore case where Windows does.


def key(name: str) -> str:
    return os.path.normcase(name)


class Index:
    def __init__(self, root: Path, data_key: bytes, opener, replacer):
        """`opener` and `replacer` are the real open and os.replace."""
        self.root = Path(root)
        self.objects = self.root / "objects"
        self.file = self.root / "index.enc"
        self.backup = self.root / "index.bak"
        self._key, self._open, self._replace = data_key, opener, replacer
        self.tree = {"n": "", "d": {}}
        self.dead: list[str] = []          # replaced by the last change: deleted by the next
        self.restored = False
        self.hold = False                  # True while converting: one save at the end

    # -- the list on disk -------------------------------------------------------------------

    def _read(self, path: Path) -> bytes:
        with self._open(path, "rb") as f:
            return f.read()

    def _put(self, path: Path, data: bytes) -> None:
        tmp = path.with_name(path.name + ".writing")
        with self._open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        for wait in (0.02, 0.1, 0.4, 1.6, None):       # Windows: somebody may be reading it
            try:
                self._replace(tmp, path)
                return
            except PermissionError:
                if wait is None:
                    raise
                time.sleep(wait)

    def load(self) -> None:
        if not self.file.exists() and not self.backup.exists():
            return
        for path in (self.file, self.backup):
            try:
                got = json.loads(unseal(self._key, self._read(path)))
                self.tree, self.dead = got["tree"], got.get("dead", [])
                self.restored = path == self.backup
                if self.restored:
                    self.dead = []         # the older list may still point at these
                    self._put(self.file, self._read(self.backup))
                return
            except (OSError, ValueError, KeyError, LockError):
                continue
        raise LockError("The list of files can't be read, and neither can its backup. "
                        "Restore index.enc or index.bak from a copy of the data folder.")

    def save(self) -> None:
        if self.hold:
            return
        blob = seal(self._key, json.dumps({"tree": self.tree, "dead": self.dead},
                                          separators=(",", ":")).encode("utf-8"))
        if self.file.exists():
            self._put(self.backup, self._read(self.file))
        self._put(self.file, blob)

    def _changed(self, dropped: list[str]) -> None:
        """Save, then delete what the change BEFORE this one replaced."""
        if self.hold:
            self.dead += dropped
            return
        old, self.dead = self.dead, dropped
        self.save()
        for name in old:
            try:
                os.remove(self.objects / name)
            except OSError:
                pass

    # -- looking ----------------------------------------------------------------------------

    def find(self, parts: list[str]) -> dict | None:
        node = self.tree
        for p in parts:
            node = node.get("d", {}).get(key(p))
            if node is None:
                return None
        return node

    def _parent(self, parts: list[str]) -> dict:
        parent = self.find(parts[:-1])
        if parent is None or "d" not in parent:
            raise FileNotFoundError(2, "No such folder", "/".join(parts[:-1]))
        return parent

    def _file(self, parts: list[str]) -> dict:
        node = self.find(parts)
        if node is None:
            raise FileNotFoundError(2, "No such file", "/".join(parts))
        if "d" in node:
            raise IsADirectoryError(21, "Is a folder", "/".join(parts))
        return node

    def listing(self, parts: list[str]) -> list[dict]:
        node = self.find(parts)
        if node is None:
            raise FileNotFoundError(2, "No such folder", "/".join(parts))
        if "d" not in node:
            raise NotADirectoryError(20, "Not a folder", "/".join(parts))
        return list(node["d"].values())

    # -- contents ---------------------------------------------------------------------------

    def read(self, parts: list[str]) -> bytes:
        return unseal(self._key, self._read(self.objects / self._file(parts)["o"]))

    def write(self, parts: list[str], data: bytes, modified: float | None = None) -> None:
        parent = self._parent(parts)
        old = parent["d"].get(key(parts[-1]))
        if old is not None and "d" in old:
            raise IsADirectoryError(21, "Is a folder", "/".join(parts))
        self.objects.mkdir(exist_ok=True)
        name = secrets.token_urlsafe(15).replace("_", "a").replace("-", "b") + ".enc"
        self._put(self.objects / name, seal(self._key, data))
        parent["d"][key(parts[-1])] = {"n": parts[-1], "o": name, "s": len(data), "m": modified or time.time()}
        self._changed([old["o"]] if old else [])

    # -- folders and names ------------------------------------------------------------------

    def mkdir(self, parts: list[str]) -> None:
        parent = self._parent(parts)
        if key(parts[-1]) in parent["d"]:
            raise FileExistsError(17, "File exists", "/".join(parts))
        parent["d"][key(parts[-1])] = {"n": parts[-1], "d": {}, "m": time.time()}
        self._changed([])

    def remove(self, parts: list[str]) -> None:
        node = self._file(parts)
        del self._parent(parts)["d"][key(parts[-1])]
        self._changed([node["o"]])

    def rmdir(self, parts: list[str]) -> None:
        if self.listing(parts):
            raise OSError(39, "Folder not empty", "/".join(parts))
        del self._parent(parts)["d"][key(parts[-1])]
        self._changed([])

    def rmtree(self, parts: list[str]) -> None:
        self.listing(parts)
        gone = self._objects_under(self.find(parts))
        if parts:
            del self._parent(parts)["d"][key(parts[-1])]
        else:
            self.tree["d"] = {}
        self._changed(gone)

    def _objects_under(self, node: dict) -> list[str]:
        if "d" not in node:
            return [node["o"]]
        return [o for child in node["d"].values() for o in self._objects_under(child)]

    def move(self, src: list[str], dst: list[str], replacing: bool) -> None:
        node = self.find(src)
        if node is None:
            raise FileNotFoundError(2, "No such file", "/".join(src))
        old_parent, new_parent = self._parent(src), self._parent(dst)
        if [key(p) for p in src] == [key(p) for p in dst[:len(src)]] and len(dst) > len(src):
            raise OSError(22, "A folder can't be moved into itself")
        there = new_parent["d"].get(key(dst[-1]))
        dropped = []
        if there is not None and there is not node:
            if not replacing:
                raise FileExistsError(17, "File exists", "/".join(dst))
            if "d" in there:
                if "d" not in node or there["d"]:
                    raise OSError(39, "Folder not empty", "/".join(dst))
            elif "d" in node:
                raise NotADirectoryError(20, "Not a folder", "/".join(dst))
            else:
                dropped = [there["o"]]
        del old_parent["d"][key(src[-1])]
        node["n"] = dst[-1]
        new_parent["d"][key(dst[-1])] = node
        self._changed(dropped)

    def touch(self, parts: list[str], modified: float) -> None:
        node = self.find(parts)
        if node is None:
            raise FileNotFoundError(2, "No such file", "/".join(parts))
        node["m"] = modified
        self._changed([])
