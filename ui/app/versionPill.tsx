// The version switcher on the game page: a pill beside Download / Play that
// names the version the buttons act on, and drops its list of versions out of
// itself. RomM's GameHeader has the same control (card-multiple-outline and a
// "Set as default version" bookmark); the icons are its MDI paths.
//
// One element is both the pill and the open list, so opening and closing is a
// single box growing and shrinking: nothing swaps look on the last frame.
// While open it keeps gamepad focus and takes Up / Down itself.

import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { t } from "./i18n";
import { Focusable, GamepadButton } from "@ludo/host";
import { V2 } from "./theme";
import { EMOJI_FONT, versionParts } from "./tiles";

export const MDI = {
  cards: "M21 16V6H7V16H21M21 4C21.53 4 22.04 4.21 22.41 4.59C22.79 4.96 23 5.47 23 6V16C23 16.53 22.79 17.04 22.41 17.41C22.04 17.79 21.53 18 21 18H7C5.89 18 5 17.1 5 16V6C5 4.89 5.89 4 7 4H21M3 20H18V22H3C2.47 22 1.96 21.79 1.59 21.41C1.21 21.04 1 20.53 1 20V9H3V20Z",
  bookmarkOutline: "M5 3H19C20.1 3 21 3.89 21 5V19C21 19.53 20.79 20.04 20.41 20.41C20.04 20.79 19.53 21 19 21H5C4.47 21 3.96 20.79 3.59 20.41C3.21 20.04 3 19.53 3 19V5C3 3.89 3.89 3 5 3M19 19V5H5V19H19M17 7H12V15L14.5 13.5L17 15V7Z",
  bookmark: "M19 3H5C3.9 3 3 3.9 3 5V19C3 20.1 3.9 21 5 21H19C20.1 21 21 20.1 21 19V5C21 3.9 20.1 3 19 3M18 14L15.5 12.5L13 14V6H18V14Z",
  check: "M21,7L9,19L3.5,13.5L4.91,12.09L9,16.17L19.59,5.59L21,7Z",
  down: "M7,10L12,15L17,10H7Z",
};

export const Mdi = ({ d, size = 16, color = 'currentColor', style }: { d: string; size?: number; color?: string; style?: any }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" style={{ flex: 'none', ...style }}><path fill={color} d={d} /></svg>
);

export type Version = { rom_id: number; name: string; file?: string; ext?: string };

const EASE = 'cubic-bezier(0.22,1,0.36,1)';
const DUR = '0.24s';
const MAX_W = 360;
const ROW_H = 44;

// The one tag worth a place in the chip: a revision or version first, then a
// pre-release, then whatever the file has. The rest belong to the meta row.
const TAG_PRIORITY = [/^(rev\b|v\d|version\b)/i, /^(beta|proto|demo|sample|preview)/i];
export function chipTag(rest: string[]): string {
  for (const r of TAG_PRIORITY) {
    const m = rest.find((x) => r.test(x));
    if (m) return m;
  }
  return rest[0] || '';
}

type Chip = { flags: string[]; letters: string; verified: boolean; tag: string };

function chipOf(v: Version): Chip | null {
  const p = versionParts(v.file);
  const verified = /\[!\]/.test(v.file || '');
  const letters = p.region.split(',').map((x) => x.trim()[0] || '').join('');
  const tag = chipTag(p.rest);
  if (!p.flags.length && !verified && !tag) return null;
  return { flags: p.flags, letters, verified, tag };
}

// Two versions with the same chip (one game as .bin and as .chd): the
// extension is what tells them apart.
function chipsFor(versions: Version[]): (Chip | null)[] {
  const chips = versions.map(chipOf);
  const key = (c: Chip | null) => (c ? `${c.flags.join('')}|${c.verified}|${c.tag}` : '');
  const keys = chips.map(key);
  return chips.map((c, i) => {
    if (keys.indexOf(keys[i]) === keys.lastIndexOf(keys[i]) || !versions[i].ext) return c;
    return { ...(c || { flags: [], letters: '', verified: false, tag: '' }), tag: (c?.tag ? c.tag + ' ' : '') + '.' + versions[i].ext };
  });
}

function VersionChip({ chip, current }: { chip: Chip; current?: boolean }) {
  const sep = <i style={{ width: '1px', height: '12px', background: 'rgba(255,255,255,0.2)', margin: '0 7px', flex: 'none' }} />;
  const seg: any[] = [];
  if (chip.flags.length) seg.push(
    <span key="r" style={{ display: 'inline-flex', alignItems: 'center' }}>
      <span style={{ fontFamily: EMOJI_FONT, fontSize: '14px', letterSpacing: '2px' }}>{chip.flags.join('')}</span>
      <b style={{ marginLeft: '4px', fontWeight: 700, fontSize: '13px', color: current ? V2.brandHover : V2.fg }}>{chip.letters}</b>
    </span>);
  if (chip.verified) seg.push(<b key="v" style={{ fontSize: '13px', fontWeight: 700, color: 'rgba(255,255,255,0.85)' }}>!</b>);
  if (chip.tag) seg.push(<span key="t" style={{ fontSize: '12px', fontWeight: 600, color: V2.fg2, whiteSpace: 'nowrap' }}>{chip.tag}</span>);
  return (
    <span style={{
      flex: 'none', display: 'inline-flex', alignItems: 'center', height: '24px', minWidth: '24px',
      padding: '0 8px', boxSizing: 'border-box', borderRadius: V2.radiusPill, lineHeight: 1,
      background: V2.surface, border: `1px solid ${V2.borderStrong}`,
    }}>
      {seg.map((s, i) => <span key={i} style={{ display: 'inline-flex', alignItems: 'center' }}>{i > 0 && sep}{s}</span>)}
    </span>
  );
}

const titleStyle: any = { minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', flex: '0 1 auto' };

// The pill's own line: icon, title, chip, arrow. `lead` is the icon slot,
// which a list row fills with its check instead.
function Line({ v, chip, lead, current, trailing, arrow, compact }: {
  v: Version; chip: Chip | null; lead: any; current?: boolean; trailing?: any; arrow?: 'down' | 'up';
  // Title folded away (the closed pill at rest): flags only.
  compact?: boolean;
}) {
  return (
    <>
      <span style={{ flex: 'none', width: '16px', height: '16px', display: 'inline-flex' }}>{lead}</span>
      <span style={{
        ...titleStyle, color: current ? V2.brandHover : V2.fg, fontWeight: 600,
        maxWidth: compact ? 0 : `${MAX_W}px`, opacity: compact ? 0 : 1,
        // Takes its gap with it, so the chip sits where the title began.
        marginRight: compact ? '-8px' : 0,
        transition: `max-width ${DUR} ${EASE}, margin ${DUR} ${EASE}, opacity 0.18s`,
      }}>{v.name}</span>
      {chip && <VersionChip chip={chip} current={current} />}
      <span style={{ flex: '1 1 0' }} />
      {trailing}
      {arrow && (
        <Mdi d={MDI.down} size={18} style={{ transition: `transform ${DUR} ${EASE}`, transform: arrow === 'up' ? 'rotate(180deg)' : 'none' }} />
      )}
    </>
  );
}

const PAD = '0 14px 0 18px';
const lineStyle: any = { display: 'flex', alignItems: 'center', gap: '8px', padding: PAD, whiteSpace: 'nowrap', boxSizing: 'border-box' };

export function VersionPill({ versions, selected, defaultId, onSelect, onOpenChange }: {
  versions: Version[]; selected: number; defaultId?: number;
  onSelect: (romId: number) => void; onOpenChange?: (open: boolean) => void;
}) {
  const uid = useId();
  const [open, setOpenState] = useState(false);
  const [hi, setHi] = useState(0);
  // Only a pointer that really moved may take the highlight: Chromium also
  // fires mousemove when the list grows under a still cursor, which snapped a
  // d-pad/arrow step straight back to the row under the pointer.
  const lastPtr = useRef<string>('');
  const [active, setActive] = useState(false);
  const boxRef = useRef<HTMLDivElement | null>(null);
  const measureRef = useRef<HTMLDivElement | null>(null);
  const [widths, setWidths] = useState<{ closed: number[]; compact: number[]; open: number } | null>(null);
  const chips = chipsFor(versions);
  const selIdx = Math.max(0, versions.findIndex((v) => v.rom_id === selected));
  const sel = versions[selIdx];

  const setOpen = (o: boolean) => { setOpenState(o); onOpenChange?.(o); };

  // Every width comes from laying each version out in full once: the closed
  // pill fits the version it shows, the open list its widest row. Explicit
  // pixel widths both ways, so the box animates growing as well as shrinking.
  const sig = versions.map((v) => `${v.rom_id}:${v.name}:${v.file}`).join('|') + `|${defaultId}`;
  const [fontTick, setFontTick] = useState(0);
  useEffect(() => {
    let alive = true;
    (document as any).fonts?.ready?.then(() => { if (alive) setFontTick((n) => n + 1); });
    return () => { alive = false; };
  }, []);
  useLayoutEffect(() => {
    const m = measureRef.current;
    if (!m) return;
    const w = (k: string) => [...m.querySelectorAll<HTMLElement>(`[data-m="${k}"]`)]
      .map((e) => Math.ceil(e.getBoundingClientRect().width) + 2);
    const heads = w('head'), rows = w('row'), compact = w('compact');
    if (!heads.length) return;
    setWidths({ closed: heads.map((x) => Math.min(x, MAX_W)), compact,
      open: Math.min(Math.max(...heads, ...rows), MAX_W) });
  }, [sig, fontTick]);

  // A click anywhere else closes the list, as a menu does.
  useEffect(() => {
    if (!open) return;
    const down = (e: MouseEvent) => { if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false); };
    window.addEventListener('mousedown', down, true);
    return () => window.removeEventListener('mousedown', down, true);
  }, [open]);

  // At rest the pill shows only the flags; hovered or focused, the title too.
  const fullW = widths?.closed[selIdx] ?? 220;
  const closedW = active || open ? fullW : widths?.compact[selIdx] ?? fullW;
  const openW = Math.max(widths?.open ?? closedW, closedW);
  const openH = ROW_H + 1 + versions.length * ROW_H;

  const pick = (i: number) => { onSelect(versions[i].rom_id); setOpen(false); };
  const toggle = () => {
    if (open) pick(hi);
    else { setHi(selIdx); lastPtr.current = ''; setOpen(true); }
  };

  const lit = active || open;
  const bookmarkMark = (id: number) => id === defaultId
    ? <Mdi d={MDI.bookmark} size={16} color={V2.fgMuted} /> : null;

  return (
    <span style={{
      position: 'relative', flex: 'none', height: '44px', width: `${closedW}px`,
      transition: `width ${DUR} ${EASE}`,
    }}>
      <Focusable noFocusRing ref={boxRef} role="combobox" aria-haspopup="listbox" aria-expanded={open}
        aria-label={`${t('tile.versions')}, ${[sel?.name, chips[selIdx]?.letters, chips[selIdx]?.tag].filter(Boolean).join(', ')}`}
        aria-controls={uid} aria-activedescendant={open ? `${uid}-${hi}` : undefined}
        onActivate={toggle}
        onOKActionDescription={open ? t('pill.pickVersion') : t('pill.chooseVersion')}
        onCancelButton={open ? () => setOpen(false) : undefined}
        onButtonDown={(e: any) => {
          if (!open) return;
          const b = e?.detail?.button;
          if (b === GamepadButton.DIR_UP) setHi((h) => Math.max(0, h - 1));
          else if (b === GamepadButton.DIR_DOWN) setHi((h) => Math.min(versions.length - 1, h + 1));
          else if (b !== GamepadButton.DIR_LEFT && b !== GamepadButton.DIR_RIGHT) return;
          e.stopPropagation();
        }}
        onFocus={() => setActive(true)}
        onBlur={() => { setActive(false); setOpen(false); }}
        onMouseEnter={() => setActive(true)} onMouseLeave={() => setActive(false)}
        style={{
          position: 'absolute', left: 0, top: 0, zIndex: open ? 60 : 1,
          width: `${open ? openW : closedW}px`, height: `${open ? openH : 44}px`,
          boxSizing: 'border-box', overflow: 'hidden', borderRadius: '22px',
          fontSize: '14px', color: V2.fg2, cursor: 'pointer',
          border: `1px solid ${V2.borderStrong}`,
          // Opaque while open: the list lies over the page below it.
          background: open ? 'rgba(30,28,38,0.55)' : lit ? V2.surfaceHover : V2.surface,
          WebkitBackdropFilter: 'blur(24px) saturate(1.6)', backdropFilter: 'blur(24px) saturate(1.6)',
          boxShadow: lit
            ? `0 0 0 2px ${V2.brand}${open ? ', 0 16px 40px rgba(0,0,0,0.55)' : ''}`
            : 'none',
          transition: `width ${DUR} ${EASE}, height ${DUR} ${EASE}, background 0.18s, box-shadow 0.18s`,
        }}>
        {/* The pill's own line, which stays the list's head. */}
        <div style={{ ...lineStyle, height: '42px' }}>
          <Line v={sel} chip={chips[selIdx]} lead={<Mdi d={MDI.cards} size={16} />} arrow={open ? 'up' : 'down'}
            compact={!active && !open} />
        </div>
        <div role="listbox" id={uid} style={{ borderTop: '1px solid rgba(255,255,255,0.08)' }}>
          {versions.map((v, i) => (
            <div key={v.rom_id} id={`${uid}-${i}`} role="option" aria-selected={i === selIdx}
              onMouseDown={(e) => e.preventDefault()}
              onMouseMove={(e) => {
                const at = `${e.screenX},${e.screenY}`;
                if (at === lastPtr.current) return;
                const first = !lastPtr.current; lastPtr.current = at;
                if (!first && hi !== i) setHi(i);
              }}
              onClick={(e) => { e.stopPropagation(); pick(i); }}
              style={{
                ...lineStyle, height: `${ROW_H}px`,
                background: i === hi ? V2.surfaceHover : 'transparent',
                borderRadius: i === versions.length - 1 ? '0 0 21px 21px' : 0,
              }}>
              <Line v={v} chip={chips[i]} current={i === selIdx}
                lead={i === selIdx ? <Mdi d={MDI.check} size={16} color={V2.brandHover} /> : null}
                trailing={bookmarkMark(v.rom_id)} />
            </div>
          ))}
        </div>
      </Focusable>
      {/* Off-screen layout of every version, for the widths above. */}
      <div ref={measureRef} aria-hidden style={{ position: 'fixed', left: '-9999px', top: 0, visibility: 'hidden', fontSize: '14px', pointerEvents: 'none' }}>
        {versions.map((v, i) => (
          <div key={v.rom_id}>
            <div data-m="head" style={{ ...lineStyle, display: 'inline-flex' }}>
              <Line v={v} chip={chips[i]} lead={null} arrow="down" />
            </div>
            <div data-m="compact" style={{ ...lineStyle, display: 'inline-flex' }}>
              <Line v={v} chip={chips[i]} lead={null} arrow="down" compact />
            </div>
            <div data-m="row" style={{ ...lineStyle, display: 'inline-flex' }}>
              <Line v={v} chip={chips[i]} lead={null} trailing={bookmarkMark(v.rom_id)} />
            </div>
          </div>
        ))}
      </div>
    </span>
  );
}
