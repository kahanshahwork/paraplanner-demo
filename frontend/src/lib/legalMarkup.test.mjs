// node src/lib/legalMarkup.test.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const { parseBlocks, parseInline } = await import(pathToFileURL(join(here, "legalMarkup.js")).href);

let pass = 0, fail = 0;
const check = (name, cond, detail = "") => {
  if (cond) pass++; else fail++;
  console.log((cond ? "  ok   " : "  FAIL ") + name + (!cond && detail ? "  — " + detail : ""));
};

console.log("\n-- the pieces");
let b = parseBlocks("## 1. About\n\nFirst line\nsecond line\n\n- one\n- two\n\n1. a\n2. b\n");
check("a heading", b[0].type === "h2" && b[0].text === "1. About");
check("a paragraph keeps its line break", b[1].type === "p" && b[1].text === "First line\nsecond line");
check("bullets", b[2].type === "ul" && b[2].items.join() === "one,two");
check("numbered items", b[3].type === "ol" && b[3].items.join() === "a,b");
check("nothing else", b.length === 4);

b = parseBlocks("| A | B |\n| --- | --- |\n| 1 | two words |\n| 3 | 4 |\n");
check("a table has a head and rows", b[0].type === "table" && b[0].head.join() === "A,B" && b[0].rows.length === 2);
check("the rule line is not a row", !b[0].rows.some((r) => r[0] === "---"));
check("cells are trimmed", b[0].rows[0][1] === "two words");
b = parseBlocks("| x | y |\n| 1 | 2 |");
check("a table without a rule line has no head", b[0].head === null && b[0].rows.length === 2);

b = parseBlocks("2.1 A clause. And 3. not a list start\n8.9 Contact.");
check("a clause number is not a numbered list", b.length === 1 && b[0].type === "p");
b = parseBlocks("Windows\r\nline\r\n");
check("Windows line ends", b[0].text === "Windows\nline");
check("empty and missing text", parseBlocks("").length === 0 && parseBlocks(null).length === 0);

console.log("\n-- inline");
let r = parseInline("a **bold** and *italic* end");
check("bold and italic", r.map((x) => x.t).join() === "text,b,text,i,text" && r[1].v === "bold" && r[3].v === "italic");
r = parseInline("5 * 3 and 2*4 stay as they are, **unclosed");
check("stray stars stay text", r.length === 1 && r[0].t === "text");
r = parseInline("**© 2026 Kahan Shah and Meet Patel.**");
check("a whole bold line", r.length === 1 && r[0].t === "b");
r = parseInline("");
check("empty", r.length === 0);

console.log("\n-- safe by construction");
b = parseBlocks("<script>alert(1)</script>\n\n- <img src=x onerror=alert(1)>");
check("tags stay text", b[0].text === "<script>alert(1)</script>" && b[1].items[0].startsWith("<img"));
check("the parser never builds HTML", !readFileSync(join(here, "legalMarkup.js"), "utf8").includes("innerHTML"));
const ui = readFileSync(join(here, "..", "features", "auth", "LegalNotice.jsx"), "utf8");
check("the screen never uses dangerouslySetInnerHTML", !ui.includes("dangerouslySetInnerHTML"));

console.log("\n-- the bundled policy itself");
const policy = readFileSync(join(here, "..", "..", "..", "backend", "app", "legal", "terms.md"), "utf8");
const title = policy.split("\n")[0];
const blocks = parseBlocks(policy.split("\n").slice(1).join("\n"));
const heads = blocks.filter((x) => x.type === "h2").map((x) => x.text);
check("it has a title", title.trim() === "ParaIQ Copyright and Privacy Policy", title);
check("eight parts, in order", heads.length === 8 && heads.every((h, i) => h.startsWith(`${i + 1}.`)), heads.join(" | "));
const tables = blocks.filter((x) => x.type === "table");
check("two tables, each cell-complete", tables.length === 2
  && tables.every((t) => t.head && t.rows.every((row) => row.length === t.head.length)));
check("eleven prohibited acts", blocks.find((x) => x.type === "ol")?.items.length === 11);
check("fits the Worker's 60,000 character limit", policy.length < 60000, String(policy.length));
check("no square-bracket placeholders left", !/\[[^\]\n]{1,60}\]/.test(policy));

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
