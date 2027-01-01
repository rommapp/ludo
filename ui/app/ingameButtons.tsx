// Which buttons open the in-game menu when held: the choice in Settings, and
// the window where someone holds their own.
import { useEffect, useRef, useState } from "react";
import { host, Focusable, showModal } from "@ludo/host";
import { FaCheck, FaGamepad, FaTimes } from "react-icons/fa";
import { t } from "./i18n";
import { UserMenuRow } from "./kit";
import { ChoiceModal } from "./pages/emulators";
import { setInGameCombo } from "./rpc";
import { V2 } from "./theme";
import { toaster } from "./toast";

// pad_combo.py's limit as well.
const MOST = 4;
const HOLD_MS = 700;
// Once one is let go, how long the others get before the window closes anyway.
const LET_GO_MS = 400;
// The bar waits this long, so a button on its way to the others doesn't flash it.
const BAR_AFTER_MS = 120;
// By the names the backend has (pad_combo.py), in the order they are shown.
const NAMES: Record<string, string> = {
  select: 'Select', start: 'Start', l1: 'L1', r1: 'R1', l2: 'L2', r2: 'R2', l3: 'L3', r3: 'R3',
  a: 'A', b: 'B', x: 'X', y: 'Y',
};
const ORDER = Object.keys(NAMES);
export const STICKS = ['l3', 'r3'];
const SELECT_START = ['select', 'start'];

const inOrder = (b: string[]) => ORDER.filter((n) => b.includes(n));
export const sameButtons = (a: string[], b: string[]) => inOrder(a).join() === inOrder(b).join();
export const buttonsText = (b: string[], names: Record<string, string> = {}) => b.map((n) => names[n] ?? NAMES[n] ?? n).join(' + ');

/** Keep `buttons` as the choice. Returns what is in force: `before` if it failed. */
export async function saveMenuButtons(buttons: string[], before: string[]): Promise<string[]> {
  let now = before;
  try { now = await setInGameCombo(buttons); } catch { /* reported below */ }
  if (sameButtons(now, buttons)) host.ingame?.setButtons?.(now);
  else toaster.toast({ title: t('settings.ingameMenuNotSaved'), body: '' });
  return now;
}

export function MenuButtonsModal({ chosen, onPick, closeModal }: {
  chosen: string[]; onPick: (buttons: string[]) => void; closeModal?: () => void;
}) {
  const own = chosen.length > 0 && !sameButtons(chosen, STICKS) && !sameButtons(chosen, SELECT_START);
  const icon = (on: boolean, other: any) => (on ? <FaCheck size={14} /> : other);
  const row = (buttons: string[], label: string, other = <FaGamepad size={14} />) => (
    <UserMenuRow icon={icon(sameButtons(chosen, buttons), other)} label={label}
      onSelect={() => { closeModal?.(); onPick(buttons); }} />
  );
  return (
    <ChoiceModal title={t('settings.ingameMenu')} explains={t('settings.ingameMenuExplains')} closeModal={closeModal}
      footer={t('settings.ingameMenuFooter')}>
      {row(STICKS, t('settings.ingameMenuSticks', { buttons: buttonsText(STICKS) }))}
      {row(SELECT_START, buttonsText(SELECT_START))}
      <UserMenuRow icon={icon(own, <FaGamepad size={14} />)}
        label={own ? t('settings.ingameMenuOwnSet', { buttons: buttonsText(chosen) }) : t('settings.ingameMenuOwn')}
        onSelect={() => { closeModal?.(); showModal(<HoldButtonsModal onPick={onPick} />); }} />
      {row([], t('settings.ingameMenuOff'), <FaTimes size={14} />)}
    </ChoiceModal>
  );
}

// As wide as the longest name, so a box doesn't change size when it is filled.
function Cap({ name }: { name?: string }) {
  const on = !!name;
  return (
    <span style={{
      width: '64px', height: '46px', boxSizing: 'border-box', flex: 'none',
      display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
      borderRadius: '12px', fontSize: '15px', fontWeight: 700, color: V2.fg,
      background: on ? 'rgba(139,116,232,0.28)' : 'rgba(255,255,255,0.05)',
      border: `1px solid ${on ? V2.brand : V2.border}`,
      transition: 'background 0.16s ease, border-color 0.16s ease',
    }}>{name && <span key={name} style={{ animation: 'igbIn 0.18s cubic-bezier(0.22,1,0.36,1)' }}>{NAMES[name]}</span>}</span>
  );
}

const plus = { width: '24px', flex: 'none', textAlign: 'center' as const, color: V2.fgFaint };

function HoldButtonsModal({ onPick, closeModal }: { onPick: (buttons: string[]) => void; closeModal?: () => void }) {
  const [held, setHeld] = useState<string[]>([]);
  // The boxes: a button keeps the one it took, whatever is let go beside it.
  const [boxes, setBoxes] = useState<(string | undefined)[]>([]);
  const [done, setDone] = useState(false);
  const now = useRef({ held: [] as string[], most: 0, done: false, closing: false, timer: undefined as any });
  const pressed = useRef<string[]>([]);      // where the page is told of each button

  const show = (all: string[]) => {
    const s = now.current, was = s.held, next = inOrder(all);
    if (was.join() === next.join()) return;
    s.held = next;
    // Stays until they are let go, or that would act on the page behind.
    if (s.done) {
      if (!next.length) { clearTimeout(s.timer); closeModal?.(); }
      else if (next.length < was.length && !s.closing) {
        s.closing = true;
        s.timer = setTimeout(() => closeModal?.(), LET_GO_MS);
      }
      return;
    }
    clearTimeout(s.timer);
    // B by itself is still the way back.
    if (!next.length && s.most === 1 && was[0] === 'b') { closeModal?.(); return; }
    s.most = next.length ? Math.max(s.most, next.length) : 0;
    setHeld(next);
    setBoxes((old) => {
      const now = Array.from({ length: MOST }, (_, i) => i).map((i) => (next.includes(old[i]!) ? old[i] : undefined));
      for (const n of all) if (NAMES[n] && !now.includes(n) && now.includes(undefined)) now[now.indexOf(undefined)] = n;
      return now;
    });
    if (next.length >= 2 && next.length <= MOST) {
      s.timer = setTimeout(() => { s.done = true; setDone(true); onPick(next); }, HOLD_MS);
    }
  };
  const tell = useRef(show);
  tell.current = show;
  useEffect(() => {
    const stop = host.ingame?.capture?.((all) => tell.current(all));
    return () => { stop?.(); clearTimeout(now.current.timer); };
  }, []);

  const on = (down: boolean) => (e: any) => {
    e?.stopPropagation?.(); e?.preventDefault?.();
    const name = host.ingame?.buttonName?.(e?.detail?.button);
    if (!name) return;
    const rest = pressed.current.filter((n) => n !== name);
    pressed.current = down ? [...rest, name] : rest;
    show(pressed.current);
  };
  const enough = held.length >= 2 && held.length <= MOST;
  return (
    <ChoiceModal title={t('settings.ingameMenuChoose')} explains={t('settings.ingameMenuChooseHint')} closeModal={closeModal}
      footer={t('settings.ingameMenuChooseFooter')}>
      <style>{'@keyframes igbFill { from { width: 0; } to { width: 100%; } } @keyframes igbIn { from { opacity: 0; transform: scale(0.8); } to { opacity: 1; transform: none; } }'}</style>
      <Focusable noFocusRing autoFocus onActivate={() => { /* holds the focus */ }} onOKActionDescription="" onButtonDown={on(true)} onButtonUp={on(false)}
        onCancelButton={(e: any) => { e?.stopPropagation?.(); if (!host.ingame?.buttonName) closeModal?.(); }}
        data-hold-buttons role="status" aria-label={buttonsText(held) || t('settings.ingameMenuChooseHint')} style={{ outline: 'none' }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', padding: '22px 0 14px' }}>
          <Cap name={boxes[0]} />
          <span style={plus}>+</span>
          <Cap name={boxes[1]} />
          {/* These make room for themselves, and give it back. */}
          {[2, 3].map((i) => {
            const on = boxes.slice(i).some(Boolean);
            return (
              <span key={i} data-more={on ? 'on' : 'off'} style={{
                display: 'inline-flex', alignItems: 'center', overflow: 'hidden', flex: 'none',
                width: on ? '88px' : 0, opacity: on ? 1 : 0,
                transition: 'width 0.24s cubic-bezier(0.22,1,0.36,1), opacity 0.2s ease',
              }}>
                <span style={plus}>+</span>
                <Cap name={boxes[i]} />
              </span>
            );
          })}
        </div>
        <div style={{ height: '3px', margin: '4px 12px 12px', borderRadius: '2px', background: 'rgba(255,255,255,0.08)' }}>
          {enough && <div key={held.join()} style={{
            height: '100%', borderRadius: '2px', background: V2.brand,
            ...(done ? { width: '100%' } : { animation: `igbFill ${HOLD_MS - BAR_AFTER_MS}ms linear ${BAR_AFTER_MS}ms both` }),
          }} />}
        </div>
      </Focusable>
    </ChoiceModal>
  );
}
