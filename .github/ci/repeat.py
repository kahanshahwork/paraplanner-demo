"""Temporary: run preflight as it is, and say why anything that stops did."""
import os, sys, pathlib, tempfile
repo = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo))
hook = pathlib.Path(tempfile.mkdtemp())
(hook / "sitecustomize.py").write_text(
    "import faulthandler, sys\nif any('route_abuse' in a for a in sys.orig_argv):\n"
    "    faulthandler.dump_traceback_later(600)\n")
os.environ["PYTHONPATH"] = str(hook)
import preflight
real = preflight.run
def run(s):
    s = real(s)
    if s.name == "route_abuse_test" or s.code != 0:
        kind = "notice" if s.code == 0 else "error"
        tail = "%0A".join(s.output.strip().splitlines()[-60:])[-3800:] if s.code != 0 else ""
        print(f"::{kind} title={s.name} {s.seconds:.0f}s {s.note}::code {s.code}%0A{tail}", flush=True)
    return s
preflight.run = run
sys.argv = ["preflight.py"]
sys.exit(preflight.main())
