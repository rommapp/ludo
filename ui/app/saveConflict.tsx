import { watchTopic } from "./push";
// "Keep mine or keep theirs" for a battery save that changed in two places.
//
// The engine never settles one on its own guess: it parks the conflict, both
// saves untouched, and this prompt is how the user answers. Either
// sync path can raise one: RomM save channels (romm#5198) see it exactly and
// name the device that pushed; older servers' negotiate only knows "RomM".
// Neither choice loses anything: keeping mine leaves the server's save in
// RomM's history, and taking theirs backs this device's file up first.
//
// Asked when it interrupts nothing, the way Steam does: before a launch
// (askSaveConflict, from runLaunch) and when a game has just closed (the
// watcher, for conflicts the engine flags `prompt`). One a background sync
// finds is only toasted by the engine, and asked at the game's next launch.
// B / click-away is "decide later": the conflict stays parked and the save is
// left alone until it's answered.
import { Focusable, GamepadButton, ModalRoot, showModal } from "@ludo/host";
import { useEffect, useRef } from "react";
import { dateLocale, t } from "./i18n";
import { FaCloud, FaDesktop } from "react-icons/fa";
import { V2 } from "./theme";
import { V2_FOCUS_STYLE } from "./focus";
import { _forceGamepadFocus, _gpFocusEl } from "./shell";
import { GameActionButton, MODAL_SCRIM_INSET } from "./kit";
import { gameRunning, getSaveConflicts, resolveSaveConflict } from "./rpc";
import { beforeMenu } from "./beforeMenu";
import { menuOpen } from "./ingame";

export type SaveSide = { updated_at: string; size_bytes?: number; device?: string };
export type SaveConflict = {
  id: string; rom_id: number; game: string; file_name: string;
  prompt?: boolean;
  /** Ludo has no note of which version this device had: they just differ. */
  untracked?: boolean;
  local: SaveSide; server: SaveSide;
};
export type ConflictAnswer = 'local' | 'server' | 'later';

// Two saves a minute apart both read "4 min ago"; the gap between them is
// what tells them apart then.
function gap(a: string, b: string): string | null {
  const s = Math.round(Math.abs(new Date(a).getTime() - new Date(b).getTime()) / 1000);
  if (isNaN(s) || when(a) !== when(b)) return null;
  return s < 60 ? t('conflict.secondsNewer', { count: Math.max(s, 1) }) : t('conflict.minutesNewer', { count: Math.round(s / 60) });
}

function when(iso: string): string {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  const mins = Math.round((Date.now() - d.getTime()) / 60000);
  const rel = mins < 1 ? t('time.justNow') : mins < 60 ? t('time.minAgo', { count: mins })
    : mins < 1440 ? t('time.hoursAgo', { count: Math.round(mins / 60) }) : t('time.daysAgoShort', { count: Math.round(mins / 1440) });
  return rel;
}

/** "Jul 21, 2026 · " once "160 d ago" stops saying much. */
function date(iso: string): string {
  const d = new Date(iso);
  if (isNaN(d.getTime()) || Date.now() - d.getTime() < 86400000) return '';
  return `${d.toLocaleDateString(dateLocale(), { day: 'numeric', month: 'short', year: 'numeric' })} · `;
}

function Side({ icon, label, side, newer, by }: { icon: any; label: string; side: SaveSide; newer: boolean; by?: string | null }) {
  return (
    <div style={{
      flex: 1, minWidth: 0, padding: '12px', borderRadius: V2.radiusMd,
      background: V2.surface, border: `1px solid ${newer ? 'rgba(139,116,232,0.55)' : V2.border}`,
      display: 'flex', flexDirection: 'column', gap: '6px',
    }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '7px', fontSize: '13px', fontWeight: 700 }}>
        {icon}
        <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{label}</span>
        {newer && <span style={{
          marginLeft: 'auto', fontSize: '10px', fontWeight: 700, letterSpacing: '0.06em', textTransform: 'uppercase',
          color: V2.brand, background: 'rgba(139,116,232,0.14)', borderRadius: V2.radiusChip, padding: '2px 6px',
        }}>{t('conflict.newer')}</span>}
      </div>
      <div style={{ fontSize: '12.5px', color: V2.fg2 }}>{date(side.updated_at)}{when(side.updated_at)}{newer && by ? ` · ${by}` : ''}</div>
    </div>
  );
}

/** What to call the two sides when they aren't this device and another one. */
export type ConflictSides = {
  explains: string;
  local: { icon: any; label: string; pick: string };
  server: { icon: any; label: string; pick: string };
};

export function SaveConflictPrompt({ conflict, sides, onAnswer, closeModal }: {
  conflict: SaveConflict; sides?: ConflictSides;
  onAnswer: (a: ConflictAnswer) => void; closeModal?: () => void;
}) {
  const answered = useRef(false);
  const primaryRef = useRef<any>(null);
  const panelRef = useRef<any>(null);
  const answer = (a: ConflictAnswer) => {
    if (answered.current) return;
    answered.current = true;
    onAnswer(a);
    closeModal?.();
  };
  // Opened by the watcher rather than a button press, the prompt can land
  // while Home is still settling its own focus, which then takes it back and
  // leaves the prompt reachable by mouse only. Re-claim it a few times until
  // it sticks.
  useEffect(() => {
    // The first try is unconditional: the panel's autoFocus lands on the first
    // button, and the prompt starts on the newer save.
    const ts = [60, 250, 600, 1200].map((ms, i) => setTimeout(() => {
      const panel = panelRef.current;
      const cur = _gpFocusEl();
      if (i && panel && cur && panel.contains?.(cur)) return;
      const el = primaryRef.current || panel;
      if (el) _forceGamepadFocus(el);
    }, ms));
    return () => ts.forEach(clearTimeout);
  }, []);

  const other = conflict.server.device || 'RomM';
  const { explains, local, server } = sides || {
    explains: conflict.untracked ? t('conflict.differ') : t('conflict.changedBoth', { other }),
    local: { icon: <FaDesktop size={13} />, label: t('settings.thisDevice'), pick: t('conflict.keepMine') },
    server: { icon: <FaCloud size={13} />, label: other, pick: t('conflict.useOthers', { other }) },
  };
  const serverNewer = new Date(conflict.server.updated_at) > new Date(conflict.local.updated_at);
  const localNewer = new Date(conflict.local.updated_at) > new Date(conflict.server.updated_at);
  const by = gap(conflict.local.updated_at, conflict.server.updated_at);

  return (
    <ModalRoot aria-label={t('conflict.title')} bHideCloseIcon onCancel={() => answer('later')} onEscKeypress={() => answer('later')}
      className="romm-modal-collapse" modalClassName="romm-modal-collapse">
      <Focusable noFocusRing className="romm-ui"
        onCancelButton={() => answer('later')}
        onButtonDown={(e: any) => { if (e?.detail?.button === GamepadButton.CANCEL) answer('later'); }}
        style={{
          position: 'fixed', inset: MODAL_SCRIM_INSET, zIndex: 9999,
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          background: 'rgba(7,7,15,0.45)',
          WebkitBackdropFilter: 'blur(8px)', backdropFilter: 'blur(8px)',
        }}>
        <style>{`
          ${V2_FOCUS_STYLE}
          .romm-modal-collapse, .romm-modal-collapse > div {
            background: transparent !important; border: none !important; box-shadow: none !important; padding: 0 !important;
          }
        `}</style>
        <Focusable noFocusRing autoFocus ref={panelRef} flow-children="vertical" style={{
          fontFamily: V2.font, color: V2.fg, width: '500px', maxWidth: '90vw', boxSizing: 'border-box',
          padding: '18px', display: 'flex', flexDirection: 'column', gap: '12px',
          maxHeight: '82vh', overflowY: 'auto',
          background: 'linear-gradient(180deg, rgba(20,20,30,0.7) 0%, rgba(10,10,18,0.78) 100%)',
          WebkitBackdropFilter: 'blur(28px) saturate(1.1)', backdropFilter: 'blur(28px) saturate(1.1)',
          border: '1px solid rgba(255,255,255,0.12)', borderRadius: V2.radiusCard,
          boxShadow: '0 16px 48px rgba(0,0,0,0.55)',
        }}>
          <div>
            <div style={{ fontSize: '11px', fontWeight: 700, letterSpacing: '0.07em', textTransform: 'uppercase', color: V2.brand }}>
              {t('conflict.title')}
            </div>
            <div style={{ fontSize: '20px', fontWeight: 800, marginTop: '4px' }}>{conflict.game}</div>
            <div style={{ fontSize: '13px', color: V2.fg2, marginTop: '4px' }}>
              {explains}
            </div>
          </div>

          <div style={{ display: 'flex', gap: '10px' }}>
            <Side icon={local.icon} label={local.label} side={conflict.local} newer={localNewer} by={by} />
            <Side icon={server.icon} label={server.label} side={conflict.server} newer={serverNewer} by={by} />
          </div>


          <Focusable flow-children="horizontal" style={{ display: 'flex', gap: '8px', justifyContent: 'flex-end', flexWrap: 'nowrap' }}>
            <GameActionButton icon={local.icon} label={local.pick}
              variant="surface" focusRef={serverNewer ? undefined : primaryRef}
              onClick={() => answer('local')} />
            <GameActionButton icon={server.icon} label={server.pick}
              variant="surface" focusRef={serverNewer ? primaryRef : undefined}
              onClick={() => answer('server')} />
          </Focusable>
        </Focusable>
      </Focusable>
    </ModalRoot>
  );
}

// One prompt at a time; a conflict answered "later" isn't asked again this
// session, so the engine's queue can keep it without the prompt nagging.
// Held on globalThis so a second copy of this module (a hot reload in dev)
// shares it: otherwise the old copy's watcher stacks its own prompt over a
// launch's, the answer goes to that one, and the launch never resumes.
const _shared: { deferred: Set<string>; open: boolean; withdraw?: () => void } =
  ((globalThis as any).__ludoSaveConflict ??= { deferred: new Set<string>(), open: false });
const _deferred = _shared.deferred;

/** Ask about a save. With ``sides``: about two saves on this device. */
export function askSaveConflict(conflict: SaveConflict, sides?: ConflictSides): Promise<ConflictAnswer> {
  _shared.open = true;
  return new Promise((resolve) => {
    const shown = showModal(<SaveConflictPrompt conflict={conflict} sides={sides} onAnswer={(a) => {
      _shared.open = false;
      _shared.withdraw = undefined;
      if (a === 'later') _deferred.add(conflict.id);
      resolve(a);
    }} />);
    _shared.withdraw = () => {
      _shared.open = false;
      _shared.withdraw = undefined;
      shown?.Close?.();
      resolve('later');
    };
  });
}

// Never while something is played, paused or not: over a game, or its menu,
// the next press would answer it. A question left open when a game starts is
// taken back unanswered; the end of the game asks again (watchSaveConflicts).
let _asking = false;   // the open question is the watcher's, not a launch's
beforeMenu.add(() => _shared.withdraw?.());

async function playing(): Promise<boolean> {
  if (menuOpen()) return true;
  return !!(await gameRunning())?.running;
}

async function pollOnce() {
  if (_shared.open) return;
  let list: SaveConflict[] = [];
  try { list = (await getSaveConflicts()) || []; } catch { return; }
  const next = list.find((c) => c.prompt && !_deferred.has(c.id));
  if (!next || _shared.open) return;
  try { if (await playing()) return; } catch { return; }
  if (_shared.open || menuOpen()) return;
  _asking = true;
  const watch = setInterval(async () => {
    try { if ((await playing()) && _asking) _shared.withdraw?.(); } catch { /* looked at again */ }
  }, 2000);
  const a = await askSaveConflict(next).finally(() => { _asking = false; clearInterval(watch); });
  if (a !== 'later') resolveSaveConflict(next.id, a).catch(() => { });
}

// The first look waits a little: a conflict found by the startup sync would
// otherwise open over Home's loading skeleton, before there's a page behind it.
// After that, the backend's 'conflicts' nudge drives it (see push.ts): the
// interval is only the pace against a backend that can't nudge.
export function watchSaveConflicts(intervalMs = 4000, firstMs = 8000): () => void {
  let stops: (() => void)[] = [];
  const first = setTimeout(() => {
    pollOnce();
    stops = [watchTopic('conflicts', pollOnce, intervalMs, 30000), watchTopic('game', pollOnce, 30000, 30000)];
  }, firstMs);
  return () => { clearTimeout(first); stops.forEach((stop) => stop()); };
}
