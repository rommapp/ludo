import { LibGame, LibGroup } from "../types";
import { viewerOpen } from "../glass";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, Fragment } from "react";
import { dateLocale, t, tLanguage, useLocale } from "../i18n";
import { deleteCollectionRoms, getConfig, getMostPlayed, getRecapDue, dismissRecap, playTimeSyncIfDue, getHomeData, getLibraryGames, getLibraryGroups, getResumeStateEnabled, getServiceStatus, repairEmulatorPaths, searchGames, searchGamesLocal, toggleCollectionSync, checkLibraryStale, refreshFromRomm} from "../rpc";
import { CardRow, CollectionTile, GameTile, PlatformTile, _resumeStatesPref, _setResumeStatesPref, _stateThumbListeners, _stateThumbs, loadStateThumbs, tileElFor} from "../tiles";
import { _autoFocusFirstRef, _forceGamepadFocus, _gpFocusEl, playSteamSound, returnFocusRomId, setReturnFocusTarget, useAutoFocus, focusIsInDialogOver } from "../shell";
import { Bumper, GameActionButton, PickerModal, RowActionPill, V2SearchField, useEtaFromPct, Shimmer} from "../kit";
import { QrCode, useQrPairing } from "../pairing";
import { V2, fmtPlayTime, formatEta, formatSpeed } from "../theme";
import { Focusable, GamepadButton, Navigation, host, showModal } from "@ludo/host";
import { toaster } from "../toast";
import { pollEvery } from "../poll";
import { FaBookmark, FaCheck, FaChevronRight, FaDownload, FaEllipsisH, FaExclamationTriangle, FaGamepad, FaLayerGroup, FaPlay, FaRegClock, FaStopwatch, FaSync, FaTimes } from "react-icons/fa";
import { LibView, NavId, libBack, libNavigate, navExitPlugin, pushLibView, setLibViewHooks } from "../nav";
import { _groupsCache, _libGamesCache, libCacheFindGame, getHomeCache, getLibGameHolder, getLibGroupHolder, getLibGroupsHolder, getLibLastTab, libCacheSet, libCacheSetDownloaded, persistGroupsCache, persistHomeCache, setHomeCache, setLibGameHolder, setLibGameOrigin, setLibGroupHolder, setLibGroupsHolder, setLibLastTab, _focusedPlatformSubs, _focusedPlatform, libCacheDelete, getGridDownloadedOnly, setGridDownloadedOnly, GridLangFilter, getGridLanguageFilter, setGridLanguageFilter, getPrefLang, setPrefLang} from "../libcache";
import { gameLanguage } from "../versionOrder";
import { useOffline, useServiceStatus, StaleInfo, _STALE_CHECK_MS, _STALE_RANK, _setStale, _staleInfo, _staleSubs, _clearStale, lastStaleCheck, markStaleChecked, askStaleAgain, behindGame} from "../status";
import { _broadcastLibRefresh, _libRefreshListeners } from "../events";
import { openRecapNext } from "./recap";
import { GameCover } from "../media";
import { ScrubOverlay, letterJump, setLetterJump, setScrubGlimpse, _scrubLetterOf, _scrubTargetIdx, NAV_MAINTAIN_X} from "../scrub";
import { GameDetailPage } from "./game";
import { SettingsPage } from "./settings";
import { StatsPage } from "./stats";
import { CoresPage } from "./cores";
import { EmulatorsPage } from "./emulators";
import { EmulatorSettingsPage, GlobalEmulatorSettingsPage, OneEmulatorSettingsPage } from "./emulatorSettings";
import { BiosPage } from "./bios";
import { DownloadsPage } from "./downloads";
import { PlatformsPage } from "./platforms";
import { RegionsPage } from "./regions";
import { LanguagesPage, PreferredLanguagePage } from "./languages";
import { syncPrefLangToUi } from "../prefLang";
import { loadRegionOrder } from "../regionOrder";
import { PlayTimePage } from "./playtime";
import { _LS_REOPEN_HOME } from "../storage";
import { lastLaunchedRomId } from "../launch";
import { CollectionActionsModal, NAV_ORDER, UserMenuModal, V2NavBar, useNavChrome } from "../topbar";
import { v2Page, V2Focus } from "../focus";
import { _dlActive, onProgress, progressOf, runCollectionBatch, useBatchJob, watchProgress } from "../downloads";
import { EmuStalePath, InstallProgressBar, emulatorAdvice, installSize, loadEmulatorStatus, publishEmulatorStatus, startEmulatorInstall, useEmulatorInstall, useEmulatorStatus } from "../emulator";
import { useVirtualGrid } from "../virtual-grid";
import { RecentSearches, downToRecent, recentSearches, useSearchMemory } from "../recentSearches";
// The library: home, platforms, collections, search, and the grid underneath.
//
// The root page keeps all four panels mounted and hides the inactive ones
// rather than unmounting them. That is deliberate — a tab switch has to be
// instant on a gamepad, and remounting would re-fetch and re-fade every cover
// each time you page past a tab. It also means their silent-refresh effects do
// not re-run on a switch, which is what the refresh broadcast in events.ts is
// for.

// Search tab — debounced text filter over the whole library, results as a
// cover-art grid (the nav 'Search' destination).
// And for a group's games page: the real grid geometry (3:4 covers + title
// lines) greyed out. A first open of a collection — the fetch pulls its whole
// ROM list before anything paints — used to show a line of text, which the
// home and index pages had already moved past.
function GamesGridSkeleton() {
  return (
    <div style={{ opacity: 0, animation: 'rommSkelIn 0.5s ease 0.15s forwards' }} aria-busy="true">
      <style>{`
        @keyframes rommShimmer { 0% { transform: translateX(-100%); } 100% { transform: translateX(100%); } }
        @keyframes rommSkelIn { from { opacity: 0; } to { opacity: 1; } }
      `}</style>
      <div style={{
        display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(132px, 1fr))',
        gap: '18px 16px', padding: '16px 16px 0',
      }}>
        {Array.from({ length: 18 }).map((_, i) => (
          <div key={i}>
            <Shimmer style={{ width: '100%', aspectRatio: '3 / 4', borderRadius: V2.radiusArt }} />
            <Shimmer style={{ width: `${55 + ((i * 41) % 40)}%`, height: '9px', marginTop: '8px', borderRadius: '4px' }} />
          </div>
        ))}
      </div>
    </div>
  );
}

// Same idea for the Platforms/Collections index: the real grid geometry, greyed
// out, so the tiles fade into position instead of replacing a line of text.
function GroupGridSkeleton() {
  return (
    <div style={{ paddingTop: '6px', opacity: 0, animation: 'rommSkelIn 0.5s ease 0.15s forwards' }} aria-busy="true">
      <style>{`
        @keyframes rommShimmer { 0% { transform: translateX(-100%); } 100% { transform: translateX(100%); } }
        @keyframes rommSkelIn { from { opacity: 0; } to { opacity: 1; } }
      `}</style>
      <div style={{ padding: '6px 16px 10px' }}>
        <Shimmer style={{ width: '92px', height: '10px', borderRadius: '4px' }} />
      </div>
      <div style={{
        display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(132px, 1fr))',
        gap: '18px 16px', padding: '0 16px 8px',
      }}>
        {Array.from({ length: 12 }).map((_, i) => (
          <div key={i}>
            <Shimmer style={{ width: '100%', aspectRatio: '3 / 4', borderRadius: V2.radiusArt }} />
            <Shimmer style={{ width: `${55 + ((i * 41) % 40)}%`, height: '9px', marginTop: '8px', borderRadius: '4px' }} />
          </div>
        ))}
      </div>
    </div>
  );
}

// Apply what the check found: on a press of Update, or `quiet`ly by itself with
// automatic updates on. Quiet leaves the telling to the backend's own notice of
// what came and went, and a failure to the banner.

// Windowed mount for a long Home row: first ROW_FIRST tiles, growing by
// ROW_CHUNK whenever focus lands within ROW_AHEAD of the last mounted tile.
const ROW_FIRST = 16, ROW_CHUNK = 16, ROW_AHEAD = 6;
function useRowWindow(len: number) {
  const [n, setN] = useState(ROW_FIRST);
  const nRef = useRef(n); nRef.current = n;
  const lenRef = useRef(len); lenRef.current = len;
  const onFocus = useCallback((i: number) => {
    if (i >= nRef.current - ROW_AHEAD) setN((v) => Math.min(lenRef.current, Math.max(v, i + 1 + ROW_CHUNK)));
  }, []);
  const onNearEnd = useCallback(() => {
    if (nRef.current < lenRef.current) setN((v) => Math.min(lenRef.current, v + ROW_CHUNK));
  }, []);
  return { n: Math.min(n, len), onFocus, onNearEnd };
}

export async function _applyStaleUpdate(quiet = false): Promise<boolean> {
  try {
    const res = await refreshFromRomm(false);
    // Another refresh is at it: see afterwards whether anything is left.
    if (quiet && res?.busy) { askStaleAgain(); return true; }
    if (quiet && !res?.success) return false;
    if (res?.busy) {
      toaster.toast({ title: t('lib.alreadyRefreshing'), body: t('lib.fetchInProgress') });
      return false;
    }
    if (!res?.success) {
      toaster.toast({ title: t('lib.updateFailed'), body: res?.message ?? t('common.unknownError') });
      return false;
    }
    // Clear only on success. A failed update leaves the library genuinely
    // stale, and the banner is the accurate thing to keep showing.
    _clearStale();
    // Both caches: the per-group game lists AND the group list itself, whose
    // per-platform counts just moved. Without the second, the grid keeps
    // showing the pre-update numbers until the tab is left and re-entered.
    _libGamesCache.clear();
    delete _groupsCache['platform'];
    delete _groupsCache['collection'];
    _broadcastLibRefresh();
    if (!quiet) toaster.toast({ title: t('lib.updated'), body: res.message || t('lib.syncedWithRomm') });
    return true;
  } catch (e) {
    if (!quiet) toaster.toast({ title: t('lib.updateFailed'), body: String(e) });
    return false;
  }
}

let _seenScanAt = 0;
// Whether this launch already asked if a monthly recap is due.
let _recapChecked = false;

export async function _maybeCheckStale(svcStatus: any) {
  if (!svcStatus || svcStatus.connection === 'offline_cached'
      || svcStatus.connection === 'disconnected') return;
  // Nothing to compare against until the first fetch has landed, and a fetch in
  // flight is about to rewrite the baselines — the backend refuses either way,
  // but asking it to is a pointless round trip.
  if (svcStatus.library_ready === false || svcStatus.library_progress) return;
  // Already announced and not yet acted on. Re-asking would only redraw the
  // same banner, and the numbers it shows came from the same source.
  if (_staleInfo) return;
  // Nobody is looking at the library, and an online game wants the network.
  if (behindGame()) return;
  const now = Date.now();
  // A scan that just finished in RomM is the one reason to look before the
  // throttle comes round: it is when the library is most likely to have moved.
  const scanAt = svcStatus.library_scan_at || 0;
  const freshScan = scanAt > _seenScanAt;
  _seenScanAt = Math.max(_seenScanAt, scanAt);
  if (!freshScan && now - lastStaleCheck() < _STALE_CHECK_MS) return;
  // Stamped before the await, not after: two visibility flips in quick
  // succession would otherwise both pass the check.
  markStaleChecked();
  try {
    const res = await checkLibraryStale();
    // The library is being updated right now: not an answer, so the next tick asks.
    if (res?.busy) askStaleAgain();
    else if (res?.stale && !(res.auto && await _applyStaleUpdate(true))) {
      _setStale({ added: res.added || 0, removed: res.removed || 0,
        platforms: res.platforms || [] });
    }
  } catch {
    // Offline, server down, mid-reconnect — all reasons to try again later, and
    // none worth interrupting someone who never asked for this.
  }
}

// Open a platform/collection grid from outside the library (a toast click).
// Siblings are optional but strongly preferred: the grid header's carousel pages
// through them with L1/R1, and leaving a stale list from a different mode behind
// means the selected group isn't in its own carousel.
function openGroupPage(mode: string, group: LibGroup, siblings?: LibGroup[]) {
  setLibGroupHolder({ mode, group });
  if (siblings?.length) setLibGroupsHolder({ mode, groups: siblings });
  else if (getLibGroupsHolder()?.mode !== mode) setLibGroupsHolder({ mode, groups: [group] });
  if (!pushLibView('grid')) Navigation.Navigate(`/romm-sync-library/${encodeURIComponent(group.key)}`);
}

function staleCopy(stale: EmuStalePath[]): { title: string; body: string } {
  const worst = [...stale].sort(
    (a, b) => (_STALE_RANK[a.kind] ?? 9) - (_STALE_RANK[b.kind] ?? 9))[0];
  const rest = stale.length < 2 ? '' : ' ' + t('emu.othersNeedFix', { count: stale.length - 1 });
  // Both emulators installed, folders pointing at the one we don't launch. The
  // 'removed' copy below is a plain falsehood here — nothing was uninstalled,
  // and a user who reads "an emulator that was removed" while both are in their
  // library will distrust the banner rather than tap it. Naming the two is also
  // the whole explanation: it's the only version of this that tells someone why
  // a BIOS they can see in one folder isn't found by the game.
  if (worst?.cause === 'other_install') {
    const owner = worst.owner || t('emu.anotherEmulator');
    const active = worst.active || t('emu.yourEmulator');
    const both = stale.length > 1
      && stale.every((p) => p.cause === 'other_install');
    if (both) {
      return { title: t('emu.bothTitle', { owner, active }), body: t('emu.bothBody', { owner, active }) };
    }
    return worst.kind === 'bios'
      ? { title: t('emu.biosOtherTitle', { active }), body: t('emu.biosOtherBody', { owner, active }) + rest }
      : { title: t('emu.savesOtherTitle', { owner }), body: t('emu.savesOtherBody', { active }) + rest };
  }
  switch (worst?.kind) {
    case 'saves':
      return { title: t('emu.savesTitle'), body: t('emu.savesBody') + rest };
    case 'bios':
      return { title: t('emu.biosTitle'), body: t('emu.biosBody') + rest };
    case 'exe':
      return { title: t('emu.exeTitle'), body: t('emu.exeBody') + rest };
    default:
      return { title: t('emu.otherTitle'), body: t('emu.otherBody') + rest };
  }
}

function useFocusedPlatform() {
  const [p, setP] = useState(_focusedPlatform);
  useEffect(() => {
    const fn = (v: typeof _focusedPlatform) => setP(v);
    _focusedPlatformSubs.add(fn);
    setP(_focusedPlatform);
    return () => { _focusedPlatformSubs.delete(fn); };
  }, []);
  return p;
}

function useStaleLibrary(): StaleInfo | null {
  const [s, setS] = useState<StaleInfo | null>(_staleInfo);
  useEffect(() => {
    const fn = (v: StaleInfo | null) => setS(v);
    _staleSubs.add(fn);
    setS(_staleInfo);
    return () => { _staleSubs.delete(fn); };
  }, []);
  return s;
}

/** RomM's answer with the matches it left out: it returns 200 at most. What is
 *  on screen keeps its place when the highlight is already among it. */
function mergeResults(server: LibGame[], local: LibGame[], shown: LibGame[] | null): LibGame[] {
  const all = new Map([...local, ...server].map((g) => [g.rom_id, g]));
  const first = (shown ?? []).flatMap((g) => { const n = all.get(g.rom_id); return n && all.delete(g.rom_id) ? [n] : []; });
  const key = (g: LibGame) => (g.name || '').toLowerCase();
  return [...first, ...[...all.values()].sort((a, b) => (key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0))];
}

export function SearchPanel({ onOpen, onBg, visible }: { onOpen: (g: LibGame) => void; onBg: (uri: string | null) => void; visible: boolean }) {
  // Minimum characters before we hit the backend. Browsing the whole library
  // (empty query) renders every cover tile, which tanks performance on big
  // collections — so search is gated until the user starts typing.
  const MIN_CHARS = 2;
  const [q, setQ] = useState('');
  const [recent, setRecent] = useState(recentSearches);
  const [results, setResults] = useState<LibGame[]>([]);
  const [loading, setLoading] = useState(false);
  const query = q.trim();
  const tooShort = query.length < MIN_CHARS;
  const memory = useSearchMemory(query, visible, setRecent);
  const resultsRef = useRef(results); resultsRef.current = results;
  useEffect(() => {
    // Below the threshold: don't search, clear any prior results.
    if (tooShort) { setResults([]); setLoading(false); return; }
    // Keep the current results on screen while the new query debounces/fetches
    // — refining "syph" → "sypho" shouldn't blow the grid away and flash
    // "Searching…" on every keystroke. The full-screen loading state is only
    // shown when there's nothing to display yet (see render below).
    setLoading(true);
    let alive = true;
    // The library in memory answers at once; RomM knows more (alternative
    // names, games not fetched yet) but takes its time.
    let local: LibGame[] = [];
    let answered = false;
    const full = (r: any) => {
      const inGrid = !!grid.ref.current?.contains(host.uiDocument().activeElement);
      const games = mergeResults(r?.success ? (r.games || []) : [], local, inGrid ? resultsRef.current : null);
      setResults(games);
      if (games.length) memory.found(query);
    };
    const asked = searchGamesLocal(q).then((r) => {
      if (!alive || !r?.success) return;
      local = r.games || [];
      if (!answered && local.length) setResults(local);
    }).catch(() => {});
    const t = setTimeout(async () => {
      if (alive && local.length) memory.found(query);
      let r: any = null;
      try { r = await searchGames(q); } catch { /* the local ones stay */ }
      await asked;
      if (!alive) return;
      answered = true;
      full(r);
      setLoading(false);
    }, 250);
    // A download or delete elsewhere (the details page) changes what the
    // results say: search again so their tiles don't keep the old state.
    const again = () => { void Promise.all([searchGamesLocal(q), searchGames(q)]).then(([l, r]) => {
      if (!alive || !r?.success) return;
      if (l?.success) local = l.games || [];
      full(r);
    }).catch(() => {}); };
    _libRefreshListeners.add(again);
    return () => { alive = false; clearTimeout(t); _libRefreshListeners.delete(again); };
  }, [q]);

  const backId = returnFocusRomId();
  const grid = useVirtualGrid(results.length, visible, backId == null ? -1 : results.findIndex((g) => g.rom_id === backId));

  // Stable callback identity so memo(GameTile) isn't invalidated each render.
  const onOpenRef = useRef(onOpen);
  onOpenRef.current = (g) => { memory.opened(); onOpen(g); };
  const openGame = useRef((g: LibGame) => onOpenRef.current(g)).current;
  const onBgRef = useRef(onBg); onBgRef.current = onBg;
  const setBg = useRef((uri: string | null) => onBgRef.current(uri)).current;

  const gridKey = JSON.stringify(grid.segments);
  const gridTiles = useMemo(() => grid.segments.flatMap((segment) => [
    ...(segment.before > 0 ? [<div key={`gap-${segment.start}`} aria-hidden style={{ gridColumn: '1 / -1', height: segment.before }} />] : []),
    ...results.slice(segment.start, segment.end).map((g, i) => (
      <GameTile key={g.rom_id} game={g} onOpen={openGame} onActiveCover={setBg}
        index={segment.start + i} onFocusIdx={grid.onFocus} focusable={visible} />
    )),
  ]), [results, gridKey, visible]);

  // Land gamepad focus on the search field when the tab opens (same retry
  // cadence as the group grids) — entering Search with nothing highlighted
  // parked focus on the page-root container, which showed a stray outline.
  // NOTE: deliberately a LOCAL effect, not useAutoFocus — useAutoFocus writes
  // the shared _autoFocusFirstRef that the post-game return-focus effect reads
  // as its target. Letting the search field register there meant returning from
  // a game launched off the Search tab focused the empty field instead of a
  // game (the "broke focus coming back from a game" regression).
  const searchFieldRef = useRef<any>(null);
  const focusField = () => { if (searchFieldRef.current) _forceGamepadFocus(searchFieldRef.current); };
  useEffect(() => {
    // Panels stay mounted across tab switches (display:none) — refire the
    // focus grab each time the tab becomes the visible one, not just on mount.
    if (!visible) return;
    // _forceGamepadFocus, not focus(): silent while the window is OS-unfocused
    // after an emulator session (same as useAutoFocus).
    const timers = [0, 60, 160, 320].map((d) =>
      setTimeout(() => { try {
        const id = returnFocusRomId();
        const target = id == null ? searchFieldRef.current : tileElFor(id);
        if (target) _forceGamepadFocus(target);
      } catch { } }, d));
    return () => timers.forEach(clearTimeout);
  }, [visible]);

  // 14px + the 8px the page leaves under the header = 22px above the field,
  // matching the 16px margin + 6px grid padding below it.
  return (
    <div style={{ padding: '14px 16px 0' }}>
      <div style={{ maxWidth: '520px', margin: '0 auto 16px' }}>
        {/* Unmounted while the tab is hidden: the wrapper Focusable AND the
            TextField's DialogInput otherwise linger in Steam's nav tree as 0×0
            phantom focus targets (display:none doesn't remove them — verified
            on-device; these two were the last phantoms after the tiles got
            focusable={visible}). Remount is cheap — it's one input, and `q`
            lives up here so the text survives. */}
        {visible ? <V2SearchField ref={searchFieldRef} value={q} onChange={setQ} onButtonDown={downToRecent} onEnter={memory.enter} />
          : <div style={{ height: '40px' }} />}
      </div>
      {!query && recent.length > 0 ? (
        // Gone with the tab too: see the field above.
        visible && <RecentSearches items={recent} onChange={setRecent}
          onPick={(s) => { setQ(s); focusField(); }} onEmpty={focusField} />
      ) : tooShort ? (
        <div style={{ padding: '24px', color: V2.fgMuted, fontSize: '13px', textAlign: 'center' }}>
          {t('search.typeAtLeast', { count: MIN_CHARS })}
        </div>
      ) : results.length === 0 ? (
        // Only the empty grid swaps to a text state: loading on first fetch,
        // "no match" once a fetch has resolved with nothing.
        <div style={{ padding: loading ? '16px' : '24px', color: V2.fgMuted, fontSize: '13px', textAlign: 'center' }}>
          {loading ? t('search.searching') : t('search.noMatch', { query })}
        </div>
      ) : (
        // Results present: keep the grid mounted even while a refined query is
        // in flight, so typing another letter doesn't flash "Searching…".
        <div ref={grid.ref}><Focusable noFocusRing {...NAV_MAINTAIN_X} onButtonDown={(e: any) => grid.navigate(e, results)} style={{
          display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(132px, 1fr))',
          gap: '18px 16px', padding: '6px 0',
        }}>
          {gridTiles}
          {grid.after > 0 && <div aria-hidden style={{ gridColumn: '1 / -1', height: grid.after }} />}
        </Focusable></div>
      )}
    </div>
  );
}

// Home's first-run state: the real layout with its content greyed out, instead
// of a centred "Loading…". A cold start has no cached lists to seed from, and a
// single line of text on an empty screen gave no sense of what was coming — the
// page then snapped from nothing to a full dashboard. Same row count, header
// sizes, tile widths and paddings as the real CardRows below, so the content
// lands in place rather than pushing a different layout out of the way.
export function HomeSkeleton() {
  // Row 1 is landscape (Continue playing's screenshot cards), the rest portrait
  // covers — matching what usually renders in each slot.
  const rows: { tiles: number; w: number; ratio: string }[] = [
    { tiles: 4, w: 234, ratio: '16 / 9' },
    { tiles: 7, w: 132, ratio: '3 / 4' },
    { tiles: 7, w: 132, ratio: '3 / 4' },
  ];
  return (
    <div style={{ paddingTop: '8px' }} aria-busy="true">
      <style>{`
        @keyframes rommShimmer { 0% { transform: translateX(-100%); } 100% { transform: translateX(100%); } }
        @keyframes rommSkelIn { from { opacity: 0; } to { opacity: 1; } }
      `}</style>
      {rows.map((row, r) => (
        // Stagger the rows in so the skeleton itself arrives calmly rather than
        // all at once — and so a fast backend never flashes the full set.
        <section key={r} style={{
          marginBottom: '22px', opacity: 0,
          animation: `rommSkelIn 0.5s ease ${r * 0.12 + 0.15}s forwards`,
        }}>
          <header style={{
            display: 'flex', alignItems: 'center', gap: '10px',
            padding: '0 16px', marginBottom: '12px',
          }}>
            <Shimmer style={{ width: '14px', height: '14px', borderRadius: '4px' }} />
            <Shimmer style={{ width: `${110 + r * 22}px`, height: '13px', borderRadius: '4px' }} />
          </header>
          <div style={{ display: 'flex', gap: '12px', padding: '24px 16px 28px', overflow: 'hidden' }}>
            {Array.from({ length: row.tiles }).map((_, i) => (
              <div key={i} style={{ width: `${row.w}px`, flexShrink: 0 }}>
                <Shimmer style={{ width: '100%', aspectRatio: row.ratio, borderRadius: V2.radiusArt }} />
                {/* The title line under each cover, so the row's height matches
                    the real one and nothing shifts when the data lands. */}
                <Shimmer style={{ width: `${60 + ((i * 37) % 35)}%`, height: '9px', marginTop: '8px', borderRadius: '4px' }} />
              </div>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}

/** "A", "A and B", "A, B and C". */
function joinNames(names: string[]) {
  return names.length < 2 ? names.join('')
    : `${names.slice(0, -1).join(', ')} ${t('firmware.and')} ${names[names.length - 1]}`;
}

export function EmulatorBanner() {
  const status = useEmulatorStatus();
  const install = useEmulatorInstall();
  const [fixing, setFixing] = useState(false);
  if (!status) return null;

  const stale = status.stale_paths || [];
  if (status.installed && !stale.length && !install.active) return null;
  const copy = staleCopy(stale);

  const tone = status.installed ? V2.warning : V2.brandHover;
  // Fixes everything the banner is complaining about, since that is what it now
  // reports. BIOS repair only redirects where new files go — it moves nothing —
  // so the toast says which folders changed rather than implying a migration.
  const fixStale = async () => {
    setFixing(true);
    const title = t('emu.folders');
    try {
      const keys = stale.map((p) => `${p.section}.${p.key}`);
      const r = await repairEmulatorPaths(keys);
      // success with nothing repaired is not success — say so rather than
      // congratulating the user next to a warning that hasn't moved.
      if (r?.success && r.repaired?.length) {
        publishEmulatorStatus({ ...status, stale_paths: r.stale_paths || [] });
        const names = r.repaired.map((x: any) => x.label || x.key).join(', ');
        toaster.toast({ title, body: t('emu.pointedBack', { names }) });
      } else if (r?.success) {
        await loadEmulatorStatus(true);
        toaster.toast({ title, body: t('emu.nothingChanged') });
      } else {
        toaster.toast({ title, body: r?.message || t('emu.couldNotUpdate') });
      }
    } catch { toaster.toast({ title, body: t('emu.couldNotUpdate') }); }
    finally { setFixing(false); }
  };

  const advice = emulatorAdvice(status);
  // Emulators that play their own platforms without RetroDECK or RetroArch.
  const others = status.standalone.filter((e) => e.installed).map((e) => e.name);
  const body = install.active
    ? [install.phase || t('emu.installing', { name: advice.name }),
       installSize(install),
       install.detail,
       t('emu.keepBrowsing')]
      .filter(Boolean).join(' · ')
    : status.installed
      ? copy.body
      : others.length && status.install.available
        ? t('emu.othersReady', { count: others.length, names: joinNames(others), name: advice.name })
        : advice.text;

  return (
    <div style={{ padding: '4px 20px 12px' }}>
      <div style={{
        display: 'flex', alignItems: 'center', gap: '14px', padding: '14px 16px',
        borderRadius: V2.radiusCard, background: V2.surface,
        border: `1px solid ${tone}`, boxShadow: `inset 3px 0 0 ${tone}`,
      }}>
        <div style={{
          flexShrink: 0, width: '36px', height: '36px', borderRadius: V2.radiusMd,
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          background: V2.bgElevated, color: tone,
        }}>
          {status.installed ? <FaExclamationTriangle size={16} /> : <FaGamepad size={17} />}
        </div>
        <div style={{ flex: '1 1 auto', minWidth: 0 }}>
          <div style={{ fontSize: '14px', fontWeight: 700 }}>
            {install.active ? t('emu.installing', { name: advice.name })
              : status.installed ? copy.title
                : others.length ? t('emu.mostGamesNeed', { name: advice.name })
                  : t('emu.noneInstalled')}
          </div>
          <div style={{ fontSize: '12px', color: V2.fgMuted, lineHeight: 1.4, marginTop: '2px' }}>{body}</div>
          {install.active && <InstallProgressBar pct={install.pct} />}
        </div>
        {!install.active && (
          <Focusable noFocusRing flow-children="horizontal" style={{ display: 'flex', gap: '8px', flexShrink: 0 }}>
            {status.installed ? (
              <>
                <GameActionButton variant="emphasized" disabled={fixing} onClick={fixStale}
                  label={fixing ? t('emu.fixing') : stale.length > 1 ? t('emu.fixAll') : t('emu.fix')}
                  icon={fixing
                    ? <FaSync size={14} style={{ animation: 'spin 1s linear infinite' }} />
                    : <FaCheck size={14} />} />
                {/* Review it instead: Settings ▸ Folders shows every path and
                    what each would become. */}
                <GameActionButton name={t('common.settings')} variant="surface" onClick={() => libNavigate('/romm-sync-settings')}
                  icon={<FaChevronRight size={15} />} />
              </>
            ) : (
              <>
                {status.install.available && (
                  <GameActionButton variant="emphasized" onClick={startEmulatorInstall}
                    label={t('emu.installRetroArch', { name: advice.name })} icon={<FaDownload size={14} />} />
                )}
                <GameActionButton name={t('cores.title')} variant="surface" onClick={() => libNavigate('/romm-sync-cores')}
                  icon={<FaChevronRight size={15} />} />
              </>
            )}
          </Focusable>
        )}
      </div>
    </div>
  );
}

// Last month's recap, offered atop Home (see get_recap_due) until opened or
// closed. Module-level so it survives Home remounting.
type RecapDue = {
  month: string; total_ms: number; sessions: number; days_played: number; longest_ms: number; games: number;
  top: Array<{ rom_id: number; name: string; ms: number }>;
};
let _recapBanner: RecapDue | null = null;
const _recapBannerSubs = new Set<() => void>();
function setRecapBanner(r: RecapDue | null) { _recapBanner = r; _recapBannerSubs.forEach((f) => f()); }

function RecapBanner() {
  const [r, setR] = useState(_recapBanner);
  useEffect(() => { const f = () => setR(_recapBanner); _recapBannerSubs.add(f); return () => { _recapBannerSubs.delete(f); }; }, []);
  if (!r) return null;
  const name = new Date(`${r.month}-01T00:00`).toLocaleString(dateLocale(), { month: 'long' });
  const done = () => { dismissRecap(r.month).catch(() => { }); setRecapBanner(null); };
  const open = () => { done(); openRecapNext(r.month); libNavigate('/romm-sync-playtime'); };
  return <RecapBannerStrip r={r} name={name} open={open} done={done} />;
}

type BannerProps = { r: RecapDue; name: string; open: () => void; done: () => void };

// A strip led by the month's most played game, its art bleeding in from the right.
function RecapBannerStrip({ r, name, open, done }: BannerProps) {
  const top = r.top[0];
  return (
    <div style={{ padding: '4px 20px 12px' }}>
      <div style={{
        position: 'relative', overflow: 'clip', display: 'flex', alignItems: 'center', gap: '16px',
        padding: '14px 16px', borderRadius: V2.radiusCard, border: `1px solid ${V2.border}`,
        background: `linear-gradient(100deg, ${V2.brand}40, ${V2.surface} 55%)`,
      }}>
        {top && (
          <div style={{
            position: 'absolute', right: 0, top: 0, bottom: 0, width: '55%', opacity: 0.6,
            filter: 'blur(10px) saturate(1.4)', transform: 'scale(1.2)',
            maskImage: 'linear-gradient(90deg, transparent, #000 45%)', WebkitMaskImage: 'linear-gradient(90deg, transparent, #000 45%)',
          }}><GameCover romId={top.rom_id} hasCover large radius="0" /></div>
        )}
        <div style={{ position: 'relative', flexShrink: 0, width: '48px', height: '64px', borderRadius: V2.radiusMd, overflow: 'hidden', boxShadow: '0 4px 14px rgba(0,0,0,.45)' }}>
          {top ? <GameCover romId={top.rom_id} hasCover radius="0" /> : null}
        </div>
        <div style={{ position: 'relative', flex: '1 1 auto', minWidth: 0 }}>
          <div style={{ fontSize: '12px', fontWeight: 700, letterSpacing: '.08em', textTransform: 'uppercase', color: V2.brandHover }}>
            {t('home.recapTitle', { month: name })}
          </div>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: '10px', marginTop: '2px' }}>
            <span style={{ fontSize: '24px', fontWeight: 800 }}>{fmtPlayTime(r.total_ms)}</span>
            <span style={{ fontSize: '13px', color: V2.fgMuted }}>
              {t('home.recapSessions', { count: r.sessions })} · {t('home.recapGames', { count: r.games })}{top?.name ? ` · ${t('home.recapMostly', { name: top.name })}` : ''}
            </span>
          </div>
        </div>
        <Focusable noFocusRing flow-children="horizontal" style={{ position: 'relative', display: 'flex', gap: '8px', flexShrink: 0 }}>
          <GameActionButton variant="emphasized" onClick={open} label={t('home.seeRecap')} icon={<FaChevronRight size={14} />} />
          <GameActionButton name={t('home.hideRecap')} variant="surface" onClick={done} icon={<FaTimes size={14} />} />
        </Focusable>
      </div>
    </div>
  );
}

export function HomePanel({ onOpen, onOpenGroup, onBg, visible }:
  { onOpen: (g: LibGame) => void; onOpenGroup: (mode: string, g: LibGroup, gs: LibGroup[]) => void; onBg: (uri: string | null) => void; visible: boolean }) {
  // Seed from the module-level cache so re-mounting (tab switch back to Home)
  // paints instantly instead of flashing "Loading…" and refetching.
  const c0 = getHomeCache();
  const [recent, setRecent] = useState<LibGame[]>(c0?.recent || []);
  const [continuePlaying, setContinuePlaying] = useState<LibGame[]>(c0?.continuePlaying || []);
  const [downloaded, setDownloaded] = useState<LibGame[]>(c0?.downloaded || []);
  const [platforms, setPlatforms] = useState<LibGroup[]>(c0?.platforms || []);
  const [collections, setCollections] = useState<LibGroup[]>(c0?.collections || []);
  const [loading, setLoading] = useState(!c0);
  // Most played, from the play sessions of every device. Games no longer in
  // the library are skipped; the row only shows once something was played.
  const [mostPlayed, setMostPlayed] = useState<Array<{ g: LibGame; ms: number }>>([]);
  // Home shown: pull other devices' play when the last pull is old (at most
  // every 15 minutes, as Argosy does), then, once a month, open last month's
  // recap as a banner atop Home. The recap check runs once per launch.
  useEffect(() => {
    let alive = true;
    playTimeSyncIfDue(4).then((r) => { if (r?.pulled) _broadcastLibRefresh(); }).catch(() => { }).finally(() => {
      if (!alive || _recapChecked) return;
      _recapChecked = true;
      getRecapDue().then((r) => { if (r?.month) setRecapBanner(r); }).catch(() => { });
    });
    return () => { alive = false; };
  }, []);
  useEffect(() => {
    let alive = true;
    const load = () => getMostPlayed(20).then((r) => {
      if (!alive || !r?.success) return;
      const rows = r.games.map((x) => ({ g: libCacheFindGame(x.rom_id) || x.game || null, ms: x.ms }))
        .filter((x): x is { g: LibGame; ms: number } => !!x.g);
      setMostPlayed((prev) => JSON.stringify(prev.map((p) => [p.g.rom_id, p.ms])) === JSON.stringify(rows.map((p) => [p.g.rom_id, p.ms])) ? prev : rows);
    }).catch(() => { });
    load();
    _libRefreshListeners.add(load);
    return () => { alive = false; _libRefreshListeners.delete(load); };
  }, [loading]);
  const offline = useOffline();
  // Whether the last payload said the first library fetch is still running, so
  // an empty Home can tell "you have no games" apart from "the games haven't
  // arrived yet" — see the empty state. Taken from the library payload itself
  // rather than from the service-status poll: it is the same answer the retry
  // below already keys on, it arrives in the same response as the empty rows it
  // explains, and it cannot be undefined-because-the-poll-hasn't-landed, which
  // is what made the status-derived version fall through to the wrong message.
  const [fetching, setFetching] = useState(false);
  // "Resume from the newest save state" (Settings → Gameplay). Cached at module
  // level so returning to Home doesn't re-ask the backend and re-render the row.
  const [resumeStates, setResumeStates] = useState<boolean>(_resumeStatesPref);
  useEffect(() => {
    let alive = true;
    getResumeStateEnabled()
      .then((v) => { _setResumeStatesPref(!!v); if (alive) setResumeStates(!!v); })
      .catch(() => { /* keep the last known answer */ });
    return () => { alive = false; };
  }, [visible]);
  // One batched fetch for the whole row, started as soon as the games are known
  // — not per tile, and not gated on anything else finishing.
  const [thumbTick, setThumbTick] = useState(0);
  // Bumped when a play session invalidates the cache, so the fetch below reruns
  // even though the row is showing the same games it was before.
  const [thumbEpoch, setThumbEpoch] = useState(0);
  useEffect(() => {
    const l = () => setThumbEpoch((e) => e + 1);
    _stateThumbListeners.add(l);
    return () => { _stateThumbListeners.delete(l); };
  }, []);
  useEffect(() => {
    if (!resumeStates || !continuePlaying.length) return;
    let alive = true;
    // After a session, force: the backend's own memory cache is keyed per rom,
    // so without this it would hand back the picture from the PREVIOUS state.
    loadStateThumbs(continuePlaying.map((g) => g.rom_id), thumbEpoch > 0)
      .then(() => { if (alive) setThumbTick((t) => t + 1); })
      .catch(() => { /* the row keeps its existing art */ });
    return () => { alive = false; };
  }, [resumeStates, continuePlaying, thumbEpoch]);

  useEffect(() => {
    let alive = true;
    let retry: any = null;
    const load = async (attempt = 0) => {
      try {
        const [h, p, c] = await Promise.all([
          getHomeData(), getLibraryGroups('platform'), getLibraryGroups('collection'),
        ]);
        if (!alive) return;
        const prev = getHomeCache();   // state mirrors this (seed + paired setStates)
        const next = { ...prev } as NonNullable<ReturnType<typeof getHomeCache>>;
        // Only setState when a list actually changed — the silent refresh runs
        // on every tab switch back to Home, and unconditional setStates with
        // fresh array identities re-rendered every tile (visible pop-in +
        // stutter) even when the data was byte-identical to the cache seed.
        const upd = <T,>(fresh: T, prev: T | undefined, set: (v: any) => void): T => {
          if (JSON.stringify(fresh) !== JSON.stringify(prev)) set(fresh);
          return fresh;
        };
        if (h?.success) {
          next.recent = upd(h.recent || [], prev?.recent, setRecent);
          next.downloaded = upd(h.downloaded_games || [], prev?.downloaded, setDownloaded);
        }
        // Continue playing is the one row fetched live from RomM, so it alone
        // can come back "unknown" (null) — not authenticated yet at boot,
        // offline, a 5xx. Keep whatever we last knew instead of blanking the
        // row; an empty ARRAY is a real answer and does clear it. Runs outside
        // the h.success guard so a failed payload can't clear it either.
        if (h?.continue_playing != null) {
          next.continuePlaying = upd(h.continue_playing, prev?.continuePlaying, setContinuePlaying);
        } else if (attempt < 3) {
          // Losing the race with login is the common case on a cold start, and
          // it resolves silently a second or two later — without this the row
          // would stay missing until something else triggered a reload.
          retry = setTimeout(() => { if (alive) load(attempt + 1); }, 2500);
        }
        if (p?.success) next.platforms = upd(p.groups || [], prev?.platforms, setPlatforms);
        if (c?.success) next.collections = upd(c.groups || [], prev?.collections, setCollections);
        // On a first run the wizard lands here while the initial fetch is still
        // going, so the game-derived answers come back truthfully-empty: no games
        // yet means no Recently added and no Platforms. Those must not reach
        // localStorage — that copy is the seed Home paints on the next mount, and
        // nothing else would have gone back for the real ones. Whatever IS ready
        // (Continue playing, Collections — both fetched long before the ROM list)
        // still renders now rather than waiting on the rest.
        const notReady = h?.library_ready === false
          || p?.library_ready === false || c?.library_ready === false;
        setFetching(notReady);
        // In-memory cache always advances, so a row that has arrived isn't
        // re-setState'd on every poll; only the durable copy waits.
        setHomeCache(next);
        if (notReady) {
          // Every 3s, capped at ~10min: enough for the 50–80k libraries this is
          // worst on, and bounded so a backend that never becomes ready doesn't
          // leave a poll running for the whole session.
          if (attempt < 200) {
            clearTimeout(retry);
            retry = setTimeout(() => { if (alive) load(attempt + 1); }, 3000);
          }
          return;
        }
        persistHomeCache();
      } catch (e) { console.error('home load failed', e); }
      finally { if (alive) setLoading(false); }
    };
    load();
    // Re-fetch on a manual "Refresh library" (account menu) so a same-tab
    // refresh shows up immediately instead of waiting for a tab switch.
    _libRefreshListeners.add(load);
    return () => { alive = false; clearTimeout(retry); _libRefreshListeners.delete(load); };
    // Re-fetch when connectivity flips: offline filters the library to
    // downloaded-only, so the rows must rebuild without a tab switch.
  }, [offline]);

  // Autogenerated (virtual) collections render as their own row — same split the
  // Collections tab makes. Both still hand the FULL list to onOpenGroup so L1/R1
  // paging inside a collection walks every one of them, as it did before.
  const ownCollections = collections.filter((g) => !g.virtual);
  // Ludo's own Installed collection ends the Recently Downloaded row instead
  // of sitting among RomM's virtual collections: it is the row's "see all".
  const installed = collections.find((g) => g.local);
  const virtualCollections = collections.filter((g) => g.virtual && !g.local);
  // RomM can autogenerate hundreds of virtual collections (377 on a real
  // library): mounting every collage tile cost ~1s of main-thread time each
  // time Home opened on a Deck. Mount a screenful and grow as focus nears
  // the end of what's mounted.
  const ownWin = useRowWindow(ownCollections.length);
  const virtWin = useRowWindow(virtualCollections.length);

  // Land focus on the first card of whichever row renders first, so the user can
  // navigate straight in (no DOWN press needed off the nav bar).
  const firstList = continuePlaying.length ? 'cp' : downloaded.length ? 'dl'
    : recent.length ? 'rc' : platforms.length ? 'pf'
    : ownCollections.length ? 'cl' : virtualCollections.length ? 'vc' : null;
  // visible in the ready flag: the panel stays mounted while hidden, so the
  // focus grab must refire on each return to the tab, not just on mount.
  const firstRef = useAutoFocus(visible && !loading && firstList !== null, firstList);

  // Stable open handlers for the memo'd Platform/Collection tiles. Focusing any
  // cover sets the page background (onBg), which re-renders this panel; inline
  // arrows here were new on every render, so every platform and collection tile
  // (~190 on a big library, each with a 4-image mosaic) re-rendered on every
  // D-pad press. The ref keeps them pointing at the current lists.
  const openLatest = useRef({ onOpenGroup, platforms, collections });
  openLatest.current = { onOpenGroup, platforms, collections };
  const openPlatform = useCallback((grp: LibGroup) =>
    openLatest.current.onOpenGroup('platform', grp, openLatest.current.platforms), []);
  const openCollection = useCallback((grp: LibGroup) =>
    openLatest.current.onOpenGroup('collection', grp, openLatest.current.collections), []);

  if (loading) return <HomeSkeleton />;
  return (
    <div style={{ paddingTop: '8px' }}>
      {/* Banner buttons are not tiles, so they can't opt out of nav with
          focusable={visible}: unmount them instead, or they linger as 0x0
          phantom stops while the panel is hidden (Up from a game page). */}
      {visible && <EmulatorBanner />}
      {visible && <RecapBanner />}
      {/* Continue playing — per-user last_played from RomM (cross-device). */}
      {continuePlaying.length > 0 && (
        <CardRow icon={<FaPlay size={14} />} title={t('home.continuePlaying')} count={continuePlaying.length}>
          {continuePlaying.map((g, i) => (
            // Screenshot cards size to their natural (landscape) width; games
            // with no screenshot fall back to the portrait 132px cover.
            <div key={g.rom_id} style={{
              flexShrink: 0,
              // In resume mode the tile owns its width — a state screenshot can
              // turn a portrait card landscape after this wrapper is laid out.
              ...(resumeStates || g.screenshot ? {} : { width: '132px' }),
            }}>
              <GameTile game={g} onOpen={onOpen} onActiveCover={onBg} resume={resumeStates}
                // thumbTick is what re-reads the module-level map once the batch
                // lands; the value itself carries no meaning.
                stateThumb={resumeStates && thumbTick >= 0 ? (_stateThumbs.get(g.rom_id) ?? null) : null}
                focusRef={firstList === 'cp' && i === 0 ? firstRef : undefined} focusable={visible} />
            </div>
          ))}
        </CardRow>
      )}

      {/* Most played — total time across every device (Settings ▸ Play time). */}
      {mostPlayed.length > 0 && (
        <CardRow icon={<FaStopwatch size={14} />} title={t('home.mostPlayed')} count={mostPlayed.length}>
          {mostPlayed.map(({ g, ms }) => (
            <div key={g.rom_id} style={{ width: '132px', flexShrink: 0 }}>
              <GameTile game={g} playMs={ms} onOpen={onOpen} onActiveCover={onBg} focusable={visible} />
            </div>
          ))}
        </CardRow>
      )}

      {/* Downloaded — locally installed games, latest download first, so a
          just-downloaded game is one row away instead of a search away. */}
      {downloaded.length > 0 && (
        <CardRow icon={<FaDownload size={14} />} title={t('home.recentlyDownloaded')} count={installed?.count ?? downloaded.length}>
          {downloaded.map((g, i) => (
            <div key={g.rom_id} style={{ width: '132px', flexShrink: 0 }}>
              <GameTile game={g} onOpen={onOpen} onActiveCover={onBg}
                focusRef={firstList === 'dl' && i === 0 ? firstRef : undefined} focusable={visible} />
            </div>
          ))}
          {/* The row keeps its 15 latest; the tile at its end is every game on
              this machine, the count on the header says how many. */}
          {installed && (
            <div key={installed.key} style={{ width: '132px', flexShrink: 0 }}>
              <CollectionTile group={installed} onOpen={openCollection} focusable={visible} />
            </div>
          )}
        </CardRow>
      )}

      {/* Recently added */}
      {recent.length > 0 && (
        <CardRow icon={<FaRegClock size={16} />} title={t('home.recentlyAdded')} count={recent.length}>
          {recent.map((g, i) => (
            <div key={g.rom_id} style={{ width: '132px', flexShrink: 0 }}>
              <GameTile game={g} onOpen={onOpen} onActiveCover={onBg}
                focusRef={firstList === 'rc' && i === 0 ? firstRef : undefined} focusable={visible} />
            </div>
          ))}
        </CardRow>
      )}

      {/* Platforms */}
      {platforms.length > 0 && (
        <CardRow icon={<FaGamepad size={16} />} title={t('home.platforms')} count={platforms.length}>
          {platforms.map((g, i) => (
            <div key={g.key} style={{ width: '150px', flexShrink: 0 }}>
              <PlatformTile group={g} onOpen={openPlatform}
                focusRef={firstList === 'pf' && i === 0 ? firstRef : undefined} focusable={visible} />
            </div>
          ))}
        </CardRow>
      )}

      {/* Collections — the user's own. Autogenerated ones get their own row
          below: they're server-generated groupings rather than something the
          user curated, and the Collections tab already separates them the same
          way. Merged into one row they buried the handful of real collections. */}
      {ownCollections.length > 0 && (
        <CardRow icon={<FaLayerGroup size={15} />} title={t('home.collections')} count={ownCollections.length} onNearEnd={ownWin.onNearEnd}>
          {ownCollections.slice(0, ownWin.n).map((g, i) => (
            <div key={g.key} style={{ width: '132px', flexShrink: 0 }} onFocus={() => ownWin.onFocus(i)}>
              <CollectionTile group={g} onOpen={openCollection}
                focusRef={firstList === 'cl' && i === 0 ? firstRef : undefined} focusable={visible} />
            </div>
          ))}
        </CardRow>
      )}

      {/* Autogenerated (virtual) collections */}
      {virtualCollections.length > 0 && (
        <CardRow icon={<FaLayerGroup size={15} />} title={t('home.virtualCollections')} count={virtualCollections.length} onNearEnd={virtWin.onNearEnd}>
          {virtualCollections.slice(0, virtWin.n).map((g, i) => (
            <div key={g.key} style={{ width: '132px', flexShrink: 0 }} onFocus={() => virtWin.onFocus(i)}>
              <CollectionTile group={g} onOpen={openCollection}
                focusRef={firstList === 'vc' && i === 0 ? firstRef : undefined} focusable={visible} />
            </div>
          ))}
        </CardRow>
      )}

      {continuePlaying.length === 0 && downloaded.length === 0 && recent.length === 0 && platforms.length === 0 && collections.length === 0 && (
        // Straight out of the setup wizard the rows are empty because the first
        // fetch is still running, not because the library is. Saying "no games"
        // there is wrong for the few seconds it lasts — and it's the first thing
        // a new user ever reads. While the backend reports a fetch in flight (or
        // a library that hasn't finished loading), show the skeleton the rest of
        // the app uses for the same wait; the verdict can keep until it's true.
        // `fetching` is exactly the condition the loader above re-polls every 3s,
        // so the skeleton is guaranteed to resolve on its own rather than
        // latching on a state nothing re-fetches out of.
        (!offline && fetching)
          ? <HomeSkeleton />
          : (
            <div style={{ padding: '16px', color: V2.fgMuted, fontSize: '13px' }}>
              {offline ? t('home.noDownloadedOffline') : t('home.noGamesYet')}
            </div>
          )
      )}
    </div>
  );
}

const GROUPS_FIRST = 48, GROUPS_CHUNK = 36;

export function GroupsPanel({ mode, visible, onOpenGroup, svcStatus }:
  { mode: 'platform' | 'collection'; visible: boolean; onOpenGroup: (mode: string, g: LibGroup, gs: LibGroup[]) => void; svcStatus: any }) {
  const c0 = _groupsCache[mode];
  const [groups, setGroups] = useState<LibGroup[]>(c0 || []);
  const [loading, setLoading] = useState(!c0);
  const offline = svcStatus?.connection === 'offline_cached' || svcStatus?.connection === 'disconnected';

  // Silent refresh each time the tab becomes visible (and on connectivity
  // flips while visible — offline filters the list to downloaded-only). The
  // seq guard drops stale responses when the user bumper-cycles faster than
  // the RPC; the JSON compare skips the setState (and the full grid
  // re-render) when nothing changed, which is the common case.
  const seq = useRef(0);
  useEffect(() => {
    if (!visible) return;
    let retry: any = null;
    const load = async () => {
      const s = ++seq.current;
      try {
        const res = await getLibraryGroups(mode);
        if (s !== seq.current) return;
        if (res?.success) {
          const next: LibGroup[] = res.groups || [];
          // Same first-run trap as HomePanel: an answer given before the
          // initial fetch lands is empty and correct, and must not become the
          // cached seed. Show it, don't persist it, and come back for the
          // real one.
          if (res.library_ready === false) {
            setGroups(next);
            retry = setTimeout(() => { if (s === seq.current) load(); }, 3000);
            return;
          }
          if (JSON.stringify(next) !== JSON.stringify(_groupsCache[mode])) {
            _groupsCache[mode] = next;
            persistGroupsCache();
            setGroups(next);
          }
        } else if (!_groupsCache[mode]) {
          setGroups([]);
        }
      } catch (e) {
        console.error('get_library_groups failed', e);
      } finally {
        if (s === seq.current) setLoading(false);
      }
    };
    load();
    // Re-fetch on a manual "Refresh library" (account menu) so a same-tab
    // refresh shows up immediately instead of waiting for a tab switch.
    _libRefreshListeners.add(load);
    return () => { clearTimeout(retry); _libRefreshListeners.delete(load); };
    // library_ready is in here so a fetch FINISHING re-loads the panel. Without
    // it the only triggers were a visibility flip, a connectivity flip, and the
    // 3s self-retry the not-ready answer schedules — so a panel that was handed
    // an empty pre-fetch answer and then lost its retry chain (any effect
    // re-run cancels the pending timer) sat on "No games found." until the app
    // was restarted, with a full library behind it. This makes the transition
    // itself the trigger, which is what it should always have been.
  }, [visible, offline, svcStatus?.library_ready]);

  // visible in the ready flag so the focus grab refires on each return to the
  // tab (the panel no longer remounts). Backing out of a group should land on
  // the group you were just in, not the first tile — getLibGroupHolder() still
  // holds the last-viewed group (updated on open AND on L1/R1 paging).
  const heldGroup = getLibGroupHolder();
  const lastKey = heldGroup && heldGroup.mode === mode ? heldGroup.group.key : null;
  const focusKey = (lastKey && groups.some((g) => g.key === lastKey)) ? lastKey : (groups[0]?.key ?? null);
  const firstGroupRef = useAutoFocus(visible && !loading && groups.length > 0, `${mode}:${focusKey}`);
  // Stable (see HomePanel's openPlatform): the memo'd tiles skip re-rendering
  // when the panel re-renders around them.
  const openGroupLatest = useRef({ onOpenGroup, mode, groups });
  openGroupLatest.current = { onOpenGroup, mode, groups };
  const openGroup = useCallback((g: LibGroup) => {
    const l = openGroupLatest.current;
    l.onOpenGroup(l.mode, g, l.groups);
  }, []);

  // ---- L2/R2 letter scrubbing -------------------------------------------
  // Displayed order (regular/favorite/smart share one section, virtual has
  // its own, so the jump order must match what's on screen, not raw order).
  const order: LibGroup[] = mode === 'platform' ? groups
    : ([['favorite', 'collection', 'smart'], ['virtual']] as string[][])
        .flatMap((kinds) => groups.filter((g) => kinds.includes(g.kind || 'collection')));
  const orderRef = useRef<LibGroup[]>(order);
  orderRef.current = order;
  // Windowed mount (collection mode): RomM can autogenerate hundreds of virtual
  // collections, and this panel stays mounted (hidden) after its first visit,
  // so all ~380 collage tiles (~1,400 images) used to sit in the DOM behind
  // every later screen and re-render with it. Mount the first GROUPS_FIRST,
  // always cover the tile focus returns to, and grow as the end nears.
  const [winN, setWinN] = useState(GROUPS_FIRST);
  const focusIdx = focusKey ? order.findIndex((g) => g.key === focusKey) : -1;
  const limit = mode === 'platform' ? order.length
    : Math.min(order.length, Math.max(winN, focusIdx + 1 + GROUPS_CHUNK));
  const mountedKeys = useMemo(() => new Set(order.slice(0, limit).map((g) => g.key)), [order, limit]);
  const sentinelRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (limit >= order.length) return;
    const el = sentinelRef.current;
    const bump = () => setWinN((n) => Math.max(n, limit) + GROUPS_CHUNK);
    if (!el || typeof IntersectionObserver === 'undefined') { bump(); return; }
    let io: IntersectionObserver | null = null;
    try {
      io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) bump(); }, { rootMargin: '800px' });
      io.observe(el);
    } catch { bump(); }
    return () => { try { io?.disconnect(); } catch { } };
  }, [limit, order.length]);
  // Every tile registers its DOM node so the jump can (a) locate the currently
  // focused tile via .gpfocus containment and (b) force focus onto the target.
  const tileEls = useRef(new Map<string, any>());
  // Cached per (key, autoKey): a fresh callback ref each render would make
  // React detach/reattach it and defeat the tiles' memo on every re-render.
  const tileRefCache = useRef(new Map<string, (el: any) => void>());
  const tileRef = (key: string, autoKey: string | null) => {
    const k = `${key}\0${autoKey ?? ''}`;
    let f = tileRefCache.current.get(k);
    if (!f) {
      f = (el: any) => {
        if (el) tileEls.current.set(key, el); else tileEls.current.delete(key);
        if (key === autoKey) firstGroupRef.current = el;
      };
      tileRefCache.current.set(k, f);
    }
    return f;
  };
  // Big centered letter overlay while scrubbing (Big Picture-style).
  const [scrubLetter, setScrubLetter] = useState<string | null>(null);
  const scrubTimer = useRef<any>(null);
  useEffect(() => () => clearTimeout(scrubTimer.current), []);
  const showScrubRef = useRef<(l: string) => void>(() => { });
  showScrubRef.current = (l) => {
    setScrubLetter(l);
    clearTimeout(scrubTimer.current);
    scrubTimer.current = setTimeout(() => setScrubLetter(null), 750);
  };
  const jumpRef = useRef<(dir: 1 | -1) => void>(() => { });
  jumpRef.current = (dir) => {
    const ord = orderRef.current;
    if (!ord.length) return;
    const focusEl = _gpFocusEl();
    let cur = ord.findIndex((o) => {
      const el = tileEls.current.get(o.key);
      return !!(el && focusEl && el.contains(focusEl));
    });
    if (cur < 0) cur = 0;
    const target = _scrubTargetIdx(ord.map((o) => o.label), cur, dir);
    const g = ord[target];
    const el = tileEls.current.get(g.key);
    if (!el && target !== cur) {
      // Past the mounted window: mount up to it, then jump once it exists.
      setWinN((n) => Math.max(n, target + 1 + GROUPS_CHUNK));
      setTimeout(() => {
        const e2 = tileEls.current.get(g.key);
        if (!e2) return;
        _forceGamepadFocus(e2);
        try { e2.scrollIntoView({ block: 'center', behavior: 'smooth' }); } catch { /* ignore */ }
      }, 60);
      playSteamSound('deck_ui_tab_transition_01');
    }
    if (el && target !== cur) {
      _forceGamepadFocus(el);
      try { el.scrollIntoView({ block: 'center', behavior: 'smooth' }); } catch { /* ignore */ }
      playSteamSound('deck_ui_tab_transition_01');
    }
    showScrubRef.current(_scrubLetterOf(g.label));
  };
  useEffect(() => {
    if (!visible) return;
    setLetterJump((d: 1 | -1) => jumpRef.current(d));
    // Fast-scroll glimpse: tiles report rapid focus moves here.
    setScrubGlimpse((l: string) => showScrubRef.current(l));
    return () => { setLetterJump(null); setScrubGlimpse(null); };
  }, [visible]);
  const scrubOverlay = <ScrubOverlay letter={scrubLetter} />;
  // -----------------------------------------------------------------------

  if (loading) return <GroupGridSkeleton />;
  if (groups.length === 0) {
    // "No games found." is a verdict, and during a fetch it's a wrong one — the
    // library is on its way, not absent. Show the same shimmering grid a first
    // load shows, so an empty Platforms tab mid-fetch reads as work in progress
    // rather than an empty server.
    //
    // Skeleton only, no caption. The banner directly above is already
    // saying "Loading your library… 2,300 of 14,112 games", and a second copy
    // of the same sentence under the grid reads as two different things
    // happening. The shimmer's job here is only to show the tab isn't empty.
    if (svcStatus?.library_progress || svcStatus?.library_ready === false) {
      return <GroupGridSkeleton />;
    }
    return (
      <div style={{ padding: '16px', color: V2.fgMuted, fontSize: '13px' }}>
        {offline
          ? (mode === 'collection' ? t('groups.collectionsOffline') : t('groups.noDownloadedOffline'))
          : (mode === 'collection' ? t('groups.noCollections') : t('groups.noGames'))}
      </div>
    );
  }
  if (mode === 'platform') {
    return (
      <Focusable noFocusRing {...NAV_MAINTAIN_X}
        style={{
          display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))',
          // 16px + the 8px tab spacer = 24px above row one; the bottom gap
          // comes from v2Page's 64px page padding, which nets ~22px of visible
          // clearance above Steam's 42px footer legend once scrolled — the
          // same breathing room as the top.
          gap: '14px', padding: '16px 16px 0',
        }}
      >
        {groups.map((g) => <PlatformTile key={g.key} group={g} onOpen={openGroup} focusRef={tileRef(g.key, focusKey)} focusable={visible} />)}
        {scrubOverlay}
      </Focusable>
    );
  }
  // Collections grouped into sections like RomM's collection index: regular,
  // favorite and smart collections share one list (smart told apart by its
  // bolt badge), virtual (autogenerated) ones get their own section.
  const sections: { title: string; kinds: string[] }[] = [
    { title: t('groups.sectionCollections'), kinds: ['favorite', 'collection', 'smart'] },
    { title: t('groups.sectionVirtual'), kinds: ['virtual'] },
  ];
  // Focus target across all sections: the remembered group (focusKey) if it
  // renders here, else the very first rendered tile.
  let firstKey: string | null = null;
  for (const s of sections) {
    const it = groups.find((g) => s.kinds.includes(g.kind || 'collection'));
    if (it) { firstKey = it.key; break; }
  }
  if (focusKey && groups.some((g) => g.key === focusKey)) firstKey = focusKey;
  return (
    <div style={{ paddingTop: '16px' }}>
      {scrubOverlay}
      {sections.map((s) => {
        const items = groups.filter((g) => s.kinds.includes(g.kind || 'collection') && mountedKeys.has(g.key));
        if (items.length === 0) return null;
        return (
          <div key={s.title} style={{ marginBottom: '6px' }}>
            <div style={{
              fontSize: '11px', fontWeight: 700, letterSpacing: '0.06em',
              textTransform: 'uppercase', color: V2.fgMuted, padding: '6px 16px 10px',
              display: 'flex', alignItems: 'center', gap: '6px',
            }}>
              <FaBookmark size={10} /><span>{s.title}</span>
            </div>
            <Focusable noFocusRing {...NAV_MAINTAIN_X}
              style={{
                display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(132px, 1fr))',
                gap: '18px 16px', padding: '0 16px 8px',
              }}
            >
              {items.map((g) => <CollectionTile key={g.key} group={g} onOpen={openGroup} focusRef={tileRef(g.key, firstKey)} focusable={visible} />)}
            </Focusable>
          </div>
        );
      })}
      {limit < order.length && <div ref={sentinelRef} style={{ height: '1px' }} />}
    </div>
  );
}

// Slim, full-width strip shown ONLY when the backend reports a non-online
// connection state. It explains what offline means rather than just flagging an
// error: cached browse + downloaded-game launch keep working, and any saves made
// offline will sync on reconnect. Self-hides when online so the normal case is
// untouched. Reads connection/snapshot_fetched_at/pending_saves from
// get_service_status (see main.py get_service_status).
// "Your library moved on RomM" — the announce half of the detect/apply split.
// Same frame as OfflineBanner (dot + title + detail, identical geometry) so the
// library never has two visual grammars for "something is up", with one action
// on the right. Deliberately NOT a toast: a toast is a fire-and-forget report of
// something that already happened, and this is a standing offer that has to
// survive being ignored, tabbed away from, and come back to.
export function StaleLibraryBanner({ status }: { status: any }) {
  const stale = useStaleLibrary();
  const [busy, setBusy] = useState(false);
  const [focused, setFocused] = useState(false);
  // A fetch in flight already draws the loading banner, and stacking this on
  // top would offer an Update button for work that is running.
  if (!stale || status?.library_progress) return null;

  const bits = [];
  if (stale.added) bits.push(t('stale.added', { count: stale.added, n: stale.added.toLocaleString() }));
  if (stale.removed) bits.push(t('stale.removed', { count: stale.removed, n: stale.removed.toLocaleString() }));
  // Name the platforms while the list is short enough to read — that is what
  // turns "something changed" into "I know what this is and whether I care".
  // The SUBJECT of the headline, not a trailing clause: as a suffix on the
  // second line it landed as "from your last sync in Game Boy Advance", which
  // reads as though the sync itself happened in GBA.
  const what = stale.platforms.length === 0 ? t('stale.yourLibrary')
    : stale.platforms.length <= 3 ? stale.platforms.join(', ')
      : t('stale.platforms', { count: stale.platforms.length });

  const onUpdate = async () => {
    if (busy) return;
    setBusy(true);
    try { await _applyStaleUpdate(); } finally { setBusy(false); }
  };

  // The whole bar is the focus target, not just the pill: spatial navigation
  // from the covers below picks by horizontal overlap, and a small pill at the
  // far right never overlapped the first cover, so Up skipped it for the nav.
  return (
    <Focusable noFocusRing
      onActivate={onUpdate} onClick={onUpdate}
      onOKActionDescription={t('common.update')}
      onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}
      onMouseEnter={() => setFocused(true)} onMouseLeave={() => setFocused(false)}
      style={{
        display: 'flex', alignItems: 'center', gap: '10px',
        margin: '0 16px 8px', padding: '8px 12px', cursor: busy ? 'default' : 'pointer',
        background: focused ? V2.surfaceHover : V2.surface,
        border: `1px solid ${focused ? V2.brand : V2.borderStrong}`,
        borderRadius: V2.radiusMd, fontSize: '12px',
        transition: 'background 0.15s, border-color 0.15s, box-shadow 0.15s',
        ...V2Focus.flat(focused, { glow: true }),
      }}>
      <div style={{
        width: '8px', height: '8px', borderRadius: '50%', flexShrink: 0,
        background: V2.brand, boxShadow: `0 0 6px ${V2.brand}`,
      }} />
      <div style={{ minWidth: 0, flex: 1 }}>
        <div style={{ fontWeight: 600, color: V2.fg }}>
          {/* Row counts, pre-grouping — so this says what changed on the
              server, not how many library entries will appear. */}
          {bits.length ? t('stale.changedWith', { what, bits: bits.join(', ') }) : t('stale.changed', { what })}
        </div>
        <div style={{ color: V2.fgMuted, marginTop: '1px' }}>
          {busy ? t('stale.fetching') : t('stale.lastSync')}
        </div>
      </div>
      <RowActionPill label={busy ? t('stale.updating') : t('common.update')} active={focused} busy={busy} />
    </Focusable>
  );
}

// Every start connects, mostly within a few seconds: with a library on screen
// that is only worth a banner once it drags on.
const SLOW_CONNECT_MS = 5000;
let _connectingSince = 0;      // not the banner's own: pages come and go meanwhile

function useSlowConnect(connecting: boolean): boolean {
  const [, tick] = useState(0);
  useEffect(() => {
    if (!connecting) { _connectingSince = 0; return; }
    _connectingSince ||= Date.now();
    const left = _connectingSince + SLOW_CONNECT_MS - Date.now();
    if (left <= 0) { tick((n) => n + 1); return; }
    const timer = setTimeout(() => tick((n) => n + 1), left);
    return () => clearTimeout(timer);
  }, [connecting]);
  return connecting && _connectingSince > 0 && Date.now() - _connectingSince >= SLOW_CONNECT_MS;
}

export function OfflineBanner({ status }: { status: any }) {
  const conn = status?.connection;
  const slow = useSlowConnect(conn === 'connecting');
  // A library fetch in flight is worth a banner even when the connection is
  // healthy — that IS the normal case, since auth completes long before the
  // fetch does. Without this the loading state was unreachable in practice.
  // ...but only when there is nothing else to look at. From the second run on,
  // the library is already on screen and the sticky fetch toast is narrating
  // the walk wherever the user goes — the banner then said the same thing a
  // second time, directly above it. On a first run the toast can't do the job
  // alone: the page behind it is empty, and the emptiness is the thing that
  // needs explaining. So the progress-only banner is the first-run banner.
  const loading = status?.library_progress && !status?.snapshot_fetched_at;
  if (!conn || (conn === 'online' && !loading)) return null;
  if (conn === 'connecting' && status?.snapshot_fetched_at && !status?.library_progress && !slow) return null;

  // Distinguish "the Deck has no internet" from "the Deck is online but the
  // RomM server isn't responding" — same offline browse experience, but the
  // cause (and what the user should check) is different.
  const reason = status?.unreachable_reason;
  const airplane = reason === 'airplane_mode';
  // 'airplane_mode' and 'no_network' share the "device has no connectivity"
  // experience; only the remedy copy differs (toggle airplane vs. join a
  // network). 'server_unreachable' is the device-online-but-server-down case.
  const noNetwork = airplane || reason === 'no_network';
  // The server answered and refused the token or password: waiting won't help.
  const authRejected = reason === 'auth_rejected';
  const pending = status?.pending_saves || 0;

  // Short title fragment + remedy sentence for the no-connectivity cases.
  const netTitle = airplane ? t('offline.airplane') : t('offline.noInternet');
  const netRemedy = airplane ? t('offline.airplaneRemedy') : t('offline.networkRemedy');

  let dot = V2.warning, title = '', detail = '';
  if (conn === 'connecting' || (conn === 'online' && loading)) {
    dot = V2.fgMuted;
    // Connecting is over in well under a second; the rest of the wait is the
    // library, so say so and put a number on it. A count that moves is what
    // separates "busy" from "hung" — which is the whole reason a big library
    // felt broken. No percentage bar: it implies an ETA we can't honour when
    // the server stalls mid-fetch.
    const prog = status?.library_progress;
    // Nothing has ever been fetched, so there is nothing downloaded to fall
    // back on — the "play your downloaded games meanwhile" line is only true
    // from the second run onward, and on a first run it points at an empty
    // library. snapshot_fetched_at is present in both status branches and is
    // null until a fetch has succeeded once.
    const firstRun = !status?.snapshot_fetched_at;
    const meanwhile = firstRun ? '' : t('offline.meanwhile');
    if (prog?.platform_name && prog?.platform_total > 0) {
      // A scoped walk — reconciliation re-reading the platforms that actually
      // changed, not the library. The banner used to report only the raw
      // counter, so a 17,000-ROM c64 walk looked identical to a full fetch of
      // a library that size and gave no hint why it was happening. The toast
      // has carried platform_name/index all along; this is the same payload.
      title = t('offline.updatingLibrary');
      detail = t('offline.progressPlatform', { platform: prog.platform_name,
        loaded: (prog.platform_loaded ?? 0).toLocaleString(), total: prog.platform_total.toLocaleString() })
        + (prog.platform_count > 1 ? t('offline.platformOf', { index: prog.platform_index, count: prog.platform_count }) : '')
        + `${meanwhile}.`;
    } else if (prog?.total > 0) {
      title = t('offline.loadingLibrary');
      detail = t('offline.progressGames', { loaded: (prog.loaded ?? 0).toLocaleString(), total: prog.total.toLocaleString() }) + `${meanwhile}.`;
    } else {
      title = prog ? t('offline.loadingLibrary') : t('offline.connecting');
      detail = firstRun ? t('offline.firstRun') : t('offline.readyMeanwhile');
    }
  } else if (authRejected) {
    dot = V2.danger;
    title = t('offline.signInAgain');
    detail = t('offline.tokenRevoked');
  } else if (conn === 'offline_cached') {
    dot = V2.warning;
    title = noNetwork ? t('offline.showingDownloaded', { title: netTitle }) : t('offline.serverUnreachableDownloaded');
    detail = noNetwork ? t('offline.onlySaved', { remedy: netRemedy }) : t('offline.serverNotResponding');
  } else { // 'disconnected' — no cached library to show
    dot = V2.danger;
    title = noNetwork ? netTitle : t('offline.serverUnreachable');
    detail = noNetwork ? netRemedy : t('offline.onlineButServer');
  }

  const short = window.innerHeight < 500;
  return (
    <div style={{
      display: 'flex', alignItems: 'center', gap: '10px',
      margin: '0 16px 8px', padding: short ? '6px 12px' : '8px 12px',
      background: V2.surface, border: `1px solid ${V2.borderStrong}`,
      borderRadius: V2.radiusMd, fontSize: '12px',
    }}>
      <div style={{
        width: '8px', height: '8px', borderRadius: '50%', flexShrink: 0,
        background: dot, boxShadow: `0 0 6px ${dot}`,
      }} />
      {/* On a short screen (RG556, 480 CSS px) title and detail share a line,
          wrapping only when the text doesn't fit: a fixed two-line banner
          pushed the first shelf far enough down that focusing it scrolled
          this banner under the sticky nav bar. */}
      <div style={{ minWidth: 0 }}>
        <span style={{ fontWeight: 600, color: V2.fg, display: short ? 'inline' : 'block' }}>{title}</span>
        {short ? <span style={{ color: V2.fgMuted }}> · </span> : null}
        <span style={{ color: V2.fgMuted, marginTop: '1px', display: short ? 'inline' : 'block' }}>{detail}</span>
        {conn !== 'connecting' && pending > 0 && (
          <div style={{ color: V2.brandHover, marginTop: '4px', fontWeight: 600 }}>
            {t('otherLudo.waiting', { count: pending })}
          </div>
        )}
      </div>
    </div>
  );
}

// Another Ludo has the auto-sync lock, so this one is browsing only.
//
// Both shells set app_id "ludo" and therefore share ~/.config/ludo, which is
// deliberate — the AppImage in Desktop Mode and the plugin in Gaming Mode are
// one account, one library, one set of settings. What they cannot share is the
// save watcher: AutoSyncLock hands it to whichever started first, and the other
// simply doesn't sync. Correct, and until now invisible — the UI went on
// looking exactly like a working sync.
//
// Same chrome as OfflineBanner above rather than a new shape: it answers the
// same kind of question ("why isn't my library/saves doing the thing"), so it
// gets the same dot-title-detail row in the same place.
export function SyncBlockedBanner({ status }: { status: any }) {
  if (!status?.sync_blocked) return null;
  const pending = status?.pending_saves || 0;
  return (
    <div style={{
      display: 'flex', alignItems: 'center', gap: '10px',
      margin: '0 16px 8px', padding: '8px 12px',
      background: V2.surface, border: `1px solid ${V2.borderStrong}`,
      borderRadius: V2.radiusMd, fontSize: '12px',
    }}>
      <div style={{
        width: '8px', height: '8px', borderRadius: '50%', flexShrink: 0,
        background: V2.warning, boxShadow: `0 0 6px ${V2.warning}`,
      }} />
      <div style={{ minWidth: 0 }}>
        <div style={{ fontWeight: 600, color: V2.fg }}>
          {t('otherLudo.title')}
        </div>
        <div style={{ color: V2.fgMuted, marginTop: '1px' }}>
          {/* Names the fix, not the mechanism. "Close it" is the whole remedy,
              and nothing is lost either way — the other instance is doing the
              syncing, and both read the same library. */}
          {t('otherLudo.body')}
        </div>
        {pending > 0 && (
          <div style={{ color: V2.brandHover, marginTop: '4px', fontWeight: 600 }}>
            {t('otherLudo.waiting', { count: pending })}
          </div>
        )}
      </div>
    </div>
  );
}

// RomM can push "Install on device" here, but this sign-in belongs to another
// device record (installs from before RomM 5.4 paired that way). Same chrome as
// the banners above; the action opens the connection page, where pairing with
// the QR code again moves Ludo onto the device RomM installs to.
export function InstallsRepairBanner({ status }: { status: any }) {
  const [focused, setFocused] = useState(false);
  if (!status?.install_not_bound || status?.connection !== 'online') return null;
  const onPair = () => showModal(<PairAgainModal />);
  return (
    <div style={{
      display: 'flex', alignItems: 'center', gap: '10px',
      margin: '0 16px 8px', padding: '8px 12px',
      background: V2.surface, border: `1px solid ${V2.borderStrong}`,
      borderRadius: V2.radiusMd, fontSize: '12px',
    }}>
      <div style={{
        width: '8px', height: '8px', borderRadius: '50%', flexShrink: 0,
        background: V2.brand, boxShadow: `0 0 6px ${V2.brand}`,
      }} />
      <div style={{ minWidth: 0, flex: 1 }}>
        <div style={{ fontWeight: 600, color: V2.fg }}>
          {t('installs.title')}
        </div>
        <div style={{ color: V2.fgMuted, marginTop: '1px' }}>
          {t('installs.body')}
        </div>
      </div>
      <Focusable noFocusRing
        onActivate={onPair} onClick={onPair}
        onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}
        onMouseEnter={() => setFocused(true)} onMouseLeave={() => setFocused(false)}
        style={{
          flexShrink: 0, padding: '5px 14px', borderRadius: V2.radiusPill,
          cursor: 'pointer', fontSize: '12px', fontWeight: 700, whiteSpace: 'nowrap',
          background: focused ? V2.brandHover : V2.brand, color: '#fff',
          border: `1px solid ${focused ? V2.brandHover : V2.brand}`,
          transition: 'background 0.15s, border-color 0.15s',
        }}>
        {t('pair.again')}
      </Focusable>
    </div>
  );
}

// The QR from the setup wizard, in a modal over the library: re-pairing keeps
// the server, folders and device, so there is nothing else to walk through.
// The backend names this device to RomM, so the new sign-in binds to it and
// installs pushed from the web reach it; the banner goes once that's true.
export function PairAgainModal({ closeModal }: { closeModal?: () => void }) {
  const [url, setUrl] = useState('');
  useEffect(() => { getConfig().then((c: any) => setUrl(String(c?.url || ''))).catch(() => { }); }, []);
  const { qr, retry } = useQrPairing(url, !!url, () => {
    toaster.toast({ title: t('pair.paired'), body: t('pair.pairedBody') });
    closeModal?.();
  });
  const failed = qr.status === 'error';
  return (
    <PickerModal title={t('pair.again')} closeModal={closeModal}
      message={t('pair.scan')}
      items={[
        ...(failed && !qr.unavailable ? [{ key: 'retry', label: t('pair.newCode'), keepOpen: true, onSelect: retry }] : []),
        { key: 'close', label: t('common.cancel'), onSelect: () => { } },
      ]}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '16px', padding: '4px 8px 14px', minHeight: '148px' }}>
        <div style={{
          width: '148px', height: '148px', flexShrink: 0, borderRadius: V2.radiusMd, overflow: 'hidden',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          background: qr.matrix ? 'transparent' : V2.surface, lineHeight: 0,
          opacity: qr.status === 'approved' ? 0.35 : 1, transition: 'opacity 0.3s ease',
        }}>
          {qr.matrix ? <QrCode matrix={qr.matrix} size={148} /> : null}
        </div>
        <div style={{ minWidth: 0, display: 'flex', flexDirection: 'column', gap: '6px' }}>
          {qr.userCode && (
            <div style={{ fontFamily: 'monospace', fontSize: '20px', fontWeight: 700, letterSpacing: '0.18em', color: V2.fg }}>
              {qr.userCode}
            </div>
          )}
          {!qr.matrix && qr.verifyUrl && (
            <div style={{ fontSize: '12px', color: V2.fg2, wordBreak: 'break-all' }}>{qr.verifyUrl}</div>
          )}
          <div style={{ fontSize: '13px', color: failed ? V2.danger : V2.fgMuted }}>
            {failed ? qr.message
              : qr.status === 'approved' ? t('pair.approved')
              : qr.status === 'waiting' ? t('pair.waiting')
              : t('pair.gettingCode')}
          </div>
        </div>
      </div>
    </PickerModal>
  );
}

// Route component for /romm-sync-library. Hosts the tabs page permanently and
// stacks the inner pages (game grid, game detail, settings family) on top as
// internal views, so backing out of any of them re-shows the still-mounted
// tabs tree instead of rebuilding it (see the LibView comment above).
// What a focusable says (its name, for one that is an icon alone), for
// recognising it again after its page is rebuilt.
const rowText = (el: Element) => ((el as HTMLElement).innerText?.trim() || el.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim();

export function LibraryRootPage() {
  const [stack, setStack] = useState<LibView[]>([]);
  // The preferred language, for the tiles' chip and the grids' filter. The
  // remembered value paints first; the backend's answer corrects it.
  // With "Same as Ludo" on, a change of interface language carries over.
  const uiLocale = useLocale();
  useEffect(() => {
    loadRegionOrder().then((r: any) => {
      if (!r?.success) return;
      setPrefLang(String(r.language || ''));
      syncPrefLangToUi(String(r.language || ''));
    }).catch(() => { });
  }, [uiLocale]);
  const viewRef = useRef<HTMLDivElement | null>(null);
  const tabsRef = useRef<HTMLDivElement | null>(null);
  // The game whose detail page is on top, so backing out lands on its tile.
  const returnRomId = useRef<number | null>(null);
  // Which row had focus in the view a push covered, so backing out lands on it
  // rather than on the page's first row. A view is rebuilt when it comes back,
  // so the row is recognised by what it says (its text, and which of the rows
  // saying that it is) — NOT by its position: a page fills in as it loads, rows
  // above this one arriving late, and a position then points at a different row
  // for a moment before the right one exists. One entry per pushed view, popped
  // with it.
  type FocusSig = { text: string; nth: number };
  const sigOf = (el: Element, host: HTMLElement): FocusSig => {
    const text = rowText(el);
    const same = Array.from(host.querySelectorAll('[tabindex]')).filter((e) => rowText(e) === text);
    return { text, nth: Math.max(0, same.indexOf(el)) };
  };
  const findSig = (sig: FocusSig): HTMLElement | null => {
    const host = viewRef.current;
    if (!host) return null;
    const same = Array.from(host.querySelectorAll('[tabindex]')).filter((e) => rowText(e) === sig.text);
    return (same[sig.nth] as HTMLElement) ?? null;
  };
  const stackRef = useRef<LibView[]>([]);
  const savedFocus = useRef<({ sig: FocusSig | null; scroll: number })[]>([]);
  const restoreSig = useRef<FocusSig | null>(null);
  // The page's scroll position goes with it. Rebuilt at the top and then
  // scrolled to the focused row a moment later, the page visibly jumps.
  const restoreScroll = useRef<number | null>(null);
  const scroller = () => (viewRef.current ?? tabsRef.current)?.querySelector('.romm-ui') as HTMLElement | null;
  useEffect(() => {
    setLibViewHooks(
      (v) => {
        if (v === 'game') returnRomId.current = getLibGameHolder()?.rom_id ?? null;
        const host = viewRef.current;
        const cur = _gpFocusEl();
        // A game opened over another game's page (started from Steam) takes its
        // place: the page reads one holder, so two can't be stacked.
        const onGame = (s: LibView[]) => v === 'game' && s[s.length - 1] === 'game';
        if (!onGame(stackRef.current)) savedFocus.current.push({
          sig: host && cur && host.contains(cur) && rowText(cur) ? sigOf(cur, host) : null,
          scroll: scroller()?.scrollTop ?? 0,
        });
        setStack((s) => (onGame(s) ? [...s] : [...s, v]));
      },
      () => {
        const { sig: saved, scroll } = savedFocus.current.pop() ?? { sig: null, scroll: 0 };
        // Only between pages like Settings and what it opens: the tabs below
        // manage their own focus, and a grid and its game have a tile to land on.
        const st = stackRef.current;
        const beneath = st[st.length - 2];
        if (beneath && beneath !== 'grid' && st[st.length - 1] !== 'game' && saved != null) {
          restoreSig.current = saved;
          restoreScroll.current = scroll;
          // Pages that autofocus on mount aim at this instead of their first item.
          setReturnFocusTarget(() => findSig(saved), null, 1000);
        } else { restoreSig.current = null; restoreScroll.current = st[st.length - 1] === 'game' ? scroll : null; }
        setStack((s) => {
        // Backing out of a game page: the view underneath re-runs its
        // first-item autofocus (a grid remounts outright). Point that at the
        // game the user opened, if its tile is on screen, for the autofocus
        // window and the grid's tiles arriving a little after it.
        const romId = returnRomId.current;
        if (s[s.length - 1] === 'game' && romId != null) {
          returnRomId.current = null;
          setReturnFocusTarget(() => tileElFor(romId), romId, 1000);
        }
        return s.slice(0, -1);
      });
      },
    );
    return () => setLibViewHooks(null, null);
  }, []);

  // Logged-out guard: after a logout the credentials are cleared, but the tile
  // still launches straight into this route (and Back can land here too). If
  // RomM is no longer configured, don't show a stale signed-out home — bounce to
  // the setup wizard so the only way forward is signing back in.
  useEffect(() => {
    (async () => {
      try {
        const c = await getConfig();
        if (!c?.configured) {
          try { Navigation.NavigateBack(); } catch { /* ignore */ }
          setTimeout(() => { try { Navigation.Navigate("/romm-sync-setup"); } catch { /* ignore */ } }, 60);
        }
      } catch { /* ignore */ }
    })();
  }, []);
  stackRef.current = stack;
  // Before the first paint of the uncovered view: it is at the saved scroll
  // from its first frame, not at the top for one and then jumping.
  useLayoutEffect(() => {
    const y = restoreScroll.current;
    if (y == null) return;
    restoreScroll.current = null;
    const el = scroller();
    if (el) el.scrollTop = y;
  }, [stack]);
  const top = stack.length ? stack[stack.length - 1] : null;
  // The interface's language. The route itself stays mounted on a change (its
  // RouteGuard opts out of the remount), so the view stack and the page the
  // user is on survive; the content below is keyed instead, and redraws in the
  // new language where it stands.
  const locale = useLocale();

  // An internally pushed view gets no route-change focus pass from Steam (that
  // only happens on real navigation), so pull gamepad focus onto its first
  // focusable element — unless the page's own autofocus (e.g. the grid's first
  // tile) already landed inside it. On pop, no work is needed here: the tab
  // panels' useAutoFocus re-fires when their `visible` flips back on and lands
  // on the first item, exactly what a route remount used to do.
  useEffect(() => {
    if (!top) return;
    const back = restoreSig.current;
    if (back) {
      // Coming back: wait for the row to exist and put focus on it, and on
      // nothing else meanwhile — a stand-in row would flash its highlight. The
      // page's own autofocus can still land on its first item until ~320ms, so
      // focus is held on the row until then; after that it is the user's.
      const t0 = Date.now();
      let got = false;
      const iv = setInterval(() => {
        try {
          const age = Date.now() - t0;
          const target = findSig(back);
          if (target && (age < 400 || !got) && _gpFocusEl() !== target) _forceGamepadFocus(target);
          if (target) got = true;
          if (age >= 400 && got) { clearInterval(iv); return; }
          if (age > 1500) {
            clearInterval(iv);
            // The row never came back (it is gone): fall back to the first one.
            const host = viewRef.current;
            const cur = _gpFocusEl();
            if (host && !(cur && host.contains(cur))) {
              const first = host.querySelector('[tabindex]') as HTMLElement | null;
              if (first) _forceGamepadFocus(first);
            }
          }
        } catch { /* ignore */ }
      }, 16);
      return () => clearInterval(iv);
    }
    const timers = [80, 240, 500].map((d) => setTimeout(() => {
      try {
        const host = viewRef.current;
        if (!host) return;
        const cur = _gpFocusEl();
        if ((cur && host.contains(cur)) || focusIsInDialogOver(host)) return;
        const first = host.querySelector('[tabindex]') as HTMLElement | null;
        if (first) _forceGamepadFocus(first);
      } catch { /* ignore */ }
    }, d));
    return () => timers.forEach(clearTimeout);
  }, [top]);

  return (
    <Fragment key={locale}>
      {/* Never unmounts while inside the library — that's the whole point.
          NOTE display:none does NOT remove hidden Focusables from gamepad nav
          (verified on-device — they linger as 0×0 "phantom" focus targets);
          the tiles opt out themselves via focusable={visible}. */}
      <div ref={tabsRef} style={{ display: top ? 'none' : undefined }}>
        <LibraryGroupsPage covered={!!top} />
      </div>
      {top && (
        <div ref={viewRef}>
          {top === 'grid' && <LibraryGamesPage />}
          {top === 'game' && <GameDetailPage />}
          {top === 'settings' && <SettingsPage />}
          {top === 'stats' && <StatsPage />}
          {top === 'cores' && <CoresPage />}
          {top === 'emulators' && <EmulatorsPage />}
          {top === 'emusettings' && <EmulatorSettingsPage />}
          {top === 'emuglobal' && <GlobalEmulatorSettingsPage />}
          {top === 'emuone' && <OneEmulatorSettingsPage />}
          {top === 'bios' && <BiosPage />}
          {top === 'downloads' && <DownloadsPage />}
          {top === 'platforms' && <PlatformsPage />}
          {top === 'regions' && <RegionsPage />}
          {top === 'languages' && <LanguagesPage />}
          {top === 'preflang' && <PreferredLanguagePage />}
          {top === 'playtime' && <PlayTimePage />}
        </div>
      )}
    </Fragment>
  );
}

export function LibraryGroupsPage({ covered = false }: { covered?: boolean }) {
  // Reaching the library is the success signal for the post-update "reopen Home"
  // breadcrumb — consume it here (not on plugin load) so it survives the double
  // reload the installer causes. See the _LS_REOPEN_HOME consumer in definePlugin.
  useEffect(() => { try { localStorage.removeItem(_LS_REOPEN_HOME); } catch { /* ignore */ } }, []);
  // Opening the Game Browser counts as "using RomM": surface the tile in the
  // home row's Recent Games even when no emulator session runs this visit.
  useEffect(() => { host.launcher.markRecentlyUsed(); }, []);
  const [active, setActive] = useState<NavId>(getLibLastTab());
  const [bgUri, setBgUri] = useState<string | null>(null);
  const svcStatus = useServiceStatus();

  // Staleness check lives here, at the page root, NOT in a panel. It used to
  // fire from GroupsPanel's platform mode, so the banner only appeared once you
  // happened to visit Platforms — Home could sit on an out-of-date library
  // indefinitely without a word. The banner has always rendered above all four
  // tabs; only its trigger was tab-bound. Re-runs when the status poll changes
  // the fields it gates on; _maybeCheckStale owns its own throttle and
  // already-announced guard, so extra calls are free.
  const svcRef = useRef(svcStatus);
  svcRef.current = svcStatus;
  useEffect(() => {
    _maybeCheckStale(svcStatus);
  }, [svcStatus?.connection, svcStatus?.library_ready, !!svcStatus?.library_progress,
    svcStatus?.library_scan_at]);
  // ...plus a tick, because the deps above can stay put for hours while someone
  // browses. The interval is deliberately shorter than _STALE_CHECK_MS and does
  // no work of its own — it just gives the throttle something to fire on when
  // the window comes round.
  useEffect(() => {
    const t = setInterval(() => _maybeCheckStale(svcRef.current), 60 * 1000);
    return () => clearInterval(t);
  }, []);

  // Panels mount lazily on first visit, then STAY mounted (hidden with
  // display:none) — see GroupsPanel's comment for the measured remount cost.
  const seenRef = useRef<Record<string, boolean>>({});
  seenRef.current[active] = true;
  const seen = seenRef.current;

  // Home rows carry their own mode + sibling list (independent of the active tab).
  const openGroupFrom = (m: string, g: LibGroup, gs: LibGroup[]) => {
    setLibGroupHolder({ mode: m, group: g });
    setLibGroupsHolder({ mode: m, groups: gs });
    if (!pushLibView('grid')) Navigation.Navigate(`/romm-sync-library/${encodeURIComponent(g.key)}`);
  };

  const openGame = (g: LibGame) => {
    setLibGameHolder(g);
    // Opened from the home/search/index grid → back returns to the library root.
    setLibGameOrigin("/romm-sync-library");
    if (!pushLibView('game')) Navigation.Navigate(`/romm-sync-game/${g.rom_id}`);
  };

  const onTab = (id: NavId) => { setLibLastTab(id); setActive(id); };

  // L1 / R1 page through the nav tabs (BackgroundArt cleared on home/search).
  // After switching, the active panel remounts and drops gamepad focus, so we
  // re-anchor focus on the persistent active nav pill — otherwise Steam eats the
  // next bumper press to re-acquire focus (the "press twice to switch" bug).
  const navPillRef = useRef<any>(null);

  // Returning from an emulator session: the session-end watch navigated here,
  // but after a game exits Steam re-acquires gamepad focus onto its own chrome
  // on a slower schedule than a plain tab switch — the page renders with no
  // visible selection and the dpad does nothing predictable. Pull focus onto
  // the persistent nav pill with a longer retry tail than useAutoFocus.
  //
  // Armed as an EVENT, not only on mount: launching from a tile never leaves
  // this route, so on the way back the page is still mounted and a mount-only
  // effect never runs. It still fires on mount too, for the remount case.
  const returnFocusIv = useRef<any>(null);
  const runReturnFocusRestore = () => {
    if (!host.launcher.consumeReturnFocus()) return;
    if (returnFocusIv.current) clearInterval(returnFocusIv.current);
    // Steam's input pipeline swallows the first button press after a session
    // to wake itself back up (the "press twice" bug: LB/RB, dpad, anything).
    // Feed it a sacrificial virtual press of an unbound button (INVALID=0) so
    // the wake-up happens now and the user's first real press lands.
    host.focus.wakeInput();
    // After a game exits Steam often parks gamepad focus on our ROOT Focusable
    // (noFocusRing — buttons respond but nothing is highlighted) or on its own
    // chrome, so "some element has .gpfocus" is not success. Poll and re-assert
    // focus onto the target, but ONLY while focus is somewhere unhelpful — the
    // nav pill fallback or outside our UI (Steam chrome). The instant focus is
    // on any real element inside our content (the target, OR a sibling tile the
    // user has already navigated to), hand off and stop: re-forcing then would
    // yank the user back to the first tile the moment they press a direction
    // (the "press right → snaps back to the first game" bug). Give up after 8s.
    const started = Date.now();
    const iv = setInterval(() => {
      try {
        if (Date.now() - started > 8000) { clearInterval(iv); return; }
        // Prefer the tile of the game just played, so returning lands where the
        // user left off rather than at the top of the list. It may legitimately
        // be absent — the grid re-renders on the way back, and a filtered or
        // paged list may not include it — so fall through to the old targets.
        //
        // "Usable" is stricter than connected: the panels stay MOUNTED when
        // hidden (display:none) and opt out of gamepad nav, so a tile from a
        // tab or a covered panel is still in the map and still connected while
        // being impossible to focus — forcing focus onto one lands nowhere.
        const usable = (el: any) => el && el.isConnected && el.offsetParent !== null;
        const played = lastLaunchedRomId() != null
          ? tileElFor(lastLaunchedRomId()) : null;
        const first = _autoFocusFirstRef?.current;
        const target = usable(played) ? played
          : usable(first) ? first : navPillRef.current;
        const cur = _gpFocusEl();
        // Done: focus reached a REAL target tile (not the nav-pill fallback,
        // which is invisible — keep polling for the real first item then).
        const onRealTarget = target && target !== navPillRef.current;
        if (onRealTarget && cur && (cur === target || (typeof target.contains === 'function' && target.contains(cur)))) { clearInterval(iv); return; }
        // Hand off: focus is on a real element inside our content that isn't the
        // nav-pill fallback — the user is now driving, don't fight them.
        const inOurUI = cur && typeof (cur as any).closest === 'function' && (cur as any).closest('.romm-ui');
        const onNavPill = cur && navPillRef.current && (cur === navPillRef.current || (typeof navPillRef.current.contains === 'function' && navPillRef.current.contains(cur)));
        if (inOurUI && !onNavPill) { clearInterval(iv); return; }
        // Otherwise focus is nowhere useful (null / Steam chrome / nav pill) —
        // keep pulling it to the target.
        if (target) _forceGamepadFocus(target);
      } catch { /* ignore */ }
    }, 250);
    returnFocusIv.current = iv;
  };
  // Keep the callback the subscription sees current (it closes over navPillRef,
  // which is stable, but not over anything a stale render would get wrong).
  const returnFocusRef = useRef(runReturnFocusRestore);
  returnFocusRef.current = runReturnFocusRestore;
  useEffect(() => {
    const fire = () => returnFocusRef.current();
    const unsubscribe = host.launcher.onReturnFocus(fire);
    // Mount path: a session that DID unmount this route (launched from the game
    // detail page, or Steam navigated away) arms the flag while nobody is
    // subscribed, so the pending flag has to be checked here as well.
    fire();
    return () => {
      unsubscribe();
      if (returnFocusIv.current) clearInterval(returnFocusIv.current);
    };
  }, []);

  const cycle = (dir: -1 | 1) => {
    const i = NAV_ORDER.indexOf(active);
    const next = NAV_ORDER[(i + dir + NAV_ORDER.length) % NAV_ORDER.length];
    playSteamSound('deck_ui_tab_transition_01');   // native LB/RB tab-switch sound
    setLibLastTab(next);
    setActive(next);
    // Bridge the remount gap with a SINGLE pill focus, then hand off to the new
    // panel's useAutoFocus (which retries onto its first item). This timer fires
    // before the panel mounts, so its useAutoFocus runs afterwards and wins the
    // final resting place — the first tile/field, matching a fresh tab switch.
    // Don't keep re-focusing the pill on a retry ladder: that raced useAutoFocus
    // and yanked focus back to the pill after the panel had already moved it,
    // leaving BOTH the pill and the first item highlighted (the double-focus).
    // The lone pill focus only lingers while the destination is still loading
    // (no item to focus yet); once it loads, useAutoFocus takes over.
    // _forceGamepadFocus, not plain focus(): post-session the window is
    // OS-unfocused (no DOM focus events), so focus() moves nothing gamepad-wise
    // and Steam eats the next bumper press re-acquiring focus.
    setTimeout(() => { try { if (navPillRef.current) _forceGamepadFocus(navPillRef.current); } catch { } }, 0);
  };

  // Top-bar chrome (account + RetroDECK) is fetched here — not inside V2NavBar —
  // so the same data drives the visible pills AND the controller shortcuts below.
  // The side clusters (RetroDECK button, user pill) sit in separate grid columns
  // that Steam's directional focus can't reliably reach from the content grid, so
  // we expose them as buttons too: Y opens the user menu, X launches RetroDECK.
  const chrome = useNavChrome();
  const launchRd = async () => {
    try {
      const r = await host.launcher.launchRetroDeck();
      if (r.ok) { try { Navigation.CloseSideMenus(); } catch { /* ignore */ } }
      else toaster.toast({ title: 'RetroDECK', body: r.reason || t('common.launchFailed') });
    } catch (e) { toaster.toast({ title: 'RetroDECK', body: String(e) }); }
  };
  const openUserMenu = () => showModal(
    <UserMenuModal username={chrome.username} role={chrome.role} avatar={chrome.avatar} />,
  );
  // Which platform tile (if any) currently holds gamepad focus — decides what Y
  // does and what the footer calls it.
  const focusedPlatform = useFocusedPlatform();
  const platformY = active === 'platforms' && !!focusedPlatform;

  const onButtonDown = (evt: any) => {
    if (viewerOpen()) return;   // the viewer on top owns the pad
    const b = evt?.detail?.button;
    if (b === GamepadButton.BUMPER_LEFT) cycle(-1);
    else if (b === GamepadButton.BUMPER_RIGHT) cycle(1);
    else if (b === GamepadButton.SELECT) { playSteamSound('deck_ui_show_modal'); libNavigate("/romm-sync-settings"); }
    else if (b === GamepadButton.START) openUserMenu();                 // ☰ Start → account menu
    // L2/R2 → alphabet fast-scroll on the platform/collection grids (repeats
    // allowed so holding the trigger keeps scrubbing).
    else if (b === GamepadButton.TRIGGER_LEFT || b === GamepadButton.TRIGGER_RIGHT) {
      if (active === 'platforms' || active === 'collections') {
        letterJump(b === GamepadButton.TRIGGER_RIGHT ? 1 : -1);
      }
    }
  };
  // X → RetroDECK, but through Steam's action-button dispatch (NOT the raw
  // onButtonDown hook): onButtonDown sees every press in the tree, so it also
  // fired when X was pressed on a game tile whose own onSecondaryButton opens
  // the detail page — the tile opened Details AND RetroDECK launched over it.
  // As an action handler, the focused tile consumes X first and this only runs
  // when nothing focused claims it.
  const onSecondary = chrome.rdEnabled ? launchRd : undefined;

  // Y → the focused platform's own menu when there is one, account menu
  // otherwise. Same reason X goes through the action-button dispatch rather
  // than onButtonDown: onButtonDown sees every press in the tree, so a Y press
  // on a home tile ran the tile's Delete AND opened the account menu over it
  // (and again over the delete confirmation). As an action handler this only
  // runs when nothing focused claims Y — game tiles always claim it (their own
  // menu); platform tiles don't, so their menu still opens from here.
  const onOptions = () => {
    if (active === 'platforms' && focusedPlatform) focusedPlatform.open();
    else openUserMenu();
  };

  // B at the library root: consume it and leave the plugin UI deliberately.
  // Every inner page "backs out" by PUSHING /romm-sync-library (Steam's default
  // NavigateBack misbehaves on custom Decky routes), so the history stack fills
  // with our own routes — letting Steam's default back run here popped that
  // stack and bounced the user between home and the page they just left,
  // endlessly. Exiting to Steam's library breaks the loop.
  const onExit = navExitPlugin;

  // Surface the page-level shortcuts in Steam's NATIVE bottom hint bar (not a
  // custom overlay). Settings goes through actionDescriptionMap because Select
  // (the View button) has no dedicated on*ActionDescription prop — and Steam
  // slots that map entry into the far-left navigation cluster of the footer,
  // ahead of the A/B/X/Y group. Account (Y) and RetroDECK (X) use their standard
  // named props. Set on the root Focusable so the labels show for the whole
  // library regardless of which tile is focused (a focused tile only overrides
  // the specific buttons it defines).
  return v2Page(
    <Focusable noFocusRing onButtonDown={onButtonDown}
      onSecondaryButton={onSecondary} onOptionsButton={onOptions} onCancelButton={onExit}
      actionDescriptionMap={{ [GamepadButton.SELECT]: t('common.settings'), [GamepadButton.START]: t('common.account') }}
      onOptionsActionDescription={platformY ? t('common.platform') : t('common.account')}
      onSecondaryActionDescription={chrome.rdEnabled ? 'RetroDECK' : undefined}>
      {/* Not rendered while an inner view covers this page: display:none
          leaves Focusables in Steam's nav as 0x0 phantoms, and Up from the top
          of a game page landed on the hidden Home tab before reaching Steam's
          header (a ghost stop, seen on the RG556 and the Deck). */}
      {!covered && <V2NavBar active={active} onTab={onTab} activeRef={navPillRef} chrome={chrome} onLaunchRd={launchRd} />}

      <div style={{ height: '8px' }} />

      {!covered && <>
        <OfflineBanner status={svcStatus} />
        <SyncBlockedBanner status={svcStatus} />
        <InstallsRepairBanner status={svcStatus} />
        <StaleLibraryBanner status={svcStatus} />
      </>}

      {/* All four panels stay mounted once visited; only the active one is
          displayed. Unmounting on switch rebuilt every cover <img> and cost
          ~100–200ms long tasks per switch (measured on-device). `covered`
          (an inner view is stacked on top of this whole page) gates `visible`
          too, so a hidden panel's useAutoFocus can't steal gamepad focus from
          the view above when a silent refetch changes its first item. */}
      <div style={{ display: active === 'home' ? undefined : 'none' }}>
        {seen['home'] && <HomePanel visible={!covered && active === 'home'} onOpen={openGame} onOpenGroup={openGroupFrom} onBg={setBgUri} />}
      </div>
      <div style={{ display: active === 'platforms' ? undefined : 'none' }}>
        {seen['platforms'] && <GroupsPanel mode="platform" visible={!covered && active === 'platforms'} onOpenGroup={openGroupFrom} svcStatus={svcStatus} />}
      </div>
      <div style={{ display: active === 'collections' ? undefined : 'none' }}>
        {seen['collections'] && <GroupsPanel mode="collection" visible={!covered && active === 'collections'} onOpenGroup={openGroupFrom} svcStatus={svcStatus} />}
      </div>
      <div style={{ display: active === 'search' ? undefined : 'none' }}>
        {seen['search'] && <SearchPanel visible={!covered && active === 'search'} onOpen={openGame} onBg={setBgUri} />}
      </div>
    </Focusable>,
    bgUri,
  );
}

export function LibraryGamesPage() {
  const holder = getLibGroupHolder();
  const mode = holder?.mode || 'platform';
  const [group, setGroup] = useState<LibGroup | null>(holder?.group || null);
  const cacheKey = (k: string) => `${mode}:${k}`;
  const cached0 = group ? _libGamesCache.get(cacheKey(group.key)) : undefined;
  const [games, setGames] = useState<LibGame[]>(cached0 || []);
  const [loading, setLoading] = useState(!cached0);
  const [bgUri, setBgUri] = useState<string | null>(null);

  // Sibling groups (same mode) so the game grid can page prev/next with L1/R1.
  const heldGroups = getLibGroupsHolder();
  const siblings = heldGroups && heldGroups.mode === mode ? heldGroups.groups : [];

  // Prefetch a neighbour group's games LIST only (cheap, small JSON) so an
  // L1/R1 page lands instantly. Covers are deliberately NOT warmed here — those
  // tiles aren't on screen, and warming ~18 covers per neighbour fetched ~70
  // covers (≈14MB of base64) for platforms the user never opened, which is what
  // caused the load freeze. Each tile fetches its own cover when it mounts.
  const prefetch = async (key: string) => {
    const ck = cacheKey(key);
    if (_libGamesCache.get(ck)) return;
    try {
      const res = await getLibraryGames(mode, key);
      const list: LibGame[] | null = res?.success ? (res.games || []) : null;
      if (list) libCacheSet(ck, list);
    } catch { /* best-effort prefetch */ }
  };

  useEffect(() => {
    let alive = true;
    (async () => {
      if (!group) { setLoading(false); return; }
      setBgUri(null);
      const ck = cacheKey(group.key);
      const hit = _libGamesCache.get(ck);
      if (hit) {
        // Instant: real covers slide in with the carousel, no pop-in.
        setGames(hit); setLoading(false);
        // …then silently reconcile against the backend. The cache survives
        // restarts (localStorage), so a game deleted off-device in a previous
        // session would otherwise keep showing as downloaded until the 24h TTL —
        // and launching it fails ("not downloaded"). Refetch and, if the
        // download state (or membership) drifted, repaint from truth.
        (async () => {
          try {
            const res = await getLibraryGames(mode, group.key);
            if (!alive || !res?.success) return;
            const fresh: LibGame[] = res.games || [];
            const changed = fresh.length !== hit.length ||
              fresh.some((g, i) => g.rom_id !== hit[i]?.rom_id ||
                                   !!g.is_downloaded !== !!hit[i]?.is_downloaded);
            if (changed) { libCacheSet(ck, fresh); setGames(fresh); }
          } catch { /* offline / transient — keep the cached paint */ }
        })();
      } else {
        setLoading(true);
        try {
          const res = await getLibraryGames(mode, group.key);
          if (res?.success) libCacheSet(ck, res.games || []);
          if (alive) setGames(res?.success ? (res.games || []) : []);
        } catch (e) {
          console.error('get_library_games failed', e);
          if (alive) setGames([]);
        } finally {
          if (alive) setLoading(false);
        }
      }
      // Warm the immediate neighbours so the next L1/R1 is instant.
      const i = siblings.findIndex((s) => s.key === group.key);
      if (i >= 0) {
        const nbrs = [siblings[i - 1], siblings[i + 1],
        siblings[(i + 1) % siblings.length], siblings[(i - 1 + siblings.length) % siblings.length]];
        for (const n of nbrs) if (n) prefetch(n.key);
      }
    })();
    return () => { alive = false; };
  }, [group?.key]);

  // Repaint from cache when a download/delete/refresh elsewhere flips a game's
  // state (libCacheSetDownloaded → _broadcastLibRefresh). Without this, a
  // launch-failure self-heal or a delete on another surface wouldn't update the
  // tiles mounted here until the group was re-entered.
  useEffect(() => {
    if (!group) return;
    const ck = cacheKey(group.key);
    const l = () => { const list = _libGamesCache.get(ck); if (list) setGames(list); };
    _libRefreshListeners.add(l);
    return () => { _libRefreshListeners.delete(l); };
  }, [group?.key]);

  // Once games load (initial entry or after L1/R1 paging), drop focus onto the
  // first tile so the user can navigate straight into the grid — no extra DOWN
  // press to leave the header carousel.
  const firstTileRef = useAutoFocus(!loading && games.length > 0, group?.key);

  const backId = returnFocusRomId();
  // "Downloaded only": what is on this machine, out of the group's whole
  // list. One setting for every grid, remembered; the actions menu flips it.
  // `games` stays the whole group for the actions (Download missing, Remove
  // downloaded) and their counts; `shown` is what the grid paints. Installed
  // shows everything it has.
  const [dlOnly, setDlOnly] = useState(getGridDownloadedOnly);
  const dlFiltering = dlOnly && !group?.local;
  // The language filter: the games with a version in the preferred language,
  // alone or with those that say nothing about languages. Applies to Installed
  // too: what is here is still worth sorting by what one can read.
  const [langFilter, setLangFilter] = useState<GridLangFilter>(getGridLanguageFilter);
  const prefLang = getPrefLang();
  const langFiltering = langFilter !== 'off' && !!prefLang;
  const filtering = dlFiltering || langFiltering;
  const shown = useMemo(() => {
    let out = games;
    if (dlFiltering) out = out.filter((g) => g.is_downloaded);
    if (langFiltering) out = out.filter((g) => {
      const s = gameLanguage(prefLang, g);
      return s === 'yes' || (langFilter === 'lenient' && s === 'unknown');
    });
    return out;
  }, [games, dlFiltering, langFiltering, langFilter, prefLang]);
  const toggleDlOnly = () => { const v = !dlOnly; setGridDownloadedOnly(v); setDlOnly(v); };
  const setLangFilterAndRemember = (v: GridLangFilter) => { setGridLanguageFilter(v); setLangFilter(v); };

  const grid = useVirtualGrid(shown.length, `${group?.key}:${loading}:${filtering}`, backId == null ? -1 : shown.findIndex((g) => g.rom_id === backId));
  const gamesRef = useRef(shown); gamesRef.current = shown;

  // Stable identity across renders so memo(GameTile) isn't invalidated every
  // time the page re-renders (e.g. on background-art / progress updates). The
  // latest `group` is read through a ref.
  const openGameImpl = (g: LibGame) => {
    setLibGameHolder(g);
    // Return to THIS collection/platform's games page when backing out.
    setLibGameOrigin(group ? `/romm-sync-library/${encodeURIComponent(group.key)}` : "/romm-sync-library");
    if (!pushLibView('game')) Navigation.Navigate(`/romm-sync-game/${g.rom_id}`);
  };
  const openGameImplRef = useRef(openGameImpl);
  openGameImplRef.current = openGameImpl;
  const openGame = useRef((g: LibGame) => openGameImplRef.current(g)).current;

  // ---- L2/R2 letter scrubbing (same UX as the index grids) ---------------
  // Scroll to the target row, then retry focus while its tiles mount.
  const gameTileEls = useRef(new Map<number, any>());
  const gameTileRef = (romId: number, first: boolean) => (el: any) => {
    if (el) gameTileEls.current.set(romId, el); else gameTileEls.current.delete(romId);
    if (first) firstTileRef.current = el;
  };
  const [scrubLetter, setScrubLetter] = useState<string | null>(null);
  const scrubTimer = useRef<any>(null);
  const scrubFocusTimer = useRef<any>(null);
  useEffect(() => () => { clearTimeout(scrubTimer.current); clearTimeout(scrubFocusTimer.current); }, []);
  const showScrubRef = useRef<(l: string) => void>(() => { });
  showScrubRef.current = (l) => {
    setScrubLetter(l);
    clearTimeout(scrubTimer.current);
    scrubTimer.current = setTimeout(() => setScrubLetter(null), 750);
  };
  // Fast-scroll glimpse while this page is up (tiles report rapid focus moves).
  useEffect(() => {
    setScrubGlimpse((l: string) => showScrubRef.current(l));
    return () => setScrubGlimpse(null);
  }, []);
  const scrubJump = (dir: 1 | -1) => {
    const list = gamesRef.current;
    if (!list.length) return;
    const focusEl = _gpFocusEl();
    let cur = -1;
    if (focusEl) {
      for (let i = 0; i < list.length; i++) {
        const el = gameTileEls.current.get(list[i].rom_id);
        if (el && el.contains(focusEl)) { cur = i; break; }
      }
    }
    if (cur < 0) cur = 0;
    const target = _scrubTargetIdx(list.map((g) => g.name), cur, dir);
    const g = list[target];
    if (target !== cur) {
      grid.scrollToIndex(target);
      const tryFocus = (attempt: number) => {
        const el = gameTileEls.current.get(g.rom_id);
        if (el) {
          _forceGamepadFocus(el);
          try { el.scrollIntoView({ block: 'center', behavior: 'smooth' }); } catch { /* ignore */ }
          playSteamSound('deck_ui_tab_transition_01');
        } else if (attempt < 8) scrubFocusTimer.current = setTimeout(() => tryFocus(attempt + 1), 80);
      };
      clearTimeout(scrubFocusTimer.current);
      tryFocus(0);
    }
    showScrubRef.current(_scrubLetterOf(g.name));
  };
  // -----------------------------------------------------------------------

  const gridKey = JSON.stringify(grid.segments);
  const gridTiles = useMemo(() => grid.segments.flatMap((segment) => [
    ...(segment.before > 0 ? [<div key={`gap-${segment.start}`} aria-hidden style={{ gridColumn: '1 / -1', height: segment.before }} />] : []),
    ...shown.slice(segment.start, segment.end).map((g, i) => (
      <GameTile key={g.rom_id} game={g} onOpen={openGame} onActiveCover={setBgUri}
        focusRef={gameTileRef(g.rom_id, segment.start + i === 0)} index={segment.start + i} onFocusIdx={grid.onFocus} />
    )),
  ]), [shown, gridKey]);

  // L1 / R1 page through sibling groups (same mode) without backing out.
  // (`siblings` is declared above for the prefetch logic.)
  // Re-anchor focus on the persistent header row after paging — the games grid
  // remounts on group change and drops gamepad focus, which would otherwise make
  // Steam eat the next bumper press ("press twice to switch").
  const headerRef = useRef<any>(null);
  // The selected slot grows to fit its full label (no truncation); measure its
  // real width so the track translate keeps it perfectly centred.
  const selSlotRef = useRef<HTMLDivElement | null>(null);
  const [selW, setSelW] = useState(120);
  // Right-hand status column (count + synced dot, or live sync progress). It's
  // content-sized so the count never clips on smaller screens; we measure its
  // real width and mirror it to the left spacer so the carousel stays centred.
  const railRef = useRef<HTMLDivElement | null>(null);
  const [railW, setRailW] = useState(64);
  // Which carousel name slot holds gamepad focus — the unselected slots are
  // half-faded, so without an explicit focus tint, landing on one (UP from the
  // first grid row) read as "selection disappeared".
  const [focSlot, setFocSlot] = useState<string | null>(null);
  // Focus/hover state for the games-count action trigger, so it reads as a
  // pressable control rather than a static label.
  const [actHot, setActHot] = useState(false);
  // Direction of the last group change, so the games grid slides in from the same
  // side as the carousel — making the header + covers read as one moving surface.
  const [slideDir, setSlideDir] = useState<1 | -1>(1);
  const cycle = (dir: -1 | 1) => {
    if (!group || siblings.length < 2) return;
    const i = siblings.findIndex((s) => s.key === group.key);
    if (i < 0) return;
    const next = siblings[(i + dir + siblings.length) % siblings.length];
    setSlideDir(dir);
    setLibGroupHolder({ mode, group: next });
    setGroup(next);
    const scroller = grid.ref.current?.closest('.romm-ui');
    if (scroller) scroller.scrollTop = 0;
    requestAnimationFrame(() => { try { if (headerRef.current) _forceGamepadFocus(headerRef.current); } catch { } });
  };
  // Collection auto-sync toggle (Y). Keyed by the group key — the name for
  // regular collections, the base64 id for virtual ones.
  // Optimistic local override layered over the backend's `synced` flag so the
  // header reflects the change instantly; backend persists it to settings.ini.
  const isCollection = mode === 'collection';
  // Virtual collections still can't be local-deleted wholesale here.
  const isVirtual = !!group?.virtual;
  const [syncOverrides, setSyncOverrides] = useState<Record<string, boolean>>({});
  const isSynced = isCollection && group
    ? (syncOverrides[group.key] ?? !!group.synced) : false;
  const toggleSync = async () => {
    if (!isCollection || !group) return;
    const name = group.key;
    const next = !(syncOverrides[name] ?? !!group.synced);
    setSyncOverrides((m) => ({ ...m, [name]: next }));
    try {
      const ok = await toggleCollectionSync(name, next);
      if (ok === false) throw new Error('backend declined');
      toaster.toast({ title: next ? t('sync.on') : t('sync.off'), body: name });
    } catch (e) {
      setSyncOverrides((m) => ({ ...m, [name]: !next })); // revert
      toaster.toast({ title: t('sync.toggleFailed'), body: String(e) });
    }
  };

  // One-shot "Sync missing": download every game in this collection that isn't
  // already local, through the per-game download path (covers light up as they
  // go). Job state lives in the module-level _batchJobs so it survives leaving
  // and re-entering this page mid-batch.
  const syncJob = useBatchJob(group ? cacheKey(group.key) : null);
  const syncMissing = () => {
    if (!group || syncJob) return; // already running for this group
    const missing = games.filter((g) => !g.is_downloaded && !g.no_server_file).map((g) => ({ id: g.rom_id, name: g.name }));
    if (missing.length === 0) { toaster.toast({ title: t('sync.nothing'), body: t('sync.allDownloaded') }); return; }
    // Started from this page, but the toast can land long after the user has
    // navigated away — so it still needs a way back to this collection.
    const g = group, sibs = siblings;
    runCollectionBatch(cacheKey(group.key), missing, () => openGroupPage(mode, g, sibs));
  };

  // Re-pull the list when a batch completes anywhere (runCollectionBatch fires
  // _broadcastLibRefresh), so the dots update even if the batch was started
  // from a previous mount of this page or from a collection tile's menu.
  useEffect(() => {
    const l = () => { refreshGames(); };
    _libRefreshListeners.add(l);
    return () => { _libRefreshListeners.delete(l); };
  }, [group?.key]);

  // Re-fetch this group's games (bypassing the stale cache) so the downloaded
  // dots reflect games pulled in by a collection sync without a plugin restart.
  const refreshGames = async () => {
    if (!group) return;
    try {
      const res = await getLibraryGames(mode, group.key);
      if (res?.success) {
        const list: LibGame[] = res.games || [];
        libCacheSet(cacheKey(group.key), list);
        setGames(list);
      }
    } catch (e) { console.error('refreshGames failed', e); }
  };

  // Background auto-sync progress for THIS collection, polled from the backend so
  // the header reflects the CollectionSyncManager's downloads — not only the
  // frontend one-shot batch. build_sync_status emits sync_state/downloaded/total.
  // pct (when present) is the backend's fine-grained byte-level percent for the
  // collection, so the bar moves continuously rather than stepping per game.
  const [autoProg, setAutoProg] = useState<{ done: number; total: number; speed: number; pct: number | null } | null>(null);
  useEffect(() => {
    if (!isCollection || isVirtual || !group) { setAutoProg(null); return; }
    let alive = true;
    const tick = async () => {
      try {
        const st = await getServiceStatus();
        const col = (st?.collections || []).find((c: any) => c.name === group.key);
        if (!alive) return;
        if (col && col.sync_state === 'syncing' && typeof col.total === 'number') {
          setAutoProg({
            done: col.downloaded || 0, total: col.total, speed: col.speed || 0,
            pct: typeof col.downloaded_pct === 'number' ? col.downloaded_pct : null,
          });
        } else {
          // Just finished a backend auto-sync pass → refresh the dots once.
          setAutoProg((prev) => { if (prev) refreshGames(); return null; });
        }
      } catch { /* transient */ }
    };
    const stop = pollEvery(tick, 1500);
    return () => { alive = false; stop(); };
  }, [isCollection, group?.key]);

  // Fine-grained fill for the one-shot batch: poll the in-flight downloads (≤
  // concurrency) and sum their percentages AND speeds, so the bar advances
  // smoothly within each game and we get a live aggregate transfer rate.
  const [syncStats, setSyncStats] = useState<{ frac: number; speed: number }>({ frac: 0, speed: 0 });
  useEffect(() => {
    if (!syncJob) { setSyncStats({ frac: 0, speed: 0 }); return; }
    let alive = true;
    const tick = async () => {
      const active = syncJob.ids.filter((id) => _dlActive.has(id));
      let frac = 0, speed = 0;
      // The shared progress snapshot (downloads.ts), not a poll of our own.
      for (const id of active) {
        const p = progressOf(id);
        if (!p) continue;
        const v = typeof p.exact === 'number' ? p.exact : p.percent;
        if (typeof v === 'number') frac += v / 100;
        if (typeof p.speed === 'number') speed += p.speed;
      }
      if (alive) setSyncStats((prev) => (prev.frac === frac && prev.speed === speed ? prev : { frac, speed }));
    };
    tick();
    const off = onProgress(tick);
    const release = watchProgress();
    return () => { alive = false; off(); release(); };
  }, [syncJob]);

  // Unified progress: the one-shot "Sync missing" batch takes precedence (it's
  // the user's explicit action), otherwise fall back to background auto-sync.
  const prog = syncJob
    ? { done: syncJob.done, total: syncJob.total, speed: syncStats.speed }
    : autoProg;
  // Fine-grained percent (0..100): one-shot uses completed + in-flight fraction;
  // auto-sync prefers the backend's byte-level pct, falling back to the ratio.
  const progPctRaw = !prog || !prog.total ? 0 : Math.min(100, Math.round(
    syncJob
      ? ((syncJob.done + syncStats.frac) / syncJob.total) * 100
      : (autoProg?.pct != null ? autoProg.pct : (prog.done / prog.total) * 100),
  ));
  // Monotonic clamp: at download boundaries the in-flight fraction and the
  // completed count update on different ticks, so the raw value can dip for a
  // beat (finished item leaves the fraction before done++ lands, or a new item
  // starts at 0). True batch progress never decreases — hold the max.
  const progPctMax = useRef(0);
  if (!prog) progPctMax.current = 0;
  else progPctMax.current = Math.max(progPctMax.current, progPctRaw);
  const progPct = prog ? progPctMax.current : 0;
  // Remaining-time estimate from the percentage velocity (works for both paths).
  const progEta = useEtaFromPct(progPct, !!prog);

  // Remove this collection's downloaded ROMs. Per the chosen UX: turn auto-sync
  // OFF first (so the worker doesn't immediately re-download), then delete the
  // local files. The dots clear via the setGames update below; we deliberately
  // do NOT remount the grid (that would replay the slide/fade animation).
  const [reloadTick] = useState(0);
  const doRemove = async () => {
    if (!group) return;
    const name = group.key;
    try {
      if (isSynced) {
        await toggleCollectionSync(name, false);
        setSyncOverrides((m) => ({ ...m, [name]: false }));
      }
      const ok = await deleteCollectionRoms(name, mode);
      if (ok === false) throw new Error('backend declined');
      // Clear download state for every affected ROM across ALL cached groups
      // (these games also live in their platform view / other collections),
      // then drop this group's own entry so it re-fetches fresh on next entry.
      for (const g of games) if (g.is_downloaded) libCacheSetDownloaded(g.rom_id, false);
      setGames((gs) => gs.map((g) => ({ ...g, is_downloaded: false })));
      libCacheDelete(cacheKey(name));
      _broadcastLibRefresh(); // Home/groups panels re-pull their downloaded counts
    } catch (e) {
      toaster.toast({ title: t('tile.removeFailed'), body: String(e) });
    }
  };

  // Press A / activate on the games-count opens the collection action menu,
  // styled in the v2 glass chrome (matching the account dropdown). The
  // destructive "Remove downloaded" arms on first select then commits on the
  // second — matching the game-tile delete affordance.
  const openActions = () => {
    const missing = games.filter((g) => !g.is_downloaded && !g.no_server_file).length;
    const downloaded = games.filter((g) => g.is_downloaded).length;
    showModal(
      <CollectionActionsModal
        title={group?.label || 'Library'} isCollection={isCollection} isVirtual={isVirtual} isSynced={isSynced}
        isLocal={!!group?.local}
        platformSlug={!isCollection ? (group?.slug || '') : ''}
        missing={missing} downloaded={downloaded} syncing={!!syncJob}
        downloadedOnly={dlOnly} onToggleDownloadedOnly={toggleDlOnly}
        languageFilter={langFilter} languageName={prefLang ? tLanguage(prefLang) : ''} onSetLanguageFilter={setLangFilterAndRemember}
        onSyncMissing={syncMissing} onToggleSync={toggleSync} onRemove={doRemove} />,
    );
  };

  const onButtonDown = (evt: any) => {
    if (viewerOpen()) return;   // the viewer on top owns the pad
    const b = evt?.detail?.button;
    if (b === GamepadButton.BUMPER_LEFT) cycle(-1);
    else if (b === GamepadButton.BUMPER_RIGHT) cycle(1);
    // No page-level Y binding: Y is the tiles' delete button, and an invisible
    // "toggle auto-sync" shortcut here could silently kick off (or cancel) a
    // whole-collection download. Auto-sync lives in the actions menu (Start /
    // games-count rail) and on the collection tile's hinted Y in the index grid.
    else if (b === GamepadButton.SELECT) { playSteamSound('deck_ui_show_modal'); libNavigate("/romm-sync-settings"); }
    else if (b === GamepadButton.START) openActions();                  // ☰ Start → games-count actions menu (top-right)
    // L2/R2 → alphabet fast-scroll across the game grid.
    else if (b === GamepadButton.TRIGGER_LEFT || b === GamepadButton.TRIGGER_RIGHT) {
      scrubJump(b === GamepadButton.TRIGGER_RIGHT ? 1 : -1);
    }
  };
  // Back → library index. Use onCancelButton (not a CANCEL case in onButtonDown):
  // it CONSUMES the B press so Steam's default router-back doesn't ALSO fire and
  // pop us right back into this platform.
  const onBack = () => libBack("/romm-sync-library");

  const jumpTo = (g: LibGroup) => {
    const from = siblings.findIndex((s) => s.key === group?.key);
    const to = siblings.findIndex((s) => s.key === g.key);
    if (from >= 0 && to >= 0) setSlideDir(to >= from ? 1 : -1);
    setLibGroupHolder({ mode, group: g });
    setGroup(g);
  };

  if (!group) {
    return v2Page(<div style={{ padding: '16px', color: V2.fgMuted }}>{t('grid.noGroupSelected')}</div>);
  }

  const canPage = siblings.length > 1;
  const ci = siblings.findIndex((s) => s.key === group.key);
  // Sliding-track carousel: every sibling is a content-sized slot on a track
  // anchored at left:50%. We measure the selected slot's real centre offset and
  // translate the track by -that, so the selected name sits dead-centre no matter
  // its width. All slots show their full label (no truncation). Bumpers live
  // outside the clipped viewport so the edge fade never hides them.
  const DOTGAP = 16; // px gap on each side of a separator dot
  // Re-measure the selected slot's centre whenever the group/list changes.
  useLayoutEffect(() => {
    const el = selSlotRef.current;
    if (el) setSelW(el.offsetLeft + el.offsetWidth / 2);
  }, [group?.key, siblings.length]);

  // Width reserved for the right-hand status column (and mirrored by the left
  // spacer so the carousel stays screen-centred). While syncing it's a fixed
  // box so the per-second speed/ETA text doesn't resize it; otherwise we let it
  // size to its content and measure that real width so the count never clips.
  useLayoutEffect(() => {
    if (prog) { setRailW(188); return; }
    const el = railRef.current;
    if (el) setRailW(el.offsetWidth + 16); // + outer box's 12+4px horizontal padding
  }, [prog, games.length, isSynced, loading, group?.key]);

  return v2Page(
    <Focusable noFocusRing onButtonDown={onButtonDown} onCancelButton={onBack}
      actionDescriptionMap={{ [GamepadButton.START]: 'Actions' }}
      onOptionsActionDescription={isCollection && !isVirtual ? (isSynced ? t('grid.stopSyncing') : t('grid.syncCollection')) : undefined}>
      <div style={{
        position: 'sticky', top: 0, zIndex: 50,
        background: 'rgba(7,7,15,0.78)',
        backdropFilter: 'blur(20px)', WebkitBackdropFilter: 'blur(20px)',
        borderBottom: `1px solid ${V2.border}`,
        padding: '6px 0',
      }}>
        <Focusable noFocusRing ref={headerRef} style={{
          display: 'flex', alignItems: 'center', height: '46px',
        }}>
          {/* Spacer mirrors the games-count column on the right so the carousel
              stays centred on the screen, not just within the flex row. */}
          <div style={{ flexShrink: 0, width: `${railW}px`, padding: '0 4px 0 12px', boxSizing: 'border-box', transition: 'width 0.32s cubic-bezier(0.22, 1, 0.36, 1)' }} />
          {canPage && <div style={{ flexShrink: 0, padding: '0 4px', zIndex: 2, display: 'flex', alignItems: 'center' }}><Bumper label="L1" /></div>}
          <div style={{
            position: 'relative', overflow: 'hidden', height: '100%', flex: 1,
            // Soft fade only at the inner edges, between bumpers and names.
            maskImage: 'linear-gradient(to right, transparent, #000 8%, #000 92%, transparent)',
            WebkitMaskImage: 'linear-gradient(to right, transparent, #000 8%, #000 92%, transparent)',
          }}>
            <div style={{
              position: 'absolute', top: 0, left: '50%', height: '100%',
              display: 'flex', alignItems: 'center',
              transform: `translateX(${-selW}px)`,
              transition: 'transform 0.32s cubic-bezier(0.22, 1, 0.36, 1)',
            }}>
              {siblings.map((g, idx) => {
                const sel = idx === ci;
                return [
                  idx > 0 && (
                    <span key={`dot-${g.key}`} style={{
                      flexShrink: 0, padding: `0 ${DOTGAP}px`,
                      color: V2.fgMuted, opacity: 0.5, fontSize: '13px',
                    }}>·</span>
                  ),
                  <Focusable noFocusRing key={g.key} aria-current={sel ? 'true' : undefined} ref={sel ? selSlotRef : undefined}
                    onActivate={() => jumpTo(g)} onClick={() => jumpTo(g)}
                    onFocus={() => setFocSlot(g.key)} onBlur={() => setFocSlot((k) => (k === g.key ? null : k))}
                    style={{
                      flexShrink: 0, height: '100%',
                      display: 'flex', alignItems: 'center', justifyContent: 'center',
                      cursor: 'pointer', boxSizing: 'border-box',
                      fontSize: sel ? '22px' : '14px',
                      fontWeight: sel ? 800 : 500,
                      letterSpacing: sel ? '-0.01em' : '0',
                      color: sel || focSlot === g.key ? V2.fg : V2.fgMuted,
                      opacity: sel ? 1 : (focSlot === g.key ? 0.95 : 0.5),
                      whiteSpace: 'nowrap',
                      transition: 'opacity 0.32s, color 0.32s',
                    }}>
                    <span style={{
                      padding: '4px 10px', borderRadius: V2.radiusPill,
                      background: !sel && focSlot === g.key ? 'rgba(255,255,255,0.10)' : 'transparent',
                      border: `1px solid ${!sel && focSlot === g.key ? V2.brand : 'transparent'}`,
                      transition: 'background 0.15s ease, border-color 0.15s ease',
                    }}>{g.label}</span>
                  </Focusable>,
                ];
              })}
            </div>
          </div>
          {canPage && <div style={{ flexShrink: 0, padding: '0 4px', zIndex: 2, display: 'flex', alignItems: 'center' }}><Bumper label="R1" /></div>}
          {/* Games count doubles as the collection action trigger: focus it and
              press A to open the actions menu (Sync missing). While a sync job is
              running it shows live progress instead of the static count. */}
          {/* Outer box owns the animated px width (and clips during the slide);
              the inner node keeps its natural width so we can measure the real
              content size without a feedback loop. Width changes — entering or
              leaving sync, or the count growing after a sync — glide instead of
              snapping, in step with the left spacer. */}
          <Focusable noFocusRing onActivate={openActions} onClick={openActions}
            onFocus={() => setActHot(true)} onBlur={() => setActHot(false)}
            onMouseEnter={() => setActHot(true)} onMouseLeave={() => setActHot(false)}
            style={{
              flexShrink: 0, width: `${railW}px`, boxSizing: 'border-box',
              // Vertical padding exists purely so the pill's focus ring has room:
              // `overflow: hidden` is here to clip the width slide, and with a
              // content-height box it cropped the ring off entirely, leaving only
              // the border to show focus.
              padding: '6px 12px 6px 4px', overflow: 'hidden',
              fontSize: '11px',
              cursor: 'pointer', transition: 'width 0.32s cubic-bezier(0.22, 1, 0.36, 1)',
              color: V2.fgMuted,
              display: 'flex', alignItems: 'center', justifyContent: 'flex-end',
            }}>
            {/* The inner node reads as a pressable pill: subtle border + a
                trailing kebab so it's clearly a control, not a static count.
                Highlights on focus/hover. */}
            <div ref={railRef} style={{
              display: 'flex', alignItems: 'center', justifyContent: 'flex-end',
              gap: '6px', whiteSpace: 'nowrap', flexShrink: 0, textAlign: 'right',
              // Roomier than the text needs: the tint is the hover affordance, so
              // it has to have some body to it. UserPill gets its height from a
              // 30px avatar rather than padding, so matching it means padding here.
              padding: '7px 14px', borderRadius: V2.radiusPill, boxSizing: 'border-box',
              // Same treatment as UserPill in the top bar — the other pill-shaped
              // menu trigger in the chrome. Kept literal rather than via V2Focus
              // so the two stay visibly identical; if one moves, move both.
              border: `1px solid ${actHot ? V2.brand : V2.borderStrong}`,
              boxShadow: actHot ? `0 0 0 1px ${V2.brand}` : 'none',
              background: actHot ? 'rgba(255,255,255,0.10)' : V2.surface,
              color: actHot ? V2.fg : V2.fgMuted,
              transition: 'background 0.15s ease, border-color 0.15s ease, color 0.15s ease, box-shadow 0.15s ease',
            }}>
              {/* Synced indicator — same green dot as downloaded games/tiles. */}
              {isSynced && !prog && (
                <span style={{
                  width: '8px', height: '8px', borderRadius: '50%', flexShrink: 0,
                  background: V2.success, boxShadow: '0 0 0 2px rgba(0,0,0,0.45)',
                }} />
              )}
              {!loading && (prog
                ? `${progPct}%${prog.speed ? `   ·   ${formatSpeed(prog.speed)}` : ''}${formatEta(progEta) ? `   ·   ${formatEta(progEta)} left` : ''}`
                : filtering ? t('grid.countFiltered', { shown: shown.length, total: games.length })
                  + (dlFiltering ? t('grid.downloadedSuffix') : '') + (langFiltering ? t('grid.inLanguageSuffix', { language: tLanguage(prefLang) }) : '')
                : t('grid.games', { count: games.length }))}
              {/* Kebab affordance — signals the count opens an actions menu. */}
              {!loading && !prog && (
                <FaEllipsisH size={10} style={{ flexShrink: 0, opacity: actHot ? 0.9 : 0.55 }} />
              )}
            </div>
          </Focusable>
        </Focusable>
        {/* Determinate sync bar — pinned to the header's bottom border, like
            Steam's achievement bar. The gradient is painted across the FULL
            width and revealed up to progPct (so the colour transition is visible
            at any fill level, not just the left stop). Fed by the unified,
            fine-grained model (one-shot batch + background auto-sync). */}
        {prog && prog.total > 0 && (
          <div style={{
            position: 'absolute', left: 0, right: 0, bottom: '-1px', height: '3px',
            overflow: 'hidden', background: 'rgba(255,255,255,0.12)',
          }}>
            {/* Gradient fill, clipped to progPct so it actually reflects progress. */}
            <div style={{
              height: '100%', width: `${progPct}%`,
              background: 'linear-gradient(90deg, #7c5cff 0%, #a18fff 45%, #5ce0ff 100%)',
              transition: 'width 0.3s ease',
            }} />
          </div>
        )}
      </div>

      {loading ? (
        <GamesGridSkeleton />
      ) : shown.length === 0 ? (
        <div style={{ padding: '16px', color: V2.fgMuted, fontSize: '13px' }}>
          {filtering && games.length > 0 ? t('grid.noMatch') : t('grid.noGamesInGroup')}
        </div>
      ) : (
        <div ref={grid.ref}><Focusable noFocusRing {...NAV_MAINTAIN_X} onButtonDown={(e: any) => grid.navigate(e, shown)}
          key={`${group.key}:${reloadTick}:${filtering}`}
          className={`romm-games-grid ${slideDir === 1 ? 'lib-slide-r' : 'lib-slide-l'}`}
          style={{
            display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(132px, 1fr))',
            gap: '18px 16px', padding: '16px 16px 0',
          }}
        >
          {gridTiles}
          {grid.after > 0 && <div aria-hidden style={{ gridColumn: '1 / -1', height: grid.after }} />}
        </Focusable></div>
      )}
      <ScrubOverlay letter={scrubLetter} />
      <style>{`
        @keyframes libSlideR { from { transform: translateX(7%); } to { transform: translateX(0); } }
        @keyframes libSlideL { from { transform: translateX(-7%); } to { transform: translateX(0); } }
        @keyframes libFade { from { opacity: 0.55; } to { opacity: 1; } }
        .lib-slide-r { animation: libSlideR 0.34s cubic-bezier(0.22, 1, 0.36, 1) both, libFade 0.16s ease-out both; }
        .lib-slide-l { animation: libSlideL 0.34s cubic-bezier(0.22, 1, 0.36, 1) both, libFade 0.16s ease-out both; }
      `}</style>
    </Focusable>,
    bgUri,
  );
}
