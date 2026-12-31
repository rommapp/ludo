// The settings of the running game's core, as a list in the in-game menu.
// Left and right change the one with the focus; the sections on the left follow
// it, and L1/R1 jump between them.
import { useRef, useState } from "react";
import { Focusable, GamepadButton } from "@ludo/host";
import type { CoreSetting, CoreSettings } from "./rpc";
import { t } from "./i18n";

const ON = ['enabled', 'enable', 'on', 'true'], OFF = ['disabled', 'disable', 'off', 'false'];

/** What the core calls a value; its bare on and off, as RetroArch shows them. */
function shown(o: CoreSetting, value: string): string {
  const label = o.values.find((v) => v.value === value)?.label ?? value;
  const low = label.toLowerCase();
  return ON.includes(low) ? t('ingame.coreOn') : OFF.includes(low) ? t('ingame.coreOff') : label;
}

export function CoreSettingsList({ settings, chosen, onChoose, onDone, focusRef }: {
  settings: CoreSettings; chosen: Record<string, string>; onChoose: (key: string, value: string) => void;
  onDone: () => void; focusRef: (id: string) => (el: any) => void;
}) {
  const sections = settings.sections ?? [];
  const rows = sections.flatMap((s, si) => s.options.map((o) => ({ o, si })));
  const [at, setAt] = useState(0);
  const els = useRef<any[]>([]);
  const here = rows[Math.min(at, rows.length - 1)];

  const move = (o: CoreSetting, by: number) => {
    const i = o.values.findIndex((v) => v.value === chosen[o.key]);
    onChoose(o.key, o.values[(i + by + o.values.length) % o.values.length].value);
  };
  const jump = (si: number) => {
    const i = rows.findIndex((r) => r.si === si);
    if (i >= 0) els.current[i]?.focus?.();
  };
  const onButton = (e: any) => {
    const b = e?.detail?.button;
    if (b === GamepadButton.DIR_LEFT || b === GamepadButton.DIR_RIGHT) move(here.o, b === GamepadButton.DIR_LEFT ? -1 : 1);
    else if (b === GamepadButton.BUMPER_LEFT || b === GamepadButton.BUMPER_RIGHT) jump(here.si + (b === GamepadButton.BUMPER_LEFT ? -1 : 1));
    // Row by row from here: the shell goes by what is in view, and the next one
    // may still be scrolling in. The list is left with Back alone.
    else if (b === GamepadButton.DIR_UP || b === GamepadButton.DIR_DOWN) els.current[at + (b === GamepadButton.DIR_UP ? -1 : 1)]?.focus?.();
    else return;
    e.stopPropagation?.();
  };

  return (
    <div className="ig-sec cs">
      <div className="cs-t">
        <div className="cs-h">{t('ingame.coreSettings')}<span>{t('ingame.coreFor', { core: settings.core })}</span></div>
        {sections.length > 1 && sections.map((s, si) => (
          <div key={si} className={`cs-c${here.si === si ? ' cs-on' : ''}`} onClick={() => jump(si)}>{s.name || t('ingame.coreGeneral')}</div>
        ))}
      </div>
      <Focusable noFocusRing flow-children="vertical" className="cs-l" onButtonDown={onButton}>
        {rows.map(({ o, si }, i) => {
          const hot = i === at, value = shown(o, chosen[o.key]);
          const arrow = (by: number, sign: string) => (
            <b onClick={(e: any) => { e.stopPropagation(); move(o, by); }}>{sign}</b>
          );
          return (
            <Focusable key={o.key} noFocusRing ref={(el: any) => { els.current[i] = el; if (i === 0) focusRef('core0')(el); if (hot) focusRef('coreAt')(el); }}
              className={`cs-r${hot ? ' cs-hot' : ''}${i && rows[i - 1].si !== si ? ' cs-first' : ''}`} aria-label={`${o.name}, ${value}`}
              onActivate={() => move(o, 1)} onCancelButton={(e: any) => { e?.stopPropagation?.(); onDone(); }}
              onOKActionDescription={t('ingame.coreNext')} onCancelActionDescription={t('ingame.coreDone')}
              onFocus={(e: any) => {
                setAt(i);
                const el = e.currentTarget;
                // Once it has grown by its explanation.
                setTimeout(() => { try { el.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } catch { /* gone */ } }, 0);
              }}
              onMouseEnter={() => setAt(i)}>
              <div className="cs-n">{o.name}{hot && o.info && <span>{o.info}</span>}</div>
              {chosen[o.key] !== o.was && <i />}
              <div className="cs-v">{hot && arrow(-1, '‹')}<em>{value}</em>{hot && arrow(1, '›')}</div>
            </Focusable>
          );
        })}
      </Focusable>
    </div>
  );
}

export const CORE_SETTINGS_CSS = `
.cs { gap: 26px; height: 436px; animation: igTile 0.38s cubic-bezier(0.22,1,0.36,1) both; }
.cs-t { width: 236px; flex: none; display: flex; flex-direction: column; gap: 4px; overflow: hidden; }
.cs-h { font-size: 22px; font-weight: 700; margin: 2px 0 18px 14px; }
.cs-h span, .cs-q span { display: block; font-size: 14px; font-weight: 400; color: rgba(255,255,255,0.7); margin-top: 5px; line-height: 1.35; }
.cs-c { padding: 12px 14px; border-radius: 10px; font-size: 15px; font-weight: 600; color: rgba(255,255,255,0.7); cursor: pointer; transition: background 0.15s ease, color 0.15s ease; }
.cs-on { background: rgba(255,255,255,0.14); color: #fff; }
/* The bottom fades out, so a row is scrolled clear of it. */
.cs-l { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; overflow-y: auto; scrollbar-width: none; padding: 4px 4px 40px; margin: -4px; scroll-padding: 8px 0 44px;
  -webkit-mask-image: linear-gradient(#000 91%, transparent); mask-image: linear-gradient(#000 91%, transparent); }
.cs-l::-webkit-scrollbar { display: none; }
.cs-r { min-height: 56px; box-sizing: border-box; padding: 0 20px; border-radius: 12px; background: rgba(255,255,255,0.11); display: flex; align-items: center; font-size: 16px; font-weight: 600; flex: none; cursor: pointer; outline: none;
  transition: background 0.15s ease, box-shadow 0.15s ease; }
.cs-first { margin-top: 14px; }
.cs-hot { min-height: 76px; padding: 12px 20px; background: rgba(255,255,255,0.2); box-shadow: 0 0 0 2px #8b74e8, 0 0 16px rgba(139,116,232,0.45); }
.cs-n { flex: 1; min-width: 0; padding-right: 20px; }
.cs-n span { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 4; overflow: hidden; font-size: 13.5px; font-weight: 400; line-height: 1.35; color: rgba(255,255,255,0.75); margin-top: 4px; }
.cs-r i { flex: none; width: 8px; height: 8px; border-radius: 50%; background: #b7a6ff; margin-right: 14px; }
.cs-v { display: flex; align-items: center; gap: 14px; max-width: 45%; color: rgba(255,255,255,0.75); font-weight: 500; }
.cs-v em { font-style: normal; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cs-hot .cs-v { color: #fff; font-weight: 600; } .cs-v b { font-size: 24px; line-height: 1; opacity: 0.8; margin-top: -3px; }
.cs-q { font-size: 22px; font-weight: 700; }
.cs-ask { flex-direction: column; gap: 18px; } .cs-tiles { display: flex; gap: 14px; }
.cs-tiles > .ig-tile-in { flex: 1; display: flex; } .cs-tiles .ig-choice { flex: 1; width: auto; }
`;
