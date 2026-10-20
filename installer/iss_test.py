"""
The Inno script, checked before a 90 MB build finds the problem.

    python iss_test.py

WHY. A wrapped Pascal string whose continuation begins with #13#10 fails the
compile with "Unknown preprocessor directive" — Inno's preprocessor reads a
leading hash as a directive and #13 is not one. The error names the character
code, not the wrapping, which is why it reads as nonsense. It cost a full
rebuild to discover, and there were TWO of them: the second was in the
uninstall message and would have failed the very next compile.
"""
import pathlib
import re
import sys

DIRECTIVES = {"define", "undef", "include", "if", "ifdef", "ifndef", "elif",
              "else", "endif", "error", "pragma", "expr", "emit", "sub",
              "endsub", "for", "dim", "file"}

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name +
          (f"  — {detail}" if detail and not cond else ""))


iss = pathlib.Path(__file__).with_name("paraplanner.iss")
text = iss.read_text(encoding="utf-8")
lines = text.splitlines()

# The product name, AppId, folders and port come from the generated channel.iss,
# not from the script, so the name checks below look at the two together - the way
# the compiler sees them.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import channel_iss                                       # noqa: E402
generated = channel_iss.render(channel_iss._channel.load())
combined = generated + "\n" + text

print("\n-- the preprocessor trap ------------------------------------")
bad = []
for i, line in enumerate(lines, 1):
    stripped = line.lstrip()
    if stripped.startswith("#"):
        word = re.split(r"\W+", stripped[1:], 1)[0].lower()
        if word not in DIRECTIVES:
            bad.append(f"line {i}: {stripped[:60]}")
check("no line begins with a non-directive '#'", not bad, "; ".join(bad))

print("\n-- the pieces the build needs -------------------------------")
for needed in ["[Setup]", "[Files]", "[Icons]", "[Run]", "[Dirs]", "[Code]"]:
    check(f"{needed} section present", needed in text)

check("the bundle is the source",
      'Source: "build\\Paraplanner\\*"' in text)
check("an icon is set", "SetupIconFile=" in text)
check("the data folder is writable by users",
      "Permissions: users-modify" in text)
check("the firewall rule is private-profile only",
      "profile=private" in text and "profile=public" not in text)
check("the uninstaller does not delete client data",
      "{#DataDir}" in text and "Type: filesandordirs; Name: \"{#DataDir}\"" not in text)

print("\n-- names -----------------------------------------------------")
m = re.search(r'#define\s+AppName\s+"([^"]+)"', combined)
check("AppName is set", bool(m), "")
if m:
    # "ParaIQ" for the live app, "ParaIQ DEMO" for the demo app.
    check(f"AppName starts with ParaIQ (found '{m.group(1)}')", m.group(1).startswith("ParaIQ"))
pub = re.search(r'#define\s+AppPublisher\s+"([^"]+)"', text)
check("AppPublisher is set", bool(pub))
if pub:
    # Shown in Add/Remove Programs and on the SmartScreen prompt, so a demo
    # firm name left in here is the one place a wrong name looks careless.
    check("AppPublisher is not leftover demo data",
          pub.group(1) not in ("Bridge Point Consultancy", "Elevate Consultancy",
                              "SET_YOUR_COMPANY_NAME"),
          f"still says '{pub.group(1)}'")

print("\n-- an update cannot leave old screens behind ----------------")
check("the old screens and app code are deleted before the new ones are copied",
      '[InstallDelete]' in text
      and 'Name: "{app}\\frontend\\dist"' in text
      and 'Name: "{app}\\backend\\app"' in text)
section = text.split("[InstallDelete]")[1].split("[Dirs]")[0]
delete_lines = [l for l in section.splitlines() if l.strip().startswith("Type:")]
check("the firm's data is never in an InstallDelete line",
      delete_lines and all("{app}" in l and "ProgramData" not in l and "DataDir" not in l
                           and "{commonappdata}" not in l for l in delete_lines),
      str(delete_lines))
check("nobody is asked to stop ParaIQ by hand any more",
      "please stop it first" not in text)
check("the old process is stopped by its own full path, not by its generic name",
      "function PrepareToInstall" in text
      and "ExecutablePath -eq" in text
      and "python\\pythonw.exe" in text
      and "taskkill" not in text.lower())
check("the installed files are checked against the manifest after copying",
      "ssPostInstall" in text and "install_check.py" in text and "--text" in text)
check("a mismatch is said at the setup screen",
      "MISMATCH" in text and "mbError" in text)
check("a silent install never shows a box",
      "WizardSilent" in text)

print("\n-- the copyright notice and the terms on the setup screen ----")
raw = iss.read_bytes()
check("the script keeps its byte-order mark and Unix line ends",
      raw.startswith(b"\xef\xbb\xbf") and b"\r\n" not in raw)
check("the copyright line comes from the generated legal.iss, not typed here",
      '#include "build\\legal.iss"' in text and "AppCopyright={#AppCopyright}" in text
      and "VersionInfoCopyright={#AppCopyright}" in text
      and "#define AppCopyright" not in text)
check("legal.iss is included before [Setup] reads it",
      text.index('#include "build\\legal.iss"') < text.index("[Setup]"))
check("the licence page shows the generated notice and terms",
      "LicenseFile=build\\license.txt" in text)
check("nobody can skip past it by a hand-typed licence path",
      text.count("LicenseFile=") == 1)

print("\n-- the update service ---------------------------------------")
run_lines = [l for l in lines if l.startswith("Filename:")]
check("setup creates the scheduled task with the bundled interpreter, hidden",
      any("--install-task" in l and "{app}\\python\\python.exe" in l and "runhidden" in l for l in run_lines))
check("…after the files are copied (a [Run] entry, not [Files])", text.index("--install-task") > text.index("[Run]"))
check("…and before the 'start now' offer", text.index("--install-task") < text.index('Description: "Start {#AppName} now"'))
check("the uninstaller deletes the task by the generated name",
      any('schtasks' in l and '/Delete /TN ""{#UpdaterTask}""' in l and "RunOnceId" in l for l in run_lines))
check("the generated include defines the task name and the work folder",
      "#define UpdaterTask" in generated and "#define UpdaterDir" in generated)
check("the update service's own folder is replaced as a whole on upgrade",
      'Type: filesandordirs; Name: "{app}\\updater"' in text)
check("its backups are removed with the program…", 'Type: filesandordirs; Name: "{#UpdaterDir}"' in text)
check("…and the firm's data folder is STILL never deleted by this script",
      'Name: "{#DataDir}"' not in "\n".join(l for l in lines if "Delete" in l or l.startswith("Type:") and "filesandordirs" in l))
check("the uninstaller's goodbye box is silent when the update service ran it",
      "not UninstallSilent" in text)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
for f in FAIL:
    print("  -", f)
sys.exit(1 if FAIL else 0)
