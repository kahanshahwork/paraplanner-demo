# ParaIQ — 0.7.17: what happened after delivery, and what is open

Read with `ParaIQ-Global-Context.md` and `ParaIQ-Changelog-v0.7.17.md`. **No code was changed for the open items below.** This file records what was reported and what was said, not new work.

## What happened after the 0.7.17 zip was delivered (2026-10-20)

1. **First preflight on the owner's laptop** (Windows, normal PowerShell window): 70 of 72 suites passed. Two failed:
   - `installer/updater_entry_test` (1 check): the check "if Windows cannot be asked, it assumes yes" assumed `ctypes.windll` is missing, which is true only on Linux. A test mistake of mine; the updater itself was not at fault. It also failed when run alone.
   - `backend/telemetry_diag_test` (1 check): "a settings save triggers a fresh heartbeat". It passed when run alone on the laptop (29 of 29). It waited a fixed 1.5 s and failed under the load of 72 suites.
2. **Fix, tests only, no app code:** `ParaIQ-0.7.17-test-fixes.zip` (the two test files plus the two docs). The first test now fakes Windows' answer (error, 0, 1) and has 46 checks and is mutation-checked; the second waits up to 15 s. In the sandbox: 72 of 72 suites, 2,976 checks.
3. **Build and install:** the owner built the app bundle and the setup file on their laptop and **installed 0.7.17 directly**, not through the admin panel. The Settings page afterwards showed: version 0.7.17; screens on this PC and in this browser `0.7.17+2610200822`; installed files "all match the build"; the Pets card. Not reported either way: whether the desktop pets appeared; whether preflight passed after the two test-fix files.
4. **Fleet card in the demo admin panel** (screenshot, owner's laptop, firm "Y3_Max", owner "Kahan DemoT"): latest released version 0.7.17; the PC shows v0.7.17, "seen 31 min ago"; Cloudflare free tier 0%; and:
   - a red pill: "Browsers are running an older screen than the server (0 legacy and 1 other-build recently)."
   - an amber pill: "1 open error group(s); 1 seen in 24 h."
   - a line: "Screens 0.7.17+2610200822 · Files ok · 1 sign-in(s) 24 h · 1 failed · 2 run(s) 24 h · avg run — · 1 open error group(s)".
   - buttons: Details, Request support bundle, Sign-ins.

## Owner's feedback on the above (as said)

The app, backend and browser are all on 0.7.17 but the admin panel still shows these errors; it is "not showing sign-ins"; the owner finds the updates and screens **too complicated**. What the owner wants: **a simple thing that says who is signed in or not, and proper data to see any problem present in the app on a client PC, so debugging is smooth and easy.**

## What was said in reply (from reading the code; NOT confirmed against the owner's data)

- The red message is produced by the Worker (`ui_stale`) from the app's own list of browser tabs seen in the last 2 hours (`services/fleet.py`, `CLIENT_WINDOW_S = 2 h`): it counts a tab as "other-build" when its screen build differs from the one the server serves. The card is the state at the last report (31 minutes old at the time), so it can lag behind what the Settings page shows now. "Refresh all screens" (top of the Fleet card) reloads every open page once.
- "1 sign-in · 1 failed" counts successful sign-ins and failed attempts in the last 24 hours (`session.login`, `session.login_failed`). The Sign-ins page lists them (time, user, role, firm, browser, how it connected, screen build). **There is no "signed in right now" view**: sign-ins and sign-outs are recorded as events, presence is not.
- What the "1 open error group" is was **not known**; the owner was asked for the Errors tab or the PC's Details.

## Open items (nothing built)

1. **The open error group** on the demo PC: contents not yet seen. May be harmless or a real 0.7.17 fault; to be read from the Errors tab or Details.
2. **Sign-ins page**: the owner says it is not showing sign-ins; a screenshot of the Sign-ins page was asked for and has not been received.
3. **Proposal, not agreed:** make the Fleet card answer "is this PC OK, who is using it, what is wrong, what do I do" in one status line per PC; add a "Signed in now" line (name and last activity); show at most one or two things to fix with a plain next step; move technical detail behind Details; show the "old tab" notice as a grey note rather than a red error. The owner has not said yes. Per the working agreements, no code until they do.
4. **Update service and pets on the laptop:** the 0.7.16 remote update test result and whether the pets appeared on 0.7.17 are still unreported; the update service's real administrator check on Windows has not been confirmed beyond the owner's preflight run, in which a test that expects "yes" when Windows cannot be asked failed because Windows did answer.
5. **A reported difference between a client's app and the owner's team's apps** (same setup file; much faster document processing and SoA drafts at the client). Recorded in the TEMPORARY SECTION of the Global Context. **Not investigated here; no cause stated.**
6. Still held, unchanged: live promotion, shipping 0.7.14 to 0.7.17 to clients, lawyer's review of the removal clause.
