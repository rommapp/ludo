// One poller, and everything that reads from it.
//
// get_service_status is the app's heartbeat: connection state, the collection
// syncs in flight, the offline flag, the pending-upload count. Every surface
// that shows any of it used to poll for itself, which on the library page meant
// several timers asking the same question on their own schedules. There is one
// timer here instead, reference-counted so it stops when the last subscriber
// unmounts, and the hooks below are views onto its result.

import { useState, useEffect, useRef} from "react";
import { getServiceStatusSince, getPendingUploads, gameRunning} from "./rpc";
import { watchTopic } from "./push";
import { host } from "@ludo/host";
import { _dlActive, _dlListeners, _dlQueue, onProgress, progressOf, watchProgress } from "./downloads";
import { pollEvery } from "./poll";

// Shared per-collection sync state, polled ONCE for the whole grid (not one poll
// per tile) from get_service_status, broadcast to every CollectionTile. Lets the
// tiles show the same download ring as game covers while a collection syncs.
export interface ColSyncState { state: string; pct: number | null; downloaded?: number; total?: number; }

export const _colSync = new Map<string, ColSyncState>();

export const _colSyncListeners = new Set<() => void>();

export let _colSyncTimer: any = null;

export let _colSyncRefs = 0;

// Latest connection state from the shared poll ('online'|'offline_cached'|
// 'disconnected'|'connecting'), so tiles can disable server-only actions (e.g.
// download) without each one polling get_service_status independently.
export let _connState: string | null = null;

// Last full status object from the shared poll, so components can read
// connection/snapshot_fetched_at/pending_saves without their own poller.
export let _lastStatus: any = null;
// ── Live save-sync indicator ────────────────────────────────────────────────
// Closing a game used to say nothing at all about the save on its way to RomM:
// the only feedback was the completion toast, which arrives after the moment
// you were worried about. `save_activity` rides the shared status poll above,
// so this whole feature costs no poller of its own.
//
// Two states, and the first is the important one. A save that has just changed
// waits out the engine's settle delay before a single byte moves, so an
// indicator that lit up only for real HTTP would stay dark for most of the
// window it exists for.
export type SaveActivity = {
  active: boolean;
  state: 'queued' | 'uploading' | null;
  game: string | null;
  rom_id: number | null;
  games: number;
};

// Kept in its own tiny store rather than read off useServiceStatus, because a
// library grid mounts one subscriber PER TILE: going through the full status
// object would re-render every visible cover on every 1.5s poll, forever, to
// deliver a value that changes a few times a day. This fires only when the
// activity actually changes.
export let _saveActivity: SaveActivity | null = null;

export const _saveActivityListeners = new Set<() => void>();

export function _pushSaveActivity(a: any) {
  const next: SaveActivity | null = a && a.active ? a as SaveActivity : null;
  const same = (!next && !_saveActivity)
    || (!!next && !!_saveActivity
        && next.state === _saveActivity.state
        && next.rom_id === _saveActivity.rom_id
        && next.game === _saveActivity.game
        && next.games === _saveActivity.games);
  if (same) return;
  _saveActivity = next;
  _saveActivityListeners.forEach((l) => { try { l(); } catch { } });
}

export function useSaveActivity(): SaveActivity | null {
  const [, force] = useState(0);
  useEffect(() => {
    const listener = () => force((n) => n + 1);
    _saveActivityListeners.add(listener);
    return () => { _saveActivityListeners.delete(listener); };
  }, []);
  // The store is filled by the shared status poll, which needs at least one
  // subscriber to be running — the tiles that use this are always on a screen
  // that has other status consumers, but a lone subscriber must still tick.
  useEffect(() => _subscribeStatus(() => { }), []);
  return _saveActivity;
}


let _lastStatusSig = 'null';
export async function _colSyncTick() {
  try {
    let st = await getServiceStatusSince(false, _lastStatus?.collections_rev ?? null);
    // Unchanged list left out of the reply: carry the one we have forward.
    if (st?.collections_unchanged) st = { ...st, collections: _lastStatus?.collections ?? [] };
    // details.last_update moves on every poll; it isn't a change worth a render.
    // The list is represented by its rev when the backend sends one, so the
    // signature doesn't re-serialise hundreds of collections each tick.
    const sig = JSON.stringify(st ? { ...st, details: undefined, collections: st.collections_rev ?? st.collections } : null);
    // Keep the same object when nothing changed, so memo'd consumers stay put.
    if (sig !== _lastStatusSig) { _lastStatus = st ?? null; _lastStatusSig = sig; }
    _connState = st?.connection ?? null;
    _pushSaveActivity(st?.save_activity);
    _colSync.clear();
    for (const c of (st?.collections || [])) {
      // `key` is the sync key — name for regular collections, base64 id for
      // virtual ones — matching what tiles pass to the sync toggle.
      _colSync.set(c.key ?? c.name, {
        state: c.sync_state,
        pct: typeof c.downloaded_pct === 'number' ? c.downloaded_pct : null,
        downloaded: c.downloaded, total: c.total,
      });
    }
    _colSyncListeners.forEach((l) => { try { l(); } catch { } });
  } catch { /* transient */ }
}

// Paused while a game is in front of this window. On a desktop, Ludo's window
// stays open behind the game for the whole session, so this poll would keep
// running for nobody. A game running is not enough on its own — someone may
// switch back to Ludo mid-game to start a download — so it takes both: a game
// up AND this window not focused. Focus coming back, or the game ending
// ('game' nudge), refreshes at once. On a Deck, leaving Ludo for a game
// unmounts the subscribers and stops the poll anyway.
let _gameUp = false;
let _stopGameWatch: (() => void) | null = null;
// The UI's own document (Big Picture's on a Deck, not the plugin context's).
const _paused = () => {
  if (!_gameUp) return false;
  try { return !host.uiDocument().hasFocus(); } catch { return false; }
};
const _tickUnlessPaused = () => { if (!_paused()) _colSyncTick(); };
const _onFocus = () => _colSyncTick();
async function _checkGame() {
  const was = _gameUp;
  _gameUp = !!(await gameRunning())?.running;
  if (was && !_gameUp) _colSyncTick();
}

// Subscribe a component to the shared status poll, starting/stopping the timer
// via the shared ref count. Returns the unsubscribe cleanup.
export function _subscribeStatus(listener: () => void): () => void {
  _colSyncListeners.add(listener);
  _colSyncRefs++;
  if (!_colSyncTimer) {
    _colSyncTick();
    _colSyncTimer = pollEvery(_tickUnlessPaused, 1500);
    _checkGame().catch(() => { });
    _stopGameWatch = watchTopic('game', _checkGame, 30000, 30000);
    try { window.addEventListener('focus', _onFocus); } catch { /* no window */ }
  }
  return () => {
    _colSyncListeners.delete(listener);
    _colSyncRefs--;
    if (_colSyncRefs <= 0 && _colSyncTimer) {
      _colSyncTimer(); _colSyncTimer = null;
      _stopGameWatch?.(); _stopGameWatch = null;
      try { window.removeEventListener('focus', _onFocus); } catch { /* no window */ }
    }
  };
}

// Force an immediate poll outside the 1.5s cadence — used when the device's
// network state flips so the UI reflects it without waiting for the next tick.
export function refreshStatusNow() { _colSyncTick(); }

// Re-renders only when THIS collection's state changes. The tick rebuilds every
// entry each 1.5s, and forcing on every tick re-rendered all ~400 mounted
// collection tiles (Home + Collections tab) — a periodic hitch that landed in
// the middle of D-pad scroll animations.
export function useCollectionSync(name: string): ColSyncState | undefined {
  const [, force] = useState(0);
  const value = _colSync.get(name);
  // What this render showed; compared against on each tick (and once on
  // subscribe, in case a tick landed between render and effect).
  const rendered = useRef('');
  rendered.current = JSON.stringify(value ?? null);
  useEffect(() => {
    const check = () => {
      if (JSON.stringify(_colSync.get(name) ?? null) !== rendered.current) force((n) => n + 1);
    };
    check();
    return _subscribeStatus(check);
  }, [name]);
  return value;
}

// True when the server isn't reachable (cached-offline or disconnected) — used
// by tiles to dim/disable download actions that would just fail offline.
export function useOffline(): boolean {
  const [, force] = useState(0);
  const isOffline = () => _connState === 'offline_cached' || _connState === 'disconnected';
  const value = isOffline();
  const rendered = useRef(value);
  rendered.current = value;
  useEffect(() => {
    // Only when it flips — see useCollectionSync.
    const check = () => { if (isOffline() !== rendered.current) force((n) => n + 1); };
    check();
    return _subscribeStatus(check);
  }, []);
  return value;
}

// Full service status from the shared poll (one poller for the whole UI).
// Re-renders only when the status actually changes: the page that holds this
// sits above every Home panel, and a blind force on each 1.5s tick re-rendered
// the whole tree for nothing while idle.
export function useServiceStatus(): any {
  const [, force] = useState(0);
  const rendered = useRef('');
  rendered.current = _lastStatusSig;
  useEffect(() => _subscribeStatus(() => { if (_lastStatusSig !== rendered.current) force((n) => n + 1); }), []);
  return _lastStatus;
}

export interface PendingUpload {
  game: string;
  type: 'saves' | 'states';
  emulator?: string | null;
  modified: number;
  files: { name: string; path: string; modified: number; size: number }[];
}

// The itemized upload queue for the Downloads page: local saves/states waiting
// to push on reconnect. Backed by get_pending_uploads (which groups by game,
// same drift test as the pending_saves count). Read-only — the sync engine
// flushes these automatically on connect; this only surfaces WHAT is waiting.
// Polls slowly, and only while there's actually something pending (the offline
// banner's pending_saves count tells us when to look), so an online, idle Deck
// never hits the backend for this.
export function usePendingUploads(pendingCount: number): PendingUpload[] {
  const [items, setItems] = useState<PendingUpload[]>([]);
  useEffect(() => {
    if (!pendingCount) { setItems([]); return; }
    let alive = true;
    const load = async () => {
      try {
        const res = await getPendingUploads();
        if (alive && Array.isArray(res)) setItems(res as PendingUpload[]);
      } catch { /* transient */ }
    };
    const stop = pollEvery(load, 5000);
    return () => { alive = false; stop(); };
  }, [pendingCount]);
  return items;
}

// Lightweight aggregate for the top-bar glimpse (the user pill's avatar ring):
// how many downloads are running (per-game registry + backend collection
// auto-sync passes) and their mean percent. Polls only while something is active.
export function useDownloadGlimpse(): { count: number; pct: number | null } {
  const [, force] = useState(0);
  useEffect(() => {
    const l = () => force((n) => n + 1);
    _dlListeners.add(l);
    const unsub = _subscribeStatus(l);
    return () => { _dlListeners.delete(l); unsub(); };
  }, []);
  const syncingCount = ((_lastStatus?.collections || []) as any[])
    .filter((c) => c.sync_state === 'syncing').length;
  // Queued batch items count toward the badge (total outstanding work); the
  // ring percent stays the mean of what's actually transferring.
  const count = _dlActive.size + _dlQueue.size + syncingCount;
  const [pct, setPct] = useState<number | null>(null);
  // Session ledger: every rom seen active/queued since the last idle moment.
  // Overall percent = (finished units + in-flight fractions) / all units, so a
  // download finishing contributes exactly 1.0 with no jump at the boundary
  // (the old per-active mean lurched when an item entered or left the set).
  // The value only drops when new work is genuinely added.
  const seenIds = useRef(new Set<number>());
  const on = count > 0;
  useEffect(() => {
    if (!on) { seenIds.current.clear(); setPct(null); return; }
    let alive = true;
    const tick = async () => {
      for (const id of _dlActive) seenIds.current.add(id);
      for (const id of _dlQueue.keys()) seenIds.current.add(id);
      let units = seenIds.current.size, done = 0;
      for (const id of seenIds.current) {
        if (!_dlActive.has(id) && !_dlQueue.has(id)) done += 1; // finished (or failed) unit
      }
      // Same shared snapshot every other view of these downloads reads.
      for (const id of _dlActive) {
        const p = progressOf(id);
        const v = typeof p?.exact === 'number' ? p.exact : p?.percent;
        if (typeof v === 'number') done += v / 100;
      }
      for (const c of ((_lastStatus?.collections || []) as any[])) {
        if (c.sync_state === 'syncing' && typeof c.downloaded_pct === 'number') {
          units += 1; done += c.downloaded_pct / 100;
        }
      }
      if (alive) setPct(units > 0 ? Math.min(100, (done / units) * 100) : null);
    };
    tick();
    const off = onProgress(() => { tick(); });
    const release = watchProgress();
    return () => { alive = false; off(); release(); };
  }, [on]);
  return { count, pct: on ? pct : null };
}

// ── Library staleness ───────────────────────────────────────────────────────
//
// Whether what is on disk still matches the server. Checked on a long interval
// rather than polled, because the answer only changes when someone adds or
// removes roms on the RomM side.

// Every stale path now earns a Home banner. That was once saves-only, on the
// grounds that only saves fail silently — but staleness itself was then loose
// enough to flag a ROM folder that worked fine, and interrupting for a
// non-problem is what the restraint was really guarding against. With that false
// positive gone (see stale_emulator_paths), the survivors all genuinely break
// the app: saves lose progress, BIOS blocks the games that need it, and a dead
// executable override stops launching altogether.
// Headline and detail per kind, worst first. Saves lead when several are broken:
// it's the only one that loses data you can't recreate.
export const _STALE_RANK: Record<string, number> = { saves: 0, exe: 1, bios: 2, roms: 3 };

// ── Staleness detection ─────────────────────────────────────────────────────
// Games appear and disappear on RomM while the app is open, and until now
// nothing asked unless the user pressed a button — the library was fetched on
// connect and never again.
//
// Detect automatically, apply on consent. This started as a silent automatic
// reconcile and that was the wrong shape: applying costs a walk of every
// platform that moved (seconds to minutes), it renders a sticky fetch toast and
// a loading banner, and it reorders the grid — all of it landing on someone who
// is mid-browse and asked for none of it. Detection, by contrast, is one
// /api/platforms call: 0.04s on a 20k-ROM instance, flat in library size,
// touching nothing. So the cheap half runs unasked and the expensive half waits
// for a press.
//
// Fires on the library tab becoming visible, at most once per interval —
// event-driven rather than a timer, because a poll running while the user is in
// a game can change nothing they are looking at, whereas arriving at the library
// is exactly when a stale grid is about to be seen. argosy-launcher checks at
// app start on a 7-day bound; it can only afford that because every sync it runs
// is a full walk.
//
// No setting. There is no cost to trade away, and an interval nobody can predict
// the value of is not a choice, it is a guess with a slider.
export const _STALE_CHECK_MS = 15 * 60 * 1000;

let _lastStaleCheck = 0;

/** When the staleness check last ran, and a way to say it just did. */
export function lastStaleCheck(): number { return _lastStaleCheck; }
export function markStaleChecked() { _lastStaleCheck = Date.now(); }
export function askStaleAgain() { _lastStaleCheck = 0; }

export type StaleInfo = { added: number; removed: number; platforms: string[] };

export let _staleInfo: StaleInfo | null = null;

export const _staleSubs = new Set<(s: StaleInfo | null) => void>();

export function _setStale(s: StaleInfo | null) {
  _staleInfo = s;
  _staleSubs.forEach((fn) => { try { fn(s); } catch { /* ignore */ } });
}

// Any path that brings the library back in step retires the banner and restarts
// the interval — a manual refresh resolves it just as the banner's own button
// does, and one left on screen after the fact reads as a failure.
export function _clearStale() { _setStale(null); markStaleChecked(); }

// Is THIS game's save the one moving? The engine resolves the rom_id from the
// save file it is uploading, so the answer is exact rather than a name match.
//
// Siblings count as the same tile. A multi-region game is ONE card standing for
// several server rows, and the save came from whichever row was launched — with
// a bare rom_id test, playing the USA copy of a game whose card is keyed to the
// European one lights nothing at all.
export function useSaveActivityFor(game?: { rom_id: number; sibling_roms?: { rom_id: number }[] } | null): SaveActivity | null {
  const a = useSaveActivity();
  if (!a || a.rom_id == null || !game) return null;
  if (a.rom_id === game.rom_id) return a;
  return (game.sibling_roms || []).some((sib) => sib.rom_id === a.rom_id) ? a : null;
}
