# ParaIQ — Changelog, build 0.7.13

What changed in build 0.7.13 and why. Read it with `ParaIQ-Global-Context.md`. The previous build is in `ParaIQ-Changelog-v0.7.12.md`.

**What is being built.** One strategy block in a real chat (1 turn in 43) came out as a single paragraph of pipes instead of a table. The cause is the Markdown parser's rule, not the model alone: a table is rejected when its header row and delimiter row (`|---|---|`) have different cell counts, or when no blank line precedes it, and the lines are then joined into one paragraph. This build makes sure that cannot show as a silent blob again, for tables and for charts and diagrams. **No knowledge-base or kit change.** Only the app changes.

---

## Status — read this first

**Updated 2026-10-16.** Built and tested in the scratch copy, tried by the owner in the demo app, then promoted to the live repo and installed on the owner's own PC for testing. The version in `version.py` and `paraplanner.iss` is **0.7.13** in both repos. Kits (KB 8.12.0) are on the live Worker. Not confirmed: that any client firm has the setup, or that the release notice was published.

| Item | Tested here | Confirmed in the demo app by the owner |
|---|---|---|
| Table repair | 76 Node checks incl. 3,000 randomised broken tables; mutation-checked | Tried in the demo; in the live app a table-per-part strategy was the model's own output, not the repair |
| On-screen fallback | Seeded browser walk-through; 5 Node checks | Not yet |
| Lenient chart JSON | In the 76 checks | Not yet |
| Server record and log | 20 + 37 backend checks | Not yet |

The real strategy block that failed was **not inspected** (its stored text was not seen). The repair covers every shape that produces that symptom; if the stored text turns out to be a different shape, send it and it becomes a test.

**What is and is not promised.** A model can write anything. The guarantee is: a malformed table or figure is repaired, or shown as written with a plain notice; it is never left as one silent paragraph. Valid text is never altered.

## 1. Repair before parsing (`frontend/src/features/rich/mdRepair.js`)

By structure only, never by meaning. Idempotent, fence-aware, valid text returned byte for byte, no cell ever dropped (a table is widened, not cut).

- delimiter row with too few or too many cells; header without outer pipes; no delimiter row at all (an empty header is added)
- no blank line before or after a table; a table indented four spaces (not inside a list)
- full-width and box-drawing bars, no-break and other odd spaces, CRLF
- a whole table run together on one line (rows are recovered using the delimiter's cell count)
- a `chart` or `mermaid` fence never closed, closed with a shorter fence, or swallowing the next heading
- while a reply is arriving, nothing at the end of the text is rewritten and fences are not closed

`lexDoc` (used by the screen and by the Word export and copy) runs the repair, and falls back to parsing as written if the repair ever faults.

## 2. Fallback on screen

A paragraph that is still table-shaped after repair is shown by `RichMessage.jsx` as the original lines, line breaks kept, in a monospace block with: "This looks like a table that could not be drawn. It is shown as written. Use Regenerate to ask for it again." The last paragraph of a streaming reply waits (it may be half a table). A chart that cannot be drawn already showed its source with a notice.

## 3. Lenient chart JSON (`chart.js`, `lenientJson`)

Trailing commas, `//` and block comments, curly quotes, single-quoted keys and values, a stray `json` fence and a BOM are read. Truly invalid JSON is still reported invalid and shown as written.

## 4. Server record (`services/render_lint.py`)

When a reply is stored, the lint counts what the screen would have to repair (`table_delimiter_mismatch`, `table_no_delimiter`, `table_run_together`, `table_no_blank_line`, `table_odd_pipes`, `figure_unclosed`) and saves it on the message as `render_issues`, with a warning in the log (`paraiq.render`). The stored text is never changed; a clean reply stores nothing. It never raises.

## 5. Tests and preflight

`preflight.py` has a new **frontend** group that runs `frontend/src/**/*.test.mjs` with Node (skipped with a message if Node or `node_modules` is missing; `--only frontend`). New: `mdRepair.test.mjs`, `richText.test.mjs`, `render_lint_test.py`; extended: `chat_artefacts_test.py`. Full preflight here: 52 of 52 suites, 1,613 checks (admin panel skipped, as it is not in this copy).

## 6. Not done / caveats

- The per-table "Send it anyway" override for tables over the 60,000-token budget is **not built** (waiting for a go-ahead).
- Real Word was not used for the export path; it reads the same repaired text.
- The fallback's look was checked in a browser, not by a kept browser suite.
- The notice and kit caveats from 0.7.12 stand.

## Files changed

Frontend: `mdRepair.js` (new), `mdRepair.test.mjs` (new), `richText.test.mjs` (new), `richText.js`, `chart.js`, `RichMessage.jsx`. Backend: `render_lint.py` (new), `render_lint_test.py` (new), `chat_store.py`, `routers/chat.py`, `chat_artefacts_test.py`. Root: `preflight.py`. Docs: this file, `ParaIQ-Global-Context.md`.

## 7. Also fixed in this build

**`activation_test.py` (false alarm, test only).** "three rapid changes collapse into one send — sent 2" failed 2 runs in 5 on the owner's Windows PC and blocked the build. Cause: a `telemetry-hello` thread started by an earlier settings save in that file greets the control plane and then sends a roster, landing inside the debounce window. The test now ignores sends from that thread and waits 0.5 s plus 1 s. Mutation-checked (with the debounce's cancel removed the test fails) and run 16 times at once without a failure. The app is unchanged; the real debounce is 3 seconds.

## 8. How it was released

Steps, in order, as taken: preflight in the demo (54 suites, 1,721 checks, all passing) → `sync_apps.py promote --apply` (49 files updated, 58 added, 107 in all; `channel.json` untouched) → kits published to the live Worker with `promote.py --only kits --apply` (checksums comprehension `be97bddfaa`, readiness `1d573c084e`, SoA `1ed24cb1ff`; all Workers lines `same`) → live frontend build, live preflight, `build.py`, `ISCC.exe` → install on the owner's PC. **Order to follow next time:** kits and the release notice go **after** clients have the new setup (a 0.7.7 install cannot draw charts or diagrams). Full runbook: `ParaIQ-Global-Context.md`, section 13.

## 9. Seen in live testing, not changed

A strategy came back as one table per part (empty header, bold first column, a Copy button each) instead of the single table the kit asks for. A probe of the repair shows it never splits a valid table, so the model wrote them that way; the owner told the model to answer as per the kit and it did. The optional fix (join back-to-back empty-header tables) and a kit wording tightening are listed in Global Context section 16 and need the owner's go-ahead (suggested version 0.7.14).
