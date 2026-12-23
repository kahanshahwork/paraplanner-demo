"""Temporary: where does route_abuse_test spend its time on Windows?"""
import faulthandler, io, sys, time, collections, runpy, pathlib, cProfile, pstats
tests = pathlib.Path(__file__).resolve().parents[2] / "backend" / "tests"
sys.path.insert(0, str(tests))
from fastapi.testclient import TestClient
spent, count = collections.Counter(), collections.Counter()
real = TestClient.request
def timed(self, method, url, *a, **k):
    t = time.perf_counter()
    try:
        return real(self, method, url, *a, **k)
    finally:
        key = method + " " + "/".join(x if len(x) < 24 else "*" for x in str(url).split("/")[:5])
        spent[key] += time.perf_counter() - t
        count[key] += 1
TestClient.request = timed
start = time.perf_counter()
def report(head):
    top = "%0A".join(f"{s:7.1f}s {count[k]:5} {k[:90]}" for k, s in spent.most_common(15))
    print(f"::notice title={head}::total {time.perf_counter()-start:.0f}s, {sum(count.values())} requests%0A{top}", file=sys.__stdout__, flush=True)
import threading, traceback
def watchdog():
    time.sleep(1200)
    frames = "%0A".join(l.strip() for f in sys._current_frames().values() for l in traceback.format_stack(f)[-6:])
    print(f"::error title=stuck::{frames[:3500]}", file=sys.__stdout__, flush=True)
    report("unfinished")
    import os; os._exit(1)
threading.Thread(target=watchdog, daemon=True).start()
sys.argv = [str(tests / "route_abuse_test.py")]
try:
    runpy.run_path(sys.argv[0], run_name="__main__")
finally:
    report("finished")
