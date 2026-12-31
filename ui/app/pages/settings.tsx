import { useEffect, useRef, useState } from "react";
import { applyAppImageUpdate, getPlayTime, setMostPlayedHome, checkForUpdate, clearRecentActivity, downloadUpdate, enablePlatform, refreshFromRomm, deleteOrphanGame, getAccountUsername, getCheckOnStartup, getConfig, getFetchBenchmark, getLibraryAutoUpdate, getLoggingEnabled, getOrphanGames, getPlatformSync, getPluginVersion, getRecentActivity, getResumeStateEnabled, getSaveStateOnQuit, setSaveStateOnQuit, getInGameCombo, getSteamAutoAdd, setSteamAutoAdd, getRetrodeckButtonEnabled, getSteamTileStatus, getUpdateChannel, getVirtualCollectionsVisible, getScreenshotMode, setScreenshotModeRpc, isDebugMode, logout, rebuildLibrary, setCheckOnStartup, setLibraryAutoUpdate, setResumeStateEnabled, setRetrodeckButtonEnabled, setSteamTile, setSyncIndicatorRpc, setUpdateChannel, setVirtualCollectionsVisibleRpc, timeColdFetch, updateLoggingEnabled, getSyncIndicator} from "../rpc";
import { cachedRegionOrder, loadRegionOrder } from "../regionOrder";
import { LOCALES, detectedLocale, getLocaleSetting, t, tLanguage, tMsg } from "../i18n";
import { EMOJI_FONT } from "../tiles";
import { GameActionButton, spokenPct, UpdateActionBtn, V2Button, V2Segment, V2SettingsRow, V2SettingsSection, V2Switch, _gameLabel, V2CardRow, RSwitchTrack} from "../kit";
import { V2, fmtAgo, fmtBytes, fmtPlayTime } from "../theme";
import { FaGlobe, FaBell, FaLanguage, FaBookmark, FaBug, FaCameraRetro, FaCheck, FaCheckCircle, FaChevronDown, FaChevronLeft, FaChevronRight, FaClock, FaCloudUploadAlt, FaDownload, FaExternalLinkAlt, FaGamepad, FaGithub, FaHistory, FaLayerGroup, FaMicrochip, FaPlay, FaRedo, FaRegWindowMaximize, FaStopwatch, FaSync, FaTimes, FaTimesCircle, FaTrash, FaUndo, FaWifi, FaExclamationTriangle, FaSave, FaUser} from "react-icons/fa";
import { Focusable, Navigation, host, showModal } from "@ludo/host";
import { MenuButtonsModal, STICKS, buttonsText, saveMenuButtons } from "../ingameButtons";
import { toaster, notificationPrefs, saveNotificationPrefs, loadNotificationPrefs } from "../toast";
import { useAutoFocus } from "../shell";
import { _broadcastLibRefresh } from "../events";
import { _LS_REOPEN_HOME, _lsAvail} from "../storage";
import { libBack, libNavigate } from "../nav";
import { V2Focus, v2Page } from "../focus";
import { FoldersSection } from "./setup";
import { _groupsCache, clearBrowseCaches, persistGroupsCache, _setSyncPillPref, _syncPillListeners, syncPillPref} from "../libcache";
import { clearIdentityCache } from "../topbar";
import { _clearStale } from "../status";
import { resetAnnouncementShown } from "../notifications";
import { _resumeStatesPref, _setResumeStatesPref } from "../tiles";
// Settings: the account, the folders, updates, and what the app is allowed to do.
//
// Most of it is capability-gated rather than shell-gated — the Steam-tile row
// and the toast-position row appear because the shell can do those things, not
// because of which shell it is. The update section carries a short-lived cache
// so re-opening the page does not re-hit GitHub on every visit.

// Session cache for update checks: the section auto-checks on open, and this
// keeps reopening Settings from burning GitHub's anonymous rate limit (60/hr).
// "2m 29s", not "149.3s" — this number gets read aloud in bug reports, and
// minutes are how people describe a fetch. Sub-minute keeps one decimal,
// because the difference between 3.2s and 3.8s is the whole story on a small
// library; past a minute that precision is noise, so seconds are rounded.
// Set on the way to the Language page: Settings remounts when it comes back,
// and the pad should land on the Language row, not the top of the page.
let _focusLanguageOnMount = false;
export function returnToLanguageRow() { _focusLanguageOnMount = true; }

function summarizeRegions(r: any): string {
  if (!r?.success) return t('settings.regionHint');
  const shown = ((r.follow ? r.server : r.order) || []).slice(0, 4).join(', ');
  const first = r.language ? t('settings.languageFirst', { language: tLanguage(r.language) }) + ' ' : '';
  if (shown) return `${first}${r.follow ? t('settings.followingRomm') : t('settings.thisDevice')}: ${shown}`;
  return `${first}${t('settings.regionHint')}`;
}

function fmtFetchDuration(seconds: number | null | undefined): string {
  if (typeof seconds !== 'number' || !isFinite(seconds) || seconds < 0) return '?';
  if (seconds < 60) return `${seconds.toFixed(1)}s`;
  const total = Math.round(seconds);
  const m = Math.floor(total / 60);
  const s = total % 60;
  // Drop the seconds only when they round to exactly zero, so "5m" stays
  // readable but "5m 1s" never silently becomes "5m".
  return s ? `${m}m ${s}s` : `${m}m`;
}

// Cold-fetch timer poll, module-level rather than owned by the Settings page.
// Starting the timer navigates back to the library — watching a settings row
// for two minutes is not the point — so the poll has to outlive that page's
// unmount or the result it was started for would never be reported.
let _benchPoll: any = null;

// Notified when the result lands, so a Settings page that IS open updates its
// row without re-fetching. Also serves as the "in flight" signal for a page
// mounted after the run started.
const _benchListeners = new Set<(b: any) => void>();

function useSyncPillEnabled(): boolean {
  const [, force] = useState(0);
  useEffect(() => {
    // Bump a counter rather than subscribing `force` directly: called bare it
    // would set state to undefined every time, and React bails out of the
    // second identical update — the switch would move once and then stick.
    const listener = () => force((n) => n + 1);
    _syncPillListeners.add(listener);
    // Undefined until the first answer lands, and treated as ON meanwhile —
    // suppressing it on the launch where it matters most would be the worse
    // failure, and the round-trip beats any save to the finish anyway.
    if (syncPillPref() === null) {
      getSyncIndicator()
        .then((r) => _setSyncPillPref(r?.enabled !== false))
        .catch(() => _setSyncPillPref(true));
    }
    return () => { _syncPillListeners.delete(listener); };
  }, []);
  return syncPillPref() !== false;
}

// Set while a timed fetch is in flight, so re-entering Settings shows the row
// still busy instead of an idle button that would start a second run.
let _benchRunning = false;

function _startBenchPoll(before: string | null) {
  if (_benchPoll) return;
  _benchRunning = true;
  // No timeout: a 50k library over a slow server legitimately takes a very long
  // time, and cutting the poll off would report failure for a fetch that is
  // still running fine.
  _benchPoll = setInterval(async () => {
    try {
      const b = (await getFetchBenchmark())?.result;
      // Compare `at` rather than "a record exists", or a previous run's result
      // would read as this one's.
      if (b && b.at !== before) {
        clearInterval(_benchPoll); _benchPoll = null;
        _benchRunning = false;
        _benchListeners.forEach((l) => { try { l(b); } catch { /* ignore */ } });
        toaster.toast({
          title: t('debug.coldFetchTimed'),
          body: t('debug.fetchResult', { duration: fmtFetchDuration(b.seconds), roms: b.roms ?? '?' }),
          onClick: () => { try { Navigation.Navigate('/romm-sync-settings'); } catch { /* ignore */ } },
        });
      }
    } catch { /* keep polling; a transient RPC failure is not an answer */ }
  }, 2000);
}

// Settings ▸ Recent Activity — a curated feed of what the plugin actually did
// (downloads, collection syncs, save/state sync, account events). Backed by the
// persisted backend activity log (get_recent_activity), so it covers background
// work that happened while no UI was open.
const ACTIVITY_ICONS: Record<string, any> = {
  download: FaDownload, install: FaDownload, sync: FaSync, save: FaSave, delete: FaTrash,
  account: FaUser, error: FaExclamationTriangle, emulator_update: FaMicrochip,
  emulator_config: FaLanguage,
};

// Settings' shape — whether the RetroDECK and Steam sections exist, and the
// toggle states inside them. These are stable facts about the machine (was
// RetroDECK installed, does the desktop shell have Steam integration) that
// only change when the machine changes, so the last answer is remembered
// across opens and launches. Without it, every visit held the page's body
// hidden for the round-trips that re-confirm what the last visit established —
// worst during a library walk, when those reads queue behind the fetch.
interface SettingsShape { rd: boolean; rdButton: boolean; tileAvailable: boolean; tileInstalled: boolean; }

let _settingsShape: SettingsShape | null = (() => {
  try {
    const s = localStorage.getItem('romm:settingsShape');
    return s ? JSON.parse(s) : null;
  } catch { return null; }
})();

function _writeSettingsShape(s: SettingsShape) {
  _settingsShape = s;
  try { localStorage.setItem('romm:settingsShape', JSON.stringify(s)); } catch { /* ignore */ }
}

// Last-known values for the toggles that would otherwise paint from an
// optimistic default. The page renders on frame one now, so a toggle stored as
// OFF visibly animated ON → OFF on every visit while its read was in flight.
// Seeded from here; the live read (and every successful toggle) reconciles it.
let _settingsToggles: Record<string, boolean> = (() => {
  try { return JSON.parse(localStorage.getItem('romm:settingsToggles') || '{}'); }
  catch { return {}; }
})();

/**
 * Make GitHub's release body readable in the update card.
 *
 * CI publishes auto-generated notes, which open with their own "## What's
 * Changed" heading — directly under the card's "What's new in v…", so the panel
 * said the same thing twice and then dumped raw markdown under it: literal `##`,
 * `*` bullets, "by @dependabot[bot] in <full URL>" on every line, and a
 * **Full Changelog** link. In a 96px fade-out preview that is all noise and no
 * news.
 *
 * So: drop the headings (the card supplies its own), drop the trailing
 * attribution and link furniture, and leave one plain bullet per change.
 */
type NoteSection = { title: string | null; items: string[] };

function _tidyReleaseNotes(raw: string, skipCatchUp = false): NoteSection[] {
  const out: NoteSection[] = [{ title: null, items: [] }];
  for (const line of String(raw).split('\n')) {
    const t = line.trim();
    if (!t) continue;
    if (t.startsWith('#')) {
      // "New Contributors" is about the project, not about what changed for
      // the reader — and it is always last, so stop rather than skip.
      if (/new contributors/i.test(t)) break;
      // "## Also new since v…" repeats earlier releases for updaters whose
      // card shows only the newest one. This card lists those releases itself
      // when it can, so there it would say everything twice.
      if (skipCatchUp && /^#+\s*also new since/i.test(t)) break;
      // Any other heading ("Highlights", "Fixes") starts a section; the card
      // shows it as a small label, and drops it if nothing follows.
      out.push({ title: t.replace(/^#+\s*/, ''), items: [] });
      continue;
    }
    // "**Full Changelog**: <url>" and any bare link line.
    if (/^\*\*Full Changelog\*\*/i.test(t) || /^https?:\/\/\S+$/.test(t)) continue;
    // The release's one-line summary, bold end to end ("**Fixes on top of
    // v1.0.0-beta.6.**"). The card already heads each release with its
    // version, so as a bullet it reads like a change that isn't one.
    if (/^\*\*[^*]+\*\*$/.test(t)) continue;
    let item = t.replace(/^[-*+]\s+/, '');
    // "…thing that changed by @someone in https://github.com/…/pull/16"
    item = item.replace(/\s+by\s+@[\w-]+(\[bot\])?\s+in\s+https?:\/\/\S+$/i, '');
    item = item.replace(/\s+in\s+https?:\/\/\S+$/i, '');
    item = item.replace(/\*\*(.+?)\*\*/g, '$1').replace(/`(.+?)`/g, '$1');
    if (item) out[out.length - 1].items.push(item);
  }
  return out.filter((sec) => sec.items.length);
}

// The notes the update card shows: every release the update passes when the
// backend could list them, else just the one it installs. A release with an
// empty body is dropped rather than shown as a bare version heading.
function _updateNotes(info: any): { version: string; sections: NoteSection[] }[] {
  const listed = Array.isArray(info?.history) && info.history.length > 0;
  const all: { version: string; notes: string }[] = listed
    ? info.history
    : [{ version: info?.latest, notes: info?.notes || '' }];
  // With the releases listed one by one, a release's own catch-up section
  // ("Also new since…") is redundant; with only the newest, it is the point.
  return all
    .map((e) => ({ version: e.version, sections: _tidyReleaseNotes(e.notes || '', listed) }))
    .filter((e) => e.sections.length);
}

function _rememberSettingsToggle(key: string, v: boolean) {
  _settingsToggles[key] = v;
  try { localStorage.setItem('romm:settingsToggles', JSON.stringify(_settingsToggles)); } catch { /* ignore */ }
}

// The Platforms subtitle is useful status, but its RPC read can queue behind a
// library fetch. Remember the last rendered answer so revisiting Settings does
// not briefly fall back to the generic copy before showing the same counts.
let _platformSummaryKnown = false;
let _platformSummary = (() => {
  try {
    const value = localStorage.getItem('romm:platformSummary');
    _platformSummaryKnown = value != null;
    return value || '';
  } catch { return ''; }
})();

function _rememberPlatformSummary(value: string) {
  _platformSummary = value;
  _platformSummaryKnown = true;
  try {
    // Empty is meaningful: every platform is enabled. Keep the key as a
    // sentinel so that state is distinguishable from "never fetched".
    localStorage.setItem('romm:platformSummary', value);
  } catch { /* ignore */ }
}

function _platformSummaryFrom(r: any): string | null {
  const rows = r?.platforms || [];
  if (!r?.success || !rows.length) return null;
  const on = r?.enabled_count ?? rows.length;
  return on === rows.length ? ''
    : t('settings.platformSummary', {
        on,
        total: rows.length,
        games: (r.enabled_roms || 0).toLocaleString(),
      });
}

let _platformSummaryRequest: Promise<string | null> | null = null;

// Called at app startup and reused by Settings if it is still in flight. This
// closes the first-visit gap that localStorage cannot cover yet.
export function primePlatformSummary(): Promise<string | null> {
  if (!_platformSummaryRequest) {
    _platformSummaryRequest = getPlatformSync()
      .then((r) => {
        const summary = _platformSummaryFrom(r);
        if (summary != null) _rememberPlatformSummary(summary);
        return summary;
      })
      .catch(() => null)
      .finally(() => { _platformSummaryRequest = null; });
  }
  return _platformSummaryRequest;
}

export let _updCheckCache: { t: number; channel: string; info: any } | null = null;

export const _UPD_CACHE_MS = 5 * 60 * 1000;

// Floor on how long a MANUAL update check shows its busy state, so the press
// reads as an action that ran rather than a flicker (see runUpdateCheck).
export const MIN_CHECK_MS = 900;

// Games deleted on the RomM server that still have local data. Shown ONLY
// when there are any — the empty state is the healthy one and a permanent
// empty section would just be noise. Deleting is two presses (arm, then
// confirm), and the backend moves to trash rather than unlinking, so a slip
// is recoverable by hand.
export function RemovedFromRomMSection() {
  const [games, setGames] = useState<any[]>([]);
  const [armed, setArmed] = useState<number | null>(null);
  const [busy, setBusy] = useState<number | null>(null);

  useEffect(() => {
    getOrphanGames()
      .then(r => setGames(r?.games || []))
      .catch(() => { });
  }, []);

  if (!games.length) return null;

  const doDelete = async (romId: number) => {
    if (armed !== romId) { setArmed(romId); return; }
    setBusy(romId);
    try {
      const r = await deleteOrphanGame(romId);
      if (r?.success) {
        toaster.toast({ title: t('removed.movedToTrash'), body: r.trash || '' });
        setGames(gs => gs.filter(g => g.rom_id !== romId));
      } else {
        toaster.toast({ title: t('removed.couldNotDelete'), body: r?.message || '' });
      }
    } catch {
      toaster.toast({ title: t('removed.couldNotDelete'), body: t('removed.noAnswer') });
    }
    setArmed(null);
    setBusy(null);
  };

  return (
    <V2SettingsSection title={t('removed.title')}>
      <div style={{
        borderRadius: V2.radiusCard, background: V2.surface,
        border: `1px solid ${V2.border}`, overflow: 'hidden',
      }}>
        <div style={{
          padding: '10px 14px', fontSize: '11px', color: V2.fgMuted,
          borderBottom: `1px solid ${V2.border}`,
        }}>
          {t('removed.explains')}
        </div>
        {games.map((g, i) => (
          <div key={g.rom_id} style={{
            display: 'flex', alignItems: 'center', gap: '10px', padding: '8px 14px',
            borderTop: i > 0 ? `1px solid ${V2.border}` : 'none',
          }}>
            <div style={{ flexShrink: 0, color: V2.fgFaint, display: 'flex' }}>
              <FaTrash size={13} />
            </div>
            <div style={{ flex: '1 1 auto', minWidth: 0 }}>
              <div style={{
                fontSize: '12px', fontWeight: 600, color: V2.fg,
                whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
              }}>{_gameLabel(g.name)}</div>
              <div style={{ fontSize: '11px', color: V2.fgMuted }}>
                {g.platform || t('removed.unknownPlatform')}
                {g.local_size ? ` · ${fmtBytes(g.local_size)}` : ''}
              </div>
            </div>
            <Focusable>
              <V2Button
                variant={armed === g.rom_id ? 'danger' : 'tonal'}
                onClick={() => busy === null && doDelete(g.rom_id)}
              >
                {busy === g.rom_id ? t('tile.deleting')
                  : armed === g.rom_id ? t('removed.pressAgain') : t('menu.delete')}
              </V2Button>
            </Focusable>
          </div>
        ))}
      </div>
    </V2SettingsSection>
  );
}

type ActivityEvent = { kind: string, title: string, detail: string, timestamp: number,
  title_key?: string, title_vars?: Record<string, string | number>, detail_key?: string, detail_vars?: Record<string, string | number>,
  action?: { kind: string, label: string, platform?: string, done?: boolean } };
// Last list seen. The page is rebuilt each time it is uncovered (backing out of
// Emulators, say), and a list that starts empty and fills a moment later pushes
// every section below it down — a visible redraw. Start from this instead.
let _activityCache: ActivityEvent[] = [];

export function RecentActivitySection() {
  const [events, setEventsState] = useState<ActivityEvent[]>(_activityCache);
  const setEvents = (e: ActivityEvent[]) => { _activityCache = e; setEventsState(e); };
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const res = await getRecentActivity(10);
        if (alive && res?.events) setEvents(res.events);
      } catch { }
    };
    load();
    // Light poll so background events (collection sync, save sync) appear
    // while the user is sitting on the Settings tab.
    const iv = setInterval(load, 10000);
    return () => { alive = false; clearInterval(iv); };
  }, []);

  const shown = expanded ? events : events.slice(0, 6);

  // A declined install's Turn on: switch the platform back on, then fetch its
  // games so RomM's next send finds them, the same as the Platforms page does.
  const turnOnPlatform = async (slug: string) => {
    try {
      const r = await enablePlatform(slug);
      if (r?.success === false) throw new Error(r.message || 'failed');
      const res = await getRecentActivity(10);
      if (res?.events) setEvents(res.events);
      if (r?.needs_refresh) {
        refreshFromRomm(false).then(() => _broadcastLibRefresh()).catch(() => { });
      }
    } catch {
      toaster.toast({ title: t('home.platforms'), body: t('activity.couldNotTurnOn') });
    }
  };

  // One "control panel" card: all entries as compact divided rows inside a
  // single surface, with the controls in a footer bar — not a card per event.
  return (
    <V2SettingsSection title={t('activity.title')}>
      <div style={{
        borderRadius: V2.radiusCard, background: V2.surface,
        border: `1px solid ${V2.border}`, overflow: 'hidden',
      }}>
        {events.length === 0 ? (
          <div style={{ padding: '14px 16px', fontSize: '12px', color: V2.fgMuted }}>
            {t('activity.nothingYet')}
          </div>
        ) : shown.map((e, i) => {
          const Icon = ACTIVITY_ICONS[e.kind] || FaHistory;
          const err = e.kind === 'error';
          return (
            <div key={`${e.timestamp}-${i}`} style={{
              display: 'flex', alignItems: 'center', gap: '10px', padding: '8px 14px',
              borderTop: i > 0 ? `1px solid ${V2.border}` : 'none',
            }}>
              <div style={{ flexShrink: 0, color: err ? V2.danger : V2.brandHover, display: 'flex' }}>
                <Icon size={13} />
              </div>
              <div style={{ flex: '1 1 auto', minWidth: 0 }}>
                <div style={{
                  fontSize: '12px', fontWeight: 600, color: err ? V2.danger : V2.fg,
                  whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
                }}>{_gameLabel(tMsg(e.title_key, e.title_vars, e.title))}</div>
                {e.detail && <div style={{
                  fontSize: '11px', color: V2.fgMuted,
                  whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
                }}>{_gameLabel(tMsg(e.detail_key, e.detail_vars, e.detail))}</div>}
              </div>
              {e.action?.kind === 'enable_platform' && (e.action.done ? (
                <div style={{ flexShrink: 0, fontSize: '11px', color: V2.fgMuted }}>{t('activity.turnedOn')}</div>
              ) : (
                <V2Button variant="tonal" onClick={() => turnOnPlatform(e.action!.platform || '')}>
                  <span>{t('activity.turnOn')}</span>
                </V2Button>
              ))}
              <div style={{ flexShrink: 0, fontSize: '10px', color: V2.fgMuted, whiteSpace: 'nowrap' }}>
                {fmtAgo(e.timestamp)}
              </div>
            </div>
          );
        })}
        {events.length > 0 && (
          <Focusable flow-children="horizontal" style={{
            display: 'flex', gap: '8px', padding: '8px 10px',
            borderTop: `1px solid ${V2.border}`, background: V2.bgElevated,
          }}>
            {events.length > 6 && (
              <V2Button variant="tonal" onClick={() => setExpanded(x => !x)}>
                <FaChevronDown size={11} style={{ transform: expanded ? 'rotate(180deg)' : 'none' }} />
                <span>{expanded ? t('activity.showLess') : t('activity.showAll', { count: events.length })}</span>
              </V2Button>
            )}
            <V2Button variant="tonal" onClick={async () => {
              try { await clearRecentActivity(); } catch { }
              setEvents([]); setExpanded(false);
            }}>
              <FaTimes size={11} /><span>{t('activity.clear')}</span>
            </V2Button>
          </Focusable>
        )}
      </div>
    </V2SettingsSection>
  );
}

export function SettingsPage() {
  const [loggingEnabled, setLoggingEnabled] = useState<boolean>(_settingsToggles.logging ?? true);
  const [debugMode, setDebugMode] = useState<boolean>(_settingsToggles.debug ?? false);
  const [screenshotMode, setScreenshotMode] = useState<boolean>(_settingsToggles.screenshotMode ?? false);
  const [loading, setLoading] = useState<boolean>(true);
  const [confirmLogout, setConfirmLogout] = useState<boolean>(false);
  const [loggingOut, setLoggingOut] = useState<boolean>(false);
  // When the log-out confirmation opens, land gamepad focus on its first option
  // instead of leaving the highlight parked on the (now-hidden) Log out row.
  const logoutFirstRef = useAutoFocus(confirmLogout, confirmLogout);
  // And bring the expanded panel on-screen: the forced focus above doesn't make
  // Steam scroll (only real navigation does), so without this the taller panel
  // opens below the fold and the user has to scroll to it manually.
  const confirmPanelRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!confirmLogout) return;
    const timers = [120, 400].map((d) => setTimeout(() => {
      try { confirmPanelRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch { /* ignore */ }
    }, d));
    return () => timers.forEach(clearTimeout);
  }, [confirmLogout]);
  // Refetch throws away the cached library and reads everything from the
  // server again. Armed before it fires, like Log out above: nothing on disk
  // is destroyed, but it costs a full walk of the server, so it must not
  // happen on one stray press.
  const [refetchArmed, setRefetchArmed] = useState(false);
  // The page remounts on a change (RouteGuard), so the setting read here is current.
  const localeSetting = getLocaleSetting();
  // Changing the language remounts the page; the pad comes back to this row
  // rather than to the top.
  const focusLanguageRow = useRef(_focusLanguageOnMount).current;
  useEffect(() => { _focusLanguageOnMount = false; }, []);
  // The remembered order paints at once; the backend's answer replaces it.
  const [regionSummary, setRegionSummary] = useState(() => summarizeRegions(cachedRegionOrder()));
  useEffect(() => {
    loadRegionOrder().then((r: any) => { if (r?.success) setRegionSummary(summarizeRegions(r)); }).catch(() => { });
  }, []);
  const [refetching, setRefetching] = useState(false);
  useEffect(() => {
    if (!refetchArmed) return;
    const t = setTimeout(() => setRefetchArmed(false), 4000);
    return () => clearTimeout(t);
  }, [refetchArmed]);
  const doRefetch = async () => {
    if (refetching) return;
    if (!refetchArmed) { setRefetchArmed(true); return; }
    setRefetchArmed(false);
    setRefetching(true);
    try {
      const res = await rebuildLibrary();
      if (res?.success) {
        toaster.toast({
          title: t('settings.refetching'),
          body: t('settings.refetchingBody'),
        });
        _clearStale();
        _broadcastLibRefresh();
      } else if (res?.busy) {
        toaster.toast({ title: t('lib.alreadyRefreshing'), body: t('lib.fetchInProgress') });
      } else {
        toaster.toast({ title: t('settings.refetchFailed'), body: res?.message ?? t('common.unknownError') });
      }
    } catch (e: any) {
      toaster.toast({ title: t('settings.refetchFailed'), body: String(e?.message ?? e) });
    } finally {
      setRefetching(false);
    }
  };
  const [serverInfo, setServerInfo] = useState<string>('');
  const [rdDetected, setRdDetected] = useState<boolean>(!!_settingsShape?.rd);
  const [rdButton, setRdButton] = useState<boolean>(!!_settingsShape?.rdButton);

  // Desktop-only: the Ludo tile in Steam's library. Unlike the Deck plugin —
  // which owns its tile through SteamClient's live API — the desktop shell has
  // no SteamClient and the backend edits shortcuts.vdf, so the tile only shows
  // up after Steam restarts. `tileNote` carries that hint to the row subtitle.
  const [tileState, setTileState] = useState<{ available: boolean; installed: boolean }>(
    _settingsShape
      ? { available: _settingsShape.tileAvailable, installed: _settingsShape.tileInstalled }
      : { available: false, installed: false });
  const [tileBusy, setTileBusy] = useState<boolean>(false);
  const [tileNote, setTileNote] = useState<string>('');

  // Which screen corner notification toasts appear in. Persisted in
  // localStorage and read by the host's own toast host — only offered where the
  // shell draws toasts itself rather than the platform owning presentation.
  const canPlaceToasts = host.capabilities.toastPlacement;
  const [toastPos, setToastPos] = useState<string>(() => {
    try { return localStorage.getItem('romm:toastPos') || 'bottom-right'; }
    catch { return 'bottom-right'; }
  });
  const handleToastPos = (pos: string) => {
    setToastPos(pos);
    try { localStorage.setItem('romm:toastPos', pos); } catch { /* no storage */ }
    try { window.dispatchEvent(new Event('romm:toastpos')); } catch { /* ignore */ }
  };

  // Whether the answers that decide the page's *shape* have landed. The
  // RetroDECK and Steam sections sit above everything else and only exist on
  // some machines, so painting before we know pushes the rest of the page down
  // a step at a time as each reply arrives. Hold the body for one round-trip
  // instead and it arrives whole — but the remembered shape from the last
  // visit (`_settingsShape`) already answers the question, so repeat visits
  // paint whole on frame one and the live reads only reconcile drift (e.g.
  // RetroDECK uninstalled since). See `shapeTimer` below for the escape hatch.
  const [shapeReady, setShapeReady] = useState<boolean>(!!_settingsShape && _platformSummaryKnown);
  const [platformSummary, setPlatformSummary] = useState<string>(_platformSummary);

  useEffect(() => {
    // The "Ludo" tile is mandatory and auto-created at plugin load. Reconcile
    // here too (the shortcut store is reliably ready by the time Settings opens)
    // to sweep duplicates and repair the survivor's exe/name/art after updates.
    // Deliberately not awaited: nothing on this page renders from it, and
    // chaining it in front of the reads it doesn't feed just delays the paint.
    try { host.launcher.reconcileTile().catch(() => { /* ignore */ }); } catch { /* ignore */ }

    // Never let a wedged IPC hide the whole page — show what we have and let
    // the stragglers fill in, which is the old behaviour but only as a fallback.
    // 600ms, not the old 1500: the reads it waits for are cheap when idle, so
    // the timer really only covers a busy backend (mid-library-walk), and
    // holding a finished background for 1.5s was worse than a section
    // occasionally arriving a beat later.
    const shapeTimer = setTimeout(() => {
      // A remembered platform answer is already safe to paint. On the very
      // first visit, let the in-flight request settle instead of exposing the
      // generic subtitle and visibly replacing it a moment later.
      if (_platformSummaryKnown) setShapeReady(true);
    }, 600);

    // These reads are independent of each other, so run them together rather
    // than awaiting in a chain; the page's first paint costs one round-trip,
    // not five. Each returns the shape fact it learned (null when it failed)
    // so this visit's answers can be remembered for the next one.
    const config = (async () => {
      const cfg = await getConfig();
      const url = cfg?.url || '';
      setRdDetected(!!cfg?.retrodeck_detected);
      // The account name only feeds the Account section's subtitle — and the
      // backend serves it from cache — so its round-trip must not hold the
      // page's first paint alongside the shape reads. It lands when it lands.
      getAccountUsername()
        .then((r) => {
          const name = r?.username || '';
          setServerInfo(name && url ? `${name} · ${url}` : (name || url || ''));
        })
        .catch(() => setServerInfo(url));
      return !!cfg?.retrodeck_detected;
    })();
    const rdBtn = (async () => {
      const on = !!(await getRetrodeckButtonEnabled());
      setRdButton(on);
      return on;
    })();
    const tile = (async () => {
      if (!host.capabilities.shortcutTile) return null;
      const st = await getSteamTileStatus();
      const t = { available: !!st?.available, installed: !!st?.installed };
      setTileState(t);
      return t;
    })();
    const platforms = primePlatformSummary().then((summary) => {
      if (summary != null) setPlatformSummary(summary);
      return summary;
    });

    Promise.all([config, rdBtn, tile, platforms].map((p) => p.catch(() => null)))
      .then((res) => {
        // Positions restored by hand: .map() over these promises flattens
        // them into one union, which tells TypeScript `rd` might be the tile
        // object and `t` a boolean.
        const [rd, btn, t] = res as [boolean | null, boolean | null,
          { available: boolean; installed: boolean } | null, string | null];
        clearTimeout(shapeTimer);
        setShapeReady(true);
        // Remember what this visit learned — but a FAILED read must not
        // clobber a fact an earlier visit established.
        const prev = _settingsShape
          || { rd: false, rdButton: false, tileAvailable: false, tileInstalled: false };
        _writeSettingsShape({
          rd: rd ?? prev.rd,
          rdButton: btn ?? prev.rdButton,
          tileAvailable: t ? t.available : prev.tileAvailable,
          tileInstalled: t ? t.installed : prev.tileInstalled,
        });
      });
    return () => clearTimeout(shapeTimer);
  }, []);

  // Gameplay: resume Continue playing from the newest save state.
  const [resumeStates, setResumeStates] = useState<boolean>(_resumeStatesPref);
  useEffect(() => {
    getResumeStateEnabled()
      .then((v) => { _setResumeStatesPref(!!v); setResumeStates(!!v); })
      .catch(() => { /* leave the last known value */ });
  }, []);
  // Gameplay: RetroArch saves a state each time a game closes. On unless
  // the backend says otherwise, which is also its default.
  const [saveOnQuit, setSaveOnQuit] = useState<boolean>(false);
  useEffect(() => {
    getSaveStateOnQuit()
      .then((v) => setSaveOnQuit(!!v))
      .catch(() => { /* leave the default */ });
  }, []);
  // Gameplay: the buttons that open the in-game menu, where the shell has one.
  const [menuButtons, setMenuButtons] = useState<string[]>(STICKS);
  useEffect(() => {
    getInGameCombo()
      .then((v) => { if (Array.isArray(v)) setMenuButtons(v); })
      .catch(() => { /* leave the default */ });
  }, []);
  // Saves: the live upload pill. No local mirror of the value — the pill's own
  // cached pref IS the state, and writing to it re-renders this row and the
  // pill together, so the switch and the thing it controls cannot disagree.
  const syncPill = useSyncPillEnabled();

  // Notifications. The module-level cache in ../toast is the source of truth —
  // it is what every toast consults — so these mirror it for rendering only.
  const [notifsOn, setNotifsOn] = useState<boolean>(() => notificationPrefs().enabled);
  const [connNotifs, setConnNotifs] = useState<boolean>(() => notificationPrefs().connection);
  useEffect(() => {
    loadNotificationPrefs()
      .then((p) => { setNotifsOn(p.enabled); setConnNotifs(p.connection); })
      .catch(() => { /* keep the permissive defaults */ });
  }, []);
  const handleNotifsToggle = async (enabled: boolean) => {
    setNotifsOn(enabled);
    const p = await saveNotificationPrefs({ enabled });
    setNotifsOn(p.enabled);
    setConnNotifs(p.connection);
  };
  const handleConnNotifsToggle = async (connection: boolean) => {
    setConnNotifs(connection);
    const p = await saveNotificationPrefs({ connection });
    setConnNotifs(p.connection);
  };
  const [autoUpdateLib, setAutoUpdateLib] = useState<boolean>(_settingsToggles.autoUpdateLib ?? true);
  useEffect(() => {
    getLibraryAutoUpdate()
      .then((r) => {
        const v = r?.enabled !== false;
        setAutoUpdateLib(v);
        _rememberSettingsToggle('autoUpdateLib', v);
      })
      .catch(() => { /* keep the default */ });
  }, []);
  const [showVirtual, setShowVirtual] = useState<boolean>(_settingsToggles.showVirtual ?? true);
  const [playTotal, setPlayTotal] = useState<{ total_ms: number; games: number } | null>(null);
  const [mostPlayedHome, setMostPlayedHomeState] = useState(true);
  useEffect(() => {
    getPlayTime()
      .then((r) => {
        if (!r?.success) return;
        setMostPlayedHomeState(r.most_played_home !== false);
        if (r.has_data) setPlayTotal({ total_ms: r.summary.total_ms, games: r.games.length });
      })
      .catch(() => { });
  }, []);
  useEffect(() => {
    getVirtualCollectionsVisible()
      .then((r) => {
        const v = r?.enabled !== false;
        setShowVirtual(v);
        _rememberSettingsToggle('showVirtual', v);
      })
      .catch(() => { /* keep the default */ });
  }, []);
  // Row subtitle for Platforms — only set once something is actually switched
  // off. With everything on there is nothing to report, and the explanatory
  // copy is what a first-time reader needs from that row instead.
  const handleSyncPillToggle = async (enabled: boolean) => {
    _setSyncPillPref(enabled);
    try {
      const r = await setSyncIndicatorRpc(enabled);
      if (r && r.success === false) throw new Error(r.message || 'failed');
    } catch {
      _setSyncPillPref(!enabled);
    }
  };

  const handleAutoUpdateLibToggle = async (enabled: boolean) => {
    setAutoUpdateLib(enabled);
    try {
      const r = await setLibraryAutoUpdate(enabled);
      if (r && r.success === false) throw new Error(r.message || 'failed');
      _rememberSettingsToggle('autoUpdateLib', enabled);
      // Turning it back on doesn't retro-apply anything by itself, but a
      // pending "your library changed" offer is now redundant with the next
      // connect — leave it standing rather than guess; the banner clears
      // itself on any successful refresh.
    } catch {
      setAutoUpdateLib(!enabled);
    }
  };

  const handleShowVirtualToggle = async (enabled: boolean) => {
    setShowVirtual(enabled);
    try {
      const r = await setVirtualCollectionsVisibleRpc(enabled);
      if (r && r.success === false) throw new Error(r.message || 'failed');
      _rememberSettingsToggle('showVirtual', enabled);
      // Drop the cached collections index so the next visit re-fetches groups
      // from the now-changed setting; a stale cache would keep showing (or
      // hiding) the Virtual section until something else refreshed it.
      delete _groupsCache['collection'];
      persistGroupsCache();
      _broadcastLibRefresh();
    } catch {
      setShowVirtual(!enabled);
    }
  };

  // Screenshot mode. Every browse list AND the account pill's identity are
  // served by the backend but cached on this side, so flipping the switch has
  // to drop both — otherwise the hidden platforms and the real username keep
  // painting from localStorage until something else refetches.
  const handleScreenshotModeToggle = async (enabled: boolean) => {
    setScreenshotMode(enabled);
    try {
      const r = await setScreenshotModeRpc(enabled);
      if (r && r.success === false) throw new Error(r.message || 'failed');
      _rememberSettingsToggle('screenshotMode', enabled);
      clearBrowseCaches();
      clearIdentityCache();
      // …and tell a mounted top bar to re-read it; its identity fetch runs once
      // on mount, so without this the real name stays on screen until a remount.
      try { window.dispatchEvent(new Event('romm:identity')); } catch { /* ignore */ }
      _broadcastLibRefresh();
    } catch {
      setScreenshotMode(!enabled);
    }
  };

  const handleResumeStatesToggle = async (enabled: boolean) => {
    setResumeStates(enabled);
    _setResumeStatesPref(enabled);
    try {
      await setResumeStateEnabled(enabled);
    } catch {
      setResumeStates(!enabled);
      _setResumeStatesPref(!enabled);
    }
  };

  const handleSaveOnQuitToggle = async (enabled: boolean) => {
    setSaveOnQuit(enabled);
    try {
      await setSaveStateOnQuit(enabled);
    } catch {
      setSaveOnQuit(!enabled);
    }
  };

  const pickMenuButtons = async (buttons: string[]) => {
    const before = menuButtons;
    setMenuButtons(buttons);
    setMenuButtons(await saveMenuButtons(buttons, before));
  };

  const handleRdButtonToggle = async (enabled: boolean) => {
    setRdButton(enabled);
    try {
      await setRetrodeckButtonEnabled(enabled);
      // Tell the (still-mounted) library page's top bar to re-read, so the
      // launch button appears/disappears now rather than on the next launch.
      try { window.dispatchEvent(new Event('romm:rdbutton')); } catch { /* ignore */ }
    } catch { setRdButton(!enabled); }
  };

  // Steam: a shortcut for each game downloaded. Off unless asked for.
  const [steamAutoAdd, setSteamAutoAddState] = useState<boolean>(false);
  useEffect(() => {
    getSteamAutoAdd().then((v) => setSteamAutoAddState(!!v)).catch(() => { /* leave the default */ });
  }, []);
  const handleSteamAutoAddToggle = async (enabled: boolean) => {
    setSteamAutoAddState(enabled);
    try { setSteamAutoAddState(!!(await setSteamAutoAdd(enabled))); } catch { setSteamAutoAddState(!enabled); }
  };
  // The Deck plugin's own tile is always there, so it has no switch.
  const tileRow = !!host.capabilities.shortcutTile && tileState.available;

  const handleSteamTileToggle = async (enabled: boolean) => {
    if (tileBusy) return;
    setTileBusy(true);
    setTileNote('');
    try {
      // The launch command can only come from the Electron main process — it
      // alone knows whether we're an AppImage, a packaged binary or a checkout.
      const spec = enabled ? host.app.launchSpec() : null;
      if (enabled && !spec?.exe) {
        setTileNote(t('settings.noRelaunch'));
        return;
      }
      const r = await setSteamTile(enabled, spec?.exe || '', spec?.startDir || '', spec?.args || '');
      if (r?.success) {
        setTileState((s) => ({ ...s, installed: enabled }));
        // "Restart Steam to see the Ludo tile" is exactly what the row's own
        // subtitle already says, so echoing it back reads as a warning about
        // something new. Keep the note for the case the subtitle does NOT
        // cover: Steam wasn't running, so the tile is simply there.
        setTileNote(r.steam_running ? '' : (r.message || ''));
      } else {
        setTileNote(r?.message || t('settings.tileNotUpdated'));
      }
    } catch (e) {
      setTileNote(String(e));
    } finally {
      setTileBusy(false);
    }
  };

  // Auto-update state
  const [version, setVersion] = useState<string>('');
  const [channel, setChannel] = useState<string>('stable');
  const [checking, setChecking] = useState<boolean>(false);
  const [updating, setUpdating] = useState<boolean>(false);
  const [updateInfo, setUpdateInfo] = useState<any>(null);
  // What the update is doing right now. Decky reports real percentages
  // via loader events; the desktop path is a single long download with
  // none, so it names the phase instead of showing a frozen number.
  const [updatePhase, setUpdatePhase] = useState<string | null>(null);
  const [checkOnStartup, setCheckOnStartupState] = useState<boolean>(true);
  // Install progress % (from loader/plugin_download_info events) and the
  // inline status line under the action button ('ok' green / 'err' red).
  const [installPct, setInstallPct] = useState<number | null>(null);
  const [statusMsg, setStatusMsg] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);
  const [lastChecked, setLastChecked] = useState<number | null>(null);

  useEffect(() => {
    // Load initial logging preference
    const loadSettings = async () => {
      try {
        const enabled = await getLoggingEnabled();
        setLoggingEnabled(enabled);
        _rememberSettingsToggle('logging', enabled);
        // Defaults false, so a failed read hides the developer rows rather
        // than showing a cache-wiping button to an ordinary user.
        try {
          const dbg = await isDebugMode();
          setDebugMode(dbg);
          _rememberSettingsToggle('debug', dbg);
          if (dbg) {
            const hn = await getScreenshotMode();
            setScreenshotMode(!!hn?.enabled);
            _rememberSettingsToggle('screenshotMode', !!hn?.enabled);
          }
        } catch { /* stays hidden */ }
      } catch (error) {
        console.error('Failed to load logging preference:', error);
      } finally {
        setLoading(false);
      }
    };
    loadSettings();
    // Load version + update channel. Three unrelated reads, so fetch them at
    // once — serialised, they made the Updates section fill in field by field.
    (async () => {
      try {
        const [ver, ch, onStartup] = await Promise.all([
          getPluginVersion(), getUpdateChannel(), getCheckOnStartup(),
        ]);
        setVersion(ver);
        setChannel(ch);
        setCheckOnStartupState(onStartup);
        // Auto-check when the section opens so the state is visible without a
        // button press (cached — see _updCheckCache).
        runUpdateCheck(ch, false);
      } catch (error) {
        console.error('Failed to load version/channel:', error);
      }
    })();
  }, []);

  const handleCheckOnStartupToggle = async (enabled: boolean) => {
    setCheckOnStartupState(enabled);
    try {
      await setCheckOnStartup(enabled);
    } catch (error) {
      console.error('Failed to set check-on-startup:', error);
      setCheckOnStartupState(!enabled);
    }
  };

  const handleChannelChange = async (next: string) => {
    if (updating) return;
    setChannel(next);
    setUpdateInfo(null);
    setStatusMsg(null);
    try {
      await setUpdateChannel(next);
    } catch (error) {
      console.error('Failed to set update channel:', error);
    }
    // Re-check right away so switching channels never shows stale state.
    runUpdateCheck(next, false);
  };

  const applyCheckResult = (info: any, ch: string, checkedAt: number) => {
    setUpdateInfo(info);
    setLastChecked(checkedAt);
    if (!info?.success) {
      setStatusMsg({ kind: 'err', text: t('updates.couldNotCheck', { reason: info?.message ?? t('updates.unknownError') }) });
    } else if (!info.available) {
      setStatusMsg({ kind: 'ok', text: t('updates.upToDate', { version: info.current, channel: ch }) });
    } else {
      setStatusMsg(null);
    }
  };

  const runUpdateCheck = async (ch: string, force: boolean) => {
    // Auto-checks (section open, channel switch) reuse a recent result; the
    // manual button always hits the network.
    const c = _updCheckCache;
    if (!force && c && c.channel === ch && Date.now() - c.t < _UPD_CACHE_MS) {
      applyCheckResult(c.info, ch, c.t);
      return;
    }
    setChecking(true);
    setUpdateInfo(null);
    setStatusMsg(null);
    const startedAt = Date.now();
    try {
      const info = await checkForUpdate(ch);
      // A manual check that comes back in ~200ms (the usual case) produced no
      // perceptible feedback at all: the subline it lands on is the SAME text
      // the mount-time auto-check already left there, so the only signal was a
      // "Checking…" flash the eye misses. Hold the busy state briefly so the
      // press visibly does something...
      if (force) {
        const remaining = MIN_CHECK_MS - (Date.now() - startedAt);
        if (remaining > 0) await new Promise((r) => setTimeout(r, remaining));
      }
      const now = Date.now();
      if (info?.success) _updCheckCache = { t: now, channel: ch, info };
      applyCheckResult(info, ch, now);
      // ...and answer the question the user actually asked. Only for manual
      // checks — auto-checks (mount, channel switch) must stay silent.
      if (force) {
        if (!info?.success) {
          toaster.toast({ title: t('updates.title'), body: t('updates.couldNotCheck', { reason: info?.message ?? t('updates.unknownError') }) });
        } else if (!info.available) {
          toaster.toast({ title: t('updates.title'), body: t('updates.upToDate', { version: info.current, channel: ch }) });
        }
        // An available update needs no toast: the card itself changes loudly
        // (version line, "Install v…" button, release notes).
      }
    } catch (error) {
      setLastChecked(Date.now());
      setStatusMsg({ kind: 'err', text: t('updates.couldNotCheck', { reason: String(error) }) });
    } finally {
      setChecking(false);
    }
  };

  const handleCheckUpdate = () => runUpdateCheck(channel, true);

  const handleInstallUpdate = async () => {
    if (!updateInfo?.url) return;
    setUpdating(true);
    setStatusMsg(null);
    setInstallPct(0);
    try {
      // A self-updating shell has no plugin loader behind it. The release asset
      // is a single executable, so we download it and swap the running file; the
      // swap only takes effect on restart, which a loader never needs since it
      // reloads the code in place.
      if (host.capabilities.selfUpdate) {
        // No progress events on this path — the download is one long request,
        // so a percentage would sit at 0 for the whole ~170MB and read as
        // stalled. Use the busy state and say what is happening instead.
        setInstallPct(null);
        setUpdatePhase(t('updates.downloadingVersion', { version: updateInfo.latest }));
        setStatusMsg({ kind: 'ok', text: t('updates.downloadingTakesMinute', { version: updateInfo.latest }) });
        const dl = await downloadUpdate(updateInfo.url, updateInfo.asset_name);
        if (!dl?.success) {
          setStatusMsg({ kind: 'err', text: t('updates.downloadFailed', { reason: dl?.message ?? t('updates.unknownError') }) });
          setUpdatePhase(null);
          setUpdating(false);
          setInstallPct(null);
          return;
        }
        setUpdatePhase(t('port.installing'));
        const applied = await applyAppImageUpdate(dl.path);
        if (!applied?.success) {
          setStatusMsg({ kind: 'err', text: t('updates.installFailed', { reason: applied?.message ?? t('updates.unknownError') }) });
          setUpdatePhase(null);
          setUpdating(false);
          setInstallPct(null);
          return;
        }
        setInstallPct(null);
        setUpdatePhase(null);
        setUpdating(false);
        // Clear `available`: the update is on disk, so offering "Install"
        // again is wrong. The action button becomes Restart instead.
        setUpdateInfo({ ...updateInfo, available: false, restartRequired: true });
        setStatusMsg({ kind: 'ok', text: t('updates.installedRestart', { version: updateInfo.latest }) });
        return;
      }

      // One-click install through the loader's WSRouter (window.DeckyBackend) —
      // @decky/api's `call` namespaces routes to our own plugin, so it can't
      // reach loader utilities/*. utilities/install_plugin only REGISTERS an
      // install request and emits loader/add_plugin_install_prompt, which
      // Decky's frontend turns into its own confirmation modal. The user already
      // confirmed in OUR UI, so we suppress Decky's listener for that one event,
      // catch the request_id ourselves, and confirm programmatically — no Decky
      // modal. Progress/completion arrive as loader/plugin_download_* events.
      try {
        const backend = (window as any).DeckyBackend;
        if (!backend?.call || !backend?.eventListeners?.get) throw new Error('DeckyBackend unavailable');
        // The loader downloads the URL with its own (absent) credentials, so
        // it can't fetch an asset that needs our release token. Fall through to
        // the manual route below, which downloads through OUR backend.
        if (!updateInfo.loader_url) throw new Error('asset requires authentication');

        const PROMPT = 'loader/add_plugin_install_prompt';
        const promptSet: Set<any> | undefined = backend.eventListeners.get(PROMPT);
        const saved = promptSet ? Array.from(promptSet) : [];
        promptSet?.clear();

        let restored = false;
        const restore = () => {
          if (restored) return;
          restored = true;
          try {
            backend.removeEventListener(PROMPT, onPrompt);
            for (const l of saved) backend.addEventListener(PROMPT, l);
            backend.removeEventListener('loader/plugin_download_info', onInfo);
            backend.removeEventListener('loader/plugin_download_finish', onFinish);
          } catch { /* ignore */ }
        };

        const onPrompt = (name: string, _version: string, request_id: string) => {
          if (name !== 'Ludo') return;
          // Put Decky's listeners back immediately — store installs must keep
          // prompting normally; only OUR request skips the modal.
          try {
            backend.removeEventListener(PROMPT, onPrompt);
            for (const l of saved) backend.addEventListener(PROMPT, l);
          } catch { /* ignore */ }
          backend.call('utilities/confirm_plugin_install', request_id).catch((e: any) => {
            restore();
            setUpdating(false);
            setInstallPct(null);
            setStatusMsg({ kind: 'err', text: t('updates.installFailed', { reason: String(e?.message ?? e) }) });
          });
        };
        const onInfo = (percent: number) => {
          if (typeof percent === 'number') setInstallPct(Math.max(0, Math.min(100, Math.round(percent))));
        };
        const onFinish = (name: string) => {
          if (name !== 'Ludo') return;
          restore();
          setInstallPct(100);
          toaster.toast({ title: t('updates.updatedTo', { version: updateInfo.latest }), body: '', duration: 5000 });
          // Do NOT call loader/reload_plugin here: utilities/install_plugin
          // ALREADY reloads us (its _install does stop() + import_plugin(), and
          // import_plugin re-imports the frontend via the loader/import_plugin
          // event). An extra reload stacked a 3× reload storm that left the UI
          // orphaned at 100%. The loader's own single reload picks up the reopen
          // breadcrumb set before the install call below.
        };

        backend.addEventListener(PROMPT, onPrompt);
        backend.addEventListener('loader/plugin_download_info', onInfo);
        backend.addEventListener('loader/plugin_download_finish', onFinish);
        // Safety net: if no prompt/finish ever arrives, restore Decky's
        // listeners and surface an error instead of hanging in "Installing…".
        setTimeout(() => {
          if (!restored) {
            restore();
            setUpdating(false);
            setInstallPct(null);
            setStatusMsg({ kind: 'err', text: t('updates.installTimedOut') });
          }
        }, 90000);

        // Set the reopen-home breadcrumb NOW, before install — the loader may
        // tear the frontend down mid-install (import_plugin), so setting it in
        // onFinish could be too late. Survives the reload (Chromium-origin
        // localStorage); consumed once on the next startup.
        try { localStorage.setItem(_LS_REOPEN_HOME, String(Date.now())); } catch { /* ignore */ }

        await backend.call(
          'utilities/install_plugin',
          updateInfo.loader_url,
          'Ludo',
          updateInfo.latest,
          '',
        );
        return; // stay in "Installing…" — the loader's install reloads us
      } catch (loaderErr) {
        console.warn('Loader install route unavailable, falling back to manual:', loaderErr);
        // Clear the breadcrumb — no reload will happen on this path, so it must
        // not hijack a later normal launch into reopening Home.
        try { localStorage.removeItem(_LS_REOPEN_HOME); } catch { /* ignore */ }
        setInstallPct(null);
      }

      // Fallback: download the zip ourselves and guide the user through Decky's
      // "Install plugin from ZIP" developer flow.
      const dl = await downloadUpdate(updateInfo.url, updateInfo.asset_name);
      if (!dl?.success) {
        setStatusMsg({ kind: 'err', text: t('updates.downloadFailed', { reason: dl?.message ?? t('updates.unknownError') }) });
        return;
      }
      setStatusMsg({ kind: 'ok', text: t('updates.downloadedInstallViaDecky', { version: updateInfo.latest }) });
      setUpdateInfo({ ...updateInfo, downloadedPath: dl.path });
      setUpdating(false);
    } catch (error) {
      setStatusMsg({ kind: 'err', text: t('updates.updateFailed', { reason: String(error) }) });
      setUpdating(false);
      setInstallPct(null);
      setUpdatePhase(null);
    }
  };

  const handleLoggingToggle = async (enabled: boolean) => {
    setLoggingEnabled(enabled);
    try {
      await updateLoggingEnabled(enabled);
      _rememberSettingsToggle('logging', enabled);
    } catch (error) {
      console.error('Failed to set logging preference:', error);
      setLoggingEnabled(!enabled);
    }
  };

  // Cold-fetch timer (Settings ▸ Debug). The fetch runs for minutes on a large
  // library, so the RPC returns as soon as it starts and we poll for a record
  // newer than the one that was there before — comparing `at` rather than just
  // "a record exists", or a previous run's result would read as this one's.
  const [benchmark, setBenchmark] = useState<any>(null);
  // Seeded from the module-level flag, not false: coming back to Settings while
  // a timed fetch is still running has to show the row busy.
  const [timingFetch, setTimingFetch] = useState(_benchRunning);

  useEffect(() => {
    getFetchBenchmark().then((r) => setBenchmark(r?.result || null)).catch(() => {});
    const onDone = (b: any) => { setBenchmark(b); setTimingFetch(false); };
    _benchListeners.add(onDone);
    // Only the listener is dropped on unmount — the poll itself keeps running.
    return () => { _benchListeners.delete(onDone); };
  }, []);

  const handleTimeColdFetch = async () => {
    if (timingFetch) return;
    setTimingFetch(true);
    try {
      const r = await timeColdFetch();
      if (!r?.success) {
        setTimingFetch(false);
        toaster.toast({ title: t('debug.coldFetch'), body: r?.message || t('debug.couldNotStart') });
        return;
      }
      _startBenchPoll(r.previous_at || null);
      // Back to the library: the whole run is a cold start, so this lands the
      // user exactly where a cold start does — watching the library refill,
      // with the fetch toast narrating it — instead of on a settings row with
      // nothing to show for two minutes. The result still arrives (the poll is
      // module-level now) and its toast comes back here on click.
      libBack('/romm-sync-library');
    } catch (e) {
      setTimingFetch(false);
      console.error('time cold fetch failed:', e);
    }
  };

  const handleLogout = async (wipeData: boolean) => {
    setLoggingOut(true);
    try {
      const result = await logout(wipeData);
      if (result?.success) {
        // Drop the remembered pill identity, or the next launch paints the
        // signed-out user's name and avatar until the fetch says otherwise.
        clearIdentityCache();
        // The browse lists are cached to localStorage for instant repaint, so
        // they'd otherwise survive the logout and greet the next user.
        clearBrowseCaches();
        // The backend re-arms its one-shot announcement on logout; this latch
        // has to drop too or the next sign-in's "library is ready" is swallowed
        // by a session that already toasted once.
        resetAnnouncementShown();
        toaster.toast({
          title: t('account.loggedOut'),
          body: wipeData
            ? [t('account.deletedAndSignedOut', { count: result.deleted_roms ?? 0 }),
               result.kept_saves?.length && t('account.savesKept', { names: result.kept_saves.join(', ') }),
              ].filter(Boolean).join(' ')
            : t('account.signedOutKept'),
        });
        // Hand back to the setup wizard so the user can sign in again. Pop the
        // library route off the history stack FIRST (like the wizard's own
        // finish()), otherwise pressing Back from the wizard lands the user
        // right back on the now signed-out library home.
        try { Navigation.NavigateBack(); } catch { /* ignore */ }
        setTimeout(() => { Navigation.Navigate("/romm-sync-setup"); Navigation.CloseSideMenus(); }, 60);
      } else {
        toaster.toast({ title: t('account.logoutFailed'), body: result?.error ? tMsg(result.error_key, result.error_vars, result.error) : t('common.unknownError') });
      }
    } catch (error) {
      toaster.toast({ title: t('account.logoutFailed'), body: String(error) });
    } finally {
      setLoggingOut(false);
      setConfirmLogout(false);
    }
  };

  return v2Page(
    <Focusable noFocusRing
      onCancelButton={() => libBack("/romm-sync-library")}
      style={{ maxWidth: '760px', margin: '0 auto', padding: '20px 20px 0' }}>
      {/* Header */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '12px', marginBottom: '24px' }}>
        <GameActionButton name={t('common.back')} icon={<FaChevronLeft size={16} />} onClick={() => libBack("/romm-sync-library")} />
        <div style={{ fontSize: '24px', fontWeight: 800, letterSpacing: '-0.01em' }}>{t('common.settings')}</div>
      </div>

      {/* Held at opacity 0 for the one round-trip it takes to learn whether the
          RetroDECK and Steam sections apply, then faded in as a finished page.
          Opacity rather than a `shapeReady && ...` gate on purpose: this keeps
          the subtree mounted, so nothing remounts and gamepad focus never has
          to be re-seeded. `shapeTimer` guarantees this always resolves. */}
      <div style={{
        opacity: shapeReady ? 1 : 0,
        transition: 'opacity 140ms ease-out',
      }}>
      <V2SettingsSection title={t('settings.library')}>
        {/* One card, not one per option — same shape as Emulator & folders:
            these are all answers to "what does my library contain", and they
            read as a block. The rows are fixed (no conditional ones), so
            first/divider/last are stated outright instead of computed. */}
        <div style={{
          display: 'flex', flexDirection: 'column',
          borderRadius: V2.radiusCard, background: V2.surface,
          border: `1px solid ${V2.border}`, overflow: 'hidden',
        }}>
          <V2CardRow
            first
            icon={<FaSync size={16} />}
            title={t('settings.autoUpdate')}
            subtitle={t('settings.autoUpdateHint')}
            onClick={() => handleAutoUpdateLibToggle(!autoUpdateLib)}
            right={<V2Switch checked={autoUpdateLib} />}
          />
          <V2CardRow
            divider
            icon={<FaBookmark size={16} />}
            title={t('settings.showVirtual')}
            subtitle={t('settings.showVirtualHint')}
            onClick={() => handleShowVirtualToggle(!showVirtual)}
            right={<V2Switch checked={showVirtual} />}
          />
          <V2CardRow
            divider
            icon={refetchArmed ? <FaCheck size={16} /> : <FaRedo size={16} />}
            title={refetching ? t('settings.refetchingShort')
              : refetchArmed ? t('settings.pressAgainRefetch') : t('settings.refetchLibrary')}
            subtitle={refetchArmed ? t('settings.refetchArmedHint') : t('settings.refetchHint')}
            onClick={refetching ? undefined : doRefetch}
          />
          <V2CardRow
            divider
            icon={<FaLayerGroup size={16} />}
            title={t('home.platforms')}
            subtitle={platformSummary
              || t('settings.platformsHint')}
            onClick={() => libNavigate("/romm-sync-platforms")}
            right={<FaChevronRight size={12} style={{ color: V2.fgFaint }} />}
          />
          <V2CardRow
            divider
            icon={<FaGlobe size={16} />}
            title={t('regions.title')}
            subtitle={regionSummary}
            onClick={() => libNavigate("/romm-sync-regions")}
            right={<FaChevronRight size={12} style={{ color: V2.fgFaint }} />}
          />
          <V2CardRow
            divider
            last
            autoFocus={focusLanguageRow}
            icon={<FaLanguage size={16} />}
            title={t('settings.language')}
            subtitle={t('settings.languageHint')}
            onClick={() => libNavigate("/romm-sync-languages")}
            right={<span style={{ display: 'flex', alignItems: 'center', gap: '10px', fontSize: '13px', color: V2.fgMuted }}>
              {localeSetting === 'auto'
                ? t('settings.languageAuto', { name: LOCALES.find((l) => l.code === detectedLocale())?.name || detectedLocale() })
                : <><span style={{ fontFamily: EMOJI_FONT }}>{LOCALES.find((l) => l.code === localeSetting)?.flag}</span>{LOCALES.find((l) => l.code === localeSetting)?.name || localeSetting}</>}
              <FaChevronRight size={12} style={{ color: V2.fgFaint }} />
            </span>}
          />
        </div>
      </V2SettingsSection>

      <RemovedFromRomMSection />

      <V2SettingsSection title={t('settings.gameplay')}>
        <div style={{
          borderRadius: V2.radiusCard, background: V2.surface,
          border: `1px solid ${V2.border}`, overflow: 'hidden',
        }}>
          <V2CardRow
            first
            icon={<FaPlay size={16} />}
            title={t('settings.resumeStates')}
            subtitle={t('settings.resumeStatesHint')}
            onClick={() => handleResumeStatesToggle(!resumeStates)}
            right={<V2Switch checked={resumeStates} />}
          />
          <V2CardRow
            divider
            icon={<FaSave size={16} />}
            title={t('settings.saveStateOnQuit')}
            subtitle={t('settings.saveStateOnQuitHint')}
            onClick={() => handleSaveOnQuitToggle(!saveOnQuit)}
            right={<V2Switch checked={saveOnQuit} />}
          />
          {host.ingame && (
            <V2CardRow
              divider
              icon={<FaGamepad size={16} />}
              title={t('settings.ingameMenu')}
              subtitle={menuButtons.length ? t('settings.ingameMenuHint', { buttons: buttonsText(menuButtons) }) : t('settings.ingameMenuOffHint')}
              onClick={() => showModal(<MenuButtonsModal chosen={menuButtons} onPick={(b) => { void pickMenuButtons(b); }} />)}
              right={(
                <span style={{ display: 'flex', alignItems: 'center', gap: '10px', fontSize: '13px', color: V2.fgMuted, whiteSpace: 'nowrap' }}>
                  {menuButtons.length ? buttonsText(menuButtons) : t('settings.ingameMenuOff')}
                  <FaChevronRight size={12} style={{ color: V2.fgFaint }} />
                </span>
              )}
            />
          )}
          <V2CardRow
            divider
            icon={<FaClock size={16} />}
            title={t('settings.playTime')}
            subtitle={playTotal
              ? t('settings.playTimeTotal', { time: fmtPlayTime(playTotal.total_ms), count: playTotal.games })
              : t('settings.playTimeHint')}
            onClick={() => libNavigate("/romm-sync-playtime")}
            right={<FaChevronRight size={12} style={{ color: V2.fgFaint }} />}
          />
          <V2CardRow
            divider
            last
            icon={<FaStopwatch size={16} />}
            title={t('settings.mostPlayedHome')}
            subtitle={t('settings.mostPlayedHomeHint')}
            onClick={() => {
              const v = !mostPlayedHome;
              setMostPlayedHomeState(v);
              setMostPlayedHome(v).then(() => _broadcastLibRefresh()).catch(() => setMostPlayedHomeState(!v));
            }}
            right={<V2Switch checked={mostPlayedHome} />}
          />
        </div>
      </V2SettingsSection>

      {rdDetected && (
        <V2SettingsSection title="RetroDECK">
          <V2SettingsRow
            icon={<FaExternalLinkAlt size={16} />}
            title={t('settings.rdButton')}
            subtitle={t('settings.rdButtonHint')}
            onClick={() => handleRdButtonToggle(!rdButton)}
            right={<V2Switch checked={rdButton} />}
          />
        </V2SettingsSection>
      )}

      {(tileRow || host.launcher.available) && (
        <V2SettingsSection title={t('settings.steam')}>
          <div style={{
            display: 'flex', flexDirection: 'column',
            borderRadius: V2.radiusCard, background: V2.surface,
            border: `1px solid ${V2.border}`, overflow: 'hidden',
          }}>
            {tileRow && (
              <V2CardRow
                first
                icon={<FaExternalLinkAlt size={16} />}
                title={t('settings.addToSteamLibrary')}
                subtitle={tileNote
                  || t('settings.addToSteamLibraryHint')}
                onClick={() => handleSteamTileToggle(!tileState.installed)}
                right={<V2Switch checked={tileState.installed} />}
              />
            )}
            <V2CardRow
              first={!tileRow} last divider={tileRow}
              icon={<FaDownload size={16} />}
              title={t('settings.steamAutoAdd')}
              subtitle={t('settings.steamAutoAddHint')}
              onClick={() => handleSteamAutoAddToggle(!steamAutoAdd)}
              right={<V2Switch checked={steamAutoAdd} />}
            />
          </div>
        </V2SettingsSection>
      )}

      <V2SettingsSection title={t('settings.notifications')}>
        {/* One card, like Library: every row here answers "what is Ludo allowed
            to interrupt me with", including the upload badge — which is a
            notification whether or not it is a toast. The position block is the
            only capability-gated row, so `last` moves depending on it. */}
        <div style={{
          display: 'flex', flexDirection: 'column',
          borderRadius: V2.radiusCard, background: V2.surface,
          border: `1px solid ${V2.border}`, overflow: 'hidden',
        }}>
          <V2CardRow
            first
            icon={<FaBell size={16} />}
            title={t('settings.showNotifications')}
            subtitle={t('settings.showNotificationsHint')}
            onClick={() => handleNotifsToggle(!notifsOn)}
            right={<V2Switch checked={notifsOn} />}
          />
          {/* Subordinate to the master switch, so it reads as unavailable
              rather than as a second opinion once everything is muted. */}
          <V2CardRow
            divider
            icon={<FaWifi size={16} />}
            title={t('settings.connNotifications')}
            subtitle={notifsOn ? t('settings.connNotificationsHint') : t('settings.allNotificationsOff')}
            onClick={() => { if (notifsOn) handleConnNotifsToggle(!connNotifs); }}
            right={<V2Switch checked={notifsOn && connNotifs} />}
          />
          <V2CardRow
            divider
            last={!canPlaceToasts}
            icon={<FaCloudUploadAlt size={16} />}
            title={t('settings.showUploads')}
            subtitle={t('settings.showUploadsHint')}
            onClick={() => handleSyncPillToggle(!syncPill)}
            right={<V2Switch checked={syncPill} />}
          />
          {canPlaceToasts && (
            <div style={{
              display: 'flex', flexDirection: 'column', gap: '12px',
              padding: '13px 14px', borderTop: `1px solid ${V2.border}`,
            }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '14px', minWidth: 0 }}>
                <div style={{
                  flexShrink: 0, width: '32px', height: '32px', borderRadius: V2.radiusMd,
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                  background: V2.surfaceHover, color: V2.brandHover,
                }}>
                  <FaRegWindowMaximize size={16} />
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '2px', minWidth: 0 }}>
                  <span style={{ fontSize: '14px', fontWeight: 600 }}>{t('settings.position')}</span>
                  <span style={{ fontSize: '12px', color: V2.fgMuted }}>
                    {t('settings.positionHint')}
                  </span>
                </div>
              </div>
              <div style={{ alignSelf: 'flex-start' }}>
                <V2Segment name={t('settings.position')}
                  options={[
                    { id: 'top-left', label: t('settings.topLeft') },
                    { id: 'top-right', label: t('settings.topRight') },
                    { id: 'bottom-left', label: t('settings.bottomLeft') },
                    { id: 'bottom-right', label: t('settings.bottomRight') },
                  ]}
                  value={toastPos} onChange={handleToastPos} />
              </div>
            </div>
          )}
        </div>
      </V2SettingsSection>

      <V2SettingsSection title={t('updates.title')}>
        <div style={{
          display: 'flex', flexDirection: 'column', gap: '12px', padding: '16px',
          borderRadius: V2.radiusCard, background: V2.surface, border: `1px solid ${V2.border}`,
        }}>
          {/* Header: version prominent, channel as a segmented control */}
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '12px' }}>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '3px', minWidth: 0 }}>
              <span style={{ fontSize: '16px', fontWeight: 800, lineHeight: 1 }}>v{version || '…'}</span>
              {/* Status subline: one glanceable row with icon */}
              <div style={{ display: 'flex', alignItems: 'center', gap: '5px', fontSize: '12px', lineHeight: 1.3 }}>
                {checking ? (
                  <span style={{ color: V2.fgMuted }}>{t('updates.checking')}</span>
                ) : updateInfo?.available ? (
                  <>
                    <FaDownload size={10} style={{ color: V2.brand, flexShrink: 0 }} />
                    <span style={{ color: V2.brand, fontWeight: 600 }}>
                      {t('updates.available', { version: updateInfo.latest })}{updateInfo.prerelease ? t('updates.prerelease') : ''}
                    </span>
                  </>
                ) : statusMsg?.kind === 'err' ? (
                  <>
                    <FaTimesCircle size={10} style={{ color: V2.danger, flexShrink: 0 }} />
                    <span style={{ color: V2.danger }}>{statusMsg.text}</span>
                  </>
                ) : statusMsg?.kind === 'ok' ? (
                  <>
                    <FaCheckCircle size={10} style={{ color: '#4ade80', flexShrink: 0 }} />
                    <span style={{ color: V2.fgMuted }}>
                      {t('updates.upToDateShort')}{lastChecked != null && ` · ${Date.now() - lastChecked < 60000 ? t('updates.checkedJustNow') : t('updates.checkedMinutesAgo', { count: Math.round((Date.now() - lastChecked) / 60000) })}`}
                    </span>
                  </>
                ) : (
                  <span style={{ color: V2.fgMuted }}>{t('updates.channel', { channel })}</span>
                )}
              </div>
            </div>
            <V2Segment name={t('updates.channelName')} options={[{ id: 'stable', label: t('updates.stable') }, { id: 'beta', label: t('updates.beta') }]}
              value={channel} onChange={handleChannelChange} disabled={updating} />
          </div>
          {/* Action: full width, fixed height; fills with brand color while installing */}
          {/* One action, whose meaning follows the state: check -> install ->
              restart. A separate restart button alongside a re-enabled
              "Install" reads as if the install failed. */}
          <UpdateActionBtn
            label={updating ? (updatePhase ?? `${t('port.installing')}${installPct != null ? ` ${installPct}%` : ''}`)
              : checking ? t('updates.checking')
                : updateInfo?.restartRequired ? t('updates.restartToFinish')
                  : updateInfo?.available ? t('updates.installVersion', { version: updateInfo.latest })
                    : t('updates.checkForUpdates')}
            spoken={updating ? (updatePhase ?? `${t('port.installing')}${installPct != null ? ` ${spokenPct(installPct)}%` : ''}`) : undefined}
            icon={updateInfo?.restartRequired ? <FaSync size={13} />
              : updateInfo?.available && !updating ? <FaDownload size={13} />
                : <FaSync size={13} />}
            onClick={updateInfo?.restartRequired
              ? () => host.app.restart()
              : updateInfo?.available ? handleInstallUpdate : handleCheckUpdate}
            disabled={checking || updating}
            primary={(!!updateInfo?.available || !!updateInfo?.restartRequired) && !updating}
            progress={updating ? installPct : null}
            busy={checking || updating}
          />
          {updateInfo?.downloadedPath && (
            <div style={{ fontSize: '11px', color: V2.fgMuted, wordBreak: 'break-all' }}>
              {t('updates.downloadedTo', { path: updateInfo.downloadedPath })}
            </div>
          )}
          {updateInfo?.available && _updateNotes(updateInfo).length > 0 && !updating && (
            <>
              <div style={{ height: '1px', background: V2.border }} />
              <div style={{ fontSize: '12px', color: V2.fg2, lineHeight: 1.5 }}>
                <div style={{ fontWeight: 600, color: V2.fg, marginBottom: '6px' }}>
                  {_updateNotes(updateInfo).length > 1
                    ? t('updates.whatsNewSince', { version: updateInfo.current })
                    : t('updates.whatsNewIn', { version: updateInfo.latest })}
                </div>
                {/* Every release the update passes, newest first, each under its
                    own version, shown in full. Not in a scroll box of its own:
                    that is unreachable with the pad (it is not a focus stop), so
                    the card grows instead and the page scroll carries it. */}
                <div style={{
                  whiteSpace: 'pre-wrap',
                  display: 'flex', flexDirection: 'column', gap: '10px',
                }}>
                  {_updateNotes(updateInfo).map((e) => (
                    <div key={e.version}>
                      {_updateNotes(updateInfo).length > 1 && (
                        <div style={{
                          fontSize: '10.5px', fontWeight: 700, letterSpacing: '0.08em',
                          textTransform: 'uppercase', color: V2.fgFaint, marginBottom: '2px',
                        }}>v{e.version}</div>
                      )}
                      {e.sections.map((sec, k) => (
                        <div key={k} style={{ marginTop: sec.title && k > 0 ? '6px' : 0 }}>
                          {sec.title && (
                            <div style={{ fontWeight: 600, color: V2.fg, fontSize: '11.5px', marginBottom: '1px' }}>{sec.title}</div>
                          )}
                          {/* A real list: the bullets sit indented under the
                              section label, and a wrapped item hangs, its
                              second line starting under the text, not under
                              the bullet. */}
                          <ul style={{ margin: 0, paddingLeft: '1.3em', whiteSpace: 'normal' }}>
                            {sec.items.map((it, j) => <li key={j} style={{ margin: '1px 0' }}>{it}</li>)}
                          </ul>
                        </div>
                      ))}
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}
          <div style={{ height: '1px', background: V2.border }} />
          <RomSwitch
            checked={checkOnStartup}
            onChange={handleCheckOnStartupToggle}
            label={t('updates.checkOnStartup')}
            description={t('updates.checkOnStartupHint')}
          />
        </div>
      </V2SettingsSection>

      <RecentActivitySection />

      <FoldersSection />

      <V2SettingsSection title={t('common.account')}>
        {!confirmLogout ? (
          <V2SettingsRow
            icon={<FaUndo size={16} />}
            title={t('account.logOut')}
            subtitle={serverInfo ? t('account.signedInAs', { who: serverInfo }) : undefined}
            onClick={() => setConfirmLogout(true)}
            danger
          />
        ) : (
          <div ref={confirmPanelRef} style={{
            display: 'flex', flexDirection: 'column', gap: '12px', padding: '16px',
            borderRadius: V2.radiusCard, background: 'rgba(255,80,80,0.08)',
            border: `1px solid rgba(255,80,80,0.40)`,
          }}>
            <div style={{ fontSize: '13px', color: V2.fg2, lineHeight: 1.4 }}>
              {t('account.logoutExplains')}
            </div>
            <GameActionButton icon={<FaUndo size={14} />} label={loggingOut ? t('account.loggingOut') : t('account.logOutKeep')}
              focusRef={logoutFirstRef} onClick={() => handleLogout(false)} disabled={loggingOut} />
            <GameActionButton icon={<FaTrash size={14} />} label={loggingOut ? t('account.loggingOut') : t('account.logOutDelete')}
              variant="danger" onClick={() => handleLogout(true)} disabled={loggingOut} />
            <GameActionButton icon={<FaTimes size={14} />} label={t('common.cancel')}
              onClick={() => setConfirmLogout(false)} disabled={loggingOut} />
          </div>
        )}
      </V2SettingsSection>

      <V2SettingsSection title={t('debug.title')}>
        <V2SettingsRow
          icon={<FaBug size={16} />}
          title={t('debug.enableLogging')}
          subtitle={t('debug.enableLoggingHint')}
          onClick={loading ? undefined : () => handleLoggingToggle(!loggingEnabled)}
          right={<V2Switch checked={loggingEnabled} />}
          disabled={loading}
        />
        {debugMode && <V2SettingsRow
          icon={<FaStopwatch size={16} />}
          title={timingFetch ? t('debug.timingColdFetch') : t('debug.timeColdFetch')}
          subtitle={
            timingFetch
              ? t('debug.clearingCaches')
              : benchmark
                ? t('debug.lastFetch', { duration: fmtFetchDuration(benchmark.seconds), roms: benchmark.roms ?? '?' })
                  + (benchmark.pages ? ` (${benchmark.pages} pages` : '')
                  + (benchmark.pages && benchmark.seconds_per_page
                      ? `, ${benchmark.seconds_per_page}s each)` : benchmark.pages ? ')' : '')
                  + (benchmark.incomplete ? ' — INCOMPLETE' : '')
                  + (benchmark.cold === false ? ' — resumed, not cold' : '')
                : undefined
          }
          onClick={timingFetch ? undefined : handleTimeColdFetch}
          disabled={timingFetch}
        />}
        {debugMode && <V2SettingsRow
          icon={<FaCameraRetro size={16} />}
          title={t('debug.screenshotMode')}
          subtitle={t('debug.screenshotModeHint')}
          onClick={() => handleScreenshotModeToggle(!screenshotMode)}
          right={<V2Switch checked={screenshotMode} />}
        />}
      </V2SettingsSection>

      <V2SettingsSection title={t('about.title')}>
        <div style={{
          display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '8px',
          padding: '20px 16px', borderRadius: V2.radiusCard, background: V2.surface,
          border: `1px solid ${V2.border}`,
        }}>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: '8px' }}>
            <span style={{ fontWeight: 800, fontSize: '16px' }}>Ludo</span>
            <span style={{ color: V2.fgMuted, fontSize: '12px' }}>v{version || '1.0.0'}</span>
          </div>
          <div style={{ color: V2.fgMuted, fontSize: '12px' }}>{t('about.by', { author: 'Covin' })}</div>
          <div style={{ display: 'flex', gap: '10px', marginTop: '6px' }}>
            {[
              { icon: <FaGithub size={13} />, label: 'GitHub', url: 'https://github.com/rommapp/ludo' },
              { icon: <FaBug size={13} />, label: t('about.reportIssue'), url: 'https://github.com/rommapp/ludo/issues' },
            ].map(({ icon, label, url }) => (
              <V2Button key={label} variant="tonal" onClick={() => Navigation.NavigateToExternalWeb(url)}>
                {icon}<span>{label}</span>
              </V2Button>
            ))}
          </div>
        </div>
      </V2SettingsSection>
      </div>
    </Focusable>
  );
}

// RomSwitch — a labelled row around RomM's toggle (RSwitchTrack in kit.tsx).
export function RomSwitch({ checked, onChange, disabled, label, description }:
  { checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; label?: string; description?: string }) {
  const [focused, setFocused] = useState(false);
  const row = (inner: any) => (
    // Focusable (not a bare div) so the gamepad can land on it and it shows a
    // focus highlight — a plain div only reacts to :hover, which never fires
    // under controller navigation.
    <Focusable
      noFocusRing role="switch" aria-checked={checked}
      onActivate={() => { if (!disabled) onChange(!checked); }}
      onClick={() => { if (!disabled) onChange(!checked); }}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
      onMouseEnter={() => setFocused(true)}
      onMouseLeave={() => setFocused(false)}
      style={{
        display: 'flex', alignItems: 'center', gap: '14px', width: '100%',
        // border-box: this webview defaults to content-box, so 100% width plus
        // the 14px side padding + 1px border overflowed the parent card.
        boxSizing: 'border-box',
        padding: '12px 14px', borderRadius: V2.radiusMd, cursor: disabled ? 'not-allowed' : 'pointer',
        background: focused && !disabled ? 'rgba(255,255,255,0.09)' : 'rgba(255,255,255,0.045)',
        border: `1px solid ${focused && !disabled ? V2.brand : V2.border}`,
        opacity: disabled ? 0.55 : 1,
        transition: 'background 0.2s, border-color 0.2s, box-shadow 0.15s',
        ...V2Focus.flat(focused && !disabled),
      }}
    >
      <RSwitchTrack checked={checked} disabled={disabled} />
      {(label || description) && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '2px', flex: '1 1 auto', minWidth: 0 }}>
          {label && <span style={{ fontSize: '14px', fontWeight: 500, color: V2.fg }}>{label}</span>}
          {description && <span style={{ fontSize: '12px', color: V2.fgMuted, lineHeight: 1.45 }}>{description}</span>}
        </div>
      )}
      {inner}
    </Focusable>
  );
  return row(null);
}
