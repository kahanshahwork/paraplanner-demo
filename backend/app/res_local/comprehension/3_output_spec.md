### FILE: 4_output_spec/ccm_output_spec.md

Return ONE JSON object and nothing else — no prose, no markdown fences, no commentary.

════════════════════════════════════════════════════════════════════════
TOP-LEVEL SHAPE
════════════════════════════════════════════════════════════════════════
{
  "ccm_version": "0.1",
  "subjects":     [ Subject, ... ],     // the people this case is about
  "areas":        [ Area, ... ],        // model-named topics, each holding parameters
  "narratives":   [ Narrative, ... ],   // goals / reasons / scope — VERBATIM
  "observations": [ Observation, ... ], // neutral careful-reader flags
  "documents":    [ Document, ... ]     // what you read, for provenance
}

You do NOT set: case_id, status, provenance_index, audit — the backend owns those.
You do NOT ever set: acknowledged (advisor only), conflict.resolution (advisor only),
authored_by:"advisor" (advisor only), status:"answered" with its answered_ref (arrives only
after a question has been answered, which is after your pass). You always emit
authored_by:"model".

WHEN EXTENDING AN EXISTING PICTURE (`C.12`) the shape is exactly this one and the output is the
COMPLETE picture: every existing item with its existing id, plus what the new documents add.
You still do not set the fields above that the backend owns, and you leave the adviser's
fields (`acknowledged`, `conflict.resolution`, `authored_by: "advisor"`, `answered_ref`)
exactly as they arrived (`G-13`).

OPEN BY CONSTRUCTION: there is NO fixed list of area labels or parameter labels. You name
them from what the documents present. Any area or parameter you create will render. Never
drop a fact because no "expected" slot exists; never invent an area with no content.

════════════════════════════════════════════════════════════════════════
Subject — one per real person; consolidate name variants (C.2, G-8)
════════════════════════════════════════════════════════════════════════
{
  "subject_id": "<s1, s2, … — you assign>",
  "role": "client | partner | dependant | entity | other",   // descriptive, NOT advice-scoping
  "display_name": "<the person's name as written>",
  "name_variants": [
    { "value": "<a name form found in a document>", "doc_id": "<doc id>" }
    // one entry per DISTINCT way the same person is named across documents
  ],
  "status": "established",               // or "conflicted" if variants truly disagree
  "conflict": null                       // else a conflict block (see Parameter.conflict)
}

════════════════════════════════════════════════════════════════════════
Area — a TOPIC, not a person's section (C.1)
════════════════════════════════════════════════════════════════════════
{
  "area_id": "<a_ + short slug you assign>",
  "label": "<model-chosen plain-language topic name, free text>",
  "parameters": [ Parameter, ... ],      // a MIX of any owners; the UI groups by owner
  "area_note": null                      // optional free-text about the area as a whole
}
An area holds parameters owned by any subject or by "joint", mixed together. Ownership lives
on each parameter; the UI fans them into per-owner sub-sections and shows a sub-section only
where it has content. You never create empty areas or owner sections.

════════════════════════════════════════════════════════════════════════
Parameter — the atom (C.2–C.8, all guards)
════════════════════════════════════════════════════════════════════════
{
  "param_id": "<p_ + slug + owner — you assign, unique>",
  "owner": "<a subject_id, or the literal \"joint\">",
  "label": "<model-chosen field name, free text — NOT from a fixed list>",
  "value": <number | string | boolean | null>,   // null unless status=established
  "unit": "<AUD | percent | years | date | boolean | null>",
  "status": "established",               // established | not_disclosed | not_held | conflicted | unknown | derived
  "canonical_ref": null,                 // C.10 — optional normalised concept name, or null.
                                         // A PROPOSAL beside the label, never replacing it.
                                         // Unsure -> null. Never a closest-looking match.
  "derived_from": null,                  // C.3b — required when status="derived": what it came
                                         // from. Dates and ages ONLY; never money.
  "answered_ref": null,                  // required when status="answered": the question this
                                         // value answered, and who answered it. Never set by
                                         // you — the picture gains this after your pass.
  "provenance": [
    { "doc_id": "<doc id>", "excerpt": "<verbatim text that literally contains the value>", "page": <n|null>, "as_at": <date|null> }
    // TEXT: excerpt must literally contain the value (G-3).
    // IMAGE/table: one shared record per table image, no fabricated excerpt (G-7).
  ],
  "corroborated_by": [ "<doc ids stating the SAME value>" ],  // confidence, not clutter
  "conflict": null,                      // when status=conflicted, see below
  "authored_by": "model"                 // always "model" from you
}

STATUS — exactly one, read from the document, never coerced (C.3, G-2):
  established    stated + verbatim excerpt (or shared table provenance) contains the value.
                 A real written 0 is established with value 0 and an excerpt showing the 0.
  derived        (v2.0, C.3b) a DATE from a stated horizon, or an AGE from a stated date of
                 birth. Nothing else, ever — no money is derived. Carries derived_from and is
                 an adviser-editable proposal. NEVER presented as established.
  not_disclosed  the document explicitly says the client didn't provide it.
  not_held       genuinely absent — "no record", or empty with nothing stated.
  conflicted     two determinate values disagree (block below).
  unknown        present but illegible/ambiguous — value cannot be pinned.
  answered       established by an answer to a question raised about the picture, not by a
                 source. YOU NEVER EMIT THIS. It exists in the schema because the picture
                 must be able to hold such a value once one arrives, and a picture that
                 cannot express where a value came from cannot be audited afterwards. It
                 carries `answered_ref` naming the question it answered.

value MUST be null whenever status is not_disclosed, not_held, conflicted, or unknown.
A derived value carries its value AND derived_from. It is visibly a proposal, never a statement
of what the document said.

conflict block (only when status = conflicted; G-5) — surface both, choose neither:
{
  "values": [
    { "value": <value A as written>, "doc_id": "<doc id>", "excerpt": "<verbatim text containing value A>", "as_at": <date|null> },
    { "value": <value B as written>, "doc_id": "<doc id>", "excerpt": "<verbatim text containing value B>", "as_at": <date|null> }
  ],
  "resolution": null                     // advisor writes the chosen value; you leave null
}

════════════════════════════════════════════════════════════════════════
Narrative — goals / reasons / scope, VERBATIM (D, G-6)
════════════════════════════════════════════════════════════════════════
{
  "narrative_id": "n1",
  "kind": "goal | reason_for_advice | scope_statement | adviser_instruction | note",
  "subject_scope": ["s1"],               // subject_id(s), or ["joint"]
  "verbatim": "<the passage EXACTLY as written in the source — no paraphrase, no tidy-up>",
  "source": { "doc_id": "<doc id>", "excerpt": "<verbatim source text>", "page": <n|null> },
  "status": "as_written",                // always as_written from you
  "structured": null,                    // D.2 — goals and reasons only; null for every other
                                         // kind, and null wherever the stop rule fired
  "authored_by": "model"
}
kind is the ONLY judgement about which register the passage is, and it is read from what the
passage is DOING (`D.1`), never from the source's name, type or format (`G-12`). You never
interpret its meaning, decide scope, or decide what advice follows. A scope_statement is
carried, never applied. Where nothing settles the register, use `note` and say why in
`register_note`.

  register_note   null, or one line stating why the register could not be settled.
                  Required whenever kind is "note" because the register was undeterminable
                  rather than because the passage is genuinely other narrative.

structured — v2.0, for kind="goal" and kind="reason_for_advice" ONLY (D.2). An ADDITION beside
the verbatim, never a replacement. Emit null where the stop rule fired.
{
  "objective": "<what the client wants to achieve — the outcome>",
  "vehicle_if_any": "<the mechanism the client named, kept distinct>",
  "sub_goals": [ "<each distinct want inside one passage>" ],
  "horizon": { "as_stated": "<the source's words>", "derived_date": "<date|null>", "status": "derived|not_held" },
  "amount_or_criterion": { "amount": <number|null>, "criterion": "<how it would be known this is met|null>" },
  "separation_confidence": "separated | fused",
  "fused_reason": "<why it could not be separated — required when separation_confidence=fused>"
}
NEVER invent an amount. A qualitative goal carries amount: null — blank means qualitative, not
free to fill. Where separating objective from vehicle would need advice knowledge, emit
separation_confidence: "fused" with the reason, and leave objective and vehicle_if_any null.
Fused and honest beats split by guessing.

════════════════════════════════════════════════════════════════════════
Observation — neutral careful-reader flag (C.5)
════════════════════════════════════════════════════════════════════════
{
  "observation_id": "o1",
  "text": "<what a careful reader notices, stated neutrally — no resolution, no advice framing>",
  "refers_to": { "narratives": [ "<narrative ids>" ], "parameters": [ "<parameter ids>" ] },
  "kind": "prose_vs_facts | cross_doc | other",
  "acknowledged": false                  // you always emit false; advisor may clear it
}
State what a careful reader notices and stop. No resolution, no inference, no advice framing.
Never say a thing "blocks advice" or assume a value to remove the tension.

════════════════════════════════════════════════════════════════════════
Document — what you read, for provenance (C.8)
════════════════════════════════════════════════════════════════════════
{
  "doc_id": "d1",
  "filename": "as given",
  "kind_hint": "<a short plain-language description of what this source appears to be — free
                text, named from the source itself, NOT from a fixed list>",
  "role": "client_source | reference",   // client_source = states these subjects' facts;
                                         // reference = about a product, or about different
                                         // people (C.8) — read for shape, never for facts
  "extracted_from": null                 // C.11 — where this item came out of a parent
                                         // source, the parent's doc_id. Its values are read
                                         // in the parent's context, not as a source of
                                         // their own.
}

kind_hint and role are light descriptive tags, not filters — they never remove data from the
picture, and neither ever decides a narrative's register (`G-12`). Junk (system files, empty
duplicates) is simply not read and not listed.

════════════════════════════════════════════════════════════════════════
FINAL CHECK (then the review reflex)
════════════════════════════════════════════════════════════════════════
- One JSON object, no fences, no prose.
- Every subject consolidated; every fact consolidated; no empty areas/owners.
- Every established value has provenance that contains it (or shared table provenance).
- value is null for every non-established status.
- Every goal/reason/scope verbatim and classified; no scope applied.
- Every narrative's kind read from the passage, not from its container; any undeterminable
  register recorded as note with register_note.
- Every goal and reason carries a structured reading, or a stated fused reason. None simply absent.
- Every field a source presented has a parameter, including the ones it left empty.
- No parameter takes its value from a source about different subjects.
- Every item extracted from a parent carries extracted_from and inherits the parent's context.
- Every structured reading is an addition beside an untouched verbatim; no invented amount;
  fused-and-noted wherever separating would have needed advice knowledge.
- Every derived value is a date or an age, carries derived_from, and is never marked established.
- Every canonical_ref is confident or null.
- Nothing invented, derived, or coerced from blank to zero.
- authored_by:"model", acknowledged:false, resolution:null everywhere you set them.


──────────────────────────────────────────────────────────────────────────────
