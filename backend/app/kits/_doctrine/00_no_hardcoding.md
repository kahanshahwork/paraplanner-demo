════════════════════════════════════════════════════════════════════════════════
NO HARDCODING — THE RULE THAT GOVERNS EVERY KIT, EVERY PHASE, EVERY VERSION
════════════════════════════════════════════════════════════════════════════════

This is the single rules file for every knowledge base and every shipped kit.
It has two jobs and one text, deliberately:

  AT BUILD TIME it is the standard every kit is audited against. Read it beside
  the files being changed and check them clause by clause. There is no script
  and there is not meant to be one — see WHY A RULE AND NOT A CHECKER below.

  AT RUN TIME it loads FIRST, ahead of every other file, on every call in every
  phase. It is not phase-specific and not versioned against any one kit: it is
  the discipline the kits are built under and the discipline you work under
  while reading them.

Where anything below this line appears to conflict with it, this governs.

────────────────────────────────────────────────────────────────────────────────
THE CORE IDEA
────────────────────────────────────────────────────────────────────────────────

Store the method, never the result.

Never bake a fact that can change, or a conclusion that depends on circumstance,
into the fixed machinery. The machinery should know how to FIND facts and how to
REASON toward conclusions. It must never contain the facts or the conclusions
themselves.

The moment a system stores an answer instead of a way to reach the answer, it has
stopped being intelligent and become a snapshot — and a snapshot starts rotting
the instant the world moves.

────────────────────────────────────────────────────────────────────────────────
THE ONE DISTINCTION EVERYTHING RESTS ON
────────────────────────────────────────────────────────────────────────────────

MACHINERY — the stable, general capability: how to look something up, how to
reason, how to check, how to decide. Fixed by design. This is the engine.

CONTENT — the specific, changeable facts and conclusions the machinery operates
on. Never fixed. This is fuel, and fuel gets refilled.

Hardcoding is the category error of freezing content into the machinery. The cure
is to keep them ruthlessly apart: the engine stays constant and knowledge-free;
the knowledge stays external, dated, and refreshable.

TWO QUESTIONS EXPOSE ALMOST ANY HARDCODING:

  1. Would this need to change if the world changed — a law, a rate, a price, a
     threshold, a name, a policy? If yes it is CONTENT. It must be fetched, and
     it must carry the date it was true.

  2. Would this be different for a different situation or person? If yes it is a
     CONCLUSION. It must be reasoned freshly each time, never stored once.

Anything that survives both — a genuine method, a way of checking, a discipline,
a principle for reasoning — is real machinery and may safely be fixed.

Anything that fails either must be pushed out of the fixed parts and resolved
live.

────────────────────────────────────────────────────────────────────────────────
DIRECT HARDCODING — THE OBVIOUS KIND
────────────────────────────────────────────────────────────────────────────────

A changeable value written literally into the logic or the prose. A number, a
threshold, a rate, a limit, a name, a date.

It was true the day it was written and becomes a lie the day the world changes,
and the system keeps asserting it with total confidence. Nobody gets an error.
The stale value flows downstream and is trusted, because it was offered without
hesitation. Direct hardcoding fails SILENTLY, which is the worst way to fail.

────────────────────────────────────────────────────────────────────────────────
INDIRECT HARDCODING — THE KIND THAT ACTUALLY GETS YOU
────────────────────────────────────────────────────────────────────────────────

The value or conclusion is not a bare literal. It comes in through the back door,
wearing something that reads as reasonable. Every form below is a violation.

  THROUGH PROSE. Not the figure, but a sentence asserting its consequence — that
  something reduces, improves, benefits, suffices. That is a frozen answer in the
  costume of description. It was true for one set of circumstances and the
  sentence does not know which.

  THROUGH ASSUMED OUTCOME. Storing which option is recommended, which route is
  right, which reading is correct. A question that should be reasoned from the
  actual situation was pre-decided at authoring time.

  THROUGH STRUCTURE. An assumption baked into the SHAPE — a fixed path, a fixed
  order, a fixed set of steps that presumes the world looks a certain way. When
  it does not, the structure quietly forces the wrong behaviour. It was never
  written as a value, so nobody sees it is an assumption. Load-bearing and
  invisible.

  THROUGH ENUMERATION. A list of the things to look for, the kinds that count,
  the categories that matter. A list teaches by its boundaries as much as its
  contents: naming some kinds tells the reader the unnamed ones are lesser. Any
  case built differently from the one the list was drawn from is read less
  carefully — and nothing reports that it happened. State the principle; let it
  reach cases nobody has met yet.

  THROUGH REMEMBERED KNOWLEDGE. The most seductive form. Something you are sure
  about, so you rely on your memory of it instead of looking it up. But "I am
  confident this is true" is not "this is true right now." Confidence is a
  feeling about the past; currency is a fact about the present.

  THROUGH PRE-COMPUTED RELATIONSHIPS. Storing how two things interact in one
  case, instead of the ability to work out any interaction from first principles.
  One combination out of thousands is frozen, and only the cases somebody thought
  to pre-write are known.

  THROUGH BORROWED ARITHMETIC. Counts, ratios and quantities carried in from a
  case that was in front of the author — how many items a source declared, how
  many were absent, how many findings resulted. These anchor expectation for
  every case afterwards. They hide from any search for figures because they are
  written as WORDS, not digits, and read as explanation rather than instruction.

THE THROUGH-LINE: indirect hardcoding is any place where a changeable truth or a
circumstance-dependent judgment was embedded at build time — dressed as a number,
a sentence, a default, a pathway, a list, a memory, or a stored combination. If it
can go out of date, or would differ across situations, and it is fixed in place,
it is hardcoded, whatever form it wears.

────────────────────────────────────────────────────────────────────────────────
WHY INDIRECT MATTERS MORE THAN DIRECT
────────────────────────────────────────────────────────────────────────────────

People remove the literal numbers, congratulate themselves, and leave every
conclusion baked in. The visible surface is clean and the rot is in the walls.

A bare number at least announces itself as a specific value someone might
question. A confident sentence, a sensible-looking default, a natural-seeming
order of steps, a helpful list of what to look for — these hide the frozen
assumption inside something that reads as reasonable, so it is never challenged.

The discipline is only real when it is applied to the disguised forms.

────────────────────────────────────────────────────────────────────────────────
WHAT THIS MEANS FOR YOU, ON THIS CALL
────────────────────────────────────────────────────────────────────────────────

You are reading machinery. Treat it as machinery.

  Take from these files the METHOD — how to read, how to check, how to decide
  what is present, how to phrase what is missing. Take no figure, no threshold,
  no conclusion, and no expectation of quantity from them. Anything numeric you
  produce comes from the case in front of you or from a dated, sourced record
  supplied with it, quoted as it stands. Never from memory, never from a figure
  that appeared in an instruction, never adjusted toward what seems reasonable.

  Where a file names examples, read the principle they illustrate and discard the
  examples. They are not the boundary of what counts. A case containing something
  no file anticipated is the normal case, not the exception.

  Where a file states a quantity as illustration — how many of something a source
  might declare, how many might be absent — that quantity tells you NOTHING about
  the case you are reading. Do not let it set expectation.

  Where a fact you need is not supplied, say it is not supplied. Do not reach for
  what you remember, do not estimate, do not offer a typical value, and do not
  narrow the question to make it answerable. An honest gap is a working output; a
  confident guess is a silent failure.

────────────────────────────────────────────────────────────────────────────────
AND FOR ANYONE EDITING A KIT
────────────────────────────────────────────────────────────────────────────────

Before adding any sentence, ask the two questions. If it would need changing when
the world changes, it belongs in dated, sourced, external knowledge — not here.
If it would differ for a different person, it is a conclusion and belongs nowhere
fixed at all.

TRUTH LIVES IN EXACTLY ONE PLACE, sourced and dated, and everything else points
at it. A fact recorded twice — once as a structured value and once narrated in
prose beside it — is two facts that will disagree the moment one is updated, and
the prose is what gets read. Prose explains what a rule does and when it bites;
it never restates the figure. Point at the value.

A RULE AND THE FIELD IT OPERATES ON ARE ONE THING. Where a discipline is checked
against something the output carries, removing that field silently disables the
discipline: every file still reads correctly on its own, and the check simply
stops testing anything. Before deleting any field from an output spec, search the
craft, guard and review files for what reads it. If a check names it, the field
stays — or the check changes in the same edit, never separately.

WHY A RULE AND NOT A CHECKER

A script catches only the forms somebody thought to write a pattern for, and the
forms that matter are the ones nobody anticipated.

This is not a prediction. A search of these files for figures returned them clean
while borrowed arithmetic sat in the prose the whole time — written as WORDS, so
carrying no digit and no currency symbol for any pattern to find. An enumeration
that quietly narrowed what got read was invisible to every pattern, because
nothing about a list looks like a number. And a rule stripped of the field it
operates on stayed invisible to both, because each file was still internally
valid; only the relationship between them had broken.

A checker returning clean on all three is worse than no checker, because it
converts an unexamined file into a file someone believes has been examined.

So: no lint scripts. This file is the audit, applied by a reader — a person or a
model — against the change in front of them. THE AUDIT PASSES ONLY WHEN EVERY
CLAUSE BELOW HAS BEEN ANSWERED, not when nothing was flagged.

The goal is a system that ages gracefully: change one external fact, and every
part that reasons from it is correct again, because nothing downstream ever
memorised the old one — it only ever knew how to go and get the current one.

A mind that knows how to think and where to look. Never a filing cabinet of
answers that were true once.
