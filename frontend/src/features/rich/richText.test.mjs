// richText: a table that is still a table-shaped paragraph after repair is NOT left as
// a run-on paragraph; it becomes a "broken-table" block that keeps the original lines.
// Run:  node src/features/rich/richText.test.mjs   (from frontend/)
import { toBlocks, lexDoc } from "./richText.js";

let passed = 0, failed = 0;
const check = (name, ok, why = "") => { (ok ? passed++ : failed++); console.log((ok ? "  ok   " : "  FAIL ") + name + (ok ? "" : "\n         " + why)); };

const STUCK = "| a |---| b";                           // too little to repair, plainly table-shaped
{
  const b = toBlocks(STUCK, false);
  check("a table-shaped paragraph that cannot be repaired becomes a broken-table block",
        b.length === 1 && b[0].type === "broken-table", JSON.stringify(b));
  check("…and keeps the model's text exactly", b[0] && b[0].raw === STUCK, JSON.stringify(b));
  // while streaming, the last paragraph goes to the ordinary HTML path (which needs a
  // browser's DOM for DOMPurify; in Node that path throws, which proves it was taken)
  let wentToHtml = false;
  try { const s = toBlocks(STUCK, true); wentToHtml = !s.some((x) => x.type === "broken-table"); }
  catch { wentToHtml = true; }
  check("…but waits while the reply is still arriving (the last paragraph may be half a table)", wentToHtml);
}
{
  const t = "| H1 | H2 |\n|---|\n| a | b |\n| c | d |";
  const toks = lexDoc(t, false);
  check("a repairable table reaches the parser as a table", toks.some((k) => k.type === "table"), toks.map((k) => k.type).join());
}
{
  let threw = false;
  try { lexDoc(null); lexDoc(undefined); lexDoc(""); lexDoc(42); } catch { threw = true; }
  check("lexDoc takes null, empty and odd input", !threw);
}
console.log(`\n${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
