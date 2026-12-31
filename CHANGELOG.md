# ParaIQ changelog

One file, newest first. Each section is the former `docs/ParaIQ-Changelog-v<version>.md`, word for word.

---

# 9.3.0: one query list, one number per question, 2026-12-30

A new installer is needed. Not yet run on a model.

## Queries come from the models and people only

- The app's own age and date of birth check and its "Figures more than a year old" check are removed. Unanswered ones saved by an earlier build are no longer shown or counted.
- The initial review kit is told to check this itself.

## One query list for each case

- Each question has one number, with a, b and c where it has parts, the same on the initial review, draft, compliance review, strategy check, chat and Word files.
- One count everywhere: "X matters, Y questions". The "carried from the initial review" block on the draft page is gone.
- Each screen's Word file holds only that screen's questions. An answer given in any place settles the question everywhere.
- What you have acknowledged on the client picture is not asked about again. It is listed as set aside and can be brought back.
- Approving a fresh reading starts a new round: earlier reviews, answers and set-aside matters are kept for reference and not used in new work.
- Word files made before this build, or before the latest fresh reading, are no longer accepted on import.
- "Reopen" on an answered review question clears its answer. A minor compliance finding is listed as a quick check.
- Chats from before a fresh reading start unticked. Typed instructions and the strategy plan are kept.
- A compliance review says when the draft has changed since it was made.

## Figures the app works out, and money that adds up

A salary sacrifice and a fee comparison now come to the draft as a table, without and with, or now and proposed. Every strategy takes its standard wording.

- A draft now starts with one short call that lists the sums it needs. The app does them from the dated rules in the kit and keeps the working under "Figures worked out".
- Sums: income tax, salary sacrifice and deducted contributions, concessional cap room, after-tax limit with bring-forward, fee comparison. No long-term projections.
- The app checks that no pot of money is used for more than it holds, and that table totals add up.
- Where the knowledge base holds approved standard wording, the app puts it into the draft word for word.

## The question first, plain words, and accept, change or reject

- Initial review, draft and compliance: each query shows its question first, to put to the adviser, answered with a press or a line. What was found and why sits under "Full detail".
- Everything Orin says, other than SoA and RoA text, follows one plain-language standard. Around 20 to 35 words is a guide, not a limit.
- A compliance suggestion can be accepted, changed or rejected. The choice is kept with the review.
- The Word query files carry tick boxes, and the initial review file reads the ticks back.
- Records made before this show as they did.
- Not yet run on a model: the new questions come from the kits that go with this.

## One press for answers and comments, editing the draft, optional strategies

- A draft can be edited where it stands: words, bold and italics. Selecting words adds a comment on them, and a box takes instructions for the whole document. None of this costs an AI call.
- One button sends the answers, comments, instructions and the document as it now stands in a single call, and can be undone. It changes only the passages concerned.
- Nothing runs by itself after a draft or a compliance review. Ready wording comes with the draft; otherwise it is made when asked for.
- Strategies can be looked at, and added, on the initial review page. Leaving it alone changes nothing. A strategy that was suggested and not taken no longer affects the draft.
- Every AI call, with or without a file, now uses only zero data retention endpoints and refuses data collection. Endpoints that hold prompts for safety checks are left out. A model with none is refused and nothing is sent.
- Not yet run on a model: the kit's ready wording, strategy rules and strategy check.

---

# 9.2.0: SoA and RoA section, comments on the document, compliance review

- A new SoA and RoA section writes drafts from a client and case, with the case chats and optional instructions. Drafting no longer happens in chat.
- An optional strategy flow, and an optional assessment of the strategies against each goal.
- The drafting notes open as a short table, and each matter is a comment on the words it concerns. Open matters can be saved as a Word file of queries for the adviser.
- Answers and fixes rewrite only the passages they touch, shown before they are applied, with undo.
- The initial review shows its queries as comments on the client file.
- Compliance review is added: mandatory, good to have and best practice, as comments on the advice.
- The control service now serves the two compliance kits and three compliance model tasks. Deploy the Worker and run `publish_kits.py --compliance`.
- Not yet run on a real model or on Windows.

---

# 9.1.0: Record of Advice

- A chat on a case can draft a Statement of Advice or a Record of Advice.
- Earlier advice documents are added per case and kept apart from the case documents.
- The adviser confirmation is recorded as unchanged, changed or not yet confirmed.
- The RoA kit comes from the knowledge base (`kits/roa`). Copy the kits into `backend/app/res_local/` before building. `res_local/roa` is ignored by git.
- Nothing has been run against a real model yet.

---

# Next

Stage 1 of the compliance review. No app behaviour changed and nothing is published.

- `kit-service/compliance_kits.py`: reads the two compliance kits from the knowledge base folder. No kit text is stored in this repository.
- `version_check.py`: compares those copies with the master, file by file (`--master`).
- `kit-service/publish_kits.py --compliance --dry-run`: assembles and reports them. Uploading is refused until the service takes them.
- `kit-service/compliance_kits_test.py`: new.

---

# ParaIQ 9.0.2, 2026-12-22

The app carries the knowledge base's number. No app behaviour changed.

- `backend/app/version.py`, `installer/paraplanner.iss`: 9.0.0 to 9.0.2.
- The 9.0.2 kits are not committed to this public repository. `installer/version_sync_test.py` passes only where `res_local` holds them.

---

# ParaIQ 9.0.0, 2026-12-22

One version number for the app, knowledge base and shipment kits. No rule, kit wording or app behaviour changed, apart from the number shown.

- `backend/app/version.py`, `installer/paraplanner.iss`: 0.7.22 to 9.0.0.
- `backend/app/res_local/`: the knowledge base's 9.0.0 kits (title lines and manifests only).
- `version_check.py` and `installer/version_sync_test.py`: new drift check.
- `kit-service/publish_kits.py`: each published kit now carries the set version.

---

<!-- ParaIQ-Changelog-v0.7.22.md -->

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

---

<!-- ParaIQ-Changelog-v0.7.21.md -->

# ParaIQ — Changelog, build 0.7.21

Read with `ParaIQ-Global-Context.md`. Previous build: `ParaIQ-Changelog-v0.7.20.md`. State on 2026-10-22: the demo repo and the live repo (`C:\paraplanner-platform`, promoted from the demo that day) both hold 0.7.20 before this build; clients are still on 0.7.13.

**Status:** installer text and tests changed and tested in the sandbox (installer suites: `iss_test.py` 77 checks, `channel_iss_test.py` 36, `version_test.py` 7). **Not compiled with Inno Setup and not run on Windows**: the sandbox has no Inno Setup, so the new `[Code]` section was checked by structure (begin/end balance, every routine defined before it is used) and by the tests below, not by a compile. The first real compile is the owner's.

## 1. What was asked

On the first test install of 0.7.20 on the owner's own PC (an earlier build installed from a setup file into `C:\ParaIQ`), the old `C:\ParaIQ` folder was left behind in full: 5,674 files, its uninstaller included, nothing in it touched. The owner asked for the clean-up of an older install to be made solid, because clients may have installed anywhere and the alternative is telling every client to uninstall by hand first. The owner also asked for the licence page's heading to read only "Copyright Notice".

## 2. What was wrong

The installer finds the old folder by reading its own entry in the Windows uninstall list (the `InstallLocation` Windows recorded). It built that entry's name from `SetupSetting("AppId")`. The AppId line in the script has to be written with a doubled opening brace (`{{GUID}`) for Inno to store a single one, and `SetupSetting` returns the line as written, doubled brace included. Windows stores the key with one brace. The lookup therefore matched nothing, the installer concluded "no earlier install", and the whole migration quietly did not happen. It was in 0.7.19 and 0.7.20 and no test could see it: the test only checked that the words were in the script. It was not run.

Two further weaknesses made it worse: the migration was a single attempt that relied on the old uninstaller alone, and it wrote nothing down, so a failure left no trace and was never retried.

(This is the cause the evidence points to, not one proven by a run: the registry entry from before the new install had already been overwritten when the PC was inspected, and no setup log was kept. The old folder being wholly untouched, uninstaller included, fits "never found" and does not fit "found but failed".)

## 3. What changed

`installer/channel_iss.py` — the generated `channel.iss` gains `AppIdGuid`, the AppId from `channel.json` with ONE opening brace, which is what Windows stores. `installer/paraplanner.iss` looks the old install up with `{#AppIdGuid}_is1`. Live and demo each get their own.

`installer/paraplanner.iss`, `[Code]` — clearing an older folder now does five things, in order:
1. **Finds it** with the corrected key.
2. **Tries the old uninstaller** silently, writes down its exit code, and after a clean exit waits up to 30 seconds in case it handed the work to a copy of itself.
3. **Removes what is left of what ParaIQ shipped, directly and by name**: the folders `assets`, `frontend`, `python`, `updater`, `backend` (kept if it holds a `data` folder of its own), the files `launcher.pyw`, `install_manifest.json` and the old `unins*` files, then the old folder itself only if that leaves it empty. A recursive delete is only ever aimed at one of those named sub-folders, never at the old folder as a whole. A folder shared with other programs keeps their files.
4. **Remembers a failure.** If some of the old copy could not be removed (a locked file, antivirus), the folder goes into `old_install_pending.txt` in the data folder and the next run of the setup tries again before anything else. A non-silent setup tells the person, without naming any folder, to restart and run the setup once more.
5. **Writes a log**, `install_migration_log.txt` in the data folder, of what it found and did, appended on every run, so a support call can read what happened.

Guards: it never acts on a drive root, on a folder that contains the new install or the data folder, on the data folder itself, or on a folder that no longer looks like ParaIQ (needs one of `python`, `backend`, `launcher.pyw`, or an `unins*.exe`). The pending list is read at the start of setup and acted on only after the person has gone past the last wizard page, so cancelling removes nothing. Any error in the clean-up is caught and logged and never stops the new install from going ahead. The data folder is not touched by any of it.

The licence page's heading is now `Copyright Notice` and the line under it is empty. The long warning that 0.7.19 put into both lines is gone from the heading; the notice and terms below still carry it and the person must still accept. "Please read the following License Agreement…" and the accept / do not accept choice are unchanged (a silent install depends on them).

`backend/app/version.py` and `installer/paraplanner.iss`: 0.7.21.

## 4. Tests

- `installer/iss_test.py` 62 → 77: the lookup uses `AppIdGuid` and never `SetupSetting`; direct removal runs after the uninstaller whether or not it did anything; the old folder is removed with `RemoveDir` (empty only) and never with a recursive delete; a recursive delete targets only a named sub-folder; the data folder is never a target; the guards above are present; the retry runs before the migration; the list is read but nothing removed in `InitializeSetup`; the log is written after the files are in place; a clean-up error cannot stop the install; the heading reads exactly `Copyright Notice` and nothing else is in `[Messages]`.
- `installer/channel_iss_test.py` 32 → 36: for live and for demo, the lookup GUID equals what Inno stores from the AppId line, and a lookup built from the raw line would not. This is the check that would have caught the fault.
- Not covered by any test: the Pascal itself (no compile). See Status.

## 5. Not done, and the one thing to do on this PC

- The owner's PC still has the old `C:\ParaIQ` folder. Do not run `C:\ParaIQ\unins000.exe` there now: it shares the AppId with the new install and would remove the new install's registry entry and shortcuts. Delete the folder by hand after looking inside it: the new install has overwritten the registry entry that pointed to it, so no setup can find it any more. Only a PC that still has the older install registered (any client on 0.7.13) is cleaned by the setup.
- A registry scan as a second way of finding an older install (in case an AppId ever changed between builds) was not added; the AppId has been fixed since the first build.
- The licence page keeps "Please read the following License Agreement…" under the heading. If that line should go too, it is `LicenseLabel3` and a silent install should be re-tested after removing it.

## 6. Order of work

Rebuild: `cd installer; python build.py`, then compile with Inno Setup (a compile error in `[Code]` shows up here first; send it). Test on a PC that has an older build in a custom folder: run the setup, then read `C:\ProgramData\Paraplanner\data\install_migration_log.txt`, check the old folder is gone and the new one works, and that chats, cases and the licence survive. Then promote to live with `sync_apps.py promote --apply`.

---

<!-- ParaIQ-Changelog-v0.7.20.md -->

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

---

<!-- ParaIQ-Changelog-v0.7.19.md -->

# ParaIQ — Changelog, build 0.7.19

Read with `ParaIQ-Global-Context.md`. Previous build in the demo repo: `ParaIQ-Changelog-v0.7.18.md`. Live repo and clients: 0.7.13.

**Status:** built and tested in the sandbox only (73 suites, 2,844 checks pass, including the admin panel). **Not yet installed on the owner's own PC, not promoted to live, not shipped to any client** — by the owner's own instruction, this round of work stays in the demo repo and the admin panel until it has been checked by hand, same as 0.7.14–0.7.18 were. Nothing here changes the live app or any client install.

**Order of work when this goes out (demo first, same as every other build):** (1) deploy the Worker (`kit-service/worker.js`, build `2026-10-20.4`) to the **demo** Worker — it adds the `removals` table and the new `/admin/removal*` and `/v1/removal*` endpoints, and nothing in this build needs it deployed to live yet; (2) install the new admin panel and open Settings once, which generates its Ed25519 signing key the first time it is needed; (3) build and install the new demo setup. The remote-removal feature stays harmless (and invisible) on any install whose `channel.json` has a blank `removal_pubkey` — see section 3.

## 1. What was asked

Give the live app the same source-protection measures the demo build already has (a fixed install folder, the path never shown, compiled `.pyc` files, no comments of any kind surviving into the installed source); work out how an existing client, who chose their own install folder on an older build, can move to the new fixed folder without a forced uninstall and without risking data or the licence; explain the admin panel's PCs tab and the app's "Check now" button; show every timestamp in Indian Standard Time, in the admin panel and in the ParaIQ app, everywhere it was not already; fix the misaligned PCs details table; stop a run the person deliberately stopped from showing as a failure; add a stronger copyright/anti-tampering warning to the installer's licence-page heading, citing Indian copyright and licensing law and saying a breach can mean both losing the licence and the app being removed; bring back a remote self-delete, for privacy, triggered from the admin panel; add jump-to-top / jump-to-bottom buttons to the chat. Build it all in the demo repo and the admin panel first; live stays on hold until the owner says otherwise.

## 2. Installer: fixed folder, hidden path, and migrating an older install

`installer/paraplanner.iss`:
- `DisableDirPage=yes` and `UsePreviousAppDir=no` — no page ever asks where to put ParaIQ, and (this is the part that matters) a silent install can no longer be defaulted back to an OLD custom folder just because the AppId matches one. `DisableReadyPage=yes` removes the one remaining screen that printed the destination path. The install folder is never shown anywhere now, by the owner's own instruction.
- **Migrating a pre-0.7.19 install.** New `[Code]` functions `GetOldInstallLocation` (reads this AppId's own Windows uninstall-registry entry for where it was installed last), `FindOldUninstaller` (finds that folder's own `unins*.exe` by pattern) and `MigrateOldInstall` (if the two folders differ, stops the copy running there and runs ITS OWN uninstaller, fully silently) — called from `PrepareToInstall`, i.e. only once the person has already committed to installing, never from `InitializeSetup`, so cancelling the new setup can never leave a firm with neither copy. The uninstaller that runs is the exact one that already shipped with that install; nothing new was written to do the deleting. The data folder is untouched either way — it was never part of what an uninstaller removes (see `CurUninstallStepChanged`, unchanged) — so this is Option B from the owner's own question: no data loss, no licence loss (the licence and the machine's approval are keyed to the PC's hardware fingerprint, in `services/fingerprint.py`, never to the install path).
- **The copyright warning on the licence page's own heading.** A new `[Messages]` section overrides `WizardLicense` (the page's bold title) and `LicenseLabel` (the line under it) with wording that names tampering, reproduction, copying, reverse engineering, decompiling and disassembling as strictly prohibited under the Copyright Act, 1957 and the licence agreement, and says a breach can mean both losing the licence and the app being removed from the computer. This sits above the full notice and terms, which were already there (`build\license.txt`, generated from `legal_text.py`). `backend/app/legal_text.py`'s shared `NOTICE_BODY` — the one text every other screen and the installer already draw from — now also names app removal as a possible consequence, not only losing the licence, since that is now genuinely a thing the software can do (section 3).
- `installer/iss_test.py` gained 16 checks for all of the above (62 total, up from 46); `installer/version_test.py` and `backend/tests/policy_text_test.py` both still pass unchanged.
- **What was NOT needed:** `.pyc` compilation and comment-stripping. The demo build already does both (`installer/protect.py`, since before 0.7.18) and the live repo is missing `protect.py` and `leak_scan.py` entirely — that gap closes automatically the day this is promoted to live with `sync_apps.py promote`, because the whole `installer/` folder travels. There was no separate "add protection" step to do here.

## 3. Remote removal, brought back narrower

0.7.18 deleted the old update service — a separate program installed with ParaIQ, running as the Windows SYSTEM account, that could install updates, repairs and removals on its own four-hourly schedule. The owner asked for the removal half of that back, for privacy (an install that should no longer exist, deleted from the admin panel, instantly). This is a new, smaller, differently-built feature, not the old one restarted:

- **Three parties, two of which never need to trust each other.** The admin panel is the only place that holds a private key (Ed25519, generated once into `signing_ed25519.pem`, never transmitted — `paraiq-admin/backend/app/store.py`). The Worker only stores and relays a signed order; it never checks the signature and could not forge one. The already-running ParaIQ app is the only place that verifies it, against a public key pasted into that install's own `channel.json` (`removal_pubkey`, 64 hex characters) — blank, the feature is off and the poll is a no-op.
- **It can do exactly one thing.** A verified order can only tell the app to run its OWN already-installed uninstaller (the same silent `/VERYSILENT` call used for migration in section 2). It cannot push a file, a patch or a command — the main difference from the deleted service, and the reason this is safe to bring back at all.
- **Checked every two minutes**, from inside the app's existing startup hook (`removal.start()`, `backend/app/main.py`), not a separate privileged service. Checked: the signature, the fingerprint and install id, the channel (live can never be removed by a demo-signed order or the reverse), and an expiry with 24 hours' slack either side for a wrong PC clock. A newer pending order for the same PC supersedes an older one; the Worker's new `removals` table keeps one row per order and the admin panel can cancel a pending one before the PC ever sees it.
- **The data folder is never touched**, and the PC is left a plain-text note (`removal_notice.txt`, beside the data) saying what happened and why — the same "nothing is thrown away quietly" principle as every uninstall before it.
- **Admin panel:** a "Send removal order" box on each PC card in the PCs tab, with a confirm step that requires retyping that PC's own hostname and a choice of expiry (up to 8 days — the Worker refuses anything longer); a "Recent removal orders" list with a Cancel button on anything still pending; a "Remote removal" card on Settings showing the panel's own public key (to paste into a channel's `channel.json`) with a Copy button.
- **Worker (`worker.js`, build bumped `2026-10-20.3` → `2026-10-20.4`):** new `removals` table (self-healing schema, also added to `schema-full.sql` and `schema-console-clean.sql`); `POST /admin/removal`, `GET /admin/removals`, `POST /admin/removal/cancel` for the panel; `POST /v1/removal` (the PC asks if one is waiting) and `POST /v1/removal/done` (the PC confirms) for the app — both exempt from the usual "licence not valid" gate, since a PC being told to remove itself is exactly the case where the licence may already be gone.
- `backend/tests/removal_test.py` (43 checks, real Ed25519 keys, no stand-in crypto), `kit-service/removal_test.mjs` (46 checks against a fake D1/KV, the same harness `pcs_test.mjs` uses), and 11 new checks in the admin panel's `admin_test.py` cover the whole path end to end.
- **Before this is used on a real client: read `docs/ParaIQ-Remote-Removal-Clause-DRAFT.md`.** It was written against the OLD, deleted mechanism and now carries a note at the top explaining exactly how this one differs. The clause still needs a lawyer, and the panel does not yet ask for or record which signed agreement authorises a given removal (the draft's own question 7).

## 4. Admin panel: Indian Standard Time, a real table, cancelled ≠ failed

- **Every timestamp in the panel is now Indian Standard Time**, whatever zone the PC running the panel is set to, not "whatever this computer's clock says" — because the panel is read by the owner to answer questions about a client's PC, and the two clocks disagreeing was the original complaint. One formatter (`TZ_IST`, `Intl.DateTimeFormat` with `timeZone:"Asia/Kolkata"`) feeds every place a time is drawn; a relative "3 min ago" / "2 days ago" reading sits next to it with the absolute IST stamp in its tooltip.
- **The duration bug ("1m 60s") is fixed** — a duration that rounds up to a whole extra minute at the seconds boundary now carries the minute, not the leftover seconds.
- **The PCs page's details section is now a real `<table>`** with borders, replacing the div-grid layout that drifted out of alignment on longer values.
- **A run the adviser stopped on purpose no longer counts or displays as a failure**, at both the level that matters: the Worker's own SQL aggregates (24-hour failed count, last failure, last app problem all now exclude `error = 'cancelled'`) for every historical row, not only new ones, and the PC card's own "last run" line, which now says "stopped" rather than a red "FAILED" for exactly the same case.

## 5. The ParaIQ app itself: the same Indian Standard Time fix, the same cancelled-is-not-failed fix, and two chat buttons

The owner's instruction was IST "everywhere — admin and ParaIQ apps", not only the diagnostic tool, so the same two classes of fix were made in the app's own frontend, which had NOT yet been touched:

- **`frontend/src/lib/datetime.js`**, the one module every screen already drew its dates and times from, used to show "the browser's own clock" on purpose (so nobody had to convert a time in their head) — now shows Indian Standard Time instead, because a firm's PC with its clock set wrong showed every chat message, run and backup at the wrong hour with nothing to say so. Every existing function (`timeOf`, `dateOf`, `stamp`, `dayLabel`, `whenShort`, `groupByDay`, including which calendar day something falls on for "Today"/"Yesterday" grouping) now reads Indian Standard Time specifically, not this device's zone. Two new call sites that had their own separate, un-shared formatting were brought onto the same module and fixed the same way: the topbar's greeting, Orin's mood and the "Wednesday, 21 October 2026" date (`AppLayout.jsx`, which used to say, in its own tooltip, "Your computer's date and time" — now says "Indian Standard Time", honestly), and the Backups list's own timestamp (`Backups.jsx`, which also gained two new shared helpers, `timeOfSec`/`stampWithSeconds`, since backups need the seconds to tell two close-together copies apart). A new 25-check suite, `frontend/src/lib/datetime.test.mjs`, is built specifically so a regression back to the local/host clock fails even on a sandbox whose own zone happens to already be IST (every assertion is hand-computed against instants chosen so their UTC day and their IST day disagree).
- **A run the paraplanner stopped themselves no longer shows as "Failed".** The backend has always correctly recorded a cancelled extraction with `ok: false, error: "cancelled"` on purpose — the tokens were spent either way, so hiding it from usage would understate the bill (`services/cancel.py`'s own long-standing design) — but two screens that read that record had never been taught to tell "stopped on purpose" apart from a real failure: the case's extraction result card and its run history list (`Extraction.jsx`, `RunHistory.jsx`) now both show a neutral "Stopped" badge instead of an amber "Failed" one, and no longer print the bare word "cancelled" as if it were a model error. (The live streaming view, and the review screen, already got this right when they were built — this closes the one gap, in the persisted/historical view.)
- **Two buttons in the chat area, to jump to the top or the bottom of the conversation**, shown once a chat has any messages, floating over the thread above the composer (`Chat.jsx`, `chat.css`). Jumping to the top also turns off auto-follow, the same way scrolling up by hand already did, so a reply streaming in does not immediately drag the view back down while reading an earlier message.

## 6. Tests

`python preflight.py --admin <panel>`: **73 suites, 2,844 checks, all passing** (up from 70 suites / 2,690 checks at 0.7.18): `installer/iss_test.py` grew from 46 to 62 checks; `backend/tests/removal_test.py` (43), `kit-service/removal_test.mjs` (46) and `frontend/src/lib/datetime.test.mjs` (25) are new; `paraiq-admin/backend/admin_test.py` grew by 11 checks for the removal flow; `kit-service/pcs_test.mjs` (71) and every other existing suite still pass unchanged.

## 7. Not done, and not proven

- **Not promoted to live.** Nothing here reaches a client until the owner has tried it in the demo app and says to promote. `removal_pubkey` is a brand-new `channel.json` field; `sync_apps.py promote` never touches `channel.json` (by design, see the global context doc), so it must be added to the LIVE repo's own `backend/channel.json` by hand when the time comes, left blank until the owner is ready to turn the feature on for live.
- **Not proven on Windows.** Everything in sections 2 and 3 that touches the installer (the registry read, finding and running an old `unins*.exe`, the hidden folder pages) is Pascal script logic that was reasoned through and checked against `iss_test.py`'s text assertions, exactly as every earlier `.iss` change in this project has been — it has not been run through an actual Inno Setup compile and a real upgrade-in-place on a Windows PC. The rehearsal this needs is the same shape as the one `ParaIQ-Changelog-v0.7.18.md` section 9 already asked for and has not yet been run: install an old build to a custom folder, then install 0.7.19 over it, and confirm the old folder is gone and the new one is the fixed location, with chats, cases and the licence all intact.
- **The remote-removal legal clause is still only a draft**, and now needs re-reading against the actual, narrower feature (section 3) before it goes anywhere near a lawyer or a client agreement.
- Everything else from the TEMPORARY SECTION and section 16 of the global context doc (the one client's reported differences, the lawyer's read of the terms, the Worker build-marker deploy) is unchanged and still open.

---

<!-- ParaIQ-Changelog-v0.7.18.md -->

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

---

<!-- ParaIQ-Changelog-v0.7.17-open-items.md -->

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

---

<!-- ParaIQ-Changelog-v0.7.17.md -->

# ParaIQ — Changelog, build 0.7.17

Read with `ParaIQ-Global-Context.md`. Previous build: `ParaIQ-Changelog-v0.7.16.md`. (0.7.14 was never shipped and is inside 0.7.15.)

**Status:** built and tested in the demo scratch copy. Not promoted to live; not shipped to any client. **The desktop overlay's Windows window code has never been run on Windows** (see "Not proven"). The 0.7.16 → 0.7.15 update test on the owner's laptop was never reported back; 0.7.17 is meant to be pushed from the admin panel as the next test.

Three things, all asked for by the owner on 2026-10-20: (1) the update service's plain message for a non-administrator window, (2) pets that follow real work, drawn on the desktop, (3) the legal side of remote removal.

## 1. The update service no longer crashes in an ordinary window

**What was wrong.** The update service's work folder is locked on purpose: only the Windows SYSTEM account and administrators may write to it, so an ordinary user cannot plant a file there for a program running as SYSTEM to trust. In 0.7.15 an ordinary (not "Run as administrator") PowerShell window ran `updater.py`, which tried to open its own log in that folder, was refused, and printed a Python traceback (`PermissionError ... updater.log`). Even `--status`, which only reads, opened the log first. The scheduled task itself (which runs as SYSTEM) was never affected; only a person at a keyboard ever saw it.

**Now** (`installer/updater/updater.py`, `winops.is_admin()`):
- `--status` and `--selftest` only read and work in any window. `--status` no longer opens a log or creates or locks any folder.
- Anything that writes (a check, `--install-task`, `--remove-task`) first asks "am I an administrator?" and, if not, prints a plain message ("this needs administrator rights ... open PowerShell with Run as administrator ... Nothing was changed ... you do not need to do this for updates to happen"), changes nothing (it does not even create the folder) and exits with 5 (Windows' own "access denied").
- If Windows cannot answer the question, it assumes yes and carries on as before: the check never refuses a service that would have worked. Under `pythonw` (no console) the message is a message box.
- Test: `installer/updater_entry_test.py` (46 checks; it failed before the fix, every check was run against a private copy of the updater).

## 2. Pets: wired to real work, and drawn on the desktop

**The look** is the one the owner chose from the 0.7.16 preview: Orin behind a small monitor, the case name on the screen, a status line (WORKING with moving dots and a timer, DONE with a tick, FAILED, STOPPED), what is running ("EXTRACTION", "CHAT REPLY", "PREPARE", "INITIAL REVIEW"), a sliding bar while working. Long names scroll. Orin's mood follows the state (attentive/curious, excited, confused, sleepy); he bobs, hops when done, shakes when failed; paws tap while working.

**What a pet is.** One pet per running job, for the four kinds of run: Chat reply, Prepare, Extraction, Initial review. It carries "Client — Case" (or "General chat"), what is running and how long. When the job ends the pet stays a while and then goes: done 30 s, stopped 60 s, failed 90 s.

**How it works.**
- `backend/app/services/activity.py`: an in-memory list of runs (start, finish, outcome). Separate from `cancel.py` (which only knows runs the browser named and forgets them at once). Every function swallows its own errors, so a pet can never break a run (tested by making its bookkeeping raise during a real chat reply). Started just before the `try` whose `finally` ends it, so a stream closed before it starts cannot leave a pet "working". Nothing is written to disk; no document text, figures or model output is held.
- The four call sites: `routers/chat.py` (`_run`; `send`/`regenerate` take a `Request`), `routers/extraction.py` (prepare and extract streams), `routers/readiness.py` (review stream). Outcome: `done` / `failed` / `stopped` (Stop pressed, or the tab was closed). Closing a tab mid-stream ends the pet as stopped, not failed.
- `routers/pets.py` and `services/pets_prefs.py`:
  - `GET /api/pets/state` (signed in): settings, whether the overlay is running, and this PC's pets.
  - `PUT /api/pets/prefs` (signed in, **only from the PC the app is installed on**, else 403): `enabled`, `size` (small 0.6 / medium 0.8 / large 1.0), `hide_names` ("Case 1, Case 2..." for screen sharing). Stored in `pets.json` in the data folder; a missing or damaged file means the defaults (on, medium, names shown).
  - `GET /api/pets/feed` and `POST /api/pets/feed/off` (the overlay only): need the random key `PARAIQ_OVERLAY_TOKEN` (made by the launcher at every start, passed to the overlay privately in its environment, compared in constant time) **and** a loopback connection. No key configured, a wrong key or a request from the office network all get 404.
  - **Only runs started from this PC are shown** (`activity.request_is_local`: loopback or this PC's own addresses). A colleague's run from another PC never appears on this PC's screen.
- `backend/app/overlay/` (a separate program the tray program starts; it can only ask the app "what is running?" over 127.0.0.1):
  - `render.py` draws one frame with Pillow (already in `requirements.txt`; **no new library**), a pure function of (pet, clock), about 7 ms a frame at the medium size, 8 frames a second while working and 2 once an ending has settled. Sprites are Orin's moods rasterised from `frontend/public/orin/*.svg` into `overlay/sprites/*.png`. Fonts: Consolas Bold, then Courier New Bold, then DejaVu, then Pillow's own, so a PC with none still gets a (plainer) pet.
  - `model.py`: which pets, how long they stay, where they sit (bottom-right of the main screen, each new one to the left; a dragged position is remembered per job and case in `overlay-positions.json` under `%LOCALAPPDATA%`; a spot on no screen any more is forgotten).
  - `main.py`: the loop. Polls once a second; ends if the app has gone (60 s of silence, or the parent process died); hides everything when pets are off or a presentation / full-screen program is running (`SHQueryUserNotificationState`); redraws at the right rate; re-asserts "always on top" every 2 s.
  - `winwin.py`: the Windows windows (ctypes). **Layered, topmost, tool windows** (no taskbar button, not in Alt-Tab) updated with per-pixel alpha (`UpdateLayeredWindow`), so only Orin and the monitor are solid and clicks pass through the see-through parts. Click = open that job's screen in the browser; drag = move (kept on a screen, remembered); right-click = Open this case / Hide this pet / Turn pets off; clicking never takes keyboard focus. DPI-aware.
  - `supervisor.py` (run inside the tray program): starts the overlay when pets are on, stops it when off, restarts it if it dies (at most five starts in ten minutes, then it gives up until pets are switched off and on).
  - `run.py`: the script the tray program starts (`pythonw.exe run.py --port N --parent PID`), because the bundled Python does not add the current folder to its search path.
- `installer/launcher.pyw`: makes the key, starts the supervisor (Windows only, wrapped so nothing can stop the app), adds a tray item "Show pets on the desktop" (a tick), stops the overlay on Quit.
- The overlay is `python\pythonw.exe`, so the update service's existing "stop this install's pythonw.exe by full path" and Inno's CloseApplications stop it too.
- Frontend: `/pets` (Settings → Pets → "Pet settings"). A new panel "On your desktop" (`DesktopPets.jsx`): on/off, size, hide names, a status line in words, and the pets running now drawn with the same `Pet` component, updated every 2.5 s. Read-only from another PC. The 0.7.16 preview is kept below it as "Preview with sample cases" (its button is now "Sample pets: shown/hidden"). `petLogic.js` gained `overlayStatus`, `canChangePets`, `petProps`, `SIZE_OPTIONS`.

**Limits to know.** Windows only. A topmost window lives on one virtual desktop: if the person switches Windows virtual desktops (Win+Tab) the pets stay on the one they started on. With several monitors the pet stays where it was put. Pets in a screen-recording or screen-share are visible unless "hide names" is on.

## 3. Remote removal: the clause and a guard

- `docs/ParaIQ-Remote-Removal-Clause-DRAFT.md`: a **draft** clause (update service, what it will not do, when removal is allowed, notice, what removal leaves, consent for staff PCs, licence disabling), what ParaIQ actually does (so the clause matches the software), questions for a lawyer, and what to do once approved. **Not legal advice; not approved by anyone.** The IT Act, 2000 (sections 43 and 66) is the usual risk; the DPDP Act, 2023 is a question for the lawyer.
- Admin panel (`paraiq-admin`): a removal now also needs "My signed agreement with this firm allows ParaIQ to be removed from this PC in this situation" ticked and the agreement and clause named (at least 6 characters, e.g. "Services Agreement 12 Mar 2026, clause 14.3"). Checked **on the server** (`updates.send_order`: `confirm_agreement` must be exactly `True`, `agreement_ref` at least 6 characters after trimming), not only in the page. The reference is written into the signed order's note (`Agreement: <ref> | <reason>`, kept to 120 characters), so it also shows in the PC's own log. Updates and repairs are unaffected. The panel cannot check that the agreement really says so. `admin_test.py` 49 → 210 checks in total (the suite had grown; the removal block now has 11 refusal cases).

## Version 0.7.17

`version.py` and `paraplanner.iss`. No new Python library (`requirements.txt` unchanged, so remote update works: nothing says "needs the full installer"). Worker unchanged (`2026-10-20.1`): no paste needed.

## Tests

`preflight.py`: **72 of 72 suites, 2,976 checks**, in 46 s (the demo copy plus the admin panel). New: `installer/updater_entry_test.py` (46), `backend/tests/pets_test.py` (55: the tracker, settings file, feed and its doors, settings page, a real chat run through the real endpoint: working, done, failed, stopped), `backend/tests/pets_runs_test.py` (14: Prepare, Extraction, Initial review through the real endpoints, names and endings; mutation-checked: with the extraction ending forced to "done" three checks fail), `backend/tests/overlay_test.py` (110: drawing, decisions, the loop with a pretend screen, the overlay talking to the real app over real HTTP, the supervisor, and the Windows layer's logic driven through a stand-in for Windows), frontend `petLogic.test.mjs` 34 → 46, admin additions. Browser: the pets page was driven in a real Chromium against the real app with seeded runs (live pets with names and endings, on/off, size and hide-names saved and reflected in the feed, no console errors).

**Real-file-set rehearsal** (scratch, not in the repo): the build script's own `copy_app`/`write_manifest` on the real tree, a signed release of **2.24 MB** (221 files; Worker limit 24 MB), applied over real HTTP by the real update service to simulated 0.7.16 installs that lack the new files: the overlay program, sprites and pets server files arrived, no new libraries, the firm's data and `python\` untouched, "Update every PC" and Repair both work: 24 of 24.

## Not proven (needs a real Windows PC)

- **That the desktop pets appear at all.** `winwin.py` was written and reviewed, and everything around it is tested, but no window has been drawn on Windows. Likeliest faults: a ctypes signature, the window not staying topmost, the right-click menu not closing, a DPI scale. If the pets do not appear, the app is unaffected; look at `%LOCALAPPDATA%\<log folder>\overlay.log`.
- The tray item and the supervisor's process start on Windows; the update service's `IsUserAnAdmin` answer on a real PC (run `updater.py --now` from an ordinary and from an elevated window); everything listed as unproven for 0.7.15 (scheduled task, stopping and starting the app in the signed-in person's session, the Inno uninstaller, Sophos, a real Inno compile, a real Cloudflare deploy).
- That Consolas Bold is present and looks right at the three sizes; the pets' look was checked against the preview in this sandbox with another monospace font.

## Not changed

Everything else: runs, cases, client data, licences, kits, the Worker.

## Release steps (demo)

1. Move the files (the zip's PowerShell block), `python preflight.py`, `npm run build` in `frontend/` (the screens changed), `$env:PARAIQ_SIGNING_KEY=...; python installer\build.py` (the release folder `installer\build\release-demo-0.7.17` is all that is needed; no Inno compile), admin panel → Updates → Upload release → **Update** on the laptop → watch the next check-in (0 to 4 hours; or `updater.py --now` from an elevated window).
2. After it updates, the app restarts itself in the background: the tray menu has "Show pets on the desktop". Start a chat reply, or Prepare/Extract/Review a case **from this PC**, and a pet should appear bottom-right.
3. Copy the new admin-panel files too (the Remove dialog).

## Addendum: two test-only fixes after the owner's first preflight on Windows

- `installer/updater_entry_test.py`: one check pretended "Windows cannot be asked" by relying on `ctypes.windll` being absent, which is only true on Linux; on Windows the real answer (no, in a normal window) came back and the check failed. The test now installs a fake `ctypes.windll` (error / 0 / 1), so it behaves the same everywhere; 46 checks. Mutation-checked. App code unchanged.
- `backend/tests/telemetry_diag_test.py`: "a settings save triggers a fresh heartbeat" waited a fixed 1.5 s and failed on the owner's laptop when 72 suites ran at once (it passed alone). It now waits up to 15 s for the heartbeat. App code unchanged.

---

<!-- ParaIQ-Changelog-v0.7.16.md -->

# ParaIQ — Changelog, build 0.7.16

Read with `ParaIQ-Global-Context.md`. Previous build: `ParaIQ-Changelog-v0.7.15.md`.

**Status:** built and tested in the demo scratch copy. Not promoted to live; not shipped to any client. **This build exists to prove remote updating:** a PC on 0.7.15 should become 0.7.16 with nobody touching it, and the new screen (below) is the visible proof. Nothing about how a run, a case or a client's data behaves has changed.

## Changes (on top of 0.7.15)

1. **Pets (preview).** A new page, `/pets` (a card in Settings opens it, marked "New in 0.7.16"): Orin at a little screen with a case name on it. Two looks (Orin behind a monitor; Orin wearing the screen), four states (working, done, failed, stopped), each with its own Orin mood (`attentive`/`curious`, `excited`, `confused`, `sleepy`), a timer, a scrolling name for long names, drag anywhere on the stage or move with the arrow keys, play mode with three invented sample cases, pet mode on/off (remembered in the browser), reduced-motion respected. **It is a preview with sample cases: it is not connected to any real run and sends nothing anywhere.** Files: `frontend/src/features/pets/` (`Pet.jsx`, `PetPreview.jsx`, `petLogic.js`, `petLogic.test.mjs` (34), `pet.css`, `pets.css`), one route in `App.jsx`, one card in `Settings.jsx` (and a small tag style in `settings.css`).
2. **Worker `2026-10-20.1`: a PC that has just updated shows its new version at once.** The Updates list showed the version a PC reported when it last checked in, i.e. hours before it updated, so a successful update sat beside the old number. `/v1/update/report` now also sets the PC's version, build and last result when the outcome is `ok` or `ok_not_started` (never for a rollback, refusal or deferral; never creates a row). Found by the rehearsal below. `update_test.mjs` 71 → 86.
3. **Version 0.7.16** (`version.py`, `paraplanner.iss`).

## Not changed

The signed update, repair and removal machinery, the update service, the installer, the telemetry and the admin panel are exactly as in 0.7.15. (Still open and not done: the update service's `--status` needs administrator rights, and a non-elevated manual run fails with a traceback; the automatic SYSTEM task is not affected. A small fix was offered and not yet approved.)

## What the real-file-set rehearsal proved

Scratch script (not in the repo): the build script's own `copy_app` and `write_manifest` stage the real tree, the real packer makes and signs the release, the real Worker code serves it over HTTP, and the real update service applies it over simulated 0.7.15 installs (only the Windows process layer faked).

- The 0.7.16 release is **2.14 MB**, 204 files, no `python\`, and the pet page is inside the shipped screens. The Worker's limit is 24 MB.
- One PC updated: all 204 files equal the release, the old screen bundle removed, the interpreter and the firm's data untouched, the app stopped and started once, the screens' build id changed (so open tabs reload), the other PC untouched.
- "Update every PC": the second PC updated, the already-current one did nothing, both reported `ok`.
- Repair put a deliberately damaged file back.

## Not proven (unchanged)

Everything Windows-specific: the scheduled task, stopping and starting the app in the signed-in person's session, the Inno uninstaller, Sophos, a real Inno compile, a real Cloudflare deploy. Run the 0.7.15 → 0.7.16 update on a real PC and look at the result.

## Not built (and why)

**The real desktop overlay** (pets floating over other programs). A web page cannot draw outside its browser window, so this needs a native window in the tray program. The bundled Python has no GUI toolkit, so it means either new libraries (which can only reach a PC by a full installer, because `python\` is never replaced remotely, and which adds an antivirus risk) or driving a browser window with the Windows API (fragile). It was chosen as the direction; it is deliberately left until the remote update has been seen working. The preview page is what the overlay would show. Wiring real runs to pets also needs a small server change (the running-jobs list has no case name and forgets a run the moment it ends).

## Tests

Frontend `petLogic.test.mjs` 34; Worker `update_test.mjs` 86; `update_e2e_test.py` 28 (unchanged); the page was driven in a real Chromium: both looks, all four states, names that scroll and names that do not, drag, staying inside the stage, arrow keys, pet mode off and remembered after a reload, reduced motion, no console errors, no sideways scroll at 390 px.

## Release steps

Paste `worker.js` into the DEMO Worker (optional for the update itself; without it the Updates list shows the old version until the PC's next check) → `python preflight.py` → `npm run build` in `frontend/` → `$env:PARAIQ_SIGNING_KEY=...; python installer\build.py` (only the release folder `installer\build\release-demo-0.7.16` is needed; no Inno compile) → admin panel → Updates → Upload release → **Update** on one PC → check → **Update every PC** (type ALL).

---

<!-- ParaIQ-Changelog-v0.7.15.md -->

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

---

<!-- ParaIQ-Changelog-v0.7.14.md -->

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

---

<!-- ParaIQ-Changelog-v0.7.13.md -->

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

---

<!-- ParaIQ-Changelog-v0.7.12.md -->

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

---

<!-- ParaIQ-Changelog-v0.7.11.md -->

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

---

<!-- ParaIQ-Changelog-v0.7.9.md -->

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
