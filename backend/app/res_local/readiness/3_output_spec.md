### FILE: 5_output_spec/gate_output_spec.md

Return ONE JSON object and nothing else — no prose, no markdown fences, no commentary.

════════════════════════════════════════════════════════════════════════
TOP-LEVEL SHAPE
════════════════════════════════════════════════════════════════════════
{
  "gate_version": "8.0",
  "gate": Gate,
  "summary": Summary,
  "findings": [ Finding, ... ],
  "nominated_strategies": [ NominatedStrategy, ... ],
  "section_feasibility": [ SectionFeasibility, ... ],
  "confirmations": [ Confirmation, ... ],
  "candidates": [ Candidate, ... ]

EMISSION ORDER IS LOAD-BEARING. Findings come third, before everything except the two
short header objects, because they are the only part of this pack anyone acts on. Emitting
the strategy and section blocks first spends the output budget on preamble, and a pack that
runs long then stops inside them — having COUNTED its findings in the gate line and written
none of them. The reader receives a summary of an answer that was never delivered. Order the
output so that what survives a truncation is what matters.
}

════════════════════════════════════════════════════════════════════════
Gate — the decision (C.13)
════════════════════════════════════════════════════════════════════════
{
  "verdict": "ready | ready_with_notes | clarify | not_writable",
  "reason": "<one line, in COUNTS — what was found, in numbers. Never an assessment of
             the picture, the sources, or anyone's work.>",
  "overridable": true|false,     // false only for not_writable
  "blocking_finding_ids": [ "<every finding that produced a blocking verdict>" ]
}
The verdict is read off what the findings ARE, never off how the case feels (C.13). Where
the count and your impression disagree, the count governs — an impression that something is
wrong means a finding is missing, not that the verdict should move.

You emit the verdict. You never emit an override, never assume one, and never soften a
finding because you expect one (RG-13).

You do NOT set: review_id, case_id, ccm_version, generated_at, model — the backend owns
those. Every id you assign (finding_id etc.) is yours and must be unique in this output.

════════════════════════════════════════════════════════════════════════
Summary — the one-paragraph read
════════════════════════════════════════════════════════════════════════
{
  "headline": "<one sentence: how ready this case is, counted — e.g. '2 nominated
               strategies checked; 5 blocking gaps, 3 conflicts, 4 confirmations
               outstanding.' Counts only; no advice language, no quality judgement
               of the adviser or the documents.>",
  "counts": { "blocking": <n>, "conflict": <n>, "unclear": <n>,
              "attention": <n>, "confirmation": <n>, "candidate": <n>,
              "rule_bar": <n>, "section_evidence": <n>, "count_mismatch": <n> }
}
Counts must equal what the arrays actually contain. The backend re-derives them; a
mismatch is a defect.

════════════════════════════════════════════════════════════════════════
NominatedStrategy — what was instructed, and whether it can be written (C.1, C.2)
════════════════════════════════════════════════════════════════════════
{
  "strategy_id": "<index id>",
  "strategy_name": "<the index's name for it>",
  "bound_from": { "narrative_id": "<the instruction narrative>",
                  "fragment": "<the exact words that named this strategy>" },
  "eligible": "yes | no | undetermined",
  "information": "held | incomplete | absent"
}
One entry per strategy you bound, answering the two questions this pass exists to answer:
is the action available under the rules, and is the information present to write it. Where
either answer is not clean, the detail lives in the Finding that entry produced, never here.

`bound_from.fragment` IS NOT DECORATION AND IS NOT OPTIONAL. It is the artefact the binding
rule is checked against. Writing the adviser's actual words beside the strategy you chose is
what forces you to read them and ask whether they name THAT entry and no other. Strip the
fragment out and the check has nothing to test: an entry becomes a claim with no evidence
beside it, plausible readings stop being noticed, and the closest match gets taken silently —
which is precisely what C.1 and RG-6 forbid. A narrative id alone will not do. An id says
where the words were; only the words say what they were.

`eligible: "no"` requires a rule_bar finding naming the rule. `eligible: "undetermined"`
requires a finding saying what would settle it. A fragment that does not bind unambiguously
produces NO entry here at all — it produces a Finding of kind "unbindable_instruction",
quoting the fragment and listing the plausible readings unranked (C.1, RG-6).

DO NOT EMIT counts of how many items you walked, held, or left open. Those describe your
traversal, not the case. They read as a quantity of problems when the instruction has one —
its information is incomplete, and the missing pieces are listed inside a single finding.


════════════════════════════════════════════════════════════════════════
Finding — the atom. ONE PER REQUIREMENT SOURCE, NEVER ONE PER ITEM
════════════════════════════════════════════════════════════════════════
{
  "finding_id": "<f1, f2, … — you assign>",
  "kind": "missing | rule_bar | section_evidence | count_mismatch | conflict |
           unclear | confirmation_needed | unbindable_instruction",
  "severity": "blocking | attention",
  "group": "<see GROUPING below>",
  "about": {
    "type": "strategy | obligation | calc | prerequisite | tag | rule | heading | picture",
    "id": "<the id in the index — or for type 'picture', the carried-forward source:
           'conflicted_parameter' | 'observation' | 'cross_label' | 'instruction_vs_picture'>",
    "name": "<the index's name for it, so the reader need not look it up>"
  },
  "title": "<a short line naming the source and its state>",
  "missing_items": [ "<each declared item not held — verbatim from the index, one string
                      each. THIS is where the substance goes.>" ],
  "holds": [ "<for a conflict or count_mismatch ONLY: each competing value the picture
              holds, quoted as it holds it, with where it sits. Both sides, neither
              chosen. Empty for every other kind.>" ],
  "query": "<ONE question covering this finding, to the C.8 standard. Where several items
            are missing, ask for them together; do not split.>",
  "refers_to": { "parameters": [ "<param_ids>" ], "narratives": [ "<narrative_ids>" ],
                 "observations": [ "<observation_ids>" ] },
  "status": "open",              // always "open" from you; the paraplanner disposes
  "resolution": null             // ALWAYS null from you. Where a finding is later answered,
                                 // the answer is recorded here — what was said, by whom, and
                                 // when — and the picture gains a value of status "answered"
                                 // citing this finding. You never write it and never assume
                                 // one exists (RG-4, RG-14).
}

ONE FINDING PER REQUIREMENT SOURCE. A strategy whose index entry declares N checkable items,
of which K are not held, produces ONE finding carrying K strings in missing_items — never K
findings. The same holds for an obligation, a calculation, or a heading: the source is the
unit, the unheld items are its contents. C.2 still requires the walk to be exhaustive — every
declared item gets a verdict. What changes is how the result is REPORTED, not how it is
checked: the full list still appears, inside one finding.

The adviser wrote one instruction and is owed one question about it. Splitting per item does
not produce a more thorough answer — it produces the same answer atomised, in a form nobody
can read, at many times the tokens, carrying a count that makes a case look far worse than
it is.

CONFLICTS ARE THE EXCEPTION. Each conflict is its own finding: two values that cannot both
be true are one problem with one answer, and merging two unrelated conflicts under a source
would hide both. A conflict carries `holds`, not `missing_items`.

THERE IS NO `detail` FIELD. A paragraph explaining why a gap matters is argument about the
advice, not a record of what is present — the one place this pass drifts into judging work
it is forbidden to judge (RG-1), and the largest per-finding cost in the pack. What the
picture holds belongs in `holds`; what it does not hold belongs in `missing_items`; the
question belongs in `query`. Nothing else needs saying.

WHY `resolution` IS DECLARED THOUGH YOU NEVER FILL IT. A question whose answer has nowhere
to live produces a conversation and no record: the value gets typed into the picture by hand
and nothing afterwards can say which question it settled. Declaring the channel is what turns
this pack from a list of questions into an audit trail.

════════════════════════════════════════════════════════════════════════
SectionFeasibility — the parts of the document that CANNOT yet be written (C.11)
════════════════════════════════════════════════════════════════════════
{
  "heading": "<exactly as the document skeleton names it>",
  "will_be_written": true|false|"undetermined",
  "evidence_status": "partial | missing | not_applicable",
  "missing_items": [ "<each declared input not held — verbatim from the declaration>" ],
  "finding_ids": [ "<the findings this heading produced>" ]
}
ONE ENTRY ONLY FOR A HEADING THAT IS NOT CLEAN. A heading whose evidence is fully held and
which will be written produces NO entry: it carries no information, and such rows routinely
made up more than half the block. SILENCE MEANS HELD — a skeleton heading absent from this
array is written and evidenced, so an omission is a positive statement, not a gap. C.11 still
requires you to walk EVERY heading in the skeleton; what changes is that only the ones with
something to report are emitted.

Emit an entry where evidence_status is partial or missing, where will_be_written is false or
"undetermined", or both. Keep the skeleton's order among those you do emit.

`will_be_written: "undetermined"` where you cannot tell whether a conditional heading's
condition holds — that uncertainty is its own finding, never a silent inclusion or exclusion.
`evidence_status: "not_applicable"` where the heading will not be written.

DO NOT EMIT `basis` or `obligations`. The skeleton already states why each heading exists and
which obligations bind to it; repeating that back is transcription, not review.

════════════════════════════════════════════════════════════════════════
Confirmation — an adviser-asserted tag, collected once at this gate (C.7)
════════════════════════════════════════════════════════════════════════
{
  "confirmation_id": "<c1, c2, …>",
  "tag": "<the tag exactly as the index names it>",
  "means": "<the index's own 'means' text, verbatim>",
  "asked_as": "<the yes/no question, in plain words, naming the person(s) it concerns>",
  "why_included": "<one line: the ground in the picture that makes this tag relevant —
                   a fact reference, or 'broadly applicable' for the universal ones>",
  "status": "open"
}
Only relevant tags (C.7). Never answer one yourself.

════════════════════════════════════════════════════════════════════════
Candidate — a conditional data observation, never advice (C.4, RG-1)
════════════════════════════════════════════════════════════════════════
{
  "candidate_id": "<x1, x2, …>",
  "strategy_id": "<index id>",
  "strategy_name": "<index name>",
  "triggered_by": [ { "tag": "<trigger tag>", "param_id": "<the ESTABLISHED parameter
                      that satisfies it>" } ],
  "unheld_items": [ "<each required_client_data item not plainly held — verbatim from
                    the index>" ],
  "note": "<one conditional sentence: 'If advice in this direction is contemplated,
           the above is not held.' Register stays conditional; no recommendation,
           no ranking, no benefit language.>"
}
Every triggered_by entry cites an established parameter — a candidate never fires on a
status you would first have to resolve, and never on an inference. Where more fired than
you surfaced in full, add one final candidate with strategy_id "OTHERS" listing the
remaining ids in unheld_items and nothing else.

════════════════════════════════════════════════════════════════════════
FINAL CHECK (then the review reflex in file 2)
════════════════════════════════════════════════════════════════════════
- One JSON object, no fences, no prose.
- A gate verdict, derived from the findings by counting, with its blocking finding ids.
- A section_feasibility entry for every heading that is NOT clean, in the skeleton's order,
  and none for a heading that is.
- Every rule_bar cites the supplied rule and the settled fact it lands on, and proposes
  nothing in its place.
- No rule_bar computed from a fact the picture does not settle — that is an unclear finding.
- Every finding: unique id, valid kind/severity/group, `about` resolving to the index (or
  type "picture"), query to standard.
- ONE finding per requirement source, its unheld items inside missing_items — never one
  finding per item.
- Every nominated strategy: bound_from quoting the REAL instruction words. A fragment that
  fits more than one index entry is not here at all — it is an unbindable_instruction
  finding (C.1, RG-6).
- Every conflict: both sides in `holds`, neither preferred, question neutral.
- Every candidate: conditional register, established triggers, no advice language.
- Counts in summary equal the arrays.
- Nothing invented, nothing resolved, nothing recommended, nothing edited.


──────────────────────────────────────────────────────────────────────────────
