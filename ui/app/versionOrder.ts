// Which version of a multi-version game the page lists first and opens on.
// Plain functions, no imports, so the unit tests can load this file directly.

/** Settings ▸ Region order as ranks: lower-cased name → position. */
export function regionRanks(order: string[] | undefined | null): Record<string, number> {
  return Object.fromEntries((order || []).map((n, i) => [String(n).toLowerCase(), i]));
}

/** A version's rank: its best-ranked region ("USA, Europe" ranks as its better
 *  one). Regions missing from the order, and versions with none, go last. */
export function regionRank(region: string, ranks: Record<string, number>): number {
  const names = region.split(',').map((n) => n.trim().toLowerCase()).filter(Boolean);
  return Math.min(1e6, ...names.map((n) => ranks[n] ?? 1e5));
}

/** Regions whose releases are in one language and carry no language tag:
 *  "(France)" is French. The engine's LANGUAGE_REGIONS, for the same answer
 *  on both sides. */
const LANGUAGE_REGIONS: Record<string, string[]> = {
  fr: ['france', 'canada'], en: ['usa', 'england', 'australia', 'new zealand', 'americas'],
  de: ['germany'], it: ['italy'], es: ['spain'], pt: ['portugal', 'brazil'],
  nl: ['holland', 'netherlands'], ja: ['japan'], ko: ['korea'], zh: ['china', 'taiwan', 'hong kong'],
  sv: ['sweden'], no: ['norway'], da: ['denmark'], fi: ['finland'], pl: ['poland'], ru: ['russia'],
  cs: ['czech republic'], hu: ['hungary'], el: ['greece'], tr: ['turkey'],
};

/** The names RomM has been seen to send instead of a language's code; the
 *  engine's LANGUAGE_NAMES. The first is the one shown. */
const LANGUAGE_NAMES: Record<string, string[]> = {
  fr: ['French', 'Français'], en: ['English'], de: ['German', 'Deutsch'], it: ['Italian', 'Italiano'],
  es: ['Spanish', 'Español'], pt: ['Portuguese', 'Português'], nl: ['Dutch', 'Nederlands'], ja: ['Japanese'],
  ko: ['Korean'], zh: ['Chinese'], sv: ['Swedish'], no: ['Norwegian'], da: ['Danish'], fi: ['Finnish'],
  pl: ['Polish'], ru: ['Russian'], cs: ['Czech'], hu: ['Hungarian'], el: ['Greek'], tr: ['Turkish'],
};
const CODE_BY_NAME: Record<string, string> = Object.fromEntries(
  Object.entries(LANGUAGE_NAMES).flatMap(([c, names]) => names.map((n) => [n.toLowerCase(), c])));
const REGIONS_IMPLYING_A_LANGUAGE = new Set(Object.values(LANGUAGE_REGIONS).flat());

export function languageName(code: string): string {
  return LANGUAGE_NAMES[(code || '').toLowerCase()]?.[0] || code;
}

const langCode = (l: string) => { const w = l.trim().toLowerCase(); return CODE_BY_NAME[w] || w; };

/** Does a version speak `lang` (a code such as "fr")? From its language tags
 *  ("En,Fr,De" as codes, or RomM's names), else from a region that implies
 *  the language. */
export function speaks(lang: string, langs: string[], region: string): boolean {
  const code = (lang || '').toLowerCase();
  if (!code) return false;
  if (langs.some((l) => langCode(l) === code)) return true;
  const implied = LANGUAGE_REGIONS[code] || [];
  return region.split(',').some((r) => implied.includes(r.trim().toLowerCase()));
}

/** The language tags and region tags of a filename: "G (Europe) (En,Fr)". */
function fileTags(file: string): { langs: string[]; regions: string[] } {
  const out = { langs: [] as string[], regions: [] as string[] };
  for (const m of (file || '').matchAll(/\(([^)]+)\)/g)) {
    const items = m[1].split(',').map((x) => x.trim().toLowerCase()).filter(Boolean);
    if (items.length && items.every((x) => /^[a-z]{2}$/.test(x))) out.langs.push(...items);
    else out.regions.push(...items.filter((x) => REGIONS_IMPLYING_A_LANGUAGE.has(x)));
  }
  return out;
}

/** What a game's versions say about `lang`, taken together: a game with any
 *  version that speaks it is 'yes'; one whose versions name languages or
 *  one-language regions, none of them this one, is 'no'; one that says
 *  nothing about languages at all is 'unknown', which is most old
 *  cartridges, and what the filter's middle setting keeps. Read from the
 *  union the backend sends when the other versions add to the tile's own
 *  (all_languages / all_regions), else from the tile's own, then from every
 *  version's filename. */
export function gameLanguage(lang: string, game: {
  languages?: string[]; regions?: string[]; all_languages?: string[]; all_regions?: string[];
  file_name?: string; sibling_roms?: { fs_name_no_ext?: string }[];
}): 'yes' | 'no' | 'unknown' {
  const code = (lang || '').toLowerCase();
  if (!code) return 'unknown';
  const langs = [...(game.all_languages ?? game.languages ?? [])];
  const regions = [...(game.all_regions ?? game.regions ?? [])];
  for (const f of [game.file_name || '', ...(game.sibling_roms || []).map((s) => s.fs_name_no_ext || '')]) {
    const t = fileTags(f);
    langs.push(...t.langs); regions.push(...t.regions);
  }
  if (speaks(code, langs, regions.join(','))) return 'yes';
  const known = langs.length > 0 || regions.some((r) => REGIONS_IMPLYING_A_LANGUAGE.has(r.trim().toLowerCase()));
  return known ? 'no' : 'unknown';
}

/** A version's rank with a preferred language: the versions that speak it
 *  come first, in region order; the others follow, in region order. Without
 *  a preferred language this is regionRank. */
export function versionRank(region: string, langs: string[], ranks: Record<string, number>, lang: string): number {
  return (lang && !speaks(lang, langs, region) ? 1e7 : 0) + regionRank(region, ranks);
}

/** Siblings in region order. Stable, so equal ranks keep RomM's order. */
export function sortByRank<T>(items: T[], rank: (item: T) => number): T[] {
  return items.map((it, i) => [it, rank(it), i] as const)
    .sort((a, b) => a[1] - b[1] || a[2] - b[2]).map(([it]) => it);
}

/** The version the page opens on: the one last played (when it is still
 *  here), else the main one when it is here or nothing is, else the
 *  best-ranked version that is here. */
export function openingVersion(mainId: number, onDisk: number[], last: number,
  rank: (id: number) => number): number {
  if (last && onDisk.includes(last)) return last;
  if (!onDisk.length || onDisk.includes(mainId)) return mainId;
  return sortByRank(onDisk, rank)[0];
}
