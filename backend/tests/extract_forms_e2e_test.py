"""
A fillable form goes in; the model receives it flattened; a malformed result
is named, not shown as "$NaN".

    python tests/extract_forms_e2e_test.py

The two unit suites prove each piece (pdf_forms.flatten, extraction.check_ccm).
This proves the WIRING between them and the rest of the product, which is where
a feature like this quietly stops working:

  * upload -> prepare: the manifest row says the form values were added to the
    page, and the file kept for the case has no form fields left;
  * prepare -> extract: the bytes actually handed to the model are THAT
    flattened file (decoded from the very request the model would receive),
    not the original with its loose field list;
  * extract -> result: a model answer that breaks the output spec comes back
    with the offending parameter named, in the stream's final event AND in the
    saved record the screen reloads, with the picture itself unchanged.

No model key is needed: model_router.router.stream is replaced with a fake that
records what it was sent and answers with a canned picture, so this runs
anywhere. The fake answers with the exact shape of the reported failure.
"""
import base64
import io
import json
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="ppformse2e-")
os.environ["PP_DATA_ROOT"] = _TMP
os.environ.setdefault("PP_DEFAULT_EXTRACTION_MODEL", "openrouter:test/default-model")
import _paths  # noqa: F401,E402
import app.core.settings as _boot                      # noqa: E402
import test_activation_support                 # noqa: F401,E402  (licenses this install)
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from pathlib import Path                                # noqa: E402
from fastapi.testclient import TestClient               # noqa: E402
from pypdf import PdfReader                             # noqa: E402

from app.main import app                                 # noqa: E402
from app.services import model_router                    # noqa: E402
from app.services import extraction as extraction_service  # noqa: E402
from app.services import picture                          # noqa: E402
from pdf_forms_support import make_form                  # noqa: E402

PASS = FAIL = 0


def check(name, got, want=True, note=""):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}\n         got  {got!r}\n         want {want!r}"
              + (f"\n         {note}" if note else ""))


def widgets_in(pdf_bytes: bytes) -> int:
    r = PdfReader(io.BytesIO(pdf_bytes))
    return sum(1 for p in r.pages for a in (p.get("/Annots") or [])
               if a.get_object().get("/Subtype") == "/Widget")


form = Path(_TMP) / "factfind.pdf"
make_form(form, [
    {"name": "IV2", "kind": "text", "label": "Household contents",
     "rect": (150, 200, 230, 214), "value": "10000", "shown": "10,000"},
    {"name": "MVINSIV2", "kind": "text", "label": "Motor vehicle",
     "rect": (150, 150, 230, 164), "value": "50000", "shown": "50,000"},
])

# What the model "answers" — the shape of the reported failure: one parameter
# typed AUD whose value is a pasted block of field codes, status unknown.
BAD_VALUE = "IV2: 10000; MVINSIV2: 50000"
PICTURE = {"areas": [{"area_id": "a_assets", "label": "Assets and liabilities", "parameters": [
    {"param_id": "p_ok", "label": "Household contents", "value": 10000, "unit": "AUD",
     "status": "established", "provenance": []},
    {"param_id": "p_form", "label": "Lifestyle asset form values", "value": BAD_VALUE,
     "unit": "AUD", "status": "unknown", "provenance": []},
]}], "subjects": [], "narratives": []}

sent: dict = {}


def fake_stream(*a, **k):
    sent["messages"] = k.get("messages")
    text = json.dumps(PICTURE)
    yield {"type": "delta", "text": text}
    yield {"type": "done", "text": text, "tokens_in": 10, "tokens_out": 20}


with TestClient(app) as c:
    print("\n-- upload and prepare ------------------------------------------")
    c.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                     "display_name": "Owner", "firm_name": "Forms E2E Firm"})
    adv = c.post("/api/advisors", json={"name": "A. Adviser"}).json()
    cl = c.post("/api/clients", json={"display_name": "Form Client",
                                      "advisor_id": adv["advisor_id"]}).json()
    cid = cl["client_id"]
    cs = c.post(f"/api/clients/{cid}/cases",
                json={"client_id": cid, "year": "2026", "name": "SoA 2026"}).json()
    case_id = cs["case_id"]
    base = f"/api/clients/{cid}/cases/{case_id}"

    with open(form, "rb") as f:
        up = c.post(f"{base}/upload", files={"files": ("factfind.pdf", f, "application/pdf")})
    check("upload accepted", up.status_code, 200)

    prep = c.post(f"{base}/prepare").json()
    item = next((i for i in prep.get("items", []) if i.get("source") == "factfind.pdf"), None)
    check("the form appears in the manifest", item is not None, note=str(prep)[:400])
    item = item or {}
    check("the manifest says form values were added to the page",
          "form values added" in item.get("outcome", ""), True, note=item.get("outcome"))
    check("the manifest carries the counts",
          (item.get("check", {}).get("form_fields"), item.get("check", {}).get("form_filled")),
          (2, 2))

    pv = c.get(f"{base}/preview", params={"id": item.get("id")})
    check("the kept file opens", pv.status_code, 200)
    check("the kept file has no form fields left", widgets_in(pv.content), 0)

    sel = c.put(f"{base}/selection", json={"selected": [item.get("id")]})
    check("selected to send", sel.status_code, 200)

    print("\n-- extract: what the model receives, and what comes back ---------")
    orig_prompt = extraction_service.comprehension_system_prompt
    orig_stream = model_router.router.stream
    extraction_service.comprehension_system_prompt = lambda: "test system prompt"
    model_router.router.stream = fake_stream
    try:
        resp = c.get(f"{base}/extract-stream")
    finally:
        extraction_service.comprehension_system_prompt = orig_prompt
        model_router.router.stream = orig_stream

    check("the stream completes", resp.status_code, 200)
    events = [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]
    final = next((e for e in events if e.get("type") == "complete"), {})
    check("it finished ok", final.get("ok"), True, note=resp.text[:400])

    parts = [p for m in (sent.get("messages") or []) if m.get("role") == "user"
             for p in (m["content"] if isinstance(m["content"], list) else [])]
    pdf_parts = [p for p in parts if p.get("type") == "file"]
    check("one PDF part went to the model", len(pdf_parts), 1)
    if pdf_parts:
        b64 = pdf_parts[0]["file"]["file_data"].split(",", 1)[1]
        raw = base64.b64decode(b64)
        check("the PDF the model receives has NO form fields", widgets_in(raw), 0)
        text = "".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(raw)).pages)
        check("and the typed values are in its page text, beside their labels",
              "10,000" in text and "50,000" in text and "Household contents" in text, True,
              note=text[:200])

    checks = final.get("output_checks") or []
    check("the final event names the offending parameter",
          [(x.get("param_id"), x.get("label")) for x in checks],
          [("p_form", "Lifestyle asset form values")])
    check("the clean parameter is not named",
          any(x.get("param_id") == "p_ok" for x in checks), False)
    check("nothing but the app's own fields is added to the picture",
          final.get("ccm"), picture.settle(PICTURE))

    saved = c.get(f"{base}/extraction").json()
    check("the saved record carries the same findings",
          [x.get("param_id") for x in saved.get("output_checks", [])], ["p_form"])
    check("the saved picture still holds the model's text exactly as written",
          saved["draft_ccm"]["areas"][0]["parameters"][1]["value"], BAD_VALUE)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
