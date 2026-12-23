import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import { marked } from "marked";
import { applyEdits, blocks, toMarkdown } from "./editSource.js";

let passed = 0, failed = 0;
const test = (name, fn) => { try { fn(); passed++; console.log("  ok  ", name); } catch (e) { failed++; console.log("  FAIL", name, e.message); } };
const doc = "# Title\n\nFirst **bold** line\nsecond line.\n\n- one\n- two\n\n| A | B |\n|---|---|\n| 1 | x<br>y |\n\n```chart\n{\"a\":1}\n```\n\n> note\n";
const typed = (inner) => new JSDOM(`<div>${inner}</div>`).window.document.body.firstChild;
const all = () => blocks(doc).flatMap((b) => (b.rows ? b.rows.flat().map((seg) => ({ b, seg })) : b.seg ? [{ b, seg: b.seg }] : []));
const change = (words, html) => { const s = all().find((x) => x.seg.text === words); return applyEdits(doc, [{ block: s.b, seg: s.seg, text: toMarkdown(typed(html), s.seg.cell) }]); };

test("every stretch is found where it sits", () => {
  assert.deepEqual(all().map((x) => x.seg.text), ["Title", "First **bold** line\nsecond line.", "one", "two", "A", "B", "1", "x<br>y", "note"]);
});
test("untouched text is character for character the same", () => assert.equal(applyEdits(doc, []), doc));
test("an edit changes only its own stretch", () => assert.equal(change("two", "<b>two</b> more"), doc.replace("- two", "- **two** more")));
test("words read back as they were written", () => {
  const s = "First **bold** and *slanted* line";
  assert.equal(toMarkdown(typed(marked.parseInline(s))), s);
});
test("a new line in a list makes a new item", () => assert.ok(change("one", "one<br>half").includes("- one\n- half\n- two")));
test("a table cell keeps its line breaks", () => assert.ok(change("x<br>y", "x<br>z | w").includes("| 1 | x<br>z \\| w |")));
test("an emptied line is removed", () => assert.ok(!change("two", "").includes("- two")));
test("typed stars stay stars", () => assert.equal(toMarkdown(typed("5 * 3")), "5 \\* 3"));
console.log(`\n${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
