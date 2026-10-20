# ParaIQ — Changelog, build 0.7.15

Read with `ParaIQ-Global-Context.md`. Previous build: `ParaIQ-Changelog-v0.7.14.md`.

**Status:** built and tested in the demo scratch copy. Not promoted to live; not shipped to any client. Not run on Windows (scheduled task, process stop/start in the user's session, Inno uninstaller, Sophos), not compiled with Inno Setup, not deployed to a real Cloudflare Worker.

## Why

0.7.14 (fleet monitoring, self-healing install, forgot password / user ID, terms acceptance, copyright notice, the owners' policy) was held back and never reached a client. Its contents ship inside 0.7.15. 0.7.15 adds what was missing for running clients without ever asking them to do anything: update, repair and remove from the supplier's side, and the facts that explain "running but on an older build".

## Changes (on top of 0.7.14)

1. **Signed remote update, repair and removal.** A scheduled task (SYSTEM, at boot and every 4 h, battery allowed) runs `updater\updater.py`. It trusts only an Ed25519 signature checked against `updater\pubkey.txt`. Releases and orders are signed on the supplier's PC (`installer\updater\release_keys.py`, `PARAIQ_SIGNING_KEY` for the build, the admin panel's Updates screen). Orders name an install and a channel, expire (≤30 days), never repeat, and a removal can only name one PC.
   - *Update/repair:* download → verify zip and per-file hashes → unpack → trial import with the installed libraries → wait until `/health/idle` says nobody is mid-run → stop → back up → swap → verify → start in the signed-in user's session → require the **new** version on `/health`. Any failure after the stop restores the backup and starts the old app. Never replaces `python\`; a changed `requirements.txt` is reported as "needs the full installer". No downgrade without an explicit signed order.
   - *Remove (kill switch):* stops the app, runs the Inno uninstaller, sweeps the program folder. The data folder is never touched; the code refuses if the folders overlap. A note is left in the data folder. A withdrawn licence receives removal orders and nothing else. HTTP errors never trigger removal.
2. **Worker** (`2026-10-19.3`): tables `releases`, `update_orders`, `update_status`, `update_reports`, `install_diag` (self-created and in the schema files); `/v1/update/check|package|report`; `/admin/releases`, `release-package`, `orders`, `orders/cancel`, `updates`, `install-diag`. The Worker relays and never verifies. The package is served only while an open order for that install names it. Schema creation is now one batched query. Package limit 24 MB.
3. **Admin panel:** Updates screen (releases, PCs, update/repair/remove with typed confirmations, diagnostic mode, orders, reports), Settings → signing key *path*, own copies of the signing code (checked byte-identical to the installer's by the test).
4. **"Running but older build" evidence** in the health snapshot: `install` (exe, app dir, port, process start vs install time, `stale`, other ParaIQ folders), `updater` (state and last result), `capped`, and, in diagnostic mode, every ParaIQ process. `/health` now reports `version`, `ui_build`, `started_at`; `/health/idle` (this PC only).
5. **Per-install diagnostic mode** (≤72 h, self-expiring, set from the panel): full reporting for that PC only, 10× the daily limit.
6. **Daily send fuse:** 300 operations and 100 error groups per install per day (usage never capped); the count dropped is reported.
7. **Installer:** the update service ships in `updater\`, the task is created by the installer and removed by the uninstaller, the update service's backups are removed with the program, the goodbye box is silent when the supplier's order ran the uninstaller. The build needs `installer\updater\pubkey.txt`, records `build_seq`, `channel`, `requirements_sha256` in the manifest, and writes a signed release folder when given the key path.
8. **Version 0.7.15** (`version.py`, `paraplanner.iss`).

## Privacy

Unchanged promise. The new health fields are program folders, process start times and update results; no client, case or file names. The data folder's contents are never read or listed.

## Known limits

- Everything Windows-specific in the update service is **unproven until a real PC runs it** (see SETUP.md, "Check the update service on a real PC").
- PCs on a build older than 0.7.15 have no update service: 0.7.15 goes to each as a full installer once.
- A PC that is switched off, offline or blocks the Worker cannot be reached; the order lasts 7 days (removal 14).
- Cancelling an order cannot recall one already fetched; its expiry is the stop.
- **Legal:** remote removal needs an explicit clause in the licence or policy (IT Act 2000 ss. 43/66 risk otherwise). Not drafted; take it to a lawyer.
- The signing key is the whole security: one file, off every repo and shared drive, with an offline copy. Losing it means a full installer on every PC; leaking it means anyone can install code on, or remove ParaIQ from, every PC.
- Cloudflare free-tier numbers are from memory; check the pricing page.

## Tests (scratch copy)

New: Worker `update_test.mjs` (71), `installer/update_e2e_test.py` (real Worker ↔ real update service over HTTP, 28), `updater_crypto_test.py` (60), `updater_core_test.py` (77), `updater_task_test.py` (20), build and installer additions, `backend/tests/install_facts_test.py` (47), admin additions (49). Mutations confirmed caught: ignoring the order's PC in the package route, skipping the firm-name check, a release signed by another key, letting a withdrawn licence receive updates.

## Release steps

Make the signing key and commit `pubkey.txt` → paste `worker.js` into the DEMO Worker (it creates its own tables) → `python preflight.py` → `npm run build` in `frontend/` → `$env:PARAIQ_SIGNING_KEY=...; installer/build.py` → ISCC → install on a test PC and run the checks in SETUP.md → `sync_apps.py promote --apply` when ready for live → full installer to each client PC once.
