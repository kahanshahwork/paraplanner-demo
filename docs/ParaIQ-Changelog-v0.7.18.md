# ParaIQ — Changelog, build 0.7.18

Read with `ParaIQ-Global-Context.md`. Previous build in the demo repo: `ParaIQ-Changelog-v0.7.17.md`. Live repo and clients: 0.7.13.

**Status:** built and tested (70 suites, 2,690 checks pass, including the admin panel, on the owner's PC as well as in the sandbox). Installed on the owner's own PC on 2026-10-20 and seen working: Settings shows 0.7.18, screens `0.7.18+2610201458` on the PC and in the browser, installed files matching, and the install folder holds compiled files only. Not promoted to live; not shipped to any client. The first Windows build stopped on a text-decoding fault in the banned-word scan; the fix (`ParaIQ-0.7.18-fix1.zip`, same version number) is described in section 11. The Windows-only parts still not proven are listed under "Not proven".

**Order of work when this goes out:** (1) paste the Worker (`kit-service/worker.js`, build `2026-10-20.3`) into the Worker you will use, because the new app asks for `/res/<name>`; (2) install the new admin panel; (3) build and install the new setup. An app that finds the old Worker will say its resources are unavailable and report it.

## 1. What was asked

Find why one client's app seemed faster and different from the owner's, why a 0.7.13 install showed none of its features, make every setup guarantee that the installed version is the running version, make AI failures produce an error that reaches the supplier exactly as the client saw it, replace the tangle of reporting and diagnosis code with one simple path, add no remote updating, and leave no trace in the shipped or installed code of how the product works behind the scenes.

## 2. What was found (and how sure we are)

The owner's real question: two of the three timings matched between the client and the owner's machines and one was about two thirds shorter, so the client's app might have been doing less work (less reasoning or effort). Every extraction runs on GPT-6 Luna Pro (OpenAI). The OpenRouter export (`openrouter_activity_2026-10-20.csv`) was compared on tokens, which are the measure of work. This assumes the keys `Eternix Demo` and `Eternix Demo 2` are the client's and `Kahan` and `preset` are the owner's (not yet confirmed by the owner). **An earlier version of this section said the client's jobs were smaller; that was wrong for extraction.**

| Question | Finding | How sure |
|---|---|---|
| Did the client's extraction do less work? | No. Client 9 Oct: 2.28M tokens in, 64.8k out, 16.0k reasoning, 310 s. The owner's 7 runs: about 0.7M to 1.0M in, mean 65.5k out, 12.0k reasoning, 286 s. Same output and more reasoning, on 2.4 times the input, in the same time. | From the export, not from the client's PC |
| Why was the client's SoA about two thirds shorter? | Client 19 Oct (Sail Research): 162 s, 37.6k out, 23.4k reasoning, 232 tokens a second. The owner's mean (Novita): 659 s, 51.8k out, 39.6k reasoning, 80 tokens a second. That is 27% fewer output tokens, 41% fewer reasoning tokens and about three times the speed; the speed is most of the cut. The owner's own `preset` run the same day on the same provider made 27.0k out, 16.6k reasoning (61% of its output; the client 62%; Novita 72 to 86%) in 380 s at 74 tokens a second, so the lower reasoning share and the speed follow the provider, not the client's app. The client's 9 Oct run on Novita (480 s, 48k out, 40.6k reasoning) matches the owner's. | From the export. **Not proven:** 0.7.13 never recorded the effort it sent |
| Why did the CCM have 63 parameters against 120 to 180? | The token counts do not explain it (same output size on more input). Suspects: different resource text on the live and demo Workers, or different reading code (0.7.13 against the demo build). To check: compare the published `comprehension` resource version on both Workers; run the same case on both PCs with the provider pinned. | Not proven |
| Why did the 0.7.13 install show none of its features? | The live app sent no cache rule for the page itself, the live setup script did not clear old screens before copying, nothing in the page checked that it was the right build, and Settings read the version from the server, which can be right while the screens are old. All of that is fixed in this build. | A likely cause, **not proven for that client** |
| What is app side and what is model side? | App side: settings silently dropped, provider pins silently ignored, a stale resource cache, no certificate trust for a security device that re-signs HTTPS. Model side: which provider served, how much it thought. This build records every one of these per run, so the next case is answered from data, not guessed. | See section 4 |

## 3. Install guarantee (the installed version is the running version)

- The page itself is sent with a rule that it must be revalidated; the built files are marked as never changing. An old tab or a cached page cannot outlive an install.
- The setup script deletes the previous screens and app code before copying, so a file that could not be replaced cannot silently stay old.
- After copying, the setup runs a check of every installed file against a list of SHA-256 values made at build time (`install_manifest.json`) and tells the person at the setup screen if any file differs. The app repeats the check at every start and reports a bad result.
- Every page states its screen build with every call and asks the server which build it holds. A page that is behind reloads itself once at load, with a different address so no cache can answer, and shows a banner (not a reload) if it finds out later. A page that is still behind after its one reload reports it. There is no remote "reload everyone" lever any more.
- The server stops an older copy of itself in the same install folder before copying, and the setup removes the scheduled task and work folder an earlier build created.
- Settings shows the version, the screens on this PC, the screens in this browser, and whether the installed files match, so "is this the new build" has a visible answer.

## 4. Reporting: one path

**One request** from the app to the supplier: `/v1/events` carries the new events, up to two rare records (terms accepted, password reset) and, when something changed, a snapshot of the PC. `/v1/hello` registers the PC and carries the same snapshot. The reply carries the current settings version and terms version. Nothing is sent that is not in a fixed list of allowed fields.

**Free-plan limits kept in mind.** The hot path uses a few D1 queries; there are no KV writes on it; a PC may send at most 1,500 events a day; the snapshot is sent at most once every 10 minutes and only when it changed; a failed send keeps its rows and retries.

**Errors on the two fronts.**

*AI front* (extraction, Initial review, SoA, chat). Every run, successful or not, writes one record: tokens, time, model, the provider that served it (compared with the provider the supplier pinned), the finish reason, the generation id, the reasoning effort that was really sent and the output limit, and what the router changed on its own: a setting dropped because the provider refused it, a provider pin dropped because no endpoint matched, a pin that matched nothing the provider offers, an output limit refitted, retries, a model key renewed. A failed run carries the exact error text (paths, file names, e-mail addresses, keys and long personal numbers are blanked first) and a cause: `key`, `credit`, `rate`, `route`, `refused`, `provider`, `stalled`, `cutoff`, `empty`, `loop`, `parse`, `cancelled`, `other`. A run that produced very little thinking at a high effort is flagged `thin`. **A task with no model assigned now fails with a plain message and a `route` record** instead of quietly using a model built into the app; the built-in model names and provider pins are gone from the code.

*App front* (the program opens but something breaks). Screen crashes, server faults, install check failures, upload and prepare failures, sign-in problems, licence and network problems are reported as program problems with the exact message: at most 60 a day, the same message once in ten minutes. A document that did not convert is named in the prepare record.

**Root cause of the lost errors** (fixed): the streaming extraction route replaced the exact error with "extraction failed" before recording it. All routes now record the error that was shown.

**Network and security devices.** The app uses the Windows certificate store, so a device that re-signs HTTPS (the client's Sophos) does not break the connection to the model service, the supplier or the resource service. The PC snapshot says whether the HTTPS traffic is being inspected and by whom, whether a proxy is used, whether the model service, the model key and the supplier are reachable, the clock difference, and the security software found.

## 5. Browsers, install folder, pets

- **Browsers.** The built screens target Chrome and Edge 96 or later, Firefox 98 and Safari 15. A browser that cannot run them shows a plain notice, and a page that never starts shows one after 15 seconds; both are reported with the browser's name and version. Copy buttons work on a plain `http` office address (selection fallback), and the case editor no longer needs `structuredClone`.
- **Install folder.** The default stays `C:\Program Files\ParaIQ`. A folder the person picks is accepted if it is on the PC's own disk. A network drive or location, a removable or disc drive, a cloud-synchronised folder (OneDrive, Dropbox, Google Drive, iCloud, Box, SharePoint) and a path over 100 characters are refused, in the wizard and in a silent install.
- **Pets.** Clicking a pet now tells the app, brings the already-open app window to the front (a browser window whose title starts with "ParaIQ"), and the open page moves to the right screen by itself. A new tab is opened only when no page of the app is open. **Limit:** if the app is in a background tab of a browser window, Windows cannot be told which tab to show; the page still moves to the right screen when the person next looks at it.

## 6. Settings page, client-facing wording

Settings has one "Supplier connection" line with a Check now button instead of the reporting panels. Review messages no longer name environment settings or tell a firm to change a model; they say what happened and to tell the supplier. The word OpenRouter no longer appears in the message about missing model access.

## 7. Nothing of the backend left in what is installed

The build now does these steps, in order, and stops if any fails:

1. Rewrites every Python file without comments or docstrings (and removes comments inside the database definitions).
2. Compiles with the bundled interpreter and deletes the source files. What is installed is compiled files only (the launcher stays a stripped script).
3. Ships `requirements.txt` without commentary.
4. Scans names, strings and file names in the compiled files, the text files, the launcher and every string in the built screens for the banned words (kit, kits, knowledge, doctrine, preamble, shipment, the layer file names). Any hit stops the build and is printed.
5. Resource text for local publishing lives in `backend/app/res_local/` and never ships.

On this repo the scan finds nothing in the compiled app, the screens or the launcher. `OpenRouter` and model ids in code are not on the banned list (the owner has not asked for it); say if they should be.

## 8. Removed

`installer/updater/` (the update service, signing tool and public key), the scheduled task, remote update, repair and removal, per-install diagnostic mode, the daily send fuse, sign-in and sign-out rows, the error table, the lean and full reporting levels, `/health/telemetry`, `/health/idle`, the hard-coded model names and provider pins, and their tests. The admin panel's Updates, Fleet and diagnostic screens are replaced by **PCs** (one card per PC, worst first, with the last failure and the last program problem, and a details panel with the snapshot and recent jobs). `ParaIQ-Remote-Removal-Clause-DRAFT.md` is kept for reference but nothing in the product can remove software now.

## 9. Not proven (needs Windows, a real client, or the supplier's accounts)

- The setup compile (Inno), the folder check at the wizard, the old-task removal on an upgrade, the compiled app on the real embedded Python 3.12 (tested here on the sandbox's Python with the same steps), the tray, the overlay windows and the window-to-front call, Office automation, the Windows certificate store behind a real Sophos device.
- Anything about the client's PC: the cause of the missing features is a likely cause, not a finding.
- The Cloudflare deploy of the Worker.
- **Rehearsal (the owner chose not to run it for now, 2026-10-20):** install the 0.7.13 live setup, keep a browser tab open on it, install 0.7.18 over it, reload, and check Settings shows version 0.7.18, screens equal on the PC and in the browser, and installed files match. Then open the app in a second browser.

## 10. Things to know

- The legal-notice and terms wording changed to match the new reporting; **have a lawyer read it** before it reaches a client.
- Old reviews lose their resource-version stamp, and every install fetches its resources once after the upgrade (the cache now lasts one day).
- A firm's PC that has not yet received its model assignment (for example because the supplier cannot be reached) now stops with the message and a `route` record on your PCs screen.

## 11. After the first Windows build (fix1)

The first build on the owner's PC stopped at the banned-word scan: the scan read the output of Node with the PC's own text setting (cp1252), which cannot decode a character in the built screens, so the output was dropped and the scan crashed. The sandbox (Linux, UTF-8) could not show this. The fix tells every program-output read in the build to use UTF-8 and to replace a character it cannot decode: `installer/build.py`, `installer/leak_scan.py`, `installer/protect.py` and one line of `installer/protect_test.py`; the same in the two app calls that read Windows command output (`backend/app/services/fingerprint.py`, `fleet.py`) so a non-English character in a Windows tool's output cannot drop the result on a client PC; and an encoding on one file write in `kit-service/publish_kits.py`. It was checked by running the scan and the protect test under a text setting that rejects such characters (the old code failed exactly as on the PC, the new passes). No new test was added; the rule is in `ParaIQ-Global-Context.md` section 15 ("the code is written and tested on Linux; it runs on Windows"). After applying it the owner's build completed and the setup installed.

**Also recorded here:** one `promote_test` check (an empty source model table is not copied over a working one) timed out once on a local port on the owner's PC and passed on the rerun; the owner's full preflight then passed 70 of 70 suites.
