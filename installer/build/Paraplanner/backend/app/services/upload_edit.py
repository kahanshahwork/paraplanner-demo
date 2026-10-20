"""
Taking one document out of the app's stored copy of an uploaded archive.

WHY THIS EXISTS. When someone uploads an archive (a .zip), the app keeps its own
copy under the case's uploads folder and prepares every document inside it. The
adviser's ORIGINAL file is somewhere else entirely and is never touched. If they
remove one prepared document, they mean "I do not want this in the app" — so the
app's copy of the archive has to lose it too. Otherwise "Redo all conversions"
would quietly bring it back, which is hiding, not removing.

WHAT IS TOUCHED. Only the app's stored copy. It is rewritten without that one
member and swapped in atomically (a temp file, then replace), so a failure
part-way leaves the old copy intact rather than half a file. Every other member
is copied across byte for byte.

NESTED ARCHIVES. A document can sit inside an archive that is itself inside an
archive. The render layer lays each archive out as a folder, so a prepared
document's path is a mix of real folders and archive names. The path is walked
down: at each step, if the remaining path is a member it is removed; if
"<folder>.zip" is a member, that inner archive is rebuilt without the document
and written back in place.

Standard library only. Nothing is executed.
"""
from __future__ import annotations

import io
import os
import tempfile
import zipfile
from pathlib import Path


def _copy_except(src: zipfile.ZipFile, dst: zipfile.ZipFile, skip: str,
                 replace: dict[str, bytes] | None = None) -> None:
    for info in src.infolist():
        if info.filename == skip:
            continue
        if replace and info.filename in replace:
            dst.writestr(info.filename, replace[info.filename],
                         compress_type=zipfile.ZIP_DEFLATED)
            continue
        dst.writestr(info, src.read(info.filename))


def _is_zip_name(name: str) -> bool:
    return name.lower().endswith(".zip")


def _remove_in(src: zipfile.ZipFile, parts: list[str]):
    """→ (found, replacements). `replacements` maps a member name to rebuilt
    bytes (a nested archive) or is empty when the member itself is to be dropped;
    `skip` is returned alongside. Returns (skip_name | None, replace_map)."""
    names = {i.filename for i in src.infolist()}
    # try every split: the first k parts are a path inside this archive
    for k in range(len(parts), 0, -1):
        head = "/".join(parts[:k])
        rest = parts[k:]
        if not rest and head in names:
            return head, {}
        if rest:
            for cand in (head + ".zip", head + ".ZIP", head + ".Zip"):
                if cand in names:
                    try:
                        nested = zipfile.ZipFile(io.BytesIO(src.read(cand)))
                    except zipfile.BadZipFile:
                        continue
                    skip_inner, repl_inner = _remove_in(nested, rest)
                    if skip_inner is None and not repl_inner:
                        continue
                    out = io.BytesIO()
                    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as w:
                        _copy_except(nested, w, skip_inner or "", repl_inner)
                    return None, {cand: out.getvalue()}
    return None, {}


def remove_member(archive: Path, parts: list[str]) -> bool:
    """Rewrite `archive` without the document at `parts` (its path inside the
    archive, as folders and a filename). → True if something was removed.

    An archive left with nothing in it is deleted."""
    if not parts or not archive.is_file():
        return False
    try:
        src = zipfile.ZipFile(archive)
    except zipfile.BadZipFile:
        return False
    with src:
        skip, repl = _remove_in(src, parts)
        if skip is None and not repl:
            return False
        fd, tmp = tempfile.mkstemp(suffix=".zip", dir=str(archive.parent))
        os.close(fd)
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
                _copy_except(src, dst, skip or "", repl)
            with zipfile.ZipFile(tmp) as check:
                remaining = [i for i in check.infolist() if not i.filename.endswith("/")]
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    if not remaining:
        os.unlink(tmp)
        archive.unlink()
        return True
    os.replace(tmp, archive)
    return True
