"""Every AI call asks for zero data retention, and there is no way round it.

Run:  python tests/privacy_test.py
"""
import json
import logging
import os
import pathlib
import re
import tempfile

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="ppprivacy-")
import _paths  # noqa: F401,E402
from app.core.config import PROVIDERS
from app.services import model_router as mr
from app.services import net, privacy, public_error

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  - {detail}" if not cond and detail else ""))


BACKEND = pathlib.Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
MODEL = "openrouter:vendor/some-model"

print("\n-- nothing else in the product can reach an AI service -------------")
SEND = re.compile(r"chat/completions|/v1/messages|/v1/responses|/v1/completions|/v1/embeddings"
                  r"|api\.anthropic\.com|api\.openai\.com|integrate\.api\.nvidia|generativelanguage")
found = sorted({f.relative_to(ROOT).as_posix()
                for folder in ("backend/app", "kit-service", "trial", "installer")
                for f in (ROOT / folder).rglob("*") if f.suffix in {".py", ".js", ".mjs"}
                and "node_modules" not in f.parts and not re.search(r"_test\.|test_", f.name)
                and SEND.search(f.read_text(encoding="utf-8", errors="replace"))})
check("only the router knows where to send", found == ["backend/app/services/model_router.py"], str(found))
source = (BACKEND / "app/services/model_router.py").read_text(encoding="utf-8")
bodies = re.findall(r"json=([\w.]+)", source)
check("and every body it sends goes through the rule", bodies and set(bodies) == {"privacy.apply"}, str(bodies))
check("the only service is the one the rule is written for", list(PROVIDERS) == ["openrouter"])
check("nothing turns the rule off", not re.search(r"environ|getenv|_settings", (BACKEND / "app/services/privacy.py").read_text(encoding="utf-8")))


class Reply:
    def __init__(self, status, body=None):
        self.status_code, self.body = status, body or {}
        self.text = json.dumps(self.body)

    def json(self):
        return self.body

    def read(self):
        return b""

    def iter_lines(self):
        yield 'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}'
        yield "data: [DONE]"

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


sent, replies, listed = [], [], []


class Client:
    def __init__(self, **kw):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url, **kw):
        return Reply(200, {"data": listed})

    def post(self, url, headers=None, json=None):
        sent.append(json)
        return replies.pop(0) if replies else Reply(200, {"choices": [{"message": {"content": "ok"}}]})

    def stream(self, method, url, headers=None, json=None):
        sent.append(json)
        return replies.pop(0) if replies else Reply(200)


net.client = lambda **kw: Client()
real_get = mr._settings.get
mr._settings.get = lambda key, default="": "sk-test" if key.endswith("_API_KEY") else real_get(key, default)
mr._renewed_key = lambda old: "sk-new"


def private(payload):
    p = payload.get("provider") or {}
    return p.get("zdr") is True and p.get("data_collection") == "deny"


def reset(rows=None, *answers):
    sent.clear()
    replies[:] = answers
    listed[:] = rows if rows is not None else [{"model_id": "vendor/some-model", "tag": "a/fp8"}]
    privacy._cache.update(at=0.0, rows=None, tried=0.0)


ask = [{"role": "user", "content": "Client: Morgan Example."}]
error = lambda status, message: Reply(status, {"error": {"message": message}})

print("\n-- every attempt carries it ----------------------------------------")
for name, answers in (("a plain call", ()), ("a renewed key", (error(401, "bad key"),)),
                      ("a refused setting", (error(400, "Unsupported parameter: reasoning"),))):
    reset(None, *answers)
    mr.router.complete(MODEL, ask, reasoning_effort="high")
    check(f"{name}, answered whole", sent and all(map(private, sent)), str(sent)[:300])
    reset(None, *answers)
    list(mr.router.stream(MODEL, ask, reasoning_effort="high"))
    check(f"{name}, streamed", sent and all(map(private, sent)), str(sent)[:300])
reset()
mr.pinned_providers_for = lambda model, order: list(order)
from app.services import task_models  # noqa: E402
task_models.apply_providers({"vendor/some-model": ["pinned/fp4"]})
for streamed in (False, True):
    reset(None, error(404, "No endpoints found for vendor/some-model."))
    list(mr.router.stream(MODEL, ask)) if streamed else mr.router.complete(MODEL, ask)
    check("a dropped pin keeps the rule" + (", streamed" if streamed else ""),
          len(sent) == 2 and all(map(private, sent)) and "order" not in sent[1]["provider"], str(sent)[:300])
task_models.apply_providers({})

print("\n-- endpoints that hold prompts for safety checks are left out ------")
reset([{"model_id": "vendor/some-model", "tag": "a/fp8"},
       {"model_id": "vendor/some-model", "tag": "b/held", "safety_retention": True}])
mr.router.complete(MODEL, ask)
check("they are named as not to be used", sent[0]["provider"].get("ignore") == ["b/held"], str(sent)[:300])

print("\n-- a model with no private endpoint: nothing is sent ---------------")
logging.getLogger("privacy").disabled = True
for rows in ([{"model_id": "other/model", "tag": "a"}],
             [{"model_id": "vendor/some-model", "tag": "b", "safety_retention": True}]):
    reset(rows)
    res = mr.router.complete(MODEL, ask)
    events = list(mr.router.stream(MODEL, ask))
    check("nothing leaves, whole or streamed", not sent and res.error == privacy.REFUSAL
          and events[-1]["type"] == "error" and events[-1]["error"] == privacy.REFUSAL, str(sent)[:200] + str(events)[-200:])
check("the screen says so plainly, naming no model", public_error.public_error(privacy.REFUSAL) == public_error.NOT_PRIVATE)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
raise SystemExit(1 if FAIL else 0)
