"""A prepared document is sent to the model exactly as it was prepared, as in 0.7.22:
no page pictures, no text taken out, nothing added to the request about it.
Run:  python tests/files_as_is_test.py
"""
import base64
import os
import tempfile

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="asis-")
os.environ["PP_OPENROUTER_API_KEY"] = "test-key"
import _paths  # noqa: F401,E402

from app.services import model_router, net, privacy  # noqa: E402

PASS, FAIL = [], []


def check(name, cond):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name)


PART = {"type": "file", "file": {"filename": "D0.pdf", "file_data":
        "data:application/pdf;base64," + base64.b64encode(b"%PDF-1.4 made up").decode()}}
MSG = [{"role": "system", "content": "read"}, {"role": "user", "content": [{"type": "text", "text": "hello"}, PART]}]
sent = []


class Stop(Exception):
    pass


class Fake:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def post(self, url, headers=None, json=None):
        sent.append(json)
        raise Stop


net.client = lambda **kw: Fake()
privacy.check = lambda base, model: []
for model in ("openrouter:x/reads-files", "openrouter:x/words-only"):
    sent.clear()
    try:
        model_router.router.complete(model_id=model, messages=MSG)
    except Stop:
        pass
    got = sent[0] if sent else {}
    check(f"{model}: the file part goes unchanged", bool(got) and got["messages"][1]["content"] == MSG[1]["content"])
    check(f"{model}: nothing is added about how to read it", bool(got) and "plugins" not in got and "only" not in got["provider"])

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
raise SystemExit(1 if FAIL else 0)
