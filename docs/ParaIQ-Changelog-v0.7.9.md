# ParaIQ — Changelog, build 0.7.9

What changed in build 0.7.9 and why. Read it with `ParaIQ-Global-Context.md` (how the system works). The previous build is in `ParaIQ-Changelog-v0.7.8.md`. This file is renamed with the new version number at each release.

**What is being built.** Build 0.7.9 is about what the adviser *sees and takes away* from the SoA chat: model output now arrives as real tables, charts and flowcharts, each copyable on its own, and the client document can be exported to a clean Word file (and the Review page can be exported to Word beside PDF). It also changes the SoA knowledge kit (KB 8.9.0 → 8.10.0) so the model knows these forms exist and when to use them.

---

## Status — read this first

**Everything below exists only in the demo repo's files and in the KB folder. Nothing is promoted to live (`C:\paraplanner-platform`), and the kits are not yet published to any Worker.** The supplier's rule applies: demo first, then `sync_apps.py promote`.

| Item | Written and tested here | Confirmed by the owner in the demo app | In live |
|---|---|---|---|
| 1. Real tables in chat, each with its own copy | Yes — rendered in a real browser against the owner's sample SoA | Not yet | No |
| 2. Charts and flowcharts, copyable as images | Yes — browser-tested | Not yet | No |
| 3. Client document / adviser notes split | Yes (24 backend checks) | Not yet | No |
| 4. Word export of the client document | Yes — opened and rendered through LibreOffice, **not through Microsoft Word** | Not yet | No |
| 5. Word export beside PDF on Review | Yes — built, not exercised on a real case | Not yet | No |
| 6. KB / kit 8.10.0 (SoA 7.1 spec, firm layout 7.2) | Yes — rebuilt byte-for-byte by the documented procedure | Not yet | No |

**No model call was made with any of this.** The kit changes tell a model what it may do; whether a real run follows them is the first thing to check (see "What to check after applying"). Version numbers in the code (`version.py`, `paraplanner.iss`) are **not changed**; bump both at release.

---

## 1. Tables, charts and flowcharts in chat (frontend)

**Problem.** The model writes tables as pipe-table Markdown. The old chat renderer was a small hand-written one that did not know tables, so they showed as raw `|---|` text and `---` printed literally.

**Change.** New folder `frontend/src/features/rich/`; the chat now draws every assistant reply through it.
- **Structural, not named.** A table is anything that is a well-formed table in the text, wherever it is and whatever it is about. Nothing looks for a heading, a section or a keyword. Any table the model writes becomes a real table with a **Copy table** button; any number of tables per reply.
- **Cell conventions** (stated to the model in the kit): `<br>` is a line break inside a cell, a line starting `• ` is a bullet, a line starting `1.` is a numbered line, `\|` is a literal bar. A table whose header row is entirely empty (the label/content tables the model writes) is drawn without a header band.
- **Copy table** puts three things on the clipboard: styled HTML (pastes as a real table into Word, Google Docs and Outlook), tab-separated text (pastes into cells in Excel and Sheets) and plain text.
- **Charts** are written by the model as a fenced block tagged `chart` holding a small JSON description (bar, line, area, pie; stacked or horizontal; `null` for an unknown value, drawn as a gap). Drawn by our own SVG code, legend and value labels always shown. The six series colours are the first six validated categorical slots and were checked with the dataviz validator (passes; its contrast warning is the reason labels and the legend are always present).
- **Flowcharts and other diagrams** are written as a fenced block tagged `mermaid` (any Mermaid diagram type), drawn in the browser. Mermaid is loaded only when a reply contains one.
- **Each figure has Copy as image and Download PNG.** A figure that cannot be drawn shows what the model wrote and says so; nothing is lost.
- **Streaming.** While a reply streams, a half-written table or fence is not drawn half-finished: a figure shows "Drawing the chart…" until its closing fence arrives.
- **Position is preserved.** The reply is drawn in the order written; a figure sits exactly where the model put it. Figures are never part of a table.
- Libraries added to `frontend/package.json`: `marked`, `dompurify`, `mermaid`, `docx`. They are bundled into `frontend/dist` by `npm run build`; **clients install nothing**, because `dist` is what the installer ships. Output from the model is sanitised (DOMPurify) before it reaches the page.

## 2. Client document and adviser notes (backend + chat)

**Problem.** The model's reply is the client document, then `===ISSUE_SUMMARY===`, then `===TRACE===`. The summary is for the adviser, not the client, and must not go into Word.

**Change.**
- `routers/chat.py` splits the stream with the existing `artefact_split.SplitStream` for case-bound chats: only the document is streamed as it is written. The `done` event carries `document` and `issues`.
- `storage/chat_store.py` stores `content` = the document, `raw` = the full reply and `issues` = the summary (only when they differ).
- **What the model is shown next turn is unchanged.** History is rebuilt from `raw` where present (`_said`), on send, on regenerate and in the context estimate, so a second turn sees exactly what the model said, as before. Old chats without `raw` are unaffected. Unbound chats are untouched.
- The chat shows the summary as a collapsed **Adviser notes** panel under the message.
- Test: `tests/chat_artefacts_test.py` (24 checks; separators cut across chunks of 1, 3, 7, 19 and 4000 characters; mutation-checked).

## 3. Word export (frontend, client side)

- **Export Word** appears on case-bound assistant messages and in the Adviser notes panel; it exports **the client document only**.
- **Review page:** an **Export Word** button beside **Export PDF**, built from the same content the PDF prints (candidates excluded), through `reviewDoc.js`.
- The file: A4, Calibri 10.5 pt, justified paragraphs, real headings (Heading 1–4, so the Word navigation pane works), real bullet and numbered lists, **real Word tables** (fixed layout, repeating header row, rows that do not split across pages, shaded label column, numbers right-aligned), figures embedded as pictures with their title and caption, header and "Page X of Y" footer. A figure that cannot be drawn is left out and the user is told.
- **Why client-side, not python-docx on the backend.** `python-docx` needs `lxml`, which is a risk on the ARM64 Windows hosts the installer supports; the browser route adds nothing to the installer and keeps the document off any extra hop. Figures also have to be drawn by the browser anyway.
- **Not checked in Microsoft Word.** It was converted to PDF with LibreOffice and inspected page by page. One cosmetic difference seen there: the page numbers in the footer are slightly larger than "Page … of …" in LibreOffice; Word normally honours the size. Open the first export in Word and tell me what you see.

## 4. Knowledge base and kits 8.9.0 → 8.10.0

Followed the KB conventions: all three KBs bump together; `VERSION.json` ×3, root `README.md`, soa `README.md`, `CHANGELOG.md`, rebuilt kits and `MANIFEST.json` ×3.

| File (in `knowledge_base/soa-writer-kit/`) | Change |
|---|---|
| `4_craft/writing_craft.md` | "Show vs tell" rewritten: the test is whether the client understands; each matter decides, often none, no quota; decide the form while reasoning; a visual belongs to one place, after what it illustrates, titled to name its recommendation; the model chooses substance and form, the platform draws. Removed "Layout is the template's job, not yours". |
| `5_output_spec/soa_spec.json` (7.1.0) | New `_emission.visual_forms`: how to write a table, a `chart` block and a `mermaid` block; placement; provenance; the carrier is not machinery. Trace gets a `forms` note. Only a syntax shape, no example content. |
| `5_output_spec/layouts/firm_default.json` (7.2) | New `held_as` on the headings the firm wants as tables: Scope (in and out as separate tables), Executive Summary (goals; summary of recommendations), Strategy Recommendations (one table per strategy, one part per cell), Alternatives (same), Meeting Your Goals (one row per goal). **This is the only firm-specific file**; another firm changes `held_as` here and nothing else. |
| `6_review/review_heuristics.md`, `review_sequence.md` | Table integrity requires a well-formed table; new checks "Held as the layout says" (hard), "Visuals well-formed and placed" (hard), "A visual earns its place" (judgment). |
| `1_identity/job_sequence.md`, `4_craft/goal_treatment.yaml` | One paragraph / one sentence: decide the form of each matter as you reason it; form is free unless the layout holds the heading in a stated form. |

- **The kit's logic is unchanged.** No new rules about advice; only form. `requirement_index.json` is unchanged.
- **Rebuilt kits:** SoA layers 1, 4, 5, 6 (2 and 3 unchanged); comprehension and readiness: version header only. SoA is 706,241 characters (about 176,560 tokens).
- **Cache.** Layers 1, 4, 5 and 6 changed, so the first SoA turn after publishing is cache-cold (slower and dearer once), as with any kit change.

## 5. Not done, reported plainly

- The firm layout still says "seven parts" in one place and "SIX parts" in another. This existed before and I did not fix it; it is a wording matter for the layout owner.
- The firm's table choices live in `held_as` wording that is mine; edit it freely.
- Word export has not been opened in Microsoft Word; no real model run has happened.
- `package-lock.json` is not delivered; `npm install` creates it.

---

## How to apply (demo)

1. Move the delivered files (one PowerShell block, given with the delivery).
2. `cd C:\paraplanner-demo\frontend`, `npm install`, `npm run build`, hard-refresh the browser (Ctrl+Shift+R).
3. Backend `--reload` picks up `chat.py` and `chat_store.py` by itself.
4. Publish kits: `cd C:\paraplanner-demo\kit-service`, `python publish_kits.py --dry-run`, check the versions read 8.10.0, then `python publish_kits.py --target demo`.
5. Restart the demo app or Re-prepare as needed; the app revalidates the kit by ETag.

## What to check after applying

1. Open a case-bound chat, generate an SoA. Do scope in/out appear as two tables, goals as a table, each strategy as its own table, Meeting Your Goals one row per goal?
2. Does a flowchart or chart appear only where it helps, directly after the table it belongs to, titled for that strategy — and none where it does not help?
3. Copy a table; paste into Word, Excel and Google Docs.
4. Copy a figure as image; paste into Word.
5. Export Word from the chat message and from Review; open in Microsoft Word.
6. Send a second message in the same chat: the model still sees the whole earlier reply (including adviser notes).
