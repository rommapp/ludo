// Every string the interface shows goes through t() (ui/app/i18n.ts). This
// reads the UI sources for the shapes a forgotten literal takes: English text
// between JSX tags, a string given straight to a label-like prop, a toast
// title or body written in place. Names that are the same in every language
// are allowed; anything else is a string to move into the locale files.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const ROOT = new URL("../../ui/app/", import.meta.url).pathname;
const SKIP_FILES = new Set(["i18n.ts"]);
// Proper nouns, acronyms and glyphs that stay as they are in every locale.
const ALLOWED = /^(Ludo|RomM|Steam|RetroArch|RetroDECK|Eden|BIOS|DLC|PDF|GitHub|Flathub|CRC|MD5|SHA1|SHA-1|RA|NAND|QR|URL|L1|R1|L1 R1|A|B|X|Y|OK|v\d.*|[\d\s.,:%·→—…-]+)$/;
// Code that a ">" happens to precede: a generic after an arrow, a call.
const CODE = /^(Promise|Array|Record|Set|Map|Partial|Readonly|Ref|React)\b|[()]/;

function* files(dir) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) yield* files(p);
    else if (/\.tsx?$/.test(name) && !SKIP_FILES.has(name)) yield p;
  }
}

// Comments carry English by design; strip them before looking.
function code(src) {
  // Replaced by blanks of the same length, so line numbers stay those of the file.
  const blank = (m) => m.replace(/[^\n]/g, " ");
  return src.replace(/\/\*[\s\S]*?\*\//g, blank).replace(/(^|[^:'"`])(\/\/.*)$/gm, (_, a, b) => a + blank(b));
}

const findings = [];
for (const file of files(ROOT)) {
  const src = code(readFileSync(file, "utf8"));
  const rel = relative(ROOT, file);
  const lineOf = (index) => src.slice(0, index).split("\n").length;
  const report = (m, at) => findings.push(`${rel}:${lineOf(at)}: ${m.replace(/\s+/g, " ").trim().slice(0, 90)}`);
  // Text between tags: ">Save folder<", ">Fix<". Code between tags ("> 0 &&",
  // "> void;") has no capitalised word at its start.
  for (const m of src.matchAll(/>\s*([A-Z][a-z]+(?:[^<>{}]*))</g)) {
    const text = m[1].trim();
    if (!ALLOWED.test(text) && !CODE.test(text) && /[a-z]/.test(text)) report(text, m.index);
  }
  // A literal handed to a label-like prop, with or without braces.
  for (const m of src.matchAll(/(?<![\w-])(?:label|title|subtitle|message|placeholder|okHint|description|onOKActionDescription|onCancelActionDescription|onSecondaryActionDescription|onOptionsActionDescription)=\{?\s*(['"])([A-Z][^'"]{1,})\1/g)) {
    if (!ALLOWED.test(m[2])) report(`${m[2]} (prop)`, m.index);
  }
  // A toast written in place.
  for (const m of src.matchAll(/toast\(\{[^}]*?\b(?:title|body):\s*(['"])([A-Z][^'"]{2,})\1/g)) {
    if (!ALLOWED.test(m[2])) report(`${m[2]} (toast)`, m.index);
  }
}

test("no English literal is left in the interface's sources", () => {
  assert.deepEqual(findings, [], `${findings.length} literal(s) to move into ui/app/locales:\n  ${findings.join("\n  ")}`);
});
