import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";

const [dist, frontend] = process.argv.slice(2).map((p) => path.resolve(p));
const req = createRequire(path.join(frontend, "package.json"));
const { parseAst } = await import(pathToFileURL(req.resolve("rolldown/parseAst")).href);

function walk(node, out) {
  if (!node || typeof node !== "object") return;
  if (Array.isArray(node)) { for (const n of node) walk(n, out); return; }
  if (node.type === "Literal" && typeof node.value === "string") out.push(node.value);
  else if (node.type === "TemplateElement" && node.value) out.push(node.value.cooked ?? node.value.raw ?? "");
  for (const k of Object.keys(node)) {
    if (k === "type" || k === "start" || k === "end") continue;
    walk(node[k], out);
  }
}

function files(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = path.join(dir, e.name);
    return e.isDirectory() ? files(p) : p.endsWith(".js") ? [p] : [];
  });
}

const result = {};
for (const f of files(dist)) {
  try {
    const out = [];
    walk(parseAst(fs.readFileSync(f, "utf8")), out);
    result[path.relative(dist, f).split(path.sep).join("/")] = out.filter((s) => s.length > 2);
  } catch (e) {
    result[path.relative(dist, f).split(path.sep).join("/")] = ["__unparsed__ " + e.message];
  }
}
process.stdout.write(JSON.stringify(result));
