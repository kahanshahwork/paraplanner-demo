// Run: node src/features/compliance/compliance.test.mjs
import { readFileSync } from "node:fs";
let src = readFileSync(new URL("./compliance.js", import.meta.url), "utf8")
  .replace(/import \{ count \} from [^\n]+/, 'const count = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;');
const m = await import("data:text/javascript," + encodeURIComponent(src));
let bad = 0;
const ok = (n, v, d = "") => { if (!v) bad++; console.log((v ? "  ok   " : "  FAIL ") + n + (v ? "" : "  " + JSON.stringify(d))); };
const e = (id, status, severity = "none", x = {}) => ({ entry_id: id, obligation_id: `CO-${id}`, title: `Title ${id}`, applies: true, status, severity,
  evidence: [], source_reference: "s 1", finding: "Shown | here", ...x });
const ledger = [e("e1", "fail", "minor"), e("e2", "not_demonstrated", "critical"), e("e3", "pass"), e("e4", "adviser_to_confirm"), e("e5", "not_checked"),
  e("e6", "fail", "material", { applies: false }), e("e7", "conflicted", "none")];
const result = { ledger, coverage: { obligations_considered: 7 }, source_trace: [{ item: "Fee", outcome: "no_source_found" }, { outcome: "traced" }],
  good_to_have: [{ practice: "Summary", what_it_would_add: "Clarity" }], best_practice: [], inputs_not_seen: [] };
const s = m.sortLedger(ledger);
ok("worst first, and an ungraded finding is still shown", s.fix.map((g) => g.id).join() === "critical,minor,none", s.fix);
ok("a requirement that does not apply is never something to fix", s.fixCount === 3 && s.notApplicable.length === 1);
ok("every entry lands in exactly one place", s.fixCount + s.confirm.length + s.unchecked.length + s.acknowledged.length + s.met.length + s.notApplicable.length === 7);
const h = m.headline(result, s);
ok("the headline is counts", h === "3 things to fix, 1 for the adviser to confirm, 1 that could not be checked and 1 figure without a clear source.", h);
ok("suggestions are not in the headline", !/good|practice|suggest/i.test(h));
const clean = { ...result, ledger: [e("e3", "pass")], source_trace: [], coverage: { obligations_considered: 1 } };
ok("a clean result still gives no verdict", !/complian|passed/i.test(m.headline(clean, m.sortLedger(clean.ledger))));
const acks = [{ review_id: "r1", entry_id: "e2", by: "Priya", at: "2026-12-22T00:00:00Z", reason: "Paper file" }];
const a = m.sortLedger(ledger, acks, "r1");
ok("an acknowledged finding moves, and keeps its status and severity", a.acknowledged[0].status === "not_demonstrated" && a.acknowledged[0].severity === "critical" && a.fixCount === 2);
ok("an acknowledgement made on another review hides nothing here", m.sortLedger(ledger, acks, "r2").fixCount === 3);
const md = m.reportToMarkdown({ rec: { result, documents: [{ doc_id: "D0", name: "SoA.docx" }], acknowledgements: acks, review_id: "r1", by: "Priya", as_at: "2026-12-22", supplied: "part" },
  clientName: "Morgan", caseName: "Retirement", when: "today" });
ok("the Word report has the note, the acknowledgement and every requirement", md.includes(m.NOTE) && md.includes("Paper file") && md.includes("## Everything checked (7)"));
ok("a bar in the text cannot break a table", md.includes("Shown \\| here"));
ok("good to have is its own section, marked as not a finding", /## Good to have \(1\)\n\nSuggestions only/.test(md));
console.log(bad ? `\n${bad} failed` : "\nall passed");
process.exit(bad ? 1 : 0);
