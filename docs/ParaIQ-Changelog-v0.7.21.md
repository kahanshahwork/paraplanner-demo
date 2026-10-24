# ParaIQ — Changelog, build 0.7.21

Read with `ParaIQ-Global-Context.md`. Previous build: `ParaIQ-Changelog-v0.7.20.md`. State on 2026-10-22: the demo repo and the live repo (`C:\paraplanner-platform`, promoted from the demo that day) both hold 0.7.20 before this build; clients are still on 0.7.13.

**Status:** installer text and tests changed and tested in the sandbox (installer suites: `iss_test.py` 77 checks, `channel_iss_test.py` 36, `version_test.py` 7). **Not compiled with Inno Setup and not run on Windows**: the sandbox has no Inno Setup, so the new `[Code]` section was checked by structure (begin/end balance, every routine defined before it is used) and by the tests below, not by a compile. The first real compile is the owner's.

## 1. What was asked

On the first test install of 0.7.20 on the owner's own PC (an earlier build installed from a setup file into `C:\ParaIQ`), the old `C:\ParaIQ` folder was left behind in full: 5,674 files, its uninstaller included, nothing in it touched. The owner asked for the clean-up of an older install to be made solid, because clients may have installed anywhere and the alternative is telling every client to uninstall by hand first. The owner also asked for the licence page's heading to read only "Copyright Notice".

## 2. What was wrong

The installer finds the old folder by reading its own entry in the Windows uninstall list (the `InstallLocation` Windows recorded). It built that entry's name from `SetupSetting("AppId")`. The AppId line in the script has to be written with a doubled opening brace (`{{GUID}`) for Inno to store a single one, and `SetupSetting` returns the line as written, doubled brace included. Windows stores the key with one brace. The lookup therefore matched nothing, the installer concluded "no earlier install", and the whole migration quietly did not happen. It was in 0.7.19 and 0.7.20 and no test could see it: the test only checked that the words were in the script. It was not run.

Two further weaknesses made it worse: the migration was a single attempt that relied on the old uninstaller alone, and it wrote nothing down, so a failure left no trace and was never retried.

(This is the cause the evidence points to, not one proven by a run: the registry entry from before the new install had already been overwritten when the PC was inspected, and no setup log was kept. The old folder being wholly untouched, uninstaller included, fits "never found" and does not fit "found but failed".)

## 3. What changed

`installer/channel_iss.py` — the generated `channel.iss` gains `AppIdGuid`, the AppId from `channel.json` with ONE opening brace, which is what Windows stores. `installer/paraplanner.iss` looks the old install up with `{#AppIdGuid}_is1`. Live and demo each get their own.

`installer/paraplanner.iss`, `[Code]` — clearing an older folder now does five things, in order:
1. **Finds it** with the corrected key.
2. **Tries the old uninstaller** silently, writes down its exit code, and after a clean exit waits up to 30 seconds in case it handed the work to a copy of itself.
3. **Removes what is left of what ParaIQ shipped, directly and by name**: the folders `assets`, `frontend`, `python`, `updater`, `backend` (kept if it holds a `data` folder of its own), the files `launcher.pyw`, `install_manifest.json` and the old `unins*` files, then the old folder itself only if that leaves it empty. A recursive delete is only ever aimed at one of those named sub-folders, never at the old folder as a whole. A folder shared with other programs keeps their files.
4. **Remembers a failure.** If some of the old copy could not be removed (a locked file, antivirus), the folder goes into `old_install_pending.txt` in the data folder and the next run of the setup tries again before anything else. A non-silent setup tells the person, without naming any folder, to restart and run the setup once more.
5. **Writes a log**, `install_migration_log.txt` in the data folder, of what it found and did, appended on every run, so a support call can read what happened.

Guards: it never acts on a drive root, on a folder that contains the new install or the data folder, on the data folder itself, or on a folder that no longer looks like ParaIQ (needs one of `python`, `backend`, `launcher.pyw`, or an `unins*.exe`). The pending list is read at the start of setup and acted on only after the person has gone past the last wizard page, so cancelling removes nothing. Any error in the clean-up is caught and logged and never stops the new install from going ahead. The data folder is not touched by any of it.

The licence page's heading is now `Copyright Notice` and the line under it is empty. The long warning that 0.7.19 put into both lines is gone from the heading; the notice and terms below still carry it and the person must still accept. "Please read the following License Agreement…" and the accept / do not accept choice are unchanged (a silent install depends on them).

`backend/app/version.py` and `installer/paraplanner.iss`: 0.7.21.

## 4. Tests

- `installer/iss_test.py` 62 → 77: the lookup uses `AppIdGuid` and never `SetupSetting`; direct removal runs after the uninstaller whether or not it did anything; the old folder is removed with `RemoveDir` (empty only) and never with a recursive delete; a recursive delete targets only a named sub-folder; the data folder is never a target; the guards above are present; the retry runs before the migration; the list is read but nothing removed in `InitializeSetup`; the log is written after the files are in place; a clean-up error cannot stop the install; the heading reads exactly `Copyright Notice` and nothing else is in `[Messages]`.
- `installer/channel_iss_test.py` 32 → 36: for live and for demo, the lookup GUID equals what Inno stores from the AppId line, and a lookup built from the raw line would not. This is the check that would have caught the fault.
- Not covered by any test: the Pascal itself (no compile). See Status.

## 5. Not done, and the one thing to do on this PC

- The owner's PC still has the old `C:\ParaIQ` folder. Do not run `C:\ParaIQ\unins000.exe` there now: it shares the AppId with the new install and would remove the new install's registry entry and shortcuts. Delete the folder by hand after looking inside it: the new install has overwritten the registry entry that pointed to it, so no setup can find it any more. Only a PC that still has the older install registered (any client on 0.7.13) is cleaned by the setup.
- A registry scan as a second way of finding an older install (in case an AppId ever changed between builds) was not added; the AppId has been fixed since the first build.
- The licence page keeps "Please read the following License Agreement…" under the heading. If that line should go too, it is `LicenseLabel3` and a silent install should be re-tested after removing it.

## 6. Order of work

Rebuild: `cd installer; python build.py`, then compile with Inno Setup (a compile error in `[Code]` shows up here first; send it). Test on a PC that has an older build in a custom folder: run the setup, then read `C:\ProgramData\Paraplanner\data\install_migration_log.txt`, check the old folder is gone and the new one works, and that chats, cases and the licence survive. Then promote to live with `sync_apps.py promote --apply`.
