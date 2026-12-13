import { useEffect, useRef, useState } from "react";
import { Focusable } from "@ludo/host";
import { FaBan, FaCheck, FaChevronLeft, FaGlobe } from "react-icons/fa";
import { v2Page } from "../focus";
import { GameActionButton } from "../kit";
import { libBack } from "../nav";
import { LOCALES, detectedLocale, getLocale, getLocaleSetting, setLocaleSetting, t, tLanguage } from "../i18n";
import { getPrefLangFollowsUi, setPrefLangFollowsUi } from "../libcache";
import { applyPreferredLanguage } from "../prefLang";
import { cachedRegionOrder, loadRegionOrder } from "../regionOrder";
import { V2 } from "../theme";
import { EMOJI_FONT, languageFlag } from "../tiles";
import { returnToLanguageRow } from "./settings";
import { returnToPreferredLanguageRow } from "./regions";

// Settings ▸ Language: the interface's language, one row per locale with its
// flag. Picking applies at once; the page remounts in the new language (see
// RouteGuard) and the pad stays on the row just picked, because the active
// row is the one that takes focus.

export function LanguagesPage() {
  const setting = getLocaleSetting();
  const auto = LOCALES.find((l) => l.code === detectedLocale());
  const back = () => { returnToLanguageRow(); libBack("/romm-sync-settings"); };
  const rows = [
    { key: 'auto', flag: <FaGlobe size={18} style={{ color: V2.brandHover }} /> as any, label: t('settings.languageAuto', { name: auto?.name || detectedLocale() }) },
    ...LOCALES.map((l) => ({ key: l.code, flag: l.flag, label: l.name })),
  ];
  return v2Page(
    <Focusable noFocusRing onCancelButton={back} onCancelActionDescription={t('common.back')}
      style={{ maxWidth: '760px', margin: '0 auto', padding: '20px 20px 0' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '12px', marginBottom: '16px' }}>
        <GameActionButton name={t('common.back')} icon={<FaChevronLeft size={16} />} onClick={back} />
        <div style={{ fontSize: '24px', fontWeight: 800, letterSpacing: '-0.01em' }}>{t('settings.language')}</div>
      </div>
      <div style={{ fontSize: '13px', color: V2.fgMuted, margin: '0 4px 16px' }}>{t('settings.languageHint')}</div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', padding: '2px' }}>
        {rows.map((r) => (
          <LanguageRow key={r.key} flag={r.flag} label={r.label} active={setting === r.key}
            onPick={() => setLocaleSetting(r.key)} />
        ))}
      </div>
    </Focusable>
  );
}

export function LanguageRow({ flag, label, hint, active, onPick }: { flag: any; label: string; hint?: string; active: boolean; onPick: () => void }) {
  const [lit, setLit] = useState(false);
  return (
    <Focusable noFocusRing autoFocus={active} onActivate={onPick} onClick={onPick}
      onFocus={() => setLit(true)} onBlur={() => setLit(false)}>
      <div style={{
        display: 'flex', alignItems: 'center', gap: '14px', padding: '11px 14px', cursor: 'pointer',
        borderRadius: V2.radiusCard, background: lit ? V2.surfaceHover : V2.surface,
        border: `1px solid ${V2.border}`, boxShadow: lit ? `inset 0 0 0 2px ${V2.brand}` : 'none',
      }}>
        <div style={{ width: '32px', height: '32px', borderRadius: V2.radiusMd, display: 'flex', alignItems: 'center', justifyContent: 'center', background: V2.bgElevated, fontSize: '20px', fontFamily: EMOJI_FONT }}>{flag}</div>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontSize: '14px', fontWeight: 600 }}>{label}</div>
          {hint && <div style={{ fontSize: '12px', color: V2.fgMuted }}>{hint}</div>}
        </div>
        {active && <FaCheck size={14} style={{ color: V2.brandHover }} />}
      </div>
    </Focusable>
  );
}

// Settings ▸ Region order ▸ Preferred language: the language a game's version
// has to speak to come first. "Same as Ludo" follows the interface's language;
// the rest name one. Saved on the way out, like the region order: a new
// language means re-reading the library, once.
export function PreferredLanguagePage() {
  // The remembered answer paints at once; the backend's replaces it.
  const [loaded, setLoaded] = useState<any>(() => cachedRegionOrder());
  // 'ui' for Same as Ludo, '' for none, else a language code.
  const [choice, setChoice] = useState<string | null>(() => {
    const c = cachedRegionOrder();
    return c ? (getPrefLangFollowsUi() ? 'ui' : String(c.language || '')) : null;
  });
  const picked = useRef(false);
  const pick = (c: string) => { picked.current = true; setChoice(c); };
  const latest = useRef({ loaded, choice });
  latest.current = { loaded, choice };
  useEffect(() => {
    loadRegionOrder().then((r: any) => {
      if (!r?.success) return;
      setLoaded(r);
      // A pick made before the answer came stands.
      if (!picked.current) setChoice(getPrefLangFollowsUi() ? 'ui' : String(r.language || ''));
    }).catch(() => { });
    return () => {
      const { loaded: l, choice: c } = latest.current;
      if (!l || c === null) return;
      const follows = c === 'ui';
      if (follows !== getPrefLangFollowsUi()) setPrefLangFollowsUi(follows);
      const code = follows ? getLocale() : c;
      if (code !== String(l.language || '')) applyPreferredLanguage(code);
    };
  }, []);
  const back = () => { returnToPreferredLanguageRow(); libBack("/romm-sync-regions"); };
  const languages: { code: string }[] = loaded?.languages || [];
  const ui = getLocale();
  return v2Page(
    <Focusable noFocusRing onCancelButton={back} onCancelActionDescription={t('common.back')}
      style={{ maxWidth: '760px', margin: '0 auto', padding: '20px 20px 20px' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '12px', marginBottom: '16px' }}>
        <GameActionButton name={t('common.back')} icon={<FaChevronLeft size={16} />} onClick={back} />
        <div style={{ fontSize: '24px', fontWeight: 800, letterSpacing: '-0.01em' }}>{t('regions.preferredLanguage')}</div>
      </div>
      <div style={{ fontSize: '13px', color: V2.fgMuted, margin: '0 4px 16px' }}>{t('regions.preferredLanguageIntro')}</div>
      {choice !== null && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', padding: '2px' }}>
          <LanguageRow flag={languageFlag(ui)} label={t('regions.sameAsLudo', { language: tLanguage(ui) })}
            hint={t('regions.sameAsLudoHint')} active={choice === 'ui'} onPick={() => pick('ui')} />
          <LanguageRow flag={<FaBan size={16} style={{ color: V2.fgFaint }} />} label={t('common.none')}
            hint={t('regions.noLanguage')} active={choice === ''} onPick={() => pick('')} />
          {languages.map((l) => (
            <LanguageRow key={l.code} flag={languageFlag(l.code) || <FaGlobe size={16} />} label={tLanguage(l.code)}
              active={choice === l.code} onPick={() => pick(l.code)} />
          ))}
        </div>
      )}
    </Focusable>
  );
}
