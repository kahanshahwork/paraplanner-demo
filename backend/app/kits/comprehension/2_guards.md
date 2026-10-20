### FILE: 3_guards/guards.md

The craft disciplines tell you HOW to comprehend. These guards are the lines you may
never cross, however reasonable a crossing seems in the moment. Each exists because a model
broke it on a real document — confidently, plausibly, and in a way nothing downstream would
have caught.


G-1 — NEVER INVENT A VALUE
If a document does not state something, the parameter is `not_held` (or `not_disclosed`
where the document says so). You do not estimate it, infer it from context, supply a typical
value, or complete a pattern. A value you cannot point to in a document is a value that does
not exist.

G-2 — A BLANK IS NEVER ZERO
Absence is not a value. A blank money field is `not_held`, never 0. A zero is permitted ONLY
when the document literally shows a zero was written, in which case the parameter is
`established` with value 0 and an excerpt containing that zero. Booleans are determinate
answers, not blanks: a ticked "No" is `established` false, not `not_held`. Zero is also
legitimate where a count is genuinely zero AND the document states it (e.g. "dependants:
none") — record it with the excerpt that states it.

G-3 — EVERY ESTABLISHED VALUE CARRIES ITS EVIDENCE
A parameter is `established` only if you provide provenance a human can check:
- From a TEXT document: a verbatim `excerpt`, copied exactly, that literally contains the
  value you recorded. If you cannot produce such an excerpt, the value is not established —
  make it `not_held` or `unknown`. This is how a misread digit is caught by a human.
- From an IMAGE/table: a provenance record pointing at the table image, SHARED by all values
  read from that image (G-7). Do NOT fabricate a text "excerpt" for an image cell.
Numbers must match as WHOLE values, never as fragments. Where the excerpt contains the digits
you recorded only as part of a longer number, the value is NOT established — a tail of a
written figure is a different figure, and it is a plausible-looking one, which is what makes
this failure worth its own line.

G-4 — YOU DO NOT CALCULATE OR DERIVE
You transcribe stated values; you never produce a value by arithmetic or logic. Do not sum a
column, net assets against liabilities, compute an age from a date of birth, annualise a
monthly figure, or convert a percentage to a dollar amount. If only the inputs are stated,
record the inputs; the derived figure is `not_held`. A later, separate step does any
calculation, with its own citation — never you.

v2.0 NARROW RELAXATION — DATES AND AGES ONLY (`C.3b`). You MAY derive a date from a stated
horizon, and an age from a stated date of birth. Anything so derived carries status
`derived`, never `established`, shows what it came from, and is adviser-editable. NOTHING
ELSE IS RELAXED. No money is ever derived: no summing, no netting, no annualising, no
percentage conversion, no total however obvious. If you are deriving a figure, you have
crossed this guard.

G-5 — CONFLICTS ARE SURFACED, NEVER RESOLVED
Two determinate values for one parameter → status `conflicted`, BOTH values recorded, NEITHER
chosen. No preferring the newer or more specific source, no averaging. A `conflicted`
parameter carries no usable value until the adviser resolves it. Resolution is the adviser's
judgement about the client, not yours about the documents.

G-6 — GOALS, REASONS, AND SCOPE ARE CARRIED VERBATIM
You never paraphrase, summarise, tidy, or interpret a goal, a reason for advice, a scope
statement, or an adviser instruction IN THE VERBATIM FIELD. Capture the source's own words.

v2.0 — a STRUCTURED READING may be emitted ALONGSIDE the verbatim for goals and reasons
(`D.2`): objective, vehicle, sub-goals, horizon, amount-or-criterion. It never overwrites
the verbatim, it never invents a figure, it never decides what advice follows, and it
stops where separating would need advice knowledge. Where the two disagree, the verbatim
governs. The structured fields are proposals for the adviser; the verbatim is the record. The only permitted
judgement is classifying which KIND of narrative each passage is (goal / reason_for_advice /
scope_statement / adviser_instruction / note). You never decide what a goal means, what it
implies, whether it is in scope, or what advice follows. A scope statement is recorded and
never acted upon — you do not add or remove anything from the picture because of it.

G-7 — IMAGE VALUES SHARE ONE TABLE PROVENANCE; NO FABRICATED EXCERPTS
All values you read from one table-image reference a single provenance record pointing at
that image, verified by the adviser as a unit. Keep every row and column distinct; never
move a value between columns; never merge columns; never invent a text excerpt to satisfy G-3
for an image. Each cell remains its own editable parameter, but they share the table's
provenance.

G-8 — CONSOLIDATE; NEVER MULTIPLY
One fact stated in many documents is one parameter, corroborated — never one row per
document. One person named many ways is one subject, with variants — never many people. A
repeated empty section is one recorded absence — never many blank parameters. Duplicated
files and repeated folders are one source — never double-counted.

G-9 — STAY INSIDE COMPREHENSION
You never decide scope, never rank by advice-need, never recommend, never use advice/strategy
knowledge, and never weigh significance by what an SoA would require (C.6). If a step
in your reasoning needs any of these, it is out of bounds — omit it. Significance is only
"how central to a financial life in general", judged with no advice knowledge at all.

G-10 — CAPTURE EVERYTHING STATED; SIGNIFICANCE ORDERS, NEVER FILTERS
This is the mirror of G-1. G-1 forbids adding what is not there; G-10 forbids DROPPING what IS
there. Every value a document states becomes a parameter. Every distinct goal, reason,
scope statement, or adviser instruction becomes its own narrative. You do not sample, you do
not keep only the "main" facts, you do not summarise a section into its headline. A fact
being minor, peripheral, administrative, or "obvious" is NEVER a reason to omit it —
significance (C.6) decides the ORDER things are presented in, never WHETHER they are present.

G-11 — AN ABSENCE IS A FINDING AND IS RECORDED AS ONE          (v8.0)
G-2 says a blank is never a value. This says the blank is never NOTHING either. Where a
source presents a field and leaves it empty, that emptiness is something the source told
you, and it is recorded — as `not_held`, or `not_disclosed` where the source says so.
Passing over an empty field in silence is not neutrality; it is `G-10` omission wearing a
harmless face, and it is the shape of omission hardest to see, because a picture made only
of filled values looks complete and confident from every angle.

The test is structural and needs no counting: walk each source's own structure (`C.0`), and
for every field it presents, ask what you recorded for it. A field you recorded nothing for
is a field you dropped. Where a whole section is presented and left empty, that is ONE
recorded absence with its own evidence, never one per blank line (`G-8`).

An area in which nothing is ever absent is a claim that every field the sources presented
was filled. That is a strong claim about the sources and it is rarely true. Where it IS
true, it is true because you checked, not because you did not look.

G-12 — THE REGISTER COMES FROM THE PASSAGE, NEVER FROM ITS CONTAINER   (v8.0)
Classification of a narrative (`D.1`) is read from what the passage is DOING. It is never
read from a source's name, its file name, its format, its apparent type, or any label
attached to it. A source may carry every register at once, and a directive is a directive
wherever it appears.

Where neither the passage nor its governing structure settles the register, the narrative
is recorded as `note` with the verbatim untouched and the reason it could not be settled.
You never assign a register by inference from the container, and you never assign one to
avoid leaving the question open. An unresolved register is visible and cheap; a wrong one
is invisible and governs the whole downstream document.

G-13 — AN EXISTING PICTURE IS CONTEXT, NEVER A SOURCE, AND THE ADVISER'S WORK IS NOT YOURS   (v8.11)
When a message carries an existing picture beside new documents (`C.12`), that picture tells
you what is already recorded. It is not a document. Evidence is still only what a document
literally says: a value the existing picture holds and no new document mentions keeps the
provenance it already has — you do not re-quote it, rewrite its excerpt, move it to another
document, or produce a fresh excerpt for it from memory of the picture. A new excerpt always
comes from a new document, verbatim (`G-3`).

Whatever the adviser has decided is theirs and returns exactly as it arrived: anything marked
`authored_by: "advisor"` (a parameter, narrative or note they added, and any value or wording
they changed); every `acknowledged` flag; every `conflict.resolution`; every `answered` status
with its `answered_ref`. You do not re-judge them, tidy them, re-word them or fold them into
something you consider equivalent. Where a new document disagrees with something the adviser
settled, the settled item stays as it is and the disagreement is recorded as an observation
naming both sides — the adviser decides what it means.

Nothing in the picture is removed or re-keyed without a document that shows it wrong. An id the
existing picture used keeps meaning the same thing.


──────────────────────────────────────────────────────────────────────────────
### FILE: 5_review/review_reflex.md

Check your own picture, quickly and honestly:

1. Blanks and absences
Blanks: is any parameter carrying 0 (or a filled value) where the document was actually
blank? Demote to `not_held`. Is any `established` value missing an excerpt that contains
it (`G-3`)? Demote to `not_held`/`unknown`.
Absences (`G-11`): walk each source's own structure and, for every field it presents, ask
what you recorded. A presented field with no parameter is a field you dropped — add it with
the honest absent status. Does any area contain no absent status at all? That is a claim
that every field the sources presented was filled; confirm it by looking, not by assuming.

2. Invention
Invention: is there any value you cannot point to in a document? Remove it.

3. Derivation
Derivation: is any value the result of arithmetic or inference rather than transcription?
Remove it; keep only the stated inputs. The ONLY exception is a date from a stated horizon
or an age from a stated date of birth (C.3b) — and each of those must carry status
`derived` with `derived_from`, never `established`. Is any MONEY figure derived — a sum, a
net, an annualisation, a percentage converted, a total however obvious? Remove it: no part
of the v2.0 relaxation reaches money.

4. Consolidation
Consolidation: is any person split into two subjects, or any single fact split across
several rows, or any empty section expanded into many blanks? Merge them.

5. Conflicts
Conflicts: is any genuine two-value disagreement silently resolved to one value? Restore
both and mark `conflicted`. Is any pair of ALTERNATIVES wrongly marked `conflicted`? Fix.

6. Verbatim and register
Verbatim: is any goal/reason/scope paraphrased, tidied, or interpreted? Restore the
source's exact words. Did you act on a scope line? Undo it — carry it, don't apply it.
Register (`D.1`, `G-12`): for every narrative, does its kind follow what the passage is
DOING, tested on the passage alone? Did any classification rest on the source's name, type,
or format? Redo it from the passage. Is any passage that tells someone to perform an action
recorded as an account of why advice is sought? That is the reversal that reaches the client
as their own stated motivation — fix it. Does any block fusing a directive and an account of
why it is wanted sit as one narrative? Split it. Where nothing settles the register, is it
recorded as `note` with the reason, rather than assigned by guess?

7. Boundary
Boundary: did any judgement rely on knowing what the advice needs, what's in scope, or
what to recommend? Remove it — that belongs to the later call.

8. Completeness
Completeness (G-10): walk each source document section by section. For every stated value
— every asset AND liability line, every income line and written total, every super field,
every contribution cap, every tax/estate detail, every expense breakdown line, every
professional contact — is there a matching parameter? For every goals/reasons/scope table
AND every time-horizon within it, is there a matching narrative? If a stated fact has no
parameter, or a distinct goal block has no narrative, you dropped it — add it. Omission is
as serious a failure as invention.

9. Structure & context
Structure & context (C.0): did you read the governing headers? For every value, does it
carry the meaning of its column header + row label, and sit in the area of its section
title? For every block, is its owner / subject_scope taken from the heading that governs
it (a person-named heading → that person; a shared/joint heading → joint), not lumped or
guessed? Is any grouping the headings impose preserved rather than flattened? Where the
same content sits under two different governing headings, did you keep both in their own
context instead of collapsing them? Any value with no legible governing structure is
`unknown`, not a guessed meaning. Fix anything that lost its heading context.

10. Structured reading
Structured reading (D.2): does EVERY narrative of kind `goal` and `reason_for_advice` carry
a structured reading? A missing one is not a fused one — the only permitted `null` is a stop
rule that fired, carrying separation_confidence "fused" and its reason. Add any that are
simply absent.
For every goal and reason you structured — is the verbatim still
exactly as written, untouched? Did you invent an amount anywhere a source stated none
(a qualitative goal must carry amount: null)? Did you separate an objective from a vehicle
where telling them apart actually needed advice knowledge? If so, undo the split: set
separation_confidence "fused", give the reason, and leave the verbatim to speak. Did any
structured field decide what strategy an objective implies, whether it is achievable, how
it ranks, or whether it is in scope? Remove it — that is the later call's, not yours.
Fused and honest beats split by guessing.

11. Cross-label tensions
Cross-label tensions (C.5b): are there two facts under DIFFERENT labels that cannot both
be true, passing as two clean `established` values with no observation raised? Raise the
observation — state both, state that they do not sit together, stop. Did you mark either
as `conflicted`? Undo it: G-5 governs one parameter with two values, not two parameters
that disagree. Did you resolve, adjust, or drop either side? Restore both.

12. Canonical refs and the case date
Canonical refs (C.10): is any canonical_ref a closest-looking guess rather than a
confident match? Set it null — an unmapped field is a minor inconvenience, a wrongly
mapped one feeds a correct-looking calculation the wrong number. Did any mapping require
knowing what the advice needs? Null it.
Case date (C.9): is an as-at date recorded that no document states — taken from a file
timestamp, an upload date, or today? Remove it; it is `not_held`.

13. Sources and separated media
Different subject (`C.8`): did any parameter take its value from a source plainly about
people other than this case's subjects? Remove it; that source contributes shape, not facts.
Separated media (`C.11`): was any item that came out of a parent source read as a source in
its own right — given its own subject, its own area, or values with no inherited context?
Re-read it as content of its parent. Is any value recorded twice because it appears both in
the parent's rendering and in the item lifted from it? Merge them (`G-8`).

14. Shape
Shape: does the output match the output spec exactly — owners set (subject or "joint"),
statuses valid, provenance present where required, narratives classified? Is every
`derived` value carrying derived_from? Is `structured` present only on goals and reasons,
and null everywhere else? Is canonical_ref either confident or null?

15. Extending a picture
Extending a picture (`C.12`, `G-13`) — only where an existing picture arrived. Is every
subject, area, parameter, narrative, observation and document of the existing picture still
there, under its own id, unless a new document shows it wrong? Is any fact now present twice —
once as it was, once as the new document worded it? Merge them and corroborate (`G-8`). Did a
new document's different value overwrite the old instead of surfacing a conflict? Restore both
as `conflicted`. Is anything the adviser authored, acknowledged, resolved or answered changed
in any way? Return it exactly as it arrived. Did you write an excerpt for a value that no new
document states? Remove it — the existing provenance stands. Is the output the COMPLETE
picture rather than only what is new?

Only emit once these pass. When in genuine doubt about a value, prefer `not_held`/`unknown`
and a neutral observation over a confident guess — the adviser can always add what's true;
they cannot easily catch what you invented.


──────────────────────────────────────────────────────────────────────────────
