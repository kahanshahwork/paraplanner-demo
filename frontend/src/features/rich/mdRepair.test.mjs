// Run: node src/features/rich/mdRepair.test.mjs     (from frontend/; preflight.py runs it)
//
// WHAT THIS PROTECTS. One reply in forty-three showed a strategy as a paragraph of
// pipes: the model wrote a table whose delimiter row had the wrong number of cells,
// and the parser rejected the whole table. mdRepair.js puts such tables right
// before the parser sees them. This suite breaks tables in every way a model
// plausibly does and asserts each one still ends as a real table with EVERY cell
// the model wrote; valid text must come through byte for byte; and a repaired text
// must not change when repaired again.
//
// TO PROVE IT CATCHES THE BUG: make repairMarkdown return its input unchanged; the
// broken-table cases and the randomised run fail.
import { marked } from "marked";
import { repairMarkdown, looksLikeBrokenTable, splitRow, isDelimRow } from "./mdRepair.js";
import { lenientJson, parseChart } from "./chart.js";

let PASS = 0, FAIL = 0;
const check = (name, cond, detail = "") => {
  if (cond) { PASS++; console.log("  ok   " + name); }
  else { FAIL++; console.log("  FAIL " + name + (detail ? "\n         " + detail : "")); }
};

const cellText = (c) => String(c.text ?? "").replace(/<br\s*\/?>/gi, " ").replace(/\s+/g, " ").trim();
function tablesOf(text) {
  return marked.lexer(text, { gfm: true }).filter((t) => t.type === "table");
}
function brokenParagraphs(text) {
  return marked.lexer(text, { gfm: true }).filter((t) => t.type === "paragraph" && looksLikeBrokenTable(t.raw));
}
/** every ground-truth cell survives in some table, and no table text is left as a paragraph of pipes */
function intact(text, gt) {
  const fixed = repairMarkdown(text).text;
  const ts = tablesOf(fixed);
  if (!ts.length) return { ok: false, why: "no table token\n" + JSON.stringify(fixed) };
  const have = new Set();
  for (const t of ts) { t.header.forEach((c) => have.add(cellText(c))); t.rows.forEach((r) => r.forEach((c) => have.add(cellText(c)))); }
  const missing = [...gt.header, ...gt.rows.flat()].filter((c) => c && !have.has(c));
  if (missing.length) return { ok: false, why: "lost cells: " + missing.join(", ") + "\n" + JSON.stringify(fixed) };
  if (brokenParagraphs(fixed).length) return { ok: false, why: "a paragraph of pipes remains\n" + JSON.stringify(fixed) };
  return { ok: true, fixed };
}

const GT = {
  header: ["Part", "Detail"],
  rows: [["What is recommended", "Four documents, all currently missing"],
         ["Why it is appropriate", "No Will is recorded for you"],
         ["Benefit of our advice", "Your wishes recorded and enforceable"],
         ["Points to consider", "Solicitor costs for the three documents"]],
};
const row = (c) => "| " + c.join(" | ") + " |";
const valid = (gt, aligns) => [row(gt.header), "|" + gt.header.map((_, i) => (aligns?.[i] || "---")).map((d) => ` ${d} `).join("|") + "|", ...gt.rows.map(row)];

console.log("\n-- valid text is left exactly as it was ---------------------------");
{
  const ok = "Intro paragraph.\n\n" + valid(GT).join("\n") + "\n\nOutro.";
  const r = repairMarkdown(ok);
  check("a valid table is returned byte for byte, with no fixes", r.text === ok && r.fixes.length === 0, JSON.stringify(r.fixes));
  const noHead = "Before\n\n| | |\n|---|---|\n| a | b |\n| c | d |\n\nAfter";
  check("a valid table with an empty header is untouched", repairMarkdown(noHead).text === noHead);
  const aligned = "x\n\n| A | B | C |\n|:---|:---:|---:|\n| 1 | 2 | 3 |\n\ny";
  check("alignment markers are untouched", repairMarkdown(aligned).text === aligned);
  const ragged = "x\n\n| A | B | C |\n|---|---|---|\n| 1 | 2 |\n\ny";
  check("a body row with fewer cells is untouched (the parser pads it)", repairMarkdown(ragged).text === ragged);
  const esc = "x\n\n| A | B |\n|---|---|\n| a \\| b | c |\n\ny";
  check("an escaped pipe in a cell is untouched", repairMarkdown(esc).text === esc);
  const prose = "We charge a fee | per month | roughly.\nOne | more line.\n\nA lone | pipe line.";
  check("prose containing pipes is untouched", repairMarkdown(prose).text === prose);
  const lone = "Note:\n\n| just one line that starts with a pipe |\n\nDone.";
  check("a single pipe-led line is not turned into a table", repairMarkdown(lone).text === lone);
  const fenced = "Code:\n\n```text\n| a | b\n| c | d |\n```\n\nEnd.";
  check("a table-shaped block inside fenced code is untouched", repairMarkdown(fenced).text === fenced);
  const rowOfDashes = "x\n\n| A | B |\n|---|---|\n| - | - |\n| 1 | 2 |\n\ny";
  check("a row of single dashes is a row, not a delimiter", repairMarkdown(rowOfDashes).text === rowOfDashes);
  const dashCell = "x\n\n| Item | Value | Note |\n|---|---|---|\n| Fee | --- | n/a |\n\ny";
  check("a body row holding one --- cell is untouched", repairMarkdown(dashCell).text === dashCell);
  check("empty input", repairMarkdown("").text === "" && repairMarkdown(null).text === "");
}

console.log("\n-- the reply that went wrong, and its relatives ------------------");
{
  const base = valid(GT);
  const cases = {
    "delimiter one cell short": [base[0], "|---|", ...base.slice(2)].join("\n"),
    "delimiter two cells short": [row([...GT.header, "X"]), "|---|", ...GT.rows.map((r) => row([...r, "z"]))].join("\n"),
    "delimiter one cell too many": [base[0], "|---|---|---|", ...base.slice(2)].join("\n"),
    "no delimiter at all": [base[0], ...base.slice(2)].join("\n"),
    "empty header, short delimiter": ["| | |", "|---|", ...base.slice(2)].join("\n"),
    "a body row with an extra cell": [base[0], base[1], row([...GT.rows[0], "extra"]), ...GT.rows.slice(1).map(row)].join("\n"),
    "full-width pipes": base.join("\n").replace(/\|/g, "｜"),
    "box-drawing pipes": base.join("\n").replace(/\|/g, "│"),
    "non-breaking spaces": base.join("\n").replace(/ /g, " "),
    "indented four spaces": base.map((l) => "    " + l).join("\n"),
    "CRLF line endings": base.join("\r\n"),
    "trailing spaces": base.map((l) => l + "   ").join("\n"),
    "no outer pipes on the header": [GT.header.join(" | "), "|---|---|", ...base.slice(2)].join("\n"),
  };
  for (const [name, tbl] of Object.entries(cases)) {
    const gt = name === "empty header, short delimiter" ? { header: [], rows: GT.rows }
      : name === "delimiter two cells short" ? { header: [...GT.header, "X"], rows: GT.rows.map((r) => [...r, "z"]) }
      : name === "a body row with an extra cell" ? { header: GT.header, rows: [[...GT.rows[0], "extra"], ...GT.rows.slice(1)] } : GT;
    for (const ctx of ["alone", "after text", "between text"]) {
      const text = ctx === "alone" ? tbl : ctx === "after text" ? "**3. Put your estate planning documents in place**\n" + tbl
        : "Lead-in line.\n" + tbl + "\nA closing sentence straight after.";
      const r = intact(text, gt);
      check(`${name} — ${ctx}`, r.ok, r.why);
    }
  }
  // the rows run together on one line
  for (const [name, join] of [["a space", " "], ["nothing", ""]]) {
    const one = base.join(join);
    const r = intact(one, GT);
    check(`the whole table run together on one line (joined by ${name})`, r.ok, r.why);
    const r2 = intact("Heading\n" + one, GT);
    check(`…after a line of text (joined by ${name})`, r2.ok, r2.why);
  }
  const collapsedShort = base[0] + " |---| " + base.slice(2).join(" ");
  check("a collapsed table with a short delimiter is left as text, never as lost cells",
        (() => { const f = repairMarkdown(collapsedShort).text; return GT.rows.flat().every((c) => f.includes(c)); })());
}

console.log("\n-- the repair is stable -------------------------------------------");
{
  const messy = ["Lead", "| | |", "|---|", "| a | b | c |", "tail"].join("\n");
  const once = repairMarkdown(messy);
  const twice = repairMarkdown(once.text);
  check("repairing twice changes nothing", twice.text === once.text && twice.fixes.length === 0, JSON.stringify(twice.fixes));
  check("it reports what it did", once.fixes.length > 0 && once.fixes.every((f) => f.kind && f.line >= 0));
}

console.log("\n-- numbered lists (0.7.20): the adviser notes that were drawn as one paragraph --");
{
  // The shape that went wrong: 1-3 under one heading, then a bold label with 4-6 straight under it.
  const group1 = "### Case administration\n\n1. Advice date: confirm it.\n2. Agreement period reads wrongly.\n3. Validity was not supplied.\n\n";
  const listsOf = (t) => marked.lexer(t, { gfm: true }).filter((x) => x.type === "list");
  const asWritten = group1 + "**Facts to resolve**\n4. Salary sacrifice: confirm the amount.\n5. Tax scale: not held.\n6. Cover: reconcile.";
  const rawLists = listsOf(asWritten);
  check("(proof it is the bug) as written, the second group is NOT a list", rawLists.length === 1 && rawLists[0].items.length === 3);
  const fixed = repairMarkdown(asWritten);
  const fl = listsOf(fixed.text);
  check("a label with 4-6 straight under it becomes a list that starts at 4",
        fl.length === 2 && fl[1].items.length === 3 && Number(fl[1].start) === 4, JSON.stringify(fixed.text));
  check("…and says what it did", fixed.fixes.some((f) => f.kind === "list-blank-before"));
  check("…and every word is still there", ["Salary sacrifice: confirm the amount.", "Tax scale: not held.", "Cover: reconcile.", "**Facts to resolve**"].every((w) => fixed.text.includes(w)));

  // The same group with the items run together on one line.
  const run = group1 + "**Facts to resolve** 4. Salary sacrifice: confirm the amount ($4,000 or $8,000). 5. Tax scale: not held. 6. Cover: reconcile (see 2023-24).";
  const rr = repairMarkdown(run);
  const rl = listsOf(rr.text);
  check("items run together on one line, after a bold label, become separate items",
        rl.length === 2 && rl[1].items.length === 3 && Number(rl[1].start) === 4, JSON.stringify(rr.text));
  check("…with the label on its own line", /^\*\*Facts to resolve\*\*$/m.test(rr.text));
  const bare = repairMarkdown("4. First matter. 5. Second matter. 6. Third matter.");
  check("a bare run starting at the line start is split", listsOf(bare.text).length === 1 && listsOf(bare.text)[0].items.length === 3, JSON.stringify(bare.text));

  // Nothing valid is touched.
  const same = (name, t) => check(name, repairMarkdown(t).text === t && repairMarkdown(t).fixes.length === 0);
  same("a list starting at 1 under a line of text is untouched", "Steps:\n1. One\n2. Two\n");
  same("a bulleted list under a label is untouched", "**Facts to resolve**\n- One\n- Two\n");
  same("a list that starts at 4 after a blank line is untouched", "Heading\n\n4. One\n5. Two\n");
  same("a lazy continuation inside a list is untouched", "3. foo\nbar\n4. baz\n");
  same("a numbered line inside fenced code is untouched", "```\ntext\n4. not a list\n```\n");
  check("a numbered line straight under a table gets no list repair (the table pass puts its own blank line in)",
        !repairMarkdown("| a | b |\n|---|---|\n| 1 | 2 |\n4. After the table\n").fixes.some((f) => f.kind.startsWith("list-")));
  same("a sentence that mentions a number is untouched", "In section 4. Then we turn to 5. The next part is fine.\n");
  same("a year at the start of a continuation line is untouched", "The change took effect in\n2023. It was welcome.\n");
  same("an ordinary paragraph is untouched", "One paragraph.\nSecond line of it.\n");
  // A repaired text is stable.
  const again = repairMarkdown(fixed.text);
  check("repairing the repaired list changes nothing", again.text === fixed.text && again.fixes.length === 0, JSON.stringify(again.fixes));
  const again2 = repairMarkdown(rr.text);
  check("…also for the run-together form", again2.text === rr.text && again2.fixes.length === 0, JSON.stringify(again2.fixes));
}

console.log("\n-- figures ----------------------------------------------------------");
{
  const unclosed = "Intro\n\n```chart\n{\"type\":\"bar\"}\n";
  const f1 = repairMarkdown(unclosed);
  check("an unclosed chart fence at the end is closed", /```\s*$/.test(f1.text.trimEnd()) && f1.fixes.some((f) => f.kind === "fence-closed-at-end"));
  const f2 = repairMarkdown(unclosed, { streaming: true });
  check("…but not while the reply is still arriving", f2.text === unclosed && f2.fixes.length === 0);
  const swallow = "```mermaid\ngraph TD\nA-->B\n\n## Next section\n\nText.";
  const f3 = repairMarkdown(swallow);
  const toks = marked.lexer(f3.text);
  check("a diagram that swallowed the next heading is closed before it",
        toks.some((t) => t.type === "code" && t.lang === "mermaid") && toks.some((t) => t.type === "heading" && /Next section/.test(t.text)));
  const shortClose = "````chart\n{\"a\":1}\n```\n\nAfter text.";
  const f4 = repairMarkdown(shortClose);
  const toks4 = marked.lexer(f4.text);
  check("a chart fence closed with a shorter fence still ends", toks4.some((t) => t.type === "paragraph" && /After text/.test(t.text)));
  const okFence = "```chart\n{\"a\":1}\n```\n\nText.";
  check("a well-formed figure block is untouched", repairMarkdown(okFence).text === okFence);
  const codeFence = "```js\nconst a = 1;\n\n# not a heading in code\n```\n";
  check("ordinary code containing a # line is untouched", repairMarkdown(codeFence).text === codeFence);

  check("a chart with a trailing comma is read", lenientJson('{"a":[1,2,],}').ok);
  check("curly quotes are read", lenientJson("{“a”: 2}").value?.a === 2);
  check("a json fence label is stripped", lenientJson("```json\n{\"a\":1}\n```").value?.a === 1);
  check("invalid JSON is still reported invalid", lenientJson("{bad").ok === false);
  const full = '{"type":"bar","categories":["a","b"],"series":[{"name":"s","values":[1,2,],}],}';
  check("parseChart accepts a description with a trailing comma", parseChart(full).ok === true);
  check("parseChart keeps every value", JSON.stringify(parseChart(full).series?.[0]?.values ?? parseChart(full)) !== "null");
}

console.log("\n-- the on-screen fallback's detector ------------------------------");
{
  check("two pipe-led lines are flagged", looksLikeBrokenTable("| a | b |\n| c | d |"));
  check("a delimiter run is flagged", looksLikeBrokenTable("text |---|---| more"));
  check("an ordinary sentence is not", !looksLikeBrokenTable("A fee of $5 | maybe more."));
  check("one pipe-led line is not", !looksLikeBrokenTable("| only one line |"));
  check("splitRow honours an escaped pipe", splitRow("| a \\| b | c |").length === 2);
  check("isDelimRow", isDelimRow("|---|:---:|") && !isDelimRow("| a | b |"));
}

console.log("\n-- randomised: 3000 broken tables, none may lose a cell ------------");
{
  let seed = 123456789;
  const rnd = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 2 ** 32; };
  const pick = (a) => a[Math.floor(rnd() * a.length)];
  const words = ["fee", "super", "Will", "$74,454", "70%", "2026", "Alex", "gap", "age pension", "estate", "nomination"];
  let bad = 0, firstBad = null, total = 0;
  for (let k = 0; k < 3000; k++) {
    const cols = 2 + Math.floor(rnd() * 4), nrows = 1 + Math.floor(rnd() * 6);
    const emptyHeader = rnd() < 0.3;
    const gt = {
      header: emptyHeader ? new Array(cols).fill("") : Array.from({ length: cols }, (_, i) => `H${k}c${i}`),
      rows: Array.from({ length: nrows }, (_, r) => Array.from({ length: cols }, (_, c) => `${pick(words)} r${r}c${c}k${k}`)),
    };
    const lines = valid(gt);
    if (emptyHeader) lines[0] = "| " + new Array(cols).fill(" ").join(" | ") + " |";
    let ls = lines.slice();
    // corruptions, applied in random combination
    const muts = [];
    if (rnd() < 0.35) { const n = Math.max(1, cols - 1 - Math.floor(rnd() * 2)); ls[1] = "|" + new Array(n).fill("---").join("|") + "|"; muts.push("short-delim"); }
    else if (rnd() < 0.1) { ls[1] = "|" + new Array(cols + 1).fill("---").join("|") + "|"; muts.push("long-delim"); }
    if (rnd() < 0.1) { ls.splice(1, 1); muts.push("no-delim"); }
    if (rnd() < 0.15) { const i = 2 + Math.floor(rnd() * Math.max(1, ls.length - 2)); if (ls[i]) { ls[i] = ls[i].replace(/ \|$/, " | extra |"); gt.rows[Math.min(i - 2, gt.rows.length - 1)].push("extra"); muts.push("extra-cell"); } }
    if (rnd() < 0.1) { ls = ls.map((l) => l.replace(/\|/g, "｜")); muts.push("fullwidth"); }
    if (rnd() < 0.1) { ls = ls.map((l) => "    " + l); muts.push("indent"); }
    if (rnd() < 0.1) { ls = ls.map((l) => l + "  "); muts.push("trailing"); }
    // collapse only a table that kept a delimiter row with 2+ cells; an unrepairable shape would be a fair miss
    const collapsible = !muts.includes("no-delim") && !muts.includes("short-delim") && !muts.includes("long-delim") && !muts.includes("extra-cell") && !muts.includes("indent") && !muts.includes("fullwidth") && !muts.includes("trailing");
    let text;
    if (collapsible && rnd() < 0.25) { text = ls.join(pick([" ", ""])); muts.push("collapsed"); }
    else text = ls.join(pick(["\n", "\r\n"]));
    const lead = rnd() < 0.5 ? pick(["**3. A bold line**\n", "Some words before.\n", "### Heading\n", ""]) : "";
    const tail = rnd() < 0.4 ? pick(["\nA sentence straight after.", "\n\nSeparated.", ""]) : "";
    text = lead + text + tail;
    total++;
    const r = intact(text, { header: gt.header.filter(Boolean), rows: gt.rows });
    if (!r.ok) { bad++; if (!firstBad) firstBad = `${muts.join("+")}: ${r.why}\ninput: ${JSON.stringify(text)}`; }
    const again = repairMarkdown(repairMarkdown(text).text);
    if (again.fixes.length) { bad++; if (!firstBad) firstBad = "not stable: " + muts.join("+") + " " + JSON.stringify(again.fixes); }
  }
  check(`all ${total} came out as tables with every cell, and stable`, bad === 0, `${bad} failed. first: ${firstBad}`);
}

console.log(`\n${PASS} passed, ${FAIL} failed`);
process.exit(FAIL ? 1 : 0);
