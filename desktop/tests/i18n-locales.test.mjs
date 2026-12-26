// Every locale file says everything English says. A key missing from a locale
// falls back to English on screen, silently, so a string added to en.json alone
// would leave one English line in an otherwise translated page. This compares
// each ui/app/locales/<code>.json with en.json, and the list in i18n.ts with
// the files, so a new language is checked without touching this test.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const ROOT = new URL("../../ui/app/", import.meta.url).pathname;
const DIR = join(ROOT, "locales");
const read = (code) => JSON.parse(readFileSync(join(DIR, `${code}.json`), "utf8"));
const CODES = readdirSync(DIR).filter((f) => f.endsWith(".json")).map((f) => f.slice(0, -5)).sort();
const OTHERS = CODES.filter((c) => c !== "en");
const en = read("en");

const PLURAL = /_(zero|one|two|few|many|other)$/;
const base = (key) => key.replace(PLURAL, "");
const isPlural = (key) => PLURAL.test(key);
const placeholders = (text) => [...new Set([...String(text).matchAll(/\{\{(\w+)\}\}/g)].map((m) => m[1]))].sort();

// The keys a locale owes. A plain key is owed as it is. A plural key is owed in
// the forms the LOCALE's grammar uses, not English's: Polish needs _few and
// _many, Japanese only _other. "Uses" means some count from 0 to 200 picks it:
// French has a _many that only an exact million reaches, which no count shown
// here is, and t() falls back to _other for it anyway.
function owed(code) {
  const rules = new Intl.PluralRules(code);
  const forms = new Set(["other"]);
  for (let n = 0; n <= 200; n++) forms.add(rules.select(n));
  const keys = new Set();
  for (const key of Object.keys(en)) {
    if (!isPlural(key)) keys.add(key);
    else for (const f of forms) keys.add(`${base(key)}_${f}`);
  }
  return keys;
}

test("there is a locale besides English to check", () => {
  assert.ok(CODES.includes("en") && OTHERS.length > 0, `locales found: ${CODES.join(", ")}`);
});

// JSON.parse keeps the last of two and drops the other without a word.
for (const code of CODES) {
  test(`${code}: no key is there twice`, () => {
    const keys = [...readFileSync(join(DIR, `${code}.json`), "utf8").matchAll(/^\s*"([^"]+)"\s*:/gm)].map((m) => m[1]);
    assert.deepEqual(keys.filter((k, i) => keys.indexOf(k) !== i), []);
  });
}

for (const code of OTHERS) {
  const dict = read(code);

  test(`${code}: no string is missing`, () => {
    const missing = [...owed(code)].filter((k) => !(k in dict));
    assert.deepEqual(missing, [], `${missing.length} key(s) in en.json with no ${code}.json entry`);
  });

  test(`${code}: no string is left over from a key English dropped`, () => {
    const known = new Set(Object.keys(en).map(base));
    const extra = Object.keys(dict).filter((k) => !known.has(base(k)));
    assert.deepEqual(extra, [], `${extra.length} key(s) in ${code}.json that en.json no longer has`);
  });

  test(`${code}: no string is empty`, () => {
    assert.deepEqual(Object.keys(dict).filter((k) => typeof dict[k] !== "string" || !dict[k].trim()), []);
  });

  // A renamed or dropped {{placeholder}} prints nothing where the value goes.
  test(`${code}: every string keeps English's placeholders`, () => {
    const wrong = [];
    for (const key of Object.keys(dict)) {
      // A plural form English lacks (_few) is compared with English's _other.
      const source = en[key] ?? en[`${base(key)}_other`];
      if (source == null) continue;
      const want = placeholders(source), got = placeholders(dict[key]);
      // A singular form may spell the number out ("un fichier") and drop count.
      const lenient = isPlural(key) ? want.filter((p) => p !== "count") : want;
      const unknown = got.filter((p) => !want.includes(p));
      const lost = lenient.filter((p) => !got.includes(p));
      if (unknown.length || lost.length) wrong.push(`${key}: wants {{${want.join("}} {{")}}}, has {{${got.join("}} {{")}}}`);
    }
    assert.deepEqual(wrong, []);
  });
}

// A locale file nobody registered is never offered; a registered code with no
// file does not build.
test("i18n.ts lists exactly the locale files", () => {
  const src = readFileSync(join(ROOT, "i18n.ts"), "utf8");
  const listed = [...src.matchAll(/\{\s*code:\s*'([\w-]+)'/g)].map((m) => m[1]).sort();
  const imported = [...src.matchAll(/from "\.\/locales\/([\w-]+)\.json"/g)].map((m) => m[1]).sort();
  assert.deepEqual(listed, CODES, "LOCALES in i18n.ts");
  assert.deepEqual(imported, CODES, "imports in i18n.ts");
});

// Settings names each interface language in the current one ("French").
test("every locale names every interface language", () => {
  const missing = [];
  for (const code of CODES) {
    const dict = read(code);
    for (const other of CODES) if (!dict[`lang.${other}`]) missing.push(`${code}.json: lang.${other}`);
  }
  assert.deepEqual(missing, []);
});
