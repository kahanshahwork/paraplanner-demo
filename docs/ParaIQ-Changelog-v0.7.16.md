# ParaIQ — Changelog, build 0.7.16

Read with `ParaIQ-Global-Context.md`. Previous build: `ParaIQ-Changelog-v0.7.15.md`.

**Status:** built and tested in the demo scratch copy. Not promoted to live; not shipped to any client. **This build exists to prove remote updating:** a PC on 0.7.15 should become 0.7.16 with nobody touching it, and the new screen (below) is the visible proof. Nothing about how a run, a case or a client's data behaves has changed.

## Changes (on top of 0.7.15)

1. **Pets (preview).** A new page, `/pets` (a card in Settings opens it, marked "New in 0.7.16"): Orin at a little screen with a case name on it. Two looks (Orin behind a monitor; Orin wearing the screen), four states (working, done, failed, stopped), each with its own Orin mood (`attentive`/`curious`, `excited`, `confused`, `sleepy`), a timer, a scrolling name for long names, drag anywhere on the stage or move with the arrow keys, play mode with three invented sample cases, pet mode on/off (remembered in the browser), reduced-motion respected. **It is a preview with sample cases: it is not connected to any real run and sends nothing anywhere.** Files: `frontend/src/features/pets/` (`Pet.jsx`, `PetPreview.jsx`, `petLogic.js`, `petLogic.test.mjs` (34), `pet.css`, `pets.css`), one route in `App.jsx`, one card in `Settings.jsx` (and a small tag style in `settings.css`).
2. **Worker `2026-10-20.1`: a PC that has just updated shows its new version at once.** The Updates list showed the version a PC reported when it last checked in, i.e. hours before it updated, so a successful update sat beside the old number. `/v1/update/report` now also sets the PC's version, build and last result when the outcome is `ok` or `ok_not_started` (never for a rollback, refusal or deferral; never creates a row). Found by the rehearsal below. `update_test.mjs` 71 → 86.
3. **Version 0.7.16** (`version.py`, `paraplanner.iss`).

## Not changed

The signed update, repair and removal machinery, the update service, the installer, the telemetry and the admin panel are exactly as in 0.7.15. (Still open and not done: the update service's `--status` needs administrator rights, and a non-elevated manual run fails with a traceback; the automatic SYSTEM task is not affected. A small fix was offered and not yet approved.)

## What the real-file-set rehearsal proved

Scratch script (not in the repo): the build script's own `copy_app` and `write_manifest` stage the real tree, the real packer makes and signs the release, the real Worker code serves it over HTTP, and the real update service applies it over simulated 0.7.15 installs (only the Windows process layer faked).

- The 0.7.16 release is **2.14 MB**, 204 files, no `python\`, and the pet page is inside the shipped screens. The Worker's limit is 24 MB.
- One PC updated: all 204 files equal the release, the old screen bundle removed, the interpreter and the firm's data untouched, the app stopped and started once, the screens' build id changed (so open tabs reload), the other PC untouched.
- "Update every PC": the second PC updated, the already-current one did nothing, both reported `ok`.
- Repair put a deliberately damaged file back.

## Not proven (unchanged)

Everything Windows-specific: the scheduled task, stopping and starting the app in the signed-in person's session, the Inno uninstaller, Sophos, a real Inno compile, a real Cloudflare deploy. Run the 0.7.15 → 0.7.16 update on a real PC and look at the result.

## Not built (and why)

**The real desktop overlay** (pets floating over other programs). A web page cannot draw outside its browser window, so this needs a native window in the tray program. The bundled Python has no GUI toolkit, so it means either new libraries (which can only reach a PC by a full installer, because `python\` is never replaced remotely, and which adds an antivirus risk) or driving a browser window with the Windows API (fragile). It was chosen as the direction; it is deliberately left until the remote update has been seen working. The preview page is what the overlay would show. Wiring real runs to pets also needs a small server change (the running-jobs list has no case name and forgets a run the moment it ends).

## Tests

Frontend `petLogic.test.mjs` 34; Worker `update_test.mjs` 86; `update_e2e_test.py` 28 (unchanged); the page was driven in a real Chromium: both looks, all four states, names that scroll and names that do not, drag, staying inside the stage, arrow keys, pet mode off and remembered after a reload, reduced motion, no console errors, no sideways scroll at 390 px.

## Release steps

Paste `worker.js` into the DEMO Worker (optional for the update itself; without it the Updates list shows the old version until the PC's next check) → `python preflight.py` → `npm run build` in `frontend/` → `$env:PARAIQ_SIGNING_KEY=...; python installer\build.py` (only the release folder `installer\build\release-demo-0.7.16` is needed; no Inno compile) → admin panel → Updates → Upload release → **Update** on one PC → check → **Update every PC** (type ALL).
