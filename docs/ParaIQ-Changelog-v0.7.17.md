# ParaIQ — Changelog, build 0.7.17

Read with `ParaIQ-Global-Context.md`. Previous build: `ParaIQ-Changelog-v0.7.16.md`. (0.7.14 was never shipped and is inside 0.7.15.)

**Status:** built and tested in the demo scratch copy. Not promoted to live; not shipped to any client. **The desktop overlay's Windows window code has never been run on Windows** (see "Not proven"). The 0.7.16 → 0.7.15 update test on the owner's laptop was never reported back; 0.7.17 is meant to be pushed from the admin panel as the next test.

Three things, all asked for by the owner on 2026-10-20: (1) the update service's plain message for a non-administrator window, (2) pets that follow real work, drawn on the desktop, (3) the legal side of remote removal.

## 1. The update service no longer crashes in an ordinary window

**What was wrong.** The update service's work folder is locked on purpose: only the Windows SYSTEM account and administrators may write to it, so an ordinary user cannot plant a file there for a program running as SYSTEM to trust. In 0.7.15 an ordinary (not "Run as administrator") PowerShell window ran `updater.py`, which tried to open its own log in that folder, was refused, and printed a Python traceback (`PermissionError ... updater.log`). Even `--status`, which only reads, opened the log first. The scheduled task itself (which runs as SYSTEM) was never affected; only a person at a keyboard ever saw it.

**Now** (`installer/updater/updater.py`, `winops.is_admin()`):
- `--status` and `--selftest` only read and work in any window. `--status` no longer opens a log or creates or locks any folder.
- Anything that writes (a check, `--install-task`, `--remove-task`) first asks "am I an administrator?" and, if not, prints a plain message ("this needs administrator rights ... open PowerShell with Run as administrator ... Nothing was changed ... you do not need to do this for updates to happen"), changes nothing (it does not even create the folder) and exits with 5 (Windows' own "access denied").
- If Windows cannot answer the question, it assumes yes and carries on as before: the check never refuses a service that would have worked. Under `pythonw` (no console) the message is a message box.
- Test: `installer/updater_entry_test.py` (46 checks; it failed before the fix, every check was run against a private copy of the updater).

## 2. Pets: wired to real work, and drawn on the desktop

**The look** is the one the owner chose from the 0.7.16 preview: Orin behind a small monitor, the case name on the screen, a status line (WORKING with moving dots and a timer, DONE with a tick, FAILED, STOPPED), what is running ("EXTRACTION", "CHAT REPLY", "PREPARE", "INITIAL REVIEW"), a sliding bar while working. Long names scroll. Orin's mood follows the state (attentive/curious, excited, confused, sleepy); he bobs, hops when done, shakes when failed; paws tap while working.

**What a pet is.** One pet per running job, for the four kinds of run: Chat reply, Prepare, Extraction, Initial review. It carries "Client — Case" (or "General chat"), what is running and how long. When the job ends the pet stays a while and then goes: done 30 s, stopped 60 s, failed 90 s.

**How it works.**
- `backend/app/services/activity.py`: an in-memory list of runs (start, finish, outcome). Separate from `cancel.py` (which only knows runs the browser named and forgets them at once). Every function swallows its own errors, so a pet can never break a run (tested by making its bookkeeping raise during a real chat reply). Started just before the `try` whose `finally` ends it, so a stream closed before it starts cannot leave a pet "working". Nothing is written to disk; no document text, figures or model output is held.
- The four call sites: `routers/chat.py` (`_run`; `send`/`regenerate` take a `Request`), `routers/extraction.py` (prepare and extract streams), `routers/readiness.py` (review stream). Outcome: `done` / `failed` / `stopped` (Stop pressed, or the tab was closed). Closing a tab mid-stream ends the pet as stopped, not failed.
- `routers/pets.py` and `services/pets_prefs.py`:
  - `GET /api/pets/state` (signed in): settings, whether the overlay is running, and this PC's pets.
  - `PUT /api/pets/prefs` (signed in, **only from the PC the app is installed on**, else 403): `enabled`, `size` (small 0.6 / medium 0.8 / large 1.0), `hide_names` ("Case 1, Case 2..." for screen sharing). Stored in `pets.json` in the data folder; a missing or damaged file means the defaults (on, medium, names shown).
  - `GET /api/pets/feed` and `POST /api/pets/feed/off` (the overlay only): need the random key `PARAIQ_OVERLAY_TOKEN` (made by the launcher at every start, passed to the overlay privately in its environment, compared in constant time) **and** a loopback connection. No key configured, a wrong key or a request from the office network all get 404.
  - **Only runs started from this PC are shown** (`activity.request_is_local`: loopback or this PC's own addresses). A colleague's run from another PC never appears on this PC's screen.
- `backend/app/overlay/` (a separate program the tray program starts; it can only ask the app "what is running?" over 127.0.0.1):
  - `render.py` draws one frame with Pillow (already in `requirements.txt`; **no new library**), a pure function of (pet, clock), about 7 ms a frame at the medium size, 8 frames a second while working and 2 once an ending has settled. Sprites are Orin's moods rasterised from `frontend/public/orin/*.svg` into `overlay/sprites/*.png`. Fonts: Consolas Bold, then Courier New Bold, then DejaVu, then Pillow's own, so a PC with none still gets a (plainer) pet.
  - `model.py`: which pets, how long they stay, where they sit (bottom-right of the main screen, each new one to the left; a dragged position is remembered per job and case in `overlay-positions.json` under `%LOCALAPPDATA%`; a spot on no screen any more is forgotten).
  - `main.py`: the loop. Polls once a second; ends if the app has gone (60 s of silence, or the parent process died); hides everything when pets are off or a presentation / full-screen program is running (`SHQueryUserNotificationState`); redraws at the right rate; re-asserts "always on top" every 2 s.
  - `winwin.py`: the Windows windows (ctypes). **Layered, topmost, tool windows** (no taskbar button, not in Alt-Tab) updated with per-pixel alpha (`UpdateLayeredWindow`), so only Orin and the monitor are solid and clicks pass through the see-through parts. Click = open that job's screen in the browser; drag = move (kept on a screen, remembered); right-click = Open this case / Hide this pet / Turn pets off; clicking never takes keyboard focus. DPI-aware.
  - `supervisor.py` (run inside the tray program): starts the overlay when pets are on, stops it when off, restarts it if it dies (at most five starts in ten minutes, then it gives up until pets are switched off and on).
  - `run.py`: the script the tray program starts (`pythonw.exe run.py --port N --parent PID`), because the bundled Python does not add the current folder to its search path.
- `installer/launcher.pyw`: makes the key, starts the supervisor (Windows only, wrapped so nothing can stop the app), adds a tray item "Show pets on the desktop" (a tick), stops the overlay on Quit.
- The overlay is `python\pythonw.exe`, so the update service's existing "stop this install's pythonw.exe by full path" and Inno's CloseApplications stop it too.
- Frontend: `/pets` (Settings → Pets → "Pet settings"). A new panel "On your desktop" (`DesktopPets.jsx`): on/off, size, hide names, a status line in words, and the pets running now drawn with the same `Pet` component, updated every 2.5 s. Read-only from another PC. The 0.7.16 preview is kept below it as "Preview with sample cases" (its button is now "Sample pets: shown/hidden"). `petLogic.js` gained `overlayStatus`, `canChangePets`, `petProps`, `SIZE_OPTIONS`.

**Limits to know.** Windows only. A topmost window lives on one virtual desktop: if the person switches Windows virtual desktops (Win+Tab) the pets stay on the one they started on. With several monitors the pet stays where it was put. Pets in a screen-recording or screen-share are visible unless "hide names" is on.

## 3. Remote removal: the clause and a guard

- `docs/ParaIQ-Remote-Removal-Clause-DRAFT.md`: a **draft** clause (update service, what it will not do, when removal is allowed, notice, what removal leaves, consent for staff PCs, licence disabling), what ParaIQ actually does (so the clause matches the software), questions for a lawyer, and what to do once approved. **Not legal advice; not approved by anyone.** The IT Act, 2000 (sections 43 and 66) is the usual risk; the DPDP Act, 2023 is a question for the lawyer.
- Admin panel (`paraiq-admin`): a removal now also needs "My signed agreement with this firm allows ParaIQ to be removed from this PC in this situation" ticked and the agreement and clause named (at least 6 characters, e.g. "Services Agreement 12 Mar 2026, clause 14.3"). Checked **on the server** (`updates.send_order`: `confirm_agreement` must be exactly `True`, `agreement_ref` at least 6 characters after trimming), not only in the page. The reference is written into the signed order's note (`Agreement: <ref> | <reason>`, kept to 120 characters), so it also shows in the PC's own log. Updates and repairs are unaffected. The panel cannot check that the agreement really says so. `admin_test.py` 49 → 210 checks in total (the suite had grown; the removal block now has 11 refusal cases).

## Version 0.7.17

`version.py` and `paraplanner.iss`. No new Python library (`requirements.txt` unchanged, so remote update works: nothing says "needs the full installer"). Worker unchanged (`2026-10-20.1`): no paste needed.

## Tests

`preflight.py`: **72 of 72 suites, 2,976 checks**, in 46 s (the demo copy plus the admin panel). New: `installer/updater_entry_test.py` (46), `backend/tests/pets_test.py` (55: the tracker, settings file, feed and its doors, settings page, a real chat run through the real endpoint: working, done, failed, stopped), `backend/tests/pets_runs_test.py` (14: Prepare, Extraction, Initial review through the real endpoints, names and endings; mutation-checked: with the extraction ending forced to "done" three checks fail), `backend/tests/overlay_test.py` (110: drawing, decisions, the loop with a pretend screen, the overlay talking to the real app over real HTTP, the supervisor, and the Windows layer's logic driven through a stand-in for Windows), frontend `petLogic.test.mjs` 34 → 46, admin additions. Browser: the pets page was driven in a real Chromium against the real app with seeded runs (live pets with names and endings, on/off, size and hide-names saved and reflected in the feed, no console errors).

**Real-file-set rehearsal** (scratch, not in the repo): the build script's own `copy_app`/`write_manifest` on the real tree, a signed release of **2.24 MB** (221 files; Worker limit 24 MB), applied over real HTTP by the real update service to simulated 0.7.16 installs that lack the new files: the overlay program, sprites and pets server files arrived, no new libraries, the firm's data and `python\` untouched, "Update every PC" and Repair both work: 24 of 24.

## Not proven (needs a real Windows PC)

- **That the desktop pets appear at all.** `winwin.py` was written and reviewed, and everything around it is tested, but no window has been drawn on Windows. Likeliest faults: a ctypes signature, the window not staying topmost, the right-click menu not closing, a DPI scale. If the pets do not appear, the app is unaffected; look at `%LOCALAPPDATA%\<log folder>\overlay.log`.
- The tray item and the supervisor's process start on Windows; the update service's `IsUserAnAdmin` answer on a real PC (run `updater.py --now` from an ordinary and from an elevated window); everything listed as unproven for 0.7.15 (scheduled task, stopping and starting the app in the signed-in person's session, the Inno uninstaller, Sophos, a real Inno compile, a real Cloudflare deploy).
- That Consolas Bold is present and looks right at the three sizes; the pets' look was checked against the preview in this sandbox with another monospace font.

## Not changed

Everything else: runs, cases, client data, licences, kits, the Worker.

## Release steps (demo)

1. Move the files (the zip's PowerShell block), `python preflight.py`, `npm run build` in `frontend/` (the screens changed), `$env:PARAIQ_SIGNING_KEY=...; python installer\build.py` (the release folder `installer\build\release-demo-0.7.17` is all that is needed; no Inno compile), admin panel → Updates → Upload release → **Update** on the laptop → watch the next check-in (0 to 4 hours; or `updater.py --now` from an elevated window).
2. After it updates, the app restarts itself in the background: the tray menu has "Show pets on the desktop". Start a chat reply, or Prepare/Extract/Review a case **from this PC**, and a pet should appear bottom-right.
3. Copy the new admin-panel files too (the Remove dialog).

## Addendum: two test-only fixes after the owner's first preflight on Windows

- `installer/updater_entry_test.py`: one check pretended "Windows cannot be asked" by relying on `ctypes.windll` being absent, which is only true on Linux; on Windows the real answer (no, in a normal window) came back and the check failed. The test now installs a fake `ctypes.windll` (error / 0 / 1), so it behaves the same everywhere; 46 checks. Mutation-checked. App code unchanged.
- `backend/tests/telemetry_diag_test.py`: "a settings save triggers a fresh heartbeat" waited a fixed 1.5 s and failed on the owner's laptop when 72 suites ran at once (it passed alone). It now waits up to 15 s for the heartbeat. App code unchanged.
