# ParaIQ — Changelog, build 0.7.20

Read with `ParaIQ-Global-Context.md`. Previous build in the demo repo: `ParaIQ-Changelog-v0.7.19.md`. Live repo and clients: 0.7.13.

**Status:** built and tested in the sandbox only (frontend suites: `mdRepair.test.mjs` 94 checks, `richText.test.mjs` 5 checks; backend: `run_instruction_test.py` 52 checks; the frontend builds). **Not yet installed on the owner's PC, not promoted to live, not shipped to any client.** Same order as every build: demo first, live only when the owner has checked it in the demo and says so.

## 1. What was asked

The adviser notes of a statement of advice came back with the first group as a proper numbered list and the second group ("Facts to resolve") as one run-on paragraph. The owner asked whether this was the app or the model, and then asked for both fixes. The cause is mainly the writer kit (it said what the notes must hold and nothing about their form) and partly the app (it did not forgive one common slip). The kit side is knowledge base 8.13.1 (`changelog/CHANGELOG_8.13.1.md` in the knowledge base workspace). This build is the app side. The same build also adds an optional message from the adviser to each Extraction and Initial review run (section 3a), and carries knowledge base 8.14.0 (the About You redesign), which the owner asked for after seeing the earlier output.

## 2. What was wrong in the app

A numbered list that starts at a number other than 1 cannot begin on the line straight under a line of text: the parser reads `4. …` as more of that paragraph, so the whole group is drawn as one paragraph, with the numbers sitting inside the text. The model had numbered across groups (1 to 3, then 4 to 6) and put the second group's bold label directly above `4.`. `mdRepair.js` repaired tables and figure fences only; it did nothing for lists.

## 3. What changed

`frontend/src/features/rich/mdRepair.js` gains a third pass, `listRepair`, run on every reply and every note before the parser sees it (on screen, in the history and in the Word export, which uses the same entry point):

- **A blank line goes in before such a list**: a numbered item whose number is above 1, directly under a line of ordinary text, with no list already open. A list that starts at 1, a bulleted list, a list after a blank line, a lazy continuation inside a list, and anything inside fenced code or a table are left exactly as written.
- **Items run together on one line are put on their own lines**: only for a run, that is a line that starts with the first number (after an optional bold label) and carries the following numbers in order, each after the end of a sentence and before a capital. A lone `4.` in a sentence, a year at the start of a continued line and a sentence that mentions numbers are never split.
- It reads only the number at the start of a line and the position of the next number in a run. It never changes a word. It is stable: repairing a repaired text changes nothing.

`frontend/src/features/rich/mdRepair.test.mjs` grows from 76 to 94 checks: the bug shown as it was (a proof the check bites: as written, the second group is not a list), the repair, the run-together form, the bare run, nine "left alone" cases, and stability. The reported text was also run through the repair by hand: it comes out as two lists (1 to 3, then 4 to 7).

Version: `backend/app/version.py` and `installer/paraplanner.iss` both 0.7.20 (`installer/version_test.py` reads both).

## 3a. An optional message from the adviser with each run (Extraction and Initial review)

**Asked for:** a place to write a message to send along with the documents (Extraction) or with the picture (Initial review); each run keeps the message it was sent with, and the run history shows it beside that run, whether the run was a fresh picture or documents added to an existing one. Not a chat.

**What it does.**
- A box, "Message for this run (optional)", on the Extraction panel above the run button and on the Initial review screen under its heading. It stops at 1,500 characters and counts down. Extraction also repeats the message in the confirmation window before anything is sent. The box is emptied when a run finishes successfully, so the next run starts blank; it is kept if the run failed or was stopped.
- The message goes to the model with that run only. In Extraction it follows the instruction and comes before the documents (before the existing picture on an add run). In Initial review it follows the picture. It is framed as a note from the adviser, **not a document and not a source**: the model is told not to cite it, not to record a value that only the note states (the adviser enters their own facts in Verify), and that it changes neither the output spec, the guards nor what must be reported. In the review it also cannot narrow the checks.
- It is stored on the record of the run that sent it (`instruction` in `extraction.json` / `review.json`, and in the archived copy of a replaced run), including a failed extraction. `run_history._summary` returns it, so every run in the list carries its own. The run line shows it (shortened to 180 characters with "Show all"); the viewer for an earlier run shows it in full, or says no message was sent. A run from before this build shows none.
- Over 1,500 characters is refused with a message (HTTP 400, before the stream opens), never cut. Control characters are removed, line ends normalised, blank runs collapsed.
- It travels in the address (both screens stream over EventSource, which can only send GET); the limit is chosen so even all non-Latin text fits a request line. Telemetry never carries it.

**Files.** New `backend/app/services/run_instruction.py`; changed `services/extraction.py`, `services/readiness.py`, `services/run_history.py`, `routers/extraction.py`, `routers/readiness.py`; frontend: new `features/cases/RunMessage.jsx`, changed `Extraction.jsx`, `review/Review.jsx`, `RunHistory.jsx`, `runhistory.css`, `api/client.js`. Test: new `backend/tests/run_instruction_test.py` (52 checks, mutation-checked: five breaks, each caught).

**Not done.** The blocking `POST /extract` route (kept for scripts) takes no message. A message cannot be edited after a run. The review screen itself does not show the message of the current review outside the history. Not seen on screen yet (see section 5).

## 3b. Initial review no longer loses the picture after a failed re-extraction

A failed or stopped extraction replaces `extraction.json` (the earlier good run is safely in the run history, and Verify already looked back for it). Initial review read only `extraction.json`, so it answered "no draft picture yet" while a good picture sat one step back. `readiness._resolve_ccm` now takes the newest extraction that produced a picture (`run_history.latest_good_extraction`); an approved CCM still wins as before. The review record gains `draft_run_id` (the extraction run whose picture it reviewed; empty when it reviewed an approved CCM). A case that never had a good extraction is still told so. Test: five checks added to `run_instruction_test.py` (52 in all); reverting the fix makes them fail.

## 4. The kits

Not part of the installer. The installed app fetches the kits from the Worker. Knowledge bases 8.13.1, 8.14.0 (the About You redesign), 8.15.0 (directions, strategy units, suggestions, finished visuals) and 8.15.1 (no internal source named; each has its own changelog in the knowledge base workspace) are copied into `backend/app/res_local/` (dev-only) and published with `kit-service/publish_kits.py` (`--dry-run`, then `--target demo`). The app change above is what an adviser sees when a model still slips; the kit change is what stops the slip.

## 5. Not done, and not proven

- Not run on Windows, not installed, and not yet seen in a rebuilt app by eye. To see it in the browser: `npm run build` in `frontend/`, hard-refresh.
- No real model run has been made against knowledge bases 8.13.1, 8.14.0 or 8.15.1 other than the two 8.15.0 runs described in the knowledge base workspace.
- The adviser's message box is proven by tests and a successful build, not yet seen in a rebuilt app by eye.
- Not promoted to live. The live knowledge base and live kits still need their own reconciliation.
- Everything open after 0.7.19 in `ParaIQ-Global-Context.md` is unchanged.
