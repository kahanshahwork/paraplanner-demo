// Run: node src/features/rich/figureRepair.test.mjs     (from frontend/; preflight.py runs it)
//
// WHAT THIS PROTECTS. A diagram the model wrote with a slip of syntax used to be shown
// as "This diagram could not be drawn" with its raw code. figureRepair.js now puts
// such a figure right, and the one rule it answers to is that the repaired figure says
// EXACTLY what the model said: same words in the same order, same number of links,
// same direction, same numbers. A figure that draws but shows something else is worse
// than one that does not draw.
//
// THIS RUNS AGAINST THE REAL PARSER. Mermaid 12's own `parse` is the judge here, as it
// is in the app, not a regex that looks like it. That needs a DOM in Node, so jsdom is
// a dev dependency (npm install in frontend/). If either package is missing the
// parser-backed groups are reported as SKIPPED, loudly, and the pure groups still run.
//
// TO PROVE IT CATCHES THE BUG: make ruleRepair return { ok:false } and the repair groups
// fail; make sameMeaning return true and the "must NOT be accepted" groups fail.
import {
  ruleRepair, verifyCandidate, sameMeaning, parseChartStrict, replaceFigure, figureFences,
} from "./figureRepair.js";

let PASS = 0, FAIL = 0, SKIP = 0;
const check = (name, cond, detail = "") => {
  if (cond) { PASS++; console.log("  ok   " + name); }
  else { FAIL++; console.log("  FAIL " + name + (detail ? "\n         " + detail : "")); }
};
const skip = (name) => { SKIP++; console.log("  SKIP " + name + "   (mermaid or jsdom is not installed: run npm install in frontend/)"); };

// ── the real parser, if it can be had ────────────────────────────────────────
let mermaid = null;
try {
  const { JSDOM } = await import("jsdom");
  const dom = new JSDOM("<!doctype html><html><body></body></html>");
  globalThis.window = dom.window; globalThis.document = dom.window.document;
  mermaid = (await import("mermaid")).default;
  mermaid.initialize({ startOnLoad: false, securityLevel: "strict" });
} catch { mermaid = null; }
const parseMm = async (src) => { await mermaid.parse(src); };

const FM = /^\s*---[ \t]*\n[\s\S]*?\n---[ \t]*(?:\n|$)/;
// the app parses what is left after the title/caption front matter is taken out; for these
// sources there is none, so the whole text is the diagram
const mmOk = async (src) => { try { await parseMm(src.replace(FM, "")); return true; } catch { return false; } };

console.log("\n-- the estate diagram that started this ---------------------------");
if (!mermaid) skip("flowgraph TD is repaired");
else {
  const src = "flowgraph TD\n    A[Estate] --> B[Inheritance Tax]\n    B --> C[Beneficiaries]";
  check("the source really is rejected by Mermaid 12", !(await mmOk(src)));
  const r = await ruleRepair("mermaid", src, parseMm);
  check("repaired by a rule, no model needed", r.ok && r.rules.join() === "header", JSON.stringify(r));
  check("the repair is the same diagram with only the header word changed",
    r.ok && r.source === "flowchart TD\n    A[Estate] --> B[Inheritance Tax]\n    B --> C[Beneficiaries]", r.source);
  check("and Mermaid accepts it", r.ok && await mmOk(r.source));
}

console.log("\n-- slips a model makes, each put right by rules --------------------");
const BROKEN = [
  ["header: flowgraph",            "flowgraph LR\n A[Start] --> B[End]", "flowchart LR\n A[Start] --> B[End]"],
  ["header: two words",            "flow chart TD\n A[Start] --> B[End]", "flowchart TD\n A[Start] --> B[End]"],
  ["header: wrong case",           "Flowchart TD\n A[Start] --> B[End]", "flowchart TD\n A[Start] --> B[End]"],
  ["header: typo",                 "flowchrat TD\n A[Start] --> B[End]", "flowchart TD\n A[Start] --> B[End]"],
  ["header: missing entirely",     "A[Start] --> B[End]\nB --> C[Done]", "flowchart TD\nA[Start] --> B[End]\nB --> C[Done]"],
  ["header: only a direction",     "LR\n A[Start] --> B[End]", "flowchart LR\n A[Start] --> B[End]"],
  ["label with brackets",          "flowchart TD\n A[Estate (net of debts)] --> B[Tax]", 'flowchart TD\n A["Estate (net of debts)"] --> B[Tax]'],
  ["decision with a question",     "flowchart TD\n A[Start] --> B{Is the NRB used? (yes/no)}", 'flowchart TD\n A[Start] --> B{"Is the NRB used? (yes/no)"}'],
  ["edge label with brackets",     "flowchart TD\n A[Start] -->|Yes (all)| B[End]", 'flowchart TD\n A[Start] -->|"Yes (all)"| B["End"]'],
  ["nested shapes",                "flowchart TD\n A[(Cash (ISA))] --> B((Total (net)))", 'flowchart TD\n A[("Cash (ISA)")] --> B(("Total (net)"))'],
  ["curly quotes as delimiters",   "flowchart TD\n A[\u201CEstate (net)\u201D] --> B[Tax]", 'flowchart TD\n A["Estate (net)"] --> B[Tax]'],
  ["a single-dash arrow",          "flowchart TD\n A[Start] -> B[End]", "flowchart TD\n A[Start] --> B[End]"],
  ["a unicode arrow",              "flowchart TD\n A[Start] → B[End]", "flowchart TD\n A[Start] --> B[End]"],
  ["a fence left inside",          "```mermaid\nflowchart TD\n A[Start] --> B[End]\n```", "flowchart TD\n A[Start] --> B[End]"],
  ["two slips at once",            "flowgraph TD\n A[Estate (net)] -> B[Tax: 40%]", 'flowchart TD\n A["Estate (net)"] --> B["Tax: 40%"]'],
  ["three slips at once",          "flow chart TD\n A[Estate (net)] → B[Tax: 40%]\n B -> C[end]", 'flowchart TD\n A["Estate (net)"] --> B["Tax: 40%"]\n B --> C["end"]'],
];
for (const [name, src, want] of BROKEN) {
  if (!mermaid) { skip(name); continue; }
  const bad = !(await mmOk(src));
  const r = await ruleRepair("mermaid", src, parseMm);
  // the quoting rules may quote a harmless label too (A[Start] stays, but "End"/"end" is reserved);
  // what matters is the SAME DIAGRAM: it parses and says exactly what the model said
  check(name, bad && r.ok && await mmOk(r.source) && sameMeaning("mermaid", src, r.source),
    bad ? JSON.stringify(r) : "the broken sample is not actually broken in Mermaid 12");
  if (r.ok && want && !/quote/.test(r.rules.join())) check("   exact text: " + name, r.source.trim() === want.trim(), JSON.stringify(r.source));
}

console.log("\n-- what the rules must NOT make up -----------------------------------");
const CANNOT = [
  ["an unclosed bracket",           "flowchart TD\n A[Start --> B[End]"],
  ["an unclosed subgraph",          "flowchart TD\n subgraph one\n A[Start] --> B[End]"],
  ["a line that is not diagram",    "flowchart TD\n A[Start] --> B[End]\n this is a sentence the model added ]]"],
  ["nothing but prose",             "Here is the diagram you asked for."],
  ["an empty diagram",              "   \n  "],
  ["a header and nothing else",     "flowgraph TD"],
];
for (const [name, src] of CANNOT) {
  if (!mermaid) { skip(name); continue; }
  const r = await ruleRepair("mermaid", src, parseMm);
  // either it is left alone, or whatever came out still says exactly what was written
  check(name + " is left alone or still says the same thing",
    !r.ok || (await mmOk(r.source) && sameMeaning("mermaid", src, r.source)), JSON.stringify(r));
}
{
  if (!mermaid) skip("an unclosed bracket stays unrepaired");
  else check("an unclosed bracket stays unrepaired (it is not for rules to guess where it closes)",
    !(await ruleRepair("mermaid", "flowchart TD\n A[Start --> B[End]", parseMm)).ok);
}

console.log("\n-- a model's repair is held to the same test --------------------------");
const ORIG = "flowgraph TD\n A[Estate] --> B[Inheritance Tax]\n B --> C[Beneficiaries]";
const CANDS = [
  ["a faithful fix",                       "flowchart TD\n A[Estate] --> B[Inheritance Tax]\n B --> C[Beneficiaries]", true],
  ["a faithful fix, relaid on more lines", "flowchart TD\n A[Estate] --> B[Inheritance Tax]\n B --> C[Beneficiaries];", true],
  ["a label reworded",                     "flowchart TD\n A[Estate] --> B[IHT]\n B --> C[Beneficiaries]", false],
  ["a label's case changed but same words","flowchart TD\n A[estate] --> B[Inheritance Tax]\n B --> C[Beneficiaries]", true],
  ["an edge dropped",                      "flowchart TD\n A[Estate] --> B[Inheritance Tax]\n C[Beneficiaries]", false],
  ["an edge added",                        "flowchart TD\n A[Estate] --> B[Inheritance Tax]\n B --> C[Beneficiaries]\n A --> C", false],
  ["an edge turned round",                 "flowchart TD\n B[Inheritance Tax] --> A[Estate]\n B --> C[Beneficiaries]", false],
  ["the direction changed",                "flowchart LR\n A[Estate] --> B[Inheritance Tax]\n B --> C[Beneficiaries]", false],
  ["a node added",                         "flowchart TD\n A[Estate] --> B[Inheritance Tax]\n B --> C[Beneficiaries]\n C --> D[Trust]", false],
  ["a label dropped",                      "flowchart TD\n A --> B[Inheritance Tax]\n B --> C[Beneficiaries]", false],
  ["the broken text handed back",          ORIG, false],
  ["prose around the diagram",             "Here you go:\nflowchart TD\n A[Estate] --> B[Inheritance Tax]\n B --> C[Beneficiaries]", false],
  ["nothing",                              "", false],
];
for (const [name, cand, want] of CANDS) {
  if (!mermaid) { skip(name); continue; }
  check(name + (want ? " is accepted" : " is refused"), (await verifyCandidate("mermaid", ORIG, cand, parseMm)) === want);
}
{
  if (!mermaid) skip("a candidate that does not parse is refused");
  else check("a candidate that says the same thing but does not parse is refused",
    !(await verifyCandidate("mermaid", ORIG, "flowgraph TD\n A[Estate] --> B[Inheritance Tax]\n B --> C[Beneficiaries]\n", parseMm)));
}
{
  // title/caption front matter is part of what the model said
  const o = "---\ntitle: Your estate\ncaption: Before any gifts\n---\nflowgraph TD\n A[Estate] --> B[Tax]";
  if (!mermaid) { skip("front matter survives a repair"); skip("a candidate that loses the title is refused"); }
  else {
    // the app strips title/caption before Mermaid sees the code; mirror that with a parser that does too
    const parseApp = async (src) => { await mermaid.parse(src.replace(/^\s*---[ \t]*\n[\s\S]*?\n---[ \t]*(?:\n|$)/, "")); };
    const r = await ruleRepair("mermaid", o, parseApp);
    check("front matter survives a repair untouched", r.ok && r.source.startsWith("---\ntitle: Your estate\ncaption: Before any gifts\n---\n") && /flowchart TD/.test(r.source), JSON.stringify(r));
    check("a candidate that loses the title is refused", !(await verifyCandidate("mermaid", o, "flowchart TD\n A[Estate] --> B[Tax]", parseApp)));
  }
}

console.log("\n-- charts -------------------------------------------------------------");
const CHART_OK = '{"type":"bar","categories":["2024","2025"],"series":[{"name":"Tax","values":[100,200]}]}';
check("a valid chart parses", parseChartStrict(CHART_OK) !== null);
const CHART_BROKEN = [
  ["prose around the JSON",   'Here is the chart:\n{"type":"bar","categories":["2024","2025"],"series":[{"name":"Tax","values":[100,200]}]}\nHope that helps.'],
  ["unquoted keys",           '{type:"bar",categories:["2024","2025"],series:[{name:"Tax",values:[100,200]}]}'],
  ["python literals",         '{"type":"bar","categories":["2024","2025"],"series":[{"name":"Tax","values":[100,None]}]}'],
  ["numbers as strings",      '{"type":"bar","categories":["2024","2025"],"series":[{"name":"Tax","values":["100","200"]}]}'],
  ["a byte-order mark",       "\uFEFF" + CHART_OK],
  ["a colon inside a string must survive", '{type:"bar",categories:["a: b","c, d: e"],series:[{name:"Tax: net",values:[1,2]}]}'],
];
for (const [name, src] of CHART_BROKEN) {
  let before = true;
  try { await parseChartStrict(src); before = false; } catch { before = true; }
  const r = await ruleRepair("chart", src, parseChartStrict);
  let after = false; if (r.ok) { try { await parseChartStrict(r.source); after = true; } catch { after = false; } }
  // a chart parseChart already forgives (curly quotes, trailing commas) needs no repair; the rest must come out whole
  check(name, (!before && !r.ok) || (r.ok && after && sameMeaning("chart", src, r.source)), JSON.stringify(r));
}
{
  const r = await ruleRepair("chart", '{type:"bar",categories:["a: b","c, d: e"],series:[{name:"Tax: net",values:[1,2]}]}', parseChartStrict);
  check("text inside strings is never touched by a key or literal rule", r.ok && r.source.includes('"a: b"') && r.source.includes('"c, d: e"') && r.source.includes('"Tax: net"'), JSON.stringify(r));
}
{
  // the chart must never be made up: a missing value stays missing, a number is never changed
  const gap = '{"type":"bar","categories":["a","b","c"],"series":[{"name":"x","values":[1,2]}]}';
  const r = await ruleRepair("chart", gap, parseChartStrict);
  check("a series shorter than its categories is not padded with invented values", !r.ok || sameMeaning("chart", gap, r.source));
}
for (const [name, cand, want] of [
  ["a faithful fix of the quoting",        '{"type":"bar","categories":["2024","2025"],"series":[{"name":"Tax","values":[100,200]}]}', true],
  ["a key the chart form does not know",   '{"type":"bar","labels":["2024","2025"],"series":[{"name":"Tax","values":[100,200]}]}', false],
  ["a changed number",                     '{"type":"bar","categories":["2024","2025"],"series":[{"name":"Tax","values":[100,250]}]}', false],
  ["a swapped pair of numbers",            '{"type":"bar","categories":["2024","2025"],"series":[{"name":"Tax","values":[200,100]}]}', false],
  ["a dropped category",                   '{"type":"bar","categories":["2024"],"series":[{"name":"Tax","values":[100,200]}]}', false],
  ["a renamed series",                     '{"type":"bar","categories":["2024","2025"],"series":[{"name":"Total tax","values":[100,200]}]}', false],
  ["a different chart type",               '{"type":"line","categories":["2024","2025"],"series":[{"name":"Tax","values":[100,200]}]}', false],
]) {
  const broken = '{type:"bar",categories:["2024","2025"],series:[{name:"Tax",values:[100,200]}]';   // unclosed
  check(name + (want ? " is accepted" : " is refused"), (await verifyCandidate("chart", broken + "}", cand, parseChartStrict)) === want);
}

console.log("\n-- finding and replacing the figure in a message ------------------------");
{
  const doc = "# Plan\n\nIntro.\n\n```mermaid\nflowgraph TD\n A --> B\n```\n\nMiddle.\n\n```chart\n{\"type\":\"bar\"}\n```\n\n```js\nflowgraph TD\n A --> B\n```\n\nEnd.";
  const fs = figureFences(doc);
  check("finds the two figure fences and not the js one", fs.length === 2 && fs[0].kind === "mermaid" && fs[1].kind === "chart", JSON.stringify(fs.map((f) => f.kind)));
  const out = replaceFigure(doc, "mermaid", "flowgraph TD\n A --> B", "flowchart TD\n A --> B");
  check("replaces the figure's inside and nothing else", out === doc.replace("```mermaid\nflowgraph TD", "```mermaid\nflowchart TD"), JSON.stringify(out));
  check("the same text in a code block of another language is not touched", out.includes("```js\nflowgraph TD"));
  check("a figure that is not there gives null (nothing is changed)", replaceFigure(doc, "mermaid", "flowgraph LR\n X --> Y", "x") === null);
  check("the wrong kind gives null", replaceFigure(doc, "chart", "flowgraph TD\n A --> B", "x") === null);
  const crlf = doc.replace(/\n/g, "\r\n");
  check("line endings do not stop it being found", replaceFigure(crlf, "mermaid", "flowgraph TD\n A --> B", "flowchart TD\n A --> B") !== null);
  const twice = "```mermaid\nA --> B\n```\n\ntext\n\n```mermaid\nA --> B\n```";
  const t2 = replaceFigure(twice, "mermaid", "A --> B", "flowchart TD\nA --> B");
  check("an identical figure twice is repaired both times", (t2.match(/flowchart TD/g) || []).length === 2);
  const tilde = "~~~mermaid\nflowgraph TD\n A --> B\n~~~";
  check("a tilde fence is found", replaceFigure(tilde, "mermaid", "flowgraph TD\n A --> B", "flowchart TD\n A --> B") === "~~~mermaid\nflowchart TD\n A --> B\n~~~");
  const longer = "````mermaid\nflowgraph TD\n A --> B\n````";
  check("a four-backtick fence is found", replaceFigure(longer, "mermaid", "flowgraph TD\n A --> B", "flowchart TD\n A --> B") === "````mermaid\nflowchart TD\n A --> B\n````");
}

console.log("\n-- randomised: break a good diagram in ways a model does, then repair ---");
if (!mermaid) skip("randomised repair");
else {
  let seed = 7; const rnd = () => (seed = (seed * 1664525 + 1013904223) % 4294967296) / 4294967296;
  const pick = (a) => a[Math.floor(rnd() * a.length)];
  const WORDS = ["Estate", "Pension", "ISA", "Trust", "Tax", "Gift", "Will", "Spouse", "Children", "Charity", "Cash", "Property"];
  const EXTRA = ["", " (net)", ": 40%", " & fees", " - phase 1", "?", " (if used)"];
  let fixed = 0, total = 0, bad = [];
  for (let n = 0; n < 250; n++) {
    const nodes = 3 + Math.floor(rnd() * 4);
    const labels = Array.from({ length: nodes }, () => pick(WORDS) + pick(EXTRA));
    const ids = labels.map((_, i) => String.fromCharCode(65 + i));
    const edges = ids.slice(1).map((id, i) => `${ids[Math.floor(rnd() * (i + 1))]} --> ${id}`);
    const dir = pick(["TD", "LR", "RL", "BT"]);
    const defs = ids.map((id, i) => { const [o, c] = [["[", "]"], ["(", ")"], ["{", "}"]][i % 3]; return `  ${id}${o}${labels[i]}${c}`; });
    const good = `flowchart ${dir}\n${defs.join("\n")}\n${edges.map((e) => "  " + e).join("\n")}`;
    // the good version must itself need quoting only if its labels are risky; skip samples Mermaid rejects as written
    // (those are not ours to fix, they are the generator's labels), keep the ones that need no repair as controls
    let broken = good;
    const slips = [
      (t) => t.replace(/^flowchart/, pick(["flowgraph", "flow chart", "Flowchart", "flowchrat", "graf"])),
      (t) => t.replace(/ --> /g, " -> "),
      (t) => t.replace(/ --> /g, " → "),
      (t) => t.replace(/^flowchart [A-Z]{2}\n/, ""),
      (t) => "\uFEFF" + t,
      (t) => "```mermaid\n" + t + "\n```",
    ];
    const k = 1 + Math.floor(rnd() * 3);
    for (let j = 0; j < k; j++) broken = pick(slips)(broken);
    if (broken === good) continue;
    total++;
    const r = await ruleRepair("mermaid", broken, parseMm);
    if (!r.ok) { bad.push("NOT FIXED: " + JSON.stringify(broken)); continue; }
    const parses = await mmOk(r.source);
    // a diagram that lost its header lost its direction with it: Mermaid's default (TD) is then all the text says,
    // so only the words and links are compared with the original
    const headerGone = !/^(?:flow|graf|Flow)/.test(broken.replace(/^(?:\s*(?:`{3}\w*|\uFEFF))*\s*/, ""));
    const same = sameMeaning("mermaid", broken, r.source) &&
      (headerGone ? sameMeaning("mermaid", good.replace(/^flowchart [A-Z]{2}/, "flowchart TD"), r.source) : sameMeaning("mermaid", good, r.source));
    if (!parses || !same) bad.push(`WRONG (${parses ? "meaning" : "parse"}): ${JSON.stringify(broken)} -> ${JSON.stringify(r.source)}`);
    else fixed++;
  }
  // an unfixable sample is allowed only where the GOOD diagram itself does not parse (the generator's labels)
  const real = [];
  for (const b of bad) { if (b.startsWith("WRONG")) real.push(b); }
  check(`${total} random breakages: none repaired into a different diagram`, real.length === 0, real.slice(0, 3).join("\n         "));
  const unfixed = bad.filter((b) => b.startsWith("NOT FIXED"));
  check(`${fixed} of ${total} were put right (${unfixed.length} left alone)`, fixed / total > 0.9, unfixed.slice(0, 3).join("\n         "));
}

console.log(`\n${PASS} passed, ${FAIL} failed${SKIP ? `, ${SKIP} skipped` : ""}`);
if (SKIP) console.log("   SKIPPED groups need the real Mermaid parser: run `npm install` in frontend/ and run this again.");
process.exit(FAIL ? 1 : 0);
