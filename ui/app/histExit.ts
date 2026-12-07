// The router's stack as this plugin sees it, and how far to pop to leave.
//
// Steam's Gamepad UI history gives its current location and the action that
// produced it, but no list of entries (histSnapshot prints "(6 entries,
// action REPLACE)" and nothing more). So nav.ts records every change it
// hears, and this is the record: which entries, which one is current. Pure
// functions, no imports, so the unit tests load this file directly.
export type Entry = { key: string; path: string };
export type Shadow = { entries: Entry[]; index: number };

export function emptyShadow(): Shadow { return { entries: [], index: -1 }; }

/** One history change folded into the record. PUSH drops the forward entries
 *  and appends; REPLACE swaps the current one; POP moves to the entry whose
 *  key it names. A POP onto a key never seen lands below everything recorded
 *  (an entry older than the record), so it goes in front. */
export function record(s: Shadow, action: string | undefined, key: string | undefined, path: string): Shadow {
  const entries = s.entries.slice();
  let index = s.index;
  const a = String(action || 'PUSH').toUpperCase();
  const entry = { key: String(key ?? ''), path };
  if (a === 'REPLACE' && index >= 0) {
    entries[index] = entry;
  } else if (a === 'POP') {
    const i = entry.key ? entries.findIndex((e) => e.key === entry.key) : -1;
    if (i >= 0) index = i;
    else { entries.unshift(entry); index = 0; }
  } else {
    entries.splice(index + 1);
    entries.push(entry);
    index = entries.length - 1;
  }
  return { entries, index };
}

/** How many entries to pop to leave the plugin from the current one.
 *
 *  Past every entry of ours and every "app running" page (a game that has
 *  ended), down to the Steam page under them; and when that page sits again
 *  lower in the stack with only such entries between the two, down to that
 *  lower one, so the user does not meet the same page twice on the way out.
 *  A tile's page, our library opened from it, the running game, the tile's
 *  page again, our library again: one B leaves to the first tile page, and
 *  Steam's next B is Home. With nothing recorded, one pop, as before. */
export function exitDelta(s: Shadow, isOwn: (path: string) => boolean): number {
  const skip = (p: string) => isOwn(p) || p === '/apprunning';
  if (s.index < 0 || !s.entries.length) return 1;
  let i = s.index;
  while (i >= 0 && skip(s.entries[i].path)) i--;
  if (i < 0) return s.index + 1;
  for (let j = i - 1; j >= 0; j--) {
    if (skip(s.entries[j].path)) continue;
    if (s.entries[j].path === s.entries[i].path) { i = j; continue; }
    break;
  }
  return Math.max(1, s.index - i);
}

export function describe(s: Shadow): string {
  if (!s.entries.length) return 'nothing recorded';
  return `${s.index + 1}/${s.entries.length}: ` + s.entries.map((e, i) => (i === s.index ? '*' : '') + e.path).join(' > ');
}
