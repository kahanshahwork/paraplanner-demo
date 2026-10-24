#!/usr/bin/env python3
"""The installer takes its identity from channel.json and nowhere else.

    python channel_iss_test.py

WHY. Two apps share one PC only if Windows sees two products: two AppIds, two
install folders, two data folders, two firewall rules. If the Inno script quietly
kept ONE hard-coded value, installing the demo would upgrade the live install in
place, or the demo's data would land in a client's folder. And the live installer
must stay byte-for-byte what it always was, or an update strands every firm's
records. This checks both.
"""
from __future__ import annotations

import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import channel_iss                                          # noqa: E402
from app import channel                                     # noqa: E402

PASS, FAIL = [], []


def check(name, got, want=True, detail=""):
    ok = got == want
    (PASS if ok else FAIL).append(name)
    print(("  ok   " if ok else "  FAIL ") + name)
    if not ok:
        print(f"         got  {got!r}\n         want {want!r}" + (f"\n         {detail}" if detail else ""))


live = channel.validate(dict(channel.LIVE_DEFAULTS))
demo = channel.validate(dict(channel.DEMO_DEFAULTS))
live_inc, demo_inc = channel_iss.render(live), channel_iss.render(demo)


def defs(text):
    return dict(re.findall(r'^#define\s+(\w+)\s+"([^"]*)"', text, re.M))


print("\n-- the live installer is exactly what it always was ---------------")
d = defs(live_inc)
check("AppId line (Inno needs the doubled brace)", channel_iss.render_appid(live).splitlines()[-1],
      "AppId={{8A7C4E12-3B5D-4F91-9C2A-1D6E8F0B7A34}")
check("AppId as Windows stores it in the uninstall key (ONE opening brace)", d["AppIdGuid"],
      "{8A7C4E12-3B5D-4F91-9C2A-1D6E8F0B7A34}")
check("…and it is not the doubled spelling the AppId line needs", d["AppIdGuid"].startswith("{{"), False)
check("install folder", d["DefaultDir"], r"{autopf}\ParaIQ")
check("data folder", d["DataDir"], r"{commonappdata}\Paraplanner\data")
check("firewall rule", d["FirewallRule"], "ParaIQ")
check("port", d["AppPort"], "8000")
check("installer file prefix", d["InstallerPrefix"], "ParaIQSetup")
check("product name", d["AppName"], "ParaIQ")

print("\n-- the registry key the installer looks for is the key Windows holds (0.7.21) ----")
# Inno writes the uninstall key from the AppId line with each doubled opening
# brace turned into one. The installer's own lookup (AppIdGuid) must be that
# same text, or the old install is never found (the 0.7.19 / 0.7.20 slip).
for name, ch in (("live", live), ("demo", demo)):
    line = channel_iss.render_appid(ch).splitlines()[-1]
    inno_key_guid = line[len("AppId="):].replace("{{", "{")
    check(f"{name}: lookup GUID equals the one Windows stores", defs(channel_iss.render(ch))["AppIdGuid"], inno_key_guid)
    check(f"{name}: a lookup built from the raw AppId line would NOT match (the bug)",
          line[len("AppId="):] == inno_key_guid, False)

print("\n-- the demo installer shares nothing with it ----------------------")
e = defs(demo_inc)
for key in ("DefaultDir", "DataDir", "FirewallRule", "AppPort", "InstallerPrefix", "AppName"):
    check(f"demo {key} differs from live", e[key] != d[key], True, f"both {d[key]!r}")
check("demo data folder is under ProgramData\\ParaIQ-Demo", e["DataDir"], r"{commonappdata}\ParaIQ-Demo\data")
check("demo AppIdGuid differs from live", e["AppIdGuid"] != d["AppIdGuid"], True)
check("demo AppId differs from live", channel_iss.render_appid(demo) != channel_iss.render_appid(live), True)
check("demo AppId keeps Inno's doubled opening brace", channel_iss.render_appid(demo).splitlines()[-1].startswith("AppId={{"), True)

print("\n-- the Inno script hard-codes none of it --------------------------")
iss = (HERE / "paraplanner.iss").read_text(encoding="utf-8")
code = "\n".join(l for l in iss.splitlines() if not l.lstrip().startswith(";"))
check("includes the generated file", '#include "build\\channel.iss"' in code)
check("and takes its AppId line from a generated include inside [Setup]",
      code.index('#include "build\\channel_appid.iss"') > code.index("[Setup]") and "AppId=" not in code)
check("no literal AppId GUID", re.search(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-", code) is None)
check("no literal port", "localport=8000" not in code and "localport=8001" not in code)
check("no literal firewall rule name", 'name=""ParaIQ""' not in code)
check("no literal data folder", "Paraplanner\\data" not in code)
check("no literal install folder", "\\ParaIQ" not in code.replace("{#", ""), True)
used = set(re.findall(r"\{#(\w+)\}", code))
provided = set(defs(live_inc)) | set(re.findall(r"^#define\s+(\w+)", code, re.M))
# build.py writes a second include, legal.iss, holding the copyright line. Its
# names count as defined only if build.py really writes them.
_build_src = (HERE / "build.py").read_text(encoding="utf-8")
if '#define AppCopyright' in _build_src and '"legal.iss"' in _build_src:
    provided.add("AppCopyright")
check("every {#Name} the script uses is defined", sorted(used - provided), [])

print("\n-- build.py ships and demands channel.json ------------------------")
build = (HERE / "build.py").read_text(encoding="utf-8")
m = re.search(r"BACKEND_FILES\s*=\s*\[(.*?)\]", build, re.S)
# Comments stripped first: a commented-out entry still contains the text.
ship = re.sub(r"#[^\n]*", "", m.group(1)) if m else ""
check("channel.json is on the ship list", '"channel.json"' in ship)
check("build.py writes the include", "channel_iss.write(" in build)

print("\n-- write() produces the file the script includes ------------------")
with tempfile.TemporaryDirectory() as tmp:
    out = channel_iss.write(Path(tmp) / "build")
    check("channel.iss is written", out.name == "channel.iss" and out.is_file())
    check("and it is the repo's own channel", defs(out.read_text(encoding="utf-8"))["AppName"],
          channel.load().app_name)
    check("the AppId include is written beside it", (out.parent / "channel_appid.iss").read_text(encoding="utf-8").strip().splitlines()[-1],
          "AppId={" + channel.load().app_id)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
