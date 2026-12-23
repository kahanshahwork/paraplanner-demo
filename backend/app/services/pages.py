"""
PDF documents, put into the form the assigned model can take.

A model that reads PDF files gets the file as it is. A model that reads pictures but
not files gets, for each page, the exact text and one picture of the whole page. A
page is never shrunk, cropped or paired with another to make room. When the pictures
do not all fit in one request, pages that hold only plain text go as their text,
which loses nothing; pages with tables, charts, pictures or no text always go as
pictures. If those alone do not fit, the run is refused in words. Nothing is ever
left out quietly.

Each hosting service has its own limit on pictures and request size. A limit found
with tools/image_limit_test.py is entered on the control panel, per host. A host with
none entered gets the strictest seen so far (64 pictures and 16 MB a request,
Baseten, December 2026).
"""
from __future__ import annotations

import base64
import io
import os
import threading

MAX_IMAGES = int(os.getenv("PP_MAX_PAGE_IMAGES", "64"))
MAX_IMAGE_CHARS = int(os.getenv("PP_MAX_PAGE_IMAGE_CHARS", str(14_500_000)))
LONG_SIDE = int(os.getenv("PP_PAGE_LONG_SIDE", "1754"))       # A4 at 150 dots an inch
LOSSLESS_CAP = 600_000
_PDF_PREFIX = "data:application/pdf;base64,"
# The PDF library is not safe to call from two threads at once.
_lock = threading.Lock()


class PagesRefused(ValueError):
    """The message is shown to the person."""


def limits(order: list[str], by_host: dict) -> tuple[int, int, bool]:
    """(pictures, characters of pictures, keep to these hosts) for a request that may
    be served by `order`. A raised limit holds only if every host that may serve it
    has one, so a fallback cannot land on a stricter one."""
    found = []
    for tag in order or []:
        entry = by_host.get(tag) or by_host.get(tag.split("/")[0])
        if not isinstance(entry, dict):
            return MAX_IMAGES, MAX_IMAGE_CHARS, False
        images = int(entry.get("images") or MAX_IMAGES)
        # Megabytes of request, less room for base64 words and the kit.
        chars = int(float(entry["mb"]) * 900_000) if entry.get("mb") else MAX_IMAGE_CHARS
        found.append((images, chars))
    if not found:
        return MAX_IMAGES, MAX_IMAGE_CHARS, False
    images, chars = min(f[0] for f in found), min(f[1] for f in found)
    return images, chars, images > MAX_IMAGES or chars > MAX_IMAGE_CHARS


def _visual(page, text: str, size: tuple[float, float]) -> bool:
    """Does this page hold anything its text alone would not carry?"""
    import pypdfium2.raw as raw
    if len(text) < 12:
        return True
    area = size[0] * size[1] or 1
    drawn = 0
    for obj in page.get_objects(max_depth=4):
        if obj.type == raw.FPDF_PAGEOBJ_SHADING:
            return True
        if obj.type == raw.FPDF_PAGEOBJ_PATH:
            drawn += 1
            if drawn >= 6:                       # more than a rule or two: a table or a chart
                return True
        elif obj.type == raw.FPDF_PAGEOBJ_IMAGE:
            left, bottom, right, top = obj.get_bounds()
            if (right - left) * (top - bottom) > 0.03 * area:     # not a small logo
                return True
    return False


def _picture(page, size: tuple[float, float]) -> str:
    """The whole page as a data URL, without loss. Only a page that stays very large
    that way (a colour scan or a photograph) is saved as a high-quality JPEG."""
    image = page.render(scale=LONG_SIDE / max(size)).to_pil().convert("RGB")
    kind, out = "webp", io.BytesIO()
    image.save(out, format="WEBP", lossless=True, method=3)
    if out.tell() > LOSSLESS_CAP:
        kind, out = "jpeg", io.BytesIO()
        image.save(out, format="JPEG", quality=92, subsampling=0)
    return f"data:image/{kind};base64,{base64.b64encode(out.getvalue()).decode('ascii')}"


def read_pdf(data: bytes) -> list[dict]:
    """[{text, visual, size}] for each page."""
    import pypdfium2 as pdfium
    with _lock:
        pdf = pdfium.PdfDocument(data)
        try:
            out = []
            for page in pdf:
                size = page.get_size()
                text = page.get_textpage().get_text_bounded().replace("\r\n", "\n").strip()
                out.append({"text": text, "visual": _visual(page, text, size), "size": size})
            return out
        finally:
            pdf.close()


def _pictures(data: bytes, wanted: list[int]) -> dict[int, str]:
    import pypdfium2 as pdfium
    with _lock:
        pdf = pdfium.PdfDocument(data)
        try:
            return {i: _picture(pdf[i], pdf[i].get_size()) for i in wanted}
        finally:
            pdf.close()


def _is_pdf(part) -> bool:
    return (isinstance(part, dict) and part.get("type") == "file"
            and str((part.get("file") or {}).get("file_data", "")).startswith(_PDF_PREFIX))


def _bare(part: dict) -> dict:
    return {k: v for k, v in part.items() if k != "aiq_required"}


def adapt(messages: list[dict], takes_file: bool | None, takes_image: bool | None,
          max_images: int = 0, max_chars: int = 0) -> list[dict]:
    """The messages as the model can take them. `None` means it could not be found out.

    A part marked `aiq_required` must be seen as it is (the compliance review); it is
    never left to the service to turn into something else.
    """
    parts = [p for m in messages if isinstance(m.get("content"), list) for p in m["content"]]
    pdfs = [p for p in parts if _is_pdf(p)]
    if not pdfs:
        return messages
    required = [p for p in pdfs if p.get("aiq_required")]

    def rebuilt(replace: dict) -> list[dict]:
        out = []
        for m in messages:
            if not isinstance(m.get("content"), list):
                out.append(m)
                continue
            content = []
            for p in m["content"]:
                content += replace.get(id(p), [_bare(p) if isinstance(p, dict) else p])
            out.append({**m, "content": content})
        return out

    if takes_file:
        return rebuilt({})
    if takes_file is None or takes_image is None:
        if required:
            raise PagesRefused("The service could not be checked, so nothing was sent. Please try again in a few minutes.")
        return messages

    try:
        docs = [(p, base64.b64decode(p["file"]["file_data"][len(_PDF_PREFIX):])) for p in pdfs]
        read = [(p, data, read_pdf(data)) for p, data in docs]
    except Exception as exc:                                   # noqa: BLE001
        raise PagesRefused("One of the PDF files could not be opened. Save a new copy of it and add that.") from exc

    if not takes_image:                                        # words only
        if any(len(pg["text"]) < 12 for p, _, pages in read if p.get("aiq_required") for pg in pages):
            raise PagesRefused("Some pages are pictures and cannot be read by the service set up for this task. "
                               "Please tell your supplier.")
        return rebuilt({id(p): [_text_part(p, i, pg) for i, pg in enumerate(pages)]
                        for p, _, pages in read if p.get("aiq_required")})

    others = sum(1 for p in parts if isinstance(p, dict) and p.get("type") == "image_url")
    room = (max_images or MAX_IMAGES) - others
    every = [list(range(len(pages))) for _, _, pages in read]
    visual = [[i for i, pg in enumerate(pages) if pg["visual"]] for _, _, pages in read]
    for wanted in (every, visual):
        if sum(map(len, wanted)) > room:
            continue
        shots = [_pictures(data, w) for (_, data, _), w in zip(read, wanted)]
        if sum(len(u) for s in shots for u in s.values()) > (max_chars or MAX_IMAGE_CHARS):
            continue
        replace = {}
        for (p, _, pages), got in zip(read, shots):
            new = []
            for i, pg in enumerate(pages):
                new.append(_text_part(p, i, pg, pictured=i in got))
                if i in got:
                    new.append({"type": "image_url", "image_url": {"url": got[i]}})
            replace[id(p)] = new
        return rebuilt(replace)
    raise PagesRefused(f"These documents have too many pages with tables, charts or pictures to send together "
                       f"({sum(map(len, visual))} such pages). Take out the documents the advice does not rest on, "
                       f"or tell your supplier.")


def _text_part(part: dict, i: int, page: dict, pictured: bool = False) -> dict:
    name = part["file"].get("filename") or "document"
    note = "; the picture of this page follows" if pictured else ""
    return {"type": "text", "text": f"[{name}, page {i + 1}{note}]\n{page['text'] or '(no text on this page)'}"}
