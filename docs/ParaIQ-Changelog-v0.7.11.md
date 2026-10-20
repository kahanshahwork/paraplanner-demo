# ParaIQ — Changelog, build 0.7.11

What changed in build 0.7.11 and why. Read it with `ParaIQ-Global-Context.md` (how the system works). The previous build is in `ParaIQ-Changelog-v0.7.10.md`. This file is renamed with the new version number at each release.

**What is being built.** Build 0.7.11 is about *handling documents safely*. Adding documents to a case now adds — it no longer redoes everything. An upload and a Prepare can be cancelled. A single prepared document can be removed from the app for good. Every prepared document shows when it was uploaded and prepared. Word conversions recover from the "Call was rejected" failures seen on real client documents. The Dashboard gains a "Recently worked on" panel. **No knowledge-base or kit change** (KB / kits stay at 8.11.0), so there is nothing to publish to a Worker.

---

## Status — read this first

**Everything below exists only in the demo repo's files. Nothing is promoted to live (`C:\paraplanner-platform`).** Demo first, then `sync_apps.py promote`. The open 0.7.8 rounding defect (Global Context, section 16) still blocks promotion.

| Item | Written and tested here | Confirmed by the owner in the demo app | In live |
|---|---|---|---|
| 1. Add means add (13 + 3 = 16, only the 3 converted) | Yes: 87 backend checks, mutation-checked; seeded-browser walk-through | Not yet | No |
| 2. Cancel an upload; cancel a Prepare | Upload: yes, in the browser. Prepare: **backend test only, not clicked in a browser** | Not yet | No |
| 3. Remove one prepared document | Yes: backend (loose file, file inside an archive, nested archive) and browser | Not yet | No |
| 4. Date and time on each prepared document | Yes: browser-checked | Not yet | No |
| 5. Word protection (retry, recycle, temp-lock) | Yes, against a **stand-in for Word** (29 checks, mutation-checked). **Real Word was not used** | Not yet | No |
| 6. Wording: no more "zip" | Yes | Not yet | No |
| 7. Dashboard "Recently worked on" | Yes: backend and browser | Not yet | No |

Version numbers in the code (`version.py`, `paraplanner.iss`) are **not changed**; bump both at release. All backend suites pass (two new ones were added: `documents_handling_test.py`, `word_recovery_test.py`).

---

## 1. Add means add

**Problem.** With 13 prepared documents, uploading 3 more started the whole Prepare again: the 13 were converted a second time (slow, and a chance for a good document to fail on the way) and the screen could end up showing only the new ones.

**Change.** Prepare now keeps what is already prepared and converts only what is new or changed. A prepared row is **kept** when all of these hold: the same path, the same content (an md5 of the stored upload), the prepared file still on disk, and the row was a success. The result is 13 + 3 = 16, with only 3 conversions.

- **Same name, different content** → the new file replaces the old copy; the row carries a "Replaced the copy from …" badge and the old prepared files are discarded.
- **Same content as one already prepared** → the new file is the duplicate (the kept row seeds the duplicate check), as before.
- **A document that failed last time** is looked at again on the next Prepare, so "Retry N failed" really retries.
- **A document uploaded before this build** has no content hash; it is kept if the stored upload is not newer than the prepared file. If in doubt it is converted again, never dropped.
- **Redo all conversions** (a separate button, with a confirm) wipes `prepared/` and converts everything. This is the only path that redoes kept documents.
- The manifest gains `last_prepare` (when, mode, how many converted, how many carried over, whether cancelled), shown as "Last prepared … — N new or changed, M carried over".
- Prepare while another Prepare is running on the same case is refused (HTTP 409) *before* anything is touched.

## 2. Cancel

- **Upload.** Files now go up one at a time, with an "Uploading — N of M" bar and a **Cancel** button. Cancelling stops after the file under way; what already arrived is kept, and the screen says so ("Upload stopped — 1 of 3 files added. The rest were not uploaded.").
- **Prepare.** A **Cancel** button on the progress bar. It is cooperative: the check is made *between* documents, and the document being converted finishes (a call into Word cannot be interrupted safely). Documents already prepared are never lost: carried-over rows are still written, the stream's `complete` event carries `cancelled: true`, and the next Prepare picks up from there. Uses the existing `services/cancel.py` registry and `POST /api/chat/runs/{run_id}/cancel`.

## 3. Remove one prepared document

A ✕ on each row, with a confirm: "Your original file isn't touched — only ParaIQ's copy is removed." **This is a true removal, not hiding.** `DELETE /clients/{c}/cases/{k}/prepared?id=<path>` removes the prepared files, the row, the tick, **and the app's stored copy of the upload**:

- a loose uploaded file is deleted;
- a document that came from an archive is taken out of the app's stored archive (`services/upload_edit.py` rewrites the archive without it, atomically, nested archives included; an archive left empty is deleted).

So "Redo all conversions" cannot bring it back. If the path cannot be mapped cleanly to the stored archive, the response says `source_removed: false` and the screen warns that it may return on "Redo all conversions". Refused with 409 while the case is preparing. The chip ✕ on an uploaded file now removes only that upload's rows and does **not** re-convert the rest.

## 4. Date and time on each prepared document

Each row shows "Uploaded <date> · Prepared <time>" (the time alone when it is the same day), the full stamps in the tooltip, and "Date not recorded" for rows prepared before this build. Manifest row fields added: `upload`, `src_hash`, `uploaded_at`, `prepared_at`, `kept`, `replaced`. Same format as the rest of the app (`lib/datetime.js`).

## 5. Word protection

**What happened.** Two real documents failed with "Call was rejected by callee" (-2147418111). The documents were fine. A temp-folder lock (WinError 32) had upset the one Word instance kept for the batch, every later call was refused, and the backend's `--reload` restarting during file moves probably orphaned a Word. Closing the person's own Protected View window, stopping and restarting the backend made the same files convert.

**Change** (`services/office_retry.py`, `services/office_converter.py`):

- **Busy** (call rejected / retry later): wait and retry the same call, 0.5 → 1 → 2 → 4 s, then give up.
- **Dead** (RPC server unavailable, disconnected): replace the instance — **only the Word / Excel / PowerPoint this app started**, by process id; the person's own Office is never touched — and try the document once more. A document gets one recovery, not endless ones.
- **A document Word will not let go of** (the close fails): the instance is marked dirty and replaced before the next document, so one bad close does not fail the next.
- **A temp-folder lock** no longer fails a document whose PDF was made.
- **A real document problem** (password, corrupt) is never retried.
- A failed document is retried by the **Retry N failed** button, which converts only the failed ones and leaves the rest alone. (There is no separate per-row Retry button; the one button covers them all.)

## 6. Wording

"Zip" no longer appears in the screens for uploads or prepared documents. What the app holds is *the uploaded file* and *the prepared document*; the person's original is somewhere else and is not touched.

## 7. Dashboard: Recently worked on

A full-width panel with the **five** most recently worked-on cases: avatar, "Client · Case (year)", the last action ("Uploaded or removed documents", "Prepared documents", "Ran an extraction", "Saved the verified picture", "Ran an initial review", "Generated an SoA", a chat, or "Created the case") and the time. Click to open the case. Team name is shown only when you have more than one team.

- `GET /api/recent-cases?limit=5&team=&all_teams=` is limited to the session's team; `all_teams` is honoured for owners only.
- **Taken from file times, not a separate log** (`services/recent_work.py`): the newest uploaded file (never the folder's own time, which is set at case creation), `render_manifest.json`, `extraction.json`, `ccm/current.json`, `review.json`, the newest SoA snapshot, and chats bound to the case. Nothing is written when you work, and no migration is needed. The cost: a restored backup or a copied folder can reorder it.

## 8. Not done, reported plainly

- **Real Word was not used.** The protection is tested against a stand-in that raises the same errors. Whether it rescues your machine's state is the first thing to check.
- **Prepare Cancel** is covered by a backend test through the real stream; it was not clicked in a browser.
- A document from a **nested archive** whose path does not map cleanly cannot be removed from the stored archive (flagged, see section 3).
- "Recently worked on" depends on file times (section 7).
- Earlier caveats still stand: no real model run for 0.7.10 features; the export was never opened in Microsoft Word; CCM saving overwrites; the idle-timeout for a silent provider is not built; the chat bar CSS is as before.

---

## How to apply (demo)

1. **Stop the backend first** (Ctrl+C in its window). Moving files while `--reload` is running makes it restart mid-move, which is the likely way Word got orphaned.
2. Move the delivered files (the PowerShell block given with the delivery).
3. `cd C:\paraplanner-demo\frontend`, `npm install`, `npm run build`, then hard-refresh the browser (Ctrl+Shift+R).
4. Start the backend: `cd C:\paraplanner-demo\backend`, `uvicorn app.main:app --reload --port 8001`. (For a big Prepare you can leave out `--reload`.)
5. No kit publish is needed for this build.

## What to check after applying

1. Case with documents already prepared: upload 2–3 new ones. Does the tally rise (13 → 16) and does "Last prepared" say "3 new or changed, 13 carried over"?
2. Upload several files and press **Cancel** midway. What arrived stays; the rest is not uploaded.
3. Start a Prepare on a large batch and press **Cancel**. The current document finishes, nothing prepared is lost, and the next Prepare continues.
4. Remove one prepared document with its ✕. Press **Redo all conversions**: it must not return.
5. Each row shows when it was uploaded and prepared.
6. Convert a few Word files, including one you had open earlier. Any "Call was rejected"? If one fails, use **Retry N failed**.
7. Dashboard: "Recently worked on" lists five cases, newest first; click one.
