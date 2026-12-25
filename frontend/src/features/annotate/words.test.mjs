import { fresh, plain, points, tidy } from "./words.js";

let pass = 0, fail = 0;
const check = (name, ok, got) => { console.log(`${ok ? "  ok " : "  FAIL "} ${name}${ok ? "" : `  ${JSON.stringify(got)}`}`); if (ok) pass += 1; else fail += 1; };

let t = plain("XY-CALC-007: no balance is held (behavior: open_item)");
check("a rule code and an instruction are taken out", t === "No balance is held", t);
t = plain("member_balance_date — not held (see f12), so CO-AB-3 cannot be met");
check("field names and pointers become words", t === "Member balance date — not held, so this requirement cannot be met", t);
t = plain("see f2 for the trust deed", { f2: "Trust deed missing" });
check("a pointer names the query it means", t === "See the query “Trust deed missing” for the trust deed", t);
t = plain('Write to jo_lee@example.com about FF_Lee_2024.pdf and the line "keep_this_name"');
check("emails, files and quoted words are left alone", t === 'Write to jo_lee@example.com about FF_Lee_2024.pdf and the line "keep_this_name"', t);
check("ordinary words with hyphens and figures stay", plain("The COVID-19 relief of $1,000.50 ended.") === "The COVID-19 relief of $1,000.50 ended.");
let p = points("The fee is $698.61 a year. It is paid by Dr. Lee, e.g. by card. Is that right? Yes.");
check("one point to a sentence, figures and short forms kept whole", p.length === 4 && p[1].startsWith("It is paid by Dr. Lee, e.g. by card."), p);
p = points("- first\n- second");
check("points already written are kept", p.join("|") === "first|second", p);
const seen = new Set();
fresh(["The balance has no date."], seen);
check("a thing is said once", fresh(["the balance has no date", "Ask the fund."], seen).join() === "Ask the fund.");
const r = tidy({ findings: [{ finding_id: "f1", title: "a_b missing", quote: "a_b", missing_items: ["trust_deed"] }] });
check("readable fields of a record are made plain, quotes are not",
  r.findings[0].title === "A b missing" && r.findings[0].missing_items[0] === "Trust deed" && r.findings[0].quote === "a_b", r);
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
