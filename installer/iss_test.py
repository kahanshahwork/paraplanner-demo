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
      delete_lines and all(("{app}" in l or "{#OldTaskDir}" in l) and "ProgramData" not in l
                           and "DataDir" not in l and "{commonappdata}" not in l
                           for l in delete_lines),
      str(delete_lines))
check("nobody is asked to stop ParaIQ by hand any more",
      "please stop it first" not in text)
check("the old process is stopped by its own full path, not by its generic name",
      "function PrepareToInstall" in text
      and "ExecutablePath -eq" in text
      and "python\\pythonw.exe" in text
      and "taskkill" not in text.lower())
check("the installed files are checked against the manifest after copying",
      "ssPostInstall" in text and "install_check.pyc" in text and "--text" in text)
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

print("\n-- no update service -----------------------------------------")
run_lines = [l for l in lines if l.startswith("Filename:")]
check("setup no longer creates any scheduled task", not any("--install-task" in l for l in run_lines))
check("it removes the old task when setup runs over an install that had one",
      any("schtasks" in l and "/Delete /TN" in l and "{#OldTaskName}" in l for l in run_lines))
check("the generated include defines the old task name and folder",
      "#define OldTaskName" in generated and "#define OldTaskDir" in generated)
check("the old folder is cleared on upgrade",
      'Type: filesandordirs; Name: "{#OldTaskDir}"' in text and 'Name: "{app}\\updater"' in text)
check("…and the firm's data folder is STILL never deleted by this script",
      'Name: "{#DataDir}"' not in "\n".join(l for l in lines if "Delete" in l or l.startswith("Type:") and "filesandordirs" in l))
check("the uninstaller's goodbye box is silent on a silent uninstall",
      "not UninstallSilent" in text)

print("\n-- where it may be installed --------------------------------------")
check("the folder page refuses a bad folder before going on", "function NextButtonClick" in text and "wpSelectDir" in text)
check("a silent install is checked too (PrepareToInstall)", "Result := FolderMessage(ExpandConstant('{app}'))" in text)
check("network, removable and disc drives are named",
      all(w in text for w in ("a network drive", "a removable drive", "a disc drive", "a network location")))
check("cloud-synchronised folders are refused",
      all(w in text.lower() for w in ("\\onedrive", "\\dropbox", "\\google drive", "\\icloud")))
check("the drive type comes from Windows, not a guess", "GetDriveTypeW@kernel32.dll" in text)

print("\n-- the install folder is fixed, and an old one is migrated (0.7.19) ----")
check("the folder-selection page is never shown", "DisableDirPage=yes" in text)
check("a silent install cannot be pointed at a different folder",
      "UsePreviousAppDir=no" in text)
check("the Ready page (which prints the destination path) is hidden too",
      "DisableReadyPage=yes" in text)
check("the install path is never typed as a literal fallback elsewhere",
      text.count("DefaultDirName=") == 1)

check("an older, self-chosen install folder can be found again",
      "function GetOldInstallLocation" in text and "InstallLocation" in text
      and "Uninstall\\{#AppIdGuid}_is1" in text)
check("the key is spelled the way Windows stores it (one brace), never from SetupSetting",
      "SetupSetting(" not in text)
check("its own uninstaller is found by pattern, not a hard-coded name",
      "function FindOldUninstaller" in text and "unins*.exe" in text)
check("a differently-located old install is migrated out before the new one is copied",
      "procedure MigrateOldInstall" in text)
check("migration is skipped once the app is already in the fixed folder",
      "Lowercase(OldDir) = Lowercase(RemoveBackslashUnlessRoot(ExpandConstant('{app}')))" in text)
check("the running copy is stopped in BOTH the old folder and the new one, by path",
      text.count("StopRunningCopy(") == 4)
check("the old uninstaller runs fully silently, no prompts of its own",
      "/VERYSILENT" in text and "/SUPPRESSMSGBOXES" in text)

prep_body = text.split("function PrepareToInstall")[1].split("procedure CurStepChanged")[0]
check("migration happens from PrepareToInstall, after wizard pages are already past",
      "MigrateOldInstall" in prep_body)
m_init = re.search(r"function InitializeSetup\(\): Boolean;(.*?)\nend;", text, re.S)
check("migration does NOT happen from InitializeSetup — cancelling must not remove the old app",
      bool(m_init) and "MigrateOldInstall" not in m_init.group(1))

print("\n-- the licence page's heading is just 'Copyright Notice' (0.7.21) ----")
check("[Messages] overrides the licence page", "[Messages]" in text)
check("legal.iss is still included before anything in [Messages] could need it",
      text.index('#include "build\\legal.iss"') < text.index("[Messages]"))
msg_section = text.split("[Messages]")[1].split("[Tasks]")[0]
msg_lines = [l for l in msg_section.splitlines() if l.strip() and not l.lstrip().startswith(";")]
check("the page's bold heading says exactly: Copyright Notice",
      "WizardLicense=Copyright Notice" in msg_lines)
check("the line under it is empty",
      "LicenseLabel=" in msg_lines)
check("nothing else in [Messages]: those two lines only", len(msg_lines) == 2)
check("the accept / do not accept wording is untouched (no LicenseLabel3)",
      "LicenseLabel3=" not in msg_section)
check("the old long warning is gone from the heading",
      "COPYRIGHT WARNING" not in msg_section and "Tampering" not in msg_section)

print("\n-- clearing an old install folder cannot silently do nothing (0.7.21) ----")
code = text.split("\n[Code]\n")[1]
check("the old uninstaller is still tried first", "OldUninst := FindOldUninstaller(OldDir)" in code)
check("whatever it leaves of ours is then removed directly, by name",
      all(f"RemoveOurFolder(OldDir, '{n}')" in code for n in ("assets", "frontend", "python", "backend"))
      and "RemoveOurFile(OldDir, 'launcher.pyw')" in code and "RemoveOldUninstallerFiles(OldDir)" in code)
check("direct removal runs whether or not the uninstaller did anything",
      code.index("Whatever the uninstaller did or did not do") > code.index("Exec(OldUninst"))
check("the old folder itself goes only when that leaves it empty (RemoveDir, never a recursive delete of it)",
      "RemoveDir(OldDir)" in code and "DelTree(OldDir" not in code)
check("a recursive delete only ever targets a named sub-folder of the old folder",
      code.count("DelTree(") == 1 and "DelTree(Path, True, True, True)" in code
      and "Path := OldDir + '\\' + Name;" in code)
check("the data folder is never a delete target",
      "DelTree(DataDir" not in code and "DelTree(ExpandConstant('{#DataDir}')" not in code)
check("a folder holding the new install or the data, or a drive root, is left alone",
      "IsInsideFolder(AppDir, OldDir)" in code and "IsInsideFolder(DataDir, OldDir)" in code
      and "IsInsideFolder(OldDir, DataDir)" in code and "<= 3" in code)
check("only a folder that still looks like ParaIQ is touched", "function LooksLikeParaIQ" in code
      and "not LooksLikeParaIQ(OldDir)" in code)
check("a backend folder that holds a data folder is kept", "KeptBackend" in code and "\\backend\\data" in code)
check("what could not be removed is remembered and tried again next time",
      "PendingOld.Add(OldDir)" in code and "old_install_pending.txt" in code and "procedure RetryPendingOld" in code)
check("the retry happens before the new migration, in PrepareToInstall",
      code.index("RetryPendingOld();") < code.index("    MigrateOldInstall();") )
check("the list is read in InitializeSetup but nothing is removed there",
      "PendingOld := TStringList.Create" in code and "LoadFromFile" in code)
check("everything done is written to a log beside the data", "install_migration_log.txt" in code
      and "procedure NoteMigration" in code)
check("the log and the list are written after the files are in place (ssPostInstall)",
      "WriteMigrationFiles();" in code.split("procedure CurStepChanged")[1])
check("a failure while clearing never stops the new install (try/except)",
      "except" in code.split("function PrepareToInstall")[1].split("StopRunningCopy(ExpandConstant('{app}'))")[0]
      and "GetExceptionMessage" in code)
check("the person is told only when something is left, and no folder is named",
      "(PendingOld.Count > 0) and (not WizardSilent)" in code)
check("the uninstaller's exit code is written down", "exit code" in code)
check("a hand-off uninstaller is waited for", "procedure WaitForOldUninstall" in code and "Sleep(500)" in code)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
for f in FAIL:
    print("  -", f)
sys.exit(1 if FAIL else 0)
