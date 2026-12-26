import { cloneElement, useEffect, useRef, useState } from "react";
import { FaBell, FaChevronDown, FaChevronUp, FaDownload, FaPuzzlePiece, FaSync } from "react-icons/fa";
import { dateLocale, t, tMsg } from "./i18n";
import {
  EmulatorUpdate, EmulatorUpdatesState, emulatorUpdates, forgetPreviousVersion, rollbackEmulator,
  setEmulatorUpdateCheck, updateEmulators,
} from "./rpc";
import { V2CardRow, V2SettingsSection, V2Switch } from "./kit";
import { loadEmulatorStatus } from "./emulator";
import { pollEvery } from "./poll";
import { _forceGamepadFocus, _gpFocusEl } from "./shell";
import { notificationPrefs } from "./toast";
import { V2, fmtAgo, fmtBytes } from "./theme";
// Settings ▸ Emulators ▸ Updates: what has a newer build, and installing it.
//
// The work runs in the backend, so leaving the page doesn't stop it; coming
// back picks the run up where it is.

export type EmulatorUpdates = {
  /** null until the backend has answered once. */
  state: EmulatorUpdatesState | null;
  /** The updates to install with the rest: not those of the desktop only, nor
   *  a version the user went back from. */
  ready: EmulatorUpdate[];
  looking: boolean;
  /** Why the last run was not started, or ''. Said on the page: a toast would
   *  not show with notifications off. */
  refused: string;
  look: () => void;
  install: (ids: string[]) => void;
  goBack: (id: string) => void;
  forget: (id: string) => void;
  setAuto: (on: boolean) => void;
};

// The last answer, for the page to open on it instead of filling up later.
let _last: EmulatorUpdatesState | null = null;

/** The updates and what can be done about them. Looks online by itself when
 *  the last look is over a day old. */
export function useEmulatorUpdates(): EmulatorUpdates {
  const [state, setState] = useState<EmulatorUpdatesState | null>(_last);
  const [looking, setLooking] = useState(false);
  const [refused, setRefused] = useState('');
  const alive = useRef(true);

  const read = async (refresh: boolean) => {
    try {
      const r = await emulatorUpdates(refresh);
      if (r?.success) {
        _last = r;
        if (alive.current) { setState(r); return r; }
      }
    } catch { /* the list stays as it is */ }
    return null;
  };
  const look = async () => {
    setLooking(true);
    setRefused('');
    await read(true);
    if (alive.current) setLooking(false);
  };
  useEffect(() => {
    alive.current = true;
    read(false).then((r) => { if (r?.stale && !r.run.active) look(); });
    return () => { alive.current = false; };
  }, []);

  const running = !!state?.run.active;
  const wasRunning = useRef(false);
  useEffect(() => {
    if (!running) {
      // A new emulator can bring other cores, or be one Ludo can use at last.
      if (wasRunning.current) loadEmulatorStatus(true);
      wasRunning.current = false;
      return undefined;
    }
    wasRunning.current = true;
    return pollEvery(() => read(false), 1000);
  }, [running]);

  const begin = async (call: Promise<{ success: boolean; reason?: string }>, notStarted: string) => {
    setRefused('');
    const r = await call.catch(() => null);
    if (alive.current && !r?.success && r?.reason !== 'busy') {
      setRefused(r?.reason === 'playing' ? t('emuUpdates.closeGame')
        : r?.reason === 'elsewhere' ? t('emuUpdates.elsewhere') : notStarted);
    }
    read(false);
  };
  const install = (ids: string[]) => begin(updateEmulators(ids), t('emuUpdates.notStarted'));
  const goBack = (id: string) => begin(rollbackEmulator(id), t('emuUpdates.goBackNotStarted'));
  const forget = async (id: string) => {
    setRefused('');
    const r = await forgetPreviousVersion(id).catch(() => null);
    if (alive.current && !r?.success) setRefused(t('emuUpdates.elsewhere'));
    read(false);
  };

  const setAuto = async (on: boolean) => {
    setState((s) => (s ? { ...s, auto_check: on } : s));
    const r = await setEmulatorUpdateCheck(on).catch(() => null);
    if (!r?.success) read(false);
  };

  const ready = (state?.items || []).filter(isReady);
  return { state, ready, looking, refused, look, install, goBack, forget, setAuto };
}

/** Keeps the pad where it is in a list whose rows go once updated: on the row
 *  that takes the place of the one it was on. */
function useFocusKept(keys: string) {
  const list = useRef<HTMLDivElement>(null);
  const shown = useRef(keys);
  const at = useRef(-1);
  if (shown.current !== keys) {
    // Read while the old rows are still there.
    shown.current = keys;
    const el = _gpFocusEl();
    at.current = el ? Array.from(list.current?.children || []).findIndex((row) => row.contains(el)) : -1;
  }
  useEffect(() => {
    const rows = list.current?.children;
    const el = _gpFocusEl();
    if (at.current >= 0 && rows?.length && !(el && list.current?.contains(el))) {
      _forceGamepadFocus(rows[Math.min(at.current, rows.length - 1)]);
    }
    at.current = -1;
  }, [keys]);
  return list;
}

const isReady = (u: EmulatorUpdate) => !u.desktop_only && !u.held;
const isCore = (u: EmulatorUpdate) => u.group === 'cores';
// Builds without a version are told by their day, which comes as 2026-12-25.
export const withDates = (versions: string) => versions.replace(/\b\d{4}-\d\d-\d\d\b/g, (day) =>
  new Date(`${day}T00:00:00Z`).toLocaleDateString(dateLocale(), { timeZone: 'UTC' }));

/** Where a run is, in a few words. */
export const runProgress = (run: EmulatorUpdatesState['run']) => (run.waiting ? t('emuUpdates.waiting') : [
  // Flatpak's percent covers the installation too, and comes without a size.
  run.percent != null ? (run.bytes_total ? t('emuUpdates.downloading', { percent: run.percent }) : `${run.percent}%`)
    : run.bytes_total ? t('emuUpdates.installing') : t('emuUpdates.preparing'),
  run.bytes_total ? `${fmtBytes(run.bytes_done)} / ${fmtBytes(run.bytes_total)}` : '',
].filter(Boolean).join(' · '));

/** What failed in the last run, by id. */
export const failures = (run?: EmulatorUpdatesState['run']) =>
  new Map((run?.failed || []).map((f) => [f.id, tMsg(f.message_key, undefined, f.message)]));

export function EmulatorUpdatesSection({ updates }: { updates: EmulatorUpdates }) {
  const { state, looking, refused, look, install, setAuto } = updates;
  const [coresOpen, setCoresOpen] = useState(false);
  const items = state?.items || [];
  const run = state?.run;
  const cores = items.filter(isCore);
  // Going back is told by its own section.
  const updating = !!run?.active && !run.back;
  const failed = failures(run?.back ? undefined : run);

  const progress = run ? runProgress(run) : '';

  const updateRow = (u: EmulatorUpdate) => {
    const now = updating && run?.id === u.id;
    const idle = !run?.active && !u.desktop_only;
    const error = failed.get(u.id);
    const versions = withDates(u.current ? `${u.current} → ${u.latest}` : u.latest);
    return (
      <V2CardRow key={u.id} danger={!!error && !now}
        icon={now ? <FaSync size={14} style={{ animation: 'spin 1s linear infinite' }} />
          : isCore(u) ? <FaPuzzlePiece size={14} /> : <FaDownload size={14} />}
        title={u.name}
        subtitle={now ? progress
          : <>
              <div style={{ overflowWrap: 'anywhere' }}>{[versions, u.size ? fmtBytes(u.size) : ''].filter(Boolean).join(' · ')}</div>
              {error && <div>{`${t('folders.couldNotUpdate')} · ${error}`}</div>}
              {u.held && <div>{t('emuUpdates.held')}</div>}
              {u.desktop_only && <div>{t('emuUpdates.system')}</div>}
              {u.open_after && <div>{t('emuUpdates.openAfter', { name: u.name })}</div>}
            </>}
        focusable
        onClick={idle ? () => install([u.id]) : undefined}
        right={!idle ? undefined
          : <span style={{ fontSize: '13px', fontWeight: 600, color: V2.brandHover }}>{t('common.update')}</span>} />
    );
  };

  const rows: any[] = items.filter((u) => !isCore(u)).map(updateRow);
  if (cores.length) {
    // Often dozens at once: one row for the lot, opened to pick among them.
    const inCores = updating && cores.some((c) => c.id === run.id);
    const lost = inCores ? 0 : cores.filter((c) => failed.has(c.id)).length;
    rows.push(
      <V2CardRow key="cores" danger={lost > 0} icon={<FaPuzzlePiece size={14} />}
        title={t('engine.toast.coreUpdates', { count: cores.length })}
        subtitle={inCores ? `${run?.name} · ${progress}`
          : lost ? t('engine.toast.updatesFailed', { count: lost }) : t('emuUpdates.coresHint')}
        onClick={() => setCoresOpen((v) => !v)}
        right={coresOpen ? <FaChevronUp size={12} style={{ color: V2.fgFaint }} />
          : <FaChevronDown size={12} style={{ color: V2.fgFaint }} />} />
    );
    if (coresOpen) {
      const picked = cores.filter(isReady);
      if (picked.length > 1 && cores.length < items.length) {
        rows.push(
          <V2CardRow key="all-cores" icon={<FaDownload size={14} />} focusable
            title={t('emuUpdates.allCores')}
            onClick={run?.active ? undefined : () => install(picked.map((c) => c.id))} />
        );
      }
      rows.push(...cores.map(updateRow));
    }
  }
  const checking = looking || !state;
  const lastLook = !state?.checked_at ? t('emuUpdates.never')
    : Date.now() / 1000 - state.checked_at < 60 ? t('updates.checkedJustNow')
      : t('emuUpdates.lastLook', { when: fmtAgo(state.checked_at) });
  const autoOn = state?.auto_check ?? true;
  rows.push(
    <V2CardRow key="look" focusable
      icon={<FaSync size={14} style={checking ? { animation: 'spin 1s linear infinite' } : undefined} />}
      title={checking ? t('updates.checking') : t('updates.checkForUpdates')}
      subtitle={!state ? undefined : state.failed_groups.length ? `${t('emuUpdates.lookFailed')} · ${lastLook}`
        : items.length || !state.checked_at ? lastLook : `${t('emuUpdates.upToDate')} · ${lastLook}`}
      onClick={checking || run?.active ? undefined : look} />,
    <V2CardRow key="auto" icon={<FaBell size={14} />}
      title={t('emuUpdates.auto')} subtitle={notificationPrefs().enabled ? t('emuUpdates.autoHint') : t('settings.allNotificationsOff')}
      onClick={() => setAuto(!autoOn)}
      right={<V2Switch checked={autoOn} />} />
  );

  const list = useFocusKept(rows.map((r) => r.key).join(' '));
  const note = { fontSize: '12px', lineHeight: 1.35, margin: '0 2px 10px' };

  return (
    <V2SettingsSection title={t('emuUpdates.heading')}>
      {refused && <div role="alert" style={{ ...note, color: V2.danger }}>{refused}</div>}
      {items.length > 0 && <div style={{ ...note, color: V2.fgMuted }}>{t('emuUpdates.statesHint')}</div>}
      <div ref={list} style={{
        display: 'flex', flexDirection: 'column',
        borderRadius: V2.radiusCard, background: V2.surface,
        border: `1px solid ${V2.border}`, overflow: 'hidden',
      }}>
        {rows.map((r, i) => cloneElement(r, {
          divider: i > 0, first: i === 0, last: i === rows.length - 1,
        }))}
      </div>
    </V2SettingsSection>
  );
}
