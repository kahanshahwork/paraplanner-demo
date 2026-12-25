"""PDF pages for a model that reads pictures, the privacy rule, and neutral messages.
Run:  python tests/pages_test.py
"""
import base64
import io
import os
import random
import sys
import tempfile

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="pppages-")
import _paths  # noqa: F401,E402


from app.services import model_catalog, model_router, pages, task_models  # noqa: E402
from app.services.public_error import public_error  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  - {detail}" if not cond and detail else ""))


def part(pdf, required=True):
    return {"type": "file", **({"aiq_required": True} if required else {}),
            "file": {"filename": "D0.pdf", "file_data": "data:application/pdf;base64," + base64.b64encode(pdf).decode()}}


def refused(*a, **k):
    try:
        pages.adapt(*a, **k)
    except pages.PagesRefused as exc:
        return str(exc)
    return ""


def made_up_pdf(count: int) -> tuple[bytes, list[str]]:
    """A4 pages of real text, as Word writes them: filler, a ruled table and one code
    in 8 point print. Written by hand so the test needs no other library."""
    rnd = random.Random(7)
    codes = [str(rnd.randrange(10_000_000, 99_999_999)) for _ in range(count)]

    def text(x, y, size, words):
        return f"BT /F1 {size} Tf {x} {y} Td ({words}) Tj ET"

    streams = []
    for n, code in enumerate(codes, 1):
        ops = [text(48, 800, 12, f"Test document, page {n}")]
        ops += [text(48, 770 - row * 14, 10, "Made-up filler text for measuring. Nothing here is about anyone.")
                for row in range(34)]
        for row in range(6):
            y = 260 - row * 18
            ops += [f"48 {y} 380 18 re S", text(54, y + 5, 8, f"Item {row + 1}      {rnd.randrange(1000, 99999):,}")]
        ops.append(text(48, 110, 8, f"Reference code: {code}"))
        streams.append("\n".join(ops).encode("ascii"))

    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Count {count} /Kids [{' '.join(f'{4 + i * 2} 0 R' for i in range(count))}] >>".encode(),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, stream in enumerate(streams):
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {5 + i * 2} 0 R "
                       f"/Resources << /Font << /F1 3 0 R >> >> >>".encode())
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream")
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for number, body in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    start = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    out.write("".join(f"{o:010d} 00000 n \n" for o in offsets).encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode())
    return out.getvalue(), codes

PDF, CODES = made_up_pdf(85)
MSG = [{"role": "user", "content": [{"type": "text", "text": "hello"}, part(PDF)]}]

out = pages.adapt(MSG, True, True)[0]["content"]
check("a model that reads PDF gets the file, without the app's own mark", out[1]["type"] == "file" and "aiq_required" not in out[1])

out = pages.adapt(MSG, False, True, max_images=100)[0]["content"]
shots = [p for p in out if p["type"] == "image_url"]
texts = [p["text"] for p in out if p["type"] == "text"]
check("85 pages are 85 pictures, one page each", len(shots) == 85, str(len(shots)))
check("every page's exact text goes too, in order", all(c in t for c, t in zip(CODES, texts[1:])))
check("the pictures are small enough to send", sum(len(p["image_url"]["url"]) for p in shots) < pages.MAX_IMAGE_CHARS)

msg = refused(MSG, False, True, max_images=64)
check("too many picture pages for the host is refused in words, never cut", "85 such pages" in msg, msg)


def plain_pdf():
    """Two pages: words only, then words with a ruled table."""
    import io
    streams = [b"BT /F1 10 Tf 40 700 Td (Only words on this page, nothing drawn.) Tj ET",
               b"BT /F1 10 Tf 40 700 Td (A table follows on this page here.) Tj ET " + b" ".join(
                   f"40 {600 - i * 18} 300 18 re S".encode() for i in range(8))]
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Count 2 /Kids [4 0 R 6 0 R] >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, s in enumerate(streams):
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {5 + i * 2} 0 R "
                    f"/Resources << /Font << /F1 3 0 R >> >> >>".encode())
        objs.append(f"<< /Length {len(s)} >>\nstream\n".encode() + s + b"\nendstream")
    b, at = io.BytesIO(), []
    b.write(b"%PDF-1.4\n")
    for n, body in enumerate(objs, 1):
        at.append(b.tell())
        b.write(f"{n} 0 obj\n".encode() + body + b"\nendobj\n")
    start = b.tell()
    b.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + "".join(f"{o:010d} 00000 n \n" for o in at).encode())
    b.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode())
    return b.getvalue()


two = [{"role": "user", "content": [part(plain_pdf())]}]
out = pages.adapt(two, False, True, max_images=1)[0]["content"]
check("when not all fit, the table page is the picture and the plain page goes as its text",
      [p["type"] for p in out] == ["text", "text", "image_url"] and "Only words" in out[0]["text"], str([p["type"] for p in out]))

out = pages.adapt(two, False, False)[0]["content"]
check("a model that reads only words gets the words", [p["type"] for p in out] == ["text", "text"])
check("nothing is sent when what the model reads is unknown", "nothing was sent" in refused(two, None, None))
loose = [{"role": "user", "content": [part(plain_pdf(), required=False)]}]
check("ordinary document reading is left as before for a words-only model", pages.adapt(loose, False, False) == loose)

check("a host with no measured limit gets the cautious one", pages.limits(["baseten/fp8"], {})[0] == 64)
check("a measured host limit is used, and held to that host",
      pages.limits(["amazon-bedrock/global"], {"amazon-bedrock": {"images": 200, "mb": 40}}) == (200, 36_000_000, True))
check("a fallback host with no limit keeps the cautious one",
      pages.limits(["amazon-bedrock/global", "modal"], {"amazon-bedrock": {"images": 200}})[0] == 64)
task_models.apply_host_limits({"Baseten": {"images": 64, "mb": 16}, "bad": {"images": -1}})
check("limits from the control panel are kept, nonsense dropped", task_models.host_limits() == {"baseten": {"images": 64, "mb": 16}})

# The router asks the list of models what each one reads. Every app call with a PDF goes
# through this, so the real function is used here, on a made-up list.
model_catalog.fetch_catalog = lambda provider, force=False: {"meta": {"x/reads-files": {"takes_file": True, "supports_vision": True},
                                                                     "z-ai/glm-5.4": {"takes_file": False, "supports_vision": True}}}
check("what a model reads comes from the list", model_catalog.takes("x/reads-files") == (True, True))
check("a model not on the list is unknown, not guessed", model_catalog.takes("x/other") == (None, None))
got, extra = model_router._files_for(two, "z-ai/glm-5.4")
check("the router turns files into pages for a model that cannot read files",
      extra == {} and any(p["type"] == "image_url" for p in got[0]["content"]))
payload = model_router._add({"provider": dict(model_router.privacy.RULE)}, model_router._files_for(two, "x/reads-files")[1])
check("a model that reads files is never given an OCR copy",
      payload["plugins"] == [{"id": "file-parser", "pdf": {"engine": "native"}}])
payload = model_router._build_payload("openrouter:x/y", "x/y", [{"role": "user", "content": "hi"}], None, 0.0, False)
check("every request asks for no retention and no training", model_router.privacy.apply(payload)["provider"] == {"zdr": True, "data_collection": "deny"})

for raw, want in (("404: No endpoints found for z-ai/glm-5.4.", "not available"), ("429: Provider returned error", "busy"),
                  ("The model returned no visible text. glm", "could not complete")):
    check(f"'{raw[:24]}' reaches the screen in plain words",
          want in public_error(raw) and "glm" not in public_error(raw).lower(), public_error(raw))
check("our own messages pass unchanged", public_error("Choose at least one document.") == "Choose at least one document.")

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
raise SystemExit(1 if FAIL else 0)
