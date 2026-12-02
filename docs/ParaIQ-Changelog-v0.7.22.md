# ParaIQ — Changelog, build 0.7.22

Read with `ParaIQ-Global-Context.md`. Previous build: `ParaIQ-Changelog-v0.7.21.md`. This build is **app-level only**: no knowledge base, no kits, no Worker or control-panel change. Built in the demo repo; promote to live later.

**Status:** tested in the sandbox, including a real-browser run (Chromium, real Mermaid 12) of the whole repair flow, and a real-browser run of every screen with the new Content-Security-Policy enforced. **Not run on Windows**, and not compiled with Inno Setup (the only installer change is the version number).

**This build also carries a full security audit and hardening** — see **`ParaIQ-Security-v0.7.22.md`** for every finding, every protection applied, what people will notice and what was left alone. Summary in §2.6 below.

## 1. What was asked

1. A diagram or chart the model wrote with a slip of syntax was shown as "This diagram could not be drawn … What was written:" with the raw code under it. The example that kept recurring: the model wrote `flowgraph TD` (not a Mermaid word) in an estate diagram and then apologised for it. The app had to be made robust to errors of any shape, not only known typos; a figure that still cannot be drawn must not look like an error; and a "repair" must never produce a picture that is wrong, misplaced or different from what the model wrote ("worse than the error itself"). The corrected figure has to replace the faulty one **in the same message**, not arrive as a second message.
2. Token estimates were shown in places ("est." on the Initial Review run screen). Only actual usage, after the provider reports it, should be shown.
3. Before applying this build: an extensive security audit of the app — sign-in and accounts, prompt injection, user IDs and anything else found — researched first, then every fix applied, without slowing the app or changing the knowledge base, and documented.
4. Then a second review that does not depend on anyone thinking of the right question: every route attacked automatically, every library checked, and **every** open item fixed, small or not.
5. The model's internal reasoning must not be shown, in extraction, review, SoA and chat. When reasoning starts, show an animation instead, so it is visible that the request reached the model and it is working. Errors are still shown in full.

## 2. What changed

### 2.1 A figure that does not draw is repaired, or not drawn

In order, for every `mermaid` diagram and every `chart` block:

1. **Rules** (instant, no model, no tokens). `frontend/src/features/rich/figureRepair.js`. They change syntax only: a wrong or mis-cased diagram word (`flowgraph`, `flow chart`, `Flowchart`, a typo), a missing header on a diagram that is plainly a flowchart (Mermaid's own default direction `TD` is added only when the text says none), brackets and punctuation inside labels (quoted), curly quotes used as delimiters, `->` and `→` written for `-->`, stray fences, byte-order marks. For charts: prose around the JSON, unquoted keys, `None`/`NaN`, numbers written as strings. The fewest rules that make it parse are used.
2. **The model, for what rules cannot fix.** One block only, at most twice. Prompt = that figure + the parser's own error message, and an instruction that only syntax may change, with `CANNOT_FIX` as a permitted answer. It uses the chat's own model (the SoA model for a case-bound chat, the chat model otherwise) at **minimal reasoning**. No new control-panel task.
3. **Nothing else.** If both fail the figure is not drawn: no error, no code, no placeholder. If the adviser wants it, they ask in the conversation.

**Every repair, from rules or from the model, must pass two tests before it is shown or stored:** the real parser accepts it (Mermaid's own `parse`, or `parseChart`), **and** it says exactly what the model said — the same words in the same order, the same number of links, the same direction (the diagram word excluded), or for charts the same labels and numbers (JSON keys excluded). A model answer that rewords a label, drops, adds or turns round a link, changes the direction, pads a short series or changes a number is refused. The parser alone is never the judge of meaning.

**In place.** The corrected text replaces the figure inside the same message, in the stored chat (`content`, and `raw`, which is what the model reads back as its own earlier turn, so it stops copying its own mistake), and on screen immediately. Only the inside of that one ```` ```mermaid ````/```` ```chart ```` fence is touched; everything else in the message is byte-for-byte what it was. While a figure is being repaired it looks like any figure being drawn ("Drawing the diagram…"). A repair is not chat activity: the chat does not move in the sidebar and the token totals are unchanged.

**A figure given up on is remembered** (a short opaque id on the message, no text), so reloading the chat does not ask the model again. The server also stops after three attempts per figure.

### 2.2 Counts, not text

The message's existing `render_issues` record gains `figure_rule_repaired`, `figure_model_repaired`, `figure_dropped`. The model call is recorded locally as a `figure.repair` usage event (tokens, time, ok) and is **not** added to the events sent to the control plane, so nothing about Worker or the dashboard changes. The repair's tokens are not added to the chat's token totals.

### 2.3 Token estimates removed

- Initial Review run screen: "in 76,000 est" is gone. It shows a dash until the provider reports the count, then the actual number.
- Chat bar: the "~76k prompt" badge (the app's own chars/4 estimate) is gone.
- Chat "room left" notice: kept (it protects against a full chat) but no longer quotes a token figure: "This chat is getting full." / "This chat is full."
- Kept: whole-chat in/out totals and each reply's in/out (actual provider counts), reasoning tokens, usage pages.
- Not touched: the "does not fit this model" error, which still quotes the numbers from that failure.

### 2.4a The review's status line (missed in the first pass)

The Initial Review's progress line still read "Preparing the review (N tokens est of instructions) with the CCM vN (N tokens est)…". It now reads "Preparing the review with the CCM vN…" (`services/readiness.py`). The size estimate is still made — it is what refuses a review that cannot fit the model — it is just not shown. Checked by `security_test.py` §13.

### 2.4 Word export

The Word export uses the same repair (rules). A figure that still cannot be drawn is left out and reported as before, but the warning no longer carries the parser's error text.

### 2.6 Security hardening (full detail in `ParaIQ-Security-v0.7.22.md`)

- **Closed an unauthenticated file-read hole**: anyone on the office network could download any file on the host PC — `settings.json` (keys), `control.db` (accounts and sessions), client documents. Two independent locks now, each tested alone.
- **Sign-in**: 5 wrong passwords pause that user ID on that PC for 15 minutes (never permanent, never firm-wide); PBKDF2 raised to 600,000 rounds with silent re-hash at the next sign-in; new passwords at least 10 characters, not common, not the user ID (existing passwords keep working).
- **Sessions**: stored as hashes (a copy of `control.db` signs nobody in); converted in place at start-up so nobody is signed out; 12-hour idle limit on top of the 14-day maximum; a new session at every sign-in.
- **Roles**: a team admin can no longer reset or disable the owner or another team admin; your own password needs your current one.
- **Uploads and zips**: safe names, programs refused, 500 MB cap; Zip Slip closed; zip-bomb limits.
- **Ids**: every id that becomes a folder name is checked (`..` and friends → 404).
- **Browser**: Content-Security-Policy and security headers; requests from other websites refused (CSRF); unknown internet names refused (DNS rebinding) with **Settings > Network names** for a firm's own name.
- **Prompt injection**: a model reply can no longer load anything from, or send anything to, another website, nor restyle the page; remote pictures become links. Prompts unchanged.
- **Public routes**: `/config` and detailed health need the host PC or a sign-in; `/api/models` needs a sign-in; per-computer limits on reset requests, activation and error reports; activation over https only.
- **Speed**: every request within measurement noise of before; sign-in about 55 ms slower here (0.2–0.4 s on an office PC), once.

### 2.7 Second review: every route, every library (full detail in the security document, round 2)

- **A test now attacks all 109 routes automatically** (`backend/tests/route_abuse_test.py`, 5,506 hostile requests a run). It found 79 crashes. The worst: **one request could permanently break a client record** (an impossible status was saved, and every screen reading that client then failed). All are fixed, and the suite runs in preflight, so a new route is covered the day it is added.
- **Libraries upgraded** (fastapi/starlette, python-multipart, pypdf, Pillow, cryptography, python-dotenv, and the screen libraries). The pins had 59 published Python advisories and 6 screen-library ones; both audits now report none. **Preflight now runs the audit** (new group `audit`; needs `pip install pip-audit`).
- **Request size checked at the door**: 25 MB for ordinary requests, 2 GB for signed-in uploads, 64 KB for an upload without a sign-in. A malformed field gets a sentence ("The user ID is too long (at most 256 characters).") instead of "422", and the value sent is never echoed back.
- **Usage was occasionally reported twice** at shutdown. Now there is one send at a time.
- **Length limits** on names (200 characters), phone numbers and emails.
- Two tests that sometimes failed for reasons unrelated to security were made reliable (telemetry and removal).
- **Found on the first Windows run:** a made-up team name was refused in only two of five places (one shared rule now), and saving a CCM or adding a case for something that does not exist built folders for it (both now answer "not found"). The abuse test also checks the disk now. Two Windows-only test problems were fixed (security_test, telemetry_durability_test). Files: `services/auth.py`, `routers/api.py`, `backup.py`, `chat.py`, `extraction.py`, `readiness.py`.

- **Second Windows run (round 4):** the only failing suite was `route_abuse_test`: `DELETE /api/backups/{id}` with an id containing `"` answered 500 on Windows (Windows cannot hold that character in a file name; Linux can, so it answered 404 there). Fixed at the source: `safe_segment` (`core/security.py`) now also refuses `" < > | ? *`, a trailing dot and Windows device names, so every route inherits it. New `backend/tests/_winnames.py` makes Linux test runs refuse such names the way Windows does; `route_abuse_test.py` uses it and sends each such name (8,779 requests); `security_test.py` pins the rule (153 checks). Mutation-checked: with the fix removed both fail on Linux.

### 2.8 The model's reasoning is no longer shown

- **The server no longer sends reasoning text to the browser at all.** Not to the screen, and not over the network. The browser gets a text-free signal the moment reasoning starts, and at most once a second after.
- **Extraction, initial review, chat and SoA drafts show "Orin is reasoning"** with a moving wave and a timer from the first signal until the answer starts. After 45 seconds with no signal it says "Orin has gone quiet — still waiting on the model".
- **Errors are shown in full, exactly as before.** Token counts, loop detection and the stored results are unchanged. Finished chat replies no longer have a "Reasoning" panel or show the reasoning effort.

## 3. Files

| Where | File | |
|---|---|---|
| frontend | `src/features/rich/figureRepair.js` | new: rules, the same-meaning test, finding and replacing a figure in text |
| frontend | `src/features/rich/figure.js` | rules run when the parser rejects; `verifyModelRepair` |
| frontend | `src/features/rich/RichMessage.jsx` | quiet repair-in-place flow; no error look |
| frontend | `src/features/chat/Chat.jsx` | swaps repaired text into the open chat; token badge removed |
| frontend | `src/features/cases/review/Review.jsx` | estimate removed from the run footer |
| frontend | `src/features/rich/docxExport.js`, `src/api/client.js` | warning wording; two API calls |
| frontend | `package.json`, `package-lock.json` | `jsdom` 26 added as a **dev** dependency (lets the tests run Mermaid's real parser in Node) |
| backend | `app/services/figure_repair.py` | new: find/replace a figure, the model prompt, reading its answer |
| backend | `app/routers/chat.py` | `POST /sessions/{id}/figure/repair`, `POST /sessions/{id}/figure/commit` |
| backend | `app/storage/chat_store.py` | `patch_figure`, `figure_given_up` |
| backend | `app/services/render_lint.py` | docstring only |
| both | `app/version.py`, `installer/paraplanner.iss` | 0.7.21 → 0.7.22 |
| backend | `app/services/readiness.py` | the review status line no longer quotes estimates (§2.4a) |
| backend | `app/core/security.py` | **new** — security rules in one place (§2.6) |
| backend | `app/main.py`, `app/services/auth.py`, `app/routers/auth.py`, `app/storage/paths.py`, `app/storage/db.py`, `app/services/render_layer.py`, `app/routers/extraction.py`, `app/routers/recovery.py`, `app/routers/activation.py`, `app/services/activation.py`, `app/routers/fleet.py`, `app/routers/models.py`, `app/routers/settings.py` | security hardening (§2.6; per-file detail in the security document §6) |
| frontend | `src/features/rich/richText.js`, `src/features/settings/Settings.jsx`, `src/features/admin/Admin.jsx`, `src/features/auth/Login.jsx`, `src/features/auth/MustChange.jsx`, `src/features/auth/Forgot.jsx` (and `src/api/client.js`) | security hardening (§2.6) |
| tests | `backend/tests/security_test.py`, `frontend/src/features/rich/sanitize.test.mjs` | **new** — 128 and 32 checks |
| tests | `backend/tests/upgrade_test.py`, `backend/tests/recovery_test.py` | old sessions survive the upgrade; own-password route refused |
| docs | `docs/ParaIQ-Security-v0.7.22.md` | **new** — the security audit and every protection applied |
| backend | `app/services/reasoning_signal.py` (**new**), `app/services/extraction.py`, `app/services/readiness.py`, `app/routers/chat.py` | reasoning signal instead of text (§2.8) |
| backend | `app/storage/repositories.py`, `app/models/domain.py`, `app/routers/api.py`, `app/routers/backup.py`, `app/services/telemetry.py`, `requirements.txt` | second review fixes and library upgrades (§2.7) |
| frontend | `src/components/ReasoningPulse.jsx` and `reasoningPulse.css` (**new**), `src/features/cases/Extraction.jsx`, `src/features/cases/review/Review.jsx`, `src/features/chat/Chat.jsx`, `package-lock.json` | "Orin is reasoning"; upgraded screen libraries |
| tests | `backend/tests/route_abuse_test.py`, `backend/tests/reasoning_signal_test.py` (**new**); `backend/tests/removal_test.py` | every route attacked; reasoning never sent; stable exit |
| build | `preflight.py`, `installer/dependency_audit.py` (**new**), `installer/build.py`, `installer/protect_test.py` | library audit in preflight; route count from the API description |

The repair endpoint only repairs a figure that is really in that chat (it is not a general way to call the model), sends the model nothing but the one figure and the parser's complaint, and answers "no candidate" — never an error status — when the model is unavailable, unassigned, fails or declines.

## 4. Tests

- `frontend/src/features/rich/figureRepair.test.mjs` — **79 checks, against the real Mermaid 12 parser.** The estate `flowgraph TD` diagram; 16 kinds of slip (alone and combined) each repaired to a diagram that parses and says the same thing; cases that must **not** be repaired (unclosed bracket, unclosed subgraph, prose, empty); 13 model answers, each accepted or refused correctly (a faithful fix accepted; a reworded label, a dropped, added or reversed link, a changed direction, an added node, a lost title refused); charts (including text inside strings never touched, no value invented, a changed or swapped number refused); finding and replacing a figure (CRLF, tilde and four-backtick fences, the same text in a `js` block untouched, an identical figure twice); and 250 randomised breakages (none repaired into a different diagram; 244 put right, 6 left alone). Checked that it can fail: with the same-meaning test switched off, 13 checks fail.
- `backend/tests/figure_repair_test.py` — **61 checks**: the replacement touches only the figure fence; the model is sent only the figure; a model that errors, declines or is unassigned is "no candidate"; three tries then stop; a given-up figure is not asked about again; counts and ids only; the chat does not move; token totals unchanged.
- `frontend/src/features/noEstimates.test.mjs` — **7 checks** that no estimate is shown and actual totals still are.
- Real-browser run (Chromium, real Mermaid 12, the real `RichMessage` with a stubbed server): a rule-repairable diagram and chart drew and were stored in place; a diagram the model fixed drew in the same message with the surrounding text intact; a model that rewrote a label twice drew nothing and was recorded as given up; a hopeless diagram and chart drew nothing; no error text anywhere, no page errors. A three-slip diagram (`flowgraph`, `->`, labels with brackets, colons and `end`) rendered correctly.
- `backend/tests/security_test.py` — **128 checks** (new): every attack in the security document, and that everyday use still works. `frontend/src/features/rich/sanitize.test.mjs` — **32 checks** (new). Both mutation-checked.
- `backend/tests/route_abuse_test.py` (11 checks over 5,506 requests) and `backend/tests/reasoning_signal_test.py` (20 checks) — **new**; `security_test.py` grew to 140 checks.
- Full preflight on **Python 3.12 (as bundled) with the upgraded libraries**: **81 of 81 suites pass (3,116 checks)**, including the library audit. Run `python preflight.py` on the PC to confirm.

## 5. Not done, and things to know

- **Direction when there is no header at all.** If the model wrote a flowchart with no `flowchart …` line, there is no stated direction anywhere, so Mermaid's default (top-down) is used. That is the only place a rule supplies something the text did not say. If top-down is not wanted there, say so and it can be refused instead.
- **A figure that needs a word changed is not fixed.** For example a node named `end` (reserved by Mermaid) as a node id, or an unclosed `subgraph`: the repair would have to change what the diagram says, so it is not drawn. This is the intended trade.
- A repaired figure that parses is not guaranteed to be *laid out* as well as the model hoped, only to say exactly what it wrote.
- The model-repair path was tested with a stubbed model, not a live one. Its first live run should be watched: open **Usage** and look for `figure.repair` events, or check a chat's stored message for `figure_model_repaired` / `figure_dropped` in `render_issues`.
- The earlier Novita mid-stream recovery work (clear interruption message, keeping a partial result, retry without that provider, the 64,000-token review ceiling) is **not** in this build.

## 6. Order of work

Copy the files over `C:\paraplanner-demo`. Then:
1. `python -m pip install -r backend\requirements.txt` (the libraries changed).
2. `python -m pip install pip-audit` (once, for the audit group).
3. In `frontend`: `npm install`.
4. `cd ..; python preflight.py`.
5. The usual build. After installing, run the checks in `ParaIQ-Security-v0.7.22.md` §10. **Promote to live soon:** the file-read hole is in the live build and every client build too.
