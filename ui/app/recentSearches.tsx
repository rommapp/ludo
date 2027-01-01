/**
 * The searches that found something, shown while the search field is empty.
 *
 * One is remembered when a game is opened from its results, on Enter, and when
 * the field is cleared or left with results on screen: see useSearchMemory. The
 * halves of words typed on the way there never are. Kept in localStorage, which each
 * profile has its own copy of (storage.ts).
 */
import { useEffect, useRef } from "react";
import { FaClock, FaTimes } from "react-icons/fa";
import { Focusable, GamepadButton, host } from "@ludo/host";
import { V2 } from "./theme";
import { t } from "./i18n";
import { _forceGamepadFocus } from "./shell";
import { _lsAvail } from "./storage";
import { useRowHighlight } from "./kit";

const KEY = 'romm:recent-searches';
const MAX = 8;

export function recentSearches(): string[] {
  if (!_lsAvail) return [];
  try {
    const v = JSON.parse(localStorage.getItem(KEY) || '[]');
    return Array.isArray(v) ? v.filter((s) => typeof s === 'string' && s).slice(0, MAX) : [];
  } catch { return []; }
}

function save(list: string[]): string[] {
  if (_lsAvail) { try { localStorage.setItem(KEY, JSON.stringify(list)); } catch { /* full: not worth a word */ } }
  return list;
}

const without = (q: string) => recentSearches().filter((s) => s.toLowerCase() !== q.toLowerCase());

export const rememberSearch = (q: string) => save([q, ...without(q)].slice(0, MAX));

/**
 * Which search to remember once the field is cleared or the page is left.
 *
 * Deleting "zelda" letter by letter also finds things for "zel", so a search
 * counts until something else is typed, not until it gets shorter.
 */
export function useSearchMemory(query: string, visible: boolean, onChange: (items: string[]) => void) {
  const best = useRef('');
  const last = useRef('');
  const now = useRef(query);
  now.current = query;
  const keep = (s: string) => {
    best.current = '';
    if (s) onChange(rememberSearch(s));
  };
  const keepRef = useRef(keep); keepRef.current = keep;
  useEffect(() => { if (!query) keepRef.current(best.current); }, [query]);
  useEffect(() => { if (!visible) keepRef.current(best.current); }, [visible]);
  useEffect(() => () => keepRef.current(best.current), []);
  return {
    /** This search has results on screen. */
    found: (q: string) => {
      if (q !== now.current) return;
      last.current = q;
      if (!best.current.startsWith(q)) best.current = q;
    },
    /** Enter in the field. */
    enter: () => { if (query && last.current === query) keep(query); },
    /** A game was opened from the results. */
    opened: () => keep(query),
  };
}

/** Down goes to the newest search. By position it would be Clear, then the ✕
 *  under that; Up from the first one still reaches Clear. */
export function downToRecent(e: any) {
  if (e?.detail?.button !== GamepadButton.DIR_DOWN) return;
  const first = [...host.uiDocument().querySelectorAll('[data-recent-pick]')].find((el: any) => el.offsetParent);
  if (!first) return;
  e.stopPropagation?.();
  // After the shell has moved the focus its own way.
  setTimeout(() => _forceGamepadFocus(first as any), 0);
}

export function RecentSearches({ items, onChange, onPick, onEmpty }: {
  items: string[]; onChange: (items: string[]) => void; onPick: (q: string) => void;
  /** Nothing is left to hold the focus. */
  onEmpty: () => void;
}) {
  const listRef = useRef<HTMLDivElement | null>(null);
  const remove = (q: string, i: number) => {
    const left = save(without(q));
    onChange(left);
    if (!left.length) { onEmpty(); return; }
    // The next one takes its place, or the last one when it was that.
    setTimeout(() => {
      const el = listRef.current?.querySelectorAll('[data-recent-remove]')[Math.min(i, left.length - 1)];
      if (el) _forceGamepadFocus(el as any);
    }, 0);
  };
  return (
    <div style={{ maxWidth: '520px', margin: '0 auto' }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '0 2px 6px' }}>
        <div style={{ fontSize: '11px', fontWeight: 700, letterSpacing: '0.08em', textTransform: 'uppercase', color: V2.fgMuted }}>
          {t('search.recent')}
        </div>
        <SmallButton onClick={() => { onChange(save([])); onEmpty(); }}>{t('search.clearRecent')}</SmallButton>
      </div>
      <div ref={listRef} style={{
        borderRadius: V2.radiusCard, background: V2.surface, border: `1px solid ${V2.border}`, overflow: 'hidden',
      }}>
        {items.map((q, i) => (
          <Row key={q} q={q} first={i === 0} last={i === items.length - 1}
            onPick={() => onPick(q)} onRemove={() => remove(q, i)} />
        ))}
      </div>
    </div>
  );
}

function SmallButton({ onClick, children }: { onClick: () => void; children: any }) {
  const { active, highlightHandlers } = useRowHighlight();
  return (
    <Focusable noFocusRing role="button" onButtonDown={downToRecent} onActivate={onClick} onClick={onClick} {...highlightHandlers} style={{
      fontSize: '12px', fontWeight: 600, padding: '4px 10px', borderRadius: '999px', cursor: 'pointer',
      color: active ? V2.fg : V2.fg2, background: active ? V2.surfaceHover : 'transparent',
      boxShadow: active ? `inset 0 0 0 2px ${V2.brand}` : 'none', transition: 'background 0.15s, box-shadow 0.15s',
    }}>{children}</Focusable>
  );
}

function Row({ q, first, last, onPick, onRemove }: {
  q: string; first: boolean; last: boolean; onPick: () => void; onRemove: () => void;
}) {
  const main = useRowHighlight(), x = useRowHighlight();
  // The ring follows the card's corners, as in V2CardRow.
  const end = `calc(${V2.radiusCard} - 1px)`;
  const lit = (on: boolean) => ({
    background: on ? V2.surfaceHover : 'transparent',
    boxShadow: on ? `inset 0 0 0 2px ${V2.brand}` : 'none',
    transition: 'background 0.15s, box-shadow 0.15s', cursor: 'pointer',
  });
  return (
    <Focusable noFocusRing flow-children="horizontal" style={{
      display: 'flex', alignItems: 'stretch', borderTop: first ? 'none' : `1px solid ${V2.border}`,
    }}>
      <Focusable noFocusRing role="button" data-recent-pick="" onActivate={onPick} onClick={onPick} {...main.highlightHandlers} style={{
        flex: '1 1 auto', minWidth: 0, display: 'flex', alignItems: 'center', gap: '12px', padding: '10px 14px',
        borderTopLeftRadius: first ? end : 0, borderBottomLeftRadius: last ? end : 0, ...lit(main.active),
      }}>
        <FaClock size={13} color={V2.fgMuted} style={{ flexShrink: 0 }} />
        <span style={{ fontSize: '14px', color: V2.fg, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{q}</span>
      </Focusable>
      <Focusable noFocusRing role="button" data-recent-remove="" aria-label={t('search.removeRecent', { query: q })}
        onActivate={onRemove} onClick={onRemove} {...x.highlightHandlers} style={{
          flexShrink: 0, width: '42px', display: 'flex', alignItems: 'center', justifyContent: 'center',
          color: x.active ? V2.fg : V2.fgMuted,
          borderTopRightRadius: first ? end : 0, borderBottomRightRadius: last ? end : 0, ...lit(x.active),
        }}>
        <FaTimes size={11} />
      </Focusable>
    </Focusable>
  );
}
