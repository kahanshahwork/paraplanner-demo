#!/usr/bin/env python3
"""The scheduled task that runs the update service, and its command line.

    python updater_task_test.py

WHAT THIS GUARDS. If the task is wrong the update service silently never runs, and
nothing says so until a client is three versions behind. The usual ways to get it
wrong are checked here: not running on battery, not running as SYSTEM, a path with
an ampersand breaking the XML, the wrong encoding for Task Scheduler.

NOT PROVEN HERE: that Windows accepts the file. That needs a real PC (see SETUP.md,
'Check the update service on a PC').
"""
import pathlib
import sys
import xml.etree.ElementTree as ET

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "updater"))
import winops      # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  — {detail}" if detail and not cond else ""))


NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
app = r"C:\Program Files\ParaIQ & Sons <x>"
xml = winops.task_xml(app, "ParaIQ Updater")
root = ET.fromstring(xml.split("?>", 1)[1])          # parses at all, with the odd characters escaped


def val(path):
    e = root.find(path, NS)
    return e.text if e is not None else None


print("\n-- the task definition ---------------------------------------")
check("it is well-formed XML even when the folder name has & and <", root is not None)
check("it runs as SYSTEM (S-1-5-18) with the highest privileges",
      val("t:Principals/t:Principal/t:UserId") == "S-1-5-18" and val("t:Principals/t:Principal/t:RunLevel") == "HighestAvailable")
check("it runs at start-up, after a delay", root.find("t:Triggers/t:BootTrigger/t:Delay", NS).text.startswith("PT"))
check("and every four hours", val("t:Triggers/t:TimeTrigger/t:Repetition/t:Interval") == "PT4H")
check("on battery too (a laptop is on battery most of the day)",
      val("t:Settings/t:DisallowStartIfOnBatteries") == "false" and val("t:Settings/t:StopIfGoingOnBatteries") == "false")
check("a PC that was off at the time runs it when it wakes", val("t:Settings/t:StartWhenAvailable") == "true")
check("only when the network is up", val("t:Settings/t:RunOnlyIfNetworkAvailable") == "true")
check("never two at once, and a time limit", val("t:Settings/t:MultipleInstancesPolicy") == "IgnoreNew" and val("t:Settings/t:ExecutionTimeLimit") == "PT30M")
check("hidden", val("t:Settings/t:Hidden") == "true")
check("it starts the BUNDLED interpreter (pythonw, no console) on the updater script",
      val("t:Actions/t:Exec/t:Command").replace("/", "\\").endswith("python\\pythonw.exe")
      and val("t:Actions/t:Exec/t:Arguments").strip('"').replace("/", "\\").endswith("updater\\updater.py"))
check("the script path is quoted, so a folder with spaces works", val("t:Actions/t:Exec/t:Arguments").startswith('"'))
check("the declared encoding matches how it is written (Task Scheduler wants UTF-16)", 'encoding="UTF-16"' in xml.splitlines()[0])

print("\n-- creating and deleting it ------------------------------------")
calls = []


class R:
    def __init__(self, rc=0, out="SUCCESS"):
        self.returncode, self.stdout, self.stderr = rc, out, ""


def runner(rc=0):
    def go(args):
        calls.append(args)
        if "/XML" in args:                              # the file must exist, in UTF-16, when schtasks is called
            raw = pathlib.Path(args[args.index("/XML") + 1]).read_bytes()
            calls.append(("bom", raw[:2]))
        return R(rc)
    return go


ok, msg = winops.register_task(r"C:\P\ParaIQ", "ParaIQ Updater", runner())
check("register calls schtasks /Create with the name, the XML file and /F",
      ok and calls[0][:3] == ["schtasks", "/Create", "/TN"] and calls[0][3] == "ParaIQ Updater" and "/F" in calls[0])
check("the file it hands over is UTF-16 (byte-order mark present)", calls[1] == ("bom", b"\xff\xfe"))
check("the temporary file is removed afterwards", not pathlib.Path(calls[0][calls[0].index("/XML") + 1]).exists())
ok, _ = winops.register_task(r"C:\P\ParaIQ", "ParaIQ Updater", runner(rc=1))
check("a failure is reported, not raised", ok is False)
calls.clear()
ok, _ = winops.delete_task("ParaIQ Updater", runner())
check("delete calls schtasks /Delete /F", ok and calls[0] == ["schtasks", "/Delete", "/TN", "ParaIQ Updater", "/F"])


def boom(args):
    raise OSError("no schtasks")


check("a missing schtasks is reported, not raised", winops.delete_task("x", boom)[0] is False and winops.register_task("C:\\x", "x", boom)[0] is False)

print("\n-- the command line ---------------------------------------------")
src = (HERE / "updater" / "updater.py").read_text(encoding="utf-8")
check("the updater has --install-task and --remove-task for the installer", '"--install-task"' in src and '"--remove-task"' in src)
check("the task name is the one the installer's generated include uses",
      'f"{loc[\'app_name\']} Updater"' in src and "#define UpdaterTask      \"{ch.app_name} Updater\"" in (HERE / "channel_iss.py").read_text(encoding="utf-8").replace("f'", "").replace("',", ""))

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
for f in FAIL:
    print("  -", f)
sys.exit(1 if FAIL else 0)
