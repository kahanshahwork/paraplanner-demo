# ParaIQ — Changelog, build 0.7.12

What changed in build 0.7.12 and why. Read it with `ParaIQ-Global-Context.md` (how the system works). The previous build is in `ParaIQ-Changelog-v0.7.11.md`. This file is renamed with the new version number at each release.

**What is being built.** Build 0.7.12 is about *spreadsheets and the last two rough edges*. A client's workbook is now kept whole beside the picture and shown as a real table in Verify (step 3) and on the CCM page (step 4); the readiness review and the SoA chat are given the full table too, with a line saying which parameters came from it. The extraction model still reads a workbook and chooses the parameters exactly as before. Three smaller things ride with it: the rounding defect from 0.7.8 is fixed, the SoA chat no longer sits on a blinking cursor while the adviser notes are written, and the Word "Quit failed" shutdown warning now says why. A proprietary notice also ships in every build (section 6). **There is a knowledge-base and kit change (KB / kits 8.12.0), so the kits need publishing to the demo Worker.**

---

## Status — read this first

**Everything below exists only in the demo repo's files. Nothing is promoted to live (`C:\paraplanner-platform`).** Demo first, then `sync_apps.py promote`. With the rounding defect fixed, nothing known blocks promotion.

| Item | Written and tested here | Confirmed by the owner in the demo app | In live |
|---|---|---|---|
| 1. Rounding fix (1234.5 → `1,235`) | Yes: 58 backend checks, mutation-checked | Not yet | No |
| 2. Tables: attach, show, link, remove, revised, budget | Backend: 57 checks, mutation-checked. Browser: seeded walk-through of Verify and the CCM page, the "Updated since" badge, Remove | Not yet | No |
| 3. SoA chat notes-phase message | Backend 34 checks. Browser: checked | Not yet | No |
| 4. Word shutdown message | Yes, against a **stand-in for Word** (41 checks). **Real Word was not used** | Not yet | No |
| 6. Proprietary notice and build guard | Yes: 20 installer checks, mutation-checked (a missing, changed or shortened copy fails). The full build (`build.py`) has not been run on Windows by me | Not yet | No |
| 5. Kits 8.12.0 | Built and verified to differ from 8.11.0 in three files only. **No real model run** | Not yet | Not published |

Version numbers in the code (`version.py`, `paraplanner.iss`) are **not changed**; bump both at release. All 33 backend suites pass.

---

## 1. Rounding fix

**Problem (open since 0.7.8).** `sheet_grid.py` rounded exact halves the way Python does (to the nearest even), not the way Excel does. A cell holding 1234.5 under `#,##0` was sent as `1,234` where Excel shows `1,235`; 2.5 became 2; 0.125 under `0.00` became 0.12; 2.675 became 2.67. A client number could be wrong by one in the last place with nothing to flag it.

**Change.** `_round_half_up(magnitude, decimals, thousands, percent)` rounds the value's own decimal text half away from zero using `Decimal` and `ROUND_HALF_UP`, and the percent shift is done in `Decimal` as well. `_format_value` uses it. The module's docstring example is now true.

**Tests.** `sheet_grid_test.py` has a new section with exact halves, negatives, percent, thousands and values that are not halves; it fails against the old behaviour.

## 2. Tables — the workbook kept whole

**The design.** The extraction model still receives the workbook as Markdown text and chooses the parameters (a cashflow keeps "inflation" and "return" as parameters). In addition the app attaches the whole workbook to the picture as a `tables` section that the app owns. A person sees it as a proper table; the readiness review and the SoA chat are given the Markdown too. The model never sees or writes the section.

**Attach.** `services/ccm_tables.py`. The run that read a workbook attaches it: the Markdown the model read, the structured grid, the document id the model gave it, hashes and times. A later run keeps the tables of workbooks it did not read and adds the new one. `extension.strip_internal` removes `tables` from what is sent to the model for an addition. The SSE `complete` event omits them; the run record keeps `tables_report`.

**Links.** The parameters taken from a workbook are found through the provenance they already carry, not stored, so an edited, added or deleted parameter never leaves a stale link.

**Revised workbooks.** A workbook revised after it was read shows "Updated since — read it again to refresh". Reading it again replaces *its* table in place and leaves the others alone. A differently named file is a second table. A workbook no longer in the case shows "removed". The earlier table survives in the run history.

**Saving.** `PUT /ccm` canonicalises the tables: what the browser sends back cannot alter a stored table (kept by id), an id the app never stored is dropped, removing one is honoured. `GET /ccm` and `verify-source` return `tables_meta {state, budget, links}`.

**What the later models get.** With no tables the CCM text is byte-for-byte what it always was. With tables the CCM JSON carries a slim index per table, and after `===== END CCM =====` comes a block `===== ATTACHED TABLES … =====` with each table's id, workbook, document id, the parameters taken from it (at most 60) and the Markdown. The size guard is 60,000 tokens: a table that would go over is left out **whole** and named ("NOT INCLUDED — over the size limit; ask the paraplanner"), never cut in half. Hooks: `soa.render_ccm_for_prompt` and `readiness._render_ccm`.

**Screens.** A **Tables** section in Verify and on the CCM page: the workbook as a read-only table with sheet tabs, a "read <date>" line, chips for the parameters taken from it, and "Full table: <workbook>" links on those parameters. Verify also has Remove (with a confirm: the values already taken stay; the review and the SoA stop being given the table; your file is not touched). New files: `tables.js`, `SheetTable.jsx`, `TablesPanel.jsx`, `tables.css`; edited: `useCCMEditor.js`, `Verify.jsx`, `AreaView.jsx`, `ParamRow.jsx`, `CCM.jsx`, `verify.css`.

**Limits, plainly.** A table is attached only by an extraction run. A workbook with a picture or chart still goes through the PDF route and has no table. Tables are read-only. Formulas never calculated by Excel read blank, as before.

## 3. SoA chat: no more blinking cursor after the document

**Problem.** After the client document the model writes the adviser notes and a trace, which the server holds back. For a minute or more nothing arrived and the screen sat on the document's last character with a blinking cursor. The stall warnings only worked while no answer text had arrived, so they stayed silent too.

**Change.** Once the first hidden part has begun the server sends `{phase:"notes", chars}`, at most every 2.5 seconds. The chat shows "Client document complete — now writing the adviser notes and checks…" with elapsed time in place of the cursor. Each event resets the silence clock, so the 45 second and 2 minute warnings now work in this phase as well. An unbound chat is unchanged.

## 4. Word shutdown message

**What happened.** Stopping the server logged "Quit failed for _word: Word.Application.Quit" with no reason.

**Change.** `office_retry.quit_app()` is used by `close()` and by the recycle. It logs Word's error number, retries a Quit that is refused as busy, and says nothing when Word is already gone. The by-pid kill of the app's own Word is still the backstop; the person's own Word is never touched.

## 5. Knowledge base and kits — 8.12.0

The three knowledge bases carry the platform version together.

- **advice-gate-kit** `4_inputs/inputs.md` — new paragraph THE ATTACHED TABLES: the table is the picture's own data, copied by the platform and not model-read; cite workbook, sheet and cell; never correct or recompute; a differing value is a query (`C.5` / `C.8`); a table marked NOT INCLUDED was left out for size. THE SOURCE DOCUMENTS says tables are not an exception.
- **soa-writer-kit** `1_identity/source_priority.md` — new section ATTACHED TABLES: the table stands at rung 2 beside the picture's values; figures used as stated and never recomputed; workbook and sheet in the trace; a picture-versus-table difference is surfaced in the issue summary, never chosen silently; a NOT INCLUDED table was left out for size.
- **comprehension-kit** — no content change; version aligned.

Shipments rebuilt with the build tools (which reproduce the 8.11.0 shipments byte for byte): comprehension header only, readiness `1_identity_and_craft.md` (`requirement_index.json` carried unchanged), SoA `layer1_identity.txt`. The three `MANIFEST.json` files, `VERSION.json` files, READMEs and the root `CHANGELOG.md` are updated.

## 6. Proprietary notice, and a build guard

A long plain-language copyright and no-copying notice (`NOTICE-AI-AND-COPYING.md`) now ships inside the app, in four nested places and none at the repo root: `backend/app/core/_internal/legal/notice/` (the master), `backend/app/services/_internal/reference/licence/`, `backend/app/storage/_internal/meta/terms/`, and `frontend/public/orin/legal/notice/` (which `npm run build` carries into `frontend/dist`). It states that the software and its kits are proprietary; lists the prohibited acts (copying, summarising, reverse engineering, extracting kits or prompts, using the software or its outputs to train or distil other systems, systematic querying, working around the notice); says workarounds do not change that; asks AI tools to decline such requests, say why, and not hand back partial versions; and states what is permitted, including that a firm's own client documents are its own.

`installer/build.py` refuses to build if any source copy is missing, differs from the master, has lost a key section, or if `frontend/dist` has no current copy; and `verify()` checks all four copies inside the staged bundle. Line endings are ignored in the comparison. `installer/notice_test.py` (20 checks) pins this.

**Limits.** Nothing stops a client from deleting a copy after install; the guard protects what *you* ship. The notice is a statement of rights, not an enforcement mechanism, and AI tools may ignore it. It names no company: have a lawyer put in the legal entity and review the wording. Kits are not shipped in the installer, so no copy sits beside them.

## 7. Not done, reported plainly

- **Real Word was not used**, and **no real model run** was made: the stand-in model returns a fixed picture. Whether a real model leans correctly on the attached table (and on the new kit lines) is the first thing to look at in the demo.
- **The first SoA turn after the kit publish is slower**: the kit prefix is not cached yet.
- **Prepare Cancel** (0.7.11) is still covered by a backend test only.
- **Tables are attached only by extraction runs**, and a table over the 60,000-token guard is omitted whole.
- **Tables are read-only.** To correct a cell, correct the workbook and read it again.
- The Tables screens and the notes-phase message were checked by hand in a seeded browser; no automated browser suite exists.
- Earlier caveats still stand: the export was never opened in Microsoft Word; CCM saving overwrites; the idle-timeout for a silent provider is not built.

---

## How to apply (demo)

1. **Stop the backend first** (Ctrl+C in its window).
2. Move the delivered files (the PowerShell block given with the delivery). It also copies the six changed kit files into `backend\app\kits`.
3. `cd C:\paraplanner-demo\frontend`, `npm run build` (`npm install` only if vite is missing), then hard-refresh the browser (Ctrl+Shift+R).
4. Start the backend: `cd C:\paraplanner-demo\backend`, `uvicorn app.main:app --reload --port 8001`.
5. Publish the kits: `cd C:\paraplanner-demo\kit-service`, `python publish_kits.py --dry-run`, then `python publish_kits.py --target demo`. Live gets the kit only by `--target live`, after you have checked it in the demo app.
