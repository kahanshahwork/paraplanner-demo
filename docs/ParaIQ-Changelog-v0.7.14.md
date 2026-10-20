# ParaIQ — Changelog, build 0.7.14

Read with `ParaIQ-Global-Context.md`. Previous build: `ParaIQ-Changelog-v0.7.13.md`.

**Status:** HELD BACK. Never shipped; everything in this file ships as part of 0.7.15 (see `ParaIQ-Changelog-v0.7.15.md`). Built and tested in the demo scratch copy. Not yet promoted. Not run on Windows, with Inno Setup, with Sophos, with real Word, or against a real model.

## Why

A client on 0.7.13 showed the new version number in Settings but the OLD screens in the browser, while two other PCs showed the new ones. A version number does not prove which files or which page the browser is running. The supplier also had no way to see what happens on a client PC. 0.7.14 makes the install self-healing and makes the supplier able to see what is wrong without asking the client to do anything.

## Changes

1. **Screens can no longer go stale quietly.** `index.html` is sent `no-cache, must-revalidate`; hashed assets are immutable; a missing script returns a tiny self-reloading healer (max 2 tries). Every page sends its build id (`X-ParaIQ-UI`); a page that differs from the server reloads once to `?ui=<build>`, then shows a banner.
2. **Installer replaces, then proves.** `[InstallDelete]` clears old `frontend\dist` and `backend\app`; only this install's own pythonw is stopped; a SHA-256 manifest (`install_manifest.json`) is written at build and checked straight after copy (MISMATCH shows an error) and at every app start. The build refuses a stale `frontend/dist` (`build.json`).
3. **Launcher opens `?ui=<build>`.**
4. **Telemetry on every sign-in and fault.** Sign in/out, failed sign-ins (count and browser family only, never the username), settings keys changed (never values), user changes, errors (scrubbed, fingerprinted, counted), and a health snapshot (versions, file integrity, which screens browsers are running, OS/RAM/disk, Office presence, antivirus name, TLS inspection, clock skew, key and lease state).
5. **Run detail.** Extraction, readiness and chat now record provider, generation id, finish reason, time-to-first-token, reasoning/cached tokens, documents and parameters counted. This is what will explain run-time and parameter-count differences between machines.
6. **Admin panel:** Fleet, Errors, Sign-ins, Changes; Refresh all screens; reporting level (full/lean/off); support-bundle request; free-tier budget estimate; every admin action is audited with the actor.
7. **Worker:** new fleet endpoints, self-migrating schema, daily bounded purge, no new hot-path request type, no KV list/write in fleet code.

8. **Forgot password and forgot user ID.** Passwords are stored one-way, so recovery is always a reset.
   - *Staff:* the owner or a team admin resets them in Teams & users; the person gets a temporary password and is asked to choose their own at first sign-in. The user ID is shown beside each name there.
   - *Owner:* "Forgot password" on the sign-in page asks the supplier through the Worker. The screen shows a four-digit number; the owner phones the supplier and reads it out; the supplier approves it in the admin panel (new **Resets** view); the owner's waiting screen then shows their user ID and lets them choose a new password. **The firm types in and runs nothing.** The approval works once, lasts 30 minutes, covers owner accounts only, is cancelled by any newer request, and is useless to anyone but the browser that asked (a secret held only by that browser). 5 requests an hour at most on both ends. The Worker never sees a password. Completing a reset ends that account's open sessions and is logged as a change.
9. **Copyright and Privacy Policy, acceptance, copyright notice.**
   - *The policy* is the owners' own document (`ParaIQ Copyright and Privacy Policy`, 8 parts: ownership, licence, prohibited acts, penalties under the Copyright Act 1957, privacy under the IT Act 2000 and the DPDP Act 2023, governing law and contact), shipped inside the app as `backend/app/legal/terms.md` and used for the Worker copy. It is drawn on screen with headings, lists and tables (`lib/legalMarkup.js`; plain text nodes only, never raw HTML).
   - *Editing it:* admin panel, **Terms** view. First line is the title; `## ` starts a part; `**bold**`, `*italic*`, `- ` bullets, `1. ` numbered items and `| a | b |` tables are understood. Each install fetches a new text once when the version changes; "new version" asks everybody to accept again, leave it off for a typo fix. Each person accepts once per version at their next sign-in; acceptance is recorded in the app and reported (anonymous id, version).
   - *Changes made to the policy wording when it went in:* explicit acceptance by clicking Accept (clause 1); "re-engineer", "rebrand", "relabel" added to prohibited acts 3 and 4; six rows added to the 6.2 privacy table for what the app really sends (sign-in activity, changes made, health snapshot, error reports, password-reset requests, acceptance records) plus the support bundle; "prompts or replies" added to 6.3; "at the end of this policy" in 8.8 because the date line sits at the end. The effective date line is "22 September 2026" as given.
   - *The short notice* is fixed in the build, not editable from the Worker: the bar before sign-in on every pre-login screen, the policy screen, Settings, the sidebar footer, the browser console, the installer's licence page (the whole policy as plain text) and the program's Windows copyright field. Wording: `backend/app/legal_text.py`. Holder: **Kahan Shah and Meet Patel**.
   - *Version stays 0.7.14* (not yet released to any client). Worker build `2026-10-19.2`; the Worker adds its tables itself.

## Privacy

Unchanged promise: never sent are client or case names, file names, document or CCM contents, prompts, replies. Every error string is scrubbed on the machine and again on the Worker; `meta` has an allowlist. New things that ARE sent are listed on the settings page (`telemetry.diagnose()["also_sent"]`).

## Known limits

- **The policy is the owners' own text; it has not been reviewed by a lawyer.** Statute sections and penalty figures are as supplied and were not independently verified. The DPDP Act rules are being phased in; check the wording that refers to the Data Protection Board. Clause 3.2 limits the licence to India.
- A notice is a contract and a deterrent, not a technical block; making the code hard to read is what the compiled build is for (deferred).
- **Supplier approval is the weak point of owner reset.** Check who is on the phone before approving; the Resets view shows the firm, the PC name and the number.
- **Temporary password and terms are enforced by the screens, not the API.** Someone calling the API directly could skip the "choose your own password" and "accept terms" steps.

- Browsers that cached the old `/` heal when they next revalidate or reload; nothing can force a browser that never asks.
- The cause on the affected client PC is unproven until 0.7.14 reports (health `ui_build`, `integrity`, `ui_seen`).
- Support-bundle log scrubbing cannot recognise a person's name written as plain words.

## Tests (scratch copy)

preflight: 57 suites, 1,994 checks pass (backend incl. 156 new, installer, Worker incl. 69 new and 49 for resets/terms, frontend 13 new, admin 129). Real Chromium e2e of the UI handshake 15/15, and of the admin screens. Mutations confirmed caught: removing the cache header, the meta allowlist, error-message scrubbing, a KV list in hello.

## Release steps

Paste `worker.js` into the DEMO Worker → `python preflight.py` → `npm run build` in `frontend/` → `installer/build.py` → ISCC → try in demo → `sync_apps.py promote --apply`.
